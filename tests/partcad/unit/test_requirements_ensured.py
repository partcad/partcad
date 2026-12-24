#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A feature ensured by a solver that is really run: nothing of the analysis is stubbed, only where its wrapper runs.

What the check makes of an answer is 'test_requirements_conditions.py'. Here the
answer comes the whole way: the part is built, its load is placed on its port,
the implementation is started and measures, its own check judges it, and the
feature's 'expect:' is held to the number it found. The part is a bar in
tension, whose stretch is known in closed form: F * L / (A * E).
"""

import asyncio
import shutil
import sys
import types

import pytest

import partcad as pc
from partcad import process_output, requirements
from partcad import runtime as pc_runtime
from partcad.cache import Cache

# 10 mm a side in a material of 100 MPa, pulled with 250 N: a quarter of a millimetre.
PACKAGE = """
cae:
  closed-form: {path: closed_form.py, extension: glb}
  ccx: {path: ccx.py, extension: glb}
interfaces:
  foot: {ports: {foot: }}
  hook: {ports: {hook: }}
parts:
  bar:
    type: basic
    cuboid: 10
    parameters: {stretch: 0.3}
    implements:
      foot: [[0, 0, -5], [0, 0, 1], 0]
      hook: [[0, 0, 5], [0, 0, 1], 0]
    requirements:
      features:
        holds:
          desc: Stretches no more than it may
          conditions: {kind: fea, fix: foot, load: {hook: ">=250 N"}}
          expect: peak_displacement <= %stretch%
    fea:
      pulled:
        implementation: :SOLVER
        feature: holds
        fix: foot
        load: {hook: 250 N}
"""

COMMON = """
def answer(path, displacement):
    with open(path, "wb") as f:
        f.write(b"no model")
    return {"success": True, "findings": [], "measurements": {"peak_displacement": displacement}}


def pull(request):
    [load] = [record["load"] for record in request["boundary"] if record.get("load")]
    return float(load)
"""

CLOSED_FORM = COMMON + """

def process(path, request):
    return answer(path, pull(request) * 10.0 / (10.0 * 10.0 * 100.0))
"""

# One element says it exactly: the stress is the same all through a bar in tension.
CCX = COMMON + r'''

import os
import re
import subprocess
import tempfile

DECK = """*NODE, NSET=ALL
1, 0, 0, 0
2, 10, 0, 0
3, 10, 10, 0
4, 0, 10, 0
5, 0, 0, 10
6, 10, 0, 10
7, 10, 10, 10
8, 0, 10, 10
*ELEMENT, TYPE=C3D8, ELSET=BAR
1, 1, 2, 3, 4, 5, 6, 7, 8
*MATERIAL, NAME=SOFT
*ELASTIC
100, 0.3
*SOLID SECTION, ELSET=BAR, MATERIAL=SOFT
*BOUNDARY
1, 1, 3
2, 2, 3
3, 3, 3
4, 1, 1
4, 3, 3
*STEP
*STATIC
*CLOAD
5, 3, {each}
6, 3, {each}
7, 3, {each}
8, 3, {each}
*NODE PRINT, NSET=ALL
U
*END STEP
"""


def process(path, request):
    with tempfile.TemporaryDirectory() as directory:
        with open(os.path.join(directory, "bar.inp"), "w") as f:
            f.write(DECK.format(each=pull(request) / 4))
        subprocess.run(["ccx", "bar"], cwd=directory, check=True, capture_output=True)
        with open(os.path.join(directory, "bar.dat")) as f:
            rows = [line.split() for line in f if re.match(r"\s+\d+\s", line)]
    return answer(path, max(abs(float(row[3])) for row in rows))
'''


class HostRuntime:
    """A sandbox that is this interpreter: every wrapper runs, and nothing is installed."""

    def get_session(self, name):
        return None

    async def prepare_for_package(self, project, session=None):
        return None

    async def ensure_async(self, requirement, session=None):
        return None

    async def run_async(self, command, stdin="", cwd=None, session=None, timeout=None):
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await process.communicate(pc_runtime.stdin_bytes(stdin))
        return process.returncode, process_output.answer(out), process_output.decode(err)


@pytest.mark.cad
@pytest.mark.parametrize(
    "solver",
    [
        "closed-form",
        pytest.param("ccx", marks=pytest.mark.skipif(shutil.which("ccx") is None, reason="CalculiX is not installed")),
    ],
)
def test_a_feature_is_held_to_what_a_solver_measures(tmp_path, monkeypatch, solver):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "partcad.yaml").write_text(PACKAGE.replace("SOLVER", solver), encoding="utf-8")
    (root / "closed_form.py").write_text(CLOSED_FORM, encoding="utf-8")
    (root / "ccx.py").write_text(CCX, encoding="utf-8")
    ctx = pc.Context(str(root))
    monkeypatch.setattr(ctx, "get_python_runtime", lambda *args, **kwargs: HostRuntime())
    settings = types.SimpleNamespace(
        cache=True,
        internal_state_dir=str(tmp_path / "state"),
        cache_min_entry_size=100,
        cache_max_entry_size=10 * 1024 * 1024,
    )
    ctx.cache_artifacts, ctx.cache_tests = Cache("artifacts", settings), Cache("tests", settings)

    def ask(name="//:bar", params=None, **kwargs):
        return asyncio.run(requirements.check_async(ctx, ctx.get_part(name, params), **kwargs)).ensured["holds"]

    assert ask(run=False)["verdict"] == "not-run"
    assert ask() == {
        "by": {"analysis": "fea", "name": "pulled"},
        "verdict": "ensured",
        "detail": "the Static FEA scenario 'pulled' ensures it",
    }
    # Once it has been answered, nothing has to run to say so.
    assert ask(run=False)["verdict"] == "ensured"
    # 0.25 mm, held to a limit the instance states.
    stiffer = ask(params={"stretch": 0.2})
    assert stiffer["verdict"] == "not-ensured"
    assert "its expectation does not hold: peak_displacement <= 0.2" in stiffer["detail"]
    assert ask(params={"stretch": 0.2501})["verdict"] == "ensured"
