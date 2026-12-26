#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Cutting a stream of the daemon's protocol into its frames, as it arrives in pieces.

``partcad_utils.framing`` reads and writes whole messages. A server
(``partcad_service_json_rpc.server.frames``) is sent them in whatever pieces a network
delivers, and a client's link to one (``partcad_client.remote``) carries them for
somebody else: what both need is where each frame's header, body and attachments end.

**A frame's header is held to one spelling here.** ``framing``'s own reader is
lenient -- blank lines before a header, a line ended by a bare newline, the last
of two lengths -- and whoever read any of those differently from the daemon would
check, or map, one message and pass on another. What every client and the daemon
write is accepted, and can be read in one way only.
"""

import re
from typing import NamedTuple

from partcad_utils.framing import ATTACHMENT_LENGTHS

END = b"\r\n\r\n"
# A header line, and nothing that ends one in any other way.
_LINE = re.compile(rb"([!#$%&'*+.^_`|~0-9A-Za-z-]+):[ \t]*([\x21-\x7e](?:[\x20-\x7e\t]*[\x21-\x7e])?)?[ \t]*")
_NUMBER = re.compile(r"[0-9]{1,18}")

# More than any frame's header is, and what a client that never ends one is cut
# off at.
MAX_HEADER = 16 * 1024


class FrameError(ValueError):
    """What arrived is not a frame as every client writes one; the connection ends with it."""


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
