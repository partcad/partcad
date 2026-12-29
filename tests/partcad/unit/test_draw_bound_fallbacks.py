#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a drawing process measures itself by where the kernel says less ('draw_bound'), and how it says so.

A drawing process holds itself to the bounds its request says by what the
kernel tells it it holds. Where '/proc' is not there it falls back - to its
working set on Windows, to its peak elsewhere, to nothing where it cannot ask
- and its address space is then unknown rather than wrong. Where its address
space cannot be limited as asked - a hard limit below the bound, a limit the
kernel refuses - it says why, once, and draws under the other bounds. And the
numbers it says are said as a reader takes them in.
"""

import builtins
import os
import sys

import pytest

import partcad

WRAPPERS = os.path.join(os.path.dirname(partcad.__file__), "wrappers")
if WRAPPERS not in sys.path:
    sys.path.append(WRAPPERS)

import draw_bound  # noqa: E402


@pytest.fixture
def no_proc(monkeypatch):
    """'/proc/self/statm' not there to read, as on macOS and Windows."""
    real = builtins.open

    def without_proc(path, *args, **kwargs):
        if str(path).startswith("/proc/"):
            raise FileNotFoundError(path)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", without_proc)


def test_without_proc_the_address_space_is_not_known(no_proc):
    assert draw_bound.address_space() is None


@pytest.mark.skipif(sys.platform == "win32", reason="Windows asks for its working set instead")
def test_without_proc_what_is_held_is_the_peak_or_nothing(no_proc, monkeypatch):
    if draw_bound.resource is None:
        pytest.skip("no 'resource' module here")
    assert draw_bound.held() > 0

    class Refusing:
        RUSAGE_SELF = 0

        @staticmethod
        def getrusage(_who):
            raise OSError("not allowed")

    monkeypatch.setattr(draw_bound, "resource", Refusing)
    assert draw_bound.held() == 0
    monkeypatch.setattr(draw_bound, "resource", None)
    assert draw_bound.held() == 0


def test_the_working_set_is_windows_and_nothing_elsewhere():
    """What 'held' falls back to on Windows, asked of 'kernel32': asked anywhere else, nothing rather than a failure."""
    working = draw_bound._working_set()
    if os.name == "nt":
        assert working > 0
    else:
        assert working == 0


@pytest.mark.skipif(sys.platform in ("win32", "darwin"), reason="the address space is limited on Linux only")
def test_an_address_space_that_cannot_be_limited_as_asked_is_said(monkeypatch):
    resource = draw_bound.resource
    if resource is None or not hasattr(resource, "RLIMIT_AS"):
        pytest.skip("no address space limit here")
    monkeypatch.setattr(resource, "getrlimit", lambda _which: (resource.RLIM_INFINITY, 1 << 20))
    draw_bound.configure(None, address_limit=True)
    assert draw_bound.unbounded.startswith("A drawing of a result cannot bound the address space it takes")
    assert "its limit is lower than the bound, and is left as it is" in draw_bound.unbounded

    def refused(_which, _limits):
        raise ValueError("not allowed")

    monkeypatch.setattr(resource, "getrlimit", lambda _which: (resource.RLIM_INFINITY, resource.RLIM_INFINITY))
    monkeypatch.setattr(resource, "setrlimit", refused)
    draw_bound.configure(None, address_limit=True)
    assert "setting its limit failed: not allowed" in draw_bound.unbounded


@pytest.mark.parametrize("number, said", [(999, "999"), (410_000_000, "410 million"), (12_300_000_000, "12.3 billion")])
def test_a_large_count_is_said_as_a_sentence_says_it(number, said):
    assert draw_bound._many(number) == said


def test_a_size_is_said_in_the_unit_of_the_bound_it_is_said_beside():
    assert draw_bound._size_in(700, 512, 1) == "700 bytes"
    assert draw_bound._size_in(3 << 20, 1 << 30, 2) == "0.00 GB"
    assert draw_bound._size_in(3 << 20, 1 << 20, 1) == "3.0 MB"


def test_running_out_of_memory_is_said_as_the_bound_it_ran_out_under():
    over = draw_bound.from_memory_error("drawing this run")
    assert isinstance(over, draw_bound.Over)
    assert str(over).startswith("drawing this run ran out of memory under the ")
