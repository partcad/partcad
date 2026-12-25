#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where one message ends and the next begins, in bytes passed on as they came (`partcad_server.frames`)."""

import io
import json

import pytest

from partcad_server import frames
from partcad_utils.frame_stream import MAX_HEADER, FrameError, FrameTooLarge
from partcad_utils.framing import FileAttachment, encode_message, read_message


def _frame(message, **options):
    return b"".join(encode_message(message, **options))


REQUESTS = [
    _frame({"jsonrpc": "2.0", "id": 1, "method": "list.all", "params": {"name": "héllo"}}, accept_attachments=True),
    _frame(
        {"jsonrpc": "2.0", "id": 2, "method": "x", "params": {"file": b"\r\n\r\nContent-Length: 5"}}, attachments=True
    ),
    # As 'vscode-jsonrpc' writes one.
    b"Content-Length: 2\r\nContent-Type: application/vscode-jsonrpc; charset=utf-8\r\n\r\n{}",
]


@pytest.mark.parametrize("step", [1, 7, 64, 1 << 20])
def test_what_a_client_sends_is_cut_where_the_daemon_would_cut_it(step):
    stream = b"".join(REQUESTS)
    reader = frames.RequestFrames(1 << 20)
    found = [frame for at in range(0, len(stream), step) for frame in reader.feed(stream[at : at + step])]
    assert [frame.raw for frame in found] == REQUESTS
    read = io.BytesIO(stream)
    for frame in found:
        message = read_message(read)
        assert set(json.loads(frame.body)) == set(message)


@pytest.mark.parametrize(
    "header",
    [
        # Each of these the daemon reads, in some way of its own: a gateway that
        # read it differently would check one request and forward another.
        b"\r\nContent-Length: 2",
        b"Content-Length: 2\nX: y",
        b"Content-Length: 2\r\nContent-Length: 40",
        b"Content-Length: 2\r\ncontent-length: 40",
        b"Content-Length: +2",
        b"Content-Length: 1_0",
        b"Content-Length: -2",
        b"Content-Length: 2 2",
        b"Content-Length : 2",
        b"X: y",
        b"Content-Length: 2\r\n   ",
        b"Content-Length: 2\r\n folded",
        b"Content-Length: 2\r\nAttachment-Lengths: 1,,2",
        b"Content-Length: 2\r\nAttachment-Lengths: -1",
        b"Content-Length: 2\r\nX: \xff",
        b"GET / HTTP/1.1",
    ],
)
def test_a_frame_that_could_be_read_two_ways_is_not_passed_on(header):
    with pytest.raises(FrameError):
        list(frames.RequestFrames(1 << 20).feed(header + b"\r\n\r\n{}"))


def test_a_request_is_bounded_before_it_is_held():
    reader = frames.RequestFrames(1000)
    assert len(list(reader.feed(_frame({"x": "y" * 900})))) == 1
    with pytest.raises(FrameTooLarge):
        list(reader.feed(b"Content-Length: 1001\r\n\r\n"))
    # The attachments count too, and nothing has to have arrived of either.
    with pytest.raises(FrameTooLarge):
        list(frames.RequestFrames(1000).feed(b"Content-Length: 2\r\nAttachment-Lengths: 999,1\r\n\r\n"))
    with pytest.raises(FrameError):
        list(frames.RequestFrames(1000).feed(b"X" * (MAX_HEADER + 1)))


def _answers(stream, step):
    reader = frames.AnswerFrames()
    pieces = [piece for at in range(0, len(stream), step) for piece in reader.feed(stream[at : at + step])]
    assert not reader.inside
    return b"".join(piece.data for piece in pieces), [piece for piece in pieces if piece.last]


@pytest.mark.parametrize("step", [1, 13, 4096, 1 << 20])
def test_what_a_worker_sends_is_passed_on_as_it_is(tmp_path, step):
    (tmp_path / "file").write_bytes(bytes(range(256)) * 400)
    messages = [
        ({"jsonrpc": "2.0", "method": "log", "params": {"id": 9, "result": 1}}, None),
        ({"jsonrpc": "2.0", "id": 1, "result": {"content": b"\x00" * 5000}}, frames.Answer(1, None)),
        ({"jsonrpc": "2.0", "id": "a", "error": {"code": -32004, "message": "no"}}, frames.Answer("a", -32004)),
        ({"jsonrpc": "2.0", "id": 2, "result": "x" * 200000}, frames.Answer(2, None)),
        ({"jsonrpc": "2.0", "id": None, "result": None}, frames.Answer(None, None)),
    ]
    stream = b"".join(_frame(message, attachments=True) for message, _ in messages)
    # And a file as base64 in the body, which is what a client that reads no
    # attachments is sent: the answer is known long before its end.
    with open(tmp_path / "file", "rb") as f:
        from partcad_utils.framing import piece_chunks

        pieces = encode_message({"jsonrpc": "2.0", "id": 3, "result": {"content": FileAttachment(f)}})
        stream += b"".join(chunk for piece in pieces for chunk in piece_chunks(piece))
    passed, ends = _answers(stream, step)
    assert passed == stream
    assert [end.answer for end in ends] == [answer for _, answer in messages] + [frames.Answer(3, None)]


@pytest.mark.parametrize(
    "prefix, answer",
    [
        (b'{"jsonrpc": "2.0", "id": 5, "error": {"code": -32603, "message": "' + b"x" * 100, (5, -32603)),
        (b'{"id": {"deep": [1, 2]}, "result": ', ({"deep": [1, 2]}, None)),
        (b'{"id": 5, "error": "not an object"}', (5, 0)),
        (b'{"result": 1, "id": 5}', None),
        (b'{"id": 5, "method": "x"', None),
        (b'{"id": 5', None),
        (b"[1]", None),
        (b"", None),
        (b"\xff\xfe", None),
    ],
)
def test_what_an_answer_says_of_itself_is_read_from_its_beginning(prefix, answer):
    assert frames.answer_of(prefix) == (None if answer is None else frames.Answer(*answer))
