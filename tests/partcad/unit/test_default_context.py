#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'partcad.init()': one default context, and nobody waits for a package that is not theirs.

The daemon loads an editor's package with it ('package.load'), and serves
requests on different packages at once.
"""

import threading

import pytest

from partcad import globals as partcad_globals

TIMEOUT = 30


@pytest.fixture
def loading(monkeypatch):
    """What each path's loading waits for, and the paths being loaded, in order."""
    doors, entered, changed = {}, [], threading.Condition()

    class Context:
        def __init__(self, path, search_root=True, user_config=None):
            self.path = path
            with changed:
                entered.append(path)
                changed.notify_all()
            door = doors.get(path)
            if door is not None:
                assert door.wait(TIMEOUT)
                if door.fails:
                    door.fails = False
                    raise ValueError("it does not parse")

    monkeypatch.setattr(partcad_globals, "Context", Context)
    monkeypatch.setattr(partcad_globals, "_partcad_context", None)
    monkeypatch.setattr(partcad_globals, "_partcad_context_path", None, raising=False)
    monkeypatch.setattr(partcad_globals, "_partcad_context_making", None)

    def hold(path, fails=False):
        doors[path] = threading.Event()
        doors[path].fails = fails
        return doors[path]

    def inside(path):
        with changed:
            return changed.wait_for(lambda: path in entered, TIMEOUT)

    return hold, inside, entered


def _in_a_thread(fn):
    made = []

    def run():
        try:
            made.append(fn())
        except ValueError as e:
            made.append(e)

    thread = threading.Thread(target=run)
    thread.start()
    return thread, made


def test_a_package_does_not_wait_for_another_that_is_being_loaded(loading):
    hold, inside, _entered = loading
    door = hold("slow")
    thread, made = _in_a_thread(lambda: partcad_globals.init("slow"))
    assert inside("slow")

    other = partcad_globals.init("quick")
    assert other.path == "quick" and made == []

    door.set()
    thread.join(TIMEOUT)
    # The first asked for is the default one, for as long as it is asked for.
    assert partcad_globals.init("slow") is made[0]
    assert partcad_globals.init("quick") is not other


def test_whoever_asks_for_the_one_being_loaded_is_given_that_one(loading):
    hold, inside, entered = loading
    door = hold("one")
    first, one = _in_a_thread(lambda: partcad_globals.init("one"))
    assert inside("one")
    second, same = _in_a_thread(lambda: partcad_globals.init("one"))
    door.set()
    first.join(TIMEOUT)
    second.join(TIMEOUT)
    assert one[0] is same[0]
    assert entered == ["one"]


def test_one_that_could_not_be_loaded_is_loaded_by_the_next_who_asks(loading):
    hold, inside, entered = loading
    door = hold("one", fails=True)
    first, failed = _in_a_thread(lambda: partcad_globals.init("one"))
    assert inside("one")
    second, made = _in_a_thread(lambda: partcad_globals.init("one"))
    door.set()
    first.join(TIMEOUT)
    second.join(TIMEOUT)
    assert isinstance(failed[0], ValueError)
    assert made[0].path == "one" and entered == ["one", "one"]
    assert partcad_globals.init("one") is made[0]
