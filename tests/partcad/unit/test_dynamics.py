#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A simulation is an analysis: 'dynamics:' is one kind among 'fea:' and 'cfd:', and its two older spellings are it.

What a run is, what it is handed and how it is judged is 'test_simulation.py' and
'test_sim_check.py'; here is what calling it an analysis changed, and what it
must not have: 'qual: sim:' and 'simulate:' go on being read as they were.
"""

import asyncio
import logging

import pytest

import partcad as pc
from partcad import cae, simulation
from partcad.qual import config as qual_config
from partcad.qual import registry
from partcad_utils import cae_kinds
from partcad_utils.assy_lint import CODE_ANALYSES, PARTCAD_SCHEMA, get_schema, validate_source

NEW = {"dynamics": {"stands": {"implementation": "//e:x", "validation": "True", "scene": ":w"}}}
QUAL = {"qual": {"sim": {"stands": {"path": "//e:x", "validation": "True", "scene": ":w"}}}}
OLDEST = {"simulate": {"stands": {"simulation": "//e:x", "validation": "True", "scene": ":w"}}}


@pytest.mark.parametrize("config", [NEW, QUAL, OLDEST])
def test_every_spelling_is_the_same_scenario(config):
    (scenario,) = simulation.declared(config)
    assert isinstance(scenario, cae.Scenario)
    assert (scenario.name, scenario.analysis) == ("stands", "dynamics")
    assert (scenario.implementation, scenario.scene, scenario.validation) == ("//e:x", ":w", "True")
    # What a released reader of a declaration asks it.
    assert scenario.simulation == "//e:x"


def test_a_scenario_stated_twice_is_an_error_and_the_section_of_its_own_is_what_is_run(caplog):
    both = {
        "name": "stack",
        "dynamics": {"stands": {"validation": "1"}},
        "qual": {"sim": {"stands": {"path": "//e:x", "validation": "2"}, "falls": {"path": "//e:x"}}},
    }
    with caplog.at_level(logging.ERROR):
        found = simulation.declared(both)
    assert [(s.name, s.validation) for s in found] == [("stands", "1"), ("falls", None)]
    assert "'dynamics: stands:' and 'qual: sim: stands:' are one simulation stated twice" in caplog.text


def _package(tmp_path, *objects):
    (tmp_path / "cube.step").write_text("ISO-10303-21;", encoding="utf-8")
    (tmp_path / "partcad.yaml").write_text("name: //p\nparts:\n" + "".join(objects), encoding="utf-8")
    return pc.Context(str(tmp_path))


BLOCK = "  block:\n    type: step\n    path: cube.step\n"


def test_an_object_s_dynamics_are_enumerated_with_its_other_analyses(tmp_path):
    ctx = _package(
        tmp_path,
        BLOCK + "    dynamics:\n      stands: {validation: 'True', feature: steady}\n    fea: {l: {fix: [m3]}}\n",
    )
    part = ctx.get_part("//p:block")
    assert cae.sections_of(part) == ["fea", "dynamics"]
    (scenario,) = cae.of_shape(part, "dynamics")
    assert (scenario.name, scenario.features) == ("stands", ["steady"])


def test_declaring_one_does_not_make_the_object_another(tmp_path):
    def key(name, more):
        root = tmp_path / name
        root.mkdir()
        return asyncio.run(_package(root, BLOCK + more).get_part("//p:block").get_artifact_key_async())

    bare = key("bare", "")
    assert key("new", "    dynamics: {stands: {validation: 'True'}}\n") == bare
    assert key("old", "    qual: {sim: {stands: {path: ':x', validation: 'True'}}}\n") == bare


def test_a_package_of_the_older_spelling_is_told_once(monkeypatch, caplog, tmp_path):
    monkeypatch.setattr(qual_config, "_warned", set(), raising=False)
    older = "    qual: {sim: {stands: {path: ':x'}}}\n"
    ctx = _package(tmp_path, BLOCK + older, BLOCK.replace("block", "other") + older)
    with caplog.at_level(logging.WARNING):
        for name in ("block", "other"):
            assert simulation.of_shape(ctx.get_part("//p:" + name))
    said = [r.getMessage() for r in caplog.records if "is the old spelling of 'dynamics:'" in r.getMessage()]
    assert len(said) == 1 and said[0].startswith("//p: ")


def test_a_scenario_that_names_no_engine_is_the_configured_one_s(monkeypatch, tmp_path):
    ctx = _package(tmp_path, BLOCK + "    dynamics: {stands: {validation: 'True'}}\n")
    (scenario,) = simulation.of_shape(ctx.get_part("//p:block"))
    assert simulation.engine_of(ctx, scenario)[0] == cae_kinds.BY_NAME["dynamics"].implementation
    monkeypatch.setattr(type(ctx.user_config), "cae_implementation", lambda _self, kind: "//mine:" + kind)
    assert simulation.engine_of(ctx, scenario)[0] == "//mine:dynamics"
    (named,) = simulation.declared(NEW)
    assert simulation.engine_of(ctx, named)[0] == "//e:x"


def test_one_letter_apart_is_said(tmp_path):
    ctx = _package(tmp_path, BLOCK + "    dynamics: {stands: {validation: 'True'}}\n")
    part = ctx.get_part("//p:block")
    with pytest.raises(cae.CaeConfigError, match="It declares 'dynamics:', which is another question"):
        asyncio.run(part.analyze_async(ctx, analysis="dynamic"))


@pytest.mark.parametrize(
    "section, stated, meant", [("dynamic", "scene: ':w'", "dynamics"), ("dynamics", "fix: [m3]", "dynamic")]
)
def test_lint_says_which_of_the_two_was_probably_meant(section, stated, meant):
    text = BLOCK.replace("  block", "parts:\n  block") + "    %s:\n      one: {%s}\n" % (section, stated)
    found = validate_source(text, get_schema(PARTCAD_SCHEMA))
    (said,) = [d for d in found if d.code == CODE_ANALYSES]
    assert said.message.startswith("'%s:' is probably meant, not '%s:'" % (meant, section))
    assert said.line == 4


def test_lint_says_nothing_of_either_where_it_is_what_it_says():
    for stated in (
        "dynamic: {rings: {fix: [m3]}}",
        "dynamics: {stands: {scene: ':w', offset: [[0, 0, 1], [0, 0, 1], 0]}}",
    ):
        text = BLOCK.replace("  block", "parts:\n  block") + "    %s\n" % stated
        assert validate_source(text, get_schema(PARTCAD_SCHEMA)) == []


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
    assert [q.name for q in registry.select(quals, None, "dynamics")] == ["dynamics"]
    assert [q.name for q in registry.select(quals, None, "sim")] == ["dynamics"]
    assert [q.name for q in registry.select(quals, None, "dynamic")] == ["dynamic"]
    assert [q.name for q in registry.select(quals, ["sim"])] == ["dynamics"]
