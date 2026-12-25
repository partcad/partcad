#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for the optional HTTP + SSE transport."""

import asyncio
import base64
import json
import threading

import aiohttp
from aiohttp.test_utils import TestClient, TestServer

from partcad_service_json_rpc.core import events
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.transport import http as http_transport


def _run(coro):
    return asyncio.run(coro)


def test_post_rpc_returns_a_jsonrpc_result():
    app = http_transport.build_app(Session(), {"ping": lambda s, p: "pong"})

    async def run():
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
            assert resp.status == 200
            return await resp.json()

    assert _run(run()) == {"jsonrpc": "2.0", "id": 1, "result": "pong"}


def test_post_notification_returns_empty_object_and_still_runs():
    ran = []
    app = http_transport.build_app(Session(), {"note": lambda s, p: ran.append(p)})

    async def run():
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/rpc", json={"jsonrpc": "2.0", "method": "note", "params": {"x": 1}})
            return resp.status, await resp.json()

    status, body = _run(run())
    assert status == 200
    assert body == {}
    assert ran == [{"x": 1}]


def test_unknown_method_returns_method_not_found():
    app = http_transport.build_app(Session(), {})

    async def run():
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/rpc", json={"jsonrpc": "2.0", "id": 2, "method": "nope"})
            return await resp.json()

    assert _run(run())["error"]["code"] == -32601


def test_events_stream_delivers_emitted_notifications():
    def go(session, params):
        session.emitter.emit(events.ITEMS, {"name": "//"})
        return "ok"

    app = http_transport.build_app(Session(), {"go": go})

    async def run():
        async with TestClient(TestServer(app)) as client:
            resp = await client.get("/events")
            assert resp.status == 200
            await client.post("/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "go"})
            line = await asyncio.wait_for(resp.content.readuntil(b"\n\n"), timeout=5)
            return line.decode()

    line = _run(run())
    assert "items" in line
    assert "//" in line


def test_nothing_is_encoded_on_the_event_loop(monkeypatch):
    # The loop is every client's: an answer with a big file in it used to be
    # base64-encoded and dumped there while every other request waited.
    encoded_on = []

    def recording(real):
        def record(message):
            encoded_on.append(threading.current_thread())
            return real(message)

        return record

    monkeypatch.setattr(http_transport, "to_json", recording(http_transport.to_json))
    monkeypatch.setattr(http_transport, "json_body", recording(http_transport.json_body))

    def go(session, params):
        session.emitter.emit(events.ITEMS, {"name": "//"})
        return {"content": b"\x89PNG" * 1000}

    app = http_transport.build_app(Session(), {"go": go})

    async def run():
        async with TestClient(TestServer(app)) as client:
            events_stream = await client.get("/events")
            resp = await client.post("/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "go"})
            body = await resp.json()
            await asyncio.wait_for(events_stream.content.readuntil(b"\n\n"), timeout=5)
            return threading.current_thread(), body, resp.headers["Content-Type"]

    loop_thread, body, content_type = _run(run())
    assert body["result"]["content"] == base64.b64encode(b"\x89PNG" * 1000).decode("ascii")
    assert content_type == "application/json; charset=utf-8"
    assert len(encoded_on) == 2
    assert loop_thread not in encoded_on


def test_an_event_is_encoded_once_however_many_streams_it_goes_to(monkeypatch):
    calls = []
    real = http_transport.to_json
    monkeypatch.setattr(http_transport, "to_json", lambda message: calls.append(message) or real(message))
    answers = []
    body = http_transport.json_body
    monkeypatch.setattr(http_transport, "json_body", lambda message: answers.append(message) or body(message))

    def go(session, params):
        session.emitter.emit(events.ITEMS, {"name": "//"})
        return "ok"

    app = http_transport.build_app(Session(), {"go": go})

    async def run():
        async with TestClient(TestServer(app)) as client:
            streams = [await client.get("/events") for _ in range(3)]
            await client.post("/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "go"})
            return [await asyncio.wait_for(s.content.readuntil(b"\n\n"), timeout=5) for s in streams]

    lines = _run(run())
    assert len(set(lines)) == 1 and b"items" in lines[0]
    # One for the event; the answer is written as its own body.
    assert len(calls) == 1 and len(answers) == 1


def test_an_event_stream_that_lets_too_much_pile_up_is_dropped():
    async def run():
        subscriber = http_transport._Subscriber(max_backlog=10)
        subscriber.put(b"x" * 8)
        first = subscriber.dropped
        # Never too big on its own: only what waits behind another.
        lone = http_transport._Subscriber(max_backlog=10)
        lone.put(b"y" * 100)
        subscriber.put(b"z" * 8)
        return first, lone.dropped, subscriber.dropped, list(subscriber.events)

    first, lone, dropped, left = _run(run())
    assert first is None and lone is None
    assert dropped is not None and "stopped reading" in dropped
    assert left == []


def test_a_file_in_an_answer_is_streamed_from_its_file_off_the_loop_and_never_held_whole(tmp_path, monkeypatch):
    """V13: a render or an export's kept file is read a chunk at a time as it is sent, its length announced first."""
    from partcad_utils import framing

    content = bytes(range(256)) * (3 * framing.FILE_CHUNK // 256 + 7)
    path = tmp_path / "video.webm"
    path.write_bytes(content)
    read_on = []
    chunks = framing.FileAttachment.chunks

    def recording(self, chunk=framing.FILE_CHUNK):
        for data in chunks(self, chunk):
            read_on.append(threading.current_thread())
            yield data

    def never(self):
        raise AssertionError("a file in an answer was read whole")

    monkeypatch.setattr(framing.FileAttachment, "chunks", recording)
    monkeypatch.setattr(framing.FileAttachment, "read", never)
    app = http_transport.build_app(Session(), {"go": lambda s, p: {"content": framing.FileAttachment.open(str(path))}})

    async def run():
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "go"})
            raw = await resp.read()
            return threading.current_thread(), resp.headers, raw

    loop_thread, headers, raw = _run(run())
    assert int(headers["Content-Length"]) == len(raw)
    assert headers["Content-Type"] == "application/json; charset=utf-8"
    body = json.loads(raw)
    assert body["id"] == 1 and base64.b64decode(body["result"]["content"]) == content
    # Several reads, none of them on the loop.
    assert len(read_on) >= 3 and loop_thread not in read_on


def test_a_file_found_shorter_than_announced_cuts_the_answer_off_and_the_service_goes_on(tmp_path):
    from partcad_utils import framing

    path = tmp_path / "video.webm"
    path.write_bytes(b"x" * 1000)

    def go(session, params):
        attached = framing.FileAttachment.open(str(path))
        # Made when the file held 1000 bytes; it has lost some since.
        with open(str(path), "r+b") as f:
            f.truncate(10)
        return {"content": attached}

    app = http_transport.build_app(Session(), {"go": go, "ping": lambda s, p: "pong"})

    async def run():
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "go"})
            try:
                raw = await resp.read()
            except aiohttp.ClientPayloadError:
                raw = None
            again = await client.post("/rpc", json={"jsonrpc": "2.0", "id": 2, "method": "ping"})
            return raw, await again.json()

    raw, again = _run(run())
    # Never a body that ends early under its announced length, read as whole.
    assert raw is None
    assert again == {"jsonrpc": "2.0", "id": 2, "result": "pong"}


# ---- served to this machine, and to no page in a browser on it (specification 2)


def _answered(headers):
    ran = []
    app = http_transport.build_app(Session(), {"ping": lambda s, p: ran.append(p) or "pong"})

    async def run():
        async with TestClient(TestServer(app)) as client:
            called = await client.post("/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=headers)
            listened = await client.get("/events", headers=headers)
            listened.close()
            return called.status, listened.status

    return _run(run()), bool(ran)


def test_a_request_with_an_origin_is_refused_before_it_is_read():
    """A page posts to a loopback port from any site: only a browser says 'Origin', and no client here is one."""
    for origin in ("https://example.com", "http://localhost:8017", "null", ""):
        assert _answered({"Origin": origin}) == ((403, 403), False)


def test_a_host_that_is_not_this_machine_is_refused():
    """DNS rebinding: the page's own name, resolved to 127.0.0.1 once the page has loaded."""
    for host in ("evil.example.com", "evil.example.com:8017", "127.0.0.1.nip.io", "192.168.1.4:8017"):
        assert _answered({"Host": host}) == ((403, 403), False)


def test_a_program_on_this_machine_is_served():
    for host in ("localhost", "localhost:8017", "127.0.0.1:8017", "[::1]:8017"):
        assert _answered({"Host": host}) == ((200, 200), True)
