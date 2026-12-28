#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where 'pc lint' works a declaration's expressions out is where PartCAD does.

'partcad_utils.expression_sites' is the table both ends read: PartCAD's
interfaces and shapes take their expression sections from it, and 'pc lint'
works out every expression it names. The rest of what it names -- a basic
part's dimensions, a wall's fields, a part's 'visual' and 'offset' -- is read by
factories that keep their own lists for their own reasons, and is held to them
here. And the two ends are held to each other: what 'pc lint' reports of a
package is what PartCAD reports loading it.
"""

import inspect
import json
import re

import pytest
import yaml

import partcad as pc
import partcad.logging as pc_logging
import partcad_utils.expr
from partcad import (
    basic_shapes,
    cae,
    cmf,
    interface_config,
    part_config_manufacturing,
    part_factory_wall,
    shape_config,
    validation,
    visual,
)
from partcad.assembly_ports import MAP
from partcad.interface import Interface
from partcad.port import WithPorts
from partcad_utils import expression_sites
from partcad_utils.assy_lint import CODE_EXPRESSIONS, PARTCAD_SCHEMA, get_schema, validate_source


def test_interfaces_and_shapes_resolve_the_sections_lint_works_out():
    assert Interface.EXPRESSION_SECTIONS is expression_sites.INTERFACE_SECTIONS
    assert WithPorts.EXPRESSION_SECTIONS is expression_sites.SHAPE_SECTIONS
    assert interface_config.PARAMETERS in expression_sites.INTERFACE_SECTIONS
    assert interface_config.ALIAS in expression_sites.INTERFACE_SECTIONS
    assert MAP in expression_sites.SHAPE_SECTIONS


def test_the_fields_factories_resolve_are_the_ones_lint_works_out():
    assert expression_sites.TRANSFORM_KEYS == shape_config.TRANSFORM_KEYS
    assert expression_sites.VISUAL_KEY == visual.VISUAL_KEY
    assert expression_sites.REFERENCE_TYPES == visual._REFERENCE_TYPES
    assert expression_sites.BASIC_PART_KEYS == basic_shapes.PART_KEYS
    assert expression_sites.BASIC_SKETCH_KEYS == basic_shapes.SKETCH_KEYS
    assert set(expression_sites.WALL_FIELDS) == set(part_factory_wall.REQUIRED_FIELDS) | set(
        part_factory_wall.OPTIONAL_FIELDS
    )
    assert expression_sites.CMF_SECTIONS == {section: kind for kind, section in cmf.SECTIONS.items()}
    assert expression_sites.MANUFACTURING_FIELDS == ("source", part_config_manufacturing.SKIP_KEY)


def test_the_fields_a_walls_scene_resolves_are_the_ones_lint_works_out():
    """'SceneFactoryWalls' resolves each field where it reads it, with no list of them to compare: its code is read."""
    from partcad import scene_factory_walls

    source = inspect.getsource(scene_factory_walls)
    assert set(re.findall(r'expr\.resolve\(config\.get\("(\w+)"\)', source)) == set(expression_sites.WALLS_SCENE_FIELDS)


def test_a_criterion_is_worked_out_over_the_parameters_of_its_object():
    document = yaml.safe_load("""
        parts:
          beam:
            type: basic
            cuboid: 10
            parameters: {thickness: 5.0}
            fea:
              loaded: {fix: [m3], validation: "peak_displacement <= %thickness / 10%"}
              named: {fix: [m3], validation: {stiff: "peak_displacement < %thicknes%", strong: "peak_von_mises < 1"}}
            qual:
              sim:
                stands: {path: ":x", validation: ["%yes%", "1 < 2"]}
            simulate:
              old: {simulation: ":x", validation: "1 < %thickness%"}
        """)
    found = {
        ".".join(map(str, site.path[2:])): site
        for site in expression_sites.sites(document)
        if "cuboid" not in site.path
    }
    assert set(found) == {
        "fea.loaded.validation",
        "fea.named.validation.stiff",
        "qual.sim.stands.validation.0",
        "simulate.old.validation",
    }
    assert all(site.literal and site.values == {"thickness": 5.0} for site in found.values())
    # Every kind of analysis a scenario can state one for.
    assert {steps[0] for steps in expression_sites.VALIDATION_SECTIONS} >= set(cae.ANALYSES) - {cae.WARPAGE}
    assert validation.PATTERN.pattern == partcad_utils.expr.PATTERN.pattern
    # And one reading of a criterion: what is an expression of the parameters in it, and what a remainder.
    for stated in ("a %% b + %x%", "%x% %% 2", "a %% b %% c", "%x %% 2% < 1", "'50%%' in log and %x%", "a < 1"):
        found = [whole for whole, _expression in partcad_utils.expr.in_criterion(stated)]
        assert found == list(validation._masked(stated)[1].values())


def test_lint_says_nothing_of_a_remainder_and_reads_what_is_beside_it():
    source = """\
parts:
  beam:
    type: basic
    parameters:
      count: 4
    fea:
      loaded:
        fix: [m3]
        validation: %s
    requirements:
      features:
        even:
          conditions: {kind: fea}
          expect: %s
"""
    for stated in ("result['a'] %% 2 %% 2 == 0", "result['a'] %% %count% == 0", "result['a'] == %count %% 2%"):
        assert validate_source(source % (json.dumps(stated), json.dumps(stated)), get_schema(PARTCAD_SCHEMA)) == []
    ((message, _path),) = [
        (d.message, d.path)
        for d in validate_source(source % ('"a %% %coun% == 0"', '"a > 1"'), get_schema(PARTCAD_SCHEMA))
    ]
    assert "'%coun%' cannot be worked out" in message


def test_lint_says_which_parameter_a_criterion_names_where_it_names_it():
    source = """\
parts:
  beam:
    type: basic
    cuboid: 10
    parameters: {thickness: 5.0, strict: true}
    fea:
      loaded:
        fix: [m3]
        validation:
          stiff: peak_displacement <= %thicknes / 10%
          strict: "%strict%"
"""
    found = [d for d in validate_source(source, get_schema(PARTCAD_SCHEMA)) if d.code == CODE_EXPRESSIONS]
    assert [(d.line, source.splitlines()[d.line][d.column : d.end_column]) for d in found] == [(9, "%thicknes / 10%")]
    assert "name 'thicknes' is not defined" in found[0].message


# What a package says wrong, once per kind of place an expression is worked out.
PACKAGE = {
    "materials": {
        "al": {
            "parameters": {"temper": {"type": "string", "default": "T6"}},
            "density": "%densty * 2%",
            "yieldStrength": "%pick(temper, ['O', 'T6'], [55e6, 145e6, 276e6])%",
            "youngsModulus": "%(1 +%",
            "poissonsRatio": 0.33,
        },
        "fine": {
            "parameters": {"temper": {"type": "string", "default": "T6"}},
            "density": 2700,
            "yieldStrength": "%pick(temper, ['O', 'T6'], [55e6, 276e6])%",
        },
    },
    "interfaces": {
        "hole": {
            "parameters": {"size": 3.0},
            "ports": {"top": [[0, 0, "%sise / 2%"], [0, 0, 1], 0]},
        },
    },
    "parts": {
        "cube": {
            "type": "basic",
            "cuboid": ["%side%", "%side%", "%sid%"],
            "parameters": {"side": 10.0},
        },
    },
}


@pytest.fixture
def logged(monkeypatch):
    found = []
    error = pc_logging.error

    def capture(*args, **kwargs):
        found.append(" ".join(str(arg) for arg in args))
        return error(*args, **kwargs)

    monkeypatch.setattr(pc_logging, "error", capture)
    yield found
    pc_logging.reset_errors()


def _failed(messages) -> set:
    """The expressions PartCAD logged it failed to evaluate."""
    return {match for message in messages for match in re.findall(r"failed to evaluate '(%[^%]+%)'", message)}


def test_lint_reports_what_partcad_reports_loading_the_package(tmp_path, logged):
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(PACKAGE, sort_keys=False))
    linted = {
        re.match(r"'(%[^%]+%)'", d.message).group(1)
        for d in validate_source((tmp_path / "partcad.yaml").read_text(), get_schema(PARTCAD_SCHEMA))
        if d.code == CODE_EXPRESSIONS
    }
    assert linted == {
        "%densty * 2%",
        "%pick(temper, ['O', 'T6'], [55e6, 145e6, 276e6])%",
        "%(1 +%",
        "%sise / 2%",
        "%sid%",
    }

    ctx = pc.Context(str(tmp_path))
    name = ctx.get_project(".").name
    assert cmf.lookup(ctx, "material", "%s:fine" % name, name).config["yieldStrength"] == 276e6
    assert cmf.lookup(ctx, "material", "%s:al" % name, name, quiet=True) is None
    ctx.get_interface("%s:hole" % name)
    ctx.get_part("%s:cube" % name)
    assert _failed(logged) == linted
