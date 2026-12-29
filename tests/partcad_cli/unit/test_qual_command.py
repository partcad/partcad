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


def _words(output):
    """What a command printed, as words: rich-click draws an error in a box, wrapped to its width."""
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", output).replace("│", " ").split())


def _answering(monkeypatch, answer):
    def run(cli_ctx, method, params, needs_context=False):
        return answer

    monkeypatch.setattr(test, "run", run)


def test_a_run_the_daemon_says_did_not_pass_exits_non_zero_naming_what_did_not(monkeypatch):
    """Whether or not anything was logged: a check can fail without a word, and a warm daemon
    does not say again what a package said as it loaded."""
    _answering(monkeypatch, {"ok": False, "failed": ["//pkg", "//pkg:bracket: cad"]})
    result = CliRunner().invoke(cli, ["--no-ansi", "qual", "test"])
    assert result.exit_code == 1, result.output
    assert "Qualification failed: //pkg, //pkg:bracket: cad" in _words(result.output)


def test_a_long_list_of_what_did_not_pass_is_cut_short():
    line = test.not_qualified(["//p:o%d: cad" % n for n in range(25)])
    assert line.endswith("//p:o9: cad and 15 more")
    assert "//p:o10: cad" not in line


@pytest.mark.parametrize("answer", [{"ok": True, "failed": []}, None], ids=["passed", "nothing-answered"])
def test_a_run_that_passed_exits_zero(monkeypatch, answer):
    _answering(monkeypatch, answer)
    result = CliRunner().invoke(cli, ["--no-ansi", "qual", "test"])
    assert result.exit_code == 0, result.output


def test_pc_req_test_exits_on_the_verdict_too(monkeypatch):
    _answering(monkeypatch, {"ok": False, "failed": ["//pkg:bracket: requirements"]})
    result = CliRunner().invoke(cli, ["--no-ansi", "req", "test", ":bracket"])
    assert result.exit_code == 1, result.output
    assert "Qualification failed: //pkg:bracket: requirements" in _words(result.output)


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


@pytest.mark.parametrize("flag", ["--multibody", "--simulation"])
def test_implementation_parameters_reach_the_simulations_run_alone(monkeypatch, flag):
    """As they reach the check ('-f multibody -I multibody.duration=20'): 'qual.simulate' reads both forms."""
    calls = _calls(monkeypatch, test)
    CliRunner().invoke(cli, ["--no-ansi", "qual", "test", flag, "-I", "multibody.duration=20", "-S", "s"])
    ((method, params),) = calls
    assert method == "qual.simulate" and params["impl_params"] == ["multibody.duration=20"]
