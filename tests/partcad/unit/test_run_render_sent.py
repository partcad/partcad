#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A video drawn as a run's frames land, in a sandbox that is sent its files (docs/design/export-and-render.md, 4.3).

The two halves on this side, against a sandbox that answers as the container's
service does: what lands after the renderer started is sent in ('Sender'), and
the growing video is read out by offset ('_tail_remote'). Which sandboxes that
is ('record_render.exchanging') is asked of the service's protocol. The whole
of it, through the real service, is in 'test_fed_renders'.
"""

import asyncio
import os
import types

import pytest

from partcad import record_render, run_render, runtime_python_remote
from partcad_utils import container_service
from partcad_utils import feed as pc_feed


class _Sandbox:
    """Takes a sending once 'started', and grows 'video' by what the test appends: what a container answers."""

    def __init__(self, started=True):
        self.started = started
        self.received = []
        self.sendings = []
        self.video = bytearray()
        self.tails = []

    async def deliver_async(self, directory, files):
        self.sendings.append((directory, sorted(files)))
        if not self.started:
            return None
        self.received.extend(files.items())
        return sorted(files)

    async def tail_async(self, file, offset):
        self.tails.append((file, offset))
        if not self.started:
            return None
        return bytes(self.video[offset : offset + 4]), len(self.video)


def _run(coroutine):
    return asyncio.run(coroutine)


def test_what_lands_is_sent_in_the_order_it_landed_and_the_end_last():
    sandbox = _Sandbox()
    sender = run_render.Sender(sandbox, "/spool")

    async def go():
        render = asyncio.ensure_future(asyncio.sleep(30))
        running = asyncio.ensure_future(sender.run_async(render))
        sender.put("frame-00000003.json", b"3")
        sender.put("frame-00000004.json", b"4")
        await asyncio.sleep(0)
        sender.put(run_render.END, b"{}")
        await asyncio.wait_for(running, 10)
        render.cancel()

    _run(go())
    assert [name for name, _data in sandbox.received] == ["frame-00000003.json", "frame-00000004.json", "end.json"]
    assert {directory for directory, _names in sandbox.sendings} == {"/spool"}
    assert sender.queue == [] and sender.sent == 3


def test_a_sending_nobody_takes_is_tried_again_until_the_renderer_runs():
    """Not started yet: the container answers that nobody reads the directory, and it is asked again."""
    sandbox = _Sandbox(started=False)
    sender = run_render.Sender(sandbox, "/spool")

    async def go():
        render = asyncio.ensure_future(asyncio.sleep(30))
        sender.put("frame-00000001.json", b"1")
        sender.put(run_render.END, b"{}")
        running = asyncio.ensure_future(sender.run_async(render))
        while len(sandbox.sendings) < 2:
            await asyncio.sleep(0.01)
        sandbox.started = True
        await asyncio.wait_for(running, 10)
        render.cancel()

    _run(go())
    assert [name for name, _data in sandbox.received] == ["frame-00000001.json", "end.json"]
    assert all(names == ["end.json", "frame-00000001.json"] for _directory, names in sandbox.sendings)


def test_sending_stops_once_the_renderer_is_over_whatever_was_not_taken():
    sandbox = _Sandbox(started=False)
    sender = run_render.Sender(sandbox, "/spool")

    async def go():
        render = asyncio.ensure_future(asyncio.sleep(0))
        sender.put("frame-00000001.json", b"1")
        await render
        await asyncio.wait_for(sender.run_async(render), 10)

    _run(go())
    assert sandbox.received == [] and len(sender.queue) == 1


def test_sending_with_nothing_landed_stops_when_the_renderer_is_over():
    sandbox = _Sandbox()
    sender = run_render.Sender(sandbox, "/spool")

    async def go():
        render = asyncio.ensure_future(asyncio.sleep(0.05))
        await asyncio.wait_for(sender.run_async(render), 10)

    _run(go())
    assert sandbox.sendings == []


def test_one_sending_holds_to_its_bound_and_a_name_once(monkeypatch):
    monkeypatch.setattr(run_render, "SEND_MAX_BYTES", 5)
    sender = run_render.Sender(_Sandbox(), "/spool")
    for name, data in (("a", b"12"), ("b", b"34"), ("c", b"56"), ("d", b"7")):
        sender.put(name, data)
    assert [name for name, _data in sender._batch()] == ["a", "b"]
    del sender.queue[:2]
    assert [name for name, _data in sender._batch()] == ["c", "d"]
    # One larger than the bound still goes, alone.
    sender.queue = [("big", b"123456789"), ("e", b"1")]
    assert [name for name, _data in sender._batch()] == ["big"]
    # A name twice: the later one goes in the next sending, after the first.
    sender.queue = [("manifest.json", b"1"), ("manifest.json", b"2")]
    assert sender._batch() == [("manifest.json", b"1")]


def test_the_video_is_read_out_as_it_grows_and_the_rest_here_once_it_is_back(tmp_path):
    sandbox = _Sandbox()
    path = tmp_path / "run.webm"
    pieces = []

    async def go():
        done = asyncio.Event()
        tail = asyncio.ensure_future(
            run_render._tail_remote(sandbox, str(path), run_render._Pieces(lambda o, d: pieces.append((o, d))), done)
        )
        sandbox.video += b"0123456789"
        while sum(len(data) for _offset, data in pieces) < 10:
            await asyncio.sleep(0.01)
        # Back with the answer: the header written again, and more after it.
        path.write_bytes(b"XX23456789abc")
        done.set()
        return await asyncio.wait_for(tail, 10)

    size = _run(go())
    # Asked by offset, in pieces of at most what one answer carries.
    assert pieces[:3] == [(0, b"0123"), (4, b"4567"), (8, b"89")]
    # Then, from the file that came back: the piece the encoder went back over,
    # again where it was, and what follows (W2) - and how large it came to.
    assert pieces[3:] == [(0, b"XX23"), (10, b"abc")]
    assert size == 13
    assert {file for file, _offset in sandbox.tails} == {str(path)}


def test_a_video_that_never_grew_there_is_handed_on_whole_once_it_is_back(tmp_path):
    sandbox = _Sandbox(started=False)
    path = tmp_path / "run.webm"
    pieces = []

    async def go():
        done = asyncio.Event()
        tail = asyncio.ensure_future(
            run_render._tail_remote(sandbox, str(path), run_render._Pieces(lambda o, d: pieces.append((o, d))), done)
        )
        await asyncio.sleep(0.3)
        path.write_bytes(b"x" * (pc_feed.MAX_VIDEO_CHUNK + 1))
        done.set()
        await asyncio.wait_for(tail, 10)

    _run(go())
    assert [(offset, len(data)) for offset, data in pieces] == [
        (0, pc_feed.MAX_VIDEO_CHUNK),
        (pc_feed.MAX_VIDEO_CHUNK, 1),
    ]


def test_what_a_closed_file_holds_past_the_stream_is_handed_on_only_after_what_it_went_back_over(tmp_path):
    """Review E1 of the N re-check: the stream is put in place of by the same file closed, which holds its cue points
    past where the stream ended. Read as growth, they reached a client before anything said the file was being written
    again, and the editor's player, appending what came as a stream, found them inside a cluster and stopped. Only the
    file first found grows; the closed one is handed on once it is closed: what it went back over first, then the rest.
    """
    path = tmp_path / "run.webm"
    pieces = []

    async def go():
        done = asyncio.Event()
        tail = asyncio.ensure_future(
            run_render._tail(str(path), run_render._Pieces(lambda o, d: pieces.append((o, d))), done)
        )
        path.write_bytes(b"0123456789")
        while sum(len(data) for _offset, data in pieces) < 10:
            await asyncio.sleep(0.01)
        # Closed: another file in its place, the header written again and the cue points after the stream's end.
        closed = tmp_path / ".run.webm.partial"
        closed.write_bytes(b"XX23456789cues")
        os.replace(closed, path)
        await asyncio.sleep(3 * run_render.VIDEO_POLL_SECONDS)
        assert sum(len(data) for _offset, data in pieces) == 10, pieces
        done.set()
        return await asyncio.wait_for(tail, 10)

    assert _run(go()) == 14
    assert pieces == [(0, b"0123456789"), (0, b"XX23456789"), (10, b"cues")]


def test_a_container_saying_another_file_is_read_no_further_as_the_stream(tmp_path):
    """The same, of a video read out of a sandbox that is sent its files: its service says which file it read."""
    sandbox = _Sandbox()
    path = tmp_path / "run.webm"
    pieces = []
    files = ["1:10"]

    async def tail_async(file, offset):
        sandbox.tails.append((file, offset))
        return bytes(sandbox.video[offset : offset + 4]), len(sandbox.video), files[-1]

    sandbox.tail_async = tail_async

    async def go():
        done = asyncio.Event()
        tail = asyncio.ensure_future(
            run_render._tail_remote(sandbox, str(path), run_render._Pieces(lambda o, d: pieces.append((o, d))), done)
        )
        sandbox.video += b"01234567"
        while sum(len(data) for _offset, data in pieces) < 8:
            await asyncio.sleep(0.01)
        # Closed in there: another file, longer, in its place.
        sandbox.video[:] = b"XX234567cues"
        files.append("1:11")
        await asyncio.sleep(3 * run_render.VIDEO_POLL_SECONDS)
        assert sum(len(data) for _offset, data in pieces) == 8, pieces
        path.write_bytes(bytes(sandbox.video))
        done.set()
        return await asyncio.wait_for(tail, 10)

    assert _run(go()) == 12
    assert pieces == [(0, b"0123"), (4, b"4567"), (0, b"XX23"), (8, b"cues")]


class _Runtime(runtime_python_remote.RemotePythonRuntime):
    """A sandbox sent its files, whose service speaks 'protocol'."""

    def __init__(self, protocol):
        self.EXCHANGES_FILES = True
        self._protocol = protocol

    def _client(self):
        return types.SimpleNamespace(protocol=lambda: self._protocol)


class _Sharing:
    EXCHANGES_FILES = False


def _impl(container=None):
    return types.SimpleNamespace(container=container, python_version=lambda: "3.12", docker_image=None)


@pytest.mark.parametrize(
    "runtime, exchanging, live",
    [
        (_Sharing(), False, True),
        (_Runtime(container_service.LIVE_PROTOCOL), True, True),
        (_Runtime(container_service.LIVE_PROTOCOL - 1), False, False),
        (_Runtime(None), False, False),
    ],
)
def test_a_video_is_drawn_live_where_the_sandbox_shares_the_files_or_can_be_sent_them(runtime, exchanging, live):
    ctx = types.SimpleNamespace(get_python_runtime=lambda **kwargs: runtime)
    assert (record_render.exchanging(ctx, _impl()) is runtime) is exchanging
    assert record_render.fuses_live(ctx, _impl()) is live
    # A container of the implementation's own is sent the frames there are.
    assert record_render.fuses_live(ctx, _impl(container={"image": "x"})) is False
