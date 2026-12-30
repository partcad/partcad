#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A client's messages over one tunnel after another (`partcad_client.remote.line`), with servers that do as a test says.

What two real ones do is in `test_restart.py`; here is what they do rarely: fail in the middle of a word, answer what
nobody asked, or stop while a client that came from another is still telling them who it is.
"""

import asyncio
import io
import logging

import pytest

from partcad_client.client import RemoteError
from partcad_client.remote import line as line_module
from partcad_client.remote.line import Line
from partcad_client.remote.tunnel import Unavailable
from partcad_utils.framing import encode_message, read_message
from partcad_utils.server_protocol import RESTARTING, RESTARTING_EVENT


def _messages(data):
    stream = io.BytesIO(bytes(data))
    while (message := read_message(stream)) is not None:
        yield message


class Server:
    """One end of a tunnel: what it was sent, and what it says or does about it."""

    root = "/srv/robot"
    runs_out = False
    restarting = False
    why_closed = "the connection was lost"

    def __init__(self, **answers):
        self.sent = []
        self.closed = False
        # A method and what it is answered with: a result, an error, or something done.
        self._answers = answers
        self._says = asyncio.Queue()

    def say(self, message):
        self._says.put_nowait(b"".join(encode_message(message)))

    def answer(self, message, result):
        self.say({"jsonrpc": "2.0", "id": message["id"], "result": result})

    def restart(self):
        self.say({"jsonrpc": "2.0", "method": RESTARTING_EVENT, "params": {"seconds": 0.1, "node": "one"}})

    def end(self, data=None):
        self._says.put_nowait(data)

    async def send(self, data):
        for message in _messages(data):
            self.sent.append(message)
            answer = self._answers.get(message["method"].replace(".", "_"))
            if callable(answer):
                answer(self, message)
            elif answer is not None:
                self.answer(message, answer)

    async def receive(self):
        return await self._says.get()

    async def close(self):
        self.closed = True

    @property
    def methods(self):
        return [message["method"] for message in self.sent]


class Client:
    """What a client says and is told, over a line to each of `servers` in turn."""

    def __init__(self, *servers):
        self.servers = list(servers)
        self.received = bytearray()
        self.over = []
        self._came = asyncio.Condition()

        async def opened(stranger):
            server = self.servers.pop(0) if self.servers else None
            if server is None:
                raise Unavailable("nobody is there")
            if isinstance(server, Exception):
                raise server
            return server

        async def ready():
            async with self._came:
                self._came.notify_all()

        self.line = Line("farm", "/home/ana/robot", opened, self.received.extend, ready, self._ended)

    def _ended(self, why):
        self.over.append(why)

    async def ask(self, number, method, **params):
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if number is not None:
            message["id"] = number
        await self.line.send(b"".join(encode_message(message)), message)

    def answers(self):
        return {message["id"]: message for message in _messages(self.received) if "id" in message}

    async def answer(self, number):
        while number not in self.answers():
            await asyncio.sleep(0.01)
        return self.answers()[number]


def played(play):
    """Run ``play``, within what a machine that does much else needs."""
    asyncio.run(asyncio.wait_for(play(), 60))


@pytest.fixture(autouse=True)
def soon(monkeypatch):
    monkeypatch.setattr(line_module, "AGAIN_SECONDS", 0.01)


def _fails(server, message):
    raise ConnectionResetError("Connection lost")


def test_what_is_given_up_is_told_to_whoever_has_it_and_to_nobody_else():
    async def play():
        one = Server(**{"$/cancelRequest": _fails})
        client = Client(one)
        await client.line.connect()
        await client.ask(1, "list.all")
        # Of a request that nobody made or that was answered: nothing to stop, and nobody to tell.
        await client.ask(None, "$/cancelRequest", id=7)
        assert one.methods == ["list.all"]
        # A connection that goes as it is told has stopped it already.
        await client.ask(None, "$/cancelRequest", id=1)
        assert one.methods == ["list.all", "$/cancelRequest"] and client.over == []
        # And a request its server did not finish is not asked of another once nobody wants it.
        one.restart()
        one.end()
        assert (await client.answer(1))["error"]["code"] == line_module.REQUEST_CANCELLED
        await client.line.close()

    played(play)


def test_the_next_server_is_asked_after_one_that_cannot_be_told_who_this_is():
    """Of two that answer the balancer and are gone by the first word, neither is the end of it."""

    async def play():
        loads = {"context_create": {"context": "c1"}}
        one = Server(**loads)
        # Restarts as well, found out as it is told what was loaded; and one that takes nothing, on its way out.
        two = Server(
            context_create=lambda server, message: server.say(
                {"jsonrpc": "2.0", "id": message["id"], "error": {"code": RESTARTING, "message": "stopping"}}
            )
        )
        three = Server(context_create=_fails)
        three.restarting = True
        three.end()
        four = Server(context_create={"context": "c4"}, list_all={"served": "by four"})
        client = Client(one, two, three, four)
        await client.line.connect()
        await client.ask(1, "context.create", url="file:///home/ana/robot")
        assert (await client.answer(1))["result"] == {"context": "c1"}
        await client.ask(2, "list.all", context="c1")
        one.restart()
        one.end()
        assert (await client.answer(2))["result"] == {"served": "by four"}
        assert one.methods == ["context.create", "list.all"] and three.methods == ["context.create"]
        # By the name the last one has for what the client calls 'c1'.
        assert four.sent[-1]["params"]["context"] == "c4" and four.sent[0]["params"]["url"] == "file:///srv/robot"
        # What this end asked for itself is nobody's to read.
        assert sorted(client.answers()) == [1, 2] and client.over == []
        await client.line.close()

    played(play)


def test_a_server_that_goes_as_the_first_message_waits_for_it_ends_the_line():
    async def play():
        one = Server()
        two = Server(list_all=_fails)
        two.why_closed = "the machine is gone"
        two.end()
        client = Client(one, two)
        await client.line.connect()
        await client.ask(1, "list.all")
        one.restart()
        one.end()
        while not client.over:
            await asyncio.sleep(0.01)
        # Why is what its own tunnel says, whoever noticed first.
        assert client.over == ["the machine is gone"] and client.line.ended
        await client.line.close()

    played(play)


def test_a_server_that_refuses_what_the_first_loaded_is_an_error_of_the_request():
    async def play():
        one = Server(package_load={"context": "c1"})

        def refuses(server, message):
            server.say({"jsonrpc": "2.0", "id": message["id"], "error": {"code": 1, "message": "no such package"}})

        client = Client(one, Server(package_load=refuses))
        await client.line.connect()
        await client.ask(1, "package.load", path="/home/ana/robot")
        await client.answer(1)
        await client.ask(2, "list.all")
        one.restart()
        one.end()
        said = (await client.answer(2))["error"]["message"]
        assert "no other took its place" in said and "connected to again, and answered: no such package" in said
        assert len(client.over) == 1

    played(play)


@pytest.mark.parametrize("failure", [KeyError("farm"), RemoteError("not logged in")], ids=["defect", "refused"])
def test_whatever_goes_wrong_on_the_way_to_another_the_client_is_answered(failure, caplog):
    async def play():
        client = Client(failure)
        # The first message is what connects, where nobody did before.
        await client.ask(1, "list.all")
        answer = await client.answer(1)
        assert str(failure) in answer["error"]["message"] and client.over == [str(failure)]
        # A defect of this end is in the log as well, and an answer of somebody else's is none.
        logged = "could not be made again" in caplog.text
        assert logged is isinstance(failure, KeyError)

    with caplog.at_level(logging.ERROR):
        played(play)


def test_a_server_that_does_not_speak_the_protocol_is_the_end_and_says_where():
    async def play():
        one = Server()
        client = Client(one)
        await client.line.connect()
        await client.ask(1, "list.all")
        one.end(b"HTTP/1.1 200 OK\r\n\r\n<html>")
        while not client.over:
            await asyncio.sleep(0.01)
        assert client.over != ["the connection was lost"] and one.closed
        await client.line.close()

    played(play)


def test_only_so_many_packages_are_said_again(monkeypatch):
    monkeypatch.setattr(line_module, "_LOADED_AT_MOST", 2)

    async def play():
        one = Server(package_load={"context": "c"})
        two = Server(package_load={"context": "c"}, list_all="listed")
        client = Client(one, two)
        await client.line.connect()
        for number, path in enumerate("abca", 1):
            await client.ask(number, "package.load", path="/home/ana/robot/" + path)
            await client.answer(number)
        # One that failed made nothing, and is not said again.
        await client.ask(9, "list.all")
        one.restart()
        one.end()
        assert (await client.answer(9))["result"] == "listed"
        # The last two, by when each was last asked for.
        loaded = [message["params"]["path"] for message in two.sent if message["method"] == "package.load"]
        assert loaded == ["/srv/robot/c", "/srv/robot/a"]
        await client.line.close()

    played(play)


def test_an_answer_nobody_waits_for_is_passed_on_and_harms_nothing():
    async def play():
        one = Server(list_all="listed")
        client = Client(one)
        await client.line.connect()
        one.say({"jsonrpc": "2.0", "id": 99, "result": "whose"})
        await client.ask(1, "list.all")
        assert (await client.answer(1))["result"] == "listed" and client.answers()[99]["result"] == "whose"
        assert client.over == []
        await client.line.close()

    played(play)
