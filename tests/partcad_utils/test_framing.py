#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for the LSP-style Content-Length JSON-RPC framing codec.

Every test runs against both copies of it: 'partcad_utils.framing', and
'partcad/wrappers/partcad_framing.py', which is what a sandbox runs, since a
sandbox cannot import 'partcad_utils'. The copy is the same bytes (a test in
'tests/partcad/unit/test_wrapper_frames.py' holds it to that), but it is loaded
there as a module of its own, beside nothing else of this package -- so it is
loaded that way here too, and an import the copy cannot satisfy on its own fails
here rather than in every sandbox.
"""

import base64
import importlib.util
import io
import json
import os
import threading

import pytest

import partcad_utils.framing


def _sandbox_copy():
    """'partcad_framing' as a wrapper imports it: a file of its own, found without importing 'partcad'."""
    package = importlib.util.find_spec("partcad")
    path = os.path.join(package.submodule_search_locations[0], "wrappers", "partcad_framing.py")
    spec = importlib.util.spec_from_file_location("partcad_framing", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module", params=["core", "sandbox"])
def framing(request):
    """The frame as the daemon and its clients have it, then as a wrapper has it."""
    if request.param == "core":
        return partcad_utils.framing
    return _sandbox_copy()


def test_write_message_emits_content_length_header_and_blank_line(framing):
    buf = io.BytesIO()
    framing.write_message(buf, {"jsonrpc": "2.0", "id": 1, "result": None})
    data = buf.getvalue()
    assert data.startswith(b"Content-Length: ")
    header, body = data.split(b"\r\n\r\n", 1)
    assert b"Content-Length: %d" % len(body) in header


def test_read_message_round_trips_a_written_message(framing):
    buf = io.BytesIO()
    message = {"jsonrpc": "2.0", "id": 7, "method": "info", "params": {"a": 1}}
    framing.write_message(buf, message)
    buf.seek(0)
    assert framing.read_message(buf) == message


def test_read_message_reads_two_consecutive_messages(framing):
    buf = io.BytesIO()
    first = {"jsonrpc": "2.0", "id": 1, "method": "a"}
    second = {"jsonrpc": "2.0", "id": 2, "method": "b"}
    framing.write_message(buf, first)
    framing.write_message(buf, second)
    buf.seek(0)
    assert framing.read_message(buf) == first
    assert framing.read_message(buf) == second


def test_read_message_returns_none_at_eof(framing):
    assert framing.read_message(io.BytesIO(b"")) is None


def test_read_message_handles_non_ascii_payload_via_content_length_bytes(framing):
    buf = io.BytesIO()
    message = {"jsonrpc": "2.0", "id": 3, "result": "café ☕"}
    framing.write_message(buf, message)
    buf.seek(0)
    assert framing.read_message(buf) == message


def test_a_value_json_has_no_form_for_is_refused_whoever_the_peer_is(framing):
    """Only bytes are given a form JSON lacks; anything else unknown is a bug to hear about, not to write."""
    for attachments in (False, True):
        with pytest.raises(TypeError, match="Object of type object is not JSON serializable"):
            framing.encode_message({"result": object()}, attachments=attachments)


# --- Attachments -------------------------------------------------------------
#
# A file in a message crosses as raw bytes after the body, for a peer that said
# it reads them, and as base64 inside it for any other -- which is what it was
# before attachments existed (see 'partcad_utils.framing').


def _frame(framing, message, **options):
    return b"".join(framing.encode_message(message, **options))


def test_bytes_go_after_the_body_and_come_back_where_they_were(framing):
    message = {"jsonrpc": "2.0", "id": 1, "result": {"content": b"\x00\xff\n", "files": [b"a", b"bc"]}}
    buf = io.BytesIO(_frame(framing, message, attachments=True))
    header = buf.getvalue().split(b"\r\n\r\n", 1)[0]
    assert b"Attachment-Lengths: 3,1,2" in header
    assert framing.read_message(buf) == message


def test_the_frame_is_the_one_the_editor_reads(framing):
    # Pinned byte for byte: 'ide/vscode/src/test/suite/framing.test.ts' reads
    # this very frame, so the two ends cannot come to disagree about it.
    picture = b"\x00\xff\n"
    message = {"id": 1, "result": {"content": picture, "again": picture, "other": b"ok"}}
    body = b'{"id": 1, "result": {"content": {"$attachment": 0}, "again": {"$attachment": 0}, "other": {"$attachment": 1}}}'
    assert _frame(framing, message, attachments=True) == (
        b"Content-Length: %d\r\nAttachment-Lengths: 3,2\r\n\r\n" % len(body) + body + picture + b"ok"
    )


@pytest.mark.parametrize("attachments", [True, False])
def test_a_lone_surrogate_crosses_as_the_escape_json_has_for_it(framing, tmp_path, attachments):
    """A str can hold one, UTF-8 cannot: the message goes as ASCII and reads back the same (review M8).

    Before, the request of a drawing titled "A\\uD800B" ended in a bare
    "'utf-8' codec can't encode character" after the run, with nothing drawn
    and nothing said of where it came from.
    """
    data = b"\x00\xff" * 9
    attached = framing.FileAttachment.open(_file(tmp_path, data))
    picture = b"<svg/>"
    message = {"title": "A\ud800B caf\u00e9", "picture": picture, "again": picture, "file": attached}
    stream = io.BytesIO()
    framing.write_message(stream, message, attachments=attachments)
    frame = stream.getvalue()
    header, body = frame.split(b"\r\n\r\n", 1)
    assert b"\\ud800" in body and b"\\u00e9" in body
    read = framing.read_message(io.BytesIO(frame))
    assert read["title"] == "A\ud800B caf\u00e9"
    if attachments:
        # Numbered once, as if encoded the first time: the escape changes nothing else.
        assert b"Attachment-Lengths: 6,18" in header
        assert read["picture"] == picture and read["again"] is read["picture"] and read["file"] == data
    else:
        assert base64.b64decode(read["file"]) == data and base64.b64decode(read["picture"]) == picture
    # A message UTF-8 holds is sent as it always was: non-ASCII as itself.
    plain = _frame(framing, {"title": "caf\u00e9"}, attachments=attachments)
    assert "caf\u00e9".encode("utf-8") in plain


def test_one_object_named_twice_is_sent_once(framing):
    picture = b"<svg/>" * 100
    frame = framing.encode_message({"a": picture, "b": [picture, picture]}, attachments=True)
    assert frame[2:] == [picture]
    decoded = framing.read_message(io.BytesIO(b"".join(frame)))
    assert decoded == {"a": picture, "b": [picture, picture]}
    # And read back as one object, which is what the editor's reader does too.
    assert decoded["b"][0] is decoded["a"]


def test_a_peer_that_reads_no_attachments_is_sent_base64_as_before(framing):
    message = {"result": {"content": b"\x89PNG", "name": "a.png"}}
    data = _frame(framing, message)
    assert b"Attachment-Lengths" not in data
    assert framing.read_message(io.BytesIO(data)) == {"result": {"content": "iVBORw==", "name": "a.png"}}
    assert framing.to_json(message) == '{"result": {"content": "iVBORw==", "name": "a.png"}}'


def test_a_file_is_bytes_whichever_way_it_came(framing):
    assert framing.as_bytes(b"\x89PNG") == b"\x89PNG"
    assert framing.as_bytes("iVBORw==") == b"\x89PNG"
    assert framing.as_bytes(bytearray(b"ab")) == b"ab"
    assert framing.as_bytes(None) is None


def test_saying_it_reads_attachments_is_what_the_peer_records(framing):
    data = _frame(framing, {"id": 1, "method": "render.inline"}, accept_attachments=True)
    assert b"\r\nAccept-Attachments: 1\r\n\r\n" in data
    peer = framing.Peer()
    assert framing.read_message(io.BytesIO(data), peer) == {"id": 1, "method": "render.inline"}
    assert peer.attachments is True

    older = framing.Peer()
    framing.read_message(io.BytesIO(_frame(framing, {"id": 2, "method": "info"})), older)
    assert older.attachments is False


def test_only_a_reference_by_itself_is_an_attachment(framing):
    # An object that merely has the key among others is the data it says it is.
    message = {"a": {"$attachment": 0, "note": "not a reference"}, "b": b"x"}
    assert framing.read_message(io.BytesIO(_frame(framing, message, attachments=True))) == message


def test_a_message_cut_off_is_the_end_of_the_stream_not_an_error(framing):
    data = _frame(framing, {"a": b"0123456789"}, attachments=True)
    # In an attachment, in the header, and in the body.
    assert framing.read_message(io.BytesIO(data[:-3])) is None
    assert framing.read_message(io.BytesIO(b"Content-Length: 2\r\n")) is None
    assert framing.read_message(io.BytesIO(b"Content-Length: 10\r\n\r\n{}")) is None


def test_an_unbuffered_pipe_is_read_whole(framing):
    # A raw pipe returns what one read had, which for a big file is less than
    # asked for; and it has no buffer for readline to look into, so the header is
    # read a byte at a time there, as it always was.
    payload = bytes(range(256)) * 4096  # 1 MiB, more than a pipe holds at once
    message = {"id": 1, "result": {"content": payload}}
    read_fd, write_fd = os.pipe()
    reader = os.fdopen(read_fd, "rb", buffering=0)
    writer = os.fdopen(write_fd, "wb", buffering=0)

    def write():
        with writer:
            framing.write_message(writer, message, attachments=True)
            framing.write_message(writer, {"id": 2})

    thread = threading.Thread(target=write)
    thread.start()
    try:
        assert framing.read_message(reader) == message
        assert framing.read_message(reader) == {"id": 2}
        assert framing.read_message(reader) is None
    finally:
        thread.join()
        reader.close()


def test_blank_lines_before_a_header_are_not_a_message(framing):
    buf = io.BytesIO(b"\r\n" + _frame(framing, {"id": 1}))
    assert framing.read_message(buf) == {"id": 1}


def test_a_pipe_frame_cut_off_is_the_end_of_the_stream():
    """The asyncio reader the named pipe is read with says so at a disconnect, not by raising.

    `read_frame` catches `asyncio.IncompleteReadError` by that name, so the
    module has to have `asyncio` imported where the except clause is evaluated
    -- which is only ever when a client goes away. Moved into the functions that
    open pipes, it was a NameError on every disconnect, and no test that only
    exchanges whole messages notices.
    """
    import asyncio

    from partcad_utils import win_pipe

    async def read(data: bytes):
        reader = asyncio.StreamReader()
        reader.feed_data(data)
        reader.feed_eof()
        return await win_pipe.read_frame(reader)

    assert asyncio.run(read(b"")) is None
    assert asyncio.run(read(b"Content-Length: 10\r\n")) is None
    assert asyncio.run(read(b"Content-Length: 10\r\n\r\n{}")) is None


# --- In a buffer -------------------------------------------------------------
#
# A wrapper's answer is read out of everything its process wrote, which can have
# something in front of it (see 'partcad_utils.framing').


def test_a_message_is_found_past_whatever_is_in_front_of_it(framing):
    frame = _frame(framing, {"id": 1, "result": b"\x00\xff"}, attachments=True)

    assert framing.find_message(frame) == 0
    assert framing.find_message(b"progress\n" + frame) == len(b"progress\n")
    # What a progress meter leaves: no newline before the message.
    assert framing.find_message(b"writing... " + frame) == len(b"writing... ")
    assert framing.find_message(b"no message here") is None


def test_a_header_that_is_not_whole_is_not_a_message(framing):
    frame = _frame(framing, {"id": 1, "result": b"\x00\xff"}, attachments=True)

    # Mentioned in passing, cut off, or saying nothing of its length.
    assert framing.find_message(b"Content-Length: 99\r\n\r\n{}") is None
    assert framing.find_message(frame[:-1]) is None
    assert framing.find_message(b"Content-Length: soon\r\n\r\n") is None
    # Nor is one whose headers never end: a line that names the header and stops.
    assert framing.find_message(b"Content-Length: 2\r\n") is None
    assert framing.find_message(b"Content-Length: 2\r\n{}") is None
    # ... while the whole one after them is.
    assert framing.find_message(b"Content-Length: soon\r\n\r\n" + frame) == len(b"Content-Length: soon\r\n\r\n")


def test_a_message_its_writer_stopped_part_way_through_is_cut_off(framing):
    frame = _frame(framing, {"id": 1, "result": b"\x00\xff"}, attachments=True)

    assert framing.cut_off(frame[:-1])
    assert framing.cut_off(frame[: len(b"Content-Length: 1")])
    # Part way through the first header: what is no more than the start of one.
    for cut in range(1, len(b"Content-Length: ")):
        assert framing.cut_off(frame[:cut])
        assert framing.cut_off(frame[:cut].decode("ascii"))
    assert not framing.cut_off(b"Context")
    # Read as text, as what has no whole message in it is.
    assert framing.cut_off(frame[:-1].decode("utf-8", errors="replace"))
    assert not framing.cut_off(frame)
    # A whole one, then the next one cut off: what was finished is there to read.
    assert not framing.cut_off(frame + frame[:-1])
    # No message begun at all is not one cut off.
    assert not framing.cut_off(b"no message here")
    assert not framing.cut_off('{"result": "an answer in JSON"}')
    assert not framing.cut_off(b"")


def test_a_length_below_nothing_is_not_a_message(framing):
    """A header announcing a negative length would end before it began, and is text that only looks like one.

    Taken for a message, it would be "whole" with no bytes after it at all --
    and then fail to read, where it should have been passed over for the real
    one behind it.
    """
    frame = _frame(framing, {"id": 1, "result": b"\x00\xff"}, attachments=True)

    for text in (b"Content-Length: -1\r\n\r\n", b"Content-Length: 0\r\nAttachment-Lengths: 2,-2\r\n\r\n"):
        assert framing.find_message(text) is None
        assert framing.find_message(text + frame) == len(text)
        with pytest.raises(ValueError, match="no whole message"):
            framing.message_at(text)


def test_a_message_read_from_a_buffer_ends_where_it_says_and_owns_its_bytes(framing):
    picture = b"\x89PNG" * 1000
    message = {"id": 1, "result": {"a": picture, "b": picture, "c": b""}}
    data = bytearray(b"noise\n" + _frame(framing, message, attachments=True) + b"after")

    read, end = framing.message_at(data, framing.find_message(data))

    assert read == message
    assert read["result"]["a"] is read["result"]["b"]
    assert type(read["result"]["a"]) is bytes
    assert data[end:] == b"after"
    # Nothing read refers into the buffer it was read from.
    data[:] = b""
    assert read["result"]["a"] == picture


def test_there_is_no_message_where_none_is_whole(framing):
    with pytest.raises(ValueError, match="no whole message"):
        framing.message_at(b"Content-Length: 10\r\n\r\n{}")


# ---- a file sent from its file ------------------------------------------------
#
# An export's kept files and a render's picture or recording are handed out as a
# 'FileAttachment': read as the frame is written, never held whole by the
# daemon. To a peer that reads attachments it is a segment; to any other, base64
# inside the body, streamed too - what each always read.


def _file(tmp_path, data, name="kept.bin"):
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


@pytest.mark.parametrize("attachments", [True, False])
def test_a_file_is_sent_from_its_file_and_read_back_as_the_bytes_it_held(framing, tmp_path, attachments):
    # Bigger than one read, and not a whole number of base64's groups of three.
    data = os.urandom(framing.FILE_CHUNK * 2 + 7)
    attached = framing.FileAttachment.open(_file(tmp_path, data))
    stream = io.BytesIO()

    framing.write_message(stream, {"files": [{"name": "kept.bin", "content": attached}]}, attachments=attachments)

    stream.seek(0)
    content = framing.read_message(stream)["files"][0]["content"]
    if attachments:
        assert content == data
    else:
        # What a peer from before attachments reads: base64 text, as it always was.
        assert isinstance(content, str) and base64.b64decode(content) == data
    assert stream.read() == b""


def test_a_file_is_read_when_its_frame_is_written_not_when_the_answer_is_made(framing, tmp_path):
    path = _file(tmp_path, b"the first")
    attached = framing.FileAttachment.open(path)
    frame = framing.encode_message({"content": attached}, attachments=True)
    with open(path, "r+b") as f:
        f.write(b"the other")

    assert framing.frame_size(frame) == sum(len(chunk) for piece in frame for chunk in framing.piece_chunks(piece))
    stream = io.BytesIO(b"".join(chunk for piece in frame for chunk in framing.piece_chunks(piece)))
    assert framing.read_message(stream)["content"] == b"the other"


@pytest.mark.skipif(os.name == "nt", reason="a file that is open cannot be removed on Windows")
def test_a_file_removed_after_the_answer_was_made_is_still_sent_whole(framing, tmp_path):
    path = _file(tmp_path, b"a render, in a directory removed once answered")
    attached = framing.FileAttachment.open(path)
    os.remove(path)
    stream = io.BytesIO()

    framing.write_message(stream, {"content": attached}, attachments=False)

    stream.seek(0)
    assert (
        framing.as_bytes(framing.read_message(stream)["content"]) == b"a render, in a directory removed once answered"
    )


@pytest.mark.parametrize("attachments", [True, False])
def test_a_file_found_short_cannot_be_sent_and_says_so(framing, tmp_path, attachments):
    path = _file(tmp_path, b"twelve bytes")
    attached = framing.FileAttachment.open(path)
    with open(path, "r+b") as f:
        f.truncate(5)

    with pytest.raises(framing.AttachmentError, match="7 bytes short of the 12 announced"):
        framing.write_message(io.BytesIO(), {"content": attached}, attachments=attachments)


def test_a_file_named_twice_is_one_segment_and_counted_by_its_size_unread(framing, tmp_path):
    attached = framing.FileAttachment.open(_file(tmp_path, b"x" * 1000))

    frame = framing.encode_message({"a": attached, "b": attached}, attachments=True)

    header = frame[0].decode("ascii")
    assert "Attachment-Lengths: 1000\r\n" in header
    assert frame.count(attached) == 1 and framing.streamed(frame)
    assert framing.frame_size(frame) == len(frame[0]) + len(frame[1]) + 1000


def test_a_file_reads_back_whole_in_this_process_and_in_json(framing, tmp_path):
    attached = framing.FileAttachment.open(_file(tmp_path, b"\x00\x01binary"))

    assert framing.as_bytes(attached) == b"\x00\x01binary"
    assert json.loads(framing.to_json({"content": attached}))["content"] == base64.b64encode(b"\x00\x01binary").decode()


def test_a_stream_that_queues_frames_is_handed_the_file_and_any_other_its_bytes(framing, tmp_path):
    attached = framing.FileAttachment.open(_file(tmp_path, b"queued as it is"))

    class Queue:
        takes_pieces = True

        def __init__(self):
            self.pieces = []

        def write(self, piece):
            self.pieces.append(piece)

        def flush(self):
            pass

    queue = Queue()
    framing.write_message(queue, {"content": attached}, attachments=True)
    assert attached in queue.pieces

    plain = io.BytesIO()
    framing.write_message(plain, {"content": attached}, attachments=True)
    assert plain.getvalue().endswith(b"queued as it is")
