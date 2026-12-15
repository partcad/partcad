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
(docs/design/export-and-render.md, 4.2 and 4.3).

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
  * `frame-<8 digits>.json` - one frame each, numbered from nought;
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

# What a feed of this form says it is; raised with any change to what a frame
# or the manifest holds.
VERSION = 1

# The kinds of feed there are. A mesh feed (points that move) and a raster one
# (pictures) are the record's next two kinds; poses is the one built.
POSES = "poses"
KINDS = (POSES,)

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


def frame_index(name: str):
    """The number of the frame a spool's file 'name' holds, or None where it is no frame's name."""
    found = FRAME_PATTERN.match(str(name))
    return int(found.group(1)) if found else None


def is_partial(name: str) -> bool:
    """Whether 'name' is a file a producer is still writing: one that begins with a dot, renamed when whole."""
    return str(name).startswith(".")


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
    time = _finite(found.get("time"), "a frame's time")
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
    return decoded


def requested(request) -> dict:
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
        KIND: asked.get(KIND) or POSES,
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
        partial = os.path.join(self.spool, ".%s.partial" % name)
        with open(partial, "wb") as f:
            f.write(encode(value))
        os.replace(partial, os.path.join(self.spool, name))

    def manifest(self, bodies=(), added=(), **said):
        """Write the manifest, once, before the first frame."""
        if not self.active or self.manifested:
            return
        try:
            self._write(MANIFEST, manifest(self.rate, bodies, added, **said))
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
