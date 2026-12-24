#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a picture of a result or of a run carries beside what it shows: its legend, its colour bar, its sheet.

'render_result.py' draws an analysis's result with a legend (what it is of,
whether the test failed, whether the material did, the scale), and
'render_run.py' lays a simulation's run out on one sheet (its description, the
picture before and after, an arrow between them, and whether its validation
held). Both write their text, bars and arrows with what is here - see
docs/design/export-and-render.md, 5.1 and 5.2.

The text is PartCAD's to compose and these scripts' to draw: a request names
each row and what it is (a title, a line, a verdict that passed or failed),
and what is drawn is exactly those rows, wrapped to the room there is - at a
space, or after a separator inside a name too long for a line - and never cut.
A row is drawn whole or not at all, as the credit line is: where the room
cannot hold every row at a size that is read rather than deciphered, the least
of them are left out, the verdict last, and the picture says so once ('fit',
'left_out_note'). Every row drawn is answered with where it went ('Drawn'), so
that what a picture says can be held to what it was asked to say without
reading pixels back as letters.

The letters are 'stroke_text''s line segments, as the credit line's and a
projection's port names are: no font, the same on every machine. Drawn with
Pillow, four times as large and averaged down, as the credit line is.
"""

from typing import Optional

import stroke_text

# How tall a capital of a line of the legend is, as a share of the picture's
# shorter side, and the least it is drawn at: below that a stroke font is not
# read but deciphered. A title is TITLE_SCALE of it.
CAP_SHARE = 0.022
MIN_CAP = 8.0
# How small a legend is drawn to fit the room it has, at the least: smaller than
# that it would not be read. A legend that does not fit at this leaves rows out
# rather than drawing them smaller or past its box ('fit').
FLOOR_CAP = 6.0
TITLE_SCALE = 1.35
# From one baseline to the next, in cap heights of the row below.
LEADING = 1.9
# The width of a stroke, in cap heights, and the least in pixels.
STROKE = 0.13
MIN_STROKE = 1.2

# How the rows are drawn, by what each is: the ink of each against a light and
# against a dark background. A verdict is green when it passed and red when it
# failed, the way every report colours one; everything else is the text colour.
ROLES = ("title", "subtitle", "line", "passed", "failed", "note")
TEXT_ON_LIGHT = (32, 32, 32)
TEXT_ON_DARK = (232, 232, 232)
QUIET_ON_LIGHT = (96, 96, 96)
QUIET_ON_DARK = (176, 176, 176)
PASSED_ON_LIGHT = (27, 120, 47)
PASSED_ON_DARK = (102, 204, 122)
FAILED_ON_LIGHT = (190, 30, 30)
FAILED_ON_DARK = (255, 112, 102)

_SUPERSAMPLE = 4


def is_dark(background) -> bool:
    """Whether text on 'background' (an RGB triple) is drawn light rather than dark."""
    red, green, blue = (float(channel) for channel in background[:3])
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue < 128


def ink(role, background):
    """The colour a row of 'role' is drawn in on 'background'."""
    dark = is_dark(background)
    if role == "passed":
        return PASSED_ON_DARK if dark else PASSED_ON_LIGHT
    if role == "failed":
        return FAILED_ON_DARK if dark else FAILED_ON_LIGHT
    if role in ("subtitle", "note"):
        return QUIET_ON_DARK if dark else QUIET_ON_LIGHT
    return TEXT_ON_DARK if dark else TEXT_ON_LIGHT


def cap_for(width, height):
    """The cap height of a legend's lines in a picture 'width' by 'height' pixels."""
    return max(CAP_SHARE * min(width, height), MIN_CAP)


def text_width(text, cap) -> float:
    """How wide 'text' is drawn at cap height 'cap', in pixels: its advance, the last glyph's gap included."""
    return stroke_text.width(text) * cap


# Where a word too long for a line may be broken: after one of these, which is
# where a reader expects a name to go on - '//pub/robotics', 'part:face', 'a-b'.
SEPARATORS = "/\\:-_.,;|=+)]}>"


def wrap(text, cap, width):
    """'text' in lines no wider than 'width' at cap height 'cap', or None where it cannot be.

    Broken at a space, and inside a word too long for a line only after a
    separator ('SEPARATORS'): a word that has none where it would have to be
    broken does not fit at this size, and the caller draws smaller or leaves the
    row out - it is never broken mid-word ('//:CANTILEVE' / 'R'). Never shortened:
    every character of 'text' is on one of the lines.
    """
    per_line = max(1, int(width // (stroke_text.ADVANCE / stroke_text.CAP_HEIGHT * cap)))
    lines = []
    for paragraph in stroke_text.clean(str(text).replace("\r\n", "\n")).split("\n"):
        line = ""
        for word in paragraph.split(" "):
            candidate = word if not line else line + " " + word
            if stroke_text.length(candidate) <= per_line:
                line = candidate
                continue
            if line:
                lines.append(line)
            while stroke_text.length(word) > per_line:
                cells = stroke_text.clusters(word)
                cut = max((k + 1 for k in range(per_line) if cells[k] in SEPARATORS), default=0)
                if not cut:
                    return None
                lines.append("".join(cells[:cut]))
                word = "".join(cells[cut:])
            line = word
        lines.append(line)
    return lines


def ellipsized(text, cap, width) -> str:
    """'text' on one line no wider than 'width', cut short at a space and ended with '...' where it has to be."""
    per_line = max(1, int(width // (stroke_text.ADVANCE / stroke_text.CAP_HEIGHT * cap)))
    cells = stroke_text.clusters(" ".join(stroke_text.clean(text).split()))
    if len(cells) <= per_line:
        return "".join(cells)
    room = max(0, per_line - 3)
    head = "".join(cells[:room])
    if " " in head.strip():
        head = head.rstrip()
        head = head[: head.rfind(" ")] if " " in head else head
    return head.rstrip(" ,;:-") + "..."


def _stroke(cap):
    return max(STROKE * cap, MIN_STROKE)


def draw_text(image, text, left, baseline, cap, color):
    """Draw 'text' into the Pillow RGB 'image', its first letter at 'left', on 'baseline'; its box '(l, t, r, b)'."""
    from PIL import Image

    lines = [
        [(left + x * cap, baseline - y * cap) for x, y in polyline] for polyline in stroke_text.polylines(str(text))
    ]
    stroke = _stroke(cap)
    pad = stroke + 1
    if not lines:
        return [int(left), int(baseline - cap), int(left), int(baseline)]
    xs = [x for line in lines for x, _ in line]
    ys = [y for line in lines for _, y in line]
    box = (
        max(0, int(min(xs) - pad)),
        max(0, int(min(ys) - pad)),
        min(image.size[0], int(max(xs) + pad) + 1),
        min(image.size[1], int(max(ys) + pad) + 1),
    )
    if box[2] <= box[0] or box[3] <= box[1]:
        return list(box)
    size = (box[2] - box[0], box[3] - box[1])
    coverage = _coverage(lines, stroke, box[0], box[1], size)
    region = image.crop(box)
    region.paste(Image.new("RGB", size, tuple(int(c) for c in color)), (0, 0), coverage)
    image.paste(region, box)
    return list(box)


def _coverage(lines, width, left, top, size):
    """How much of strokes 'width' pixels wide along 'lines' covers each pixel of a box: a Pillow 'L' image."""
    from PIL import Image, ImageDraw

    scale = _SUPERSAMPLE
    big = Image.new("L", (size[0] * scale, size[1] * scale), 0)
    draw = ImageDraw.Draw(big)
    radius = width * scale / 2.0
    for line in lines:
        points = [((x - left) * scale, (y - top) * scale) for x, y in line]
        if len(points) > 1:
            draw.line(points, fill=255, width=max(1, int(round(width * scale))))
        for x, y in points:
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=255)
    return big.resize(size, Image.BOX)  # pyright: ignore[reportAttributeAccessIssue]


class Drawn:
    """What a picture says and where: every row of text drawn, and every region laid out, by box.

    Answered with the picture ('as_list'), so that a test, and a reader of the
    result, can hold what was drawn to what was asked for.
    """

    def __init__(self):
        self.items = []

    def text(self, text, role, box):
        self.items.append({"text": text, "role": role, "box": [int(v) for v in box]})

    def region(self, name, box):
        self.items.append({"region": name, "box": [int(v) for v in box]})

    def as_list(self):
        return list(self.items)


def rows_height(rows, cap, width) -> float:
    """How tall 'rows' are, wrapped to 'width' at cap height 'cap', drawn by 'draw_rows'; infinite where one cannot be."""
    total = 0.0
    for row in rows:
        size = cap * (TITLE_SCALE if row.get("role") == "title" else 1.0)
        lines = wrap(row.get("text", ""), size, width)
        if lines is None:
            return float("inf")
        total += LEADING * size * len(lines)
    return total


# Which row of a legend goes first where not all of them fit, by what it is:
# notes first, then what it is of beyond its name, then the findings, then the
# failure rows - a material's, an error's - then the title; the verdict, the
# first row that says passed or failed, last of all. Among rows alike, the last.
_KEEP = {"note": 0, "subtitle": 1, "line": 2, "bar": 2.5, "failed": 3, "passed": 3, "title": 4}
VERDICT = 5


def keep_order(items) -> list:
    """The indices of 'items' (rows, or '{"role": "bar"}'), the one to leave out first first."""
    verdict = next((k for k, item in enumerate(items) if item.get("role") in ("passed", "failed")), None)

    def rank(k):
        return VERDICT if k == verdict else _KEEP.get(items[k].get("role") or "line", 2)

    return sorted(range(len(items)), key=lambda k: (rank(k), -k))


def fit(items, height_of, room, cap_max, floor=FLOOR_CAP):
    """The largest cap height, and the items, that fit 'room': '(cap, kept, left_out)', cap None where nothing does.

    Every item kept is drawn whole: 'height_of(items, cap)' says how tall a set
    of them is at a cap height (infinite where one cannot be drawn at it), and a
    set that does not fit at 'floor' - the smallest that is read rather than
    deciphered - loses an item, the least first ('keep_order'), until what is
    left fits. Smaller text before fewer rows: the whole set is tried at every
    size down to the floor before anything is left out.
    """
    order = keep_order(items)
    dropped = set()
    while len(dropped) < len(items):
        kept = [item for k, item in enumerate(items) if k not in dropped]
        cap = max(float(cap_max), floor)
        while True:
            if height_of(kept, cap) <= room:
                return cap, kept, [item for k, item in enumerate(items) if k in dropped]
            if cap <= floor:
                break
            cap = max(floor, cap * 0.92)
        dropped.add(order[len(dropped)])
    return None, [], list(items)


def left_out_note(what, left_out, width, height) -> Optional[str]:
    """What a picture says at INFO of the rows 'left_out' of its 'what' (a legend, a sheet), or None."""
    if not left_out:
        return None
    named = []
    for item in left_out:
        if item.get("role") == "bar":
            named.append("its colour bar")
        else:
            text = " ".join(stroke_text.clean(item.get("text", "")).split())
            named.append("'%s'" % (text if len(text) <= 60 else text[:57] + "..."))
    return "the %s of a picture %d by %d pixels leaves out what it has no room for at a readable size: %s" % (
        what,
        int(width),
        int(height),
        "; ".join(named),
    )


def missing_note(rows) -> Optional[str]:
    """What a picture says at INFO of the characters its rows hold that its letters lack, or None."""
    found = []
    for row in rows:
        for char in stroke_text.missing(row.get("text", "")):
            if char not in found:
                found.append(char)
    if not found:
        return None
    return "the picture's letters lack %s, drawn as a box: %s" % (
        "a character" if len(found) == 1 else "%d characters" % len(found),
        ", ".join("'%s' (%s)" % (char, " ".join("U+%04X" % ord(c) for c in char)) for char in found),
    )


def draw_rows(image, rows, box, cap, background, drawn, align="left"):
    """Draw 'rows' (each '{"text", "role"}') top down inside 'box' (l, t, r, b), wrapped to its width.

    Returns where the next row would go. A row is drawn whole whatever room is
    left: the box says where the text goes and how wide it may be, and the caller
    has made room for 'rows_height' of it ('fit'). A row that cannot be wrapped
    to the width at all is drawn on one line, cut short ('ellipsized').
    """
    left, top, right, _bottom = box
    width = max(1.0, right - left)
    y = float(top)
    for row in rows:
        role = row.get("role") or "line"
        size = cap * (TITLE_SCALE if role == "title" else 1.0)
        color = ink(role, background)
        for line in wrap(row.get("text", ""), size, width) or [ellipsized(row.get("text", ""), size, width)]:
            y += LEADING * size
            baseline = y - (LEADING - 1.0) * size / 2.0
            x = left
            if align == "center":
                x = left + max(0.0, (width - text_width(line, size)) / 2.0)
            drawn.text(line, role, draw_text(image, line, x, baseline, size, color))
    return y


def colour_bar(image, box, stops, drawn, labels=None, cap=None, background=(255, 255, 255), mark=None):
    """A bar of the colour ramp 'stops' (sRGB triples, 0-255, low to high) filling 'box', low on the left.

    'labels' is '(low, high)', the text written under each end, or None: a
    result that does not say what its colours stand for gets a bar with no
    numbers, rather than numbers made up for it. 'mark' is where on the bar a
    limit is, from nought at its low end to one at its high end: drawn as a
    line across it, past each edge, in the ink of a failure.
    """
    from PIL import ImageDraw

    left, top, right, bottom = (int(round(v)) for v in box)
    draw = ImageDraw.Draw(image)
    span = max(1, right - left)
    count = len(stops) - 1
    for x in range(left, right):
        position = (x - left + 0.5) / span * count
        index = min(int(position), count - 1) if count > 0 else 0
        fraction = position - index if count > 0 else 0.0
        a, b = stops[index], stops[min(index + 1, count)]
        color = tuple(int(round(a[c] + (b[c] - a[c]) * fraction)) for c in range(3))
        draw.line([(x, top), (x, bottom - 1)], fill=color)
    outline = ink("note", background)
    draw.rectangle([left, top, right - 1, bottom - 1], outline=outline)
    drawn.region("colour bar", (left, top, right, bottom))
    if mark is not None and 0.0 <= mark <= 1.0:
        x = int(round(left + mark * (right - 1 - left)))
        reach = max(2, int(round((bottom - top) * 0.35)))
        width = max(2, int(round((bottom - top) * 0.12)))
        draw.line([(x, top - reach), (x, bottom - 1 + reach)], fill=ink("failed", background), width=width)
        drawn.region("limit", (x - width, top - reach, x + width, bottom + reach))
    if labels and cap:
        low, high = labels
        baseline = bottom + LEADING * cap
        drawn.text(low, "line", draw_text(image, low, left, baseline, cap, ink("line", background)))
        x = right - text_width(high, cap)
        drawn.text(high, "line", draw_text(image, high, x, baseline, cap, ink("line", background)))


def arrow(image, start, end, width, color):
    """An arrow from 'start' to 'end' (pixels), its shaft 'width' wide, its head at 'end'."""
    from PIL import ImageDraw

    draw = ImageDraw.Draw(image)
    (x0, y0), (x1, y1) = start, end
    length = max(1e-6, ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5)
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    head = min(length * 0.5, width * 4.0)
    base = (x1 - ux * head, y1 - uy * head)
    draw.line([(x0, y0), base], fill=tuple(color), width=max(1, int(round(width))))
    half = head * 0.6
    draw.polygon(
        [(x1, y1), (base[0] - uy * half, base[1] + ux * half), (base[0] + uy * half, base[1] - ux * half)],
        fill=tuple(color),
    )


def fitted(picture, width, height, background):
    """'picture' (a Pillow image) scaled to fit 'width' by 'height', its shape kept, centred on 'background'.

    Answers the image and the box the picture took in it.
    """
    from PIL import Image

    width, height = int(width), int(height)
    scale = min(width / float(picture.size[0]), height / float(picture.size[1]))
    size = (max(1, int(round(picture.size[0] * scale))), max(1, int(round(picture.size[1] * scale))))
    canvas = Image.new("RGB", (width, height), tuple(int(c) for c in background))
    scaled = (
        picture.convert("RGB")
        if picture.size == size
        else picture.convert("RGB").resize(size, Image.LANCZOS)  # pyright: ignore[reportAttributeAccessIssue]
    )
    left, top = (width - size[0]) // 2, (height - size[1]) // 2
    canvas.paste(scaled, (left, top))
    return canvas, (left, top, left + size[0], top + size[1])
