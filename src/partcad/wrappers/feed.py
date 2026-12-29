#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A feed: what a producer hands over, frame by frame, so that frames can be made of it - as both ends read it.

A simulation plugin used to leave two pictures and a video, drawn by its own
engine, from one viewpoint and at one size fixed when the run was asked for; a
picture from anywhere else was another run. A **poses** feed is what it hands
over instead: at the feed's own rate, a time and, for every body PartCAD named
in the scene it wrote, where that body is - a position and an orientation. PartCAD
wrote the scene, so it holds the geometry already; with where each body is, it
draws the run from any viewpoint, at any size, over any stretch of time,
afterwards and without running the simulator again
(docs/design/export-and-render.md, 4.2 and 4.3). A **mesh** feed is for what
deforms - a soft body, a transient result, a free surface: a time and the
points, with a value or a colour each where the producer has one, and the
triangles between them said once or with every frame that changes them.

A feed is **live**: the producer writes each frame as it has it, into a *spool*
- a directory the request names, inside PartCAD's cache directory - each one
under its number and atomically (written under a name that is no frame's, then
renamed), and PartCAD takes each one out of the spool while the producer is still
running, makes it a cache entry of the run's and removes it. So a video asked
for is encoded as the run goes, a client that asked for the live feed is told
of each frame as it lands (`FRAME_EVENT`), and a run that fails, times out or is
cancelled halfway has handed over what ran. Where the producer runs in a
container that is sent files rather than sharing a directory with PartCAD, the
container's service is asked for what appeared in the spool (its `collect`)
while the command is still running, and answers with it the same way.

What a spool holds, and only that:

  * `manifest.json` - written once, before the first frame: what the feed is
    (`kind`, `rate`, `unit`), the bodies it names, and what the producer added
    to the scene PartCAD wrote (`added`: a ground plane, a light, a height
    field), so that what is drawn is what the engine saw;
  * `frame-<8 digits>.json` - one frame each, numbered from nought; of a
    **mesh** feed, `frame-<8 digits>.mesh` - a header and the arrays
    (`MESH_FRAME_FORMAT`): a time, the points, optionally a value or a colour
    each, and the triangles where they are said;
  * nothing else: a name of any other form is a file being written (one that
    begins with a dot) or a stray, and a stray is removed unread.

This module is what the two ends agree on - the spool's layout, the manifest, a
frame and the events a client is told of them by - and lives here for the
reason 'timeouts' and 'staging' do: a copy on each side is a copy that can
disagree. The producer's side runs in a sandbox, which cannot import this
package, so `src/partcad/wrappers/feed.py` is a byte-identical copy of it, and a
test fails if the two differ: edit this one and copy it over. It imports nothing
but the standard library.
"""

import json
import math
import os
import re
import stat
from typing import Optional, cast, overload

# What a feed of this form says it is; raised with any change to what a frame
# or the manifest holds.
VERSION = 1

# The kinds of feed there are: poses (where each body PartCAD named is) and
# mesh (points that move, and the triangles between them - for what deforms).
# A raster one (pictures) is the record's third kind, not built.
POSES = "poses"
MESH = "mesh"
KINDS = (POSES, MESH)

# Where a request asks for a feed: '{"spool": <directory>, "kind": "poses",
# "rate": <frames a simulated second>}'. A producer handed none feeds nothing.
REQUEST_KEY = "feed"
SPOOL = "spool"
KIND = "kind"
RATE = "rate"
# The most frames the run hands over ('simulation.maxFrames'): a producer stops
# writing there, and PartCAD keeps none past it.
LIMIT = "limit"
# The spool's path once more, at the top of the request: what a sandbox that is
# sent files rewrites to where the spool is over there ('partcad.request_paths'
# carries top-level keys), and so what the producer writes into.
SPOOL_KEY = "feed_spool"

# The frames a second of simulated time a feed is sampled at when nothing says:
# a video's 25, so that a video drawn from it plays the run in real time.
DEFAULT_RATE = 25.0
# The most frames a second a feed may ask for: more is a disk filled by one run.
MAX_RATE = 1000.0

# What a spool holds.
MANIFEST = "manifest.json"
# Written once, by a producer the bound stopped ('LIMIT'): '{"frames": <the
# bound>, "time": <the simulated time it stopped at>}' - so that PartCAD says
# the run was cut, and runs it again for a request that may keep more.
CUT = "cut.json"
MAX_CUT_BYTES = 4096
FRAME_FORMAT = "frame-%08d.json"
# Anchored at the very end ('\\Z'): '$' also matches before a final newline,
# and 'frame-00000003.json\\n' is no frame.
FRAME_PATTERN = re.compile(r"frame-([0-9]{8})\.json\Z")
# The most frames one feed numbers: eight digits.
MAX_FRAMES = 10**8

# The most a frame or the manifest may hold, in bytes, and the most bodies one
# names: what is read of a spool is bounded before it is read.
MAX_FRAME_BYTES = 1 << 20
MAX_MANIFEST_BYTES = 1 << 20
MAX_BODIES = 4096
MAX_NAME = 512

# The unit a position is in: PartCAD's, the millimetre, whatever the engine's.
UNIT = "mm"

# What a producer may say it added to the scene PartCAD wrote, so that what is
# drawn is what the engine saw: a ground plane, a light, a height field, a sky.
ADDED_KINDS = ("plane", "light", "heightfield", "sky")

# A **mesh** frame: one file, 'frame-<8 digits>.mesh', written atomically as a
# poses frame is - a header that says what it holds, then the arrays:
#
#   MESH_MAGIC (8 bytes) | the header's length, 4 bytes little-endian |
#   the header, JSON padded with spaces to a multiple of 4 bytes |
#   the points, little-endian float32 x, y, z each, in millimetres |
#   the values, one little-endian float32 a point, where the header says 'values' |
#   the colours, one RGBA byte quadruple a point, where it says 'colours' |
#   the triangles, three little-endian uint32 indices each, where it says some.
#
# The header is '{"index", "time", "points": <count>, "triangles": <count>,
# "values": <bool>, "colours": <bool>}'. A frame that says no triangles has the
# last ones said: the triangles are said once, in frame nought, or with every
# frame whose connectivity changes. The counts are bounded by name before
# anything else is read (MAX_POINTS, MAX_TRIANGLES, MAX_MESH_FRAME_BYTES), and a
# file whose length is not what its counts say is no frame. So the header is
# all a reader that only keeps the frames has to read - PartCAD's daemon reads
# no array of a mesh frame; what draws one does, under its own bounds.
MESH_FRAME_FORMAT = "frame-%08d.mesh"
MESH_FRAME_PATTERN = re.compile(r"frame-([0-9]{8})\.mesh\Z")
MESH_MAGIC = b"PCMESH\x00\x01"
MAX_MESH_HEADER = 4096
MAX_POINTS = 1 << 24
# The furthest from nought a frame's time may be, in seconds, either kind of
# feed: a billion seconds, some thirty-two years - far past any run, and well
# inside what a glTF's 32-bit times and a video's clock hold. A frame at a time
# past it is no frame PartCAD can draw: refused, with its header, and the
# frames after it are held to the one before it (review V5 of stage 9: 1e300
# was taken, every frame after it dropped as going backwards, and a glTF
# written with 'Infinity' in it).
MAX_TIME = 1e9
MAX_TRIANGLES = 1 << 25
MAX_MESH_FRAME_BYTES = 1 << 30
# What a point holds, in bytes: three float32; a value, one; a colour, RGBA.
POINT_BYTES = 12
VALUE_BYTES = 4
COLOUR_BYTES = 4
TRIANGLE_BYTES = 12
# What a mesh feed's manifest may say its values are: '{"name", "unit"}'.
VALUE = "value"

# The events a client that asked for the live feed is told of each frame by, as
# the 'kind' of a forwarded 'log' event - the way the timeout window's markers
# travel ('partcad_utils.timeouts'), so that a client that knows nothing of them
# passes them over.
#
#   * START_EVENT - '{"simulation", "manifest"}', once, when the first frame lands;
#   * FRAME_EVENT - '{"simulation", "index", "time", "bodies"[, "joints"]}', a
#     poses frame in the event itself;
#   * VIDEO_EVENT - '{"simulation", "name", "offset", "data"}': the bytes a video
#     drawn live has grown by since the last one, base64, from 'offset' in the
#     file 'name' the answer will carry whole - what a client that writes it as
#     it grows appends;
#   * END_EVENT - '{"simulation", "frames", "error"}', once: how many frames the
#     run handed over and what it failed of, or null.
START_EVENT = "feed_start"
FRAME_EVENT = "feed_frame"
VIDEO_EVENT = "feed_video"
END_EVENT = "feed_end"
EVENT_KINDS = (START_EVENT, FRAME_EVENT, VIDEO_EVENT, END_EVENT)

# The most bytes of a video one VIDEO_EVENT carries: a growing file is sent in
# pieces no larger, as many as it takes.
MAX_VIDEO_CHUNK = 256 << 10

# How long a video drawn as a run lands is given to close once the request it
# was drawn for is stopped from outside, in seconds: the run is stopped at
# once, and told over; the renderer draws what landed and ends the file, so
# that what the client has is the video of what ran.
CLOSE_SECONDS = 120.0


class FeedError(ValueError):
    """What a spool held is no frame or no manifest of a feed: said, and left out."""


def frame_name(index: int) -> str:
    """The name frame 'index' is written under in a spool."""
    index = int(index)
    if index < 0 or index >= MAX_FRAMES:
        raise FeedError("a frame is numbered from 0 to %d, not %d" % (MAX_FRAMES - 1, index))
    return FRAME_FORMAT % index


def frame_index(name: str, kind: str = POSES):
    """The number of the frame a spool's file 'name' holds, or None where it is no frame's name - of a feed of 'kind'."""
    found = (MESH_FRAME_PATTERN if kind == MESH else FRAME_PATTERN).match(str(name))
    return int(found.group(1)) if found else None


def mesh_frame_name(index: int) -> str:
    """The name mesh frame 'index' is written under in a spool."""
    frame_name(index)
    return MESH_FRAME_FORMAT % int(index)


def is_partial(name: str) -> bool:
    """Whether 'name' is a file a producer is still writing: one that begins with a dot, renamed when whole."""
    return str(name).startswith(".")


def open_frame(path):
    """The file at 'path' opened to read in binary, as a reader of a spool opens one; None where it is no regular file.

    Through no link - a plugin can put one at a frame's name, naming a file of
    the user's - and never waited on: a named pipe opened to read waits for a
    writer. Windows has no O_NOFOLLOW, and opening a link there opens what it
    names (CI, Windows: a link at a frame's name was read as the frame). There
    what is at the name is asked first, as it is, and the file opened is held
    to be that one, by what its descriptor says it is ('_identity'): a link put
    at the name in between, and the file put back after, is no way past it.
    """
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    before = None if nofollow else _plain_file(path)
    if not nofollow and before is None:
        return None
    try:
        handle = os.open(path, os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    except OSError:
        return None
    try:
        # Asked of the descriptor before it is a file object: a directory opens, and is no file to read.
        opened = os.fstat(handle)
        regular = stat.S_ISREG(opened.st_mode) and (before is None or _identity(opened) == before)
    except BaseException:
        os.close(handle)
        raise
    if not regular:
        os.close(handle)
        return None
    return os.fdopen(handle, "rb")


def _identity(status):
    """Which file 'status' is: its volume and its number on it.

    The volume in the low 32 bits of 'st_dev': Windows says a volume's serial
    number in 32 bits in one of the records Python fills 'st_dev' from and in
    64 in another, and 'lstat' and 'fstat' need not read the same one.
    """
    return (status.st_dev & 0xFFFFFFFF, status.st_ino)


def _plain_file(path):
    """'_identity' of the regular file at 'path' as it is - no link, junction or other reparse point; else None."""
    try:
        status = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(status.st_mode) or getattr(status, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return None
    return _identity(status)


# The most of a value a message quotes, in characters: what a feed holds is
# written by somebody else's program, and one frame can hold a megabyte.
QUOTE_LIMIT = 80


def quote(value, limit: int = QUOTE_LIMIT) -> str:
    """'value' as a message quotes it: its repr - control characters escaped - cut to 'limit' characters, and said so."""
    text = repr(value)
    if not isinstance(value, str):
        text = text.encode("ascii", "backslashreplace").decode("ascii")
    if len(text) > limit:
        text = "%s... (%d characters)" % (text[:limit], len(text))
    return text


def encode(value) -> bytes:
    """A frame or a manifest as it is written: compact JSON, its keys in order."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _time(value, what):
    """A frame's time, in seconds: a finite number no further from nought than MAX_TIME - else refused, the frame with it."""
    time = _finite(value, what)
    if abs(time) > MAX_TIME:
        raise FeedError("%s is a number of seconds from -%g to %g, not %s" % (what, MAX_TIME, MAX_TIME, quote(value)))
    return time


@overload
def _finite(value, what, count: None = None) -> float: ...


@overload
def _finite(value, what, count: int) -> list: ...


def _finite(value, what, count=None):
    if count is not None:
        if not isinstance(value, (list, tuple)) or len(value) != count:
            raise FeedError("%s is %d numbers" % (what, count))
        return [_finite(each, what) for each in value]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise FeedError("%s is a finite number, not %s" % (what, quote(value)))
    return float(value)


def _name(value, what):
    if not isinstance(value, str) or not value or len(value) > MAX_NAME:
        raise FeedError("%s is a name of 1 to %d characters, not %s" % (what, MAX_NAME, quote(value)))
    return value


def frame(index: int, time: float, bodies: dict, joints=None) -> dict:
    """A poses frame: its number, its time in seconds, and where each body is (millimetres, a quaternion w, x, y, z)."""
    found = {"index": int(index), "time": float(time), "bodies": bodies}
    if joints:
        found["joints"] = joints
    return found


def decode_frame(data: bytes, index=None) -> dict:
    """A frame read from a spool, held to what one is: FeedError where it is not one.

    'index' is the number its name says, which the frame has to say too. What is
    kept is what a frame holds and nothing else.
    """
    if len(data) > MAX_FRAME_BYTES:
        raise FeedError("a frame is at most %d bytes, and this one is %d" % (MAX_FRAME_BYTES, len(data)))
    try:
        found = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise FeedError("a frame is JSON: %s" % e) from None
    if not isinstance(found, dict):
        raise FeedError("a frame is a JSON object")
    number = found.get("index")
    if isinstance(number, bool) or not isinstance(number, int) or number < 0 or number >= MAX_FRAMES:
        raise FeedError("a frame says its number, from 0 to %d" % (MAX_FRAMES - 1))
    if index is not None and number != index:
        raise FeedError("the frame named %d says it is frame %d" % (index, number))
    time = _time(found.get("time"), "a frame's time")
    if time < 0:
        raise FeedError("a frame's time is nought or more, not %g" % time)
    bodies = found.get("bodies")
    if not isinstance(bodies, dict) or len(bodies) > MAX_BODIES:
        raise FeedError("a frame says where each of at most %d bodies is" % MAX_BODIES)
    poses = {}
    for name, pose in bodies.items():
        _name(name, "a body")
        if not isinstance(pose, dict):
            raise FeedError("where the body %s is, is its 'pos' and its 'quat'" % quote(name))
        quat = _finite(pose.get("quat"), "the 'quat' of the body %s" % quote(name), 4)
        if not any(quat):
            raise FeedError("the 'quat' of the body %s is no rotation" % quote(name))
        poses[name] = {"pos": _finite(pose.get("pos"), "the 'pos' of the body %s" % quote(name), 3), "quat": quat}
    decoded = {"index": number, "time": time, "bodies": poses}
    joints = found.get("joints")
    if isinstance(joints, dict) and len(joints) <= MAX_BODIES:
        kept = {}
        for name, value in joints.items():
            try:
                kept[_name(name, "a joint")] = (
                    _finite(value, "a joint's value")
                    if not isinstance(value, (list, tuple))
                    else [_finite(each, "a joint's value") for each in value[:6]]
                )
            except FeedError:
                continue
        if kept:
            decoded["joints"] = kept
    return decoded


def manifest(rate: float, bodies=(), added=(), kind: str = POSES, **said) -> dict:
    """A feed's manifest: what it is, the bodies it names, and what the producer added to the scene."""
    found = {"version": VERSION, "kind": kind, "rate": float(rate), "unit": UNIT, "bodies": list(bodies)}
    found["added"] = [dict(each) for each in added]
    found.update(said)
    return found


def cut(frames: int, time: float) -> dict:
    """What a producer the bound stopped writes ('CUT'): the bound, and the simulated time it stopped at."""
    return {"version": VERSION, "frames": int(frames), "time": float(time)}


def decode_cut(data: bytes) -> dict:
    """What a producer said of where the bound stopped it ('CUT'), held to what that is: FeedError where it is not."""
    if len(data) > MAX_CUT_BYTES:
        raise FeedError("what a producer says of its bound is at most %d bytes, not %d" % (MAX_CUT_BYTES, len(data)))
    try:
        found = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise FeedError("what a producer says of its bound is JSON: %s" % e) from None
    if not isinstance(found, dict):
        raise FeedError("what a producer says of its bound is a JSON object")
    frames = found.get("frames")
    if isinstance(frames, bool) or not isinstance(frames, int) or not 0 < frames <= MAX_FRAMES:
        raise FeedError("a producer stops after 1 to %d frames, not %s" % (MAX_FRAMES, quote(frames)))
    time = _finite(found.get("time"), "the time a producer stopped at")
    if time < 0:
        raise FeedError("a producer stops at a time from nought, not %g" % time)
    return {"version": VERSION, "frames": frames, "time": time}


def decode_manifest(data: bytes) -> dict:
    """A spool's manifest, held to what one is: FeedError where it is not one."""
    if len(data) > MAX_MANIFEST_BYTES:
        raise FeedError("a feed's manifest is at most %d bytes, and this one is %d" % (MAX_MANIFEST_BYTES, len(data)))
    try:
        found = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise FeedError("a feed's manifest is JSON: %s" % e) from None
    if not isinstance(found, dict):
        raise FeedError("a feed's manifest is a JSON object")
    if found.get("version") != VERSION:
        raise FeedError("a feed's manifest is of version %d, not %s" % (VERSION, quote(found.get("version"))))
    if found.get("kind") not in KINDS:
        raise FeedError("a feed is one of %s, not %s" % (", ".join(KINDS), quote(found.get("kind"))))
    rate = _finite(found.get("rate"), "a feed's rate")
    if rate <= 0 or rate > MAX_RATE:
        raise FeedError("a feed's rate is more than nought and at most %g frames a second, not %g" % (MAX_RATE, rate))
    if found.get("unit", UNIT) != UNIT:
        raise FeedError("a feed's positions are in %s, not %s" % (UNIT, quote(found.get("unit"))))
    bodies = found.get("bodies") or []
    if not isinstance(bodies, list) or len(bodies) > MAX_BODIES:
        raise FeedError("a feed's manifest names at most %d bodies" % MAX_BODIES)
    added = []
    for each in found.get("added") or []:
        if not isinstance(each, dict) or each.get("kind") not in ADDED_KINDS:
            raise FeedError("what a producer added to the scene is one of %s" % ", ".join(ADDED_KINDS))
        added.append(each)
    decoded = {
        "version": VERSION,
        "kind": found["kind"],
        "rate": rate,
        "unit": UNIT,
        "bodies": [_name(name, "a body") for name in bodies],
        "added": added,
    }
    for key in ("timestep", "gravity", "duration"):
        if key in found:
            decoded[key] = found[key]
    if found["kind"] == MESH and found.get(VALUE) is not None:
        value = found.get(VALUE)
        if not isinstance(value, dict):
            raise FeedError('what a mesh feed\'s values are is \'{"name", "unit"}\', not %s' % quote(value))
        said = {"name": _name(value.get("name"), "what a mesh feed's values are")}
        if value.get("unit") is not None:
            said["unit"] = _name(value.get("unit"), "the unit of a mesh feed's values")
        decoded[VALUE] = said
    return decoded


def mesh_sizes(header: dict) -> dict:
    """Where each array of a mesh frame is, '{"points", "values", "colours", "triangles": (offset, bytes)}', and its 'end'.

    Offsets from the frame's first byte, worked out of the counts its header
    says; 'end' is the length the file has to be.
    """
    at = len(MESH_MAGIC) + 4 + header["header_bytes"]
    sizes = {}
    for name, size in (
        ("points", header["points"] * POINT_BYTES),
        ("values", header["points"] * VALUE_BYTES if header["values"] else 0),
        ("colours", header["points"] * COLOUR_BYTES if header["colours"] else 0),
        ("triangles", header["triangles"] * TRIANGLE_BYTES),
    ):
        sizes[name] = (at, size)
        at += size
    sizes["end"] = at
    return sizes


def _count(value, what, most):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= most:
        raise FeedError("%s is a whole number from 0 to %d, not %s" % (what, most, quote(value)))
    return value


def read_mesh_header(stream, index=None, size=None) -> dict:
    """A mesh frame's header read out of 'stream' and nothing past it, held to what one is ('decode_mesh_header').

    Its magic and its length first, then that many bytes and no more (review
    V9 of stage 9: what was read was as much as the longest header could be,
    which of a frame with a short header is the first kilobytes of its arrays).
    """
    lead = len(MESH_MAGIC) + 4
    data = stream.read(lead)
    if len(data) == lead and data.startswith(MESH_MAGIC):
        length = int.from_bytes(data[len(MESH_MAGIC) :], "little")
        if 0 < length <= MAX_MESH_HEADER:
            data += stream.read(length)
    return decode_mesh_header(data, index, size)


def decode_mesh_header(data: bytes, index=None, size=None) -> dict:
    """A mesh frame's header, from the frame's first bytes - at least its magic, its length and itself - held to what one is.

    Bounded by name before anything is read past it: no more than MAX_POINTS
    points or MAX_TRIANGLES triangles, and - with 'size', the file's length -
    a file exactly as long as its counts say, and no longer than
    MAX_MESH_FRAME_BYTES. 'index' is the number its name says. FeedError
    where it is no mesh frame's.
    """
    if size is not None and size > MAX_MESH_FRAME_BYTES:
        raise FeedError("a mesh frame is at most %d bytes, and this one is %d" % (MAX_MESH_FRAME_BYTES, size))
    if len(data) < len(MESH_MAGIC) + 4 or not data.startswith(MESH_MAGIC):
        raise FeedError("a mesh frame begins with %s" % quote(MESH_MAGIC))
    length = int.from_bytes(data[len(MESH_MAGIC) : len(MESH_MAGIC) + 4], "little")
    if length == 0 or length > MAX_MESH_HEADER or length % 4:
        raise FeedError("a mesh frame's header is 4 to %d bytes, a multiple of 4, not %d" % (MAX_MESH_HEADER, length))
    start = len(MESH_MAGIC) + 4
    if len(data) < start + length:
        raise FeedError("a mesh frame's header is %d bytes, and the frame ends before it does" % length)
    try:
        found = json.loads(data[start : start + length].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise FeedError("a mesh frame's header is JSON: %s" % e) from None
    if not isinstance(found, dict):
        raise FeedError("a mesh frame's header is a JSON object")
    number = found.get("index")
    if isinstance(number, bool) or not isinstance(number, int) or number < 0 or number >= MAX_FRAMES:
        raise FeedError("a frame says its number, from 0 to %d" % (MAX_FRAMES - 1))
    if index is not None and number != index:
        raise FeedError("the frame named %d says it is frame %d" % (index, number))
    time = _time(found.get("time"), "a frame's time")
    if time < 0:
        raise FeedError("a frame's time is nought or more, not %g" % time)
    header = {
        "index": number,
        "time": time,
        "points": _count(found.get("points"), "a mesh frame's points", MAX_POINTS),
        "triangles": _count(found.get("triangles", 0), "a mesh frame's triangles", MAX_TRIANGLES),
        "values": found.get("values", False) is True,
        "colours": found.get("colours", False) is True,
        "header_bytes": length,
    }
    for key in ("values", "colours"):
        if found.get(key, False) not in (True, False):
            raise FeedError("a mesh frame's '%s' is true or false, not %s" % (key, quote(found.get(key))))
    if header["points"] == 0:
        raise FeedError("a mesh frame has points")
    if size is not None:
        end = mesh_sizes(header)["end"]
        if size != end:
            raise FeedError(
                "a mesh frame of %d points%s%s and %d triangles is %d bytes, and this one is %d"
                % (
                    header["points"],
                    ", a value each" if header["values"] else "",
                    ", a colour each" if header["colours"] else "",
                    header["triangles"],
                    end,
                    size,
                )
            )
    return header


def _flat_bytes(values, code: str, width: int, what: str) -> bytes:
    """'values' - an array (anything with 'astype') or a sequence of numbers or of tuples - as little-endian bytes of 'code'."""
    import array
    import sys

    numpy_code = {"f": "<f4", "I": "<u4", "B": "u1"}[code]
    if hasattr(values, "astype"):
        return values.astype(numpy_code).reshape(-1).tobytes()
    flat = array.array(code)
    for each in values:
        if isinstance(each, (list, tuple)):
            if len(each) != width:
                raise FeedError("each of %s is %d numbers" % (what, width))
            flat.extend(each)
        else:
            flat.append(each)
    if sys.byteorder != "little" and code != "B":
        flat.byteswap()
    return flat.tobytes()


def encode_mesh_frame(index: int, time: float, points, triangles=None, values=None, colours=None) -> bytes:
    """A mesh frame as it is written: 'points' (millimetres, x, y, z each), and optionally the triangles, values, colours.

    Each is an array or a sequence - of numbers, or of tuples of a point's or a
    triangle's numbers; a colour is RGB or RGBA bytes.
    """
    point_bytes = _flat_bytes(points, "f", 3, "the points")
    count = len(point_bytes) // POINT_BYTES
    if count * POINT_BYTES != len(point_bytes) or count == 0:
        raise FeedError("a mesh frame's points are three numbers each, and there is at least one")
    triangle_bytes = b"" if triangles is None else _flat_bytes(triangles, "I", 3, "the triangles")
    value_bytes = b"" if values is None else _flat_bytes(values, "f", 1, "the values")
    colour_bytes = b""
    if colours is not None:
        if hasattr(colours, "astype") and len(getattr(colours, "shape", ())) == 2 and colours.shape[1] == 3:
            import numpy  # only where an array was handed over, so numpy is there

            colours = numpy.concatenate([colours, numpy.full((colours.shape[0], 1), 255, dtype=colours.dtype)], 1)
        elif not hasattr(colours, "astype"):
            colours = [tuple(c) + (255,) if len(c) == 3 else tuple(c) for c in colours]
        colour_bytes = _flat_bytes(colours, "B", 4, "the colours")
    if value_bytes and len(value_bytes) != count * VALUE_BYTES:
        raise FeedError("a mesh frame has a value for each of its %d points" % count)
    if colour_bytes and len(colour_bytes) != count * COLOUR_BYTES:
        raise FeedError("a mesh frame has a colour for each of its %d points" % count)
    header = {
        "index": int(index),
        "time": float(time),
        "points": count,
        "triangles": len(triangle_bytes) // TRIANGLE_BYTES,
        "values": bool(value_bytes),
        "colours": bool(colour_bytes),
    }
    text = json.dumps(header, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    text += b" " * (-len(text) % 4)
    return b"".join(
        (MESH_MAGIC, len(text).to_bytes(4, "little"), text, point_bytes, value_bytes, colour_bytes, triangle_bytes)
    )


def requested(request) -> Optional[dict]:
    """The feed a request asks for, '{"spool", "kind", "rate", "limit"}', or None where it asks for none."""
    asked = request.get(REQUEST_KEY) if isinstance(request, dict) else None
    if not isinstance(asked, dict) or not (request.get(SPOOL_KEY) or asked.get(SPOOL)):
        return None
    try:
        rate = float(asked.get(RATE) or DEFAULT_RATE)
    except (TypeError, ValueError):
        rate = DEFAULT_RATE
    if not math.isfinite(rate) or rate <= 0:
        rate = DEFAULT_RATE
    limit = asked.get(LIMIT)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 0 < limit <= MAX_FRAMES:
        limit = MAX_FRAMES
    return {
        SPOOL: str(request.get(SPOOL_KEY) or asked[SPOOL]),
        KIND: asked.get(KIND) if asked.get(KIND) in KINDS else POSES,
        RATE: min(rate, MAX_RATE),
        LIMIT: limit,
    }


def event(kind: str, **payload) -> dict:
    """An event a client is told of a feed by, as the 'params' of a forwarded 'log' notification."""
    if kind not in EVENT_KINDS:
        raise FeedError("a feed's event is one of %s, not %s" % (", ".join(EVENT_KINDS), quote(kind)))
    found = {"kind": kind}
    found.update(payload)
    return found


class Producer(object):
    """The producer's side: what a plugin writes a feed with, into the spool its request names.

    'Producer(request)' is inactive - every call a no-op - where the request
    asks for no feed. 'due(time)' says whether a frame is due by the simulated
    clock, at the feed's rate from nought, as a video's frames are due; 'frame'
    writes one, numbered in order, atomically. At the bound ('LIMIT') it writes
    no more, and says once that it stopped there and when ('CUT', 'cut'): the
    first time a frame past it is due or handed over. Nothing here can fail the
    run: a spool that cannot be written stops the feed, says so in 'problem',
    and the run goes on.
    """

    # How far short of a frame's instant the clock may be and still have reached
    # it: a sum of steps, 0.002 added five hundred times, is not quite one.
    SLACK = 1e-9

    def __init__(self, request):
        asked = requested(request)
        self.spool = asked[SPOOL] if asked else None
        self.kind = asked[KIND] if asked else POSES
        self.rate = asked[RATE] if asked else DEFAULT_RATE
        self.limit = asked[LIMIT] if asked else MAX_FRAMES
        self.count = 0
        self.problem = None
        self.manifested = False
        # The simulated time the bound stopped the feed at, once it did.
        self.cut = None

    @property
    def active(self) -> bool:
        return self.spool is not None and self.problem is None

    def _write(self, name, value):
        spool = cast(str, self.spool)  # written to only while active
        partial = os.path.join(spool, ".%s.partial" % name)
        with open(partial, "wb") as f:
            f.write(encode(value))
        os.replace(partial, os.path.join(spool, name))

    def manifest(self, bodies=(), added=(), **said):
        """Write the manifest, once, before the first frame."""
        if not self.active or self.manifested:
            return
        try:
            self._write(MANIFEST, manifest(self.rate, bodies, added, kind=self.kind, **said))
            self.manifested = True
        except (OSError, ValueError, TypeError) as e:
            self.problem = "the feed could not be written: %s" % e

    def _stop(self, time) -> None:
        """Say, once, that the bound stopped the feed at the simulated time 'time' ('CUT')."""
        if self.cut is not None:
            return
        self.cut = float(time)
        try:
            self._write(CUT, cut(self.limit, time))
        except (OSError, ValueError, TypeError) as e:
            self.problem = "the feed could not say where its bound stopped it: %s" % e

    def due(self, time) -> bool:
        """Whether the next frame is due by the simulated time 'time' - never past the bound, which it says once."""
        if not self.active or float(time) < self.count / self.rate - self.SLACK:
            return False
        if self.count >= self.limit:
            self._stop(time)
            return False
        return True

    def mesh_frame(self, time, points, triangles=None, values=None, colours=None):
        """Write the next frame of a mesh feed: its points (mm), and its triangles where they are new, values, colours.

        The triangles are said with the first frame and with every frame whose
        connectivity changes; a frame handed none has the last ones said.
        """
        if not self.active:
            return
        if self.count >= self.limit:
            self._stop(time)
            return
        if not self.manifested:
            self.manifest()
            if not self.active:
                return
        try:
            spool = cast(str, self.spool)  # written to only while active
            partial = os.path.join(spool, ".%s.partial" % mesh_frame_name(self.count))
            with open(partial, "wb") as f:
                f.write(encode_mesh_frame(self.count, time, points, triangles, values, colours))
            os.replace(partial, os.path.join(spool, mesh_frame_name(self.count)))
            self.count += 1
        except (OSError, ValueError, TypeError) as e:
            self.problem = "the feed stopped at frame %d: %s" % (self.count, e)

    def frame(self, time, bodies, joints=None):
        """Write the next frame: 'bodies' is '{name: {"pos": [mm x 3], "quat": [w, x, y, z]}}'."""
        if not self.active:
            return
        if self.count >= self.limit:
            self._stop(time)
            return
        if not self.manifested:
            self.manifest(sorted(bodies))
            if not self.active:
                return
        try:
            self._write(frame_name(self.count), frame(self.count, time, bodies, joints))
            self.count += 1
        except (OSError, ValueError, TypeError) as e:
            self.problem = "the feed stopped at frame %d: %s" % (self.count, e)
