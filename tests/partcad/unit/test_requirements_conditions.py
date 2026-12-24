#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A feature that says when it has to hold, and the scenario that ensures it ('docs/design/analysis-framework.md', 6)."""

import asyncio
import json
import textwrap

import pytest

import partcad as pc
from partcad import cae, requirements, requirements_edit, runtime, scenario_conditions, simulation
from partcad.qual import receipt as pc_receipt
from partcad.qual.basic.requirements import RequirementsTest
from partcad.qual.sim import FORCE_MANUFACTURING
from partcad.shape import Shape
from partcad_utils import assy_lint, expression_sites

PACKAGE = """
desc: A shelf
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
    dynamics:
      still:
        feature: stands
        scene: :pool
        params: {duration: 10}
"""

HOLDS = "holds: {desc: Carries a full shelf, conditions: %s, expect: %s}"
HELD = '{kind: fea, fix: wall, load: {shelf: ">=200 N"}}'


@pytest.fixture
def package(tmp_path):
    """Load the package with what the feature 'holds' of its bracket states, and what 'stands' of its scene does."""

    def load(holds=HOLDS % (HELD, "peak_displacement <= 1"), stands="{kind: dynamics}"):
        (tmp_path / "partcad.yaml").write_text(PACKAGE % (holds, stands), encoding="utf-8")
        (tmp_path / "pool.assy").write_text("links: []\n", encoding="utf-8")
        return pc.Context(str(tmp_path))

    return load


@pytest.fixture
def runs(monkeypatch):
    """What each analysis answers with, by scenario, and which were run."""
    answers, asked = {}, []

    async def analyze(self, ctx, analysis, scenario=None, **kwargs):
        asked.append((analysis, scenario))
        answer = answers.get(scenario, {})
        if isinstance(answer, Exception):
            raise answer
        return dict(answer)

    monkeypatch.setattr(Shape, "analyze_async", analyze)
    return answers, asked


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
    answers, asked = runs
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
    assert report.to_dict()["feature_counts"] == {"ensured": 1, "not_ensured": 0, "no_conditions": 1}


def test_nothing_is_run_until_it_is_asked_for(package, runs):
    ctx = package()
    report = _check(ctx.get_part("//:bracket"), ctx, verify=False)
    assert [(check.section, check.name, check.passed) for check in report.checks] == [("features", "holds", None)]
    assert runs[1] == []
    assert report.to_dict()["feature_counts"] == {"ensured": 0, "not_ensured": 0, "no_conditions": 1}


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
        (cae.CaeConfigError("no such solver"), "not-ensured", "it could not be run as it is declared: no such solver"),
        (
            cae.CaeFailed("no mesher"),
            "not-known",
            "not known: the Static FEA scenario 'loaded' names it, and could not",
        ),
        (runtime.SandboxUnavailable("no Docker"), "not-known", "could not be run here: no Docker"),
    ],
)
def test_a_scenario_that_falls_short(package, runs, answer, verdict, detail):
    runs[0]["loaded"] = answer
    ctx = package()
    report = _check(ctx.get_part("//:bracket"), ctx)
    assert _found(report)[0] == verdict and detail in _found(report)[1], _found(report)
    # Not known is not met.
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
        ("holds: {conditions: {kind: warpage}}", "'conditions: kind' is one of fea, dynamic, thermal, cfd, dynamics"),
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


def _ran(height, validation=None):
    after = {"bodies": {"top": {"pos": [0, 0, height]}}}
    return {"findings": [], "validation": validation, "result": {"before": after, "after": after}}


def test_a_simulation_is_asked_under_its_scene(package):
    ctx = package()
    scene = ctx.get_scene("//:stack")
    [scenario] = simulation.of_shape(scene)
    stated = asyncio.run(scenario_conditions.conditions_of(ctx, scene, scenario))
    assert [each.to_dict() for each in stated] == [
        {"name": "scene", "value": "//:pool", "unit": "", "text": "//:pool"},
        {"name": "gravity", "value": [0.0, 0.0, -1.62], "unit": "m/s^2", "text": "[0, 0, -1.62] m/s^2"},
        {"name": "medium", "value": "//:water", "unit": "", "text": "//:water"},
        {"name": "duration", "value": 10, "unit": "s", "text": "10 s"},
    ]


@pytest.mark.parametrize(
    "stands, verdict",
    [
        ('{kind: dynamics, scene: ":pool", medium: "//:water", duration: ">=10", gravity: "<2"}', "ensured"),
        ("{kind: dynamics, medium: ':oil'}", "not-ensured"),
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


def test_one_simulation_is_not_run_twice_at_once():
    order = []

    async def one(shape, name):
        async with simulation.alone(shape, name):
            order.append("in")
            await asyncio.sleep(0)
            order.append("out")

    async def both():
        shape = object()
        await asyncio.gather(one(shape, "a"), one(shape, "a"))

    asyncio.run(both())
    assert order == ["in", "out", "in", "out"]
    assert simulation._alone == {}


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
    _check(bracket, ctx)
    recorder = pc_receipt.Recorder()
    recorder.record(bracket, "requirements", "passed")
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
    assert ("qual", "round", False) in [(check.section, check.name, check.passed) for check in report.checks]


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
