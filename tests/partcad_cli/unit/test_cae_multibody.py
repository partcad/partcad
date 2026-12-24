#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc cae multibody`, and `--multibody` on the commands that hand out what a run left: what reaches the daemon.

The commands from before a simulation was an analysis send what they always sent,
which 'test_sim_command.py' and 'test_record_export_commands.py' pin, and are in
nothing here but the last test.
"""

import json

import pytest
from click.testing import CliRunner

from partcad_cli.click import engine
from partcad_cli.click.command import cli
from partcad_cli.click.commands.cae import export, multibody, render
from partcad_cli.click.commands.qual import add, test


@pytest.fixture
def asked(monkeypatch):
    """Every request sent, answered with 'asked.answer'."""

    class Asked(list):
        answer: dict = {}

        def run(self, _cli_ctx, method, params, needs_context=False, **_kwargs):
            self.append((method, params))
            return self.answer

    recorder = Asked()
    for module in (multibody, engine, export, render, add, test):
        monkeypatch.setattr(module, "run", recorder.run)
    return recorder


def _invoke(*args):
    return CliRunner().invoke(cli, ["--no-ansi", *args])


def _params(asked):
    ((_method, params),) = asked
    return params


def test_it_is_cae_analyze_with_the_word(asked):
    asked.answer = {"analyses": [], "failed": 0, "total": 0, "ok": True}
    result = _invoke("cae", "multibody", "-f", "stands", "-i", "//e:x", "-I", "duration=2", ":stack")
    assert result.exit_code == 0, result.output
    ((method, sent),) = asked
    assert method == "cae.analyze"
    assert (sent["analysis"], sent["object"], sent["scenario"], sent["implementation"]) == (
        "multibody",
        ":stack",
        "stands",
        "//e:x",
    )
    assert "kind" not in sent and "remesh" not in sent and "output_dir" not in sent


@pytest.mark.parametrize("flag, kind", [("-a", "assembly"), ("-S", "scene")])
def test_the_object_may_be_an_assembly_or_a_scene(asked, flag, kind):
    asked.answer = {"analyses": [], "failed": 0, "ok": True}
    assert _invoke("cae", "multibody", flag, "stable").exit_code == 0
    assert _params(asked)["kind"] == kind


@pytest.mark.parametrize("option", [("--remesh", "//m:q"), ("-O", ".")])
def test_what_a_run_has_no_such_thing_as_is_no_option_of_it(asked, option):
    assert _invoke("cae", "multibody", *option, ":stack").exit_code == 2
    assert asked == []


def test_a_criterion_that_does_not_hold_is_exit_one_and_json_is_the_runs(asked):
    asked.answer = {"analyses": [{"scenario": "stands", "ok": False}], "failed": 0, "total": 1, "ok": False}
    result = _invoke("cae", "multibody", "--json", ":stack")
    assert result.exit_code == 1
    assert json.loads(result.stdout) == [{"scenario": "stands", "ok": False}]


def test_a_scenario_that_did_not_run_is_said_and_fails(asked):
    asked.answer = {"analyses": [], "failed": 1, "total": 2, "ok": False}
    result = _invoke("cae", "multibody", ":stack")
    assert result.exit_code == 1
    assert "1 of 2 multibody scenario(s) did not run" in result.output


def test_what_a_run_left_is_asked_of_the_commands_every_analysis_s_is(asked):
    asked.answer = {"exports": [], "failed": []}
    _invoke("cae", "export", "--multibody", "-t", "yaml", "--at", "before", ":block")
    _invoke("cae", "render", "--multibody", "-t", "webm", "--from", "1", "--to", "3", ":block")
    exported, drawn = asked
    assert exported[0] == "cae.export" and drawn[0] == "cae.render"
    assert (exported[1]["analyses"], exported[1]["at"]) == (["multibody"], "before")
    assert (drawn[1]["analyses"], drawn[1]["from"], drawn[1]["to"]) == (["multibody"], 1.0, 3.0)


@pytest.mark.parametrize("command", ["info", "params"])
def test_it_is_described_like_any_other(asked, command):
    assert _invoke("cae", command, "multibody", "-S", "stable").exit_code == 0
    ((method, sent),) = asked
    assert method == "cae." + command
    assert (sent["analysis"], sent["kind"]) == ("multibody", "scene")
    # And the frequencies of a part are still not a scene's to be asked.
    refused = _invoke("cae", command, "dynamic", "-S", "stable")
    assert refused.exit_code == 2 and "only a part is analysed" in " ".join(refused.output.split())


def test_the_check_and_its_declaration_take_the_new_name_and_the_old(asked):
    asked.answer = {"ok": True}
    _invoke("qual", "add", "--multibody", "--set", "validation=after", "block", "stands")
    _invoke("qual", "add", "--simulation", "--path", "//e:x", "block", "stands")
    assert [(method, sent["subtype"], sent["path"]) for method, sent in asked] == [
        ("qual.add", "multibody", None),
        ("qual.add", "multibody", "//e:x"),
    ]
    del asked[:]
    # '--multibody' alone is what '--simulation' alone is: the runs, each reported.
    _invoke("qual", "test", "--multibody", "block")
    _invoke("qual", "test", "--simulation", "block")
    assert asked and asked[0] == asked[1]
