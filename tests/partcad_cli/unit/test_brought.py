#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Files a server refuses to write into its workspace, written here (`partcad_cli.click.brought`)."""

import base64
from types import SimpleNamespace

import click
import pytest

from partcad_cli.click import service
from partcad_cli.click.brought import Brought
from partcad_client import client as _client
from partcad_utils import server_protocol


def _answer(**more):
    return {"filename": "a.step", "content": base64.b64encode(b"STEP").decode(), **more}


def test_the_same_is_asked_for_as_bytes_and_written_here(tmp_path, capfd):
    params = {"object": "a", "format": "step", "output_dir": str(tmp_path), "label": "Export"}
    instead = Brought(params)
    # As it was asked, with the context it is about, and nothing of where a file goes on the server.
    asked = instead.request("design.export", {**params, "context": "c"}, "no")
    assert asked == ("design.export", {"object": "a", "format": "step", "context": "c", "inline": True})
    older = Brought(params, "render.inline").request("render.objects", params, "no")
    assert older == ("render.inline", {"object": "a", "format": "step"})
    instead.take(_answer())
    assert (tmp_path / "a.step").read_bytes() == b"STEP"
    said = capfd.readouterr().err
    assert said.count("the files are written here") == 1
    data = {"content": base64.b64encode(b"BIN").decode()}
    instead.take({"files": [{"name": "a.gltf", **data}, {"name": "meshes/b.bin", **data}]})
    assert (tmp_path / "meshes" / "b.bin").read_bytes() == b"BIN"


SEVERAL = [
    {"object": "a"},
    {"format": "step"},
    {"format": "step", "object": "a", "recursive": True},
    {"format": "step", "object": "...:a"},
    {"format": "step", "object": "a", "package": "//robot..."},
]


@pytest.mark.parametrize("params", SEVERAL)
def test_a_run_over_more_than_one_says_where(tmp_path, params):
    with pytest.raises(click.ClickException, match="(?s)the server says no.*say where with '-O'"):
        Brought(params).request("design.export", params, "the server says no")
    where = {**params, "output_dir": str(tmp_path)}
    method, asked = Brought(where).request("design.export", where, "the server says no")
    assert method == "design.export" and asked == {**params, "inline": True}
    # The older commands bring one at a time, wherever to.
    with pytest.raises(click.ClickException, match="(?s)the server says no.*pc design export"):
        Brought(where, "render.inline").request("render.objects", where, "the server says no")


@pytest.mark.parametrize("name", ["../a.step", "/etc/a.step", "b/../../a.step", "c:a.step", "", None, 5, ".."])
def test_a_server_names_no_file_elsewhere(tmp_path, name):
    (tmp_path / "here").mkdir()
    instead = Brought({"output_dir": str(tmp_path / "here")})
    data = {"content": base64.b64encode(b"X").decode()}
    for answer in (_answer(filename=name), _answer(files=[{"name": "good", **data}, {"name": name, **data}])):
        with pytest.raises(click.ClickException, match="no name one is written under"):
            instead.take(answer)
    # Not even the one that is good: each is looked at before any is written.
    assert [path.name for path in tmp_path.rglob("*")] == ["here"]


def test_nothing_back_is_an_error(tmp_path):
    for answer in (None, {}, {"filename": "a", "content": ""}, {"files": []}):
        with pytest.raises(click.ClickException, match="No file came back"):
            Brought({"output_dir": str(tmp_path)}).take(answer)


class _Connection:
    """A server's, which refuses what writes unless whoever asks may."""

    remote = SimpleNamespace(name="farm")

    def __init__(self, may_write):
        self.may_write = may_write
        self.asked = []

    def call(self, method, params=None, on_event=None):
        self.asked.append((method, params))
        if self.may_write or params.get("inline"):
            return None if self.may_write else _answer()
        raise _client.DaemonError({"code": server_protocol.FORBIDDEN, "message": "read-only here"})

    def close(self):
        pass


@pytest.mark.parametrize("may_write", [True, False])
def test_a_command_says_once_where_the_files_went(tmp_path, monkeypatch, capfd, may_write):
    connection = _Connection(may_write)
    monkeypatch.setattr(_client, "connect", lambda **where: connection)
    params = {"object": "a", "format": "step", "output_dir": str(tmp_path)}
    service.run(None, "design.export", params, instead=Brought(params))
    said = capfd.readouterr().err
    assert said.count("Written by 'farm'") == (1 if may_write else 0)
    assert said.count("written here: %s" % tmp_path) == (0 if may_write else 1)
    assert len(connection.asked) == (1 if may_write else 2)
    assert (tmp_path / "a.step").exists() is not may_write


def test_nothing_is_said_of_this_machines_own_daemon(tmp_path, monkeypatch, capfd):
    connection = _Connection(True)
    connection.remote = None
    monkeypatch.setattr(_client, "connect", lambda **where: connection)
    service.run(None, "design.export", {"object": "a"}, instead=Brought({"object": "a"}))
    assert capfd.readouterr().err == ""
