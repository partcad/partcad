#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A simulation is an analysis: 'multibody:' is one kind among 'fea:' and 'cfd:', and its two older spellings are it.

What a run is, what it is handed and how it is judged is 'test_simulation.py' and
'test_sim_check.py'; here is what calling it an analysis changed, and what it
must not have: 'qual: sim:' and 'simulate:' go on being read as they were.
"""

import asyncio
import json
import logging

import pytest

import partcad as pc
from partcad import cae, simulation
from partcad.qual import config as qual_config
from partcad.qual import registry
from partcad_utils import cae_kinds
from partcad_utils.assy_lint import PARTCAD_SCHEMA, get_schema, validate_source

NEW = {"multibody": {"stands": {"implementation": "//e:x", "validation": "True", "scene": ":w"}}}
QUAL = {"qual": {"sim": {"stands": {"path": "//e:x", "validation": "True", "scene": ":w"}}}}
OLDEST = {"simulate": {"stands": {"simulation": "//e:x", "validation": "True", "scene": ":w"}}}


@pytest.mark.parametrize("config", [NEW, QUAL, OLDEST])
def test_every_spelling_is_the_same_scenario(config):
    (scenario,) = simulation.declared(config)
    assert isinstance(scenario, cae.Scenario)
    assert (scenario.name, scenario.analysis) == ("stands", "multibody")
    assert (scenario.implementation, scenario.scene, scenario.validation) == ("//e:x", ":w", "True")
    # What a released reader of a declaration asks it.
    assert scenario.simulation == "//e:x"


def test_a_scenario_stated_twice_is_an_error_and_the_section_of_its_own_is_what_is_run(caplog):
    both = {
        "name": "stack",
        "multibody": {"stands": {"validation": "1"}},
        "qual": {"sim": {"stands": {"path": "//e:x", "validation": "2"}, "falls": {"path": "//e:x"}}},
    }
    with caplog.at_level(logging.ERROR):
        found = simulation.declared(both)
    assert [(s.name, s.validation) for s in found] == [("stands", "1"), ("falls", None)]
    assert "'multibody: stands:' and 'qual: sim: stands:' are one simulation stated twice" in caplog.text


def _package(tmp_path, *objects):
    (tmp_path / "cube.step").write_text("ISO-10303-21;", encoding="utf-8")
    (tmp_path / "partcad.yaml").write_text("name: //p\nparts:\n" + "".join(objects), encoding="utf-8")
    return pc.Context(str(tmp_path))


BLOCK = "  block:\n    type: step\n    path: cube.step\n"


def test_an_object_s_multibody_are_enumerated_with_its_other_analyses(tmp_path):
    ctx = _package(
        tmp_path,
        BLOCK + "    multibody:\n      stands: {validation: 'True', feature: steady}\n    fea: {l: {fix: [m3]}}\n",
    )
    part = ctx.get_part("//p:block")
    (scenario,) = cae.of_shape(part, "multibody")
    assert (scenario.name, scenario.features) == ("stands", ["steady"])


def test_declaring_one_does_not_make_the_object_another(tmp_path):
    def key(name, more):
        root = tmp_path / name
        root.mkdir()
        return asyncio.run(_package(root, BLOCK + more).get_part("//p:block").get_artifact_key_async())

    bare = key("bare", "")
    assert key("new", "    multibody: {stands: {validation: 'True'}}\n") == bare
    assert key("old", "    qual: {sim: {stands: {path: ':x', validation: 'True'}}}\n") == bare


@pytest.mark.parametrize(
    "older, spelling, key",
    [
        ("    qual: {sim: {stands: {path: ':x'}}}\n", "'qual: sim:'", "'path:'"),
        ("    simulate: {stands: {simulation: ':x'}}\n", "'simulate:'", "'simulation:'"),
    ],
)
def test_a_package_of_an_older_spelling_is_told_once_and_by_the_name_it_wrote(
    monkeypatch, caplog, tmp_path, older, spelling, key
):
    from partcad import plugin

    monkeypatch.setattr(qual_config, "_told", set())
    monkeypatch.setattr(qual_config, "_reported", set())
    ctx = _package(tmp_path, BLOCK + older, BLOCK.replace("block", "other") + older)
    with caplog.at_level(logging.WARNING):
        for name in ("block", "other"):
            assert simulation.of_shape(ctx.get_part("//p:" + name))
        # Nor again for the next command of a warm daemon: the IDE asks on every show.
        plugin.begin_command()
        assert simulation.of_shape(ctx.get_part("//p:block"))
    (said,) = [r.getMessage() for r in caplog.records if "old spelling" in r.getMessage()]
    assert said.startswith("//p: %s is an old spelling of 'multibody:'" % spelling)
    assert "'implementation:' rather than %s" % key in said


def test_a_name_in_the_oldest_spelling_and_the_new_one_is_said_by_the_names_written(monkeypatch, caplog):
    monkeypatch.setattr(qual_config, "_reported", set())
    both = {"multibody": {"stands": {"validation": "1"}}, "simulate": {"stands": {"simulation": "//e:x"}}}
    with caplog.at_level(logging.ERROR):
        (found,) = simulation.declared(both)
    assert (found.validation, found.simulation) == ("1", None)
    assert "'multibody: stands:' and 'simulate: stands:' are one simulation stated twice" in caplog.text
    assert "qual: sim" not in caplog.text


@pytest.mark.parametrize(
    "config, said",
    [
        ({"multibody": {"s": {"path": "//e:x"}}}, "'multibody: s:' does not take 'path:'.*'implementation:'"),
        ({"multibody": {"s": {"simulation": "//e:x"}}}, "'multibody: s:' does not take 'simulation:'"),
        ({"qual": {"sim": {"s": {"implementation": "//e:x"}}}}, "'qual: sim: s:' does not take 'implementation:'"),
        ({"simulate": {"s": {"implementation": "//e:x"}}}, "'simulate: s:' does not take 'implementation:'.*'simulat"),
    ],
)
def test_an_engine_named_by_another_spelling_s_key_is_refused_and_not_passed_over(config, said):
    """By the core as by the schema: run in the default engine instead, it would answer for one nobody named."""
    (scenario,) = simulation.declared(config)
    with pytest.raises(cae.CaeConfigError, match=said):
        scenario.conditions()
    text = BLOCK.replace("  block", "parts:\n  block") + "".join(
        "    %s: %s\n" % (key, json.dumps(value)) for key, value in config.items()
    )
    assert validate_source(text, get_schema(PARTCAD_SCHEMA))


@pytest.mark.parametrize("stated", ["qual: {sim: {s: {validation: 'True'}}}", "simulate: {s: {validation: 'True'}}"])
def test_an_older_spelling_may_leave_its_engine_to_the_configuration(stated):
    text = BLOCK.replace("  block", "parts:\n  block") + "    %s\n" % stated
    assert validate_source(text, get_schema(PARTCAD_SCHEMA)) == []


def test_the_core_refuses_a_sketch_s_multibody(tmp_path):
    (tmp_path / "partcad.yaml").write_text(
        "name: //p\nsketches:\n  disc: {type: basic, circle: 5, multibody: {s: {validation: 'True'}}}\n"
    )
    sketch = pc.Context(str(tmp_path)).get_sketch("//p:disc")
    with pytest.raises(cae.CaeConfigError, match="'multibody:' is declared by a part, an assembly or a scene"):
        cae.of_shape(sketch, "multibody")


def test_a_scenario_that_names_no_engine_is_the_configured_one_s(monkeypatch, tmp_path):
    ctx = _package(tmp_path, BLOCK + "    multibody: {stands: {validation: 'True'}}\n")
    (scenario,) = simulation.of_shape(ctx.get_part("//p:block"))
    assert simulation.engine_of(ctx, scenario)[0] == cae_kinds.BY_NAME["multibody"].implementation
    monkeypatch.setattr(type(ctx.user_config), "cae_implementation", lambda _self, kind: "//mine:" + kind)
    assert simulation.engine_of(ctx, scenario)[0] == "//mine:multibody"
    (named,) = simulation.declared(NEW)
    assert simulation.engine_of(ctx, named)[0] == "//e:x"


#
# What an engine reports is a contract
#


def _state(**body):
    return {"time": 0.0, "bodies": {"block": body}}


WHOLE = _state(pos=[0, 0, 1], quat=[1, 0, 0, 0])


def test_a_whole_reading_is_missing_nothing():
    assert simulation.missing_of_state({"before": WHOLE, "after": WHOLE}) == []


def test_what_a_reading_leaves_out_is_named_once():
    partial = {"bodies": {"a": {"pos": [0, 0, 1]}, "b": {"pos": [0, 0, 1]}}}
    assert simulation.missing_of_state({"before": partial, "after": partial}) == ["'time'", "'bodies.<name>.quat'"]
    assert simulation.missing_of_state({"before": WHOLE, "after": {"time": 1}}) == ["'bodies'"]
    assert simulation.missing_of_state({"before": WHOLE}) == ["'after'"]


def test_every_key_of_the_contract_is_in_the_documentation():
    with open(pc_docs(), encoding="utf-8") as f:
        text = f.read()
    for key in simulation.STATE:
        assert "``%s``" % key in text, key


def pc_docs():
    import os

    return os.path.join(os.path.dirname(__file__), "..", "..", "..", "docs", "source", "plugins", "simulations.rst")


#
# The check
#


def test_the_check_answers_to_both_of_its_names_and_not_to_the_other_analysis():
    quals = registry.builtin()
    assert [q.name for q in registry.select(quals, None, "multibody")] == ["multibody"]
    assert [q.name for q in registry.select(quals, None, "sim")] == ["multibody"]
    assert [q.name for q in registry.select(quals, None, "dynamic")] == ["dynamic"]
    assert [q.name for q in registry.select(quals, ["sim"])] == ["multibody"]
