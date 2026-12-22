#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Two things every wrapper passes through ('wrapper_common'): OCCT quietened as OCP loads, and where an error was raised.

A wrapper loads OCP only as its request is decoded, or as the script it runs
imports a CAD library, so the finder put first on 'sys.meta_path' wraps OCP's
loader: once OCP is loaded, OCCT is quietened and the finder takes itself off
the path; a spec with no loader to wrap is handed on as it is, and any other
module is none of its business. And what a failed script is told of where it
failed is the line it raised from - of the script's own file where it ran as
'<cqscript>' - or why that cannot be read.
"""

import importlib.machinery
import os
import sys

import partcad

WRAPPERS = os.path.join(os.path.dirname(partcad.__file__), "wrappers")
if WRAPPERS not in sys.path:
    sys.path.append(WRAPPERS)

import wrapper_common  # noqa: E402


class _Loader:
    def __init__(self):
        self.executed = []

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        self.executed.append(module)


class _Finder:
    """Another finder of 'OCP', as the path's own is: a spec with 'loader', or None for anything else."""

    def __init__(self, loader):
        self.loader = loader

    def find_spec(self, fullname, path=None, target=None):
        if fullname != "OCP":
            return None
        return importlib.machinery.ModuleSpec("OCP", self.loader)


def test_ocp_s_loader_is_wrapped_to_quieten_occt_and_the_finder_leaves_the_path(monkeypatch):
    loader = _Loader()
    quiet = wrapper_common._QuietWhenOcctLoads()
    # A finder with no 'find_spec' is passed over; the path's own finders stay behind the stand-in for OCP's.
    monkeypatch.setattr(sys, "meta_path", [quiet, object(), _Finder(loader)] + list(sys.meta_path))
    quietened = []
    monkeypatch.setattr(wrapper_common, "quiet_occt", lambda: quietened.append(True))

    assert quiet.find_spec("numpy") is None
    spec = quiet.find_spec("OCP")
    assert spec.loader is loader and quietened == []
    loader.exec_module("the module")
    assert loader.executed == ["the module"]
    assert quietened == [True] and quiet not in sys.meta_path


def test_a_spec_with_no_loader_to_wrap_or_none_at_all_is_handed_on_as_it_is(monkeypatch):
    quiet = wrapper_common._QuietWhenOcctLoads()
    monkeypatch.setattr(sys, "meta_path", [quiet, _Finder(None)] + list(sys.meta_path))
    spec = quiet.find_spec("OCP")
    assert spec.loader is None and quiet in sys.meta_path
    # No finder of OCP at all: only for as long as the one look takes.
    saved = sys.meta_path
    sys.meta_path = [quiet]
    try:
        found = quiet.find_spec("OCP")
    finally:
        sys.meta_path = saved
    assert found is None


def _raise_from(source, name):
    code = compile(source, name, "exec")
    scope = {}
    try:
        exec(code, scope)  # pylint: disable=exec-used
        scope["fail"]()
    except ValueError as e:
        return e
    raise AssertionError("nothing was raised")


SCRIPT = "def fail():\n    raise ValueError('the bracket is too thin')\n"


def test_where_a_script_raised_is_the_line_of_its_own_file(tmp_path):
    script = tmp_path / "bracket.py"
    script.write_text(SCRIPT)
    raised = _raise_from(SCRIPT, "<cqscript>")
    assert wrapper_common._raised_at(raised, str(script)) == (
        str(script),
        2,
        "raise ValueError('the bracket is too thin')",
    )


def test_where_it_cannot_be_read_says_why(tmp_path):
    assert wrapper_common._raised_at(ValueError("never raised")) == (None, None, "No traceback available")
    short = tmp_path / "short.py"
    short.write_text("")
    raised = _raise_from("\n" * 5 + SCRIPT, "<cqscript>")
    assert wrapper_common._raised_at(raised, str(short)) == (str(short), 7, "Line number out of range")
    gone = tmp_path / "gone.py"
    fname, line, said = wrapper_common._raised_at(_raise_from(SCRIPT, "<cqscript>"), str(gone))
    assert (fname, line) == (str(gone), 2) and said.startswith("Failed to read file %s: " % gone)
