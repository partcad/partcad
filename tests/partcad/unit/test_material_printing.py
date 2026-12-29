#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a material says about being printed on a filament printer: its 'fff:' figures.

The steepest overhang it holds up and the longest bridge are what the
'printability' check holds a part printed in it to (see 'partcad.print_limits').
Pinned here: they are read as numbers, held to the ranges the schema gives them,
computed from a parametric declaration like any other number, refused when
they are not what they have to be, and shown by 'pc info'.
"""

import jsonschema
import pytest
import yaml

import partcad as pc
from partcad import material as pc_material
from partcad.lint.all import get_partcad_schema

PACKAGE = {
    "materials": {
        "pla": {"formal": "PLA", "fff": {"maxOverhangAngle": 50, "maxBridge": 25}},
        "petg": {"formal": "PETG", "fff": {"maxOverhangAngle": "45"}},
        "graded": {
            "parameters": {"cooling": {"type": "float", "default": 0.5, "min": 0, "max": 1}},
            "fff": {"maxOverhangAngle": "%40 + 20 * cooling%", "maxBridge": "%10 + 30 * cooling%"},
        },
        "plain": {"formal": "PLAIN"},
    },
}


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(PACKAGE))
    return pc.Context(str(tmp_path))


def _material(ctx, name):
    _package, found = pc_material.lookup(ctx, "//:%s" % name)
    return found


def test_a_material_states_what_it_holds_up_on_a_printer(ctx):
    assert _material(ctx, "pla").printing() == {"maxOverhangAngle": 50.0, "maxBridge": 25.0}
    # What YAML hands over as text is read as the number it spells, as every number of a material is.
    assert _material(ctx, "petg").printing() == {"maxOverhangAngle": 45.0}
    # One that says nothing about printing says nothing: there is no figure to assume.
    assert _material(ctx, "plain").printing() == {}


def test_the_figures_may_be_computed_from_its_parameters(ctx):
    assert _material(ctx, "graded").printing() == {"maxOverhangAngle": 50.0, "maxBridge": 25.0}
    _package, cooled = pc_material.lookup(ctx, "//:graded;cooling=1")
    assert cooled.printing() == {"maxOverhangAngle": 60.0, "maxBridge": 40.0}


def test_pc_info_shows_them(ctx):
    info = _material(ctx, "pla").material_info()
    assert info["Printed overhang"] == "50 deg from vertical"
    assert info["Printed bridge"] == "25 mm"


@pytest.mark.parametrize(
    "printing, said",
    [
        ({"maxOverhangAngle": 90}, "its 'fff: maxOverhangAngle' is 90, and has to be below 90"),
        ({"maxOverhangAngle": -1}, "its 'fff: maxOverhangAngle' is -1, and has to be at least 0"),
        ({"maxBridge": -5}, "its 'fff: maxBridge' is -5, and has to be at least 0"),
        ({"maxBridge": "far"}, "its 'fff: maxBridge' is 'far', which is text and not a number"),
        ({"overhang": 45}, "its 'fff' does not take 'overhang'"),
    ],
)
def test_a_figure_that_is_not_what_it_has_to_be_is_refused_naming_it(printing, said):
    problems = pc_material.number_problems(pc_material.read_numbers({"fff": dict(printing)}))
    assert any(problem.startswith(said) for problem in problems), problems


def test_the_ranges_are_the_schema_s():
    """One range per figure, written twice - here and in the schema - and held together here."""
    properties = get_partcad_schema()["definitions"]["materials"]["patternProperties"]["^\\S(?:.*\\S)?$"]["oneOf"]
    declared = next(branch for branch in properties if branch.get("type") == "object")["properties"]
    printing = declared[pc_material.PRINT_KEY]
    assert printing["additionalProperties"] is False
    assert set(printing["properties"]) == set(pc_material.PRINT_NUMBERS)
    for key, bounds in pc_material.PRINT_NUMBERS.items():
        number, expression = printing["properties"][key]["oneOf"]
        assert {k: v for k, v in number.items() if k != "type"} == bounds, key
        assert expression == {"$ref": "#/definitions/expression"}


def test_the_schema_takes_the_package_above():
    # All but the one number YAML reads as text, which 'pc lint' is there to report.
    materials = {name: config for name, config in PACKAGE["materials"].items() if name != "petg"}
    jsonschema.validate({"materials": materials}, get_partcad_schema())


@pytest.mark.parametrize("printing", [{"maxOverhangAngle": 90}, {"maxBridge": -1}, {"overhang": 45}, "45"])
def test_the_schema_refuses_what_loading_would(printing):
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"materials": {"m": {"fff": printing}}}, get_partcad_schema())
