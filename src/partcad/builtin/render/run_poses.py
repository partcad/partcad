#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A simulation's run drawn from its poses: the scene PartCAD wrote, each body where the feed says it was.

A plugin that writes a poses feed ('partcad_utils.feed') hands over, frame by
frame, where each body PartCAD named is - and PartCAD holds the geometry
already, because it wrote the scene. So the run is drawn here the way the 3D
view draws an object (CMF, finishes, 'visual:'), from any viewpoint, at any
size and over any stretch of time, and one piece of code draws it whatever
engine ran it (docs/design/export-and-render.md, 4.2 to 4.4).

**What a body's pose is.** The pose of the body's frame, in the frame of the
scene's root, in millimetres and as a quaternion (w, x, y, z): the frame
'kinematics.bodies' gives the body - 'Body.world' where nothing has moved yet -
which is the frame the scene PartCAD wrote placed it in. So the move that takes
a body's geometry from where the scene has it to where a frame says it is, is
that pose after the inverse of the body's frame at rest. A body a frame does
not name stays where it last was: PartCAD completes every frame with it as the
frames land ('partcad.feeds.Spool'), so each frame drawn here names it; a body no
frame names - one welded to the world - stays where the scene has it.

**What a run is framed on.** On the bodies where they start with as much room
again around them ('LIVE_ROOM'), drawn live - beside a run whose end is not known
yet - or afterwards, so that a video is framed one way however it was drawn
(review H4 of the G re-check). Where the run goes further than that, drawn
afterwards it is framed on everything the bodies moved through in the stretch
drawn, so that the camera stands still and nothing leaves the picture; drawn
live, it leaves the picture, and says so ('left_frame'). The two pictures of the
sheet are framed on both of theirs, so that they can be read against each other.

**What the engine added.** The manifest says what the producer added to the
scene PartCAD wrote, so that what is drawn is what the engine saw: a ground
plane is drawn, as a square under the run; a light is PartCAD's own lighting's,
and a height field is drawn as the shape it was made of; a sky is said and not
drawn.

The frames are read from a directory ('Poses') holding the feed's manifest and
its frames under their numbers, as a spool does - written there by PartCAD out of
the cache, or, beside a run still going, as each frame lands - and 'END' once the
run is over, saying how it ended.

**A watch keeps up with the run** (review G3 of the D re-check). Drawn live for
a client that shows the run as it happens ('keep_up'), the drawing that falls
more than that many seconds of the run behind the newest frame landed goes to
that frame: the frames in between are 'HELD' - the picture before them shown
for as long as they would have been, so that the video lasts as long as the run
- and counted ('Poses.skipped'). Such a video is a preview, and says so.
"""

import json
import math
import os
import stat
import sys
import time

import numpy as np

sys.path.append(os.path.dirname(__file__))
import raster_scene  # noqa: E402
import render_raster  # noqa: E402


def within(box, frame) -> bool:
    """Whether 'box' ('(low, high)') lies inside 'frame', to within a millionth of the frame's size."""
    low, high = np.asarray(box[0], dtype=np.float64), np.asarray(box[1], dtype=np.float64)
    frame_low, frame_high = np.asarray(frame[0], dtype=np.float64), np.asarray(frame[1], dtype=np.float64)
    slack = 1e-6 * float(np.max(frame_high - frame_low)) if frame_high.size else 0.0
    return bool(np.all(low >= frame_low - slack) and np.all(high <= frame_high + slack))


# The marker PartCAD writes into a directory of frames once the run is over:
# '{"error": <how it failed, or null>, "frames": <how many there are>}'.
END = "end.json"

# How much room a video drawn live leaves around where the bodies start, as a
# multiple of the box they start in: its end is not known when it starts.
LIVE_ROOM = 2.0

# How long a run drawn live may hand over nothing before the video is closed
# with what came: a run whose daemon died says nothing more, ever.
IDLE_SECONDS = 600.0

# How often a directory of frames is looked at while it is live.
POLL_SECONDS = 0.05

# What a frame read live says it landed at: the wall-clock time its file was
# written, by this machine's clock ('time.time'), which a watch's lag is
# measured from where its picture is handed to the encoder (review V11 of stage 9).
LANDED_KEY = "_landed"


class _Held:
    """A frame passed over to keep up with the run: the picture before it is shown in its place."""

    def __repr__(self):
        return "HELD"


HELD = _Held()


class _Refused:
    """A frame the run handed over and PartCAD refused as it landed: left out, the picture before it shown in its place.

    Marked in the spool by an empty file under its name, which only PartCAD
    writes there ('partcad.run_render.REFUSED_BYTES'): no frame is empty. Not
    a frame passed over to keep up - a watch that held one is still the run's
    video (review W1 of stage 9).
    """

    def __repr__(self):
        return "REFUSED"


REFUSED = _Refused()


def frames_of(sequence):
    """The frames of 'sequence' that are frames, one at a time: neither passed over ('HELD') nor refused ('REFUSED')."""
    for frame in sequence:
        if frame is not HELD and frame is not REFUSED:
            yield frame


# What the engine added that is drawn otherwise, and need not be said: a light
# (PartCAD lights the scene as its 3D view does), and a height field (made of a
# shape PartCAD has, which is drawn as that shape).
QUIET_KINDS = ("light", "heightfield")

# What a ground plane the engine added is drawn as: a square this many times
# the run's size across, in this colour.
PLANE_SPAN = 4.0
PLANE_COLOR = "#C9CCD1"


def _wrappers():
    """The sandbox's siblings: 'feed', 'appearance' and 'kinematics' are wrappers, on the path a wrapper puts there."""
    import appearance
    import feed
    import kinematics

    return appearance, feed, kinematics


def rotation_of(quat):
    """A quaternion (w, x, y, z) as a 3x3 rotation, normalized first."""
    w, x, y, z = (float(c) for c in quat)
    norm = math.sqrt(w * w + x * x + y * y + z * z) or 1.0
    w, x, y, z = w / norm, x / norm, y / norm, z / norm
    return np.array(
        [
            [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - w * z), 2.0 * (x * z + w * y)],
            [2.0 * (x * y + w * z), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - w * x)],
            [2.0 * (x * z - w * y), 2.0 * (y * z + w * x), 1.0 - 2.0 * (x * x + y * y)],
        ]
    )


def move_between(rest, now):
    """'(rotation, translation)' taking what is at the pose 'rest' to the pose 'now', each '(quat, position)'."""
    rest_r, rest_t = rotation_of(rest[0]), np.asarray(rest[1], dtype=np.float64)
    now_r, now_t = rotation_of(now[0]), np.asarray(now[1], dtype=np.float64)
    turn = now_r @ rest_r.T
    return turn, now_t - turn @ rest_t


def _corners(low, high):
    return np.array([[x, y, z] for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])])


class Poses:
    """A directory of a run's frames, read in order - and, while 'live', waited for until the run is over.

    'directory' holds the feed's manifest, its frames under their numbers and,
    once the run is over, 'END'. Nothing else in it is read, and a frame that is
    not one is said once and passed over.
    """

    def __init__(self, directory, live=False, idle=IDLE_SECONDS, warnings=None):
        self.directory = directory
        self.live = bool(live)
        self.idle = float(idle)
        self.warnings = warnings if warnings is not None else []
        self._manifest = None
        self.error = None
        # The frames passed over to keep up with the run ('frames' with 'keep_up').
        self.skipped = 0

    def _read(self, name, limit, landed=None):
        path = os.path.join(self.directory, name)
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            handle = os.open(path, flags)
        except OSError:
            return None
        with os.fdopen(handle, "rb") as f:
            # A file, and nothing else that can be opened: a pipe is never read.
            status = os.fstat(f.fileno())
            if not stat.S_ISREG(status.st_mode):
                return None
            if landed is not None:
                # When it landed, by the clock of this machine: what a watch's
                # lag is measured from (review V11 of stage 9).
                landed.append(status.st_mtime)
            return f.read(limit + 1)

    def manifest(self):
        """The feed's manifest, or None while there is none."""
        if self._manifest is None:
            _appearance, feed, _kinematics = _wrappers()
            data = self._read(feed.MANIFEST, feed.MAX_MANIFEST_BYTES)
            if data is not None:
                try:
                    self._manifest = feed.decode_manifest(data)
                except feed.FeedError as e:
                    self.warnings.append("the feed's manifest is not one: %s" % e)
                    self._manifest = {}
        return self._manifest or None

    def ended(self):
        """Whether the run is over: 'END' is there. Its error, if it failed, is in 'error' after."""
        data = self._read(END, 1 << 16)
        if data is None:
            return False
        try:
            said = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            said = {}
        error = said.get("error") if isinstance(said, dict) else None
        self.error = str(error) if error else None
        return True

    def frame(self, index):
        """Frame 'index', or None where it is not there (yet) - and, read live, when it landed ('LANDED_KEY')."""
        _appearance, feed, _kinematics = _wrappers()
        landed = [] if self.live else None
        data = self._read(feed.frame_name(index), feed.MAX_FRAME_BYTES, landed)
        if data is None:
            return None
        if not data:
            return REFUSED
        try:
            found = feed.decode_frame(data, index)
        except feed.FeedError as e:
            self.warnings.append("frame %d of the feed is not one, and is passed over: %s" % (index, e))
            return {}
        if landed:
            found[LANDED_KEY] = landed[0]
        return found

    def _there(self, index):
        _appearance, feed, _kinematics = _wrappers()
        return os.path.isfile(os.path.join(self.directory, feed.frame_name(index)))

    def _newest(self, start, last):
        """The number of the newest frame landed, from 'start' on (and before 'last'), or None where 'start' has not.

        Frames land in the order of their numbers, each whole under its own
        ('partcad.feeds.Spool'): found by doubling the step and then halving it,
        a few looks however many frames have landed.
        """
        if (last is not None and start >= last) or not self._there(start):
            return None
        low, step = start, 1
        while (last is None or low + step < last) and self._there(low + step):
            low += step
            step *= 2
        high = low + step if last is None else min(low + step, last)
        # 'low' is there, 'high' is not (or is past the end): the newest is between.
        while high - low > 1:
            middle = (low + high) // 2
            if self._there(middle):
                low = middle
            else:
                high = middle
        return low

    def frames(self, first=0, last=None, keep_up=None, rate=None):
        """The frames from 'first' to before 'last' (to the end where None), in order, each a frame as the feed has it.

        Where the run is not live, it stops at the first frame that is not
        there. Where it is, it waits for each - and stops once the run is over
        and the frame did not come, or once nothing has come for 'idle' seconds.

        Live, with 'keep_up' seconds and the feed's 'rate', a frame asked for
        while the run has gone more than that far past it is not drawn: every
        frame up to the newest landed is 'HELD', and the newest is next
        (counted in 'skipped'). The first frame is always drawn.
        """
        lead = None
        if self.live and keep_up and rate:
            lead = max(1, int(math.ceil(float(keep_up) * float(rate))))
        index = first
        quiet_since = time.monotonic()
        # A refused frame before the first one drawn has no picture before it
        # to hold: the video starts at the first frame kept.
        drawn = False
        while last is None or index < last:
            if lead is not None and index > first:
                newest = self._newest(index + lead, last)
                if newest is not None:
                    for _ in range(index, newest):
                        self.skipped += 1
                        yield HELD
                    index = newest
            found = self.frame(index)
            if found is None:
                if not self.live:
                    return
                if self.ended():
                    # The marker is written after the last frame: one more look.
                    found = self.frame(index)
                    if found is None:
                        return
                elif time.monotonic() - quiet_since > self.idle:
                    self.warnings.append(
                        "the run handed over nothing for %d s, and the video was closed with what came" % int(self.idle)
                    )
                    return
                else:
                    time.sleep(POLL_SECONDS)
                    continue
            quiet_since = time.monotonic()
            index += 1
            if found is REFUSED:
                if drawn:
                    yield REFUSED
                continue
            if found:
                drawn = True
                yield found


class PosedRun:
    """The scene of a run, ready to be drawn with each body where a frame says it is.

    'request' is a render's: the scene's 'wrapped' and 'shape_tree', and the
    camera, the canvas and the look a design's shaded picture reads
    ('render_raster.Shaded'), which is what a frame of a run is - so a run looks
    like the 3D view, and like 'pc design render -t png' of its scene.
    """

    def __init__(self, request, width, height, warnings):
        appearance, _feed, kinematics = _wrappers()
        self.shaded = render_raster.Shaded(request, width, height)
        self.warnings = warnings
        tree = request.get("shape_tree")
        if tree is None:
            raise ValueError("the scene of the run came with no tree of what it places, so its bodies cannot be found")
        bodies = kinematics.bodies(tree)
        owner = {}
        self.rest = {}
        for body in bodies:
            self.rest[body.name] = body.world
            for part in body.parts:
                owner[id(part.node)] = body.name
        owned = appearance.split_by_look_owned(tree, lambda node: owner.get(id(node)), warnings, finishes=True)
        self.owners = [name for name, _group in owned]
        self.groups = [group for _name, group in owned]
        # The box of what each body draws, where the scene has it, and of what
        # moves with no body: what a framing turns as the bodies move.
        self.boxes = {}
        for name, group in owned:
            box = raster_scene.bounding_box(group[2])
            if box is None:
                continue
            low, high = self.boxes.get(name, (box[0], box[1]))
            self.boxes[name] = (np.minimum(low, box[0]), np.maximum(high, box[1]))
        if not self.boxes:
            raise ValueError("There is nothing to draw: the scene of the run has no geometry")
        self.scene = None
        self.camera = None
        self.added = []

    @staticmethod
    def _pose(said):
        return (said["quat"], said["pos"])

    def moves(self, bodies):
        """'{group index: (rotation, translation)}' putting each body where 'bodies' (a frame's) says it is."""
        found = {}
        for index, name in enumerate(self.owners):
            if name is None or name not in bodies or name not in self.rest:
                continue
            rest = self.rest[name]
            found[index] = move_between((rest[0], rest[1]), self._pose(bodies[name]))
        return found

    def box(self, poses):
        """'(low, high)' around what is drawn in every one of 'poses' (each a frame's 'bodies'); the scene's where none."""
        lows, highs = [], []
        for name, (low, high) in self.boxes.items():
            corners = _corners(low, high)
            placed = False
            for bodies in poses:
                if name is not None and name in bodies and name in self.rest:
                    rest = self.rest[name]
                    turn, shift = move_between((rest[0], rest[1]), self._pose(bodies[name]))
                    moved = corners @ turn.T + shift
                    lows.append(moved.min(axis=0))
                    highs.append(moved.max(axis=0))
                    placed = True
            if not placed:
                lows.append(low)
                highs.append(high)
        return np.min(lows, axis=0), np.max(highs, axis=0)

    @staticmethod
    def roomier(box, room):
        """'box' grown about its middle to 'room' times its size each way."""
        low, high = np.asarray(box[0], dtype=np.float64), np.asarray(box[1], dtype=np.float64)
        middle, half = (low + high) / 2.0, (high - low) / 2.0 * float(room)
        return middle - half, middle + half

    def _added_groups(self, added, frame):
        """What the engine added that is drawn: a square of each ground plane, under the run."""
        groups = []
        for each in added or []:
            kind = each.get("kind")
            if kind in QUIET_KINDS:
                continue
            if kind != "plane":
                self.warnings.append("the %s the engine added to the scene is not drawn" % (kind or "thing"))
                continue
            try:
                origin = np.asarray(each.get("origin") or (0.0, 0.0, 0.0), dtype=np.float64).reshape(3)
                normal = np.asarray(each.get("normal") or (0.0, 0.0, 1.0), dtype=np.float64).reshape(3)
            except (TypeError, ValueError):
                self.warnings.append("a ground plane the engine added says no place, and is not drawn")
                continue
            if not np.all(np.isfinite(origin)) or not np.all(np.isfinite(normal)) or not np.linalg.norm(normal):
                self.warnings.append("a ground plane the engine added says no place, and is not drawn")
                continue
            low, high = np.asarray(frame[0]), np.asarray(frame[1])
            middle = (low + high) / 2.0
            normal = normal / np.linalg.norm(normal)
            # Centred under the run: the middle of the frame, dropped onto the plane.
            centre = middle - np.dot(middle - origin, normal) * normal
            half = max(float(np.linalg.norm(high - low)), 1.0) * PLANE_SPAN / 2.0
            groups.append((each.get("color") or PLANE_COLOR, False, _square(centre, normal, half), None, None))
        return groups

    def build(self, frame, added=None):
        """Tessellate and light the scene, framed on 'frame' ('(low, high)'), with what the engine added. Returns itself."""
        shaded = self.shaded
        self.added = self._added_groups(added, frame)
        self.scene = raster_scene.Scene(
            self.groups + self.added,
            max(shaded.width, shaded.height),
            self.warnings,
            raster_scene.Lighting.of(shaded.lighting),
            frame=frame,
        )
        self.camera = shaded.camera_for(self.scene.sphere)
        shaded.scene, shaded.camera = self.scene, self.camera
        return self

    def painter(self):
        return self.shaded.painter()

    def draw(self, bodies, painter=None):
        """The picture of the run with each body where 'bodies' (a frame's) says it is, as (h, w, 3) bytes."""
        painter = painter or self.painter()
        painter.scene = self.scene.posed(self.moves(bodies or {}))
        return painter.draw(raster_scene.rotation(self.shaded.turn))


def _square(centre, normal, half):
    """A square face 'half' from 'centre' to each side, square to 'normal': a ground plane, as OCP draws a face."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pln, gp_Pnt

    plane = gp_Pln(gp_Ax3(gp_Pnt(*[float(c) for c in centre]), gp_Dir(*[float(c) for c in normal])))
    return BRepBuilderAPI_MakeFace(plane, -half, half, -half, half).Face()
