#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which interpreter a sandbox ends up on.

Two halves of one question: what a package that names no Python gets, and what
happens when the version asked for is one the pinned CAD stack has no wheels
for. The first used to be decided by the interpreter PartCAD itself had been
installed on, and the second had no answer at all - the version was passed
through and every part rendered in that sandbox failed on an import of something
pip had never managed to install.
"""

import pytest

import partcad as pc
from partcad import sandbox_versions
from partcad.project_config import Configuration
from partcad.user_config import UserConfig


def test_a_package_that_names_no_python_gets_the_pinned_one(tmp_path):
    """Not the one PartCAD is running on, which is what this used to be.

    Matching the host bought nothing - a conda sandbox is built from scratch at
    whatever version is asked for, and a 'none' sandbox ignores the version
    entirely - while making the sandbox a property of how PartCAD happened to be
    installed.
    """
    config = Configuration("test", str(tmp_path), config_obj={})
    assert config.python_version == sandbox_versions.DEFAULT_PYTHON_VERSION


def test_a_package_that_names_a_python_keeps_it(tmp_path):
    config = Configuration("test", str(tmp_path), config_obj={"pythonVersion": "3.12"})
    assert config.python_version == "3.12"


@pytest.fixture
def ctx(tmp_path):
    """A context whose sandboxes are the host interpreter, so none get built.

    get_python_runtime() only constructs the runtime object; the sandbox itself
    is not provisioned until something renders in it.
    """
    (tmp_path / "partcad.yaml").write_text("desc: which interpreter\n")
    user_config = UserConfig()
    user_config.set("python_sandbox", "none")
    return pc.Context(str(tmp_path), search_root=False, user_config=user_config)


def test_a_python_newer_than_the_pins_is_held_down(ctx):
    """Every sandbox is preloaded with the CAD stack, so every sandbox is bounded."""
    assert ctx.get_python_runtime("3.99").version == sandbox_versions.MAX_PYTHON_VERSION_CAD


@pytest.mark.parametrize("version", ["3.11", "3.12", sandbox_versions.MAX_PYTHON_VERSION_CAD])
def test_a_python_the_pins_cover_is_left_alone(ctx, version):
    assert ctx.get_python_runtime(version).version == version


def test_the_floor_is_not_applied_here(ctx):
    """Only the ceiling is universal. The floor belongs to CadQuery alone.

    CadQuery has no 3.10 release, so the factories that need it render on 3.11 or
    newer - but a 3.10 sandbox is a perfectly good place to convert an STL, and
    forcing every one of them up to 3.11 would provision a second sandbox to do
    what the first could.
    """
    assert ctx.get_python_runtime("3.10").version == "3.10"


def test_holding_a_version_down_is_said_out_loud_once(ctx, caplog):
    """Silently rendering on an interpreter nobody asked for is its own bug report."""
    with caplog.at_level("WARNING"):
        ctx.get_python_runtime("3.99")
        ctx.get_python_runtime("3.99")

    said = [record for record in caplog.records if "3.99" in record.message]
    assert len(said) == 1
    assert sandbox_versions.MAX_PYTHON_VERSION_CAD in said[0].message


def test_no_version_at_all_is_the_pinned_one(ctx):
    """The same default as a package's, for the callers that name no version."""
    assert ctx.get_python_runtime().version == sandbox_versions.DEFAULT_PYTHON_VERSION


def test_a_version_the_bound_cannot_read_is_passed_through(ctx):
    """'pc init' writes ">=<host version>", and the schema's pattern allows it.

    Such a value is already one neither the bound nor the sandbox naming can
    reason about. That is worth fixing somewhere, but not by having the bound be
    what discovers it: a package carrying one has to keep working exactly as it
    did.
    """
    assert ctx.get_python_runtime(">=3.12").version == ">=3.12"


# --------------------------------------------------------------------------- #
# What exchanges no shapes with PartCAD is not held down                      #
# --------------------------------------------------------------------------- #


def test_what_needs_no_cad_stack_keeps_a_newer_python(ctx):
    """A plugin, a simulation or a check: their wrappers import no OCP."""
    runtime = ctx.get_python_runtime("3.15", cad=False)

    assert runtime.version == "3.15"
    assert not runtime.carries_cad_stack


def test_a_patch_release_at_the_ceiling_is_held_to_it_without_cad_too(ctx):
    """'3.14.1' would be given the stack whoever asks, so a plugin's is held to '3.14', as it was before 'cad'."""
    ceiling = sandbox_versions.MAX_PYTHON_VERSION_CAD
    runtime = ctx.get_python_runtime(ceiling + ".1", cad=False)

    assert runtime.version == ceiling
    assert runtime.carries_cad_stack
    assert runtime is ctx.get_python_runtime(ceiling)


def test_what_renders_is_still_held_down_by_default(ctx):
    """'cad' defaults to True: a caller that says nothing is one that may read a shape."""
    assert ctx.get_python_runtime("3.15").version == sandbox_versions.MAX_PYTHON_VERSION_CAD


@pytest.mark.parametrize("version", ["3.11", sandbox_versions.MAX_PYTHON_VERSION_CAD])
def test_at_or_below_the_ceiling_both_share_one_sandbox(ctx, version):
    """And it carries the stack, so a plugin that models with CadQuery still can."""
    plugin = ctx.get_python_runtime(version, cad=False)

    assert plugin is ctx.get_python_runtime(version)
    assert plugin.carries_cad_stack


def test_a_sandbox_without_the_stack_is_said_once(ctx, caplog):
    """A script's own 'import build123d' failing there names neither the version nor why."""
    with caplog.at_level("INFO"):
        ctx.get_python_runtime("3.15", cad=False)
        ctx.get_python_runtime("3.15", cad=False)
        ctx.get_python_runtime(sandbox_versions.MAX_PYTHON_VERSION_CAD, cad=False)

    said = [record for record in caplog.records if "has none" in record.message]
    assert len(said) == 1
    assert said[0].levelname == "INFO"
    assert "3.15" in said[0].message
    assert sandbox_versions.MAX_PYTHON_VERSION_CAD in said[0].message
    # Nor is it held down, so it is not warned about as if it had been.
    assert not [record for record in caplog.records if record.levelname == "WARNING"]


@pytest.mark.parametrize("cad, level", [(True, "WARNING"), (False, "INFO")])
def test_a_sandbox_below_the_stack_s_floor_has_none_and_says_so_once(ctx, caplog, cad, level):
    """No wheel of the pins exists below it, and nothing is held up to it: what renders there is warned."""
    with caplog.at_level("INFO"):
        runtime = ctx.get_python_runtime("3.9", cad=cad)
        ctx.get_python_runtime("3.9", cad=cad)

    assert runtime.version == "3.9"
    assert not runtime.carries_cad_stack
    said = [record for record in caplog.records if "has none" in record.message]
    assert len(said) == 1
    assert said[0].levelname == level
    assert "at the oldest" in said[0].message
    assert "pythonVersion %s or newer" % sandbox_versions.MIN_PYTHON_VERSION_CAD in said[0].message


class _Runtime:
    def __init__(self, carries_cad_stack):
        self.carries_cad_stack = carries_cad_stack


@pytest.mark.parametrize("carries_cad_stack", [True, False])
def test_a_plugin_is_given_cadquery_only_where_the_sandbox_has_a_stack(carries_cad_stack):
    """Above the ceiling none of it has a wheel, and the plugin asked for that Python."""
    from partcad.plugin_factory_python import PluginFactoryPython

    factory = PluginFactoryPython.__new__(PluginFactoryPython)
    factory.runtime = _Runtime(carries_cad_stack)

    if carries_cad_stack:
        assert sandbox_versions.CADQUERY in factory.cad_requirements()
        assert sandbox_versions.CADQUERY_OCP in factory.cad_requirements()
    else:
        assert factory.cad_requirements() == []
