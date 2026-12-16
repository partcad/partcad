#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which friction a part grips with, and face by face, by its finishes.

A finish states the friction of a surface given it ('mu'), which a part as a
whole in that finish grips with instead of its material's, and which each face
in it grips with where an export asks for a friction per face (see
'partcad.face_friction'). The parts here are envelopes written out by hand -- a
payload that is a stand-in BREP followed by a real CMF section -- so nothing is
built and no sandbox is started.
"""

import asyncio
import os
import sys

import pytest

import partcad as pc
from partcad import cmf, face_friction, physics, shape_envelope
from partcad.shape import Shape

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import cmf_section  # noqa: E402

PACKAGE = """
name: //fric
materials:
  pine:
    density: 500
    mu: 0.3
finishes:
  planed:
    desc: Planed timber.
    mu: 0.17
  sawn:
    mu: 0.23
  rubbed:
    parameters:
      grit:
        type: float
        default: 6
    mu: "%0.1 * grit%"
  glossy:
    display:
      roughness: 0.1
  smudged:
    mu: "not a number"
"""

PINE, PLANED, SAWN, GLOSSY = "//fric:pine", "//fric:planed", "//fric:sawn", "//fric:glossy"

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


def board(faces=None, own=None, stated=None, name="//fric:board"):
    """A part made of pine, given the finish 'own' as a whole and, face by face, the finishes in 'faces'."""
    section = cmf_section.Section()
    section.default = section.index_of(cmf_section.CmfSet(material=PINE, finish=own))
    if faces:
        section.faces = [
            section.index_of(cmf_section.CmfSet(material=PINE, finish=finish)) if finish else cmf_section.NONE
            for finish in faces
        ]
    properties = {"material": ":pine"}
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


def exported(ctx, node, by_face):
    request = {"wrapped": {"name": "//fric:desk", "assembly": [node]}, "properties": True}
    facts = asyncio.run(physics.physics_by_shape_async(ctx, request, physics.export_fallback(request), by_face=by_face))
    return facts[node["name"]]


#
# What a finish states
#


def test_a_finish_states_the_friction_of_a_surface_given_it(ctx):
    planed = cmf.lookup(ctx, "finish", PLANED)

    assert planed.mu == pytest.approx(0.17)
    assert planed.cmf_info()["Mu"] == "0.17"


def test_a_parametric_finish_works_its_friction_out_like_any_field(ctx):
    assert cmf.lookup(ctx, "finish", "//fric:rubbed").mu == pytest.approx(0.6)
    assert cmf.lookup(ctx, "finish", "//fric:rubbed;grit=8").mu == pytest.approx(0.8)


def test_a_finish_that_is_only_a_look_states_no_friction(ctx):
    glossy = cmf.lookup(ctx, "finish", GLOSSY)

    assert glossy.mu is None
    assert "Mu" not in glossy.cmf_info()


def test_a_friction_that_is_not_a_number_lends_nothing(ctx):
    assert cmf.lookup(ctx, "finish", "//fric:smudged").mu is None


def test_an_export_that_asks_what_the_declarations_say_is_told_their_friction(ctx):
    facts = cmf.export_facts(ctx, board(faces=[PLANED, SAWN, GLOSSY]))

    assert facts["finishes"][PLANED]["friction"] == pytest.approx(0.17)
    assert facts["finishes"][SAWN]["friction"] == pytest.approx(0.23)
    assert "friction" not in facts["finishes"][GLOSSY]
    assert facts["materials"][PINE]["friction"] == pytest.approx(0.3)


#
# One friction for the whole part
#


def test_a_part_finished_as_a_whole_grips_with_its_finish_rather_than_its_material(ctx):
    resolved, sources = physics.resolve(None, cmf.lookup(ctx, "material", PINE), PINE, BOX, finish=(0.17, PLANED))

    assert resolved["friction"] == pytest.approx(0.17)
    assert sources["friction"] == "the finish %s" % PLANED
    # Everything else is still the material's.
    assert resolved["density"] == pytest.approx(500.0)


def test_what_a_part_states_beats_its_finish(ctx):
    resolved, sources = physics.resolve(
        {"friction": 0.9}, cmf.lookup(ctx, "material", PINE), PINE, BOX, finish=(0.17, PLANED)
    )

    assert resolved["friction"] == 0.9
    assert sources["friction"] == physics.STATED


def test_an_export_reads_the_finish_a_part_is_given_whole_off_its_geometry(ctx):
    assert exported(ctx, board(own=SAWN), by_face=False)["friction"] == pytest.approx(0.23)


def test_a_part_finished_only_face_by_face_grips_with_its_material_as_a_whole(ctx):
    facts = exported(ctx, board(faces=[PLANED, PLANED, SAWN]), by_face=False)

    assert facts["friction"] == pytest.approx(0.3)
    assert face_friction.KEY not in facts


def test_a_finish_that_states_no_friction_leaves_the_material_s(ctx):
    assert exported(ctx, board(own=GLOSSY), by_face=False)["friction"] == pytest.approx(0.3)


#
# A friction per face
#


def test_an_export_that_asks_is_handed_a_friction_per_face_by_each_face_s_finish(ctx):
    facts = exported(ctx, board(faces=[PLANED, PLANED, SAWN, None, GLOSSY]), by_face=True)

    # A face in no finish, or in one that states no friction, is the part.
    assert facts[face_friction.KEY] == pytest.approx([0.17, 0.17, 0.23, 0.3, 0.3])
    assert facts["friction"] == pytest.approx(0.3)


def test_a_face_in_no_finish_of_its_own_is_in_the_part_s(ctx):
    facts = exported(ctx, board(faces=[SAWN, None, None], own=PLANED), by_face=True)

    assert facts["friction"] == pytest.approx(0.17)
    assert facts[face_friction.KEY] == pytest.approx([0.23, 0.17, 0.17])


def test_a_part_whose_faces_all_grip_with_its_own_friction_is_handed_none(ctx):
    facts = exported(ctx, board(faces=[PLANED, None], own=PLANED), by_face=True)

    assert face_friction.KEY not in facts


def test_a_part_finished_as_a_whole_is_handed_no_friction_per_face(ctx):
    assert face_friction.KEY not in exported(ctx, board(own=SAWN), by_face=True)


def test_a_part_that_states_its_friction_is_taken_at_its_word_on_every_face(ctx):
    facts = exported(ctx, board(faces=[PLANED, SAWN], stated={"friction": 0.9}), by_face=True)

    assert facts["friction"] == 0.9
    assert face_friction.KEY not in facts


def test_a_part_none_of_whose_finishes_states_a_friction_is_never_decoded(ctx, monkeypatch):
    def refuse(_node):
        raise AssertionError("decoded a part whose finishes state no friction")

    monkeypatch.setattr(face_friction, "section_of", refuse)

    facts = exported(ctx, board(faces=[GLOSSY, None]), by_face=True)

    assert facts["friction"] == pytest.approx(0.3)


#
# What a run warns of when its plugin applies one per part
#


def test_the_parts_given_one_friction_where_their_faces_state_several_are_named(ctx):
    tree = {
        "name": "//fric:desk",
        "assembly": [
            board(faces=[PLANED, SAWN], name="//fric:board"),
            board(own=SAWN, name="//fric:whole"),
            board(faces=[PLANED, SAWN], stated={"friction": 0.5}, name="//fric:weighed"),
        ],
    }

    parts, finishes = physics.friction_disagreements(ctx, tree)

    assert set(parts) == {"//fric:board"}
    friction, source, found = parts["//fric:board"]
    assert friction == pytest.approx(0.3)
    assert source == "the material %s" % PINE
    assert found == {PLANED: pytest.approx(0.17), SAWN: pytest.approx(0.23)}

    warning = face_friction.warning("//sim:toy", parts, finishes)
    assert warning.startswith("The simulation plugin //sim:toy applies one friction per part, so 1 part")
    assert "//fric:board is given 0.3 (the material //fric:pine) where faces of it are 0.17 planed, 0.23 sawn" in (
        warning
    )


def test_nothing_to_warn_of_is_no_warning(ctx):
    parts, finishes = physics.friction_disagreements(ctx, board(own=SAWN))

    assert parts == {}
    assert face_friction.warning("//sim:toy", parts, finishes) is None


def test_a_long_list_is_cut_short_and_says_how_much_more(ctx):
    tree = {
        "name": "//fric:shed",
        "assembly": [board(faces=[PLANED, SAWN], name="//fric:board%d" % i) for i in range(7)],
    }
    parts, finishes = physics.friction_disagreements(ctx, tree)

    warning = face_friction.warning("//sim:toy", parts, finishes)

    assert "so 7 parts finished face by face are given one figure for all of their faces" in warning
    assert warning.count(" is given ") == 5
    assert "and 2 more" in warning


class _Plank(Shape):
    """A part declared in a finish, with nothing behind it but what it measured."""

    def __init__(self, finish):
        config = {
            "name": "plank",
            "properties": {"material": ":pine"},
            "parameters": {"finish": {"type": "string", "default": finish}},
        }
        super().__init__("//fric", config)
        self.name = "plank"
        self.kind = "part"
        self.hash.add_string(finish)

    async def get_measurements_async(self, ctx):
        return dict(BOX)


def test_what_pc_info_compares_is_the_friction_of_the_finish_a_part_is_declared_in(ctx):
    physics_, sources, _unknown = asyncio.run(physics.resolved_async(ctx, _Plank(":sawn")))

    assert physics_["friction"] == pytest.approx(0.23)
    assert sources["friction"] == "the finish %s" % SAWN


def test_a_part_declared_in_a_finish_that_states_none_grips_with_its_material(ctx):
    physics_, sources, _unknown = asyncio.run(physics.resolved_async(ctx, _Plank(":glossy")))

    assert physics_["friction"] == pytest.approx(0.3)
    assert sources["friction"] == "the material %s" % PINE
