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
    {
        "text": "Failed: 1 finding; the worst: ERROR The part yields under this load: peak stress 412 MPa against "
        "a yield strength of 250 MPa.",
        "role": "failed",
    },
    {"text": "Material failed: steel - von Mises stress peaks at 412 MPa, past its yield strength of 250 MPa", "role": "failed"},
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
    assert under == ["0 Pa", "1e+08 Pa"]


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
    rows = [{"text": "row %d of a legend that goes on " % k * 3, "role": "line"} for k in range(30)]
    answer, _picture = _result(tmp_path, size="640x480", legend_rows=rows)
    said = "".join(item["text"].replace(" ", "") for item in _lines(answer["drawn"], "line"))
    assert said == "".join(row["text"].replace(" ", "") for row in rows)


def test_the_credit_is_drawn_and_left_off_alone(tmp_path):
    _answer, with_credit = _result(tmp_path, size="640x480", credit=True)
    _answer, without = _result(tmp_path, size="640x480", credit=False)
    difference = np.any(np.asarray(with_credit) != np.asarray(without), axis=2)
    rows, columns = np.nonzero(difference)
    assert len(rows)
    # Only in the bottom left corner.
    assert rows.min() > 480 * 0.9 and columns.max() < 640 * 0.5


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
    fake = tmp_path / "ffmpeg"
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


def test_legend_wrap_keeps_every_character():
    text = "A verylongwordthatcannotbebrokenbetweenwords and then some words that wrap"
    lines = legend.wrap(text, 10, 120)
    assert "".join(lines).replace(" ", "") == text.replace(" ", "")
    assert all(legend.text_width(line, 10) <= 120 + 1e-6 for line in lines)


def test_the_glb_read_back_is_in_the_part_s_frame_and_its_colours():
    points = [(0.0, 0.0, 0.0), (0.01, 0.0, 0.0), (0.0, 0.02, 0.0), (0.0, 0.0, 0.03)]
    content = cae_support.glb_bytes(points, [(0, 1, 2), (0, 1, 3)], [0, 1, 2, 3])
    read, corners, colours = render_result.read_model(content, "glb")
    # Millimetres and Z up again: the glTF's (x, z, -y) metres turned back.
    found = {tuple(point) for point in np.round(read, 3)}
    assert {(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 20.0, 0.0), (0.0, 0.0, 30.0)} <= found
    assert colours.dtype == np.uint8 and len(corners) >= 2
    assert struct.unpack("<4s", content[:4])[0] == b"glTF"
