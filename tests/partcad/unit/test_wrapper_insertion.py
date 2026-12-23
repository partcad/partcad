#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The insertion wrapper, asked in-process the way 'test_wrapper_interference.py' asks its neighbour.

The core works out the steps -- which item comes in along which direction past
what -- and this is handed them with the tree. What is checked here is what only
the wrapper can get right: that a sweep finds what is in the way and how far
from the seat, that what a joint excuses is never measured, that an overlap at
the seat is left to 'interference', and that a step written inside a rotated
container is read in that container's frame.
"""

import os
import sys

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

import partcad as pc
from partcad import shape_envelope

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import assembly_tree  # noqa: E402
import ocp_serialize  # noqa: E402
import swept_volume  # noqa: E402
import wrapper_insertion  # noqa: E402

DOWN = [0.0, 0.0, -1.0]


def _box(x, y, z, dx, dy, dz):
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), dx, dy, dz).Shape()


def _cylinder(x, y, z, r, h):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 0, 1)), r, h).Shape()


def _part(label, shape):
    return ocp_serialize.encode_shape(shape, name="//pkg:" + label, label=label)


def _group(label, children, location=None):
    node = ocp_serialize.encode_assembly(children, name="//pkg:" + label, label=label)
    if location is not None:
        node["location"] = location
    return node


def _wire(request):
    """'request' as the wrapper reads it: written by the core, and read back undecoded."""
    return ocp_serialize.deserialize_raw(shape_envelope.serialize(request, share=True))


def _check(children, steps, **request):
    request["tree"] = ocp_serialize.encode_assembly(children, name="asm")
    request["steps"] = steps
    return wrapper_insertion.process(None, _wire(request))


def _base():
    return _part("base", _box(-5, -5, -2, 20, 20, 2))


def _board():
    """10 x 10 x 2, seated on the base at z = 0..2."""
    return _part("board", _box(0, 0, 0, 10, 10, 2))


def _wall(z=6.0):
    """A plate across the board's way down, its underside at 'z'."""
    return _part("wall", _box(-5, -5, z, 20, 20, 1))


def _insert(item="board", obstacles=("base", "wall"), direction=DOWN, min_length=3.0, frame=""):
    return {
        "kind": "insert",
        "item": item,
        "frame": frame,
        "direction": list(direction),
        "min_length": min_length,
        "obstacles": list(obstacles),
        "target": "base",
    }


def test_a_plate_across_the_way_in_blocks_the_item_where_it_first_touches():
    result = _check([_base(), _wall(), _board()], [_insert()])
    assert result["success"], result
    assert result["indeterminate"] == []
    [blocked] = result["blocked"]
    assert (blocked["kind"], blocked["item"], blocked["a"], blocked["b"]) == ("insert", "board", "board", "wall")
    # Coming down from above, the board's underside (z=0 seated) meets the wall's top, at z=7.
    assert abs(blocked["distance"] - 7.0) < 0.1


def test_landing_on_what_it_connects_to_is_clear():
    result = _check([_base(), _board()], [_insert(obstacles=["base"])])
    assert result["success"], result
    assert result["blocked"] == [] and result["indeterminate"] == []


def test_a_wrong_way_round_port_runs_the_item_into_its_target():
    """In from below, through the base it sits on: the base is in the way like anything else."""
    result = _check([_base(), _board()], [_insert(obstacles=["base"], direction=[0.0, 0.0, 1.0])])
    assert [(b["a"], b["b"]) for b in result["blocked"]] == [("board", "base")]


def test_the_sweep_reaches_past_an_obstacle_further_out_than_its_push_distance():
    result = _check([_base(), _wall(z=40.0), _board()], [_insert(min_length=3.0)])
    assert [b["b"] for b in result["blocked"]] == ["wall"]
    assert abs(result["blocked"][0]["distance"] - 41.0) < 0.1


def test_an_excused_pair_is_never_measured(monkeypatch):
    asked = []
    real = swept_volume.common_volume

    def common(a, b):
        asked.append(round(assembly_tree.box(b).Get()[2], 3))
        return real(a, b)

    monkeypatch.setattr(swept_volume, "common_volume", common)
    result = _check([_base(), _wall(), _board()], [_insert()], excused=[["board", "wall"]])
    assert result["blocked"] == []
    assert 6.0 not in asked  # the wall, whose underside is at z=6
    assert -2.0 in asked  # the base still is


def test_a_pair_that_overlaps_where_it_is_seated_is_left_to_interference():
    """The wall cuts through the seated board: interference reports that, and insertion does not again."""
    result = _check([_base(), _wall(z=1.0), _board()], [_insert()])
    assert result["blocked"] == []


def test_a_step_written_in_a_rotated_container_is_read_in_that_container():
    """The container turns everything a quarter about X: its -Z is the root's +Y."""
    turned = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], 90.0]
    group = _group("box", [_base(), _wall(), _board()], location=turned)
    steps = [_insert(item="box/board", obstacles=["box/base", "box/wall"], frame="box")]
    result = _check([group], steps)
    assert [(b["a"], b["b"]) for b in result["blocked"]] == [("box/board", "box/wall")]
    assert abs(result["blocked"][0]["distance"] - 7.0) < 0.1
    assert [round(c, 6) + 0.0 for c in result["blocked"][0]["direction"]] == [0.0, 1.0, 0.0]

    # Read in the root's frame instead, the same step comes in along the root's -Z, beside the plate.
    steps[0]["frame"] = ""
    assert _check([group], steps)["blocked"] == []


def _screw():
    """A 6 mm fastener standing on the base, z = 0..12, its axis at (5, 5)."""
    return _part("screw", _cylinder(5, 5, 0, 3, 12))


def _lid(hole=None):
    lid = _box(-5, -5, 20, 20, 20, 2)
    if hole is not None:
        lid = BRepAlgoAPI_Cut(lid, _cylinder(5, 5, 19, hole / 2.0, 4)).Shape()
    return _part("lid", lid)


def _tool(obstacles=("base", "lid")):
    return {
        "kind": "tool",
        "item": "screw",
        "frame": "",
        "point": [5.0, 5.0, 0.0],
        "direction": list(DOWN),
        "obstacles": list(obstacles),
    }


def test_a_lid_with_no_hole_keeps_the_tool_from_the_fastener():
    result = _check([_base(), _lid(), _screw()], [_tool()])
    assert result["success"], result
    [blocked] = result["blocked"]
    assert (blocked["kind"], blocked["b"]) == ("tool", "lid")
    assert abs(blocked["diameter"] - 6.0) < 0.05


def test_a_hole_wider_than_the_tool_lets_it_through():
    result = _check([_base(), _lid(hole=7.0), _screw()], [_tool()])
    assert result["blocked"] == [] and result["indeterminate"] == []


def test_what_a_nut_is_driven_onto_is_not_in_its_tools_way():
    """A ring on a bolt standing up through it: the socket goes over the bolt."""
    bolt = _part("bolt", _cylinder(5, 5, -2, 1.5, 30))
    nut = _part("nut", BRepAlgoAPI_Cut(_cylinder(5, 5, 0, 5, 4), _cylinder(5, 5, -1, 1.5, 6)).Shape())
    tool = dict(_tool(obstacles=("bolt",)), item="nut", point=[5.0, 5.0, 0.0])
    [blocked] = _check([bolt, nut], [tool])["blocked"]
    assert blocked["b"] == "bolt"
    assert _check([bolt, nut], [dict(tool, excused=[["nut", "bolt"]])])["blocked"] == []


def test_links_of_one_name_are_each_moved_on_their_own_past_the_others():
    """Two screws nobody named, so both are called 'screw': each is 'screw~1' or 'screw~2' to a step."""
    left = _part("screw", _cylinder(5, 5, 0, 3, 12))
    right = _part("screw", _cylinder(40, 5, 0, 3, 12))
    lid = _part("lid", _box(30, -5, 20, 20, 20, 2))
    tools = [
        dict(_tool(obstacles=("lid", "screw~2")), item="screw~1"),
        dict(_tool(obstacles=("lid", "screw~1")), item="screw~2", point=[40.0, 5.0, 0.0]),
    ]
    blocked = _check([lid, left, right], tools)["blocked"]
    # Each tool as wide as its own screw, and only the right one under the lid.
    assert [(b["item"], b["b"], round(b["diameter"], 1)) for b in blocked] == [("screw~2", "lid", 6.0)]


def test_a_pair_a_joint_excuses_by_name_is_excused_for_every_link_of_that_name():
    near = _part("screw", _cylinder(5, 5, 0, 3, 12))
    far = _part("screw", _cylinder(40, 5, 0, 3, 12))
    wall = _part("wall", _box(-5, -5, 20, 60, 20, 1))
    steps = [
        _insert(item="screw~1", obstacles=["wall"], min_length=3.0),
        _insert(item="screw~2", obstacles=["wall"], min_length=3.0),
    ]
    assert len(_check([wall, near, far], steps)["blocked"]) == 2
    assert _check([wall, near, far], steps, excused=[["screw", "wall"]])["blocked"] == []


def test_a_pair_reported_on_the_way_in_is_not_reported_again_for_the_tool():
    steps = [_insert(item="screw", obstacles=["base", "lid"]), _tool()]
    result = _check([_base(), _lid(), _screw()], steps)
    assert [(b["kind"], b["b"]) for b in result["blocked"]] == [("insert", "lid")]


def _cap():
    """A button cap, 10 x 10 x 4 at z = 0..4, assembled at the top of its stroke."""
    return _part("cap", _box(0, 0, 0, 10, 10, 4))


def _travel(stroke=3.0):
    return {
        "kind": "travel",
        "item": "cap",
        "frame": "",
        "moving": ["cap"],
        "start": [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0],
        "vector": [0.0, 0.0, -stroke],
        "range": [0.0, stroke],
        "obstacles": None,
    }


def test_a_button_that_bottoms_out_before_the_end_of_its_stroke_is_reported_where():
    result = _check([_part("panel", _box(-5, -5, -2.5, 20, 20, 1)), _cap()], [_travel()])
    [blocked] = result["blocked"]
    assert (blocked["kind"], blocked["b"]) == ("travel", "panel")
    assert abs(blocked["at"] - 1.5) < 0.1


def test_where_a_travel_is_stopped_is_read_off_the_values_it_runs_between():
    # Swept from where it is assembled (no 'start': the identity), towards the
    # low end of a range declared the other way round.
    step = dict(_travel(), values=[0.0, -3.0])
    del step["start"]
    result = _check([_part("panel", _box(-5, -5, -2.5, 20, 20, 1)), _cap()], [step])
    [blocked] = result["blocked"]
    assert abs(blocked["at"] + 1.5) < 0.1


def test_a_button_with_room_for_its_whole_stroke_is_clear():
    result = _check([_part("panel", _box(-5, -5, -4.5, 20, 20, 1)), _cap()], [_travel()])
    assert result["blocked"] == [] and result["indeterminate"] == []


def test_a_part_that_is_not_a_solid_is_said_to_be_unchecked():
    from OCP.BRep import BRep_Builder
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS_Shell

    shell = TopoDS_Shell()
    builder = BRep_Builder()
    builder.MakeShell(shell)
    explorer = TopExp_Explorer(_box(0, 0, 30, 5, 5, 5), TopAbs_FACE)
    explorer.Next()  # an open box: five faces of six
    while explorer.More():
        builder.Add(shell, explorer.Current())
        explorer.Next()
    result = _check([_base(), _part("sheet", shell), _board()], [_insert(obstacles=["base", "sheet"])])
    assert result["unchecked"] == ["sheet"]
    assert result["blocked"] == []


def test_a_location_comes_back_in_the_form_it_went():
    location = ocp_serialize.toploc_from_packed([[1.0, 2.0, 3.0], [0.0, 0.0, 1.0], 30.0])
    translation, axis, angle = wrapper_insertion._packed(location)
    assert [round(c, 9) for c in translation] == [1.0, 2.0, 3.0]
    assert [round(c, 9) for c in axis] == [0.0, 0.0, 1.0]
    assert abs(angle - 30.0) < 1e-9


def test_what_is_kept_places_the_item_where_it_first_touches():
    result = _check([_base(), _wall(), _board()], [_insert()], keep_common=True)
    [blocked] = result["blocked"]
    assert blocked["solids"]
    translation, _, angle = blocked["moved"]
    assert abs(translation[2] - 7.0) < 0.1 and abs(angle) < 1e-9


def test_steps_the_time_runs_out_before_are_named_and_not_answered():
    """A budget too small for anything: no step is started, and none is called clear."""
    result = _check([_base(), _wall(), _board()], [_insert(), _insert()], budget=1e-9)
    assert result["success"], result
    assert result["unfinished"] == [0, 1]
    assert result["blocked"] == [] and result["indeterminate"] == []


def test_a_step_the_time_runs_out_in_is_not_answered_and_the_rest_are_not_started(monkeypatch):
    """The clock moves ten seconds each time it is read, against a budget of fifteen: the first step
    starts in time and runs out before its first boolean."""
    now = [0.0]

    def monotonic():
        now[0] += 10.0
        return now[0]

    monkeypatch.setattr(wrapper_insertion.time, "monotonic", monotonic)
    booleans = []
    real = swept_volume.common_volume
    monkeypatch.setattr(swept_volume, "common_volume", lambda a, b: booleans.append(1) or real(a, b))
    result = _check([_base(), _wall(), _board()], [_insert(), _insert()], budget=15)
    assert result["unfinished"] == [0, 1]
    assert result["blocked"] == [] and booleans == []


def test_with_no_budget_every_step_is_answered():
    result = _check([_base(), _wall(), _board()], [_insert(), _insert()])
    assert result["unfinished"] == []
    assert [b["step"] for b in result["blocked"]] == [0, 1]


def _grooved_screw():
    """A 3 mm screw 6 mm long, seated at z = 0..6, with one groove of its thread at z = 1..1.5."""
    groove = BRepAlgoAPI_Cut(_cylinder(0, 0, 1.0, 1.5, 0.5), _cylinder(0, 0, 1.0, 1.2, 0.5)).Shape()
    return _part("screw", BRepAlgoAPI_Cut(_cylinder(0, 0, 0, 1.5, 6), groove).Shape())


def _tapped_block():
    """What the screw screws into: a block with a 3 mm hole, and a tooth of its thread in the screw's groove."""
    block = BRepAlgoAPI_Cut(_box(-5, -5, 0, 10, 10, 3), _cylinder(0, 0, 0, 1.5, 3)).Shape()
    tooth = BRepAlgoAPI_Cut(_cylinder(0, 0, 1.1, 1.5, 0.3), _cylinder(0, 0, 1.1, 1.25, 0.3)).Shape()
    return _part("block", BRepAlgoAPI_Fuse(block, tooth).Shape())


def _screw_in(threaded, obstacles=("block",)):
    step = _insert(item="screw", obstacles=obstacles)
    step["target"] = "plate"
    if threaded:
        step["threaded"] = True
    return step


def test_a_thread_is_not_in_the_way_of_the_thread_it_screws_into_whatever_part_it_is_in():
    """Driven through a clearance hole of what it connects to and into a part behind it, no declaration names:
    what it meets only within the room it takes at its seat is thread meeting thread."""
    result = _check([_tapped_block(), _grooved_screw()], [_screw_in(threaded=True)])
    assert result["success"], result
    assert result["blocked"] == [] and result["indeterminate"] == []


def test_the_same_shapes_pushed_in_rather_than_screwed_in_are_in_each_others_way():
    result = _check([_tapped_block(), _grooved_screw()], [_screw_in(threaded=False)])
    assert [(b["a"], b["b"]) for b in result["blocked"]] == [("screw", "block")]


def test_a_thread_is_still_stopped_by_what_is_in_its_way_above_its_seat():
    plate = _part("plate", _box(-5, -5, 8, 10, 10, 1))
    result = _check(
        [_tapped_block(), plate, _grooved_screw()], [_screw_in(threaded=True, obstacles=("block", "plate"))]
    )
    assert [(b["a"], b["b"]) for b in result["blocked"]] == [("screw", "plate")]


def test_a_part_whose_way_in_meets_nobody_s_box_is_not_swept_at_all(monkeypatch):
    """Clear without a face split or a prism built: what OCCT could not sweep cannot leave it unchecked."""

    def never(*args, **kwargs):
        raise AssertionError("swept")

    monkeypatch.setattr(swept_volume, "split_for", never)
    far = _part("far", _box(500, 500, 500, 5, 5, 5))
    result = _check([_base(), far, _board()], [_insert(obstacles=["far"])])
    assert result["success"], result
    assert result["blocked"] == [] and result["indeterminate"] == []
