#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A request's 'threadsMax' holds that request, and sizes nothing of the daemon's.

The sandbox process slots are the process's: a daemon claims its machine once, by
its own configuration. What a command asks for with PC_THREADS_MAX or
'--threads-max' reaches a warm daemon with its configuration, and is how many of
those slots that command may hold ('sandbox_lock.limit'). It used to resize the
slots themselves, for whoever was served next as much as for itself.
'test_context_protocol.py' pins which configuration each step is held to; this
runs the real one -- the real 'partcad', the real 'UserConfig.from_dict', the
real slots -- the way the daemon does.
"""

import contextvars
import importlib
from pathlib import Path

import pytest

from partcad_service_json_rpc.core import operations, serving
from partcad_service_json_rpc.core.session import Session


@pytest.fixture
def daemon(tmp_path, monkeypatch):
    """A session holding the real 'partcad', with slots of its own.

    The slots are replaced for the test so that the process's own, which every
    other test in this session runs its sandboxes through, are left as they were.
    """
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("PC_THREADS_MAX", raising=False)
    (tmp_path / "home").mkdir()
    package = tmp_path / "package"
    package.mkdir()
    (package / "partcad.yaml").write_text("desc: a package with nothing in it\n")

    session = Session()
    session.partcad = importlib.import_module("partcad")
    sandbox_lock = session.partcad.sandbox_lock
    monkeypatch.setattr(sandbox_lock, "process_slots", sandbox_lock.ProcessSlots(16))
    return session, Path(package).as_uri()


def held_to(session, *asked):
    """How many slots a request that makes each of 'asked' in turn may hold in the end; None for all of them."""

    def request():
        with serving.serving(serving.Serving()):
            for ask in asked:
                ask()
            allowance = session.partcad.sandbox_lock._allowance.get()
            return allowance.count if allowance is not None else None

    # In a context of its own, as 'transport.dispatch' serves each.
    held = contextvars.copy_context().run(request)
    assert session.partcad.sandbox_lock.process_slots.count == 16
    return held


def make(session, url, **config):
    return lambda: operations.context_create(session, {"url": url, "userConfig": config})


def test_pc_threads_max_reaches_a_daemon_started_without_it(daemon, partcad_warnings):
    session, url = daemon
    assert held_to(session, make(session, url, threadsMax=6)) == 6
    assert partcad_warnings == []


def test_a_low_value_is_raised_to_the_minimum_with_a_warning(daemon, partcad_warnings):
    session, url = daemon
    assert held_to(session, make(session, url, threadsMax=2)) == 4
    assert partcad_warnings == [
        "threadsMax 2 (from the caller's configuration) is below the minimum of 4; using 4 instead"
    ]


def test_a_command_that_asks_for_more_than_the_daemon_has_gets_what_it_has(daemon):
    session, url = daemon
    assert held_to(session, make(session, url, threadsMax=64)) is None
    assert held_to(session, make(session, url)) is None


def test_the_next_operation_is_served_with_its_own_context_s_threads(daemon):
    """Another client's request, on another package, between this one's handshake and its operation."""
    session, url = daemon
    six = operations.context_create(session, {"url": url, "userConfig": {"threadsMax": 6}})["context"]
    held_to(session, make(session, url + "/elsewhere", threadsMax=9))
    assert held_to(session, lambda: operations._ctx(session, {"context": six})) == 6


def test_a_client_s_fingerprint_sample_does_not_become_the_daemon_s(daemon):
    """'fileFingerprintSampleSize' says how much of a file is read to tell that it changed: this process's to say."""
    session, url = daemon
    own = session.partcad.cache_hash.fingerprint_sample_size()
    held_to(session, make(session, url, fileFingerprintSampleSize=1024))
    assert session.partcad.cache_hash.fingerprint_sample_size() == own != 1024
