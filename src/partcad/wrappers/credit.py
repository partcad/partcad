#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'Rendered by PartCAD': the line a render's picture carries under it or in its corner.

Every picture, every drawing and every frame of a video a render writes says who
drew it, small, unless it was asked not to ('credit' in the request, which
PartCAD puts in every render request - see 'partcad.output.CREDIT_KEY' and
docs/design/export-and-render.md, 5.3). What is decided here is what it looks
like and where it goes, once, for every format:

* **A drawing gets a strip of its own.** An SVG or a DXF has no margin - its
  canvas is what is drawn, plus half a line - so the line is drawn in a strip
  added under the drawing: the canvas grows downward by it (the viewBox and the
  height of an SVG, the extents of a DXF) and not one element of the drawing
  moves or scales. Without the line the canvas is what it was.
* **A raster keeps its size.** Its size is the user's, so the line is drawn
  inside it, in its bottom left corner, in the margin the picture has. It is
  never cut off: where it does not fit the width, or the height, at its legible
  size it is drawn smaller, down to a floor, and below the floor it is left
  out - which the render says once (a note, at INFO).
* **It can be read on what it is drawn on.** Grey, unless the pixels it lands
  on are too close to grey to read it against: then black or white, whichever
  stands out more. The backgrounds the built-in types default to - white, a
  transparent PNG, a video's dark grey - all keep the grey.
* **One way of writing it.** The letters are 'stroke_text's line segments, as
  the names a projection's overlays are written in: no font, the same on every
  machine, and so a 'reproducible' drawing stays one. A raster has them drawn
  into its pixels, smoothed by drawing them four times as large and averaging
  down - and a video into each frame before the frame is encoded.

Its size is a fraction of the drawing's or the picture's shorter side, so it
reads the same in a thumbnail-sized PNG and in a 4K video.

The geometry is pure Python. Drawing into a raster takes Pillow, and into a frame
numpy as well; both are imported when a raster is drawn into, and a sandbox that
writes rasters has both.
"""

import re

import stroke_text

# What it says.
TEXT = "Rendered by PartCAD"

# How tall a capital is, as a fraction of the picture's shorter side; and how far
# in from the left and the bottom edges the line starts, in cap heights.
CAP_HEIGHT = 0.016
INSET = 1.0
# How wide its strokes are, in cap heights.
STROKE = 0.12
# The cap height a raster draws it at when it can, in pixels: below this the
# letters start to be a smear rather than small.
MIN_PIXELS = 7.0
# The smallest cap height a raster draws it at when it has to be drawn smaller to
# fit, in pixels. Below it the line is left out rather than drawn illegible.
FLOOR_PIXELS = 4.0

# Its colour, and the two it is drawn in instead where the background is too
# close to it: whichever of them stands out more.
COLOR = (128, 128, 128)
COLOR_HEX = "#808080"
DARK = (0, 0, 0)
LIGHT = (255, 255, 255)
# The least contrast (WCAG's ratio of luminances) the grey is drawn at. The grey
# has about 4 against white and against a video's #1F1F1F, and 1 against itself.
MIN_CONTRAST = 3.0

# What the render says when a raster is too small for the line.
LEFT_OUT = (
    "the credit line is left out of a picture %d by %d pixels: it would have to be drawn "
    "under %g pixels high to fit, and is drawn no smaller"
)


def _measure():
    lines = stroke_text.polylines(TEXT)
    return max(x for line in lines for x, _ in line), max(y for line in lines for _, y in line)


# How wide and how tall the line is, in cap heights.
TEXT_WIDTH, TEXT_HEIGHT = _measure()


def cap_height(width, height, minimum=0.0):
    """How tall a capital is, in the units of a picture 'width' by 'height', when nothing else constrains it."""
    return max(CAP_HEIGHT * min(float(width), float(height)), minimum)


def _at(x0, baseline, cap, y_down):
    """The line as polylines, its first letter's left edge at 'x0' and its baseline at 'baseline'."""
    sign = -1.0 if y_down else 1.0
    return [[(x0 + x * cap, baseline + sign * y * cap) for x, y in line] for line in stroke_text.polylines(TEXT)]


def polylines(left, top, width, height, y_down=True, minimum=0.0, cap=None):
    """The line in the bottom left corner of a picture whose top left corner is '(left, top)'.

    '[[(x, y), ...], ...]'. With 'y_down', y grows downwards from 'top', as it
    does in an image; otherwise it grows upwards, as it does in reportlab, and
    'top' is the picture's bottom edge. 'cap' is the cap height to draw it at,
    where the caller has already settled it ('raster_cap').
    """
    cap = cap_height(width, height, minimum) if cap is None else float(cap)
    x0 = float(left) + INSET * cap
    if y_down:
        return _at(x0, float(top) + float(height) - INSET * cap, cap, True)
    return _at(x0, float(top) + INSET * cap, cap, False)


def stroke_width(width, height, minimum=0.0, cap=None):
    """How wide its strokes are, in the units of a picture 'width' by 'height'."""
    return STROKE * (cap_height(width, height, minimum) if cap is None else float(cap))


# --------------------------------------------------------------------------- #
# A drawing                                                                   #
# --------------------------------------------------------------------------- #


def strip(width, height):
    """How much taller a drawing 'width' by 'height' is for the strip the line stands in, and the cap height in it.

    '(strip, cap)'. The strip is a cap height of space above the line, the line,
    and a cap height under it.
    """
    cap = cap_height(width, height)
    return cap * (2 * INSET + TEXT_HEIGHT), cap


_VIEWBOX = re.compile(r'(<svg\b[^>]*?\bviewBox=")([^"]+)(")', re.S)
_SVG_HEIGHT = re.compile(r'(<svg\b[^>]*?\sheight=")([0-9.eE+-]+)([a-z%]*)(")', re.S)


def _number(value):
    """A coordinate as an SVG is written: to four places, with no trailing zeros and no negative zero."""
    text = ("%.4f" % value).rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def svg_element(left, top, width, height):
    """The line as one SVG path, in the strip under a drawing whose viewBox is 'left top width height'.

    The strip itself is the caller's to add to the viewBox ('add_to_svg').
    """
    extra, cap = strip(width, height)
    baseline = float(top) + float(height) + (INSET + TEXT_HEIGHT) * cap
    path = " ".join(
        "M " + " L ".join("%s,%s" % (_number(x), _number(y)) for x, y in line)
        for line in _at(float(left) + INSET * cap, baseline, cap, True)
    )
    return (
        '<path id="partcad-credit" d="%s" fill="none" stroke="%s" stroke-width="%s" '
        'stroke-linecap="round" stroke-linejoin="round" />' % (path, COLOR_HEX, _number(STROKE * cap))
    )


def with_strip(text):
    """An SVG's text with the line under the drawing: the canvas taller by the strip, the drawing as it was.

    The viewBox grows downward by the strip and the 'height' with it, in the
    same proportion, so that a millimetre of the drawing is still a millimetre;
    the line is appended as the last element, outside every group the drawing is
    in, in the viewBox's own coordinates. None for an SVG with no viewBox: there
    is nothing to measure the strip against.
    """
    found = _VIEWBOX.search(text)
    end = text.rfind("</svg>")
    if found is None or end < 0:
        return None
    tokens = found.group(2).replace(",", " ").split()
    try:
        left, top, width, height = (float(value) for value in tokens)
    except ValueError:
        return None
    if width <= 0 or height <= 0:
        return None
    extra, _ = strip(width, height)
    element = svg_element(left, top, width, height)
    text = text[:end] + "  " + element + "\n" + text[end:]
    # Only the height changes, and every other number is left as it was written.
    box = " ".join(tokens[:3] + [_precise(height + extra)])
    text = text[: found.start(2)] + box + text[found.end(2) :]
    sized = _SVG_HEIGHT.search(text)
    if sized is not None:
        stated = float(sized.group(2)) * (height + extra) / height
        text = text[: sized.start(2)] + _precise(stated) + text[sized.end(2) :]
    return text


def _precise(value):
    """A number of the canvas, to ten places: as precise as a drawing that is not rounded writes its own."""
    text = ("%.10f" % value).rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def add_to_svg(path):
    """Draw the line under the drawing in the SVG file at 'path' (see 'with_strip'); False where it cannot."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    credited = with_strip(text)
    if credited is None:
        return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(credited)
    return True


def add_to_dxf(document, extents, layer="0"):
    """Draw the line into an ezdxf 'document', under 'extents' ('(xmin, ymin, xmax, ymax)').

    As light polylines on 'layer', in the line's own colour rather than the
    layer's, in a strip below what is drawn: the drawing's extents grow downward
    by it, and nothing drawn moves.
    """
    import ezdxf.colors

    xmin, ymin, xmax, ymax = (float(value) for value in extents)
    width, height = xmax - xmin, ymax - ymin
    if width <= 0 or height <= 0:
        return False
    _, cap = strip(width, height)
    space = document.modelspace()
    attributes = {"layer": layer, "true_color": ezdxf.colors.rgb2int(COLOR)}
    baseline = ymin - (INSET + TEXT_HEIGHT) * cap
    for line in _at(xmin + INSET * cap, baseline, cap, False):
        space.add_lwpolyline(line, dxfattribs=attributes)
    return True


# --------------------------------------------------------------------------- #
# A raster                                                                    #
# --------------------------------------------------------------------------- #

_SUPERSAMPLE = 4


def raster_cap(width, height):
    """The cap height the line is drawn at in a raster 'width' by 'height' pixels, or None to leave it out.

    Its legible size ('cap_height' with MIN_PIXELS) where that fits the picture
    - a cap height of margin either side of it across, and a cap height under
    it and the line itself up the height - and smaller where it does not, down
    to FLOOR_PIXELS. A picture too small for that has no line.
    """
    cap = cap_height(width, height, MIN_PIXELS)
    fits = min(float(width) / (2 * INSET + TEXT_WIDTH + STROKE), float(height) / (INSET + TEXT_HEIGHT + STROKE))
    if cap > fits:
        cap = fits
    return cap if cap >= FLOOR_PIXELS else None


def left_out(width, height):
    """What a render says of a raster 'width' by 'height' pixels the line does not fit, or None where it does."""
    if raster_cap(width, height) is not None:
        return None
    return LEFT_OUT % (int(width), int(height), FLOOR_PIXELS)


def mask(width, height):
    """How much of the line covers each pixel of a picture 'width' by 'height' pixels.

    '(left, top, coverage)': the corner of the box it is drawn in, and that box
    as a Pillow 'L' image, 0 where the line is not and 255 where it is wholly;
    coverage None where the picture is too small for it ('raster_cap'). Worked
    out once and laid over as many frames as a video has.
    """
    from PIL import Image, ImageDraw

    cap = raster_cap(width, height)
    if cap is None:
        return 0, 0, None
    lines = polylines(0, 0, width, height, cap=cap)
    stroke = STROKE * cap
    xs = [x for line in lines for x, _ in line]
    ys = [y for line in lines for _, y in line]
    pad = stroke
    left = max(0, int(min(xs) - pad))
    top = max(0, int(min(ys) - pad))
    right = min(int(width), int(max(xs) + pad) + 1)
    bottom = min(int(height), int(max(ys) + pad) + 1)
    if right <= left or bottom <= top:
        return left, top, None
    scale = _SUPERSAMPLE
    big = Image.new("L", ((right - left) * scale, (bottom - top) * scale), 0)
    draw = ImageDraw.Draw(big)
    radius = stroke * scale / 2.0
    for line in lines:
        points = [((x - left) * scale, (y - top) * scale) for x, y in line]
        draw.line(points, fill=255, width=max(1, int(round(stroke * scale))))
        # Round ends and joints, as the drawing's strokes have.
        for x, y in points:
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=255)
    return left, top, big.resize((right - left, bottom - top), Image.BOX)


def _luminance(rgb):
    """WCAG's relative luminance of an sRGB colour, 0 to 1."""

    def linear(channel):
        channel = channel / 255.0
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(float(channel)) for channel in rgb[:3])
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one, other):
    """WCAG's contrast ratio of two colours, from 1 (the same) to 21 (black and white)."""
    lighter, darker = sorted((_luminance(one), _luminance(other)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def ink(background):
    """The colour the line is drawn in on 'background' (an RGB triple, or None for nothing known: transparent).

    The grey wherever it can be read; on a background too close to it, black or
    white, whichever stands out more.
    """
    if background is None or contrast(COLOR, background) >= MIN_CONTRAST:
        return COLOR
    return DARK if contrast(DARK, background) >= contrast(LIGHT, background) else LIGHT


def _background_of(region):
    """What a Pillow image region is, as one RGB colour - None where it is mostly transparent."""
    if region.mode == "RGBA":
        alpha = region.getchannel("A")
        if sum(alpha.getdata()) < 128 * alpha.size[0] * alpha.size[1]:
            return None
        region = region.convert("RGB")
    elif region.mode == "L":
        region = region.convert("RGB")
    elif region.mode != "RGB":
        region = region.convert("RGB")
    pixels = region.size[0] * region.size[1]
    return tuple(sum(band.getdata()) / pixels for band in region.split())


def draw_on_image(image):
    """Draw the line into a Pillow image, in place: True if it was drawn, False if the picture is too small.

    Its mode is kept: RGB, RGBA (a transparent PNG) or L. Its colour is chosen
    against what is under it ('ink').
    """
    from PIL import Image

    left, top, coverage = mask(*image.size)
    if coverage is None:
        return False
    box = (left, top, left + coverage.size[0], top + coverage.size[1])
    region = image.crop(box)
    color = ink(_background_of(region))
    if image.mode == "L":
        stamp = Image.new("L", region.size, int(round(_luminance(color) * 255)) if color != COLOR else COLOR[0])
    elif image.mode == "RGBA":
        stamp = Image.new("RGBA", region.size, color + (255,))
    else:
        stamp = Image.new(image.mode, region.size, color)
    region.paste(stamp, (0, 0), coverage)
    image.paste(region, box)
    return True


def frame_drawer(width, height):
    """What draws the line into each frame of a video 'width' by 'height': a function of an RGB numpy array.

    The coverage is worked out here, once; each call blends it into the frame it
    is handed, in place, in the colour that frame's background under it asks for
    ('ink'), and hands the frame back. None where the frames are too small for
    the line ('raster_cap').
    """
    import numpy

    left, top, coverage = mask(width, height)
    if coverage is None:
        return None
    alpha = numpy.asarray(coverage, dtype=numpy.float32)[:, :, None] / 255.0
    rows, columns = alpha.shape[0], alpha.shape[1]

    def draw(frame):
        region = frame[top : top + rows, left : left + columns, :3].astype(numpy.float32)
        color = numpy.array(ink(tuple(region.reshape(-1, 3).mean(axis=0))), dtype=numpy.float32)
        blended = region * (1.0 - alpha) + color * alpha
        frame[top : top + rows, left : left + columns, :3] = numpy.rint(blended).astype(frame.dtype)
        return frame

    return draw
