#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A simulation's run drawn from a mesh feed: the points of what deforms, frame by frame (docs/design/export-and-render.md, 4.2, 4.4).

A plugin that writes a **mesh** feed ('partcad_utils.feed.MESH') hands over, at
the feed's rate, the points of what it simulates - a soft body, a transient
result, a free surface - with a value or a colour per point where it has one,
and the triangles between them, said with the first frame and with every frame
whose connectivity changes. PartCAD holds no geometry of it beforehand: the
frames are the geometry. So it is drawn here, from any viewpoint, at any size
and over any stretch of time, afterwards, as a run's poses are.

**What reads the arrays.** This process, and nothing before it: the daemon
read each frame's header and nothing else ('partcad.feeds'). Here every frame
is read under the bounds a drawing is held to ('draw_bound': 'drawMaxMemory',
'drawMaxTriangles', 'drawMaxWork' - and the work of a stretch is its frames
times its points, said before the first is read), and is held to what it says:
its file as long as its counts, its points and values numbers, its triangles
inside its points. A frame that is not is refused, naming it.

**How it looks.** Unlit where the colours are the answer: a value per point is
drawn on PartCAD's ramp ('render_result.RAMP'), on one scale for every frame
drawn - the lowest and highest value they hold, or the 'range' asked - with a
legend saying what the values are (the manifest's 'value': its name and unit).
Lit otherwise: a colour per point is lit as the surface's colour, and a mesh
with neither is PartCAD's grey, lit by a light over the viewer's shoulder.

**The 3D video.** A glTF ('write_glb'): with one set of triangles for every
frame drawn, one mesh of the first frame's points and a **morph target** for
every other frame - its points, and its colours where they change - and an
animation of the morph weights, each frame's target at one at its time and
nought at the others', linearly between: what three.js plays ('morphTargetInfluences',
'morphAttributes.color'), and what the Simulation tab's 3D playback plays as it
plays a poses run's nodes. Where the triangles change, a morph target cannot
say it: each stretch of one set of triangles is such a mesh of its own, on a
node shown for its stretch only by a scale animation stepped between one and
nought.
"""

import json
import math
import os
import stat
import sys

import numpy as np

sys.path.append(os.path.dirname(__file__))
import raster_scene  # noqa: E402
import render_raster  # noqa: E402
import render_result  # noqa: E402
import scale_said  # noqa: E402

# The farthest from the scene's origin a point can be, in millimetres - a
# thousand kilometres, as for a body ('partcad.feeds.MAX_POSITION'): past it
# is where the run diverged.
MAX_POSITION = 1e9

# PartCAD's grey, which a mesh with no colour of its own is drawn in (sRGB).
GREY = (0xB4, 0xB8, 0xBE)
# The light a lit mesh is drawn under, in the viewer's frame: over the
# shoulder; and how much is lit whatever way a face looks.
LIGHT = np.array([0.35, 0.55, 0.76])
AMBIENT = 0.32

# How much room a picture leaves around the mesh, as a multiple of its box.
ROOM = 1.0


def _wrappers():
    """The sandbox's siblings 'feed' and 'draw_bound': wrappers, on the path a wrapper puts there."""
    import draw_bound
    import feed

    return feed, draw_bound


class FrameError(ValueError):
    """A frame of a mesh feed is not what it says it is: refused, naming it."""


def is_mesh(request, directory_key="poses"):
    """Whether the frames 'request' names (its 'poses' directory) are a mesh feed's: its manifest says so."""
    directory = request.get(directory_key)
    if not directory or not os.path.isdir(directory):
        return False
    return (MeshFrames(directory).manifest() or {}).get("kind") == "mesh"


def _open(path):
    """A regular file at 'path', opened through no link and never a pipe; None where it is not one."""
    try:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        handle = os.open(path, flags)
    except OSError:
        return None
    opened = os.fdopen(handle, "rb")
    if not stat.S_ISREG(os.fstat(opened.fileno()).st_mode):
        opened.close()
        return None
    return opened


class MeshFrames:
    """A directory of a mesh feed's frames: its manifest, and each frame read whole, under the drawing's bounds.

    The frames a drawing needs are there, under their numbers - written by
    PartCAD out of the cache ('partcad.feeds.Frames.restore_async'), with the
    frames whose triangles they have. A frame that says no triangles has those
    of the last frame before it that said some.
    """

    def __init__(self, directory, warnings=None):
        self.directory = directory
        self.warnings = warnings if warnings is not None else []
        self._manifest = None
        # The last triangles read: '(index, points, triangles)'.
        self._triangles = None

    def manifest(self):
        if self._manifest is None:
            feed, _bound = _wrappers()
            opened = _open(os.path.join(self.directory, feed.MANIFEST))
            if opened is None:
                return None
            with opened:
                data = opened.read(feed.MAX_MANIFEST_BYTES + 1)
            try:
                self._manifest = feed.decode_manifest(data)
            except feed.FeedError as e:
                self.warnings.append("the feed's manifest is not one: %s" % e)
                self._manifest = {}
        return self._manifest or None

    def header(self, index):
        """Frame 'index''s header, read and held to its file's length - or None where it is not there, or was refused ('refused')."""
        feed, _bound = _wrappers()
        opened = _open(os.path.join(self.directory, feed.mesh_frame_name(index)))
        if opened is None:
            return None
        with opened:
            size = os.fstat(opened.fileno()).st_size
            if size == 0:
                return None
            try:
                return feed.read_mesh_header(opened, index, size)
            except feed.FeedError as e:
                raise FrameError("frame %d of the run is not one: %s" % (index, e)) from None

    def refused(self, index) -> bool:
        """Whether frame 'index' is one the run handed over and PartCAD refused as it landed: an empty file under its name.

        Only PartCAD writes into the spool a drawing reads, and no frame is
        empty ('partcad.run_render.REFUSED_BYTES'): the drawing holds the
        picture before it in its place (review W1 of stage 9).
        """
        feed, _bound = _wrappers()
        try:
            return os.lstat(os.path.join(self.directory, feed.mesh_frame_name(index))).st_size == 0
        except OSError:
            return False

    def there(self, index) -> bool:
        feed, _bound = _wrappers()
        return os.path.isfile(os.path.join(self.directory, feed.mesh_frame_name(index)))

    def count(self) -> int:
        """How many frames there are from nought without a gap: what a drawing with no count handed is of."""
        index = 0
        while self.there(index):
            index += 1
        return index

    def _arrays(self, index, header, names):
        """'{name: array}' of frame 'index' - only those in 'names' - read from its file under the memory bound."""
        feed, bound = _wrappers()
        sizes = feed.mesh_sizes(header)
        bound.memory(sum(sizes[name][1] for name in names) * 2, "reading frame %d of the run" % index)
        opened = _open(os.path.join(self.directory, feed.mesh_frame_name(index)))
        if opened is None:
            raise FrameError("frame %d of the run is not there to read" % index)
        found = {}
        dtypes = {"points": ("<f4", 3), "values": ("<f4", 1), "colours": ("u1", 4), "triangles": ("<u4", 3)}
        with opened:
            if os.fstat(opened.fileno()).st_size != sizes["end"]:
                raise FrameError("frame %d of the run is not as long as its header says" % index)
            for name in names:
                offset, size = sizes[name]
                opened.seek(offset)
                data = opened.read(size)
                if len(data) != size:
                    raise FrameError("frame %d of the run ends inside its %s" % (index, name))
                dtype, width = dtypes[name]
                array = np.frombuffer(data, dtype=dtype)
                found[name] = array.reshape(-1, width) if width > 1 else array
        return found

    def _triangle_count(self, index, header) -> int:
        """How many triangles frame 'index' is drawn with, by headers alone: its own, or the last frame before it that said some."""
        if header["triangles"]:
            return header["triangles"]
        if self._triangles is not None and self._triangles[0] <= index:
            return len(self._triangles[2])
        for earlier in range(index - 1, -1, -1):
            said = self.header(earlier) if self.there(earlier) else None
            if said is not None and said["triangles"]:
                return said["triangles"]
        return 0

    def _triangles_for(self, index, header):
        """The triangles frame 'index' has: its own, or those of the last frame before it that said some."""
        if header["triangles"]:
            triangles = self._arrays(index, header, ["triangles"])["triangles"]
            self._triangles = (index, header["points"], triangles)
            return triangles
        if self._triangles is None or self._triangles[0] > index:
            self._triangles = None
            for earlier in range(index - 1, -1, -1):
                said = self.header(earlier) if self.there(earlier) else None
                if said is not None and said["triangles"]:
                    triangles = self._arrays(earlier, said, ["triangles"])["triangles"]
                    self._triangles = (earlier, said["points"], triangles)
                    break
        if self._triangles is None:
            raise FrameError("frame %d of the run says no triangles, and no frame before it does" % index)
        if self._triangles[1] != header["points"]:
            raise FrameError(
                "frame %d of the run has %d points, and the triangles it has are of frame %d's %d"
                % (index, header["points"], self._triangles[0], self._triangles[1])
            )
        return self._triangles[2]

    def frame(self, index):
        """Frame 'index': '{"index", "time", "points" (n, 3) mm, "triangles" (m, 3), "values" or None, "colours" or None}'.

        Held to what it says: every point and value a finite number, no point
        past MAX_POSITION, every triangle's corners among its points. None
        where it is not there.
        """
        _feed, bound = _wrappers()
        header = self.header(index)
        if header is None:
            return None
        # The triangles it is drawn with, held to the bound by its header and
        # the header of the frame they are of, before any array is read
        # (review V4 of stage 9: frame 0's points and triangles were read
        # first, though its header had said how many).
        bound.triangles(self._triangle_count(index, header), "drawing frame %d of the run" % index)
        names = ["points"] + [name for name in ("values", "colours") if header[name]]
        arrays = self._arrays(index, header, names)
        points = arrays["points"].astype(np.float64)
        if not np.all(np.isfinite(points)):
            raise FrameError("frame %d of the run puts a point at no number (NaN or infinity)" % index)
        if len(points) and float(np.max(np.abs(points))) > MAX_POSITION:
            raise FrameError(
                "frame %d of the run puts a point more than %g km from the scene's origin: the run diverged there"
                % (index, MAX_POSITION / 1e6)
            )
        if len(points) and not bool(np.any(points.max(axis=0) > points.min(axis=0))):
            # Every point at one place: no surface to light, no box to frame
            # (review V7 of stage 9: a frame of 16,777,215 points at nought was
            # drawn as a blank picture, and the command exited 0).
            raise FrameError("frame %d of the run has no extent: nothing of it can be drawn" % index)
        triangles = self._triangles_for(index, header)
        bound.triangles(len(triangles), "drawing frame %d of the run" % index)
        if len(triangles) and int(triangles.max()) >= len(points):
            # Named by the frame that said them (review V9 of stage 9): a frame
            # that says none is drawn with the last ones said, and has as many
            # points as that frame did ('_triangles_for').
            owner = self._triangles[0] if self._triangles is not None else index
            raise FrameError(
                "frame %d of the run has a triangle on point %d, and it has %d points%s"
                % (
                    owner,
                    int(triangles.max()),
                    len(points),
                    "" if owner == index else " (frame %d, drawn with its triangles, cannot be drawn either)" % index,
                )
            )
        values = arrays.get("values")
        if values is not None:
            values = values.astype(np.float64)
            if not np.all(np.isfinite(values)):
                raise FrameError("frame %d of the run has a value that is no number (NaN or infinity)" % index)
        colours = arrays.get("colours")
        return {
            "index": index,
            "time": header["time"],
            "points": points,
            "triangles": triangles.astype(np.int64),
            "values": values,
            "colours": None if colours is None else np.ascontiguousarray(colours[:, :3]),
        }

    def frames(self, indices, picture=False):
        """Each of 'indices' that is there, read, in order - the work of reading them said first ('draw_bound').

        'picture': they are a picture's - a still, the sheet - which reads no
        fewer, and is told so past the bound rather than to ask for fewer.
        """
        _feed, bound = _wrappers()
        headers = []
        for index in indices:
            header = self.header(index)
            if header is not None:
                headers.append(header)
        points = max((header["points"] for header in headers), default=0)
        bound.work_of_mesh(len(headers), points, look="picture" if picture else "run")
        for header in headers:
            yield self.frame(header["index"])


def asked_range(value):
    """'(low, high)' of the 'range' asked, or None where none was: OptionError naming what it takes otherwise.

    '<low>:<high>' as the command line sends it ('pc qual sim render --range'),
    or two numbers as a 'simulation: render:' type says it ('range: [0, 10]');
    'auto' is what is drawn when nothing is asked, the values' own.
    """
    if value is None or value == "auto":
        return None
    if value == "allowable":
        raise render_raster.OptionError(
            "'range' of a run is two numbers, '<low>:<high>': 'allowable' is of an analysis's result, and a run's "
            "values were judged against no limit"
        )
    parts = value.split(":") if isinstance(value, str) else value
    try:
        low, high = (float(v) for v in parts)
    except (TypeError, ValueError):
        raise render_raster.OptionError(
            "'range' of a run is two numbers in the unit of its values, '<low>:<high>', not %r" % (value,)
        ) from None
    if not (math.isfinite(low) and math.isfinite(high)) or not low < high:
        raise render_raster.OptionError(
            "'range' is two finite numbers, '<low>:<high>', the low one first and below the high one: not %r" % (value,)
        )
    return low, high


# What a 'range' asked of a run whose frames hold no values is refused with.
NO_VALUES = (
    "'range' is what the colours of a run's values span, and the frames of this run hold no values - its plugin "
    "hands over its points%s, which are drawn as they are"
)


def _no_values(frames):
    colours = any(frame.get("colours") is not None for frame in frames)
    return render_raster.OptionError(NO_VALUES % (" and their colours" if colours else ""))


def value_range(frames, asked=None):
    """'(low, high)' of the values of 'frames' - or the range 'asked' ('asked_range') where one was; None without values.

    A range asked of frames that hold no values is refused ('NO_VALUES'): it
    would colour nothing.
    """
    lows = [
        float(frame["values"].min()) for frame in frames if frame.get("values") is not None and len(frame["values"])
    ]
    highs = [
        float(frame["values"].max()) for frame in frames if frame.get("values") is not None and len(frame["values"])
    ]
    span = asked_range(asked)
    if span is not None:
        if not lows:
            raise _no_values(frames)
        return span
    if not lows:
        return None
    return min(lows), max(highs)


def ramp_colours(values, span):
    """'values' on PartCAD's ramp over 'span' ('(low, high)'): (n, 3) sRGB bytes."""
    ramp = np.asarray(render_result.ramp_bytes(), dtype=np.float64)
    low, high = span
    share = np.zeros(len(values)) if high <= low else np.clip((values - low) / (high - low), 0.0, 1.0)
    at = share * (len(ramp) - 1)
    lower = np.minimum(np.floor(at).astype(np.int64), len(ramp) - 2)
    part = (at - lower)[:, None]
    return np.clip(np.round(ramp[lower] * (1.0 - part) + ramp[lower + 1] * part), 0, 255).astype(np.uint8)


def point_normals(points, triangles):
    """A normal at every point: the sum of its triangles' (area-weighted) normals, made unit."""
    normals = np.zeros_like(points)
    if len(triangles):
        a, b, c = points[triangles[:, 0]], points[triangles[:, 1]], points[triangles[:, 2]]
        faces = np.cross(b - a, c - a)
        for corner in range(3):
            np.add.at(normals, triangles[:, corner], faces)
    length = np.linalg.norm(normals, axis=1)
    length[length == 0] = 1.0
    return normals / length[:, None]


def lit_colours(points, triangles, colours, turn):
    """'colours' (or PartCAD's grey) lit by 'LIGHT' as the mesh is seen turned by 'turn': (n, 3) sRGB bytes.

    Both sides alike, as the mesh is drawn: a face is lit whichever way it looks.
    """
    base = np.asarray(GREY, dtype=np.float64)[None, :] if colours is None else colours.astype(np.float64)
    normals = point_normals(points, triangles) @ np.asarray(turn, dtype=np.float64).T
    light = LIGHT / np.linalg.norm(LIGHT)
    shade = AMBIENT + (1.0 - AMBIENT) * np.abs(normals @ light)
    return np.clip(np.round(base * shade[:, None]), 0, 255).astype(np.uint8)


def survey(frames, asked=None) -> dict:
    """'{"low", "high", "span", "count"}' of 'frames' (read one at a time, each let go): what a stretch is framed and coloured on.

    The box of every point the frames hold, and the lowest and highest value -
    or the 'range' asked - so that the camera stands still and the colours are
    on one scale; worked out before the first frame is drawn, holding one
    frame at a time.
    """
    span = asked_range(asked)
    low = high = None
    lows, highs = [], []
    count = 0
    colours = False
    for frame in frames:
        if not frame:
            continue
        count += 1
        colours = colours or frame.get("colours") is not None
        points = frame["points"]
        low = points.min(axis=0) if low is None else np.minimum(low, points.min(axis=0))
        high = points.max(axis=0) if high is None else np.maximum(high, points.max(axis=0))
        values = frame.get("values")
        if values is not None and len(values):
            lows.append(float(values.min()))
            highs.append(float(values.max()))
    if not count:
        raise render_raster.OptionError("the run handed over no frame to draw")
    if span is not None and not lows:
        raise render_raster.OptionError(NO_VALUES % (" and their colours" if colours else ""))
    if span is None and lows:
        span = (min(lows), max(highs))
    return {"low": low, "high": high, "span": span, "count": count}


def scale_of(span, value, request):
    """What the colours of a stretch are on, as a result's legend is told it ('scale_said'); None without values.

    '{"ramp", "low", "high", "field", "quantity", "unit", "range"}': the
    stretch's own lowest and highest value ('auto') or the range asked
    ('given', which the legend says), and what the manifest says the values are.
    """
    if span is None:
        return None
    value = value or {}
    scale = {"ramp": render_result.ramp_bytes(), "low": span[0], "high": span[1]}
    if value.get("name"):
        scale["field"] = value["name"]
        scale["quantity"] = value["name"]
    if value.get("unit"):
        scale["unit"] = value["unit"]
    scale["range"] = "given" if asked_range(request.get("range")) is not None else "auto"
    return scale


class Drawn:
    """What a stretch of a mesh run is drawn with: one camera, one middle, one scale, for every frame.

    'surveyed' is what 'survey' found of the frames the stretch shows: the
    camera is framed on all of them, so that nothing leaves the picture and the
    camera stands still, and the colours are on one scale.
    """

    def __init__(self, request, width, height, surveyed, manifest, legend=True):
        self.manifest = manifest or {}
        self.value = self.manifest.get("value") or {}
        low, high = surveyed["low"], surveyed["high"]
        self.centre = (low + high) / 2.0
        self.sphere = float(np.linalg.norm(high - low)) / 2.0 * ROOM or 1.0
        self.span = surveyed["span"]
        scale = scale_of(self.span, self.value, request)
        asked = dict(request)
        if not legend or self.span is None:
            asked["legend"] = False
        self.composer = render_result.Composer(asked, width, height, scale)
        self.shaded, self.camera, self.view_w, self.view_h = self.composer.camera(self.sphere)
        self.turn = raster_scene.rotation(self.shaded.turn)

    def colours(self, frame):
        if frame.get("values") is not None and self.span is not None:
            return ramp_colours(frame["values"], self.span)
        return lit_colours(frame["points"], frame["triangles"], frame.get("colours"), self.turn)

    def view(self, frame):
        """Frame 'frame' drawn, about the stretch's middle, as (h, w, 3) bytes: the model's box of the picture."""
        mesh = raster_scene.ColouredMesh(frame["points"], frame["triangles"], self.colours(frame))
        # Every frame about one middle: the mesh does not jump as it moves.
        mesh.points = mesh.points + mesh.center - self.centre
        mesh.center = self.centre
        _feed, bound = _wrappers()
        try:
            return raster_scene.draw_unlit(
                mesh,
                self.camera,
                self.turn,
                self.view_w,
                self.view_h,
                self.composer.background,
                self.shaded.antialias,
                max_overdraw=bound.limits["overdraw"],
            )
        except raster_scene.OverDrawn as e:
            raise bound.overdrawn(e.layers, "the picture of this run") from None

    def picture(self, frame, drawn=None):
        """Frame 'frame' as the whole picture - the mesh, and the legend beside it where it has values: a Pillow image."""
        return self.composer.compose(self.view(frame), drawn=drawn)

    def scale_row(self):
        """The legend's row on a sheet: what the colours are, from low to high - or None where they are no values."""
        if self.span is None:
            return None
        name = self.value.get("name") or "value"
        unit = (" %s" % self.value["unit"]) if self.value.get("unit") else ""
        return {
            "text": "Coloured by %s: from %s%s (blue) to %s%s (red)"
            % (name, _number(self.span[0]), unit, _number(self.span[1]), unit),
            "role": "line",
        }


def _number(value):
    return ("%.4g" % value).replace("e+0", "e").replace("e-0", "e-")


# glTF's own numbers (section 5 of the specification).
FLOAT = 5126
UNSIGNED_BYTE = 5121
UNSIGNED_INT = 5125
ARRAY_BUFFER = 34962
ELEMENT_ARRAY_BUFFER = 34963
TRIANGLES = 4


def write_glb(path, frames, manifest, request) -> dict:
    """The stretch of 'frames' as an animated glTF at 'path': morph targets, or a node per set of triangles; what it holds.

    PartCAD's millimetres and Z up under a root node that turns them into
    glTF's metres and Y up, as the poses glTF does ('run_glb'). A colour per
    point - the values on PartCAD's ramp, on one scale, or the producer's
    colours - is the mesh's COLOR_0, unlit ('KHR_materials_unlit') where the
    values are the answer; lit otherwise.
    """
    import run_glb

    frames = [frame for frame in frames if frame]
    if not frames:
        raise render_raster.OptionError("the run handed over no frame to draw")
    span = value_range(frames, request.get("range"))
    buffer = run_glb._Buffer()  # pylint: disable=protected-access
    unlit = span is not None
    material = {
        "pbrMetallicRoughness": {
            "baseColorFactor": [1.0, 1.0, 1.0, 1.0],
            "metallicFactor": 0.0,
            "roughnessFactor": 0.8,
        },
        "doubleSided": True,
    }
    if unlit:
        material["extensions"] = {"KHR_materials_unlit": {}}
    elif all(frame.get("colours") is None for frame in frames):
        grey = raster_scene.srgb_to_linear(np.array(GREY, dtype=np.float64) / 255.0)
        material["pbrMetallicRoughness"]["baseColorFactor"] = [float(c) for c in grey] + [1.0]

    def colours_of(frame):
        if span is not None and frame.get("values") is not None:
            return ramp_colours(frame["values"], span)
        return frame.get("colours")

    def linear(rgb):
        # COLOR_0 is linear: the sRGB bytes PartCAD's ramp is in, made linear.
        return raster_scene.srgb_to_linear(np.asarray(rgb, dtype=np.float64) / 255.0).astype(np.float32)

    times = np.array([frame["time"] for frame in frames], dtype=np.float32)
    times = times - times[0]
    # The stretches of one set of triangles: one for a mesh whose
    # connectivity never changes, the common case.
    stretches = []
    for index, frame in enumerate(frames):
        if stretches and np.array_equal(frame["triangles"], frames[stretches[-1][0]]["triangles"]):
            stretches[-1][1] = index
        else:
            stretches.append([index, index])
    nodes, meshes = [], []
    root = {"name": "run", "rotation": run_glb.ROOT_ROTATION, "scale": run_glb.ROOT_SCALE, "children": []}
    nodes.append(root)
    channels, samplers = [], []
    source = buffer.add(times, FLOAT, "SCALAR", bounds=True) if len(frames) > 1 else None
    for start, end in stretches:
        # One mesh of the stretch's first frame, and a morph target for each
        # frame after it in the stretch: its points, and its colours.
        first = frames[start]
        base = first["points"].astype(np.float32)
        base_colours = colours_of(first)
        attributes = {"POSITION": buffer.add(base, FLOAT, "VEC3", ARRAY_BUFFER, bounds=True)}
        if base_colours is not None:
            attributes["COLOR_0"] = buffer.add(linear(base_colours), FLOAT, "VEC3", ARRAY_BUFFER)
        targets = []
        for frame in frames[start + 1 : end + 1]:
            target = {
                "POSITION": buffer.add(
                    (frame["points"].astype(np.float32) - base).astype(np.float32), FLOAT, "VEC3", bounds=True
                )
            }
            shown = colours_of(frame)
            if base_colours is not None and shown is not None:
                target["COLOR_0"] = buffer.add(linear(shown) - linear(base_colours), FLOAT, "VEC3")
            targets.append(target)
        primitive = {
            "attributes": attributes,
            "indices": buffer.add(
                np.asarray(first["triangles"], dtype=np.uint32).reshape(-1),
                UNSIGNED_INT,
                "SCALAR",
                ELEMENT_ARRAY_BUFFER,
            ),
            "material": 0,
            "mode": TRIANGLES,
        }
        name = "t=%g" % first["time"] if len(stretches) > 1 else "mesh"
        mesh = {"name": name, "primitives": [primitive]}
        if targets:
            primitive["targets"] = targets
            mesh["weights"] = [0.0] * len(targets)
            mesh["extras"] = {"targetNames": ["t=%g" % frame["time"] for frame in frames[start + 1 : end + 1]]}
        meshes.append(mesh)
        node = len(nodes)
        nodes.append({"name": name, "mesh": len(meshes) - 1})
        root["children"].append(node)
        if targets:
            # Frame k's target at one at its time and the others at nought,
            # linearly between; before the stretch every weight at nought (its
            # first frame), after it the last frame's held.
            weights = np.zeros((len(frames), len(targets)), dtype=np.float32)
            for k in range(len(frames)):
                if start < k <= end:
                    weights[k, k - start - 1] = 1.0
                elif k > end:
                    weights[k, len(targets) - 1] = 1.0
            output = buffer.add(weights.reshape(-1), FLOAT, "SCALAR")
            samplers.append({"input": source, "output": output, "interpolation": "LINEAR"})
            channels.append({"sampler": len(samplers) - 1, "target": {"node": node, "path": "weights"}})
        if len(stretches) > 1:
            # Shown for its stretch only: a scale stepped between one and nought.
            nodes[node]["scale"] = [1.0, 1.0, 1.0] if start == 0 else [0.0, 0.0, 0.0]
            scales = np.array([[1.0] * 3 if start <= k <= end else [0.0] * 3 for k in range(len(frames))], np.float32)
            output = buffer.add(scales, FLOAT, "VEC3")
            samplers.append({"input": source, "output": output, "interpolation": "STEP"})
            channels.append({"sampler": len(samplers) - 1, "target": {"node": node, "path": "scale"}})
    kind = "morph" if len(stretches) == 1 else "nodes"
    document = {
        "asset": {"version": "2.0", "generator": "PartCAD"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": [material],
        "accessors": buffer.accessors,
        "bufferViews": buffer.views,
        "buffers": [{"byteLength": len(buffer.data) + (-len(buffer.data) % 4)}],
    }
    if unlit:
        document["extensionsUsed"] = ["KHR_materials_unlit"]
    if channels:
        document["animations"] = [{"name": "run", "channels": channels, "samplers": samplers}]
    if span is not None:
        value = (manifest or {}).get("value") or {}
        # The scale its colours are on, as numbers ('field') and as a legend
        # says it beside its bar ('bar', 'scale_said.said'): what the
        # Simulation tab's 3D player draws beside the run, in the words a
        # picture of the run says it in (review V8 of stage 9).
        scale = scale_of(span, value, request)
        bar = scale_said.said({key: item for key, item in scale.items() if key != "ramp"}, {})
        document["extras"] = {
            "field": {"low": span[0], "high": span[1], "name": value.get("name"), "unit": value.get("unit")},
            "bar": bar,
        }
    with open(path, "wb") as f:
        f.write(run_glb._glb(document, bytes(buffer.data)))  # pylint: disable=protected-access
    return {
        "frames": len(frames),
        "kind": kind,
        "points": int(max(len(frame["points"]) for frame in frames)),
        "seconds": float(times[-1]) if len(times) else 0.0,
    }


def read_json(path):
    """A small JSON file of the request's, or None."""
    opened = _open(path) if path else None
    if opened is None:
        return None
    with opened:
        try:
            return json.loads(opened.read(1 << 20).decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
