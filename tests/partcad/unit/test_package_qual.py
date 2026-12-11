#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Qualifying a package that did not load as it is declared.

A package refuses a declaration as it loads -- a name another kind of object of
the package has, a parameter whose default its own bounds refuse -- and drops
it, and a top-level 'mates:' section naming an interface nobody declares is
passed over. Each was said once, as the package loaded, and nothing was asked
of what was dropped: so 'Project.test()' passed the package, and a warm daemon,
which loaded it for an earlier command, passed it without a word.
"""

import pytest
import yaml

import partcad as pc
import partcad.logging as pc_logging

SKETCH = {"type": "basic", "circle": 5}

# A sketch and an interface of one name: the interface keeps it.
DUPLICATE = {"sketches": {"a": SKETCH}, "interfaces": {"a": {"ports": ["top"]}}}

# A parameter whose default is outside its own bounds.
OUT_OF_BOUNDS = {
    "sketches": {"a": {**SKETCH, "parameters": {"w": {"type": "float", "default": 5, "min": 0, "max": 1}}}}
}

# A package's own mating of an interface with one nobody declares.
MISSING_MATE = {"interfaces": {"a": {"ports": ["top"]}}, "mates": {"a": {"nowhere": {}}}}

# A part of a type PartCAD has no factory for: refused each time it is asked for.
UNKNOWN_TYPE = {"sketches": {"b": SKETCH}, "parts": {"a": {"type": "no-such-type"}}}


@pytest.fixture(autouse=True)
def _no_errors_left_behind():
    pc_logging.reset_errors()
    yield
    pc_logging.reset_errors()


def _project(tmp_path, package):
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(package))
    ctx = pc.Context(str(tmp_path))
    return ctx, ctx.get_project("//")


def _logging_errors(monkeypatch):
    logged = []
    error = pc_logging.error
    monkeypatch.setattr(
        pc_logging, "error", lambda *args, **kwargs: (logged.append(str(args[0])), error(*args, **kwargs))
    )
    return logged


@pytest.mark.parametrize(
    "package, reason",
    [
        (DUPLICATE, "'a' is already the name of an interface in this package"),
        (OUT_OF_BOUNDS, "defaults to 5, and its 'max' is 1"),
        (UNKNOWN_TYPE, "no-such-type"),
        (MISSING_MATE, "Failed to find the target interface: //:nowhere"),
    ],
    ids=["duplicate-name", "out-of-bounds", "unknown-type", "missing-mate"],
)
def test_a_package_that_did_not_load_as_declared_does_not_qualify(tmp_path, monkeypatch, package, reason):
    ctx, project = _project(tmp_path, package)
    logged = _logging_errors(monkeypatch)
    assert project.test(ctx) is False
    assert any(line.startswith("Qualification failed: //") and reason in line for line in logged), logged

    # Asked again, as a warm daemon asks it on the next command: it is said
    # again, and still does not qualify.
    logged.clear()
    pc_logging.reset_errors()
    assert project.test_log_wrapper(ctx) is False
    assert pc_logging.had_errors
    assert any(line.startswith("Qualification failed: //") and reason in line for line in logged), logged


@pytest.mark.parametrize(
    "selection",
    [{"prefix": "requirements"}, {"subtypes": ["topology"]}],
    ids=["filter-requirements", "topology"],
)
def test_whatever_is_asked_it_was_not_asked_of_what_was_refused(tmp_path, selection):
    """'-f requirements' still cannot pass a package whose refused part was never asked about its requirements."""
    ctx, project = _project(tmp_path, DUPLICATE)
    assert project.test(ctx, **selection) is False


def test_a_retired_type_does_not_fail_the_package(tmp_path):
    """A type PartCAD retired is nobody's to fix: it is passed over with a warning, as every command passes it."""
    ctx, project = _project(tmp_path, {"sketches": {"b": SKETCH}, "parts": {"old": {"type": "ai-cadquery"}}})
    assert project.test(ctx) is True
    assert not pc_logging.had_errors


def test_a_package_that_loaded_as_declared_qualifies(tmp_path):
    ctx, project = _project(tmp_path, {"sketches": {"b": SKETCH}, "interfaces": {"a": {"ports": ["top"]}}})
    assert project.test(ctx) is True
    assert not pc_logging.had_errors
