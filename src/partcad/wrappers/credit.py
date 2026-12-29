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
  height of an SVG, the extents of a DXF), and to the right by what the line
  needs where it is longer than the drawing is wide, and not one element of the
  drawing moves or scales. Without the line the canvas is what it was. It is
  sized from the drawing's smaller side, and from no less than a quarter of its
  longer one ('drawing_extent'), so that a long thin drawing - or a line - does
  not carry a line too small to read.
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

Its size is a fraction of the picture's shorter side, so it reads the same in a
thumbnail-sized PNG and in a 4K video - and of a drawing's, no less than a
quarter of its longer side.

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

# How wide the outline around every stroke of a raster's line is, in pixels: in
# the colour of the background the line was decided on (see 'draw_on_image'),
# so that where that background is under it the outline is not there at all,
# and where something else is - an object, a picture dark on one side and light
# on the other, something moving under it in a video - each letter still stands
# on what it was chosen to be read against.
HALO_PIXELS = 1.0
# The narrowest a raster's stroke is drawn below its legible size (MIN_PIXELS),
# in pixels: a stroke of half a pixel is no pixel's colour, only a smear of it,
# and what is drawn of it falls short of the contrast the ink was chosen for.
MIN_STROKE_PIXELS = 1.0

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


def extent(width, height, flat=0.0):
    """The side of a drawing 'width' by 'height' the line is sized from: the smaller one that is there.

    A side is there when it is more than 'flat': nothing, for a DXF's extents,
    which are what is drawn; the widest stroke, for an SVG's page, which is what
    is drawn with half a stroke around it. A drawing flat in one direction - a
    sketch of one horizontal line - is sized from the side it has, in either,
    rather than given no line or one sized from the stroke. 0 for a drawing of
    a point or of nothing, which has no side to size it from.
    """
    sides = [float(side) for side in (width, height) if float(side) > float(flat)]
    return min(sides) if sides else 0.0


# What a drawing's credit is sized from at the least, as a share of its longer side.
LONGER_SHARE = 0.25


def drawing_extent(width, height, flat=0.0):
    """The side of a drawing 'width' by 'height' its line is sized from: the smaller, and no less than a quarter of the longer.

    Decided in the review of stage 3 part A: a drawing flatter than four to
    one - a long part seen from the side, a sketch of one line - is sized from a
    quarter of its length rather than from its thickness, and a true line (one
    side no more than 'flat', see 'extent') falls under the same rule. 0 for a
    drawing of a point or of nothing.
    """
    sides = [max(float(side), 0.0) for side in (width, height)]
    longer = max(sides)
    if longer <= float(flat):
        return 0.0
    return max(extent(width, height, flat) if min(sides) > float(flat) else 0.0, LONGER_SHARE * longer)


def cap_height(width, height, minimum=0.0, flat=0.0):
    """How tall a capital is, in the units of a picture 'width' by 'height', when nothing else constrains it."""
    return max(CAP_HEIGHT * extent(width, height, flat), minimum)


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


def strip(width, height, flat=0.0):
    """How much taller a drawing 'width' by 'height' is for the strip the line stands in, and the cap height in it.

    '(strip, cap)'. The strip is a cap height of space above the line, the line,
    and a cap height under it. 'flat' is what a side has to be more than to be
    one (see 'extent'). The cap height is a share of 'drawing_extent'.
    """
    cap = CAP_HEIGHT * drawing_extent(width, height, flat)
    return cap * (2 * INSET + TEXT_HEIGHT), cap


def strip_width(cap):
    """How wide the strip has to be for the line at cap height 'cap': a cap height either side of it, and its stroke."""
    return (2 * INSET + TEXT_WIDTH + STROKE) * float(cap)


def on_sheet(left, bottom, width, height, room, cap=None):
    """The line on a sheet of paper 'width' by 'height', in the margin 'room' high along its bottom edge.

    '(polylines, stroke width)', y upwards, its first letter's left edge at
    'left' and the sheet's bottom edge at 'bottom'. A drawing sheet's size is
    the paper's, as a raster's is the user's: so it does not grow a strip, and
    the line is drawn in the margin ISO 5457 leaves outside the frame, which
    nothing else is drawn in, its letters centred in the margin's height.

    'cap' is the height of its capitals: a sheet says it, as the height of the
    smallest lettering it has - the title block's labels - since a line taller
    than anything the drawing says reads as part of it, and one at the paper's
    edge is where a printer does not print. Unset, sized as every picture's line
    is, from the sheet's shorter side, and no larger than leaves a cap height of
    the margin above it and under it.
    """
    if cap is None:
        cap = min(CAP_HEIGHT * min(float(width), float(height)), float(room) / (2 * INSET + TEXT_HEIGHT))
        return _at(float(left), float(bottom) + INSET * cap, cap, False), STROKE * cap
    cap = float(cap)
    return _at(float(left), float(bottom) + (float(room) - cap) / 2, cap, False), STROKE * cap


_STROKE_WIDTH = re.compile(r'stroke-width="([0-9.eE+-]+)"')
_VIEWBOX = re.compile(r'(<svg\b[^>]*?\bviewBox=")([^"]+)(")', re.S)
_SVG_HEIGHT = re.compile(r'(<svg\b[^>]*?\sheight=")([0-9.eE+-]+)([a-z%]*)(")', re.S)
_SVG_WIDTH = re.compile(r'(<svg\b[^>]*?\swidth=")([0-9.eE+-]+)([a-z%]*)(")', re.S)


def _number(value):
    """A coordinate as an SVG is written: to four places, with no trailing zeros and no negative zero."""
    text = ("%.4f" % value).rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def svg_element(left, top, width, height, flat=0.0):
    """The line as one SVG path, in the strip under a drawing whose viewBox is 'left top width height'.

    The strip itself is the caller's to add to the viewBox ('add_to_svg').
    """
    extra, cap = strip(width, height, flat)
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
    same proportion, so that a millimetre of the drawing is still a millimetre -
    and to the right, and the 'width' with it, by what the line needs where it
    is longer than the drawing is wide; the line is appended as the last
    element, outside every group the drawing is in, in the viewBox's own
    coordinates. None for an SVG with no viewBox: there is nothing to measure
    the strip against.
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
    # The page is what is drawn with half the widest stroke around it, which
    # is no side of the drawing (see 'extent').
    stroke = max([float(value) for value in _STROKE_WIDTH.findall(text)] or [0.0])
    if height <= 0 or width <= 0 or drawing_extent(width, height, stroke) <= 0:
        return None
    extra, cap = strip(width, height, stroke)
    wider = max(width, strip_width(cap))
    element = svg_element(left, top, width, height, stroke)
    text = text[:end] + "  " + element + "\n" + text[end:]
    # The height changes, and the width where the line needs it; every other
    # number is left as it was written.
    box = " ".join(tokens[:2] + [tokens[2] if wider == width else _precise(wider), _precise(height + extra)])
    text = text[: found.start(2)] + box + text[found.end(2) :]
    sized = _SVG_HEIGHT.search(text)
    if sized is not None:
        stated = float(sized.group(2)) * (height + extra) / height
        text = text[: sized.start(2)] + _precise(stated) + text[sized.end(2) :]
    sized = _SVG_WIDTH.search(text)
    if sized is not None and wider != width:
        stated = float(sized.group(2)) * wider / width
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
    by it - and to the right where the line is longer than the drawing is wide -
    and nothing drawn moves.
    """
    import ezdxf.colors

    xmin, ymin, xmax, ymax = (float(value) for value in extents)
    width, height = xmax - xmin, ymax - ymin
    if drawing_extent(width, height) <= 0:
        # A drawing of a point, or of nothing: no side to size the line from.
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


def raster_corner(width, height):
    """'(w, h)': how much of a raster's bottom left corner the line takes, or None where it is left out.

    The line, its strokes and their outline, and the cap height of margin it is
    inset by on every side: what a picture that lays out something of its own -
    a legend along its bottom, a sheet - keeps clear, so that the line has a
    place of its own and is drawn over nothing that was meant to be read.
    """
    import math

    cap = raster_cap(width, height)
    if cap is None:
        return None
    pad = raster_stroke(cap) + HALO_PIXELS + 1
    return (
        int(math.ceil((2 * INSET + TEXT_WIDTH) * cap + pad)),
        int(math.ceil((2 * INSET + TEXT_HEIGHT) * cap + pad)),
    )


def left_out(width, height):
    """What a render says of a raster 'width' by 'height' pixels the line does not fit, or None where it does."""
    if raster_cap(width, height) is not None:
        return None
    return LEFT_OUT % (int(width), int(height), FLOOR_PIXELS)


def raster_stroke(cap):
    """How wide a raster's strokes are, in pixels, at cap height 'cap': STROKE of it, and no less than MIN_STROKE_PIXELS
    where the line is drawn smaller than its legible size to fit."""
    stroke = STROKE * float(cap)
    return max(stroke, MIN_STROKE_PIXELS) if float(cap) < MIN_PIXELS else stroke


def _coverage(lines, width, left, top, size):
    """How much of the strokes 'width' pixels wide along 'lines' covers each pixel of a box: a Pillow 'L' image."""
    from PIL import Image, ImageDraw

    scale = _SUPERSAMPLE
    big = Image.new("L", (size[0] * scale, size[1] * scale), 0)
    draw = ImageDraw.Draw(big)
    radius = width * scale / 2.0
    for line in lines:
        points = [((x - left) * scale, (y - top) * scale) for x, y in line]
        draw.line(points, fill=255, width=max(1, int(round(width * scale))))
        # Round ends and joints, as the drawing's strokes have.
        for x, y in points:
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=255)
    return big.resize(size, Image.BOX)  # pyright: ignore[reportAttributeAccessIssue]  # Pillow sets it at runtime


def masks(width, height):
    """How much of the line, and of the outline around it, covers each pixel of a picture 'width' by 'height' pixels.

    '(left, top, ink, outline)': the corner of the box they are drawn in, and
    over that box the coverage of the strokes and of the strokes HALO_PIXELS
    wider on every side, as Pillow 'L' images, 0 where nothing is and 255 where
    it is wholly; the coverages None where the picture is too small for the line
    ('raster_cap'). Worked out once and laid over as many frames as a video has.
    """
    cap = raster_cap(width, height)
    if cap is None:
        return 0, 0, None, None
    lines = polylines(0, 0, width, height, cap=cap)
    stroke = raster_stroke(cap)
    xs = [x for line in lines for x, _ in line]
    ys = [y for line in lines for _, y in line]
    pad = stroke + HALO_PIXELS + 1
    left = max(0, int(min(xs) - pad))
    top = max(0, int(min(ys) - pad))
    right = min(int(width), int(max(xs) + pad) + 1)
    bottom = min(int(height), int(max(ys) + pad) + 1)
    if right <= left or bottom <= top:
        return left, top, None, None
    size = (right - left, bottom - top)
    return (
        left,
        top,
        _coverage(lines, stroke, left, top, size),
        _coverage(lines, stroke + 2 * HALO_PIXELS, left, top, size),
    )


def mask(width, height):
    """'masks' without the outline: '(left, top, coverage)'."""
    left, top, coverage, _outline = masks(width, height)
    return left, top, coverage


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


def ink(background, strong=False):
    """The colour the line is drawn in on 'background' (an RGB triple, or None for nothing known: transparent).

    The grey wherever it can be read; on a background too close to it, black or
    white, whichever stands out more. 'strong' asks for black or white whatever
    the background: for a line drawn below its legible size, whose strokes cover
    only part of most of the pixels they cross - what is drawn of a grey there is
    a paler grey still, short of the contrast the grey has - and for one with
    something other than the background under it, where the grey on its outline
    is only as readable as it is on the background, and a picture with something
    under the line is no reason for a fainter one.
    """
    if background is None:
        return COLOR
    if not strong and contrast(COLOR, background) >= MIN_CONTRAST:
        return COLOR
    return DARK if contrast(DARK, background) >= contrast(LIGHT, background) else LIGHT


def blend(color, background, coverage):
    """What a pixel 'coverage' (0 to 1) covered by 'color' over 'background' is drawn as."""
    return tuple(c * coverage + b * (1.0 - coverage) for c, b in zip(color, background))


def _background_of(region):
    """What a Pillow image region is drawn on, as one RGB colour - None where it is mostly transparent.

    The colour most of its pixels are, not their mean: a picture whose object
    reaches into the box has its background there all the same, exactly, and a
    mean would be a colour no pixel is - which the outline would then paint over
    the background around every letter, one off here and there.
    """
    if region.mode == "RGBA":
        alpha = region.getchannel("A")
        if sum(alpha.getdata()) < 128 * alpha.size[0] * alpha.size[1]:
            return None
    region = region.convert("RGB")
    counts = region.getcolors(region.size[0] * region.size[1])
    return tuple(float(channel) for channel in max(counts, key=lambda count: count[0])[1])


def _only(region, color, where, tolerance=2):
    """Whether every pixel of a Pillow image region 'where' covers is 'color' (within 'tolerance'), transparent ones aside.

    'where' is a mask of the region's size: the pixels the line draws on, its
    strokes and their outline. A picture whose object comes into the box the line
    is drawn in, between its letters, has nothing under the line - only the
    pixels the line changes are what it is drawn over.
    """
    if color is None:
        return True
    import numpy

    pixels = numpy.asarray(region.convert("RGBA") if region.mode != "RGBA" else region, dtype=numpy.int16)
    covered = numpy.asarray(where) > 0
    seen = pixels[covered & (pixels[:, :, 3] > 0)][:, :3]
    return bool(numpy.all(numpy.abs(seen - numpy.array(color[:3], dtype=numpy.int16)) <= tolerance))


def _as_rgb(color):
    return tuple(int(round(channel)) for channel in color[:3])


def draw_on_image(image, background=None):
    """Draw the line into a Pillow image, in place: True if it was drawn, False if the picture is too small.

    'background' is what the picture was drawn on, '(r, g, b)', where the
    renderer knows it - and every one of PartCAD's does - or None to take it from
    what is under the line (and transparent for a picture mostly transparent
    there). The ink is chosen against it ('ink'), and every stroke is outlined
    HALO_PIXELS wide in it: where that background is under the line the outline
    is no change at all, so the picture is what it was but for the letters, and
    where anything else is - the object, half a picture dark and half light -
    each letter stands on the background it was chosen to be read on. Its mode is
    kept: RGB, RGBA (a transparent PNG) or L.
    """
    from PIL import Image, ImageChops

    left, top, coverage, outline = masks(*image.size)
    if coverage is None:
        return False
    box = (left, top, left + coverage.size[0], top + coverage.size[1])
    region = image.crop(box)
    decided = background if background is not None else _background_of(region)
    # Black or white where it is drawn small, or where anything but the
    # background is under it - under a stroke or its outline, not merely in the
    # box around them: see 'ink'. Only a picture whose background is all there is
    # under the line keeps the grey - which is every picture's line on the
    # background it was drawn on, pixel for pixel as it was.
    assert outline is not None
    footprint = ImageChops.lighter(coverage, outline)
    # There is a cap wherever there is a coverage.
    color = ink(
        decided,
        strong=raster_cap(*image.size) < MIN_PIXELS  # pyright: ignore[reportOptionalOperand]
        or not _only(region, decided, footprint),
    )

    def stamp(rgb):
        if image.mode == "L":
            return Image.new("L", region.size, rgb[0] if len(set(rgb[:3])) == 1 else int(round(_luminance(rgb) * 255)))
        if image.mode == "RGBA":
            return Image.new("RGBA", region.size, _as_rgb(rgb) + (255,))
        return Image.new(image.mode, region.size, _as_rgb(rgb))

    if decided is not None:
        region.paste(stamp(decided), (0, 0), outline)
    region.paste(stamp(color), (0, 0), coverage)
    image.paste(region, box)
    return True


def frame_drawer(width, height, background=None):
    """What draws the line into each frame of a video 'width' by 'height': a function of an RGB numpy array.

    One look for the whole video: the ink and the outline are decided once -
    against 'background', what the frames are drawn on, or where that is not
    said against what is under the line in the first frame - and every frame
    gets the same, so that nothing about the line changes while the object
    moves under it (see 'draw_on_image', which a frame is drawn as). The
    coverages are worked out here, once; each call blends them into the frame
    it is handed, in place, and hands the frame back. None where the frames are
    too small for the line ('raster_cap').
    """
    import numpy

    left, top, coverage, outline = masks(width, height)
    if coverage is None:
        return None
    alpha = numpy.asarray(coverage, dtype=numpy.float32)[:, :, None] / 255.0
    beta = numpy.asarray(outline, dtype=numpy.float32)[:, :, None] / 255.0
    rows, columns = alpha.shape[0], alpha.shape[1]
    small = raster_cap(width, height) < MIN_PIXELS  # pyright: ignore[reportOptionalOperand]  # as there is a coverage
    decided = {}

    def draw(frame):
        region = frame[top : top + rows, left : left + columns, :3].astype(numpy.float32)
        if not decided:
            under = background if background is not None else tuple(region.reshape(-1, 3).mean(axis=0))
            decided["background"] = numpy.array(under, dtype=numpy.float32)
            decided["ink"] = numpy.array(ink(tuple(under), strong=small), dtype=numpy.float32)
        region = region * (1.0 - beta) + decided["background"] * beta
        blended = region * (1.0 - alpha) + decided["ink"] * alpha
        frame[top : top + rows, left : left + columns, :3] = numpy.rint(blended).astype(frame.dtype)
        return frame

    return draw
