#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'insertion' on 'data/qual_insertion', as 'pc qual test' asks it.

Each assembly there is put together in an order that works, or its twin in one
that does not: a board whose port faces sideways, so it would come in through a
wall; a board wider than the opening at the top of the tray, fitted after the
lips are on, and the same tray taking a narrower board on its carrier as one
piece; a screw whose tool the lid is in the way of, and a slot in the lid a
millimetre wider than the screw; a button that bottoms out half way through its
stroke, and one with room for all of it. The parts are basic shapes, so only
the check itself runs in the sandbox.
"""

import asyncio

import pytest

import partcad as pc
from partcad import assembly as assembly_module
from partcad.assembly import Assembly
from partcad.qual import highlight, report
from partcad.qual.topology import insertion
from partcad.qual.topology.insertion import InsertionTest

PACKAGE = "tests/partcad/unit/data/qual_insertion/partcad.yaml"


@pytest.fixture
def ctx():
    # Asked afresh: a verdict another run left in the cache says what it found
    # in that run's words, and a pass it left says nothing at all. The state
    # directory is the user's, as the other checks' tests leave it: the
    # sandbox the check runs in is kept there.
    config = pc.UserConfig()
    config.cache_bypass = True
    return pc.Context(PACKAGE, user_config=config)


def _insertion(ctx, name):
    shape = ctx.get_assembly("//:%s" % name)
    results = asyncio.run(report.run_async(ctx, shape, verify=True, subtypes=["topology"]))
    return {result.name: result for result in results}["insertion"]


def _texts(result, level=None):
    return [finding["text"] for finding in result.findings if level is None or finding.get("level") == level]


def test_a_board_whose_port_faces_sideways_would_come_in_through_a_wall(ctx):
    result = _insertion(ctx, "board_sideways")
    # Told, not failed, until the check is enforced.
    assert result.status == report.WARNED
    assert _texts(result) == [
        "'board' cannot go in along -X, as its connection to 'floor' says: it runs into 'wall_right' 21 mm before "
        "it is seated",
        "'board' cannot go in along -X, as its connection to 'floor' says: it runs into 'lip_right' 19 mm before "
        "it is seated",
    ]
    names = [artifact["name"] for artifact in result.artifacts]
    assert names == ["board_sideways/insertion/board+wall_right", "board_sideways/insertion/board+lip_right"]
    artifact = result.artifacts[0]
    assert artifact[highlight.FOCUS_KEY] == "board"

    # The board where it first touches the wall, 21 mm out along +X from its seat.
    shown = ctx.get_assembly("//:" + artifact["name"])
    assert [child.name for child in shown.children] == ["board", "wall_right", "shared"]
    assert shown.children[0].location.as_packed()[0] == pytest.approx([22.0, 0.0, 11.0], abs=0.1)
    assert shown.children[1].location.as_packed()[0] == pytest.approx([20.0, 0.0, 11.0], abs=1e-6)


def test_the_same_board_with_its_port_facing_down_into_the_open_top_goes_in(ctx):
    result = _insertion(ctx, "board_down")
    assert result.status == report.PASSED
    assert result.artifacts == []


def test_a_board_wider_than_the_opening_fitted_after_the_lips_runs_into_both(ctx):
    result = _insertion(ctx, "wide_board_alone")
    assert result.status == report.WARNED
    assert _texts(result) == [
        "'wide_board' cannot go in along -Z, as its connection to 'floor' says: it runs into '%s' 20 mm before it is "
        "seated" % lip
        for lip in ("lip_left", "lip_right")
    ]


def test_a_board_on_its_carrier_goes_in_through_the_top_as_one_piece(ctx):
    assert _insertion(ctx, "module").status == report.PASSED
    result = _insertion(ctx, "module_fitted")
    assert result.status == report.PASSED


def test_a_subassembly_that_cannot_be_put_together_is_said_to_be_so(ctx, monkeypatch):
    original = InsertionTest.test_cached

    async def module_fails(self, tests_to_run, ctx, shape, test_ctx={}):
        if shape.name == "module":
            return False
        return await original(self, tests_to_run, ctx, shape, test_ctx)

    monkeypatch.setattr(InsertionTest, "test_cached", module_fails)
    result = _insertion(ctx, "module_fitted")
    assert result.status == report.WARNED
    assert _texts(result) == ["'module' does not pass on its own"]


def test_a_manufacturable_assembly_fails_once_the_check_is_enforced_and_a_record_is_only_told(ctx, monkeypatch):
    monkeypatch.setattr(insertion, "ENFORCED", True)
    assert _insertion(ctx, "board_sideways").status == report.FAILED
    record = _insertion(ctx, "board_sideways_record")
    assert record.status == report.WARNED
    assert len(_texts(record)) == 2


def test_the_tool_for_a_screw_driven_with_the_lid_on_cannot_reach_it(ctx):
    result = _insertion(ctx, "screw_under_lid")
    assert result.status == report.WARNED
    assert _texts(result) == [
        "the tool that drives 'screw' (6 mm across, along -Z) cannot reach it: 'lid' is in the way"
    ]
    (artifact,) = result.artifacts
    assert artifact["name"] == "screw_under_lid/insertion/screw-tool+lid"
    assert artifact[highlight.FOCUS_KEY] == insertion.TOOL
    shown = ctx.get_assembly("//:" + artifact["name"])
    assert [child.name for child in shown.children] == ["screw", "lid", insertion.TOOL, "shared"]


def test_a_slot_a_millimetre_wider_than_the_screw_lets_its_tool_through(ctx):
    assert _insertion(ctx, "screw_under_slot").status == report.PASSED


def test_a_button_that_bottoms_out_half_way_through_its_stroke_is_said_where(ctx):
    result = _insertion(ctx, "button_close")
    assert result.status == report.WARNED
    # The range as the joint declares it: 0 to 3 mm down, though 'moveZ' runs up.
    assert _texts(result) == ["'cap' cannot travel its full range of 0 to 3 mm: at 1.5 mm it runs into 'panel'"]
    (artifact,) = result.artifacts
    assert artifact["name"] == "button_close/insertion/cap-travel+panel"
    shown = ctx.get_assembly("//:" + artifact["name"])
    # The cap where it stops: 1.5 mm down from where it is assembled.
    assert shown.children[0].location.as_packed()[0] == pytest.approx([0.0, 0.0, 3.0], abs=0.1)


def test_a_button_with_room_for_its_whole_stroke_passes(ctx):
    assert _insertion(ctx, "button_clear").status == report.PASSED


class _MemoryCache:
    """A verdict cache that keeps what it is given, for as long as the test."""

    def __init__(self):
        self.entries = {}

    async def read_data_async(self, shape_hash, keys):
        return {k: self.entries.get((shape_hash, k), []) for k in keys}

    async def write_data_async(self, shape_hash, data):
        for key, value in data.items():
            self.entries[(shape_hash, key)] = value


def test_a_verdict_is_read_back_with_what_it_left_behind(ctx, monkeypatch):
    cache = _MemoryCache()
    monkeypatch.setattr(ctx, "cache_tests", cache)
    shape = ctx.get_assembly("//:button_close")
    assert asyncio.run(InsertionTest().test_cached([], ctx, shape, {})) is True
    assert len(cache.entries) == 1

    async def not_again(*args, **kwargs):
        raise AssertionError("the sandbox was asked again")

    monkeypatch.setattr(Assembly, "get_insertion_async", not_again)
    test = InsertionTest()
    assert asyncio.run(test.test_cached([], ctx, shape, {})) is True


def test_a_verdict_reached_without_looking_at_everything_is_not_kept(ctx, monkeypatch):
    cache = _MemoryCache()
    monkeypatch.setattr(ctx, "cache_tests", cache)

    async def partly(self, ctx, steps, **kwargs):
        return {
            "success": True,
            "steps": len(steps),
            "parts": 6,
            "blocked": [],
            "indeterminate": [{"step": 0, "item": "board", "reason": "a boolean did not complete"}],
            "unchecked": [],
        }

    monkeypatch.setattr(Assembly, "get_insertion_async", partly)
    shape = ctx.get_assembly("//:board_down")
    assert asyncio.run(InsertionTest().test_cached([], ctx, shape, {})) is True
    assert cache.entries == {}


def test_a_check_that_runs_out_of_time_says_what_it_did_not_check_and_is_not_kept(ctx, monkeypatch):
    """No time at all: no part's way in is looked at, which is said, and nothing is remembered; and the client
    is told to wait for as long as the check may take."""
    cache = _MemoryCache()
    monkeypatch.setattr(ctx, "cache_tests", cache)
    monkeypatch.setattr(insertion, "DEFAULT_BUDGET", 1e-9)
    windows = []
    real = assembly_module.pc_logging.Timeout

    def timeout(seconds, package, item=None, reason=None):
        windows.append((seconds, item, reason))
        return real(seconds, package, item, reason)

    monkeypatch.setattr(assembly_module.pc_logging, "Timeout", timeout)
    shape = ctx.get_assembly("//:board_sideways")
    test = InsertionTest()
    assert asyncio.run(test.test_cached([], ctx, shape, {})) is True
    assert cache.entries == {}
    assert (
        1e-9 + assembly_module.INSERTION_WINDOW_MARGIN,
        "board_sideways",
        "checking how 'board_sideways' is put together",
    ) in windows

    result = _insertion(ctx, "board_sideways")
    assert result.status == report.PASSED
    assert (
        "the check stopped after 1e-09 s with 5 of its 5 steps not checked: 'wall_left' going in, 'wall_right' "
        "going in, 'lip_left' going in, 'lip_right' going in, 'board' going in; an assembly that declares "
        "'timeout:' is given that long"
    ) in _texts(result)


def test_the_time_the_check_is_given_is_what_the_assembly_declares_building_it_may_take():
    class _Declares:
        timeout = 900

    class _Silent:
        timeout = None

    assert InsertionTest.budget(_Declares()) == 900.0
    assert InsertionTest.budget(_Silent()) == insertion.DEFAULT_BUDGET
    steps = [
        {"kind": "insert", "item": "board"},
        {"kind": "tool", "item": "screw"},
        {"kind": "travel", "item": "cap"},
    ]
    assert InsertionTest.unfinished_message(120, steps, 9) == (
        "the check stopped after 120 s with 3 of its 9 steps not checked: 'board' going in, the tool for "
        "'screw', 'cap' travelling; an assembly that declares 'timeout:' is given that long"
    )
    many = [{"kind": "insert", "item": "part-%d" % k} for k in range(7)]
    assert InsertionTest.unfinished_message(120, many, 7).endswith(
        "'part-4' going in, ...; an assembly that declares 'timeout:' is given that long"
    )


def test_it_does_not_ask_what_is_not_an_assembly(ctx):
    part = ctx.get_part("//:board")
    results = asyncio.run(report.run_async(ctx, part, verify=True, subtypes=["topology"]))
    assert "insertion" not in {result.name for result in results if result.status != report.NOT_APPLICABLE}
