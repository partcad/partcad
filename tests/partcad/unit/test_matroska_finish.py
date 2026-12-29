#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A video written live, written again once closed as one that says how long it plays (review D12).

'video_encode.matroska_finish' is what a run's live WebM goes through when its
renderer closes it: a muxer writing live says no size for its segment or its
clusters, no Duration and no Cues, so a player knows neither how long it is nor
where to seek. The tests in 'test_video_live.py' finish what GStreamer and FFmpeg
wrote, and skip where neither is installed; these build the file a live muxer
writes element by element, standard library only, so that every rule of the
rewriting is held wherever the suite runs: what is kept and copied as it was,
what is left out, what is added, where each thing then is, and the files that
are not rewritten at all.
"""

import os
import struct
import sys

import pytest

import partcad

RENDER_DIR = os.path.join(os.path.dirname(partcad.__file__), "builtin", "render")
if RENDER_DIR not in sys.path:
    sys.path.append(RENDER_DIR)

import video_encode  # noqa: E402

EBML, SEGMENT, SEEK_HEAD, INFO, TRACKS, CLUSTER, CUES = (
    0x1A45DFA3,
    0x18538067,
    0x114D9B74,
    0x1549A966,
    0x1654AE6B,
    0x1F43B675,
    0x1C53BB6B,
)
TAGS = 0x1254C367
TIMECODE_SCALE, DURATION, TITLE, VOID, CRC32 = 0x2AD7B1, 0x4489, 0x7BA9, 0xEC, 0xBF
TRACK_ENTRY, TRACK_NUMBER, TRACK_TYPE, DEFAULT_DURATION = 0xAE, 0xD7, 0x83, 0x23E383
TIMECODE, PREV_SIZE, SIMPLE_BLOCK, BLOCK_GROUP, BLOCK, REFERENCE_BLOCK = 0xE7, 0xAB, 0xA3, 0xA0, 0xA1, 0xFB
SEEK, SEEK_ID, SEEK_POSITION = 0x4DBB, 0x53AB, 0x53AC
CUE_POINT, CUE_TIME, CUE_TRACK_POSITIONS, CUE_TRACK, CUE_CLUSTER_POSITION = 0xBB, 0xB3, 0xB7, 0xF7, 0xF1

UNKNOWN = b"\x01\xff\xff\xff\xff\xff\xff\xff"
VIDEO, AUDIO = 1, 2


def ident(value):
    return value.to_bytes((value.bit_length() + 7) // 8, "big")


def element(kind, payload=b"", said=None):
    """An EBML element of 'kind', its size eight bytes wide (or 'said', the bytes of a size as given)."""
    return ident(kind) + (bytes([0x01]) + len(payload).to_bytes(7, "big") if said is None else said) + payload


def uint(kind, value):
    return element(kind, value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big"))


def simple(track, relative, key, payload=b"frame"):
    return element(
        SIMPLE_BLOCK, bytes([0x80 | track]) + struct.pack(">h", relative) + (b"\x80" if key else b"\x00") + payload
    )


def group(track, relative, referred, payload=b"frame"):
    block = element(BLOCK, bytes([0x80 | track]) + struct.pack(">h", relative) + b"\x00" + payload)
    return element(BLOCK_GROUP, block + (element(REFERENCE_BLOCK, b"\xff\xd8") if referred else b""))


def track(number, kind, frame_ns=None):
    body = uint(TRACK_NUMBER, number) + uint(TRACK_TYPE, kind)
    return element(TRACK_ENTRY, body + (uint(DEFAULT_DURATION, frame_ns) if frame_ns else b""))


HEADER = element(EBML, element(0x4282, b"webm"))
INFO_BODY = uint(TIMECODE_SCALE, 1_000_000) + element(TITLE, b"old") + element(VOID, b"\0\0") + element(CRC32, b"abcd")
TRACKS_ELEMENT = element(TRACKS, track(AUDIO, 2) + track(VIDEO, VIDEO, 40_000_000))
TAGS_ELEMENT = element(TAGS, element(0x7373, b"tagged"))

# The clusters' children, as a live muxer writes them: a timecode first, then the blocks.
CLUSTERS = [
    # An audio key frame first: the cue is the video track's, whatever comes before it.
    [uint(TIMECODE, 0), simple(AUDIO, 0, True), simple(VIDEO, 0, True), simple(VIDEO, 40, False)],
    # What says where a cluster was is left out; a group whose block refers to none is a key frame.
    [uint(TIMECODE, 80), uint(PREV_SIZE, 99), simple(VIDEO, 0, False), group(VIDEO, 40, referred=False)],
    # A group that refers to another is no key frame: this cluster has no cue point.
    [uint(TIMECODE, 160), group(VIDEO, 0, referred=True), simple(VIDEO, 40, False)],
]


def live(clusters=CLUSTERS, info=INFO_BODY, tracks=TRACKS_ELEMENT, kept=TAGS_ELEMENT):
    """A WebM file as a muxer writing live writes one: its segment and its clusters of no size."""
    body = element(INFO, info) + tracks + kept
    for children in clusters:
        body += element(CLUSTER, b"".join(children), said=UNKNOWN)
    return HEADER + element(SEGMENT, body, said=UNKNOWN)


def _vint(data, at, keep_marker):
    first = data[at]
    length = 9 - first.bit_length()
    raw = data[at : at + length]
    value = first if keep_marker else first & (0xFF >> length)
    for byte in raw[1:]:
        value = (value << 8) | byte
    unknown = not keep_marker and value == (1 << (7 * length)) - 1
    return value, length, unknown


def children(data, start, stop):
    """The elements from 'start' to 'stop': '(kind, where it starts, where its body starts, where it ends)'."""
    found = []
    at = start
    while at < stop:
        kind, length, _ = _vint(data, at, True)
        size, width, unknown = _vint(data, at + length, False)
        assert not unknown, "an element of no size is left in the file"
        body = at + length + width
        found.append((kind, at, body, body + size))
        at = body + size
    assert at == stop
    return found


def number(data, kind_children, kind):
    (only,) = [(body, end) for k, _, body, end in kind_children if k == kind]
    return int.from_bytes(data[only[0] : only[1]], "big")


def finished(tmp_path, data, title=None, name="run.webm"):
    path = tmp_path / name
    path.write_bytes(data)
    assert video_encode.matroska_finish(str(path), title=title) is True
    return path, path.read_bytes()


def segment_of(whole):
    header, segment = children(whole, 0, len(whole))
    assert header[0] == EBML and segment[0] == SEGMENT
    return segment, children(whole, segment[2], segment[3])


def test_a_live_file_is_written_again_with_its_length_its_sizes_and_its_cues(tmp_path):
    original = live()
    length = video_encode.matroska_length(_write(tmp_path / "live.webm", original))
    assert length == pytest.approx(0.24)
    path, whole = finished(tmp_path, original)
    assert whole.startswith(HEADER)

    segment, top = segment_of(whole)
    assert [kind for kind, *_ in top] == [SEEK_HEAD, INFO, TRACKS, TAGS, CLUSTER, CLUSTER, CLUSTER, CUES]
    origin = segment[2]
    where = {kind: at - origin for kind, at, _, _ in top if kind != CLUSTER}
    clusters = [(at, body, end) for kind, at, body, end in top if kind == CLUSTER]

    # The information: its length, its title, and nothing of the checksum or the padding it had.
    info = children(whole, top[1][2], top[1][3])
    assert [kind for kind, *_ in info] == [TIMECODE_SCALE, TITLE, DURATION]
    (duration,) = [whole[body:end] for kind, _, body, end in info if kind == DURATION]
    assert struct.unpack(">d", duration)[0] == pytest.approx(240.0)
    # The tracks and the tags as they were.
    assert whole[top[2][1] : top[2][3]] == TRACKS_ELEMENT
    assert whole[top[3][1] : top[3][3]] == TAGS_ELEMENT
    # Every cluster's children copied as they are, but for what said where it was.
    for (at, body, end), said in zip(clusters, CLUSTERS):
        assert whole[body:end] == b"".join(child for child in said if not child.startswith(ident(PREV_SIZE)))

    # The index says where each is, from the start of the segment's body.
    seeks = children(whole, top[0][2], top[0][3])
    pointed = {}
    for _, _, body, end in seeks:
        entry = children(whole, body, end)
        target = int.from_bytes(whole[entry[0][2] : entry[0][3]], "big")
        pointed[target] = number(whole, entry, SEEK_POSITION)
    assert pointed == {INFO: where[INFO], TRACKS: where[TRACKS], TAGS: where[TAGS], CUES: where[CUES]}

    # A cue point for each cluster with a key frame of the video track, at that frame's time.
    cues = []
    for _, _, body, end in children(whole, top[-1][2], top[-1][3]):
        point = children(whole, body, end)
        positions = [(b, e) for k, _, b, e in point if k == CUE_TRACK_POSITIONS][0]
        inner = children(whole, *positions)
        cues.append(
            (
                number(whole, point, CUE_TIME),
                number(whole, inner, CUE_TRACK),
                number(whole, inner, CUE_CLUSTER_POSITION),
            )
        )
    assert cues == [(0, VIDEO, clusters[0][0] - origin), (120, VIDEO, clusters[1][0] - origin)]

    assert video_encode.matroska_length(str(path)) == pytest.approx(length)
    # Finished again, it is the same file.
    assert video_encode.matroska_finish(str(path)) is True
    assert path.read_bytes() == whole


def _write(path, data):
    path.write_bytes(data)
    return str(path)


def test_a_preview_s_title_takes_the_place_of_the_one_it_had(tmp_path):
    _, whole = finished(tmp_path, live(), title="Preview: 2 of 6 frames")
    _, top = segment_of(whole)
    info = children(whole, top[1][2], top[1][3])
    titles = [whole[body:end] for kind, _, body, end in info if kind == TITLE]
    assert titles == ["Preview: 2 of 6 frames".encode("utf-8")]


def test_a_file_with_no_key_frame_has_no_cues_and_its_index_points_at_its_first_cluster(tmp_path):
    clusters = [[uint(TIMECODE, 0), simple(VIDEO, 0, False)], [uint(TIMECODE, 40), group(VIDEO, 0, referred=True)]]
    _, whole = finished(tmp_path, live(clusters=clusters, kept=b""))
    segment, top = segment_of(whole)
    assert [kind for kind, *_ in top] == [SEEK_HEAD, INFO, TRACKS, CLUSTER, CLUSTER]
    targets = {}
    for _, _, body, end in children(whole, top[0][2], top[0][3]):
        entry = children(whole, body, end)
        targets[int.from_bytes(whole[entry[0][2] : entry[0][3]], "big")] = number(whole, entry, SEEK_POSITION)
    assert targets[CLUSTER] == top[3][1] - segment[2]


def test_a_file_cut_off_while_it_was_written_is_finished_as_far_as_it_goes(tmp_path):
    original = live()
    # Cut in the middle of the last block of the last cluster.
    cut = original[: len(original) - 3]
    _, whole = finished(tmp_path, cut)
    _, top = segment_of(whole)
    last = [(body, end) for kind, _, body, end in top if kind == CLUSTER][-1]
    assert whole[last[0] : last[1]] == CLUSTERS[2][0] + CLUSTERS[2][1]
    assert video_encode.matroska_length(_write(tmp_path / "cut.webm", whole)) == pytest.approx(0.2)


def test_a_segment_said_of_its_size_is_finished_like_one_written_live(tmp_path):
    body = element(INFO, INFO_BODY) + TRACKS_ELEMENT
    for said in CLUSTERS:
        body += element(CLUSTER, b"".join(said))
    sized = HEADER + element(SEGMENT, body)
    _, whole = finished(tmp_path, sized)
    _, live_whole = finished(tmp_path, live(kept=b""), name="live.webm")
    assert whole == live_whole


@pytest.mark.parametrize(
    "data",
    [
        b"not a video at all",
        element(EBML, b"", said=UNKNOWN) + element(SEGMENT, b""),
        HEADER + element(TRACKS, b""),
        HEADER + element(SEGMENT, element(INFO, INFO_BODY) + TRACKS_ELEMENT, said=UNKNOWN),
        live(info=INFO_BODY, tracks=b""),
        live(clusters=[[simple(VIDEO, 0, True)]]),
        HEADER + element(SEGMENT, element(INFO, INFO_BODY, said=UNKNOWN), said=UNKNOWN),
    ],
    ids=[
        "no Matroska",
        "a header of no size",
        "no segment",
        "no cluster",
        "no tracks",
        "a cluster of no timecode",
        "information of no size",
    ],
)
def test_what_is_not_a_file_it_can_write_again_is_left_as_it_is(tmp_path, data):
    path = tmp_path / "other.webm"
    path.write_bytes(data)
    assert video_encode.matroska_finish(str(path)) is False
    assert path.read_bytes() == data
    assert [name for name in os.listdir(tmp_path) if name != "other.webm"] == []


def test_a_file_of_more_elements_than_are_walked_is_left_as_it_is(tmp_path, monkeypatch):
    data = live()
    path = tmp_path / "long.webm"
    path.write_bytes(data)
    monkeypatch.setattr(video_encode, "MATROSKA_MAX_ELEMENTS", 6)
    assert video_encode.matroska_finish(str(path)) is False
    assert path.read_bytes() == data


def test_a_file_that_is_not_there_is_not_finished(tmp_path):
    assert video_encode.matroska_finish(str(tmp_path / "missing.webm")) is False


def test_the_file_is_closed_before_its_rewriting_takes_its_place(tmp_path, monkeypatch):
    # Windows refuses to replace a file that is open: one still being read
    # when its rewriting is put in place is a live video never finished there.
    path = tmp_path / "run.webm"
    path.write_bytes(live())
    opened = []
    real_open, real_replace = open, os.replace

    def tracked(name, *args, **kwargs):
        f = real_open(name, *args, **kwargs)
        opened.append((os.fspath(name), f))
        return f

    def replace(source, target, *args, **kwargs):
        assert [name for name, f in opened if name == os.fspath(target) and not f.closed] == []
        return real_replace(source, target, *args, **kwargs)

    monkeypatch.setattr(video_encode, "open", tracked, raising=False)
    monkeypatch.setattr(video_encode.os, "replace", replace)
    assert video_encode.matroska_finish(str(path)) is True
    assert [name for name, _f in opened] == [str(path)]
    assert video_encode.matroska_length(str(path)) == pytest.approx(0.24)
