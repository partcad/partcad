#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Routes in the interference check: their ends and 'through' entries are joints (issue #975, task 5.3, D13).

Each test builds a small package and runs the 'interference' check on it, which
builds the routed parts and measures in the sandbox. Ports and locations are
written as [origin, rotation axis, angle]: rotated half a turn about X, a port's
+Z points down. A cable leaves an end against the port's +Z, which points into
the part joined there.

The cases where a script cable's own shape decides the region (a bulge, a loop,
a hollow cable) are in 'test_route_joint.py', on solids made there.
"""

import asyncio

import pytest

import partcad as pc
from partcad.qual.topology.interference import InterferenceTest

PACKAGE = """
parts:
  barb:
    type: basic
    cylinder: {radius: 2.25, height: 20}
    ports:
      socket: [[0, 0, 4], [1, 0, 0], 180]
  manifold:
    type: basic
    cuboid: [40, 10, 10]
    ports:
      outlet: [[-15, 0, 0], [1, 0, 0], 180]
  panel:
    type: basic
    cuboid: [120, 60, 4]
    ports:
      grommet: [[0, 0, 0], [0, 0, 1], 0]
  wall:
    type: basic
    cuboid: [10, 10, 20]
  socket:
    type: basic
    cuboid: [10, 10, 10]
    ports:
      out: [[0, 0, 5], [1, 0, 0], 180]
  hose:
    type: routed
    diameter: 6
    innerDiameter: 4
  cable:
    type: routed
    diameter: 4
  wire:
    type: routed
    diameter: 2
assemblies:
  rig:
    type: assy
    path: rig.assy
"""

# The hose's other end, free above the barb: arriving from below.
FREE_ABOVE = "        - location: [[40, 0, 60], [1, 0, 0], 180]\n"

# A block below the origin, its port at (0, 0, 0): a cable leaves it straight up.
SOCKET = "  - part: socket\n    location: [[0, 0, -5], [0, 0, 1], 0]\n"
FROM_SOCKET = "        - connectPorts: {name: socket, to: out}\n"


def _check(tmp_path, links):
    """(passed, the failures said) of the interference check on an assembly of 'links'."""
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    (tmp_path / "rig.assy").write_text("links:\n" + links)
    ctx = pc.Context(str(tmp_path))
    assembly = ctx._get_assembly(":rig")
    test = InterferenceTest()
    failures = []
    test.failed = lambda shape, message: failures.append(message) or False
    passed = asyncio.run(test.test([], ctx, assembly, {}))
    assert not assembly.left_out, assembly.left_out
    return passed, failures


def _hose_on_barb(how):
    return (
        "  - part: barb\n    location: [[0, 0, 0], [0, 0, 1], 0]\n"
        "  - part: hose\n    name: hose\n    route:\n      ends:\n"
        f"        - connectPorts: {{name: barb, to: socket{how}}}\n" + FREE_ABOVE
    )


def test_a_hose_pushed_over_a_barb_it_snaps_onto_passes(tmp_path):
    """The barb is 6 mm into the hose, on the hose's side of its end face (+Z): within the push."""
    assert _check(tmp_path, _hose_on_barb(", how: {snapIn: true, pushDistance: 8}")) == (True, [])


def test_the_same_hose_on_a_joint_that_declares_no_overlap_fails(tmp_path):
    passed, failures = _check(tmp_path, _hose_on_barb(""))
    assert not passed
    assert len(failures) == 1 and failures[0].startswith("'barb' and 'hose' share")


def test_a_barb_deeper_than_the_push_fails_beyond_the_joint(tmp_path):
    passed, failures = _check(tmp_path, _hose_on_barb(", how: {snapIn: true, pushDistance: 3}"))
    assert not passed
    assert len(failures) == 1
    assert failures[0].startswith("'barb' and 'hose' share") and "beyond the joint between them" in failures[0]


def test_a_cable_resting_against_a_surface_passes(tmp_path):
    """Straight up from the socket; the wall's face is at x = 2, on the cable's surface."""
    links = (
        "  - part: wall\n    location: [[7, 0, 30], [0, 0, 1], 0]\n"
        + SOCKET
        + "  - part: cable\n    name: cable\n    route:\n      ends:\n"
        + FROM_SOCKET
        + "        - location: [[0, 0, 60], [1, 0, 0], 180]\n"
    )
    assert _check(tmp_path, links) == (True, [])


def test_a_hose_on_a_manifold_s_barb_that_runs_back_through_the_manifold_fails_there(tmp_path):
    """The allowance is the joint's region, not the pair: the hose leaves the
    outlet at x = -15 and passes down through the manifold again at x = 15."""
    links = (
        "  - part: manifold\n    location: [[0, 0, 0], [0, 0, 1], 0]\n"
        "  - part: hose\n    name: hose\n    route:\n      ends:\n"
        "        - connectPorts: {name: manifold, to: outlet, how: {snapIn: true, pushDistance: 8}}\n"
        "        - location: [[15, 0, -40], [0, 0, 1], 0]\n"
        "      via: [[-15, 0, 30], [0, 0, 45], [15, 0, 30]]\n"
    )
    passed, failures = _check(tmp_path, links)
    assert not passed
    assert len(failures) == 1
    message = failures[0]
    assert message.startswith("'hose' and 'manifold' share") or message.startswith("'manifold' and 'hose' share")
    at = [float(c) for c in message.rsplit(" at (", 1)[1].rstrip(")").split(", ")]
    assert at[0] == pytest.approx(15, abs=3) and abs(at[2]) <= 5


def _through_panel(entry_how, second_via="", grommet_via="", part="cable", top=80):
    """A cable from the socket at (0, 0, 0) up through a 4 mm panel at z = 40, to (0, 0, 'top')."""
    return (
        "  - part: panel\n    location: [[0, 0, 40], [0, 0, 1], 0]\n"
        + SOCKET
        + f"  - part: {part}\n    name: cable\n    route:\n      ends:\n"
        + FROM_SOCKET
        + f"        - location: [[0, 0, {top}], [1, 0, 0], 180]\n{second_via}"
        "      through:\n"
        f"        - connectPorts: {{name: panel, to: grommet{entry_how}}}\n{grommet_via}"
    )


GRIPPED = ", how: {snapIn: true, pushDistance: 3}"


def test_a_cable_gripped_by_a_grommet_on_both_sides_of_the_port_passes(tmp_path):
    """The panel holds the cable over its 4 mm: 2 mm either side, within the 3 mm the joint declares."""
    assert _check(tmp_path, _through_panel(GRIPPED)) == (True, [])


def test_a_grip_beyond_the_joint_s_depth_fails(tmp_path):
    passed, failures = _check(tmp_path, _through_panel(", how: {snapIn: true, pushDistance: 1}"))
    assert not passed
    assert len(failures) == 1 and "beyond the joint between them" in failures[0]


# A thin wire, which can turn back on itself where a point sends it, with a
# point above the panel on its way to the top and one below it, at (40, 0, 15).
ABOVE, BELOW = "[0, 0, 70]", "[40, 0, 15]"


def test_a_via_point_on_the_grommet_s_stretch_passes(tmp_path):
    """Listed on the grommet, the low point is on the way to it, below the panel."""
    links = _through_panel(
        GRIPPED,
        second_via=f"          via: [{ABOVE}]\n",
        grommet_via=f"          via: [{BELOW}]\n",
        part="wire",
        top=100,
    )
    assert _check(tmp_path, links) == (True, [])


def test_the_same_via_point_on_the_second_end_sends_the_cable_back_through_the_panel(tmp_path):
    """Listed on the second end, it is visited after the grommet: down through the panel and back up."""
    links = _through_panel(GRIPPED, second_via=f"          via: [{BELOW}, {ABOVE}]\n", part="wire", top=100)
    passed, failures = _check(tmp_path, links)
    assert not passed
    assert failures, failures
    for failure in failures:
        assert "'cable'" in failure and "'panel'" in failure and "beyond the joint between them" in failure
