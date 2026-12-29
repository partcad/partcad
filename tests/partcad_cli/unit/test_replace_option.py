#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# '--replace', one spelling across every command that declares something.
#
# Each of these used to replace a declaration of the same name without a word.
# The daemon refuses now, and '--replace' is what the command sends to say
# replace it; without the flag the request says nothing, and the daemon's
# default is to refuse. What a command says it added is the name the daemon
# answers with: the one declared, not the file's stem.
#

import importlib

import pytest
from click.testing import CliRunner

from partcad_cli.click import service
from partcad_cli.click.command import cli


def _record(monkeypatch, module, answer):
    calls = []

    def run(cli_ctx, method, params, needs_context=False, **kwargs):
        calls.append((method, dict(params)))
        return answer

    monkeypatch.setattr(service, "run", run)
    monkeypatch.setattr(importlib.import_module("partcad_cli.click.commands." + module), "run", run)
    return calls


def _invoke(*args):
    return CliRunner().invoke(cli, ["--no-ansi", *args])


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "cad").mkdir()
    for name in ("cad/Bracket_v2.STL", "arm.assy", "Arm.step", "outline.dxf", "firmware.bin"):
        (tmp_path / name).write_text("x")
    return tmp_path


COMMANDS = [
    ("add.part", ["add", "part", "stl", "cad/Bracket_v2.STL"], "add.object"),
    ("add.assembly", ["add", "assembly", "assy", "arm.assy"], "add.object"),
    ("add.scene", ["add", "scene", "assy", "arm.assy"], "add.object"),
    ("add.sketch", ["add", "sketch", "dxf", "outline.dxf"], "add.object"),
    ("add.software", ["add", "software", "firmware.bin"], "add.object"),
    ("import.part", ["import", "part", "Arm.step"], "import.object"),
    ("import.assembly", ["import", "assembly", "Arm.step"], "import.object"),
    ("import.scene", ["import", "scene", "-t", "sim-gazebo:world", "Arm.step"], "import.object"),
    ("ops.deps.add", ["ops", "deps", "add", "std", "../std"], "ops.deps.add"),
    ("ops.deps.add", ["add", "dep", "std", "../std"], "ops.deps.add"),
]


@pytest.mark.parametrize("module, args, method", COMMANDS, ids=[" ".join(c[1][:2]) for c in COMMANDS])
def test_replace_is_sent_only_when_given(files, monkeypatch, module, args, method):
    calls = _record(monkeypatch, module, {"name": "x", "package": "//"})

    assert _invoke(*args).exit_code == 0
    assert calls[-1][0] == method and "replace" not in calls[-1][1]

    result = _invoke(*args[:-1], "--replace", args[-1])
    assert result.exit_code == 0, result.output
    assert calls[-1][1]["replace"] is True


def test_add_part_says_the_name_declared(files, monkeypatch):
    _record(monkeypatch, "add.part", {"name": "cad/Bracket_v2"})
    assert "Part 'cad/Bracket_v2' added" in _invoke("add", "part", "stl", "cad/Bracket_v2.STL").output


def test_import_assembly_says_the_name_declared(files, monkeypatch):
    _record(monkeypatch, "import.assembly", {"name": "Arm/arm", "kind": "assembly"})
    assert "Assembly 'Arm/arm' imported successfully." in _invoke("import", "assembly", "Arm.step").output


def test_a_refusal_is_not_followed_by_a_success_line(files, monkeypatch):
    """The daemon's refusal exits non-zero with its message, and nothing claims the part was imported."""
    # Short enough not to be wrapped by the error box.
    refusal = service.Refusal("already declares the part 'Arm'", {"code": "exists", "kind": "part"})

    def run(cli_ctx, method, params, needs_context=False, **kwargs):
        raise refusal

    monkeypatch.setattr(importlib.import_module("partcad_cli.click.commands.import.part"), "run", run)
    result = _invoke("import", "part", "Arm.step")

    assert result.exit_code == 2
    assert "already declares the part 'Arm'" in result.output
    assert "imported successfully" not in result.output


def test_a_basic_sketch_is_named_rather_than_looked_for(files, monkeypatch):
    """'basic' takes the sketch's name where the other types take a file: sent as it is, and never looked for."""
    calls = _record(monkeypatch, "add.sketch", {"name": "outline"})

    result = _invoke("add", "sketch", "basic", "outline")

    assert result.exit_code == 0, result.output
    assert calls[-1][1]["path"] == "outline"
    assert "Sketch 'outline' added" in result.output
