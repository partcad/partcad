#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How a surface is lit beyond its colour: specular, emission, IOR and transmission (docs/design/cmf.md).

Pinned here: where each is declared - a finish's 'specular', a colour's
'emission' and 'transmission' in its display's long form, a material's 'ior' and
'transmission' - how a part's own set is made of them (a colour it states is
drawn as that colour is, opaque unless the colour says how clear it is; a part
that states none is drawn as its material comes), what the CMF section carries
of them and how a reader that knows none of it still reads the rest, and how the
section's rules carry each with the component it belongs to.
"""

import os
import sys
import textwrap

import jsonschema
import pytest
import yaml

import partcad as pc
from partcad import cmf
from partcad import material as pc_material
from partcad.lint.all import get_partcad_schema

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import cmf_section  # noqa: E402
from cmf_section import NONE, CmfSet, Section  # noqa: E402

PACKAGE = """
colors:
  red: "#C91A09"
  smoke:
    display: {color: "#5A5A5A", transmission: 0.6}
  trans-red:
    display: {color: ":red", transmission: 0.8}
  led-green:
    display: {color: "#30FF40", emission: 2}
  glowing:
    display: {color: "#E0FFB0", emission: "#7CFF5A"}
  dark:
    display: {color: "#202020", emission: 0}
  unlit:
    display: {color: "#FFF4E0", emission: 0}
    ids: {gltf: Lamp}
  bulb:
    display: "#FFF4E0"
    ids: {gltf: Bulb}
  shade:
    display: ":unlit"
    ids: {gltf: Shade}
  also-smoke: ":smoke"
  clear-glass:
    display: {color: "#F4F8F8", transmission: 0.9}
materials:
  pc:
    full: Polycarbonate
    ior: 1.586
    transmission: 0.89
  abs:
    ior: 1.53
  glass:
    ior: 1.52
    transmission: 0.92
    color: ":clear-glass"
  frosted:
    ior: 1.52
    transmission: 0.5
    color: ":red"
  water:
    parameters:
      temperature: {type: float, default: 20, min: 0, max: 100}
    ior: "%round(1.3330 - 0.0001 * (temperature - 20), 4)%"
    transmission: 1
  wrong:
    ior: 0.5
finishes:
  lacquer:
    display: {roughness: 0.1, specular: 1}
  velvet:
    display: {roughness: 1, specular: 0}
parts:
  box:
    type: step
    path: box.step
"""


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "partcad.yaml").write_text(textwrap.dedent(PACKAGE))
    # Found, never read: nothing here builds geometry.
    (tmp_path / "box.step").write_text("ISO-10303-21;\nEND-ISO-10303-21;\n")
    return pc.Context(str(tmp_path))


def _find(ctx, kind, ref):
    return cmf.lookup(ctx, kind, ref, "//", quiet=True)


def _own(ctx, reference):
    """The set a part named 'reference' states itself."""
    declared, _drops = cmf.declared_set(ctx, ctx.get_part(reference))
    return declared


# --------------------------------------------------------------------------- #
# Where each is declared                                                      #
# --------------------------------------------------------------------------- #


def test_a_finish_says_how_strong_its_specular_reflection_is(ctx):
    velvet = _find(ctx, "finish", ":velvet")
    assert (velvet.roughness, velvet.metallic, velvet.specular) == (1.0, None, 0.0)
    assert velvet.info()["Display"] == "roughness 1, specular 0"


def test_a_colour_s_long_form_says_what_it_is_drawn_in(ctx):
    smoke = _find(ctx, "color", ":smoke")
    assert smoke.display_text == "#5A5A5A"
    assert cmf.display(ctx, smoke) == (0x5A, 0x5A, 0x5A, 1.0)
    assert smoke.transmission == 0.6
    assert smoke.info()["Display"] == "#5A5A5A, transmission 0.6"
    # And the long form may name another colour, as the short one may.
    assert cmf.display(ctx, _find(ctx, "color", ":trans-red")) == (0xC9, 0x1A, 0x09, 1.0)


def test_a_colour_glows_in_its_own_colour_or_in_another(ctx):
    assert cmf.look_of(ctx, _find(ctx, "color", ":led-green")) == {"emission": (0x30, 0xFF, 0x40, 2.0)}
    assert cmf.look_of(ctx, _find(ctx, "color", ":glowing")) == {"emission": (0x7C, 0xFF, 0x5A, 1.0)}
    # None at nought.
    assert cmf.look_of(ctx, _find(ctx, "color", ":dark")) == {}
    assert _find(ctx, "color", ":led-green").info()["Display"] == "#30FF40, emission 2"


def test_a_colour_whose_display_names_another_is_lit_as_that_one(ctx):
    assert cmf.look_of(ctx, _find(ctx, "color", ":also-smoke")) == {"transmission": 0.6}
    # What it says itself wins over what the other says.
    assert cmf.look_of(ctx, _find(ctx, "color", ":trans-red")) == {"transmission": 0.8}


def test_a_material_states_its_index_and_how_clear_it_comes(ctx):
    pc_ = _find(ctx, "material", ":pc")
    assert (pc_.ior, pc_.transmission) == (1.586, 0.89)
    assert pc_.info()["Ior"] == "1.586"
    assert pc_.info()["Transmission"] == "0.89"
    assert cmf.look_of(ctx, pc_) == {"ior": 1.586, "transmission": 0.89}
    assert cmf.look_of(ctx, _find(ctx, "material", ":abs")) == {"ior": 1.53}


def test_a_material_is_lit_as_the_colour_it_claims_and_lets_through_its_own_where_that_says_nothing(ctx):
    # The colour it claims says how clear it is: that is how it comes.
    assert cmf.look_of(ctx, _find(ctx, "material", ":glass")) == {"ior": 1.52, "transmission": 0.9}
    # The colour it claims says nothing of it: its own.
    assert cmf.look_of(ctx, _find(ctx, "material", ":frosted")) == {"ior": 1.52, "transmission": 0.5}


def test_a_material_s_index_may_be_computed(ctx):
    assert _find(ctx, "material", ":water").ior == 1.333
    assert _find(ctx, "material", ":water;temperature=80").ior == 1.327


def test_an_index_below_one_refuses_the_material(ctx):
    assert _find(ctx, "material", ":wrong") is None
    assert "has to be at least 1" in cmf.why_unresolved(ctx, "material", ":wrong", "//")


# --------------------------------------------------------------------------- #
# A part's own set                                                            #
# --------------------------------------------------------------------------- #


def test_a_part_that_states_no_colour_is_drawn_as_its_material_comes(ctx):
    own = _own(ctx, ":box;material=:pc")
    assert (own.color, own.ior, own.transmission) == (None, 1.586, 0.89)


def test_a_colour_a_part_states_is_a_pigment_and_hides_what_its_material_lets_through(ctx):
    own = _own(ctx, ":box;material=:pc,color=:red")
    assert own.color == "//:red"
    # Opaque: the colour says nothing of how clear it is. The index is still the material's.
    assert (own.transmission, own.ior) == (None, 1.586)


def test_a_clear_or_tinted_colour_says_how_clear_the_part_is(ctx):
    assert _own(ctx, ":box;material=:pc,color=:smoke").transmission == 0.6
    # Whatever it is made of.
    assert _own(ctx, ":box;color=:smoke").transmission == 0.6


def test_a_part_that_states_a_finish_takes_its_specular(ctx):
    own = _own(ctx, ":box;finish=:velvet")
    assert (own.roughness, own.specular) == (1.0, 0.0)


def test_a_part_in_a_glowing_colour_glows(ctx):
    assert _own(ctx, ":box;color=:led-green").emission == (0x30, 0xFF, 0x40, 2.0)


def test_what_is_said_reaches_the_summary_and_pc_info(ctx):
    own = _own(ctx, ":box;material=:pc,color=:led-green,finish=:lacquer")
    said = cmf.info_of(ctx, {"sets": [own.as_dict()]}, "//")["sets"][0]
    assert said["ior"] == 1.586
    assert said["specular"] == 1.0
    assert said["emission"] == {"color": "#30FF40", "strength": 2.0}
    assert "transmission" not in said


def test_an_assembly_is_keyed_on_how_its_items_are_lit_only_where_they_say_it(ctx):
    plain = cmf.key_of(ctx, ctx.get_part(":box;color=:red"))
    assert set(plain["color"]) == {"reference", "display", "manufacturable"}
    lit = cmf.key_of(ctx, ctx.get_part(":box;color=:led-green,material=:pc"))
    assert lit["color"]["emission"] == [0x30, 0xFF, 0x40, 2.0]
    assert lit["material"]["ior"] == 1.586


def test_the_ide_is_told_what_each_declaration_says(ctx):
    data = cmf.declaration_data(ctx, _find(ctx, "material", ":pc"))
    assert (data["ior"], data["transmission"]) == (1.586, 0.89)
    assert "Ior" not in data.get("facts", {})
    data = cmf.declaration_data(ctx, _find(ctx, "color", ":led-green"))
    assert data["emission"] == {"color": "#30FF40", "strength": 2.0}
    assert data["display"] == "#30FF40"
    assert cmf.declaration_data(ctx, _find(ctx, "finish", ":velvet"))["specular"] == 0.0


# --------------------------------------------------------------------------- #
# The section                                                                 #
# --------------------------------------------------------------------------- #

LIT = CmfSet(
    color="//:led",
    rgba=(48, 255, 64, 1.0),
    material="//:pc",
    finish="//:lacquer",
    roughness=0.1,
    specular=0.5,
    ior=1.586,
    transmission=0.6,
    emission=(48, 255, 64, 2.0),
    origin="declared",
)
PLAIN = CmfSet(color="//:red", rgba=(201, 26, 9, 1.0), origin="declared")


def test_a_section_carries_how_each_set_is_lit():
    section = Section([PLAIN, LIT], 0, faces=[0, 1])
    _brep, read = cmf_section.split(cmf_section.join(b"BREP", section))
    lit = read.sets[1]
    assert (lit.ior, lit.emission) == (1.586, (48, 255, 64, 2.0))
    assert lit.specular == pytest.approx(0.5, abs=1 / 255)
    assert lit.transmission == pytest.approx(0.6, abs=1 / 255)
    assert read.sets[0] == PLAIN


def test_a_section_that_says_none_of_it_is_written_as_before():
    data = cmf_section.encode(Section([PLAIN], 0))
    assert cmf_section.OPTICS_MAGIC not in data
    assert PLAIN.key() == (PLAIN.color, None, None, "declared", PLAIN.rgba, None, None, None)


def _without_optics(data: bytes) -> bytes:
    return data[: data.index(cmf_section.OPTICS_MAGIC)]


@pytest.mark.parametrize("textured", [False, True])
def test_a_reader_that_knows_none_of_it_reads_the_rest(textured):
    """An earlier reader stops before the trailer, and reads every set as it read it before."""
    lit = LIT
    if textured:
        lit = CmfSet(**{**{name: getattr(LIT, name) for name in CmfSet.__slots__}})
        lit.texture = cmf_section.Texture(b"\x89PNG\r\n\x1a\nfake", "grain.png")
    data = cmf_section.encode(Section([PLAIN, lit], 0, faces=[0, 1]))
    earlier = cmf_section.decode(_without_optics(data))
    assert [s.color for s in earlier.sets] == ["//:red", "//:led"]
    assert earlier.sets[1].ior is None
    assert (earlier.sets[1].texture is not None) == textured
    # The trailer comes after everything such a reader reads, the textures included.
    assert data.index(cmf_section.OPTICS_MAGIC) > (data.find(cmf_section.LOOKS_MAGIC) if textured else 0)


def test_a_colour_claiming_a_source_s_name_says_whether_it_glows(ctx):
    """A source's glow is its own unless the colour claiming its name says otherwise - nothing, at 0."""
    from partcad import cmf_conventions

    part = ctx.get_part("//:box")

    def converted(name):
        said = CmfSet(color=name, rgba=(255, 255, 255, 1.0), emission=(255, 200, 100, 3.0), origin="raw:gltf")
        return cmf_conventions.convert(ctx, part, Section([said], 0), None).own()

    off = converted("Lamp")
    assert (off.color, off.emission) == ("//:unlit", None)
    on = converted("Bulb")
    assert (on.color, on.emission) == ("//:bulb", (255, 200, 100, 3.0))
    # And so does one drawn as a colour that says it.
    shaded = converted("Shade")
    assert (shaded.color, shaded.emission) == ("//:shade", None)
    # What it says there is none of is none only to whoever asks for it.
    assert cmf.look_of(ctx, _find(ctx, "color", ":unlit")) == {}
    assert cmf.look_of(ctx, _find(ctx, "color", ":unlit"), said_none=True) == {"emission": None}


def test_a_face_takes_the_look_of_the_colour_it_takes():
    # A face of clear polycarbonate in a part painted red: red, and opaque.
    face = CmfSet(material="//:pc", ior=1.586, transmission=0.89)
    filled = face.filled_from(PLAIN)
    assert (filled.color, filled.transmission, filled.ior) == ("//:red", None, 1.586)


def test_a_face_that_takes_the_part_s_material_is_drawn_as_it_comes():
    own = CmfSet(material="//:pc", ior=1.586, transmission=0.89)
    assert CmfSet().filled_from(own).transmission == 0.89
    # A face of its own material keeps what that one lets through.
    opaque = CmfSet(material="//:abs", ior=1.53)
    assert opaque.filled_from(own).transmission is None


def test_each_value_goes_with_its_component():
    assert LIT.without(["color"]).emission is None
    assert LIT.without(["color"]).transmission is None
    assert LIT.without(["material"]).ior is None
    assert LIT.without(["material"]).transmission == LIT.transmission
    assert LIT.without(["finish"]).specular is None
    # A set naming no colour lets through what its material does, and loses it with the material.
    natural = CmfSet(material="//:pc", ior=1.586, transmission=0.89)
    assert natural.without(["material"]) == CmfSet()
    # And keeps it when a colour it never named is taken out of it.
    assert natural.without(["color"]) == natural
    assert Section([natural], 0).without(["color"]).sets == [natural]


def test_a_section_completed_by_a_glowing_part_glows_everywhere_it_is_not_coloured():
    completed = Section([CmfSet(material="//:abs")], NONE, solids=[0], faces=[NONE, NONE]).completed(LIT)
    assert completed.face_set(0).emission == LIT.emission
    assert completed.solid_set(0).ior is None  # its own material, which states no index here


# --------------------------------------------------------------------------- #
# The schema                                                                  #
# --------------------------------------------------------------------------- #


def test_the_schema_takes_them():
    document = yaml.safe_load(textwrap.dedent(PACKAGE))
    del document["materials"]["wrong"]  # Refused below, and found refused at run time above.
    jsonschema.validate(document, get_partcad_schema())


@pytest.mark.parametrize(
    "document",
    [
        {"finishes": {"x": {"display": {"specular": 1.5}}}},
        {"colors": {"x": {"display": {"color": "#fff", "transmission": 2}}}},
        {"colors": {"x": {"display": {"color": "#fff", "emission": -1}}}},
        # The long form names what it is drawn in or with.
        {"colors": {"x": {"display": {"transmission": 0.5}}}},
        {"materials": {"x": {"ior": 0.9}}},
        {"materials": {"x": {"transmission": 1.1}}},
    ],
)
def test_the_schema_refuses(document):
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(document, get_partcad_schema())


def test_a_material_s_new_numbers_are_held_to_the_schema_s_ranges():
    assert pc_material.NUMBERS["ior"] == {"minimum": 1}
    assert pc_material.NUMBERS["transmission"] == {"minimum": 0, "maximum": 1}


def test_pc_list_says_how_each_is_lit(ctx):
    from partcad_service_json_rpc.core import operations

    project = ctx.get_project("//")
    colors = operations._cmf_rows(ctx, project, "color")
    assert colors["led-green"].startswith("#30FF40 (emission #30FF40 2)")
    assert colors["smoke"].startswith("#5A5A5A (transmission 0.6)")
    assert colors["red"].strip() == "#C91A09"
    materials = operations._cmf_rows(ctx, project, "material")
    assert materials["pc"].startswith("- (ior 1.586, transmission 0.89)")
    assert materials["glass"].startswith("#F4F8F8 (ior 1.52, transmission 0.9)")
    assert operations._cmf_rows(ctx, project, "finish")["velvet"].startswith("roughness 1, specular 0")
