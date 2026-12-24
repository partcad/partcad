#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a simulation left is that run's for as long as somebody reads it, whoever else runs the simulation meanwhile.

A simulation has one run directory per object and simulation, and every run
emptied it first: a second run - from another viewpoint, the same one again
from the cache, or only a look at where it is recorded from - took the pictures
of the first away from whoever was reading them, or had the first one's plugin
write into a directory emptied under it.
"""

import asyncio
import contextvars
import os
import subprocess
import sys
import textwrap
import time
import types

import pytest

import partcad as pc
from partcad import records, simulation

sys.path.insert(0, os.path.dirname(__file__))
import test_sim_check as sim_fixtures  # noqa: E402

sys.path.pop(0)

# A plugin that leaves one picture saying which run took it and from where, and,
# asked to, waits with half of what it writes written until 'gate' exists.
PICTURING_SIMULATOR = """
import os
import time


def process(path, request):
    with open(request["runs"], "a") as f:
        f.write("run\\n")
    with open(request["runs"]) as f:
        number = len(f.readlines())
    if request.get("gate"):
        with open(os.path.join(path, "first-half.txt"), "w") as f:
            f.write("run %d" % number)
        with open(request["gate"] + ".waiting", "w") as f:
            f.write("waiting")
        deadline = time.monotonic() + 60
        while not os.path.exists(request["gate"]) and time.monotonic() < deadline:
            time.sleep(0.05)
        with open(os.path.join(path, "first-half.txt")) as f:
            assert f.read() == "run %d" % number, "another run wrote where this one does"
    with open(os.path.join(path, "snapshot-after.png"), "w") as f:
        f.write("run %d from %s" % (number, request["snapshot"]["viewport_origin"]))
    return {
        "success": True,
        "before": {"bodies": {"block": {"pos": [0.0, 0.0, 10.0]}}},
        "after": {"bodies": {"block": {"pos": [0.0, 0.0, 9.9]}}},
        "snapshots": {"after": "snapshot-after.png"},
    }
"""

FRONT = {"viewport_origin": [0.0, -1.0, 0.0], "viewport_up": [0, 0, 1]}
SIDE = {"viewport_origin": [1.0, 0.0, 0.0], "viewport_up": [0, 0, 1]}


def equipped(tmp_path, monkeypatch):
    """The package below 'tmp_path' and what runs its simulation: for the fixture, and for another process's run of it."""
    ctx = pc.Context(str(tmp_path / "workspace"))
    directory = simulation.run_directory
    sim_fixtures._equip(ctx, tmp_path, monkeypatch)
    # Where PartCAD has it, below a state directory of the test's own.
    monkeypatch.setattr(simulation, "run_directory", directory)
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    monkeypatch.setattr(pc.runtime, "docker_available", lambda: True)
    runs = tmp_path / "runs.txt"
    block = ctx.get_project("//sim").get_part("block")

    def run(viewport=FRONT, gate=None, **asked):
        (declaration,) = simulation.of_shape(block)
        declaration.params.update({"runs": str(runs)}, **({"gate": gate} if gate else {}))
        return asyncio.run(simulation.run_async(ctx, block, "part", declaration, viewport=viewport, **asked))

    return types.SimpleNamespace(
        ctx=ctx,
        block=block,
        run=run,
        runs=lambda: len(runs.read_text().splitlines()),
        place=simulation.run_directory(ctx, "//sim:block", "stays"),
        records=str(tmp_path / "state" / "simulate"),
        monkeypatch=monkeypatch,
        runs_file=str(runs),
    )


@pytest.fixture
def simulated(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    sim_fixtures.write_package(root)
    (root / "stub_sim.py").write_text(PICTURING_SIMULATOR, encoding="utf-8")
    (tmp_path / "runs.txt").write_text("")
    return equipped(tmp_path, monkeypatch)


def _for_another_request(function, *args, **kwargs):
    """Call 'function' as another request does: with nothing of what this one holds."""
    return contextvars.Context().run(function, *args, **kwargs)


def _picture(result):
    """The picture of the run, read the way a client is handed it: from the record it left."""
    assert result.error is None, result.error
    name = simulation.record_name(result.record, result.snapshots["after"])
    with records.open_kept(result.record, name) as f:
        return f.read().decode("utf-8")


def _left(simulated):
    return sorted(name for name in os.listdir(simulated.records) if not name.endswith(records.LOCK_SUFFIX))


def test_a_run_from_another_viewpoint_leaves_the_pictures_of_the_first_to_its_reader(simulated):
    with records.holding():
        front = simulated.run(FRONT)
        side = simulated.run(SIDE)
        assert _picture(front) == "run 1 from [0.0, -1.0, 0.0]"
        assert _picture(side) == "run 2 from [1.0, 0.0, 0.0]"
        assert front.record.still_there() and side.record.still_there()


def test_the_same_run_again_from_the_cache_leaves_them_as_well(simulated):
    with records.holding():
        first = simulated.run()
        again = simulated.run()
        assert simulated.runs() == 1
        assert str(first.record) != str(again.record)
        assert _picture(first) == _picture(again) == "run 1 from [0.0, -1.0, 0.0]"


# Another process - another window's daemon, a 'pc' beside the IDE - running the
# simulation, and reading what it left once its plugin has been let go on.
ELSEWHERE = """
import pathlib, sys

import pytest

sys.path.insert(0, sys.argv[1])
import test_simulation_record_of_its_own as own

with pytest.MonkeyPatch.context() as monkeypatch, own.records.holding():
    simulated = own.equipped(pathlib.Path(sys.argv[2]), monkeypatch)
    print("PICTURE " + own._picture(simulated.run(own.FRONT, gate=sys.argv[3])), flush=True)
"""


def test_a_run_that_starts_while_another_process_s_plugin_still_runs_writes_nowhere_that_one_does(simulated, tmp_path):
    """The one started first had its directory emptied, and written into, under it, and failed."""
    gate = str(tmp_path / "gate")
    child = subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(ELSEWHERE), os.path.dirname(__file__), str(tmp_path), gate],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(pc.__file__))},
    )
    try:
        deadline = time.monotonic() + 120
        while not os.path.exists(gate + ".waiting") and child.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        waiting = os.path.exists(gate + ".waiting")
        with records.holding():
            here = _picture(simulated.run(SIDE)) if waiting else None
        with open(gate, "w") as f:
            f.write("go")
        said, _ = child.communicate(timeout=120)
    finally:
        if child.poll() is None:
            child.kill()
            child.communicate()
    assert waiting, said
    assert "PICTURE run 1 from [0.0, -1.0, 0.0]" in said, said
    assert here == "run 2 from [1.0, 0.0, 0.0]"
    assert _left(simulated) == [os.path.basename(simulated.place)]


@pytest.mark.parametrize("asked", [{"viewpoints_only": True}, {"cached_only": True}])
def test_a_look_at_where_a_run_is_recorded_from_takes_nothing_from_a_reader(simulated, asked):
    """What 'pc qual sim render' asks first: nothing runs, and nothing is emptied for it either."""
    with records.holding():
        front = simulated.run(FRONT)
        looked = simulated.run(SIDE, **asked)
        assert looked.uncached and simulated.runs() == 1
        assert [each["viewport_origin"] for each in looked.recorded] == [[0.0, -1.0, 0.0]]
        assert _picture(front) == "run 1 from [0.0, -1.0, 0.0]"


def test_a_look_leaves_what_the_last_run_left_and_makes_no_directory(simulated):
    simulated.run(FRONT, viewpoints_only=True)
    assert not os.path.isdir(simulated.records) or _left(simulated) == []
    simulated.run(FRONT)
    simulated.run(SIDE, viewpoints_only=True)
    with open(os.path.join(simulated.place, "snapshot-after.png"), encoding="utf-8") as f:
        assert f.read() == "run 1 from [0.0, -1.0, 0.0]"


def test_a_look_and_the_run_after_it_in_one_request_leave_the_run_where_runs_are_left(simulated):
    """The look took no place, so the run that follows it is not given one beside it, removed when the request ends."""
    with records.holding():
        simulated.run(FRONT, viewpoints_only=True)
        assert str(simulated.run(FRONT).record) == simulated.place
    assert os.path.isfile(os.path.join(simulated.place, "snapshot-after.png"))


def test_runs_one_after_another_leave_one_run_behind(simulated):
    for viewport in (FRONT, SIDE, FRONT):
        with records.holding():
            simulated.run(viewport)
    assert _left(simulated) == [os.path.basename(simulated.place)]


def test_a_run_nobody_reads_the_files_of_leaves_nothing_beside_the_one_that_is_read(simulated):
    """A check judges the run by its answer ('partcad.qual.sim'): its files are for nobody once it returns."""
    with records.holding():
        front = simulated.run(FRONT)
        assert _for_another_request(simulated.run, SIDE).error is None
        assert simulated.runs() == 2
        assert _left(simulated) == [os.path.basename(simulated.place)]
        assert _picture(front) == "run 1 from [0.0, -1.0, 0.0]"


# --- What 'pc qual test --simulation' says of it -------------------------------------


def _qual_simulate(simulated, **params):
    from partcad_service_json_rpc.core import operations

    session = types.SimpleNamespace(partcad=pc, partcad_ctx=simulated.ctx, contexts={})
    config = dict(simulated.block.config)
    config["qual"] = {"sim": {"stays": {"path": ":stub", "params": {"runs": simulated.runs_file}}}}
    simulated.monkeypatch.setattr(simulated.block, "config", config)
    (answered,) = operations.qual_simulate(session, {"object": "block", "package": "//sim", **params})["simulations"]
    assert answered["error"] is None, answered["error"]
    return answered


def test_where_the_pictures_of_a_run_are_said_to_be_they_are_until_the_next_run(simulated):
    """'pc qual test --simulation' says where they are, for somebody to look at once it is done.

    So a run given a place beside the one being read leaves its pictures there,
    as a run in the usual place does - and the next one takes them away, as it
    takes those.
    """
    with records.holding():
        front = simulated.run(FRONT)
        path = _for_another_request(_qual_simulate, simulated, **SIDE)["snapshots"]["after"]
        assert os.path.dirname(path) != simulated.place
        with open(path, encoding="utf-8") as f:
            assert f.read() == "run 2 from [1.0, 0.0, 0.0]"
        assert _picture(front) == "run 1 from [0.0, -1.0, 0.0]"

    again = _qual_simulate(simulated, **SIDE)["snapshots"]["after"]
    assert os.path.dirname(again) == simulated.place
    assert not os.path.lexists(path)
    assert _left(simulated) == [os.path.basename(simulated.place)]
