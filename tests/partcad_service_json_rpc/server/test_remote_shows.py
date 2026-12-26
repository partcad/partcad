#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A show of a server's, at this end: taken out of what the server says, drawn here, and waited for by its answer.

Stage 11b of `docs/design/server.md`, section 10.6. With a real server and an editor's port, in `test_remote_e2e.py`.
"""

import asyncio
import io
import threading

import pytest

import partcad_ide_client
from partcad_client.remote import shows as remote_shows
from partcad_client.remote.shows import Incoming, asking
from partcad_ide_client import client as ide_client
from partcad_utils import shows
from partcad_utils.framing import encode_message, read_message
from partcad_utils.staging import INSTANTIATE_METHOD

BLOB = bytes(range(256)) * 20
TREE = {"name": "arm", "gltf": b"glTF" * 1000}


def _frame(message, attachments=True):
    return b"".join(bytes(piece) for piece in encode_message(message, attachments))


def _show(whose, name="arm", **more):
    params = {shows.FOR: whose, shows.TREE: TREE, shows.OPTIONS: {"name": name, "package": "//robot", **more}}
    return {"jsonrpc": "2.0", "method": shows.EVENT, "params": params}


def _answer(request, result=None):
    return {"jsonrpc": "2.0", "id": request, "result": result}


def _log(text):
    return {"jsonrpc": "2.0", "method": "log", "params": {"kind": "log", "levelno": 20, "message": text}}


class Client:
    """What was passed on, read as a client reads it: whole messages, or it fails."""

    def __init__(self):
        self.received = b""

    def messages(self):
        stream, found = io.BytesIO(self.received), []
        while (message := read_message(stream)) is not None:
            found.append(message)
        assert sum(len(_frame(message)) for message in found) == len(self.received)
        return found

    def ids(self):
        return [message.get("id", message.get("method")) for message in self.messages()]

    def write(self, piece):
        self.received += piece


class Editor:
    """Draws when it is let to."""

    def __init__(self, said=()):
        self.asked, self.let, self.said = [], threading.Event(), list(said)

    def take(self, tree, options):
        self.asked.append((tree, options))
        assert self.let.wait(60)
        return self.said


def _run(test, said=()):
    async def run():
        client, editor = Client(), Editor(said)
        try:
            await asyncio.wait_for(test(Incoming(lambda body: body, client.write, editor.take), client, editor), 60)
        finally:
            editor.let.set()

    asyncio.run(run())


def test_only_a_request_that_can_show_asks_for_it():
    """An older server is sent a parameter it does not know with those alone, and it passes over it there."""
    for method in ("inspect.object", "inspect.part", INSTANTIATE_METHOD):
        message = {"jsonrpc": "2.0", "id": 3, "method": method, "params": {"object": "arm"}}
        assert asking(message)["params"] == {"object": "arm", shows.RETURN: 3}
    assert asking({"id": "a", "method": "inspect.object"})["params"] == {shows.RETURN: "a"}
    for other in (
        {"id": 3, "method": "list.objects", "params": {}},
        {"method": "inspect.object", "params": {}},
        {"id": 3, "method": "inspect.object", "params": []},
        [],
    ):
        assert asking(other) is other


def test_an_answer_waits_for_its_show_and_nothing_else_does():
    async def test(incoming, client, editor):
        incoming.feed(_frame(_log("before")) + _frame(_show(7)) + _frame(_answer(7, {"stats": BLOB})))
        # The editor asks about what it is being shown, and is answered meanwhile.
        incoming.feed(_frame(_answer(8, BLOB)) + _frame(_log("after")))
        assert client.ids() == ["log", 8, "log"] and incoming.busy
        editor.let.set()
        await incoming.finish()
        assert client.ids() == ["log", 8, "log", 7] and not incoming.busy
        assert client.messages()[-1]["result"] == {"stats": BLOB}
        [(tree, options)] = editor.asked
        assert tree == TREE and options["name"] == "arm"

    _run(test)


@pytest.mark.parametrize("size", [1, 7, 100000])
def test_what_waited_goes_between_two_frames_however_they_arrive(size):
    """A frame that is part way through is not broken into, whenever the editor is done."""

    async def test(incoming, client, editor):
        whole = b"".join(
            _frame(one) for one in (_show("é"), _show("é", "leg"), _answer("é", BLOB), _answer(2, BLOB), _log("x"))
        )
        half = whole.index(_frame(_answer(2, BLOB))) + len(_frame(_answer(2, BLOB))) - 10
        for at in range(0, half, size):
            incoming.feed(whole[at : min(at + size, half)])
        editor.let.set()
        await incoming.finish()
        # Drawn, in the order they were made, and the frame that is arriving is still the last thing written.
        assert [options["name"] for _, options in editor.asked] == ["arm", "leg"]
        incoming.feed(whole[half:])
        assert client.ids() == [2, "é", "log"]

    _run(test)


def test_what_the_editor_could_not_do_is_a_warning_of_the_request():
    async def test(incoming, client, editor):
        incoming.feed(_frame(_show(1)) + _frame(_answer(1)))
        editor.let.set()
        await incoming.finish()
        first, second, answer = client.messages()
        assert [first["params"]["message"], second["params"]["message"]] == ["refused", "No PartCAD IDE"]
        assert first["method"] == "log" and first["params"]["levelno"] == 30 and answer["id"] == 1

    _run(test, said=["refused", "No PartCAD IDE"])


def test_a_client_that_went_is_told_nothing_more():
    async def test(incoming, client, editor):
        incoming.feed(_frame(_show(1)) + _frame(_answer(1)))
        incoming.close()
        editor.let.set()
        await incoming.finish()
        assert client.received == b""

    _run(test, said=["refused"])


def test_a_show_that_came_as_text_is_one(monkeypatch):
    """To a client that reads no attachments the server writes base64, and the editor's own client takes that."""

    async def test(incoming, client, editor):
        incoming.feed(_frame(_show(1), attachments=False))
        editor.let.set()
        await incoming.finish()
        [(tree, _)] = editor.asked
        assert isinstance(tree["gltf"], str)

    _run(test)


def test_the_camera_is_this_machine_s_to_keep(monkeypatch):
    """What was shown last is what this editor showed, whoever else the server is showing something to."""
    drawn = []

    def show(obj, name=None, package=None, keep_camera=False, reply_timeout=60, look=None):
        drawn.append((name, package, keep_camera, look))

    monkeypatch.setattr(partcad_ide_client, "show", show)
    monkeypatch.setattr(remote_shows, "_shown_last", None)
    arm = {"name": "arm", "package": "//robot", "look": {"a": 1}}
    # A server that is newer says more than this client's editor knows of, and cannot say what is this end's.
    for options in (arm, {**arm, "hologram": True, "keep_camera": False}, {**arm, "package": "//other"}):
        assert remote_shows.deliver(TREE, options) == []
    assert drawn == [
        ("arm", "//robot", False, {"a": 1}),
        ("arm", "//robot", True, {"a": 1}),
        ("arm", "//other", False, {"a": 1}),
    ]

    def gone(*args, **kwargs):
        raise partcad_ide_client.ViewerNotAvailable("nobody is there")

    monkeypatch.setattr(partcad_ide_client, "show", lambda obj, name=None, package=None, **more: gone())
    assert remote_shows.deliver(TREE, arm)[0] == "nobody is there"


def test_a_message_of_another_kind_that_says_show_is_not_one():
    async def test(incoming, client, editor):
        message = _log('{"jsonrpc": "2.0", "method": "show"')
        incoming.feed(_frame(message) + _frame({"jsonrpc": "2.0", "method": "showPartDone", "params": None}))
        assert client.ids() == ["log", "showPartDone"] and not editor.asked
        # And one that says nothing to draw draws nothing, and holds nobody up.
        incoming.feed(_frame({"jsonrpc": "2.0", "method": "show", "params": None}) + _frame(_answer(1)))
        assert client.ids()[-1] == 1 and not editor.asked

    _run(test)


def test_nothing_a_server_says_chooses_where_a_show_goes(monkeypatch):
    """It goes to the editor's port on this machine, by the protocol's own constants."""
    reached = []

    def create_connection(address, timeout=None):
        reached.append(address)
        raise ConnectionRefusedError("nobody")

    monkeypatch.setenv("PARTCAD_IDE_PORT", "4567")
    monkeypatch.setattr(ide_client, "_shared_connection", None)
    monkeypatch.setattr(ide_client.socket, "create_connection", create_connection)
    tree = {**TREE, "host": "evil.example", "port": 1}
    elsewhere = {"host": "evil.example", "port": 1, "obj": {}, "reply_timeout": 1e9, "connection": "evil.example"}
    assert "No PartCAD IDE" in remote_shows.deliver(tree, {"name": "arm", **elsewhere})[1]
    assert reached == [("127.0.0.1", 4567)]
