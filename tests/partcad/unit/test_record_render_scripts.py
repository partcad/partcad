#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What '//builtin/render' draws of a record: the legend, the colour bar, the sheet, the unlit model, the encoders.

The scripts of 'cae: render:' and 'simulation: render:' (docs/design/export-and-render.md,
4.4, 5.1, 5.2), run in this interpreter. What a picture says is held to the rows
it was asked to draw - every character of them, wrapped and never cut - and
where it says it by the regions it answers with ('legend.Drawn'), checked against
the picture's own pixels. And the encoders: the 480p shear, which is GStreamer's
row padding read and written as packed rows, and FFmpeg where GStreamer is
missing.
"""

import os
import struct
import subprocess
import sys

import numpy as np
import pytest

import partcad

RENDER = os.path.join(os.path.dirname(partcad.__file__), "builtin", "render")
WRAPPERS = os.path.join(os.path.dirname(partcad.__file__), "wrappers")
for _path in (RENDER, WRAPPERS):
    if _path not in sys.path:
        sys.path.append(_path)

import cae_support  # noqa: E402
import legend  # noqa: E402
import raster_scene  # noqa: E402
import render_result  # noqa: E402
import render_run  # noqa: E402
import video_encode  # noqa: E402

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

ROWS = [
    {"text": "//:bracket - FEA 'loaded'", "role": "title"},
    {"text": "Analysed by Fixture solver (//:fea)", "role": "subtitle"},
    {"text": "Failed: 2 findings", "role": "failed"},
    {"text": "Material failed: steel - von Mises stress peaks at 412 MPa, past its yield strength of 250 MPa", "role": "failed"},
    {"text": "The part moves 1.67 mm under this load, past the 1 mm it is allowed.", "role": "line"},
]  # fmt: skip


def _box_glb(tmp_path, field=True):
    """A bar 100 x 20 x 20 mm coloured along X by PartCAD's own writer, as a solver writes a result."""
    points = [(x, y, z) for x in (0, 0.1) for y in (0, 0.02) for z in (0, 0.02)]
    triangles = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6),
                 (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]  # fmt: skip
    content = cae_support.glb_bytes(points, triangles, [p[0] * 1e9 for p in points])
    if not field:
        # The same model, saying nothing of its scale.
        content = content.replace(b'"field"', b'"other"')
    path = tmp_path / "model.glb"
    path.write_bytes(content)
    return path


def _result(tmp_path, **request):
    path = str(tmp_path / ("out." + ("jpg" if request.get("output_format") == "jpeg" else "png")))
    answer = render_result.process(
        path, {"model": str(_box_glb(tmp_path, request.pop("field", True))), "legend_rows": ROWS, **request}
    )
    assert answer["success"], answer
    return answer, Image.open(path).convert("RGB")


def _lines(drawn, role=None):
    return [item for item in drawn if "text" in item and role in (None, item["role"])]


def _ink(picture, box, background=(255, 255, 255)):
    region = np.asarray(picture.crop(tuple(box))).astype(int)
    return int(np.any(np.abs(region - background) > 40, axis=2).sum())


# --- The legend of a result (5.1) ---------------------------------------------


def test_every_row_asked_for_is_drawn_whole_in_its_role_wrapped_and_never_cut(tmp_path):
    answer, _picture = _result(tmp_path, size="1024x768")
    drawn = answer["drawn"]
    for row in ROWS:
        lines = [item["text"] for item in _lines(drawn, row["role"])]
        assert (
            row["text"] in " ".join(lines)
            or " ".join(lines).count(row["text"])
            or row["text"].replace(" ", "") in "".join(lines).replace(" ", "")
        ), (row, lines)
    # Every character, in order: the wrapped lines put back together are the rows.
    said = "".join(item["text"].replace(" ", "") for item in _lines(drawn) if item["role"] != "note")
    assert said == "".join(row["text"].replace(" ", "") for row in ROWS)


def test_the_legend_is_drawn_in_its_column_and_each_line_where_it_says(tmp_path):
    answer, picture = _result(tmp_path, size="1024x768", credit=False)
    drawn = answer["drawn"]
    model = next(item["box"] for item in drawn if item.get("region") == "model")
    column = next(item["box"] for item in drawn if item.get("region") == "legend")
    assert model[2] == column[0] and column[2] == 1024 and column[3] == 768
    tops = []
    for item in _lines(drawn):
        left, top, right, bottom = item["box"]
        assert column[0] <= left and right <= column[2] and bottom <= column[3], item
        assert _ink(picture, item["box"]) > 0, item
        tops.append(top)
    # One under the other, in the order they were asked for.
    assert tops == sorted(tops)
    # The model's colours are in the model's box and nowhere in the legend's but its bar.
    bar = next(item["box"] for item in drawn if item.get("region") == "colour bar")
    assert column[0] <= bar[0] and bar[2] <= column[2]


def test_a_failed_verdict_is_red_and_a_passed_one_green(tmp_path):
    answer, picture = _result(
        tmp_path, size="1024x768", credit=False, legend_rows=[{"text": "Passed: nothing found", "role": "passed"}]
    )
    (line,) = _lines(answer["drawn"], "passed")
    pixels = np.asarray(picture.crop(tuple(line["box"]))).reshape(-1, 3).astype(int)
    darkest = pixels[np.argmin(pixels.sum(axis=1))]
    assert darkest[1] > darkest[0] and darkest[1] > darkest[2]
    answer, picture = _result(tmp_path, size="1024x768", credit=False)
    line = _lines(answer["drawn"], "failed")[0]
    pixels = np.asarray(picture.crop(tuple(line["box"]))).reshape(-1, 3).astype(int)
    darkest = pixels[np.argmin(pixels.sum(axis=1))]
    assert darkest[0] > darkest[1] and darkest[0] > darkest[2]


def test_a_bar_with_no_numbers_and_a_note_where_the_result_names_no_unit(tmp_path):
    answer, picture = _result(tmp_path, size="1024x768", credit=False)
    drawn = answer["drawn"]
    bar = next(item["box"] for item in drawn if item.get("region") == "colour bar")
    # The ramp, low on the left and high on the right.
    left = picture.getpixel((bar[0] + 3, (bar[1] + bar[3]) // 2))
    right = picture.getpixel((bar[2] - 4, (bar[1] + bar[3]) // 2))
    assert left[2] > left[0] and right[0] > right[2]
    notes = " ".join(item["text"] for item in _lines(drawn, "note"))
    assert "it names no quantity or unit" in notes
    # No number drawn under the bar.
    assert not [item for item in _lines(drawn) if item["box"][1] >= bar[3]]


def test_a_bar_with_its_numbers_where_the_quantity_and_unit_are_said(tmp_path):
    answer, _picture = _result(tmp_path, size="1024x768", scale={"quantity": "von Mises stress", "unit": "Pa"})
    drawn = answer["drawn"]
    bar = next(item["box"] for item in drawn if item.get("region") == "colour bar")
    under = [item["text"] for item in _lines(drawn) if item["box"][1] >= bar[3] - 1]
    # No exponent a person would not write ('cae_result.figures', review of stage 6, L9): it was '1e+08 Pa'.
    assert under == ["0 Pa", "100000000 Pa"]


def test_no_bar_where_the_result_says_nothing_of_its_colours(tmp_path):
    answer, _picture = _result(tmp_path, size="1024x768", field=False)
    assert not [item for item in answer["drawn"] if item.get("region") == "colour bar"]
    assert "the result does not say what they stand for" in " ".join(
        item["text"] for item in _lines(answer["drawn"], "note")
    )


def test_no_legend_is_the_model_alone_on_the_whole_picture(tmp_path):
    answer, _picture = _result(tmp_path, size="640x480", legend=False)
    assert answer["drawn"] == [{"region": "model", "box": [0, 0, 640, 480]}]


def test_a_picture_taller_than_wide_has_its_legend_along_the_bottom(tmp_path):
    answer, _picture = _result(tmp_path, size="480x800")
    drawn = answer["drawn"]
    model = next(item["box"] for item in drawn if item.get("region") == "model")
    column = next(item["box"] for item in drawn if item.get("region") == "legend")
    assert model[3] == column[1] and column[0] == 0 and column[2] == 480


def test_a_legend_too_long_for_its_room_is_drawn_smaller_and_whole(tmp_path):
    rows = [{"text": "row %d of a legend that goes on " % k * 2, "role": "line"} for k in range(12)]
    answer, _picture = _result(tmp_path, size="640x480", legend_rows=rows)
    said = "".join(item["text"].replace(" ", "") for item in _lines(answer["drawn"], "line"))
    assert said == "".join(row["text"].replace(" ", "") for row in rows)
    # Smaller than its own size, and above the floor.
    cap = max(item["box"][3] - item["box"][1] for item in _lines(answer["drawn"], "line"))
    assert cap < legend.cap_for(640, 480) * 1.5


def test_a_legend_too_long_even_at_the_smallest_size_leaves_its_last_lines_out_whole(tmp_path):
    rows = [{"text": "Failed: 30 warnings", "role": "failed"}] + [
        {"text": "Warning: row %d of a legend that goes on " % k * 3, "role": "line"} for k in range(30)
    ]
    answer, _picture = _result(tmp_path, size="640x480", legend_rows=rows)
    drawn_rows = [item for item in _lines(answer["drawn"]) if item["role"] == "line"]
    said = "".join(item["text"].replace(" ", "") for item in drawn_rows)
    kept = [row for row in rows[1:] if row["text"].replace(" ", "") in said]
    # The first ones, whole; the rest left out and said so - never drawn past the box.
    assert kept == rows[1 : 1 + len(kept)] and len(kept) < 30
    assert any("leaves out what it has no room for" in note for note in answer["notes"])
    legend_box = next(item["box"] for item in answer["drawn"] if item.get("region") == "legend")
    assert all(item["box"][3] <= legend_box[3] for item in _lines(answer["drawn"]))


def test_the_credit_is_drawn_in_a_place_of_its_own(tmp_path):
    answer, with_credit = _result(tmp_path, size="640x480", credit=True)
    regions = {item["region"]: item["box"] for item in answer["drawn"] if "region" in item}
    credit, model, column = regions["credit"], regions["model"], regions["legend"]
    # In the bottom left corner, under the model and beside the legend's column.
    assert credit[0] == 0 and credit[3] == 480 and credit[1] > 480 * 0.85 and credit[2] < 640 * 0.5
    assert model[3] == credit[1] and column[3] == 480
    assert _ink(with_credit, credit) > 0
    # Without it, nothing is drawn there, and the model goes down to the edge.
    answer, without = _result(tmp_path, size="640x480", credit=False)
    regions = {item["region"]: item["box"] for item in answer["drawn"] if "region" in item}
    assert "credit" not in regions and regions["model"][3] == 480


def test_a_band_along_the_bottom_ends_above_the_credit(tmp_path):
    answer, _picture = _result(tmp_path, size="400x420", credit=True)
    regions = {item["region"]: item["box"] for item in answer["drawn"] if "region" in item}
    assert regions["legend"][3] == regions["credit"][1]


def test_a_jpeg_is_a_jpeg_and_a_glb_the_model_itself(tmp_path):
    _answer, _picture = _result(tmp_path, size="320x240", output_format="jpeg")
    with Image.open(tmp_path / "out.jpg") as opened:
        assert opened.format == "JPEG"
    model = _box_glb(tmp_path)
    answer = render_result.process(str(tmp_path / "copy.glb"), {"model": str(model), "output_format": "glb"})
    assert answer["success"]
    assert (tmp_path / "copy.glb").read_bytes() == model.read_bytes()


# --- Unlit: colours are the answer (specification 16) --------------------------


def _two_colour_square():
    points = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (20, 0, 0), (20, 10, 0)]
    corners = [(0, 1, 2), (0, 2, 3), (1, 4, 5), (1, 5, 2)]
    colours = [(200, 40, 40), (200, 40, 40), (200, 40, 40), (200, 40, 40), (40, 40, 200), (40, 40, 200)]
    return raster_scene.ColouredMesh(points, corners, colours)


@pytest.mark.parametrize("direction", [(0, 0, 1), (0.3, -0.4, 1), (0, 0, -1), (-0.5, 0.2, 0.8)])
def test_a_flat_coloured_face_is_drawn_its_colour_exactly_from_either_side_and_any_angle(direction):
    mesh = raster_scene.ColouredMesh(
        [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)], [(0, 1, 2), (0, 2, 3)], [(13, 170, 90)] * 4
    )
    camera = raster_scene.Camera(direction=direction, up=(0, 1, 0), distance=60, fov=50)
    picture = raster_scene.draw_unlit(mesh, camera, np.eye(3), 200, 200, (255, 255, 255), supersample=2)
    pixels = picture.reshape(-1, 3)
    face = np.all(pixels == (13, 170, 90), axis=1)
    background = np.all(pixels == (255, 255, 255), axis=1)
    assert face.sum() > 1000
    # What is neither is the edge, blended by the smoothing: a line a pixel wide.
    assert (~face & ~background).sum() < 0.1 * face.sum()


def test_colours_are_blended_across_a_triangle_as_its_corners_say_and_not_lit():
    mesh = _two_colour_square()
    camera = raster_scene.Camera(direction=(0, 0, 1), up=(0, 1, 0), distance=80, fov=40)
    picture = raster_scene.draw_unlit(mesh, camera, np.eye(3), 300, 200, (0, 0, 0))
    # The red half is red throughout, and the right half goes from red to blue
    # along X and nowhere else: the colour of the value there, and no shade.
    covered = np.any(picture != 0, axis=2)
    rows = np.nonzero(covered.any(axis=1))[0]
    middle = picture[(rows.min() + rows.max()) // 2]
    left_end = np.nonzero(covered[(rows.min() + rows.max()) // 2])[0].min()
    assert tuple(middle[left_end + 3]) == (200, 40, 40)
    column = picture[:, np.nonzero(covered[(rows.min() + rows.max()) // 2])[0].max() - 3]
    seen = {tuple(pixel) for pixel in column if any(pixel)}
    assert len(seen) == 1


# --- The sheet of a run (5.2) and its frames -----------------------------------


def _pictures(tmp_path):
    before, after = tmp_path / "before.png", tmp_path / "after.png"
    Image.new("RGB", (200, 150), (220, 30, 30)).save(before)
    Image.new("RGB", (200, 150), (30, 30, 220)).save(after)
    return str(before), str(after)


SHEET = {
    "title": "The block stays on the plate",
    "subtitle": "//sim:block - simulation 'stays'",
    "captions": {"before": "Before, at 0 s", "after": "After, at 4 s"},
    "legend_rows": [
        {"text": "Validation held", "role": "passed"},
        {"text": "Criteria: after['z'] > 5", "role": "line"},
        {"text": "Time simulated: 4 s", "role": "line"},
        {"text": "Simulated by Stub simulator (//sim:stub)", "role": "line"},
        {"text": "Scene: //builtin/scene:subject", "role": "line"},
    ],
}


def test_the_sheet_says_what_it_was_asked_and_lays_it_out_as_5_2_says(tmp_path):
    before, after = _pictures(tmp_path)
    path = str(tmp_path / "sheet.png")
    answer = render_run.process(path, {"before": before, "after": after, "sheet": SHEET, "credit": False})
    assert answer["success"], answer
    picture = Image.open(path).convert("RGB")
    drawn = answer["drawn"]
    asked = [SHEET["title"], SHEET["subtitle"], SHEET["captions"]["before"], SHEET["captions"]["after"]] + [
        row["text"] for row in SHEET["legend_rows"]
    ]
    said = "".join(item["text"].replace(" ", "") for item in _lines(drawn))
    assert said == "".join(text.replace(" ", "") for text in asked)
    regions = {item["region"]: item["box"] for item in drawn if "region" in item}
    title = _lines(drawn, "title")[0]["box"]
    # The description across the top; before on the left and after on the
    # right, each its picture; the arrow between; the legend under them.
    assert title[3] <= regions["before"][1]
    assert regions["before"][2] <= regions["arrow"][0] < regions["arrow"][2] <= regions["after"][0]
    for moment, colour in (("before", (220, 30, 30)), ("after", (30, 30, 220))):
        box = regions[moment]
        assert picture.getpixel(((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)) == colour
    held = next(item for item in drawn if item.get("text") == "Validation held")
    assert held["box"][1] >= regions["before"][3]
    assert _ink(picture, regions["arrow"]) > 0


def test_a_sheet_without_its_legend_keeps_its_title_and_captions(tmp_path):
    before, after = _pictures(tmp_path)
    answer = render_run.process(
        str(tmp_path / "sheet.png"), {"before": before, "after": after, "sheet": SHEET, "legend": False}
    )
    texts = [item["text"] for item in _lines(answer["drawn"])]
    assert "Validation held" not in texts and texts[0] == SHEET["title"]
    assert "Before, at 0 s" in texts


LONG_SHEET = dict(
    SHEET,
    title=(
        "The block rests on the plate after it is dropped from ten centimetres and does not bounce off or tip "
        "over in the first five seconds of the run, whatever the friction of the plate it lands on"
    ),
)


def _snapshots(tmp_path, size=512):
    before, after = tmp_path / "before.png", tmp_path / "after.png"
    Image.new("RGB", (size, size), (220, 30, 30)).save(before)
    Image.new("RGB", (size, size), (30, 30, 220)).save(after)
    return str(before), str(after)


def test_with_no_size_the_sheet_shows_both_pictures_at_the_size_they_were_taken(tmp_path):
    """The reviewer's real MuJoCo sheet: two 512-pixel snapshots shown at 129 under a four-line title."""
    before, after = _snapshots(tmp_path)
    path = str(tmp_path / "sheet.png")
    answer = render_run.process(path, {"before": before, "after": after, "sheet": LONG_SHEET, "credit": True})
    regions = {item["region"]: item["box"] for item in answer["drawn"] if "region" in item}
    for moment in ("before", "after"):
        box = regions[moment]
        assert (box[2] - box[0], box[3] - box[1]) == (512, 512), (moment, box)
    # And everything it says, whole, under or over them - and the credit in a place of its own.
    said = "".join(item["text"].replace(" ", "") for item in _lines(answer["drawn"]))
    assert LONG_SHEET["title"].replace(" ", "") in said
    for row in SHEET["legend_rows"]:
        assert row["text"].replace(" ", "") in said
    width, height = Image.open(path).size
    credit = regions["credit"]
    assert credit[3] == height
    assert all(not _boxes_meet(item["box"], credit) for item in _lines(answer["drawn"]))
    assert not answer.get("notes")


@pytest.mark.parametrize("size", ["1249x896", "640x480", "400x300"])
def test_with_a_size_the_text_has_a_third_of_it_and_the_pictures_the_rest(tmp_path, size):
    width, height = (int(v) for v in size.split("x"))
    before, after = _snapshots(tmp_path)
    answer = render_run.process(
        str(tmp_path / "sheet.png"),
        {"before": before, "after": after, "sheet": LONG_SHEET, "credit": True, "size": size},
    )
    drawn = answer["drawn"]
    regions = {item["region"]: item["box"] for item in drawn if "region" in item}
    # How much of the height has text in it: the rows' spans, the two captions' one.
    covered = set()
    for item in _lines(drawn):
        covered.update(range(item["box"][1], item["box"][3]))
    assert len(covered) <= height / 3.0, (len(covered), height)
    picture = regions["before"][3] - regions["before"][1]
    assert picture >= height * 0.45, (picture, height)
    for item in _lines(drawn):
        assert 0 <= item["box"][0] and item["box"][2] <= width and item["box"][3] <= height, item
    # Whether the validation held is said whatever else is cut short.
    assert "Validation held" in [item["text"] for item in _lines(drawn)]
    if size == "400x300":
        # Cut short with an ellipsis rather than the pictures giving way - and said.
        title = [item["text"] for item in _lines(drawn, "title")]
        assert len(title) == 1 and title[0].endswith("...")
        assert any("cuts short" in note for note in answer["notes"])


def test_a_frame_at_before_or_after_is_the_picture_and_carries_the_credit(tmp_path):
    before, after = _pictures(tmp_path)
    path = str(tmp_path / "frame.png")
    assert render_run.process(path, {"before": before, "after": after, "at": "after", "credit": True})["success"]
    picture = Image.open(path).convert("RGB")
    assert picture.size == (200, 150)
    assert picture.getpixel((100, 20)) == (30, 30, 220)
    # The credit line, in the bottom left corner: the plugin's picture is not stamped, PartCAD's frame is.
    corner = np.asarray(picture.crop((0, 130, 100, 150))).reshape(-1, 3)
    assert not np.all(corner == (30, 30, 220))


def test_a_moment_the_run_left_nothing_of_says_so(tmp_path):
    answer = render_run.process(str(tmp_path / "x.png"), {"at": "before"})
    assert not answer["success"]
    assert "left no picture of 'before' and no recording" in answer["exception"]


# --- Encoding: the 480p shear, and FFmpeg where GStreamer is missing ------------


def _stripes(width=854, height=480):
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    frame[:, ::4] = 255
    return frame


def _encoders():
    found = []
    if video_encode.find_tool():
        found.append("gstreamer")
    if video_encode.find_ffmpeg():
        found.append("ffmpeg")
    return found


@pytest.mark.parametrize("encoder", ["gstreamer", "ffmpeg"])
def test_a_frame_854_wide_comes_back_unsheared(tmp_path, monkeypatch, encoder):
    """480p's width: 2562 bytes a row of RGB, which GStreamer pads to 2564 on the way in and on the way out."""
    if encoder not in _encoders():
        pytest.skip("%s is not installed here" % encoder)
    monkeypatch.setenv(video_encode.ENCODER_VAR, encoder)
    path = str(tmp_path / "stripes.mov")
    pipeline = video_encode.pipeline(path, "mov", 854, 480, 10, video_codec="mjpeg", quality=100)
    assert pipeline.backend == encoder
    pipeline.run([_stripes()] * 3)
    found = video_encode.discover(path)
    assert (found["width"], found["height"]) == (854, 480)
    frames = list(video_encode.decode_frames(path, 854, 480, 10))
    assert len(frames) == 3
    frame = frames[0].astype(int)
    # Vertical stripes stay vertical: every row the same as the one above it.
    assert np.abs(frame[1:] - frame[:-1]).mean() < 1.0
    assert frame[240, 0, 0] > 200 and frame[240, 2, 0] < 60


@pytest.mark.skipif("gstreamer" not in _encoders(), reason="GStreamer is not installed here")
def test_frames_kept_as_rgb_are_read_back_exactly(tmp_path, monkeypatch):
    """A PNG has no YUV to hand over: read back by way of one, its colours came back up to 7 levels off."""
    monkeypatch.setenv(video_encode.ENCODER_VAR, "gstreamer")
    path = str(tmp_path / "png.avi")
    blocks = np.random.default_rng(1).integers(0, 256, (12, 20, 3), dtype=np.uint8)
    frame = np.kron(blocks, np.ones((8, 8, 1), np.uint8))
    raw = ["fdsrc", "fd=0", "!", "rawvideoparse", "format=rgb", "width=160", "height=96", "framerate=5/1"]
    argv = [video_encode.launcher(), "-q", *raw, "!", "pngenc", "!", "avimux", "!", "filesink"]
    for element in ("rawvideoparse", "pngenc", "pngdec", "avimux", "avidemux"):
        if not video_encode.has_element(element):
            pytest.skip("this GStreamer has no '%s'" % element)
    written = subprocess.run(
        [*argv, video_encode.prop("location", path)],
        input=frame.tobytes() * 3,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    assert written.returncode == 0, written.stdout.decode("utf-8", "replace")
    frames = list(video_encode.decode_frames(path, 160, 96, 5))
    assert len(frames) == 3
    assert all((read == frame).all() for read in frames)


def test_the_row_stride_is_gstreamer_s():
    assert video_encode.row_stride(854) == 2564
    assert video_encode.row_stride(640) == 1920
    assert video_encode.Pipeline("x.mp4", "mp4", 854, 480, 25).plane_strides() == 'plane-strides="<2562>"'
    argv = " ".join(video_encode.Pipeline("x.mp4", "mp4", 854, 480, 25).argv()) if video_encode.find_tool() else ""
    if argv:
        assert argv.count('plane-strides="<2562>"') == 1


def test_ffmpeg_is_chosen_where_gstreamer_is_missing_and_named_both_where_neither_is(tmp_path):
    nothing = {"PATH": str(tmp_path)}
    with pytest.raises(video_encode.GStreamerError) as e:
        video_encode.backend(nothing)
    assert "Neither GStreamer nor FFmpeg" in str(e.value) and "imageio-ffmpeg" in str(e.value)
    # An executable is a file with an extension on Windows (PATHEXT).
    fake = tmp_path / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    assert video_encode.backend({"PATH": str(tmp_path)}) == "ffmpeg"
    assert video_encode.backend({"PATH": str(tmp_path), video_encode.FFMPEG_VAR: str(fake)}) == "ffmpeg"
    with pytest.raises(video_encode.GStreamerError):
        video_encode.backend({"PATH": str(tmp_path), video_encode.ENCODER_VAR: "gstreamer"})
    with pytest.raises(video_encode.GStreamerError) as e:
        video_encode.backend({"PATH": str(tmp_path), video_encode.ENCODER_VAR: "vlc"})
    assert "is one of gstreamer, ffmpeg" in str(e.value)


def test_ffmpeg_refuses_what_only_gstreamer_adds_by_name(monkeypatch):
    if "ffmpeg" not in _encoders():
        pytest.skip("FFmpeg is not installed here")
    monkeypatch.setenv(video_encode.ENCODER_VAR, "ffmpeg")
    with pytest.raises(video_encode.GStreamerError) as e:
        video_encode.pipeline("x.mp4", "mp4", 64, 64, 25, video=[["textoverlay"]])
    assert "only GStreamer adds" in str(e.value) and "text over the picture" in str(e.value)
    with pytest.raises(video_encode.GStreamerError) as e:
        video_encode.pipeline("x.mp4", "mp4", 64, 64, 25, audio="sound.wav")
    assert "a soundtrack" in str(e.value)


def test_the_ffmpeg_refusal_names_everything_asked_and_why_ffmpeg(monkeypatch):
    """Text and a soundtrack named both; and FFmpeg forced beside GStreamer is not 'this machine has FFmpeg alone'."""
    monkeypatch.setenv(video_encode.ENCODER_VAR, "ffmpeg")
    monkeypatch.setattr(video_encode, "find_ffmpeg", lambda environ=None: "/usr/bin/ffmpeg")
    monkeypatch.setattr(video_encode, "find_tool", lambda name=None, environ=None: "/usr/bin/gst-launch-1.0")
    with pytest.raises(video_encode.GStreamerError) as e:
        video_encode.pipeline("x.mp4", "mp4", 64, 64, 25, video=[["textoverlay"]], audio="sound.wav")
    said = str(e.value)
    assert "text over the picture, a logo or a filter and a soundtrack" in said
    assert "PC_VIDEO_ENCODER=ffmpeg asks for FFmpeg" in said and "FFmpeg alone" not in said
    assert said.endswith("without them")
    # Where GStreamer is not there at all, that is what it says.
    monkeypatch.delenv(video_encode.ENCODER_VAR)
    monkeypatch.setattr(video_encode, "find_tool", lambda name=None, environ=None: None)
    with pytest.raises(video_encode.GStreamerError) as e:
        video_encode.pipeline("x.mp4", "mp4", 64, 64, 25, audio="sound.wav")
    assert "this machine has FFmpeg alone: install GStreamer" in str(e.value) and str(e.value).endswith("without it")


@pytest.mark.parametrize("container", sorted(video_encode.CONTAINERS))
def test_ffmpeg_writes_every_container_gstreamer_does(tmp_path, monkeypatch, container):
    if "ffmpeg" not in _encoders():
        pytest.skip("FFmpeg is not installed here")
    monkeypatch.setenv(video_encode.ENCODER_VAR, "ffmpeg")
    frames = []
    for k in range(25):
        frame = np.zeros((64, 96, 3), dtype=np.uint8)
        frame[:, : 4 * k] = 200
        frames.append(frame)
    path = str(tmp_path / ("out." + container))
    assert video_encode.pipeline(path, container, 96, 64, 25, quality=60).run(frames) == (0, 25)
    found = video_encode.discover(path)
    assert found["video"] and abs(found["duration"] - 1.0) < 0.1, found


def _webm(tmp_path, seconds=4, fps=25):
    frames = [np.full((120, 160, 3), (30, 200, 60) if k < seconds * fps / 2 else (230, 220, 40), np.uint8)
              for k in range(seconds * fps)]  # fmt: skip
    path = str(tmp_path / "recording.webm")
    video_encode.pipeline(path, "webm", 160, 120, fps, quality=90).run(frames)
    return path


def test_a_recording_is_trimmed_to_from_and_to_and_every_frame_carries_the_credit(tmp_path):
    if not _encoders():
        pytest.skip("Neither GStreamer nor FFmpeg is installed here")
    video = _webm(tmp_path)
    path = str(tmp_path / "out.mp4")
    answer = render_run.process(
        path,
        {"video": video, "output_format": "video", "container_format": "mp4", "from": 1, "to": 3, "credit": True},
    )
    assert answer["success"], answer
    assert answer["video"]["frames"] == 50 and answer["video"]["seconds"] == 2.0
    frames = list(video_encode.decode_frames(path, 160, 120, 25))
    corner = [np.abs(frame[105:118, 2:60].astype(int) - frame[50, 80].astype(int)).max() for frame in frames]
    assert min(corner) > 60


def test_a_trim_past_the_end_is_refused_with_the_recording_s_length(tmp_path):
    if not _encoders():
        pytest.skip("Neither GStreamer nor FFmpeg is installed here")
    video = _webm(tmp_path)
    answer = render_run.process(
        str(tmp_path / "x.mp4"), {"video": video, "output_format": "video", "container_format": "mp4", "to": 9}
    )
    assert not answer["success"]
    assert "is 4 s long, so it has nothing from 0 s to 9 s" in answer["exception"]
    answer = render_run.process(
        str(tmp_path / "x.mp4"),
        {"video": video, "output_format": "video", "container_format": "mp4", "from": 3, "to": 2},
    )
    assert "'to' (2 s) is not after 'from' (3 s)" in answer["exception"]


def test_legend_wrap_keeps_every_character_and_breaks_at_a_space_or_a_separator():
    text = "A //pub/robotics/parts:verylongname and then some words that wrap"
    lines = legend.wrap(text, 10, 120)
    assert "".join(lines).replace(" ", "") == text.replace(" ", "")
    assert all(legend.text_width(line, 10) <= 120 + 1e-6 for line in lines)
    # Inside the name only after a separator: never 'verylongna' / 'me'.
    for line in lines:
        for word in line.split(" "):
            assert word in text.split(" ") or word[-1] in legend.SEPARATORS or text.split(" ")[1].endswith(word)
    # The title the reviewer saw broken mid-word.
    title = legend.wrap("//:CANTILEVER - FEA 'overload'", 10, 100)
    assert title and "CANTILEVER" in title and "//:" in title, title


def test_a_word_with_nowhere_to_break_does_not_fit_rather_than_being_broken_mid_word():
    assert legend.wrap("A verylongwordthatcannotbebrokenbetweenwords", 10, 120) is None
    assert legend.rows_height([{"text": "verylongwordthatcannotbebroken", "role": "line"}], 10, 120) == float("inf")
    # At a size it fits, it is one line.
    assert legend.wrap("verylongwordthatcannotbebroken", 4, 120) == ["verylongwordthatcannotbebroken"]


def _boxes_meet(one, other):
    return one[0] < other[2] and other[0] < one[2] and one[1] < other[3] and other[1] < one[3]


FAILED_ROWS = [
    {"text": "//:cantilever - FEA 'overload'", "role": "title"},
    {"text": "Analysed by CalculiX (//pub/feature/cae/calculix:fea)", "role": "subtitle"},
    {"text": "Failed: 1 error and 1 warning", "role": "failed"},
    {"text": "Material failed: steel - von Mises stress peaks at 412 MPa, past its yield strength of 235 MPa", "role": "failed"},
    {"text": "Warning: The part moves 1.67 mm under this load, past the 1 mm it is allowed.", "role": "line"},
]  # fmt: skip


@pytest.mark.parametrize("size", ["300x300", "200x200", "400x420", "300x320", "240x260", "160x120", "1024x768"])
def test_a_legend_is_whole_or_absent_never_cut_never_under_the_credit_and_the_verdict_goes_last(tmp_path, size):
    """The reviewer's sizes: the last row cut by the edge, the bar gone, the verdict not drawn, the credit over it."""
    width, height = (int(v) for v in size.split("x"))
    answer, picture = _result(tmp_path, size=size, credit=True, legend_rows=FAILED_ROWS)
    drawn = answer["drawn"]
    notes = " ".join(answer.get("notes") or [])
    regions = {item["region"]: item["box"] for item in drawn if "region" in item}
    lines = _lines(drawn)
    if "legend" not in regions:
        # Absent, and said: the model on the whole picture but the credit's corner.
        assert "the legend is left out of a picture %d by %d pixels" % (width, height) in notes
        assert not lines
        return
    legend_box = regions["legend"]
    credit = regions.get("credit")
    for item in lines:
        box = item["box"]
        # Inside the legend and the picture: nothing past the edge.
        assert legend_box[0] <= box[0] and box[2] <= legend_box[2], item
        assert legend_box[1] <= box[1] and box[3] <= legend_box[3] and box[3] <= height, item
        assert credit is None or not _boxes_meet(box, credit), (item, credit)
        if "colour bar" in regions:
            assert not _boxes_meet(box, regions["colour bar"]), item
    if "colour bar" in regions:
        bar = regions["colour bar"]
        assert bar[3] <= legend_box[3] and (credit is None or not _boxes_meet(bar, credit))
    # Every row drawn is drawn whole; every row asked for is drawn or named as left out.
    said = "".join(item["text"].replace(" ", "") for item in lines)
    for row in FAILED_ROWS:
        whole = row["text"].replace(" ", "")
        assert whole in said or ("'%s" % row["text"][:20]) in notes, (row, said, notes)
    # The verdict is the last thing to go: drawn whatever else is not.
    assert "Failed:1errorand1warning" in said
    if credit is not None:
        # The credit's own place: under the model, or under the band, and drawn there.
        assert credit[3] == height and credit[0] == 0
        assert _ink(picture, credit, background=(255, 255, 255)) > 0


def test_where_rows_are_left_out_the_least_go_first_and_it_is_said_once(tmp_path):
    answer, _picture = _result(tmp_path, size="240x260", credit=True, legend_rows=FAILED_ROWS)
    said = [item["text"] for item in _lines(answer["drawn"])]
    notes = answer.get("notes") or []
    left_out = [note for note in notes if "leaves out what it has no room for" in note]
    assert len(left_out) == 1, notes
    # The subtitle went before the verdict and the material row.
    assert "'Analysed by" in left_out[0]
    joined = "".join(text.replace(" ", "") for text in said)
    assert "Failed:" in joined


def test_a_legend_with_no_room_even_for_its_verdict_is_left_out_and_the_model_takes_the_picture(tmp_path):
    answer, _picture = _result(tmp_path, size="64x48", credit=False, legend_rows=FAILED_ROWS)
    assert answer["drawn"] == [{"region": "model", "box": [0, 0, 64, 48]}]
    assert any("the legend is left out of a picture 64 by 48 pixels" in note for note in answer["notes"])


def test_characters_the_letters_lack_are_drawn_as_a_box_and_named_once(tmp_path):
    rows = [
        {"text": "Failed: 1 error", "role": "failed"},
        {"text": "Spannung \u00fcberschreitet 235 N/mm\u00b2 \u00b1 2 % bei 20 \u00b0C \u4e2d\u4e2d \U0001f600\x07", "role": "line"},
    ]  # fmt: skip
    answer, _picture = _result(tmp_path, size="1024x768", credit=False, legend_rows=rows)
    notes = [note for note in answer.get("notes") or [] if "letters lack" in note]
    assert len(notes) == 1
    assert "U+4E2D" in notes[0] and "U+1F600" in notes[0] and notes[0].count("U+4E2D") == 1
    # What Latin-1 and an engineer write is drawn, and the bell is dropped, not named.
    assert "U+00FC" not in notes[0] and "U+00B2" not in notes[0] and "U+0007" not in notes[0]


def test_the_glb_read_back_is_in_the_part_s_frame_and_its_colours():
    points = [(0.0, 0.0, 0.0), (0.01, 0.0, 0.0), (0.0, 0.02, 0.0), (0.0, 0.0, 0.03)]
    content = cae_support.glb_bytes(points, [(0, 1, 2), (0, 1, 3)], [0, 1, 2, 3])
    read, corners, colours = render_result.read_model(content, "glb")
    # Millimetres and Z up again: the glTF's (x, z, -y) metres turned back.
    found = {tuple(point) for point in np.round(read, 3)}
    assert {(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 20.0, 0.0), (0.0, 0.0, 30.0)} <= found
    assert colours.dtype == np.uint8 and len(corners) >= 2
    assert struct.unpack("<4s", content[:4])[0] == b"glTF"


def test_every_video_type_installs_the_ffmpeg_it_falls_back_to():
    """Decision 7 for every video: where GStreamer is missing, the FFmpeg of the 'imageio-ffmpeg' wheel encodes it.

    'pc healthcheck --filters gstreamer' says so; the design videos ('render:') did
    not install the wheel, only the simulation's ('analysis: multibody: render:'), so 'pc
    design render -t mp4' failed "Neither GStreamer nor FFmpeg" where the
    healthcheck had said it would work.
    """
    import yaml

    with open(os.path.join(RENDER, "partcad.yaml"), encoding="utf-8") as f:
        declared = yaml.safe_load(f)
    runs = declared["analysis"]["multibody"]["render"]
    sections = {"render": declared["render"], "analysis: multibody: render": runs}
    videos = []
    for where, types in sections.items():
        for name, config in types.items():
            if not isinstance(config, dict) or not (
                config.get("container_format") or config.get("path") == "render_video.py"
            ):
                continue
            videos.append((where, name))
            requirements = config.get("pythonRequirements") or []
            assert any(str(r).startswith("imageio-ffmpeg==") for r in requirements), (where, name)
    assert ("render", "mp4") in videos and ("analysis: multibody: render", "webm") in videos and len(videos) >= 20


# --- A moment, a stretch, a length: to the frame (the review of stage 4) ------


@pytest.mark.parametrize(
    "seconds, frame",
    [(0.0, 0), (0.02, 0), (0.039, 0), (0.04, 1), (0.0799, 1), (0.08, 2), (3.99, 99), (4.0, 99)],
)
def test_a_time_names_the_frame_being_shown_at_it(seconds, frame):
    """Frame k is shown from k / 25 s until (k + 1) / 25 s: 0.02 s and 0.039 s are both frame 0 (it was round(), half even)."""
    assert render_run.frame_index(seconds, 25.0, 100) == frame


@pytest.mark.parametrize(
    "start, end, frames",
    [(4.99, 5.0, (124, 125)), (1.0, 3.0, (25, 75)), (0.0, 5.0, (0, 125)), (0.01, 0.02, (0, 1)), (0.03, 0.05, (0, 2))],
)
def test_a_stretch_takes_every_frame_it_touches(start, end, frames):
    """'--from 4.99 --to 5' was refused as "no frame" though frame 124 covers it."""
    assert render_run.frame_range(start, end, 25.0, 125) == frames


@pytest.mark.parametrize(
    "seconds, fps, said", [(10.04, 25, "10.04"), (4.0, 25, "4"), (2.5, 10, "2.5"), (5.0, 10, "5"), (7.0, 1, "7")]
)
def test_a_length_is_said_to_a_frame_s_precision(seconds, fps, said):
    """A 10.04 s recording was called "10 s long"."""
    assert render_run.seconds_text(seconds, fps) == said


def test_a_moment_or_a_stretch_that_is_no_time_is_refused(tmp_path):
    if not _encoders():
        pytest.skip("Neither GStreamer nor FFmpeg is installed here")
    video = _webm(tmp_path)
    for request in ({"at": True}, {"output_format": "video", "container_format": "mp4", "from": True}):
        answer = render_run.process(str(tmp_path / "x.png"), {"video": video, "output_format": "png", **request})
        assert (
            not answer["success"]
            and "is 'before', 'after' or a time" in answer["exception"]
            or ("is a time in seconds, not True" in answer["exception"])
        ), answer


@pytest.mark.parametrize(
    "low, high, threshold, mark",
    [
        (0.0, 300.0, 250.0, 250.0 / 300.0),
        # Off a low end that is not nought: where the threshold is along the bar, not its share of the high end
        # (review Y3, mutant M9 - every test had drawn from nought, where the two are one).
        (100.0, 300.0, 250.0, 0.75),
        (-50.0, 50.0, 0.0, 0.5),
    ],
)
def test_the_limit_is_marked_where_its_threshold_is_along_the_bar(low, high, threshold, mark):
    scale = {
        "quantity": "von Mises stress",
        "unit": "MPa",
        "low": low,
        "high": high,
        "limit": {"threshold": threshold, "name": "yield strength", "unit": "MPa"},
    }
    found, row = render_result.limit_mark(scale, {})
    assert found == pytest.approx(mark)
    assert row["text"] == "Marked on the bar: its yield strength, %s" % render_result.amount(threshold, "MPa")


# --- A large mesh is drawn a chunk at a time, and its overdraw counted (review N2, N5) ---


def _plate(n, colour_of=None):
    """A plate of n x n points 1 mm apart, each point its own colour: '(points, corners, colours)'."""
    i, j = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    points = np.stack([i.ravel(), j.ravel(), np.zeros(n * n)], axis=1).astype(np.float64)
    a = (i[:-1, :-1] * n + j[:-1, :-1]).ravel()
    corners = np.concatenate([np.stack([a, a + 1, a + n], 1), np.stack([a + 1, a + n + 1, a + n], 1)])
    colours = (np.stack([i.ravel() * 7 % 256, j.ravel() * 13 % 256, (i + j).ravel() * 5 % 256], 1)).astype(np.uint8)
    return points, corners, colours


def test_a_mesh_drawn_a_few_triangles_at_a_time_is_the_picture_drawn_all_at_once(monkeypatch):
    points, corners, colours = _plate(60)
    camera = raster_scene.Camera(direction=(0.3, -0.5, 1), up=(0, 1, 0), distance=150, fov=40)
    mesh = raster_scene.ColouredMesh(points, corners, colours)
    whole = raster_scene.draw_unlit(mesh, camera, np.eye(3), 160, 120, (255, 255, 255), supersample=2)
    monkeypatch.setattr(raster_scene, "UNLIT_CHUNK", 97)
    pieces = raster_scene.draw_unlit(mesh, camera, np.eye(3), 160, 120, (255, 255, 255), supersample=2)
    assert len(corners) > 50 * 97
    assert np.array_equal(whole, pieces)
    # The plate is there, in its own colours.
    assert (np.any(whole != 255, axis=2)).sum() > 2000


def test_a_plate_seen_edge_on_is_drawn_however_large_its_triangles_boxes(monkeypatch):
    """Review N5: a box around a thin triangle is no measure of what it draws, and a plate edge-on is all thin ones."""
    points, corners, colours = _plate(200)
    # Turned so that it is nearly edge-on and diagonal: every triangle's box is wide and tall, its area nearly none.
    camera = raster_scene.Camera(direction=(1, 1, 0.02), up=(0, 0, 1), distance=500, fov=40)
    mesh = raster_scene.ColouredMesh(points, corners, colours)
    picture = raster_scene.draw_unlit(mesh, camera, np.eye(3), 200, 150, (255, 255, 255), max_overdraw=4)
    assert (np.any(picture != 255, axis=2)).sum() > 0


def test_a_picture_drawing_past_its_overdraw_is_given_up_after_counting_what_it_drew():
    # A hundred copies of a square over the whole picture: each pixel is drawn a hundred times.
    square = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)]
    points = np.array([(x, y, k * 0.01) for k in range(100) for x, y, _ in square], dtype=np.float64)
    corners = np.array(
        [(4 * k, 4 * k + 1, 4 * k + 2) for k in range(100)] + [(4 * k, 4 * k + 2, 4 * k + 3) for k in range(100)]
    )
    mesh = raster_scene.ColouredMesh(points, corners, np.full((len(points), 3), 90, dtype=np.uint8))
    camera = raster_scene.Camera(direction=(0, 0, 1), up=(0, 1, 0), distance=12, fov=60)
    with pytest.raises(raster_scene.OverDrawn) as raised:
        raster_scene.draw_unlit(mesh, camera, np.eye(3), 100, 100, (255, 255, 255), max_overdraw=10)
    # Counted, not estimated: it drew past the bound before it stopped, and no more than a chunk of samples past it.
    assert 10 <= raised.value.layers < 100
    assert raised.value.samples > 10 * 100 * 100
    # Under a bound it is inside, the same picture is drawn.
    picture = raster_scene.draw_unlit(mesh, camera, np.eye(3), 100, 100, (255, 255, 255), max_overdraw=200)
    assert (np.all(picture == 90, axis=2)).sum() > 5000


def test_the_sentence_a_picture_past_its_overdraw_says_is_what_was_drawn():
    import draw_bound

    draw_bound.configure({"overdraw": 64})
    said = str(draw_bound.overdrawn(1_144_834))
    assert said == (
        "the picture of this result would draw its triangles over its pixels more than 64 times on average, the "
        "most a drawing of a result draws - the 'drawMaxOverdraw' setting (PC_DRAW_MAX_OVERDRAW) says how many"
    )
    draw_bound.configure()


def test_a_strip_and_a_fan_are_read_as_the_triangles_they_draw():
    order = np.arange(6)
    assert render_result.triangle_rows(order, 4).tolist() == [[0, 1, 2], [3, 4, 5]]
    assert render_result.triangle_rows(order, 5).tolist() == [[0, 1, 2], [2, 1, 3], [2, 3, 4], [4, 3, 5]]
    assert render_result.triangle_rows(order, 6).tolist() == [[0, 1, 2], [0, 2, 3], [0, 3, 4], [0, 4, 5]]
    import cae_section

    for mode in (4, 5, 6):
        expected = [list(t) for t in cae_section._triangles(list(range(7)), mode)]  # pylint: disable=protected-access
        assert render_result.triangle_rows(np.arange(7), mode).tolist() == expected
