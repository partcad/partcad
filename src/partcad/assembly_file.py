#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Whether a file holds an assembly rather than a part, by what the file itself says.

``pc import part`` imports one shape. A file that holds an assembly is refused
there unless ``--compound`` asks for that assembly as one part - its compound
(see 'partcad.assembly_compound') - because reading an assembly as a part
silently throws away what it is made of: its items, their names and where each
is placed. ``pc import assembly`` is what keeps all of that.

What counts as an assembly is what the formats ``pc import assembly`` reads say
about themselves:

  * **URDF** - always: a robot, its links and the joints between them.
  * **STEP** - a product structure that places more than one component (more
    than one ``NEXT_ASSEMBLY_USAGE_OCCURRENCE``). One product placing one
    component is a part that sits somewhere - which is how PartCAD writes a
    part placed away from the origin - and several solids with no product
    structure are one multi-body part, as a CAD tool writes one.
  * **glTF** - a scene that places more than one mesh: a node that draws one,
    counted once per GPU instance of it. That is what the 'gltf' assembly type
    makes a part of each (see 'builtin/import/import_gltf.py').
  * **IFC** - a model of more than one element with a shape: a wall and a slab,
    a pipe and the valve on it. That is what the 'ifc' assembly type makes a
    part of each (see 'builtin/import/import_ifc.py'); one element - a
    product a manufacturer publishes - is a part.

Anything else is a part, and so is a file that cannot be read here: the part
type's own reader is what says what is wrong with it.

Read without a CAD kernel, and without reading more of the file than it takes
to find a second component.
"""

import gzip
import json
import re
import struct
import typing
from pathlib import Path

# The part types that are only ever an assembly: no part type reads them, so
# they are imported as a part only as their compound.
ASSEMBLY_ONLY_TYPES = ("urdf",)


class AssemblyNotPart(ValueError):
    """A file that holds an assembly, asked to be imported as a part without '--compound'.

    A usage error rather than a failure: nothing was imported, and the message
    says which of the two ways to import it to use.
    """


# The STEP entity that places one product in another.
_STEP_COMPONENT = b"NEXT_ASSEMBLY_USAGE_OCCURRENCE"
_CHUNK = 1 << 20
_GLB_MAGIC = b"glTF"
_GLB_JSON = 0x4E4F534A


def _step_components(path: Path, enough: int) -> int:
    """How many components the STEP file at 'path' places, counted up to 'enough'."""
    from . import records

    with records.open_back(path) as raw:
        gzipped = raw.read(2) == b"\x1f\x8b"
    found = 0
    tail = b""
    with records.open_back(path) as raw:
        f = gzip.GzipFile(fileobj=raw) if gzipped else raw
        while found < enough:
            chunk = f.read(_CHUNK)
            if not chunk:
                break
            text = tail + chunk
            found += text.count(_STEP_COMPONENT)
            # What could be the start of a keyword split between two chunks,
            # and cannot be one already counted.
            tail = text[-(len(_STEP_COMPONENT) - 1) :]
    return found


def _gltf_document(path: Path) -> typing.Optional[dict]:
    """The JSON of a '.gltf', or of the first chunk of a '.glb'; None if it is neither."""
    from . import records

    with records.open_back(path) as f:
        head = f.read(12)
        if head[:4] == _GLB_MAGIC:
            chunk = f.read(8)
            if len(chunk) < 8:
                return None
            length, kind = struct.unpack("<II", chunk)
            if kind != _GLB_JSON:
                return None
            return json.loads(f.read(length).decode("utf-8"))
        return json.loads((head + f.read()).decode("utf-8"))


def _gltf_meshes(path: Path, enough: int) -> int:
    """How many meshes the default scene of the glTF file at 'path' places, counted up to 'enough'."""
    document = _gltf_document(path)
    if not isinstance(document, dict):
        return 0
    nodes = document.get("nodes") or []
    accessors = document.get("accessors") or []
    scenes = document.get("scenes") or []
    scene = document.get("scene", 0)
    if isinstance(scene, int) and 0 <= scene < len(scenes):
        roots = scenes[scene].get("nodes") or []
    else:
        # No scene: every node no other node holds is a root.
        held = {child for node in nodes for child in (node.get("children") or [])}
        roots = [index for index in range(len(nodes)) if index not in held]

    def copies(node) -> int:
        instancing = (node.get("extensions") or {}).get("EXT_mesh_gpu_instancing") or {}
        for accessor in (instancing.get("attributes") or {}).values():
            if isinstance(accessor, int) and 0 <= accessor < len(accessors):
                return int(accessors[accessor].get("count") or 0)
        return 1

    found = 0
    seen = set()
    pending = list(roots)
    while pending and found < enough:
        index = pending.pop()
        if not isinstance(index, int) or not 0 <= index < len(nodes) or index in seen:
            continue
        seen.add(index)
        node = nodes[index]
        if node.get("mesh") is not None:
            found += copies(node)
        pending.extend(node.get("children") or [])
    return found


# The IFC entities that have a shape and are not an element with one of its own
# (see 'builtin/import/ifc_model.physical_elements'): where things are (the
# spatial structure, a grid, an alignment), what is cut into or added onto an
# element and built with it, what bounds a space, a point of connection, a
# drawing's annotation, and what a structural analysis is made of.
_IFC_NOT_ELEMENTS = frozenset(
    {
        "IFCPROJECT",
        "IFCSITE",
        "IFCBUILDING",
        "IFCBUILDINGSTOREY",
        "IFCSPACE",
        "IFCSPATIALZONE",
        "IFCEXTERNALSPATIALELEMENT",
        "IFCFACILITY",
        "IFCFACILITYPART",
        "IFCFACILITYPARTCOMMON",
        "IFCBRIDGE",
        "IFCBRIDGEPART",
        "IFCROAD",
        "IFCROADPART",
        "IFCRAILWAY",
        "IFCRAILWAYPART",
        "IFCMARINEFACILITY",
        "IFCMARINEPART",
        "IFCOPENINGELEMENT",
        "IFCOPENINGSTANDARDCASE",
        "IFCVOIDINGFEATURE",
        "IFCPROJECTIONELEMENT",
        "IFCSURFACEFEATURE",
        "IFCEARTHWORKSCUT",
        "IFCVIRTUALELEMENT",
        "IFCDISTRIBUTIONPORT",
        "IFCPORT",
        "IFCANNOTATION",
        "IFCGRID",
        "IFCPROXY",
        "IFCREFERENT",
        "IFCLINEARPOSITIONINGELEMENT",
        "IFCPOSITIONINGELEMENT",
    }
)
_IFC_NOT_ELEMENT_PREFIXES = ("IFCALIGNMENT", "IFCSTRUCTURAL")
# Where a record of an entity starts: '#<id>=<ENTITY>('.
_IFC_RECORD = re.compile(rb"#(\d+)\s*=\s*(IFC[A-Z0-9_]+)\s*\(")


def _ifc_arguments(text: bytes, start: int, wanted: int):
    """The first 'wanted' top-level arguments of the record whose list opens at 'start', as bytes; fewer if it has fewer."""
    arguments, depth, quoted, begin = [], 0, False, start
    index = start
    while index < len(text):
        char = text[index : index + 1]
        if quoted:
            if char == b"'":
                if text[index + 1 : index + 2] == b"'":
                    index += 1
                else:
                    quoted = False
        elif char == b"'":
            quoted = True
        elif char == b"(":
            depth += 1
        elif char == b")":
            if depth == 0:
                arguments.append(text[begin:index].strip())
                return arguments
            depth -= 1
        elif char == b"," and depth == 0:
            arguments.append(text[begin:index].strip())
            if len(arguments) >= wanted:
                return arguments
            begin = index + 1
        index += 1
    return arguments


# The most of an IFC file kept from one piece to the next while no record has
# ended in it ('_ifc_elements'): past it, what is held is cut at its last ';'.
_IFC_HELD = 16 * _CHUNK


def _ifc_elements(path: Path, enough: int) -> int:
    """How many elements with a shape of their own the IFC file at 'path' holds, counted up to 'enough'.

    An element is an entity whose first argument is its GlobalId and whose
    seventh is its representation - an 'IFCPRODUCTDEFINITIONSHAPE' - which is
    what every IFC product with a shape states, read straight out of the text;
    what is not an element of its own ('_IFC_NOT_ELEMENTS') is not counted.

    Read as its STEP and glTF neighbours are (review K7): through the directory
    held that it is in ('records.open_back') - a link left at its name is not
    followed, nor a named pipe waited on - and a piece at a time, each cut
    where a record ends a line, so that the whole file is never held at once.
    """
    from . import records

    shapes = set()
    candidates = []

    def scan(text):
        for match in _IFC_RECORD.finditer(text):
            entity = match.group(2)
            if entity == b"IFCPRODUCTDEFINITIONSHAPE":
                shapes.add(match.group(1))
                continue
            name = entity.decode("ascii")
            if name in _IFC_NOT_ELEMENTS or name.startswith(_IFC_NOT_ELEMENT_PREFIXES):
                continue
            # Only what has a GlobalId - an 'IfcRoot' - can be a product: one
            # quick look before the arguments are read, past the spaces and line
            # breaks Part 21 allows between tokens.
            first = match.end()
            while text[first : first + 1] in (b" ", b"\t", b"\r", b"\n"):
                first += 1
            if text[first : first + 1] != b"'":
                continue
            arguments = _ifc_arguments(text, match.end(), 7)
            if len(arguments) == 7 and arguments[6].startswith(b"#"):
                candidates.append(arguments[6][1:].strip())

    def found():
        return sum(1 for representation in candidates if representation in shapes)

    held = b""
    with records.open_back(path) as f:
        while True:
            chunk = f.read(_CHUNK)
            text = held + chunk
            if not chunk:
                scan(text)
                break
            # Where the last whole record of this piece ends: a ';' that ends a
            # line, as every IFC writer ends one - or, past _IFC_HELD with none,
            # any ';' at all.
            cut = max(text.rfind(b";\n"), text.rfind(b";\r\n"))
            if cut < 0 and len(text) > _IFC_HELD:
                cut = text.rfind(b";")
            if cut < 0:
                held = text[-_IFC_HELD:]
                continue
            scan(text[: cut + 1])
            held = text[cut + 1 :]
            if found() >= enough:
                break
    return min(found(), enough)


def assembly_in(path, file_type: str) -> typing.Optional[str]:
    """What makes the file at 'path', read as 'file_type', an assembly - in words - or None for a part."""
    file_type = (file_type or "").lower()
    path = Path(path)
    if file_type in ASSEMBLY_ONLY_TYPES:
        return "a %s describes an assembly" % file_type.upper()
    try:
        if file_type == "step":
            if _step_components(path, 2) >= 2:
                return "its product structure places several components"
        elif file_type == "gltf":
            if _gltf_meshes(path, 2) >= 2:
                return "its scene places several meshes"
        elif file_type == "ifc":
            if _ifc_elements(path, 2) >= 2:
                return "its model holds several elements"
    except Exception:  # pylint: disable=broad-except
        # Whatever this cannot make sense of - a file it cannot read, a glTF
        # whose structure is not the one the format names, a gzip stream cut
        # short - is read by the part type's own reader, which says what is
        # wrong with it in the format's own terms. This only asks a question.
        return None
    return None
