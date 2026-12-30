#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a client of a server sends, cut into messages (`partcad_service_json_rpc.server.frames`)."""

import io

import pytest

from partcad_service_json_rpc.server import frames
from partcad_utils.frame_stream import MAX_HEADER, FrameError, FrameTooLarge
from partcad_utils.framing import ACCEPT_ATTACHMENTS, encode_message, read_message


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
    assert len(found) == len(REQUESTS)
    read = io.BytesIO(stream)
    for frame in found:
        assert frame.message() == read_message(read)
    assert [ACCEPT_ATTACHMENTS.lower() in frame.headers for frame in found] == [True, False, False]


@pytest.mark.parametrize(
    "header",
    [
        # Each of these the daemon's own reader takes, in some way of its own.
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
def test_a_frame_that_could_be_read_two_ways_is_none(header):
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


# The last one by a name of its own: pytest names a test by its parameter, and says which test
# runs in an environment variable, which Windows holds to 32767 characters.
@pytest.mark.parametrize(
    "body", [b"{", b'{"a": {"$attachment": 3}}', b"\xff", pytest.param(b"[" * 100000, id="nested too deep")]
)
def test_a_message_that_is_not_one_is_said_to_be_none(body):
    (frame,) = frames.RequestFrames(1 << 20).feed(
        b"Content-Length: %d\r\nAttachment-Lengths: 0\r\n\r\n" % len(body) + body
    )
    with pytest.raises(FrameError):
        frame.message()
