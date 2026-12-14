#!/usr/bin/env python3
#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2023-12-27
#
# Licensed under Apache License, Version 2.0.
#

import pytest

import partcad as pc


def test_project_config_version_1():
    """Positive test case for PartCAD version requirement in the package config file"""
    try:
        ctx = pc.Context("tests/partcad/unit/data/project_config_valid_1.yaml")
        # The context is not a package and has no configuration of its own.
        # The parsed configuration belongs to the root package.
        assert ctx.root.config_obj["partcad"] == ">=0.1.0"
    except Exception as e:
        assert False, "Valid configuration file caused an exception: %s" % e


def test_project_config_version_2():
    """Negative test case for PartCAD version requirement in the package config file"""
    # A bare `except:` here used to swallow the `assert False` it was paired
    # with, so this test passed whether or not the invalid config raised. Named
    # rather than `Exception`, so that the test fails if the config starts
    # failing for some *other* reason -- which a bare `Exception` would accept.
    with pytest.raises(pc.exception.NeedsUpdateException):
        pc.Context("tests/partcad/unit/data/project_config_invalid_1.yaml")


def _package_requiring(tmp_path, requirement):
    (tmp_path / "partcad.yaml").write_text('partcad: "%s"\n' % requirement)
    return str(tmp_path / "partcad.yaml")


def test_a_checkout_with_changes_meets_a_requirement_of_the_next_release(tmp_path, monkeypatch):
    """What a package written for an unmerged feature says, tried against the branch."""
    from partcad_utils import source_version

    monkeypatch.setattr(source_version, "checkout_changes", lambda: "files modified locally")
    following = source_version.next_release(pc.__version__)
    ctx = pc.Context(_package_requiring(tmp_path, ">=%s" % following))
    assert ctx.root.config_obj["partcad"] == ">=%s" % following


def test_a_checkout_with_changes_is_refused_as_the_next_release_and_says_so(tmp_path, monkeypatch):
    from partcad_utils import source_version

    monkeypatch.setattr(source_version, "checkout_changes", lambda: "files modified locally")
    following = source_version.next_release(pc.__version__)
    with pytest.raises(pc.exception.NeedsUpdateException) as refused:
        pc.Context(_package_requiring(tmp_path, "==%s" % pc.__version__))
    assert "%s (a source checkout with changes, checked as %s)" % (pc.__version__, following) in str(refused.value)


def test_project_config_template():
    ctx = pc.init("tests/partcad/partcad.yaml")
    this = ctx.get_project(pc.ROOT)
    ctx.import_project(
        this,
        {
            "name": "//that",
            "type": "local",
            "path": "unit/data/project_config_template.yaml",
        },
    )
    # In this test case, the template is used to name the part the same name as
    # the package is called.
    part = ctx._get_part("//that://that")
    assert part is not None


def test_project_config_template_override():
    ctx = pc.init("tests/partcad/partcad.yaml")
    this = ctx.get_project(pc.ROOT)
    # Import under a name of its own. pc.init() hands back a process-wide context,
    # so reusing "//that" here would collide with test_project_config_template()
    # above whenever both tests run in the same process, and the outcome would
    # depend on how pytest-xdist happened to distribute them.
    ctx.import_project(
        this,
        {
            "name": "//that_include",
            "type": "local",
            "path": "unit/data/project_config_include.yaml",
            "includePaths": ["subdir"],
        },
    )
    # The part is named by a variable pulled in from the Jinja include, not by
    # the package name.
    part = ctx._get_part("//that_include:defined")
    assert part is not None


#
# A file the package names in a way Windows cannot: refused as the package is parsed.
#


def test_every_key_that_names_a_file_is_held_to_portable_file_names():
    from partcad.project_config import non_portable_paths

    config = {
        "render": {"svg": {"prefix": "images:old"}, "png": "pic|tures", "readme": {"path": "docs/READ?ME.md"}},
        "export": {"step": {"prefix": "out*"}},
        "parts": {
            "cube": {"type": "cadquery", "path": "cube<1>.py", "render": {"svg": {"prefix": 'a"b'}}},
            # Not a file: a simulation plugin is an object reference, whose ':' is its own.
            "box": {"type": "cadquery", "qual": {"sim": {"rests": {"path": "//pub/feature/simulate/mujoco:mujoco"}}}},
        },
        # Not a file either: the short form of an object other than software is
        # the object it is an alias of, as '//pub/std/metric/m' declares its sketches.
        "sketches": {"m1-major": ":m-major;size=1"},
        "software": {"tool": "tool\tv1.sh", "fw": {"path": "fw.bin", "export": {"raw": {"prefix": "x:y"}}}},
    }

    assert non_portable_paths(config) == [
        ("render: svg: prefix:", "images:old"),
        ("render: png:", "pic|tures"),
        ("render: readme: path:", "docs/READ?ME.md"),
        ("export: step: prefix:", "out*"),
        ("parts: cube: path:", "cube<1>.py"),
        ("parts: cube: render: svg: prefix:", 'a"b'),
        ("software: tool:", "tool\tv1.sh"),
        ("software: fw: export: raw: prefix:", "x:y"),
    ]


def test_an_absolute_path_and_one_that_climbs_out_are_portable():
    from partcad.project_config import non_portable_paths

    config = {
        "render": {"svg": {"prefix": "/srv/pictures"}, "png": "../pictures", "jpeg": "D:\\pictures"},
        # A Windows absolute path's drive is no part of a file name.
        "parts": {"a": {"path": "../a.py"}, "b": {"path": "C:/work/b.step"}},
    }

    assert non_portable_paths(config) == []
    # A ':' anywhere else still is, a drive-relative 'C:b.step' included.
    assert non_portable_paths({"parts": {"b": {"path": "C:b.step"}, "c": {"path": "D:/x:y.step"}}}) == [
        ("parts: b: path:", "C:b.step"),
        ("parts: c: path:", "D:/x:y.step"),
    ]


def test_a_package_naming_a_file_windows_cannot_is_broken_and_says_which_key(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(pc.logging, "error", lambda message, *args: said.append(message % args if args else message))
    (tmp_path / "partcad.yaml").write_text("render:\n  svg:\n    prefix: 'images:old'\n")

    ctx = pc.Context(str(tmp_path / "partcad.yaml"))

    assert ctx.root.broken
    assert any("'render: svg: prefix: images:old' is not a portable file name" in line for line in said), said


def test_a_package_with_portable_file_names_is_not_broken(tmp_path):
    (tmp_path / "partcad.yaml").write_text("render:\n  svg:\n    prefix: images\n")

    assert not pc.Context(str(tmp_path / "partcad.yaml")).root.broken
