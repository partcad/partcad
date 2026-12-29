#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""LSP-style ``Content-Length`` framing for JSON-RPC messages over a byte stream.

This is the same framing the Language Server Protocol uses, so a client that
speaks nothing else -- ``vscode-jsonrpc``, an older editor extension, the
FreeCAD addon -- reads and writes it unchanged. The functions operate on any
binary file object, which keeps them trivially unit-testable with
``io.BytesIO``.

**Attachments.** A file the daemon hands back -- a render, a CAE model, the
thumbnails of a Build vs Buy table, an instruction book -- used to cross as
base64 inside the JSON. That made it a third bigger and, worse, made both ends
spend a large file's worth of time encoding and decoding it: the daemon while
holding the GIL, which every other thread of it then waited for, and the editor
on its extension host's event loop. So a message may carry raw segments after
its body::

    Content-Length: <body bytes>\\r\\n
    Attachment-Lengths: <bytes>,<bytes>,...\\r\\n
    \\r\\n
    <body><segment 0><segment 1>...

and the body names each one where it belongs, as ``{"$attachment": <index>}``.
Writing them is asked for with ``attachments=True``, which turns every ``bytes``
value in the message into a segment; without it the same value is written as
base64 text, which is exactly what such a field held before attachments existed.

That is what keeps a skewed pair working -- the editor extension and the FreeCAD
addon are released apart from the daemon. A daemon writes attachments only to a
peer that said it reads them, by sending ``Accept-Attachments: 1`` in the header
of a message (see :class:`Peer`); an older peer never says so, and gets the
base64 it has always had, under the same key. So a reader of such a field takes
both forms, and :func:`as_bytes` is how. No request carries a file today, so a
client writes none, and need not know whether its daemon could read them.

The same object appearing twice in one message is one segment, named twice: an
instruction book shows the same illustration on several pages.

**A file sent from its file.** A :class:`FileAttachment` in a message is a file
the writer reads as it writes it, a piece at a time, rather than one held in
memory: an export's kept files and a render's picture or recording are handed
out that way, so the daemon holds none of them whole while a client reads them.
It is a segment to a peer that reads attachments, and base64 to any other --
the base64 streamed into the body too, whose length is known beforehand -- under
the same key, so a reader sees what it always did. A writer that queues frames
(the socket and named-pipe daemons) takes such a piece as it is and reads it
when it sends it; :func:`piece_chunks` is how, and :func:`frame_size` counts it
by its size. The file is opened, and its size taken, when the answer is made:
what is sent is that many bytes of that file, and a file found shorter by then
cannot be sent whole, which :class:`AttachmentError` says -- the frame is cut
off, and so is the connection it was on.

There is no other way for a file to reach a client -- a path on a local
daemon's disk, say -- on purpose: two ways of delivering one file are two ways
of getting it wrong, and this one serves a remote daemon as well as a local one.

**The wrapper pipe.** The same frame is what PartCAD and its Python wrappers
exchange over a wrapper's standard input and output, with every BREP payload an
attachment (see 'partcad.shape_envelope.serialize'). A sandbox cannot import
this package, so 'partcad/wrappers/partcad_framing.py' is a copy of this file,
byte for byte, which a test holds to it: edit this one and copy it over. A
wrapper's answer is read out of everything its process wrote there, which can
have something in front of it (see 'wrapper_common.protect_response_channel'),
so a message is also found and read in a buffer, not only off a stream:
:func:`find_message` and :func:`message_at`.
"""

import base64
import json
import os
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from typing import Protocol

    class _Writable(Protocol):
        """What a message is written to: a binary file, or anything with its 'write' and 'flush'."""

        def write(self, data: Any, /) -> Any: ...

        def flush(self) -> Any: ...

    class _Readable(Protocol):
        """What a message is read from: a binary file, buffered or not."""

        def readline(self) -> bytes: ...

        def read(self, size: int, /) -> Optional[bytes]: ...


# The lengths of the raw segments that follow a message's body, in order.
ATTACHMENT_LENGTHS = "Attachment-Lengths"
# "You may send me attachments", from a peer that reads them. The value is the
# form of them it reads, and there is one.
ACCEPT_ATTACHMENTS = "Accept-Attachments"
# How a body names a segment.
ATTACHMENT_KEY = "$attachment"
# What every frame begins with, which is the first header 'encode_message'
# writes, and what ends its headers. Looked for by 'find_message'.
_FIRST_HEADER = b"Content-Length: "
_END_OF_HEADERS = b"\r\n\r\n"

_BINARY = (bytes, bytearray, memoryview)

# How much of a file a writer reads at a time.
FILE_CHUNK = 1 << 20


class AttachmentError(RuntimeError):
    """A file could not be read whole as it was sent: what was announced of it cannot be written."""


class FileAttachment:
    """A file a message carries, read from its file as it is written (see the module).

    'file' is an open binary file, taken over: read from its start each time it
    is written, and closed by :meth:`close` or with this object. 'size' is how
    many bytes of it are sent, its size now unless given.
    """

    __slots__ = ("_file", "size", "__weakref__")

    def __init__(self, file, size: Optional[int] = None):
        self._file = file
        self.size = os.fstat(file.fileno()).st_size if size is None else int(size)

    @classmethod
    def open(cls, path: str) -> "FileAttachment":
        return cls(open(path, "rb"))

    def chunks(self, chunk: int = FILE_CHUNK):
        """Its bytes from its start, 'chunk' at a time (the last one shorter): 'size' bytes in all, or AttachmentError."""
        f = self._file
        if f is None:
            raise AttachmentError("the file was closed before it was sent")
        try:
            f.seek(0)
            left = self.size
            while left > 0:
                parts, wanted = [], min(chunk, left)
                got = 0
                while got < wanted:
                    data = f.read(wanted - got)
                    if not data:
                        raise AttachmentError(
                            "the file is %d bytes short of the %d announced" % (left - got, self.size)
                        )
                    parts.append(data)
                    got += len(data)
                left -= wanted
                yield parts[0] if len(parts) == 1 else b"".join(parts)
        except OSError as e:
            raise AttachmentError("the file could not be read: %s" % e) from e

    def read(self) -> bytes:
        """The whole of it, in memory: for a reader in this process, and a transport with no attachments (HTTP)."""
        return b"".join(self.chunks())

    def close(self) -> None:
        f, self._file = self._file, None
        if f is not None:
            f.close()

    def __del__(self):
        try:
            self.close()
        except Exception:  # pylint: disable=broad-except
            pass

    def __repr__(self):
        return "FileAttachment(%d bytes)" % self.size


class _Base64Of:
    """A file's base64, streamed: for a peer that reads no attachments, inside the body."""

    __slots__ = ("attachment",)

    # Whole groups of three bytes, so that the base64 of each read is the base64
    # of the whole, cut where the reads were.
    _READ = 3 * (FILE_CHUNK // 4)

    def __init__(self, attachment: FileAttachment):
        self.attachment = attachment

    @property
    def size(self) -> int:
        return 4 * ((self.attachment.size + 2) // 3)

    def chunks(self):
        for data in self.attachment.chunks(self._READ):
            yield base64.b64encode(data)


_STREAMED = (FileAttachment, _Base64Of)


def piece_size(piece) -> int:
    """How many bytes one piece of a frame writes: a file's by its size."""
    if isinstance(piece, _STREAMED):
        return piece.size
    return memoryview(piece).nbytes


def frame_size(frame) -> int:
    """How many bytes a frame (:func:`encode_message`) writes in all."""
    return sum(piece_size(piece) for piece in frame)


def piece_chunks(piece):
    """What a piece of a frame writes, as bytes: itself, or a file read a chunk at a time."""
    if isinstance(piece, _STREAMED):
        yield from piece.chunks()
    else:
        yield piece


def streamed(frame) -> bool:
    """Whether a frame holds a piece read from a file as it is written."""
    return any(isinstance(piece, _STREAMED) for piece in frame)


class Peer:
    """What the other end of one connection has said it reads.

    One per connection, filled in by :func:`read_message` from the headers of
    what that end sends, and consulted by whoever writes back to it. The
    connection is the unit because the capability is the *client's*, and one
    daemon serves clients of several versions at once.
    """

    __slots__ = ("attachments",)

    def __init__(self, attachments: bool = False):
        self.attachments = attachments


def as_bytes(value, strict: bool = False) -> Optional[bytes]:
    """A file a message carried, whichever way it was carried.

    ``bytes`` when it came as an attachment, base64 text when the peer wrote
    none -- an older daemon, or a transport without them -- and ``None`` for no
    file at all. ``strict`` refuses text that is not base64 through and through
    (``binascii.Error``) and anything that is neither (``TypeError``), where
    the default drops what is not base64 and decodes the rest: a client writing
    what a daemon sent writes those bytes or none.
    """
    if value is None:
        return None
    if isinstance(value, _BINARY):
        return bytes(value)
    if isinstance(value, FileAttachment):
        # In this process, as a daemon's own caller reads it.
        return value.read()
    if strict and not isinstance(value, str):
        raise TypeError("a file is bytes or base64 text, not %s" % type(value).__name__)
    return base64.b64decode(value, validate=strict)


def _unserializable(value):
    return TypeError("Object of type %s is not JSON serializable" % type(value).__name__)


def _base64(value):
    """``json.dumps``'s fallback for a peer that reads no attachments."""
    if isinstance(value, _BINARY):
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, FileAttachment):
        # In memory: 'to_json' writes one string. What carries a file - an
        # answer over HTTP - is written as 'json_body', which streams it.
        return base64.b64encode(value.read()).decode("ascii")
    raise _unserializable(value)


def encode_message(message: Any, attachments: bool = False, accept_attachments: bool = False) -> list:
    """The frame of one message: its header, its body and its segments, in order.

    A list rather than one ``bytes``, so that a segment of forty megabytes is
    written as it is rather than copied in behind the header first. A
    :class:`FileAttachment` is in it as itself, or as its base64 streamed
    (see the module): write the pieces with :func:`piece_chunks`.
    """
    segments: list = []
    # Each file sent as base64 inside the body, under the placeholder string
    # that stands for it until the body is cut where it is: one this message
    # cannot otherwise hold, by its random part.
    files: list = []
    placeholder = "pc-file-%s-%%d" % os.urandom(16).hex()
    if attachments:
        # By identity: one object, one segment, however often it appears. The
        # message keeps every value alive while this runs, so no id is reused.
        indices: dict = {}

        def default(value: Any) -> Any:
            if isinstance(value, _BINARY) or isinstance(value, FileAttachment):
                index = indices.get(id(value))
                if index is None:
                    index = indices[id(value)] = len(segments)
                    segments.append(value)
                return {ATTACHMENT_KEY: index}
            raise _unserializable(value)

    else:

        def default(value: Any) -> Any:
            if isinstance(value, FileAttachment):
                files.append(value)
                return placeholder % (len(files) - 1)
            return _base64(value)

    try:
        body = json.dumps(message, ensure_ascii=False, default=default).encode("utf-8")
    except UnicodeEncodeError:
        # A lone surrogate, which a str holds and UTF-8 cannot (a title typed
        # as "\uD800" in YAML): the whole message goes as ASCII instead, where
        # JSON escapes it, and the reader gets back the very string that was
        # sent. What to do with it is the reader's to decide - a drawing leaves
        # it out of its text and says so - and nobody gets a bare codec error
        # from the transport instead (review M8).
        # Encoded again from nothing: 'default' numbered every segment and file
        # it met the first time.
        del segments[:], files[:]
        if attachments:
            indices.clear()
        body = json.dumps(message, ensure_ascii=True, default=default).encode("ascii")
    pieces: list = [body]
    if files:
        pieces = []
        at = 0
        for index, attachment in enumerate(files):
            quoted = b'"%s"' % (placeholder % index).encode("ascii")
            found = body.index(quoted, at)
            pieces.extend((body[at:found], b'"', _Base64Of(attachment), b'"'))
            at = found + len(quoted)
        pieces.append(body[at:])
    header = b"Content-Length: %d\r\n" % frame_size(pieces)
    if segments:
        lengths = b",".join(b"%d" % piece_size(segment) for segment in segments)
        header += b"%s: %s\r\n" % (ATTACHMENT_LENGTHS.encode("ascii"), lengths)
    if accept_attachments:
        header += b"%s: 1\r\n" % ACCEPT_ATTACHMENTS.encode("ascii")
    return [header + b"\r\n", *pieces, *segments]


def to_json(message: Any) -> str:
    """``message`` as JSON text, for a transport with no attachments at all: an event over HTTP, a wrapper's answer.

    Its files are base64 text there, and the rest is what ``json.dumps`` always
    wrote for it. A :class:`FileAttachment` is read whole into memory to be
    written so, which is why a message that can carry one - an answer over
    HTTP - is written with :func:`json_body` instead.
    """
    return json.dumps(message, default=_base64)


def json_body(message: Any) -> list:
    """``message`` as its JSON text, in pieces: a :class:`FileAttachment` in it as its base64, streamed.

    For a transport with no attachments that writes a body of known length (an
    answer over HTTP): what :func:`to_json` writes, as UTF-8, but with each file
    read from its file as it is written rather than held whole. Write the pieces
    with :func:`piece_chunks`; :func:`frame_size` is their length in all, and
    :func:`streamed` whether any is read from a file.
    """
    return encode_message(message)[1:]


def write_message(
    stream: "_Writable", message: Any, attachments: bool = False, accept_attachments: bool = False
) -> None:
    """Encode ``message`` as JSON and write it with a ``Content-Length`` header.

    ``attachments`` writes its ``bytes`` values as raw segments after the body
    rather than as base64 inside it, which is only for a peer that said it reads
    them (:class:`Peer`). ``accept_attachments`` tells the peer that this end does.
    A stream that queues frames to write them itself says so with a true
    ``takes_pieces``, and is handed a file as it is, to read when it writes it;
    any other is written each file a chunk at a time.
    """
    whole = getattr(stream, "takes_pieces", False)
    for piece in encode_message(message, attachments, accept_attachments):
        if whole:
            stream.write(piece)
        else:
            for chunk in piece_chunks(piece):
                stream.write(chunk)
    stream.flush()


def parse_headers(raw: bytes) -> dict:
    """The header lines of one frame, by lower-case name."""
    headers: dict[str, str] = {}
    for line in raw.split(b"\r\n"):
        if not line.strip():
            continue
        name, _, value = line.partition(b":")
        headers[name.strip().lower().decode("ascii")] = value.strip().decode("ascii")
    return headers


def attachment_lengths(headers: dict) -> list:
    """The segment lengths a frame's headers announce, in order; none for most frames."""
    value = headers.get(ATTACHMENT_LENGTHS.lower())
    if not value:
        return []
    return [int(length) for length in value.split(",")]


def observe(headers: dict, peer: Optional[Peer]) -> None:
    """Record on ``peer`` what the headers of a frame it sent say it reads."""
    if peer is not None and ACCEPT_ATTACHMENTS.lower() in headers:
        peer.attachments = True


def decode_body(body: bytes, segments: list) -> Any:
    """A frame's body as data, with each ``{"$attachment": i}`` its segment.

    ``json.loads`` is handed the bytes as they came: it recognises UTF-8 itself,
    and decoding them to a ``str`` first is one more copy of the whole body.
    """
    if not segments:
        return json.loads(body)

    def hook(obj):
        if len(obj) == 1 and ATTACHMENT_KEY in obj:
            return segments[obj[ATTACHMENT_KEY]]
        return obj

    return json.loads(body, object_hook=hook)


def _read_headers(stream: "_Readable") -> Optional[dict]:
    """Read header lines up to the blank separator. Returns None at EOF.

    A line at a time: ``readline`` on a buffered stream -- a socket's file, a
    pipe, ``io.BytesIO`` -- finds the newline in what it has already read,
    where reading the header a byte at a time cost a small message a call per
    byte, more than half of its whole time. An unbuffered stream reads a byte at
    a time inside ``readline`` all the same, as correctly as before.
    """
    raw = b""
    while True:
        line = stream.readline()
        if not line:
            # End of stream -- and a header cut off part way is no message
            # either, any more than a body cut off is.
            return None
        if not line.strip():
            if raw:
                return parse_headers(raw)
            continue  # a blank line before any header
        raw += line


def _read_exactly(stream: "_Readable", length: int) -> Optional[bytes]:
    """``length`` bytes, or None if the stream ends first.

    In a loop, because an unbuffered stream -- a raw pipe -- returns what one
    read of the operating system had, which for a segment of megabytes is less
    than was asked for without being the end of anything.
    """
    data = stream.read(length) or b""
    if len(data) == length:
        return data
    parts = [data]
    received = len(data)
    while received < length:
        chunk = stream.read(length - received)
        if not chunk:
            return None
        parts.append(chunk)
        received += len(chunk)
    return b"".join(parts)


def find_message(data, start: int = 0) -> Optional[int]:
    """Where the first whole message in ``data`` at or after ``start`` begins, or None.

    For a buffer in which something else may have been written ahead of the
    message -- a line, or the half of one a progress meter leaves. A message
    begins with the header :func:`encode_message` writes first, and is taken
    for one only where that header is whole, says how long the message is, and
    is followed by at least that many bytes: so text that happens to mention the
    header is not a message, and neither is one that was cut off.
    """
    at = start
    while True:
        at = data.find(_FIRST_HEADER, at)
        if at < 0:
            return None
        if _extent(data, at) is not None:
            return at
        at += 1


def cut_off(data) -> bool:
    """Whether a message begins in ``data`` and none in it is whole: its writer stopped part way through one.

    Part way through its first header too: what is no more than the start of
    that header is the start of a message. Text as much as bytes, for what is
    read as text because there was no whole message in it (see
    ``partcad.process_output.answer``): the first header is ASCII, and survives
    any decoding.
    """
    header: Any = _FIRST_HEADER.decode("ascii") if isinstance(data, str) else _FIRST_HEADER
    if 0 < len(data) < len(header) and header.startswith(data):
        return True
    if isinstance(data, str):
        return header in data
    return header in data and find_message(data) is None


def message_at(data, at: int = 0) -> tuple:
    """The message framed at ``at`` in ``data``, and the offset just past it: ``(message, end)``.

    Every attachment is a ``bytes`` of its own, so that nothing holds on to
    ``data`` once it has been read. Raises ``ValueError`` where there is no
    whole message.
    """
    extent = _extent(data, at)
    if extent is None:
        raise ValueError("there is no whole message at offset %d of these %d bytes" % (at, len(data)))
    headers, body_start, _end = extent
    view = memoryview(data)
    offset = body_start + int(headers.get("content-length", 0))
    body = bytes(view[body_start:offset])
    segments = []
    for size in attachment_lengths(headers):
        segments.append(bytes(view[offset : offset + size]))
        offset += size
    return decode_body(body, segments), offset


def _extent(data, at: int):
    """``(headers, where the body starts, where the message ends)`` for a whole message at ``at``; else None."""
    head_end = data.find(_END_OF_HEADERS, at)
    if head_end < 0:
        return None
    try:
        headers = parse_headers(bytes(data[at:head_end]))
        length = int(headers["content-length"])
        lengths = attachment_lengths(headers)
    except (KeyError, ValueError):
        # Not ASCII, not numbers, or no length at all: not a header this wrote.
        return None
    if length < 0 or any(size < 0 for size in lengths):
        return None
    body_start = head_end + len(_END_OF_HEADERS)
    end = body_start + length + sum(lengths)
    if end > len(data):
        return None
    return headers, body_start, end


def read_message(stream: "_Readable", peer: Optional[Peer] = None) -> Optional[Any]:
    """Read one framed JSON-RPC message. Returns None at end of stream.

    Its attachments, if it has any, are in it as ``bytes``. ``peer``, when
    given, is told what the sender said it reads (see :class:`Peer`).
    """
    headers = _read_headers(stream)
    if headers is None:
        return None
    observe(headers, peer)
    length = int(headers.get("content-length", 0))
    body = _read_exactly(stream, length)
    if body is None:
        # Truncated stream: treat as end of input rather than raising.
        return None
    segments = []
    for size in attachment_lengths(headers):
        segment = _read_exactly(stream, size)
        if segment is None:
            return None
        segments.append(segment)
    return decode_body(body, segments)
