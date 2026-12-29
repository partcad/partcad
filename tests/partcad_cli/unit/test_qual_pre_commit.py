#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc qual test --pre-commit`: the same run, and where each receipt it left is, on standard output.

The run is the daemon's and is stood in for here. Whether a receipt is staged
is the git hook's to ask (see 'tests/partcad/unit/test_pre_commit_hook.py'):
what this command owes it is the paths, one per line, relative to where it was
run from, and the exit status a run without the flag has.
"""

import os
import re

import pytest
from click.testing import CliRunner

from partcad_cli.click.command import cli
from partcad_cli.click.commands.qual import test
from partcad_utils import logging as pc_logging


@pytest.fixture(autouse=True)
def _no_errors_left_behind():
    pc_logging.reset_errors()
    yield
    pc_logging.reset_errors()


def _words(output):
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", output).replace("│", " ").split())


def _answering(monkeypatch, answer):
    asked = []

    def run(cli_ctx, method, params, needs_context=False):
        asked.append(method)
        return answer

    monkeypatch.setattr(test, "run", run)
    return asked


def _receipt(path, **extra):
    return {"package": "//pkg", "file": "partcad-qual.yaml", "path": str(path), "changed": True, **extra}


def _run(*flags):
    return CliRunner().invoke(cli, ["--no-ansi", "qual", "test", *flags])


def test_where_each_receipt_is_relative_to_here(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    receipts = [
        _receipt(tmp_path / "sub" / "partcad-qual.yaml"),
        _receipt(tmp_path / "sub" / "inner" / "qualification.yaml", package="//pkg/inner", changed=False),
    ]
    _answering(monkeypatch, {"ok": True, "failed": [], "receipts": receipts})

    result = _run("--pre-commit")

    assert result.exit_code == 0, result.output
    assert result.stdout == "sub/partcad-qual.yaml\nsub/inner/qualification.yaml\n"


def test_without_the_flag_nothing_is_printed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _answering(monkeypatch, {"ok": True, "failed": [], "receipts": [_receipt(tmp_path / "partcad-qual.yaml")]})
    result = _run()
    assert result.exit_code == 0, result.output
    assert result.stdout == ""


def test_a_run_that_did_not_pass_fails_and_still_says_where_its_receipt_is(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _answering(
        monkeypatch,
        {"ok": False, "failed": ["//pkg:bracket: cad"], "receipts": [_receipt(tmp_path / "partcad-qual.yaml")]},
    )
    result = _run("--pre-commit")
    assert result.exit_code == 1, result.output
    assert result.stdout == "partcad-qual.yaml\n"
    assert "Qualification failed: //pkg:bracket: cad" in _words(result.stderr)


def test_a_receipt_that_could_not_be_written_is_not_printed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    receipts = [_receipt(tmp_path / "a.yaml", error="disk full"), _receipt(tmp_path / "b.yaml")]
    _answering(monkeypatch, {"ok": True, "failed": [], "receipts": receipts})
    assert _run("--pre-commit").stdout == "b.yaml\n"


def test_a_receipt_above_here_is_named_from_here(tmp_path, monkeypatch):
    here = tmp_path / "sub"
    here.mkdir()
    monkeypatch.chdir(here)
    _answering(monkeypatch, {"ok": True, "failed": [], "receipts": [_receipt(tmp_path / "partcad-qual.yaml")]})
    assert _run("--pre-commit").stdout == "../partcad-qual.yaml\n"


@pytest.mark.parametrize("answer", [None, {"ok": True, "failed": [], "receipts": []}], ids=["nothing", "no-receipt"])
def test_nothing_to_print(monkeypatch, answer):
    _answering(monkeypatch, answer)
    result = _run("--pre-commit")
    assert result.exit_code == 0, result.output
    assert result.stdout == ""


def test_the_simulations_alone_say_where_their_receipts_are_too(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    asked = _answering(
        monkeypatch,
        {
            "simulations": [],
            "total": 1,
            "failed": 1,
            "ok": False,
            "receipts": [_receipt(tmp_path / "partcad-qual.yaml")],
        },
    )
    result = _run("--simulation", "--pre-commit")
    assert asked == ["qual.simulate"]
    assert result.exit_code == 1, result.output
    assert result.stdout == "partcad-qual.yaml\n"


def test_the_simulations_json_and_the_receipts_are_not_both_printed(monkeypatch):
    asked = _answering(monkeypatch, None)
    result = _run("--simulation", "--json", "--pre-commit")
    assert result.exit_code == 2, result.output
    assert asked == []


def test_a_path_is_written_with_forward_slashes(monkeypatch):
    # The path Windows gives, on every platform: '\\' between its parts.
    monkeypatch.setattr(test.os.path, "relpath", lambda path, start: "sub\\partcad-qual.yaml")
    if os.sep == "/":
        monkeypatch.setattr(os, "sep", "\\")
    assert test.shown_path("anything") == "sub/partcad-qual.yaml"
