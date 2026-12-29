#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Unit tests for the `cae:` section: how an analysis picks its implementation.

`cae:` is an output section of the same shape as `export:` and `render:` and is
resolved by the same code, which is the point of it - and also the risk. Two
things have to stay true and are what is checked here:

* a `cae:` file type is **not** an output format. `pc render -t fea` must not
  find it, and it must not fall back to a render implementation.
* the implementation comes from the user configuration by default, is named as
  `<package>:<file type>`, and the file it writes is named after the analysis as
  well as the object - `bracket.fea.vtu`, because a part has as many results as
  it has analyses.

No solver and no sandbox: everything here stops at the point where the script
would be run.
"""

import asyncio
import importlib.util
import json
import os
import sys
import textwrap

import pytest

import partcad as pc
from partcad import cae, output
from partcad.qual.basic.cae import CaeTest

EXAMPLES = "examples"


@pytest.fixture(scope="module")
def ctx():
    """A context over the shipped examples, for the questions about `//builtin`."""
    return pc.Context(EXAMPLES)


# --------------------------------------------------------------------------- #
# The section is its own                                                      #
# --------------------------------------------------------------------------- #


def test_cae_is_not_an_output_section():
    """'pc export'/'pc render' must not offer an analysis as a file type."""
    assert output.CAE not in output.SECTIONS
    assert output.CAE in output.ALL_SECTIONS


def test_cae_has_no_fallback_section():
    """An export implementation cannot stand in for a solver, or the reverse."""
    assert output.config_sections(output.CAE) == (output.CAE,)
    assert output.CAE not in output.config_sections(output.EXPORT)
    assert output.CAE not in output.config_sections(output.RENDER)


def test_cae_has_no_builtin_package(ctx):
    """PartCAD ships no solver, so there is no bottom layer for 'cae:'.

    Asked of the two functions that used to index 'BUILTIN_PACKAGES' directly:
    a KeyError here is what a user would have seen instead of "no implementation
    is configured".
    """
    assert output.CAE not in output.BUILTIN_PACKAGES
    assert output.builtin_project(ctx, output.CAE) is None
    assert output.builtin_formats(ctx, output.CAE) == {}


def test_an_analysis_is_not_a_known_output_format(ctx):
    """'fea' is not something 'pc render -t' or 'pc export -t' can name."""
    assert output.section_of(ctx, cae.FEA) is None
    assert cae.FEA not in output.all_formats(ctx)


# --------------------------------------------------------------------------- #
# Resolving an implementation                                                 #
# --------------------------------------------------------------------------- #

PACKAGE = textwrap.dedent("""
    name: //cae-test
    parts:
      bracket:
        type: step
        path: bracket.step
        fea:
          fix:
            - m3-screw
          load:
            hook: 5 kg
    cae:
      fea:
        path: solve.py
        extension: vtu
        iterations: 3
      plot:
        path: solve.py
        extension: png
      nothing:
        # Declared without an 'extension:', which an analysis has no default for:
        # a misconfigured plugin, as opposed to a missing one.
        path: solve.py
    """)


@pytest.fixture
def package(tmp_path, monkeypatch):
    """A package that implements 'fea' itself, so nothing has to be fetched."""
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    (tmp_path / "solve.py").write_text("def process(path, request):\n    return {'success': True}\n")
    # Not read by anything here: a part is resolved from its declaration, and
    # the geometry is only built when something asks for it.
    (tmp_path / "bracket.step").write_text("")
    ctx = pc.Context(str(tmp_path))
    # Pointed at the package's own implementation, because `CaeTest` now fails a
    # part whose plugin does not resolve -- and the shipped default names the
    # public CalculiX package, which is not here. A test that is about
    # resolution overrides this again.
    monkeypatch.setattr(ctx.user_config, "cae_fea_implementation", "//cae-test:fea")
    return ctx


def _bracket(package):
    """The one part of the fixture package, which declares an `fea:` section."""
    part = package.get_part(":bracket")
    assert part is not None
    return part


def test_the_analysis_names_the_file_as_well_as_the_object(package):
    """'bracket.fea.vtu': a part has as many results as it has analyses."""
    part = _bracket(package)
    impl, filepath = part.analysis_getopts(package, cae.FEA, cae.FEA, package.get_project("//cae-test"))
    assert os.path.basename(filepath) == "bracket.fea.vtu"
    assert impl.section == output.CAE
    # Everything that is not implementation or output plumbing reaches the
    # script as a parameter, exactly as it does for an export format.
    assert impl.parameters["iterations"] == 3


def test_the_file_type_need_not_be_named_after_the_analysis(package):
    """What the file is named after is the analysis; the type only picks a script.

    A user who points 'caeFeaImplementation' at '<package>:plot' is choosing an
    implementation, not renaming their results.
    """
    part = _bracket(package)
    _impl, filepath = part.analysis_getopts(package, cae.FEA, "plot", package.get_project("//cae-test"))
    assert os.path.basename(filepath) == "bracket.fea.png"


def test_an_implementation_that_says_no_extension_is_refused(package, tmp_path):
    """Which format an analysis writes is the implementation's to state.

    Guessing on its behalf would put a name on a file whose contents are
    something else, which is worse than saying so.
    """
    without = PACKAGE.replace("    extension: vtu\n", "")
    assert without != PACKAGE
    (tmp_path / "partcad.yaml").write_text(without)
    context = pc.Context(str(tmp_path))
    part = context.get_part(":bracket")
    with pytest.raises(Exception, match="extension"):
        part.analysis_getopts(context, cae.FEA, cae.FEA, context.get_project("//cae-test"))


def test_the_default_implementation_comes_from_the_user_configuration(package, monkeypatch):
    """'pc cae fea :bracket' works in a package that says nothing about solvers."""
    monkeypatch.setattr(package.user_config, "cae_fea_implementation", "//cae-test:fea")
    part = _bracket(package)
    project, format_name = part._analysis_implementation(package, cae.FEA, None)
    assert (project.name, format_name) == ("//cae-test", "fea")


def test_the_default_comes_from_the_context_and_not_the_process(package, monkeypatch):
    """A daemon builds its context from the *caller's* configuration.

    Its own is whatever the environment held when something first started it, so
    reading the process-wide singleton here would run the analysis under the
    daemon's default while `cae.defaults` -- which the IDE pre-fills its field
    from -- reported the caller's. The two would disagree silently, and the
    field would name a solver that did not run.
    """
    from partcad_utils.user_config import user_config as process_wide

    monkeypatch.setattr(process_wide, "cae_fea_implementation", "//wrong:fea")
    monkeypatch.setattr(package.user_config, "cae_fea_implementation", "//cae-test:fea")

    part = _bracket(package)
    project, _format_name = part._analysis_implementation(package, cae.FEA, None)
    assert project.name == "//cae-test"


def test_an_implementation_may_be_named_for_one_run(package):
    """What `pc cae fea --implementation` and the IDE's field both do."""
    part = _bracket(package)
    project, format_name = part._analysis_implementation(package, cae.FEA, "//cae-test:plot")
    assert (project.name, format_name) == ("//cae-test", "plot")


def test_a_package_on_its_own_means_the_analysis_of_that_package(package):
    """The spelling a package publishing one implementation per analysis gets."""
    part = _bracket(package)
    project, format_name = part._analysis_implementation(package, cae.FEA, "//cae-test")
    assert (project.name, format_name) == ("//cae-test", "fea")


def test_a_missing_implementation_package_says_which_one(package):
    """A package nobody declared as a dependency is named, not just refused."""
    part = _bracket(package)
    with pytest.raises(Exception, match="//nowhere"):
        part._analysis_implementation(package, cae.FEA, "//nowhere:fea")


def test_an_implementation_package_that_did_not_load_says_so(package, monkeypatch):
    """A package that failed to load is reported as that, not as a bad declaration.

    A broken package is not None -- it resolves, carrying an empty configuration
    -- so without this guard the next thing to go wrong is 'analysis_getopts'
    reporting that the implementation declared no 'extension:', which sends the
    reader to look at a file that was never read. A git dependency that could
    not be fetched is what this looks like in practice, and is the common case
    by a distance.
    """
    project = package.get_project("//cae-test")
    monkeypatch.setattr(project, "broken", True)
    part = _bracket(package)
    with pytest.raises(Exception, match="did not load"):
        part._analysis_implementation(package, cae.FEA, "//cae-test:fea")


def test_the_cache_key_follows_the_implementations_own_options(package, tmp_path, monkeypatch):
    """A solver parameter is part of the question, so it has to move the key.

    Most of what a solver is told comes from the *implementing* package's
    defaults rather than from the object's own `cae:` section, so a key built
    from the object's section alone would answer a re-tuned mesh size with the
    verdict from before it was re-tuned.
    """
    monkeypatch.setattr(package.user_config, "cae_fea_implementation", "//cae-test:fea")
    before = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(package, _bracket(package)))

    (tmp_path / "partcad.yaml").write_text(PACKAGE.replace("iterations: 3", "iterations: 9"))
    retuned = pc.Context(str(tmp_path))
    retuned.user_config.cae_fea_implementation = "//cae-test:fea"
    after = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(retuned, retuned.get_part(":bracket")))

    assert before and after and before != after


def test_a_nickname_does_not_move_the_checks_key(package, tmp_path, monkeypatch):
    """Naming a solver re-runs nothing: 'nickname' is in no key built from a 'cae:' section."""
    before = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(package, _bracket(package)))

    (tmp_path / "partcad.yaml").write_text(PACKAGE.replace("iterations: 3", "iterations: 3\n    nickname: CalculiX"))
    named = pc.Context(str(tmp_path))
    named.user_config.cae_fea_implementation = "//cae-test:fea"
    assert named.get_project("//cae-test").config_obj["cae"]["fea"]["nickname"] == "CalculiX"
    after = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(named, named.get_part(":bracket")))

    assert before and after == before


def test_the_cache_key_is_its_own_when_the_implementation_does_not_resolve(package, monkeypatch):
    """An unresolved implementation is its own answer and must not borrow a real one's key."""
    monkeypatch.setattr(package.user_config, "cae_fea_implementation", "//nowhere:fea")
    key = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(package, _bracket(package)))
    monkeypatch.setattr(package.user_config, "cae_fea_implementation", "//cae-test:fea")
    assert key != asyncio.run(CaeTest(cae.FEA).cache_key_suffix(package, _bracket(package)))


def test_the_part_declaration_is_read_as_boundary_conditions(package):
    """The `fea:` section of a real package reaches `partcad.cae` intact."""
    part = _bracket(package)
    config = cae.config_of(part, cae.FEA)
    assert config.fixtures == {"m3-screw": [cae.EVERY_INSTANCE]}
    assert config.loads["hook"][cae.EVERY_INSTANCE] == pytest.approx(5 * cae.GRAVITY)
    # The other analysis is simply not declared, which is not an error.
    assert cae.config_of(part, cae.CFD) is None


def test_analysing_what_declares_nothing_says_so(package):
    """The sentence the CLI prints and the IDE's tab shows, in one place."""
    import asyncio

    part = _bracket(package)
    with pytest.raises(cae.CaeConfigError, match="declares no 'cfd:' section"):
        asyncio.run(part.analyze_async(package, cae.CFD))


# --------------------------------------------------------------------------- #
# The check `pc qual test` runs                                                    #
# --------------------------------------------------------------------------- #
#
# `CaeTest` has one verdict -- "did the analysis say anything?" -- and three
# ways of not reaching it, which are different failures and have to read as
# different sentences. None of them needs a solver: what runs the analysis is
# `Shape.analyze_async`, and every branch below is what the check does with what
# that returned or raised.


@pytest.fixture(autouse=True)
def a_container_runtime(monkeypatch):
    """Every check below runs as if this machine had one, unless it says not to.

    `CaeTest` has one excuse for not failing an analysis that produced no
    answer, and it is the absence of a container runtime for an implementation
    that names an image (see `ImplementationTest._verdict`). Left to the real answer, every test here would assert
    the strict contract on a machine with Docker and the lenient one on a
    machine without -- which is the failure a contract test exists to catch,
    applied to itself.
    """
    from partcad import runtime as pc_runtime

    monkeypatch.setattr(pc_runtime, "docker_available", lambda: True)


def _no_container_runtime(monkeypatch, ctx=None, sandbox="venv"):
    """The one machine that can excuse anything, for the tests that are about it.

    The sandbox is pinned too, and not as a formality: `remote` runs the
    implementation in a container on another machine, so it counts as a
    container runtime however little Docker this host has.
    """
    from partcad import runtime as pc_runtime

    monkeypatch.setattr(pc_runtime, "docker_available", lambda: False)
    if ctx is not None:
        monkeypatch.setattr(ctx.user_config, "python_sandbox", sandbox)


def _analysis(part, monkeypatch, result=None, error=None):
    """Stand in for the solver: hand the check a result, or raise at it."""

    async def analyze_async(ctx, analysis, **kwargs):
        if error is not None:
            raise error
        return result

    monkeypatch.setattr(part, "analyze_async", analyze_async)


def test_the_check_passes_a_part_whose_analysis_found_nothing(package, monkeypatch):
    """An empty findings array is the pass. That is the whole verdict."""
    import asyncio

    part = _bracket(package)
    _analysis(part, monkeypatch, result={"findings": [], "filepath": "bracket.fea.vtu"})
    assert asyncio.run(CaeTest(cae.FEA).test([], package, part)) is CaeTest.TEST_PASSED


def test_the_check_fails_a_part_whose_analysis_reported_something(package, monkeypatch, caplog):
    """A finding is the failure, and the report says what was found."""
    import asyncio

    part = _bracket(package)
    _analysis(part, monkeypatch, result={"findings": [{"message": "too thin", "severity": "error"}]})
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], package, part)) is CaeTest.TEST_FAILED
    assert "too thin" in caplog.text


def test_a_part_that_declares_nothing_is_not_checked(package, monkeypatch):
    """`cfd:` is undeclared on this part, so the CFD check has nothing to say.

    Passing rather than failing is the point: a `pc qual test -r` over a package tree
    would otherwise fail every bolt in it for not asking to be analysed.
    """
    import asyncio

    part = _bracket(package)

    async def never(*args, **kwargs):
        raise AssertionError("the analysis must not be run for an undeclared section")

    monkeypatch.setattr(part, "analyze_async", never)
    assert asyncio.run(CaeTest(cae.CFD).test([], package, part)) is CaeTest.TEST_PASSED


def test_an_analysis_that_could_not_run_fails(package, monkeypatch, caplog):
    """A plugin that was asked and did not deliver has failed.

    Not a skip. A skip says the question does not apply here; this question
    applies -- the part asked it by declaring `fea:` -- and went unanswered.
    Calling that a pass reports a part as checked when nothing checked it, which
    is how a CFD implementation that never converges stayed green.
    """
    import asyncio

    part = _bracket(package)
    _analysis(part, monkeypatch, error=Exception("ccx: not found"))
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], package, part)) is CaeTest.TEST_FAILED
    assert "could not be run" in caplog.text
    assert "ccx: not found" in caplog.text


def test_a_sandbox_that_would_not_start_fails_and_names_both_remedies(package, monkeypatch, caplog):
    """`SandboxUnavailable` on a machine that has a container runtime.

    An image that cannot be pulled, or one that will not start, reaches this
    check as the same exception the absence of a runtime does -- and here a
    runtime answers, so it is not that. Something is wrong that somebody can
    fix, and the part asked a question and got no answer.

    What the reader is owed is both ways out, because either fixes it and only
    they know which is easier where they are. The machine with no runtime at all
    is below, and is the one skip this check accepts.
    """
    import asyncio

    from partcad import runtime as pc_runtime

    part = _bracket(package)
    _analysis(part, monkeypatch, error=pc_runtime.SandboxUnavailable("no container runtime is available here"))

    test_ctx = {}
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], package, part, test_ctx)) is CaeTest.TEST_FAILED

    assert "no container runtime is available here" in caplog.text
    assert "start a container runtime" in caplog.text
    assert "install what this implementation needs" in caplog.text
    # Still not remembered: starting a container runtime changes no cache key,
    # so a remembered verdict would outlive its reason.
    assert test_ctx.get(CaeTest.NOT_CACHEABLE) is True


def test_a_missing_solver_fails_the_same_way(package, monkeypatch, caplog):
    """The two used to be opposites; now they are one answer with two remedies.

    Both leave the analysis unrun, and under the current contract that is what
    decides it: the part asked a question and nothing answered.
    """
    import asyncio

    part = _bracket(package)
    _analysis(part, monkeypatch, error=Exception("ccx: not found"))
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], package, part)) is CaeTest.TEST_FAILED


def test_only_the_missing_runtime_carries_the_remedy(package, monkeypatch, caplog):
    """A solver the implementation could not find is the implementation's to explain.

    PartCAD adds the two-remedy line only where it knows both apply -- which is
    where the implementation never ran and so said nothing at all. Adding it to
    every failure would tell somebody whose mesher crashed to start Docker.
    """
    import asyncio

    part = _bracket(package)
    _analysis(part, monkeypatch, error=Exception("ccx: not found"))
    with caplog.at_level("ERROR"):
        asyncio.run(CaeTest(cae.FEA).test([], package, part))

    assert "start a container runtime" not in caplog.text


def test_the_failure_names_the_implementation_and_the_platform(package, monkeypatch, caplog):
    """ "Not installed" is a puzzle; the same sentence with a machine is an answer.

    The reasons an analysis does not run need different actions -- install a
    solver, use another machine, fix the package -- and only the implementation
    knows which. So its sentence is relayed verbatim, and what PartCAD adds is
    the two things it cannot know it is missing: who was asked, and where.
    """
    import asyncio
    import platform

    part = _bracket(package)
    _analysis(part, monkeypatch, error=Exception("gmsh has no wheel for this platform"))
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], package, part)) is CaeTest.TEST_FAILED

    assert "//cae-test:fea" in caplog.text
    assert platform.machine() in caplog.text
    assert platform.system() in caplog.text
    assert "gmsh has no wheel for this platform" in caplog.text


def test_a_failure_that_may_be_the_machine_is_not_remembered(package, monkeypatch):
    """A verdict that turned on the machine must not outlive the machine.

    The cache key describes the *question* -- the shape, the boundary
    conditions, the implementation and its options -- and nothing in it
    describes whether a solver is installed, because a test cannot know what its
    implementation needs. So installing CalculiX changes no key, and a cached
    failure would go on failing a part that now analyses perfectly well, in
    hundredths of a second, without going near the solver that is now there.
    """
    import asyncio

    part = _bracket(package)
    _analysis(part, monkeypatch, error=Exception("ccx: not found"))

    test_ctx = {}
    assert asyncio.run(CaeTest(cae.FEA).test([], package, part, test_ctx)) is CaeTest.TEST_FAILED
    assert test_ctx.get(CaeTest.NOT_CACHEABLE) is True


def test_a_real_verdict_is_remembered(package, monkeypatch):
    """The opt-out is for the unrun analysis alone: one that ran is cacheable.

    Running a solver is the expensive thing `pc qual test`'s cache exists for, so a
    run that produced an answer -- pass or fail -- has to stay cacheable.
    """
    import asyncio

    part = _bracket(package)
    _analysis(part, monkeypatch, result={"findings": [], "filepath": "bracket.fea.glb"})
    clean = {}
    assert asyncio.run(CaeTest(cae.FEA).test([], package, part, clean)) is CaeTest.TEST_PASSED
    assert CaeTest.NOT_CACHEABLE not in clean

    part = _bracket(package)
    _analysis(part, monkeypatch, result={"findings": [{"message": "too thin", "severity": "error"}]})
    found = {}
    assert asyncio.run(CaeTest(cae.FEA).test([], package, part, found)) is CaeTest.TEST_FAILED
    assert CaeTest.NOT_CACHEABLE not in found


def test_a_plugin_that_does_not_resolve_fails_the_check(package, monkeypatch, caplog):
    """A named implementation that is not there is wrong everywhere, not here.

    Both ways of not analysing a part fail now, but they are still different
    failures and must read differently: a plugin that cannot be *resolved* --
    not a dependency, misspelt, a package that did not load -- is a fact about
    the configuration, true on every machine, and no amount of installing fixes
    it. It must say which name did not resolve, and it must not start an
    analysis to find out.
    """
    import asyncio

    part = _bracket(package)
    monkeypatch.setattr(package.user_config, "cae_fea_implementation", "//nowhere:fea")

    async def never(*args, **kwargs):
        raise AssertionError("the analysis must not be started when its plugin is missing")

    monkeypatch.setattr(part, "analyze_async", never)
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], package, part)) is CaeTest.TEST_FAILED
    assert "could not be resolved" in caplog.text
    assert "//nowhere" in caplog.text


def test_a_plugin_that_says_nothing_about_its_output_fails_the_check(package, monkeypatch, caplog):
    """A misconfigured plugin is the other half of it, and fails for the same reason.

    The package resolves, and declares a file type that does not say what file it
    writes. An analysis has no default extension to fall back on -- 3D field or
    2D plot is the implementation's decision -- so this is a bug in that package,
    which is not something the machine running `pc qual test` can mend.
    """
    import asyncio

    part = _bracket(package)
    # 'nothing' is declared with no 'extension:'; see PACKAGE above.
    monkeypatch.setattr(package.user_config, "cae_fea_implementation", "//cae-test:nothing")
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], package, part)) is CaeTest.TEST_FAILED
    assert "could not be resolved" in caplog.text


def test_a_part_may_name_the_plugin_it_was_written_against(package, monkeypatch):
    """`implementation:` on the part outranks the user configuration.

    A part that declares one is saying which solver its numbers were produced
    with, which is a property of the part. It is how a package can ship a working
    analysis without every reader first pointing `caeFeaImplementation`
    somewhere.
    """
    part = _bracket(package)
    monkeypatch.setattr(package.user_config, "cae_fea_implementation", "//nowhere:fea")
    monkeypatch.setitem(part.config["fea"], "implementation", "//cae-test:fea")

    project, format_name = part._analysis_implementation(
        package, cae.FEA, declared=cae.config_of(part, cae.FEA).implementation
    )
    assert project.name == "//cae-test"
    assert format_name == cae.FEA


def test_the_command_line_still_outranks_the_part(package, monkeypatch):
    """'-i' is about this run, so it wins over what the part was written with."""
    part = _bracket(package)
    monkeypatch.setitem(part.config["fea"], "implementation", "//nowhere:fea")
    project, format_name = part._analysis_implementation(
        package, cae.FEA, "//cae-test:plot", declared=cae.config_of(part, cae.FEA).implementation
    )
    assert project.name == "//cae-test"
    assert format_name == "plot"


# --------------------------------------------------------------------------- #
# A relative name belongs to whoever said it                                  #
# --------------------------------------------------------------------------- #
#
# The tree below is the one `pc qual test -r` walks: a root package, a package under
# it holding the part, and the plugin that package imported. The context is
# created for the root, so the *current* package is the root and not the part's
# -- which is the whole point. `pc qual test -r --package //pub/examples/partcad` runs
# in exactly that arrangement, and a part deep in the tree that names its plugin
# relatively has to resolve it from where it is rather than from where the
# command was run.

NESTED_ROOT = textwrap.dedent("""
    name: //cae-test
    dependencies:
      pkg:
        type: local
        path: pkg
    """)

NESTED_PACKAGE = textwrap.dedent("""
    dependencies:
      plugin:
        type: local
        path: plugin
    parts:
      bracket:
        type: step
        path: bracket.step
        fea:
          implementation: plugin:fea
          fix:
            - m3-screw
          load:
            hook: 5 kg
    """)

NESTED_PLUGIN = textwrap.dedent("""
    cae:
      fea:
        path: solve.py
        extension: vtu
    """)


@pytest.fixture
def nested(tmp_path):
    """A part one package down, naming a plugin one package further down."""
    (tmp_path / "partcad.yaml").write_text(NESTED_ROOT)
    pkg = tmp_path / "pkg"
    plugin = pkg / "plugin"
    plugin.mkdir(parents=True)
    (pkg / "partcad.yaml").write_text(NESTED_PACKAGE)
    (pkg / "bracket.step").write_text("")
    (plugin / "partcad.yaml").write_text(NESTED_PLUGIN)
    (plugin / "solve.py").write_text("def process(path, request):\n    return {'success': True}\n")

    ctx = pc.Context(str(tmp_path))
    # The premise, asserted rather than assumed: the command is being run at the
    # root, so nothing here resolves 'plugin' by accident.
    assert ctx.get_current_project_path() == "//cae-test"
    part = ctx.get_part("//cae-test/pkg:bracket")
    assert part is not None
    return ctx, part


def test_a_relative_plugin_resolves_against_the_package_that_named_it(nested):
    """'implementation: plugin:fea' means the 'plugin' *that package* imported.

    Resolving it against the current package instead makes the same declaration
    mean different things depending on which directory the command was run from,
    and means nothing at all under 'pc qual test -r' over a tree -- which runs with
    the tree's root current and every part one or more packages below it.
    """
    ctx, part = nested
    project, format_name = part._analysis_implementation(
        ctx, cae.FEA, declared=cae.config_of(part, cae.FEA).implementation
    )
    assert project.name == "//cae-test/pkg/plugin"
    assert format_name == "fea"


def test_the_check_resolves_a_relative_plugin_from_a_tree_root(nested, monkeypatch):
    """The same thing through 'pc qual test', which is where it was found.

    A plugin that does not resolve is a failure now, so this is the difference
    between 'Examples (PartCAD)' green and 'Examples (PartCAD)' red.
    """
    import asyncio

    ctx, part = nested
    _analysis(part, monkeypatch, result={"findings": []})
    assert asyncio.run(CaeTest(cae.FEA).test([], ctx, part)) is CaeTest.TEST_PASSED


ROOT_ONLY_PACKAGE = textwrap.dedent("""
    dependencies:
      plugin:
        type: local
        path: plugin
    parts:
      bracket:
        type: step
        path: bracket.step
        fea:
          implementation: plugin:fea
          fix:
            - m3-screw
          load:
            hook: 5 kg
    """)


def test_a_relative_plugin_resolves_from_an_unnamed_root_package(tmp_path):
    """The root package declares no name of its own, so it is called '//'.

    Every package 'pc init' creates is this package, which makes it the shape a
    first relative 'implementation:' is most likely written in -- and the one
    where the name is built by joining onto something that already ends in the
    separator.
    """
    (tmp_path / "partcad.yaml").write_text(ROOT_ONLY_PACKAGE)
    (tmp_path / "bracket.step").write_text("")
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    (plugin / "partcad.yaml").write_text(NESTED_PLUGIN)
    (plugin / "solve.py").write_text("def process(path, request):\n    return {'success': True}\n")

    ctx = pc.Context(str(tmp_path))
    assert ctx.name == "//"
    part = ctx.get_part(":bracket")
    assert part is not None and part.project_name == "//"

    project, _format_name = part._analysis_implementation(
        ctx, cae.FEA, declared=cae.config_of(part, cae.FEA).implementation
    )
    assert project.name == "//plugin"


def test_a_relative_name_on_the_command_line_is_still_the_user_s(nested):
    """'-i plugin:fea' is a name the user typed, so it means what they can see.

    Falling back to the part's package would be convenient exactly once and
    wrong afterwards: 'pc cae fea -i x:fea' would name a different 'x' for every
    part in the run, and the one the user meant for none of them.
    """
    ctx, part = nested
    with pytest.raises(Exception, match="//cae-test/plugin"):
        part._analysis_implementation(ctx, cae.FEA, "plugin:fea", declared=cae.config_of(part, cae.FEA).implementation)


def test_the_cache_key_follows_the_plugin_the_part_names(package, monkeypatch):
    """Re-pointing a part at another solver is a different question.

    The key is built from what the run *is*, and 'implementation:' is part of
    that: two solvers are two answers, and the verdict on one must not be handed
    back for the other.
    """
    part = _bracket(package)
    before = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(package, part))
    monkeypatch.setitem(part.config["fea"], "implementation", "//cae-test:plot")
    assert asyncio.run(CaeTest(cae.FEA).cache_key_suffix(package, part)) != before


def test_a_configuration_error_from_the_analysis_reads_as_one(package, monkeypatch, caplog):
    """Not every bad declaration is caught before the analysis starts.

    `analyze_async` re-reads the section and resolves the implementation, so it
    raises `CaeConfigError` of its own -- and that is a failure of the package,
    not a machine that could not run a solver. The two read differently.
    """
    import asyncio

    part = _bracket(package)
    _analysis(part, monkeypatch, error=cae.CaeConfigError("'fea:' names no load"))
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], package, part)) is CaeTest.TEST_FAILED
    assert "names no load" in caplog.text
    assert "could not be run" not in caplog.text


def test_a_malformed_section_fails_the_check_with_its_own_sentence(package, monkeypatch, caplog):
    """A package that got the declaration wrong hears why, from `pc qual test` too."""
    import asyncio

    part = _bracket(package)
    part.config["fea"] = {"load": {"hook": "5 bananas"}}
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], package, part)) is CaeTest.TEST_FAILED
    assert "bananas" in caplog.text


def test_the_cache_key_of_a_malformed_section_is_its_own(package):
    """Correcting the declaration has to re-run, not re-read the old failure."""
    part = _bracket(package)
    good = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(package, part))
    part.config["fea"] = {"load": {"hook": "5 bananas"}}
    broken = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(package, part))
    assert broken.startswith(".fea=")
    assert broken != good
    # And a section that is not one at all, which no scenario can be read out of.
    part.config["fea"] = "bananas"
    unreadable = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(package, part))
    assert unreadable.startswith(".malformed=")
    assert unreadable not in (good, broken)


def test_an_undeclared_analysis_adds_nothing_to_the_cache_key(package):
    """A shape this check does not apply to keeps the key it already had."""
    assert asyncio.run(CaeTest(cae.CFD).cache_key_suffix(package, _bracket(package))) == ""


def test_only_a_part_is_analysed(package):
    """An assembly's members each carry their own conditions; the whole has none."""

    class NotAPart:
        """Anything that is not a `Part` -- an assembly, a sketch, a scene."""

    assert asyncio.run(CaeTest(cae.FEA).cache_key_suffix(package, NotAPart())) == ""


# --------------------------------------------------------------------------- #
# The user configuration                                                      #
# --------------------------------------------------------------------------- #


def test_the_defaults_name_the_public_calculix_package():
    """Every analysis has a default, and a solver's names the file type the analysis is.

    An engine's does not: it is declared in a 'simulation:' section, under a name
    that is the engine's own ('mujoco'), and one package may have several.
    """
    from partcad_utils import cae_kinds
    from partcad_utils.user_config import DEFAULT_CAE_IMPLEMENTATIONS, user_config

    assert set(DEFAULT_CAE_IMPLEMENTATIONS) == set(cae.ANALYSES)
    for analysis in cae.ANALYSES:
        package, _, name = DEFAULT_CAE_IMPLEMENTATIONS[analysis].rpartition(":")
        assert package.startswith("//pub/feature/") and name
        assert (name == analysis) is (cae_kinds.BY_NAME[analysis].plugins == output.CAE)
        assert user_config.cae_implementation(analysis)


def test_an_unknown_analysis_has_no_configured_implementation():
    """Asked about an analysis PartCAD does not run, the configuration says so."""
    from partcad_utils.user_config import user_config

    with pytest.raises(ValueError):
        user_config.cae_implementation("acoustics")


# --------------------------------------------------------------------------- #
# The meta-wrapper carries the findings back                                  #
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def wrapper_export():
    """Import 'wrappers/wrapper_export.py' without the sandbox around it.

    Same fixture as 'test_output.py' uses, and for the same reason: the module
    imports 'wrapper_common', which needs a CAD stack this process does not
    have. Only that import is stubbed; the wrapper under test is the real one.
    """
    wrappers = os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "wrappers")

    class _Stub:
        @staticmethod
        def exception_to_str(exc):
            """The half of `wrapper_common` the wrapper needs, without the CAD stack."""
            return None if exc is None else str(exc)

        @staticmethod
        def handle_exception(exc, script=None):
            """Swallowed here: the real one logs into the sandbox's own channel."""

        @staticmethod
        def failure(exc, script=None):
            """A failure answered, with the line it was raised on: the real one reads the script."""
            return {"success": False, "exception": str(exc), "where": "the line"}

    saved = sys.modules.get("wrapper_common")
    sys.modules["wrapper_common"] = _Stub
    saved_path = list(sys.path)
    sys.path.insert(0, wrappers)
    try:
        spec = importlib.util.spec_from_file_location(
            "partcad_test_cae_wrapper_export", os.path.join(wrappers, "wrapper_export.py")
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.path[:] = saved_path
        if saved is None:
            del sys.modules["wrapper_common"]
        else:
            sys.modules["wrapper_common"] = saved


def _script(tmp_path, body):
    """An implementation script on disk, for the meta-wrapper to run."""
    path = tmp_path / "solve.py"
    path.write_text(body)
    return str(path)


def test_the_wrapper_carries_findings_back(wrapper_export, tmp_path):
    """An analysis has two outputs, and only one of them is the file."""
    script = _script(
        tmp_path,
        "def process(path, request):\n"
        "    open(path, 'w').write(request['analysis'])\n"
        "    return {'success': True, 'findings': [{'message': 'too thin', 'severity': 'error'}]}\n",
    )
    out = str(tmp_path / "out.glb")
    result = wrapper_export.process(script, out, {"analysis": "fea"})
    assert result["success"] is True
    assert result["findings"] == [{"message": "too thin", "severity": "error"}]
    assert open(out).read() == "fea"


def test_the_wrapper_carries_measurements_back(wrapper_export, tmp_path):
    """What a 'validation:' is evaluated over crosses the sandbox with the findings.

    The meta-wrapper passes on the keys it names and nothing else, and a run
    through it is the only way a real implementation's numbers reach PartCAD:
    without this, every validation reads 'reported no measurements at all'.
    """
    script = _script(
        tmp_path,
        "def process(path, request):\n"
        "    open(path, 'w').write('model')\n"
        "    return {'success': True, 'findings': [], 'measurements': {'peak_von_mises': 20.0, 'reaction': 98}}\n",
    )
    result = wrapper_export.process(script, str(tmp_path / "out.frd"), {"analysis": "fea"})
    assert result["measurements"] == {"peak_von_mises": 20.0, "reaction": 98}
    assert cae.normalize_measurements(result["measurements"]) == {"peak_von_mises": 20.0, "reaction": 98}


def test_the_wrapper_carries_the_units_of_an_implementation_s_own_measurements(wrapper_export, tmp_path):
    """Without them a number of the implementation's own is shown with no unit beside it."""
    script = _script(
        tmp_path,
        "def process(path, request):\n"
        "    open(path, 'w').write('model')\n"
        "    return {'success': True, 'measurements': {'heat_input': 5.0}, 'units': {'heat_input': 'W'}}\n",
    )
    result = wrapper_export.process(script, str(tmp_path / "out.glb"), {"analysis": "thermal"})
    assert result["units"] == {"heat_input": "W"}


def test_no_findings_is_a_pass_and_carries_nothing(wrapper_export, tmp_path):
    """An empty array does not travel: 'normalize_findings' answers [] anyway."""
    script = _script(tmp_path, "def process(path, request):\n    return {'success': True, 'findings': []}\n")
    result = wrapper_export.process(script, str(tmp_path / "out.glb"), {})
    assert "findings" not in result
    assert cae.normalize_findings(result.get("findings")) == []


def test_an_export_implementation_never_reports_findings(wrapper_export, tmp_path):
    """The key is meaningless outside 'cae:', and must not appear on its own."""
    script = _script(tmp_path, "def process(path, request):\n    return {'success': True}\n")
    result = wrapper_export.process(script, str(tmp_path / "out.step"), {})
    assert set(result) == {"success", "exception"}


def test_the_wrapper_carries_back_where_a_projection_was_looked_at_from(wrapper_export, tmp_path):
    """A render implementation's viewpoint is what the IDE's 2D tab shows beside its picture."""
    script = _script(
        tmp_path,
        "def process(path, request):\n"
        "    return {'success': True, 'viewport': {'viewport_origin': [0, 0, 100], 'viewport_up': [0, 1, 0]}}\n",
    )
    result = wrapper_export.process(script, str(tmp_path / "out.svg"), {})
    assert result["viewport"] == {"viewport_origin": [0, 0, 100], "viewport_up": [0, 1, 0]}


# --------------------------------------------------------------------------- #
# What a failure says, and who says it                                        #
# --------------------------------------------------------------------------- #


def _run_raises(part, monkeypatch, error):
    """Make the part's analysis fail where the implementation would run.

    Patched at `_analysis_run_async` rather than at `analyze_async`, because
    `analyze_async` is the thing under test: it is where the failure is turned
    into the report every caller prints.
    """

    async def run(*args, **kwargs):
        raise error

    monkeypatch.setattr(part, "_analysis_run_async", run)


def test_the_command_is_told_what_the_check_is_told(package, monkeypatch):
    """One report, written where the implementation's name is known.

    `pc qual test` used to compose this and `pc cae fea` did not, so a user who ran
    the command instead of the check was told less about the same machine. It is
    written once now, in `analyze_async`, and both of them print it.
    """
    import asyncio

    part = _bracket(package)
    _run_raises(part, monkeypatch, Exception("ccx: not found"))

    with pytest.raises(cae.CaeFailed) as raised:
        asyncio.run(part.analyze_async(package, cae.FEA))

    report = str(raised.value)
    # What it said,
    assert "ccx: not found" in report
    # which implementation was asked,
    assert "//cae-test:fea" in report
    # and which machine it did not work on.
    assert "platform:" in report


def test_the_check_prints_that_report_rather_than_writing_its_own(package, monkeypatch, caplog):
    """`pc qual test` reports what `analyze_async` wrote, and does not wrap it twice."""
    import asyncio

    part = _bracket(package)
    _run_raises(part, monkeypatch, Exception("ccx: not found"))

    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], package, part)) is CaeTest.TEST_FAILED
    assert "ccx: not found" in caplog.text
    assert "platform:" in caplog.text
    # Once. Two reports of one failure is what wrapping in both places gives.
    assert caplog.text.count("could not be run by") == 1


def test_no_container_runtime_reaches_the_check_as_itself(package, monkeypatch):
    """The type is what the check reads, even though the verdict is now the same.

    `CaeTest` tells "the implementation could not do it" from "the thing that
    runs implementations is not here" by the exception's type, and attaches the
    two-remedy line to the second. Wrapping this one in a report on the way up
    would lose that and leave the reader one way out of two.
    """
    import asyncio

    from partcad import runtime as pc_runtime

    part = _bracket(package)
    _run_raises(part, monkeypatch, pc_runtime.SandboxUnavailable("no container runtime is available here"))

    with pytest.raises(pc_runtime.SandboxUnavailable):
        asyncio.run(part.analyze_async(package, cae.FEA))


def test_a_malformed_section_stays_a_configuration_error(package, monkeypatch):
    """A part to be edited, not a machine to be equipped: a different answer."""
    import asyncio

    part = _bracket(package)
    _run_raises(part, monkeypatch, cae.CaeConfigError("'load:' names no port"))

    with pytest.raises(cae.CaeConfigError):
        asyncio.run(part.analyze_async(package, cae.FEA))


# --------------------------------------------------------------------------- #
# The one excuse: an image to run in, and no container runtime to run it      #
# --------------------------------------------------------------------------- #


# Written as a replacement rather than a second literal so that the two packages
# cannot drift: what this fixture is about is the one added line.
CONTAINERISED = PACKAGE.replace(
    "  fea:\n    path: solve.py\n",
    "  fea:\n    path: solve.py\n    dockerImage: ghcr.io/example/solver:1\n",
)
assert "dockerImage" in CONTAINERISED, "the substitution above no longer matches PACKAGE"


@pytest.fixture
def containerised(tmp_path, monkeypatch):
    """The same package, whose `fea:` names the image it runs best in."""
    (tmp_path / "partcad.yaml").write_text(CONTAINERISED)
    (tmp_path / "solve.py").write_text("def process(path, request):\n    return {'success': True}\n")
    (tmp_path / "bracket.step").write_text("")
    ctx = pc.Context(str(tmp_path))
    monkeypatch.setattr(ctx.user_config, "cae_fea_implementation", "//cae-test:fea")
    return ctx


def test_the_declaration_reaches_the_implementation(containerised):
    """The fixture is only worth anything if the image is actually read.

    It is read before anything is materialized, too, which is the case that was
    broken: `analysis_getopts` used to build the implementation without the
    package that declares it, so every `dockerImage` read this early was `None`.
    """
    project = containerised.get_project("//cae-test")
    impl, _ = _bracket(containerised).analysis_getopts(
        containerised, cae.FEA, cae.FEA, project, options_project=project
    )
    assert impl.docker_image == "ghcr.io/example/solver:1"


def test_no_container_runtime_is_a_skip_for_an_implementation_that_names_an_image(containerised, monkeypatch, caplog):
    """Nothing here could have given the implementation what it said it needs.

    It named an image, which is how it brings what pip cannot install -- a
    solver, a mesher, the shared libraries under them. Where there is no
    container runtime, nothing could have started it, so the question was never
    really put.

    It is not silent. The warning carries the whole dysfunction report -- what
    was asked, what it said, which platform -- because a skip that said less than
    a failure would be a way of not finding out.
    """
    import asyncio

    part = _bracket(containerised)
    _analysis(part, monkeypatch, error=Exception("ccx: not found"))
    _no_container_runtime(monkeypatch, containerised)

    test_ctx = {}
    with caplog.at_level("WARNING"):
        assert asyncio.run(CaeTest(cae.FEA).test([], containerised, part, test_ctx)) is CaeTest.TEST_PASSED

    assert "Qualification skipped" in caplog.text
    assert "ccx: not found" in caplog.text
    assert "no container runtime on this machine" in caplog.text
    # Nothing about the machine belongs in the cache: starting a runtime changes
    # no cache key, so a remembered skip would outlive its reason.
    assert test_ctx.get(CaeTest.NOT_CACHEABLE) is True


def test_no_container_runtime_is_no_excuse_for_an_implementation_that_names_none(package, monkeypatch, caplog):
    """It said it runs in an ordinary sandbox, and this machine has one.

    The documented rule (see "Engineering analysis" in `features.rst`): only an
    implementation that says a container is how its dependencies arrive is
    excused by there being no container to start. One that names no image and
    does not run here has failed here, and the report says why.
    """
    import asyncio

    part = _bracket(package)
    _analysis(part, monkeypatch, error=Exception("ccx: not found"))
    _no_container_runtime(monkeypatch, package)

    with caplog.at_level("WARNING"):
        assert asyncio.run(CaeTest(cae.FEA).test([], package, part)) is CaeTest.TEST_FAILED
    assert "Qualification skipped" not in caplog.text
    assert "ccx: not found" in caplog.text


def test_a_skip_is_never_logged_as_an_error(containerised, monkeypatch, caplog):
    """`pc qual test` exits non-zero on a logged error, and this run succeeded."""
    import asyncio

    part = _bracket(containerised)
    _analysis(part, monkeypatch, error=Exception("ccx: not found"))
    _no_container_runtime(monkeypatch, containerised)

    with caplog.at_level("DEBUG"):
        asyncio.run(CaeTest(cae.FEA).test([], containerised, part))

    assert not [record for record in caplog.records if record.levelname == "ERROR"]


def test_the_skip_names_the_image(containerised, monkeypatch, caplog):
    """Which image would have carried it is the next thing the reader asks."""
    import asyncio

    part = _bracket(containerised)
    _analysis(part, monkeypatch, error=Exception("ccx: not found"))
    _no_container_runtime(monkeypatch, containerised)

    with caplog.at_level("WARNING"):
        assert asyncio.run(CaeTest(cae.FEA).test([], containerised, part)) is CaeTest.TEST_PASSED
    assert "ghcr.io/example/solver:1" in caplog.text


def test_a_container_runtime_that_is_here_leaves_no_excuse(containerised, monkeypatch, caplog):
    """An image that will not pull, or a solver missing from it, is a failure.

    This is the half that makes the skip narrow enough to be worth having, and
    the half continuous integration sees: a runner has a container runtime, so
    every one of these is a failure there. Once a runtime answers, what is left
    is something somebody can fix -- and those are exactly the failures a
    plugin's own CI exists to catch.
    """
    import asyncio

    part = _bracket(containerised)
    _analysis(part, monkeypatch, error=Exception("ccx: not found"))

    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], containerised, part)) is CaeTest.TEST_FAILED
    assert "ccx: not found" in caplog.text


def test_a_missing_runtime_is_a_skip_for_the_sandbox_failure_too(containerised, monkeypatch, caplog):
    """ "The sandbox would not start" and "the solver was missing from it".

    Two ways of arriving at the same place, and they used to be answered in two
    branches that could drift apart. Both go through `_verdict` now, so a machine
    is either equipped or it is not, whichever symptom it showed.
    """
    import asyncio

    from partcad import runtime as pc_runtime

    part = _bracket(containerised)
    _analysis(part, monkeypatch, error=pc_runtime.SandboxUnavailable("no container runtime is available here"))
    _no_container_runtime(monkeypatch, containerised)

    with caplog.at_level("WARNING"):
        assert asyncio.run(CaeTest(cae.FEA).test([], containerised, part)) is CaeTest.TEST_PASSED
    assert "start a container runtime" in caplog.text


def test_a_sandbox_that_would_not_start_fails_an_implementation_that_names_no_image(package, monkeypatch, caplog):
    """The same symptom, and no excuse: nothing it declared asked for a container.

    Both remedies are still in the report, because either fixes it.
    """
    import asyncio

    from partcad import runtime as pc_runtime

    part = _bracket(package)
    _analysis(part, monkeypatch, error=pc_runtime.SandboxUnavailable("no container runtime is available here"))
    _no_container_runtime(monkeypatch, package)

    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], package, part)) is CaeTest.TEST_FAILED
    assert "start a container runtime" in caplog.text


def test_a_remote_sandbox_is_a_container_runtime(containerised, monkeypatch, caplog):
    """`pythonSandbox: remote` needs no daemon here, and has one over there.

    The implementation ran in a container; it just was not this machine's. So
    the one excuse does not apply, and reading the local daemon -- which such a
    host may perfectly well not have -- would have excused a real failure on
    every part of every package it builds.
    """
    import asyncio

    part = _bracket(containerised)
    _analysis(part, monkeypatch, error=Exception("ccx: not found"))
    _no_container_runtime(monkeypatch, containerised, sandbox="remote")

    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], containerised, part)) is CaeTest.TEST_FAILED
    assert "ccx: not found" in caplog.text


# --------------------------------------------------------------------------- #
# What an implementation reads                                                #
# --------------------------------------------------------------------------- #

DIRECTED = textwrap.dedent("""
    name: //cae-directed
    parts:
      gear:
        type: step
        path: gear.step
        fea:
          implementation: :fea
          fix:
            - hub
          load:
            tooth:
              "21": [0 N, -146 N, 12 N]
          gravity: [0, 0, 9.81]
      plain:
        type: step
        path: gear.step
        fea:
          implementation: :blind
          fix:
            - hub
          load:
            tooth: 15 kg
      bent:
        type: step
        path: gear.step
        fea:
          implementation: :blind
          fix:
            - hub
          load:
            tooth: [0 N, -146 N, 0 N]
    cae:
      fea:
        path: solve.py
        extension: glb
        reads: [force, gravity]
      blind:
        path: solve.py
        extension: glb
    """)


@pytest.fixture
def directed(tmp_path):
    """A package whose implementations say, or do not say, that they read a load's direction."""
    (tmp_path / "partcad.yaml").write_text(DIRECTED)
    (tmp_path / "solve.py").write_text("def process(path, request):\n    return {'success': True}\n")
    (tmp_path / "gear.step").write_text("")
    return pc.Context(str(tmp_path))


def test_what_an_implementation_reads_is_its_own_word_and_no_parameter(directed):
    part = directed.get_part(":gear")
    project = directed.get_project("//cae-directed")
    impl, _path = part.analysis_getopts(directed, cae.FEA, "fea", project, options_project=project)
    assert impl.reads == {"force", "gravity"}
    assert "reads" not in impl.parameters
    blind, _path = part.analysis_getopts(directed, cae.FEA, "blind", project, options_project=project)
    assert blind.reads == frozenset()


def test_a_direction_is_refused_by_an_implementation_that_does_not_read_one(directed):
    """Asked anyway, it would pull every load straight down and answer as if it had been told to."""
    import asyncio

    part = directed.get_part(":bent")
    with pytest.raises(cae.CaeConfigError, match="does not read it.*every load pulled straight down"):
        asyncio.run(part.analyze_async(directed, cae.FEA))


def test_a_magnitude_is_still_answered_by_every_implementation(directed, monkeypatch):
    """Refused before anything is asked, and only for what the section says: a magnitude reaches the run."""
    import asyncio

    part = directed.get_part(":plain")

    async def run(*args, **kwargs):
        raise RuntimeError("reached the run")

    monkeypatch.setattr(part, "get_wrapped", run)
    with pytest.raises(cae.CaeFailed, match="reached the run"):
        asyncio.run(part.analyze_async(directed, cae.FEA))


# --------------------------------------------------------------------------- #
# Several scenarios of one analysis                                           #
# --------------------------------------------------------------------------- #

SCENARIOS = PACKAGE.replace(
    """    fea:
      fix:
        - m3-screw
      load:
        hook: 5 kg
""",
    """    fea:
      loaded:
        desc: A full shelf on it
        fix:
          - m3-screw
        load:
          hook: 5 kg
      finer:
        params:
          iterations: 7
        fix:
          - m3-screw
        load:
          hook: 10 kg
""",
)


@pytest.fixture
def scenarios(tmp_path, monkeypatch):
    """The fixture package, its bracket asked two questions of one analysis."""
    assert SCENARIOS != PACKAGE
    (tmp_path / "partcad.yaml").write_text(SCENARIOS)
    (tmp_path / "solve.py").write_text("def process(path, request):\n    return {'success': True}\n")
    (tmp_path / "bracket.step").write_text("")
    ctx = pc.Context(str(tmp_path))
    monkeypatch.setattr(ctx.user_config, "cae_fea_implementation", "//cae-test:fea")
    return ctx


def test_each_scenario_names_its_own_model(scenarios):
    """'bracket.fea.loaded.vtu': one model per scenario, or each run overwrites the last."""
    part = _bracket(scenarios)
    loaded, finer = cae.of_shape(part, cae.FEA)
    project = scenarios.get_project("//cae-test")
    _impl, first = part.analysis_getopts(scenarios, cae.FEA, cae.FEA, project, scenario=loaded)
    _impl, second = part.analysis_getopts(scenarios, cae.FEA, cae.FEA, project, scenario=finer)
    assert os.path.basename(first) == "bracket.fea.loaded.vtu"
    assert os.path.basename(second) == "bracket.fea.finer.vtu"


def test_the_unnamed_form_keeps_the_model_it_always_had(package):
    """What a package's '.gitignore' already names, for a section not yet moved under a name."""
    part = _bracket(package)
    (legacy,) = cae.of_shape(part, cae.FEA)
    assert legacy.legacy
    _impl, filepath = part.analysis_getopts(
        package, cae.FEA, cae.FEA, package.get_project("//cae-test"), scenario=legacy
    )
    assert os.path.basename(filepath) == "bracket.fea.vtu"


def _capture_run(part, monkeypatch):
    """Stand in for the solver run itself, recording what each scenario asked."""
    asked = []

    async def run_async(ctx, analysis, scenario, config, project, options_project, format_name, *args):
        kwargs = args[-1]
        asked.append((scenario.name, dict(kwargs), config.loads))
        return {"findings": [], "filepath": "model"}

    monkeypatch.setattr(part, "_analysis_run_async", run_async)
    return asked


def test_a_scenario_is_run_by_name(scenarios, monkeypatch):
    part = _bracket(scenarios)
    asked = _capture_run(part, monkeypatch)
    result = asyncio.run(part.analyze_async(scenarios, cae.FEA, scenario="finer"))
    assert result["scenario"] == "finer"
    assert [name for name, _kwargs, _loads in asked] == ["finer"]
    assert asked[0][2]["hook"][cae.EVERY_INSTANCE] == pytest.approx(10 * cae.GRAVITY)


def test_the_scenario_s_params_are_under_the_run_s(scenarios, monkeypatch):
    """'params:' re-tunes the implementation for one question; a run's own parameters win over it."""
    part = _bracket(scenarios)
    asked = _capture_run(part, monkeypatch)
    asyncio.run(part.analyze_async(scenarios, cae.FEA, scenario="finer"))
    asyncio.run(part.analyze_async(scenarios, cae.FEA, scenario="finer", iterations=11))
    assert [kwargs for _name, kwargs, _loads in asked] == [{"iterations": 7}, {"iterations": 11}]


def test_which_of_several_scenarios_is_meant_has_to_be_said(scenarios, monkeypatch):
    part = _bracket(scenarios)
    _capture_run(part, monkeypatch)
    with pytest.raises(cae.CaeConfigError, match="declares 2 FEA scenarios .loaded, finer."):
        asyncio.run(part.analyze_async(scenarios, cae.FEA))
    with pytest.raises(cae.CaeConfigError, match="declares no FEA scenario 'heavier'"):
        asyncio.run(part.analyze_async(scenarios, cae.FEA, scenario="heavier"))


def test_the_check_runs_every_scenario_and_names_the_one_that_failed(scenarios, monkeypatch, caplog):
    """One scenario's findings fail the part, and the other is run all the same."""
    part = _bracket(scenarios)
    asked = []

    async def analyze_async(ctx, analysis, **kwargs):
        asked.append(kwargs.get("scenario"))
        if kwargs.get("scenario") == "loaded":
            return {"findings": [{"message": "stress exceeds yield", "severity": "error"}]}
        return {"findings": []}

    monkeypatch.setattr(part, "analyze_async", analyze_async)
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], scenarios, part)) is CaeTest.TEST_FAILED
    assert asked == ["loaded", "finer"]
    assert "FEA 'loaded' findings" in caplog.text
    assert "stress exceeds yield" in caplog.text
    assert "finer" not in caplog.text


def test_a_malformed_scenario_fails_alone(scenarios, monkeypatch, caplog):
    part = _bracket(scenarios)
    part.config["fea"]["finer"]["load"] = {"hook": "5 bananas"}
    asked = []

    async def analyze_async(ctx, analysis, **kwargs):
        asked.append(kwargs.get("scenario"))
        return {"findings": []}

    monkeypatch.setattr(part, "analyze_async", analyze_async)
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], scenarios, part)) is CaeTest.TEST_FAILED
    assert asked == ["loaded"]
    assert "'fea: finer: load: hook:'" in caplog.text


def test_every_scenario_is_in_the_cache_key(scenarios):
    """Doubling the load of one scenario is a new question."""
    part = _bracket(scenarios)
    before = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(scenarios, part))
    part.config["fea"]["finer"]["load"] = {"hook": "20 kg"}
    after = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(scenarios, part))
    part.config["fea"]["finer"]["load"] = {"hook": "10 kg"}
    part.config["fea"]["finer"]["params"] = {"iterations": 8}
    retuned = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(scenarios, part))
    assert len({before, after, retuned}) == 3


# --------------------------------------------------------------------------- #
# A scenario that says what its answer has to be                              #
# --------------------------------------------------------------------------- #


def _measured_run(part, monkeypatch, answers):
    """Stand in for the solver run, answering each scenario with its own findings and measurements.

    Only the run itself: 'analyze_async' around it is the real one, which is
    where a validation is judged.
    """
    asked = []

    async def run_async(ctx, analysis, scenario, config, project, options_project, format_name, *args):
        asked.append({"scenario": scenario.name, "request": config.to_data(), "kwargs": dict(args[-1])})
        answer = answers[scenario.name]
        return {
            "implementation": "%s:%s" % (options_project.name, format_name),
            "filepath": "model",
            "findings": answer.get("findings", []),
            "measurements": answer.get("measurements", {}),
            "units": answer.get("units", {}),
        }

    monkeypatch.setattr(part, "_analysis_run_async", run_async)
    return asked


# What CalculiX's own thresholds make of a part that is fine by the limit it states.
SAFETY_FACTOR = {
    "message": "The part does not reach the safety factor of 1.50",
    "severity": "warning",
    # The implementation's own threshold, which a validation replaces.
    "limit": "safety_factor",
}
NOWHERE = {
    "message": "The port is not near any material, so the condition on it did nothing.",
    "severity": "warning",
    "where": "hook",
}


def test_a_validation_is_judged_after_the_run_and_never_sent(scenarios, monkeypatch):
    part = _bracket(scenarios)
    part.config["fea"]["loaded"]["validation"] = "peak_von_mises <= 120"
    asked = _measured_run(part, monkeypatch, {"loaded": {"measurements": {"peak_von_mises": 58.28}}})

    result = asyncio.run(part.analyze_async(scenarios, cae.FEA, scenario="loaded"))

    assert result["measurements"] == {"peak_von_mises": 58.28}
    assert result["validation"] == {
        "expression": "peak_von_mises <= 120",
        "holds": True,
        "problem": None,
        "missing": None,
        "criteria": [
            {
                "name": "1",
                "expression": "peak_von_mises <= 120",
                "holds": True,
                "problem": None,
                "missing": None,
                "reads": ["peak_von_mises"],
            }
        ],
    }
    # Not a condition, not a parameter: the implementation is asked what it always was.
    assert "validation" not in str(asked)


def test_what_is_asked_of_a_part_is_no_part_of_what_it_is(tmp_path):
    """An edited limit judges the last solve again: a solve is kept under the key of the shape it was of."""

    def key(**said):
        root = tmp_path / str(len(list(tmp_path.iterdir())))
        root.mkdir()
        (root / "bracket.step").write_text("")
        config = {"type": "step", "path": "bracket.step", **said}
        (root / "partcad.yaml").write_text(json.dumps({"name": "//keyed", "parts": {"bracket": config}}))
        return asyncio.run(pc.Context(str(root)).get_part(":bracket").get_artifact_key_async())

    bare = key()
    assert key(fea={"loaded": {"fix": ["m3"], "validation": "reaction > 1"}}) == bare
    assert key(cfd={"through": {"outlet": ["out"]}}, cae={"fea": {"mesh_size": 2}}) == bare
    assert key(parameters={"size": 3.0}) != bare


def test_a_run_answers_with_its_numbers_as_the_rows_a_client_shows(scenarios, monkeypatch):
    """'Key: value unit', worked out from what was measured: the IDE draws these and '--json' prints them."""
    part = _bracket(scenarios)
    _measured_run(
        part,
        monkeypatch,
        {
            "finer": {
                "measurements": {"peak_von_mises": 58.28, "reaction": 49, "elements": 5208},
                "units": {"elements": ""},
            }
        },
    )
    result = asyncio.run(part.analyze_async(scenarios, cae.FEA, scenario="finer"))
    assert [(row["label"], row.get("value"), row["unit"]) for row in result["results"]] == [
        ("Peak von Mises stress", 58.28, "MPa"),
        ("Reaction force", 49, "N"),
        ("Elements", 5208, ""),
    ]


def test_a_scenario_that_states_no_validation_is_judged_as_it_always_was(scenarios, monkeypatch):
    part = _bracket(scenarios)
    _measured_run(part, monkeypatch, {"finer": {"measurements": {"peak_von_mises": 58.28}}})
    result = asyncio.run(part.analyze_async(scenarios, cae.FEA, scenario="finer"))
    assert result["validation"] is None
    assert result["measurements"] == {"peak_von_mises": 58.28}


def test_a_validation_that_holds_passes_over_the_implementation_s_own_limits(scenarios, monkeypatch, caplog):
    """The part said what it is held to: the solver's own thresholds are said, and do not decide."""
    part = _bracket(scenarios)
    part.config["fea"]["loaded"]["validation"] = "peak_von_mises <= 200"
    part.config["fea"]["finer"]["validation"] = "peak_displacement <= 2"
    measured = {"peak_von_mises": 180.0, "peak_displacement": 1.4}
    _measured_run(
        part,
        monkeypatch,
        {
            "loaded": {"findings": [SAFETY_FACTOR], "measurements": measured},
            "finer": {"measurements": measured},
        },
    )
    with caplog.at_level("WARNING"):
        assert asyncio.run(CaeTest(cae.FEA).test([], scenarios, part)) is CaeTest.TEST_PASSED
    # Said all the same, every time, beside the verdict it did not decide.
    assert "does not reach the safety factor" in caplog.text
    assert "These do not decide: they are //cae-test:fea's own limits" in caplog.text
    assert "[limit: safety_factor, which the 'validation' replaces]" in caplog.text
    assert "ERROR" not in caplog.text


def test_a_validation_that_holds_does_not_pass_a_run_whose_numbers_mean_nothing(scenarios, monkeypatch, caplog):
    """A finding that is not a threshold's says the run is not to be trusted, and fails it beside the validation."""
    part = _bracket(scenarios)
    part.config["fea"]["loaded"]["validation"] = "reaction >= 40"
    part.config["fea"]["finer"]["validation"] = "reaction >= 40"
    measured = {"reaction": 49.0}
    _measured_run(
        part,
        monkeypatch,
        {
            "loaded": {"findings": [NOWHERE, SAFETY_FACTOR], "measurements": measured},
            "finer": {"measurements": measured},
        },
    )
    with caplog.at_level("WARNING"):
        assert asyncio.run(CaeTest(cae.FEA).test([], scenarios, part)) is CaeTest.TEST_FAILED
    failure = [record.getMessage() for record in caplog.records if record.levelname == "ERROR"]
    assert len(failure) == 1
    # The finding that failed it, and the validation it failed beside, which held.
    assert "The port is not near any material" in failure[0]
    assert "FEA 'loaded' ran, and its 'validation' holds" in failure[0]
    assert "safety factor" not in failure[0]


def test_a_validation_that_does_not_hold_fails_the_part_with_the_numbers(scenarios, monkeypatch, caplog):
    part = _bracket(scenarios)
    part.config["fea"]["loaded"]["validation"] = "peak_von_mises <= 120 and peak_displacement <= 0.5"
    _measured_run(
        part,
        monkeypatch,
        {
            # Found nothing by its own thresholds: the part's are tighter.
            "loaded": {"measurements": {"peak_von_mises": 150.2, "peak_displacement": 0.31}},
            "finer": {},
        },
    )
    test_ctx = {}
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], scenarios, part, test_ctx)) is CaeTest.TEST_FAILED
    assert "FEA 'loaded' ran, and its 'validation' does not hold" in caplog.text
    # Which half of the claim did not hold, and which did.
    assert "does not hold: peak_von_mises <= 120" in caplog.text
    assert "holds:         peak_displacement <= 0.5" in caplog.text
    assert "peak_von_mises: 150.2 MPa" in caplog.text
    assert "peak_displacement: 0.31 mm" in caplog.text
    # A fact about the run, which the key covers: remembered.
    assert CaeTest.NOT_CACHEABLE not in test_ctx


def test_a_measurement_the_implementation_does_not_make_fails_and_is_not_remembered(scenarios, monkeypatch, caplog):
    """Upgrading the implementation to one that measures it changes no key."""
    part = _bracket(scenarios)
    part.config["fea"]["loaded"]["validation"] = "reaction >= 45"
    _measured_run(part, monkeypatch, {"loaded": {"measurements": {"peak_von_mises": 58.28}}, "finer": {}})
    test_ctx = {}
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], scenarios, part, test_ctx)) is CaeTest.TEST_FAILED
    assert "reads 'reaction' (N), which //cae-test:fea did not measure: it measured peak_von_mises" in caplog.text
    assert test_ctx.get(CaeTest.NOT_CACHEABLE) is True


def test_a_validation_that_is_not_python_fails_before_anything_is_solved(scenarios, monkeypatch, caplog):
    part = _bracket(scenarios)
    part.config["fea"]["loaded"]["validation"] = "peak_von_mises <="
    asked = _measured_run(part, monkeypatch, {"loaded": {}, "finer": {}})
    with caplog.at_level("ERROR"):
        assert asyncio.run(CaeTest(cae.FEA).test([], scenarios, part)) is CaeTest.TEST_FAILED
    assert [entry["scenario"] for entry in asked] == ["finer"]
    assert "'fea: loaded: validation:' is not a Python expression" in caplog.text


def test_a_validation_is_in_the_verdict_s_key(scenarios):
    """Tightening a limit has to judge the part again, and a scenario that states none keeps its key."""
    part = _bracket(scenarios)
    unstated = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(scenarios, part))
    part.config["fea"]["loaded"]["validation"] = "peak_von_mises <= 120"
    stated = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(scenarios, part))
    part.config["fea"]["loaded"]["validation"] = "peak_von_mises <= 100"
    tightened = asyncio.run(CaeTest(cae.FEA).cache_key_suffix(scenarios, part))
    del part.config["fea"]["loaded"]["validation"]
    assert len({unstated, stated, tightened}) == 3
    assert asyncio.run(CaeTest(cae.FEA).cache_key_suffix(scenarios, part)) == unstated
