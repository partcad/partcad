#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a shape's physics resolves to, and how 'partcad.physics' knows.

One order for every value, the same for 'pc info', for an export and for the
IDE: what the part states, else what its material lends, else what its solid
comes to at that density. These are about that order and about the account of
it - the 'source' every value is reported with - against measurements written
out by hand, so nothing here needs a sandbox. The material fixture package is
the one 'test_material.py' reads: PLA at 1320 kg/m^3 with a mu of 0.35, ABS at
1070 with none, and a material that states no density at all.

What OCCT measures, and how the helper adds bodies up, is
'test_mass_properties.py'; a package exported end to end is
'test_export_urdf_mass.py'.
"""

import asyncio

import pytest

import partcad as pc
from partcad import physics

DATA = "tests/partcad/unit/data/material"

# What a 10 x 20 x 30 mm box measures as it is built.
BOX = {
    "volume": 6000.0,
    "centroid": [5.0, 10.0, 15.0],
    "unitInertia": [[650000.0, 0.0, 0.0], [0.0, 500000.0, 0.0], [0.0, 0.0, 250000.0]],
    "solids": 1,
}
# 6000 mm^3 is 6e-6 m^3.
VOLUME_M3 = 6e-6


@pytest.fixture
def ctx():
    return pc.Context(DATA)


@pytest.fixture
def root(ctx):
    return ctx.get_project(ctx.get_current_project_path())


#
# The order
#


def test_a_material_s_density_weighs_the_solid(root):
    resolved, sources = physics.resolve(None, root.get_material("pla"), "//:pla", BOX)

    assert resolved["density"] == pytest.approx(1320.0)
    assert resolved["mass"] == pytest.approx(1320.0 * VOLUME_M3)
    assert resolved["centerOfMass"] == pytest.approx([5.0, 10.0, 15.0])
    assert resolved["inertia"]["izz"] == pytest.approx(1320.0 * 250000.0 * 1e-15)
    assert resolved["friction"] == pytest.approx(0.35)
    assert sources["density"] == "the material //:pla"
    assert sources["friction"] == "the material //:pla"
    assert sources["mass"] == "derived: 6000 mm^3 at 1320 kg/m^3"
    assert sources["centerOfMass"] == "derived: the centroid of the solid"
    assert sources["inertia"] == "derived: the solid at 1320 kg/m^3"


def test_what_the_part_states_beats_what_its_material_lends(root):
    stated = {"density": 1500.0, "friction": 0.9}
    resolved, sources = physics.resolve(stated, root.get_material("pla"), "//:pla", BOX)

    assert resolved["density"] == 1500.0
    assert resolved["friction"] == 0.9
    assert resolved["mass"] == pytest.approx(1500.0 * VOLUME_M3)
    assert sources["density"] == sources["friction"] == "stated"


def test_a_stated_mass_beats_the_density_and_scales_the_solid_s_inertia(root):
    """A part weighed on the bench still turns the way its shape says it does."""
    resolved, sources = physics.resolve({"mass": 0.5}, root.get_material("pla"), "//:pla", BOX)

    assert resolved["mass"] == 0.5
    assert sources["mass"] == "stated"
    # The inertia of the box at whatever density makes it weigh 0.5 kg.
    assert resolved["inertia"]["izz"] == pytest.approx(0.5 / VOLUME_M3 * 250000.0 * 1e-15)
    assert sources["inertia"] == "derived: the solid, scaled to the stated mass"


def test_a_stated_inertia_and_centre_are_kept_as_stated(root):
    stated = {"centerOfMass": [0.0, 0.0, 0.0], "inertia": {"ixx": 1.0}, "inertiaOrientation": [0.0, 0.0, 90.0]}
    resolved, sources = physics.resolve(stated, root.get_material("pla"), "//:pla", BOX)

    assert resolved["centerOfMass"] == [0.0, 0.0, 0.0]
    assert resolved["inertia"] == {"ixx": 1.0}
    assert resolved["inertiaOrientation"] == [0.0, 0.0, 90.0]
    assert sources["inertia"] == sources["centerOfMass"] == "stated"
    # The mass is still the material's: stating one value is not stating them all.
    assert sources["mass"].startswith("derived")


def test_no_density_is_no_mass_rather_than_an_invented_one(root):
    """'pc info' says it does not know. The centre of a homogeneous solid is still known."""
    for material in (None, root.get_material("mystery")):
        resolved, sources = physics.resolve(None, material, "//:mystery", BOX)
        assert "mass" not in resolved
        assert "inertia" not in resolved
        assert "density" not in resolved
        assert resolved["centerOfMass"] == pytest.approx([5.0, 10.0, 15.0])


def test_an_export_weighs_a_part_that_says_nothing_at_its_fallback(root):
    resolved, sources = physics.resolve(None, None, None, BOX, (2700.0, "the export default"))

    assert resolved["mass"] == pytest.approx(2700.0 * VOLUME_M3)
    assert sources["density"] == "the export default"
    # And a part that is made of something is weighed as that, fallback or not.
    resolved, _sources = physics.resolve(None, root.get_material("abs"), "//:abs", BOX, (2700.0, "x"))
    assert resolved["density"] == pytest.approx(1070.0)


def test_the_export_s_density_parameter_is_the_fallback_and_aluminium_is_the_default():
    value, source = physics.export_fallback({})
    assert value == physics.DEFAULT_EXPORT_DENSITY == 2700.0
    assert "default" in source
    assert physics.export_fallback({"density": 1000.0}) == (1000.0, "the export's 'density' parameter")
    # One that weighs nothing is no fallback.
    assert physics.export_fallback({"density": 0})[0] == 2700.0


def test_a_stated_density_that_weighs_nothing_is_passed_over(root):
    resolved, sources = physics.resolve({"density": -5.0}, root.get_material("pla"), "//:pla", BOX)

    assert resolved["density"] == pytest.approx(1320.0)
    assert sources["density"] == "the material //:pla"


def test_a_shape_that_encloses_nothing_gets_only_what_is_stated_and_lent(root):
    shell = {"volume": None, "solids": 0}
    resolved, _sources = physics.resolve({"mass": 1.0}, root.get_material("pla"), "//:pla", shell)

    assert resolved == {"mass": 1.0, "friction": 0.35, "density": pytest.approx(1320.0)}


#
# What an export is handed
#


def _leaf(name, material=None, physics_=None, volume=True, location=None, source=None):
    """A part's envelope as a tree carries it; 'source' is the CMF summary recorded with its geometry."""
    properties = {}
    if material:
        properties["material"] = material
    if physics_:
        properties["physics"] = physics_
    node = {"name": name, "label": name.rsplit(":", 1)[-1], "brep": "AAAA"}
    if properties:
        node["properties"] = properties
    if volume:
        node["metadata"] = {"measurements": dict(BOX)}
    if source is not None:
        node.setdefault("metadata", {})["cmf"] = source
    if location:
        node["location"] = location
    return node


def _made_of(*materials, unspecified=None, solids=1):
    """The CMF summary of a part whose source makes 'solids' solids of each of 'materials' (None for nothing)."""
    sets = [{"material": material, "faces": 6 * solids, "solids": solids} for material in materials if material]
    # A colour said of its faces alone says nothing of what any solid is made of.
    sets.append({"color": "//builtin/color:rgba;color=FF0000FF", "faces": 6, "solids": 0})
    found = {"sets": sets, "unspecified": {}}
    if unspecified:
        found["unspecified"]["material"] = unspecified
    return found


def test_an_export_is_handed_every_shape_resolved_by_its_own_name(ctx, root):
    pla, plain = "%s:pla_part" % root.name, "%s:plain" % root.name
    request = {
        "wrapped": {"name": "%s:rig" % root.name, "assembly": [_leaf(pla, ":pla"), _leaf(plain)]},
        "properties": True,
    }

    facts = physics.physics_by_shape(ctx, request, physics.export_fallback(request))

    assert facts[pla]["mass"] == pytest.approx(1320.0 * VOLUME_M3)
    assert facts[pla]["friction"] == pytest.approx(0.35)
    # No properties at all, and still weighed: at the export's fallback.
    assert facts[plain]["mass"] == pytest.approx(2700.0 * VOLUME_M3)
    assert facts[plain]["density"] == 2700.0
    # The assembly states nothing and is made of nothing: what it weighs is
    # the exporter's to add up, for the bodies it makes of it.
    assert "%s:rig" % root.name not in facts


@pytest.mark.parametrize("cached", [False, True])
def test_a_part_and_an_assembly_that_share_a_name_are_resolved_apart(ctx, root, cached):
    """The assembly 'nut' holding the part 'nut': one full name, two shapes.

    Keyed by the full name alone, the part's entry took the assembly's place -
    it is walked after it - and the export was handed the part's mass for the
    whole assembly, and nothing of what the assembly's own material lends.
    """
    nut, rod = "%s:nut" % root.name, "%s:rod" % root.name
    assembly = {
        "name": nut,
        "label": "nut",
        "kind": "assembly",
        "properties": {"material": ":pla"},
        "assembly": [_leaf(nut), _leaf(rod)],
    }
    request = {"wrapped": assembly, "properties": True}

    fallback = physics.export_fallback(request)
    if cached:
        facts = asyncio.run(physics.physics_by_shape_async(ctx, request, fallback))
    else:
        facts = physics.physics_by_shape(ctx, request, fallback)

    # The part, under the name every reader looks a part up by, weighed at the
    # export's fallback: it is made of nothing.
    assert facts[nut]["mass"] == pytest.approx(2700.0 * VOLUME_M3)
    # The assembly, under its kind and name, with what its material lends and
    # no mass: that is the exporter's to add up from the parts.
    own = facts["assembly:" + nut]
    assert own["friction"] == pytest.approx(0.35)
    assert own["density"] == pytest.approx(1320.0)
    assert "mass" not in own
    # Which is the key the export wrapper reads it back under.
    assert physics.kinematics.properties_key(assembly) == "assembly:" + nut


#
# What an assembly weighs
#


def _tree(*children, physics_=None):
    node = {"name": "//p:rig", "label": "rig", "assembly": list(children)}
    if physics_:
        node["properties"] = {"physics": physics_}
    return node


def test_an_assembly_weighs_what_its_parts_add_up_to(ctx, root):
    pla = "%s:a" % root.name
    tree = _tree(_leaf(pla, ":pla"), _leaf(pla, ":pla", location=[[100.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]))

    resolved, sources, volume, parts, unweighed = asyncio.run(physics._tree_async(tree, physics._Materials(ctx)))

    mass = 1320.0 * VOLUME_M3
    assert resolved["mass"] == pytest.approx(2 * mass)
    assert resolved["centerOfMass"] == pytest.approx([55.0, 10.0, 15.0])
    # Each box's own Iyy, plus its mass at 50 mm from the combined centre.
    own_iyy = 1320.0 * 500000.0 * 1e-15
    assert resolved["inertia"]["iyy"] == pytest.approx(2 * (own_iyy + mass * 0.05**2))
    assert volume == pytest.approx(12000.0)
    assert (parts, unweighed) == (2, [])
    assert sources["mass"] == "the sum of 2 parts"


def test_a_part_with_no_mass_is_left_out_of_a_total_and_named(ctx, root):
    pla, vague = "%s:a" % root.name, "%s:vague" % root.name
    tree = _tree(_leaf(pla, ":pla"), _leaf(vague, ":mystery"))

    resolved, _sources, _volume, parts, unweighed = asyncio.run(physics._tree_async(tree, physics._Materials(ctx)))

    assert resolved["mass"] == pytest.approx(1320.0 * VOLUME_M3)
    assert parts == 2
    assert unweighed == [vague]


def test_an_assembly_that_states_its_mass_is_taken_at_its_word(ctx, root):
    pla = "%s:a" % root.name
    tree = _tree(
        _leaf(pla, ":pla"),
        _leaf(pla, ":pla", location=[[100.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]),
        physics_={"mass": 1.0},
    )

    resolved, sources, _volume, _parts, unweighed = asyncio.run(physics._tree_async(tree, physics._Materials(ctx)))

    assert resolved["mass"] == 1.0
    assert sources["mass"] == "stated"
    # Spread the way its parts say, at the weight it says.
    assert resolved["centerOfMass"] == pytest.approx([55.0, 10.0, 15.0])
    assert unweighed == []


def test_a_stated_mass_with_an_empty_inertia_keeps_the_derived_tensor(ctx, root):
    """'inertia: {}' states nothing, so the combined tensor, scaled, stands."""
    pla = "%s:a" % root.name
    parts = (_leaf(pla, ":pla"), _leaf(pla, ":pla", location=[[100.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]))
    plain, _s, _v, _p, _u = asyncio.run(
        physics._tree_async(_tree(*parts, physics_={"mass": 1.0}), physics._Materials(ctx))
    )
    empty, sources, _v, _p, _u = asyncio.run(
        physics._tree_async(_tree(*parts, physics_={"mass": 1.0, "inertia": {}}), physics._Materials(ctx))
    )

    assert empty["inertia"] == pytest.approx(plain["inertia"])
    assert empty["inertia"]
    assert sources["inertia"] == "combined from its parts, scaled to the stated mass"


def test_a_stated_orientation_with_no_tensor_is_not_set_beside_the_derived_one(ctx, root):
    """'with_mass()' has already turned the derived tensor; turning it again would be wrong."""
    pla = "%s:a" % root.name
    parts = (_leaf(pla, ":pla"), _leaf(pla, ":pla", location=[[100.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]))
    plain, _s, _v, _p, _u = asyncio.run(
        physics._tree_async(_tree(*parts, physics_={"mass": 1.0}), physics._Materials(ctx))
    )
    oriented, _s, _v, _p, _u = asyncio.run(
        physics._tree_async(
            _tree(*parts, physics_={"mass": 1.0, "inertiaOrientation": [0.0, 0.0, 90.0]}), physics._Materials(ctx)
        )
    )

    assert "inertiaOrientation" not in oriented
    assert oriented["inertia"] == pytest.approx(plain["inertia"])


def test_a_stated_tensor_replaces_the_derived_one(ctx, root):
    pla = "%s:a" % root.name
    stated = {"mass": 1.0, "inertia": {"ixx": 1.0, "iyy": 2.0, "izz": 3.0}, "inertiaOrientation": [0.0, 0.0, 90.0]}
    tree = _tree(
        _leaf(pla, ":pla"), _leaf(pla, ":pla", location=[[100.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]), physics_=stated
    )

    resolved, sources, _v, _p, _u = asyncio.run(physics._tree_async(tree, physics._Materials(ctx)))

    assert resolved["inertia"] == stated["inertia"]
    assert resolved["inertiaOrientation"] == stated["inertiaOrientation"]
    assert sources["inertia"] == sources["inertiaOrientation"] == "stated"


#
# What a part's source makes it of
#


def test_a_part_s_source_material_is_the_one_every_solid_is_made_of():
    assert physics.source_material(_made_of("//pkg:pla")) == ("//pkg:pla", None)
    assert physics.source_material(_made_of("//pkg:pla", solids=3)) == ("//pkg:pla", None)
    # A section that addresses no solid one by one says it of all of them.
    whole = {"sets": [{"material": "//pkg:pla", "faces": "all", "solids": "all"}], "unspecified": {}}
    assert physics.source_material(whole) == ("//pkg:pla", None)


def test_a_source_that_says_nothing_of_what_a_part_is_made_of_names_no_material():
    assert physics.source_material(None) == (None, None)
    assert physics.source_material({"sets": [], "unspecified": {"material": "all"}}) == (None, None)
    assert physics.source_material(_made_of(unspecified=1)) == (None, None)
    # A material said of faces alone is not what a solid is made of.
    faces_only = {"sets": [{"material": "//pkg:pla", "faces": 6, "solids": 0}], "unspecified": {"material": 1}}
    assert physics.source_material(faces_only) == (None, None)


def test_a_source_of_several_materials_or_of_one_for_some_solids_is_not_weighed_and_says_why():
    material, why = physics.source_material(_made_of("//pkg:pla", "//pkg:abs"))
    assert material is None
    assert why == "its source makes its solids of 2 materials (//pkg:pla, //pkg:abs), and a part is weighed at one"
    material, why = physics.source_material(_made_of("//pkg:pla", unspecified=2))
    assert material is None
    assert why == "its source says some of its solids are //pkg:pla and not what the rest are"
    assert physics._no_mass_reason(None, None, None, why) == (
        "not known: the part names no material, and its source says some of its solids are //pkg:pla and not what "
        "the rest are"
    )


def test_a_part_that_names_no_material_is_weighed_at_the_one_its_source_makes_it_of(ctx, root):
    pla = "%s:pla" % root.name
    part = "%s:printed" % root.name
    request = {"wrapped": _leaf(part, source=_made_of(pla)), "properties": True}

    facts = physics.physics_by_shape(ctx, request, physics.export_fallback(request))

    # PLA's density and its mu, not the export's fallback of 2700 kg/m^3.
    assert facts[part]["mass"] == pytest.approx(1320.0 * VOLUME_M3)
    assert facts[part]["friction"] == pytest.approx(0.35)

    resolved, sources, _volume, parts, unweighed = asyncio.run(
        physics._tree_async(_tree(_leaf(part, source=_made_of(pla))), physics._Materials(ctx))
    )
    assert resolved["mass"] == pytest.approx(1320.0 * VOLUME_M3) and (parts, unweighed) == (1, [])
    stated, material, name, _measurements, _finish, origin = physics._node_inputs(
        _leaf(part, source=_made_of(pla)), physics._Materials(ctx)
    )
    assert (material.name, name, origin) == ("pla", pla, physics.FROM_SOURCE)
    _physics, said = physics._declared(stated, material, name, None, None, origin)
    assert said["density"] == "the material %s, which its source makes every solid of" % pla


def test_what_a_part_declares_it_is_made_of_beats_what_its_source_says(ctx, root):
    part = "%s:printed" % root.name
    leaf = _leaf(part, ":abs", source=_made_of("%s:pla" % root.name))

    resolved, sources = physics._of_node(leaf, physics._Materials(ctx))

    assert resolved["density"] == pytest.approx(1070.0)
    assert sources["density"] == "the material %s:abs" % root.name


def test_a_part_of_several_materials_is_weighed_as_one_of_none(ctx, root):
    part = "%s:mixed" % root.name
    leaf = _leaf(part, source=_made_of("%s:pla" % root.name, "%s:abs" % root.name))

    resolved, _sources = physics._of_node(leaf, physics._Materials(ctx))

    assert "mass" not in resolved and "density" not in resolved


def test_a_part_whose_material_is_not_found_is_told_so():
    assert physics._no_mass_reason(None, None, ":alumnium") == (
        "not known: the material :alumnium the part names is not found"
    )
    assert physics._no_mass_reason(None, None, None) == "not known: the part states no density and names no material"
    assert (
        physics._no_mass_reason(object(), "//pkg:pla", ":pla") == "not known: the material //pkg:pla states no density"
    )


def test_what_pc_info_reports_carries_a_unit_and_a_source_for_every_value(root):
    resolved, sources = physics.resolve(None, root.get_material("pla"), "//:pla", BOX)
    report = physics._report(resolved, sources, BOX["volume"], "measured")

    assert set(report) == {"volume", "density", "mass", "centerOfMass", "inertia"}
    assert report["mass"] == {
        "value": pytest.approx(0.00792),
        "unit": "kg",
        "source": "derived: 6000 mm^3 at 1320 kg/m^3",
    }
    assert report["volume"]["source"] == "measured"
    assert report["inertia"]["unit"] == "kg*m^2, about centerOfMass"


def test_noise_where_the_answer_is_nought_is_shown_as_nought():
    """A cube's centre at 1e-17 mm is the arithmetic's, not the cube's."""
    report = physics._report(
        {"centerOfMass": [1.2e-17, 0.0, 10.0], "inertia": {"ixx": 7.2e-6, "ixy": -9.6e-25}},
        {},
        None,
        "measured",
    )
    assert report["centerOfMass"]["value"] == [0.0, 0.0, 10.0]
    assert report["inertia"]["value"]["ixy"] == 0.0


#
# A part a part type builds, weighed by what its source makes it of
#

MADE_OF = """
from build123d import Box, Compound, Pos

if __name__ == "__partcad_part__":
    two = Compound([Box(10, 10, 10), Pos(20, 0, 0) * Box(10, 10, 10)])
    made_of = request["config"].get("madeOf") or [":pla", ":pla"]
    output = {"shape": two.wrapped, "cmf": {"solids": [{"material": m} for m in made_of]}}
"""


def _made_of_package(tmp_path):
    import yaml

    root = tmp_path / "pkg"
    root.mkdir()
    config = {
        "name": "//src",
        "materials": {"pla": {"density": 1320, "mu": 0.35}, "abs": {"density": 1070}},
        "partTypes": {"made": {"kind": "wrapper", "path": "made.py"}},
        "parts": {
            "printed": {"type": ":made"},
            "mixed": {"type": ":made", "madeOf": [":pla", ":abs"]},
            "declared": {"type": ":made", "parameters": {"material": {"type": "string", "default": ":abs"}}},
        },
    }
    (root / "partcad.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
    (root / "made.py").write_text(MADE_OF)
    return pc.Context(str(root))


def test_a_part_type_s_part_is_weighed_by_the_material_its_script_makes_every_solid_of(tmp_path):
    """What 'pc info' says such a part weighs: its two 1000 mm^3 solids, at PLA's density."""
    pytest.importorskip("build123d")
    ctx = _made_of_package(tmp_path)

    report = asyncio.run(physics.mass_properties_async(ctx, ctx.get_part("//src:printed")))

    assert report["volume"]["value"] == pytest.approx(2000.0)
    assert report["mass"]["value"] == pytest.approx(1320.0 * 2e-6)
    assert report["density"]["source"] == "the material //src:pla, which its source makes every solid of"
    # The rest of what the material lends comes with it.
    physics_, sources, unknown = asyncio.run(physics.resolved_async(ctx, ctx.get_part("//src:printed")))
    assert physics_["friction"] == pytest.approx(0.35) and unknown is None

    # Its 'material' parameter is what a part declares itself made of, and wins.
    declared = asyncio.run(physics.mass_properties_async(ctx, ctx.get_part("//src:declared")))
    assert declared["mass"]["value"] == pytest.approx(1070.0 * 2e-6)
    assert declared["density"]["source"] == "the material //src:abs"

    # Two materials: not weighed, and 'pc info' says why.
    mixed = asyncio.run(physics.mass_properties_async(ctx, ctx.get_part("//src:mixed")))
    assert mixed["mass"]["value"] is None
    assert mixed["mass"]["source"] == (
        "not known: the part names no material, and its source makes its solids of 2 materials (//src:pla, "
        "//src:abs), and a part is weighed at one"
    )
    amounts = asyncio.run(physics.amounts_async(ctx, ctx.get_part("//src:mixed")))
    assert amounts["mass"] is None and amounts["unknown"].startswith("the part names no material")
