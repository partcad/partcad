#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A check a plugin supplies has its run directory to itself until what it wrote there has been read.

There is one run directory per object and check, and every run emptied it first:
a run started while another's plugin was still running emptied the directory
under it, and one started before the geometry a finding is about had been read
took that away.
"""

import asyncio
import os
import subprocess
import sys
import time
import types

import pytest

import partcad as pc
from partcad import records
from partcad.qual import highlight, plugin, report

sys.path.insert(0, os.path.dirname(__file__))
import test_sim_check as sim_fixtures  # noqa: E402

sys.path.pop(0)

PACKAGE = """
name: //checked
qual:
  points:
    path: points.py
    subtype: topology
parts:
  block:
    type: step
    path: cube.step
    qual:
      topology:
        faces:
          path: :points
"""

# A check that fails over a face it writes down, saying which run found it; and,
# where PC_TEST_GATE names a file, waits with that written until the file is
# there, or, where PC_TEST_RAISES is set, does not answer.
SCRIPT = """
import os
import time


def process(path, request):
    with open(os.environ["PC_TEST_RUNS"], "a") as f:
        f.write("run\\n")
    with open(os.environ["PC_TEST_RUNS"]) as f:
        number = len(f.readlines())
    if os.environ.get("PC_TEST_RAISES"):
        raise RuntimeError("the stub check gave up")
    face = os.path.join(path, "face.brep")
    with open(face, "w") as f:
        f.write("the face of run %d" % number)
    gate = os.environ.get("PC_TEST_GATE")
    if gate:
        with open(gate + ".waiting", "w") as f:
            f.write("waiting")
        deadline = time.monotonic() + 60
        while not os.path.exists(gate) and time.monotonic() < deadline:
            time.sleep(0.05)
    return {
        "success": True,
        "passed": False,
        "findings": [{"level": "error", "text": "run %d found a face, %s" % (number, sorted(os.listdir(path)))}],
        "highlights": [{"name": "face", "kind": "face", "file": face}],
        "report": {"title": "Where it wrote", "verdict": "NO-GO", "rows": [{"subject": path}]},
    }
"""


def equipped(tmp_path, monkeypatch):
    """The package below 'tmp_path' and what runs its check: for the fixture, and for another process's run of it."""
    config = pc.UserConfig()
    config.cache_bypass = True
    ctx = pc.Context(str(tmp_path / "workspace"), user_config=config)
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    monkeypatch.setattr(ctx, "get_python_runtime", lambda *args, **kwargs: sim_fixtures.HostRuntime())
    monkeypatch.setenv("PC_TEST_RUNS", str(tmp_path / "runs.txt"))
    drawn, said = [], []

    async def make_async(_ctx, _shape, _name, _finding, _legend, geometry):
        # What a finding is drawn from, and nothing drawn: no CAD kernel here.
        drawn.append([item["brep"].decode("utf-8") for item in geometry])

    monkeypatch.setattr(highlight, "make_async", make_async)
    block = ctx.get_project("//checked").get_part("block")

    def check():
        """'(status, what it found, the geometry read back)' of one run."""
        drawn.clear()
        # Of the checks the part declares, and none of PartCAD's own.
        (faces,) = asyncio.run(report.run_async(ctx, block, tests=[]))
        said[:] = [row["subject"] for handed in faces.reports for row in handed["rows"]]
        return faces.status, [finding["text"] for finding in faces.findings], [each for one in drawn for each in one]

    return types.SimpleNamespace(check=check, place=plugin.run_directory(ctx, block, "faces"), said=said)


@pytest.fixture
def checked(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "partcad.yaml").write_text(PACKAGE, encoding="utf-8")
    (root / "points.py").write_text(SCRIPT, encoding="utf-8")
    (root / "cube.step").write_text("ISO-10303-21; cube", encoding="utf-8")
    (tmp_path / "runs.txt").write_text("")
    return equipped(tmp_path, monkeypatch)


def _left(checked):
    above = os.path.dirname(checked.place)
    return sorted(name for name in os.listdir(above) if not name.endswith(records.LOCK_SUFFIX))


FAILED_OVER = "run %d found a face, ['face.brep']"

# Another process - another window's daemon, a 'pc' beside the IDE - running the check.
ELSEWHERE = """
import pathlib, sys

import pytest

sys.path.insert(0, sys.argv[1])
import test_qual_plugin_run_of_its_own as own

with pytest.MonkeyPatch.context() as monkeypatch:
    checked = own.equipped(pathlib.Path(sys.argv[2]), monkeypatch)
    print("CHECKED %r" % (checked.check(),), flush=True)
"""


def test_a_run_that_starts_while_another_process_s_plugin_still_runs_takes_nothing_from_it(checked, tmp_path):
    gate = str(tmp_path / "gate")
    child = subprocess.Popen(
        [sys.executable, "-c", ELSEWHERE, os.path.dirname(__file__), str(tmp_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={**os.environ, "PC_TEST_GATE": gate, "PYTHONPATH": os.path.dirname(os.path.dirname(pc.__file__))},
    )
    try:
        deadline = time.monotonic() + 120
        while not os.path.exists(gate + ".waiting") and child.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        waiting = os.path.exists(gate + ".waiting")
        here = checked.check() if waiting else None
        with open(gate, "w") as f:
            f.write("go")
        said, _ = child.communicate(timeout=120)
    finally:
        if child.poll() is None:
            child.kill()
            child.communicate()
    assert waiting, said
    assert here == (report.FAILED, [FAILED_OVER % 2], ["the face of run 2"])
    assert "CHECKED %r" % ((report.FAILED, [FAILED_OVER % 1], ["the face of run 1"]),) in said, said


def test_the_geometry_a_finding_is_about_is_read_from_a_directory_beside_too(checked):
    """It is read once the plugin has answered: a directory removed as the run returned had none of it left."""
    with records.own(checked.place) as read:
        assert read == checked.place
        records.empty(read)
        with open(os.path.join(read, "face.brep"), "w") as f:
            f.write("another run's face")
        assert checked.check() == (report.FAILED, [FAILED_OVER % 1], ["the face of run 1"])
        with open(os.path.join(read, "face.brep")) as f:
            assert f.read() == "another run's face"


def test_what_a_check_wrote_is_where_it_said_until_the_next_run(checked):
    """A finding, or a report, may name a file the plugin wrote: somebody opens it once the command has ended."""
    with records.own(checked.place):
        checked.check()
        (beside,) = checked.said
        assert beside != checked.place
        with open(os.path.join(beside, "face.brep")) as f:
            assert f.read() == "the face of run 1"
    checked.check()
    assert checked.said == [checked.place]
    assert _left(checked) == [os.path.basename(checked.place)]


def test_the_directory_is_the_run_s_until_that_geometry_has_been_read(checked, monkeypatch):
    real = plugin.PluginQualification._highlight_async
    held = []

    async def reading(self, *args):
        # What another run, or a prune, asks first.
        held.append(records.removed_unless_in_use(checked.place) is False)
        return await real(self, *args)

    monkeypatch.setattr(plugin.PluginQualification, "_highlight_async", reading)
    assert checked.check() == (report.FAILED, [FAILED_OVER % 1], ["the face of run 1"])
    assert held == [True]


def test_a_check_leaves_its_directory_to_the_next_one_whether_it_answered_or_not(checked, monkeypatch):
    monkeypatch.setenv("PC_TEST_RAISES", "1")
    status, found, drawn = checked.check()
    assert (status, drawn) == (report.FAILED, []) and "the stub check gave up" in found[0]
    monkeypatch.delenv("PC_TEST_RAISES")
    for number in (2, 3):
        assert checked.check() == (report.FAILED, [FAILED_OVER % number], ["the face of run %d" % number])
        assert _left(checked) == [os.path.basename(checked.place)]
        with open(os.path.join(checked.place, "face.brep")) as f:
            assert f.read() == "the face of run %d" % number
