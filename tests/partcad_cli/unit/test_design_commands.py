#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc design export|render|cam`, and `pc export`, `pc render` and `pc cam` kept as they were.

What is pinned here is what reaches the daemon and what is printed, which is
all a client does. Specification 3 of `docs/design/export-and-render.md`: the
old three are in no help, each sends the request it always sent, and says
nothing more. What the daemon does with a `verb` - specifications 1, 2 and 14 -
is `tests/partcad_service_json_rpc/test_design_verbs.py`.
"""

import importlib
import os

import pytest
import rich_click as click
from click.testing import CliRunner

from partcad_cli.click.command import cli


class _Recorder:
    def __init__(self):
        self.calls = []

    def run(self, cli_ctx, method, params, needs_context=False, **kwargs):
        self.calls.append((method, params))
        return None


def _record(monkeypatch, *modules):
    recorder = _Recorder()
    for module in modules:
        monkeypatch.setattr(importlib.import_module("partcad_cli.click." + module), "run", recorder.run)
    return recorder


def _invoke(*args):
    return CliRunner().invoke(cli, ["--no-ansi", *args])


def _command(*words):
    found = cli
    for word in words:
        found = found.get_command(click.Context(found), word)
    return found


def _options(command):
    return {param.name for param in command.params}


# --- Specification 3: the shims are invisible and identical ------------------


def test_the_help_lists_design_and_none_of_the_old_three():
    result = _invoke("--help")

    assert result.exit_code == 0, result.output
    commands = {
        line.split()[1] for line in result.output.splitlines() if line.startswith("│ ") and len(line.split()) > 1
    }
    assert "design" in commands
    assert not {"render", "export", "cam"} & commands
    for name in ("render", "export", "cam"):
        assert _command(name).hidden


# Every option 'pc render' had, given, and the request it sent for them before
# 'pc design' existed - written out here rather than worked out, so that it
# cannot move with the code it pins.
RENDER_ARGS = [
    "-t",
    "png",
    "-O",
    ".",
    "-e",
    "//opts",
    "--ignore-manufacturability",
    "--view",
    "top",
    "--turn",
    "45",
    "--reproducible",
    "--no-visuals",
    "-P",
    "//pkg",
    "-r",
    "-f",
    "-a",
    "-x",
    "//pkg/slow",
    "-p",
    "length=10",
    "--with-ports",
    "--port",
    "a",
    "--port",
    "b",
    "--with-component-names",
    "--without-port-names",
    "--style",
    "shaded",
    "--size",
    "64x64",
    "--background",
    "#000000",
    "--fps",
    "12",
    "--duration",
    "2",
    "--speed",
    "10",
    "--append",
    "--preset",
    "fast",
    "--quality",
    "50",
    "--filter",
    '{"arm": null}',
    "bolt",
]
RENDER_REQUEST = {
    "label": "Render",
    "output_dir": os.path.abspath("."),
    "format": "png",
    "ignore_manufacturability": True,
    "view": "top",
    "viewport_origin": None,
    "viewport_up": None,
    "turn": [0.0, 0.0, 45.0],
    "reproducible": True,
    "visuals": False,
    "style": "shaded",
    "size": "64x64",
    "background": "#000000",
    "quality": 50.0,
    "fps": 12.0,
    "duration": 2.0,
    "speed": [0.0, 0.0, 10.0],
    "append": True,
    "preset": "fast",
    "package": "//pkg",
    "options_package": "//opts",
    "recursive": True,
    "fast_only": True,
    "sketch": False,
    "interface": False,
    "assembly": True,
    "scene": False,
    "with_ports": True,
    "with_interfaces": False,
    "with_all": False,
    "with_internals": False,
    "ports": ["a", "b"],
    "with_component_names": True,
    "with_component_prices": False,
    "with_materials": False,
    "with_port_names": False,
    "object": "bolt",
    "params": ["length=10"],
    "exclude": ["//pkg/slow"],
    "filter": {"arm": None},
}

EXPORT_ARGS = [
    "-t",
    "step",
    "-O",
    ".",
    "-e",
    "//opts",
    "-P",
    "//pkg",
    "-r",
    "-f",
    "-s",
    "-x",
    "//pkg/slow",
    "-p",
    "length=10",
    "--compound",
    "--filter",
    '{"arm": null}',
    "bolt",
]
EXPORT_REQUEST = {
    "label": "Export",
    "output_dir": os.path.abspath("."),
    "format": "step",
    "package": "//pkg",
    "options_package": "//opts",
    "recursive": True,
    "fast_only": True,
    "sketch": True,
    "interface": False,
    "assembly": False,
    "scene": False,
    "object": "bolt",
    "compound": True,
    "params": ["length=10"],
    "exclude": ["//pkg/slow"],
    "filter": {"arm": None},
}


@pytest.mark.parametrize(
    "module, args, request_sent",
    [("commands.render", RENDER_ARGS, RENDER_REQUEST), ("commands.export", EXPORT_ARGS, EXPORT_REQUEST)],
)
def test_the_old_name_sends_the_request_it_always_sent_and_says_nothing(monkeypatch, module, args, request_sent):
    recorder = _record(monkeypatch, module)

    result = _invoke(module.split(".")[-1], *args)

    assert result.exit_code == 0, result.output
    assert recorder.calls == [("render.objects", request_sent)]
    # No verb: either writes any type of either section, as it always did.
    assert "verb" not in recorder.calls[0][1]
    # Silent: not a word of its own, where 'pc open' says what it is called now.
    assert result.output == ""


@pytest.mark.parametrize("module, name", [("commands.render", "render"), ("commands.export", "export")])
def test_the_old_name_sends_nothing_it_did_not_send_when_nothing_is_given(monkeypatch, module, name):
    recorder = _record(monkeypatch, module)

    assert _invoke(name, "bolt").exit_code == 0
    ((_, params),) = recorder.calls
    for absent in ("verb", "section", "compound", "reproducible", "visuals", "with_port_names", "with_interface_names"):
        assert absent not in params


def test_pc_cam_is_pc_design_cam_and_says_nothing_about_it(monkeypatch):
    recorder = _record(monkeypatch, "commands.design.cam")

    old = _invoke("cam", "-m", "laser", "-p", "length=10", "bolt")
    new = _invoke("design", "cam", "-m", "laser", "-p", "length=10", "bolt")

    assert old.exit_code == 0 and new.exit_code == 0, old.output + new.output
    old_call, new_call = recorder.calls
    assert old_call == new_call
    assert old.output == new.output == ""


def test_the_old_names_keep_every_option_they_had_and_take_no_new_one():
    """'pc render --section' is refused as it always was: the shims are what they were."""
    assert _options(_command("export")) == _options(_command("design", "export"))
    assert _options(_command("design", "render")) - _options(_command("render")) == {"compound", "section"}
    assert _options(_command("render")) <= _options(_command("design", "render"))


# --- The new commands ---------------------------------------------------------


@pytest.mark.parametrize("verb, label", [("export", "Export"), ("render", "Render")])
def test_a_design_command_says_its_verb(monkeypatch, verb, label):
    recorder = _record(monkeypatch, "design")

    result = _invoke("design", verb, "-t", "step" if verb == "export" else "png", "bolt")

    assert result.exit_code == 0, result.output
    ((method, params),) = recorder.calls
    assert method == "render.objects"
    assert params["verb"] == verb
    assert params["label"] == label
    assert result.output == ""


def test_pc_design_export_sends_what_pc_export_sends_and_its_verb(monkeypatch):
    recorder = _record(monkeypatch, "design")

    assert _invoke("design", "export", *EXPORT_ARGS).exit_code == 0

    ((_, params),) = recorder.calls
    assert params == {**EXPORT_REQUEST, "verb": "export"}


def test_pc_design_render_sends_what_pc_render_sends_and_its_verb(monkeypatch):
    recorder = _record(monkeypatch, "design")

    assert _invoke("design", "render", *RENDER_ARGS).exit_code == 0

    ((_, params),) = recorder.calls
    assert params == {**RENDER_REQUEST, "verb": "render"}


def test_pc_design_export_takes_no_view_options():
    """An export takes no viewpoint, no size and no colour map, because nobody is looking."""
    result = _invoke("design", "export", "--view", "top", "bolt")
    assert result.exit_code == 2


# --- '--section' ----------------------------------------------------------------


@pytest.mark.parametrize(
    "given, section",
    [
        (["--section", "z=0:10"], {"z": [0.0, 10.0]}),
        (["--section", "z=0:10", "--section", "X=-5:5.5"], {"z": [0.0, 10.0], "x": [-5.0, 5.5]}),
        (["--section", "z=0:10,y=-1:1"], {"z": [0.0, 10.0], "y": [-1.0, 1.0]}),
    ],
)
def test_a_section_is_sent_as_the_box_it_names(monkeypatch, given, section):
    recorder = _record(monkeypatch, "design")

    result = _invoke("design", "render", *given, "bolt")

    assert result.exit_code == 0, result.output
    assert recorder.calls[0][1]["section"] == section


def test_no_section_is_not_sent(monkeypatch):
    recorder = _record(monkeypatch, "design")

    assert _invoke("design", "render", "bolt").exit_code == 0
    assert "section" not in recorder.calls[0][1]


@pytest.mark.parametrize(
    "value",
    ["w=0:10", "z0:10", "z=0-10", "z=a:10", "z=10:0", "z=5:5", "z=0:inf", "z=0:1,z=2:3"],
)
def test_a_section_that_is_not_one_is_refused_before_anything_is_sent(monkeypatch, value):
    recorder = _record(monkeypatch, "design")

    result = _invoke("design", "render", "--section", value, "bolt")

    assert result.exit_code == 2
    assert recorder.calls == []
