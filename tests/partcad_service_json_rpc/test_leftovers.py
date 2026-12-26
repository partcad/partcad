#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A daemon that stops ends what it started: a solve that runs for an hour is not left running for nobody."""

import subprocess
import sys
import textwrap

import psutil

from partcad_service_json_rpc import leftovers


def _run(script):
    """'script' in a process of its own, which is the daemon here: this one's children are other tests' as well."""
    done = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script)], capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 0, done.stderr
    return done


SLEEP = "[sys.executable, '-c', 'import time; time.sleep(600)']"


def test_what_a_daemon_started_ends_with_it_and_what_that_started_too():
    done = _run("""
        import subprocess, sys, time
        from partcad_service_json_rpc import leftovers
        # A wrapper with a solver under it, in a group of its own as a bounded run's is.
        nested = "import subprocess, sys, time; p = subprocess.Popen(%s); print(p.pid, flush=True); time.sleep(600)"
        options = {} if sys.platform == "win32" else {"start_new_session": True}
        wrapper = subprocess.Popen([sys.executable, "-c", nested], stdout=subprocess.PIPE, text=True, **options)
        print(wrapper.pid, int(wrapper.stdout.readline()))
        assert leftovers.stop_what_was_started() == 2
    """ % SLEEP)
    wrapper, solver = (int(pid) for pid in done.stdout.split())
    for pid in (wrapper, solver):
        # Ended, and not merely left without a parent.
        assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    assert "stopped 2 processes" in done.stderr


def test_the_next_step_of_a_request_still_being_served_ends_as_well():
    """The thread serving it starts its next process the moment this one is killed under it."""
    done = _run("""
        import subprocess, sys, threading, time
        from partcad_service_json_rpc import leftovers
        started = []
        def serve():
            while len(started) < 3:
                started.append(subprocess.Popen(%s))
                started[-1].wait()
        threading.Thread(target=serve, daemon=True).start()
        while not started:
            time.sleep(0.01)
        leftovers.stop_what_was_started(settle=20.0)
        print(len(started), [each.poll() is not None for each in started])
    """ % SLEEP)
    assert done.stdout.split("\n")[0] == "3 [True, True, True]"


def test_with_nothing_running_it_is_over_at_once_and_says_nothing():
    done = _run("from partcad_service_json_rpc import leftovers; print(leftovers.stop_what_was_started())")
    assert done.stdout.strip() == "0" and done.stderr == ""


def test_it_never_keeps_a_daemon_from_stopping(monkeypatch, capsys):
    monkeypatch.setattr(psutil, "Process", lambda: (_ for _ in ()).throw(psutil.AccessDenied()))
    assert leftovers.stop_what_was_started() == 0
    assert "could not stop" in capsys.readouterr().err
