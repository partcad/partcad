#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The parameters an object is required to take: declared as required, and used by its design.

The subject is one package, 'data/requirements_parameters': a CadQuery shelf
that meets everything required of its parameters ('shelf'), the same script
required to be what it is not ('shelf-wrong'), a basic part an expression reads
one parameter of ('spacer'), an OpenSCAD model that only assigns one
('knob'), an alias of the shelf, and an ASSY template that names one of its
parameters only in a comment ('rack'). Whether a parameter is used is read off
the sources, so nothing here builds anything.
"""

import asyncio
import copy

import jsonschema
import pytest
import yaml

import partcad as pc
from partcad import parameter_use, requirements
from partcad.lint.all import get_partcad_schema
from partcad.qual.basic.requirements import RequirementsTest
from partcad.qual.qualification import Qualification
from partcad_utils.user_config import UserConfig

PACKAGE = "tests/partcad/unit/data/requirements_parameters/partcad.yaml"


@pytest.fixture
def ctx():
    # A context of its own rather than 'pc.init()': the process-wide one may be
    # another test's, already walked.
    return pc.Context(PACKAGE)


def _shape(ctx, name, params=None):
    if name == "rack":
        return ctx.get_assembly("//:" + name)
    return ctx.get_part("//:" + name, params)


def _check(ctx, name, verify=True, params=None):
    return asyncio.run(requirements.check_async(ctx, _shape(ctx, name, params), verify=verify))


def _verdicts(report):
    return {check.name: check.passed for check in report.checks if check.section == requirements.PARAMETERS}


def _details(report):
    return {check.name: check.detail for check in report.checks if check.section == requirements.PARAMETERS}


# --- reading the section --------------------------------------------------------


def test_a_parameter_is_required_by_name_alone_in_any_of_three_spellings():
    for raw in ("width", ["width"], {"width": None}):
        declaration = requirements.parse({"parameters": raw})
        assert [parameter.name for parameter in declaration.parameters] == ["width"]
        assert declaration.parameters[0].describe() == "declared and used"
        assert declaration.structured
        assert not declaration.problems


def test_a_parameter_requirement_says_what_its_declaration_has_to_be():
    declaration = requirements.parse(
        {
            "parameters": {
                "width": {"desc": "  How wide it is  ", "type": "float", "min": "<=300", "max": 900},
                "holes": {"default": [10, ">0"]},
                "style": {"enum": ["oak", "plain"], "default": "plain"},
            }
        }
    )
    assert not declaration.problems
    width, holes, style = declaration.parameters
    assert width.desc == "How wide it is"
    assert width.describe() == "float, min <=300, max 900"
    assert holes.describe() == "default [10, >0]"
    assert style.describe() == "default plain, enum [oak, plain]"


@pytest.mark.parametrize(
    "raw, problem",
    [
        ({"low": 1}, "'low': not a part of a parameter requirement"),
        ({"type": "flaot"}, "'flaot' is not a type of parameter"),
        ({"type": ">float"}, "compares with 'float', which is not a number"),
        ({"min": "wide"}, "the min 'wide' is not a number"),
        ({"min": 5, "max": 1}, "the min 5 is above the max 1: no value is both"),
        ({"enum": []}, "is not a list of the values"),
        ({"enum": [[1, 2]]}, "lists something that is not one value"),
        (5, "'5' is not a parameter requirement"),
    ],
)
def test_a_parameter_requirement_that_cannot_be_read_says_why_and_is_kept_so_that_it_fails(raw, problem):
    declaration = requirements.parse({"parameters": {"width": raw}})
    assert declaration.parameters == []
    assert [(p.section, p.name) for p in declaration.problems] == [("parameters", "width")]
    assert problem in declaration.problems[0].detail
    assert declaration.problems[0].address == requirements.address("param", "width")


def test_a_paragraph_under_parameters_is_the_feature_it_always_was():
    """'parameters:' was a heading like any other before it had a meaning."""
    declaration = requirements.parse({"parameters": "The width has to be adjustable from 30 to 90 mm."})
    assert declaration.parameters == []
    assert declaration.features == {"parameters": "The width has to be adjustable from 30 to 90 mm."}
    assert not declaration.problems


def test_a_package_has_no_parameters_of_its_own():
    declaration = requirements.parse_package({"parameters": {"width": None}})
    assert declaration.parameters == []
    assert [(p.section, p.detail) for p in declaration.problems] == [
        ("parameters", "a package has no parameters of its own: require them of the objects that do")
    ]
    # A paragraph is a feature, which a package may have.
    assert not requirements.parse_package({"parameters": "Adjustable in width."}).problems


# --- what the declaration is held to --------------------------------------------


def _mismatches(required, declared):
    return requirements.parameter_mismatches(
        requirements.parse({"parameters": {"p": required}}).parameters[0], declared
    )


def test_an_absent_bound_is_no_bound():
    """A parameter with no 'min' takes anything below: it meets '<=10', and not '10'."""
    assert _mismatches({"min": "<=10"}, {"type": "float"}) == []
    assert _mismatches({"max": ">=10"}, {"type": "float"}) == []
    assert _mismatches({"min": 10}, {"type": "float"}) == [
        "it states no min (it takes any value below), and its min has to be 10"
    ]
    assert _mismatches({"max": "<100"}, {"type": "float"}) == [
        "it states no max (it takes any value above), and its max has to be <100"
    ]


def test_a_declaration_with_no_type_is_a_float():
    assert _mismatches({"type": "float"}, {"min": 1}) == []
    assert _mismatches({"type": "int"}, {"min": 1}) == ["it is a float, and has to be int"]
    assert _mismatches({"type": "int,float"}, {"type": "int"}) == []
    assert _mismatches({"type": "!string"}, {"type": "array"}) == []


def test_an_enum_is_the_same_values_in_any_order():
    assert _mismatches({"enum": ["oak", "plain"]}, {"type": "string", "enum": ["plain", "oak"]}) == []
    assert _mismatches({"enum": ["oak"]}, {"type": "string", "enum": ["plain", "oak"]}) == [
        "its enum is [plain, oak], and has to be [oak]"
    ]
    assert _mismatches({"enum": ["oak"]}, {"type": "string"}) == [
        "it states no enum (it takes any value), and has to take only [oak]"
    ]


def test_a_default_is_a_value_or_a_list_of_them():
    assert _mismatches({"default": ">0"}, {"default": 5}) == []
    assert _mismatches({"default": 5}, {}) == ["it states no default, and has to default to 5"]
    assert _mismatches({"default": [1, ">1"]}, {"type": "array", "default": [1, 2]}) == []
    assert _mismatches({"default": [1, ">1"]}, {"type": "array", "default": [1]}) == [
        "it defaults to [1], and has to default to [1, >1]"
    ]


# --- the schema -----------------------------------------------------------------


def _package():
    with open(PACKAGE) as f:
        return yaml.safe_load(f)


def test_the_test_package_is_a_valid_configuration():
    jsonschema.validate(instance=_package(), schema=get_partcad_schema())


@pytest.mark.parametrize(
    "parameters",
    [
        "width",
        ["width", "depth"],
        {"width": None},
        {"width": {"desc": "How wide", "type": "int,float", "min": "<=1", "max": 10, "default": [1, ">0"]}},
        {"style": {"enum": ["plain", "oak"], "default": "plain"}},
        "The width has to be adjustable.",
    ],
)
def test_every_spelling_of_a_parameter_requirement_is_a_valid_configuration(parameters):
    config = copy.deepcopy(_package())
    config["parts"]["plain"]["requirements"] = {"parameters": parameters}
    jsonschema.validate(instance=config, schema=get_partcad_schema())


@pytest.mark.parametrize(
    "parameters",
    [
        {"width": {"low": 1}},  # not a field of a declaration
        {"width": {"enum": []}},  # takes nothing
        {"width": {"enum": ["a", "a"]}},  # the same value twice
        {"width": 5},  # a value, not a requirement
    ],
)
def test_a_parameter_requirement_that_says_nothing_is_refused_by_the_schema(parameters):
    config = copy.deepcopy(_package())
    config["parts"]["plain"]["requirements"] = {"parameters": parameters}
    with pytest.raises(jsonschema.exceptions.ValidationError):
        jsonschema.validate(instance=config, schema=get_partcad_schema())


def test_a_package_requiring_parameters_is_refused_by_the_schema_and_its_paragraph_is_not():
    config = copy.deepcopy(_package())
    config["requirements"] = {"parameters": {"width": None}}
    with pytest.raises(jsonschema.exceptions.ValidationError):
        jsonschema.validate(instance=config, schema=get_partcad_schema())
    config["requirements"] = {"parameters": "Every part is adjustable."}
    jsonschema.validate(instance=config, schema=get_partcad_schema())
    # A name on its own is a parameter required of the package, which has none.
    config["requirements"] = {"parameters": "width"}
    with pytest.raises(jsonschema.exceptions.ValidationError):
        jsonschema.validate(instance=config, schema=get_partcad_schema())


# --- verdicts -------------------------------------------------------------------


def test_without_verifying_nothing_is_judged_and_what_each_is_for_is_said(ctx):
    report = _check(ctx, "shelf", verify=False)
    assert set(_verdicts(report).values()) == {None}
    width = next(check for check in report.checks if check.name == "width")
    assert width.requirement == "float, min <=300, max >=900"
    assert width.to_dict()["desc"] == "How wide it is, in mm"
    assert "desc" not in next(check for check in report.checks if check.name == "depth").to_dict()


def test_what_is_declared_as_required_and_used_passes(ctx):
    report = _check(ctx, "shelf")
    assert _verdicts(report) == {name: True for name in ("width", "depth", "lip", "style", "holes", "color")}
    details = _details(report)
    assert details["width"] == "float, min 300, max 900, default 600; read by its script, shelf.py"
    # An expression of the declaration is worked out from it.
    assert details["lip"].endswith("its 'offset[0][2]' is worked out from it ('%lip / 2%')")
    # A parameter every part takes is one PartCAD acts on, declared or not.
    assert details["color"] == (
        "not declared: a parameter every 'cadquery' part takes; "
        "PartCAD acts on it itself: it is a parameter every 'cadquery' part has"
    )


def test_a_requirement_is_checked_against_the_declaration_whatever_the_user_builds_it_with():
    """The user's configuration sets what the shelf is built with, which is not what it declares."""
    caller = UserConfig()
    caller.parameter_config["//:shelf"] = {"style": "oak", "holes": [30, 40]}
    ctx = pc.Context(PACKAGE, user_config=caller)

    shelf = _shape(ctx, "shelf")
    assert shelf.config["parameters"]["style"]["value"] == "oak"
    assert shelf.config["parameters"]["holes"]["value"] == [30, 40]
    # Required to default to 'plain' and to '[10, >0]', which it declares.
    assert _verdicts(_check(ctx, "shelf")) == {
        name: True for name in ("width", "depth", "lip", "style", "holes", "color")
    }


def test_what_is_declared_otherwise_or_not_at_all_or_never_used_fails_saying_what_was_found(ctx):
    report = _check(ctx, "shelf-wrong")
    assert set(_verdicts(report).values()) == {False}
    assert _details(report) == {
        "width": "it is a float, and has to be int; its min is 300, and has to be 0; its max is 900, and has to be <500",
        "depth": "it defaults to 200, and has to default to 300",
        "style": "its enum is [plain, oak], and has to be [plain, oak, walnut]",
        "holes": "it defaults to [10, 20], and has to default to [10, 30]",
        "spare": "it is not used: its script, shelf.py, never reads it",
        "height": "it declares no parameter 'height'; its parameters are depth, holes, lip, spare, style, width",
        "tolerance": "it states no min (it takes any value below), and its min has to be 0",
    }


def test_a_parameter_nothing_says_how_it_is_used_is_not_known_and_fails(ctx):
    """A basic part is made by nothing PartCAD reads but its declaration, where only 'length' is named."""
    report = _check(ctx, "spacer")
    assert _verdicts(report) == {"length": True, "spare": False}
    assert _details(report)["spare"].startswith("not known whether it is used: a 'basic' part is not made by")


def test_an_openscad_model_that_only_assigns_a_parameter_does_not_use_it(ctx):
    report = _check(ctx, "knob")
    assert _verdicts(report) == {"radius": True, "height": False}
    assert _details(report)["height"] == "it is not used: its OpenSCAD model, knob.scad, never reads it"


def test_a_template_uses_what_it_names_outside_a_comment(ctx):
    report = _check(ctx, "rack")
    assert _verdicts(report) == {"count": True, "gap": False, "exploded": True}
    assert _details(report)["gap"] == "it is not used: its template, rack.assy, never names 'param_gap'"


def test_an_alias_is_what_it_is_of(ctx):
    assert _verdicts(_check(ctx, "shelf-alias")) == _verdicts(_check(ctx, "shelf"))


def test_an_instance_is_held_to_what_its_object_declares(ctx):
    """An instance's declaration holds the value it was made with as its default; what is required is the object's."""
    report = _check(ctx, "shelf", params={"width": 400.0})
    assert _verdicts(report)["width"] is True
    assert _details(report)["width"].startswith("float, min 300, max 900, default 600;")


@pytest.mark.parametrize("name", ["shelf-400", "shelf-narrow"])
def test_an_alias_or_an_enrich_of_an_instance_is_held_to_what_its_object_declares(ctx, name):
    """The instance's requirements, through it, and the declaration they are of rather than its default of 400."""
    report = _check(ctx, name)
    assert _verdicts(report) == _verdicts(_check(ctx, "shelf"))
    assert _details(report)["width"].startswith("float, min 300, max 900, default 600;")


def test_an_object_whose_parameters_nothing_requires_has_no_parameter_checks(ctx):
    report = _check(ctx, "plain")
    assert not report.defined
    assert report.checks == []


# --- 'pc qual test' ------------------------------------------------------------------


def _run_test(ctx, name):
    return asyncio.run(RequirementsTest().test([], ctx, _shape(ctx, name), {}))


def test_pc_test_passes_an_object_whose_parameters_are_as_required(ctx):
    assert _run_test(ctx, "shelf") is Qualification.TEST_PASSED


@pytest.mark.parametrize("name", ["shelf-wrong", "spacer", "knob", "rack"])
def test_pc_test_fails_an_object_whose_parameters_are_not(ctx, name):
    assert _run_test(ctx, name) is Qualification.TEST_FAILED


# --- whether a source reads a parameter ------------------------------------------


@pytest.mark.parametrize(
    "script, read",
    [
        ("w = width * 2", True),
        ("box(width, 1, 1)", True),
        ("result = params.width", True),
        ("result = params['width']", True),
        ("result = params.get('width', 10)", True),
        ("result = getattr(params, 'width')", True),
        ("label = 'width'", False),  # the text, not the parameter
        ("print('width is set')", False),
        ("width = 10", False),  # handed over, and never looked at again
        ("width: float = 10", False),
        ("del width", False),
        ("box(width=10)", False),  # a keyword of somebody else's
        ("widths = 1", False),
        ("# width", False),
    ],
)
def test_a_python_script_reads_a_parameter_where_it_loads_it(script, read):
    assert parameter_use.python_reads(script, "width") is read


def test_a_python_script_that_does_not_parse_says_so():
    with pytest.raises(SyntaxError):
        parameter_use.python_reads("def (", "width")


@pytest.mark.parametrize(
    "model, read",
    [
        ("cube(width);", True),
        ("if (width == 10) cube(1);", True),
        ("x = width / 2;", True),
        ("width = 10;", False),
        ("module box(width = 10) { cube(1); }", False),
        ("// cube(width);\ncube(1);", False),
        ("/* width */ cube(1);", False),
        ('echo("width");', False),
        ('echo("http://x"); cylinder(r=width, h=1);', True),  # no comment starts in a string
        ('echo("/* not a comment"); cube(width);', True),
        ("cube(widths);", False),
    ],
)
def test_an_openscad_model_reads_a_parameter_where_it_does_not_assign_it(model, read):
    assert parameter_use.openscad_reads(model, "width") is read


def test_a_javascript_model_reads_a_parameter_it_mentions_outside_a_comment():
    assert parameter_use.javascript_reads("return cube({size: params.width});", "width")
    assert parameter_use.javascript_reads('const w = params["width"];', "width")
    assert not parameter_use.javascript_reads("// params.width\nreturn cube();", "width")
    assert parameter_use.javascript_reads('const u = "http://x"; return cube({size: params.width});', "width")
    assert parameter_use.javascript_reads("const t = `${params.width} mm`;", "width")


def test_a_template_reads_a_parameter_by_the_name_it_is_rendered_with():
    assert parameter_use.template_reads("count: {{ param_width }}", "width")
    assert not parameter_use.template_reads("{# param_width #}count: 1", "width")
    assert not parameter_use.template_reads("count: {{ param_widths }}", "width")
    assert not parameter_use.template_reads("count: {{ width }}", "width")
    assert parameter_use.template_reads("{% for i in range(param_width) %}{{ i }}{% endfor %}", "width")


def test_text_a_template_only_copies_out_does_not_read_a_parameter():
    """A YAML comment, or a value, that spells 'param_width' is text to Jinja2, not the variable."""
    assert not parameter_use.template_reads("# param_width\ncount: 1", "width")
    assert not parameter_use.template_reads("name: param_width", "width")
    assert not parameter_use.template_reads("{% set param_width = 3 %}count: {{ param_width }}", "width")


def test_a_template_that_brings_in_another_may_read_a_parameter_there():
    assert parameter_use.template_reads("{% include 'more.assy' %}", "width") is None
    assert parameter_use.template_reads("{% include 'more.assy' %}{{ param_width }}", "width") is True


def test_a_template_that_does_not_parse_says_so():
    with pytest.raises(SyntaxError):
        parameter_use.template_reads("count: {{ param_width", "width")


def test_an_expression_of_the_declaration_uses_what_it_names():
    config = {
        "type": "basic",
        "cylinder": {"height": "%length * 2%"},
        "desc": "%unused%",  # what is said about it is not what it is
        "requirements": {"physics": {"mass": "%unused%"}},
    }
    assert (
        parameter_use.expression_use(config, "length") == "its 'cylinder.height' is worked out from it ('%length * 2%')"
    )
    assert parameter_use.expression_use(config, "len") is None
    assert parameter_use.expression_use(config, "unused") is None


def test_an_expression_reads_a_parameter_by_its_whole_name_as_it_is_evaluated():
    """'%wall-height%' is the parameter 'wall-height', which as Python would be 'wall' minus 'height'."""
    declared = {"parameters": {"wall-height": {"type": "float"}, "wall": {"type": "float"}}}
    assert parameter_use.expression_use({**declared, "cuboid": [1, 1, "%wall-height%"]}, "wall-height")
    assert parameter_use.expression_use({**declared, "cuboid": [1, 1, "%wall-height: value * 2%"]}, "wall-height")
    assert parameter_use.expression_use({**declared, "cuboid": [1, 1, "%wall-height%"]}, "wall") is None
    # Where no parameter is called that, it is the arithmetic it looks like.
    assert parameter_use.expression_use({"cuboid": [1, 1, "%wall-height%"]}, "wall")


def test_a_string_default_is_compared_as_it_is_written():
    """A string parameter's '10' is the text, which the requirement '10' -- read as the number -- is too."""
    required, _ = requirements._parameter_requirement("size", {"default": "10", "enum": ["10", "12"]})
    assert requirements.parameter_mismatches(required, {"type": "string", "default": "10", "enum": ["10", "12"]}) == []
    other, _ = requirements._parameter_requirement("size", {"default": "010"})
    assert requirements.parameter_mismatches(other, {"type": "string", "default": "10"}) == [
        "it defaults to 10, and has to default to 010"
    ]


def test_a_range_required_of_a_parameter_that_is_not_a_number_fails():
    required, _ = requirements._parameter_requirement("style", {"min": 5})
    assert requirements.parameter_mismatches(required, {"type": "string", "default": "a", "min": 5}) == [
        "it is a string, and only an int or a float parameter has the min required of it"
    ]


def test_a_bound_excludes_only_a_number():
    assert requirements._parameter_requirement("width", {"min": "!0"})[1] is None
    _, error = requirements._parameter_requirement("width", {"min": "!wide"})
    assert error is not None and "not a number" in error


def test_a_script_that_does_not_parse_cannot_say(tmp_path):
    (tmp_path / "partcad.yaml").write_text(
        "parts:\n  broken:\n    type: cadquery\n    parameters:\n      width: {default: 1}\n"
    )
    (tmp_path / "broken.py").write_text("def (\n")
    context = pc.Context(str(tmp_path / "partcad.yaml"))
    use = parameter_use.uses(context, context.get_part("//:broken"), ["width"])["width"]
    assert use.used is None
    assert use.how.startswith("its script, broken.py, does not parse: ")


def test_an_object_type_parameter_is_credited_to_the_script_where_the_script_reads_it(ctx):
    found = parameter_use.uses(ctx, ctx.get_part("//:shelf"), ["style", "color"])
    assert found["style"] == parameter_use.Use(True, "read by its script, shelf.py")
    assert found["color"].used is True
    assert found["color"].how.startswith("PartCAD acts on it itself")
