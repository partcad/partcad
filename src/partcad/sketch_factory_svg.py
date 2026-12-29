#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-04-20
#
# Licensed under Apache License, Version 2.0.
#

import os
import typing

from . import logging as pc_logging
from . import request_paths, sandbox_versions, shape_envelope, telemetry, wrapper
from .process_crash import command_failure
from .sketch_factory_python import SketchFactoryPython

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project
    from .sketch import Sketch

# What 'origin' says of where the drawing's (0, 0) is.
#
# 'page': the lower left corner of the page the file draws on, wherever the
# file says the page is. The default, and the only reading there used to be: a
# drawing made in an editor is usually laid out on its page, and where the page
# sits in the file's coordinates is an accident of the editor.
#
# 'drawing': the file's own coordinates, as its 'viewBox' places them, so that
# what is drawn at (20, 30) is read at (20, 30). What a drawing PartCAD wrote
# says of itself -- 'render_svg' sets the page around the shape where the shape
# is -- and so what a sketch converted into SVG is declared with: read the
# other way, it would move by where its page starts.
#
# Declared neither, a drawing is read from its page - unless it says where its
# (0, 0) is: a drawing PartCAD exported says 'drawing' in its metadata, and is
# read so whatever its declaration names, since its page is only the drawing
# with half a line around it ('wrapper_import_svg.origin_of'). That is what
# keeps a sketch where it was when 'pc ide open' writes an edit back over its
# source.
ORIGINS = ("page", "drawing")

# What a drawing PartCAD wrote says of itself, in a '<metadata>' element
# ('render_svg.METADATA_NAMESPACE'), and the attribute saying where its (0, 0)
# is: the twin of 'svg_reading.stated_origin', which the importer reads in its
# sandbox and this process cannot import. A test holds the two to one answer.
METADATA_NAMESPACE = "https://partcad.org/xmlns/drawing/1"
ORIGIN_ATTRIBUTE = "origin"

# What the sketch says, once, at INFO, where a drawing PartCAD exported is read
# in its own coordinates over a declaration of 'origin: page'.
OVERRIDDEN = (
    "it is a drawing PartCAD exported, so it is read in its own coordinates - where the object it was drawn "
    "from was - and not from its page as 'origin: page' says"
)


def stated_origin(path):
    """Where the drawing at 'path' says its (0, 0) is - 'drawing', for one PartCAD wrote - or None."""
    import xml.etree.ElementTree as ElementTree

    try:
        for _event, element in ElementTree.iterparse(path, events=("start",)):
            if element.tag == "{%s}object" % METADATA_NAMESPACE:
                return element.get(ORIGIN_ATTRIBUTE)
    except (OSError, ElementTree.ParseError):
        return None
    return None


@telemetry.instrument()
class SketchFactorySvg(SketchFactoryPython):
    WRAPPERS = ("import_svg.py",)

    flip_y = True
    ignore_visibility = False
    # Where the drawing's (0, 0) is: see 'ORIGINS'. None: as the file says,
    # and from its page where it says nothing.
    origin = None
    use_wires = False
    use_faces = False

    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config, can_create=False):
        with pc_logging.Action("InitSVG", target_project.name, config["name"]):
            python_version = source_project.python_version
            if python_version is None:
                # Stay one step ahead of the minimum required Python version
                python_version = sandbox_versions.DEFAULT_PYTHON_VERSION
            super().__init__(
                ctx,
                source_project,
                target_project,
                config,
                can_create=can_create,
                python_version=python_version,
                extension=".svg",
            )

            if "flip-y" in config:
                self.flip_y = bool(config["flip-y"])

            if "ignore-visibility" in config:
                self.ignore_visibility = bool(config["ignore-visibility"])

            if "use-wires" in config:
                self.use_wires = bool(config["use-wires"])

            if "use-faces" in config:
                self.use_faces = bool(config["use-faces"])

            if config.get("origin") is not None:
                if config["origin"] not in ORIGINS:
                    raise ValueError(
                        "Sketch '%s': 'origin' is one of %s, not %r"
                        % (config["name"], ", ".join(repr(origin) for origin in ORIGINS), config["origin"])
                    )
                self.origin = config["origin"]

            self._create(config)

    async def prepare_async(self, sketch: "Sketch") -> None:
        await super().prepare_async(sketch)
        # A drawing PartCAD exported is read in its own coordinates whatever
        # the declaration says (see 'wrapper_import_svg.origin_of'). Said as
        # the sketch is prepared, once, and not as it is made: a sketch that
        # comes out of the cache is never made, and the declaration is passed
        # over all the same.
        if self.origin == "page" and stated_origin(self.path) == "drawing":
            pc_logging.info("%s: %s" % (self.path, OVERRIDDEN))

    async def instantiate(self, sketch: "Sketch"):
        await super().instantiate(sketch)

        with pc_logging.Action("SVG", sketch.project_name, sketch.name):
            try:
                wrapper_path = wrapper.get("import_svg.py")

                request = {
                    "path": self.path,
                    "flip_y": self.flip_y,
                    "ignore_visibility": self.ignore_visibility,
                    "use_wires": self.use_wires,
                    "use_faces": self.use_faces,
                    "origin": self.origin,
                }
                request["name"] = "%s:%s" % (sketch.project_name, sketch.name)
                request["label"] = sketch.name

                await self.runtime.ensure_async(sandbox_versions.OCPSVG)
                await self.runtime.ensure_async(sandbox_versions.TYPING_EXTENSIONS)
                await self.runtime.ensure_async(sandbox_versions.BUILD123D)
                await self.runtime.ensure_async(sandbox_versions.OCP)
                # The drawing is read from the request's 'path', which goes on the
                # command line again behind the others: what a sandbox that is
                # sent files rather than sharing them rewrites (see
                # 'request_paths').
                command = request_paths.carry(
                    [wrapper_path, os.path.abspath(self.path), os.path.abspath(self.project.config_dir)],
                    request,
                    ("path",),
                )
                exitcode, response_serialized, errors = await self.runtime.run_async(
                    command,
                    shape_envelope.serialize(request),
                )
                if exitcode != 0 and len(errors) == 0:
                    errors = command_failure(command, exitcode)

                if errors:
                    pc_logging.error(errors)
                    raise Exception(errors)

                result = shape_envelope.deserialize(response_serialized)

                if not result["success"]:
                    pc_logging.error(result["exception"])
                    raise Exception(result["exception"])

                if result.get("warning"):
                    # The sketch was produced, but not all of it as faces: lines
                    # that bound no face, which a drawing of bend lines is meant
                    # to have and an outline with a gap in it is not.
                    pc_logging.warning("%s: %s" % (self.path, result["warning"]))

                shape = result["shape"]
            except Exception as e:
                pc_logging.exception("Failed to import the SVG file: %s: %s" % (self.path, e))
                shape = None

            self.ctx.stats_sketches_instantiated += 1

            return shape
