#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A scene's world: the gravity it states and the fluid it is filled with.

A scene states where things are. A simulation scene has to state two more
things, because the same arrangement comes out differently without them: which
way and how hard things fall, and what they fall through. Both are optional,
and both defaults are what every scene meant before a scene could say either --
the engine's own gravity, and vacuum -- so the tests below are as much about
what is *not* sent for a scene that states nothing as about what is sent for one
that does.

Nothing here runs a simulator or a sandbox. What reaches an exporter is the
request '_output_request()' builds, and that is what is looked at.
"""

import asyncio
import logging
import math
import os
import types

import jsonschema
import pytest
import yaml

import partcad as pc
from partcad import assembly_filter, cae, output, physics, scene_world, simulation
from partcad.qual.basic.cae import CaeTest
from partcad.scene import Scene
from partcad.wrappers import mass_properties, wrapper_export
from partcad_utils import assy_lint


@pytest.fixture(autouse=True)
def runs_of_its_own(tmp_path, monkeypatch):
    """Every run's directory under the test's own: '~/.partcad/simulate' is the user's, not a test's to fill.

    The run directory is named as PartCAD names it, under a state directory of
    the test's own; the sandboxes and the caches stay where they are.
    """
    import types as _types

    named = simulation.run_directory
    own = _types.SimpleNamespace(user_config=_types.SimpleNamespace(internal_state_dir=str(tmp_path / "state")))
    monkeypatch.setattr(simulation, "run_directory", lambda _ctx, obj, name: named(own, obj, name))


async def says_nothing_of_what_it_can_do(_ctx, _impl):
    """A stubbed plugin's capabilities: none, as a plugin written before it was asked them answers."""
    return {}


WATER = {"full": "Fresh water at 15 C", "density": 999.1, "viscosity": 0.001138}


def package(tmp_path, scenes, materials=None, extra="", name="//sim"):
    """A package holding 'scenes', each an empty 'assy' scene with whatever else it declares."""
    root = tmp_path / "workspace"
    root.mkdir(exist_ok=True)
    (root / "empty.assy").write_text("links:\n  []\n", encoding="utf-8")
    lines = ["name: %s" % name]
    if materials:
        lines.append("materials:")
        for material_name, facts in materials.items():
            lines.append("  %s:" % material_name)
            for key, value in facts.items():
                lines.append("    %s: %r" % (key, value) if not isinstance(value, str) else "    %s: %s" % (key, value))
    lines.append("scenes:")
    for scene_name, declared in scenes.items():
        lines.append("  %s:" % scene_name)
        lines.append("    type: assy")
        lines.append("    path: empty.assy")
        for key, value in declared.items():
            lines.append("    %s: %s" % (key, value))
    (root / "partcad.yaml").write_text("\n".join(lines) + "\n" + extra, encoding="utf-8")
    return pc.Context(str(root))


def request_for(ctx, shape, **parameters):
    """What an implementation declaring 'parameters' would be handed for 'shape'."""
    impl = types.SimpleNamespace(parameters=parameters, config={}, script=None)
    return asyncio.run(shape._output_request(ctx, {"name": "envelope"}, impl, {}))


#
# The schema
#


def schema_errors(config):
    schema = assy_lint.get_schema(assy_lint.PARTCAD_SCHEMA)
    return [error.message for error in jsonschema.Draft7Validator(schema).iter_errors(config)]


def test_the_schema_takes_a_gravity_and_a_medium_on_a_scene():
    assert not schema_errors(
        {
            "scenes": {
                "tank": {
                    "type": "assy",
                    "gravity": [0, 0, -9.81],
                    "medium": "//pub/std/manufacturing/material/fluid:water",
                },
                "world": {"type": "sim-gazebo:world", "gravity": [0, 0, -1.62], "medium": ":brine"},
            }
        }
    )


@pytest.mark.parametrize(
    "gravity",
    [[0, 0], [0, 0, -9.81, 0], "0 0 -9.81", -9.81, [0, 0, "-9.81 m/s^2"]],
    ids=["two", "four", "a-string", "a-scalar", "a-unit-string"],
)
def test_the_schema_takes_gravity_as_three_numbers_and_nothing_else(gravity):
    """In m/s^2 and with no unit spelled: see 'scene_world' for why."""
    assert schema_errors({"scenes": {"tank": {"type": "assy", "gravity": gravity}}})


def test_the_schema_takes_a_viscosity_on_a_material_and_refuses_a_non_positive_one():
    assert not schema_errors({"materials": {"water": dict(WATER)}})
    assert schema_errors({"materials": {"water": dict(WATER, viscosity=0)}})


#
# The material
#


def test_viscosity_is_dynamic_and_in_pascal_seconds(tmp_path):
    ctx = package(tmp_path, {}, materials={"water": WATER})
    water = ctx.get_project("//").get_material("water")

    assert water.viscosity == pytest.approx(0.001138)
    # SI, like every physical quantity PartCAD states: the datasheet's number.
    assert water.info()["Viscosity"] == "0.001138 Pa*s"


def test_a_material_that_states_no_viscosity_reports_none(tmp_path):
    ctx = package(tmp_path, {}, materials={"pla": {"density": 1320.0}})
    pla = ctx.get_project("//").get_material("pla")

    assert pla.viscosity is None
    assert "Viscosity" not in pla.info()


#
# What a scene states, and what it does not
#


def test_a_scene_that_states_nothing_is_the_engines_gravity_in_a_vacuum(tmp_path):
    ctx = package(tmp_path, {"bench": {}})
    bench = ctx.get_scene("//sim:bench")

    assert bench.gravity is None
    assert bench.medium_reference() is None
    assert bench.get_medium(ctx) is None
    assert bench.world_facts(ctx) is None


def test_the_built_in_scene_states_neither():
    """Earth as the engine has it, in a vacuum: what every simulation meant until now."""
    ctx = pc.Context(".")
    subject = ctx.get_scene("%s:subject" % output.BUILTIN_SCENE_PACKAGE)
    assert subject.world_facts(ctx) is None


def test_gravity_is_a_vector_in_metres_per_second_squared(tmp_path):
    ctx = package(tmp_path, {"moon": {"gravity": "[0, 0, -1.62]"}})
    assert ctx.get_scene("//sim:moon").gravity == [0.0, 0.0, -1.62]


@pytest.mark.parametrize("declared", ["[0, 0]", "'0 0 -9.81'", "[0, 0, true]", "[0, 0, .nan]"])
def test_a_gravity_that_is_not_three_finite_numbers_is_refused(tmp_path, declared):
    """Raised rather than defaulted: the default is a different world."""
    ctx = package(tmp_path, {"bad": {"gravity": declared}})
    with pytest.raises(scene_world.WorldError, match="gravity"):
        ctx.get_scene("//sim:bad").gravity


def test_a_gravity_a_thousand_times_too_large_is_reported(tmp_path, caplog):
    """The mistake m/s^2 invites -- a vector in mm/s^2 -- is the one easy to catch."""
    ctx = package(tmp_path, {"mm": {"gravity": "[0, 0, -9806.65]"}})
    with caplog.at_level(logging.WARNING):
        facts = ctx.get_scene("//sim:mm").world_facts(ctx)
    assert facts == {"gravity": [0.0, 0.0, -9806.65]}
    assert "m/s^2" in caplog.text


#
# The medium, resolved the way a part's material is
#


def test_a_medium_is_a_material_resolved_against_the_scenes_own_package(tmp_path):
    ctx = package(tmp_path, {"tank": {"medium": "':water'"}}, materials={"water": WATER})
    tank = ctx.get_scene("//sim:tank")

    assert tank.medium_reference() == ":water"
    assert tank.get_medium(ctx).name == "water"
    assert tank.world_facts(ctx) == {
        "medium": {"material": "//sim:water", "density": 999.1, "viscosity": 0.001138},
    }


def test_a_medium_may_be_catalogued_in_another_package(tmp_path):
    ctx = package(
        tmp_path,
        {"tank": {"medium": "//sim/fluids:seawater", "gravity": "[0, 0, -9.81]"}},
        extra="dependencies:\n  fluids:\n    type: local\n    path: fluids\n",
    )
    fluids = tmp_path / "workspace" / "fluids"
    fluids.mkdir()
    (fluids / "partcad.yaml").write_text(
        "materials:\n  seawater:\n    density: 1026.0\n    viscosity: 0.00122\n", encoding="utf-8"
    )

    assert ctx.get_scene("//sim:tank").world_facts(ctx) == {
        "gravity": [0.0, 0.0, -9.81],
        "medium": {"material": "//sim/fluids:seawater", "density": 1026.0, "viscosity": 0.00122},
    }


def test_a_medium_nothing_answers_to_is_refused_naming_the_scene(tmp_path):
    """A vacuum where the scene said water would be a confident wrong answer."""
    ctx = package(tmp_path, {"tank": {"medium": "':nosuch'"}})
    with pytest.raises(scene_world.WorldError, match=r"//sim:tank.*//sim:nosuch"):
        ctx.get_scene("//sim:tank").world_facts(ctx)


def test_a_medium_that_states_neither_fact_is_carried_and_reported(tmp_path, caplog):
    ctx = package(tmp_path, {"tank": {"medium": "':mystery'"}}, materials={"mystery": {"full": "Something"}})
    with caplog.at_level(logging.WARNING):
        facts = ctx.get_scene("//sim:tank").world_facts(ctx)
    assert facts == {"medium": {"material": "//sim:mystery"}}
    assert "nothing to drag or buoy" in caplog.text


def test_info_reports_the_world_as_the_facts_a_simulation_uses(tmp_path):
    ctx = package(tmp_path, {"tank": {"medium": "':water'", "gravity": "[0, 0, -9.81]"}}, materials={"water": WATER})

    info = ctx.get_scene("//sim:tank").shape_info(ctx)

    assert info["Gravity"] == "0, 0, -9.81 m/s^2"
    assert info["Medium"]["Name"] == "water"
    assert "Viscosity" in info["Medium"]


def test_info_of_a_broken_world_says_what_is_wrong_rather_than_failing(tmp_path):
    ctx = package(tmp_path, {"tank": {"medium": "':nosuch'"}})
    info = ctx.get_scene("//sim:tank").shape_info(ctx)
    assert any("no material answers" in error for error in info["Errors"])


#
# What reaches an exporter
#


def test_a_physics_exporter_is_handed_the_world(tmp_path):
    ctx = package(tmp_path, {"tank": {"medium": "':water'", "gravity": "[0, 0, -1.62]"}}, materials={"water": WATER})

    request = request_for(ctx, ctx.get_scene("//sim:tank"), properties=True)

    assert request[output.WORLD_KEY] == {
        "gravity": [0.0, 0.0, -1.62],
        "medium": {"material": "//sim:water", "density": 999.1, "viscosity": 0.001138},
    }
    # The key the sandbox side reads it by is the same one.
    assert output.WORLD_KEY == wrapper_export.WORLD_KEY


def test_a_scene_that_states_nothing_sends_nothing(tmp_path):
    """So an exporter that has never heard of a world writes what it always wrote."""
    ctx = package(tmp_path, {"bench": {}})
    request = request_for(ctx, ctx.get_scene("//sim:bench"), properties=True)
    assert output.WORLD_KEY not in request


def test_a_file_type_with_no_physics_is_not_handed_a_world(tmp_path):
    """A drawing has nowhere to write a gravity, and must not load a package to find one."""
    ctx = package(tmp_path, {"tank": {"medium": "':nosuch'"}})
    # Not even resolved: the medium here answers to nothing, and a PNG of the
    # tank is still a PNG of the tank.
    request = request_for(ctx, ctx.get_scene("//sim:tank"))
    assert output.WORLD_KEY not in request


def test_an_assembly_has_no_world_to_send(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "empty.assy").write_text("links:\n  []\n", encoding="utf-8")
    (root / "partcad.yaml").write_text("assemblies:\n  arm:\n    type: assy\n    path: empty.assy\n", encoding="utf-8")
    ctx = pc.Context(str(root))

    request = request_for(ctx, ctx.get_assembly("//:arm"), properties=True)

    assert output.WORLD_KEY not in request


def test_a_filtered_view_of_a_scene_is_the_same_world(tmp_path):
    """A '--filter' picks which links a file is of, not which world they are in."""
    ctx = package(tmp_path, {"tank": {"gravity": "[0, 0, -1.62]"}})
    tank = ctx.get_scene("//sim:tank")
    view = assembly_filter.derive(tank, [])

    assert isinstance(view, Scene)
    assert view.world_facts(ctx) == {"gravity": [0.0, 0.0, -1.62]}


#
# What a body displaces: the one fact buoyancy needs that a mass cannot give
#

# What a 20 mm cube measures as it is built (see 'shape_measure').
CUBE = {
    "volume": 8000.0,
    "centroid": [0.0, 0.0, 0.0],
    "unitInertia": [[1.0e8 * 8 / 6, 0.0, 0.0], [0.0, 1.0e8 * 8 / 6, 0.0], [0.0, 0.0, 1.0e8 * 8 / 6]],
    "solids": 1,
}


def test_every_shape_is_handed_over_with_the_volume_its_solid_encloses():
    """Measured, never derived: a float that states its mass still displaces its whole solid."""
    stated, _sources = physics.resolve({"mass": 0.003}, measurements=CUBE)
    derived, sources = physics.resolve(None, measurements=CUBE, fallback=(2700.0, "x"))

    assert stated["volume"] == derived["volume"] == 8000.0
    assert sources["volume"] == "measured"
    # Not the volume a mass and a density would imply, which for the float
    # would be that of 3 g of aluminium.
    assert stated["mass"] == 0.003


def test_a_shape_that_encloses_nothing_is_handed_no_volume():
    resolved, _sources = physics.resolve({"mass": 1.0}, measurements={"volume": None, "solids": 0})
    assert "volume" not in resolved


def test_a_body_displaces_the_sum_of_what_its_parts_enclose():
    parts = [({"mass": 1.0, "volume": 8000.0}, None), ({"mass": 2.0, "volume": 1000.0}, [[10, 0, 0], [0, 0, 1], 90])]

    assert mass_properties.volume_of(parts) == 9000.0
    # And the placements change nothing about it, or about the mass beside it.
    assert mass_properties.of_body(parts)["mass"] == 3.0
    assert "volume" not in mass_properties.combined([physics_ for physics_, _ in parts])


def test_a_body_with_a_part_of_unknown_volume_has_no_volume_rather_than_part_of_one():
    """A body buoyed by part of what it displaces would float wrongly, and nothing could tell."""
    assert mass_properties.volume_of([({"volume": 8000.0}, None), ({"mass": 1.0}, None)]) is None
    assert mass_properties.volume_of([({"volume": 0.0}, None)]) is None
    assert mass_properties.volume_of([]) is None


def test_no_exporter_reports_the_volume_as_a_property_it_cannot_state():
    """It is a measurement handed over for buoyancy, not a property of the part."""
    import importlib.util

    path = os.path.join(os.path.dirname(pc.__file__), "builtin", "export", "export_urdf.py")
    spec = importlib.util.spec_from_file_location("export_urdf_under_test", path)
    export_urdf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(export_urdf)

    assert {"volume", "centerOfVolume"} <= export_urdf.URDF_STATED


#
# Where a body is lifted from: the centre of buoyancy
#


def test_every_shape_is_handed_over_with_the_centre_of_its_volume():
    """Measured, never derived from the mass: a ballasted float is still lifted from its middle."""
    ballasted, sources = physics.resolve({"mass": 0.004, "centerOfMass": [0.0, 0.0, -6.0]}, measurements=CUBE)

    assert ballasted["centerOfVolume"] == [0.0, 0.0, 0.0]
    assert ballasted["centerOfMass"] == [0.0, 0.0, -6.0]
    assert sources["centerOfVolume"].startswith("measured")


def test_a_body_is_lifted_from_the_volume_weighted_centre_of_its_parts():
    """A hull and its keel are weighed by their materials and buoyed by their shapes."""
    hull = {"mass": 0.001, "volume": 3000.0, "centerOfVolume": [0.0, 0.0, 0.0]}
    keel = {"mass": 0.05, "volume": 1000.0, "centerOfVolume": [0.0, 0.0, 0.0]}
    parts = [(hull, None), (keel, [[0.0, 0.0, -20.0], [0.0, 0.0, 1.0], 0.0])]

    displacement = mass_properties.displacement_of(parts)

    assert displacement["volume"] == 4000.0
    # A quarter of the volume, 20 mm down: the centre of buoyancy is 5 mm down,
    assert displacement["centerOfVolume"] == pytest.approx([0.0, 0.0, -5.0])
    # while the centre of mass is almost at the keel: that distance is what rights it.
    assert mass_properties.of_body(parts)["centerOfMass"][2] == pytest.approx(-20.0 * 0.05 / 0.051)


def test_a_part_turned_where_it_is_held_is_lifted_from_where_its_centre_went():
    part = {"volume": 1000.0, "centerOfVolume": [10.0, 0.0, 0.0]}
    turned = [(part, [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0], 90.0])]

    assert mass_properties.displacement_of(turned)["centerOfVolume"] == pytest.approx([0.0, 10.0, 0.0])


def test_a_body_with_a_part_whose_centre_of_volume_is_unknown_has_no_displacement():
    assert mass_properties.displacement_of([({"volume": 1000.0}, None)]) is None
    assert mass_properties.displacement_of([({"centerOfVolume": [0, 0, 0]}, None)]) is None


def test_the_properties_index_does_not_mistake_the_world_for_a_shape():
    request = {
        "wrapped": {"name": "pkg:leaf", "brep": "x", "properties": {"color": "#FFFFFF"}},
        wrapper_export.WORLD_KEY: {"gravity": [0.0, 0.0, -9.81], "medium": {"material": "pkg:water"}},
    }
    assert wrapper_export.properties_index(request) == {"pkg:leaf": {"color": "#FFFFFF"}}


def test_a_broken_world_fails_the_file_and_says_why(tmp_path, monkeypatch):
    """Reported against the scene, with nothing written - and raised, unlike a bad filter.

    Raised so that a caller converting a scene in place does not read back a
    file an earlier run left at the path as if this run had written it.
    """
    ctx = package(tmp_path, {"tank": {"medium": "':nosuch'"}})
    tank = ctx.get_scene("//sim:tank")
    impl = types.SimpleNamespace(
        parameters={"properties": True},
        config={},
        script=None,
        format_name="toy",
        link_filter=None,
        compound=False,
        section=output.EXPORT,
    )
    monkeypatch.setattr(tank, "output_getopts", lambda *args, **kwargs: (impl, str(tmp_path / "tank.toy")))

    async def no_script(_ctx, _impl):
        return "write_it.py"

    async def must_not_run(*args, **kwargs):
        raise AssertionError("an implementation was run for a scene whose world is broken")

    monkeypatch.setattr(tank, "_materialize_output_script", no_script)
    monkeypatch.setattr(tank, "_run_implementation_async", must_not_run)

    with pytest.raises(scene_world.WorldError):
        asyncio.run(tank._render_one_async(ctx, {"name": "envelope"}, "toy", None, None, None, None, {}))

    assert any("no material answers" in error for error in tank.errors)


def test_an_empty_gravity_is_a_mistake_not_the_engine_s_default():
    with pytest.raises(scene_world.WorldError, match="declared but empty"):
        scene_world.gravity_of({"gravity": None}, "//sim:tank")
    assert scene_world.gravity_of({}, "//sim:tank") is None


@pytest.mark.parametrize("value", ["", "   ", 42, {"name": "water"}, None])
def test_a_medium_that_is_not_a_reference_is_a_mistake_not_a_vacuum(value):
    with pytest.raises(scene_world.WorldError, match="material reference"):
        scene_world.medium_reference_of({"medium": value}, "//sim:tank")
    assert scene_world.medium_reference_of({}, "//sim:tank") is None
    assert scene_world.medium_reference_of({"medium": ":water"}, "//sim:tank") == ":water"


#
# A simulation of a scene with a world
#

TOY_PLUGIN = (
    "simulation:\n  toy:\n    path: run_it.py\n    format: toyfmt\n"
    "export:\n  toyfmt:\n    path: write_it.py\n    extension: tf\n    properties: true\n"
)


def simulating(tmp_path, scene_declares):
    """A package whose part is simulated in a scene of its own, declaring 'scene_declares'."""
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "cube.step").write_text("", encoding="utf-8")
    (root / "run_it.py").write_text("output = {'success': True}\n", encoding="utf-8")
    (root / "write_it.py").write_text("output = {'success': True}\n", encoding="utf-8")
    (root / "tank.assy").write_text("links:\n  []\n", encoding="utf-8")
    world = "".join("    %s: %s\n" % item for item in scene_declares.items())
    (root / "partcad.yaml").write_text(
        "name: //sim\n"
        + TOY_PLUGIN
        + "materials:\n  water:\n    density: 999.1\n    viscosity: 0.001138\n"
        + "scenes:\n  tank:\n    type: assy\n    path: tank.assy\n"
        + "    parameters:\n      subject:\n        type: string\n        default: ''\n"
        + world
        + "parts:\n  block:\n    type: step\n    path: cube.step\n"
        + "    qual:\n      sim:\n        sinks:\n          path: //sim:toy\n          scene: :tank\n"
        + "          validation: 'True'\n",
        encoding="utf-8",
    )
    context = pc.Context(str(root))
    return context, context.get_project("//").get_part("block")


def stub_run(monkeypatch):
    async def export(_ctx, _scene, _impl, directory, **_kwargs):
        return os.path.join(directory, "scene.tf")

    async def run(
        _ctx, _impl, _directory, _scene_file, _declaration, _subject, _kind, snapshot=None, video=None, world=None
    ):
        return {"success": True, "before": {}, "after": {}}

    monkeypatch.setattr(simulation, "_export_scene_async", export)
    monkeypatch.setattr(simulation, "_run_plugin_async", run)
    monkeypatch.setattr(simulation, "plugin_caps_async", says_nothing_of_what_it_can_do)


def asked(monkeypatch):
    """Every question a simulation's run is cached under, as it is asked: its answer's ("simulation"), and the
    list of the viewpoints it is recorded from ("simulation viewpoints"), which is the same question with its
    pictures from nowhere (the review of T, U3)."""
    questions = []
    original = simulation.cache_artifacts.question_hash

    def question_hash(name, key, question, files):
        questions.append(question)
        return original(name, key, question, files)

    monkeypatch.setattr(simulation.cache_artifacts, "question_hash", question_hash)
    return questions


def of_kind(questions, kind):
    """The one question of 'kind' among those asked."""
    (question,) = [question for question in questions if question["kind"] == kind]
    return question


def test_a_run_is_cached_under_the_facts_its_world_resolved_to(tmp_path, monkeypatch):
    """The density behind ':water' lives in a package that can change without this one."""
    context, part = simulating(tmp_path, {"medium": "':water'", "gravity": "[0, 0, -9.81]"})
    stub_run(monkeypatch)
    questions = asked(monkeypatch)
    (entry,) = simulation.of_shape(part)

    result = asyncio.run(simulation.run_async(context, part, "part", entry))

    assert result.error is None
    assert sorted(question["kind"] for question in questions) == ["simulation", "simulation viewpoints"]
    question = of_kind(questions, "simulation")
    assert question["world"] == {
        "gravity": [0.0, 0.0, -9.81],
        "medium": {"material": "//sim:water", "density": 999.1, "viscosity": 0.001138},
    }
    # And so are the viewpoints it is recorded from: a run in other water is another run, from anywhere.
    assert of_kind(questions, "simulation viewpoints")["world"] == question["world"]


def test_a_scene_that_states_no_world_keeps_the_key_it_had(tmp_path, monkeypatch):
    context, part = simulating(tmp_path, {})
    stub_run(monkeypatch)
    questions = asked(monkeypatch)
    (entry,) = simulation.of_shape(part)

    asyncio.run(simulation.run_async(context, part, "part", entry))

    assert "world" not in of_kind(questions, "simulation")
    assert "world" not in of_kind(questions, "simulation viewpoints")


def handed(monkeypatch):
    """The world each run's plugin is started with, as it is started.

    Never an answer from the cache: what is under test is what a run is handed,
    so every run here is one.
    """
    worlds = []

    async def nothing_cached(*_args, **_kwargs):
        return None

    monkeypatch.setattr(simulation.cache_artifacts, "restore_async", nothing_cached)

    async def export(_ctx, _scene, _impl, directory, **_kwargs):
        return os.path.join(directory, "scene.tf")

    async def run(
        _ctx, _impl, _directory, _scene_file, _declaration, _subject, _kind, snapshot=None, video=None, world=None
    ):
        worlds.append(world)
        return {"success": True, "before": {}, "after": {}}

    monkeypatch.setattr(simulation, "_export_scene_async", export)
    monkeypatch.setattr(simulation, "_run_plugin_async", run)
    monkeypatch.setattr(simulation, "plugin_caps_async", says_nothing_of_what_it_can_do)
    return worlds


def test_the_plugin_is_handed_the_world_its_scene_states(tmp_path, monkeypatch):
    """Not only the exporter: a format that cannot write a world down - URDF - would lose it."""
    context, part = simulating(tmp_path, {"medium": "':water'", "gravity": "[0, 0, -1.62]"})
    worlds = handed(monkeypatch)
    (entry,) = simulation.of_shape(part)

    asyncio.run(simulation.run_async(context, part, "part", entry))

    assert worlds == [
        {"gravity": [0.0, 0.0, -1.62], "medium": {"material": "//sim:water", "density": 999.1, "viscosity": 0.001138}}
    ]


def test_a_plugin_whose_scene_states_no_world_is_handed_none(tmp_path, monkeypatch):
    context, part = simulating(tmp_path, {})
    worlds = handed(monkeypatch)
    (entry,) = simulation.of_shape(part)

    asyncio.run(simulation.run_async(context, part, "part", entry))

    assert worlds == [None]


def test_the_world_is_in_the_request_only_where_there_is_one(tmp_path):
    context, part = simulating(tmp_path, {})
    (entry,) = simulation.of_shape(part)
    impl = simulation.resolve_plugin(context, part.project_name, entry.simulation)
    world = {"gravity": [0.0, 0.0, -1.62]}

    request = simulation.plugin_request(impl, entry, "scene.tf", "//sim:block", "part", 300.0, world=world)
    assert request["world"] == world
    assert request["scene_file"] == os.path.abspath("scene.tf") and request["timeout"] == 300.0

    assert "world" not in simulation.plugin_request(impl, entry, "scene.tf", "//sim:block", "part", 300.0)
    # A gravity the declaration states is beside the scene's, not folded into
    # it: which wins is the plugin's to apply.
    entry.params = {"gravity": [0.0, 0.0, -9.81]}
    request = simulation.plugin_request(impl, entry, "scene.tf", "//sim:block", "part", 300.0, world=world)
    assert request["gravity"] == [0.0, 0.0, -9.81] and request["world"] == world


def test_a_run_in_a_medium_nothing_answers_to_fails_saying_so(tmp_path, monkeypatch):
    context, part = simulating(tmp_path, {"medium": "':nosuch'"})
    stub_run(monkeypatch)
    (entry,) = simulation.of_shape(part)

    result = asyncio.run(simulation.run_async(context, part, "part", entry))

    assert result.failed is True
    assert result.passed is None
    assert "no material answers" in result.error


# --- a medium that moves, a surface and a ground --------------------------------


HARBOUR = {
    "gravity": "[0, 0, -9.81]",
    "medium": "{material: ':water', velocity: [0.5, 0, 0]}",
    "surface": "{height: 0, above: ':air'}",
    "ground": "{height: -4000, material: ':seabed'}",
}
MATERIALS = {"water": WATER, "air": {"density": 1.225, "viscosity": 1.8e-05}, "seabed": {"density": 1900, "mu": 0.5}}
HARBOUR_FACTS = {
    "gravity": [0.0, 0.0, -9.81],
    "medium": {"material": "//sim:water", "density": 999.1, "viscosity": 0.001138, "velocity": [0.5, 0.0, 0.0]},
    "surface": {"height": 0.0, "above": {"material": "//sim:air", "density": 1.225, "viscosity": 1.8e-05}},
    "ground": {"height": -4000.0, "material": "//sim:seabed", "friction": 0.5},
}


def test_the_world_says_how_fast_its_medium_goes_and_where_it_ends(tmp_path):
    ctx = package(tmp_path, {"harbour": HARBOUR}, MATERIALS)
    scene = ctx.get_scene("//sim:harbour")
    assert scene.world_facts(ctx) == HARBOUR_FACTS
    assert scene.medium_reference() == ":water"
    assert scene.world_references() == {"medium": ":water", "surface": ":air", "ground": ":seabed"}
    # And an exporter that states physics is handed all of it.
    assert request_for(ctx, scene, properties=True)["world"] == HARBOUR_FACTS


@pytest.mark.parametrize(
    "declared, same_as",
    [
        # A reference is what it was, and one beside no velocity, or beside none of it, is the same world.
        ({"medium": "{material: ':water'}"}, {"medium": "':water'"}),
        ({"medium": "{material: ':water', velocity: [0, 0, 0]}"}, {"medium": "':water'"}),
        ({"medium": "{material: ':water', velocity: null}"}, {"medium": "':water'"}),
    ],
)
def test_one_world_is_said_one_way_however_it_is_written(tmp_path, declared, same_as):
    ctx = package(tmp_path, {"one": declared, "other": same_as}, MATERIALS)
    facts = [ctx.get_scene("//sim:" + name).world_facts(ctx) for name in ("one", "other")]
    assert facts[0] == facts[1] == {"medium": {"material": "//sim:water", "density": 999.1, "viscosity": 0.001138}}


@pytest.mark.parametrize(
    "declared, said",
    [
        ({"medium": {"velocity": [1, 0, 0]}}, "'medium' names no 'material'"),
        ({"medium": {"material": ":water", "speed": 3}}, "'medium' does not take 'speed'"),
        ({"medium": {"material": ":water", "velocity": 5}}, "'medium: velocity' is a vector of three numbers in m/s"),
        ({"medium": ":water", "surface": 0}, "'surface' is where the medium ends"),
        ({"medium": ":water", "surface": None}, "'surface' is declared but empty"),
        ({"medium": ":water", "surface": {"above": ":air"}}, "'surface: height' is a number, in mm"),
        ({"medium": ":water", "surface": {"height": 0, "below": ":air"}}, "'surface' does not take 'below'"),
        ({"surface": {"height": 0}}, "the scene states no 'medium'"),
        ({"ground": {"height": "low"}}, "'ground: height' is a number"),
        ({"ground": {"height": True}}, "'ground: height' is a number"),
        ({"ground": {"height": 0, "material": 7}}, "'ground: material' is a material reference"),
    ],
)
def test_a_world_that_cannot_be_read_is_an_error_naming_what(declared, said):
    with pytest.raises(scene_world.WorldError, match="//sim:x: .*") as raised:
        scene_world.facts(None, "//sim", declared, "//sim:x")
    assert said in str(raised.value)


def test_a_material_of_the_world_that_is_not_there_is_said_with_what_it_is_of(tmp_path):
    ctx = package(
        tmp_path,
        {
            "over": {"medium": "':water'", "surface": "{height: 0, above: ':gas'}"},
            "floor": {"ground": "{height: 0, material: ':mud'}"},
        },
        MATERIALS,
    )
    for name, said in (("over", "above its surface is '//sim:gas'"), ("floor", "its ground is made of '//sim:mud'")):
        with pytest.raises(scene_world.WorldError, match=said + ", and no material answers"):
            ctx.get_scene("//sim:" + name).world_facts(ctx)


def test_info_says_where_the_medium_ends_and_what_the_floor_is(tmp_path):
    ctx = package(tmp_path, {"harbour": HARBOUR, "pond": {"medium": "':water'", "surface": "{height: 10}"}}, MATERIALS)
    info = ctx.get_scene("//sim:harbour").shape_info(ctx)
    assert info["Medium"]["Velocity"] == "0.5, 0, 0 m/s (0.5 m/s)"
    assert (info["Surface"]["Height"], info["Surface"]["Above"]["Density"]) == ("0 mm", "1.225 kg/m^3")
    assert info["Ground"]["Height"] == "-4000 mm" and info["Ground"]["Material"]["Density"] == "1900 kg/m^3"
    assert ctx.get_scene("//sim:pond").shape_info(ctx)["Surface"] == {"Height": "10 mm", "Above": "a vacuum"}


def test_the_schema_takes_a_world_as_partcad_reads_one():
    def errors(**declared):
        return schema_errors({"scenes": {"harbour": {"type": "assy", **declared}}})

    assert not errors(
        medium={"material": ":seawater", "velocity": [0.5, 0, 0]},
        surface={"height": 0, "above": ":air"},
        ground={"height": -4000, "material": ":seabed"},
    )
    assert errors(medium={"velocity": [1, 0, 0]}) and errors(surface={"above": ":air"}) and errors(ground={})
    assert errors(medium={"material": ":water", "velocity": 5}) and errors(ground={"height": 0, "depth": 1})


def test_an_engine_is_refused_a_world_it_does_not_say_it_reads(tmp_path, monkeypatch):
    """What it is not told of it would not say either: the run would be of another world."""
    context, part = simulating(tmp_path, HARBOUR)
    project = context.get_project("//sim")
    for name, facts in (("air", {"density": 1.2}), ("seabed", {"mu": 0.5})):
        project.material_configs[name] = {"name": name, **facts}
    worlds = handed(monkeypatch)
    (entry,) = simulation.of_shape(part)
    plugin = project.config_obj["simulation"]["toy"]

    refused = asyncio.run(simulation.run_async(context, part, "part", entry))
    assert refused.misconfigured and worlds == []
    assert refused.error == (
        "the scene '//sim:tank' states a 'medium' that moves ('velocity'), a 'surface' and a 'ground', and //sim:toy "
        "does not read them (its 'reads:' lists nothing): it would answer as if the medium were at rest, it were "
        "everywhere and the floor were whatever it has of its own. Name an implementation that reads 'wind', 'surface' and 'ground', or a "
        "scene without"
    ), refused.error
    plugin["reads"] = ["wind", "ground"]
    assert "states a 'surface', and" in asyncio.run(simulation.run_async(context, part, "part", entry)).error
    plugin["reads"] = ["wind", "surface", "ground"]
    assert asyncio.run(simulation.run_async(context, part, "part", entry)).error is None
    assert set(worlds[0]) == {"gravity", "medium", "surface", "ground"}


def test_a_world_that_states_what_every_engine_reads_is_refused_to_none(tmp_path, monkeypatch):
    context, part = simulating(tmp_path, {"medium": "{material: ':water', velocity: [0, 0, 0]}"})
    worlds = handed(monkeypatch)
    (entry,) = simulation.of_shape(part)
    assert asyncio.run(simulation.run_async(context, part, "part", entry)).error is None
    assert worlds == [{"medium": {"material": "//sim:water", "density": 999.1, "viscosity": 0.001138}}]


# --- the world around an object, of a flow ---------------------------------------


FLOW = """
cae:
  tunnel: {path: solve.py, extension: glb, reads: [domain.around]}
  basin: {path: solve.py, extension: glb, reads: [domain.around, surface]}
parts:
  hull:
    type: step
    path: hull.step
    cfd:
      blown:
        implementation: ":basin"
        domain: around
        %s
"""


def flowing(tmp_path, stated, **scenes):
    """A part asked what flows around it, as 'stated' says, in a package with 'scenes'."""
    ctx = package(tmp_path, scenes or {"harbour": HARBOUR}, MATERIALS, FLOW % stated)
    for name in ("hull.step", "solve.py"):
        (tmp_path / "workspace" / name).write_text("", encoding="utf-8")
    part = ctx.get_part("//sim:hull")
    [scenario] = cae.of_shape(part, cae.CFD)
    return ctx, part, scenario


def test_a_flow_around_an_object_is_asked_in_the_world_its_scenario_names(tmp_path):
    ctx, part, scenario = flowing(tmp_path, "scene: ':harbour'")
    assert asyncio.run(part._analysis_world_async(ctx, scenario.conditions())) == HARBOUR_FACTS
    # The scenario's own medium is over the scene's, whole.
    ctx, part, scenario = flowing(tmp_path, "scene: ':harbour'\n        medium: ':air'")
    air = {"material": "//sim:air", "density": 1.225, "viscosity": 1.8e-05}
    world = asyncio.run(part._analysis_world_async(ctx, scenario.conditions()))
    assert world == {**HARBOUR_FACTS, "medium": air}
    ctx, part, scenario = flowing(tmp_path, "medium: {material: ':air', velocity: [3, 0, 0]}")
    world = asyncio.run(part._analysis_world_async(ctx, scenario.conditions()))
    assert world == {"medium": {**air, "velocity": [3.0, 0.0, 0.0]}}


@pytest.mark.parametrize(
    "stated, said",
    [
        ("desc: Nothing", "names no 'medium:' and no 'scene:': name the fluid, as 'medium:'"),
        ("scene: ':empty'", "its scene ':empty' is a vacuum"),
        ("scene: ':nowhere'", "names '//sim:nowhere', and there is no such scene"),
        ("medium: ':gas'", "'cfd: blown:': the scene is filled with '//sim:gas', and no material answers"),
    ],
)
def test_there_is_no_flow_around_an_object_in_nothing(tmp_path, stated, said):
    ctx, part, scenario = flowing(tmp_path, stated, empty={})
    with pytest.raises(cae.CaeConfigError) as raised:
        asyncio.run(part._analysis_world_async(ctx, scenario.conditions()))
    assert said in str(raised.value)


@pytest.mark.parametrize("domain", ["", "domain: self", "domain: inside"])
def test_only_a_flow_around_an_object_has_a_world(domain):
    section = yaml.safe_load("{load: {inlet: 1 N}, medium: ':air', %s}" % domain)
    with pytest.raises(cae.CaeConfigError, match="takes 'medium:' with 'domain: around' alone"):
        cae.AnalysisConfig(cae.CFD, section, name="x")


def test_a_scenario_may_still_be_called_medium():
    """The names a scenario may have are the ones it could have before the section took these keys."""
    speeds = {name: {"load": {"inlet": force}} for name, force in (("low", "1 N"), ("medium", "2 N"), ("high", "3 N"))}
    assert [scenario.name for scenario in cae.declared(cae.CFD, speeds)] == ["low", "medium", "high"]
    assert not schema_errors({"parts": {"duct": {"type": "step", "cfd": speeds}}})


def test_a_flow_s_answer_turns_on_the_world_and_a_surface_is_read_or_refused(tmp_path, monkeypatch):
    def key(**harbour):
        ctx, part, _scenario = flowing(tmp_path, "scene: ':harbour'", harbour={**HARBOUR, **harbour})
        return asyncio.run(CaeTest(cae.CFD).cache_key_suffix(ctx, part))

    assert key() == key()
    assert key(medium="{material: ':water', velocity: [1, 0, 0]}") != key()

    ctx, part, _scenario = flowing(tmp_path, "scene: ':harbour'")
    part.config["cfd"]["blown"]["implementation"] = ":tunnel"
    with pytest.raises(cae.CaeConfigError, match="the world of 'cfd: blown:' states a 'surface', and //sim:tunnel"):
        asyncio.run(part.analyze_async(ctx, cae.CFD))
    # A medium that moves and a floor are what a flow is asked about: nobody has to say they are read.
    scene = ctx.get_scene("//sim:harbour")
    scene.config.pop("surface")

    async def built(*_args, **_kwargs):
        raise LookupError("asked")

    monkeypatch.setattr(type(part), "get_wrapped", built)
    with pytest.raises(cae.CaeFailed, match="asked"):
        asyncio.run(part.analyze_async(ctx, cae.CFD))


def test_what_an_engine_reads_is_its_word_and_no_parameter_of_it(tmp_path):
    context, part = simulating(tmp_path, {})
    context.get_project("//sim").config_obj["simulation"]["toy"]["reads"] = ["wind"]
    (entry,) = simulation.of_shape(part)
    impl = simulation.plugin_of(context, part, entry)
    assert impl.reads == {"wind"} and "reads" not in impl.parameters
    assert not schema_errors({"simulation": {"toy": {"path": "run.py", "reads": ["wind", "surface", "ground"]}}})
    assert schema_errors({"simulation": {"toy": {"path": "run.py", "reads": ["sea"]}}})


#
# The worlds PartCAD ships with
#

ROOT_CONFIG = """\
name: //
parts:
  block: {type: basic, cuboid: 10}
"""


@pytest.mark.parametrize(
    "name, density, viscosity, ground, surface",
    [
        ("air", 1.225, 1.78938e-5, None, None),
        ("ground-air", 1.225, 1.78938e-5, 0.0, None),
        ("road", 1.225, 1.78938e-5, 0.0, None),
        ("water", 999.1026, 1.138e-3, None, None),
        ("sea", 1026.021, 1.22e-3, None, 0.0),
    ],
)
def test_a_world_partcad_ships_with_is_one_whatever_the_package_depends_on(
    tmp_path, name, density, viscosity, ground, surface
):
    (tmp_path / "partcad.yaml").write_text(ROOT_CONFIG)
    ctx = pc.Context(root_path=str(tmp_path), user_config=pc.user_config)
    scene = ctx.get_scene("//builtin/scene:%s;subject=//:block,subject_kind=part" % name)
    world = scene.world_facts(ctx)
    assert (world["medium"]["density"], world["medium"]["viscosity"]) == (density, viscosity)
    assert world["gravity"] == [0, 0, -9.81]
    assert (world.get("ground") or {}).get("height") == ground
    # No floor of theirs says what it is made of: a grip is a number of the two.
    assert (world.get("ground") or {}).get("friction") is None
    assert (world.get("surface") or {}).get("height") == surface
    if surface is not None:
        assert world["surface"]["above"]["density"] == 1.225


def test_the_worlds_partcad_ships_with_are_written_as_the_schema_has_it():
    path = os.path.join(os.path.dirname(pc.__file__), "builtin", "scene", "partcad.yaml")
    with open(path, encoding="utf-8") as f:
        assert not schema_errors(yaml.safe_load(f))


#
# A wind that is slower near the ground
#


@pytest.mark.parametrize(
    "profile, expected",
    [
        # ln(3.05 / 0.05) / ln(10.05 / 0.05), and (3 / 10) ** 0.25.
        ({"height": 10000, "roughness": 50, "minimum": 0}, {0: 0.0, 3000: 0.775153, 10000: 1.0, 20000: 1.130231}),
        ({"height": 10000, "exponent": 0.25, "minimum": 0}, {0: 0.0, 3000: 0.740083, 10000: 1.0, 20000: 1.189207}),
        # No slower than at 2 m, which EN 1991-1-4 has over grass: ln(2.05 / 0.05) / ln(10.05 / 0.05).
        ({"height": 10000, "roughness": 50}, {0: 0.700237, 1000: 0.700237, 2000: 0.700237, 3000: 0.775153}),
        ({"height": 10000, "exponent": 0.25, "minimum": 4572}, {0: 0.822293, 4572: 0.822293, 10000: 1.0}),
        (None, {0: 1.0, 3000: 1.0}),
    ],
)
def test_how_much_of_its_speed_a_wind_has_near_the_ground(profile, expected):
    said = scene_world.profile_of(profile, "the scene")
    for height, part in expected.items():
        assert scene_world.part_of_speed(said, height) == pytest.approx(part, abs=1e-6)


@pytest.mark.parametrize(
    "roughness, minimum",
    # EN 1991-1-4:2005, table 4.1, and what is between two of its grounds, or rougher than all of them.
    [(3, 1000), (10, 1000), (50, 2000), (300, 5000), (1000, 10000), (30, 2000), (100, 5000), (2000, 10000)],
)
def test_the_least_a_wind_is_held_to_goes_with_the_ground(roughness, minimum):
    said = scene_world.profile_of({"height": 10000, "roughness": roughness}, "the scene")
    assert said == {"height": 10000.0, "roughness": float(roughness), "minimum": float(minimum)}
    # One that is stated lower than that is where it is stated, and a design may say its own.
    assert scene_world.profile_of({"height": 1500, "roughness": 50}, "the scene")["minimum"] == 1500.0
    assert scene_world.profile_of({"height": 10000, "roughness": 50, "minimum": 4000}, "the scene")["minimum"] == 4000.0


def test_what_the_law_is_beside_the_code_s_own():
    """EN 1991-1-4 has ln(z / z0), and nothing under z_min; here it is ln((z + z0) / z0), which is nought at the ground."""
    said = scene_world.profile_of({"height": 10000, "roughness": 50}, "the scene")
    code = {height: math.log(max(height, 2000) / 50) / math.log(10000 / 50) for height in (1000, 2000, 5000, 10000)}
    for height, part in code.items():
        mine = scene_world.part_of_speed(said, height)
        # Never less than the code's, and by no more than 0.6 %.
        assert 0.0 <= mine / part - 1.0 < 0.006
    # Without a least height a metre up there is 0.574 of it, where the code's is 0.696.
    bare = scene_world.profile_of({"height": 10000, "roughness": 50, "minimum": 0}, "the scene")
    assert scene_world.part_of_speed(bare, 1000) == pytest.approx(0.5741, abs=1e-4)
    assert code[1000] == pytest.approx(0.6962, abs=1e-4)


@pytest.mark.parametrize(
    "profile, why",
    [
        ({"height": 10000, "exponent": 0.2}, "state the 'minimum' height"),
        ({"height": 10000, "roughness": 50, "minimum": -1}, "a height in mm, or nought"),
        ({"height": 10000, "roughness": 50, "minimum": 12000}, "no higher than the 'height'"),
        ({"height": 10000}, "one of two laws"),
        ({"height": 10000, "roughness": 50, "exponent": 0.2}, "one of two laws"),
        ({"roughness": 50}, "at which 'height'"),
        ({"height": 10000, "roughness": 0}, "more than nought"),
        ({"height": 100, "roughness": 300}, "less than the 'height'"),
        ({"height": 10000, "exponent": 1.5, "minimum": 0}, "less than 1"),
        ({"height": 10000, "roughnes": 50}, "does not take 'roughnes'"),
        (0.2, "in mm over the ground"),
    ],
)
def test_a_profile_that_is_neither_law_is_refused_by_partcad_and_by_the_schema(profile, why):
    scene = {"medium": {"material": ":air", "velocity": [20, 0, 0], "profile": profile}, "ground": {"height": 0}}
    with pytest.raises(scene_world.WorldError, match=why):
        scene_world.medium_of(scene)
    # One a schema cannot say: two numbers held to each other.
    refused = schema_errors({"scenes": {"field": {"type": "assy", **scene}}})
    assert bool(refused) is ("the 'height'" not in why or "at which" in why)


def test_a_wind_with_a_profile_is_handed_over_and_needs_a_ground_and_a_reader(tmp_path):
    field = {
        "medium": {
            "material": "//builtin/scene:air",
            "velocity": [20, 0, 0],
            "profile": {"height": 10000, "roughness": 50},
        },
        "ground": {"height": 0},
    }
    assert not schema_errors({"scenes": {"field": {"type": "assy", **field}}})
    (tmp_path / "partcad.yaml").write_text(ROOT_CONFIG)
    ctx = pc.Context(root_path=str(tmp_path), user_config=pc.user_config)
    world = scene_world.facts(ctx, "//", field, "the scene")
    assert world["medium"]["profile"] == {"height": 10000.0, "roughness": 50.0, "minimum": 2000.0}
    assert scene_world.needs(world) == {"wind", "profile", "ground"}
    said = scene_world.unread_by(scene_world.needs(world), ["wind", "ground"], "the scene 'field'", "//x:engine")
    assert "slower near the ground" in said and "reads 'profile'" in said
    # Of a medium at rest it says nothing.
    still = {**field, "medium": {**field["medium"], "velocity": [0, 0, 0]}}
    assert scene_world.needs(scene_world.facts(ctx, "//", still, "the scene")) == {"ground"}
    del field["ground"]
    with pytest.raises(scene_world.WorldError, match="there is no 'ground'"):
        scene_world.facts(ctx, "//", field, "the scene")
