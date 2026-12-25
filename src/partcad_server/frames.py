#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where one message of the daemon's protocol ends and the next begins, in bytes that are passed on as they came.

The gateway forwards what it does not interpret, so it delimits frames
(``partcad_utils.framing``) without rewriting one. Two readers, for two
directions that want different things:

* :class:`RequestFrames`, what a client sends. Each frame is held whole, since its
  method decides whether it is forwarded at all, and is bounded.
* :class:`AnswerFrames`, what a worker sends. A frame can be a render of a
  gigabyte: it is passed on in the pieces it arrived in, and all that is kept of it
  is the beginning of its body, where the answer says which request it is of and
  whether it failed.

**What a client sends is held to one spelling of a frame.** The daemon's reader is
lenient -- blank lines before a header, a line ended by a bare newline, the last of
two lengths -- and a gateway that read any of those differently from the daemon
would check one request and forward another. So nothing lenient is accepted here:
what passes is what ``framing.encode_message`` and every other client writes, and
that the daemon can read in one way only.
"""

import json
import re
from typing import Iterator, NamedTuple, Optional

from partcad_utils.framing import ATTACHMENT_LENGTHS

_END = b"\r\n\r\n"
# A header line, and nothing that ends one in any other way.
_LINE = re.compile(rb"([!#$%&'*+.^_`|~0-9A-Za-z-]+):[ \t]*([\x21-\x7e](?:[\x20-\x7e\t]*[\x21-\x7e])?)?[ \t]*")
_NUMBER = re.compile(r"[0-9]{1,18}")

# More than any frame's header is, and what a client that never ends one is cut
# off at.
MAX_HEADER = 16 * 1024
# How much of an answer's body is kept to read its id and its error from.
PREFIX = 64 * 1024


class FrameError(ValueError):
    """What arrived is not a frame this gateway passes on; the connection ends with it."""


class FrameTooLarge(FrameError):
    """A frame is larger than this server takes."""


class Header(NamedTuple):
    """How long a frame's body is, its attachments in all, and the two together."""

    body: int
    segments: int
    total: int


def parse_header(raw: bytes) -> Header:
    """The lengths a header block (``raw``, without the blank line that ends it) announces."""
    lengths: dict = {}
    for line in raw.split(b"\r\n"):
        matched = _LINE.fullmatch(line)
        if matched is None:
            raise FrameError("a header line of a message is not one")
        name = matched.group(1).decode("ascii").lower()
        if name in lengths:
            raise FrameError("a message says '%s' twice" % name)
        lengths[name] = (matched.group(2) or b"").decode("ascii")
    body = lengths.get("content-length", "")
    if not _NUMBER.fullmatch(body):
        raise FrameError("a message says no Content-Length")
    segments = 0
    announced = lengths.get(ATTACHMENT_LENGTHS.lower())
    if announced is not None:
        for size in announced.split(","):
            if not _NUMBER.fullmatch(size):
                raise FrameError("the lengths of a message's attachments are not numbers")
            segments += int(size)
    return Header(int(body), segments, int(body) + segments)


class RequestFrame(NamedTuple):
    """One message of a client's: the bytes to forward, and the body to decide by."""

    raw: bytes
    body: bytes


class RequestFrames:
    """Cuts what a client sends into frames, each held whole and none larger than ``max_size``."""

    def __init__(self, max_size: int):
        self._max_size = max_size
        self._buffer = bytearray()
        self._header: Optional[Header] = None
        self._body_at = 0

    def feed(self, data: bytes) -> Iterator[RequestFrame]:
        """The frames ``data`` completes, in order. Raises :class:`FrameError` at the first thing that is not one."""
        self._buffer += data
        while True:
            if self._header is None:
                end = self._buffer.find(_END, 0, MAX_HEADER + len(_END))
                if end < 0:
                    if len(self._buffer) > MAX_HEADER:
                        raise FrameError("a message's header does not end")
                    return
                self._header = parse_header(bytes(self._buffer[:end]))
                self._body_at = end + len(_END)
                if self._header.total > self._max_size:
                    raise FrameTooLarge(
                        "a message of %d bytes is larger than the %d this server takes"
                        % (self._header.total, self._max_size)
                    )
            whole = self._body_at + self._header.total
            if len(self._buffer) < whole:
                return
            raw = bytes(self._buffer[:whole])
            body = raw[self._body_at : self._body_at + self._header.body]
            del self._buffer[:whole]
            self._header = None
            yield RequestFrame(raw, body)


class Piece(NamedTuple):
    """Some of what a worker sent: bytes of one frame, and that frame's answer once they end it."""

    data: bytes
    last: bool
    answer: "Optional[Answer]"


class Answer(NamedTuple):
    """What an answer says of itself: the request it is of, and the code of its error, None where it succeeded."""

    id: object
    code: Optional[int]


class AnswerFrames:
    """Follows the frames of what a worker sends, passing each piece on as it comes."""

    def __init__(self) -> None:
        self._head = bytearray()
        self._left = 0
        self._body_left = 0
        self._prefix = bytearray()
        self.inside = False

    def feed(self, data: bytes) -> Iterator[Piece]:
        """``data``, cut where a frame ends in it. ``inside`` is whether the last piece left a frame unfinished."""
        view = memoryview(data)
        at = 0
        while at < len(view):
            if not self.inside:
                # The header: a small thing, and passed on once it is whole.
                self._head += view[at:]
                at = len(view)
                end = self._head.find(_END)
                if end < 0:
                    if len(self._head) > MAX_HEADER:
                        raise FrameError("the header of a worker's message does not end")
                    return
                header = parse_header(bytes(self._head[:end]))
                rest = bytes(self._head[end + len(_END) :])
                piece = bytes(self._head[: end + len(_END)])
                self._head.clear()
                self._left, self._body_left = header.total, header.body
                self._prefix.clear()
                self.inside = self._left > 0
                yield Piece(piece, not self.inside, None)
                view, at = memoryview(rest), 0
                continue
            taken = view[at : at + self._left]
            of_body = taken[: self._body_left]
            room = PREFIX - len(self._prefix)
            if room > 0:
                self._prefix += of_body[:room]
            self._body_left -= len(of_body)
            self._left -= len(taken)
            at += len(taken)
            self.inside = self._left > 0
            answer = None if self.inside else answer_of(bytes(self._prefix))
            yield Piece(bytes(taken), not self.inside, answer)


_DECODER = json.JSONDecoder()
_CODE = re.compile(r'"code"\s*:\s*(-?[0-9]{1,9})')


def answer_of(prefix: bytes) -> Optional[Answer]:
    """What the beginning of a message's body says it answers, or None for one that answers nothing (an event).

    Read member by member rather than parsed, because the body can be a file in
    base64 and only its beginning was kept: an answer says which request it is of
    before it says what came of it, as every writer of the daemon's does. One
    that does not is an answer nobody can attribute, and None too.
    """
    text = prefix.decode("utf-8", errors="replace").lstrip()
    if not text.startswith("{"):
        return None
    at = 1
    found: dict = {}
    while True:
        while at < len(text) and text[at] in " \t\r\n,":
            at += 1
        try:
            key, at = _DECODER.raw_decode(text, at)
            while text[at] in " \t\r\n":
                at += 1
            if text[at] != ":":
                return None
            at += 1
        except (ValueError, IndexError):
            return None
        if key == "method":
            return None
        if key == "result":
            return Answer(found["id"], None) if "id" in found else None
        if key == "error":
            code = _CODE.search(text, at)
            return Answer(found["id"], int(code.group(1)) if code else 0) if "id" in found else None
        while at < len(text) and text[at] in " \t\r\n":
            at += 1
        try:
            found[key], at = _DECODER.raw_decode(text, at)
        except ValueError:
            return None
