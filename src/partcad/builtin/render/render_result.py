#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The built-in renderer of an analysis's result: 'cae: render:' of '//builtin/render'.

What 'pc cae render' draws, from the record of the run and never by running the
solver again (docs/design/export-and-render.md, 3.4): the model the solver left
- a surface coloured by the field it worked out, as a binary glTF - and, around
it, the legend of 5.1, which PartCAD composes and hands over as rows of text.

  * 'png' and 'jpeg' are a picture of the coloured model with its legend: what
    it is of, whether the test failed, whether the material did, and the scale -
    a colour bar, with numbers at its ends only where the result says what its
    colours stand for, in which unit. A result that says nothing of it gets a bar
    with no numbers rather than numbers made up for it.
  * 'glb' is the coloured model itself: no legend, and no credit line, which a
    3D file never carries.
  * a video ('mp4', 'webm' and the rest of 'video_encode.CONTAINERS') is drawn
    from the result's values frame by frame (4.1): a mode swinging - its shape
    and its field a sine through it - a transient playing its steps, and a result
    of one step turning about the vertical, each with the legend of a picture.

The model is coloured by PartCAD from the result's values
('cae_result.coloured'), for the field, the step, the range and the
deformation asked, and says so ('cae_support.FIELD_KEY'): the quantity and its
unit, the range and how it was chosen, the limit the field was judged against,
the step and the deformation. So the colour bar carries numbers at its ends,
in that unit, and a mark where the limit is on it. A result whose solver wrote
a coloured model and no values (stage 4) says none of that: its bar has no
numbers, as it had.

**The colours are the answer, so nothing is lit.** A pixel inside a face is
the colour the solver gave the field there, whatever the viewpoint
(specification 16): each triangle's corners keep the colours the file gives
them, as the bytes it stores them in, and they are blended across it as it is
seen in depth - perspective-correct, as the corners' values would be - with no
light, no shade and no tone mapping on top ('raster_scene.draw_unlit'). The
solvers cut their triangles at every stop of their ramp before they colour them
('cae_support.split_at_levels'), so blending the corners is the ramp's colour of
the blended value, and not an average of two colours. The edges of the picture
are smoothed by drawing it 'antialias' times larger each way and averaging
down, which leaves every pixel inside a face exactly its colour.

The camera is the shaded picture's ('render_raster.Shaded'): the 3D view's own
viewpoint unless 'viewport_origin', 'viewport_up' or 'turn' say otherwise, in
perspective, framed on the sphere around the model. A cross-section is cut by
PartCAD before this is handed the model ('partcad.cae.client_model_async'),
through the volume where the result keeps one.
"""

import json
import math
import os
import shutil
import sys

import numpy as np

sys.path.append(os.path.dirname(__file__))
import cae_result
import cae_section
import draw_bound
import legend
import raster_scene
import render_raster
import wrapper_common

# What this implementation reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that.
CACHE_VERSION = 3

# What a picture of a result is drawn on when nothing says: white, as a report's page.
DEFAULT_BACKGROUND = "#FFFFFF"

# How much of a picture the legend takes: a column on the right of a picture
# wider than it is tall, a band along the bottom of one that is not.
COLUMN_SHARE = 0.34
BAND_SHARE = 0.34

# The ramp PartCAD's result writer colours a field with, low to high
# ('cae_support._RAMP', which the solver packages carry a copy of): the colour
# bar of a result that says it was drawn on PartCAD's scale ('cae_support.FIELD_KEY').
RAMP = (
    (0.23, 0.30, 0.75),
    (0.30, 0.65, 0.90),
    (0.45, 0.85, 0.55),
    (0.98, 0.85, 0.25),
    (0.90, 0.35, 0.15),
)

FORMATS = ("png", "jpeg", "glb", "video")

# A video of a result when the file type says nothing: its frame, its rate and
# its length; and how many times a second a mode swings in it.
VIDEO_SIZE = (1280, 720)
VIDEO_FPS = 25.0
VIDEO_SECONDS = 4.0
SWINGS_PER_SECOND = 1.0
# How far a mode's shape is drawn moved when '--deformation' does not say: its
# largest displacement this share of the size of the part. A mode's amplitude is
# arbitrary - the solver scales it as it likes - so the factor is chosen to show
# the shape, and the legend says which it was.
MODE_SHARE = 0.1
# The frame rate and length a video may be asked for.
MAX_VIDEO_FPS = 120.0
MAX_VIDEO_SECONDS = 600.0


class OptionError(ValueError):
    """The picture cannot be made as the request asks."""


def read_model(content, extension):
    """The coloured surface of a result: '(points, corners, colours)'.

    'points' (n, 3) in the part's frame - millimetres, Z up, glTF's metres and Y
    up turned back - 'corners' (m, 3) indices, three per triangle, and
    'colours' (n, 3) the sRGB bytes of each point as the file gives them: its
    'COLOR_0', or the base colour of its material where it has none. Every mesh
    the scene draws is read, placed where its nodes put it. Read from the
    file's bytes as arrays, never a number at a time, and held to the drawing's
    memory bound as it is ('draw_bound').
    """
    document, buffers = cae_section.load(content, extension, cutting=False)
    meshes = document.get("meshes") or []
    materials = document.get("materials") or []
    all_points, all_corners, all_colours = [], [], []
    offset = 0
    for mesh_index, matrix in cae_section._instances(document):  # pylint: disable=protected-access
        for primitive in meshes[mesh_index].get("primitives") or []:
            mode = int(primitive.get("mode", 4))
            if mode not in (4, 5, 6):
                continue
            attributes = primitive.get("attributes") or {}
            if "POSITION" not in attributes:
                continue
            values, width = cae_section.read_accessor(document, buffers, attributes["POSITION"])
            raw = _array(values).reshape(-1, width)[:, :3].astype(np.float64)
            # The node's matrix, column-major as glTF writes it, as rows.
            placement = np.asarray(matrix, dtype=np.float64).reshape(4, 4).T
            placed = raw @ placement[:3, :3].T + placement[:3, 3]
            del raw
            # Back into the part's frame: glTF's (x, y, z) is the part's (x, z, -y).
            points = np.stack([placed[:, 0], -placed[:, 2], placed[:, 1]], axis=1) * 1000.0
            del placed
            if "COLOR_0" in attributes:
                values, width = cae_section.read_accessor(document, buffers, attributes["COLOR_0"])
                colours = _array(values).reshape(-1, width)[:, :3].astype(np.float64)
                colours = np.clip(np.rint(colours * 255.0), 0, 255).astype(np.uint8)
                if len(colours) != len(points):
                    raise OptionError("the result's model gives %d colours for %d points" % (len(colours), len(points)))
            else:
                factor = (1.0, 1.0, 1.0)
                material = primitive.get("material")
                if material is not None and 0 <= int(material) < len(materials):
                    stated = (materials[int(material)].get("pbrMetallicRoughness") or {}).get("baseColorFactor")
                    if stated:
                        factor = tuple(float(c) for c in stated[:3])
                # A material's colour is in linear light, as glTF says.
                srgb = raster_scene.linear_to_srgb(np.asarray(factor, dtype=np.float64))
                colours = np.repeat([np.clip(np.rint(srgb * 255.0), 0, 255).astype(np.uint8)], len(points), axis=0)
            if primitive.get("indices") is not None:
                values, _width = cae_section.read_accessor(document, buffers, primitive["indices"], indices=True)
                order = _array(values)
                del values
            else:
                order = np.arange(len(points), dtype=np.int64)
            triangles = triangle_rows(order, mode)
            del order
            if not len(triangles):
                continue
            if triangles.min() < 0 or triangles.max() >= len(points):
                raise OptionError("a triangle of the result's model names a point it does not have")
            all_points.append(points)
            all_colours.append(colours)
            all_corners.append(triangles + offset if offset else triangles)
            offset += len(points)
            draw_bound.memory(what="reading the model of this result")
    if not all_corners:
        raise OptionError("The result has no surface to draw")
    if len(all_corners) == 1:
        # One mesh, as a result is: its arrays as they are, not copied into one.
        return all_points[0], _indices(all_corners[0], offset), all_colours[0]
    return np.concatenate(all_points), _indices(np.concatenate(all_corners), offset), np.concatenate(all_colours)


def _indices(corners, count):
    """'corners' as indices of 'count' points: 32-bit where they fit, which is every result PartCAD draws."""
    return corners.astype(np.int32 if count < (1 << 31) else np.int64, copy=False)


def _array(values):
    """An 'array' of numbers read from a glTF ('cae_section.read_accessor') as a NumPy view of its bytes."""
    return np.frombuffer(values, dtype=np.dtype(values.typecode))


def triangle_rows(order, mode):
    """A primitive's triangles from its indices, as (m, 3) rows: a list (4), a strip (5) or a fan (6), in their turn.

    What 'cae_section._triangles' makes of them, as arrays.
    """
    count = len(order)
    if count < 3:
        return np.zeros((0, 3), dtype=np.int64)
    if mode == 4:
        return order[: count - count % 3].reshape(-1, 3)
    if mode == 5:
        k = np.arange(count - 2)
        odd = (k % 2).astype(bool)
        return np.stack([np.where(odd, order[k + 1], order[k]), np.where(odd, order[k], order[k + 1]), order[k + 2]], 1)
    k = np.arange(1, count - 1)
    return np.stack([np.full(len(k), order[0]), order[k], order[k + 1]], axis=1)


def ramp_bytes():
    """'RAMP' as sRGB bytes, low to high: what the colour bar is drawn in."""
    return [[int(round(c * 255)) for c in stop] for stop in RAMP]


# What a coloured model says of its scale besides its two ends ('cae_result.coloured').
SCALE_KEYS = ("field", "quantity", "unit", "range", "limit", "step", "deformation")


def scale_of(content, extension):
    """What the result says of its colours: '{"ramp": [...], "low", "high", ...}', or None where it says nothing.

    A model PartCAD coloured from a result's values says, besides the range it
    was coloured over on PartCAD's ramp, the field, its quantity and unit, how
    the range was chosen, the limit and the step ('SCALE_KEYS'). A model a
    solver coloured itself (stage 4) says the range alone: what its numbers are
    of, and in which unit, it does not, so they are not printed - see
    'legend_scale'.
    """
    if extension not in ("glb", "gltf"):
        return None
    try:
        document, _buffers = cae_section.load(content, extension, cutting=False)
    except cae_section.CutError:
        return None
    said = cae_section.extras_of(document).get("field")
    if not isinstance(said, dict):
        return None
    scale = {
        "ramp": ramp_bytes(),
        "low": said.get("low"),
        "high": said.get("high"),
    }
    for key in SCALE_KEYS:
        if said.get(key) is not None:
            scale[key] = said[key]
    return scale


def _named(scale, request):
    """'(quantity, unit)' of a scale: what the model says, else what the request does; Nones where neither."""
    stated = request.get("scale") or {}
    quantity = (scale or {}).get("quantity") or stated.get("quantity")
    unit = (scale or {}).get("unit") or stated.get("unit")
    return (quantity, unit) if isinstance(quantity, str) and isinstance(unit, str) else (None, None)


def amount(value, unit):
    """'120 MPa': a number to three figures, with no exponent a person would not write ('cae_result.figures'), and its
    unit unless it is a ratio ('1')."""
    text = cae_result.figures(value)
    return text if unit in ("1", "") else "%s %s" % (text, unit)


def legend_scale(scale, request):
    """The labels at the colour bar's two ends, or None: only for a scale whose quantity and unit are said."""
    quantity, unit = _named(scale, request)
    if not scale or not quantity or unit is None:
        return None
    low, high = scale.get("low"), scale.get("high")
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (low, high)):
        return None
    return (amount(low, unit), amount(high, unit))


def limit_mark(scale, request):
    """'(mark, row)': where on the bar the limit of the field drawn is (nought to one), and the note saying so.

    The mark is None where the limit is off the bar - past either end - or in
    another unit, and the note then says that instead; both are None for a
    scale with no limit, or with no numbers to place one among.
    """
    limit = (scale or {}).get("limit")
    if not isinstance(limit, dict) or legend_scale(scale, request) is None:
        return None, None
    threshold = limit.get("threshold")
    if not isinstance(threshold, (int, float)) or not math.isfinite(threshold):
        return None, None
    _quantity, unit = _named(scale, request)
    name = str(limit.get("name") or "limit")
    said = limit.get("unit")
    if said and said != unit:
        return None, {"text": "Its %s is in %s, not in the bar's %s: not marked" % (name, said, unit), "role": "note"}
    low, high = float(scale["low"]), float(scale["high"])
    value = amount(float(threshold), unit)
    if high > low and low <= threshold <= high:
        return (threshold - low) / (high - low), {
            "text": "Marked on the bar: its %s, %s" % (name, value),
            "role": "note",
        }
    where = "above" if threshold > high else "below"
    return None, {"text": "Its %s, %s, is %s the bar" % (name, value, where), "role": "note"}


def scale_rows(scale, request, chosen_factor=False):
    """The rows the legend says of the scale above its bar: what is coloured, the step or mode, the deformation.

    'Colour: von Mises stress (MPa), from nought to its yield strength';
    'Mode 3, 412 Hz'; 'Deformed x50: displacements drawn 50 times their size'.
    'chosen_factor' says the factor was chosen to show a mode's shape, which
    the row says too.
    """
    rows = []
    if not scale:
        return rows
    quantity, unit = _named(scale, request)
    if quantity:
        how = scale.get("range")
        limit = scale.get("limit") if isinstance(scale.get("limit"), dict) else {}
        tail = ""
        if how == "allowable":
            tail = ", from nought to its %s" % (limit.get("name") or "limit")
        elif how == "given":
            tail = ", over the range asked"
        # As the result writes it: 'von Mises' keeps its small letter.
        shown = quantity
        rows.append(
            {
                "text": "Colour: %s%s%s" % (shown, "" if unit in ("1", "", None) else " (%s)" % unit, tail),
                "role": "line",
            }
        )
    step = scale.get("step")
    if isinstance(step, str) and step:
        rows.append({"text": step, "role": "line"})
    factor = scale.get("deformation")
    if isinstance(factor, (int, float)) and math.isfinite(factor):
        if chosen_factor:
            text = "Deformed x%s, chosen to show the mode's shape: its amplitude is arbitrary" % cae_result.figures(
                factor
            )
        else:
            text = "Deformed x%s: displacements drawn %s their size" % (
                cae_result.figures(factor),
                "at" if factor == 1 else "%s times" % cae_result.figures(factor),
            )
        rows.append({"text": text, "role": "line"})
    return rows


def layout(width, height, with_legend, credit=0):
    """Where the model and the legend go in a picture 'width' by 'height': two boxes (l, t, r, b), the legend's None without one.

    'credit' is how tall the credit line's corner is ('credit_corner'): the line
    has a place of its own at the bottom left, under the model in a picture with
    the legend in a column, and under the legend's band in one with it along the
    bottom - drawn over neither.
    """
    credit = int(credit or 0)
    if not with_legend:
        return (0, 0, width, height - credit), None
    if width >= height:
        split = int(round(width * (1.0 - COLUMN_SHARE)))
        return (0, 0, split, height - credit), (split, 0, width, height)
    split = int(round(height * (1.0 - BAND_SHARE)))
    return (0, 0, width, split), (0, split, width, height - credit)


def process(path, request):
    answer = _answer(path, request)
    if draw_bound.unbounded and isinstance(answer, dict):
        # Said once by the daemon, not with every picture (review N12).
        answer["unbounded"] = draw_bound.unbounded
    return answer


def _answer(path, request):
    try:
        return _process(path, request)
    except (OptionError, render_raster.OptionError) as e:
        return {"success": False, "exception": "The picture of the result cannot be made as asked: %s" % e}
    except (cae_section.CutError, cae_result.ResultError) as e:
        return {"success": False, "exception": "The result cannot be read: %s" % e}
    except draw_bound.Over as e:
        return {"success": False, "exception": str(e)}
    except MemoryError:
        return {"success": False, "exception": str(draw_bound.from_memory_error())}
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": wrapper_common.exception_to_str(e)}


def _process(path, request):
    # Drawn under what whoever asked lets a drawing hold and make ('draw_bound',
    # review K1), the address space bounded too (review N2): a picture or a
    # video of a result is a drawing of one, as its model is.
    draw_bound.configure(request.get("draw_limits"), address_limit=True)
    fmt = str(request.get("output_format") or "png").lower()
    if fmt not in FORMATS:
        raise OptionError("'output_format' is one of %s, not %r" % (", ".join(FORMATS), fmt))
    if fmt == "video":
        return _video(path, request)
    model = request.get("model")
    if not model or not os.path.isfile(model):
        raise OptionError("the result's model is not there to draw: %r" % (model,))
    extension = str(request.get("model_extension") or os.path.splitext(model)[1].lstrip(".")).lower()

    if fmt == "glb":
        # The coloured geometry itself, as PartCAD coloured it - or as the
        # solver did, for a result that holds no values.
        if extension != "glb":
            raise OptionError("the result is a '.%s', not a '.glb', so there is no 'glb' of it to write" % extension)
        shutil.copyfile(model, path)
        return {"success": True, "exception": None, "files": []}

    draw_bound.memory(os.path.getsize(model), "reading the model of this result")
    with open(model, "rb") as f:
        content = f.read()
    scale = scale_of(content, extension)
    points, corners, colours = read_model(content, extension)
    # The file is let go as soon as its arrays are read: a large model is held once.
    del content
    width, height = render_raster.size_of(request, (1280, 960))
    composer = Composer(request, width, height, scale)
    mesh = raster_scene.ColouredMesh(points, corners, colours)
    del points, corners, colours
    shaded, camera, view_w, view_h = composer.camera(mesh.sphere)
    view = _unlit(mesh, camera, raster_scene.rotation(shaded.turn), view_w, view_h, composer, shaded)
    drawn = legend.Drawn()
    image = composer.compose(view, drawn=drawn)
    options = {}
    pil_format = "PNG"
    if fmt == "jpeg":
        pil_format = "JPEG"
        options = {"quality": int(render_raster.number(request, "quality", 85, low=1, high=100, integer=True))}
    image.save(path, format=pil_format, **options)

    result = {"success": True, "exception": None, "files": [], "drawn": drawn.as_list()}
    if composer.notes:
        result["notes"] = list(composer.notes)
    result["viewport"] = shaded.viewport()
    return result


class Composer:
    """A picture of a result laid out once - the model's box, the legend fitted beside it, the credit line - for every frame.

    A picture has one frame and a video many, and every frame of a video is laid
    out alike: the legend is fitted once ('plan_legend'), to the frame whose rows
    are the longest, so that nothing moves from frame to frame but the model
    and the step it is of.
    """

    def __init__(self, request, width, height, scale, chosen_factor=False):
        self.request = request
        self.width, self.height = width, height
        self.background = tuple(
            int(c) for c in render_raster.rgb_of({"background": request.get("background") or DEFAULT_BACKGROUND})
        )
        self.credit = wrapper_common.credit_wanted(request)
        self.corner = wrapper_common.credit_corner(width, height) if self.credit else None
        corner_h = self.corner[1] if self.corner else 0
        self.notes = []
        left_out = wrapper_common.credit_left_out(width, height) if self.credit else None
        if left_out:
            self.notes.append(left_out)
        with_legend = wrapper_common_flag(request.get("legend"), True)
        self.model_box, self.legend_box = layout(width, height, with_legend, corner_h)
        self.plan = None
        self.step_text = (scale or {}).get("step")
        if self.legend_box is not None:
            plan = plan_legend(self.legend_box, request, scale, width, height, chosen_factor)
            if plan["cap"] is None:
                # Not even its verdict fits at a size that is read: no legend,
                # said once, and the model on the whole picture.
                self.notes.append(
                    "the legend is left out of a picture %d by %d pixels: it has no room for even its verdict at a "
                    "readable size" % (width, height)
                )
                self.model_box, self.legend_box = layout(width, height, False, corner_h)
            else:
                self.plan = plan
                self.notes += [note for note in (plan["left_out"], plan["missing"]) if note]

    def camera(self, sphere):
        """'(shaded, camera, width, height)': the picture's camera, framed on 'sphere', and the size of the model's box."""
        view_w = self.model_box[2] - self.model_box[0]
        view_h = self.model_box[3] - self.model_box[1]
        picture = dict(self.request)
        picture["background"] = "#%02X%02X%02X" % self.background
        shaded = render_raster.Shaded(picture, view_w, view_h)
        return shaded, shaded.camera_for(sphere), view_w, view_h

    def compose(self, view, step=None, drawn=None):
        """The whole picture around 'view' (the model drawn, as an array): a Pillow image. 'step' is the frame's own."""
        from PIL import Image

        drawn = drawn if drawn is not None else legend.Drawn()
        image = Image.new("RGB", (self.width, self.height), self.background)
        image.paste(Image.fromarray(view, "RGB"), (self.model_box[0], self.model_box[1]))
        drawn.region("model", self.model_box)
        if self.plan is not None:
            plan = self.plan
            if step is not None and self.step_text and step != self.step_text:
                plan = dict(
                    plan,
                    rows=[dict(row, text=step) if row.get("text") == self.step_text else row for row in plan["rows"]],
                )
            _draw_legend(image, self.legend_box, plan, self.background, drawn)
        if self.credit:
            wrapper_common.draw_credit_image(image, self.background)
            if self.corner:
                drawn.region("credit", (0, self.height - self.corner[1], self.corner[0], self.height))
        return image


def _unlit(mesh, camera, turn, width, height, composer, shaded):
    """'raster_scene.draw_unlit' under the overdraw bound ('draw_bound'): past it, the sentence naming the setting."""
    try:
        return raster_scene.draw_unlit(
            mesh,
            camera,
            turn,
            width,
            height,
            composer.background,
            shaded.antialias,
            max_overdraw=draw_bound.limits["overdraw"],
        )
    except raster_scene.OverDrawn as e:
        raise draw_bound.overdrawn(e.layers) from None


def _video(path, request):
    """A video of a result, drawn from its values frame by frame: a mode swinging, a transient's steps, or a turn.

    Which of the three is the result's to say (4.1): a step that is a mode
    swings - its shape moved by the deformation times a sine, its field that
    sine's size - a field of more than one step plays them in order when no
    '--step' picks one, and one step turns about the vertical, once in the
    video. The camera is framed once, on everything the video shows, and the
    colours are on one scale throughout: of the whole swing, or of every step.
    """
    import video_encode

    container = request.get("container_format")
    if container not in video_encode.CONTAINERS:
        raise OptionError(
            "'container_format' is one of %s, not %r" % (", ".join(sorted(video_encode.CONTAINERS)), container)
        )
    source = request.get("result")
    if not source or not os.path.isfile(source):
        raise OptionError("the result is not there to draw: %r" % (source,))
    most = request.get("max_bytes")
    most = most if isinstance(most, int) and not isinstance(most, bool) and most > 0 else None
    # Read from the file as its arrays are asked for (review N2).
    loaded = cae_result.load_file(source, max_bytes=most, drawn=True)
    width, height = render_raster.size_of(request, VIDEO_SIZE)
    # A video's frame is two pixels at a time each way: its colour is halved.
    width, height = width - width % 2, height - height % 2
    fps = float(render_raster.number(request, "fps", VIDEO_FPS, low=1.0, high=MAX_VIDEO_FPS))
    seconds = float(render_raster.number(request, "duration", VIDEO_SECONDS, low=1.0 / fps, high=MAX_VIDEO_SECONDS))
    count = max(1, int(round(fps * seconds)))
    # What the video shows, worked out once, by the drawing process that
    # composed the legend from it ('cae_result.video_plan'), and handed here;
    # worked out here only where it was not (review N4).
    plan = _plan_handed(request) or cae_result.video_plan(
        loaded, request.get("field"), request.get("step"), request.get("range")
    )
    field, step, span, motion = plan["field"], plan["step"], plan["span"], plan["motion"]
    notes = []
    deformation = request.get("deformation")
    chosen_factor = False
    if motion == "oscillate" and deformation is None:
        deformation = mode_factor(loaded, step)
        chosen_factor = deformation is not None
        if deformation is None:
            notes.append(
                "this mode holds no displacement in a length unit, so it swings in its colours alone, not in its shape"
            )
    frames = video_frames(motion, step, loaded.step_numbers(field), fps, count)
    relabel = plan["scale"]["range"]
    # What the video costs, from the result's own counts, before anything is
    # coloured (review N4): a surface coloured once for a turn, once a step for
    # a transient, once a frame for a swing.
    colourings = len({key for key in frames}) if motion != "turn" else 1
    draw_bound.work_of_video(len(frames), len(loaded.triangles) // 3, width, height, colourings)
    made = {}

    def surface(each, phase):
        # The surface of the frame before, kept: a turn colours its one
        # surface once, and a transient each step once, however many frames
        # show it (review N4).
        key = (each, phase)
        if key not in made:
            made.clear()
            coloured, scale = cae_result.coloured(loaded, field, each, span, deformation, phase=phase, surface=True)
            # A transient's range is of every step, which it says as 'auto' ('video_plan').
            scale["range"] = relabel
            made[key] = (coloured, scale)
        return made[key]

    (first_points, first_triangles, _colours), scale = surface(*frames[0])
    # Its work again, now its surface is cut at the scale's stops, said for the
    # window the drawing is waited for in and the line that opens it.
    work = draw_bound.work_of_video(len(frames), len(first_triangles), width, height, colourings)
    told = _progress(request.get("progress"), 0, len(frames), len(first_triangles), work)
    for problem in scale.get("problems") or ():
        notes.append(problem)
    # The legend is fitted to the longest of the rows a frame says.
    longest = max((cae_result.describe_step(loaded, each) or "" for each, _phase in frames), key=len)
    planned = dict(scale, ramp=ramp_bytes(), step=longest or scale.get("step"))
    composer = Composer(request, width, height, planned, chosen_factor)
    centre, sphere = extent(loaded, frames, deformation)
    shaded, camera, view_w, view_h = composer.camera(sphere)
    start = tuple(float(a) for a in shaded.turn)

    def drawn():
        mesh, shown = None, None
        for index, (each, phase) in enumerate(frames):
            surfaced = surface(each, phase)
            (points, triangles, colours), said = surfaced
            if shown is not surfaced:
                # A mesh made once for each surface: a turn draws one mesh from
                # every side, and only its camera moves.
                mesh = raster_scene.ColouredMesh(
                    np.asarray(points, dtype=np.float64) * 1000.0,
                    np.asarray(triangles),
                    np.asarray(colours)[:, :3],
                )
                # Every frame about one middle: the part does not jump as it moves.
                mesh.points = mesh.points + mesh.center - centre
                mesh.center = centre
                shown = surfaced
            turn = start
            if motion == "turn":
                turn = (start[0], start[1], start[2] + 360.0 * index / count)
            view = _unlit(mesh, camera, raster_scene.rotation(turn), view_w, view_h, composer, shaded)
            told.frame(index + 1)
            yield np.asarray(composer.compose(view, step=said.get("step")), dtype=np.uint8)

    directory = os.path.dirname(os.path.abspath(path))
    target = os.path.join(directory, ".%s.partial" % os.path.basename(path))
    pipeline = video_encode.pipeline(
        target,
        container,
        width,
        height,
        fps,
        preset=request.get("preset") or video_encode.DEFAULT_PRESET,
        quality=video_encode.quality_of(request.get("quality")),
    )
    try:
        _before, written = pipeline.run(drawn())
        os.replace(target, path)
    finally:
        if os.path.exists(target):
            os.remove(target)
    result = {"success": True, "exception": None, "files": []}
    result["video"] = {
        "width": width,
        "height": height,
        "fps": fps,
        "frames": written,
        "seconds": written / fps,
        "encoder": pipeline.backend,
        "motion": motion,
        "field": field,
        "step": step,
    }
    notes = composer.notes + notes
    if notes:
        result["notes"] = list(dict.fromkeys(notes))
    return result


# How a video of a field moves: the reader's, which plans the video ('cae_result.video_plan').
motion_of = cae_result.motion_of


def _plan_handed(request):
    """The plan of the video the drawing process worked out and wrote ('result_prepare.py', 'plan'), or None.

    Handed as a file beside the result: the whole plan, so that its scale over
    every step of a transient is read once for a video, not again here.
    """
    path = request.get("plan")
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            plan = json.load(f)
    except (OSError, ValueError):
        return None
    wanted = ("field", "step", "span", "motion", "scale")
    if not isinstance(plan, dict) or any(key not in plan for key in wanted) or not isinstance(plan["scale"], dict):
        return None
    if isinstance(plan["span"], list):
        plan["span"] = tuple(plan["span"])
    return plan


class _Progress:
    """How far a video has got, written where the daemon looks while it waits (review N4): a file it reads, or nothing.

    Written whole and put in place, at most once a second, so that what is
    read is always one answer: '{"done", "of", "triangles", "work"}'.
    """

    def __init__(self, path, of, triangles, work):
        self.path, self.of, self.triangles, self.work = path, of, triangles, work
        self.said = 0.0

    def frame(self, done):
        import time

        now = time.monotonic()
        if self.path and (now - self.said >= 1.0 or done == self.of):
            self.said = now
            self._write(done)

    def _write(self, done):
        temporary = self.path + ".partial"
        try:
            with open(temporary, "w", encoding="utf-8") as f:
                json.dump({"done": done, "of": self.of, "triangles": self.triangles, "work": self.work}, f)
            os.replace(temporary, self.path)
        except OSError:
            # Nobody to tell: the video is drawn all the same.
            self.path = None


def _progress(path, done, of, triangles, work):
    """A '_Progress' of a video of 'of' frames of 'triangles' triangles, its start written at once."""
    told = _Progress(path, of, triangles, work)
    if path:
        told._write(done)  # pylint: disable=protected-access
    return told


def video_frames(motion, step, steps, fps, count):
    """'(step, phase)' of each of a video's 'count' frames at 'fps' (4.1).

    A mode swings SWINGS_PER_SECOND times a second - its phase, in radians,
    going round once a swing; a transient plays its 'steps' in order, first to
    last, each for as many frames as it takes for all of them to fill the
    video; and one step turns, the same step in every frame (the turn is the
    camera's). No phase but a swing's.
    """
    if motion == "oscillate":
        return [(step, 2.0 * math.pi * SWINGS_PER_SECOND * k / fps) for k in range(count)]
    if motion == "steps":
        return [(steps[min(len(steps) - 1, k * len(steps) // count)], None) for k in range(count)]
    return [(step, None)] * count


def mode_factor(loaded, step):
    """The factor a mode's displacement is drawn at for its largest to be 'MODE_SHARE' of the part's size; None without one."""
    moved = cae_result.displacement_of(loaded, step)
    if moved is None:
        return None
    vectors, metres = moved
    shift = np.asarray(vectors["steps"][step], dtype=np.float64).reshape(-1, 3) * metres
    largest = float(np.max(np.linalg.norm(shift, axis=1))) if len(shift) else 0.0
    points = np.asarray(loaded.points, dtype=np.float64).reshape(-1, 3)
    size = float(np.linalg.norm(points.max(axis=0) - points.min(axis=0))) if len(points) else 0.0
    if not (largest > 0 and size > 0 and math.isfinite(largest)):
        return None
    factor = MODE_SHARE * size / largest
    # Said in the legend: two figures are what a reader takes in.
    figures = 10 ** (math.floor(math.log10(factor)) - 1)
    return round(factor / figures) * figures


def extent(loaded, frames, deformation):
    """'(centre, sphere)' of everything a video shows, in the part's frame and millimetres: where the camera is framed.

    A swing's extremes are its two ends, at a sine of one either way, and a
    transient's every step it plays; the surface is moved as each frame moves
    it, so that no frame leaves the picture.
    """
    base = np.asarray(loaded.points, dtype=np.float64).reshape(-1, 3)
    lows, highs = [base.min(axis=0)], [base.max(axis=0)]
    if deformation:
        for each in sorted({each for each, _phase in frames}):
            moved = cae_result.displacement_of(loaded, each)
            if moved is None:
                continue
            vectors, metres = moved
            shift = np.asarray(vectors["steps"][each], dtype=np.float64).reshape(-1, 3) * metres * float(deformation)
            swings = (1.0, -1.0) if any(phase is not None for _each, phase in frames) else (1.0,)
            for swing in swings:
                placed = base + swing * shift
                lows.append(placed.min(axis=0))
                highs.append(placed.max(axis=0))
    low, high = np.min(lows, axis=0), np.max(highs, axis=0)
    middle = (low + high) / 2.0
    # The glTF's (x, y, z) is the part's (x, -z, y); millimetres, as 'read_model' reads.
    centre = np.array([middle[0], -middle[2], middle[1]]) * 1000.0
    sphere = float(np.linalg.norm(high - low)) / 2.0 * 1000.0 or 1.0
    return centre, sphere


def wrapper_common_flag(value, default):
    """A flag of the request: 'value' read as the protocol reads one, 'default' where it is not said."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "no", "off", "0", "")
    return bool(value)


# How tall the colour bar is drawn, and the space above it, in cap heights; and
# with the numbers under its ends.
BAR_HEIGHT = 1.2 + 1.6 + 0.4
BAR_WITH_LABELS = BAR_HEIGHT + legend.LEADING + 0.4


def plan_legend(box, request, scale, width, height, chosen_factor=False):
    """What of the legend fits 'box', and at what size: '{"cap", "rows", "bar", "labels", "left_out", "missing"}'.

    The rows PartCAD composed ('legend_rows'), the note on the scale, and the
    colour bar, each drawn whole or left out: as large as they all fit, down to
    the smallest size that is read ('legend.FLOOR_CAP'), and below that without
    the least of them - the note first, the verdict last ('legend.fit'). 'cap'
    is None where not even the verdict fits; what is left out is said once
    ('left_out').
    """
    left, top, right, bottom = box
    rows = [row for row in request.get("legend_rows") or [] if isinstance(row, dict) and row.get("text")]
    labels = legend_scale(scale, request) if scale is not None else None
    mark, mark_row = limit_mark(scale, request) if scale is not None else (None, None)
    if scale is None:
        # No bar at all: which colour stands for what is the solver's own.
        rows = rows + [{"text": NO_SCALE, "role": "note"}]
    elif labels is None:
        rows = rows + [{"text": UNNAMED_SCALE, "role": "note"}]
    else:
        rows = rows + scale_rows(scale, request, chosen_factor) + ([mark_row] if mark_row else [])
    items = rows + ([{"role": "bar"}] if scale is not None else [])

    def height_of(kept, cap):
        pad = round(cap * 1.5)
        inner = right - left - 2 * pad
        if inner <= 0:
            return float("inf")
        text = [item for item in kept if item.get("role") != "bar"]
        bar = any(item.get("role") == "bar" for item in kept)
        extra = cap * (BAR_WITH_LABELS if labels else BAR_HEIGHT) if bar else 0.0
        return 2 * pad + legend.rows_height(text, cap, inner) + extra

    cap, kept, left_out = legend.fit(items, height_of, bottom - top, legend.cap_for(width, height))
    text = [item for item in kept if item.get("role") != "bar"]
    return {
        "cap": cap,
        "rows": text,
        "bar": any(item.get("role") == "bar" for item in kept),
        "ramp": scale["ramp"] if scale is not None else None,
        "labels": labels,
        "mark": mark,
        "left_out": legend.left_out_note("legend", left_out, width, height) if cap is not None else None,
        "missing": legend.missing_note(text),
    }


def _draw_legend(image, box, plan, background, drawn):
    """The legend as 'plan_legend' fitted it, and the colour bar under it, inside 'box': every row drawn whole."""
    left, top, right, bottom = box
    drawn.region("legend", box)
    cap = plan["cap"]
    pad = int(round(cap * 1.5))
    inner = (left + pad, top + pad, right - pad, bottom - pad)
    y = legend.draw_rows(image, plan["rows"], inner, cap, background, drawn)
    if not plan["bar"]:
        return
    bar_top = int(round(y + cap * 1.2))
    bar_bottom = int(round(bar_top + cap * 1.6))
    legend.colour_bar(
        image,
        (inner[0], bar_top, inner[2], bar_bottom),
        plan["ramp"],
        drawn,
        labels=plan["labels"],
        cap=cap,
        background=background,
        mark=plan.get("mark"),
    )


# What the legend says of the scale where it can print no numbers at the ends of
# the bar: a result coloured on PartCAD's ramp that does not say what of, or in
# which unit - and one that does not say what its colours stand for at all.
UNNAMED_SCALE = "Colour scale: low to high, over the range the result was coloured on; it names no quantity or unit"
NO_SCALE = "Colours: the solver's own; the result does not say what they stand for"
