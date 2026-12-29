#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A run's record is that run's for as long as somebody reads it, whoever else runs the same scenario meanwhile.

The record of an analysis has one place per object, analysis, scenario and
implementation, and every run emptied it first: a second run of the scenario -
of another process, on another mesh, or the same one again - took the files of
the first away from whoever was reading them, and put its own in their place.
"""

import asyncio
import os
import subprocess
import sys
import textwrap
import types

import pytest

import partcad
from partcad import records
from partcad.cache import Cache
from partcad.shape import Shape

sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
import record  # noqa: E402 - what an implementation keeps its files with, in the sandbox

PACKAGE = """\
name: //
parts:
  bracket:
    type: step
    path: bracket.step
    fea:
      loaded:
        fix: [m3-screw]
        load: {hook: 5 kg}
cae:
  fea:
    path: solve.py
    extension: vtu
    keeps: [inp]
    parameters:
      mesh_size: {type: float, default: 2.0}
"""


def _place(tmp_path):
    return str(tmp_path / "state" / "analyze" / "0123456789abcdef")


def _filled(directory, text):
    records.empty(directory)
    with open(os.path.join(directory, "deck.inp"), "w", encoding="utf-8") as f:
        f.write(text)


def _read(directory):
    with open(os.path.join(directory, "deck.inp"), encoding="utf-8") as f:
        return f.read()


# --- The place a run is given -------------------------------------------------------


def test_a_run_has_the_records_own_place_where_nobody_holds_it(tmp_path):
    """So that one run after another replaces the last, and nothing accumulates."""
    place = _place(tmp_path)
    for text in ("first", "second"):
        with records.own(place) as mine:
            assert mine == place
            _filled(mine, text)
    assert _read(place) == "second"
    assert sorted(os.listdir(os.path.dirname(place))) == ["0123456789abcdef", "0123456789abcdef.lock"]


def test_a_run_beside_one_whose_record_is_read_has_another_place_which_goes_with_it(tmp_path):
    place = _place(tmp_path)
    with records.own(place) as first:
        _filled(first, "first")
        with records.own(place) as second:
            assert second != first
            assert os.path.dirname(second) == os.path.dirname(place)
            _filled(second, "second")
            with records.own(place) as third:
                assert third not in (first, second)
            assert (_read(first), _read(second)) == ("first", "second")
        # Nobody reads it any more, and no later run looks for it there.
        assert not os.path.lexists(second)
        assert _read(first) == "first"
    assert sorted(os.listdir(os.path.dirname(place))) == ["0123456789abcdef", "0123456789abcdef.lock"]


def test_a_place_another_run_took_is_its_until_whoever_asked_for_the_run_has_read_it(tmp_path):
    """'records.holding': the run has returned, and its caller reads its record."""
    place = _place(tmp_path)
    with records.holding():
        with records.own(place) as first:
            _filled(first, "first")
        with records.own(place) as second:
            _filled(second, "second")
        assert second != first
        assert (_read(first), _read(second)) == ("first", "second")
        assert records.removed_unless_in_use(first) is False
        assert records.removed_unless_in_use(second) is False
    assert not os.path.lexists(second)
    with records.own(place) as again:
        assert again == place


def test_a_place_its_caller_says_where_it_is_stays_until_the_next_run(tmp_path):
    """'records.holding(told=True)': somebody looks there once the request has ended, as in the usual place."""
    place = _place(tmp_path)
    with records.own(place) as first:
        _filled(first, "first")
        with records.holding(told=True):
            with records.own(place) as told:
                _filled(told, "told")
        assert told != place
        assert _read(told) == "told"
        # The next run takes it away, wherever that one is given its own place.
        with records.own(place) as next_one:
            assert next_one not in (place, told)
            assert not os.path.lexists(told)
        assert _read(first) == "first"
    assert sorted(os.listdir(os.path.dirname(place))) == ["0123456789abcdef", "0123456789abcdef.lock"]


def test_a_run_takes_away_only_what_was_beside_its_own_record_and_nobody_holds(tmp_path):
    place = _place(tmp_path)
    above = os.path.dirname(place)
    # Left by a process that died while it had it, with a lock file and without.
    dead = [place + "-" + "a" * 16, place + "-" + "b" * 16]
    # Another record's, and names that are no such place's.
    others = [os.path.join(above, "fedcba9876543210-" + "a" * 16), place + "-kept", place + "-" + "a" * 17]
    for directory in dead + others:
        _filled(directory, os.path.basename(directory))
    with open(os.path.join(above, records.lock_name(dead[0])), "w"):
        pass
    held = place + "-" + "c" * 16
    with records.hold(held):
        _filled(held, "held")
        with records.own(place) as mine:
            assert mine == place
        assert _read(held) == "held"
    assert not any(os.path.lexists(directory) for directory in dead)
    assert not os.path.lexists(os.path.join(above, records.lock_name(dead[0])))
    assert [_read(directory) for directory in others] == [os.path.basename(directory) for directory in others]


def test_however_many_runs_are_read_at_once_each_has_a_place_of_its_own(tmp_path):
    """A sweep over a parameter within one request holds every run's record until the last is read."""
    place = _place(tmp_path)
    with records.holding():
        places = []
        for number in range(150):
            with records.own(place) as mine:
                _filled(mine, "run %d" % number)
                places.append(mine)
        assert len(set(places)) == 150
        assert [_read(mine) for mine in places] == ["run %d" % number for number in range(150)]
    assert sorted(os.listdir(os.path.dirname(place))) == ["0123456789abcdef", "0123456789abcdef.lock"]


def test_a_run_never_empties_a_record_another_process_reads(tmp_path):
    place = _place(tmp_path)
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            textwrap.dedent("""
                import os, sys
                from partcad import records
                with records.own(sys.argv[1]) as mine:
                    records.empty(mine)
                    with open(os.path.join(mine, "deck.inp"), "w") as f:
                        f.write("the other process's")
                    print("RECORD " + mine, flush=True)
                    sys.stdin.readline()
                """),
            place,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(partcad.__file__))},
    )
    try:
        for line in child.stdout:
            if line.startswith("RECORD "):
                theirs = line[len("RECORD ") :].strip()
                break
        else:
            raise AssertionError("the other process never had its record")
        with records.own(place) as mine:
            assert (theirs, mine != theirs) == (place, True)
            _filled(mine, "ours")
            assert _read(theirs) == "the other process's"
        child.stdin.write("\n")
        child.stdin.flush()
        assert child.wait(timeout=60) == 0
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate()
    with records.own(place) as again:
        assert again == place


@pytest.mark.skipif(os.name == "nt", reason="a lock file removed while held is POSIX's")
def test_a_run_whose_lock_file_a_prune_removed_locks_the_new_one(tmp_path, monkeypatch):
    """The lock it had was on a file nothing names: another run would have locked the new one, and had the same place."""
    place = _place(tmp_path)
    _filled(place, "an earlier run's")
    real = records._try_lock
    removed = []

    def prune_first(handle, exclusive, wait):
        if not removed:
            removed.append(True)
            assert records.removed_unless_in_use(place) is True
        return real(handle, exclusive, wait)

    monkeypatch.setattr(records, "_try_lock", prune_first)
    with records.own(place) as mine:
        assert (mine, removed) == (place, [True])
        assert records.removed_unless_in_use(place) is False
        with records.own(place) as other:
            assert other != place


def test_a_new_place_a_prune_has_for_a_moment_is_not_a_reason_to_share_a_record(tmp_path, monkeypatch):
    """A prune locks every place it lists, to see whether a run holds it, and may list one just made for a run."""
    place = _place(tmp_path)
    real = records._try_lock
    refused = []

    def prune_has_it(handle, exclusive, wait):
        if len(refused) < 2:
            # The new place, and the one after it: by two prunes at once.
            refused.append(exclusive)
            return False
        return real(handle, exclusive, wait)

    with records.own(place) as first:
        _filled(first, "first")
        monkeypatch.setattr(records, "_try_lock", prune_has_it)
        with records.own(place) as second:
            assert refused == [True, True]
            assert second != first
            _filled(second, "second")
            assert _read(first) == "first"


def test_where_no_lock_can_be_had_a_run_goes_on_with_the_record_s_own_place(tmp_path, monkeypatch):
    """A share that locks nothing, on Windows: an analysis there ran before, and has to run still."""
    place = _place(tmp_path)
    monkeypatch.setattr(records, "_try_lock", lambda handle, exclusive, wait: False)
    with records.own(place) as mine:
        assert mine == place
        _filled(mine, "written all the same")
    assert _read(place) == "written all the same"
    # And no lock file is left behind for the place it could not have either.
    assert sorted(os.listdir(os.path.dirname(place))) == ["0123456789abcdef", "0123456789abcdef.lock"]


# --- What an analysis hands back ----------------------------------------------------


@pytest.fixture
def solved(tmp_path, monkeypatch):
    """A part whose solver keeps a deck that says which run wrote it, and on which mesh."""
    root = tmp_path / "package"
    root.mkdir()
    (root / "partcad.yaml").write_text(PACKAGE)
    (root / "solve.py").write_text("def process(path, request):\n    return {'success': True}\n")
    (root / "bracket.step").write_text("ISO-10303-21; bracket")
    runs = []

    async def get_wrapped(shape, _ctx):
        return {"brep": b"geometry"}

    async def boundary(shape, _ctx, _config):
        return [{"interface": "m3-screw", "role": "fix", "location": [[0, 0, 0], [0, 0, 1], 0]}]

    async def run(shape, _ctx, _impl, _script, request, final_filepath):
        runs.append(request["mesh_size"])
        with open(final_filepath, "w") as f:
            f.write("model")
        deck = tmp_path / ("run-%d.inp" % len(runs))
        deck.write_text("run %d on %s" % (len(runs), request["mesh_size"]))
        kept = record.Record(request)
        kept.keep("inp", str(deck), name="deck.inp")
        kept.write()
        return {"success": True, "findings": []}

    monkeypatch.setattr(Shape, "get_wrapped", get_wrapped)
    monkeypatch.setattr(Shape, "_analysis_boundary_async", boundary)
    monkeypatch.setattr(Shape, "_run_implementation_async", run)
    ctx = partcad.Context(str(root))
    monkeypatch.setattr(ctx.user_config, "cae_fea_implementation", "//:fea")
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    ctx.cache_artifacts = Cache(
        "artifacts",
        types.SimpleNamespace(
            cache=True,
            internal_state_dir=str(tmp_path / "cache"),
            cache_min_entry_size=1,
            cache_max_entry_size=64 * 1024 * 1024,
        ),
    )
    part = ctx.get_part("//:bracket")

    def analyze(mesh_size):
        return asyncio.run(
            part.analyze_async(ctx, "fea", scenario="loaded", impl_params={"mesh_size": mesh_size}, kept_files=True)
        )

    return types.SimpleNamespace(analyze=analyze, runs=runs, records=str(tmp_path / "state" / "analyze"))


def _deck(result):
    files, problems = records.files_of(result["record"], records.read(result["record"]), "inp")
    assert (len(files), list(problems)) == (1, [])
    with records.open_kept(result["record"], files[0][0]) as f:
        return f.read().decode("utf-8")


def test_a_run_on_another_mesh_leaves_the_record_of_the_first_to_its_reader(solved):
    with records.holding():
        coarse = solved.analyze(4.0)
        fine = solved.analyze(0.5)
        assert _deck(coarse) == "run 1 on 4.0"
        assert _deck(fine) == "run 2 on 0.5"
        assert coarse["record"].still_there() and fine["record"].still_there()


def test_the_same_run_again_from_the_cache_leaves_it_as_well(solved):
    """No key of the run's settings would tell these two apart: the place has to be the run's own."""
    with records.holding():
        first = solved.analyze(4.0)
        again = solved.analyze(4.0)
        assert solved.runs == [4.0]
        assert str(first["record"]) != str(again["record"])
        assert _deck(first) == _deck(again) == "run 1 on 4.0"


def test_runs_one_after_another_leave_one_record_behind(solved):
    for mesh_size in (4.0, 0.5, 4.0):
        with records.holding():
            solved.analyze(mesh_size)
    kept = [name for name in os.listdir(solved.records) if not name.endswith(records.LOCK_SUFFIX)]
    assert len(kept) == 1
