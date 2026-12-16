#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How long a Matroska file plays, read from its element headers: bounded whatever the file says (review Y7).

'video_encode.matroska_length' reads a file somebody else may have written - a
video a client holds part of, a recording handed back - and every size in it is
the file's word. An EBML unsigned integer is eight bytes at most, and one said
longer is no number; the file is read a piece at a time, headers only, each
element once; and the answer is None or a length from nought to the ceiling the
module states. Standard library only, as the module is.
"""

import os
import random
import struct
import sys

import pytest

import partcad

RENDER_DIR = os.path.join(os.path.dirname(partcad.__file__), "builtin", "render")
if RENDER_DIR not in sys.path:
    sys.path.append(RENDER_DIR)

import video_encode  # noqa: E402

UNKNOWN = b"\x01\xff\xff\xff\xff\xff\xff\xff"


def size(n):
    """'n' as an EBML size of eight bytes."""
    return bytes([0x01]) + n.to_bytes(7, "big")


def element(ident, payload, said=None):
    """An EBML element: its ID's bytes, its size (eight bytes, or 'said' as given) and its payload."""
    return ident + (size(len(payload)) if said is None else said) + payload


def uint(ident, value, width=None):
    width = width or max(1, (value.bit_length() + 7) // 8)
    return element(ident, value.to_bytes(width, "big"))


def block(relative, track=1):
    return element(b"\xa3", bytes([0x80 | track]) + struct.pack(">h", relative) + b"\x80" + b"frame")


def video(blocks=100, per_cluster=25, frame_ns=40_000_000, scale=1_000_000, info=None, timecode=None):
    """A WebM file of 'blocks' frames 'frame_ns' apart, as a muxer writing live writes one: no sizes for its segment."""
    header = element(b"\x1a\x45\xdf\xa3", element(b"\x42\x82", b"webm"))
    body = element(b"\x15\x49\xa9\x66", info if info is not None else uint(b"\x2a\xd7\xb1", scale))
    body += element(b"\x16\x54\xae\x6b", element(b"\xae", uint(b"\x23\xe3\x83", frame_ns)))
    step = frame_ns // scale
    for start in range(0, blocks, per_cluster):
        said = timecode if timecode is not None else uint(b"\xe7", start * step)
        frames = b"".join(block((k - start) * step) for k in range(start, min(blocks, start + per_cluster)))
        body += element(b"\x1f\x43\xb6\x75", said + frames, said=UNKNOWN)
    return header + element(b"\x18\x53\x80\x67", body, said=UNKNOWN)


def length_of(tmp_path, data, name="v.webm"):
    path = tmp_path / name
    path.write_bytes(data)
    return video_encode.matroska_length(str(path))


def test_a_live_file_plays_its_frames(tmp_path):
    assert length_of(tmp_path, video()) == pytest.approx(4.0)
    assert length_of(tmp_path, video(blocks=1)) == pytest.approx(0.04)


@pytest.mark.parametrize(
    "change, expected",
    [
        # A timecode scale said in nine bytes is no number: the default stands.
        (dict(info=element(b"\x2a\xd7\xb1", b"\x00" * 8 + b"\x01")), 4.0),
        # A frame's length said in nine bytes is none: the step between blocks is.
        ("frame9", 4.0),
        # A cluster whose time is said in nine bytes places none of its blocks.
        (dict(timecode=element(b"\xe7", b"\x00" * 9)), None),
        # A cluster time said as eight bytes nobody plays: past the ceiling, no length.
        (dict(timecode=uint(b"\xe7", 2**63, 8)), None),
        # A timecode scale of eight bytes of 0xFF: past the ceiling.
        (dict(info=uint(b"\x2a\xd7\xb1", 2**64 - 2, 8)), None),
    ],
)
def test_a_number_said_longer_than_eight_bytes_is_no_number_and_a_length_past_the_ceiling_is_none(
    tmp_path, change, expected
):
    if change == "frame9":
        nine = element(b"\x23\xe3\x83", b"\x00" * 5 + (40_000_000).to_bytes(4, "big"))
        data = video().replace(uint(b"\x23\xe3\x83", 40_000_000), nine)
    else:
        data = video(**change)
    held = length_of(tmp_path, data)
    assert held == (None if expected is None else pytest.approx(expected, abs=1e-6))


@pytest.mark.parametrize(
    "said",
    [
        size(2**56 - 2),  # the largest a size of eight bytes says
        size(10**12),
        b"\x10\x00\x00\x00",  # four bytes: 268 MB
        b"\x01\x00\x00\x00\x00\x00\x00\x00\x00",  # a first byte of nought: no size of eight bytes or fewer
    ],
)
def test_a_size_past_the_end_of_the_file_ends_the_reading_without_reading_it(tmp_path, said):
    """A block, a track entry and a cluster saying more than the file has: what came before them is the length."""
    good = video(blocks=50)
    tail = element(b"\xa3", b"\x81\x00\x00\x80", said=said)
    held = length_of(tmp_path, good + tail)
    assert held is None or 0.0 <= held <= video_encode.MATROSKA_MAX_SECONDS
    # The block that says too much is no block of the file.
    assert held == pytest.approx(2.0)


def test_the_file_is_read_a_piece_at_a_time_whatever_it_says(tmp_path, monkeypatch):
    data = video(blocks=20_000, per_cluster=500)
    path = tmp_path / "long.webm"
    path.write_bytes(data)
    reads = []
    real_open = open

    class Counted:
        def __init__(self, stream):
            self.stream = stream

        def read(self, n=-1):
            reads.append(n)
            return self.stream.read(n)

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.stream.close()

    monkeypatch.setattr(video_encode, "open", lambda *a, **k: Counted(real_open(*a, **k)), raising=False)
    assert video_encode.matroska_length(str(path)) == pytest.approx(800.0)
    assert reads and all(0 < n <= video_encode._PIECE for n in reads)
    # Each piece is read once, near enough: the file in pieces, not a piece per element.
    assert sum(reads) <= 2 * len(data) + video_encode._PIECE


def test_the_work_is_one_look_at_each_element(tmp_path, monkeypatch):
    blocks = 5_000
    data = video(blocks=blocks, per_cluster=100)
    calls = []
    real = video_encode._vint
    monkeypatch.setattr(video_encode, "_vint", lambda *a: calls.append(1) or real(*a))
    assert length_of(tmp_path, data) == pytest.approx(blocks * 0.04)
    # Two integers to an element's header, one more to a block's track: no more, however the file is laid out.
    elements = blocks + blocks // 100 * 2 + 8
    assert len(calls) <= 3 * elements + 3 * blocks


def test_a_file_mangled_any_way_is_a_length_within_the_ceiling_or_none(tmp_path):
    """Two thousand copies of a good file, each with bytes changed, cut short or a size replaced: never raises."""
    rng = random.Random(7)
    good = video(blocks=60, per_cluster=20)
    sizes = [UNKNOWN, size(2**56 - 2), b"\x80", b"\xff", b"\x00", size(0), b"\x40\x01"]
    for k in range(2000):
        data = bytearray(good)
        for _ in range(rng.randint(1, 6)):
            what = rng.random()
            at = rng.randrange(len(data))
            if what < 0.5:
                data[at] = rng.randrange(256)
            elif what < 0.75:
                data[at : at + 8] = rng.choice(sizes)
            else:
                del data[at:]
                break
        held = length_of(tmp_path, bytes(data), "m%d.webm" % (k % 7))
        assert held is None or 0.0 <= held <= video_encode.MATROSKA_MAX_SECONDS, (k, held)


def test_what_is_no_matroska_file_is_none(tmp_path):
    assert length_of(tmp_path, b"") is None
    assert length_of(tmp_path, b"not a video") is None
    assert length_of(tmp_path, b"\x1a\x45\xdf\xa3") is None
    assert video_encode.matroska_length(str(tmp_path)) is None  # a directory
    assert video_encode.matroska_length(str(tmp_path / "absent.webm")) is None


def test_a_file_with_an_audio_track_is_as_long_as_its_video(tmp_path):
    """Review K9: with an audio track whose blocks run on past the last frame, it said 2.053 s of a 2.023 s video."""
    header = element(b"\x1a\x45\xdf\xa3", element(b"\x42\x82", b"webm"))
    body = element(b"\x15\x49\xa9\x66", uint(b"\x2a\xd7\xb1", 1_000_000))
    video_entry = uint(b"\xd7", 1) + uint(b"\x83", 1) + uint(b"\x23\xe3\x83", 40_000_000)
    audio_entry = uint(b"\xd7", 2) + uint(b"\x83", 2) + uint(b"\x23\xe3\x83", 21_333_333)
    body += element(b"\x16\x54\xae\x6b", element(b"\xae", audio_entry) + element(b"\xae", video_entry))
    frames = b"".join(block(40 * k, track=1) for k in range(50))
    sound = b"".join(block(21 * k, track=2) for k in range(98))
    body += element(b"\x1f\x43\xb6\x75", uint(b"\xe7", 0) + frames + sound, said=UNKNOWN)
    data = header + element(b"\x18\x53\x80\x67", body, said=UNKNOWN)
    # Fifty frames 40 ms apart: the last shown at 1.96 s, for 40 ms - whatever the audio says after it.
    assert length_of(tmp_path, data) == pytest.approx(2.0)


def test_a_file_of_more_elements_than_are_walked_is_no_length_and_is_quick(tmp_path, monkeypatch):
    """Review K9: sixty-four megabytes of two-byte elements took 42 s - a minute a gigabyte, with no ceiling."""
    import time

    monkeypatch.setattr(video_encode, "MATROSKA_MAX_ELEMENTS", 10_000)
    filler = b"\xec\x80" * 20_000
    data = video(blocks=2)
    data = data.replace(b"\x1f\x43\xb6\x75", filler + b"\x1f\x43\xb6\x75", 1)
    started = time.monotonic()
    assert length_of(tmp_path, data) is None
    assert time.monotonic() - started < 10
    monkeypatch.setattr(video_encode, "MATROSKA_MAX_ELEMENTS", 100_000)
    assert length_of(tmp_path, data, "w.webm") == pytest.approx(0.08)
