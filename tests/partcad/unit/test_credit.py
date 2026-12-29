#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'Rendered by PartCAD': specification 12 of docs/design/export-and-render.md.

"A png, a jpeg, a rendered svg or dxf and every frame of a video carries
'Rendered by PartCAD'. A raster carries it in its bottom left corner, and with
--no-credit is the same in every other pixel; a vector file carries it in a strip
under the drawing: every element of the drawing is the same, and the canvas is
taller by the strip the line stands in." So what is pinned here is, for each kind
of picture, that the line is there with 'credit' and not without, and that
nothing else differs: on the module's own geometry, and on real pictures - an
SVG, a DXF, a shaded PNG and a JPEG drawn here, and a PNG of lines drawn in a
sandbox the way a run draws it, since what rasterizes lines (svglib, reportlab)
is in the sandbox and not in this interpreter. And that it can be read: never
cut off, drawn smaller in a small picture down to a floor and left out below it,
and in a colour that stands out from what it is drawn on.
"""

import asyncio
import os
import sys
import tempfile

import numpy as np
import pytest

import partcad as pc
from partcad import output

RENDER_DIR = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
WRAPPERS_DIR = os.path.join(os.path.dirname(pc.__file__), "wrappers")
for directory in (WRAPPERS_DIR, RENDER_DIR):
    if directory not in sys.path:
        sys.path.append(directory)

import credit  # noqa: E402
import wrapper_common  # noqa: E402

# --------------------------------------------------------------------------- #
# Where it goes                                                               #
# --------------------------------------------------------------------------- #


def _bounds(lines):
    xs = [x for line in lines for x, _ in line]
    ys = [y for line in lines for _, y in line]
    return min(xs), min(ys), max(xs), max(ys)


def test_it_is_in_the_bottom_left_corner_of_the_picture_with_y_either_way():
    left, top, right, bottom = _bounds(credit.polylines(10, 20, 400, 300))
    cap = credit.cap_height(400, 300)
    assert cap == pytest.approx(0.016 * 300)
    assert left == pytest.approx(10 + cap) and right < 10 + 400 / 2
    assert bottom == pytest.approx(20 + 300 - cap) and top >= 20 + 300 - 3 * cap

    # The same corner, measured from the bottom edge upwards.
    left, low, right, high = _bounds(credit.polylines(10, 20, 400, 300, y_down=False))
    assert left == pytest.approx(10 + cap)
    assert low == pytest.approx(20 + cap) and high <= 20 + 3 * cap


def test_it_is_as_large_against_the_picture_whatever_its_size():
    small = _bounds(credit.polylines(0, 0, 512, 512))
    large = _bounds(credit.polylines(0, 0, 1080, 1920))
    assert (small[2] - small[0]) / 512 == pytest.approx((large[2] - large[0]) / 1080)


def _credit_numbers(element):
    numbers = [
        float(value)
        for pair in element.split(' d="')[1].split('"')[0].split()
        if "," in pair
        for value in pair.split(",")
    ]
    return numbers[0::2], numbers[1::2]


def test_an_svg_grows_downward_by_a_strip_and_keeps_everything_in_it(tmp_path):
    path = tmp_path / "drawing.svg"
    original = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<svg width="100mm" height="50mm" viewBox="-5 -10 100 50" xmlns="http://www.w3.org/2000/svg">\n'
        '  <g id="Visible"><path d="M 0,0 L 10,10" /></g>\n'
        "</svg>\n"
    )
    path.write_text(original, encoding="utf-8")

    assert wrapper_common.draw_credit_svg(str(path))

    written = path.read_text(encoding="utf-8")
    strip, cap = credit.strip(100, 50)
    assert strip == pytest.approx(3 * cap) and cap == pytest.approx(0.016 * 50)
    taller = 50 + strip
    element = credit.svg_element(-5, -10, 100, 50)
    expected = original.replace('viewBox="-5 -10 100 50"', 'viewBox="-5 -10 100 %s"' % credit._precise(taller))
    expected = expected.replace('height="50mm"', 'height="%smm"' % credit._precise(taller))
    assert written == expected.replace("</svg>", "  %s\n</svg>" % element)
    # Under the drawing, in the strip: from its left edge, below its bottom.
    xs, ys = _credit_numbers(element)
    assert min(xs) > -5 and max(xs) < -5 + 100
    assert min(ys) > -10 + 50 and max(ys) < -10 + taller


def test_an_svg_with_no_viewbox_is_left_as_it_is(tmp_path):
    path = tmp_path / "drawing.svg"
    path.write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8")
    assert not wrapper_common.draw_credit_svg(str(path))
    assert path.read_text(encoding="utf-8") == '<svg xmlns="http://www.w3.org/2000/svg"></svg>'


def test_a_dxf_grows_downward_by_its_strip_in_the_lines_own_colour():
    import ezdxf
    import ezdxf.bbox

    document = ezdxf.new()
    document.modelspace().add_line((0, 0), (200, 100))
    before = ezdxf.bbox.extents(document.modelspace())

    assert wrapper_common.draw_credit_dxf(document, (0, 0, 200, 100))

    polylines = document.modelspace().query("LWPOLYLINE")
    assert len(polylines) > 10
    assert all(entity.dxf.true_color == ezdxf.colors.rgb2int(credit.COLOR) for entity in polylines)
    after = ezdxf.bbox.extents(polylines)
    _, cap = credit.strip(200, 100)
    # Below what is drawn, from its left edge, as long as the drawing is wide.
    assert after.extmax.y == pytest.approx(before.extmin.y - cap)
    assert after.extmin.y == pytest.approx(before.extmin.y - 2 * cap)
    assert after.extmin.x == pytest.approx(cap) and after.extmax.x < before.extmax.x
    line = document.modelspace().query("LINE")[0]
    assert (tuple(line.dxf.start)[:2], tuple(line.dxf.end)[:2]) == ((0, 0), (200, 100))


# --------------------------------------------------------------------------- #
# A raster: nothing but its own pixels change                                 #
# --------------------------------------------------------------------------- #


def _changed(before, after):
    changed = (np.asarray(before) != np.asarray(after)).any(axis=-1)
    ys, xs = np.nonzero(changed)
    return changed.sum(), (xs.min(), ys.min(), xs.max(), ys.max()) if len(xs) else None


@pytest.mark.parametrize("mode, background", [("RGB", (255, 255, 255)), ("RGBA", (255, 255, 255, 0))])
def test_a_picture_changes_only_in_the_corner(mode, background):
    from PIL import Image

    image = Image.new(mode, (512, 512), background)
    before = np.asarray(image).copy()

    wrapper_common.draw_credit_image(image)

    count, (left, top, right, bottom) = _changed(before, image)
    assert count > 100
    assert left < 20 and right < 256 and top > 512 - 3 * 0.075 * 512 and bottom < 512
    if mode == "RGBA":
        # Drawn opaque, on a background that stays transparent everywhere else.
        alpha = np.asarray(image)[:, :, 3]
        assert alpha.max() == 255 and (alpha[:top, :] == 0).all()


def test_every_frame_of_a_video_changes_only_in_the_corner():
    draw = wrapper_common.credit_frame_drawer(1080, 1920)
    frame = np.full((1920, 1080, 3), 31, np.uint8)
    before = frame.copy()

    drawn = draw(frame)

    count, (left, top, right, bottom) = _changed(before, drawn)
    assert count > 100 and right < 540 and top > 1800
    # The same line on the next one, worked out once.
    assert (draw(before.copy()) == drawn).all()


def test_it_is_drawn_at_its_legible_size_where_a_fraction_of_the_picture_would_be_smaller():
    # 1.6% of 384 is 6.1 pixels; a capital is drawn 7 high, the least that reads.
    assert credit.raster_cap(512, 384) == pytest.approx(7.0)
    assert credit.raster_cap(1920, 1080) == pytest.approx(0.016 * 1080)


def test_a_small_picture_has_it_smaller_and_whole():
    from PIL import Image

    image = Image.new("RGB", (96, 96), (255, 255, 255))
    before = np.asarray(image).copy()

    wrapper_common.draw_credit_image(image)

    count, (left, top, right, bottom) = _changed(before, image)
    cap = credit.raster_cap(96, 96)
    assert credit.FLOOR_PIXELS <= cap < 7.0
    # Never cut off: inside the picture on every side, the last letter included.
    assert count > 20 and left > 0 and top > 0 and right < 95 and bottom < 95
    assert right - left >= credit.TEXT_WIDTH * cap - 1
    assert wrapper_common.credit_left_out(96, 96) is None


@pytest.mark.parametrize("size", [(64, 64), (32, 32), (640, 8)])
def test_a_picture_too_small_for_it_is_left_without_it_and_says_so(size):
    from PIL import Image

    image = Image.new("RGB", size, (255, 255, 255))
    before = np.asarray(image).copy()

    wrapper_common.draw_credit_image(image)

    assert (np.asarray(image) == before).all()
    said = wrapper_common.credit_left_out(*size)
    assert said and "%d by %d" % size in said
    assert wrapper_common.credit_frame_drawer(*size)(before.copy()).tolist() == before.tolist()


def _inked(image, background):
    """The pixels the line changed, and the one farthest from the background (the ink, where it covers wholly)."""
    pixels = np.asarray(image)[:, :, :3].reshape(-1, 3).astype(int)
    changed = pixels[(pixels != np.array(background[:3])).any(axis=1)]
    farthest = changed[np.abs(changed - np.array(background[:3])).sum(axis=1).argmax()]
    return len(changed), tuple(int(channel) for channel in farthest)


@pytest.mark.parametrize(
    "background, color",
    [
        ((255, 255, 255), credit.COLOR),  # the white a picture defaults to
        ((31, 31, 31), credit.COLOR),  # a video's #1F1F1F
        ((128, 128, 128), credit.DARK),  # '--background "#808080"': the grey would not show
        ((96, 96, 96), credit.LIGHT),
        ((176, 176, 176), credit.DARK),
    ],
)
def test_it_is_drawn_in_a_colour_that_stands_out_from_what_it_is_drawn_on(background, color):
    """Grey on the backgrounds the built-in types default to, so that what was rendered does not move."""
    from PIL import Image

    image = Image.new("RGB", (1920, 1080), background)

    wrapper_common.draw_credit_image(image)

    count, ink = _inked(image, background)
    assert count > 500 and ink == color
    assert credit.ink(background) == color
    frame = np.full((1080, 1920, 3), background, np.uint8)
    assert _inked(wrapper_common.credit_frame_drawer(1920, 1080)(frame), background)[1] == color


def test_on_a_transparent_picture_it_is_grey():
    from PIL import Image

    image = Image.new("RGBA", (1920, 1080), (128, 128, 128, 0))
    wrapper_common.draw_credit_image(image)
    pixels = np.asarray(image)
    opaque = pixels[pixels[:, :, 3] == 255][:, :3]
    assert len(opaque) > 100 and {tuple(int(channel) for channel in pixel) for pixel in opaque} == {credit.COLOR}


# --------------------------------------------------------------------------- #
# Real pictures                                                               #
# --------------------------------------------------------------------------- #


def _box():
    import build123d as b3d

    return b3d.Box(40, 20, 10).wrapped


def _differing(path_with, path_without):
    from PIL import Image

    with Image.open(path_with) as one, Image.open(path_without) as other:
        a = np.asarray(one.convert("RGBA")).astype(int)
        b = np.asarray(other.convert("RGBA")).astype(int)
    assert a.shape == b.shape
    return _changed(a, b), a.shape


def test_a_shaded_picture_is_the_same_in_every_other_pixel(tmp_path):
    import render_png

    request = {"wrapped": _box(), "style": "shaded", "size": "512x384", "antialias": 1}
    for name, wanted in (("with", True), ("without", False)):
        result = render_png.process(str(tmp_path / ("%s.png" % name)), {**request, "credit": wanted})
        assert result["success"], result.get("exception")

    (count, (left, top, right, bottom)), (height, width, _) = _differing(
        tmp_path / "with.png", tmp_path / "without.png"
    )
    assert count > 50
    # In the bottom left corner, inside the margin the object is framed in.
    assert right < width / 2 and top > height * (1 - 0.075)


def test_a_shaded_picture_on_a_grey_background_carries_it_in_black(tmp_path):
    import render_png

    request = {"wrapped": _box(), "style": "shaded", "size": "512x384", "antialias": 1, "background": "#808080"}
    for name, wanted in (("with", True), ("without", False)):
        result = render_png.process(str(tmp_path / ("%s.png" % name)), {**request, "credit": wanted})
        assert result["success"], result.get("exception")

    from PIL import Image

    with Image.open(tmp_path / "with.png") as one, Image.open(tmp_path / "without.png") as other:
        a, b = np.asarray(one.convert("RGB")).astype(int), np.asarray(other.convert("RGB")).astype(int)
    changed = (a != b).any(axis=-1)
    assert changed.sum() > 50
    # Darker than the grey wherever it is drawn: black, blended into grey.
    assert (a[changed].sum(axis=1) < b[changed].sum(axis=1)).all()


def test_a_jpeg_is_the_same_but_for_the_corner(tmp_path):
    import render_jpeg

    request = {"wrapped": _box(), "style": "shaded", "size": "512x384", "antialias": 1}
    for name, wanted in (("with", True), ("without", False)):
        result = render_jpeg.process(str(tmp_path / ("%s.jpg" % name)), {**request, "credit": wanted})
        assert result["success"], result.get("exception")

    (count, (left, top, right, bottom)), (height, width, _) = _differing(
        tmp_path / "with.jpg", tmp_path / "without.jpg"
    )
    assert count > 50
    # A JPEG is coded in blocks of eight: whatever moved is in the blocks the line is in.
    assert right < width / 2 and top >= int(height * (1 - 0.075)) // 8 * 8 - 8


def _without_the_line(text):
    start = text.index('  <path id="partcad-credit"')
    end = text.index("\n", start) + 1
    return text[:start] + text[end:]


def test_a_drawing_is_the_same_but_for_the_line_and_its_strip(tmp_path):
    import re

    import render_svg

    for name, wanted in (("with", True), ("without", False)):
        result = render_svg.process(str(tmp_path / ("%s.svg" % name)), {"wrapped": _box(), "credit": wanted})
        assert result["success"], result.get("exception")

    with_line = (tmp_path / "with.svg").read_text(encoding="utf-8")
    without = (tmp_path / "without.svg").read_text(encoding="utf-8")
    assert 'id="partcad-credit"' in with_line and "partcad-credit" not in without

    def box(text):
        return [float(value) for value in re.search(r'viewBox="([^"]+)"', text).group(1).split()]

    def stated_height(text):
        return float(re.search(r'<svg[^>]*\sheight="([0-9.]+)mm"', text).group(1))

    (left, top, width, height), (left2, top2, width2, taller) = box(without), box(with_line)
    strip, _ = credit.strip(width, height)
    assert (left2, top2, width2) == (left, top, width) and taller == pytest.approx(height + strip, abs=1e-3)
    assert stated_height(with_line) / stated_height(without) == pytest.approx(taller / height, rel=1e-6)
    # Every element of the drawing the same: put the canvas back and take the line out.
    restored = re.sub(r'viewBox="[^"]+"', 'viewBox="%s"' % re.search(r'viewBox="([^"]+)"', without).group(1), with_line)
    restored = re.sub(
        r'(<svg[^>]*\s)height="[^"]+"',
        r'\g<1>height="%smm"' % re.search(r'<svg[^>]*\sheight="([0-9.]+)mm"', without).group(1),
        restored,
    )
    assert _without_the_line(restored) == without


def test_a_dxf_is_the_same_but_for_the_line_and_its_strip(tmp_path):
    import ezdxf
    import ezdxf.bbox
    import render_dxf

    documents = {}
    for name, wanted in (("with", True), ("without", False)):
        path = str(tmp_path / ("%s.dxf" % name))
        result = render_dxf.process(path, {"wrapped": _box(), "credit": wanted, "reproducible": True})
        assert result["success"], result.get("exception")
        documents[name] = ezdxf.readfile(path)

    line = [entity for entity in documents["with"].modelspace() if entity.dxftype() == "LWPOLYLINE"]
    drawn = [entity for entity in documents["with"].modelspace() if entity.dxftype() != "LWPOLYLINE"]
    assert len(line) > 10 and len(drawn) == len(list(documents["without"].modelspace()))
    before = ezdxf.bbox.extents(documents["without"].modelspace())
    after = ezdxf.bbox.extents(documents["with"].modelspace())
    assert after.extmax.isclose(before.extmax) and after.extmin.x == pytest.approx(before.extmin.x)
    assert after.extmin.y < before.extmin.y
    assert ezdxf.bbox.extents(line).extmax.y < before.extmin.y


@pytest.mark.slow
@pytest.mark.parametrize("format_name", ["png", "jpeg"])
@pytest.mark.parametrize("style", ["lines", "shaded"])
def test_a_png_drawn_as_a_run_draws_it_is_the_same_in_every_other_pixel(style, format_name):
    """Specification 12 end to end: the sandbox, the declared file type and '--no-credit' as the daemon hands it on.

    Both rasters in both styles: a picture of lines is drawn through renderPM,
    whose hook ('preConvertCB') is what draws the line, and the JPEG's is set
    apart from the PNG's.
    """
    ctx = pc.Context("examples")
    bolt = ctx.get_part("//feature_export:bolt")
    assert bolt is not None
    with tempfile.TemporaryDirectory(prefix="partcad-credit-") as directory:
        paths = {}
        for name, extra in (("with", {}), ("without", {output.CREDIT_KEY: False})):
            paths[name] = os.path.join(directory, "%s.%s" % (name, "jpg" if format_name == "jpeg" else "png"))
            asyncio.run(bolt.render_async(ctx, format_name, filepath=paths[name], style=style, **extra))
            assert os.path.exists(paths[name]), name

        (count, (left, top, right, bottom)), (height, width, _) = _differing(paths["with"], paths["without"])
    assert count > 50
    # A JPEG is coded in blocks of eight: what moved is in the blocks the line is in.
    slack = 9 if format_name == "jpeg" else 1
    assert right < width / 2 + slack and top > height * (1 - 0.075) - slack


@pytest.mark.slow
@pytest.mark.parametrize("credit_argument, carries", [(None, True), (False, False)])
def test_a_picture_drawn_somewhere_carries_the_line_unless_its_caller_says_no(credit_argument, carries):
    """'render_svg_somewhere_async(credit=False)': what an instruction book and a thumbnail draw has no line."""
    ctx = pc.Context("examples")
    bolt = ctx.get_part("//feature_export:bolt")
    with tempfile.TemporaryDirectory(prefix="partcad-credit-") as directory:
        path = os.path.join(directory, "bolt.svg")
        asyncio.run(bolt.render_svg_somewhere_async(ctx=ctx, filepath=path, credit=credit_argument))
        with open(path, encoding="utf-8") as f:
            assert ('id="partcad-credit"' in f.read()) == carries


# --- A drawing flat in one direction (the review of the stage-2 fixes, F9) -----------


def _line(vertical):
    import build123d as b3d

    end = (0, 80, 0) if vertical else (80, 0, 0)
    return b3d.Edge.make_line((0, 0, 0), end).wrapped


def _credit_caps_dxf(path):
    """The cap height the DXF's credit line was drawn at: its polylines' height over the text's."""
    import ezdxf

    lines = [e for e in ezdxf.readfile(path).modelspace() if e.dxftype() == "LWPOLYLINE"]
    ys = [point[1] for line in lines for point in line.get_points("xy")]
    return (max(ys) - min(ys)) / credit.TEXT_HEIGHT if ys else None


@pytest.mark.cad
@pytest.mark.parametrize("vertical", [False, True], ids=["horizontal", "vertical"])
def test_a_line_s_dxf_has_the_credit_sized_from_a_quarter_of_its_length_as_its_svg_does(tmp_path, vertical):
    """A DXF as flat as a line got no credit, silently; its SVG had one sized from the stroke around it.

    Sized from a quarter of its length (the rule of the review of stage 3 part A), and the canvas wider where
    the line needs it - a vertical line's drawing is no wider than its stroke.
    """
    import re

    import render_dxf
    import render_svg

    request = {"wrapped": _line(vertical), "credit": True, "viewport_origin": [0, 0, 100], "viewport_up": [0, 1, 0]}
    dxf, svg = str(tmp_path / "line.dxf"), str(tmp_path / "line.svg")
    assert render_dxf.process(dxf, dict(request))["success"]
    assert render_svg.process(svg, {**request, "scale": 1.0})["success"]

    expected = credit.CAP_HEIGHT * 80 * credit.LONGER_SHARE
    assert _credit_caps_dxf(dxf) == pytest.approx(expected, rel=0.05)
    text = open(svg, encoding="utf-8").read()
    assert 'id="partcad-credit"' in text or "partcad-credit" in text
    path = re.search(r'<path[^>]*partcad-credit[^>]*\bd="([^"]+)"|<path[^>]*\bd="([^"]+)"[^>]*partcad-credit', text)
    numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", next(group for group in path.groups() if group))]
    ys = numbers[1::2]
    assert (max(ys) - min(ys)) / credit.TEXT_HEIGHT == pytest.approx(expected, rel=0.05)
    # The whole line is on the canvas: the viewBox reaches past its last letter.
    left, _top, width, _height = (float(n) for n in re.search(r'viewBox="([^"]+)"', text).group(1).split())
    assert left + width >= max(numbers[0::2])
    if vertical:
        assert width >= credit.strip_width(expected) - 1e-6


@pytest.mark.cad
def test_a_drawing_of_a_point_has_no_credit_and_says_so(tmp_path):
    import build123d as b3d
    import render_dxf

    result = render_dxf.process(str(tmp_path / "point.dxf"), {"wrapped": b3d.Vertex(1, 2, 3).wrapped, "credit": True})

    assert any("no extent to size the credit line from" in warning for warning in result.get("warnings") or []) or (
        not result["success"]
    )


def test_a_side_is_one_only_where_it_is_more_than_the_stroke_around_it():
    assert credit.extent(80, 0) == 80
    assert credit.extent(0, 80) == 80
    assert credit.extent(80, 0.5, flat=0.5) == 80
    assert credit.extent(80, 30, flat=0.5) == 30
    assert credit.extent(0, 0) == 0


# --- Readable on what it is drawn over (the review of the stage-2 fixes, F5 and F8) ---


def _pixels(image):
    return np.asarray(image.convert("RGB"), dtype=np.float64)


def _letters_against_outline(picture, width, height, columns=None):
    """The least contrast of a letter against what stands around it, read off the pixels.

    Letter by letter - in windows a cap height and a half wide along the line,
    in 'columns' of its box or all of it - the strongest pixel the strokes cover
    against the median of the pixels only the outline covers: the "strongest
    drawn pixel" the review measured, which is what makes a letter a letter.
    """
    left, top, ink_cover, outline_cover = credit.masks(width, height)
    ink_cover = np.asarray(ink_cover, dtype=np.float64) / 255.0
    outline_only = (np.asarray(outline_cover, dtype=np.float64) / 255.0 >= 0.99) & (ink_cover == 0)
    box = _pixels(picture)[top : top + ink_cover.shape[0], left : left + ink_cover.shape[1]]
    span = range(ink_cover.shape[1])[columns] if columns is not None else range(ink_cover.shape[1])
    window = max(2, int(round(1.5 * credit.raster_cap(width, height))))
    worst = None
    for start in range(span.start, span.stop, window):
        stop = min(start + window, span.stop)
        inked = ink_cover[:, start:stop] > 0
        around = outline_only[:, start:stop]
        if not inked.any() or not around.any():
            continue
        ring = tuple(np.median(box[:, start:stop][around], axis=0))
        strongest = max(credit.contrast(tuple(pixel), ring) for pixel in box[:, start:stop][inked])
        worst = strongest if worst is None else min(worst, strongest)
    return worst


def test_r1_a_picture_dark_on_one_side_and_light_on_the_other_is_read_on_both(tmp_path):
    """The ink was one colour from the mean under the box: black on the left half, and 'RENDERED' gone into it."""
    from PIL import Image

    width, height = 1024, 256
    picture = Image.new("RGB", (width, height), (255, 255, 255))
    left, top, ink_cover, _ = credit.masks(width, height)
    middle = left + ink_cover.size[0] // 2
    picture.paste((0, 0, 0), (0, 0, middle, height))

    assert credit.draw_on_image(picture)

    half = ink_cover.size[0] // 2
    assert _letters_against_outline(picture, width, height, slice(0, half)) >= credit.MIN_CONTRAST
    assert _letters_against_outline(picture, width, height, slice(half, None)) >= credit.MIN_CONTRAST


def test_r1_an_object_under_the_line_does_not_make_it_unreadable():
    """A goldenrod part under grey letters was about 1.9:1; the outline puts the background they were chosen on back."""
    from PIL import Image

    width, height = 200, 40
    picture = Image.new("RGB", (width, height), (255, 255, 255))
    picture.paste((218, 165, 32), (0, 0, width, height))

    assert credit.draw_on_image(picture, background=(255, 255, 255))

    assert _letters_against_outline(picture, width, height) >= credit.MIN_CONTRAST


def test_r1_without_a_background_said_it_is_decided_from_what_is_under_the_line_not_the_whole_picture():
    from PIL import Image

    width, height = 1024, 512
    picture = Image.new("RGB", (width, height), (255, 255, 255))
    left, top, ink_cover, _ = credit.masks(width, height)
    picture.paste((10, 10, 10), (left, top, left + ink_cover.size[0], top + ink_cover.size[1]))

    assert credit.draw_on_image(picture)

    assert _letters_against_outline(picture, width, height) >= credit.MIN_CONTRAST
    # Decided on what is under the line, not on the white of the rest: the outline
    # is the box's own colour, so nothing but the letters changed in it.
    _, _, ink_cover, outline_cover = credit.masks(width, height)
    outline_only = (np.asarray(outline_cover) > 0) & (np.asarray(ink_cover) == 0)
    box = _pixels(picture)[top : top + ink_cover.size[1], left : left + ink_cover.size[0]]
    assert np.all(np.abs(box[outline_only] - 10.0) <= 1.0)


@pytest.mark.parametrize("background", [(255, 255, 255), (31, 31, 31)], ids=["white", "video"])
def test_r4_on_the_background_a_picture_was_drawn_on_only_the_letters_change(background):
    """The outline is the background's own colour: where the background is under it, it is no change at all."""
    from PIL import Image

    width, height = 1024, 768
    picture = Image.new("RGB", (width, height), background)
    before = _pixels(picture)
    credit.draw_on_image(picture, background=background)
    after = _pixels(picture)

    left, top, ink_cover, _ = credit.masks(width, height)
    ink_cover = np.asarray(ink_cover, dtype=np.float64) / 255.0
    changed = np.any(after != before, axis=2)
    expected = np.zeros_like(changed)
    expected[top : top + ink_cover.shape[0], left : left + ink_cover.shape[1]] = ink_cover > 0
    assert not np.any(changed & ~expected)
    # And each inked pixel is the ink over the background by its coverage, as it always was.
    color = credit.ink(background)
    box = after[top : top + ink_cover.shape[0], left : left + ink_cover.shape[1]]
    drawn = np.array([credit.blend(color, background, c) for c in ink_cover.ravel()]).reshape(box.shape)
    assert np.all(np.abs(box - np.rint(drawn)) <= 1.0)


def _object_in_the_box(width, height, under_the_line):
    """A white picture with the object's pixels in the line's box: under a stroke or its outline, or only between them."""
    from PIL import Image

    picture = Image.new("RGB", (width, height), (255, 255, 255))
    left, top, ink_cover, outline_cover = credit.masks(width, height)
    footprint = (np.asarray(ink_cover) > 0) | (np.asarray(outline_cover) > 0)
    rows, columns = np.nonzero(footprint if under_the_line else ~footprint)
    for row, column in list(zip(rows, columns))[:: max(1, len(rows) // 40)]:
        picture.putpixel((left + int(column), top + int(row)), (218, 165, 32))
    return picture


def test_r4_an_object_in_the_box_but_under_no_stroke_is_not_under_the_line():
    """The examples' cube reaches into the box between the letters: that kept the grey before, and is to keep it."""
    width, height = 170, 192
    picture = _object_in_the_box(width, height, under_the_line=False)
    before = _pixels(picture)
    credit.draw_on_image(picture, background=(255, 255, 255))
    after = _pixels(picture)

    left, top, ink_cover, _ = credit.masks(width, height)
    ink_cover = np.asarray(ink_cover, dtype=np.float64) / 255.0
    changed = np.any(after != before, axis=2)
    inked = np.zeros_like(changed)
    inked[top : top + ink_cover.shape[0], left : left + ink_cover.shape[1]] = ink_cover > 0
    assert not np.any(changed & ~inked)
    box = after[top : top + ink_cover.shape[0], left : left + ink_cover.shape[1]]
    white = (255.0, 255.0, 255.0)
    drawn = np.array([credit.blend(credit.COLOR, white, c) for c in ink_cover.ravel()]).reshape(box.shape)
    assert np.all(np.abs(box[ink_cover > 0] - np.rint(drawn[ink_cover > 0])) <= 1.0)


def test_r4_unsaid_the_background_is_the_colour_most_of_the_box_is_not_their_mean():
    """A transparent PNG says no background: the cube's pixels in the box moved the mean, and the outline painted it."""
    width, height = 170, 192
    said = _object_in_the_box(width, height, under_the_line=False)
    unsaid = said.copy()
    credit.draw_on_image(said, background=(255, 255, 255))
    credit.draw_on_image(unsaid)
    assert np.array_equal(_pixels(said), _pixels(unsaid))


def test_r1_an_object_under_a_stroke_or_its_outline_is_under_the_line():
    width, height = 170, 192
    picture = _object_in_the_box(width, height, under_the_line=True)
    credit.draw_on_image(picture, background=(255, 255, 255))

    left, top, ink_cover, _ = credit.masks(width, height)
    ink_cover = np.asarray(ink_cover, dtype=np.float64) / 255.0
    box = _pixels(picture)[top : top + ink_cover.shape[0], left : left + ink_cover.shape[1]]
    strongest = min(box[ink_cover > 0], key=lambda pixel: credit._luminance(pixel))
    assert credit._as_rgb(strongest) == credit._as_rgb(credit.DARK)
    assert _letters_against_outline(picture, width, height) >= credit.MIN_CONTRAST


def test_r3_at_the_smallest_size_what_is_drawn_meets_the_contrast():
    """At the 4-pixel floor the strongest pixel was 3.2:1 on white and the median inked one 1.4:1."""
    from PIL import Image

    width = height = 72
    assert credit.raster_cap(width, height) < credit.MIN_PIXELS
    picture = Image.new("RGB", (width, height), (255, 255, 255))
    credit.draw_on_image(picture, background=(255, 255, 255))

    left, top, ink_cover, _ = credit.masks(width, height)
    ink_cover = np.asarray(ink_cover, dtype=np.float64) / 255.0
    box = _pixels(picture)[top : top + ink_cover.shape[0], left : left + ink_cover.shape[1]]
    white = (255.0, 255.0, 255.0)
    strongest = min(box[ink_cover > 0], key=lambda pixel: credit._luminance(pixel))
    assert credit.contrast(tuple(strongest), white) >= credit.MIN_CONTRAST
    median = np.median(box[ink_cover >= 0.5], axis=0)
    assert credit.contrast(tuple(median), white) >= credit.MIN_CONTRAST


def test_r2_one_video_has_one_look_and_is_read_when_something_moves_under_it():
    """The look was decided per frame - grey, white or black by how much object was under the box - and flipped."""
    width, height = 640, 360
    background = (31, 31, 31)
    draw = credit.frame_drawer(width, height, background)
    left, top, ink_cover, _ = credit.masks(width, height)
    inked = np.asarray(ink_cover) >= 128

    inks = []
    for covered in (0.0, 0.2, 0.5, 0.8, 1.0):
        frame = np.full((height, width, 3), background, dtype=np.uint8)
        # An object passing under the line, from the left.
        frame[:, : int(left + covered * ink_cover.size[0])] = (218, 165, 32)
        draw(frame)
        box = frame[top : top + ink_cover.size[1], left : left + ink_cover.size[0]].astype(np.float64)
        inks.append(tuple(np.median(box[inked], axis=0)))
        assert _letters_against_outline_array(frame, width, height) >= credit.MIN_CONTRAST

    assert len(set(inks)) == 1


def _letters_against_outline_array(frame, width, height):
    from PIL import Image

    return _letters_against_outline(Image.fromarray(frame, "RGB"), width, height)


def test_a_frame_drawer_without_a_background_decides_on_its_first_frame_and_keeps_it():
    width, height = 640, 360
    draw = credit.frame_drawer(width, height)
    left, top, ink_cover, _ = credit.masks(width, height)
    inked = np.asarray(ink_cover) >= 128
    first = np.full((height, width, 3), 255, dtype=np.uint8)
    later = np.full((height, width, 3), 20, dtype=np.uint8)

    draw(first)
    draw(later)

    def ink_of(frame):
        box = frame[top : top + ink_cover.size[1], left : left + ink_cover.size[0]].astype(np.float64)
        return tuple(np.median(box[inked], axis=0))

    assert ink_of(first) == ink_of(later)


# --- The vector rule of the review of stage 3 part A (Q9 (c)) ------------------------


@pytest.mark.parametrize(
    "width, height, flat, sized",
    [
        (100, 100, 0, 100),
        (400, 200, 0, 200),
        # Flatter than four to one: a quarter of the longer side.
        (400, 50, 0, 100),
        (50, 400, 0, 100),
        # A true line falls under the same rule.
        (80, 0, 0, 20),
        (0, 80, 0, 20),
        (80, 0.5, 0.5, 20),
        (0, 0, 0, 0),
        (0.5, 0.5, 0.5, 0),
    ],
)
def test_a_drawing_is_sized_from_its_smaller_side_and_no_less_than_a_quarter_of_its_longer(width, height, flat, sized):
    assert credit.drawing_extent(width, height, flat) == pytest.approx(sized)


def test_a_picture_is_still_sized_from_its_shorter_side():
    """The rule is a drawing's: a raster banner keeps the size it had."""
    assert credit.cap_height(1920, 200) == pytest.approx(credit.CAP_HEIGHT * 200)


def test_a_drawing_narrower_than_its_line_grows_to_the_right_and_nothing_in_it_moves():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="2mm" height="100mm" viewBox="-1 0 2 100">'
        '<g><path d="M 0,0 L 0,100" stroke-width="0.1" /></g></svg>'
    )

    credited = credit.with_strip(svg)

    import re

    extra, cap = credit.strip(2, 100, 0.1)
    left, top, width, height = (float(n) for n in re.search(r'viewBox="([^"]+)"', credited).group(1).split())
    assert (left, top) == (-1, 0)
    assert width == pytest.approx(credit.strip_width(cap)) and height == pytest.approx(100 + extra)
    # A millimetre is a millimetre, across as down.
    assert float(re.search(r'\swidth="([0-9.]+)mm"', credited).group(1)) == pytest.approx(width)
    assert float(re.search(r'\sheight="([0-9.]+)mm"', credited).group(1)) == pytest.approx(height)
    assert '<g><path d="M 0,0 L 0,100" stroke-width="0.1" /></g>' in credited


def test_a_drawing_wider_than_its_line_keeps_its_width_as_written():
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="400mm" height="50mm" viewBox="0 0 400.000 50"></svg>'

    credited = credit.with_strip(svg)

    assert 'width="400mm"' in credited and 'viewBox="0 0 400.000 ' in credited


# --- K4 and K7: the two survivors of the review of the stage-2 fixes' mutants -------


def test_k4_below_its_legible_size_a_stroke_is_a_pixel_wide_at_least():
    assert credit.raster_stroke(4.0) == credit.MIN_STROKE_PIXELS
    assert credit.raster_stroke(credit.MIN_PIXELS) == pytest.approx(credit.STROKE * credit.MIN_PIXELS)
    # What is drawn is that wide: the ink covers as much as strokes a pixel wide along the letters do.
    width = height = 72
    cap = credit.raster_cap(width, height)
    assert cap < credit.MIN_PIXELS
    _left, _top, coverage, _outline = credit.masks(width, height)
    covered = np.asarray(coverage, dtype=np.float64).sum() / 255.0
    lines = credit.polylines(0, 0, width, height, cap=cap)
    length = sum(
        ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 for line in lines for (x0, y0), (x1, y1) in zip(line, line[1:])
    )
    assert covered >= 0.85 * length * credit.MIN_STROKE_PIXELS


def test_k7_a_small_video_is_drawn_in_black_or_white_not_the_grey():
    """Below its legible size what is drawn of a grey is paler still: a frame is held to that as a picture is."""
    width = height = 72
    assert credit.raster_cap(width, height) < credit.MIN_PIXELS
    frame = np.full((height, width, 3), 255, dtype=np.uint8)

    credit.frame_drawer(width, height, (255, 255, 255))(frame)

    assert frame.min() < 100
