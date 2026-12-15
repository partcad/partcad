#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A video written live, read as a client reads it: what was appended to it so far, at any moment (W2).

A client is handed a video drawn beside a run piece by piece as the file grows
('partcad.run_render'), so what it holds is what the encoder had appended by
then - before the muxer went back over any of it. That has to play, with
PartCAD's own decoder, to within a second of what was drawn, whichever encoder
wrote it: which is what closing a cluster at least once a second
('video_encode.LIVE_CLUSTER_MS') is for.
"""

import sys
import threading
import time

import numpy as np
import pytest

from partcad import output

RENDER_DIR = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
if RENDER_DIR not in sys.path:
    sys.path.append(RENDER_DIR)

import video_encode  # noqa: E402

# Matroska's Cluster element, by its ID.
CLUSTER = b"\x1f\x43\xb6\x75"


def _frame(k):
    frame = np.zeros((120, 160, 3), np.uint8)
    frame[:, :, 0] = (k * 7) % 256
    frame[(k * 3) % 120, :, 1] = 255
    frame[:, (k * 5) % 160, 2] = 255
    return frame


@pytest.mark.parametrize("backend", ["gstreamer", "ffmpeg"])
def test_what_a_client_holds_of_a_video_written_live_plays_to_within_a_second_of_what_was_drawn(
    tmp_path, monkeypatch, backend
):
    monkeypatch.setenv(video_encode.ENCODER_VAR, backend)
    try:
        video_encode.backend()
        if backend == "gstreamer" and video_encode.find_tool(video_encode.DISCOVERER) is None:
            raise video_encode.GStreamerError("no discoverer")
    except video_encode.GStreamerError:
        pytest.skip("%s is not installed here" % backend)
    out = tmp_path / "live.webm"
    received = bytearray()
    held = []
    lock = threading.Lock()

    def grab():
        # What '_tail' hands on: what was appended since, never what was rewritten.
        with lock:
            try:
                with open(str(out), "rb") as f:
                    f.seek(len(received))
                    received.extend(f.read())
            except FileNotFoundError:
                pass

    def frames():
        for k in range(150):
            if k and k % 25 == 0:
                # Time for the encoder to write what it has, as a run's frames
                # come no faster than it draws them.
                time.sleep(0.5)
                grab()
                held.append((k, bytes(received)))
            yield _frame(k)
            time.sleep(0.01)

    pipeline = video_encode.pipeline(str(out), "webm", 160, 120, 25, live=True)
    pipeline.run(frames())

    for k, data in held:
        path = tmp_path / ("held-%d.webm" % k)
        path.write_bytes(data)
        decoded = sum(1 for _ in video_encode.decode_frames(str(path), 160, 120, 25, limit=k + 50, duration=k / 25 + 2))
        assert decoded >= k - 25, "with %d frames drawn, what a client held played %d of them" % (k, decoded)
    # No cluster left open longer than 'LIVE_CLUSTER_MS': six seconds, twelve or more.
    assert out.read_bytes().count(CLUSTER) >= 6 * 1000 // video_encode.LIVE_CLUSTER_MS
