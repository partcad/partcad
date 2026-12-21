#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""An answer as a client reads it, for a test calling a daemon method in its own process.

The daemon hands a file out from its file ('partcad_utils.framing.FileAttachment'),
read as the answer is written to a client; a client is sent its bytes. A test
that calls the method directly reads the answer through this, which is what any
client of it would have been sent.
"""

from partcad_utils import framing


def read(value):
    """'value' with every file handed out from its file read into bytes, as a client would have it."""
    if isinstance(value, framing.FileAttachment):
        return value.read()
    if isinstance(value, dict):
        return {key: read(inner) for key, inner in value.items()}
    if isinstance(value, list):
        return [read(inner) for inner in value]
    return value


# The file types of a video, as a test asks for one.
VIDEO_FORMATS = frozenset(("webm", "mp4", "mkv", "avi"))


def needs_a_video_encoder(params) -> None:
    """Skip a test where it asks for a video and nothing here encodes one: no GStreamer and no FFmpeg.

    Such a test renders with a host 'sandbox' - the interpreter running it - so
    what encodes is what this machine has. The dev container has neither, and
    its pytest stopped at the first video asked for there ('the webm could not
    be drawn: Neither GStreamer nor FFmpeg ...'), which is not what any of these
    tests is about.
    """
    import pytest

    if str((params or {}).get("format") or "").lower() not in VIDEO_FORMATS:
        return
    import video_encode

    try:
        video_encode.backend()
    except video_encode.GStreamerError as e:
        pytest.skip("no video encoder here: %s" % e)
