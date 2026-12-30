#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The first thing a context runs in a sandbox that another context of this process is using already.

A daemon serves a request for each context at the same time, and a runtime is a context's while the environment it runs
in is everybody's: a runtime that took the environment for writing, to find that nothing is missing in it, waited for
the longest script running anywhere on the machine, and held up every script that came after.
"""

import asyncio
import os
import threading
from types import SimpleNamespace

import pytest

from partcad import runtime_python, sandbox_lock
from partcad.runtime_python_conda import CondaPythonRuntime
from partcad.runtime_python_docker import DockerPythonRuntime
from partcad.runtime_python_venv import VenvPythonRuntime

pytestmark = [
    pytest.mark.timeout(120),
    pytest.mark.skipif(os.name == "nt", reason="where a sandbox has its interpreter there is another place"),
]


def _stand_in(kind):
    """A sandbox of ``kind`` whose programs are not run: what they would have made is, and what was asked of them kept."""

    class Runtime(kind):
        ran: list

        @property
        def interpreter(self):
            # Of the sandbox, below the test's directory. Not 'exec_path', which is this
            # machine's own while the sandbox is made.
            return os.path.join(self.path, "bin", "python")

        def _run(self, cmd):
            self.ran.append(cmd)
            if "venv" in cmd:
                self._make()
            return 0, "", ""

        def _make(self):
            os.makedirs(os.path.dirname(self.interpreter), exist_ok=True)
            with open(self.interpreter, "w", encoding="utf-8"):
                pass

        def run_onced_locked(self, cmd, *args, **kwargs):
            return self._run(cmd)

        async def run_async_onced_locked(self, cmd, *args, **kwargs):
            return self._run(cmd)

        # conda's own: which interpreter is in the prefix, and making it.
        def verify_conda(self):
            self.conda_initialized = os.path.exists(self.interpreter)

        def once_conda_locked_attempt(self):
            self.ran.append(["create"])
            self._make()
            self.conda_initialized = True

    return Runtime


@pytest.fixture(params=[VenvPythonRuntime, CondaPythonRuntime, DockerPythonRuntime], ids=["venv", "conda", "docker"])
def made(request, tmp_path, monkeypatch):
    """Makes the runtime of a new context, each over the one environment."""
    monkeypatch.setattr(runtime_python, "_PROVISIONED", set())
    kind = _stand_in(request.param)
    ctx = SimpleNamespace(user_config=SimpleNamespace(internal_state_dir=str(tmp_path)))
    more = {"image": "example.com/sandbox:1"} if request.param is DockerPythonRuntime else {}

    def make():
        runtime = kind(ctx, "3.11", **more)
        assert runtime.path.startswith(str(tmp_path))
        runtime.ran = []
        return runtime

    return make


def _ready(runtime, how):
    if how == "sync":
        runtime.once()
    else:
        asyncio.run(runtime.once_async())


def _in_time(runtime, how, seconds):
    """Whether ``runtime`` is ready within ``seconds``, and the thread that is making it so."""
    thread = threading.Thread(target=_ready, args=(runtime, how), daemon=True)
    thread.start()
    thread.join(seconds)
    return not thread.is_alive(), thread


@pytest.mark.parametrize("how", ["sync", "async"])
def test_a_first_build_does_not_wait_for_a_script_of_another_context(made, how):
    first = made()
    _ready(first, how)
    assert first.provisioned and first.ran
    # Its script, running for as long as it takes.
    with first.sync_lock():
        second = made()
        assert _in_time(second, how, 30)[0]
        assert second.ran == [] and second.initialized
        assert second.exec_path == first.exec_path
        # Nobody waits to write, which would keep the next script out.
        lock = sandbox_lock.get(first.environment_lock().lock_path)
        assert lock._writers_waiting == 0
        with second.sync_lock():
            pass


@pytest.mark.parametrize("lost", ["package", "environment"])
def test_what_is_missing_is_installed_and_waits_for_the_environment(made, lost):
    first = made()
    first.once()
    guard = runtime_python.get_guard_path(first.path, first.reconcile_requirement(first.base_set()[0]))
    assert os.path.exists(guard)
    os.unlink(guard if lost == "package" else first.interpreter)
    second = made()
    with first.sync_lock():
        done, thread = _in_time(second, "sync", 1)
        assert not done
    thread.join(60)
    assert not thread.is_alive() and second.provisioned and second.ran
    assert os.path.exists(guard) and os.path.exists(second.interpreter)


def test_an_environment_of_another_kind_is_not_taken_for_it(made, tmp_path, monkeypatch):
    first = made()
    first.once()
    second = made()
    second.version = "3.12"
    assert not second.found_provisioned()
    second = made()
    second.path = str(tmp_path / "elsewhere")
    assert not second.found_provisioned()
