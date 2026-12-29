#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc sim info`, `pc sim params` and `pc params`: what each asks the daemon."""

import json

import pytest
from click.testing import CliRunner

from partcad_cli.click import engine as engine_module
from partcad_cli.click.command import cli
from partcad_cli.click.commands import params as params_module


def _invoke(*args):
    return CliRunner().invoke(cli, ["--no-ansi", *args])


@pytest.fixture
def asked(monkeypatch):
    calls = []

    def run(cli_ctx, method, params, needs_context=False):
        calls.append((method, params, needs_context))
        return {"engine": "//p:mujoco", "parameters": []}

    monkeypatch.setattr(engine_module, "run", run)
    monkeypatch.setattr(params_module, "run", run)
    return calls


@pytest.mark.parametrize("command, method", [("info", "sim.info"), ("params", "sim.params")])
def test_sim_asks_about_the_engine_named(asked, command, method):
    result = _invoke("sim", command, "-e", "//p:mujoco")
    assert result.exit_code == 0, result.output
    ((sent, params, needs_context),) = asked
    assert (sent, needs_context) == (method, True)
    assert (params["engine"], params["object"], params["json"]) == ("//p:mujoco", None, False)


def test_sim_asks_about_the_engine_of_an_objects_simulation(asked):
    result = _invoke("sim", "params", "-f", "stands", "-S", "stack", "--json")
    assert result.exit_code == 0, result.output
    ((_, params, _),) = asked
    assert (params["object"], params["simulation"], params["scene"], params["json"]) == ("stack", "stands", True, True)
    assert json.loads(result.output)["engine"] == "//p:mujoco"


def test_sim_with_neither_engine_nor_object_is_refused_here(asked):
    result = _invoke("sim", "info")
    assert result.exit_code == 2
    assert asked == []


def test_sim_refuses_an_object_said_to_be_two_kinds(asked):
    assert _invoke("sim", "info", "-a", "-S", "stack").exit_code == 2
    assert asked == []


def test_params_asks_for_the_objects_declaration(asked):
    result = _invoke("params", "-a", "--json", ":desk")
    assert result.exit_code == 0, result.output
    ((method, params, needs_context),) = asked
    assert (method, needs_context) == ("params.object", True)
    assert (params["object"], params["assembly"], params["json"]) == (":desk", True, True)


def test_params_needs_an_object(asked):
    assert _invoke("params").exit_code == 2
