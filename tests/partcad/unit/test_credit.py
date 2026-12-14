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
@pytest.mark.parametrize("style", ["lines", "shaded"])
def test_a_png_drawn_as_a_run_draws_it_is_the_same_in_every_other_pixel(style):
    """Specification 12 end to end: the sandbox, the declared file type and '--no-credit' as the daemon hands it on."""
    ctx = pc.Context("examples")
    bolt = ctx.get_part("//feature_export:bolt")
    assert bolt is not None
    with tempfile.TemporaryDirectory(prefix="partcad-credit-") as directory:
        paths = {}
        for name, extra in (("with", {}), ("without", {output.CREDIT_KEY: False})):
            paths[name] = os.path.join(directory, "%s.png" % name)
            asyncio.run(bolt.render_async(ctx, "png", filepath=paths[name], style=style, **extra))
            assert os.path.exists(paths[name]), name

        (count, (left, top, right, bottom)), (height, width, _) = _differing(paths["with"], paths["without"])
    assert count > 50
    assert right < width / 2 + 1 and top > height * (1 - 0.075) - 1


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
