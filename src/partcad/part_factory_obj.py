"""A part read from a Wavefront OBJ file, and the material libraries ('.mtl') and images it names.

The file is read by 'wrappers/wrapper_obj.py': its polygons made into a solid
per closed piece and a shell per open one, a quad that is not planar one face on
its bilinear surface, and each face in its material's colour.
"""

import mmap
import os
import sys
from pathlib import Path

from . import logging as pc_logging
from . import shape_envelope, wrapper
from .exception import PartFactoryError
from .part_factory_file import PartFactoryFile
from .process_crash import command_failure

LIBRARY_KEYWORD = b"mtllib"

# The wrappers, one of which ('mtl_map') reads a library's image statements as
# the 'obj' type's reader does.
_WRAPPERS = os.path.join(os.path.dirname(__file__), "wrappers")


def _library_names(source_path) -> list:
    """What each 'mtllib' statement of the OBJ file at 'source_path' says, in order.

    Found without reading the file line by line - it is read here, in the core,
    for what to key the part on, and a scan is hundreds of megabytes - by
    looking for the keyword where it starts a line. A statement continued on
    the next line ('\\') is read on, as the reader joins it
    ('mtl_map.logical_lines'): its comment taken off, then a trailing
    backslash joining the next line with a space.
    """
    names = []
    try:
        with open(source_path, "rb") as f:
            if os.fstat(f.fileno()).st_size == 0:
                return []
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
                position = data.find(LIBRARY_KEYWORD)
                while position >= 0:
                    start = data.rfind(b"\n", 0, position) + 1
                    end = data.find(b"\n", position)
                    end = len(data) if end < 0 else end
                    if not data[start:position].strip():
                        text, end = _statement(data, position, end)
                        fields = text.split(None, 1)
                        if fields and fields[0] == "mtllib" and len(fields) > 1 and fields[1].strip() not in names:
                            names.append(fields[1].strip())
                    position = data.find(LIBRARY_KEYWORD, end)
    except (OSError, ValueError):
        return []  # nothing there yet: 'fileFrom' has not fetched it
    return names


def _statement(data, position, end):
    """'(text, end)': the statement starting at 'position' of the line ending at 'end', its continued lines joined."""
    text = ""
    line = data[position:end]
    while True:
        part = line.split(b"#", 1)[0].decode("utf-8", errors="replace").rstrip()
        if not part.endswith("\\") or end >= len(data):
            return text + part.rstrip("\\"), end
        text += part[:-1] + " "
        start = end + 1
        end = data.find(b"\n", start)
        end = len(data) if end < 0 else end
        line = data[start:end]


def _inside(relative) -> bool:
    """Whether a path a file names beside itself stays at or below it, as it is written."""
    return not (os.path.isabs(relative) or relative.startswith(("/", "\\")) or ".." in Path(relative).parts)


def _really_inside(root: Path, relative) -> bool:
    """Whether 'relative' is a file at or below 'root' once every link on the way is followed.

    What is written can stay inside and still lead out: 'albedo.png' may be a
    link to a file anywhere, and 'pc import' copies what a link leads to.
    The reader holds an image to the same ('wrapper_obj', 'realpath').
    """
    try:
        found = (root / relative).resolve(strict=True)
        found.relative_to(root.resolve(strict=True))
    except (OSError, RuntimeError, ValueError):
        return False
    return found.is_file()


def _images_named(library) -> list:
    """The files the images of the material library at 'library' name ('mtl_map.IMAGE_KEYWORDS'), as it names them.

    Read as 'wrapper_obj' reads them ('mtl_map'), which is what draws them.
    """
    if _WRAPPERS not in sys.path:
        sys.path.append(_WRAPPERS)
    import mtl_map

    names = []
    try:
        with open(library, "r", encoding="utf-8", errors="replace") as f:
            # Statement by statement, continued lines joined, as the reader reads them.
            for _number, text in mtl_map.logical_lines(f):
                fields = text.split()
                if fields and fields[0] in mtl_map.IMAGE_KEYWORDS:
                    name = mtl_map.parse(fields[1:]).name
                    if name and name not in names:
                        names.append(name)
    except OSError:
        return []
    return names


def obj_companions(source_path) -> list:
    """The material libraries an OBJ file names beside itself that are there, and their images, relative to it.

    'mtllib <name>' is the whole of '<name>' where that is a file, as most
    writers mean it, and each word of it otherwise, as the specification has
    it - which is how 'wrapper_obj' reads it, too; each library's images
    ('mtl_map.IMAGE_KEYWORDS') are named from the library's own directory.
    Only what sits at or below the OBJ file, links followed: a copy must land
    inside the package it is imported into, and be what the file there is.
    """
    source_path = Path(source_path)
    found = []
    for name in _library_names(source_path):
        candidates = [name] if (source_path.parent / name).is_file() else name.split()
        for relative in candidates:
            if not _inside(relative):
                continue
            if _really_inside(source_path.parent, relative) and relative not in found:
                found.append(relative)
                for image in _images_named(source_path.parent / relative):
                    beside = os.path.normpath(os.path.join(os.path.dirname(relative), image)).replace(os.sep, "/")
                    if _inside(beside) and _really_inside(source_path.parent, beside) and beside not in found:
                        found.append(beside)
    return found


class PartFactoryObj(PartFactoryFile):
    # Its version covers 'mesh_brep', which a file of triangles is built by and
    # which states none of its own.
    WRAPPERS = ("obj.py",)

    PYTHON_SANDBOX_VERSION = "3.10"

    def __init__(self, ctx, source_project, target_project, config):
        """
        Initialize the OBJ part factory.
        """
        with pc_logging.Action("InitOBJ", target_project.name, config["name"]):
            super().__init__(ctx, source_project, target_project, config, extension=".obj", can_create=False)
            self._create(config)
            self.runtime = None  # Lazy initialization for the sandbox runtime

    def post_create(self) -> None:
        # The colours are read from the material libraries, and the images from
        # beside them, so a new colour or a new image is a new part.
        if self.path and os.path.isfile(self.path):
            for relative in obj_companions(self.path):
                self.part.cache_dependencies.append(os.path.join(os.path.dirname(self.path), relative))
        super().post_create()

    async def instantiate(self, part):
        """
        Instantiate an OBJ part by reading it in a sandbox wrapper.

        Turning an OBJ mesh into OCCT shapes needs OCCT, so it happens in a
        sandboxed runtime - the core process never touches a CAD library. The
        wrapper makes a solid of every piece of the mesh that closes and a shell
        of every one that does not ('mesh_brep'); the factory forwards the BREP
        envelope, and logs what the wrapper says the part leaves out.
        """
        await super().instantiate(part)

        with pc_logging.Action("OBJ", part.project_name, part.name):
            if self.runtime is None:
                self.runtime = self.ctx.get_python_runtime(self.PYTHON_SANDBOX_VERSION)

            wrapper_path = wrapper.get("obj.py")
            request = {
                "build_parameters": {},
                "name": "%s:%s" % (part.project_name, part.name),
                "label": part.name,
                # Validated and moved by the wrapper, while the shape is live (see 'Shape.finish_request').
                shape_envelope.KEY_FINISH: part.finish_request(),
            }
            request_serialized = shape_envelope.serialize(request)

            command = [
                wrapper_path,
                os.path.abspath(self.path),
                os.path.abspath(self.project.config_dir),
            ]
            exitcode, response_serialized, errors = await self.runtime.run_async(
                command,
                request_serialized,
            )
            if exitcode != 0 and not errors:
                errors = command_failure(command, exitcode)
            if errors:
                pc_logging.error(errors)
                raise Exception(errors)

            response = shape_envelope.deserialize(response_serialized)
            if not response.get("success", False):
                message = response.get("exception") or (
                    "the OBJ wrapper reported failure without a message for '%s:%s'" % (part.project_name, part.name)
                )
                pc_logging.error(message)
                raise PartFactoryError(message)

            # What the file draws that the part does not: faces left out, open
            # pieces read as surfaces, material libraries that are not there.
            for warning in response.get("warnings") or []:
                pc_logging.warning("%s:%s: %s" % (part.project_name, part.name, warning))

            self.ctx.stats_parts_instantiated += 1
            return response["shape"]
