#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The 'partdown' part type: a Partdown design, built by UpPart.

Partdown is the text Claude's 3D Builds describes a part in ('partdown 2' at the
top of a '.part' file). UpPart (https://github.com/pzfreo/uppart, Apache-2.0) is
an independent compiler for it: a native program that writes the solid as STEP,
which OpenCASCADE reads here. Neither Claude nor an account is involved.

What the part is, is that solid: exact where the design is, faceted where UpPart
says it is (a sculpted surface, an imported mesh). The part's parameters are set
on the design ('--set'), in millimetres and degrees. UpPart leaves everything
that is not geometry out of the STEP file, so what the source says of the part's
colour is read from the source; its material and its parameters are what
'pc info' shows.

**Which UpPart.** The one 'PARTCAD_UPPART' names, then 'uppart' on the PATH, then
'~/.cargo/bin/uppart', where 'cargo install' puts it. UpPart publishes no build
to download, and says '0.1.0' whatever commit it was built from, so nothing here
can hold a copy to UPPART_REV: that is the commit this package is tested with,
the one its image carries, and the one the message for a missing UpPart installs.

Run by PartCAD's 'wrapper_part_type.py' with 'request["path"]' set to the design.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

# Raise with any change to what this produces, which includes moving UPPART_REV.
CACHE_VERSION = 1

UPPART_ENV = "PARTCAD_UPPART"
UPPART_URL = "https://github.com/pzfreo/uppart"
# Twin of the Dockerfile's.
UPPART_REV = "ae36e5355917d935195341b9d9c9820191a03b41"

# Parameters of a part that are PartCAD's and not the design's: what it is made
# of and looks like. They arrive with the others and are not handed on.
PARTCAD_PARAMETERS = ("material", "color", "finish")

# The files a design can be made from, all beside it: other designs, and the
# meshes and solids it takes in. Each of the first two may be stored as text,
# with '.txt' after its name.
SIBLINGS = (".part", ".asm", ".stl", ".step", ".stp")
SOURCES = (".part", ".asm")

# How far the volume OpenCASCADE reads may be from the one UpPart measured, as a
# fraction: of the faces as they are, and of a mesh of them, which is coarser.
VOLUME_TOLERANCE = 1e-3
MESH_VOLUME_TOLERANCE = 1e-2

# What UpPart warns of on nearly every design, that its STEP file has the geometry
# and nothing else, which is why the rest is read from the source here. PartCAD
# shows a user what a script writes to its standard error, so it is not repeated;
# that a surface is faceted is.
EXPECTED_WARNINGS = ("omitted from STEP", "without assembly hierarchy")

# A string or a comment, whichever starts first: Partdown's strings are on one
# line and have no escapes.
_TOKEN = re.compile(r'"([^"\n]*)"|//[^\n]*')


def executable():
    """The UpPart to run (see the module's docstring), or an error saying how to install one."""
    named = os.environ.get(UPPART_ENV)
    if named:
        if not os.path.isfile(named):
            raise RuntimeError("%s names %s, which is not a file" % (UPPART_ENV, named))
        return named
    home = os.path.join(os.path.expanduser("~"), ".cargo", "bin")
    found = shutil.which("uppart") or shutil.which("uppart", path=home)
    if found:
        return found
    raise RuntimeError(
        "UpPart, which builds Partdown designs, is not installed where this part is built. With Rust: "
        "cargo install --locked --git %s --rev %s uppart. It has to be where PartCAD's Python sandbox runs: "
        "on this machine for 'venv' or 'conda', in the image for 'docker'" % (UPPART_URL, UPPART_REV)
    )


def run(command, warn=True):
    """What UpPart printed; an error with what it said if it failed. Its warnings are passed on if 'warn'."""
    # UpPart prints UTF-8; text mode alone would decode it in the locale's encoding.
    result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", check=False)
    said = result.stderr.strip()
    if result.returncode != 0:
        said = re.sub(r"^error: ", "", said) or result.stdout.strip()
        raise RuntimeError("UpPart: %s" % (said or "exit code %d" % result.returncode))
    for line in said.splitlines() if warn else ():
        if not any(expected in line for expected in EXPECTED_WARNINGS):
            print("UpPart: %s" % line, file=sys.stderr)
    return result.stdout


def settings(parameters):
    """The '--set' arguments 'parameters', the part's, make."""
    arguments = []
    for name, value in parameters.items():
        if name in PARTCAD_PARAMETERS:
            continue
        # A design has numbers only, and Python would let 'True' be one.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(
                "'%s' is %r, and a Partdown parameter is a number: millimetres for a length, degrees for an angle"
                % (name, value)
            )
        arguments += ["--set", "%s=%r" % (name, value)]
    return arguments


def tokens(source):
    """The strings of 'source', and 'source' with its comments and strings blanked, each to its own length."""
    strings = []

    def blank(match):
        if match.group(1) is not None:
            strings.append((match.start(), match.group(1)))
        return " " * len(match.group(0))

    return strings, _TOKEN.sub(blank, source)


def is_assembly(source):
    return re.match(r"\s*partdown\s+2\s+assembly\b", tokens(source)[1]) is not None


def colour(source):
    """The colour 'source' gives the whole part, '[r, g, b, 1.0]', or None.

    A colour given to some of its features ('color plate.top "#aabbcc"') is not
    one: UpPart's STEP file does not say which faces those are.
    """
    strings, code = tokens(source)
    for start, text in strings:
        if re.search(r"\bcolor\s*$", code[:start]) and re.fullmatch(r"#[0-9a-fA-F]{6}", text):
            return [int(text[i : i + 2], 16) for i in (1, 3, 5)] + [1.0]
    return None


def material(source):
    """The material 'source' says the part is of, or None. One a way of making it names ('made by') is not it."""
    strings, code = tokens(source)
    for start, text in strings:
        if re.search(r"(^|[^,\s])\s*\bmaterial\s*$", code[:start]):
            return text
    return None


def siblings(path):
    """The files the design at 'path' may be made from, and those they may be, as names beside it.

    Every string that names such a file, wherever it stands, so that this need
    not know each way a design has of naming one: a string that turns out to be
    a label costs a rebuild when a file of that name appears, and no more. A
    name is listed with the '.txt' form UpPart looks for in its place, whether
    or not either is there: one that appears changes the part.
    """
    directory = os.path.dirname(os.path.abspath(path))
    found, waiting = set(), [path]
    while waiting:
        try:
            with open(waiting.pop(), encoding="utf-8", errors="replace") as f:
                strings, _code = tokens(f.read())
        except OSError:
            continue
        for _start, name in strings:
            if not name.endswith(SIBLINGS) or re.search(r"[/\\:]", name):
                continue
            for spelled in (name, name + ".txt"):
                if spelled in found:
                    continue
                found.add(spelled)
                if name.endswith(SOURCES):
                    waiting.append(os.path.join(directory, spelled))
    return sorted(found - {os.path.basename(path)})


def sections(source, info):
    """What 'pc info' shows of the design: what it is called, is of, and can be set to."""
    said = {"Name": info["name"]}
    if material(source):
        said["Material"] = material(source)
    for parameter in info["parameters"]:
        text = "%g, %g by default" % (parameter["value"], parameter["default"])
        if parameter["range"]:
            text += ", %g to %g" % tuple(parameter["range"])
        # A parameter with no label is labelled with its own name.
        if parameter["label"] and parameter["label"] != parameter["name"]:
            text += " (%s)" % parameter["label"]
        said["Parameter %s" % parameter["name"]] = "%s %s" % (parameter["kind"].lower(), text)
    return {"Partdown": said}


def read_step(path):
    """The one shape in the STEP file at 'path', in millimetres."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader

    reader = STEPControl_Reader()
    if reader.ReadFile(path) != IFSelect_RetDone:
        raise RuntimeError("OpenCASCADE cannot read the STEP file UpPart wrote")
    reader.TransferRoots()
    return reader.OneShape()


def count(shape, kind):
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedMapOfShape

    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, kind, found)
    return found.Extent()


def volume(shape):
    """The volume of 'shape', integrated over its faces."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    properties = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, properties)
    return properties.Mass()


def mesh_volume(shape, deflection):
    """The volume a mesh of 'shape' bounds, no further than 'deflection' from it."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    BRepMesh_IncrementalMesh(shape, deflection, False, 0.1, False)
    total = 0.0
    faces = TopExp_Explorer(shape, TopAbs_FACE)
    while faces.More():
        face = TopoDS.Face_s(faces.Current())
        faces.Next()
        location = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face, location)
        if mesh is None:
            continue
        sign = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0
        for i in range(1, mesh.NbTriangles() + 1):
            corners = [mesh.Node(node).Transformed(location.Transformation()).XYZ() for node in mesh.Triangle(i).Get()]
            total += sign * corners[0].Dot(corners[1].Crossed(corners[2])) / 6.0
    # The part is its faces: nobody asked for this mesh of them.
    BRepTools.Clean_s(shape)
    return total


def check(shape, info):
    """Fail unless 'shape' is what UpPart measured before it wrote it: as many solids, and the volume.

    OpenCASCADE integrates some faces wrongly that it reads and meshes rightly
    -- a modelled thread comes out some percent off -- so what its faces
    integrate to is only believed when it agrees, and a mesh of them decides.
    """
    from OCP.TopAbs import TopAbs_SOLID

    solids = count(shape, TopAbs_SOLID)
    if solids != info["solids"]:
        raise RuntimeError("UpPart wrote %d solids and OpenCASCADE reads %d" % (info["solids"], solids))
    expected = info["volume_mm3"]
    if abs(volume(shape) - expected) <= VOLUME_TOLERANCE * expected:
        return
    found = mesh_volume(shape, 1e-3 * expected ** (1 / 3))
    if abs(found - expected) > MESH_VOLUME_TOLERANCE * expected:
        raise RuntimeError("UpPart wrote %g mm3 of solid and OpenCASCADE reads %g mm3" % (expected, found))


def build(request):
    """The 'output' of the part 'request' asks for."""
    from OCP.TopAbs import TopAbs_FACE

    path = request["path"]
    with open(path, encoding="utf-8") as f:
        source = f.read()
    uppart = executable()
    arguments = settings(request.get("parameters") or {})
    if arguments and is_assembly(source):
        raise ValueError("a Partdown assembly has no parameters to set: %s" % ", ".join(arguments[1::2]))

    # '--' because a file name may begin with a dash; the options come first.
    info = json.loads(run([uppart, "info", "--json"] + arguments + ["--", path], warn=False))  # 'build' says it again
    with tempfile.TemporaryDirectory(prefix="partcad-uppart-") as tmp:
        step = os.path.join(tmp, "part.step")
        run([uppart, "build", "-o", step] + arguments + ["--", path])
        shape = read_step(step)
    check(shape, info)

    output = {"shape": shape, "sections": sections(source, info), "dependencies": siblings(path)}
    rgba = colour(source)
    if rgba:
        output["cmf"] = {"faces": [{"rgba": rgba}] * count(shape, TopAbs_FACE)}
    return output


if __name__ == "__partcad_part__":
    try:
        output = build(request)  # noqa: F821 - injected by the partType wrapper
    except Exception as e:
        output = {"exception": str(e)}
