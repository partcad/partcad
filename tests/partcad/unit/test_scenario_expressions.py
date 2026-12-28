#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A scenario's conditions said over the object's parameters: `disk: {rotor: "%thrust% N"}` (`partcad.scenario_expressions`)."""

import asyncio
import copy
import textwrap

import pytest

import partcad as pc
from partcad import cae, requirements, scenario_conditions, scenario_expressions, simulation
from partcad.qual import registry
from partcad_utils import expression_sites
from partcad_utils.assy_lint import PARTCAD_SCHEMA, get_schema, validate_source

PACKAGE = """
name: //rotors
materials:
  air: {density: 1.225, viscosity: 1.8e-05}
  foam: {density: 125}
cae:
  solver: {path: solver.py, extension: glb, reads: [domain.around, sweep, disk, force]}
simulation:
  engine: {path: engine.py}
interfaces:
  rotor: {ports: {at: }}
parts:
  arm:
    type: basic
    cuboid: [100, 20, 5]
    parameters:
      thrust: {type: float, default: 2.5}
      lean: {type: float, default: 10}
      high: {type: float, default: 40}
      word: {type: string, default: heavy}
    properties: {material: ":foam"}
    implements: {rotor: [[0, 0, 10], [0, 0, 1], 0]}
    requirements:
      features:
        hovers:
          conditions: {kind: cfd, stream: {speed: 0}, disk: {rotor: ">=%thrust% N"}}
          expect: ideal_power > 0
    cfd:
      hover:
        feature: hovers
        implementation: ":solver"
        domain: around
        medium: ":air"
        stream: {speed: 0}
        disk: {rotor: "%thrust% N"}
      leant:
        implementation: ":solver"
        domain: around
        medium: ":air"
        stream: {speed: "%2 * thrust% m/s", pitch: [0, "%-lean%", "%-2 * lean%"], direction: [0, "%1%", 0]}
        offset: [[0, 0, "%high%"], [0, 0, 1], "%lean%"]
        reference: {length: "%high / 1000% m"}
      plain:
        implementation: ":solver"
        domain: around
        medium: ":air"
        stream: {speed: 5}
      lost:
        implementation: ":solver"
        domain: around
        medium: ":air"
        stream: {speed: "%sped% m/s"}
      wordy:
        implementation: ":solver"
        domain: around
        medium: ":air"
        stream: {speed: "%word%"}
    fea:
      pulled:
        implementation: ":solver"
        fix: [rotor]
        load: {rotor: "%thrust * 4% N"}
        gravity: [0, 0, "%-high / 4%"]
        validation: reaction <= %thrust * 5%
    thermal:
      warm: {implementation: ":solver", temperature: {rotor: "%high% C"}}
    multibody:
      dropped: {implementation: ":engine", offset: [[0, 0, "%high%"], [0, 0, 1], 0]}
      nowhere: {implementation: ":engine", offset: [[0, 0, "%hihg%"], [0, 0, 1], 0]}
"""


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "partcad.yaml").write_text(textwrap.dedent(PACKAGE), encoding="utf-8")
    (tmp_path / "solver.py").write_text("def process(path, request):\n    return {}\n", encoding="utf-8")
    (tmp_path / "engine.py").write_text("def process(path, request):\n    return {}\n", encoding="utf-8")
    return pc.Context(str(tmp_path))


def scenario(shape, analysis, name):
    return cae.choose(cae.of_shape(shape, analysis), name, "it", analysis)


def test_a_condition_is_what_its_expression_comes_to_over_the_object_s_parameters(ctx):
    arm = ctx.get_part(":arm")
    assert scenario(arm, "cfd", "hover").conditions().conditions["disk"] == {"rotor": {"*": 2.5}}
    pulled = scenario(arm, "fea", "pulled").conditions()
    assert pulled.loads == {"rotor": {"*": 10.0}} and pulled.gravity == [0.0, 0.0, -10.0]
    assert scenario(arm, "thermal", "warm").conditions().conditions["temperature"] == {"rotor": {"*": 40.0}}
    leant = scenario(arm, "cfd", "leant").conditions()
    assert leant.settings["reference"]["length"] == pytest.approx(0.04)
    assert leant.settings["offset"][0] == [0.0, 0.0, 40.0] and leant.settings["offset"][2] == pytest.approx(10.0)
    # And the sweep is of what they came to.
    assert [point for _name, point, _config in leant.points()] == [{"pitch": 0}, {"pitch": -10}, {"pitch": -20}]
    assert leant.stream["speed"] == 5.0
    dropped, _nowhere = simulation.of_shape(arm)
    assert dropped.offset[0] == [0.0, 0.0, 40.0] and dropped.malformed is None


def test_an_instance_is_asked_with_its_own(ctx):
    arm = ctx.get_part(":arm;thrust=3")
    assert scenario(arm, "cfd", "hover").conditions().conditions["disk"] == {"rotor": {"*": 3.0}}
    assert scenario(ctx.get_part(":arm"), "cfd", "hover").conditions().conditions["disk"] == {"rotor": {"*": 2.5}}


def test_a_scenario_with_no_expression_is_the_one_that_was_declared(ctx, monkeypatch):
    """Not a copy of it, and without its parameters being asked: so every key made of it is the one it always had."""
    arm = ctx.get_part(":arm")
    declared = arm.get_final_config()
    before = copy.deepcopy(declared)
    assert scenario(arm, "cfd", "plain").config is declared["cfd"]["plain"]
    # Nor is what was declared written over where there is one.
    assert scenario(arm, "cfd", "hover").config["disk"] == {"rotor": "2.5 N"}
    assert declared == before

    def asked():
        raise AssertionError("its parameters were asked")

    config = {
        "stream": {"speed": 5, "yaw": [0, 90]},
        "disk": {"rotor": "3 N"},
        "desc": "at 50% and 60%",
        "params": {"a": "%b%"},
    }
    assert scenario_expressions.worked_out("cfd", config, asked) == (config, None)
    assert scenario_expressions.worked_out("cfd", config, asked)[0] is config
    assert scenario_expressions.worked_out("warpage", {"load": "%x%"}, asked)[0] == {"load": "%x%"}
    assert scenario_expressions.worked_out("fea", None, asked) == (None, None)


def test_one_that_cannot_be_worked_out_is_its_own_scenario_s_to_say(ctx):
    arm = ctx.get_part(":arm")
    assert [each.name for each in cae.of_shape(arm, "cfd")] == ["hover", "leant", "plain", "lost", "wordy"]
    with pytest.raises(cae.CaeConfigError, match=r"'cfd: lost:' 'stream:' cannot be worked out .*%sped% m/s: "):
        scenario(arm, "cfd", "lost").conditions()
    # One that comes to what is no speed is refused as if that had been written.
    with pytest.raises(cae.CaeConfigError, match="heavy"):
        scenario(arm, "cfd", "wordy").conditions()
    scenario(arm, "cfd", "plain").conditions()
    _dropped, nowhere = simulation.of_shape(arm)
    with pytest.raises(cae.CaeConfigError, match="'offset:' cannot be worked out .*%hihg%"):
        nowhere.conditions()


def test_a_requirement_s_conditions_are_held_to_what_it_comes_to(ctx):
    """Both are said over one parameter here, so the scenario is asked under them whatever that is; a number is not."""
    for name, met in ((":arm", True), (":arm;thrust=4", True)):
        arm = ctx.get_part(name)
        (feature,) = [each for each in requirements.of_shape(arm).ensured if each.name == "hovers"]
        stated = asyncio.run(scenario_conditions.conditions_of(ctx, arm, scenario(arm, "cfd", "hover")))
        unmet = scenario_conditions.unmet(arm, feature.conditions, stated, lambda: requirements.expression_values(arm))
        assert (unmet == []) is met
        more = scenario_conditions.unmet(arm, feature.conditions, stated, lambda: {"thrust": 5.0})
        assert len(more) == 1


def test_what_another_scenario_says_is_left_to_be_asked():
    """Its `take:` is a criterion's expression, where a text put back is a text: `cae_from` works it out."""
    config = {
        "load": {
            "rotor": {"from": "cfd/hover", "take": "lift / %arms%"},
            "hook": {"left": {"from": "cfd/hover", "take": "%arms%"}, "right": "%arms% N"},
        }
    }
    worked, problem = scenario_expressions.worked_out("fea", config, lambda: {"arms": 4})
    assert problem is None
    assert worked["load"]["rotor"] is config["load"]["rotor"]
    assert worked["load"]["hook"] == {"left": config["load"]["hook"]["left"], "right": "4 N"}


def test_a_verdict_is_remembered_by_what_the_conditions_come_to(ctx):
    check = registry.check_of("cfd")

    def key(name):
        return asyncio.run(check.cache_key_suffix(ctx, ctx.get_part(name)))

    assert key(":arm") == key(":arm;thrust=2.5") != key(":arm;thrust=3")


def test_every_condition_that_is_a_quantity_may_have_one_and_no_name_may():
    """The table 'pc lint' reads too says what 'partcad.cae' takes, less what is a name or a word."""
    words = {
        "fea": {"fix"},
        "cfd": {"fix", "outlet", "domain", "scene", "medium", "ground"},
        "dynamic": {"fix"},
        "thermal": set(),
    }
    for analysis, names in words.items():
        takes = {role.key for role in cae.ROLES[analysis]} | set(cae.SECTION_KEYS.get(analysis, {}))
        assert set(expression_sites.CONDITION_KEYS.get(analysis, ())) == takes - names, analysis
    assert set(expression_sites.CONDITION_KEYS) <= set(cae.ANALYSES)


def lint(source):
    return [(d.message, d.path) for d in validate_source(textwrap.dedent(source), get_schema(PARTCAD_SCHEMA))]


SOURCE = """\
interfaces:
  rotor: {ports: {at: }}
parts:
  arm:
    type: basic
    cuboid: [100, 20, 5]
    parameters: {thrust: 2.5, word: {type: string, default: heavy}}
    implements: {rotor: [[0, 0, 10], [0, 0, 1], 0]}
    cfd:
      hover:
        domain: around
        stream: {speed: "%2 * thrust% m/s", yaw: [0, "<YAW>"], direction: ["%thrust%", 0, 0]}
        disk: {rotor: "<ROTOR> N"}
"""


def written(yaw, rotor):
    return lint(SOURCE.replace("<YAW>", yaw).replace("<ROTOR>", rotor))


def test_lint_works_them_out_where_they_are_written():
    assert written("%thrust * 4%", "%thrust%") == []
    ((message, _path),) = written("%thrust%", "%thrst%")
    assert "'%thrst%' cannot be worked out for the part 'arm' with its default parameters" in message
    # What it comes to is held to what the condition takes.
    ((message, path),) = written("%word%", "%thrust%")
    assert "yaw" in str(path) or "yaw" in message
