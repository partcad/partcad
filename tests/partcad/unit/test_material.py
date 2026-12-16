#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The 'material' objects a package catalogues.

A material is what a part is made of, not a part: it has no geometry, nothing
constructs it, and it exists so that the 'material' parameter of a part points
at something PartCAD can ask questions of instead of at a string only a
manufacturing provider could interpret.

The fixture package ('data/material') declares one of each shape the feature
has: a full declaration, one whose 'tags' is a single scalar, the short form,
and one that states no density - which is the case a mass calculation has to
refuse rather than guess at.
"""

import pytest

import partcad as pc
from partcad import material as pc_material
from partcad.project import OBJECT_KIND_SECTIONS, OBJECT_KINDS
from partcad.shape import Shape

DATA = "tests/partcad/unit/data/material"


@pytest.fixture
def ctx():
    return pc.Context(DATA)


@pytest.fixture
def root(ctx):
    return ctx.get_project(ctx.get_current_project_path())


#
# The object kind
#


def test_material_is_an_object_kind():
    assert "material" in OBJECT_KINDS
    assert OBJECT_KIND_SECTIONS["material"] == "materials"


def test_materials_are_enumerated_without_being_instantiated(root):
    assert sorted(root.object_names("material")) == ["abs", "mystery", "nylon", "pla"]
    assert root.object_count("material") == 4


def test_every_declared_material_is_instantiated_with_the_package(root):
    # 'init_materials' runs with the package, so they are all there before
    # anybody asks: a part that names one must not pay for a second pass.
    assert sorted(root.materials) == ["abs", "mystery", "nylon", "pla"]


def test_a_material_is_not_a_shape(root):
    # Deliberately not a Shape: there is nothing to tessellate, render, export
    # or measure about a substance.
    assert not isinstance(root.get_material("pla"), Shape)


#
# What a declaration says
#


def test_the_full_declaration_is_read(root):
    pla = root.get_material("pla")
    assert pla.name == "pla"
    assert pla.formal == "PLA"
    assert pla.full == "Polylactic Acid"
    assert pla.url == "https://en.wikipedia.org/wiki/Polylactic_acid"
    assert "thermoplastic" in pla.desc
    assert pla.tags == ["low-cost", "biodegradable"]


def test_the_description_has_no_trailing_newline(root):
    # A folded YAML scalar ends with one, and it reaches a generated README as
    # a line break inside a table cell.
    assert not root.get_material("pla").desc.endswith("\n")


def test_a_single_tag_may_be_written_as_a_scalar(root):
    assert root.get_material("abs").tags == ["heat-resistant"]


def test_the_short_form_is_the_full_name(root):
    nylon = root.get_material("nylon")
    assert nylon.full == "Nylon"
    # Not invented from the object's own name: the package never stated one.
    assert nylon.formal is None


def test_no_tags_is_an_empty_list_not_none(root):
    assert root.get_material("mystery").tags == []


#
# Density, and the mass that comes out of it
#


def test_density_is_in_kg_per_cubic_metre(root):
    """The one unit PartCAD has for a density: a datasheet's 1.32 g/cm^3 is 1320."""
    assert root.get_material("pla").density == pytest.approx(1320.0)
    assert root.get_material("abs").density == pytest.approx(1070.0)


def test_mass_is_volume_times_density_in_kilograms(root):
    """A litre of water weighs a kilogram; a cubic centimetre of PLA 1.32 grams.

    Pinned against numbers worked out by hand rather than against a constant,
    so that the exponent being the wrong way round is what fails.
    """
    water = pc_material.Material("water", "//", {"density": 1000.0})
    assert water.mass(1.0e6) == pytest.approx(1.0)
    assert root.get_material("pla").mass(1000.0) == pytest.approx(0.00132)


def test_a_material_with_no_density_reports_no_mass(root):
    # None rather than 0.0 or a guess: nothing downstream could tell an
    # invented mass apart from a stated one.
    mystery = root.get_material("mystery")
    assert mystery.density is None
    assert mystery.mass(1000.0) is None


#
# Getting one
#


def test_the_same_object_comes_back_every_time(root):
    assert root.get_material("pla") is root.get_material("pla")


def test_an_undeclared_material_is_none(root):
    assert root.get_material("unobtainium", quiet=True) is None


def test_the_context_resolves_a_material_reference(ctx):
    assert ctx.get_material(":pla").formal == "PLA"


def test_lookup_returns_the_package_and_the_material(ctx):
    project, mat = pc_material.lookup(ctx, "//:pla")
    assert project is not None
    assert mat.formal == "PLA"


def test_lookup_of_an_undeclared_material_names_the_package_it_looked_in(ctx):
    # The package resolved, the material did not: the caller can tell the two
    # apart, which is what makes the error message worth printing.
    project, mat = pc_material.lookup(ctx, "//:unobtainium", quiet=True)
    assert project is not None
    assert mat is None


def test_lookup_of_a_missing_package_returns_neither(ctx):
    project, mat = pc_material.lookup(ctx, "//nonesuch:pla", quiet=True)
    assert project is None
    assert mat is None


#
# What 'pc info' prints
#


def test_mu_is_the_coefficient_every_format_calls_that(root):
    """One number, three spellings: SDFormat's 'mu', URDF's 'mu1', MJCF's slide."""
    assert root.get_material("pla").mu == 0.35
    assert root.get_material("abs").mu is None


def test_what_a_material_lends_a_shape_is_stated_in_shape_terms(root):
    """So merging it into a shape's own physics is an update, not a translation."""
    from partcad import material as pc_material

    # The density as it was declared: a part's 'density' and a material's are
    # one unit, so lending one is a copy.
    assert pc_material.physics_of(root.get_material("pla")) == {
        "friction": 0.35,
        "density": pytest.approx(1320.0),
    }
    assert pc_material.physics_of(root.get_material("abs")) == {"density": pytest.approx(1070.0)}
    # A material that states nothing this table carries lends nothing, which is
    # different from lending a default: the simulator's own friction and the
    # export's own density are what is left.
    assert pc_material.physics_of(root.get_material("mystery")) == {}
    assert pc_material.physics_of(root.get_material("nylon")) == {}


def test_info_reports_the_density_in_kg_per_cubic_metre(root):
    info = root.get_material("pla").info()
    assert info["Formal"] == "PLA"
    assert info["Density"] == "1320 kg/m^3"


def test_info_omits_what_was_not_declared(root):
    info = root.get_material("mystery").info()
    assert "Density" not in info
    assert "Tags" not in info
    assert "Formal" not in info


def test_matches_finds_a_material_by_name_and_by_content(root):
    pla = root.get_material("pla")
    assert pla.matches("pla")
    assert pla.matches("Polylactic")
    assert not pla.matches("titanium")
    assert not pla.matches("")


#
# What a shape made of it reports
#
# 'properties.material' is a name, and a name is all the configuration 'pc info'
# prints beside this can show. These are about the other half: resolving that
# name so that the answer carries the density a mass came from, the friction a
# simulation used, and what the substance is good and bad at.
#


def _shape(package, properties=None):
    """A shape with nothing behind it but its configuration.

    'shape_info' builds the shape before reporting on it and there is no
    geometry here to build - what is under test is read from the configuration,
    which is where a material is recorded and where it is recorded before
    anything is built.
    """
    config = {"name": "bracket"}
    if properties is not None:
        config["properties"] = properties
    shape = Shape(package, config)

    async def nothing(_ctx=None):
        return None

    shape.get_wrapped = nothing
    return shape


def test_a_shape_reports_what_it_is_made_of(ctx, root):
    info = _shape(root.name, {"material": ":pla"}).shape_info(ctx)
    material = info["Material"]
    assert material["Formal"] == "PLA"
    assert material["Full"] == "Polylactic Acid"
    # The way 'pc info' on the material itself reports it.
    assert material["Density"] == "1320 kg/m^3"
    assert material["Mu"] == "0.35"
    assert material["Tags"] == "low-cost, biodegradable"


def test_a_shape_that_names_no_material_reports_none(ctx, root):
    # The ordinary case, and not a mistake: most parts say nothing.
    assert "Material" not in _shape(root.name, {"color": "#8899AA"}).shape_info(ctx)
    assert "Material" not in _shape(root.name).shape_info(ctx)


def test_a_material_nothing_answers_to_is_reported_as_it_was_written(ctx, root):
    # Not dropped: an unresolved reference is the most useful thing that can be
    # said about what this is made of, and the reason no mass came from it.
    info = _shape(root.name, {"material": "//nonesuch:unobtainium"}).shape_info(ctx)
    assert info["Material"]["Name"] == "//nonesuch:unobtainium"
    assert info["Material"]["Errors"]


def test_the_reference_is_resolved_against_the_package_that_wrote_it(ctx, root):
    # ':pla' means "in my own package", and whose package that is is a fact
    # about the shape rather than about the string.
    assert _shape(root.name, {"material": ":pla"}).get_material(ctx).name == "pla"
    assert _shape(root.name, {"material": "//:abs"}).get_material(ctx).name == "abs"


def test_the_material_reference_is_what_the_shape_wrote(root):
    assert _shape(root.name, {"material": ":pla"}).material_reference() == ":pla"
    assert _shape(root.name, {"material": ""}).material_reference() is None
    assert _shape(root.name, {"color": "#8899AA"}).material_reference() is None
    assert _shape(root.name).material_reference() is None


def test_resolving_a_material_needs_a_context_and_a_reference(ctx, root):
    # No context to look it up in, and nothing to look up: both are None rather
    # than an error, because both are ordinary.
    assert _shape(root.name, {"material": ":pla"}).get_material(None) is None
    assert _shape(root.name).get_material(ctx) is None


#
# What a reader is told a material is called
#


def test_a_material_is_named_to_a_reader_by_its_full_name_then_its_formal_one_then_its_own(root):
    """M8: one name for a drawing's title block and a result's legend - not the key it is declared under."""
    named = {name: pc_material.name_of(root.materials[name]) for name in ("pla", "abs", "nylon", "mystery")}
    assert named == {
        "pla": "Polylactic Acid",
        "abs": "Acrylonitrile Butadiene Styrene",
        "nylon": "Nylon",
        "mystery": "mystery",
    }
    assert pc_material.name_of(None) is None
    formal_only = type("M", (), {"full": None, "formal": "AlMg3", "name": "almg3"})()
    assert pc_material.name_of(formal_only) == "AlMg3"


def test_the_title_block_and_the_legend_ask_one_function(ctx, root):
    """M8: 'Shape.material_name' is what both print; where nothing answers, the reference as written."""
    from types import SimpleNamespace

    found = root.materials["pla"]
    made_of = SimpleNamespace(
        project_name="//", name="bracket", material_reference=lambda: "//:pla", get_material=lambda ctx: found
    )
    assert Shape.material_name(made_of, ctx) == "Polylactic Acid"
    lost = SimpleNamespace(
        project_name="//", name="bracket", material_reference=lambda: "//std:aluminium", get_material=lambda ctx: None
    )
    assert Shape.material_name(lost, ctx) == "aluminium"
    # The legend's row is built from the same answer (operations._limit_row).
    import inspect

    from partcad_service_json_rpc.core import operations

    assert "shape.material_name(ctx)" in inspect.getsource(operations._limit_row)
