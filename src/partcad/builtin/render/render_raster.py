#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Every raster picture PartCAD renders, in one of two styles: a PNG, a JPEG, and each frame of a video.

'style' picks how the picture is drawn:

  * 'lines' (what a PNG and a JPEG are unless told otherwise) - the projection's
    visible edges, the very drawing the SVG is: projected here through
    'render_svg.py' and rasterized by svglib and reportlab;
  * 'shaded' - the object lit and in perspective, as the Digital Thread's 3D view
    draws it: drawn by 'raster_scene.py' ('Shaded' below says with what), which is
    also what draws every frame of a video ('render_video.py'). So a frame of a
    video is a picture 'pc render -t png --style shaded' draws, given the same
    size, background and turn - the frame's turn being the video's 'turn' plus
    its 'speed' times the time.

PNG and JPEG differ only in what PIL is told to write at the very last step, so
both implementations draw here and pass their own PIL options in.

Keeping both on one code path is also what keeps the dependency list short:
rasterizing lines needs svglib, reportlab and rlPyCairo (see the
'pythonRequirements' of '//builtin/render'), and JPEG adds nothing to that.
reportlab already depends on Pillow, and both styles hand the finished image to
'PIL.Image.save()' with 'configPIL' as its keyword arguments -- so every JPEG
encoder option is reachable without a single extra package in the sandbox. The
shaded style adds none either: it is numpy, which build123d brings with it, and
OCP, which is what everything here projects with - and Pillow, to decode the
image a colour is drawn with, which a PNG and a JPEG have through reportlab and
a video declares for itself. svglib and reportlab are needed by the lines style
alone, so that a video, which draws shaded, needs neither in its sandbox.

This module is imported by its siblings rather than run on its own: it is not
declared as the 'path' of any file type.

'reproducible' reaches the projection through the request, which is handed to
'render_svg.process()' whole - so a raster asked for reproducibly is drawn from
the projection that is. It settles the picture and not the encoding: the bytes
below this point are svglib's, reportlab's and Pillow's, and a new release of
any of the three moves them by a few tens without moving the picture. That is
why the four raster projections under 'examples/feature_render/images' are on
the CI job's UNSTABLE list and the SVGs beside them are not. A shaded picture
has nothing to decide: it is the same pixels every time on one machine, and on
another only as the same as the tessellation OCCT makes there.
"""

import math
import os
import sys
import tempfile
from typing import Literal, TypeVar, Union, overload

sys.path.append(os.path.dirname(__file__))
import wrapper_common
import render_svg
import viewpoint

# What rasterizes the lines style. A video draws shaded, and its sandbox has
# neither of them: there they are None, and only a picture of lines - which no
# video draws - says so.
try:
    import svglib.svglib as svglib  # pyright: ignore[reportMissingImports]
    import reportlab.graphics.renderPM as renderPM  # pyright: ignore[reportMissingModuleSource]

    _LINES_MISSING = None
except ImportError as e:
    svglib = renderPM = None
    _LINES_MISSING = str(e)

# How a picture may be drawn; 'lines' unless the request says otherwise.
STYLES = ("lines", "shaded")
DEFAULT_STYLE = "lines"

DEFAULT_SIZE = 512

# The sizes 'size' may name. Where a picture or a video is posted decides its
# shape, so the names are mostly the places: the vertical 9:16 every short-video
# feed plays full screen, the 4:5 and 1:1 a photo feed shows in line, and the
# 16:9 of everything watched sideways. 1080 pixels across the narrow side, which
# is what those feeds play at; the broadcast names keep their own.
SIZES = {
    # 9:16, full screen on a phone: Instagram Reels and Stories, YouTube Shorts,
    # TikTok, Facebook Reels, Snapchat.
    "reels": (1080, 1920),
    "reel": (1080, 1920),
    "shorts": (1080, 1920),
    "tiktok": (1080, 1920),
    "story": (1080, 1920),
    "stories": (1080, 1920),
    "vertical": (1080, 1920),
    "9:16": (1080, 1920),
    "vertical-720p": (720, 1280),
    "vertical-4k": (2160, 3840),
    # 4:5, the tallest a photo feed shows in line: Instagram, Facebook, LinkedIn.
    "portrait": (1080, 1350),
    "4:5": (1080, 1350),
    # 2:3, Pinterest's pin.
    "pinterest": (1000, 1500),
    "2:3": (1000, 1500),
    # 1:1.
    "square": (1080, 1080),
    "1:1": (1080, 1080),
    # 16:9, watched sideways: YouTube, X, LinkedIn, a slide.
    "landscape": (1920, 1080),
    "youtube": (1920, 1080),
    "16:9": (1920, 1080),
    "480p": (854, 480),
    "hd": (1280, 720),
    "720p": (1280, 720),
    "fhd": (1920, 1080),
    "1080p": (1920, 1080),
    "qhd": (2560, 1440),
    "1440p": (2560, 1440),
    "4k": (3840, 2160),
    "uhd": (3840, 2160),
    "2160p": (3840, 2160),
    # 4:3 and the cinema's 21:9.
    "4:3": (1440, 1080),
    "21:9": (2560, 1080),
}

# The smallest and the largest side a shaded picture may have, in pixels: one
# smaller is not a picture of anything, and one larger is no screen's (and a
# video's encoders refuse it). The memory a picture is drawn in grows with it
# and with 'antialias' squared, which is the other reason for a bound.
MIN_SIDE = 16
MAX_SIDE = 7680

# What a raster render is drawn on top of when nothing else is asked for. The
# SVG has a transparent background and JPEG has no alpha channel at all, so
# some color has to be chosen; white matches what PNG has always produced.
DEFAULT_BACKGROUND = 0xFFFFFF

# The request key the look arrives under - what a scene states over what the
# machine's configuration says, '{"background": "#RRGGBB", "lighting":
# {"studio": 0.5, "ambient": "#RRGGBB", "lights": [...]}}', each key only where
# one of them says it: what a shaded picture is drawn on and lit by, where the
# file type's own 'background' and 'lighting' are left unset. Its twin is
# 'partcad.output.LOOK_KEY'. A drawing of lines does not read it: it is ink on
# paper, white unless its own 'background' says otherwise, and black lines on a
# scene's dark background would be no drawing at all.
LOOK_KEY = "look"

# The file type's own lighting, which stands over the look's field by field as
# its 'background' stands over the look's: what 'partcad.scene_look' says a
# scene's 'lighting:' is, resolved by PartCAD before it gets here.
LIGHTING_KEY = "lighting"


def scene_background(request):
    """The background the look a request carries says, '#RRGGBB', or None: see LOOK_KEY."""
    look = request.get(LOOK_KEY)
    return look.get("background") if isinstance(look, dict) else None


def lighting_of(request):
    """What a shaded picture is lit by: the file type's own 'lighting', over the look's, field by field.

    '{"studio": ..., "ambient": ..., "lights": [...]}' with only what either
    says; what neither says is PartCAD's own ('raster_scene.Lighting').
    """
    look = request.get(LOOK_KEY)
    below = look.get(LIGHTING_KEY) if isinstance(look, dict) else None
    own = request.get(LIGHTING_KEY)
    lighting = {}
    for layer in (below, own):
        if isinstance(layer, dict):
            lighting.update({key: value for key, value in layer.items() if value is not None})
    return lighting


def shaded_background(request, default=None):
    """What a shaded picture is drawn on: its own 'background', else the scene's, else 'default' (white unset)."""
    for value in (request.get("background"), scene_background(request), default):
        if value is not None:
            return value
    return None


# How much of a picture is left empty on each side of the object, as a fraction
# of the picture: 7.5% on each side, so that the object spans 85% of it. What a
# picture of a product is held to where pictures of products are published:
# Google Merchant Center asks for the product to take up 75% to 90% of the
# image, and Amazon for its main image to fill 85% or more of the frame. A
# picture of lines leaves it around the drawing, all round; a shaded one around
# the sphere about the object, on its narrower side - which is what keeps every
# turn of it, every frame of a video, inside the picture. 'margin' sets it.
DEFAULT_MARGIN = 0.075
MAX_MARGIN = 0.45

# How many samples each way a shaded pixel is the mean of: what smooths its
# edges, at the square of it in time and memory.
DEFAULT_ANTIALIAS = 2
MAX_ANTIALIAS = 4

# The side 'line_weight' is measured against: a line is 'line_weight' pixels
# wide in a picture this many pixels across its narrower side, and as much
# wider as a larger picture is - which is what the projection's lines do too,
# drawn 'line_weight' wide on a page 512 across and scaled with it.
LINE_WEIGHT_SIDE = 512.0


class OptionError(ValueError):
    """A field of the file type that cannot be made sense of."""


_Default = TypeVar("_Default")


@overload
def number(request, key, default: _Default, low=None, high=None, *, integer: Literal[True]) -> Union[int, _Default]: ...


@overload
def number(
    request, key, default: _Default, low=None, high=None, integer: Literal[False] = False
) -> Union[float, _Default]: ...


def number(request, key, default, low=None, high=None, integer=False):
    """A numeric field: 'default' when absent, and an OptionError when it is not a number within bounds."""
    value = request.get(key)
    if value is None:
        return default
    try:
        figure = float(value)
    except (TypeError, ValueError):
        raise OptionError("'%s' is a number, not %r" % (key, value)) from None
    if not math.isfinite(figure) or (low is not None and figure < low) or (high is not None and figure > high):
        bounds = []
        if low is not None:
            bounds.append("at least %g" % low)
        if high is not None:
            bounds.append("at most %g" % high)
        raise OptionError("'%s' is %s, not %r" % (key, " and ".join(bounds) or "a finite number", value))
    return int(round(figure)) if integer else figure


def style_of(request):
    """How the picture is drawn: one of 'STYLES'."""
    style = request.get("style")
    if style is None:
        return DEFAULT_STYLE
    style = str(style).strip().lower()
    if style not in STYLES:
        raise OptionError("'style' is one of %s, not %r" % (", ".join(STYLES), request.get("style")))
    return style


def size_of(request, default=(DEFAULT_SIZE, DEFAULT_SIZE)):
    """The picture's '(width, height)' in pixels: 'size', with 'width' and 'height' each overriding its side.

    'size' is a name of 'SIZES', '<width>x<height>', or a list of the two. A
    package that sets 'width' alone keeps the other side of whatever 'size' is.
    """
    size = request.get("size")
    if size is None:
        width, height = default
    elif isinstance(size, str):
        text = size.strip().lower()
        if text in SIZES:
            width, height = SIZES[text]
        else:
            parts = text.replace("×", "x").replace("*", "x").split("x")
            try:
                width, height = (int(part) for part in parts)
            except ValueError:
                raise OptionError(
                    "'size' is one of %s, or '<width>x<height>', not %r" % (", ".join(sorted(SIZES)), size)
                ) from None
    else:
        try:
            width, height = (int(side) for side in size)
        except (TypeError, ValueError):
            raise OptionError("'size' is a name, '<width>x<height>' or [width, height], not %r" % (size,)) from None
    return number(request, "width", width, integer=True), number(request, "height", height, integer=True)


def parse_background(value):
    """Turn a background color from the render options into reportlab's integer.

    Accepts what a YAML config can hold: an integer already in 0xRRGGBB form, or
    a string such as "#ffffff", "ffffff" or "#fff".
    """
    if value is None:
        return DEFAULT_BACKGROUND
    if isinstance(value, int):
        return value

    text = str(value).strip().lstrip("#")
    if len(text) == 3:
        # The CSS shorthand: each digit stands for a doubled byte.
        text = "".join(digit * 2 for digit in text)
    if len(text) != 6:
        raise ValueError("Invalid background color: %r" % (value,))
    return int(text, 16)


def rgb_of(request, key="background"):
    """A colour field as '(red, green, blue)' bytes, read as 'background' is; white when absent."""
    try:
        value = parse_background(request.get(key))
    except ValueError:
        raise OptionError("'%s' is a colour, '#RRGGBB', not %r" % (key, request.get(key))) from None
    if not 0 <= value <= 0xFFFFFF:
        raise OptionError("'%s' is a colour, '#RRGGBB', not %r" % (key, request.get(key)))
    return ((value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF)


def margin_of(request):
    """'margin': the fraction of the picture left empty on each side of the object (see 'DEFAULT_MARGIN')."""
    return number(request, "margin", DEFAULT_MARGIN, low=0, high=MAX_MARGIN)


def scale_for(drawing, request, margin=0.0):
    """How much to scale the projection by to fit the requested pixel size, and the padding around it.

    '(scale, padding)', the padding in pixels on every side: 'margin' of the
    picture's larger side, so that the drawing spans '1 - 2 * margin' of it and
    is as far from every edge. Both dimensions bound the result, so the smaller
    ratio wins. A request with no 'size' needs only one of 'width' and
    'height': the other is then whatever keeps the aspect ratio, rather than the
    default silently bounding the dimension that was asked for.
    """
    if request.get("size") is not None:
        width, height = size_of(request)
    else:
        width = request.get("width")
        height = request.get("height")
        if width is None and height is None:
            width = height = DEFAULT_SIZE

    # A dimension that is not a positive, finite number has no image to
    # describe, and none of them fail on their own: zero and negatives produce
    # a scale to match and the exporter writes a degenerate image, while a YAML
    # '.nan' passes any comparison and an '.inf' scales past what can be
    # rasterized. Say what is wrong instead.
    for name, value in (("width", width), ("height", height)):
        if value is not None and not (math.isfinite(float(value)) and float(value) > 0):
            raise Exception(
                "The '%s' of a raster projection has to be a positive finite number, not %s" % (name, value)
            )

    # The padding, in the drawing's own units: so many of its larger side.
    pad = margin / (1.0 - 2.0 * margin) * max(float(drawing.width), float(drawing.height))
    ratios = []
    if width is not None:
        ratios.append(float(width) / (float(drawing.width) + 2.0 * pad))
    if height is not None:
        ratios.append(float(height) / (float(drawing.height) + 2.0 * pad))
    scale = min(ratios)
    return scale, pad * scale


class Shaded:
    """A shaded picture of the object a request is for, ready to be drawn: the scene, the camera, the look.

    Everything it is drawn with is a field of the request, which is what makes a
    frame of a video a picture 'pc render' draws: the size ('size', 'width',
    'height'), 'background', 'lighting' (see 'lighting_of'), 'antialias'
    (samples each way per pixel),
    'margin' (see 'DEFAULT_MARGIN'), 'zoom',
    'perspective' (the vertical field of view in degrees - the 3D view's 50 by
    default - or nought, or false, for none), 'line_weight' (see
    'LINE_WEIGHT_SIDE'), 'viewport_origin' and 'viewport_up' (when not given,
    the 3D view's own - it is that view being drawn - but for a sketch, which is
    looked at face on as its SVG is), and 'turn'.

    Made in two steps: the fields are read and checked at once, which is cheap,
    and 'build' then tessellates and lights the object, which is most of the
    work - so that a video says what is wrong with it before anything takes time.
    Built once, it is drawn as many times as there are pictures to draw: once for
    a PNG, once a frame for a video, each with a turn of its own.
    """

    def __init__(self, request, width, height):
        import raster_scene

        self.raster_scene = raster_scene
        self.request = request
        for side in (width, height):
            if not MIN_SIDE <= side <= MAX_SIDE:
                raise OptionError("A side of the picture is %d pixels; a side is %d to %d" % (side, MIN_SIDE, MAX_SIDE))
        self.width, self.height = int(width), int(height)
        self.background = rgb_of({"background": shaded_background(request)})
        self.lighting = lighting_of(request)
        self.antialias = number(request, "antialias", DEFAULT_ANTIALIAS, low=1, high=MAX_ANTIALIAS, integer=True)
        self.zoom = number(request, "zoom", 1.0, low=0.01, high=100)
        self.margin = margin_of(request)
        self.perspective = perspective_of(request, raster_scene.FOV)
        self.line_weight = number(request, "line_weight", 1.0, low=0.01, high=100)
        # A sketch is flat, and looked at face on, as its SVG looks at it
        # ('render_svg.viewport_origin'): one viewpoint for a sketch, whatever
        # its style (review D14). Anything else is looked at as the 3D view
        # looks at it.
        sketch = request.get("shape_kind") == "sketch"
        origin = render_svg.viewport_origin(request) if sketch else raster_scene.VIEW_DIRECTION
        up = render_svg.viewport_up(request) if sketch else raster_scene.UP
        self.origin = tuple(float(c) for c in (request.get("viewport_origin") or origin))
        self.up = tuple(float(c) for c in (request.get("viewport_up") or up))
        try:
            self.turn = viewpoint.turn_of(request)
        except ValueError as e:
            raise OptionError(str(e)) from None
        self.scene = None
        self.camera = None

    def build(self, warnings):
        """Tessellate and light the object, and frame the camera on it: what drawing needs. Returns itself."""
        raster_scene = self.raster_scene
        # With whether each group is one-sided - a wall - which the painter
        # culls the backs of, frame by frame, as the 3D view does; and with the
        # image a group's colour is drawn with, where it is one, which a shaded
        # picture draws because it draws surfaces.
        groups = render_svg.by_look_and_side(self.request, warnings)
        self.scene = raster_scene.Scene(
            groups, max(self.width, self.height), warnings, raster_scene.Lighting.of(self.lighting)
        )
        self.camera = self.camera_for(self.scene.sphere)
        return self

    def camera_for(self, sphere):
        """The camera these fields stand for, framed on a sphere of radius 'sphere' about the middle of what is drawn.

        What 'build' aims at the object's scene, and 'render_result.py' at a
        result's mesh, which is no 'Scene' but is framed and looked at alike.
        """
        raster_scene = self.raster_scene
        aspect = self.width / float(self.height)
        # The light is seen from where a perspective camera would stand, and a
        # camera with perspective comes nearer to zoom in; one without makes the
        # object larger on the picture instead, from where it stands.
        distance = raster_scene.frame_distance(sphere, aspect, self.perspective or raster_scene.FOV, self.margin)
        if self.perspective:
            distance /= self.zoom
        return raster_scene.Camera(
            direction=self.origin,
            up=self.up,
            distance=distance,
            fov=self.perspective,
            height=raster_scene.frame_height(sphere, aspect, self.margin) / self.zoom,
        )

    @property
    def line_width(self):
        """How wide a line is, in pixels of the picture."""
        return self.line_weight * min(self.width, self.height) / LINE_WEIGHT_SIDE

    def painter(self):
        """What draws the pictures: one per thread that draws them, each with memory of its own."""
        return self.raster_scene.Painter(
            self.scene, self.camera, self.width, self.height, self.background, self.antialias, self.line_width
        )

    def draw(self, turn=None, painter=None):
        """The picture of the object turned by 'turn' degrees - the request's own when not given - as (h, w, 3) bytes."""
        turn = self.turn if turn is None else turn
        return (painter or self.painter()).draw(self.raster_scene.rotation(turn))

    def viewport(self, turn=None):
        """Where the object, turned by 'turn', is looked at from, as the projection says it: see 'viewpoint.turned'."""
        origin, up = viewpoint.turned(self.origin, self.up, self.turn if turn is None else turn)
        return {"viewport_origin": [float(c) for c in origin], "viewport_up": [float(c) for c in up]}

    def fields(self, turn=None):
        """The fields a PNG is rendered with to be this picture, turned by 'turn': what 'pc render' is told."""
        return {
            "style": "shaded",
            "size": "%dx%d" % (self.width, self.height),
            "background": "#%02X%02X%02X" % self.background,
            **({LIGHTING_KEY: self.lighting} if self.lighting else {}),
            "antialias": self.antialias,
            "zoom": self.zoom,
            "margin": self.margin,
            "perspective": self.perspective,
            "line_weight": self.line_weight,
            "viewport_origin": list(self.origin),
            "viewport_up": list(self.up),
            "turn": [float(angle) for angle in (self.turn if turn is None else turn)],
        }


def perspective_of(request, default):
    """'perspective': the vertical field of view in degrees, nought (or false) for none, 'default' when absent."""
    value = request.get("perspective")
    if value is None or value is True:
        return float(default)
    if value is False:
        return 0.0
    fov = number(request, "perspective", default, low=0, high=150)
    if 0 < fov < 1:
        raise OptionError("'perspective' is a field of view of 1 to 150 degrees, or nought for none, not %r" % value)
    return fov


def process(path, request, fmt, config_pil=None):
    """Render the requested shape into 'path' as a raster image, in the style it asks for.

    'fmt' is the format name Pillow knows ("PNG", "JPEG"); 'config_pil' is passed
    through to 'PIL.Image.save()'.
    """
    try:
        if style_of(request) == "shaded":
            return _shaded(path, request, fmt, config_pil)
        return _lines(path, request, fmt, config_pil)
    except OptionError as e:
        return {"success": False, "exception": "The picture cannot be made as configured: %s" % e}
    except Exception as e:
        return wrapper_common.failure(e)


def _shaded(path, request, fmt, config_pil):
    try:
        from PIL import Image
    except ImportError:
        import pillow_required

        raise pillow_required.PillowMissing("a shaded %s cannot be written" % fmt) from None

    warnings = []
    width, height = size_of(request)
    shaded = Shaded(request, width, height).build(warnings)
    # The ports, the interfaces and the callouts asked for, drawn over the
    # picture (the review of T, U1: a shaded picture drew none of them, and the
    # log said it had) - laid out first, so that the camera frames them too.
    overlays = shaded_overlays(shaded, request, warnings)
    image = shaded.draw()
    # 'transparent' is renderPM's, which the lines style is written through.
    options = {key: value for key, value in (config_pil or {}).items() if key != "transparent"}
    picture = Image.fromarray(image, "RGB")
    draw_overlays(picture, shaded, overlays)
    if wrapper_common.credit_wanted(request):
        # "Rendered by PartCAD", into the corner of the picture once it is drawn
        # (see 'credit'): not one other pixel of it changes.
        wrapper_common.draw_credit_image(picture, tuple(shaded.background))
    picture.save(path, format=fmt, **options)

    result = {"success": True, "exception": None, "files": []}
    if warnings:
        result["warnings"] = warnings
    _note_credit(result, request, picture.size)
    # Where the picture was looked at from, as the projection says it (see
    # 'render_svg.VIEWPORT_KEY'): the object turned is the camera turned back.
    result[render_svg.VIEWPORT_KEY] = shaded.viewport()
    return result


# How many points a curved edge of an overlay - a hole's boundary - is drawn through.
OVERLAY_CURVE_POINTS = 48


def shaded_overlays(shaded, request, warnings):
    """The overlays and callouts asked of a shaded picture, as '[(colour, [polyline, ...])]' in the object's frame.

    The very ones a projection draws ('render_svg._overlay_edges', and the
    boundaries of the interfaces' ports, '_interface_shapes') - each port as its
    frame, each interface's name with its leaders, each component's and
    material's callout - laid out around the object in the plane the picture is
    looked at in. The camera is framed on them as well as on the object, as a
    picture of lines is drawn as large as its names make it, so that no name
    runs off the picture. Nothing for a request that asks for none, and nothing
    but a warning for an overlay that cannot be laid out: the picture is still
    the picture. A curve is drawn through 'OVERLAY_CURVE_POINTS' points.
    """
    if not render_svg.overlays_asked(request):
        return []
    try:
        import numpy as np

        raster_scene = shaded.raster_scene
        scene = shaded.scene
        basis, _eye = shaded.camera.turned(raster_scene.rotation(shaded.turn))
        right = tuple(float(c) for c in basis[0])
        up = tuple(float(c) for c in basis[1])
        center = np.asarray(scene.center, dtype=np.float64)
        # The object as a box in the plane of the picture, in the coordinates
        # '_overlay_edges' lays the names out in: the object's frame, flattened.
        if len(scene.points):
            whole = np.asarray(scene.points, dtype=np.float64) + center
            across, upward = whole @ basis[0], whole @ basis[1]
            keep_out = (float(across.min()), float(upward.min()), float(across.max()), float(upward.max()))
        else:
            c_r, c_u = float(center @ basis[0]), float(center @ basis[1])
            keep_out = (c_r - scene.radius, c_u - scene.radius, c_r + scene.radius, c_u + scene.radius)
        counted = {}
        # Every name at the depth of the object's middle (see 'depth' there).
        overlays = render_svg._overlay_edges(
            request, 2.0 * scene.radius, right, up, keep_out, counted, depth=float(center @ basis[2])
        )
        if request.get(render_svg.MATERIALS_KEY) and not counted.get("materials"):
            warnings.append(render_svg.NO_MATERIALS)
        shapes = {"Interfaces": render_svg._interface_shapes(request)}
        drawn = []
        for layer, colour, edges in overlays:
            polylines = []
            for item in list(edges) + list(shapes.get(layer, [])):
                for edge in item.edges() if hasattr(item, "edges") else [item]:
                    try:
                        kind = getattr(edge.geom_type, "name", edge.geom_type)
                        if str(kind).upper() == "LINE":
                            points = [edge @ 0.0, edge @ 1.0]
                        else:
                            points = [edge @ (k / (OVERLAY_CURVE_POINTS - 1)) for k in range(OVERLAY_CURVE_POINTS)]
                    except Exception:  # pylint: disable=broad-except
                        continue
                    polylines.append([(p.X, p.Y, p.Z) for p in points])
            if polylines:
                drawn.append((tuple(colour[:3]), polylines))
        # Framed on what is drawn over the object as well as on it: how far out
        # of the middle each point is across the picture and up it - across
        # counting for less in a picture wider than it is tall - and never
        # tighter than the object alone is framed.
        aspect = shaded.width / float(shaded.height)
        points = [point for _c, lines in drawn for line in lines for point in line]
        if points:
            offsets = np.asarray(points, dtype=np.float64) - center
            across = np.abs(offsets @ basis[0]) / max(aspect, 1.0)
            upward = np.abs(offsets @ basis[1]) * min(aspect, 1.0)
            reach = float(max(across.max(), upward.max()))
            if reach > scene.sphere:
                shaded.camera = shaded.camera_for(reach)
        return drawn
    except Exception as e:  # pylint: disable=broad-except
        wrapper_common.handle_exception(e)
        warnings.append("The overlays asked for could not be drawn on the shaded picture: %s" % e)
        return []


def overlay_pixels(shaded, overlays):
    """'shaded_overlays' in the picture's pixels, with its camera: '[(colour, [((x0, y0), (x1, y1)), ...])]'."""
    import numpy as np

    raster_scene = shaded.raster_scene
    basis, eye = shaded.camera.turned(raster_scene.rotation(shaded.turn))
    center = np.asarray(shaded.scene.center, dtype=np.float64)
    drawn = []
    for colour, polylines in overlays:
        flat = np.asarray([point for line in polylines for point in line], dtype=np.float64) - center
        sx, sy, _depth = raster_scene._project(flat, basis, eye, shaded.width, shaded.height, shaded.camera)
        segments, at = [], 0
        for line in polylines:
            xs, ys = sx[at : at + len(line)], sy[at : at + len(line)]
            at += len(line)
            segments.extend(
                ((float(xs[k]), float(ys[k])), (float(xs[k + 1]), float(ys[k + 1]))) for k in range(len(line) - 1)
            )
        drawn.append((colour, segments))
    return drawn


def draw_overlays(picture, shaded, overlays):
    """Draw 'shaded_overlays' over the shaded picture, with its camera and at its line width."""
    if not overlays:
        return
    from PIL import ImageDraw

    pen = ImageDraw.Draw(picture)
    width = max(1, int(round(shaded.line_width)))
    for colour, lines in overlay_pixels(shaded, overlays):
        for start, end in lines:
            pen.line([start, end], fill=colour, width=width)


def _lines(path, request, fmt, config_pil):
    if svglib is None or renderPM is None:
        raise OptionError(
            "a picture of lines is rasterized by svglib and reportlab, and this sandbox has neither (%s): render "
            "it as a 'png' or a 'jpeg', which ask for them, or in the 'shaded' style" % _LINES_MISSING
        )

    # A private directory, not a bare temporary name: 'tempfile.mktemp()'
    # only invents a path and reserves nothing, leaving a window in which
    # another local process can plant a symlink there and have the SVG
    # written through it. The directory also takes care of the cleanup, so
    # the intermediate SVG never accumulates in a long render job.
    with tempfile.TemporaryDirectory(prefix="partcad-render-") as temp_dir:
        svg_path = os.path.join(temp_dir, "projection.svg")

        # Without the credit line: it is drawn into the picture below, in the
        # margin the picture has around the drawing, rather than into the
        # drawing, which is all the SVG has.
        svg_response = render_svg.process(svg_path, {**request, "credit": False})
        # Report why the projection failed instead of the "Failed to convert
        # to RLG" that an absent or empty SVG would produce below.
        if not svg_response.get("success", False):
            return {
                "success": False,
                "exception": "SVG render failed: %s" % svg_response.get("exception"),
            }

        # Render the raster image
        drawing = svglib.svg2rlg(svg_path)

    if drawing is None:
        return {
            "success": False,
            "exception": "Failed to convert to RLG. Aborting.",
        }

    scale, pad = scale_for(drawing, request, margin_of(request))
    drawing.scale(scale, scale)
    # Moved in by the padding, in the drawing's units now that it is scaled.
    drawing.translate(pad / scale, pad / scale)
    drawing.width = drawing.width * scale + 2.0 * pad
    drawing.height = drawing.height * scale + 2.0 * pad
    options = dict(config_pil or {})
    if wrapper_common.credit_wanted(request):
        # "Rendered by PartCAD", drawn into the rasterized picture before it is
        # encoded, by the hook renderPM gives for it: everything else is what it
        # is without the line (see 'credit').
        # Against the background it is drawn on - none known for a transparent
        # picture, which the line is read against wherever it is shown.
        options["preConvertCB"] = wrapper_common.credit_drawer(
            None if (config_pil or {}).get("transparent") else rgb_of(request)
        )
    renderPM.drawToFile(
        drawing,
        path,
        fmt=fmt,
        bg=parse_background(request.get("background")),
        configPIL=options,
    )

    result = {"success": True, "exception": None, "files": []}
    # What the projection had to say about the shape - a colour a part
    # states that is not one - is said about this picture too, which is
    # drawn from it.
    if svg_response.get("warnings"):
        result["warnings"] = svg_response["warnings"]
    # And where it was looked at from, for the same reason ('viewport' is
    # 'render_svg.VIEWPORT_KEY').
    if svg_response.get("viewport"):
        result["viewport"] = svg_response["viewport"]
    _note_credit(result, request, (int(round(drawing.width)), int(round(drawing.height))))
    return result


def _note_credit(result, request, size):
    """Say, once for the file, that a picture asked to carry the credit line is too small for it (see 'credit')."""
    if wrapper_common.credit_wanted(request):
        said = wrapper_common.credit_left_out(*size)
        if said:
            result.setdefault("notes", []).append(said)
