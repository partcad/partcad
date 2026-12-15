#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The built-in renderer of a simulation's run: 'simulation: render:' of '//builtin/render'.

What 'pc qual sim render' draws, from what the run left in its directory and
never by running it again (docs/design/export-and-render.md, 3.4 and 4.4) - the
picture its plugin took before anything moved and the one when it was over, and
the recording of the whole run where it made one:

  * a 'png' or a 'jpeg' with no 'at' is **the sheet** of the run (5.2): its
    description across the top; the picture before on the left and the one after
    on the right, each captioned, with an arrow from one to the other; and under
    them the legend PartCAD composed - whether the validation held, the criteria,
    how much time was simulated, the plugin and the scene;
  * with 'at' it is **one frame**: 'before' and 'after' are the two pictures the
    sheet is made of, and a number of seconds is the frame of the recording at
    that time;
  * a video type is **the recording**, trimmed to 'from' and 'to' and encoded
    again in the container the file type names ('video_encode', GStreamer or
    FFmpeg, whichever this machine has).

A recording is pictures from one viewpoint at one size, fixed when the run was
asked for, so a frame is picked and not drawn: PartCAD refuses another
viewpoint or a section before this is run, saying so. Every picture and every
frame this writes carries the credit line, unless 'credit' says not to, and the
plugin's pictures carry none of their own: what a package hands back is not
stamped, what PartCAD draws of it is (5.3).
"""

import math
import os
import sys

sys.path.append(os.path.dirname(__file__))
import legend
import render_raster
import video_encode
import wrapper_common

# What this implementation reports for what it produces (see 'partcad.code_version').
CACHE_VERSION = 1

FORMATS = ("png", "jpeg", "video")

# What a sheet is laid out on: a page's white.
SHEET_BACKGROUND = (255, 255, 255)

# Frames a second a plugin records at when the request does not say: the
# simulation's 25 ('partcad.simulation.VIDEO_FPS').
DEFAULT_RECORDING_FPS = 25.0


class OptionError(ValueError):
    """The picture or the video cannot be made as the request asks."""


def process(path, request):
    try:
        return _process(path, request)
    except (OptionError, render_raster.OptionError) as e:
        return {"success": False, "exception": "The run cannot be rendered as asked: %s" % e}
    except video_encode.GStreamerError as e:
        return {"success": False, "exception": str(e)}
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": wrapper_common.exception_to_str(e)}


def _process(path, request):
    fmt = str(request.get("output_format") or "png").lower()
    if fmt not in FORMATS:
        raise OptionError("'output_format' is one of %s, not %r" % (", ".join(FORMATS), fmt))
    if fmt == "video":
        return _video(path, request)
    at = request.get("at")
    if at is None:
        image, drawn = sheet(request)
    else:
        image = frame_at(request, at)
        drawn = None
        size = request.get("size")
        if size:
            width, height = render_raster.size_of(request)
            image, _box = legend.fitted(image, width, height, (0, 0, 0))
    if wrapper_common.credit_wanted(request):
        # Against the sheet's page; a frame's line is decided against what is under it.
        wrapper_common.draw_credit_image(image, SHEET_BACKGROUND if at is None else None)
    _save(image, path, fmt, request)
    result = {"success": True, "exception": None, "files": []}
    if drawn is not None:
        result["drawn"] = drawn.as_list()
    left_out = wrapper_common.credit_left_out(*image.size) if wrapper_common.credit_wanted(request) else None
    if left_out:
        result["notes"] = [left_out]
    return result


def _save(image, path, fmt, request):
    if fmt == "jpeg":
        quality = int(render_raster.number(request, "quality", 85, low=1, high=100, integer=True))
        image.convert("RGB").save(path, format="JPEG", quality=quality)
    else:
        image.save(path, format="PNG")


def _picture(path):
    from PIL import Image

    with Image.open(path) as opened:
        return opened.convert("RGB")


def moment_picture(request, moment):
    """The picture of the run at 'before' or 'after': the plugin's own, or the first or last frame of its recording."""
    path = request.get(moment)
    if path and os.path.isfile(path):
        return _picture(path)
    video = request.get("video")
    if video and os.path.isfile(video):
        frames = recording(request)
        if not frames["count"]:
            raise OptionError("the recording of the run holds no frame")
        return frame_of(request, 0 if moment == "before" else frames["count"] - 1)
    raise OptionError("the run left no picture of '%s' and no recording to take one from" % moment)


def recording(request):
    """What the run's recording is: '{width, height, fps, seconds, count}'."""
    video = request.get("video")
    if not video or not os.path.isfile(video):
        raise OptionError("the run left no recording")
    found = video_encode.discover(video)
    fps = float(request.get("recording_fps") or DEFAULT_RECORDING_FPS)
    width, height = found.get("width"), found.get("height")
    if not width or not height:
        raise OptionError("the recording does not say how large its frames are")
    seconds = found.get("duration")
    count = video_encode.frames_in(seconds, fps) if seconds else 0
    return {"width": int(width), "height": int(height), "fps": fps, "seconds": seconds or 0.0, "count": count}


def frame_of(request, index):
    """Frame 'index' of the recording, at its own size, as a Pillow image."""
    from PIL import Image

    found = recording(request)
    frame = None
    for frame in video_encode.decode_frames(
        request["video"], found["width"], found["height"], found["fps"], limit=index + 1, duration=found["seconds"]
    ):
        pass
    if frame is None:
        raise OptionError("the recording holds no frame %d" % index)
    return Image.fromarray(frame, "RGB")


def frame_at(request, at):
    """The picture of the run at 'at': 'before', 'after', or a time in seconds, the frame of the recording then."""
    if at in ("before", "after"):
        return moment_picture(request, at)
    try:
        seconds = float(at)
    except (TypeError, ValueError):
        raise OptionError("'at' is 'before', 'after' or a time in seconds, not %r" % (at,)) from None
    found = recording(request)
    if not math.isfinite(seconds) or seconds < 0 or seconds > found["seconds"] + 1e-9:
        raise OptionError(
            "the recording of the run is %.3g s long, so there is no frame at %g s" % (found["seconds"], seconds)
        )
    index = min(int(round(seconds * found["fps"])), max(0, found["count"] - 1))
    return frame_of(request, index)


def sheet(request):
    """The run on one sheet (5.2): a Pillow image and what it says, where ('legend.Drawn')."""
    from PIL import Image

    said = request.get("sheet") or {}
    before = moment_picture(request, "before")
    after = moment_picture(request, "after")
    # Both pictures at one height: the taller of the two, each its own shape.
    picture_h = max(before.size[1], after.size[1])
    if request.get("size"):
        width, height = render_raster.size_of(request)
    else:
        width = int(round(2 * max(before.size[0], after.size[0]) * 1.22))
        height = int(round(picture_h * 1.75))
    cap = legend.cap_for(width, height)
    margin = int(round(cap * 2.0))
    gap = int(round(max(cap * 6.0, width * 0.08)))
    column = (width - 2 * margin - gap) // 2
    rows_top = [{"text": said.get("title") or "", "role": "title"}] if said.get("title") else []
    if said.get("subtitle"):
        rows_top.append({"text": said["subtitle"], "role": "subtitle"})
    # The legend, unless the file type or the command line says not ('--no-legend').
    rows_bottom = [row for row in said.get("legend_rows") or [] if isinstance(row, dict) and row.get("text")]
    if not _flag(request.get("legend"), True):
        rows_bottom = []
    captions = said.get("captions") or {}
    caption_h = (
        legend.LEADING
        * cap
        * max(len(legend.wrap(captions.get(moment) or moment, cap, column)) for moment in ("before", "after"))
    )
    # What the text takes, and the pictures the rest, at their own shape.
    text_h = legend.rows_height(rows_top, cap, width - 2 * margin) + legend.rows_height(
        rows_bottom, cap, width - 2 * margin
    )
    credit_h = cap * 3.0
    room = height - 2 * margin - text_h - caption_h - credit_h - cap * 2.0
    if room < cap * 4:
        # More to say than the page holds: the page grows down, and nothing is cut.
        height = int(math.ceil(height - room + cap * 4 + picture_h * 0.5))
        room = height - 2 * margin - text_h - caption_h - credit_h - cap * 2.0
    image = Image.new("RGB", (width, height), SHEET_BACKGROUND)
    drawn = legend.Drawn()
    y = legend.draw_rows(image, rows_top, (margin, margin, width - margin, height), cap, SHEET_BACKGROUND, drawn)
    y = int(round(y + cap))
    boxes = {}
    for moment, picture, left in (("before", before, margin), ("after", after, margin + column + gap)):
        fitted, box = legend.fitted(picture, column, int(room), SHEET_BACKGROUND)
        image.paste(fitted, (left, y))
        boxes[moment] = (left + box[0], y + box[1], left + box[2], y + box[3])
        drawn.region(moment, boxes[moment])
    middle = y + room / 2.0
    legend.arrow(
        image,
        (boxes["before"][2] + gap * 0.2, middle),
        (boxes["after"][0] - gap * 0.2, middle),
        max(2.0, cap * 0.35),
        legend.ink("line", SHEET_BACKGROUND),
    )
    drawn.region("arrow", (boxes["before"][2], int(middle - cap), boxes["after"][0], int(middle + cap)))
    below = y + int(room)
    for moment in ("before", "after"):
        # Under its picture, from the picture's left edge.
        left = boxes[moment][0]
        caption = captions.get(moment) or moment
        legend.draw_rows(
            image,
            [{"text": caption, "role": "line"}],
            (left, below, max(boxes[moment][2], left + column // 2), height),
            cap,
            SHEET_BACKGROUND,
            drawn,
        )
    y = below + caption_h + cap
    legend.draw_rows(image, rows_bottom, (margin, y, width - margin, height), cap, SHEET_BACKGROUND, drawn)
    return image, drawn


def _video(path, request):
    """The recording, trimmed to 'from' and 'to' and encoded again in the container the file type names."""
    if request.get("at") is not None:
        raise OptionError("a video is a stretch of the run, not one moment: say '--from' and '--to', not '--at'")
    container = request.get("container_format")
    if container not in video_encode.CONTAINERS:
        raise OptionError(
            "'container_format' is one of %s, not %r" % (", ".join(sorted(video_encode.CONTAINERS)), container)
        )
    found = recording(request)
    start = _seconds(request, "from", 0.0)
    end = _seconds(request, "to", found["seconds"])
    if start > found["seconds"] + 1e-9 or end > found["seconds"] + 1e-9:
        raise OptionError(
            "the recording of the run is %.3g s long, so it has nothing from %g s to %g s"
            % (found["seconds"], start, end)
        )
    if end <= start:
        raise OptionError("'to' (%g s) is not after 'from' (%g s)" % (end, start))
    fps = found["fps"]
    first = int(round(start * fps))
    last = min(int(round(end * fps)), found["count"])
    if last <= first:
        raise OptionError("there is no frame of the recording from %g s to %g s" % (start, end))
    width, height = found["width"], found["height"]
    if request.get("size"):
        width, height = render_raster.size_of(request)
    # A video's frame is two pixels at a time each way: its colour is halved.
    width, height = width - width % 2, height - height % 2
    credit = wrapper_common.credit_frame_drawer(width, height, None) if wrapper_common.credit_wanted(request) else None

    def frames():
        for index, frame in enumerate(
            video_encode.decode_frames(request["video"], width, height, fps, limit=last, duration=found["seconds"])
        ):
            if index < first:
                continue
            if credit is not None:
                frame = credit(frame.copy())
            yield frame

    directory = os.path.dirname(os.path.abspath(path))
    partial = os.path.join(directory, ".%s.partial" % os.path.basename(path))
    pipeline = video_encode.pipeline(
        partial,
        container,
        width,
        height,
        fps,
        preset=request.get("preset") or video_encode.DEFAULT_PRESET,
        quality=video_encode.quality_of(request.get("quality")),
    )
    try:
        _before, written = pipeline.run(frames())
        os.replace(partial, path)
    finally:
        if os.path.exists(partial):
            os.remove(partial)
    result = {"success": True, "exception": None, "files": []}
    result["video"] = {
        "width": width,
        "height": height,
        "fps": fps,
        "frames": written,
        "seconds": written / float(fps),
        "from": first / float(fps),
        "encoder": pipeline.backend,
    }
    left_out = wrapper_common.credit_left_out(width, height) if wrapper_common.credit_wanted(request) else None
    if left_out:
        result["notes"] = [left_out]
    return result


def _flag(value, default):
    """A flag of the request, read as the protocol reads one; 'default' where it is not said."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "no", "off", "0", "")
    return bool(value)


def _seconds(request, key, default):
    value = request.get(key)
    if value is None:
        return float(default)
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        raise OptionError("'%s' is a time in seconds, not %r" % (key, value)) from None
    if not math.isfinite(seconds) or seconds < 0:
        raise OptionError("'%s' is a time of nought seconds or more, not %r" % (key, value))
    return seconds
