#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which interpreter a sandbox ends up on.

Two halves of one question: what a package that names no Python gets, and what
one that names a Python does. The first is PartCAD's to choose, and may be what
the machine has; the second is the package's, and is that Python or an error.
"""

import asyncio
import os

import pytest

import partcad as pc
from partcad import sandbox_versions
from partcad.project_config import Configuration
from partcad.runtime_python import PythonRuntime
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
    assert not isinstance(config.python_version, sandbox_versions.Default)


def test_a_package_that_names_the_oldest_that_will_do_gets_the_pinned_one(tmp_path):
    """And that oldest, where the pinned one is older."""
    config = Configuration("test", str(tmp_path), config_obj={"pythonVersion": ">=3.10"})
    assert config.python_version == sandbox_versions.DEFAULT_PYTHON_VERSION
    assert config.python_version.minimum == "3.10"
    assert config.python_version_declared == ">=3.10"

    config = Configuration("test", str(tmp_path), config_obj={"pythonVersion": ">=3.99"})
    assert config.python_version == "3.99"
    assert isinstance(config.python_version, sandbox_versions.Default)


@pytest.fixture
def ctx(tmp_path):
    """A context whose sandboxes bring an interpreter of their own, and none of which gets built.

    get_python_runtime() only constructs the runtime object; the sandbox itself
    is not provisioned until something renders in it.
    """
    return _context(tmp_path, "conda")


def _context(tmp_path, sandbox):
    (tmp_path / "partcad.yaml").write_text("desc: which interpreter\n")
    user_config = UserConfig()
    user_config.python_sandbox = sandbox
    return pc.Context(str(tmp_path), search_root=False, user_config=user_config)


@pytest.mark.parametrize("version", ["3.9", "3.10", "3.11", sandbox_versions.MAX_PYTHON_VERSION_CAD, "3.14.1", "3.99"])
@pytest.mark.parametrize("cad", [True, False])
def test_the_python_that_was_asked_for_is_the_one_there_is(ctx, version, cad):
    """Not the nearest one the pins cover: what they do not cover is an error where it is needed, and says so."""
    runtime = ctx.get_python_runtime(version, cad=cad)
    assert runtime.version == version
    assert not isinstance(runtime.version, sandbox_versions.Default)


def test_no_version_at_all_is_the_pinned_one(ctx):
    """The same default as a package's, for the callers that name no version."""
    assert ctx.get_python_runtime().version == sandbox_versions.DEFAULT_PYTHON_VERSION


def test_a_range_is_the_pinned_one_where_that_is_in_it(ctx):
    """'pythonVersion: ">=3.10"' names no Python: it says which would do."""
    assert ctx.get_python_runtime(">=3.10").version == sandbox_versions.DEFAULT_PYTHON_VERSION
    assert ctx.get_python_runtime(">=3.99").version == "3.99"


def test_a_python_that_cannot_be_read_is_refused(ctx):
    with pytest.raises(ValueError, match="'newest' is not a Python version"):
        ctx.get_python_runtime("newest")


def test_a_default_that_was_narrowed_is_kept(ctx):
    """What cannot run on PartCAD's default asks for a default of its own, and gets that one."""
    assert ctx.get_python_runtime(sandbox_versions.Default("3.10")).version == "3.10"


@pytest.mark.parametrize("asked, expected", [(None, "3.13"), (">=3.12", "3.13"), ("3.14", "3.14"), ("3.12", "3.12")])
def test_cadquery_runs_on_the_newest_python_it_is_built_for(tmp_path, asked, expected, monkeypatch):
    """On an Intel Mac that is not the default everything else runs on; its shapes are cached as everybody's are."""
    from partcad.part_factory_cadquery import PartFactoryCadquery
    from partcad.sketch_factory_cadquery import SketchFactoryCadquery
    from partcad.sketch_factory_dxf import SketchFactoryDxf

    narrowed = sandbox_versions.Default("3.13", maximum="3.13")
    for factory in (PartFactoryCadquery, SketchFactoryCadquery, SketchFactoryDxf):
        assert factory.DEFAULT_PYTHON_VERSION is sandbox_versions.DEFAULT_PYTHON_VERSION_CADQUERY
        monkeypatch.setattr(factory, "DEFAULT_PYTHON_VERSION", narrowed)
    (tmp_path / "s.py").write_text("")
    (tmp_path / "s.dxf").write_text("")
    runs_on = []
    get_python_runtime = pc.Context.get_python_runtime

    def noted(self, version=None, *args, **kwargs):
        made = get_python_runtime(self, version, *args, **kwargs)
        runs_on.append(made.version)
        return made

    monkeypatch.setattr(pc.Context, "get_python_runtime", noted)
    ctx = _context(tmp_path, "conda")
    (tmp_path / "partcad.yaml").write_text(
        ("pythonVersion: '%s'\n" % asked if asked else "")
        + "parts:\n  cq: {type: cadquery, path: s.py}\n  b3d: {type: build123d, path: s.py}\n"
        + "sketches:\n  drawn: {type: cadquery, path: s.py}\n  read: {type: dxf, path: s.dxf}\n"
    )
    ctx = pc.Context(str(tmp_path), search_root=False, user_config=ctx.user_config)
    project = ctx.get_project(ctx.name)

    def made(get, name):
        runs_on.clear()
        return get(name), runs_on[-1]

    everybody = sandbox_versions.resolve_python_version(asked)
    for get, name in ((project.get_part, "cq"), (project.get_sketch, "drawn"), (project.get_sketch, "read")):
        shape, version = made(get, name)
        assert version == expected
        assert shape.environment_cache_key.startswith("python==%s;" % everybody)
    assert made(project.get_part, "b3d")[1] == everybody


@pytest.mark.parametrize("sandbox", ["none", "venv"])
def test_a_default_is_the_python_the_host_has(tmp_path, sandbox, monkeypatch):
    """Where the sandbox runs one of the host's: it is of that one, and says so, in its directory's name too."""
    monkeypatch.setattr(PythonRuntime, "_probe_version", lambda self, path, components=2: "3.13")
    monkeypatch.setattr("shutil.which", lambda name: "/host/python3" if name == "python3" else None)
    ctx = _context(tmp_path, sandbox)

    runtime = ctx.get_python_runtime()
    assert runtime.version == "3.13"
    assert "-3.13-" in os.path.basename(runtime.path)
    # The one of whoever asks for that very Python.
    assert ctx.get_python_runtime("3.13") is runtime
    assert ctx.get_python_runtime(">=3.12") is runtime
    # And not of whoever asks for another.
    assert ctx.get_python_runtime("3.12").version == "3.12"


@pytest.mark.parametrize("asked, wanted", [("3.12", "3.12"), (">=3.14", "3.14 or newer"), ("3.13.2", "3.13.2")])
@pytest.mark.parametrize("sandbox", ["none", "venv"])
def test_a_python_the_host_does_not_have_is_an_error(tmp_path, sandbox, asked, wanted, monkeypatch):
    """When something is about to run in it, and not when its package is loaded."""
    monkeypatch.setattr(
        PythonRuntime, "_probe_version", lambda self, path, components=2: "3.13.1" if components == 3 else "3.13"
    )
    monkeypatch.setattr("shutil.which", lambda name: "/host/python3" if name == "python3" else None)
    runtime = _context(tmp_path, sandbox).get_python_runtime(asked)
    runtime.path = str(tmp_path / "sandbox")

    said = "Python %s was asked for and this host has 3.13" % wanted
    with pytest.raises(RuntimeError, match=said):
        runtime.once()
    with pytest.raises(RuntimeError, match=said):
        asyncio.run(runtime.once_async())


@pytest.mark.parametrize("requirement", [sandbox_versions.CADQUERY, sandbox_versions.BUILD123D])
def test_a_library_there_is_none_of_for_the_python_asked_for_is_an_error(ctx, requirement):
    """CadQuery has no 3.10 release and nothing has a 3.15 one: neither is rendered on another Python instead."""
    runtime = ctx.get_python_runtime("3.15")
    with pytest.raises(RuntimeError, match="There is no '%s' for Python 3.15.*'pythonVersion'" % requirement):
        runtime.refuse_unavailable([requirement])

    runtime = ctx.get_python_runtime("3.10")
    if requirement == sandbox_versions.CADQUERY:
        with pytest.raises(RuntimeError, match="There is no '%s' for Python 3.10" % requirement):
            runtime.refuse_unavailable([requirement])
    else:
        runtime.refuse_unavailable([requirement])


# --------------------------------------------------------------------------- #
# What exchanges no shapes with PartCAD needs no stack                        #
# --------------------------------------------------------------------------- #


def test_what_needs_no_cad_stack_keeps_a_newer_python(ctx):
    """A plugin, a simulation or a check: their wrappers import no OCP."""
    runtime = ctx.get_python_runtime("3.15", cad=False)

    assert runtime.version == "3.15"
    assert not runtime.carries_cad_stack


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
    # A plugin may well need none of it, so it is no warning.
    assert not [record for record in caplog.records if record.levelname == "WARNING"]


@pytest.mark.parametrize("cad, level", [(True, "WARNING"), (False, "INFO")])
def test_a_sandbox_below_the_stack_s_floor_has_none_and_says_so_once(ctx, caplog, cad, level):
    """No wheel of the pins exists below it: what renders there is warned."""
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
