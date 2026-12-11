#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'pc lint' works out a package's '%...%' expressions, as PartCAD would, with the default parameters.

PartCAD works an expression out only as it makes the object it belongs to, and
one that fails is logged and left standing as the text it was written as -- so a
package with a misspelled name, a syntax error or a 'pick' with more values than
keys used to pass 'pc lint' and fail only when something loaded it. Pinned here:
what is reported, where (the template line and column of the expression itself),
and, as much, what is not -- a '%' PartCAD never evaluates, a field an
expression empties on purpose, a declaration whose values a template hides.
"""

import os
import subprocess
import sys

import pytest

from partcad_utils import __version__, config_template
from partcad_utils.assy_lint import (
    CODE_EXPRESSIONS,
    PARTCAD_SCHEMA,
    SEVERITY_ERROR,
    Render,
    get_schema,
    validate_source,
)

ALUMINIUM = """\
materials:
  aluminium:
    desc: "Aluminium %temper%"
    parameters:
      temper: {type: string, default: T6, enum: [O, T4, T6]}
      glass: {type: float, default: 0.3, min: 0, max: 0.3}
      conditioned: {type: bool, default: false}
    density: 2700
    yieldStrength: "%pick(temper, ['O', 'T4', 'T6'], [55e6, 145e6, 276e6])%"
    youngsModulus: "%round(interpolate(glass, [0, 0.3], [3.1e9, 9e9]) * (0.45 if conditioned else 1), -6)%"
"""


def lint(text, renders=()):
    return validate_source(text, get_schema(PARTCAD_SCHEMA), renders=renders)


def expression_findings(text, renders=()):
    return [d for d in lint(text, renders) if d.code == CODE_EXPRESSIONS]


def material(**fields) -> str:
    """A material with a 'temper' parameter defaulting to T6, and the fields given, quoted."""
    lines = ["materials:", "  al:", "    parameters:", "      temper: {type: string, default: T6}"]
    lines.extend('    %s: "%s"' % (key, value) for key, value in fields.items())
    return "\n".join(lines) + "\n"


def only(text, renders=()):
    found = expression_findings(text, renders)
    assert len(found) == 1, "expected exactly one finding, got %r" % (found,)
    assert found[0].severity == SEVERITY_ERROR
    return found[0]


# ---- what works out is clean ------------------------------------------------


def test_expressions_that_work_out_with_the_defaults_are_clean():
    assert lint(ALUMINIUM) == []


def test_they_are_clean_as_a_rendered_package_too():
    assert lint(ALUMINIUM, [Render(config_template.render_context("", __version__))]) == []


# ---- what does not is reported where it is written --------------------------


def test_an_unknown_name_is_reported_on_the_expression():
    finding = only(material(density="%densty * 2%"))
    assert finding.message == (
        "'%densty * 2%' cannot be worked out for the material 'al' with its default parameters: "
        "name 'densty' is not defined"
    )
    # Line 5, from the '%' to the '%': within the quotes, not the whole field.
    assert (finding.line, finding.column) == (4, len('    density: "'))
    assert (finding.end_line, finding.end_column) == (4, len('    density: "%densty * 2%'))
    assert finding.path == "$.materials.al.density"


def test_a_syntax_error_is_reported_on_the_expression():
    finding = only(material(youngsModulus="%(1 +%"))
    assert finding.message.startswith(
        "'%(1 +%' cannot be worked out for the material 'al' with its default parameters: "
    )
    assert "was never closed" in finding.message or "invalid syntax" in finding.message
    assert (finding.line, finding.column) == (4, len('    youngsModulus: "'))


def test_a_pick_with_more_values_than_keys_is_reported():
    finding = only(material(yieldStrength="%pick(temper, ['O', 'T6'], [55e6, 145e6, 276e6])%"))
    assert finding.message.endswith(": there are 2 keys and 3 values: one for each")


def test_an_interpolation_with_more_values_than_stops_is_reported():
    finding = only(material(density="%interpolate(1, [0, 2], [1000, 1100, 1200])%"))
    assert finding.message.endswith(": there are 2 stops and 3 values: one for each")


def test_each_expression_of_a_string_is_reported_where_it_is():
    text = 'interfaces:\n  m:\n    parameters:\n      size: 3.0\n    desc: "M%size% by %lenght%mm"\n'
    finding = only(text)
    assert finding.message.startswith("'%lenght%' cannot be worked out for the interface 'm'")
    assert finding.column == len('    desc: "M%size% by ')


def test_a_value_of_the_wrong_kind_is_reported_on_the_field():
    finding = only(material(density="%pick(temper, ['O', 'T6'], ['light', 'heavy'])%"))
    assert finding.message == (
        "'%pick(temper, ['O', 'T6'], ['light', 'heavy'])%' comes to 'heavy' for the material 'al' "
        "with its default parameters, which is not a number"
    )
    assert finding.line == 4


def test_a_number_out_of_its_range_is_reported_on_the_field():
    finding = only(material(density="%pick(temper, ['O', 'T6'], [2700, -1])%"))
    assert finding.message.startswith("'%pick(temper, ['O', 'T6'], [2700, -1])%' comes to -1 for the material 'al'")
    assert "-1 is less than or equal to the minimum of 0" in finding.message


def test_every_field_of_a_declaration_is_said_and_not_only_the_first():
    text = material(density="%0 - 1%", thermalConductivity="%0 - 5%", poissonsRatio="%pick(temper, ['T6'], ['a'])%")
    assert [d.path for d in expression_findings(text)] == [
        "$.materials.al.density",
        "$.materials.al.thermalConductivity",
        "$.materials.al.poissonsRatio",
    ]


def test_a_misspelled_constant_says_how_constants_are_spelled():
    finding = only(material(density="%1000 * pi%"))
    assert "a constant is named in upper case, write 'PI'" in finding.message


@pytest.mark.parametrize(
    "text, path",
    [
        # An interface's ports, over its construction parameters.
        (
            "interfaces:\n  m:\n    parameters:\n      size: 3.0\n"
            '    ports:\n      top: [[0, 0, "%sise / 2%"], [0, 0, 1], 0]\n',
            "$.interfaces.m.ports.top[0][2]",
        ),
        # The name of an interface a part implements, and a part's offset.
        (
            "parts:\n  p:\n    type: basic\n    cuboid: [1, 1, 1]\n    parameters:\n      size: 3.0\n"
            '    implements:\n      "m;size=%szie%":\n',
            "$.parts.p.implements['m;size=%szie%']",
        ),
        (
            'parts:\n  p:\n    type: basic\n    cuboid: [1, 1, 1]\n    offset: [[0, 0, "%length / 2%"], [0, 0, 1], 0]\n',
            "$.parts.p.offset[0][2]",
        ),
        # A basic sketch's dimensions.
        (
            'sketches:\n  s:\n    type: basic\n    circle: "%diameter / 2%"\n    parameters:\n      diam: 3.0\n',
            "$.sketches.s.circle",
        ),
        # A wall's.
        (
            'parts:\n  w:\n    type: wall\n    manufacturable: false\n    length: "%lenght%"\n    height: 2700\n',
            "$.parts.w.length",
        ),
    ],
)
def test_expressions_outside_cmf_are_worked_out_where_partcad_works_them_out(text, path):
    assert only(text).path == path


# ---- what is not an expression is not reported ------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # A part's description is prose: PartCAD never evaluates it.
        'parts:\n  p:\n    type: basic\n    cuboid: [1, 1, 1]\n    desc: "50% to %nothing%"\n'
        "    parameters:\n      size: 3.0\n",
        # Nor a material's that declares no parameters.
        'materials:\n  m:\n    desc: "50% to 60%"\n    density: 1000\n',
        # Nor an interface's that declares only its freedom of movement.
        'interfaces:\n  i:\n    desc: "%moveX% of play"\n    parameters:\n      moveX: [0, 5, 0]\n',
        # Nor the ports of a part with no parameters.
        'parts:\n  p:\n    type: basic\n    cuboid: [1, 1, 1]\n    ports:\n      top: [[0, 0, "%h%"], [0, 0, 1], 0]\n',
        # Nor a reserved escape in a CMF declaration's reference: '%3B' is ';'.
        "colors:\n  c:\n    parameters:\n      v: {type: string, default: x}\n"
        '    display: "#ff0000"\n    aliases: ["a%3Bb%3Bc"]\n',
    ],
)
def test_a_percent_sign_partcad_does_not_evaluate_is_not_reported(text):
    assert expression_findings(text) == []


def test_a_percent_sign_in_a_parametric_colour_s_prose_is_read_as_partcad_reads_it():
    """Every field of a parametric CMF declaration is rendered, its description too: '% to 60%' is an expression."""
    finding = only(material(desc="%temper%, 50% to 60% recycled"))
    assert finding.message.startswith("'% to 60%' cannot be worked out for the material 'al'")


def test_a_field_an_expression_empties_states_nothing():
    """'' is the field not stated, as a colour that only some instances claim is not, and no value to refuse."""
    text = material(color="%':carbon-black' if temper == 'O' else ''%")
    assert lint(text) == []


def test_a_field_the_schema_refuses_as_written_is_not_said_twice():
    # '%size%mm' is text where a number belongs: the schema says so, once.
    found = lint(material(density="%len(temper)%mm"))
    assert [d.code for d in found] == ["schema"]


# ---- templates ---------------------------------------------------------------


def test_a_finding_in_a_rendered_package_is_placed_on_the_template():
    text = (
        "{% set grades = ['O', 'T6'] %}\n"
        "materials:\n"
        "  al:\n"
        "    parameters:\n"
        "      temper: {type: string, default: T6}\n"
        '    yieldStrength: "%pick(temper, {{ grades }}, [55e6, 145e6, 276e6])%"\n'
    )
    finding = only(text, [Render(config_template.render_context("", __version__))])
    assert finding.message.endswith(": there are 2 keys and 3 values: one for each")
    # On the template's line, from where the field's value starts.
    assert finding.line == 5


def test_a_declaration_a_template_fills_in_is_left_alone_when_its_values_are_unknown():
    # Checked masked -- no values to render with -- the default is filler text,
    # and multiplying it would be refused for that alone.
    text = material(density="%count * 1000%").replace(
        "temper: {type: string, default: T6}", "count: {type: int, default: {{ n }}}"
    )
    assert expression_findings(text) == []


# ---- a client checks a file without the CAD kernel ---------------------------


def test_checking_expressions_imports_no_partcad(tmp_path):
    """The check runs in every client, on every keystroke: it must not import 'partcad', or the kernel with it."""
    path = tmp_path / "partcad.yaml"
    path.write_text(
        material(
            display="%color_mix('#ff0000', '#0000ff', 0.5)%",
            density="%densty%",
        )
    )
    script = (
        "import sys\n"
        "from partcad_client import lint\n"
        "report = lint.check_file(%r)\n"
        "assert [d.code for d in report.diagnostics] == ['expressions'], report.to_dict()\n"
        "loaded = sorted(m for m in sys.modules if m == 'partcad' or m.startswith(('partcad.', 'OCP', 'build123d')))\n"
        "assert not loaded, loaded\n" % str(path)
    )
    # This process's own path: importing 'partcad' -- which another test in
    # this worker may have done -- takes PYTHONPATH out of the environment.
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path))
    subprocess.run([sys.executable, "-c", script], check=True, timeout=120, env=env)
