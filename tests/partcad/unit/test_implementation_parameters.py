#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The parameters an analysis implementation declares, and '--impl-param', which sets them for one run.

Two halves, both without a solver: what 'pc cae params' lists (the declarations,
read from the implementing package alone, short form and long), and what a
run's values become on their way to the implementation -- refused when the
implementation has no such parameter, read as the type it declares, held to its
bounds and its 'enum', and put over the scenario's own 'params:'.
"""

import asyncio
import textwrap

import pytest

import partcad as pc
from partcad import cae, implementation_parameters, output
from partcad.qual.basic.cae import CaeTest
from partcad.qual.qualification import Qualification
from partcad_utils import impl_params

PACKAGE = textwrap.dedent("""
    name: //impl-params
    parts:
      bracket:
        type: step
        path: bracket.step
        fea:
          loaded:
            fix:
              - m3-screw
            load:
              hook: 5 kg
            params:
              mesh_size: 0.03
              iterations: 7
    cae:
      fea:
        path: solve.py
        extension: vtu
        desc: Not a parameter
        reads: [force]
        iterations: 3
        density: 7850
        self_weight: true
        parameters:
          mesh_size:
            type: float
            default: 0.05
            min: 0.001
            max: 1
            desc: How fine the mesh is
          element:
            type: string
            default: tet10
            enum: [tet4, tet10]
          solver: spooles
    """)


@pytest.fixture
def package(tmp_path, monkeypatch):
    """A package implementing 'fea' itself, so nothing has to be fetched."""
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    (tmp_path / "solve.py").write_text("def process(path, request):\n    return {'success': True}\n")
    (tmp_path / "bracket.step").write_text("")
    ctx = pc.Context(str(tmp_path))
    monkeypatch.setattr(ctx.user_config, "cae_fea_implementation", "//impl-params:fea")
    return ctx


def _declared(package):
    return implementation_parameters.declarations(package.get_project("//impl-params"), "fea")


# --------------------------------------------------------------------------- #
# What is declared                                                            #
# --------------------------------------------------------------------------- #


def test_every_parameter_is_listed_in_the_order_written_and_nothing_else(package):
    """The long forms, then the plain fields, then PartCAD's own 'timeout'; none of path, extension, desc, reads."""
    assert list(_declared(package)) == [
        "mesh_size",
        "element",
        "solver",
        "iterations",
        "density",
        "self_weight",
        "timeout",
    ]


def test_a_short_form_is_typed_by_its_default(package):
    rows = {row["name"]: row for row in implementation_parameters.rows(_declared(package))}
    assert rows["iterations"] == {"name": "iterations", "type": "int", "default": 3}
    assert rows["self_weight"] == {"name": "self_weight", "type": "bool", "default": True}
    assert rows["solver"] == {"name": "solver", "type": "string", "default": "spooles"}


def test_a_long_form_says_its_bounds_its_values_and_what_it_is(package):
    rows = {row["name"]: row for row in implementation_parameters.rows(_declared(package))}
    assert rows["mesh_size"] == {
        "name": "mesh_size",
        "type": "float",
        "default": 0.05,
        "min": 0.001,
        "max": 1,
        "desc": "How fine the mesh is",
    }
    assert rows["element"]["enum"] == ["tet4", "tet10"]
    assert rows["timeout"]["partcad"] is True


def test_the_table_has_a_line_per_parameter_and_says_what_is_allowed(package):
    text = implementation_parameters.table("//impl-params:fea", implementation_parameters.rows(_declared(package)))
    lines = text.splitlines()
    assert lines[0] == "//impl-params:fea: 7 parameter(s):"
    assert lines[1].split("\t")[1:] == ["NAME", "TYPE", "DEFAULT", "ALLOWED", "DESCRIPTION"]
    assert "\tmesh_size\tfloat\t0.05\tmin 0.001; max 1\tHow fine the mesh is" in lines
    assert "\telement\tstring\ttet10\tone of tet4, tet10" in lines
    assert "\tself_weight\tbool\ttrue" in lines


def test_a_long_forms_default_is_handed_to_the_implementation_and_the_declaration_is_not(package):
    """'parameters:' is PartCAD's: the script gets 'mesh_size: 0.05', never the mapping."""
    project = package.get_project("//impl-params")
    impl = output.Implementation(output.CAE, "fea", output.normalize(project.config_obj["cae"]["fea"]))
    handed = impl.parameters
    assert "parameters" not in handed
    assert (handed["mesh_size"], handed["element"], handed["solver"]) == (0.05, "tet10", "spooles")
    assert handed["iterations"] == 3


def test_a_re_tuning_by_name_wins_over_a_long_forms_default():
    config = {"parameters": {"mesh_size": {"type": "float", "default": 0.05}}, "mesh_size": 0.02}
    assert output.Implementation(output.CAE, "fea", config).parameters["mesh_size"] == 0.02


def test_only_an_analysis_reserves_parameters():
    """An export file type keeps handing on a field of that name as it always did."""
    config = {"parameters": {"a": 1}}
    assert output.Implementation(output.EXPORT, "step", config).parameters == {"parameters": {"a": 1}}


# --------------------------------------------------------------------------- #
# What one run gives                                                          #
# --------------------------------------------------------------------------- #


def test_an_unknown_name_is_refused_and_the_known_ones_are_named(package):
    with pytest.raises(cae.CaeConfigError) as e:
        implementation_parameters.check(_declared(package), {"mesh_sise": "0.1"}, "//impl-params:fea")
    assert "declares no parameter 'mesh_sise'" in str(e.value)
    assert "mesh_size" in str(e.value) and "pc cae params" in str(e.value)


def test_a_value_is_read_as_the_type_declared(package):
    declared = _declared(package)
    values = {"mesh_size": "0.1", "iterations": "4", "self_weight": "false", "solver": "pardiso", "timeout": "600"}
    assert implementation_parameters.check(declared, values, "x") == {
        "mesh_size": 0.1,
        "iterations": 4,
        "self_weight": False,
        "solver": "pardiso",
        "timeout": 600.0,
    }


def test_a_typed_value_from_an_agent_is_taken_as_it_is(package):
    assert implementation_parameters.check(_declared(package), {"mesh_size": 0.2, "self_weight": True}, "x") == {
        "mesh_size": 0.2,
        "self_weight": True,
    }


def test_a_whole_default_does_not_make_a_parameter_an_integer(package):
    """'density: 7850' says a default, not that a density is whole: 7850.5 is a density."""
    assert implementation_parameters.check(_declared(package), {"density": "7850.5"}, "x") == {"density": 7850.5}


@pytest.mark.parametrize(
    "name, value, words",
    [
        ("mesh_size", "fine", "is a number, and 'fine' is not one"),
        ("self_weight", "maybe", "is a flag, and 'maybe' is not one"),
        ("mesh_size", "2", "cannot be 2: its 'max' is 1"),
        ("mesh_size", "0", "cannot be 0: its 'min' is 0.001"),
        ("element", "hex8", "cannot be 'hex8': its 'enum' allows 'tet4', 'tet10'"),
    ],
)
def test_a_value_the_declaration_does_not_allow_is_refused(package, name, value, words):
    with pytest.raises(cae.CaeConfigError) as e:
        implementation_parameters.check(_declared(package), {name: value}, "//impl-params:fea")
    assert words in str(e.value)


def test_the_run_is_handed_its_values_over_the_scenarios_params(package, monkeypatch):
    """'-I' outranks 'params:', which outranks the implementation's own; what neither says is left alone."""
    part = package.get_part(":bracket")
    seen = {}

    async def run(ctx, analysis, scenario, config, project, options_project, format_name, *rest):
        seen.update(rest[-1])
        return {"findings": []}

    monkeypatch.setattr(part, "_analysis_run_async", run)
    asyncio.run(part.analyze_async(package, "fea", impl_params={"mesh_size": "0.2", "element": "tet4"}))
    assert seen == {"mesh_size": 0.2, "element": "tet4", "iterations": 7}


def test_a_run_with_an_unknown_name_is_refused_before_anything_is_asked(package, monkeypatch):
    part = package.get_part(":bracket")

    async def run(*args):
        raise AssertionError("the implementation was asked")

    monkeypatch.setattr(part, "_analysis_run_async", run)
    with pytest.raises(cae.CaeConfigError, match="declares no parameter 'nonsense'"):
        asyncio.run(part.analyze_async(package, "fea", impl_params={"nonsense": "1"}))


def test_the_check_hands_its_analysis_share_to_the_run_and_keys_its_verdict_on_it(package, monkeypatch):
    """'pc qual test -I fea.mesh_size=0.2': the fea check runs with it, and its verdict is not the one without it."""
    part = package.get_part(":bracket")
    asked = []

    async def analyze_async(ctx, analysis, **kwargs):
        asked.append(kwargs.get("impl_params"))
        return {"findings": []}

    monkeypatch.setattr(part, "analyze_async", analyze_async)
    test_ctx = {Qualification.IMPL_PARAMS: {"fea.mesh_size": "0.2", "cfd.viscosity": "1", "timeout": "60"}}
    assert asyncio.run(CaeTest(cae.FEA).test([], package, part, test_ctx)) is CaeTest.TEST_PASSED
    assert asked == [{"timeout": "60", "mesh_size": "0.2"}]

    check = CaeTest(cae.FEA)
    assert check.cache_key_context({}) == ""
    assert check.cache_key_context(test_ctx).startswith(".impl_params=")
    assert check.cache_key_context(test_ctx) != check.cache_key_context(
        {Qualification.IMPL_PARAMS: {"fea.mesh_size": "0.3"}}
    )
    # What is for another analysis does not change this one's key.
    assert CaeTest(cae.THERMAL).cache_key_context(test_ctx) == CaeTest(cae.THERMAL).cache_key_context(
        {Qualification.IMPL_PARAMS: {"timeout": "60"}}
    )


# --------------------------------------------------------------------------- #
# How '[<analysis>.]<name>=<value>' is read, on both ends                      #
# --------------------------------------------------------------------------- #


def test_a_scoped_value_goes_to_its_analysis_alone_and_wins_over_an_unscoped_one():
    written = ["mesh_size=0.1", "fea.mesh_size=0.2", "thermal.mesh_size=0.3"]
    assert impl_params.for_analysis(written, "fea") == {"mesh_size": "0.2"}
    assert impl_params.for_analysis(written, "thermal") == {"mesh_size": "0.3"}
    assert impl_params.for_analysis(written, "cfd") == {"mesh_size": "0.1"}


def test_a_command_that_runs_one_analysis_refuses_a_value_for_another():
    with pytest.raises(ValueError, match="is for the 'thermal' analysis, and this runs 'fea'"):
        impl_params.for_analysis(["thermal.x=1"], "fea", strict=True)


def test_a_mapping_is_read_as_well_as_a_list():
    assert impl_params.for_analysis({"fea.a": 1, "b": "x"}, "fea") == {"a": 1, "b": "x"}


def test_a_dot_that_names_no_analysis_is_part_of_the_name():
    assert impl_params.for_analysis(["solver.tol=1e-6"], "fea") == {"solver.tol": "1e-6"}


@pytest.mark.parametrize("item", ["mesh_size", "=1", "fea.=1"])
def test_what_is_not_an_assignment_is_refused(item):
    with pytest.raises(ValueError):
        impl_params.check([item])


def test_the_fake_qualification_the_daemon_tests_use_spells_the_key_the_same():
    """'tests/partcad_service_json_rpc' stands a fake in for 'Qualification': the key has to be this one."""
    assert Qualification.IMPL_PARAMS == "impl_params"


# --------------------------------------------------------------------------- #
# A simulation engine is declared the same way                                #
# --------------------------------------------------------------------------- #


def test_a_simulation_engine_declares_its_parameters_in_both_forms(tmp_path):
    (tmp_path / "partcad.yaml").write_text(textwrap.dedent("""
        name: //engine
        simulation:
          mujoco:
            path: simulate.py
            format: mjcf
            formatOptions: {static: false}
            duration: 10.0
            parameters:
              samples: {type: int, default: 0, min: 0, desc: Frames kept}
        """))
    project = pc.Context(str(tmp_path)).get_project("//engine")
    declared = implementation_parameters.declarations(project, "mujoco", output.SIMULATE)
    assert list(declared) == ["samples", "duration", "timeout"]
    assert implementation_parameters.declared_in(project, "mujoco", output.SIMULATE)
    assert not implementation_parameters.declared_in(project, "mujoco", output.CAE)

    impl = output.Implementation(output.SIMULATE, "mujoco", project.config_obj["simulation"]["mujoco"], project)
    assert impl.parameters == {"samples": 0, "duration": 10.0}


def test_info_describes_an_implementation_and_what_a_run_would_hand_it(package):
    from partcad import implementation_info

    project = package.get_project("//impl-params")
    config = dict(project.config_obj["cae"]["fea"], iterations=5)
    described = implementation_info.describe(project, "fea", output.CAE, config=config)
    assert (described["implementation"], described["path"], described["extension"]) == (
        "//impl-params:fea",
        "solve.py",
        "vtu",
    )
    assert described["desc"] == "Not a parameter"
    assert described["reads"] == ["force"]
    rows = {row["name"]: row for row in described["parameters"]}
    assert rows["iterations"]["value"] == 5
    assert "value" not in rows["mesh_size"]
    lines = implementation_info.lines(described)
    assert "INFO: Extension: vtu" in lines
    assert lines[-1].startswith("INFO: Parameters: //impl-params:fea: 7 parameter(s):")
    assert "\tNAME\tTYPE\tDEFAULT\tVALUE\tALLOWED\tDESCRIPTION" in lines[-1].splitlines()


# --------------------------------------------------------------------------- #
# What an implementation says beside its answer                              #
# --------------------------------------------------------------------------- #


def test_a_note_is_info_and_a_warning_is_a_warning(monkeypatch):
    """The passing summary of an analysis -- its peaks -- asks nothing of the reader."""
    from partcad import logging as pc_logging

    said = []
    monkeypatch.setattr(pc_logging, "warning", lambda message: said.append(("warning", message)))
    monkeypatch.setattr(pc_logging, "info", lambda message: said.append(("info", message)))
    output.report_messages({"warnings": ["ports missed"], "notes": ["Peak 59 MPa"]}, "//p:bracket")
    output.report_messages({"notes": "one string is one note"}, "//p:bracket")
    output.report_messages({}, "//p:bracket")
    assert said == [
        ("warning", "//p:bracket: ports missed"),
        ("info", "//p:bracket: Peak 59 MPa"),
        ("info", "//p:bracket: one string is one note"),
    ]


def test_the_sandbox_passes_notes_back(tmp_path):
    """The meta-wrapper hands back only the keys it knows: a note it did not know would vanish."""
    from partcad.wrappers import wrapper_export

    script = tmp_path / "solve.py"
    script.write_text(
        "def process(path, request):\n"
        "    return {'success': True, 'findings': [], 'notes': ['Peak 59 MPa'], 'warnings': ['w']}\n"
    )
    answer = wrapper_export.process(str(script), str(tmp_path / "out.glb"), {})
    assert answer["notes"] == ["Peak 59 MPa"] and answer["warnings"] == ["w"]


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", float("nan")])
def test_a_number_that_is_not_finite_is_refused(package, value):
    """NaN is neither below a 'min' nor above a 'max', so no bound would catch it."""
    for name in ("mesh_size", "iterations", "density"):
        with pytest.raises(cae.CaeConfigError, match="is a number, and"):
            implementation_parameters.check(_declared(package), {name: value}, "x")


def test_a_declared_integer_is_read_exactly():
    declared = {"count": {"type": "int", "default": 1}}
    assert implementation_parameters.check(declared, {"count": "9007199254740993"}, "x") == {"count": 9007199254740993}
    with pytest.raises(cae.CaeConfigError, match="is an integer"):
        implementation_parameters.check(declared, {"count": "1.00000000000000001"}, "x")
    with pytest.raises(cae.CaeConfigError, match="is an integer"):
        implementation_parameters.check(declared, {"count": "2.5"}, "x")


def test_a_malformed_scenario_still_says_who_runs_it(package):
    """'cae.info' reads a scenario's 'implementation:' alone, and reports its conditions in its own entry."""
    scenarios = cae.declared(cae.FEA, {"bad": {"implementation": "//x:fea", "load": {"hook": "five kilos"}}})
    assert scenarios[0].implementation == "//x:fea"
    with pytest.raises(cae.CaeConfigError):
        scenarios[0].conditions()


def test_an_assemblys_manufacturability_verdict_is_keyed_on_the_runs_values():
    """It runs the analysis checks of what the assembly is made of, which take them."""
    from partcad.qual.basic.manufacturability import ManufacturabilityTest

    check = ManufacturabilityTest.__new__(ManufacturabilityTest)
    plain = check.cache_key_context({})
    tuned = check.cache_key_context({Qualification.IMPL_PARAMS: {"fea.mesh_size": "0.02"}})
    retuned = check.cache_key_context({Qualification.IMPL_PARAMS: {"fea.mesh_size": "0.03"}})
    assert plain == ""
    assert tuned.startswith(".impl_params=") and tuned != retuned


def test_each_item_of_an_array_is_held_to_its_type():
    declared = {
        "switches": {"type": "array", "default": [True, False]},
        "steps": {"type": "array", "default": [0.5, 1.0]},
    }
    assert implementation_parameters.check(declared, {"switches": "true,false", "steps": "0.1,2"}, "x") == {
        "switches": [True, False],
        "steps": [0.1, 2.0],
    }
    with pytest.raises(cae.CaeConfigError, match="switches\\[1\\]' of 'x' is a flag, and 'maybe'"):
        implementation_parameters.check(declared, {"switches": "true,maybe"}, "x")
    with pytest.raises(cae.CaeConfigError, match="steps\\[0\\]' of 'x' is a number"):
        implementation_parameters.check(declared, {"steps": "nan,1"}, "x")


def test_an_array_of_arrays_and_of_text_is_left_as_it_is():
    declared = {"tensor": {"type": "array", "default": [[1, 0], [0, 1]]}, "tags": {"type": "array", "default": ["a"]}}
    assert implementation_parameters.check(declared, {"tensor": [[2, 0], [0, 2]], "tags": "x,y"}, "t") == {
        "tensor": [[2, 0], [0, 2]],
        "tags": ["x", "y"],
    }


def test_an_inferred_integer_is_read_exactly_alone_and_in_an_array():
    """'seeds: [1, 2]' and 'density: 7850' take a fraction, and keep a large whole number whole."""
    declared = {
        "seeds": {"type": "array", "default": [1, 2], implementation_parameters.INFERRED: True},
        "density": {"type": "int", "default": 7850, implementation_parameters.INFERRED: True},
    }
    big = "9007199254740993"
    assert implementation_parameters.check(declared, {"seeds": big + ",2.5", "density": big}, "x") == {
        "seeds": [9007199254740993, 2.5],
        "density": 9007199254740993,
    }


def test_an_inferred_integer_with_an_extreme_exponent_is_read_as_the_float_it_is():
    """'Decimal' cannot hold the exponent; the value is the fraction 'float()' read, not a raw decimal error."""
    declared = {"density": {"type": "int", "default": 7850, implementation_parameters.INFERRED: True}}
    assert implementation_parameters.check(declared, {"density": "1e-9999999999999999999"}, "x") == {"density": 0.0}
