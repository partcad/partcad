#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for `pc cae fea`, `pc cae dynamic`, `pc cae thermal` and `pc cae cfd`.

Both commands are `analysis_command()` with a different word, which is the whole
point of them sharing it: a user who has learned one has learned the other. What
is pinned here is the wrapping rather than the analysis -- what reaches the
daemon, and the two things this process does with what comes back.

The exit status is the part worth being careful about. A finding is what the user
asked about, so a run that produced one is a run whose answer is "no", and
`pc cae fea && ...` has to stop there; so is a scenario that did not run at all.
A run that found nothing is a pass and exits zero, the same way `pc qual test` does. Nothing here starts a solver: the daemon
call is replaced, because which request is sent is the contract and what a solver
would do with it is not this command's business.
"""

import json

import pytest
from click.testing import CliRunner

from partcad_cli.click import analysis as analysis_module
from partcad_cli.click.command import cli


@pytest.fixture
def analysed(monkeypatch):
    """Record the request `pc cae` sends, and answer it however a test wants."""

    class Recorder:
        def __init__(self):
            self.calls = []
            self.result = {"findings": [], "filepath": "/w/bracket.fea.glb"}

        def run(self, cli_ctx, method, params, needs_context=False):
            self.calls.append({"method": method, "params": params, "needs_context": needs_context})
            return self.result

    recorder = Recorder()
    monkeypatch.setattr(analysis_module, "run", recorder.run)
    return recorder


def _invoke(*args):
    return CliRunner().invoke(cli, ["--no-ansi", "cae", *args])


def test_fea_asks_the_daemon_for_the_analysis_it_is_named_after(analysed):
    """The one word the two commands differ in is the one that travels."""
    result = _invoke("fea", ":bracket")
    assert result.exit_code == 0, result.output
    (call,) = analysed.calls
    assert call["method"] == "cae.analyze"
    assert call["params"]["analysis"] == "fea"
    assert call["params"]["object"] == ":bracket"
    assert call["needs_context"] is True


def test_cfd_is_the_same_command_with_the_other_word(analysed):
    """Two analyses, one implementation: the difference is the section named."""
    assert _invoke("cfd", ":duct").exit_code == 0
    (call,) = analysed.calls
    assert call["method"] == "cae.analyze"
    assert call["params"]["analysis"] == "cfd"


def test_a_print_is_analysed_with_the_options_that_mean_something_for_one(analysed):
    """It has no scenarios to pick from, and nothing of what it is printed at is said here."""
    result = _invoke("warpage", ":bracket-printed", "-I", "element_size=0.8")
    assert result.exit_code == 0, result.output
    (call,) = analysed.calls
    assert call["method"] == "cae.analyze"
    assert (call["params"]["analysis"], call["params"]["object"]) == ("warpage", ":bracket-printed")
    assert call["params"]["scenario"] is None
    assert call["params"]["impl_params"] == ["element_size=0.8"]
    for option in (["-f", "loaded"], ["--remesh", "//pub/remesh:quad"], ["--bed-temperature", "60"]):
        refused = _invoke("warpage", ":bracket-printed", *option)
        assert refused.exit_code == 2 and "No such option" in refused.output, option
    assert len(analysed.calls) == 1


def test_a_print_out_of_tolerance_fails_the_command_and_its_features_are_in_the_json(analysed):
    analysed.result = {
        "analysis": "warpage",
        "ok": False,
        "findings": [{"severity": "error", "message": "Edge 7: 0.26 mm, tolerance 0.20 mm", "where": "edge:7"}],
        "features": [{"feature": "edge:7", "deviation": 0.26, "within": False}],
        "tolerance": 0.2,
    }
    result = _invoke("warpage", ":bracket-printed", "--json")
    assert result.exit_code == 1
    assert "edge:7" in result.stdout


def test_a_finding_makes_the_command_fail(analysed):
    """`pc cae fea && ...` stops on a finding, as `pc qual test` stops on a failure."""
    analysed.result = {"findings": [{"message": "too thin", "severity": "error"}]}
    assert _invoke("fea", ":bracket").exit_code == 1


def test_finding_nothing_is_a_pass(analysed):
    """An analysis that said nothing is the answer "fine", and exits zero."""
    analysed.result = {"findings": [], "filepath": "/w/bracket.fea.glb"}
    assert _invoke("fea", ":bracket").exit_code == 0


def test_json_prints_the_findings_as_the_array_they_are(analysed):
    """A machine-readable answer has to reach *this* process's stdout to be piped."""
    analysed.result = {"findings": [{"message": "too thin"}]}
    result = _invoke("fea", "--json", ":bracket")
    # Non-zero all the same: `--json` changes how the answer is printed, not
    # what the answer is.
    assert result.exit_code == 1
    assert json.loads(result.output) == [{"message": "too thin"}]
    assert analysed.calls[0]["params"]["json"] is True


def test_json_of_a_clean_run_is_an_empty_array(analysed):
    """Not "null", and not nothing: something reading this parses JSON."""
    analysed.result = {"findings": []}
    result = _invoke("fea", "--json", ":bracket")
    assert result.exit_code == 0
    assert json.loads(result.output) == []


def test_a_daemon_that_answered_with_nothing_is_not_a_failure(analysed):
    """No result is no findings, which is not the same as a finding."""
    analysed.result = None
    result = _invoke("fea", "--json", ":bracket")
    assert result.exit_code == 0
    assert json.loads(result.output) == []


def test_the_implementation_override_travels_verbatim(analysed):
    """`--implementation` is this run's solver, and the daemon is told which."""
    assert _invoke("fea", "-i", "//pub/feature/cae/calculix:fea", ":bracket").exit_code == 0
    assert analysed.calls[0]["params"]["implementation"] == "//pub/feature/cae/calculix:fea"


def test_the_output_directory_is_made_absolute(analysed, tmp_path, monkeypatch):
    """The model belongs in the user's working directory, not the daemon's.

    A daemon can be somewhere else entirely -- another directory, another
    machine -- so a relative path resolved on its side lands somewhere the user
    never asked for.
    """
    (tmp_path / "out").mkdir()
    monkeypatch.chdir(tmp_path)
    assert _invoke("fea", "-O", "out", ":bracket").exit_code == 0
    assert analysed.calls[0]["params"]["output_dir"] == str(tmp_path / "out")


def test_no_output_directory_means_the_configuration_decides(analysed):
    """Left out, the file goes where the `cae:` section puts it."""
    assert _invoke("fea", ":bracket").exit_code == 0
    assert analysed.calls[0]["params"]["output_dir"] is None


def test_every_scenario_runs_unless_one_is_named(analysed):
    """'pc cae fea :bracket' is every scenario, as 'pc qual test --simulation' is every simulation."""
    assert _invoke("fea", ":bracket").exit_code == 0
    assert analysed.calls[0]["params"]["scenario"] is None


@pytest.mark.parametrize("flag", ["-f", "--filter"])
def test_a_scenario_is_named_with_filter(analysed, flag):
    """The spelling 'pc qual test --simulation' selects one simulation with."""
    assert _invoke("thermal", flag, "in-use", ":heatsink").exit_code == 0
    assert analysed.calls[0]["params"]["scenario"] == "in-use"
    assert analysed.calls[0]["params"]["analysis"] == "thermal"


def test_json_tags_each_finding_with_its_scenario(analysed):
    """One array whatever ran, so that a script reading it needs to know nothing else."""
    analysed.result = {
        "findings": [{"message": "too thin", "scenario": "loaded"}, {"message": "rings", "scenario": "dropped"}],
        "total": 2,
        "failed": 0,
    }
    result = _invoke("fea", "--json", ":bracket")
    assert result.exit_code == 1
    assert [finding["scenario"] for finding in json.loads(result.output)] == ["loaded", "dropped"]


def test_the_daemon_s_verdict_is_the_exit_status(analysed):
    """Under a 'validation:' the implementation's findings do not decide, and the daemon says which way it went."""
    # A validation that held, over a finding of the implementation's own.
    analysed.result = {"findings": [{"message": "safety factor"}], "ok": True}
    assert _invoke("fea", ":bracket").exit_code == 0
    # One that did not hold, with nothing found.
    analysed.result = {"findings": [], "ok": False}
    assert _invoke("fea", ":bracket").exit_code == 1


def test_a_scenario_that_did_not_run_fails_the_command(analysed):
    """The daemon has said why; this says how many, and stops."""
    analysed.result = {"findings": [], "total": 3, "failed": 1}
    result = _invoke("dynamic", ":bracket")
    assert result.exit_code == 1
    assert "1 of 3 DYNAMIC scenario(s) did not run" in result.output


def test_an_implementation_parameter_travels_apart_from_the_parts_own(analysed):
    """'-I' is the solver's, '-p' the part's: they reach the daemon under two names, as written."""
    result = _invoke("fea", "-p", "length=30", "-I", "mesh_size=0.02", "--impl-param", "fea.self_weight=false", ":b")
    assert result.exit_code == 0, result.output
    params = analysed.calls[0]["params"]
    assert params["params"] == ["length=30"]
    assert params["impl_params"] == ["mesh_size=0.02", "fea.self_weight=false"]


def test_no_implementation_parameter_sends_an_empty_list(analysed):
    assert _invoke("fea", ":bracket").exit_code == 0
    assert analysed.calls[0]["params"]["impl_params"] == []


@pytest.mark.parametrize("written", ["mesh_size", "=0.02", "fea.=1"])
def test_an_implementation_parameter_that_is_not_an_assignment_is_refused_here(analysed, written):
    """Said before a daemon is started, as '-p' says it."""
    result = _invoke("fea", "-I", written, ":bracket")
    assert result.exit_code == 2
    assert analysed.calls == []


def test_params_asks_for_the_declaration_of_the_implementation_named(monkeypatch):
    from partcad_cli.click import engine as engine_module

    calls = []

    def run(cli_ctx, method, params, needs_context=False):
        calls.append((method, params, needs_context))
        return {"analysis": "fea", "implementation": "//pkg:fea", "parameters": [{"name": "mesh_size"}]}

    monkeypatch.setattr(engine_module, "run", run)
    result = _invoke("params", "fea", "-i", "//pkg:fea", "--json")
    assert result.exit_code == 0, result.output
    ((method, params, needs_context),) = calls
    assert (method, needs_context) == ("cae.params", True)
    assert params["analysis"] == "fea" and params["implementation"] == "//pkg:fea" and params["json"] is True
    assert json.loads(result.output)["parameters"] == [{"name": "mesh_size"}]

    calls.clear()
    assert _invoke("params", "thermal", "-f", "in-use", ":heatsink").exit_code == 0
    ((_, params, _),) = calls
    assert (params["analysis"], params["object"], params["scenario"], params["json"]) == (
        "thermal",
        ":heatsink",
        "in-use",
        False,
    )


def test_params_refuses_an_analysis_partcad_does_not_run():
    assert _invoke("params", "acoustic").exit_code == 2


def test_info_asks_the_same_question_as_params_and_more(monkeypatch):
    """'pc cae info' and 'pc cae params' send one request, each to its own method."""
    from partcad_cli.click import engine as engine_module

    calls = []

    def run(cli_ctx, method, params, needs_context=False):
        calls.append((method, params))
        return {"analysis": "fea"}

    monkeypatch.setattr(engine_module, "run", run)
    assert _invoke("info", "fea", "-f", "loaded", ":bracket").exit_code == 0
    assert _invoke("params", "fea", "-f", "loaded", ":bracket").exit_code == 0
    (info_method, info), (params_method, params) = calls
    assert (info_method, params_method) == ("cae.info", "cae.params")
    assert info == params


def test_whole_prints_the_answers_and_json_alone_still_the_findings(analysed):
    """What '--json' prints is what somebody's script reads: the numbers are asked for beside it."""
    analysed.result = {
        "findings": [],
        "analyses": [{"scenario": "gale", "measurements": {"drag": 12.5}, "ok": True}],
        "ok": True,
    }
    assert json.loads(_invoke("cfd", "--json", ":chair").output) == []
    (gale,) = json.loads(_invoke("cfd", "--json", "--whole", ":chair").output)
    assert gale["measurements"] == {"drag": 12.5}
    # A daemon that says no answers prints none, and asked without '--json' it is refused.
    analysed.result = {"findings": []}
    assert json.loads(_invoke("fea", "--json", "--whole", ":bracket").output) == []
    refused = _invoke("fea", "--whole", ":bracket")
    assert refused.exit_code == 2 and "ask for both" in refused.output
