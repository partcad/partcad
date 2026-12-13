#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The steps the 'insertion' check asks the sandbox about, worked out from how an assembly is declared.

Nothing here builds geometry: the assemblies are real 'Assembly' objects with
stub children, which is all the planning reads -- each child's connection, its
resolved 'how', and for a joint its composition.
"""

import asyncio
from types import SimpleNamespace

import pytest

from partcad.assembly import Assembly
from partcad.geom import Location
from partcad.interface import PARAM_MOVE, PARAM_TURN
from partcad.joint import Composition, FixedStep, FreeStep
from partcad.qual.topology import insertion_plan


def _assembly(name, children=(), config=None, container=False, purchasable=False):
    asm = Assembly.__new__(Assembly)
    asm.name = name
    asm.project_name = "//pkg"
    asm.config = dict(config or {})
    if container:
        asm.config["child"] = True
    if purchasable:
        asm.config["vendor"] = "Acme"
        asm.config["sku"] = "A-1"
    asm.children = list(children)

    async def instantiated():
        return None

    asm.do_instantiate = instantiated
    return asm


def _part(name):
    return SimpleNamespace(name=name)


def _how(direction=(0.0, 0.0, -1.0), push=5.0, stage=None, **flags):
    how = SimpleNamespace(
        push_direction=list(direction) if direction is not None else None,
        push_distance=push,
        stage=stage,
        thread_step=0.0,
        turn_torque_max=0.0,
        self_screw=False,
        snap_in=False,
    )
    for key, value in flags.items():
        setattr(how, key, value)
    return how


def _connection(target, point=(0.0, 0.0, 0.0), direction=(0.0, 0.0, -1.0), with_port=None, to_port=None):
    return {
        "target": target,
        "with_port": with_port,
        "to_port": to_port,
        "with_interface": None,
        "to_interface": None,
        "interferes": [],
        "point": list(point) if point is not None else None,
        "direction": list(direction) if direction is not None else None,
    }


def _link(name, item=None, connection=None, how=None, located=False, joint=None, composition=None):
    return SimpleNamespace(
        name=name,
        item=item if item is not None else _part(name),
        connection=connection,
        how=how,
        located=located,
        joint=joint,
        composition=composition,
    )


def _steps(shape, config=None):
    return asyncio.run(insertion_plan.plan_steps(None, shape, config or {}))


def _by(steps, kind, item):
    found = [step for step in steps if step["kind"] == kind and step["item"] == item]
    assert len(found) == 1, steps
    return found[0]


def test_stage_runs_groups_consecutive_links_of_one_stage():
    links = [
        _link("a"),
        _link("b", how=_how(stage="s")),
        _link("c", how=_how(stage="s")),
        _link("d", how=_how(stage=None)),
        _link("e", how=_how(stage="s")),
    ]
    # 'e' has the same label as 'b' and 'c' but is not next to them: a run of its own.
    assert insertion_plan.stage_runs(links) == [(0, 0), (1, 2), (3, 3), (4, 4)]


@pytest.mark.parametrize(
    "flags, driven, threaded",
    [
        ({}, False, False),
        ({"thread_step": 0.7}, True, True),
        ({"turn_torque_max": 2.0}, True, False),
        ({"self_screw": True}, True, False),
        ({"snap_in": True}, False, False),
    ],
)
def test_a_connection_is_driven_when_screwed_turned_or_self_screwing(flags, driven, threaded):
    how = _how(**flags)
    assert insertion_plan.driven(how) is driven
    assert insertion_plan.threaded(how) is threaded
    assert insertion_plan.driven(None) is False


def test_the_first_link_is_not_swept_and_each_later_one_comes_in_past_what_was_there_before():
    box = _assembly(
        "box",
        [
            _link("base"),
            _link("wall", connection=_connection("base"), how=_how(direction=(0, 0, -1), push=3.0)),
            _link("board", connection=_connection("base"), how=_how(direction=(0, -1, 0), push=0.0)),
        ],
    )
    steps, notes, excused, _ = _steps(box)
    assert [step["item"] for step in steps] == ["wall", "board"]
    wall, board = steps
    assert wall == {
        "kind": "insert",
        "item": "wall",
        "frame": "",
        "direction": [0.0, 0.0, -1.0],
        "min_length": 3.0,
        "obstacles": ["base"],
        "target": "base",
    }
    assert board["obstacles"] == ["base", "wall"]
    assert board["direction"] == [0.0, -1.0, 0.0]
    assert notes == [] and excused == []


def test_a_tool_is_where_the_fastener_ended_up_along_its_port_rather_than_at_the_port():
    """A screw in a slot: the connection's parameters move it 15 mm along the slot off the port."""
    connection = _connection("base", point=(0, 0, 2))
    connection["contact"] = [15.0, 0.0, 2.0]
    rig = _assembly("rig", [_link("base"), _link("screw", connection=connection, how=_how(thread_step=0.7))])
    steps, _, _, _ = _steps(rig)
    assert _by(steps, "tool", "screw")["point"] == [15.0, 0.0, 2.0]


def test_stage_mates_go_in_together_but_are_in_each_others_tools_way():
    rig = _assembly(
        "rig",
        [
            _link("base"),
            _link(
                "left",
                connection=_connection("base", point=(-5, 0, 2)),
                how=_how(stage="screws", thread_step=0.5),
            ),
            _link(
                "right",
                connection=_connection("base", point=(5, 0, 2)),
                how=_how(stage="screws", thread_step=0.5),
            ),
            _link("cover", connection=_connection("base"), how=_how()),
        ],
    )
    steps, _, _, _ = _steps(rig)
    assert _by(steps, "insert", "left")["obstacles"] == ["base"]
    assert _by(steps, "insert", "right")["obstacles"] == ["base"]
    # The cover comes after the stage, and is not in the tool's way.
    assert _by(steps, "tool", "left")["obstacles"] == ["base", "right"]
    assert _by(steps, "tool", "left")["point"] == [-5.0, 0.0, 2.0]
    assert _by(steps, "tool", "right")["obstacles"] == ["base", "left"]
    assert _by(steps, "insert", "cover")["obstacles"] == ["base", "left", "right"]


def test_a_threaded_connection_excuses_its_own_pair_on_its_insertion_only():
    rig = _assembly(
        "rig",
        [
            _link("plate"),
            _link("screw", connection=_connection("plate"), how=_how(thread_step=0.7)),
        ],
    )
    steps, _, excused, _ = _steps(rig)
    assert _by(steps, "insert", "screw")["excused"] == [["screw", "plate"]]
    # Marked, for whatever it screws into behind what it connects to.
    assert _by(steps, "insert", "screw")["threaded"] is True
    # What it screws into is not in its tool's way either; nothing else is excused for the tool.
    assert _by(steps, "tool", "screw")["excused"] == [["screw", "plate"]]
    # Not an overlap the joint says is there where it is assembled: interference measures it.
    assert excused == []


def test_a_self_screwing_connection_is_excused_everywhere_and_has_a_tool():
    rig = _assembly(
        "rig",
        [
            _link("plate"),
            _link("screw", connection=_connection("plate"), how=_how(self_screw=True)),
        ],
    )
    steps, _, excused, _ = _steps(rig)
    assert excused == [["screw", "plate"]]
    assert "excused" not in _by(steps, "insert", "screw")
    assert "threaded" not in _by(steps, "insert", "screw")
    assert _by(steps, "tool", "screw")["excused"] == [["screw", "plate"]]
    assert _by(steps, "tool", "screw")["direction"] == [0.0, 0.0, -1.0]


def test_links_of_one_name_are_each_a_step_of_their_own_and_a_connection_to_the_name_is_to_the_first():
    rig = _assembly(
        "rig",
        [
            _link("plate"),
            _link("screw", connection=_connection("plate", point=(-5, 0, 2)), how=_how(thread_step=0.5)),
            _link("screw", connection=_connection("plate", point=(5, 0, 2)), how=_how(thread_step=0.5)),
            _link("washer", connection=_connection("screw"), how=_how()),
        ],
    )
    steps, _, _, _ = _steps(rig)
    inserts = [step for step in steps if step["kind"] == "insert"]
    assert [step["item"] for step in inserts] == ["screw~1", "screw~2", "washer"]
    assert _by(steps, "insert", "screw~2")["obstacles"] == ["plate", "screw~1"]
    assert _by(steps, "insert", "screw~2")["excused"] == [["screw~2", "plate"]]
    assert _by(steps, "tool", "screw~1")["point"] == [-5.0, 0.0, 2.0]
    assert _by(steps, "insert", "washer")["target"] == "screw~1"


def test_tools_can_be_turned_off():
    rig = _assembly(
        "rig",
        [_link("plate"), _link("screw", connection=_connection("plate"), how=_how(thread_step=0.7))],
    )
    steps, _, _, _ = _steps(rig, {"tools": False})
    assert [step["kind"] for step in steps] == ["insert"]


def test_a_driven_connection_with_no_point_is_noted_rather_than_tooled():
    rig = _assembly(
        "rig",
        [_link("plate"), _link("screw", connection=_connection("plate", point=None), how=_how(thread_step=0.7))],
    )
    steps, notes, _, _ = _steps(rig)
    assert [step["kind"] for step in steps] == ["insert"]
    assert notes == ["where 'screw' is driven is not known, so its tool was not checked"]


def test_an_item_placed_by_coordinates_is_noted_and_still_an_obstacle():
    rig = _assembly(
        "rig",
        [
            _link("base"),
            _link("bracket", located=True),
            _link("knob", connection=_connection("base"), how=_how()),
        ],
    )
    steps, notes, _, _ = _steps(rig)
    assert notes == [insertion_plan.not_checked_by_coordinates("bracket")]
    assert _by(steps, "insert", "knob")["obstacles"] == ["base", "bracket"]


def test_the_connection_direction_stands_in_for_a_missing_push_direction():
    rig = _assembly(
        "rig",
        [_link("base"), _link("cap", connection=_connection("base", direction=(0, 0, 2)), how=_how(direction=None))],
    )
    steps, _, _, _ = _steps(rig)
    assert steps[0]["direction"] == [0.0, 0.0, 1.0]


def test_a_nested_container_is_a_sequence_of_its_own_in_its_own_frame():
    tray = _assembly(
        "tray",
        [_link("floor"), _link("cell", connection=_connection("floor"), how=_how())],
        container=True,
    )
    top = _assembly(
        "top",
        [
            _link("chassis"),
            _link("tray", item=tray, connection=_connection("chassis"), how=_how()),
            _link("lid", connection=_connection("chassis"), how=_how()),
        ],
    )
    steps, _, _, _ = _steps(top)
    assert [(step["item"], step["frame"]) for step in steps] == [
        ("tray", ""),
        ("lid", ""),
        ("tray/cell", "tray"),
    ]
    # Inside the container only what the container held before it is in the way.
    assert _by(steps, "insert", "tray/cell")["obstacles"] == ["tray/floor"]
    assert _by(steps, "insert", "tray/cell")["target"] == "tray/floor"
    assert _by(steps, "insert", "lid")["obstacles"] == ["chassis", "tray"]


def test_a_declared_subassembly_is_one_item_and_its_verdict_is_taken_once():
    inner = _assembly("module", [_link("pcb"), _link("chip", connection=_connection("pcb"), how=_how())])
    bought = _assembly(
        "motor", [_link("can"), _link("shaft", connection=_connection("can"), how=_how())], purchasable=True
    )
    top = _assembly(
        "top",
        [
            _link("frame"),
            _link("module", item=inner, connection=_connection("frame"), how=_how()),
            _link("again", item=inner, connection=_connection("frame"), how=_how()),
            _link("motor", item=bought, connection=_connection("frame"), how=_how()),
        ],
    )
    steps, _, _, plan = _steps(top)
    # Nothing inside either is swept here.
    assert [step["item"] for step in steps] == ["module", "again", "motor"]
    taken = insertion_plan.subassemblies_to_take(plan)
    assert taken == [("module", inner)]
    assert insertion_plan.bought_whole(bought) and not insertion_plan.bought_whole(inner)


def _slide(lower, upper, value=0.0, axis=(1.0, 0.0, 0.0)):
    return FreeStep(PARAM_MOVE, axis, lower, upper, value, [{"side": None, "parameter": "moveX"}], None)


def _composition(*steps, base=None, outer=None):
    composition = Composition(base if base is not None else Location())
    composition.steps.extend(steps)
    if outer is not None:
        composition.place_within(outer)
    return composition


def _rail(composition, joint_type="prismatic"):
    joint = SimpleNamespace(type=joint_type, name="slide")
    return _assembly(
        "rail",
        [
            _link("base"),
            _link("carriage", connection=_connection("base"), how=_how(), joint=joint, composition=composition),
            _link("knob", connection=_connection("carriage"), how=_how()),
            _link("stop", connection=_connection("base"), how=_how()),
        ],
    )


def _travels(steps, item="carriage"):
    return [step for step in steps if step["kind"] == "travel" and step["item"] == item]


def test_a_limited_slide_is_swept_from_where_it_is_to_each_end_with_what_rides_on_it():
    composition = _composition(
        FixedStep(Location((0, 0, 10), (0, 0, 1), 0), "port"),
        _slide(0.0, 30.0, value=10.0),
    )
    steps, notes, _, _ = _steps(_rail(composition), {"tools": False})
    up, down = _travels(steps)
    for travel in (up, down):
        assert travel["moving"] == ["carriage", "knob"]
        assert travel["range"] == [0.0, 30.0]
        assert travel["obstacles"] is None and travel["joint"] == "slide"
        # It starts where it is assembled.
        assert Location(travel["start"]).translation == pytest.approx((0.0, 0.0, 0.0))
    assert up["vector"] == pytest.approx([20.0, 0.0, 0.0]) and up["values"] == [10.0, 30.0]
    assert down["vector"] == pytest.approx([-10.0, 0.0, 0.0]) and down["values"] == [10.0, 0.0]
    assert notes == []


def test_a_slide_assembled_at_one_end_is_swept_once():
    steps, _, _, _ = _steps(_rail(_composition(_slide(0.0, 3.0))), {"tools": False})
    (travel,) = _travels(steps)
    assert travel["values"] == [0.0, 3.0] and travel["vector"] == pytest.approx([3.0, 0.0, 0.0])


def test_a_slide_assembled_outside_its_range_starts_at_the_nearer_end():
    steps, _, _, _ = _steps(_rail(_composition(_slide(0.0, 3.0, value=5.0))), {"tools": False})
    (travel,) = _travels(steps)
    assert travel["values"] == [3.0, 0.0]
    assert Location(travel["start"]).translation == pytest.approx((-2.0, 0.0, 0.0))
    assert travel["vector"] == pytest.approx([-3.0, 0.0, 0.0])


def test_a_range_stated_about_the_reversed_axis_is_said_as_it_was_stated():
    slide = _slide(-3.0, 0.0, axis=(0.0, 0.0, 1.0))
    slide.source = [{"side": "to", "parameter": "moveZ", "reversed": True}]
    steps, _, _, _ = _steps(_rail(_composition(slide)), {"tools": False})
    (travel,) = _travels(steps)
    # 'moveZ' from 0 down to -3, which the declaration wrote as 0 to 3.
    assert travel["range"] == [0.0, 3.0] and travel["values"] == [0.0, 3.0]
    assert travel["vector"] == pytest.approx([0.0, 0.0, -3.0])


def test_a_slide_inside_a_rotated_placement_is_swept_along_where_it_points_there():
    composition = _composition(
        _slide(-5.0, 5.0),
        outer=Location((0, 0, 0), (0, 0, 1), 90),
    )
    steps, _, _, _ = _steps(_rail(composition), {"tools": False})
    up, down = _travels(steps)
    assert up["vector"] == pytest.approx([0.0, 5.0, 0.0], abs=1e-9)
    assert down["vector"] == pytest.approx([0.0, -5.0, 0.0], abs=1e-9)


def test_a_screw_is_swept_for_the_distance_its_turn_advances_it():
    turn = FreeStep(PARAM_TURN, (0.0, 0.0, 1.0), 0.0, 720.0, 0.0, [{"side": None, "parameter": "turnZ"}], None)
    advance = _slide(None, None, axis=(0.0, 0.0, 1.0))
    advance.follows, advance.ratio, advance.offset = turn, 10.0 / 360.0, 0.0
    steps, notes, _, _ = _steps(_rail(_composition(turn, advance), joint_type="screw"), {"tools": False})
    (travel,) = _travels(steps)
    assert travel["range"] == [0.0, 20.0]
    assert travel["vector"] == pytest.approx([0.0, 0.0, 20.0])
    assert notes == []


def test_a_hinge_an_unlimited_slide_and_a_ball_are_noted():
    hinge = _composition(FreeStep(PARAM_TURN, (0, 0, 1), -90.0, 90.0, 0.0, [], None))
    steps, notes, _, _ = _steps(_rail(hinge, "revolute"), {"tools": False})
    assert [step["kind"] for step in steps] == ["insert"] * 3
    assert notes == ["'carriage' turns on a hinge, which is not checked yet"]

    _, notes, _, _ = _steps(_rail(_composition(_slide(0.0, None)), "prismatic"), {"tools": False})
    assert notes == ["'carriage' slides without limits, so its travel is not checked"]

    ball = _composition(*(FreeStep(PARAM_TURN, axis, None, None, 0.0, [], None) for axis in ((1, 0, 0), (0, 1, 0))))
    _, notes, _, _ = _steps(_rail(ball, "ball"), {"tools": False})
    assert notes == ["'carriage' moves on a ball joint, which is not checked: only a straight slide is"]


def test_travel_can_be_turned_off():
    steps, notes, _, _ = _steps(_rail(_composition(_slide(0.0, 30.0))), {"travel": False, "tools": False})
    assert [step["kind"] for step in steps] == ["insert"] * 3
    assert notes == []
