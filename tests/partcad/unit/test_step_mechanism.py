#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The mechanism a STEP file states, laid out as PartCAD's joints: 'partcad.step_mechanism'.

'pc import assembly' writes the layout into the package and a 'type: step'
assembly builds it into its tree, so the two have to come out as one mechanism
-- and as the one the file states: every freedom's kind, axis, range and value,
whichever way round a pair is joined. That is what an exporter needs to write
the joint a simulator moves: the URDF exporter and the MJCF and SDFormat ones
the simulation plugins carry all read a joint through 'wrappers/kinematics.py',
so these tests hold the joints to what it makes of them as well.
"""

import math
import os
import random
import sys

import pytest

import partcad as pc
from partcad import step_mechanism
from partcad.actions.assembly.import_mechanism import plan
from partcad.geom import Location
from partcad.joint import Joint
from partcad.step_mechanism import Freedom
from partcad.step_mechanism import Joint as LaidJoint
from partcad.step_mechanism import Weld, decompose, layout, motion

from .test_import_mechanism import (
    IDENTITY,
    TILTED,
    assert_as_drawn,
    assert_same,
    link,
    mechanism,
    move,
    moved,
    pair,
    part,
    placed,
    tree,
    turn,
)

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
sys.path.append(os.path.join(os.path.dirname(pc.__file__), "builtin", "export"))
import export_urdf  # noqa: E402
import kinematics  # noqa: E402
import urdf_common  # noqa: E402

PRECISION = 9


# -- the values a joint is drawn at --------------------------------------------


@pytest.mark.parametrize(
    "order",
    [
        ["turnZ"],
        ["moveX"],
        ["turnZ", "moveZ"],
        ["turnZ", "turnX"],
        ["turnX", "turnY", "turnZ"],
        ["turnZ", "turnY", "turnX"],
        ["moveX", "moveY", "turnZ"],
        ["turnZ", "moveY", "moveX"],
        ["moveX", "moveY", "moveZ", "turnX", "turnY", "turnZ"],
        ["turnZ", "turnY", "turnX", "moveZ", "moveY", "moveX"],
    ],
)
def test_the_values_are_worked_out_from_the_placement_they_make(order):
    """Whatever the order, the values the freedoms are drawn at come back: turns first, then the moves."""
    generator = random.Random(order[0] + str(len(order)))
    freedoms = [Freedom(name) for name in order]
    for _ in range(50):
        values = [
            generator.uniform(-80.0, 80.0) if freedom.kind == "turn" else generator.uniform(-50.0, 50.0)
            for freedom in freedoms
        ]
        assert decompose(motion(freedoms, values), freedoms) == pytest.approx(values, abs=1e-9)


def test_a_screws_move_follows_its_turn():
    freedoms = [Freedom("turnZ"), Freedom("moveZ", follows=0, ratio=2.0 / 360.0)]
    assert decompose(motion(freedoms, [90.0, 0.5]), freedoms) == pytest.approx([90.0, 0.5])


# -- one joint of several freedoms, each bounded --------------------------------


def ranged_pair(kind, ranges, values, reverse=False, axis=(0.0, 0.0, 1.0)):
    """'base' and 'arm' joined by a pair of 'kind' whose freedoms are bounded one by one, drawn at 'values'.

    'ranges' and 'values' are by freedom, in the order Part 105 states the
    pair's freedoms in: the second frame is the first moved through them.
    """
    order = step_mechanism.stated(kind)
    drawn = moved(TILTED, *[_motion(name, values[name]) for name in order])
    # Stated from the arm when 'reverse': the base, the ground, is the pair's
    # second link, and its frame is the arm's moved through the pair.
    ends = ("arm", "base") if reverse else ("base", "arm")
    stated = pair("hinge", *ends, kind, TILTED, drawn, axis=axis)
    stated["ranges"] = {name: list(bound) for name, bound in ranges.items()}
    return tree(part("base", 10), part("arm", 11)), mechanism([link("base", 10), link("arm", 11)], [stated])


def _motion(name, value):
    axis = step_mechanism.AXES[name[-1]]
    if name.startswith("turn"):
        return [[0.0, 0.0, 0.0], list(axis), value]
    return [[a * value for a in axis], [0.0, 0.0, 1.0], 0.0]


CASES = {
    # Yaw, pitch and roll, as Part 105 bounds a spherical pair: no ball can
    # keep a range on any one of its turns, so it is three turns in that order.
    "ball": (
        {"turnZ": (-40.0, 40.0), "turnY": (-20.0, 30.0), "turnX": (-10.0, 10.0)},
        {"turnZ": 25.0, "turnY": -12.0, "turnX": 4.0},
    ),
    "planar": (
        {"moveX": (0.0, 50.0), "moveY": (-5.0, 5.0), "turnZ": (-90.0, 90.0)},
        {"moveX": 20.0, "moveY": -3.0, "turnZ": 35.0},
    ),
    "cylindrical": ({"turnZ": (-30.0, 30.0), "moveZ": (0.0, 10.0)}, {"turnZ": 12.0, "moveZ": 4.0}),
    "universal": ({"turnZ": (-45.0, 45.0), "turnX": (-30.0, 20.0)}, {"turnZ": 15.0, "turnX": -25.0}),
    "floating": (
        {"moveX": (-1.0, 1.0), "moveY": (-2.0, 2.0), "moveZ": (0.0, 9.0)},
        {"moveX": 0.5, "moveY": -1.5, "moveZ": 3.0, "turnX": 10.0, "turnY": -20.0, "turnZ": 30.0},
    ),
}


def expected(kind, reverse):
    """Each freedom's (lower, upper, value) as the joint has it: the file's, or negated when joined the other way."""
    ranges, values = CASES[kind]
    swap = {"turnX": "turnZ", "turnZ": "turnX"} if kind == "universal" and reverse else {}
    result = {}
    for name, value in values.items():
        lower, upper = ranges.get(name, (None, None))
        if reverse:
            lower, upper, value = (None if upper is None else -upper), (None if lower is None else -lower), -value
        result[swap.get(name, name)] = (lower, upper, value)
    return result


def assert_freedoms(got, want, tolerance=1e-9):
    """Two {freedom: (lower, upper, value)}, the same to 'tolerance'; None only where the other is None."""
    assert set(got) == set(want), (got, want)
    for name, values in want.items():
        for one, other in zip(got[name], values):
            assert (one is None) == (other is None), (name, got[name], values)
            if one is not None:
                assert one == pytest.approx(other, abs=tolerance), (name, got[name], values)


def steps_of(free_steps):
    return {
        source["parameter"]: (step.lower, step.upper, step.value) for step in free_steps for source in step.source[:1]
    }


@pytest.mark.parametrize("reverse", [False, True], ids=["forward", "reversed"])
@pytest.mark.parametrize("kind", sorted(CASES))
def test_a_joint_of_several_freedoms_keeps_each_ones_range(tmp_path, kind, reverse):
    """Each freedom's range and value, as stated, in both the imported '.assy' and a 'type: step' tree."""
    ranges, values = CASES[kind]
    root, stated = ranged_pair(kind, ranges, values, reverse=reverse)
    laid = layout(root, stated)
    assert laid.warnings == []
    (joint,) = laid.joints
    assert (joint.parent, joint.child, joint.kind) == ("base", "arm", kind)
    want = expected(kind, reverse)
    got = {freedom.name: (freedom.lower, freedom.upper, freedom.value) for freedom in joint.freedoms}
    assert_freedoms(got, want)

    # 'type: step': the steps from the base's node to the arm's, both where
    # the file draws them -- so the steps at their values are nothing at all.
    record = step_mechanism.envelope(joint)
    built = Joint.from_envelope(record)
    assert_as_drawn(built.composition.location(), tolerance=1e-5)
    assert_freedoms(steps_of(built.free_steps()), want)

    # 'pc import assembly': the same freedoms, through PartCAD's own
    # connection solver, and the arm placed as drawn.
    result = plan(root, stated, "robot", precision=PRECISION)
    locations, _ = placed(tmp_path, result)
    # To 1e-5: a rotation this close to none reads back as an angle no nearer
    # nought than about 2e-6 degrees, an arc cosine of nearly one.
    assert_as_drawn(locations["arm"], tolerance=1e-5)
    imported = _joint_of(tmp_path)
    assert_freedoms(steps_of(imported.free_steps()), want, tolerance=1e-6)

    # What every exporter makes of either: the kind it writes, the same
    # placement at the values the file draws, and every freedom with its range
    # and its value -- what MJCF writes as a hinge's or a slide's 'range' and
    # 'ref' (a composite as a chain of them, each its own range), and SDFormat
    # and URDF as an axis's limits.
    for steps, tolerance in ((record["steps"], 1e-9), (imported.to_envelope()["steps"], 1e-6)):
        classified = kinematics.classify(steps)
        assert classified.kind == (kinematics.COMPOSITE if kind == "ball" else kind)
        assert_same(urdf_common.to_packed(classified.location()), IDENTITY, tolerance=1e-5)
        assert_freedoms(steps_of(classified.freedoms), want, tolerance=tolerance)


def _joint_of(root):
    """The one joint of the assembly 'placed()' wrote under 'root'."""
    import asyncio

    from partcad.context import Context

    assembly = Context(str(root)).get_assembly("robot/robot")
    asyncio.run(assembly.do_instantiate())
    (joint,) = [joint for _, joint in assembly.joints()]
    return joint


def test_a_ranged_ball_is_three_turns_in_the_order_the_file_bounds_them():
    ranges, values = CASES["ball"]
    root, stated = ranged_pair("ball", ranges, values)
    result = plan(root, stated, "robot", precision=PRECISION)
    connect = next(node for node in result.nodes if node["name"] == "arm")["connect"]
    # No 'type: ball', which bounds a ball by one angle only.
    assert connect["motion"] == {"dof": ["turnZ", "turnY", "turnX"]}
    assert connect["with"] == "robot/pairs/hinge"
    parameters = result.interfaces["robot/pairs/hinge"]["parameters"]
    assert parameters["turnY"] == {"min": -20.0, "max": 30.0, "default": -12.0}
    assert connect["withParams"] == pytest.approx(values)


def test_a_ball_starts_at_the_turns_in_its_ranges():
    """Drawn at (170, 20, 170), which (-10, 160, -10) places alike: the pitch is bounded to [0, 40], so it is the first."""
    ranges = {"turnZ": (-180.0, 180.0), "turnY": (0.0, 40.0), "turnX": (-180.0, 180.0)}
    values = {"turnZ": 170.0, "turnY": 20.0, "turnX": 170.0}
    root, stated = ranged_pair("ball", ranges, values)
    laid = layout(root, stated)
    assert laid.warnings == []
    (joint,) = laid.joints
    got = {freedom.name: (freedom.lower, freedom.upper, freedom.value) for freedom in joint.freedoms}
    assert_freedoms(got, {name: (*ranges[name], values[name]) for name in values}, tolerance=1e-6)


def test_an_unbounded_joint_says_its_kind_and_starts_where_it_is_drawn():
    """With no range to keep, the freedoms are the ones the kind implies, in its order: 'type:' says them all."""
    values = {"turnZ": 25.0, "turnY": -12.0, "turnX": 4.0}
    root, stated = ranged_pair("ball", {}, values)
    (joint,) = layout(root, stated).joints
    assert [freedom.name for freedom in joint.freedoms] == ["turnX", "turnY", "turnZ"]
    assert joint.implied
    result = plan(root, stated, "robot", precision=PRECISION)
    connect = next(node for node in result.nodes if node["name"] == "arm")["connect"]
    assert connect["motion"] == {"type": "ball"}
    assert connect["with"] == "robot/pair-plug"
    # The same rotation, in the order the ball turns.
    assert_same(motion(joint.freedoms), moved(IDENTITY, *[_motion(name, values[name]) for name in values]))


# -- links no pair leads to -----------------------------------------------------


def bracket_on_an_arm():
    """An arm on a base, carrying a bracket - a sub-assembly with a mechanism of its own, whose bolt slides."""
    bracket = {
        "type": "assembly",
        "name": "bracket",
        "occurrence": 20,
        "links": [part("plate", 21), part("bolt", 22)],
    }
    root = tree(part("base", 10), part("arm", 11), bracket)
    stated = mechanism(
        [link("base", 10), link("arm", 11), link("holder", 21), link("bolt", 22)],
        [
            pair("hinge", "base", "arm", "revolute", TILTED, TILTED, limits=[-90.0, 90.0]),
            pair("slide", "holder", "bolt", "prismatic", IDENTITY, IDENTITY, limits=[0.0, 5.0]),
        ],
    )
    # The bracket is the arm's: its occurrence is in the arm's link.
    stated["links"][1]["occurrences"].append(20)
    return root, stated


def test_a_mechanism_of_a_sub_assembly_moves_with_the_link_it_is_in():
    root, stated = bracket_on_an_arm()
    laid = layout(root, stated)
    order = {name: how for name, how in laid.order}
    assert list(order) == ["base", "arm", "holder", "bolt"]
    assert order["base"] is None
    assert isinstance(order["arm"], LaidJoint) and order["arm"].parent == "base"
    assert isinstance(order["holder"], Weld) and order["holder"].parent == "arm"
    assert isinstance(order["bolt"], LaidJoint) and order["bolt"].parent == "holder"
    assert laid.warnings == []


def test_a_welded_link_is_a_connection_that_keeps_nothing_free(tmp_path):
    root, stated = bracket_on_an_arm()
    result = plan(root, stated, "robot", precision=PRECISION)
    holder = next(node for node in result.nodes if node["name"] == "holder")
    assert holder["connect"]["name"] == "arm"
    assert "joint" not in holder["connect"] and "motion" not in holder["connect"]
    locations, joints = placed(tmp_path, result)
    for name in ("base", "arm", "holder", "bolt"):
        assert_as_drawn(locations[name])
    assert set(joints) == {"hinge", "slide"}
    assert (joints["slide"]["parent"], joints["slide"]["child"]) == ("holder", "bolt")


def test_a_mechanism_in_a_link_still_to_be_placed_waits_for_it():
    """Neither the frame nor the bracket's bolt leads to the ground, and the bolt's pair comes first.

    The frame, in no link, is held where the file draws it; the bracket's
    mechanism is welded to the holder that frame turns, once it is placed, and
    not held where it is drawn while the holder moves away.
    """
    bracket = {"type": "assembly", "name": "bracket", "occurrence": 20, "links": [part("plate", 21), part("bolt", 22)]}
    root = tree(part("base", 10), part("frame", 11), part("holder", 12), bracket)
    stated = mechanism(
        [link("base", 10), link("frame", 11), link("holder", 12), link("plate", 21), link("bolt", 22)],
        [
            pair("slide", "plate", "bolt", "prismatic", IDENTITY, IDENTITY, limits=[0.0, 5.0]),
            pair("hinge", "frame", "holder", "revolute", TILTED, TILTED, limits=[-90.0, 90.0]),
        ],
    )
    stated["links"][2]["occurrences"].append(20)
    order = dict(layout(root, stated).order)
    assert order["frame"] is None
    assert isinstance(order["holder"], LaidJoint) and order["holder"].parent == "frame"
    assert isinstance(order["plate"], Weld) and order["plate"].parent == "holder"
    assert isinstance(order["bolt"], LaidJoint) and order["bolt"].parent == "plate"


def test_a_link_holding_no_part_passes_its_mechanism_to_the_link_around_it():
    """The bracket's link holds nothing of its own -- the plate and the bolt are links -- and is in the arm's.

    The plate is welded to the arm, as it would be to the bracket's link, and
    turns with it; it is not held where the file draws it while the arm turns.
    """
    bracket = {"type": "assembly", "name": "bracket", "occurrence": 20, "links": [part("plate", 21), part("bolt", 22)]}
    on_arm = {"type": "assembly", "name": "on_arm", "occurrence": 15, "links": [part("arm", 11), bracket]}
    root = tree(part("base", 10), on_arm)
    stated = mechanism(
        [link("base", 10), link("arm", 15), link("bracket", 20), link("plate", 21), link("bolt", 22)],
        [
            pair("hinge", "base", "arm", "revolute", TILTED, TILTED, limits=[-90.0, 90.0]),
            pair("slide", "plate", "bolt", "prismatic", IDENTITY, IDENTITY, limits=[0.0, 5.0]),
        ],
    )
    laid = layout(root, stated)
    order = dict(laid.order)
    assert isinstance(order["arm"], LaidJoint) and order["arm"].parent == "base"
    assert isinstance(order["plate"], Weld) and order["plate"].parent == "arm"
    assert isinstance(order["bolt"], LaidJoint) and order["bolt"].parent == "plate"
    assert laid.warnings == ["The link 'bracket' holds no part of the assembly, and is left out"]


def test_what_nothing_holds_is_held_where_it_is_drawn_and_says_so():
    root = tree(part("base", 10), part("arm", 11), part("left", 12), part("right", 13))
    stated = mechanism(
        [link("base", 10), link("arm", 11), link("left", 12), link("right", 13)],
        [
            pair("hinge", "base", "arm", "revolute", IDENTITY, IDENTITY),
            pair("slide", "left", "right", "prismatic", IDENTITY, IDENTITY),
        ],
    )
    laid = layout(root, stated)
    assert dict(laid.order)["left"] is None
    assert laid.warnings == [
        "The link 'left' is joined to nothing that leads to the ground 'base', and is in no link: it is held where "
        "the file draws it"
    ]


def test_named_poses_are_reported_and_not_kept():
    root, stated = bracket_on_an_arm()
    stated["states"] = [{"name": "reach", "values": {}}, {"name": "rest", "values": {}}]
    assert layout(root, stated).warnings == [
        "The file names 2 poses ('reach', 'rest'): each joint starts where the file draws it, and the poses are not "
        "kept"
    ]


# -- whole turns ----------------------------------------------------------------


def test_a_turn_starts_in_its_range_where_a_whole_turn_puts_it_there():
    """Drawn at 270 degrees, free from 240 to 300: it starts at 270, not at the -90 that places it alike."""
    root = tree(part("base", 10), part("arm", 11))
    stated = mechanism(
        [link("base", 10), link("arm", 11)],
        [pair("hinge", "base", "arm", "revolute", IDENTITY, moved(IDENTITY, turn(270.0)), limits=[240.0, 300.0])],
    )
    laid = layout(root, stated)
    (joint,) = laid.joints
    assert joint.freedoms[0].value == pytest.approx(270.0)
    assert laid.warnings == []
    assert_same(motion(joint.freedoms), moved(IDENTITY, turn(270.0)))

    # With no range, the turn nearest nought.
    stated["pairs"][0]["limits"] = None
    (joint,) = layout(root, stated).joints
    assert joint.freedoms[0].value == pytest.approx(-90.0)


@pytest.mark.parametrize("angle", [360.0, 450.0, -270.0, 90.0])
def test_a_screw_is_drawn_as_many_turns_as_its_move_says(angle):
    """A 2 mm pitch: the move along the axis says how many whole turns the frames' one rotation is."""
    advance = 2.0 * angle / 360.0
    root = tree(part("base", 10), part("arm", 11))
    drawn = moved(IDENTITY, turn(angle), move(0.0, 0.0, advance))
    stated = mechanism(
        [link("base", 10), link("arm", 11)], [pair("thread", "base", "arm", "screw", IDENTITY, drawn, pitch=2.0)]
    )
    laid = layout(root, stated)
    (joint,) = laid.joints
    assert [freedom.value for freedom in joint.freedoms] == pytest.approx([angle, advance])
    assert laid.warnings == []
    assert_same(joint.plug.as_packed(), Location(drawn).as_packed())


# -- what a URDF is made of -----------------------------------------------------


def test_a_bounded_revolute_joint_is_the_urdf_joint_the_file_states():
    """A pair stated from the moving link, drawn off its zero: the URDF joint turns the way the file's does."""
    root, stated = ranged_pair("revolute", {}, {"turnZ": 30.0}, reverse=True)
    stated["pairs"][0]["limits"] = [-45.0, 60.0]
    (joint,) = layout(root, stated).joints
    record = step_mechanism.envelope(joint)
    record.update(parent="base", child="arm")
    location = urdf_common.to_packed(kinematics.Joint(record).location())
    tree_ = {
        "name": "pkg:robot",
        "label": "robot",
        "kind": "assembly",
        "assembly": [
            {"name": "pkg:base", "label": "base", "kind": "part", "brep": b"b"},
            {"name": "pkg:arm", "label": "arm", "kind": "part", "brep": b"a", "location": location, "joint": record},
        ],
    }
    planned = export_urdf.Planner(kinematics.bodies(tree_), {}).plan()
    (urdf_joint,) = planned.joints
    assert urdf_joint.type == "revolute"
    # Stated from the arm, so the base turns -45..60 relative to it: the arm,
    # relative to the base, -60..45; and it starts at -30.
    assert (urdf_joint.lower, urdf_joint.upper) == pytest.approx((math.radians(-60.0), math.radians(45.0)))
    assert_same(location, IDENTITY)
    assert [step.value for step in Joint.from_envelope(record).free_steps()] == pytest.approx([-30.0])


def test_the_steps_place_the_child_where_a_moved_joint_puts_it():
    """Moving a 'type: step' joint is moving the pair: the child goes where the file's frames say it goes."""
    root, stated = ranged_pair("revolute", {}, {"turnZ": 0.0})
    stated["pairs"][0]["limits"] = [-90.0, 90.0]
    (joint,) = layout(root, stated).joints
    built = Joint.from_envelope(step_mechanism.envelope(joint))
    (free,) = built.free_steps()
    at = built.composition.location({built.composition.steps.index(free): 40.0})
    # The arm turned 40 degrees about the pair frame's Z, which is TILTED's.
    expected_location = Location(TILTED) * Location(_motion("turnZ", 40.0)) * Location(TILTED).inverse()
    assert_same(at.as_packed(), expected_location.as_packed())
