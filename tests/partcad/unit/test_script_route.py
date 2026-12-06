#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A script part that takes a route (issue #975, task 4.5, D5, D9).

A build123d part declares 'route: {type: string}'. Placed by an assembly's
'route:', it is given the route's digest, and its script runs with the JSON the
digest was registered with. These tests build in the sandbox.
"""

import asyncio
import json
import math
import os
import shutil
import sys
import textwrap

import pytest
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import GeomAbs_SurfaceType
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

import partcad as pc
from partcad import shape_envelope
from partcad.route_path import EndFrame, canonical_json

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import ocp_serialize  # noqa: E402

CUBE = os.path.join("examples", "produce_part_stl", "cube.stl")

PACKAGE = """
parts:
  socket:
    type: stl
    path: cube.stl
    ports:
      out: [[0, 0, 10], [1, 0, 0], 180]
  tank:
    type: stl
    path: cube.stl
    ports:
      in: [[0, 0, 10], [1, 0, 0], 180]
  cable:
    type: build123d
    path: cable.py
    parameters:
      route:
        type: string
        default: ""
      radius:
        type: float
        default: 1.0
      pieces:
        type: int
        default: 1
assemblies:
  rig:
    type: assy
    path: rig.assy
"""

# Sweeps a circle along the sampled path, through the knots and every tenth
# sample, square to the path at its start. Refuses a JSON whose ends lack a
# field, and leaves a mark that it ran. 'pieces: 2' adds a second, separate copy.
SCRIPT = """
import json
from pathlib import Path

from build123d import Circle, Location, Plane, Spline, Vector, sweep

route: str = ""
radius: float = 1.0
pieces: int = 1

Path("ran.txt").write_text("ran")
document = json.loads(route)
for end in document["ends"]:
    missing = {"origin", "z", "x", "lead"} - set(end)
    assert not missing, "an end lacks %s" % sorted(missing)
samples = document["path"]["points"]
keep = sorted(set(document["path"]["knots"]) | set(range(0, len(samples), 10)) | {len(samples) - 1})
spine = Spline(*[Vector(*samples[i]) for i in keep])
profile = Plane(origin=spine @ 0, z_dir=spine % 0) * Circle(radius)
cable = sweep(profile, path=spine)
show_object(cable)
if pieces == 2:
    show_object(cable.moved(Location((500, 0, 0))))
"""

SOCKET = "  - part: socket\n    location: [[0, 0, 0], [0, 0, 1], 0]\n"
TANK = "  - part: tank\n    location: [[150, 40, 0], [0, 0, 1], 30]\n"


def _route(second="{connectPorts: {name: tank, to: in}}", params=""):
    return (
        f"  - part: cable\n    name: cable\n{params}    route:\n      ends:\n"
        f"        - {{connectPorts: {{name: socket, to: out}}}}\n        - {second}\n"
    )


def _context(tmp_path, links=None):
    links = SOCKET + TANK + _route() if links is None else links
    shutil.copy(CUBE, tmp_path / "cube.stl")
    (tmp_path / "cable.py").write_text(textwrap.dedent(SCRIPT))
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    (tmp_path / "rig.assy").write_text("links:\n" + links)
    return pc.Context(str(tmp_path))


def _placed(ctx):
    assembly = ctx._get_assembly(":rig")
    asyncio.run(assembly.do_instantiate())
    return assembly, next((child for child in assembly.children if child.name == "cable"), None)


def _end_faces(shape):
    """The centroid of each planar face: a swept circle's two end caps."""
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face_s(explorer.Current())
        if BRepAdaptor_Surface(face).GetType() == GeomAbs_SurfaceType.GeomAbs_Plane:
            props = GProp_GProps()
            BRepGProp.SurfaceProperties_s(face, props)
            centre = props.CentreOfMass()
            yield centre.X(), centre.Y(), centre.Z()
        explorer.Next()


def test_a_script_gets_the_route_json_and_its_solid_runs_between_the_end_origins(tmp_path):
    ctx = _context(tmp_path)
    _, cable = _placed(ctx)
    assert cable is not None
    document = json.loads(ctx.routes[cable.route["digest"]])
    for end in document["ends"]:
        assert {"origin", "z", "x", "lead"} <= set(end)

    wrapped = asyncio.run(cable.item.get_wrapped(ctx))
    assert wrapped is not None, cable.item.errors
    shape = ocp_serialize.shape_from_brep(shape_envelope.brep_plain(wrapped["brep"]))
    caps = list(_end_faces(shape))
    for end in cable.route["ends"]:
        assert min(math.dist(cap, end["origin"]) for cap in caps) == pytest.approx(0.0, abs=1e-3)


def test_a_script_that_makes_two_solids_is_refused_after_it_runs(tmp_path):
    ctx = _context(tmp_path, SOCKET + TANK + _route(params="    params: {pieces: 2}\n"))
    _, cable = _placed(ctx)
    assert asyncio.run(cable.item.get_wrapped(ctx)) is None
    assert (tmp_path / "ran.txt").exists()
    assert any("the script made 2 solids, not one" in error for error in cable.item.errors), cable.item.errors


def test_a_tight_bend_is_not_refused_for_a_script_part(tmp_path):
    """The script's profile is unknown before it runs: only what needs none is checked (D9)."""
    second = "{connectPorts: {name: tank, to: in}, via: [[0.3, 0, 10.4]]}"
    ctx = _context(tmp_path, SOCKET + TANK + _route(second, params="    params: {radius: 0.05}\n"))
    _, cable = _placed(ctx)
    assert cable is not None
    assert cable.route["minRadius"] < 1.0
    assert asyncio.run(cable.item.get_wrapped(ctx)) is not None, cable.item.errors


def _via_on_an_end():
    document = json.loads(canonical_json([EndFrame((0, 0, 0), (0, 0, 1)), (0, 0, 10), EndFrame((50, 0, 0), (0, 0, 1))]))
    document["ends"][1]["via"] = [[0, 0, 0.0004]]
    return document


def _through_reached_level():
    """Knots before and after the entry level along its axis: (100, 0, 100), (-100, 0, 100), axis Z."""
    stops = [EndFrame((100, 0, 100), (0, 0, 1)), EndFrame((0, 0, 0), (1, 0, 0)), EndFrame((-100, 0, 100), (0, 0, 1))]
    document = json.loads(canonical_json(stops))
    document["through"][0]["z"], document["through"][0]["x"] = [0, 0, 1], [1, 0, 0]
    return document


# Written as a valid route's JSON and edited: one that cannot be built cannot be sampled.
@pytest.mark.parametrize(
    "document, says",
    [(_via_on_an_end(), "are at the same point"), (_through_reached_level(), "lie level along its axis")],
    ids=["via-on-an-end", "through-direction-undecided"],
)
def test_a_route_that_cannot_be_built_is_refused_before_the_script_runs(tmp_path, document, says):
    ctx = _context(tmp_path)
    cable = ctx.get_part(":cable", {"route": json.dumps(document, sort_keys=True)})
    assert asyncio.run(cable.get_wrapped(ctx)) is None
    assert any(says in error for error in cable.errors), cable.errors
    assert not (tmp_path / "ran.txt").exists()


def test_a_digest_this_build_has_not_registered_says_where_the_route_comes_from(tmp_path):
    ctx = _context(tmp_path)
    cable = ctx.get_part(":cable", {"route": "0123456789abcdef"})
    assert asyncio.run(cable.get_wrapped(ctx)) is None
    assert any("build that assembly instead" in error for error in cable.errors), cable.errors
    assert not (tmp_path / "ran.txt").exists()
