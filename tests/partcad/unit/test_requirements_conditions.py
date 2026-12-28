#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A feature that says when it has to hold, and the scenario that ensures it ('docs/design/analysis-framework.md', 6)."""

import asyncio
import json
import textwrap
import types
import typing

import pytest
import yaml

import partcad as pc
from partcad import cae, requirements, requirements_edit, runtime, scenario_conditions, simulation
from partcad.cache import Cache
from partcad.qual import receipt as pc_receipt
from partcad.qual import registry
from partcad.qual.basic import requirements as requirements_check
from partcad.qual.basic.requirements import RequirementsTest
from partcad.qual.qualification import Qualification
from partcad.qual.sim import FORCE_MANUFACTURING
from partcad.shape import Shape
from partcad_utils import assy_lint, expression_sites

PACKAGE = """
desc: A shelf
cae:
  solver: {path: solve.py, extension: glb, reads: [force, gravity]}
simulation:
  engine: {path: solve.py}
materials:
  water: {formal: Water, density: 1000}
interfaces:
  wall: {ports: {wall: }}
  shelf: {ports: {left: , right: }}
parts:
  bracket:
    type: basic
    cuboid: 10
    parameters: {rating: 20.0}
    implements:
      wall: [[-5, 0, 0], [0, 0, 1], 0]
    requirements:
      features:
        looks: Matches the kitchen
        %s
    fea:
      loaded:
        implementation: :solver
        feature: holds
        fix: wall
        load: {shelf: {left: 200 N, right: [0, 0, -250 N]}}
        gravity: [0, 0, -9.81]
        validation: peak_von_mises <= 100
      light:
        fix: {wall: left}
        load: {shelf: 5}
scenes:
  pool:
    type: assy
    path: pool.assy
    parameters: {subject: {type: string, default: ":bracket"}}
    medium: :water
    gravity: [0, 0, -1.62]
  stack:
    type: assy
    path: pool.assy
    requirements:
      features:
        stands:
          conditions: %s
          expect: after["bodies"]["top"]["pos"][2] > 5
    multibody:
      still:
        implementation: :engine
        feature: stands
        scene: :pool
        params: {duration: 10}
"""

HOLDS = "holds: {desc: Carries a full shelf, conditions: %s, expect: %s}"
HELD = '{kind: fea, fix: wall, load: {shelf: ">=200 N"}}'


@pytest.fixture
def package(tmp_path):
    """Load the package with what the feature 'holds' of its bracket states, and what 'stands' of its scene does."""

    def load(holds=HOLDS % (HELD, "peak_displacement <= 1"), stands="{kind: multibody}"):
        (tmp_path / "partcad.yaml").write_text(PACKAGE % (holds, stands), encoding="utf-8")
        (tmp_path / "pool.assy").write_text("links: []\n", encoding="utf-8")
        (tmp_path / "solve.py").write_text("", encoding="utf-8")
        ctx = pc.Context(str(tmp_path))
        # No verdict or answer another test left is this one's.
        settings = types.SimpleNamespace(
            cache=True,
            internal_state_dir=str(tmp_path / "state"),
            cache_min_entry_size=100,
            cache_max_entry_size=10 * 1024 * 1024,
        )
        ctx.cache_artifacts, ctx.cache_tests = Cache("artifacts", settings), Cache("tests", settings)
        return ctx

    return load


class Ran(typing.NamedTuple):
    answers: dict
    asked: list
    # The '--impl-param' each run was given.
    given: list


@pytest.fixture
def runs(monkeypatch):
    """What each analysis answers with, by scenario, and which were run."""
    answers, asked, given = {}, [], []

    async def analyze(self, ctx, analysis, scenario=None, stored=False, **kwargs):
        if stored:
            raise cae.NotRun("not run")
        asked.append((analysis, scenario))
        given.append(kwargs.get("impl_params"))
        # Long enough for whoever asks beside it to ask as well.
        await asyncio.sleep(0)
        answer = answers.get(scenario, {})
        if isinstance(answer, Exception):
            raise answer
        return dict(answer)

    async def simulate(ctx, shape, kind, declaration, report=True, cached_only=False, impl_params=None):
        result = simulation.SimulationResult(declaration, shape.name)
        result.uncached = cached_only
        if not cached_only:
            asked.append(("multibody", declaration.name))
            given.append(impl_params)
            result.result = answers.get(declaration.name, {})
        return result

    monkeypatch.setattr(Shape, "analyze_async", analyze)
    monkeypatch.setattr(simulation, "run_async", simulate)
    return Ran(answers, asked, given)


GOOD = {
    "findings": [],
    "validation": {"holds": True, "criteria": []},
    "measurements": {"peak_von_mises": 50.0, "peak_displacement": 0.5},
    "implementation": "//solver:fea",
}


def _check(shape, ctx, **kwargs):
    return asyncio.run(requirements.check_async(ctx, shape, **kwargs))


def _found(report, name="holds"):
    return report.ensured[name]["verdict"], report.ensured[name]["detail"]


def test_a_feature_in_words_is_what_it_was(package):
    ctx = package("quiet: Makes no noise")
    report = _check(ctx.get_part("//:bracket"), ctx, verify=False)
    assert report.declaration.features == {"looks": "Matches the kitchen", "quiet": "Makes no noise"}
    assert report.declaration.ensured == []
    # 'loaded' names a feature this one does not declare, which was a mistake before too.
    assert [(check.section, check.name) for check in report.checks] == [("fea", "loaded")]
    assert [each["conditions"] for each in report.to_dict()["features"]] == [None, None]


def test_a_mapping_with_a_sentence_alone_states_no_conditions(package):
    ctx = package("holds: {desc: Carries a shelf}")
    report = _check(ctx.get_part("//:bracket"), ctx, verify=False)
    assert report.declaration.features["holds"] == "Carries a shelf"
    assert report.checks == []


def test_a_scenario_that_meets_all_of_it_ensures_the_feature(package, runs):
    answers, asked, _given = runs
    answers["loaded"] = GOOD
    ctx = package()
    report = _check(ctx.get_part("//:bracket"), ctx)
    assert report.ensured["holds"] == {
        "by": {"analysis": "fea", "name": "loaded"},
        "verdict": "ensured",
        "detail": "the Static FEA scenario 'loaded' ensures it",
    }
    assert asked == [("fea", "loaded")]
    assert not report.failed
    said = {each["name"]: each for each in report.to_dict()["features"]}["holds"]
    assert said["desc"] == "Carries a full shelf"
    assert said["conditions"] == [
        {"name": "kind", "required": "fea"},
        {"name": "fix: wall", "required": "every instance"},
        {"name": "load: shelf", "required": ">=200 N"},
    ]
    assert said["expect"] == "peak_displacement <= 1"
    assert report.to_dict()["feature_counts"] == {"ensured": 1, "not_ensured": 0, "not_known": 0, "no_conditions": 1}


def test_nothing_is_run_until_it_is_asked_for(package, runs):
    ctx = package()
    report = _check(ctx.get_part("//:bracket"), ctx, verify=False)
    assert [(check.section, check.name, check.passed) for check in report.checks] == [("features", "holds", None)]
    assert runs[1] == []
    assert report.to_dict()["feature_counts"] == {"ensured": 0, "not_ensured": 0, "not_known": 0, "no_conditions": 1}


@pytest.mark.parametrize(
    "conditions, detail",
    [
        # Each instance of what is named has to meet it: the lighter load is 200 N.
        ('{load: {shelf: ">=220 N"}}', "its 'load: shelf: left' is 200 N, where >=220 N is required"),
        ('{load: {shelf: {right: ">=300 N"}}}', "its 'load: shelf: right' is [0, 0, -250] N, where >=300 N"),
        ('{load: {shelf: {right: [null, null, "<=-300 N"]}}}', "where [null, null, <=-300] N is required"),
        ('{load: {shelf: {left: [null, null, "<=-1 N"]}}}', "is required, and it states no direction"),
        # A bare number is what it is in a scenario: kilograms.
        ('{load: {shelf: ">=30"}}', "where >=294 N is required"),
        # Over the object's parameters, units and all.
        ('{load: {shelf: ">=%rating * 2% kg"}}', "where >=392 N is required"),
        ("{load: {rail: 5 N}}", "it states no 'load: rail', where 5 N is required"),
        ("{fix: ceiling}", "it states no 'fix: ceiling', where every instance is required"),
        ('{gravity: [0, 0, ">=0"]}', "its 'gravity' is [0, 0, -9.81] m/s^2, where [0, 0, >=0] m/s^2 is required"),
        ('{gravity: ">=20"}', "where >=20 m/s^2 is required"),
        ("{kind: cfd}", "and what can show it is a scenario of 'cfd:' (CFD)"),
    ],
)
def test_a_scenario_asked_under_something_else_is_not_run(package, runs, conditions, detail):
    ctx = package("holds: {conditions: %s}" % conditions)
    verdict, said = _found(_check(ctx.get_part("//:bracket"), ctx))
    assert verdict == "not-ensured"
    assert said.startswith("the Static FEA scenario 'loaded' names it, and ") and detail in said, said
    assert runs[1] == []


@pytest.mark.parametrize(
    "conditions",
    [
        '{load: {shelf: ">=200 N"}}',
        '{load: {shelf: {right: [null, null, "<=-250 N"]}}, gravity: ">=9"}',
        '{load: {shelf: ">=%rating% kg"}, fix: {wall: left}}',
        "{fix: [wall]}",
    ],
)
def test_conditions_that_are_met(package, runs, conditions):
    runs[0]["loaded"] = GOOD
    ctx = package("holds: {conditions: %s}" % conditions)
    assert _found(_check(ctx.get_part("//:bracket"), ctx))[0] == "ensured"


@pytest.mark.parametrize(
    "answer, verdict, detail",
    [
        ({**GOOD, "validation": {"holds": False, "criteria": []}}, "not-ensured", "and it did not pass"),
        ({**GOOD, "validation": None, "findings": [{"message": "yields"}]}, "not-ensured", "and it did not pass"),
        (
            {**GOOD, "measurements": {"peak_displacement": 2.0}},
            "not-ensured",
            "its expectation does not hold: peak_displacement <= 1",
        ),
        ({**GOOD, "measurements": {}}, "not-ensured", "reads 'peak_displacement' (mm), which //solver:fea did not"),
        (cae.CaeConfigError("no such solver"), "not-ensured", "names it, and did not run: no such solver"),
        # The implementation names no image: it was asked, and did not deliver.
        (
            cae.CaeFailed("no mesher"),
            "not-ensured",
            "the Static FEA scenario 'loaded' names it, and did not run: no me",
        ),
        (runtime.SandboxUnavailable("no Docker"), "not-ensured", "names it, and did not run: //:bracket"),
    ],
)
def test_a_scenario_that_falls_short(package, runs, answer, verdict, detail):
    runs[0]["loaded"] = answer
    ctx = package()
    report = _check(ctx.get_part("//:bracket"), ctx)
    assert _found(report)[0] == verdict and detail in _found(report)[1], _found(report)
    assert [check.name for check in report.failed] == ["holds"]
    assert report.to_dict()["feature_counts"]["not_ensured"] == 1


def test_a_feature_no_scenario_names(package, runs):
    ctx = package("holds: Prose\n        reaches: {conditions: {kind: fea}}")
    assert _found(_check(ctx.get_part("//:bracket"), ctx), "reaches") == ("not-ensured", "no scenario names it")


@pytest.mark.parametrize(
    "holds, detail",
    [
        ("holds: {condition: {kind: fea}}", "'condition' is not something a feature says"),
        ("holds: {conditions: fea}", "'conditions' is not a mapping"),
        ("holds: {conditions: {kind: warpage}}", "'conditions: kind' is one of fea, dynamic, thermal, cfd, multibody"),
        (
            "holds: {conditions: {kind: fea, domain: around}}",
            "'conditions: domain' is no condition of a 'fea' scenario",
        ),
        ("holds: {conditions: {weather: fine}}", "is no condition of any kind of scenario"),
        ("holds: {conditions: {load: {shelf: heavy}}}", "'conditions: load: shelf'"),
        ('holds: {conditions: {load: {shelf: ">=%rating% parsecs"}}}', "parsecs"),
        ("holds: {conditions: {gravity: [0, 0]}}", "a vector is three values"),
        ("holds: {expect: 'peak <='}", "'expect'"),
    ],
)
def test_what_cannot_be_read_fails_and_runs_nothing(package, runs, holds, detail):
    ctx = package(holds)
    report = _check(ctx.get_part("//:bracket"), ctx)
    [check] = [check for check in report.checks if check.name == "holds"]
    assert check.passed is False and detail in check.detail, check.detail
    assert runs[1] == []


def test_a_package_ensures_no_feature(tmp_path):
    declaration = requirements.parse_package({"features": {"fast": {"desc": "x", "conditions": {"kind": "cfd"}}}})
    assert declaration.ensured == []
    assert "a package is not analysed" in declaration.problems[0].detail


# --- a simulation -------------------------------------------------------------


def _ran(height):
    after = {"bodies": {"top": {"pos": [0, 0, height]}}}
    return {"before": after, "after": after}


def test_a_simulation_is_asked_under_its_scene(package):
    ctx = package()
    scene = ctx.get_scene("//:stack")
    [scenario] = simulation.of_shape(scene)
    stated = asyncio.run(scenario_conditions.conditions_of(ctx, scene, scenario))
    assert [each.to_dict() for each in stated] == [
        {"name": "scene", "value": "//:pool", "unit": "", "text": "//:pool"},
        {"name": "gravity", "value": [0.0, 0.0, -1.62], "unit": "m/s^2", "text": "[0, 0, -1.62] m/s^2"},
        {"name": "medium", "value": "//:water", "unit": "", "text": "//:water"},
        {"name": "medium: velocity", "value": [0.0, 0.0, 0.0], "unit": "m/s", "text": "[0, 0, 0] m/s"},
        {"name": "duration", "value": 10, "unit": "s", "text": "10 s"},
    ]


@pytest.mark.parametrize(
    "stands, verdict",
    [
        ('{kind: multibody, scene: ":pool", medium: "//:water", duration: ">=10", gravity: "<2"}', "ensured"),
        ("{kind: multibody, medium: ':oil'}", "not-ensured"),
        ('{duration: ">10"}', "not-ensured"),
    ],
)
def test_a_simulation_ensures_a_feature(package, runs, stands, verdict):
    runs[0]["still"] = _ran(10)
    ctx = package(stands=stands)
    assert _found(_check(ctx.get_scene("//:stack"), ctx), "stands")[0] == verdict


def test_the_expectation_is_read_over_the_run(package, runs):
    runs[0]["still"] = _ran(1)
    ctx = package()
    verdict, detail = _found(_check(ctx.get_scene("//:stack"), ctx), "stands")
    assert verdict == "not-ensured"
    assert 'its expectation does not hold: after["bodies"]["top"]["pos"][2] > 5' in detail


# --- the check and what records it --------------------------------------------


def test_the_check_runs_what_a_feature_depends_on(package, runs):
    runs[0]["loaded"] = GOOD
    ctx = package()
    bracket = ctx.get_part("//:bracket")
    test = RequirementsTest()
    assert test.inapplicable(bracket) is None
    assert asyncio.run(test.test([], ctx, bracket, {})) is True
    runs[0]["loaded"] = {**GOOD, "measurements": {"peak_displacement": 2.0}}
    assert asyncio.run(test.test([], ctx, bracket, {})) is False


def test_what_an_object_is_made_of_is_not_analysed_for_it(package, runs):
    ctx = package()
    asyncio.run(RequirementsTest().test([], ctx, ctx.get_part("//:bracket"), {FORCE_MANUFACTURING: True}))
    assert runs[1] == []


def test_the_receipt_says_what_ensures_each_feature(package, runs):
    runs[0]["loaded"] = GOOD
    ctx = package()
    bracket = ctx.get_part("//:bracket")
    recorder = pc_receipt.Recorder()
    test = RequirementsTest()
    assert asyncio.run(pc_receipt.recorded_async(recorder, test, bracket, test.test([], ctx, bracket, {})))
    found = recorder.objects(bracket.project_name)["bracket"]
    assert pc_receipt._features(found["features"]) == {"holds": {"verdict": "ensured", "by": "fea: loaded"}}

    entry = {"kind": "part", "hash": "a", "dependencies": {}, "made": True, "simulations": {}}
    ran = {
        **entry,
        "tests": {"requirements": {"verdict": "passed", "hash": "1"}},
        "features": {"holds": {"verdict": "x"}},
    }
    receipt = pc_receipt.merge(None, "//", "p", {"bracket": ran})
    assert receipt["objects"]["bracket"]["features"] == {"holds": {"verdict": "x"}}
    # A run of another check leaves them, while what found them stands ...
    other = {**entry, "tests": {"cad": {"verdict": "passed", "hash": "2"}}, "features": None}
    kept = pc_receipt.merge(receipt, "//", "p", {"bracket": {**other, "current": {"tests": {"requirements": "1"}}}})
    assert kept["objects"]["bracket"]["features"] == {"holds": {"verdict": "x"}}
    # ... and they go with it.
    gone = pc_receipt.merge(receipt, "//", "p", {"bracket": {**other, "current": {"tests": {"requirements": "9"}}}})
    assert "features" not in gone["objects"]["bracket"]


def test_a_plugin_s_check_names_a_feature(package, runs):
    ctx = package("holds: Prose")
    bracket = ctx.get_part("//:bracket")
    bracket.config["qual"] = {
        "other": {
            "flat": {"path": "//checks:flat", "feature": "holds"},
            "round": {"path": "//checks:round", "feature": "rolls"},
        }
    }
    report = _check(bracket, ctx, verify=False)
    assert report.tests == {"holds": [{"subtype": "other", "name": "flat"}]}
    # A warning, and no failure: until now the key was accepted there and read by nothing.
    assert "round" not in [check.name for check in report.checks]
    [warning] = report.warnings
    assert warning.startswith(
        "the 'qual: other: round:' check names the feature 'rolls', which the requirements do not"
    )
    bracket.config.pop("fea")
    assert requirements_check.verdict_of(_check(bracket, ctx)) == "warned"
    assert asyncio.run(RequirementsTest().test([], ctx, bracket, {})) is True


# --- each scenario is its own check's to answer for --------------------------


def _with_another(ctx, first=True, **how):
    """The bracket with a second scenario naming 'holds', listed before 'loaded' or after it."""
    bracket = ctx.get_part("//:bracket")
    loaded = bracket.config["fea"]["loaded"]
    another = {"implementation": ":solver", **how, "feature": "holds", "fix": "wall", "load": {"shelf": "300 N"}}
    entries = [("another", another), ("loaded", loaded)]
    bracket.config["fea"] = dict(entries if first else reversed(entries))
    return bracket


@pytest.mark.parametrize("first", [True, False])
def test_one_of_two_scenarios_is_enough_whichever_comes_first(package, runs, first):
    ctx = package()
    runs.answers.update(another={**GOOD, "measurements": {"peak_displacement": 3.0}}, loaded=GOOD)
    report = _check(_with_another(ctx, first), ctx)
    assert report.ensured["holds"]["by"] == {"analysis": "fea", "name": "loaded"}
    # And no more are run than it takes.
    assert [name for _analysis, name in runs.asked] == (["another", "loaded"] if first else ["loaded"])


@pytest.fixture
def no_docker(monkeypatch):
    monkeypatch.setattr(runtime, "docker_available", lambda: False)


def _boxed(ctx):
    """An implementation that says it runs in an image, for a machine with nothing to start one with."""
    ctx.get_project("//").config_obj["cae"]["boxed"] = {
        "path": "solve.py",
        "extension": "glb",
        "reads": ["force", "gravity"],
        "dockerImage": "ghcr.io/example/solver:1",
    }
    return ":boxed"


@pytest.mark.parametrize("first", [True, False])
def test_a_scenario_that_cannot_run_here_is_no_matter_where_another_ensures_the_feature(
    package, runs, no_docker, first
):
    ctx = package()
    runs.answers.update(another=cae.CaeFailed("ccx: not found"), loaded=GOOD)
    report = _check(_with_another(ctx, first, implementation=_boxed(ctx)), ctx)
    assert report.ensured["holds"]["verdict"] == "ensured" and not report.unknown


def test_a_feature_whose_scenario_its_own_check_skips_is_not_known_and_the_check_is_skipped(package, runs, no_docker):
    ctx = package()
    runs.answers.update(another=cae.CaeFailed("ccx: not found"), loaded={**GOOD, "measurements": {}})
    bracket = _with_another(ctx, implementation=_boxed(ctx))
    report = _check(bracket, ctx)
    verdict, detail = _found(report)
    assert verdict == "not-known"
    assert detail.startswith(
        "not known: the Static FEA scenario 'another' names it, and could not be run here: ccx: not"
    )
    assert "no container runtime on this machine" in detail and "scenario 'loaded' names it, and" in detail
    # Neither met nor not: the check is skipped with it, and never passed.
    assert report.failed == [] and [check.name for check in report.unknown] == ["holds"]
    assert requirements_check.verdict_of(report) == "skipped"
    recorder, test = pc_receipt.Recorder(), RequirementsTest()
    asyncio.run(pc_receipt.recorded_async(recorder, test, bracket, test.test([], ctx, bracket, {})))
    found = recorder.objects(bracket.project_name)["bracket"]
    assert found["tests"] == {"requirements": "skipped"}
    # What a machine could not say is not recorded of the object.
    assert pc_receipt._features(found["features"]) == {}


SHARED = "holds: {conditions: %s, expect: peak_displacement <= 1}\n        carries: {conditions: {kind: fea}}" % HELD


def test_a_scenario_is_run_once_for_all_that_ask_for_it(package, runs):
    runs.answers.update(loaded=GOOD, light=GOOD)
    ctx = package(SHARED)
    bracket = ctx.get_part("//:bracket")
    for scenario in bracket.config["fea"].values():
        scenario.update(implementation=":solver", feature=["holds", "carries"])
    assert not _check(bracket, ctx).failed
    assert runs.asked == [("fea", "loaded")]
    runs.asked.clear()
    # And with its own check beside it, whichever of the two gets there first.
    for names in (("fea", "requirements"), ("requirements", "fea")):
        ctx.cache_tests = package(SHARED).cache_tests
        ctx.cache_tests.read_data_async = _nothing
        assert asyncio.run(bracket.test_async(ctx, [registry.check_of(name) for name in names])) is True
        assert sorted(runs.asked) == [("fea", "light"), ("fea", "loaded")]
        runs.asked.clear()


async def _nothing(*_args, **_kwargs):
    return {}


def test_what_a_kind_s_check_found_is_read_and_nothing_is_run(package, runs):
    runs.answers.update(loaded=GOOD, light=GOOD)
    ctx = package()
    bracket = ctx.get_part("//:bracket")
    bracket.config["fea"]["light"]["implementation"] = ":solver"
    fea = registry.check_of("fea")
    assert asyncio.run(fea.test_cached([], ctx, bracket)) is True
    assert len(runs.asked) == 2
    # The answer itself had no key; the verdict on it, with what it measured, is kept.
    assert _check(bracket, ctx).ensured["holds"]["verdict"] == "ensured"
    assert _check(bracket, ctx, run=False).ensured["holds"]["verdict"] == "ensured"
    assert len(runs.asked) == 2


def test_what_a_run_gives_its_implementation_reaches_the_scenario_and_what_it_is_asked_under(
    package, runs, monkeypatch
):
    runs.answers.update(loaded=GOOD, still=_ran(10))
    ctx = package(stands='{duration: ">=5"}')
    given = {Qualification.IMPL_PARAMS: {"fea.mesh_size": "0.01", "multibody.duration": "2"}}
    assert _check(ctx.get_part("//:bracket"), ctx, test_ctx=given).ensured["holds"]["verdict"] == "ensured"
    assert runs.given == [{"mesh_size": "0.01"}]
    test = RequirementsTest()
    assert test.cache_key_context(given) != "" and test.cache_key_context({}) == ""

    # A simulation is asked for as long as the run says, whatever it states itself.
    monkeypatch.setattr(
        "partcad.implementation_parameters.declarations", lambda *_args: {"duration": {"type": "float", "default": 1.0}}
    )
    stack = ctx.get_scene("//:stack")
    assert _found(_check(stack, ctx), "stands")[0] == "ensured"
    assert "its 'duration' is 2 s, where >=5 s is required" in _found(_check(stack, ctx, test_ctx=given), "stands")[1]


def test_nothing_is_run_for_being_shown_and_one_feature_is_run_for_being_asked(package, runs):
    runs.answers["loaded"] = GOOD
    ctx = package(
        "holds: {conditions: {kind: fea}}\n        bends: {conditions: {kind: fea}}\n        never: {conditions: {kind: cfd}}"
    )
    bracket = ctx.get_part("//:bracket")
    bracket.config["fea"]["loaded"]["feature"] = ["holds", "bends", "never"]
    report = _check(bracket, ctx, run=False)
    assert runs.asked == []
    assert report.ensured["holds"] == {
        "by": None,
        "verdict": "not-run",
        "detail": "not run yet: the Static FEA scenario 'loaded'",
        "slow": False,
    }
    # What the declaration settles needs no run to be said.
    assert report.ensured["never"]["verdict"] == "not-ensured"
    assert report.verified and not report.complete and [check.name for check in report.failed] == ["never"]
    report = _check(bracket, ctx, run=["holds"])
    assert [report.ensured[name]["verdict"] for name in ("holds", "bends")] == ["ensured", "not-run"]
    assert runs.asked == [("fea", "loaded")]
    # Of one feature and of nothing else, which no verdict on all of them is made of.
    report = _check(bracket, ctx, only=["bends"])
    assert [check.name for check in report.checks] == ["bends"] == list(report.ensured)
    assert not report.complete


@pytest.mark.parametrize("seconds, slow", [(None, False), (120, False), (1800, True)])
def test_a_scenario_is_slow_where_a_timeout_says_so(package, runs, seconds, slow):
    ctx = package()
    if seconds is not None:
        ctx.get_project("//").config_obj["cae"]["solver"]["timeout"] = seconds
    bracket = ctx.get_part("//:bracket")
    assert _check(bracket, ctx, run=False).ensured["holds"]["slow"] is slow
    bracket.config["fea"]["loaded"]["params"] = {"timeout": 900}
    assert _check(bracket, ctx, run=False).ensured["holds"]["slow"] is True


# --- what a scenario leaves out, and what it says oddly ------------------------


@pytest.mark.parametrize(
    "params, declared, required, detail",
    [
        # Stated by nobody, and declared by an engine that has a number for it.
        ({}, [0, 0, -9.81], '[0, 0, "<=-9"]', None),
        ({}, None, '[0, 0, "<=-9"]', "it states no 'gravity'"),
        # One number for it: a size, whichever way the engine takes it.
        ({"gravity": -9.81}, None, '">=9"', None),
        ({"gravity": -9.81}, None, '[0, 0, "<=-9"]', "it states no direction"),
        ({"gravity": [0, -9.81]}, None, "[0, null, null]", "is [0, -9.81] m/s^2, which is not a vector of three"),
        ({"gravity": [0, -9.81]}, None, '">=9"', "which is not a vector of three"),
    ],
)
def test_what_a_simulation_s_gravity_comes_to(package, runs, monkeypatch, params, declared, required, detail):
    runs.answers["still"] = _ran(10)
    monkeypatch.setattr(simulation, "default_of", lambda ctx, shape, scenario, name: declared)
    ctx = package(stands="{gravity: %s}" % required)
    ctx.get_scene("//:pool").config.pop("gravity")
    stack = ctx.get_scene("//:stack")
    stack.config["multibody"]["still"]["params"] = params
    verdict, said = _found(_check(stack, ctx), "stands")
    assert verdict == ("ensured" if detail is None else "not-ensured") and (detail or "") in said, said


def test_a_scene_with_no_medium_is_a_vacuum(package, runs):
    ctx = package(stands="{medium: ':water'}")
    ctx.get_scene("//:pool").config.pop("medium")
    said = _found(_check(ctx.get_scene("//:stack"), ctx), "stands")[1]
    assert "its 'medium' is a vacuum, where :water is required" in said


@pytest.mark.parametrize(
    "required, detail",
    [
        ("{material: ':water', velocity: '>=5'}", None),
        ("{velocity: [null, 5, 0]}", None),
        ("':water'", None),
        ("{material: ':air', velocity: '>=5'}", "its 'medium' is //:water, where :air is required"),
        ("{velocity: '<5'}", "its 'medium: velocity' is [0, 5, 0] m/s, where <5 m/s is required"),
        ("{velocity: '>=5', profile: {height: 10000, roughness: '<=50'}}", None),
        ("{profile: {roughness: '<50'}}", "its 'medium: profile: roughness' is 50 mm, where <50 mm is required"),
        ("{profile: {exponent: '<=0.2'}}", "'medium: profile: exponent'"),
    ],
)
def test_a_medium_is_held_to_what_it_is_and_how_fast_it_goes(package, runs, required, detail):
    runs.answers["still"] = _ran(10)
    ctx = package(stands="{medium: %s}" % required)
    pool = ctx.get_scene("//:pool").config
    pool["medium"] = {"material": ":water", "velocity": [0, 5, 0], "profile": {"height": 10000, "roughness": 50}}
    pool["ground"] = {"height": 0}
    verdict, said = _found(_check(ctx.get_scene("//:stack"), ctx), "stands")
    assert verdict == ("ensured" if detail is None else "not-ensured") and (detail or "") in said, said


@pytest.mark.parametrize(
    "asked, required, met",
    [
        # A comparison, and constants joined with commas, are held to every point.
        ((5, 10, 20), '">=5"', True),
        ((5, 10, 20), '">5"', False),
        ((5, 10), '"5,10,20"', True),
        ((5, 10, 20), '"5,10"', False),
        (10, '"5,10"', True),
        # A list is the points: each has to be among them, and more may be.
        ((5, 10, 20), "[5, 10]", True),
        ((5, 20), "[5, 10]", False),
        ((5, 20), '[5, ">=15"]', True),
        (10, "[5, 10]", False),
        (10, "[10]", True),
    ],
)
def test_a_required_value_against_a_sweep(package, asked, required, met):
    bracket = package().get_part("//:bracket")
    _kind, conditions = scenario_conditions.parse(yaml.safe_load("{kind: multibody, duration: %s}" % required))
    value = scenario_conditions.Sweep(asked) if isinstance(asked, tuple) else asked
    stated = [scenario_conditions.Stated(("duration",), value, "s")]
    assert (scenario_conditions.unmet(bracket, conditions, stated, dict) == []) is met


# --- parameters --------------------------------------------------------------


@pytest.mark.parametrize(
    "required, detail",
    [
        ("{kind: cfd, stream: {speed: '>=36 km/h', yaw: [0, 90]}, ground: fixed, disk: {wall: '>5 N'}}", None),
        ("{kind: cfd, stream: {yaw: '<=90'}, scene: ':pool', medium: ':water'}", None),
        ("{kind: cfd, stream: {speed: '>10'}}", "its 'stream: speed' is 10 m/s, where >10 m/s is required"),
        ("{kind: cfd, stream: {yaw: [0, 45]}}", "its 'stream: yaw' is [0, 90] degrees, where each of 0, 45 degrees"),
        ("{kind: cfd, stream: {yaw: '<90'}}", "its 'stream: yaw' is [0, 90] degrees, where <90"),
        ("{kind: cfd, ground: moving}", "its 'ground' is fixed, where moving is required"),
        ("{kind: cfd, disk: {wall: '>6 N'}}", "its 'disk: wall' is 6 N, where >6 N is required"),
        # How fast the medium goes is the stream's to say of a flow around something.
        ("{kind: cfd, medium: {velocity: '>5'}}", "'medium: velocity'"),
    ],
)
def test_a_flow_around_an_object_is_held_to_its_stream(package, runs, required, detail):
    """Every point of a sweep meets a comparison, and each of a list of values is among its points (6.4, 8.5)."""
    flow = {
        "gust": {
            "feature": "holds",
            "implementation": ":solver",
            "domain": "around",
            "scene": ":pool",
            "stream": {"speed": "36 km/h", "yaw": [0, 90]},
            "ground": "fixed",
            "disk": {"wall": "6 N"},
        }
    }
    ctx = package(HOLDS % (required, "drag < 5"))
    bracket = ctx.get_part("//:bracket")
    bracket.config["cfd"] = flow
    pool = ctx.get_scene("//:pool").config
    pool["ground"] = {"height": 0}
    pool["medium"] = {"material": ":water", "velocity": [9, 0, 0]}
    runs.answers["gust"] = {"findings": [], "measurements": {"drag": 3.0}, "ok": True}
    verdict, said = _found(_check(bracket, ctx))
    assert (verdict == "ensured") is (detail is None), said
    if detail is not None:
        assert detail in said


def test_both_keys_are_worked_out_over_the_instance_s_parameters(package, runs):
    runs.answers["loaded"] = GOOD
    ctx = package("holds: {conditions: {load: {shelf: '>=%rating% kg'}}, expect: 'peak_displacement <= %rating / 40%'}")
    assert _found(_check(ctx.get_part("//:bracket"), ctx))[0] == "ensured"
    heavier = _found(_check(ctx.get_part("//:bracket", {"rating": 30.0}), ctx))
    assert heavier[0] == "not-ensured" and "where >=294 N is required" in heavier[1]
    lighter = _found(_check(ctx.get_part("//:bracket", {"rating": 10.0}), ctx))
    assert lighter[0] == "not-ensured" and "peak_displacement <= 0.25" in lighter[1], lighter


def test_the_check_s_hash_is_of_what_the_features_turn_on(package):
    def suffix(ctx, shape=None):
        return asyncio.run(RequirementsTest().cache_key_suffix(ctx, shape or ctx.get_part("//:bracket")))

    first = suffix(package())
    assert suffix(package()) == first
    assert suffix(package(HOLDS % (HELD, "peak_displacement <= 2"))) != first
    assert (
        suffix(package(HOLDS % ('{kind: fea, fix: wall, load: {shelf: ">=199 N"}}', "peak_displacement <= 1"))) != first
    )
    # And of the scenarios that are to ensure them, as their own check is.
    ctx = package()
    ctx.get_part("//:bracket").config["fea"]["loaded"]["validation"] = "peak_von_mises <= 99"
    assert suffix(ctx) != first
    ctx = package()
    declaration = requirements.of_shape(ctx.get_part("//:bracket"))
    [said, values, [[kind, _own]]] = asyncio.run(
        RequirementsTest()._scenarios_async(ctx, ctx.get_part("//:bracket"), declaration)
    )
    assert (said[0][0], values["rating"], kind) == ("holds", 20.0, "fea")


# --- writing it ---------------------------------------------------------------


def test_a_feature_is_written_with_its_conditions():
    declaration = {"fea": {"loaded": {"feature": "holds"}}}
    value = {"desc": "Carries it", "conditions": {"kind": "fea", "load": {"shelf": ">=200 N"}}, "expect": None}
    requirements_edit.add(declaration, "feature", "holds", value)
    assert json.loads(json.dumps(declaration["requirements"])) == {
        "features": {"holds": {"desc": "Carries it", "conditions": {"kind": "fea", "load": {"shelf": ">=200 N"}}}}
    }
    # One that says no more than a sentence is written as the sentence.
    requirements_edit.add(declaration, "feature", "holds", {"desc": "Carries it", "conditions": {}}, replace=True)
    assert declaration["requirements"]["features"]["holds"] == "Carries it"
    with pytest.raises(requirements_edit.EditError, match="is no condition of a 'fea' scenario"):
        requirements_edit.add(declaration, "feature", "x", {"conditions": {"kind": "fea", "domain": "around"}})
    with pytest.raises(requirements_edit.EditError, match="needs a sentence"):
        requirements_edit.add(declaration, "feature", "y", {"desc": ""})


def test_replacing_a_feature_s_sentence_leaves_what_it_is_held_to():
    declaration = {}
    stated = {"kind": "fea", "load": {"shelf": ">=200 N"}}
    value = {"desc": "Carries it", "conditions": stated, "expect": "peak_displacement <= 1"}

    def replaced(value):
        requirements_edit.add(declaration, "feature", "holds", value, replace=True)
        return json.loads(json.dumps(declaration["requirements"]["features"]["holds"]))

    requirements_edit.add(declaration, "feature", "holds", value)
    assert replaced("Carries a shelf") == {**value, "desc": "Carries a shelf"}
    assert replaced({"desc": "Carries it", "expect": "peak_displacement <= 2"}) == {
        **value,
        "expect": "peak_displacement <= 2",
    }
    # Said to be empty, as a form that had them says it, they go.
    assert replaced({"desc": "Carries it", "conditions": None, "expect": ""}) == "Carries it"


def test_conditions_with_no_features_over_them_are_refused_where_they_are():
    declaration = requirements.parse({"holds": {"desc": "Carries it", "conditions": {"kind": "fea"}}, "looks": "Good"})
    assert declaration.features == {"looks": "Good"}
    [problem] = declaration.problems
    assert problem.detail == (
        "a feature that states 'conditions' or 'expect' is written under 'features:', as 'features: {holds: ...}'"
    )


@pytest.mark.parametrize("key", ["conditions", "expect"])
def test_a_package_s_feature_states_neither_wherever_it_is_written(key):
    value = {"desc": "Fast", key: {"kind": "cfd"} if key == "conditions" else "drag <= 1"}
    text = "requirements: {features: {fast: %s}}\n" % json.dumps(value)
    schema = assy_lint.get_schema(assy_lint.PARTCAD_SCHEMA)
    assert len(assy_lint.validate_source(text, schema)) == 1
    assert assy_lint.validate_source("requirements: {features: {fast: {desc: Fast}, slow: Slow}}\n", schema) == []
    with pytest.raises(requirements_edit.EditError, match="a package is not analysed"):
        requirements_edit.add({}, "feature", "fast", value, package=True)
    declaration = {}
    requirements_edit.add(declaration, "feature", "fast", {"desc": "Fast"}, package=True)
    assert declaration["requirements"]["features"] == {"fast": "Fast"}


def test_a_plugin_s_check_is_among_what_names_a_feature():
    declaration = {
        "requirements": {"features": {"flat": "Is flat"}},
        "qual": {"other": {"flatness": {"path": "//checks:flat", "feature": ["flat"]}}},
    }
    assert requirements_edit.references(declaration, "flat") == [("qual: other", "flatness")]
    requirements_edit.remove(declaration, "feature", "flat", with_references=True)
    assert declaration["qual"]["other"]["flatness"] == {"path": "//checks:flat"}


# --- the schema and the lint ---------------------------------------------------


def test_the_schema_knows_every_condition_of_every_kind():
    definitions = assy_lint.get_schema(assy_lint.PARTCAD_SCHEMA)["definitions"]
    properties = definitions["requirement-conditions"]["properties"]
    assert set(properties["kind"]["enum"]) == set(scenario_conditions.KEYS)
    assert set(properties) - {"kind"} == {key for keys in scenario_conditions.KEYS.values() for key in keys}


def test_an_expression_in_a_condition_is_worked_out_by_the_lint():
    document = {
        "parts": {
            "bracket": {
                "type": "basic",
                "parameters": {"rating": 20},
                "requirements": {
                    "features": {
                        "prose": "100% flat, 50% off",
                        "holds": {
                            "desc": "100% sure, 20% off",
                            "conditions": {"load": {"shelf": ">=%rating% kg"}},
                            "expect": {"stiff": "peak_displacement <= %rating / 10%"},
                        },
                    }
                },
            }
        }
    }
    found = [(site.path[4:], site.literal) for site in expression_sites.sites(document)]
    assert found == [(("holds", "conditions", "load", "shelf"), False), (("holds", "expect", "stiff"), True)]


@pytest.mark.parametrize("key", ["conditions", "expect"])
def test_an_expression_of_a_parameter_there_is_not_is_reported_on_its_line(key):
    lines = {"conditions": 'conditions: {load: {shelf: ">=%ratting% kg"}}', "expect": "expect: peak <= %ratting / 10%"}
    text = """parts:
  bracket:
    type: basic
    cuboid: 10
    parameters: {rating: 20.0}
    requirements:
      features:
        holds:
          desc: 100% sure
          %s
""".replace("%s", lines[key])
    [found] = assy_lint.validate_source(text, assy_lint.get_schema(assy_lint.PARTCAD_SCHEMA))
    assert (found.line, text.splitlines()[found.line][found.column :][:9]) == (
        9,
        "%ratting" + (" " if key == "expect" else "%"),
    ), found


def test_the_example_of_the_record_is_valid():
    text = textwrap.dedent("""
        parts:
          bracket:
            type: basic
            cuboid: 10
            requirements:
              features:
                quiet: Makes no noise
                nothing:
                holds:
                  desc: Carries a full shelf
                  conditions:
                    kind: fea
                    fix: wall
                    load: {shelf: ">=200 N"}
                    gravity: [0, 0, "<=-9"]
                  expect:
                    - peak_displacement <= 1
        """)
    assert assy_lint.validate_source(text, assy_lint.get_schema(assy_lint.PARTCAD_SCHEMA)) == []


def test_a_slow_scenario_is_passed_over_by_a_run_that_is_to_be_quick(package, runs):
    """`timeout:` on a scenario, as on an assembly: '--fast-only' leaves it out, and what turns on it is not known."""
    ctx = package()
    runs.answers["loaded"] = runs.answers["light"] = GOOD
    bracket = ctx.get_part("//:bracket")
    stated = bracket.get_final_config()["fea"]
    stated["loaded"]["timeout"], stated["light"]["implementation"] = 900, ":solver"
    loaded, light = cae.of_shape(bracket, cae.FEA)
    assert (loaded.timeout, light.timeout) == (900.0, None)
    assert "timeout" not in loaded.conditions().to_data()

    check, quick = registry.check_of(cae.FEA), {Qualification.FAST_ONLY: True}
    assert asyncio.run(check.test([], ctx, bracket, quick)) and quick[Qualification.NOT_CACHEABLE] is True
    assert [name for _kind, name in runs.asked] == ["light"]
    report = asyncio.run(requirements.check_async(ctx, bracket, test_ctx={Qualification.FAST_ONLY: True}))
    assert _found(report)[0] == "not-run" and not report.failed
    assert [name for _kind, name in runs.asked] == ["light"]
    # Asked for all of them, it is asked like any.
    assert asyncio.run(check.test([], ctx, bracket, {}))
    assert [name for _kind, name in runs.asked][1:] == ["loaded", "light"]


def test_a_slow_scenario_nobody_could_answer_is_passed_over_too(package, runs, monkeypatch):
    """Its implementation would refuse it: '--fast-only' does not ask, and so has nothing against the feature."""
    from partcad.qual.basic.implementation import Answer

    ctx = package()
    bracket = ctx.get_part("//:bracket")
    check = registry.check_of(cae.FEA)
    asked = []

    async def refused(_ctx, _shape, _scenario, _test_ctx, **how):
        asked.append(how["run"])
        return Answer("failed", False, "its 'reads:' lists nothing")

    monkeypatch.setattr(check, "ask_async", refused)
    quick = {Qualification.FAST_ONLY: True}
    # One that is not slow is held to its answer, however quick the run is to be.
    assert _found(asyncio.run(requirements.check_async(ctx, bracket, test_ctx=quick)))[0] == "not-ensured"
    bracket.get_final_config()["fea"]["loaded"]["timeout"] = 900
    report = asyncio.run(requirements.check_async(ctx, bracket, test_ctx=quick))
    assert _found(report)[0] == "not-run" and not report.failed and asked == [True, False]
    assert _found(asyncio.run(requirements.check_async(ctx, bracket)))[0] == "not-ensured"


def test_a_scenario_may_go_on_being_called_timeout():
    (one,) = cae.declared(cae.FEA, {"timeout": {"fix": ["wall"], "load": {"shelf": 1}}})
    assert one.name == "timeout" and one.timeout is None
