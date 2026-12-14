#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'Rendered by PartCAD': specification 12 of docs/design/export-and-render.md.

"A png, a jpeg, a rendered svg or dxf and every frame of a video carries
'Rendered by PartCAD' in its bottom left corner; with --no-credit the picture is
the same in every other pixel." So what is pinned here is, for each kind of
picture, that the line is there with 'credit' and not without, and that nothing
else differs: on the module's own geometry, and on real pictures - an SVG, a DXF,
a shaded PNG drawn here, and a PNG of lines drawn in a sandbox the way a run
draws it, since what rasterizes lines (svglib, reportlab) is in the sandbox and
not in this interpreter.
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


def test_an_svg_keeps_its_viewbox_and_everything_in_it(tmp_path):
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
    element = credit.svg_element(-5, -10, 100, 50)
    assert written == original.replace("</svg>", "  %s\n</svg>" % element)
    # Drawn in the viewBox's own corner: from its left edge, up from its bottom.
    numbers = [
        float(value)
        for pair in element.split(' d="')[1].split('"')[0].split()
        if "," in pair
        for value in pair.split(",")
    ]
    xs, ys = numbers[0::2], numbers[1::2]
    assert min(xs) > -5 and max(xs) < -5 + 50
    assert max(ys) < -10 + 50 and min(ys) > -10 + 50 - 3 * credit.cap_height(100, 50)


def test_an_svg_with_no_viewbox_is_left_as_it_is(tmp_path):
    path = tmp_path / "drawing.svg"
    path.write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8")
    assert not wrapper_common.draw_credit_svg(str(path))
    assert path.read_text(encoding="utf-8") == '<svg xmlns="http://www.w3.org/2000/svg"></svg>'


def test_a_dxf_gets_it_in_the_corner_of_its_extents_in_its_own_colour():
    import ezdxf
    import ezdxf.bbox

    document = ezdxf.new()
    document.modelspace().add_line((0, 0), (200, 100))
    before = ezdxf.bbox.extents(document.modelspace())

    assert wrapper_common.draw_credit_dxf(document, (0, 0, 200, 100))

    polylines = document.modelspace().query("LWPOLYLINE")
    assert len(polylines) > 10
    assert all(entity.dxf.true_color == ezdxf.colors.rgb2int(credit.COLOR) for entity in polylines)
    after = ezdxf.bbox.extents(document.modelspace())
    assert (after.extmin, after.extmax) == (before.extmin, before.extmax)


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


def test_a_drawing_is_the_same_but_for_the_line(tmp_path):
    import render_svg

    for name, wanted in (("with", True), ("without", False)):
        result = render_svg.process(str(tmp_path / ("%s.svg" % name)), {"wrapped": _box(), "credit": wanted})
        assert result["success"], result.get("exception")

    with_line = (tmp_path / "with.svg").read_text(encoding="utf-8")
    without = (tmp_path / "without.svg").read_text(encoding="utf-8")
    assert 'id="partcad-credit"' in with_line and "partcad-credit" not in without
    start = with_line.index('  <path id="partcad-credit"')
    end = with_line.index("\n", start) + 1
    assert with_line[:start] + with_line[end:] == without


def test_a_dxf_is_the_same_but_for_the_line(tmp_path):
    import ezdxf
    import ezdxf.bbox
    import render_dxf

    documents = {}
    for name, wanted in (("with", True), ("without", False)):
        path = str(tmp_path / ("%s.dxf" % name))
        result = render_dxf.process(path, {"wrapped": _box(), "credit": wanted, "reproducible": True})
        assert result["success"], result.get("exception")
        documents[name] = ezdxf.readfile(path)

    assert len(documents["with"].modelspace().query("LWPOLYLINE")) > len(
        documents["without"].modelspace().query("LWPOLYLINE")
    )
    drawn = [entity for entity in documents["with"].modelspace() if entity.dxftype() != "LWPOLYLINE"]
    assert len(drawn) == len(list(documents["without"].modelspace()))


@pytest.mark.slow
@pytest.mark.parametrize("style", ["lines", "shaded"])
def test_a_png_drawn_as_a_run_draws_it_is_the_same_in_every_other_pixel(style):
    """Specification 12 end to end: the sandbox, the declared file type and '--no-credit' as the daemon hands it on."""
    ctx = pc.init("examples")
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
