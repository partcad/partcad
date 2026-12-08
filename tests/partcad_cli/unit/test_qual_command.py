#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc qual test` and `pc qual add`: what each asks the daemon."""

import re

import pytest
from click.testing import CliRunner

from partcad_cli.click.command import cli
from partcad_cli.click.commands.qual import add, test


def _calls(monkeypatch, module):
    calls = []

    def run(cli_ctx, method, params, needs_context=False):
        calls.append((method, params))
        return None

    monkeypatch.setattr(module, "run", run)
    return calls


@pytest.mark.parametrize(
    "flags, subtypes",
    [
        ([], []),
        (["--basic"], ["basic"]),
        (["--topology", "--other"], ["topology", "other"]),
        (["--sim", "--basic"], ["basic", "sim"]),
    ],
)
def test_qual_test_asks_for_the_subtypes_named(monkeypatch, flags, subtypes):
    calls = _calls(monkeypatch, test)
    result = CliRunner().invoke(cli, ["--no-ansi", "qual", "test", *flags, ":bracket"])
    assert result.exit_code == 0, result.output
    ((method, params),) = calls
    assert method == "qual.run"
    assert params["subtypes"] == subtypes
    assert params["object"] == ":bracket"


def test_the_simulations_alone_are_run_and_reported_as_they_ran(monkeypatch):
    calls = []

    def run(cli_ctx, method, params, needs_context=False):
        calls.append((method, params))
        return {"ok": True, "total": 1, "failed": 0, "simulations": []}

    monkeypatch.setattr(test, "run", run)
    result = CliRunner().invoke(cli, ["--no-ansi", "qual", "test", "--simulation", "-f", "stands", "-S", "stack"])
    assert result.exit_code == 0, result.output
    ((method, params),) = calls
    assert method == "qual.simulate"
    assert (params["filter"], params["object"], params["scene"]) == ("stands", "stack", True)


@pytest.mark.parametrize("option", [["--json"], ["--plugin", "x:y"], ["--before", "b.yaml"], ["--video", "v.webm"]])
def test_what_only_a_simulation_run_takes_is_refused_with_other_subtypes(monkeypatch, option):
    calls = _calls(monkeypatch, test)
    result = CliRunner().invoke(cli, ["--no-ansi", "qual", "test", "--basic", *option, ":bracket"])
    assert result.exit_code == 2
    # Drawn in a box by rich-click: read as words.
    words = " ".join(re.sub(r"\x1b\[[0-9;]*m", "", result.output).replace("│", " ").split())
    assert "apply to '--simulation' on its own" in words
    assert calls == []


def test_qual_add_declares_a_plugins_test_with_its_parameters(monkeypatch):
    calls = _calls(monkeypatch, add)
    result = CliRunner().invoke(
        cli,
        [
            "--no-ansi",
            "qual",
            "add",
            "--other",
            "--path",
            "//pub/qual/lockwire:lockwire",
            "--set",
            "lockfile=rover.lockwire.yaml",
            "--set",
            "strict=true",
            "-a",
            "rover",
            "budgets",
        ],
    )
    assert result.exit_code == 0, result.output
    ((method, params),) = calls
    assert method == "qual.add"
    assert (params["subtype"], params["name"], params["path"], params["object"], params["assembly"]) == (
        "other",
        "budgets",
        "//pub/qual/lockwire:lockwire",
        "rover",
        True,
    )
    # A value is read as YAML: 'true' is a boolean.
    assert params["entry"] == {"lockfile": "rover.lockwire.yaml", "strict": True}


def test_qual_add_of_a_built_in_checks_parameters_names_no_plugin(monkeypatch):
    calls = _calls(monkeypatch, add)
    result = CliRunner().invoke(
        cli, ["--no-ansi", "qual", "add", "--topology", "--set", "minArea=1.0", "bracket", "tolerance-surfaces"]
    )
    assert result.exit_code == 0, result.output
    ((_, params),) = calls
    assert (params["subtype"], params["path"], params["entry"]) == ("topology", None, {"minArea": 1.0})


def test_a_setting_that_is_not_key_value_is_refused(monkeypatch):
    calls = _calls(monkeypatch, add)
    result = CliRunner().invoke(cli, ["--no-ansi", "qual", "add", "--set", "nonsense", "bracket", "x"])
    assert result.exit_code != 0
    assert calls == []


def test_qual_test_sends_the_implementation_parameters(monkeypatch):
    """'-I' reaches the analysis checks; '-i' stays '--interface'."""
    calls = _calls(monkeypatch, test)
    result = CliRunner().invoke(cli, ["--no-ansi", "qual", "test", "-f", "fea", "-I", "fea.mesh_size=0.02", ":b"])
    assert result.exit_code == 0, result.output
    ((method, params),) = calls
    assert method == "qual.run"
    assert params["impl_params"] == ["fea.mesh_size=0.02"]


def test_implementation_parameters_are_refused_for_the_simulations_alone(monkeypatch):
    calls = _calls(monkeypatch, test)
    result = CliRunner().invoke(cli, ["--no-ansi", "qual", "test", "--simulation", "-I", "mesh_size=1", "-S", "s"])
    assert result.exit_code == 2
    assert calls == []
