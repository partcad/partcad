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
  * 'glb' is the coloured model itself, as the solver wrote it: no legend, and no
    credit line, which a 3D file never carries.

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

import math
import os
import shutil
import sys

import numpy as np

sys.path.append(os.path.dirname(__file__))
import cae_section
import legend
import raster_scene
import render_raster
import wrapper_common

# What this implementation reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that.
CACHE_VERSION = 2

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

FORMATS = ("png", "jpeg", "glb")


class OptionError(ValueError):
    """The picture cannot be made as the request asks."""


def read_model(content, extension):
    """The coloured surface of a result: '(points, corners, colours)'.

    'points' (n, 3) in the part's frame - millimetres, Z up, glTF's metres and Y
    up turned back - 'corners' (m, 3) indices, three per triangle, and
    'colours' (n, 3) the sRGB bytes of each point as the file gives them: its
    'COLOR_0', or the base colour of its material where it has none. Every mesh
    the scene draws is read, placed where its nodes put it.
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
            raw = np.asarray(values, dtype=np.float64).reshape(-1, width)[:, :3]
            placed = np.array([cae_section._place(matrix, p) for p in raw])  # pylint: disable=protected-access
            # Back into the part's frame: glTF's (x, y, z) is the part's (x, z, -y).
            points = np.stack([placed[:, 0], -placed[:, 2], placed[:, 1]], axis=1) * 1000.0
            if "COLOR_0" in attributes:
                values, width = cae_section.read_accessor(document, buffers, attributes["COLOR_0"])
                colours = np.asarray(values, dtype=np.float64).reshape(-1, width)[:, :3]
                colours = np.clip(np.rint(colours * 255.0), 0, 255).astype(np.uint8)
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
                order = [int(v) for v in cae_section.read_accessor(document, buffers, primitive["indices"])[0]]
            else:
                order = list(range(len(points)))
            triangles = cae_section._triangles(order, mode)  # pylint: disable=protected-access
            if not triangles:
                continue
            all_points.append(points)
            all_colours.append(colours)
            all_corners.append(np.asarray(triangles, dtype=np.int64) + offset)
            offset += len(points)
    if not all_corners:
        raise OptionError("The result has no surface to draw")
    return np.concatenate(all_points), np.concatenate(all_corners), np.concatenate(all_colours)


def scale_of(content, extension):
    """What the result says of its colours: '{"ramp": [...], "low", "high"}', or None where it says nothing.

    A result PartCAD's writer drew ('cae_support.write_glb', or a solver's copy
    of it) says the range it was coloured over, on PartCAD's ramp. What the
    numbers are of, and in which unit, it does not say - a field and its unit are
    the result record's (stage 6) - so they are not printed: see 'legend_scale'.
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
    return {
        "ramp": [[int(round(c * 255)) for c in stop] for stop in RAMP],
        "low": said.get("low"),
        "high": said.get("high"),
    }


def legend_scale(scale, request):
    """The labels at the colour bar's two ends, or None: only for a scale whose quantity and unit are said."""
    stated = request.get("scale") or {}
    if not scale or not stated.get("unit") or not stated.get("quantity"):
        return None
    low, high = scale.get("low"), scale.get("high")
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (low, high)):
        return None
    unit = stated["unit"]
    return ("%.3g %s" % (low, unit), "%.3g %s" % (high, unit))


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
    try:
        return _process(path, request)
    except (OptionError, render_raster.OptionError) as e:
        return {"success": False, "exception": "The picture of the result cannot be made as asked: %s" % e}
    except cae_section.CutError as e:
        return {"success": False, "exception": "The result cannot be read: %s" % e}
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": wrapper_common.exception_to_str(e)}


def _process(path, request):
    fmt = str(request.get("output_format") or "png").lower()
    if fmt not in FORMATS:
        raise OptionError("'output_format' is one of %s, not %r" % (", ".join(FORMATS), fmt))
    model = request.get("model")
    if not model or not os.path.isfile(model):
        raise OptionError("the result's model is not there to draw: %r" % (model,))
    extension = str(request.get("model_extension") or os.path.splitext(model)[1].lstrip(".")).lower()

    if fmt == "glb":
        # The coloured geometry itself: what the solver wrote, as it wrote it.
        if extension != "glb":
            raise OptionError("the result is a '.%s', not a '.glb', so there is no 'glb' of it to write" % extension)
        shutil.copyfile(model, path)
        return {"success": True, "exception": None, "files": []}

    from PIL import Image

    with open(model, "rb") as f:
        content = f.read()
    points, corners, colours = read_model(content, extension)
    width, height = render_raster.size_of(request, (1280, 960))
    with_legend = wrapper_common_flag(request.get("legend"), True)
    background = render_raster.rgb_of({"background": request.get("background") or DEFAULT_BACKGROUND})
    credit = wrapper_common.credit_wanted(request)
    corner = wrapper_common.credit_corner(width, height) if credit else None
    corner_h = corner[1] if corner else 0
    notes = []
    model_box, legend_box = layout(width, height, with_legend, corner_h)
    scale = scale_of(content, extension)
    plan = None
    if legend_box is not None:
        plan = plan_legend(legend_box, request, scale, width, height)
        if plan["cap"] is None:
            # Not even its verdict fits at a size that is read: no legend, said
            # once, and the model on the whole picture.
            notes.append(
                "the legend is left out of a picture %d by %d pixels: it has no room for even its verdict at a "
                "readable size" % (width, height)
            )
            model_box, legend_box = layout(width, height, False, corner_h)
            plan = None
        else:
            notes += [note for note in (plan["left_out"], plan["missing"]) if note]
    view_w, view_h = model_box[2] - model_box[0], model_box[3] - model_box[1]

    picture = dict(request)
    picture["background"] = "#%02X%02X%02X" % tuple(background)
    shaded = render_raster.Shaded(picture, view_w, view_h)
    mesh = raster_scene.ColouredMesh(points, corners, colours)
    camera = shaded.camera_for(mesh.sphere)
    view = raster_scene.draw_unlit(
        mesh, camera, raster_scene.rotation(shaded.turn), view_w, view_h, tuple(background), shaded.antialias
    )
    image = Image.new("RGB", (width, height), tuple(int(c) for c in background))
    image.paste(Image.fromarray(view, "RGB"), (model_box[0], model_box[1]))

    drawn = legend.Drawn()
    drawn.region("model", model_box)
    if plan is not None:
        _draw_legend(image, legend_box, plan, background, drawn)

    if credit:
        wrapper_common.draw_credit_image(image, tuple(background))
        if corner:
            drawn.region("credit", (0, height - corner_h, corner[0], height))
    options = {}
    pil_format = "PNG"
    if fmt == "jpeg":
        pil_format = "JPEG"
        options = {"quality": int(render_raster.number(request, "quality", 85, low=1, high=100, integer=True))}
    image.save(path, format=pil_format, **options)

    result = {"success": True, "exception": None, "files": [], "drawn": drawn.as_list()}
    left_out = wrapper_common.credit_left_out(width, height) if credit else None
    if left_out:
        notes.insert(0, left_out)
    if notes:
        result["notes"] = notes
    result["viewport"] = shaded.viewport()
    return result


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


def plan_legend(box, request, scale, width, height):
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
    if scale is None:
        # No bar at all: which colour stands for what is the solver's own.
        rows = rows + [{"text": NO_SCALE, "role": "note"}]
    elif labels is None:
        rows = rows + [{"text": UNNAMED_SCALE, "role": "note"}]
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
    )


# What the legend says of the scale where it can print no numbers at the ends of
# the bar: a result coloured on PartCAD's ramp that does not say what of, or in
# which unit - and one that does not say what its colours stand for at all.
UNNAMED_SCALE = "Colour scale: low to high, over the range the result was coloured on; it names no quantity or unit"
NO_SCALE = "Colours: the solver's own; the result does not say what they stand for"
