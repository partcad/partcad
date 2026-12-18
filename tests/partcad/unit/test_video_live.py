#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A video written live, read as a client reads it: what was appended to it so far, at any moment (W2).

A client is handed a video drawn beside a run piece by piece as the file grows
('partcad.run_render'), so what it holds is what the encoder had appended by
then - before the muxer went back over any of it - and a client killed halfway
keeps exactly that. It has to play, with PartCAD's own decoder (GStreamer's,
where it is there) and nothing said of its length, to within a frame or two of
what was drawn, whichever encoder wrote it: which is what closing a cluster after
every frame ('video_encode.LIVE_CLUSTER_MS', review H5 of the G re-check - it was
every half second) and writing it as a stream - a header that says no length,
nothing gone back over - are for.
"""

import struct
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
import webm_codec  # noqa: E402 - a helper of these tests, beside this one

# Matroska's Cluster, Duration and Cues elements, by their IDs.
CLUSTER = b"\x1f\x43\xb6\x75"
DURATION = b"\x44\x89"
CUES = b"\x1c\x53\xbb\x6b"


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

    # Read back as a client's copy is: by the default decoder, told nothing of how long it is.
    monkeypatch.delenv(video_encode.ENCODER_VAR)
    for k, data in held:
        path = tmp_path / ("held-%d.webm" % k)
        path.write_bytes(data)
        decoded = sum(1 for _ in video_encode.decode_frames(str(path), 160, 120, 25))
        assert k - 3 <= decoded <= k, "with %d frames drawn, what a client held played %d of them" % (k, decoded)
    assert sum(1 for _ in video_encode.decode_frames(str(out), 160, 120, 25)) == 150
    # Written as a stream: its header says no length, and nothing was gone back over to index it.
    whole = out.read_bytes()
    assert DURATION not in whole[: whole.index(CLUSTER)] and CUES not in whole
    # No cluster left open past its frame: a cluster a frame, 150 of them.
    assert out.read_bytes().count(CLUSTER) >= 150


def test_a_matroska_file_is_as_long_as_its_clusters_whatever_its_header_said(tmp_path):
    """A file cut off before its header was gone back over says a length it is not: its blocks say the one it is."""
    try:
        video_encode.backend()
    except video_encode.GStreamerError:
        pytest.skip("no encoder here")
    out = tmp_path / "whole.webm"
    video_encode.pipeline(str(out), "webm", 160, 120, 25).run(_frame(k) for k in range(100))
    assert video_encode.matroska_length(str(out)) == pytest.approx(4.0, abs=0.001)
    data = out.read_bytes()
    clusters = [k for k in range(len(data)) if data.startswith(CLUSTER, k)]
    cut = tmp_path / "cut.webm"
    cut.write_bytes(data[: clusters[len(clusters) // 2]])
    held = video_encode.matroska_length(str(cut))
    assert 0.5 < held < 3.5
    # Never shorter than its blocks, whatever its header says.
    assert video_encode.discover(str(cut))["duration"] >= held - 0.001
    # A header that says less than there is - what the muxer wrote first, 0.32 s,
    # in a copy that never got the end - is not what the file is taken to hold.
    duration = data.index(b"\x44\x89\x88")
    stale = bytearray(data)
    stale[duration + 3 : duration + 11] = struct.pack(">d", 320.0)
    (tmp_path / "stale.webm").write_bytes(bytes(stale))
    assert video_encode.discover(str(tmp_path / "stale.webm"))["duration"] == pytest.approx(4.0, abs=0.001)
    assert sum(1 for _ in video_encode.decode_frames(str(tmp_path / "stale.webm"), 160, 120, 25)) == 100
    # Anything that is no Matroska file is not asked of.
    (tmp_path / "not.webm").write_bytes(b"not a video")
    assert video_encode.matroska_length(str(tmp_path / "not.webm")) is None


def _encoder(monkeypatch, backend):
    monkeypatch.setenv(video_encode.ENCODER_VAR, backend)
    try:
        video_encode.backend()
    except video_encode.GStreamerError:
        pytest.skip("%s is not installed here" % backend)


@pytest.mark.parametrize("codec", ["vp9", "vp8"])
@pytest.mark.parametrize("backend", ["gstreamer", "ffmpeg"])
def test_a_video_written_live_is_written_again_once_closed_as_one_that_says_how_long_it_is(
    tmp_path, monkeypatch, backend, codec
):
    """Review D12: a live WebM says no Duration and has no Cues, so a player shows its length as unknown until it has
    read it to the end (Chromium's 'video.duration' is Infinity). Once it is closed it is written again with both -
    and with every cluster's size - and plays the same frames. In VP8 as in VP9 (review E1: VP8 is what the editor's
    player plays, and what the Digital Thread watches a run in)."""
    _encoder(monkeypatch, backend)
    out = tmp_path / "live.webm"
    video_encode.pipeline(str(out), "webm", 160, 120, 25, live=True, video_codec=codec).run(
        _frame(k) for k in range(75)
    )
    streamed = out.read_bytes()
    assert webm_codec.of(streamed) == codec
    assert DURATION not in streamed[: streamed.index(CLUSTER)] and CUES not in streamed
    monkeypatch.delenv(video_encode.ENCODER_VAR)
    frames_before = [bytes(f) for f in video_encode.decode_frames(str(out), 160, 120, 25)]

    assert video_encode.matroska_finish(str(out)) is True
    whole = out.read_bytes()
    head = whole[: whole.index(CLUSTER)]
    assert DURATION in head and CUES in whole[whole.rindex(CLUSTER) :]
    said = struct.unpack(">d", head[head.index(DURATION + b"\x01") + 10 :][:8])[0]
    scale = 1e6  # Both muxers keep Matroska's default timecode scale, a millisecond.
    assert said * scale / 1e9 == pytest.approx(3.0, abs=0.001)
    assert video_encode.matroska_length(str(out)) == pytest.approx(3.0, abs=0.001)
    # The segment and every cluster say their size: nothing in it is "not known".
    assert b"\x01\xff\xff\xff\xff\xff\xff\xff" not in whole
    assert [bytes(f) for f in video_encode.decode_frames(str(out), 160, 120, 25)] == frames_before
    # Finished again, it is the same file.
    assert video_encode.matroska_finish(str(out)) is True
    assert out.read_bytes() == whole


@pytest.mark.parametrize("backend", ["gstreamer", "ffmpeg"])
def test_a_preview_is_finished_with_its_title_and_plays_as_it_did(tmp_path, monkeypatch, backend):
    """Review G3 of the D re-check: a watch that passed frames over says so in the file, where a player shows it."""
    _encoder(monkeypatch, backend)
    out = tmp_path / "live.webm"
    video_encode.pipeline(str(out), "webm", 160, 120, 25, live=True, video_codec="vp8").run(
        _frame(k) for k in range(50)
    )
    monkeypatch.delenv(video_encode.ENCODER_VAR)
    frames_before = [bytes(f) for f in video_encode.decode_frames(str(out), 160, 120, 25)]
    title = "PartCAD preview: 7 of 50 frames passed over to keep up with the run"
    assert video_encode.matroska_finish(str(out), title=title) is True
    whole = out.read_bytes()
    head = whole[: whole.index(CLUSTER)]
    assert DURATION in head and b"\x7b\xa9" in head and title.encode() in head
    assert "preview" in video_encode.discover(str(out))["text"]
    assert [bytes(f) for f in video_encode.decode_frames(str(out), 160, 120, 25)] == frames_before
    # Finished again with another title, it has that one only.
    assert video_encode.matroska_finish(str(out), title="another") is True
    again = out.read_bytes()
    assert b"another" in again and title.encode() not in again


@pytest.mark.parametrize("backend", ["gstreamer", "ffmpeg"])
def test_a_video_cut_off_while_it_was_written_live_is_finished_as_far_as_it_goes(tmp_path, monkeypatch, backend):
    """What a client killed half way holds is finished as what it is: as long as its whole clusters, and no longer."""
    _encoder(monkeypatch, backend)
    out = tmp_path / "live.webm"
    video_encode.pipeline(str(out), "webm", 160, 120, 25, live=True).run(_frame(k) for k in range(100))
    data = out.read_bytes()
    clusters = [k for k in range(len(data)) if data.startswith(CLUSTER, k)]
    cut = tmp_path / "cut.webm"
    # Cut inside a cluster: the half of it that came is no cluster to keep.
    cut.write_bytes(data[: clusters[len(clusters) // 2] + 40])
    held = video_encode.matroska_length(str(cut))
    assert video_encode.matroska_finish(str(cut)) is True
    finished = video_encode.matroska_length(str(cut))
    assert 0.5 < finished <= held + 0.001
    monkeypatch.delenv(video_encode.ENCODER_VAR)
    decoded = sum(1 for _ in video_encode.decode_frames(str(cut), 160, 120, 25))
    assert decoded == round(finished * 25)


def test_what_is_no_matroska_file_is_left_as_it_is(tmp_path):
    for name, data in (("not.webm", b"not a video"), ("empty.webm", b""), ("ebml-only.webm", b"\x1a\x45\xdf\xa3\x80")):
        path = tmp_path / name
        path.write_bytes(data)
        assert video_encode.matroska_finish(str(path)) is False
        assert path.read_bytes() == data
    assert video_encode.matroska_finish(str(tmp_path / "missing.webm")) is False
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ebml-only.webm", "empty.webm", "not.webm"]
