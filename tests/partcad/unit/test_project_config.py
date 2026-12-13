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
