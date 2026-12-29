#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How the URDF exporter writes bodies and joints: 'Planner' in builtin/export/export_urdf.py.

The plan is plain data - links, joints, their frames, limits and dynamics, in
URDF's units - built from what 'kinematics.bodies()' finds, so it is checked
here without writing a file: one test per row of the classification table
(docs/design/simulation.md, section 8.13.3). Each native type is written as
URDF's own, and moved through a few configurations, where the child body lands
where the joint itself puts it - which is what makes the URDF the same
mechanism, and not only the same picture at zero. Every other type is refused,
naming the joint and the ways on; and under 'composites: massless' it is a
chain through links with no '<inertial>', which moves as the joint does too.

What goes through a sandbox - writing the file and reading it back - is in
test_urdf_round_trip.py.
"""

import math
import os
import random
import sys

import pytest

import partcad as pc

from .test_kinematics import TABLE, X, Y, Z, _close_pose, fixed, free

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
sys.path.append(os.path.join(os.path.dirname(pc.__file__), "builtin", "export"))
import export_urdf  # noqa: E402
import kinematics  # noqa: E402
import urdf_common  # noqa: E402


def two_bodies(steps, physics=None, record=None, root_location=None):
    """A base and an arm on one joint of the given steps, as the core's tree states them."""
    joint = dict({"name": "j", "parent": "base", "child": "arm", "steps": steps}, **(record or {}))
    if physics:
        joint["physics"] = physics
    location = urdf_common.to_packed(kinematics.Joint(joint).location())
    tree = {
        "name": "pkg:rig",
        "label": "rig",
        "kind": "assembly",
        "assembly": [
            {"name": "pkg:base", "label": "base", "kind": "part", "brep": b"b"},
            {"name": "pkg:arm", "label": "arm", "kind": "part", "brep": b"a", "location": location, "joint": joint},
        ],
    }
    if root_location is not None:
        tree["location"] = root_location
    return tree


def plan(tree, **options):
    return export_urdf.Planner(kinematics.bodies(tree), options).plan()


def link_poses(planned, values):
    """Every link's frame in the tree's, the URDF moved to 'values' (joint name -> URDF units)."""
    poses = {}
    for link in planned.links:
        if link.body is not None and link.body.is_root:
            poses[link.name] = kinematics.compose(link.body.world, link.frame)
    if "world" in (link.name for link in planned.links):
        poses["world"] = kinematics.IDENTITY
    joints = {joint.name: joint for joint in planned.joints}
    for joint in planned.joints:
        value = values.get(joint.name, 0.0)
        if joint.mimic is not None:
            leader, multiplier, offset = joint.mimic
            value = multiplier * values.get(leader, 0.0) + offset
            assert leader in joints
        moved = kinematics.compose(kinematics.compose(poses[joint.parent], joint.origin), joint.motion(value))
        poses[joint.child] = moved
    return poses


def body_pose(planned, poses, body):
    link = next(link for link in planned.links if link.body is body)
    return kinematics.compose(poses[link.name], kinematics.inverse(link.frame))


def configurations(joint, count=5, seed=11):
    """The starting values, zero, and random ones within the bounds - a follower following its leader."""
    generator = random.Random(seed)
    sets = [[0.0] * len(joint.freedoms)]
    for _ in range(count):
        values = []
        for freedom in joint.freedoms:
            low = freedom.lower if freedom.lower is not None else (-170.0 if freedom.kind == kinematics.TURN else -50.0)
            high = freedom.upper if freedom.upper is not None else (170.0 if freedom.kind == kinematics.TURN else 50.0)
            values.append(generator.uniform(low, high))
        for freedom in joint.freedoms:
            if freedom.follows is not None:
                values[freedom.index] = freedom.ratio * values[freedom.follows] + (freedom.offset or 0.0)
        sets.append(values)
    return sets


# What each native kind is written as: URDF's own type. A revolute is URDF's
# 'continuous' where both its bounds are open (see 'urdf_type').
NATIVE = {
    kinematics.REVOLUTE: "revolute",
    kinematics.PRISMATIC: "prismatic",
    kinematics.PLANAR: "planar",
    kinematics.FLOATING: "floating",
}

# The kinds a URDF has no type for, which are refused (section 8.13.4).
REFUSED = (kinematics.CYLINDRICAL, kinematics.SCREW, kinematics.UNIVERSAL, kinematics.BALL, kinematics.COMPOSITE)

ROWS = [row for row in TABLE if row[2] != kinematics.FIXED]


def urdf_type(joint):
    if joint.kind == kinematics.REVOLUTE and not joint.freedoms[0].limited:
        return "continuous"
    return NATIVE[joint.kind]


def test_every_kind_is_native_or_refused():
    assert set(NATIVE) | set(REFUSED) == set(kinematics.NATIVE) | {kinematics.COMPOSITE}
    assert set(export_urdf.NATIVE_KINDS) == set(NATIVE)


def _moves_as_the_joint(planned, joint, base, arm):
    """Every single-axis joint moved to each configuration puts the arm exactly where the joint puts it."""
    names = [written.name for written in planned.joints]
    for values in configurations(joint):
        urdf_values = {
            name: export_urdf.to_si(freedom.kind, value) for name, freedom, value in zip(names, joint.freedoms, values)
        }
        poses = link_poses(planned, urdf_values)
        expected = kinematics.compose(base.world, joint.location(values))
        assert _close_pose(body_pose(planned, poses, arm), expected), values


@pytest.mark.parametrize("steps, kind", [(steps, kind) for _, steps, kind in ROWS], ids=[row[0] for row in ROWS])
def test_every_row_of_the_table_is_written_natively_or_refused(steps, kind):
    tree = two_bodies(steps)
    if kind in REFUSED:
        with pytest.raises(export_urdf.Refused) as refused:
            plan(tree)
        assert refused.value.joints == [("j", kind)]
        message = str(refused.value)
        assert "the %s joint 'j'" % kind in message
        # The ways on: another engine, the body the joint stands for, and the opt-in.
        assert "MuJoCo" in message and "model the body" in message and "composites: massless" in message
        return

    planned = plan(tree)
    base, arm = planned.found
    joint = arm.joint
    assert joint.kind == kind
    # The root is named after the one part it is made of; the URDF has no
    # 'world', since nothing is welded to it - and a floating arm is no root.
    assert [link.name for link in planned.links] == ["base", "arm"]
    assert not any(link.massless for link in planned.links)
    (written,) = planned.joints
    assert (written.name, written.type, written.parent, written.child) == ("j", urdf_type(joint), "base", "arm")
    assert not any("has no URDF type" in warning for warning in planned.warnings)

    if kind in (kinematics.PLANAR, kinematics.FLOATING):
        # URDF's own: the joint at the native frame, the child at its tail,
        # and a planar joint's axis the normal of its plane.
        assert _close_pose(written.origin, joint.classification.origin)
        if kind == kinematics.PLANAR:
            normal = 2 if joint.freedoms[2].kind == kinematics.TURN else 0
            assert written.axis == joint.classification.axes[normal]
        else:
            assert arm.is_floating and arm.joint_parent is base
        poses = link_poses(planned, {})
        assert _close_pose(
            body_pose(planned, poses, arm), kinematics.compose(base.world, joint.location([0.0] * len(joint.freedoms)))
        )
        return
    _moves_as_the_joint(planned, joint, base, arm)


@pytest.mark.parametrize(
    "steps, kind",
    [(steps, kind) for _, steps, kind in ROWS if kind in REFUSED],
    ids=[r[0] for r in ROWS if r[2] in REFUSED],
)
def test_composites_massless_writes_a_chain_through_links_with_no_inertial(steps, kind):
    """The opt-in of decision 1 (section 8.13.9): a URDF read for its kinematics, its chain through frames."""
    planned = plan(two_bodies(steps), composites="massless")
    base, arm = planned.found
    joint = arm.joint
    # One joint per freedom, a massless link between each two, named after the joint.
    assert len(planned.joints) == len(joint.freedoms)
    assert planned.joints[0].name == "j"
    frames = [link for link in planned.links if link.massless]
    assert [link.name for link in frames] == ["j_link%d" % (i + 1) for i in range(len(joint.freedoms) - 1)]
    assert all(link.inertial() is None and link.body is None for link in frames)
    expected = [
        ("prismatic" if f.kind == kinematics.MOVE else ("revolute" if f.limited else "continuous"))
        for f in joint.freedoms
    ]
    assert [written.type for written in planned.joints] == expected
    assert any("has no URDF type" in w and "no <inertial>" in w for w in planned.warnings)
    _moves_as_the_joint(planned, joint, base, arm)


def test_every_refused_joint_is_named_at_once():
    tree = two_bodies([free("turn", Z), free("turn", X)])
    tree["assembly"].append(
        {
            "name": "pkg:lid",
            "label": "lid",
            "kind": "part",
            "brep": b"l",
            "joint": {"name": "hinge", "parent": "arm", "child": "lid", "steps": [free("turn", Z), free("move", Z)]},
        }
    )
    with pytest.raises(export_urdf.Refused) as refused:
        plan(tree)
    assert refused.value.joints == [("j", kinematics.UNIVERSAL), ("hinge", kinematics.CYLINDRICAL)]


def test_the_options_that_invented_a_mass_are_gone_and_said_to_be():
    planned = plan(two_bodies([free("turn", Z, -90, 90)]), dummyMass=0.001, dummyInertia=1e-6)
    assert any("no 'dummyMass' or 'dummyInertia' any more" in warning for warning in planned.warnings)
    assert "dummyMass" not in planned.options
    # A 'composites' that is neither of its two words refuses, and says so.
    with pytest.raises(export_urdf.Refused):
        plan(two_bodies([free("turn", Z), free("turn", X)]), composites="dummy")


def test_the_child_link_frame_is_the_moving_frame_and_the_axis_is_verbatim():
    """'<axis>' is the freedom's own axis, and the part sits in its link at the joint's tail."""
    steps = [fixed((10, 0, 5), (0, 0, 1), 90), free("turn", (0, 1, 0), -45, 45), fixed((0, 0, 7))]
    planned = plan(two_bodies(steps))
    (written,) = planned.joints
    assert written.axis == (0.0, 1.0, 0.0)
    assert _close_pose(written.origin, ((math.cos(math.pi / 4), 0, 0, math.sin(math.pi / 4)), (10.0, 0, 5)))
    arm = next(link for link in planned.links if link.name == "arm")
    ((_, where),) = arm.shapes()
    assert _close_pose(where, ((1.0, 0, 0, 0), (0, 0, 7.0)))
    # Radians at the boundary, and nowhere else.
    assert (written.lower, written.upper) == pytest.approx((-math.pi / 4, math.pi / 4))


def test_limits_and_dynamics_are_written_in_urdf_units():
    physics = {"maxEffort": 12.0, "maxVelocity": 180.0, "damping": 0.1, "friction": 0.05, "springStiffness": 3.0}
    (written,) = plan(two_bodies([free("turn", Z, -90, 90)], physics)).joints
    assert (written.effort, written.velocity) == pytest.approx((12.0, math.pi))
    assert (written.damping, written.friction) == (0.1, 0.05)
    assert written.gazebo["springStiffness"] == 3.0
    (slide,) = plan(two_bodies([free("move", X, 0, 50)], {"maxVelocity": 250.0})).joints
    assert (slide.lower, slide.upper, slide.velocity) == pytest.approx((0.0, 0.05, 0.25))


def test_what_urdf_requires_and_the_joint_does_not_state_is_a_reported_default():
    planned = plan(two_bodies([free("turn", Z, None, 90)]), effort=7.0)
    (written,) = planned.joints
    assert (written.effort, written.velocity) == (7.0, export_urdf.DEFAULT_VELOCITY)
    # A bound open on one side is written far away on it, since URDF has two.
    assert written.lower == pytest.approx(-math.radians(export_urdf.OPEN_BOUND))
    assert any("state no 'maxEffort'" in warning for warning in planned.warnings)
    assert any("open on one" in warning for warning in planned.warnings)
    # A revolute joint open on both sides is URDF's continuous, which needs no '<limit>' at all.
    (spin,) = plan(two_bodies([free("turn", Z)])).joints
    assert (spin.type, spin.effort, spin.lower) == ("continuous", None, None)


def test_the_starting_value_is_lost_and_said_to_be():
    planned = plan(two_bodies([free("turn", Z, -90, 90, value=30.0)]))
    base, arm = planned.found
    # Written at zero: the arm is where the joint at zero puts it.
    poses = link_poses(planned, {})
    assert _close_pose(body_pose(planned, poses, arm), kinematics.compose(base.world, arm.joint.location([0.0])))
    assert any("'j' at 30 deg" in warning for warning in planned.warnings)


def test_a_bound_open_on_both_sides_is_a_continuous_joint_and_on_one_a_far_one():
    (spin,) = plan(two_bodies([free("turn", Z)])).joints
    assert spin.type == "continuous"
    planned = plan(two_bodies([free("turn", Z, None, 30)]))
    (door,) = planned.joints
    assert door.type == "revolute" and door.upper == pytest.approx(math.radians(30))
    assert any("'j' are open on one" in warning or "j are open on one" in warning for warning in planned.warnings)
    # A prismatic joint has no 'continuous': open on both sides, it is far on both.
    (slide,) = plan(two_bodies([free("move", X)])).joints
    assert (slide.type, slide.lower, slide.upper) == ("prismatic", pytest.approx(-1e3), pytest.approx(1e3))


def test_a_floating_joint_is_urdf_s_floating_from_the_body_it_was_connected_to():
    steps = [free("move", X), free("move", Y), free("move", Z, value=100), free("turn", X), free("turn", Y)]
    steps.append(free("turn", Z, -10, 10))
    planned = plan(two_bodies(steps))
    (written,) = planned.joints
    assert (written.type, written.parent, written.child) == ("floating", "base", "arm")
    # Written at PartCAD's zero, its start said; and a bound on a free body said too.
    assert any("'j' at 100 mm" in warning for warning in planned.warnings)
    assert any("has bounds on 1 of its freedoms" in warning for warning in planned.warnings)


def test_a_screw_is_a_turn_and_a_move_that_mimics_it_by_the_lead():
    lead = 0.5 / 360.0  # mm a degree
    steps = [free("turn", Z, -720, 720), free("move", Z, coupling={"step": 0, "ratio": lead, "offset": 0.25})]
    planned = plan(two_bodies(steps), composites="massless")
    turn, move = planned.joints
    assert (turn.type, move.type) == ("revolute", "prismatic")
    leader, multiplier, offset = move.mimic
    # Metres a radian: 0.5 mm a turn is 0.5e-3 / (2 pi).
    assert (leader, multiplier, offset) == ("j", pytest.approx(0.5e-3 / (2 * math.pi)), pytest.approx(0.25e-3))
    # The turn pays for moving it; the move follows.
    assert move.damping is None
    assert any("approximate" in warning for warning in planned.warnings)


def test_a_mimic_between_two_joints_is_written_in_urdf_units():
    pan = {"name": "pan", "parent": "base", "child": "arm", "steps": [free("turn", Z, -90, 90)]}
    slide = {
        "name": "slide",
        "parent": "arm",
        "child": "carriage",
        "steps": [fixed((0, 0, 10)), free("move", X, 0, 20)],
        "mimic": {"joint": "pan", "multiplier": 0.1, "offset": 5.0},
    }
    tree = {
        "name": "pkg:rig",
        "label": "rig",
        "kind": "assembly",
        "assembly": [
            {"name": "pkg:base", "label": "base", "kind": "part", "brep": b"b"},
            {"name": "pkg:arm", "label": "arm", "kind": "part", "brep": b"a", "joint": pan},
            {"name": "pkg:c", "label": "carriage", "kind": "part", "brep": b"c", "joint": slide},
        ],
    }
    planned = plan(tree)
    written = {joint.name: joint for joint in planned.joints}
    # 0.1 mm a degree is 0.1e-3 m per (pi / 180) rad; 5 mm is 5e-3 m.
    assert written["slide"].mimic == ("pan", pytest.approx(0.1e-3 * 180.0 / math.pi), pytest.approx(5.0e-3))


def test_soft_limits_are_a_safety_controller():
    record = {"softLimits": {"lower": -80.0, "upper": 80.0, "kPosition": 10.0, "kVelocity": 2.0}}
    (written,) = plan(two_bodies([free("turn", Z, -90, 90)], record=record)).joints
    assert written.safety == pytest.approx((2.0, 10.0, -math.radians(80.0), math.radians(80.0)))


def test_a_free_root_is_the_root_link_where_the_tree_put_it():
    """No 'world', and no fixed joint to one: a free body is free, and its shapes are where they were."""
    planned = plan(two_bodies([free("turn", Z, -90, 90)], root_location=[[100, 0, 0], [0, 0, 1], 90]))
    assert [link.name for link in planned.links] == ["base", "arm"]
    base_link = planned.links[0]
    ((part, where),) = base_link.shapes()
    assert _close_pose(where, part.world)
    base, arm = planned.found
    poses = link_poses(planned, {})
    assert _close_pose(body_pose(planned, poses, arm), arm.world)


def test_a_scene_hangs_off_the_world_fixed_where_fixed_and_floating_where_free():
    tree = {
        "name": "pkg:room",
        "label": "room",
        "kind": "scene",
        "assembly": [
            {"name": "pkg:table", "label": "table", "kind": "part", "fixed": True, "brep": b"t"},
            {
                "name": "pkg:block",
                "label": "block",
                "kind": "part",
                "brep": b"b",
                "location": [[0, 0, 50], [0, 0, 1], 0],
            },
        ],
    }
    planned = plan(tree)
    assert [link.name for link in planned.links] == ["world", "table", "block"]
    assert [(joint.type, joint.parent, joint.child) for joint in planned.joints] == [
        ("fixed", "world", "table"),
        ("floating", "world", "block"),
    ]
    assert _close_pose(planned.joints[1].origin, ((1.0, 0, 0, 0), (0, 0, 50.0)))
    assert any("'floating' joint" in warning for warning in planned.warnings)


def test_a_body_fixed_to_the_world_on_its_own_hangs_off_the_world():
    tree = {
        "name": "pkg:room",
        "label": "room",
        "kind": "scene",
        "assembly": [{"name": "pkg:table", "label": "table", "kind": "part", "fixed": True, "brep": b"t"}],
    }
    planned = plan(tree)
    assert [(joint.type, joint.parent, joint.child) for joint in planned.joints] == [("fixed", "world", "table")]
    assert planned.warnings == []


def test_a_chain_read_from_several_urdf_joints_gives_them_their_names_back():
    """A joint the reader composed from two URDF joints through a link of no geometry is two joints again."""
    first = dict(free("turn", Z, -90, 90), source=[{"parameter": "angle", "joint": "roll"}])
    second = dict(free("turn", Y, -45, 45), source=[{"parameter": "angle", "joint": "pitch"}])
    planned = plan(two_bodies([first, fixed((0, 0, 20)), second], record={"name": "roll"}), composites="massless")
    assert [joint.name for joint in planned.joints] == ["roll", "pitch"]
    assert [link.name for link in planned.links] == ["base", "roll_link1", "arm"]


def test_a_link_with_no_geometry_still_states_what_its_body_does(monkeypatch):
    """A body with nothing to draw keeps its stated mass and its Gazebo settings, and is not warned about.

    'build_link' builds 'urdf_parser_py' objects, which are not installed where
    these tests run, so the few it uses are stood in for by records of their
    keyword arguments - which is all that is read back here.
    """
    import types

    urdf = types.ModuleType("urdf_parser_py.urdf")

    class _Record:
        KEYS = ("ixx", "ixy", "ixz", "iyy", "iyz", "izz")

        def __init__(self, *args, **kwargs):
            self.args, self.__dict__["inertial"] = args, None
            self.__dict__.update(kwargs)

        def add_aggregate(self, kind, value):
            raise AssertionError("a link with no geometry was given a %s" % kind)

    for name in ("Link", "Collision", "Mesh", "Visual", "Inertial", "Inertia", "Pose", "Color", "LinkMaterial"):
        setattr(urdf, name, type(name, (_Record,), {}))
    package = types.ModuleType("urdf_parser_py")
    package.urdf = urdf
    monkeypatch.setitem(sys.modules, "urdf_parser_py", package)
    monkeypatch.setitem(sys.modules, "urdf_parser_py.urdf", urdf)

    physics = {"mass": 2.0, "centerOfMass": [0.0, 0.0, 10.0], "inertia": {"ixx": 1e-3, "iyy": 1e-3, "izz": 2e-3}}
    body = types.SimpleNamespace(parts=[], physics=physics, node={"name": "pkg:hub"})
    state = {
        "options": {"inertial": True},
        "planner": types.SimpleNamespace(options={}),
        "gazebo": [],
        "unsupported": set(),
        "properties": {"pkg:hub": {"physics": dict(physics, friction=0.4)}},
        "warnings": [],
    }

    link = export_urdf.build_link(export_urdf.LinkPlan("hub", body=body), state)

    assert link.inertial is not None and link.inertial.mass == 2.0
    assert link.inertial.origin.xyz == [0.0, 0.0, 0.01]
    assert len(state["gazebo"]) == 1 and "mu1" in __import__("xml.etree.ElementTree").etree.ElementTree.tostring(
        state["gazebo"][0], encoding="unicode"
    )
    assert state["warnings"] == []

    # And the 'world', which is no body at all, states nothing.
    world = export_urdf.build_link(export_urdf.LinkPlan("world"), dict(state, gazebo=[]))
    assert world.inertial is None


#
# The sidecar: what a simulation that reads URDF needs and the file cannot say
#


def test_a_simulation_s_export_says_each_joint_s_map_and_where_it_starts():
    """A URDF keeps PartCAD's zero; the sidecar says the start, so it is carried rather than lost."""
    planned = plan(two_bodies([free("turn", Z, -90, 90, value=30.0)]), names_file=True)
    base, arm = planned.found
    (written,) = planned.joints
    assert planned.reported == {
        "j": {
            "path": [written.name],
            "joint": "j",
            # From PartCAD's zero, as the file is written: a run converts the
            # units and adds nothing.
            "map": kinematics.joint_map(arm.joint, start=False),
            "initial": [30.0],
        }
    }
    assert planned.reported["j"]["map"]["coordinates"][0]["start"] == 0.0
    assert not any("starting position" in warning for warning in planned.warnings)
    # Without the sidecar the start is lost, and said to be, as before.
    assert any(
        "'j' at 30 deg" in warning for warning in plan(two_bodies([free("turn", Z, -90, 90, value=30.0)])).warnings
    )


def test_the_sidecar_says_where_each_body_starts_and_where_its_frame_is_in_its_link():
    planned = plan(two_bodies([free("turn", Z, -90, 90, value=30.0)]), names_file=True)
    bodies = planned.sidecar_bodies()
    # Keyed by PartCAD's names: the root body is the assembly's ('rig'), and
    # its link is named after the one part it is made of ('base').
    assert set(bodies) == {"rig", "arm"} and bodies["rig"]["path"] == ["base"]
    poses = link_poses(planned, {planned.joints[0].name: math.radians(30.0)})
    for link in planned.links:
        entry = bodies[link.body.name]
        assert entry["path"] == [link.name]
        assert entry["parts"] == kinematics.parts_entry(link.body)
        frame = kinematics._pose_of_data(entry["frame"])
        # The body is read off its link the way the frame says, at the start
        # the joint map's 'initial' puts the mechanism at...
        assert _close_pose(kinematics.compose(poses[link.name], frame), link.body.world)
        # ...which is where the sidecar says it starts.
        assert _close_pose(kinematics._pose_of_data(entry["pose"]), link.body.world)


def test_a_free_root_s_frame_in_its_link_is_where_the_tree_put_it():
    """Its link's frame is the tree's origin, so the body's frame is not its link's."""
    placed = [[100, 0, 0], [0, 0, 1], 90]
    planned = plan(two_bodies([free("turn", Z, -90, 90)], root_location=placed), names_file=True)
    base = planned.found[0]
    entry = planned.sidecar_bodies()[base.name]
    assert _close_pose(kinematics._pose_of_data(entry["frame"]), base.world)
    assert _close_pose(kinematics._pose_of_data(entry["pose"]), base.world)


def test_a_floating_joint_is_reported_by_its_map_and_starts_where_its_body_does():
    steps = [free("move", X), free("move", Y), free("move", Z, value=100), free("turn", X), free("turn", Y)]
    steps.append(free("turn", Z))
    planned = plan(two_bodies(steps), names_file=True)
    base, arm = planned.found
    entry = planned.reported["j"]
    assert entry["map"] == kinematics.joint_map(arm.joint)
    assert entry["map"]["parent"] == base.name
    # A free body starts where its body is, which the file holds at its zero.
    assert "initial" not in entry
    pose = kinematics._pose_of_data(planned.sidecar_bodies()["arm"]["pose"])
    assert _close_pose(pose, arm.world)
    assert pose[1][2] == pytest.approx(arm.world[1][2]) and not _close_pose(pose, base.world)


def test_a_planar_joint_starts_each_of_its_three_coordinates():
    steps = [free("move", X, value=50.0), free("move", Y, value=100.0), free("turn", Z, value=30.0)]
    planned = plan(two_bodies(steps), names_file=True)
    entry = planned.reported["j"]
    assert entry["initial"] == [50.0, 100.0, 30.0]
    assert [coordinate["parameter"] for coordinate in entry["map"]["coordinates"]] == list(
        planned.found[1].joint.parameter_names()
    )


def test_a_chain_reports_each_of_its_joints_as_a_freedom_of_the_one_it_was_written_for():
    steps = [free("turn", X, value=10.0), free("turn", Y, value=-20.0), free("turn", Z, value=5.0)]
    planned = plan(two_bodies(steps), composites="massless", names_file=True)
    arm = planned.found[1]
    names = arm.joint.parameter_names()
    assert sorted(planned.reported) == sorted("j." + name for name in names)
    written = [joint.name for joint in planned.joints]
    for index, name in enumerate(names):
        entry = planned.reported["j." + name]
        assert entry["joint"] == "j" and entry["path"][0] in written
        assert entry["map"] == kinematics.joint_map(arm.joint, [index], start=False)
        assert entry["initial"] == [arm.joint.freedoms[index].value]


def test_a_scene_s_free_bodies_are_no_joints_and_its_world_is_no_body():
    tree = {
        "name": "pkg:room",
        "label": "room",
        "kind": "scene",
        "assembly": [
            {"name": "pkg:table", "label": "table", "kind": "part", "fixed": True, "brep": b"t"},
            {
                "name": "pkg:block",
                "label": "block",
                "kind": "part",
                "brep": b"b",
                "location": [[0, 0, 50], [0, 0, 1], 0],
            },
        ],
    }
    planned = plan(tree, names_file=True)
    assert planned.reported == {}
    bodies = planned.sidecar_bodies()
    assert set(bodies) == {"table", "block"}
    assert _close_pose(kinematics._pose_of_data(bodies["block"]["pose"]), ((1.0, 0, 0, 0), (0, 0, 50.0)))
    assert _close_pose(kinematics._pose_of_data(bodies["block"]["frame"]), kinematics.IDENTITY)


def test_the_sidecar_says_what_each_body_displaces_where_it_is_known():
    """What a fluid's lift is worked out from: a URDF has nowhere to say it."""
    properties = {
        "pkg:base": {"physics": {"mass": 0.0216, "volume": 8000.0, "centerOfVolume": [0.0, 0.0, 10.0]}},
        "pkg:arm": {"physics": {"mass": 0.0216}},
    }
    tree = two_bodies([free("turn", Z, -90, 90)])
    planned = export_urdf.Planner(kinematics.bodies(tree, properties), {"names_file": True}).plan()
    bodies = planned.sidecar_bodies()
    assert bodies["rig"]["displacement"] == {"volume": 8000.0, "centerOfVolume": [0.0, 0.0, 10.0]}
    # Where a part's volume is not known, neither is what its body displaces.
    assert "displacement" not in bodies["arm"]


def _stand_in_urdf_parser(monkeypatch):
    """'urdf_parser_py', which is not installed where these tests run, as records of what it was handed."""
    import types

    urdf = types.ModuleType("urdf_parser_py.urdf")

    class _Record:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.__dict__.update(kwargs)
            self.inertial = kwargs.get("inertial")
            self.links, self.joints = [], []

        def add_aggregate(self, kind, value):
            pass

        def add_link(self, link):
            self.links.append(link)

        def add_joint(self, joint):
            self.joints.append(joint)

        def to_xml_string(self):
            return "<robot name='%s'></robot>" % self.__dict__.get("name")

    names = ("URDF", "Link", "Joint", "JointLimit", "JointDynamics", "SafetyController", "JointMimic")
    for name in names + ("Collision", "Mesh", "Visual", "Inertial", "Inertia", "Pose", "Color", "LinkMaterial"):
        setattr(urdf, name, type(name, (_Record,), {}))
    package = types.ModuleType("urdf_parser_py")
    package.urdf = urdf
    monkeypatch.setitem(sys.modules, "urdf_parser_py", package)
    monkeypatch.setitem(sys.modules, "urdf_parser_py.urdf", urdf)


@pytest.mark.cad
def test_the_export_writes_the_sidecar_it_is_asked_for_and_removes_one_it_is_not(tmp_path, monkeypatch):
    """'process' itself: with 'names_file' the sidecar is written and listed with the files; without, none is left."""
    import naming
    import ocp_serialize
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    _stand_in_urdf_parser(monkeypatch)
    tree = two_bodies([free("turn", Z, -90, 90, value=30.0)])
    # Each part as the sandbox hands it over: its shape decoded on its node.
    for node in tree["assembly"]:
        node[ocp_serialize.KEY_SHAPE] = BRepPrimAPI_MakeBox(10.0, 10.0, 10.0).Shape()
    path = str(tmp_path / "rig.urdf")

    written = export_urdf.process(path, {"shape_tree": tree, "names_file": True})
    sidecar = naming.read_sidecar(path)
    assert sidecar["format"] == "urdf"
    assert os.path.basename(naming.sidecar_path(path)) in written["files"]
    assert sidecar["names"]["scene"] == {"rig": written["robot_name"]}
    assert sidecar["joints"]["j"]["initial"] == [30.0]
    assert set(sidecar["bodies"]) == {"rig", "arm"}
    assert not any("starting position" in warning for warning in written["warnings"])

    again = export_urdf.process(path, {"shape_tree": tree})
    assert naming.read_sidecar(path) is None
    assert os.path.basename(naming.sidecar_path(path)) not in again["files"]
    assert any("starting position" in warning for warning in again["warnings"])
