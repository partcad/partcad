#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The codec a WebM's video is in, as its header says it (review E1 of the N re-check).

The Digital Thread plays only what Chromium's player plays, VP8 in WebM, and a file
saved is in its type's own codec, VP9: the tests of both read which one a file is
in here. A track's CodecID is in the header, before the first cluster, the same on
every machine - ffprobe, which would say it too, is not on all of them.
"""

import re

# A track entry's CodecID element (0x86) of a one-byte size, naming VP8 or VP9: five bytes long as FFmpeg writes
# it, six as GStreamer does (it counts the string's terminating nought).
_CODEC_ID = re.compile(rb"\x86[\x80-\xff]V_VP([89])")
_CLUSTER = b"\x1f\x43\xb6\x75"


def of(content: bytes) -> str:
    """'vp8' or 'vp9': the one codec the header of the WebM 'content' names; an assertion fails on none or both."""
    end = content.find(_CLUSTER)
    head = content if end < 0 else content[:end]
    found = sorted({"vp" + match.group(1).decode() for match in _CODEC_ID.finditer(head)})
    assert len(found) == 1, "the header names %s of VP8 and VP9" % (found or "neither")
    return found[0]
