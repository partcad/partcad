#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Links placed by 'route:' (issue #975, task 4.3: D1, D2, D5, D8, D10-D12).

Every test builds a package of its own and instantiates an assembly of it,
which reads declarations and resolves placements: a routed part is fetched with
its route but not built, so none of this needs a sandbox.

The equivalence tests are the point of D8: an end sits exactly where a plain
part with the same port, placed by the same 'connectPorts' or 'connect', sits.
"""

import asyncio
import json
import logging
import os
import re
import shutil
import textwrap

import pytest

import partcad as pc

CUBE = os.path.join("examples", "produce_part_stl", "cube.stl")
BOLT = os.path.join("examples", "feature_convert_part", "step", "bolt.step")

# Ports follow the unit tests' convention: +Z into the part that declares them.
PACKAGE = """
parts:
  socket:
    type: stl
    path: cube.stl
    ports:
      out: [[0, 0, 10], [1, 0, 0], 180]
      reversed: [[0, 0, 10], [0, 0, 1], 0]
    implements:
      bore:
        top: [[0, 0, 10], [1, 0, 0], 180]
      lonely:
        side: [[10, 5, 5], [0, 1, 0], -90]
  tank:
    type: stl
    path: cube.stl
    ports:
      in: [[0, 0, 10], [1, 0, 0], 180]
  panel:
    type: stl
    path: cube.stl
    ports:
      grommet: [[5, 5, 5], [0, 1, 0], 90]
  clip:
    type: stl
    path: cube.stl
    ports:
      hold: [[5, 5, 5], [0, 1, 0], 90]
  plug:
    type: stl
    path: cube.stl
    ports:
      mating-face: [[0, 0, 0], [0, 0, 1], 0]
      cable-exit: [[5, 5, 10], [1, 0, 0], 180]
  block:
    type: stl
    path: cube.stl
  bolt:
    type: step
    path: bolt.step
  tube:
    type: routed
    diameter: 4
  tube-ported:
    type: routed
    diameter: 4
    ports:
      gland: [[0, 0, -12], [0, 0, 1], 0]
    implements:
      pin:
  stand-in:
    type: stl
    path: cube.stl
    ports:
      e: [[0, 0, 0], [0, 0, 1], 0]
  stand-in-gland:
    type: stl
    path: cube.stl
    ports:
      gland: [[0, 0, -12], [0, 0, 1], 0]
    implements:
      pin:
  cable-script:
    type: build123d
    path: cable.py
    parameters:
      route:
        type: string
        default: ""
interfaces:
  bore:
    ports:
      hole:
{bore}
  lonely:
    ports:
      x:
  pin:
    ports:
      tip:
    mates:
      bore: {{}}
assemblies:
  rig:
    type: assy
    path: rig.assy
"""

SOCKET = "  - part: socket\n    location: [[0, 0, 0], [0, 0, 1], 0]\n"
TANK = "  - part: tank\n    location: [[150, 40, 0], [0, 0, 1], 30]\n"


def _build(tmp_path, links, bore="", folder="pkg"):
    root = tmp_path / folder
    root.mkdir(parents=True, exist_ok=True)
    shutil.copy(CUBE, root / "cube.stl")
    shutil.copy(BOLT, root / "bolt.step")
    (root / "cable.py").write_text("raise SystemExit('not built in these tests')\n")
    (root / "partcad.yaml").write_text(PACKAGE.format(bore=textwrap.indent(bore, "    ")))
    (root / "rig.assy").write_text("links:\n" + links)
    ctx = pc.Context(str(root))
    assembly = ctx._get_assembly(":rig")
    asyncio.run(assembly.do_instantiate())
    return ctx, assembly


def _child(assembly, name):
    return next((child for child in assembly.children if child.name == name), None)


def _close(a, b, tolerance=1e-9):
    assert list(a) == pytest.approx(list(b), abs=tolerance)


def _same_frame(end, location):
    """An end record equals the placement of a part: origin, Z and X."""
    _close(end["origin"], location.translation)
    _close(end["z"], location.rotate_vector((0, 0, 1)))
    _close(end["x"], location.rotate_vector((1, 0, 0)))


def _route_json(ctx, child):
    return json.loads(ctx.routes[child.route["digest"]])


def _route(first, second="{connectPorts: {name: tank, to: in}}", part="tube", name="cable", extra=""):
    return (
        f"  - part: {part}\n    name: {name}\n    route:\n      ends:\n        - {first}\n        - {second}\n{extra}"
    )


# ---- equivalence (D8) -------------------------------------------------------


@pytest.mark.parametrize(
    "routed, stand_in",
    [
        ("{connectPorts: {with: gland, name: socket, to: out}}", "connectPorts: {with: gland, name: socket, to: out}"),
        ("{connect: {with: pin, name: socket, to: bore}}", "connect: {with: pin, name: socket, to: bore}"),
    ],
    ids=["connectPorts", "connect"],
)
def test_an_end_is_where_a_plain_part_with_the_same_port_goes(tmp_path, routed, stand_in):
    links = SOCKET + TANK + _route(routed, part="tube-ported")
    links += f"  - part: stand-in-gland\n    {stand_in}\n"
    _, assembly = _build(tmp_path, links)
    _same_frame(_child(assembly, "cable").route["ends"][0], _child(assembly, "stand-in-gland").location)


def test_an_end_without_with_is_a_port_at_the_origin_and_detects_nothing(tmp_path, caplog):
    links = SOCKET + TANK + _route("{connectPorts: {name: socket, to: out}}")
    links += "  - part: stand-in\n    connectPorts: {with: e, name: socket, to: out}\n"
    with caplog.at_level(logging.DEBUG):
        _, assembly = _build(tmp_path, links)
    cable = _child(assembly, "cable")
    _same_frame(cable.route["ends"][0], _child(assembly, "stand-in").location)
    assert cable.route["ends"][0]["with"] is None
    assert "auto-detection" not in caplog.text


def test_to_naming_a_port_the_target_lacks_lists_its_ports(tmp_path):
    _, assembly = _build(tmp_path, SOCKET + TANK + _route("{connectPorts: {name: socket, to: in}}"))
    assert _child(assembly, "cable") is None
    ((name, problem),) = asyncio.run(assembly.get_connect_problems())
    assert name == "cable"
    assert problem.startswith("end 1: 'socket' has no port 'in' (it has: out, reversed, side-x, top-hole)")


def test_a_target_port_declared_the_other_way_round_sends_the_end_into_the_part(tmp_path):
    links = SOCKET + TANK + _route("{connectPorts: {name: socket, to: reversed}}")
    links += "  - part: stand-in\n    connectPorts: {with: e, name: socket, to: reversed}\n"
    _, assembly = _build(tmp_path, links)
    end = _child(assembly, "cable").route["ends"][0]
    _same_frame(end, _child(assembly, "stand-in").location)
    assert end["z"][2] == pytest.approx(-1.0)  # down, into the socket


@pytest.mark.parametrize("part, has", [("tube", "none"), ("tube-ported", "gland, tip")])
def test_with_naming_a_port_the_part_lacks_lists_its_ports(tmp_path, caplog, part, has):
    links = SOCKET + TANK + _route("{connectPorts: {with: start, name: socket, to: out}}", part=part)
    _, assembly = _build(tmp_path, links)
    assert _child(assembly, "cable") is None
    assert "connects by the port 'start'" in caplog.text
    assert f"(it has: {has})" in caplog.text
    assert "the route is left out" in caplog.text


@pytest.mark.parametrize(
    "bore",
    ["motion: {type: revolute, dof: [turnQ]}", "motion: {type: revolute, limits: {lower: 90, upper: 0}}"],
    ids=["unknown-dof", "backwards-limits"],
)
def test_an_end_reports_what_the_same_connect_reports(tmp_path, bore):
    links = SOCKET + TANK + _route("{connect: {with: pin, name: socket, to: bore}}", part="tube-ported")
    links += "  - part: stand-in-gland\n    connect: {with: pin, name: socket, to: bore}\n"
    _, assembly = _build(tmp_path, links, bore=bore)
    plain = _child(assembly, "stand-in-gland").joint_problems
    assert plain
    assert _child(assembly, "cable").joint_problems == [f"end 1: {problem}" for problem in plain]


def test_a_free_mating_takes_its_default_and_makes_no_joint(tmp_path):
    bore = "motion: {type: revolute, limits: {lower: 0, upper: 90}}"
    links = SOCKET + TANK + _route("{connect: {with: pin, name: socket, to: bore}}", part="tube-ported")
    links += "  - part: stand-in-gland\n    connect: {with: pin, name: socket, to: bore}\n"
    _, assembly = _build(tmp_path, links, bore=bore)
    plain = _child(assembly, "stand-in-gland")
    assert plain.joint is not None
    _same_frame(_child(assembly, "cable").route["ends"][0], plain.location)
    assert all("cable" not in str(getattr(joint, "child", "")) for joint in assembly.joints())
    assert _child(assembly, "cable").joint is None


# ---- the second pass (D2) --------------------------------------------------


def test_an_end_listed_after_the_route_resolves(tmp_path):
    links = SOCKET + _route("{connectPorts: {name: socket, to: out}}") + TANK
    _, assembly = _build(tmp_path, links)
    end = _child(assembly, "cable").route["ends"][1]
    assert (end["name"], end["to"]) == ("tank", "in")


def test_moving_an_end_changes_only_that_end_and_the_route(tmp_path):
    route = _route("{connectPorts: {name: socket, to: out}}")
    _, before = _build(tmp_path, SOCKET + TANK + route, folder="a")
    _, after = _build(tmp_path, SOCKET + TANK.replace("[150, 40, 0]", "[160, 40, 0]") + route, folder="b")
    a, b = _child(before, "cable").route, _child(after, "cable").route
    assert a["ends"][0] == b["ends"][0]
    assert a["ends"][1]["origin"] != b["ends"][1]["origin"]
    assert a["digest"] != b["digest"]


def test_an_unchanged_route_is_the_same_part(tmp_path):
    route = SOCKET + TANK + _route("{connectPorts: {name: socket, to: out}}")
    _, first = _build(tmp_path, route, folder="a")
    _, second = _build(tmp_path, route, folder="b")
    assert _child(first, "cable").route["digest"] == _child(second, "cable").route["digest"]
    assert _child(first, "cable").item.name == _child(second, "cable").item.name


def test_the_routed_child_is_named_by_its_digest(tmp_path):
    _, assembly = _build(tmp_path, SOCKET + TANK + _route("{connectPorts: {name: socket, to: out}}"))
    cable = _child(assembly, "cable")
    assert re.fullmatch(r"tube;route=[0-9a-f]{16}", cable.item.name)
    assert cable.item.name.endswith(cable.route["digest"])
    _close(cable.location.translation, (0, 0, 0))


def test_the_child_keeps_the_route_record(tmp_path):
    _, assembly = _build(tmp_path, SOCKET + TANK + _route("{connectPorts: {name: socket, to: out}}"))
    record = _child(assembly, "cable").route
    assert [end["name"] for end in record["ends"]] == ["socket", "tank"]
    assert record["length"] > 150
    assert record["minRadius"] > 0
    assert "closestApproach" in record


# ---- nothing connects to a route -------------------------------------------


@pytest.mark.parametrize(
    "placement",
    [
        "connectPorts: {name: cable, to: x}",
        "connect: {name: cable}",
        "location: [[0, 0, 0], [0, 0, 1], 0]\n    alsoConnectPorts: {with: e, name: cable, to: x}",
    ],
    ids=["connectPorts", "connect", "alsoConnectPorts"],
)
def test_connecting_to_a_routed_link_is_refused(tmp_path, placement):
    links = SOCKET + TANK + _route("{connectPorts: {name: socket, to: out}}")
    links += f"  - part: stand-in\n    {placement}\n"
    _, assembly = _build(tmp_path, links)
    assert any("which is a routed link" in problem for problem in _child(assembly, "stand-in").joint_problems)


def test_a_route_ending_at_a_routed_link_is_refused(tmp_path, caplog):
    links = SOCKET + TANK + _route("{connectPorts: {name: socket, to: out}}")
    links += _route("{connectPorts: {name: cable}}", name="second")
    _, assembly = _build(tmp_path, links)
    assert _child(assembly, "second") is None
    assert "it is connected to 'cable', which is a routed link" in caplog.text


# ---- through entries (D14) --------------------------------------------------

PANEL = "  - part: panel\n    location: [[60, 0, 40], [0, 0, 1], 0]\n"
CLIP = "  - part: clip\n    location: [[110, 30, 40], [0, 0, 1], 0]\n"


def _knot_points(ctx, child):
    path = _route_json(ctx, child)["path"]
    return [path["points"][index] for index in path["knots"]]


def _index_of(points, point):
    return next(index for index, other in enumerate(points) if other == pytest.approx(list(point), abs=1e-6))


def test_through_entries_are_passed_in_order_along_their_axes(tmp_path):
    through = (
        "      through:\n"
        "        - connectPorts: {name: panel, to: grommet}\n"
        "        - connectPorts: {name: clip, to: hold}\n"
    )
    links = SOCKET + TANK + PANEL + CLIP + _route("{connectPorts: {name: socket, to: out}}", extra=through)
    ctx, assembly = _build(tmp_path, links)
    cable = _child(assembly, "cable")
    grommet, hold = cable.route["through"]
    knots = _knot_points(ctx, cable)
    assert _index_of(knots, grommet["origin"]) < _index_of(knots, hold["origin"])
    # Along the grommet's axis there: the path's tangent at that knot is its Z, either way.
    path = _route_json(ctx, cable)["path"]
    at = path["knots"][_index_of(knots, grommet["origin"])]
    assert abs(sum(a * b for a, b in zip(path["z"][at], grommet["z"]))) == pytest.approx(1.0, abs=1e-6)


def test_a_through_entry_giving_with_is_refused(tmp_path, caplog):
    through = "      through:\n        - connectPorts: {with: e, name: panel, to: grommet}\n"
    links = SOCKET + TANK + PANEL + _route("{connectPorts: {name: socket, to: out}}", extra=through)
    _, assembly = _build(tmp_path, links)
    assert _child(assembly, "cable") is None
    assert "through 1 gives 'with'" in caplog.text


# ---- free ends (D10) --------------------------------------------------------

FREE = "{location: [[300, 0, 40], [0, 0, 1], 0], lead: 5}"


def test_a_free_end_is_its_location(tmp_path):
    from partcad.geom import Location

    _, assembly = _build(tmp_path, SOCKET + _route("{connectPorts: {name: socket, to: out}}", FREE))
    end = _child(assembly, "cable").route["ends"][1]
    assert end["free"] is True
    _same_frame(end, Location([[300, 0, 40], [0, 0, 1], 0]))


def test_moving_the_connected_end_leaves_the_free_end(tmp_path):
    route = _route("{connectPorts: {name: socket, to: out}}", FREE)
    _, before = _build(tmp_path, SOCKET + route, folder="a")
    _, after = _build(tmp_path, SOCKET.replace("[[0, 0, 0]", "[[0, 20, 0]") + route, folder="b")
    a, b = _child(before, "cable").route, _child(after, "cable").route
    assert a["ends"][1] == b["ends"][1]
    assert a["ends"][0] != b["ends"][0]


def test_a_free_end_with_waypoints_and_a_through_entry_passes_them_in_order(tmp_path):
    second = "{location: [[300, 0, 40], [0, 0, 1], 0], lead: 5, via: [[250, 10, 80]]}"
    through = "      through:\n        - connectPorts: {name: panel, to: grommet}\n          via: [[30, 0, 60]]\n"
    links = SOCKET + PANEL + _route("{connectPorts: {name: socket, to: out}}", second, extra=through)
    ctx, assembly = _build(tmp_path, links)
    cable = _child(assembly, "cable")
    knots = _knot_points(ctx, cable)
    order = [
        _index_of(knots, (30, 0, 60)),
        _index_of(knots, cable.route["through"][0]["origin"]),
        _index_of(knots, (250, 10, 80)),
        _index_of(knots, (300, 0, 40)),
    ]
    assert order == sorted(order)


def test_a_route_with_every_end_free_is_refused(tmp_path, caplog):
    _, assembly = _build(tmp_path, SOCKET + _route(FREE.replace("300", "100"), FREE))
    assert _child(assembly, "cable") is None
    assert "at least one end of a route has to be a connection" in caplog.text


# ---- waypoints (D12) --------------------------------------------------------


def test_via_points_are_passed_just_before_the_entry_that_lists_them(tmp_path):
    through = (
        "      through:\n"
        "        - connectPorts: {name: panel, to: grommet}\n"
        "          via: [[20, 0, 50], [40, -5, 60]]\n"
        "        - connectPorts: {name: clip, to: hold}\n"
        "          via: [[80, 10, 70], [100, 20, 70]]\n"
    )
    second = "{connectPorts: {name: tank, to: in}, via: [[140, 60, 60], [150, 50, 40]]}"
    links = SOCKET + TANK + PANEL + CLIP + _route("{connectPorts: {name: socket, to: out}}", second, extra=through)
    ctx, assembly = _build(tmp_path, links)
    cable = _child(assembly, "cable")
    knots = _knot_points(ctx, cable)
    grommet, hold = cable.route["through"]
    expected = [
        (20, 0, 50),
        (40, -5, 60),
        grommet["origin"],
        (80, 10, 70),
        (100, 20, 70),
        hold["origin"],
        (140, 60, 60),
        (150, 50, 40),
    ]
    order = [_index_of(knots, point) for point in expected]
    assert order == sorted(order)


def test_a_route_level_via_is_the_second_end_s(tmp_path):
    first = "{connectPorts: {name: socket, to: out}}"
    on_route = _route(first, extra="      via: [[75, 20, 90]]\n")
    on_end = _route(first, "{connectPorts: {name: tank, to: in}, via: [[75, 20, 90]]}")
    _, a = _build(tmp_path, SOCKET + TANK + on_route, folder="a")
    _, b = _build(tmp_path, SOCKET + TANK + on_end, folder="b")
    assert _child(a, "cable").route["digest"] == _child(b, "cable").route["digest"]


@pytest.mark.parametrize(
    "first, second, extra, says",
    [
        ("{connectPorts: {name: socket, to: out}, via: [[0, 0, 50]]}", None, "", "the first end gives no 'via'"),
        (
            "{connectPorts: {name: socket, to: out}}",
            None,
            "      via: [[0, 0, 50]]\n      through:\n        - connectPorts: {name: panel, to: grommet}\n",
            "with 'through', give 'via' on the entries",
        ),
        (
            "{connectPorts: {name: socket, to: out}}",
            "{connectPorts: {name: tank, to: in}, via: [[75, 20, 90]]}",
            "      via: [[75, 20, 60]]\n",
            "not both",
        ),
    ],
    ids=["first-end", "route-and-through", "route-and-second-end"],
)
def test_a_misplaced_via_is_refused(tmp_path, caplog, first, second, extra, says):
    route = _route(first, extra=extra) if second is None else _route(first, second, extra=extra)
    _, assembly = _build(tmp_path, SOCKET + TANK + PANEL + route)
    assert _child(assembly, "cable") is None
    assert says in caplog.text


# ---- what may be routed -----------------------------------------------------


def test_a_script_part_that_declares_route_is_connected_by_the_end_frame_origin(tmp_path):
    links = SOCKET + TANK + _route("{connectPorts: {name: socket, to: out}}", part="cable-script")
    links += "  - part: stand-in\n    connectPorts: {with: e, name: socket, to: out}\n"
    _, assembly = _build(tmp_path, links)
    cable = _child(assembly, "cable")
    _same_frame(cable.route["ends"][0], _child(assembly, "stand-in").location)
    assert re.fullmatch(r"cable-script;route=[0-9a-f]{16}", cable.item.name)


@pytest.mark.parametrize("part, kind", [("block", "stl"), ("bolt", "step")])
def test_a_part_of_fixed_shape_is_not_routed(tmp_path, caplog, part, kind):
    _, assembly = _build(tmp_path, SOCKET + TANK + _route("{connectPorts: {name: socket, to: out}}", part=part))
    assert _child(assembly, "cable") is None
    assert "whose shape a route cannot set" in caplog.text
    ((name, problem),) = asyncio.run(assembly.get_connect_problems())
    assert name == "cable"
    assert problem.startswith(f"'{part}' is a part of type '{kind}', whose shape a route cannot set")


# ---- connectors (D11) -------------------------------------------------------


@pytest.mark.parametrize("plug_first", [True, False], ids=["plug-before", "plug-after"])
def test_a_route_ending_at_a_plug_starts_at_its_cable_exit(tmp_path, plug_first):
    from partcad.interface import port_location

    plug = "  - part: plug\n    connectPorts: {with: mating-face, name: socket, to: out}\n"
    route = _route("{connectPorts: {name: plug, to: cable-exit}}")
    links = SOCKET + TANK + (plug + route if plug_first else route + plug)
    _, assembly = _build(tmp_path, links)
    placed = _child(assembly, "plug")
    exit_port = placed.location * port_location(placed.item.with_ports.get_ports()["cable-exit"])
    _close(_child(assembly, "cable").route["ends"][0]["origin"], exit_port.translation, 1e-9)


def test_an_offset_port_adds_nothing_between_the_port_and_the_end_face(tmp_path):
    from partcad.interface import port_location

    links = SOCKET + TANK + _route("{connectPorts: {with: gland, name: socket, to: out}}", part="tube-ported")
    _, assembly = _build(tmp_path, links)
    socket = _child(assembly, "socket")
    out = socket.location * port_location(socket.item.with_ports.get_ports()["out"])
    origin = _child(assembly, "cable").route["ends"][0]["origin"]
    assert sum((a - b) ** 2 for a, b in zip(origin, out.translation)) ** 0.5 == pytest.approx(12.0)


def test_a_route_straight_to_a_port_builds_without_a_warning(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        _, assembly = _build(tmp_path, SOCKET + TANK + _route("{connectPorts: {name: socket, to: out}}"))
    assert _child(assembly, "cable") is not None
    assert [record for record in caplog.records if record.levelno >= logging.WARNING] == []


# ---- refusals reach the connect check (task 4.4, D9) --------------------------

S_OUT = "{connectPorts: {name: socket, to: out}}"
THROUGH_GROMMET = "      through:\n        - connectPorts: {name: panel, to: grommet}\n"

# Each pre-sweep refusal of D9 (the cases of task 2.3), made by an ASSY route:
# (second end, route extra, what the problem says). The socket's 'out' port is
# at (0, 0, 10), facing +Z; the panel's grommet at (65, 5, 45), along X.
REFUSED = {
    "via-on-an-end": (
        "{connectPorts: {name: tank, to: in}, via: [[0, 0, 10]]}",
        "",
        "end 1 and via point 1 of end 2 are at the same point at (0.000, 0.000, 10.000)",
    ),
    "ends-at-one-point": (
        "{location: [[0, 0, 10], [1, 0, 0], 90]}",
        "",
        "end 1 and end 2 are at the same point at (0.000, 0.000, 10.000)",
    ),
    "bend-tighter-than-the-tube": (
        "{connectPorts: {name: tank, to: in}, via: [[0.3, 0, 10.4]]}",
        "",
        "tighter than the profile's radius of 2.000 mm",
    ),
    "path-crosses-itself": (
        "{location: [[-150, 2, 80], [0, 1, 0], 90], via: [[0, 0, 160], [80, 0, 160], [80, 2, 80]]}",
        "",
        "less than the profile's diameter of 4.000 mm",
    ),
    "through-direction-undecided": (
        "{location: [[0, 100, 10], [0, 0, 1], 0]}",
        THROUGH_GROMMET,
        "the knots before and after through 1 lie level along its axis",
    ),
}


@pytest.mark.parametrize("second, extra, says", REFUSED.values(), ids=REFUSED.keys())
def test_a_refused_route_is_left_out_and_is_a_connect_problem(tmp_path, caplog, second, extra, says):
    _, assembly = _build(tmp_path, SOCKET + TANK + PANEL + _route(S_OUT, second, extra=extra))
    assert _child(assembly, "cable") is None
    assert says in caplog.text and "the route is left out" in caplog.text
    problems = asyncio.run(assembly.get_connect_problems())
    assert [name for name, _ in problems] == ["cable"]
    assert says in problems[0][1]


def test_each_refusal_of_one_route_is_a_problem_of_its_own(tmp_path):
    hairpin = _route(
        "{connectPorts: {name: socket, to: out}, lead: 100}", "{location: [[3, 0, 10], [0, 0, 1], 0], lead: 100}"
    )
    _, assembly = _build(tmp_path, SOCKET + hairpin)
    problems = [problem for _, problem in asyncio.run(assembly.get_connect_problems())]
    assert len(problems) == 2
    assert "tighter than the profile's radius" in problems[0]
    assert "less than the profile's diameter" in problems[1]


def test_a_route_refused_in_an_embedded_list_is_reported_by_the_assembly(tmp_path, caplog):
    inner = textwrap.indent(SOCKET + TANK + _route(S_OUT, REFUSED["via-on-an-end"][0]), "    ")
    _, assembly = _build(tmp_path, "  - name: harness\n    links:\n" + inner)
    harness = _child(assembly, "harness").item
    assert _child(harness, "cable") is None
    problems = asyncio.run(assembly.get_connect_problems())
    assert [name for name, _ in problems] == ["cable"]
    assert "are at the same point" in problems[0][1]


def test_the_connect_check_fails_an_assembly_with_a_refused_route(tmp_path):
    from partcad.qual.basic.connect import ConnectTest

    good_ctx, good = _build(tmp_path, SOCKET + TANK + _route(S_OUT), folder="good")
    bad_ctx, bad = _build(tmp_path, SOCKET + TANK + _route(S_OUT, REFUSED["via-on-an-end"][0]), folder="bad")
    test = ConnectTest()
    assert asyncio.run(test.test([], good_ctx, good)) == test.TEST_PASSED
    assert asyncio.run(test.test([], bad_ctx, bad)) == test.TEST_FAILED
