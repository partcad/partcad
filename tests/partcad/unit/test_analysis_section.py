#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'analysis:', where a package declares its solvers and its engines, and the two sections it was ('partcad.analysis_section')."""

import copy

import jsonschema
import pytest
import yaml

import partcad as pc
from partcad import analysis_section, output, simulation
from partcad.lint.all import get_partcad_schema

SOLVER = {"path": "solve.py", "extension": "glb", "mesh_size": 0.05}
ENGINE = {"path": "simulate.py", "format": "mjcf", "duration": 10.0}
RESULTS = {"png": {"legend": False}}
RUNS = {"webm": {"quality": 80}}

OLD = {
    "cae": {"fea": SOLVER, "render": RESULTS, "output_dir": "out"},
    "simulation": {"mujoco": ENGINE, "render": RUNS},
}
NEW = {
    "analysis": {
        "fea": SOLVER,
        "render": RESULTS,
        "output_dir": "out",
        "mujoco": {"kind": "multibody", **ENGINE},
        "multibody": {"render": RUNS},
    }
}


def _normalized(config, own=False):
    config = copy.deepcopy(config)
    said = []
    left = analysis_section.normalize(config, "//p", said.append)
    return config, left, said


def test_the_section_is_what_the_two_were():
    config, left, said = _normalized(NEW)
    assert config == OLD
    assert left == [] and said == []


def test_the_older_sections_are_read_as_they_were():
    """Nothing a released package says changes, its own 'kind' of a solver - a parameter - among it."""
    old = {**OLD, "cae": {**OLD["cae"], "cfd": {"path": "flow.py", "kind": "coarse"}}}
    config, left, said = _normalized(old)
    assert config == old and said == []
    assert left == ["mujoco", "render"]


def test_cae_is_the_same_section_under_another_name():
    config, left, said = _normalized({"cae": NEW["analysis"]})
    assert config == OLD and left == [] and said == []


def test_an_engine_called_multibody_is_one_without_saying_so():
    config, _left, said = _normalized({"analysis": {"multibody": {**ENGINE, "render": RUNS}}})
    assert config == {"simulation": {"multibody": ENGINE, "render": RUNS}} and said == []


def test_both_spellings_alike_are_one_declaration():
    """What a package that has to work with an older PartCAD as well writes."""
    config, left, said = _normalized({**OLD, **NEW})
    assert config == OLD and left == [] and said == []


def test_both_spellings_unlike_are_said_and_the_newer_is_kept():
    other = {**SOLVER, "mesh_size": 0.1}
    config, _left, said = _normalized({"cae": {"fea": other}, "analysis": {"fea": SOLVER}})
    assert config == {"cae": {"fea": SOLVER}}
    assert len(said) == 1 and "'fea:'" in said[0]


def test_file_types_of_both_spellings_are_layered():
    config, _left, said = _normalized(
        {"cae": {"render": {"png": {"size": "8x8", "legend": True}}}, "analysis": {"render": RESULTS}}
    )
    assert config == {"cae": {"render": {"png": {"size": "8x8", "legend": False}}}} and said == []


def test_a_kind_there_is_not_is_said_and_handed_to_nobody():
    config, _left, said = _normalized({"analysis": {"flow": {"path": "flow.py", "kind": "cfd"}}})
    assert config == {"cae": {"flow": {"path": "flow.py"}}}
    assert len(said) == 1 and "'cfd'" in said[0]


@pytest.mark.parametrize("section", [["fea"], "fea"])
def test_a_section_that_is_no_mapping_is_said(section):
    _config, _left, said = _normalized({"analysis": section})
    assert len(said) == 1 and "not a mapping" in said[0]


def test_what_an_anchor_shares_is_not_written_into():
    shared = {"analysis": {"multibody": {**ENGINE, "render": RUNS}}}
    before = copy.deepcopy(shared["analysis"])
    section = shared["analysis"]
    analysis_section.normalize(shared, "//p")
    assert section == before


def _package(tmp_path, config):
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(config))
    return pc.Context(str(tmp_path), search_root=False)


def _warnings(caplog):
    return [each.getMessage() for each in caplog.records if "is retired" in each.getMessage()]


def test_a_package_that_says_simulation_is_told_once_to_move_it(tmp_path, caplog):
    ctx = _package(tmp_path, OLD)
    assert ctx.get_project("//").config_obj["simulation"] == OLD["simulation"]
    said = _warnings(caplog)
    assert len(said) == 1 and "'mujoco'" in said[0] and "'analysis:'" in said[0]


def test_a_package_that_says_analysis_or_cae_is_told_nothing(tmp_path, caplog):
    for index, config in enumerate((NEW, {"cae": OLD["cae"]})):
        where = tmp_path / str(index)
        where.mkdir()
        _package(where, config).get_project("//")
    assert _warnings(caplog) == []


def test_a_dependency_that_says_simulation_is_not_reported_to_whoever_uses_it(tmp_path, caplog):
    (tmp_path / "engine").mkdir()
    (tmp_path / "engine" / "partcad.yaml").write_text(yaml.safe_dump(OLD))
    ctx = _package(tmp_path, {"dependencies": {"engine": {"type": "local", "path": "engine"}}})
    impl = simulation.resolve_plugin(ctx, "//", "engine:mujoco")
    assert impl.section == output.SIMULATE and impl.format_name == "mujoco"
    assert _warnings(caplog) == []


def test_an_engine_is_found_and_handed_what_it_was_before(tmp_path):
    """The kind is no parameter of the engine: so neither what it is handed nor the key of its run is another."""
    found = []
    for name, config in (("old", OLD), ("new", NEW)):
        (tmp_path / name).mkdir()
        impl = simulation.resolve_plugin(_package(tmp_path / name, config), "//", ":mujoco")
        found.append((impl.parameters, impl.keyed_config, impl.section))
    assert found[0] == found[1]
    assert found[0][0] == {"duration": 10.0}


def test_what_an_object_says_of_either_is_read_the_same(tmp_path):
    part = {"type": "basic", "cuboid": [1, 1, 1]}
    ctx = _package(
        tmp_path,
        {
            "parts": {
                "old": {**part, "cae": {"fea": {"mesh_size": 0.1}, "render": RESULTS}},
                "new": {
                    **part,
                    "analysis": {"fea": {"mesh_size": 0.1}, "render": RESULTS, "multibody": {"render": RUNS}},
                },
            }
        },
    )
    old, new = (ctx.get_project("//").get_part_config(name) for name in ("old", "new"))
    assert new["cae"] == old["cae"] and "analysis" not in new
    assert new["simulation"] == {"render": RUNS}


def test_the_built_in_renders_of_results_and_of_runs_are_where_they_were(tmp_path):
    builtin = _package(tmp_path, {}).get_project("//builtin/render")
    assert "render_result.py" == builtin.config_obj["cae"]["render"]["png"]["path"]
    assert "render_run.py" == builtin.config_obj["simulation"]["render"]["png"]["path"]


@pytest.mark.parametrize("config", [NEW, OLD, {**OLD, **NEW}, {"cae": NEW["analysis"]}])
def test_every_spelling_is_valid(config):
    jsonschema.validate(instance=config, schema=get_partcad_schema())


def test_an_engine_is_checked_as_one():
    """'reads:' of an engine names what there is of a world: what a solver reads of a part is refused it."""
    entry = {"path": "x.py", "reads": ["force"]}
    jsonschema.validate(instance={"analysis": {"x": entry}}, schema=get_partcad_schema())
    with pytest.raises(jsonschema.exceptions.ValidationError):
        jsonschema.validate(instance={"analysis": {"x": {"kind": "multibody", **entry}}}, schema=get_partcad_schema())
