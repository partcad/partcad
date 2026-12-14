#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'Rendered by PartCAD': the line a render's picture carries in its bottom left corner.

Every picture, every drawing and every frame of a video a render writes says who
drew it, small, unless it was asked not to ('credit' in the request, which
PartCAD puts in every render request - see 'partcad.output.CREDIT_KEY' and
docs/design/export-and-render.md, 5.3). What is decided here is what it looks
like and where it goes, once, for every format:

* **It changes nothing else.** It is drawn over the picture, in its bottom left
  corner, inside the canvas the picture already has: an SVG's viewBox, a DXF's
  extents, a raster's pixels. Nothing is framed, scaled or moved to make room
  for it, so a picture with it and one without differ only where it is drawn.
* **One way of writing it.** The letters are 'stroke_text's line segments, as
  the names a projection's overlays are written in: no font, the same on every
  machine, and so a 'reproducible' drawing stays one. A raster has them drawn
  into its pixels, smoothed by drawing them four times as large and averaging
  down - and a video into each frame before the frame is encoded.

Its size is a fraction of the picture's shorter side, so it reads the same in a
thumbnail-sized PNG and in a 4K video, and it is grey: legible on the white a
drawing is on and on the dark grey a video is.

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
# The smallest cap height a raster draws it at, in pixels: below this the letters
# are a smear rather than small.
MIN_PIXELS = 7.0

# Its colour, the same everywhere.
COLOR = (128, 128, 128)
COLOR_HEX = "#808080"


def cap_height(width, height, minimum=0.0):
    """How tall a capital is, in the units of a picture 'width' by 'height'."""
    return max(CAP_HEIGHT * min(float(width), float(height)), minimum)


def polylines(left, top, width, height, y_down=True, minimum=0.0):
    """The line, as polylines in the coordinates of a picture whose top left corner is '(left, top)'.

    '[[(x, y), ...], ...]'. With 'y_down', y grows downwards from 'top', as it
    does in an SVG and in an image; otherwise it grows upwards, as it does in a
    DXF and in reportlab, and 'top' is the picture's bottom edge.
    """
    cap = cap_height(width, height, minimum)
    x0 = float(left) + INSET * cap
    if y_down:
        baseline = float(top) + float(height) - INSET * cap
        return [[(x0 + x * cap, baseline - y * cap) for x, y in line] for line in stroke_text.polylines(TEXT)]
    baseline = float(top) + INSET * cap
    return [[(x0 + x * cap, baseline + y * cap) for x, y in line] for line in stroke_text.polylines(TEXT)]


def stroke_width(width, height, minimum=0.0):
    """How wide its strokes are, in the units of a picture 'width' by 'height'."""
    return STROKE * cap_height(width, height, minimum)


# --------------------------------------------------------------------------- #
# A drawing                                                                   #
# --------------------------------------------------------------------------- #

_VIEWBOX = re.compile(r'<svg\b[^>]*?\bviewBox="([^"]+)"', re.S)


def _number(value):
    """A coordinate as an SVG is written: to four places, with no trailing zeros and no negative zero."""
    text = ("%.4f" % value).rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def svg_element(left, top, width, height):
    """The line as one SVG path, in the coordinates of a viewBox 'left top width height'."""
    path = " ".join(
        "M " + " L ".join("%s,%s" % (_number(x), _number(y)) for x, y in line)
        for line in polylines(left, top, width, height)
    )
    return (
        '<path id="partcad-credit" d="%s" fill="none" stroke="%s" stroke-width="%s" '
        'stroke-linecap="round" stroke-linejoin="round" />' % (path, COLOR_HEX, _number(stroke_width(width, height)))
    )


def add_to_svg(path):
    """Draw the line into the SVG file at 'path', in the bottom left corner of its viewBox.

    Appended as the last element of the drawing, outside every group the drawing
    is in, so that it is drawn over it and in the viewBox's own coordinates. An
    SVG with no viewBox is left as it is: there is no corner to put it in.
    """
    with open(path, encoding="utf-8") as f:
        text = f.read()
    found = _VIEWBOX.search(text)
    end = text.rfind("</svg>")
    if found is None or end < 0:
        return False
    try:
        left, top, width, height = (float(value) for value in found.group(1).replace(",", " ").split())
    except ValueError:
        return False
    text = text[:end] + "  " + svg_element(left, top, width, height) + "\n" + text[end:]
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return True


def add_to_dxf(document, extents, layer="0"):
    """Draw the line into an ezdxf 'document', in the bottom left corner of 'extents' ('(xmin, ymin, xmax, ymax)').

    As light polylines on 'layer', in the line's own colour rather than the
    layer's.
    """
    import ezdxf.colors

    xmin, ymin, xmax, ymax = (float(value) for value in extents)
    width, height = xmax - xmin, ymax - ymin
    if width <= 0 or height <= 0:
        return False
    space = document.modelspace()
    attributes = {"layer": layer, "true_color": ezdxf.colors.rgb2int(COLOR)}
    for line in polylines(xmin, ymin, width, height, y_down=False):
        space.add_lwpolyline(line, dxfattribs=attributes)
    return True


# --------------------------------------------------------------------------- #
# A raster                                                                    #
# --------------------------------------------------------------------------- #

_SUPERSAMPLE = 4


def mask(width, height):
    """How much of the line covers each pixel of a picture 'width' by 'height' pixels.

    '(left, top, coverage)': the corner of the box it is drawn in, and that box
    as a Pillow 'L' image, 0 where the line is not and 255 where it is wholly.
    Worked out once and laid over as many frames as a video has.
    """
    from PIL import Image, ImageDraw

    lines = polylines(0, 0, width, height, minimum=MIN_PIXELS)
    stroke = stroke_width(width, height, minimum=MIN_PIXELS)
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


def draw_on_image(image):
    """Draw the line into a Pillow image, in place. Its mode is kept: RGB, RGBA (a transparent PNG) or L."""
    from PIL import Image

    left, top, coverage = mask(*image.size)
    if coverage is None:
        return image
    box = (left, top, left + coverage.size[0], top + coverage.size[1])
    region = image.crop(box)
    if image.mode == "L":
        ink = Image.new("L", region.size, COLOR[0])
    elif image.mode == "RGBA":
        ink = Image.new("RGBA", region.size, COLOR + (255,))
    else:
        ink = Image.new(image.mode, region.size, COLOR)
    region.paste(ink, (0, 0), coverage)
    image.paste(region, box)
    return image


def frame_drawer(width, height):
    """What draws the line into each frame of a video 'width' by 'height': a function of an RGB numpy array.

    The coverage is worked out here, once; each call blends it into the frame it
    is handed, in place, and hands the frame back.
    """
    import numpy

    left, top, coverage = mask(width, height)
    if coverage is None:
        return lambda frame: frame
    alpha = numpy.asarray(coverage, dtype=numpy.float32)[:, :, None] / 255.0
    ink = numpy.array(COLOR, dtype=numpy.float32)
    rows, columns = alpha.shape[0], alpha.shape[1]

    def draw(frame):
        region = frame[top : top + rows, left : left + columns, :3].astype(numpy.float32)
        blended = region * (1.0 - alpha) + ink * alpha
        frame[top : top + rows, left : left + columns, :3] = numpy.rint(blended).astype(frame.dtype)
        return frame

    return draw
