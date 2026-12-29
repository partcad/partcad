#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which friction a part grips with, and face by face, by its materials and finishes.

A material lists how a surface of it grips in each finish it can be given,
along its lay and across it ('Material.friction'); a finish says where its lay
runs on a face, as its 'direction' parameter. A part as a whole grips with the
lower of its material's figures for its own finish, and each face with its own
where an export asks for a friction per face (see 'partcad.face_friction'). The
parts here are envelopes written out by hand -- a payload that is a stand-in
BREP followed by a real CMF section -- so nothing is built and no sandbox is
started.
"""

import asyncio
import os
import sys

import pytest

import partcad as pc
from partcad import cmf, face_friction
from partcad import material as pc_material
from partcad import physics, shape_envelope
from partcad.shape import Shape

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import cmf_section  # noqa: E402

PACKAGE = """
name: //fric
materials:
  pine:
    density: 500
    mu: 0.3
    friction:
      ":planed": {along: 0.17, across: 0.20}
      ":sawn": {along: 0.23, across: 0.30}
      ":crosscut": {along: 0.30, across: 0.30}
      ":sanded": {along: 0.17, across: 0.20}
      ":sanded;grit=220": {along: 0.15, across: 0.18}
      ":brushed": {along: 0.20, across: 0.40}
      ":nowhere": {along: 1.0, across: 1.0}
  oak:
    density: 700
    mu: 0.4
finishes:
  planed:
    parameters:
      direction:
        type: float
        default: 0
  sawn:
    parameters:
      direction:
        type: float
        default: 0
  crosscut:
    desc: End grain.
  sanded:
    parameters:
      grit:
        type: int
        default: 120
      direction:
        type: float
        default: 0
  brushed:
    desc: A finish with a lay and no direction parameter to say where it runs.
  glossy:
    display:
      roughness: 0.1
"""

PINE, OAK = "//fric:pine", "//fric:oak"
PLANED90, SAWN90, CROSSCUT = "//fric:planed;direction=90", "//fric:sawn;direction=90", "//fric:crosscut"
GLOSSY, BRUSHED = "//fric:glossy", "//fric:brushed"

BOX = {
    "volume": 6000.0,
    "centroid": [5.0, 10.0, 15.0],
    "unitInertia": [[650000.0, 0.0, 0.0], [0.0, 500000.0, 0.0], [0.0, 0.0, 250000.0]],
    "solids": 1,
}


@pytest.fixture
def ctx(tmp_path):
    root = tmp_path / "fric"
    root.mkdir()
    (root / "partcad.yaml").write_text(PACKAGE, encoding="utf-8")
    return pc.Context(str(root))


def board(faces=None, own=None, stated=None, name="//fric:board", material=PINE):
    """A part made of 'material', in the finish 'own' as a whole and, face by face, the (material, finish) in 'faces'."""
    section = cmf_section.Section()
    section.default = section.index_of(cmf_section.CmfSet(material=material, finish=own))
    if faces:
        section.faces = []
        for face in faces:
            if face is None:
                section.faces.append(cmf_section.NONE)
                continue
            face_material, finish = face if isinstance(face, tuple) else (material, face)
            section.faces.append(section.index_of(cmf_section.CmfSet(material=face_material, finish=finish)))
    properties = {"material": ":" + material.rsplit(":", 1)[-1]}
    if stated:
        properties["physics"] = stated
    return {
        "name": name,
        "label": name.rsplit(":", 1)[-1],
        shape_envelope.KEY_BREP: shape_envelope.brep_compressed(cmf_section.join(b"BREP", section)),
        shape_envelope.KEY_PROPERTIES: properties,
        shape_envelope.KEY_METADATA: {
            shape_envelope.METADATA_MEASUREMENTS: dict(BOX),
            shape_envelope.METADATA_CMF: section.summary(),
        },
    }


def exported(ctx, node, by_face, by_direction=False):
    request = {"wrapped": {"name": "//fric:desk", "assembly": [node]}, "properties": True}
    facts = asyncio.run(
        physics.physics_by_shape_async(
            ctx, request, physics.export_fallback(request), by_face=by_face, by_direction=by_direction
        )
    )
    return facts[node["name"]]


#
# What a material lists
#


def test_a_material_lists_how_it_grips_in_each_finish(ctx):
    pine = cmf.lookup(ctx, "material", PINE)

    assert (":planed", 0.17, 0.20) in pine.friction
    assert (":sanded;grit=220", 0.15, 0.18) in pine.friction
    assert ":sawn: 0.23 along, 0.3 across" in pine.material_info()["Friction"]


def test_a_material_that_lists_nothing_has_no_table(ctx):
    assert cmf.lookup(ctx, "material", OAK).friction == []


def test_an_entry_that_is_not_two_coefficients_is_a_problem():
    problems = pc_material.number_problems(
        {"friction": {":planed": {"along": 0.17, "across": "rough"}, ":sawn": 0.2, ":ok": {"along": 0, "across": 0}}}
    )

    assert problems == [
        "its 'friction' of ':planed' says 'rough' across, which is not a coefficient of at least 0",
        "its 'friction' of ':sawn' is 0.2, which is not 'along' and 'across'",
    ]


#
# Matching a surface to an entry
#


def test_a_surface_gets_its_material_s_figures_for_its_finish_and_the_lay_its_finish_says(ctx):
    found = face_friction.Surfaces(ctx).friction(PINE, PLANED90)

    assert (found.along, found.across, found.direction) == (0.17, 0.20, 90.0)
    assert found.lower == 0.17
    assert found.directed
    assert found.entry(True) == [0.17, 0.20, 90.0]
    assert found.entry(False) == [0.17, 0.17, None]


def test_the_entry_naming_the_most_of_the_finish_s_values_wins(ctx):
    surfaces = face_friction.Surfaces(ctx)

    fine = surfaces.friction(PINE, "//fric:sanded;grit=220")
    default = surfaces.friction(PINE, "//fric:sanded")
    coarse = surfaces.friction(PINE, "//fric:sanded;grit=80")

    assert (fine.along, fine.across) == (0.15, 0.18)
    # A value the finish was not given is its default, which no entry names.
    assert (default.along, default.across) == (0.17, 0.20)
    assert (coarse.along, coarse.across) == (0.17, 0.20)


def test_a_finish_with_no_direction_has_no_lay_and_grips_with_its_lower_figure_every_way(ctx):
    found = face_friction.Surfaces(ctx).friction(PINE, BRUSHED)

    assert found.direction is None
    assert not found.directed
    assert found.entry(True) == [0.20, 0.20, None]


def test_a_pair_nobody_lists_says_nothing(ctx):
    surfaces = face_friction.Surfaces(ctx)

    assert surfaces.friction(PINE, GLOSSY) is None
    assert surfaces.friction(OAK, PLANED90) is None
    assert surfaces.friction(PINE, None) is None


#
# One friction for the whole part
#


def test_a_part_finished_as_a_whole_grips_with_the_lower_of_its_material_s_figures_for_it(ctx):
    facts = exported(ctx, board(own=PLANED90), by_face=False)

    assert facts["friction"] == pytest.approx(0.17)


def test_where_the_one_friction_came_from_says_the_material_the_finish_and_both_figures(ctx):
    tree = board(faces=[PLANED90, CROSSCUT], own=PLANED90)
    parts = physics.friction_disagreements(ctx, tree)

    _friction, source, _found = parts["//fric:board"]
    assert source == "the material %s in the finish %s, the lower of 0.17 along and 0.2 across" % (PINE, PLANED90)


def test_what_a_part_states_beats_its_finish(ctx):
    resolved, sources = physics.resolve(
        {"friction": 0.9}, cmf.lookup(ctx, "material", PINE), PINE, BOX, finish=(0.17, "the finish")
    )

    assert resolved["friction"] == 0.9
    assert sources["friction"] == physics.STATED


def test_a_part_finished_only_face_by_face_grips_with_its_material_as_a_whole(ctx):
    facts = exported(ctx, board(faces=[PLANED90, PLANED90, CROSSCUT]), by_face=False)

    assert facts["friction"] == pytest.approx(0.3)
    assert face_friction.KEY not in facts


def test_a_finish_its_material_lists_nothing_for_leaves_the_material_s_mu(ctx):
    assert exported(ctx, board(own=GLOSSY), by_face=False)["friction"] == pytest.approx(0.3)


#
# A friction per face
#


def test_an_export_that_asks_is_handed_each_face_s_figures_and_lay(ctx):
    facts = exported(ctx, board(faces=[PLANED90, SAWN90, CROSSCUT, None, GLOSSY]), by_face=True, by_direction=True)

    # A face in no finish, or in one its material lists nothing for, is the part.
    assert facts[face_friction.KEY] == [
        [0.17, 0.20, 90.0],
        [0.23, 0.30, 90.0],
        [0.30, 0.30, None],
        [0.3, 0.3, None],
        [0.3, 0.3, None],
    ]
    assert facts["friction"] == pytest.approx(0.3)


def test_without_a_direction_each_face_is_handed_its_lower_figure_both_ways(ctx):
    facts = exported(ctx, board(faces=[PLANED90, SAWN90, CROSSCUT]), by_face=True)

    assert facts[face_friction.KEY] == [[0.17, 0.17, None], [0.23, 0.23, None], [0.3, 0.3, None]]


def test_a_face_of_another_material_is_that_material_s(ctx):
    facts = exported(ctx, board(faces=[PLANED90, (OAK, PLANED90)]), by_face=True, by_direction=True)

    # Oak lists nothing for planed: that face grips with the part's one friction.
    assert facts[face_friction.KEY] == [[0.17, 0.20, 90.0], [0.3, 0.3, None]]


def test_a_part_whose_faces_all_grip_with_its_own_friction_is_handed_none(ctx):
    facts = exported(ctx, board(faces=[BRUSHED, None], own=BRUSHED), by_face=True, by_direction=True)

    assert face_friction.KEY not in facts


def test_a_part_that_states_its_friction_is_taken_at_its_word_on_every_face(ctx):
    facts = exported(ctx, board(faces=[PLANED90, SAWN90], stated={"friction": 0.9}), by_face=True)

    assert facts["friction"] == 0.9
    assert face_friction.KEY not in facts


def test_a_part_none_of_whose_surfaces_is_listed_is_never_decoded(ctx, monkeypatch):
    def refuse(_node):
        raise AssertionError("decoded a part none of whose surfaces its material lists")

    monkeypatch.setattr(face_friction, "section_of", refuse)

    facts = exported(ctx, board(faces=[GLOSSY, None]), by_face=True)

    assert facts["friction"] == pytest.approx(0.3)


#
# What a run warns of when its plugin can do less
#


def test_a_plugin_that_applies_one_friction_per_part_is_told_which_parts_lose_their_faces(ctx):
    tree = {
        "name": "//fric:desk",
        "assembly": [
            board(faces=[PLANED90, CROSSCUT], name="//fric:board"),
            board(own=CROSSCUT, name="//fric:whole"),
            board(faces=[PLANED90, SAWN90], stated={"friction": 0.5}, name="//fric:weighed"),
        ],
    }

    parts = physics.friction_disagreements(ctx, tree)

    # The whole one grips at its crosscut figure every way, which is its one friction.
    assert set(parts) == {"//fric:board"}
    friction, source, found = parts["//fric:board"]
    assert friction == pytest.approx(0.3)
    assert source == "the material %s" % PINE
    # Planed is anisotropic; crosscut is the part's 0.3 every way and loses nothing.
    assert set(found) == {PLANED90}

    warning = face_friction.warning("//sim:toy", parts)
    assert warning.startswith("The simulation plugin //sim:toy applies one friction per part, so 1 part")
    assert "//fric:board is given 0.3 (the material //fric:pine) where faces of it are 0.17 along and 0.2" in warning


def test_a_plugin_that_applies_friction_per_face_but_in_no_direction_is_told_which_parts_lose_their_lay(ctx):
    tree = {
        "name": "//fric:desk",
        "assembly": [
            board(faces=[PLANED90, CROSSCUT], name="//fric:board"),
            board(faces=[CROSSCUT, BRUSHED], name="//fric:isotropic"),
        ],
    }

    parts = physics.friction_disagreements(ctx, tree, by_face=True)

    assert set(parts) == {"//fric:board"}
    warning = face_friction.warning("//sim:toy", parts, by_face=True)
    assert "applies friction face by face but in no direction, so 1 part" in warning
    assert "//fric:board, whose faces are 0.17 along and 0.2 across planed" in warning


def test_nothing_to_warn_of_is_no_warning(ctx):
    parts = physics.friction_disagreements(ctx, board(own=CROSSCUT))

    assert parts == {}
    assert face_friction.warning("//sim:toy", parts) is None


def test_a_long_list_is_cut_short_and_says_how_much_more(ctx):
    tree = {
        "name": "//fric:shed",
        "assembly": [board(faces=[PLANED90, CROSSCUT], name="//fric:board%d" % i) for i in range(7)],
    }

    warning = face_friction.warning("//sim:toy", physics.friction_disagreements(ctx, tree))

    assert "so 7 parts whose faces grip differently are given one figure for all of their faces" in warning
    assert warning.count(" is given ") == 5
    assert "and 2 more" in warning


#
# What 'pc info' and a requirement compare
#


class _Plank(Shape):
    """A part made of pine with nothing behind it but its geometry, given 'finish' as a whole by its script."""

    def __init__(self, finish):
        config = {"name": "plank", "properties": {"material": ":pine"}}
        super().__init__("//fric", config)
        self.name = "plank"
        self.kind = "part"
        self.hash.add_string(str(finish))
        self._finish = finish

    async def get_measurements_async(self, ctx):
        return dict(BOX)

    async def get_wrapped(self, ctx):
        return board(own=self._finish, name="//fric:plank")


def test_what_a_requirement_compares_is_the_finish_the_part_is_given_whole_as_an_export_reads_it(ctx):
    """Its script's 'set_cmf' of the whole part, with no 'finish' parameter declared: what the export reads too."""
    physics_, sources, _unknown = asyncio.run(physics.resolved_async(ctx, _Plank(CROSSCUT)))

    assert physics_["friction"] == pytest.approx(0.3)
    assert sources["friction"] == "the material %s in the finish %s" % (PINE, CROSSCUT)
    assert physics_["friction"] == exported(ctx, board(own=CROSSCUT, name="//fric:plank"), by_face=False)["friction"]


def test_a_part_given_whole_a_finish_its_material_lists_nothing_for_grips_with_its_material(ctx):
    physics_, sources, _unknown = asyncio.run(physics.resolved_async(ctx, _Plank(GLOSSY)))

    assert physics_["friction"] == pytest.approx(0.3)
    assert sources["friction"] == "the material %s" % PINE


def test_a_part_whose_script_alone_gives_it_its_material_and_finish_grips_as_its_export_does(ctx):
    """No 'material' declared: 'set_cmf' names both, and a requirement compares what the export is handed."""

    class Scripted(_Plank):
        def __init__(self, finish):
            super().__init__(finish)
            self.config["properties"] = {}

    node = board(own=CROSSCUT, name="//fric:plank")
    del node[shape_envelope.KEY_PROPERTIES]["material"]
    physics_, sources, _unknown = asyncio.run(physics.resolved_async(ctx, Scripted(CROSSCUT)))

    assert physics_["friction"] == pytest.approx(0.3)
    assert sources["friction"] == "the material %s in the finish %s" % (PINE, CROSSCUT)
    assert physics_["friction"] == exported(ctx, node, by_face=False)["friction"]


def test_what_pc_info_weighs_does_not_build_a_part_for_its_finish(ctx):
    class Unbuilt(_Plank):
        async def get_wrapped(self, ctx):
            raise AssertionError("built for a friction nobody reads")

    report = asyncio.run(physics.mass_properties_async(ctx, Unbuilt(PLANED90)))

    assert report["mass"]["value"] == pytest.approx(0.003)


#
# An enrich of a material, in another package
#


def test_an_enriched_material_s_table_names_the_finishes_of_its_source_s_package(ctx):
    source = cmf.lookup(ctx, "material", PINE)

    configuration, _display = cmf.enriched("material", {"desc": "Kiln-dried"}, source)

    assert set(configuration["friction"]) >= {"//fric:planed", "//fric:sanded;grit=220"}
    # What the enrich states itself is its own, written where it is.
    own, _display = cmf.enriched("material", {"friction": {":waxed": {"along": 0.1, "across": 0.1}}}, source)
    assert own["friction"] == {":waxed": {"along": 0.1, "across": 0.1}}
