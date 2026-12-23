#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How a scene is seen: the background it states and the lighting it is lit by.

Both are optional, and what a scene leaves unsaid - and how anything that is no
scene is seen - is PartCAD's defaults, which the IDE keeps a copy of. So the
tests below are as much about what is *not* sent for a scene that states
nothing as about what is sent for one that does: a show and a picture of such a
scene are the ones they always were.

Nothing here runs a sandbox or a browser. What reaches the viewer is what
'viewer.show()' is called with, and what reaches a picture is the request
'_output_request()' builds; 'tests/ide/test_viewer_render.py' draws the look.
"""

import asyncio
import os
import re
import sys
import types

import jsonschema
import pytest

import partcad as pc
from partcad import output, scene_look, shape, viewer
from partcad_ide_client import protocol
from partcad_utils import assy_lint

RENDER_DIR = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
WRAPPERS_DIR = os.path.join(os.path.dirname(pc.__file__), "wrappers")
for directory in (WRAPPERS_DIR, RENDER_DIR):
    if directory not in sys.path:
        sys.path.append(directory)

import render_raster  # noqa: E402
import render_video  # noqa: E402

REPOSITORY = os.path.join(os.path.dirname(__file__), "..", "..", "..")
LOOK_TS = os.path.join(REPOSITORY, "ide", "vscode", "src", "webview", "look.ts")


def package(tmp_path, scenes, extra=""):
    """A package '//sim' holding 'scenes', each an empty 'assy' scene with whatever else it declares (YAML lines)."""
    root = tmp_path / "workspace"
    root.mkdir(exist_ok=True)
    (root / "empty.assy").write_text("links:\n  []\n", encoding="utf-8")
    lines = ["name: //sim", "scenes:"]
    for scene_name, declared in scenes.items():
        lines += ["  %s:" % scene_name, "    type: assy", "    path: empty.assy"]
        lines += ["    " + line for line in declared.splitlines()]
    (root / "partcad.yaml").write_text("\n".join(lines) + "\n" + extra, encoding="utf-8")
    return pc.Context(str(root))


def facts(config):
    return scene_look.facts(config, "//sim:bench")


#
# What a declaration means
#


def test_a_scene_that_states_nothing_has_no_look_of_its_own():
    assert facts({}) is None
    assert scene_look.resolved(None) == scene_look.defaults()


@pytest.mark.parametrize(
    "declared, colour",
    [
        ("#20232a", "#20232A"),
        ("slategray", "#708090"),
        ("rgb(32 35 42)", "#20232A"),
        ([0.7, 0.7, 0.7], "#B3B3B3"),
        ([0, 0, 0, 1], "#000000"),
    ],
)
def test_a_background_is_any_colour_and_comes_out_as_hex(declared, colour):
    assert facts({"background": declared}) == {"background": colour}


@pytest.mark.parametrize("declared", ["#20232a80", [0.1, 0.2, 0.3, 0.5], "transparent"])
def test_a_background_is_opaque(declared):
    with pytest.raises(scene_look.LookError, match="opaque"):
        facts({"background": declared})


@pytest.mark.parametrize("declared", ["no-such-colour", [1, 2, 3], [0.5, 0.5], 7, "", None, [True, 0, 0]])
def test_a_background_that_is_no_colour_is_refused_naming_the_scene(declared):
    with pytest.raises(scene_look.LookError, match="//sim:bench"):
        facts({"background": declared})


def test_a_background_may_name_a_catalogued_colour(tmp_path):
    ctx = package(
        tmp_path,
        {"bench": "background: ':wall'"},
        extra="colors:\n  wall:\n    display: '#D9D4C7'\n",
    )
    assert ctx.get_scene("//sim:bench").look_facts(ctx) == {"background": "#D9D4C7"}


def referring_packages(tmp_path):
    """'//sim/a:base', seen against the 'wall' of '//sim/a', and scenes of '//sim' - which has a 'wall' of its own - referring to it."""
    root = tmp_path / "workspace"
    (root / "a").mkdir(parents=True)
    (root / "a" / "empty.assy").write_text("links:\n  []\n", encoding="utf-8")
    (root / "a" / "partcad.yaml").write_text(
        "colors:\n  wall:\n    display: '#D9D4C7'\n"
        "scenes:\n  base:\n    type: assy\n    path: empty.assy\n"
        "    background: ':wall'\n    lighting: {studio: 0.5, ambient: ':wall'}\n",
        encoding="utf-8",
    )
    (root / "partcad.yaml").write_text(
        "name: //sim\n"
        "dependencies:\n  a:\n    type: local\n    path: a\n"
        "colors:\n  wall:\n    display: '#000080'\n"
        "scenes:\n"
        "  copy:\n    type: alias\n    source: //sim/a:base\n"
        "  enriched:\n    type: enrich\n    source: //sim/a:base\n"
        "  restated:\n    type: enrich\n    source: //sim/a:base\n    background: ':wall'\n"
        "  relit:\n    type: alias\n    source: //sim/a:base\n    lighting: {studio: 0}\n",
        encoding="utf-8",
    )
    return pc.Context(str(root))


SOURCE_LOOK = {"background": "#D9D4C7", "lighting": {"studio": 0.5, "ambient": "#D9D4C7"}}


@pytest.mark.parametrize("name", ["copy", "enriched"])
def test_a_scene_that_refers_to_another_is_seen_as_that_one_is(tmp_path, name):
    """Its colours named by reference the ones of the package that named them, not of the one referring to it."""
    ctx = referring_packages(tmp_path)
    assert ctx.get_scene("//sim:%s" % name).look_facts(ctx) == SOURCE_LOOK


def test_a_reference_is_seen_as_it_says_itself_over_what_it_refers_to(tmp_path):
    ctx = referring_packages(tmp_path)
    # Its own ':wall' is its own package's.
    assert ctx.get_scene("//sim:restated").look_facts(ctx) == {**SOURCE_LOOK, "background": "#000080"}
    # Key by key, as an enrich's declaration is laid over its source's: lit as it says, and only so.
    assert ctx.get_scene("//sim:relit").look_facts(ctx) == {"background": "#D9D4C7", "lighting": {"studio": 0.0}}


def test_what_a_reference_replaces_is_not_resolved(tmp_path):
    """A source seen against a colour nothing answers to is refused; a reference stating its own background is not."""
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "empty.assy").write_text("links:\n  []\n", encoding="utf-8")
    (root / "partcad.yaml").write_text(
        "name: //sim\n"
        "scenes:\n"
        "  base:\n    type: assy\n    path: empty.assy\n"
        "    background: ':missing'\n    lighting: {lights: [{type: nowhere}]}\n"
        "  copy:\n    type: alias\n    source: base\n    background: '#20232A'\n    lighting: {studio: 0}\n"
        "  enriched:\n    type: enrich\n    source: base\n    background: '#20232A'\n"
        "  bare:\n    type: alias\n    source: base\n",
        encoding="utf-8",
    )
    ctx = pc.Context(str(root))

    assert ctx.get_scene("//sim:copy").look_facts(ctx) == {"background": "#20232A", "lighting": {"studio": 0.0}}
    # What it does not replace is still the source's, and still refused.
    with pytest.raises(scene_look.LookError, match="//sim:base"):
        ctx.get_scene("//sim:enriched").look_facts(ctx)
    with pytest.raises(scene_look.LookError, match="//sim:base"):
        ctx.get_scene("//sim:bare").look_facts(ctx)


def test_lighting_states_only_what_it_says():
    """So whatever it leaves unsaid is the viewer's to fill in, from its settings or PartCAD's defaults."""
    assert facts({"lighting": {"studio": 0.5}}) == {"lighting": {"studio": 0.5}}
    assert facts({"lighting": {"studio": False}}) == {"lighting": {"studio": 0.0}}
    assert facts({"lighting": {"ambient": "#404040"}}) == {"lighting": {"ambient": "#404040"}}
    assert facts({"lighting": {"lights": None}}) == {"lighting": {"lights": []}}
    assert facts({"lighting": {}}) == {"lighting": {}}


def test_a_light_is_filled_in_whole():
    (point,) = facts({"lighting": {"lights": [{"position": [0, 0, 500]}]}})["lighting"]["lights"]
    assert point == {"type": "point", "color": "#FFFFFF", "intensity": 1.0, "position": [0.0, 0.0, 500.0]}

    (sun,) = facts({"lighting": {"lights": [{"type": "directional", "direction": [0, 0, -2]}]}})["lighting"]["lights"]
    assert sun == {"type": "directional", "color": "#FFFFFF", "intensity": 1.0, "direction": [0.0, 0.0, -1.0]}

    (spot,) = facts({"lighting": {"lights": [{"type": "spot", "position": [1, 2, 3], "range": 900}]}})["lighting"][
        "lights"
    ]
    assert spot == {
        "type": "spot",
        "color": "#FFFFFF",
        "intensity": 1.0,
        "position": [1.0, 2.0, 3.0],
        "range": 900.0,
        "direction": list(scene_look.DEFAULT_LIGHT_DIRECTION),
        "angle": scene_look.DEFAULT_SPOT_ANGLE,
        "penumbra": scene_look.DEFAULT_SPOT_PENUMBRA,
    }


@pytest.mark.parametrize(
    "light, match",
    [
        ({"type": "sun"}, "'type' is one of"),
        ({"type": "point"}, "shines from a 'position'"),
        ({"type": "directional", "position": [0, 0, 1]}, "has no 'position'"),
        ({"type": "point", "position": [0, 0, 1], "angle": 30}, "takes type, color, intensity, position, range"),
        ({"position": [0, 0, 1], "range": 0}, "reaches nothing"),
        ({"position": [0, 0, 1], "intensity": -1}, "'intensity' is 0 or more"),
        ({"type": "spot", "position": [0, 0, 1], "angle": 0}, "lights nothing"),
        ({"type": "spot", "position": [0, 0, 1], "angle": 120}, "'angle' is from 0 to 90"),
        ({"type": "spot", "position": [0, 0, 1], "penumbra": 2}, "'penumbra' is from 0 to 1"),
        ({"type": "directional", "direction": [0, 0, 0]}, "no way"),
        ({"position": [0, 0]}, r"is \[x, y, z\]"),
        ({"position": [0, 0, 1], "color": "#FFFFFF80"}, "opaque"),
        ("lamp", "is a mapping"),
    ],
)
def test_a_light_that_is_no_light_is_refused_saying_which_and_why(light, match):
    with pytest.raises(scene_look.LookError, match="'lights' entry 1"):
        try:
            facts({"lighting": {"lights": [light]}})
        except scene_look.LookError as e:
            assert re.search(match, str(e)), str(e)
            raise


@pytest.mark.parametrize(
    "lighting, match",
    [
        ("bright", "is a mapping"),
        ({"sun": 1}, "not sun"),
        ({"studio": -1}, "0 or more"),
        ({"studio": "on"}, "is a number"),
        ({"lights": {"type": "point"}}, "is a list of lights"),
    ],
)
def test_a_lighting_that_is_no_lighting_is_refused(lighting, match):
    with pytest.raises(scene_look.LookError, match=match):
        facts({"lighting": lighting})


def test_what_a_scene_says_is_laid_over_the_defaults():
    look = scene_look.resolved({"background": "#20232A", "lighting": {"studio": 0.25}})
    assert look == {
        "background": "#20232A",
        "lighting": {"studio": 0.25, "ambient": scene_look.DEFAULT_AMBIENT, "lights": []},
    }


def test_info_says_how_a_scene_is_seen(tmp_path):
    ctx = package(
        tmp_path,
        {
            "bench": "\n".join(
                [
                    "background: '#20232A'",
                    "lighting:",
                    "  studio: 0",
                    "  ambient: '#202020'",
                    "  lights:",
                    "    - {type: spot, position: [0, 0, 2000], intensity: 2}",
                ]
            )
        },
    )
    info = ctx.get_scene("//sim:bench").shape_info(ctx)
    assert info["Background"] == "#20232A"
    assert info["Lighting"] == "no studio lights; #202020 ambient light; a #FFFFFF spot light of 2"


def test_info_of_a_broken_look_says_what_is_wrong_rather_than_failing(tmp_path):
    ctx = package(tmp_path, {"bench": "background: no-such-colour"})
    info = ctx.get_scene("//sim:bench").shape_info(ctx)
    assert any("'background' is a colour" in error for error in info["Errors"])


def test_lighting_a_scene_otherwise_rebuilds_nothing():
    assert {"background", "lighting"} <= shape._NON_GEOMETRIC_CONFIG_KEYS


#
# The schema
#


def schema_errors(config):
    schema = assy_lint.get_schema(assy_lint.PARTCAD_SCHEMA)
    return [error.message for error in jsonschema.Draft7Validator(schema).iter_errors(config)]


def scene(**declared):
    return {"scenes": {"bench": {"type": "assy", "path": "empty.assy", **declared}}}


def test_the_schema_takes_a_background_and_a_lighting_on_a_scene():
    assert not schema_errors(
        scene(
            background=[0.1, 0.1, 0.12],
            lighting={
                "studio": 0.5,
                "ambient": "#202020",
                "lights": [
                    {"type": "directional", "direction": [0, -1, -1], "color": "#FFF4E0", "intensity": 0.8},
                    {"type": "spot", "position": [0, 0, 2000], "range": 4000, "angle": 30, "penumbra": 0.2},
                    {"position": [500, 0, 800]},
                ],
            },
        )
    )


@pytest.mark.parametrize(
    "declared",
    [
        {"background": [2, 0, 0]},
        {"background": [0.5, 0.5]},
        {"lighting": {"studio": -1}},
        {"lighting": {"lights": [{"type": "sun"}]}},
        {"lighting": {"lights": [{"position": [0, 0, 1], "brightness": 3}]}},
        {"lighting": {"glow": 1}},
    ],
)
def test_the_schema_refuses_what_is_no_look(declared):
    assert schema_errors(scene(**declared))


#
# PartCAD's defaults, and the IDE's copy of them
#


@pytest.mark.parametrize(
    "name, value",
    [
        ("DEFAULT_BACKGROUND", scene_look.DEFAULT_BACKGROUND),
        ("DEFAULT_STUDIO", scene_look.DEFAULT_STUDIO),
        ("DEFAULT_AMBIENT", scene_look.DEFAULT_AMBIENT),
    ],
)
def test_the_ide_sees_by_the_same_defaults(name, value):
    """A webview cannot import Python, so 'look.ts' keeps a copy; this is what keeps the copy honest."""
    with open(LOOK_TS, encoding="utf-8") as f:
        source = f.read()
    (declared,) = re.findall(r"^export const %s = (.+);$" % name, source, re.MULTILINE)
    if isinstance(value, str):
        assert declared == "'%s'" % value
    else:
        assert float(declared) == value


def test_a_video_stands_against_the_same_default_as_the_3d_view():
    assert render_video.DEFAULT_BACKGROUND == scene_look.DEFAULT_BACKGROUND


#
# What reaches the 3D view
#


def capture_show(monkeypatch):
    shown = {}

    async def fake_show(ctx, tree, **kwargs):
        shown.update(kwargs)
        return True

    async def fake_tree(self, *args, **kwargs):
        return {"name": "//sim:bench", "label": "bench"}

    monkeypatch.setattr(viewer, "show", fake_show)
    monkeypatch.setattr(shape.Shape, "get_representation", fake_tree)
    return shown


def test_a_scene_is_shown_with_the_look_it_states(tmp_path, monkeypatch):
    shown = capture_show(monkeypatch)
    ctx = package(tmp_path, {"bench": "background: '#20232A'\nlighting: {studio: 0.5}"})

    asyncio.run(ctx.get_scene("//sim:bench").show_async(ctx))

    assert shown["look"] == {"background": "#20232A", "lighting": {"studio": 0.5}}


def test_a_scene_that_states_nothing_is_shown_as_anything_else_is(tmp_path, monkeypatch):
    shown = capture_show(monkeypatch)
    ctx = package(tmp_path, {"bench": ""})

    asyncio.run(ctx.get_scene("//sim:bench").show_async(ctx))

    assert shown["look"] is None


def test_a_broken_look_is_said_and_the_scene_is_still_shown(tmp_path, monkeypatch, caplog):
    shown = capture_show(monkeypatch)
    ctx = package(tmp_path, {"bench": "background: no-such-colour"})

    asyncio.run(ctx.get_scene("//sim:bench").show_async(ctx))

    assert shown["look"] is None
    assert "'background' is a colour" in caplog.text


def test_the_look_travels_to_the_ide_under_its_own_key(monkeypatch):
    sent = []

    class Client:
        class ViewerNotAvailable(Exception):
            pass

        def show(self, obj, **kwargs):
            sent.append(kwargs)
            return {"type": "ack", "ok": True}

    monkeypatch.setattr(viewer, "_client", lambda: Client())
    tree = {"name": "//sim:bench", "label": "bench", "gltf": "x"}

    # 'show' remembers what it last showed, to keep the camera on a show of it again.
    monkeypatch.setattr(viewer, "_previously_displayed", None)
    asyncio.run(viewer.show(object(), tree, name="bench", look={"background": "#20232A"}))
    asyncio.run(viewer.show(object(), tree, name="bench"))

    assert sent[0]["look"] == {"background": "#20232A"}
    # Nothing at all for a shape that says nothing, so an IDE from before the
    # key is sent what it always was.
    assert "look" not in sent[1]
    assert protocol.KEY_LOOK == "look"


#
# What reaches a picture
#


def request_for(ctx, subject, look, parameters=None):
    """What an implementation would be handed for 'subject', its file type saying 'look: true' or not."""
    impl = types.SimpleNamespace(
        parameters=dict(parameters or {}), config={}, script=None, look=look, section="render", format_name="png"
    )
    return asyncio.run(subject._output_request(ctx, {"name": "envelope"}, impl, {}))


@pytest.fixture(autouse=True)
def nothing_configured(monkeypatch):
    """This machine's configuration says nothing about the look, whatever the one running the tests says.

    Both configurations a test here meets: PartCAD's, and the one a 'Context'
    made with none is given, which is another ('Context.__init__').
    """
    import inspect

    from partcad.context import Context

    default = inspect.signature(Context.__init__).parameters["user_config"].default
    for config in (pc.user_config, default):
        monkeypatch.setattr(config, "look", None, raising=False)


def test_a_picture_that_takes_a_look_is_handed_the_scene_s_background_and_lighting(tmp_path):
    ctx = package(tmp_path, {"bench": "background: '#20232A'\nlighting: {studio: 0.5}"})

    request = request_for(ctx, ctx.get_scene("//sim:bench"), look=True)

    # And its lighting: a shaded picture is lit as the 3D view lights it.
    assert request[output.LOOK_KEY] == {"background": "#20232A", "lighting": {"studio": 0.5}}
    assert output.LOOK_KEY == render_raster.LOOK_KEY


def test_a_scene_that_states_no_look_sends_nothing(tmp_path):
    """So a picture of it is the request it always was, and keeps the cached answer it had."""
    ctx = package(tmp_path, {"bench": ""})
    assert output.LOOK_KEY not in request_for(ctx, ctx.get_scene("//sim:bench"), look=True)


def test_a_picture_of_a_scene_s_compound_is_handed_the_scene_s_background(tmp_path):
    """'compound: true' draws the scene as one part, and a picture of that is still a picture of the scene."""
    from partcad import assembly_compound

    ctx = package(tmp_path, {"bench": "background: '#20232A'"})
    compound = assembly_compound.view(ctx.get_scene("//sim:bench"))

    assert compound is not ctx.get_scene("//sim:bench")
    assert request_for(ctx, compound, look=True)[output.LOOK_KEY] == {"background": "#20232A"}


@pytest.mark.parametrize(
    "export_, render_, look",
    [
        ({"look": True}, {"look": False}, False),
        ({"look": True}, {}, True),
        ({}, {"look": True}, True),
    ],
)
def test_a_file_type_s_own_section_says_whether_it_takes_a_look_false_included(export_, render_, look):
    """The 'export:' declaration of a file type is a fallback for what its 'render:' one leaves unsaid, and only that."""
    project = types.SimpleNamespace(config_obj={"export": {"png": export_}, "render": {"png": render_}})
    assert output.Implementation(output.RENDER, "png", {}, project).look is look


def test_a_file_type_that_takes_no_look_is_not_handed_one(tmp_path):
    ctx = package(tmp_path, {"bench": "background: no-such-colour"})
    # Not even resolved: a STEP file of the bench has no background to be wrong about.
    assert output.LOOK_KEY not in request_for(ctx, ctx.get_scene("//sim:bench"), look=False)


def test_a_picture_of_a_broken_look_is_refused(tmp_path):
    ctx = package(tmp_path, {"bench": "background: no-such-colour"})
    with pytest.raises(scene_look.LookError):
        request_for(ctx, ctx.get_scene("//sim:bench"), look=True)


def test_an_assembly_has_no_look_to_send(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "empty.assy").write_text("links:\n  []\n", encoding="utf-8")
    (root / "partcad.yaml").write_text("assemblies:\n  arm:\n    type: assy\n    path: empty.assy\n", encoding="utf-8")
    ctx = pc.Context(str(root))

    assert output.LOOK_KEY not in request_for(ctx, ctx.get_assembly("//:arm"), look=True)


def test_the_built_in_pictures_and_videos_take_a_look_and_nothing_else_does():
    ctx = pc.Context(".")
    builtin = output.builtin_project(ctx, output.RENDER)
    section = builtin.config_obj["render"]
    taking = sorted(name for name, declared in section.items() if isinstance(declared, dict) and declared.get("look"))
    videos = sorted(
        name for name, declared in section.items() if isinstance(declared, dict) and declared.get("container_format")
    )
    assert taking == sorted(["png", "jpeg"] + videos)
    # The implementing package's word, never handed to the script as an option.
    assert "look" in output.RESERVED_KEYS


@pytest.mark.parametrize(
    "request_, default, background",
    [
        ({}, None, None),
        ({}, "#1F1F1F", "#1F1F1F"),
        ({"look": {"background": "#20232A"}}, "#1F1F1F", "#20232A"),
        ({"look": {"background": "#20232A"}, "background": "#FFFFFF"}, "#1F1F1F", "#FFFFFF"),
        ({"look": "garbage"}, None, None),
    ],
)
def test_a_shaded_picture_is_drawn_on_its_own_background_else_the_scene_s(request_, default, background):
    assert render_raster.shaded_background(request_, default) == background


@pytest.mark.parametrize(
    "request_, rgb",
    [
        ({}, (255, 255, 255)),
        ({"look": {"background": "#20232A"}}, (32, 35, 42)),
        ({"look": {"background": "#20232A"}, "background": "#102030"}, (16, 32, 48)),
    ],
)
def test_a_shaded_png_of_a_scene_is_drawn_on_the_scene_s_background(request_, rgb):
    assert render_raster.Shaded(request_, 64, 64).background == rgb


#
# What this machine's configuration says: 'look' in it, under everything nearer
#


def test_the_configuration_s_look_is_read_from_its_file_and_each_variable_over_it():
    from partcad_utils import user_config

    section = {"background": "#FFFFFF", "lighting": {"ambient": "#101010"}}
    environ = {"PC_LOOK_LIGHTING_STUDIO": " 0.5 ", "PC_LOOK_BACKGROUND": ""}

    look = user_config.look_section(section, environ)

    assert look == {"background": "#FFFFFF", "lighting": {"ambient": "#101010", "studio": "0.5"}}
    # A copy: the file's section is not changed.
    assert section == {"background": "#FFFFFF", "lighting": {"ambient": "#101010"}}
    assert user_config.look_section(None, {}) is None
    assert user_config.look_section(None, {"PC_LOOK_LIGHTING_AMBIENT": "#202020"}) == {
        "lighting": {"ambient": "#202020"}
    }


def test_the_configuration_s_look_travels_to_the_daemon_as_the_caller_resolved_it(monkeypatch):
    from partcad_utils.user_config import UserConfig

    monkeypatch.setenv("PC_LOOK_BACKGROUND", "#102030")
    caller = UserConfig()
    assert caller.look["background"] == "#102030"
    sent = caller.to_dict()
    assert sent["look"]["background"] == "#102030"

    # The daemon's own variables are not laid over what the caller sent.
    monkeypatch.setenv("PC_LOOK_BACKGROUND", "#FF0000")
    assert UserConfig.from_dict(sent).look["background"] == "#102030"


def configured(look):
    return scene_look.configured(types.SimpleNamespace(look=look))


def test_the_configuration_s_look_is_a_scene_s_without_lights():
    assert configured(None) is None
    assert configured({"background": "slategray", "lighting": {"studio": "0.25", "ambient": [0.5, 0.5, 0.5]}}) == {
        "background": "#708090",
        "lighting": {"studio": 0.25, "ambient": "#808080"},
    }
    assert configured({"lighting": {"studio": "false"}}) == {"lighting": {"studio": 0.0}}


@pytest.mark.parametrize(
    "look, kept, said",
    [
        (
            {"background": "#1e1e1e80", "lighting": {"studio": 2}},
            {"lighting": {"studio": 2.0}},
            "'background' is opaque",
        ),
        ({"background": "#FFFFFF", "lighting": {"studio": "bright"}}, {"background": "#FFFFFF"}, "is a number"),
        ({"lighting": {"lights": [{"type": "point", "position": [0, 0, 1]}]}}, None, "places no 'lights'"),
        ({"backdrop": "#FFFFFF"}, None, "not 'backdrop'"),
        ("#FFFFFF", None, "is a mapping"),
    ],
)
def test_what_the_configuration_s_look_cannot_say_is_said_once_and_left_to_partcad(look, kept, said, caplog):
    scene_look._said.clear()
    assert configured(look) == kept
    assert configured(look) == kept
    assert caplog.text.count(said) == 1, caplog.text
    assert "the configuration's 'look'" in caplog.text


def test_a_scene_s_look_is_laid_over_the_configuration_s_field_by_field():
    below = {"background": "#FFFFFF", "lighting": {"studio": 0.5, "ambient": "#101010"}}
    assert scene_look.beneath(None, None) is None
    assert scene_look.beneath(None, below) == below
    assert scene_look.beneath({"lighting": {"studio": 0.0, "lights": []}}, below) == {
        "background": "#FFFFFF",
        "lighting": {"studio": 0.0, "ambient": "#101010", "lights": []},
    }
    assert scene_look.beneath({"background": "#20232A"}, below)["background"] == "#20232A"


def test_a_picture_of_anything_is_handed_the_configuration_s_look_under_a_scene_s(tmp_path, monkeypatch):
    ctx = package(tmp_path, {"bench": "lighting: {studio: 0.0}", "plain": ""})
    monkeypatch.setattr(
        ctx.user_config, "look", {"background": "#FFFFFF", "lighting": {"studio": 0.5, "ambient": "#101010"}}
    )

    bench = request_for(ctx, ctx.get_scene("//sim:bench"), look=True)
    plain = request_for(ctx, ctx.get_scene("//sim:plain"), look=True)

    assert bench[output.LOOK_KEY] == {"background": "#FFFFFF", "lighting": {"studio": 0.0, "ambient": "#101010"}}
    assert plain[output.LOOK_KEY] == {"background": "#FFFFFF", "lighting": {"studio": 0.5, "ambient": "#101010"}}
    # And not to a file type that draws no look.
    assert output.LOOK_KEY not in request_for(ctx, ctx.get_scene("//sim:plain"), look=False)


def test_a_file_type_s_own_lighting_is_read_as_a_scene_s(tmp_path):
    ctx = package(tmp_path, {"bench": ""})
    lighting = {"ambient": "slategray", "lights": [{"type": "directional", "direction": [0, 0, -2]}]}

    request = request_for(ctx, ctx.get_scene("//sim:bench"), look=True, parameters={"lighting": lighting})

    assert request["lighting"] == {
        "ambient": "#708090",
        "lights": [{"type": "directional", "color": "#FFFFFF", "intensity": 1.0, "direction": [0.0, 0.0, -1.0]}],
    }
    with pytest.raises(scene_look.LookError, match=r"//sim:bench: 'render: png'"):
        request_for(ctx, ctx.get_scene("//sim:bench"), look=True, parameters={"lighting": {"studio": "loud"}})


def test_a_show_carries_the_configuration_s_look_under_a_key_of_its_own(monkeypatch):
    sent = []

    class Client:
        class ViewerNotAvailable(Exception):
            pass

        def show(self, obj, **kwargs):
            sent.append(kwargs)
            return {"type": "ack", "ok": True}

    monkeypatch.setattr(viewer, "_client", lambda: Client())
    monkeypatch.setattr(viewer, "_previously_displayed", None)
    tree = {"name": "//sim:bench", "label": "bench", "gltf": "x"}
    ctx = types.SimpleNamespace(user_config=types.SimpleNamespace(look={"lighting": {"studio": 0.5}}))

    asyncio.run(viewer.show(ctx, tree, name="bench"))
    asyncio.run(viewer.show(object(), tree, name="bench"))

    assert sent[0]["configured_look"] == {"lighting": {"studio": 0.5}}
    assert sent[1]["configured_look"] is None
    assert protocol.KEY_CONFIGURED_LOOK == "configuredLook"


@pytest.mark.parametrize(
    "request_, lighting",
    [
        ({}, {}),
        ({"look": {"lighting": {"studio": 0.5, "ambient": "#101010"}}}, {"studio": 0.5, "ambient": "#101010"}),
        (
            {"look": {"lighting": {"studio": 0.5, "ambient": "#101010"}}, "lighting": {"studio": 2.0}},
            {"studio": 2.0, "ambient": "#101010"},
        ),
        ({"look": "garbage", "lighting": {"ambient": "#202020"}}, {"ambient": "#202020"}),
    ],
)
def test_a_shaded_picture_is_lit_by_its_own_lighting_over_its_look_s(request_, lighting):
    assert render_raster.lighting_of(request_) == lighting
    assert render_raster.Shaded(request_, 64, 64).fields().get("lighting", {}) == lighting


#
# How a shaded picture is lit
#


def _lit(lighting, normal=(0.0, 0.0, 1.0)):
    """The colour a white point at the middle of an object of radius 1, facing 'normal', is drawn in."""
    import numpy as np
    import raster_scene

    points = np.zeros((1, 3))
    normals = np.array([normal])
    eye = np.array([0.0, -3.0, 0.5])
    diffuse = raster_scene.diffuse(points, normals, 1.0, lighting) / np.pi
    return diffuse[0] + raster_scene.specular(points, normals, eye, 1.0, lighting)[0]


def test_partcad_s_lighting_is_the_rig_alone_and_grey():
    import numpy as np
    import raster_scene

    lit = _lit(raster_scene.Lighting())
    assert np.allclose(lit, _lit(None))
    assert np.allclose(lit, lit[0])
    assert raster_scene.Lighting.of(None).studio == 1.0


def test_the_studio_scales_the_rig_and_an_ambient_colour_is_drawn_in_its_colour():
    import numpy as np
    import raster_scene

    assert np.allclose(_lit(raster_scene.Lighting(studio=0.5)), _lit(raster_scene.Lighting()) * 0.5)
    # The studio off, a face under the ambient light alone is its colour times the light's.
    alone = _lit(raster_scene.Lighting.of({"studio": 0, "ambient": "#808040"}))
    assert np.allclose(alone, raster_scene.srgb_to_linear(np.array([0x80, 0x80, 0x40]) / 255.0))


def test_a_light_of_the_scene_s_own_draws_a_face_turned_to_it_in_its_colour():
    import numpy as np
    import raster_scene

    def only(light, normal=(0.0, 0.0, 1.0)):
        return _lit(raster_scene.Lighting.of({"studio": 0, "lights": [light]}), normal)

    red = raster_scene.srgb_to_linear(np.array([1.0, 0.0, 0.0]))
    sun = {"type": "directional", "color": "#FF0000", "intensity": 1.0, "direction": [0, 0, -1]}
    # Diffuse in its colour, and a highlight of it beside.
    assert only(sun)[0] >= red[0] and only(sun)[1:].max() == 0
    assert np.allclose(only(sun, (0.0, 0.0, -1.0)), 0)
    point = {"type": "point", "color": "#FF0000", "intensity": 1.0, "position": [0, 0, 2]}
    assert np.allclose(only(point), only(sun))
    # Out of its reach, and outside its cone, it lights nothing.
    assert np.allclose(only({**point, "range": 1.5}), 0)
    assert 0 < only({**point, "range": 3.0})[0] < only(point)[0]
    spot = {**point, "type": "spot", "direction": [0, 0, -1], "angle": 30, "penumbra": 0}
    assert np.allclose(only(spot), only(point))
    assert np.allclose(only({**spot, "position": [3, 0, 2]}), 0)


def test_a_scene_s_lights_stand_where_the_scene_says_whatever_the_object_is_centred_on():
    import numpy as np
    import raster_scene

    # A light 10 mm above the origin of a box whose middle is 100 mm away along X.
    lighting = raster_scene.Lighting.of(
        {"studio": 0, "lights": [{"type": "point", "color": "#FFFFFF", "intensity": 1.0, "position": [0, 0, 10]}]}
    )
    moved = lighting.moved(np.array([100.0, 0.0, 0.0]))
    assert np.allclose(moved.lights[0]["position"], [-100.0, 0.0, 10.0])
    assert np.allclose(lighting.lights[0]["position"], [0.0, 0.0, 10.0])


def test_a_sketch_is_looked_at_face_on_whatever_its_style():
    """Review D14: a sketch's SVG is face on ('render_svg.viewport_origin'), and its shaded PNG was drawn from the 3D
    view's corner - a filled face at a slant beside a plan. One viewpoint for a sketch: face on in both, unless one
    is asked; anything else is drawn from the 3D view's own corner, as before."""
    import raster_scene
    import render_svg

    sketch = render_raster.Shaded({"shape_kind": "sketch"}, 64, 64)
    assert sketch.origin == tuple(float(c) for c in render_svg.viewport_origin({"shape_kind": "sketch"}))
    assert sketch.up == tuple(float(c) for c in render_svg.viewport_up({"shape_kind": "sketch"}))
    assert (sketch.origin, sketch.up) == ((0.0, 0.0, 100.0), (0.0, 1.0, 0.0))
    part = render_raster.Shaded({"shape_kind": "part"}, 64, 64)
    assert (part.origin, part.up) == (tuple(raster_scene.VIEW_DIRECTION), tuple(raster_scene.UP))
    asked = render_raster.Shaded(
        {"shape_kind": "sketch", "viewport_origin": [0, -100, 0], "viewport_up": [0, 0, 1]}, 64, 64
    )
    assert (asked.origin, asked.up) == ((0.0, -100.0, 0.0), (0.0, 0.0, 1.0))
