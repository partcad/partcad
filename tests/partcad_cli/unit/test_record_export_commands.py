#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc cae export` and `pc qual sim export`: what reaches the daemon, and what this process writes.

The daemon may be on another machine, so it answers with bytes and names and no
path of its own (docs/design/export-and-render.md, specification 20), and these
commands write them, under `-O` or the current directory. Nothing here starts a
daemon: what the runs keep and refuse is pinned in
'tests/partcad_service_json_rpc/test_record_exports.py'.
"""

import base64
import os

import pytest
from click.testing import CliRunner

from partcad_cli.click import exported, service
from partcad_cli.click.command import cli
from partcad_cli.click.commands.cae import export as cae_export
from partcad_cli.click.commands.qual.sim import export as sim_export


@pytest.fixture
def answered(monkeypatch):
    """Record the request each command sends, and answer with 'files' a test sets."""

    class Recorder:
        def __init__(self):
            self.calls = []
            self.files = [{"name": "bracket.fea.loaded.inp", "content": b"*NODE\n"}]

        def run(self, cli_ctx, method, params, needs_context=False):
            self.calls.append({"method": method, "params": params, "needs_context": needs_context})
            return {"object": params.get("object"), "format": params.get("format"), "files": self.files}

    recorder = Recorder()
    monkeypatch.setattr(cae_export, "run", recorder.run)
    monkeypatch.setattr(sim_export, "run", recorder.run)
    return recorder


def _invoke(*args):
    return CliRunner().invoke(cli, ["--no-ansi", *args])


def test_cae_export_asks_for_the_type_of_the_analyses_flagged_and_writes_the_bytes(answered, tmp_path):
    result = _invoke(
        "cae", "export", "--fea", "--cfd", "-f", "loaded", "-t", "inp", "-I", "mesh_size=2", "-O", str(tmp_path), ":b"
    )

    assert result.exit_code == 0, result.output
    (call,) = answered.calls
    assert call["method"] == "cae.export" and call["needs_context"] is True
    assert call["params"]["analyses"] == ["fea", "cfd"]
    assert call["params"]["scenario"] == "loaded"
    assert call["params"]["format"] == "inp"
    assert call["params"]["impl_params"] == ["mesh_size=2"]
    assert (tmp_path / "bracket.fea.loaded.inp").read_bytes() == b"*NODE\n"
    assert "Wrote %s" % (tmp_path / "bracket.fea.loaded.inp") in result.output


def test_with_no_analysis_flagged_every_one_is_asked_for(answered, tmp_path):
    result = _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":b")

    assert result.exit_code == 0, result.output
    assert answered.calls[0]["params"]["analyses"] == []


def test_the_type_is_required():
    result = _invoke("cae", "export", ":b")

    assert result.exit_code == 2
    assert "--type" in result.output


def test_files_in_a_directory_and_base64_from_a_daemon_with_no_attachments_are_written_as_bytes(answered, tmp_path):
    answered.files = [
        {"name": "duct.cfd.inlet.case/system/controlDict", "content": base64.b64encode(b"simpleFoam\n").decode()},
        {"name": "duct.cfd.inlet.case/0/U", "content": b"\x00\x01"},
    ]

    result = _invoke("cae", "export", "--cfd", "-t", "case", "-O", str(tmp_path), ":duct")

    assert result.exit_code == 0, result.output
    assert (tmp_path / "duct.cfd.inlet.case" / "system" / "controlDict").read_bytes() == b"simpleFoam\n"
    assert (tmp_path / "duct.cfd.inlet.case" / "0" / "U").read_bytes() == b"\x00\x01"


@pytest.mark.parametrize("name", ["../escaped.inp", "/etc/escaped.inp", "a/../../escaped.inp", ""])
def test_a_name_that_leads_out_of_the_directory_is_refused_and_nothing_is_written(answered, tmp_path, name):
    target = tmp_path / "out"
    target.mkdir()
    answered.files = [{"name": name, "content": b"x"}]

    result = _invoke("cae", "export", "-t", "inp", "-O", str(target), ":b")

    assert result.exit_code == 1
    assert "outside the directory written to" in result.output
    assert not (tmp_path / "escaped.inp").exists()
    assert os.listdir(target) == []


def test_a_run_that_could_not_be_made_fails_the_command_after_the_others_are_written(answered, tmp_path, monkeypatch):
    def run(cli_ctx, method, params, needs_context=False):
        return {**answered.run(cli_ctx, method, params, needs_context), "failed": ["//:bracket: no mesher"]}

    monkeypatch.setattr(cae_export, "run", run)

    result = _invoke("cae", "export", "-t", "inp", "-O", str(tmp_path), ":bracket")

    assert result.exit_code == 1
    assert (tmp_path / "bracket.fea.loaded.inp").read_bytes() == b"*NODE\n"
    assert "1 run(s) could not be exported" in result.output and "no mesher" in result.output


def test_without_o_the_files_go_into_the_current_directory(answered, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    assert exported.write_files({"files": answered.files}) == [str(tmp_path / "bracket.fea.loaded.inp")]


def test_sim_export_sends_the_moment_only_when_it_is_said(answered, tmp_path):
    answered.files = [{"name": "block.stays.before.yaml", "content": b"bodies: {}\n"}]

    said = _invoke("qual", "sim", "export", "-t", "yaml", "--at", "before", "-O", str(tmp_path), "-S", ":world")
    unsaid = _invoke("qual", "sim", "export", "-t", "mjcf", "--plugin", "//sim:stub", "-O", str(tmp_path), ":block")

    assert said.exit_code == 0, said.output
    assert unsaid.exit_code == 0, unsaid.output
    first, second = answered.calls
    assert first["method"] == second["method"] == "qual.sim.export"
    assert first["params"]["at"] == "before" and first["params"]["scene"] is True
    assert "at" not in second["params"] and second["params"]["plugin"] == "//sim:stub"
    assert (tmp_path / "block.stays.before.yaml").read_bytes() == b"bodies: {}\n"


def test_sim_export_refuses_an_assembly_that_is_a_scene():
    result = _invoke("qual", "sim", "export", "-t", "yaml", "-a", "-S", ":x")

    assert result.exit_code == 2
    assert "not both" in result.output


def test_sim_export_says_its_parameters_are_the_plugin_s():
    result = _invoke("qual", "sim", "export", "--help")

    assert result.exit_code == 0
    assert "simulation plugin" in result.output
    assert "analysis implementation" not in result.output


# --- A daemon from before a method --------------------------------------------------


class _Connection:
    def __init__(self, serves):
        self.serves = serves
        self.asked = []

    def call(self, method, params, on_event=None):
        self.asked.append(method)
        if method not in self.serves:
            raise service._client.DaemonError({"code": -32601, "message": "Method not found: %s" % method})
        return {"method": method}

    def close(self):
        pass


@pytest.mark.parametrize(
    "serves, asked",
    [
        ({"design.export", "render.objects"}, ["design.export"]),
        ({"render.objects"}, ["design.export", "render.objects"]),
    ],
)
def test_a_daemon_from_before_a_method_is_asked_the_older_one(monkeypatch, serves, asked):
    connection = _Connection(serves)
    monkeypatch.setattr(service._client, "connect", lambda: connection)

    answer = service.run(None, "design.export", {}, older="render.objects")

    assert connection.asked == asked
    assert answer == {"method": asked[-1]}


def test_with_no_older_method_a_missing_one_is_the_error_it_was(monkeypatch):
    connection = _Connection(set())
    monkeypatch.setattr(service._client, "connect", lambda: connection)

    with pytest.raises(Exception, match="Method not found: cae.export"):
        service.run(None, "cae.export", {})
    assert connection.asked == ["cae.export"]


def test_another_error_is_not_retried_as_the_older_method(monkeypatch):
    class Refusing(_Connection):
        def call(self, method, params, on_event=None):
            self.asked.append(method)
            raise service._client.DaemonError({"code": -32002, "message": "refused"})

    connection = Refusing(set())
    monkeypatch.setattr(service._client, "connect", lambda: connection)

    with pytest.raises(Exception, match="refused"):
        service.run(None, "design.export", {}, older="render.objects")
    assert connection.asked == ["design.export"]
