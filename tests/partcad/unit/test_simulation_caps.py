#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a simulation plugin says it can do, and what a run makes of it.

A plugin is asked its 'caps' the way a provider is (see
'partcad.simulation.plugin_caps_async'): its script, through the wrapper every
run goes through, with '{"api": "caps"}'. The one question asked of the answer
is whether its engine applies friction face by face, which decides whether the
scene is exported with a friction per face or with one per part and a warning.

The plugin runs for real, in a "sandbox" that is this interpreter, as in
'test_sim_check.py': the wrapper and the script are the code under test, and
nothing is installed.
"""

import asyncio
import os
import sys
import types

import pytest

import partcad as pc
from partcad import output, process_output
from partcad import runtime as pc_runtime
from partcad import shape, simulation

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import wrapper_simulate  # noqa: E402

ANSWERS_CAPS = """
def process(path, request):
    if request.get("api") == "caps":
        with open(request["counter"], "a") as f:
            f.write("asked\\n")
        return {"success": True, "caps": {"friction": ["part", "face"]}}
    return {"success": True, "before": {}, "after": {}}
"""

# A plugin written before the question: whatever it is asked, it runs.
WRITTEN_BEFORE = """
def process(path, request):
    return {"success": True, "before": {"bodies": {}}, "after": {"bodies": {}}}
"""

FAILS = """
def process(path, request):
    raise RuntimeError("no scene file: %r" % request.get("scene_file"))
"""


class HostRuntime:
    """A sandbox that is this interpreter: the wrapper runs, nothing is installed."""

    def __init__(self):
        self.runs = 0

    def get_session(self, name):
        return None

    async def prepare_for_package(self, project, session=None):
        return None

    async def ensure_async(self, requirement, session=None):
        return None

    async def run_async(self, command, stdin="", cwd=None, session=None, timeout=None):
        self.runs += 1
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await process.communicate(pc_runtime.stdin_bytes(stdin))
        return process.returncode, process_output.answer(out), process_output.decode(err)


def plugin(tmp_path, monkeypatch, script, parameters=""):
    """A package declaring the simulation ':toy' run by 'script', and a context whose sandbox is this interpreter."""
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "toy.py").write_text(script, encoding="utf-8")
    (root / "partcad.yaml").write_text(
        "name: //sim\nsimulation:\n  toy:\n    path: toy.py\n    format: toyfmt\n%s" % parameters,
        encoding="utf-8",
    )
    ctx = pc.Context(str(root))
    runtime = HostRuntime()
    monkeypatch.setattr(ctx, "get_python_runtime", lambda *args, **kwargs: runtime)
    return ctx, simulation.resolve_plugin(ctx, "//", "//:toy"), runtime


#
# What the answer says
#


@pytest.mark.parametrize(
    "caps, expected",
    [
        ({"friction": ["part", "face"]}, True),
        ({"friction": "face"}, True),
        ({"friction": ["part"]}, False),
        ({}, False),
        (None, False),
        ({"friction": {"face": True}}, False),
    ],
)
def test_only_a_plugin_that_lists_face_under_friction_is_handed_one_per_face(caps, expected):
    assert simulation.friction_per_face(caps) is expected


@pytest.mark.parametrize(
    "caps, expected",
    [
        ({"friction": ["part", "face", "direction"]}, True),
        ({"friction": ["part", "face"]}, False),
        ({}, False),
    ],
)
def test_only_a_plugin_that_lists_direction_is_handed_both_figures_and_the_lay(caps, expected):
    assert simulation.friction_per_direction(caps) is expected


#
# Asking
#


def test_a_plugin_is_asked_once_what_it_can_do_and_says(tmp_path, monkeypatch):
    counter = tmp_path / "asked.txt"
    ctx, impl, runtime = plugin(
        tmp_path, monkeypatch, ANSWERS_CAPS, parameters="    counter: %s\n" % str(counter).replace("\\", "/")
    )

    first = asyncio.run(simulation.plugin_caps_async(ctx, impl))
    second = asyncio.run(simulation.plugin_caps_async(ctx, simulation.resolve_plugin(ctx, "//", "//:toy")))

    assert first == {"friction": ["part", "face"]}
    assert second == first
    # Remembered for the life of the context: the script ran once.
    assert counter.read_text().count("asked") == 1
    assert runtime.runs == 1


def test_a_plugin_written_before_the_question_can_do_what_every_plugin_could(tmp_path, monkeypatch):
    ctx, impl, _runtime = plugin(tmp_path, monkeypatch, WRITTEN_BEFORE)

    assert asyncio.run(simulation.plugin_caps_async(ctx, impl)) == {}


def test_a_plugin_that_fails_to_answer_can_do_nothing_more_either(tmp_path, monkeypatch):
    ctx, impl, _runtime = plugin(tmp_path, monkeypatch, FAILS)

    assert asyncio.run(simulation.plugin_caps_async(ctx, impl)) == {}


def test_a_plugin_whose_sandbox_cannot_start_is_not_a_failed_run(tmp_path, monkeypatch):
    ctx, impl, _runtime = plugin(tmp_path, monkeypatch, ANSWERS_CAPS)

    def no_sandbox(*_args, **_kwargs):
        raise RuntimeError("no sandbox here")

    monkeypatch.setattr(ctx, "get_python_runtime", no_sandbox)

    assert asyncio.run(simulation.plugin_caps_async(ctx, impl)) == {}


#
# The wrapper
#


def write(tmp_path, text):
    path = tmp_path / "script.py"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_an_answer_to_what_it_can_do_carries_caps_and_not_a_run(tmp_path):
    script = write(tmp_path, ANSWERS_CAPS)
    request = {wrapper_simulate.API_KEY: wrapper_simulate.CAPS_API, "counter": str(tmp_path / "c.txt")}

    result = wrapper_simulate.process(script, str(tmp_path), request)

    assert result["success"] is True
    assert result["caps"] == {"friction": ["part", "face"]}


def test_an_answer_to_what_it_can_do_without_caps_is_no_answer(tmp_path):
    script = write(tmp_path, WRITTEN_BEFORE)

    result = wrapper_simulate.process(script, str(tmp_path), {wrapper_simulate.API_KEY: wrapper_simulate.CAPS_API})

    assert result["success"] is False
    assert "an answer to what it can do must carry 'caps' as objects" in result["exception"]


def test_a_run_still_has_to_say_where_things_were_before_and_after(tmp_path):
    script = write(tmp_path, "def process(path, request):\n    return {'success': True, 'caps': {}}\n")

    result = wrapper_simulate.process(script, str(tmp_path), {"scene_file": "scene.world"})

    assert result["success"] is False
    assert "a simulation result must carry 'before' and 'after' as objects" in result["exception"]


def test_the_twins_agree():
    assert (simulation.API_KEY, simulation.CAPS_API, simulation.CAPS_KEY) == (
        wrapper_simulate.API_KEY,
        wrapper_simulate.CAPS_API,
        wrapper_simulate.CAPS_KEY,
    )


#
# What a run makes of it
#


def scene_and_plugin(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "run_it.py").write_text("output = {'success': True}\n", encoding="utf-8")
    (root / "write_it.py").write_text("output = {'success': True}\n", encoding="utf-8")
    (root / "partcad.yaml").write_text(
        "name: //sim\n"
        "simulation:\n  toy:\n    path: run_it.py\n    format: toyfmt\n"
        "export:\n  toyfmt:\n    path: write_it.py\n    extension: tf\n",
        encoding="utf-8",
    )
    context = pc.Context(str(root))
    impl = simulation.resolve_plugin(context, "//", "//:toy")
    scene = context.get_scene("%s:subject" % output.BUILTIN_SCENE_PACKAGE)
    return context, impl, scene


def record_render(monkeypatch):
    asked = {}

    async def render_async(self, ctx, format_name, project=None, filepath=None, options_project=None, **kwargs):
        asked.update(kwargs)
        open(filepath, "w", encoding="utf-8").close()

    monkeypatch.setattr(shape.Shape, "render_async", render_async)
    return asked


def test_a_plugin_that_applies_friction_per_face_and_direction_is_exported_both(tmp_path, monkeypatch):
    context, impl, scene = scene_and_plugin(tmp_path)
    asked = record_render(monkeypatch)

    async def must_not_warn(*_args, **_kwargs):
        raise AssertionError("warned of a plugin that applies friction per face and direction")

    monkeypatch.setattr(simulation, "friction_warning_async", must_not_warn)
    warnings = []

    asyncio.run(
        simulation._export_scene_async(
            context, scene, impl, str(tmp_path), by_face=True, by_direction=True, warnings=warnings
        )
    )

    assert asked[output.FACE_FRICTION_KEY] is True
    assert asked[output.FACE_FRICTION_DIRECTION_KEY] is True
    assert warnings == []


@pytest.mark.parametrize(
    "by_face, by_direction, warned_by_face",
    [
        (False, False, False),  # one friction per part
        (False, True, False),  # a direction is nothing without faces to apply it on
        (True, False, True),  # face by face, in no direction
    ],
)
def test_any_other_is_exported_what_it_can_take_and_the_run_warns(
    tmp_path, monkeypatch, by_face, by_direction, warned_by_face
):
    context, impl, scene = scene_and_plugin(tmp_path)
    asked = record_render(monkeypatch)
    told = {}

    async def warn(_ctx, _scene, _impl, by_face=False):
        told["by_face"] = by_face
        return "less than its faces"

    monkeypatch.setattr(simulation, "friction_warning_async", warn)
    warnings = []

    asyncio.run(
        simulation._export_scene_async(
            context, scene, impl, str(tmp_path), by_face=by_face, by_direction=by_direction, warnings=warnings
        )
    )

    assert asked[output.FACE_FRICTION_KEY] is by_face
    assert asked[output.FACE_FRICTION_DIRECTION_KEY] is (by_face and by_direction)
    assert told["by_face"] is warned_by_face
    assert warnings == ["less than its faces"]


def test_a_run_exports_by_what_its_plugin_says_and_keeps_the_warning_with_its_answer(tmp_path, monkeypatch, caplog):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "cube.step").write_text("ISO-10303-21; cube", encoding="utf-8")
    (root / "run_it.py").write_text("output = {'success': True}\n", encoding="utf-8")
    (root / "partcad.yaml").write_text(
        "name: //sim\n"
        "simulation:\n  toy:\n    path: run_it.py\n    format: toyfmt\n"
        "parts:\n  block:\n    type: step\n    path: cube.step\n"
        "    qual:\n      sim:\n        stands:\n          path: :toy\n"
        "          validation: after == before\n",
        encoding="utf-8",
    )
    context = pc.Context(str(root))
    part = context.get_project("//sim").get_part("block")
    monkeypatch.setattr(simulation, "run_directory", lambda _ctx, obj, name: str(tmp_path / "run"))
    context.cache_artifacts = None
    asked = {}

    async def caps(_ctx, _impl):
        return {"friction": ["part", "direction"]}

    async def export(_ctx, _scene, _impl, directory, by_face=False, by_direction=False, warnings=None):
        asked["by_face"] = by_face
        asked["by_direction"] = by_direction
        warnings.append("faces of //sim:block are finished to grip otherwise")
        return os.path.join(directory, "scene.tf")

    async def run(*_args, **_kwargs):
        return {"success": True, "before": {}, "after": {}, "warnings": ["the plugin's own"]}

    monkeypatch.setattr(simulation, "plugin_caps_async", caps)
    monkeypatch.setattr(simulation, "_export_scene_async", export)
    monkeypatch.setattr(simulation, "_run_plugin_async", run)
    (entry,) = simulation.of_shape(part)

    result = asyncio.run(simulation.run_async(context, part, "part", entry))

    assert result.passed is True
    assert (asked["by_face"], asked["by_direction"]) == (False, True)
    assert result.result["warnings"] == ["the plugin's own", "faces of //sim:block are finished to grip otherwise"]
    assert any("stands: faces of //sim:block" in record.getMessage() for record in caplog.records)


def test_the_face_friction_options_are_named_as_the_docs_name_them():
    # The core reads and removes them as it builds the request (see 'Shape._output_request').
    assert (output.FACE_FRICTION_KEY, output.FACE_FRICTION_DIRECTION_KEY) == ("faceFriction", "faceFrictionDirection")


def test_a_plugin_that_fails_to_say_what_it_can_do_writes_nothing_to_standard_error(tmp_path, capsys):
    """Every plugin written before the question fails on it: the runtime would warn of whatever it wrote."""
    script = write(tmp_path, FAILS)

    result = wrapper_simulate.process(script, str(tmp_path), {wrapper_simulate.API_KEY: wrapper_simulate.CAPS_API})

    assert result["success"] is False
    assert "no scene file" in result["exception"]
    assert capsys.readouterr().err == ""


class DeadRuntime(HostRuntime):
    """A sandbox that will not start: the machine, not the plugin."""

    async def run_async(self, command, stdin="", cwd=None, session=None, timeout=None):
        self.runs += 1
        raise RuntimeError("the sandbox would not start")


def test_a_plugin_that_could_not_be_asked_is_asked_again_and_its_answer_is_unconfirmed(tmp_path, monkeypatch):
    ctx, impl, _runtime = plugin(tmp_path, monkeypatch, ANSWERS_CAPS)
    dead = DeadRuntime()
    monkeypatch.setattr(ctx, "get_python_runtime", lambda *args, **kwargs: dead)

    first = asyncio.run(simulation.plugin_caps_async(ctx, impl))
    second = asyncio.run(simulation.plugin_caps_async(ctx, impl))

    assert first == {} and first.confirmed is False
    assert second.confirmed is False
    assert dead.runs == 2


def test_a_plugin_written_before_the_question_has_answered_it_and_is_not_asked_again(tmp_path, monkeypatch):
    ctx, impl, runtime = plugin(tmp_path, monkeypatch, WRITTEN_BEFORE)

    first = asyncio.run(simulation.plugin_caps_async(ctx, impl))
    asyncio.run(simulation.plugin_caps_async(ctx, impl))

    assert first == {} and first.confirmed is True
    assert runtime.runs == 1


def test_what_the_plugin_imports_is_part_of_what_its_answer_is_remembered_by(tmp_path, monkeypatch):
    counter = tmp_path / "asked.txt"
    ctx, impl, runtime = plugin(
        tmp_path, monkeypatch, ANSWERS_CAPS, parameters="    counter: %s\n" % str(counter).replace("\\", "/")
    )

    asyncio.run(simulation.plugin_caps_async(ctx, impl))
    changed = simulation.resolve_plugin(ctx, "//", "//:toy")
    monkeypatch.setattr(changed, "source_cache_key", lambda: {"helper.py": "another"})
    asyncio.run(simulation.plugin_caps_async(ctx, changed))

    assert runtime.runs == 2


def test_a_run_whose_plugin_could_not_be_asked_is_not_remembered(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "cube.step").write_text("ISO-10303-21; cube", encoding="utf-8")
    (root / "run_it.py").write_text("output = {'success': True}\n", encoding="utf-8")
    (root / "partcad.yaml").write_text(
        "name: //sim\n"
        "simulation:\n  toy:\n    path: run_it.py\n    format: toyfmt\n"
        "parts:\n  block:\n    type: step\n    path: cube.step\n"
        "    qual:\n      sim:\n        stands:\n          path: :toy\n"
        "          validation: after == before\n",
        encoding="utf-8",
    )
    context = pc.Context(str(root))
    part = context.get_project("//sim").get_part("block")
    monkeypatch.setattr(simulation, "run_directory", lambda _ctx, obj, name: str(tmp_path / "run"))
    stored = []

    async def store(cache, artifact, result, directory=None):
        stored.append(result)

    async def unconfirmed(_ctx, _impl):
        return simulation.Capabilities(confirmed=False)

    async def export(_ctx, _scene, _impl, directory, **_kwargs):
        return os.path.join(directory, "scene.tf")

    async def run(*_args, **_kwargs):
        return {"success": True, "before": {}, "after": {}}

    async def keyed(*_args, **_kwargs):
        return types.SimpleNamespace(get=lambda: "a-key")

    monkeypatch.setattr(simulation.cache_artifacts, "store_async", store)
    monkeypatch.setattr(simulation, "_artifact_hash", keyed)
    monkeypatch.setattr(simulation, "plugin_caps_async", unconfirmed)
    monkeypatch.setattr(simulation, "_export_scene_async", export)
    monkeypatch.setattr(simulation, "_run_plugin_async", run)
    (entry,) = simulation.of_shape(part)

    result = asyncio.run(simulation.run_async(context, part, "part", entry))

    assert result.passed is True
    assert stored == []
    assert result.artifact_key is None
