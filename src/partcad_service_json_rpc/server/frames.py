#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a client of a server sends, cut into messages.

Each is held whole, since its method decides whether anything of it is served at
all, and is bounded: nobody can have the server hold more of one than it says it
takes.

**A frame is held to one spelling** (``partcad_utils.frame_stream``): the daemon's
own reader is lenient, for whatever a user's own client may write, and a client on
another machine is not somebody to guess the meaning of.
"""

from typing import Any, Dict, Iterator, List, NamedTuple, Optional

from partcad_utils.frame_stream import END, MAX_HEADER, FrameError, FrameTooLarge, Header, parse_header
from partcad_utils.framing import attachment_lengths, decode_body, parse_headers


class RequestFrame(NamedTuple):
    """One message of a client's: its header's lines, its body and its attachments."""

    headers: Dict[str, str]
    body: bytes
    attachments: List[bytes]

    def message(self) -> Any:
        """What it says; :class:`FrameError` where that is not JSON."""
        try:
            return decode_body(self.body, self.attachments)
        except (ValueError, RecursionError, LookupError, TypeError) as e:
            raise FrameError("the body of a message is not JSON") from e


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
                end = self._buffer.find(END, 0, MAX_HEADER + len(END))
                if end < 0:
                    if len(self._buffer) > MAX_HEADER:
                        raise FrameError("a message's header does not end")
                    return
                self._header = parse_header(bytes(self._buffer[:end]))
                self._body_at = end + len(END)
                if self._header.total > self._max_size:
                    raise FrameTooLarge(
                        "a message of %d bytes is larger than the %d this server takes"
                        % (self._header.total, self._max_size)
                    )
            whole = self._body_at + self._header.total
            if len(self._buffer) < whole:
                return
            headers = parse_headers(bytes(self._buffer[: self._body_at]))
            at = self._body_at + self._header.body
            body = bytes(self._buffer[self._body_at : at])
            attachments = []
            for size in attachment_lengths(headers):
                attachments.append(bytes(self._buffer[at : at + size]))
                at += size
            del self._buffer[:whole]
            self._header = None
            yield RequestFrame(headers, body, attachments)
