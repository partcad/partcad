#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`part_loads.py`, the helper the `cae-fea-from-sim` skill ships beside its `SKILL.md`.

It is arithmetic on poses, and an agent reading its answer has no way to tell a
wrong frame from a right one: a load turned the wrong way is still three
plausible numbers. So each case here is a pose worked out by hand.

It is loaded from the skills library rather than imported, because it is not a
module of any package -- `pc init` copies it into a user's repository beside the
skill -- and without writing bytecode, so that running the tests leaves nothing
in the library for the wheel or `pc init` to carry along.
"""

import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

HELPER = Path(__file__).resolve().parents[3] / "ai-agents" / "common" / "skills" / "cae-fea-from-sim" / "part_loads.py"


@pytest.fixture(scope="module")
def part_loads():
    spec = importlib.util.spec_from_file_location("part_loads", HELPER)
    module = importlib.util.module_from_spec(spec)
    written = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = written
    return module


def close(a, b, tolerance=1e-6):
    return all(abs(x - y) <= tolerance for x, y in zip(a, b)) and len(a) == len(b)


# A quarter turn about Z, 'w x y z'.
QUARTER_Z = [0.7071067811865476, 0.0, 0.0, 0.7071067811865476]


def run(**overrides):
    """One run: the body 'arm' at (100, 0, 0), turned a quarter about Z, at rest under a 9.81 gravity.

    'gear' is welded into it 10 mm along the body's X and turned a further
    quarter about Z there, so in the world it sits at (100, 10, 0) and is turned
    half a turn: its X is the world's -X, its Y the world's -Y.
    """
    reading = {
        "time": 1.0,
        "bodies": {
            "arm": {
                "pos": [100.0, 0.0, 0.0],
                "quat": QUARTER_Z,
                "mass": 2.0,
                "acc": [0.0, 0.0, 0.0],
                "loads": [
                    # Held at its origin against its weight, and against the moment of
                    # the weight's lever.
                    {
                        "kind": "fixed",
                        "from": "world",
                        "at": [100.0, 0.0, 0.0],
                        "force": [0.0, 0.0, 19.62],
                        "torque": [0.0, 0.0, 0.0],
                    },
                    {
                        "kind": "gravity",
                        "from": "arm",
                        "at": [100.0, 0.0, 0.0],
                        "force": [0.0, 0.0, -19.62],
                        "torque": [0.0, 0.0, 0.0],
                    },
                    # A push along the world's X, 1 N*m about its Z, at the gear's origin.
                    {
                        "kind": "joint",
                        "from": "hand",
                        "joint": "wrist",
                        "at": [100.0, 10.0, 0.0],
                        "force": [5.0, 0.0, 0.0],
                        "torque": [0.0, 0.0, 1.0],
                    },
                ],
            },
            "hand": {"pos": [0.0, 0.0, 0.0], "quat": [1.0, 0.0, 0.0, 0.0], "loads": []},
        },
    }
    result = {
        "gravity": [0.0, 0.0, -9.81],
        "before": reading,
        "after": reading,
        "samples": [reading],
        "parts": {
            "subject/arm/gear": {
                "part": "//pub/vendor:motion/gear",
                "body": "arm",
                "placement": [[10.0, 0.0, 0.0], [0.0, 0.0, 1.0], 90.0],
            },
            "subject/arm/plate": {"part": "//pub/vendor:plate", "body": "arm", "placement": None},
            "subject/hand/plate": {"part": "//pub/vendor:plate", "body": "hand", "placement": None},
        },
    }
    result.update(overrides)
    return result


def test_a_load_is_stated_where_it_acts_and_which_way_it_points_in_the_part_s_frame(part_loads):
    answer = part_loads.loads(run(), "subject/arm/gear")
    assert close(answer["pose"]["pos"], [100.0, 10.0, 0.0])
    wrist = [load for load in answer["loads"] if load["joint"] == "wrist"][0]
    # At the part's origin; the world's +X is the part's -X; Z is Z both ways.
    assert close(wrist["at"], [0.0, 0.0, 0.0])
    assert close(wrist["force"], [-5.0, 0.0, 0.0])
    assert close(wrist["torque"], [0.0, 0.0, 1.0])
    assert wrist["kind"] == "joint" and wrist["from"] == "hand"


def test_the_part_s_gravity_is_the_scene_s_less_the_body_s_acceleration_in_its_frame(part_loads):
    result = run()
    # Accelerating at 2 m/s^2 along the world's +Y: flung 2 m/s^2 along the
    # world's -Y, which is the part's +Y.
    result["after"] = json.loads(json.dumps(result["after"]))
    result["after"]["bodies"]["arm"]["acc"] = [0.0, 2.0, 0.0]
    answer = part_loads.loads(result, "gear")
    assert close(answer["gravity"], [0.0, 0.0, -9.81])
    assert close(answer["acceleration"], [0.0, -2.0, 0.0])
    assert close(answer["apparent_gravity"], [0.0, 2.0, -9.81])


def test_on_a_turning_body_the_part_s_gravity_is_where_the_part_is(part_loads):
    """A turn a second about Z, the centre of mass 10 mm from the gear: the gear is flung outward."""
    result = run()
    result["after"] = json.loads(json.dumps(result["after"]))
    arm = result["after"]["bodies"]["arm"]
    arm.update({"com": [100.0, 0.0, 0.0], "angvel": [0.0, 0.0, 360.0], "angacc": [0.0, 0.0, 0.0]})
    answer = part_loads.loads(result, "gear")
    # Centripetal: omega^2 r toward the centre of mass, the world's -Y here;
    # the part is turned half a turn, so that is its +Y.
    inward = (2.0 * math.pi) ** 2 * 0.010
    assert close(answer["acceleration"], [0.0, inward, 0.0])
    assert close(answer["apparent_gravity"], [0.0, -inward, -9.81])

    # And turning faster: alpha x r, along the world's -X at the part, its +X.
    arm.update({"angvel": [0.0, 0.0, 0.0], "angacc": [0.0, 0.0, 360.0]})
    answer = part_loads.loads(result, "gear")
    assert close(answer["acceleration"], [2.0 * math.pi * 0.010, 0.0, 0.0])


def test_the_loads_add_up_about_the_part_s_origin(part_loads):
    answer = part_loads.loads(run(), "gear")
    # The weight and the weld cancel. The push, 5 N along the part's -X at its
    # origin, has no lever; the weld and the weight do, but cancel each other.
    assert close(answer["total"]["force"], [-5.0, 0.0, 0.0])
    assert close(answer["total"]["torque"], [0.0, 0.0, 1.0])


def test_a_part_is_found_by_its_path_by_the_end_of_one_or_by_the_part_it_is(part_loads):
    result = run()
    assert part_loads.find_part(result, "subject/arm/gear")[0] == "subject/arm/gear"
    assert part_loads.find_part(result, "arm/gear")[0] == "subject/arm/gear"
    assert part_loads.find_part(result, "motion/gear")[0] == "subject/arm/gear"
    assert part_loads.find_part(result, "//pub/vendor:motion/gear")[0] == "subject/arm/gear"


def test_a_part_placed_twice_has_to_be_named_by_its_path(part_loads):
    with pytest.raises(SystemExit, match="2 placements.*subject/arm/plate, subject/hand/plate"):
        part_loads.find_part(run(), "plate")


def test_a_run_that_says_nothing_about_its_parts_says_why(part_loads):
    with pytest.raises(SystemExit, match="does not report loads"):
        part_loads.loads(run(parts=None), "gear")


def test_a_point_of_one_part_is_put_in_another_s_frame(part_loads):
    # The hand's plate is at the world's origin, unturned: its (100, 10, 5) is
    # the gear's origin, 5 mm up.
    assert close(part_loads.point(run(), "hand/plate", "gear", [100.0, 10.0, 5.0]), [0.0, 0.0, 5.0])
    # And its +Y, the world's, is the gear's -Y.
    assert close(part_loads.point(run(), "hand/plate", "gear", [0.0, 1.0, 0.0], direction=True), [0.0, -1.0, 0.0])


def test_a_reading_is_before_after_or_a_sample_by_its_index(part_loads):
    assert part_loads.loads(run(), "gear", which="0")["reading"] == "0"
    with pytest.raises(SystemExit, match="No reading '7'"):
        part_loads.loads(run(), "gear", which="7")


def test_the_run_is_found_in_what_pc_sim_json_prints(part_loads):
    document = {
        "simulations": [
            {"simulation": "dropped", "result": run(), "error": None},
            {"simulation": "held", "result": None, "error": "the engine was not found"},
        ]
    }
    with pytest.raises(SystemExit, match="2 simulations here"):
        part_loads.run_of(document)
    assert part_loads.run_of(document, "dropped")["parts"]
    with pytest.raises(SystemExit, match="'held' did not run: the engine was not found"):
        part_loads.run_of(document, "held")


def test_the_run_is_found_in_what_pc_cae_multibody_json_prints(part_loads):
    document = [
        {"scenario": "dropped", "result": run(), "before": {}, "after": {}, "error": None},
        {"scenario": "held", "result": None, "error": "the engine was not found"},
    ]
    with pytest.raises(SystemExit, match="2 simulations here"):
        part_loads.run_of(document)
    assert part_loads.run_of(document, "dropped")["parts"]
    assert part_loads.simulation_of(document[:1]) == "dropped"
    with pytest.raises(SystemExit, match="'held' did not run: the engine was not found"):
        part_loads.run_of(document, "held")


def test_one_entry_of_the_list_is_read_and_so_is_an_engine_that_reports_a_result(part_loads):
    """An entry says 'before', 'after' and 'result'; an engine may report a 'result' of its own."""
    entry = {"scenario": "dropped", "error": None, "before": run()["before"], "after": run()["after"], "result": run()}
    assert part_loads.run_of(entry)["parts"] and part_loads.simulation_of(entry) == "dropped"
    assert part_loads.loads(entry, "gear")["scenario"] == "dropped"
    of_old = {"simulation": "dropped", "result": run()}
    assert part_loads.run_of(of_old)["parts"] and part_loads.simulation_of(of_old) == "dropped"
    raw = {**run(), "result": "settled"}
    assert part_loads.run_of(raw) is raw and part_loads.simulation_of(raw) is None
    failed = {"scenario": "held", "error": "the engine was not found", "before": None, "after": None, "result": None}
    with pytest.raises(SystemExit, match="'held' did not run: the engine was not found"):
        part_loads.run_of(failed)


def test_the_command_line_reads_a_list_of_runs_past_a_log(part_loads, tmp_path, capsys):
    captured = tmp_path / "sim.json"
    listed = json.dumps([{"scenario": "dropped", "result": run()}], indent=2)
    captured.write_text("2026-10-19T06:00:00.000Z INFO:partcad:a line [of the log]\n" + listed, encoding="utf-8")
    part_loads.main(["loads", str(captured), "arm/gear"])
    assert json.loads(capsys.readouterr().out)["part"]["label"] == "subject/arm/gear"


def test_the_command_line_reads_past_a_log_on_the_same_stream(part_loads, tmp_path, capsys):
    captured = tmp_path / "sim.json"
    captured.write_text(
        "2026-10-19T06:00:00.000Z INFO:partcad:a line of the log\n"
        + json.dumps({"simulations": [{"simulation": "dropped", "result": run()}]}, indent=2),
        encoding="utf-8",
    )
    part_loads.main(["loads", str(captured), "arm/gear"])
    printed = json.loads(capsys.readouterr().out)
    assert printed["part"]["body"] == "arm"
    assert close(printed["apparent_gravity"], [0.0, 0.0, -9.81])


def test_the_loads_say_what_the_scenario_they_become_is_called(part_loads):
    """After the simulation, and the reading for any reading but the one the skill reads."""
    document = {"simulations": [{"simulation": "dropped", "result": run(), "error": None}]}
    assert part_loads.loads(document, "gear")["scenario"] == "dropped"
    assert part_loads.loads(document, "gear", which="before")["scenario"] == "dropped-before"
    # One run's result names no simulation of its own.
    assert part_loads.loads(run(), "gear")["scenario"] == "simulated"


def test_a_sample_s_scenario_is_named_after_when_it_was(part_loads):
    assert part_loads.scenario_name("dropped", "3", 0.02) == "dropped-t0.02"
    assert part_loads.scenario_name("dropped", "3", None) == "dropped-3"
    assert part_loads.scenario_name("held in place", "after") == "held-in-place"


def test_a_simulation_named_after_a_key_gives_a_scenario_that_is_not(part_loads):
    """A section holding 'load:' is read as the conditions themselves, so no scenario may be called that."""
    assert part_loads.scenario_name("load") == "sim-load"
    assert part_loads.scenario_name("fix", "before") == "fix-before"
    assert part_loads.scenario_name("loaded") == "loaded"


def test_the_reserved_names_are_partcad_s(part_loads):
    """Spelt out beside the skill, which runs on the standard library alone, and held to 'partcad.cae' here."""
    from partcad import cae

    assert part_loads.RESERVED_SCENARIO_NAMES == cae.reserved_names()


def test_two_samples_are_never_given_one_name(part_loads):
    assert part_loads.scenario_name("dropped", "3", 1e-07) != part_loads.scenario_name("dropped", "4", 2e-07)
    assert part_loads.scenario_name("dropped", "3", 1e-07) == "dropped-t1e-07"
    assert part_loads.scenario_name("dropped", "3", 1e20) == "dropped-t1e20"


# A roof 2 m up, turned a quarter about Z, and a post under it, in a flow of two points.
def blown(**overrides):
    def point(name, push):
        return {
            "point": name,
            "measurements": {
                "bodies": {
                    # About the reference's point, 1 m up: half of the push comes a metre over it.
                    "roof": {"force": [push, 0.0, 300.0], "moment": [0.0, push, 0.0]},
                    "post": {"force": [20.0, 0.0, 0.0], "moment": [0.0, 0.0, 0.0]},
                }
            },
        }

    entry = {
        "scenario": "storm",
        "implementation": "//solver:cfd",
        "error": None,
        "measurements": {"bodies": [{}, {}]},
        "reference": {"point": [0.0, 0.0, 1000.0], "length": 500.0},
        "parts": {
            "roof": {"part": "//yard:roof", "placement": [[0, 0, 2000], [0, 0, 1], 90]},
            "post": {"part": "//yard:post", "placement": [[0, 0, 0], [0, 0, 1], 0]},
        },
        "points": [point("yaw=0", 100.0), point("yaw=45", 200.0)],
    }
    return {**entry, **overrides}


def test_what_a_flow_pushes_a_member_with_is_said_in_its_own_frame(part_loads):
    found = part_loads.flow([blown()], ["roof"])
    first, second = found["points"]
    # The world's +X is the roof's -Y; the push goes through its origin, so nothing turns it there.
    assert close(first["force"], [0.0, -100.0, 300.0]) and close(first["moment"], [0.0, 0.0, 0.0])
    assert close(second["force"], [0.0, -200.0, 300.0])
    assert found["largest"] == "yaw=45" and found["scenario"] == "storm-yaw45"
    assert found["frame"]["label"] == "roof" and found["implementation"] == "//solver:cfd"


def test_members_are_taken_together_in_the_frame_and_about_the_point_asked_for(part_loads):
    # What the post's foot holds: 100 N two metres up and 20 N one metre up, over 300 N of lift.
    found = part_loads.flow(blown(), ["roof", "post"], at="yaw=0", frame="post")
    (one,) = found["points"]
    assert close(one["force"], [120.0, 0.0, 300.0]) and close(one["moment"], [0.0, 220.0, 0.0])
    # And at its head, where the roof's push has no arm.
    (one,) = part_loads.flow(blown(), ["//yard:roof"], at="yaw=0", frame="post", about=[0, 0, 2000])["points"]
    assert close(one["moment"], [0.0, 0.0, 0.0]) and close(one["through"], [0.0, 0.0, 2000.0])
    # A scenario that is no sweep is one point with no name.
    whole = blown(points=None, point=None, measurements=blown()["points"][0]["measurements"])
    found = part_loads.flow(whole, ["roof"])
    assert found["largest"] is None and found["scenario"] == "storm"


def test_a_flow_that_cannot_be_read_says_why(part_loads, tmp_path, capsys):
    refused = (
        ([], {}, "There is no flow in this document"),
        ([blown(), blown(scenario="calm")], {}, "There are 2 flows in this document: name one with --scenario"),
        ([blown()], {"scenario": "calm"}, "There is no flow in this document called 'calm'"),
        ([blown(error="no solver")], {}, "was not solved: no solver"),
        ([blown(parts=None)], {}, "says nothing about where the members"),
        ([blown()], {"at": "yaw=9"}, "No point 'yaw=9' in this flow: it has yaw=0, yaw=45"),
    )
    for document, asked, said in refused:
        with pytest.raises(SystemExit) as raised:
            part_loads.flow(document, ["roof"], **asked)
        assert said in str(raised.value)
    with pytest.raises(SystemExit) as raised:
        part_loads.flow([blown()], ["door"])
    assert "No part 'door' in this run" in str(raised.value)
    # Taken from the file the command wrote, as the skill runs it.
    path = tmp_path / "flow.json"
    path.write_text(json.dumps([blown()], indent=2), encoding="utf-8")
    part_loads.main(["flow", str(path), "roof", "--at", "yaw=0", "--about", "0", "0", "-1000"])
    printed = json.loads(capsys.readouterr().out)
    assert close(printed["points"][0]["moment"], [100.0, 0.0, 0.0])
