#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A request cancelled while a file is written stops the sandbox writing it (Q7 of the review of stage 3 part A).

Ctrl-C during an exact projection left the sandbox projecting for minutes at
full CPU, the daemon unresponsive behind it, and the drawing written after the
command had said "Aborted". The run of an output is now awaited as a task the
request's scope cancels ('partcad_utils.interruption.interruptible'), and a
sandbox run cancelled kills its process tree ('partcad.runtime').
"""

import asyncio
import os
import shutil
import threading

import pytest

import partcad as pc
from partcad.shape import Shape
from partcad_utils import interruption

BOX = os.path.join(os.path.dirname(__file__), "..", "..", "..", "examples", "produce_part_brep", "box.brep")


class SlowSandbox:
    """A sandbox whose run waits until it is cancelled, as an exact projection of a large assembly seems to."""

    EXCHANGES_FILES = False

    def __init__(self):
        self.started = threading.Event()
        self.cancelled = 0
        self.finished = 0

    async def run_async(self, cmd, stdin="", **kwargs):
        self.started.set()
        try:
            await asyncio.sleep(300)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        self.finished += 1
        return 0, b"", ""

    async def ensure_async(self, *args, **kwargs):
        return None

    def __getattr__(self, name):
        # Whatever else the runner asks of a sandbox: nothing to install, no session.
        async def nothing(*args, **kwargs):
            return None

        return nothing


@pytest.fixture
def slow(tmp_path, monkeypatch):
    (tmp_path / "partcad.yaml").write_text("name: //\nparts:\n  box:\n    type: brep\n    path: box.brep\n")
    shutil.copy(BOX, tmp_path / "box.brep")
    config = pc.UserConfig()
    config.cache_bypass = True
    config.internal_state_dir = str(tmp_path / "state")
    context = pc.Context(str(tmp_path), user_config=config)
    sandbox = SlowSandbox()
    monkeypatch.setattr(context, "get_python_runtime", lambda *args, **kwargs: sandbox)

    async def wrapped(_shape, _ctx):
        return {"brep": b"geometry"}

    async def no_session(*args, **kwargs):
        return None

    monkeypatch.setattr(Shape, "get_wrapped", wrapped)
    monkeypatch.setattr(Shape, "_output_session_async", no_session)
    return context, sandbox, tmp_path


def _write(context, tmp_path, scope, results):
    part = context.get_part("//:box")
    try:
        with interruption.serving(scope):
            results.append(
                asyncio.run(part.render_async(context, "dxf", filepath=str(tmp_path / "box.dxf"), verb="export"))
            )
    except BaseException as e:  # pylint: disable=broad-except
        results.append(e)


def test_a_request_cancelled_while_a_file_is_written_stops_the_sandbox_and_writes_nothing(slow):
    context, sandbox, tmp_path = slow
    scope = interruption.Scope()
    results = []
    worker = threading.Thread(target=_write, args=(context, tmp_path, scope, results), daemon=True)
    worker.start()

    assert sandbox.started.wait(60), results
    scope.interrupt("Superseded")
    worker.join(20)

    assert not worker.is_alive(), "the sandbox run was not stopped"
    assert isinstance(results[0], interruption.Interrupted) and results[0].reason == "Superseded", results
    assert sandbox.cancelled == 1 and sandbox.finished == 0
    assert not (tmp_path / "box.dxf").exists()


def test_a_request_cancelled_before_a_file_is_written_starts_no_sandbox(slow):
    context, sandbox, tmp_path = slow
    scope = interruption.Scope()
    scope.interrupt("Cancelled")
    results = []

    _write(context, tmp_path, scope, results)

    assert isinstance(results[0], interruption.Interrupted), results
    assert not sandbox.started.is_set()
    assert not (tmp_path / "box.dxf").exists()
