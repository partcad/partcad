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

**A run that wrote a poses feed is drawn, not picked** (4.2 to 4.4): the request
names the directory of its frames ('poses'), carries the scene PartCAD wrote
('wrapped', 'shape_tree') and the run's first and last state ('states'), and
every picture is the scene with each body where the feed says it was - from the
viewpoint, at the size and in the look the request asks for, as a design's
shaded picture is ('run_poses'). The sheet's two pictures are the two states,
which the run's record holds, so they never wait on a frame; 'at' a time is the
frame shown then; a video is every frame from 'from' to 'to', drawn and encoded.
With 'poses_live' the frames are still landing: the video is encoded as each one
does, into the file asked for, which grows as the run goes - and a run that
fails or is stopped halfway leaves the video of what ran. With 'poses_keep_up'
besides - a watch, which shows the run as it happens - the drawing that falls
that many seconds behind the run goes to the newest frame, holding the picture
before it over the frames passed over: the video is then a preview, and says so
in its answer ('skipped') and in its title.
"""

import math
import os
import sys
import time

sys.path.append(os.path.dirname(__file__))
import legend
import render_raster
import video_encode
import wrapper_common

# What this implementation reports for what it produces (see 'partcad.code_version').
CACHE_VERSION = 3

FORMATS = ("png", "jpeg", "video", "glb")

# What a sheet is laid out on: a page's white.
SHEET_BACKGROUND = (255, 255, 255)

# Frames a second a plugin records at when the request does not say: the
# simulation's 25 ('partcad.simulation.VIDEO_FPS').
DEFAULT_RECORDING_FPS = 25.0


class OptionError(ValueError):
    """The picture or the video cannot be made as the request asks."""


def video_codec(container, request):
    """The video codec 'request' asks for ('codec'), held to what 'container' carries; None for the container's own.

    What an editor's player plays is asked for by it - VS Code's webview plays
    VP8 WebM and not VP9 (review E1 of the N re-check); a file saved keeps its
    type's own default.
    """
    asked = request.get("codec")
    if asked is None:
        return None
    try:
        return video_encode.codec_for(container, asked, "video")
    except ValueError as e:
        raise OptionError(str(e)) from None


def process(path, request):
    import run_mesh

    try:
        return _process(path, request)
    except (OptionError, render_raster.OptionError) as e:
        return {"success": False, "exception": "The run cannot be rendered as asked: %s" % e}
    except run_mesh.FrameError as e:
        return {"success": False, "exception": "The run cannot be drawn: %s" % e}
    except MemoryError:
        import draw_bound

        return {"success": False, "exception": str(draw_bound.from_memory_error("drawing this run"))}
    except video_encode.GStreamerError as e:
        return {"success": False, "exception": str(e)}
    except Exception as e:  # pylint: disable=broad-except
        import draw_bound

        # One clause for both: a bare 'raise' here used to skip the clauses
        # after it, so any other failure was said again by the core.
        if isinstance(e, draw_bound.Over):
            return {"success": False, "exception": str(e)}
        return wrapper_common.failure(e)


# What a 'range' asked of a run that hands over no values is refused with.
NO_RANGE = "'range' is what the colours of a run's values span, and this run hands over none: %s"
NO_RANGE_POSES = "its plugin hands over where its bodies are ('feed: poses'), which are drawn in their own colours"
NO_RANGE_RECORDING = "what it left is its plugin's own recording and pictures, coloured as the plugin drew them"


def _process(path, request):
    fmt = str(request.get("output_format") or "png").lower()
    if fmt not in FORMATS:
        raise OptionError("'output_format' is one of %s, not %r" % (", ".join(FORMATS), fmt))
    if from_mesh(request):
        # Its frames are its geometry, read here under the bounds a drawing
        # is held to (review N1: the daemon read no array of them).
        import draw_bound

        draw_bound.configure(request.get("draw_limits"), address_limit=True)
    elif request.get("range") not in (None, "auto"):
        # Only a run that hands over a value per point has colours on a range
        # (review V8 of stage 9): the rest are drawn as they are.
        raise OptionError(NO_RANGE % (NO_RANGE_POSES if from_poses(request) else NO_RANGE_RECORDING))
    if fmt == "video":
        if from_mesh(request):
            return _mesh_video(path, request)
        return _drawn_video(path, request) if from_poses(request) else _video(path, request)
    if fmt == "glb":
        return _mesh_glb(path, request) if from_mesh(request) else _drawn_glb(path, request)
    at = request.get("at")
    notes = []
    if at is None:
        image, drawn, notes = sheet(request)
    else:
        image = frame_at(request, at)
        drawn = request.pop(_DRAWN, None)
        size = request.get("size")
        if size:
            width, height = render_raster.size_of(request)
            image, _box = legend.fitted(image, width, height, (0, 0, 0))
    if wrapper_common.credit_wanted(request):
        # Against the sheet's page; a frame's line is decided against what is under it.
        wrapper_common.draw_credit_image(image, SHEET_BACKGROUND if at is None else None)
    _save(image, path, fmt, request)
    result = {"success": True, "exception": None, "files": []}
    warnings = request.get(_WARNINGS)
    if warnings:
        result["warnings"] = list(dict.fromkeys(warnings))
    if drawn is not None:
        result["drawn"] = drawn.as_list()
    left_out = wrapper_common.credit_left_out(*image.size) if wrapper_common.credit_wanted(request) else None
    if left_out:
        notes = [left_out] + notes
    if notes:
        result["notes"] = notes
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
    """The picture of the run at 'before' or 'after': the plugin's own, or the first or last frame of its recording.

    Of a run drawn from its poses, the scene in the state the record holds for
    that moment, framed with the other one ('_drawn_moments').
    """
    if from_mesh(request):
        cached = request.get("_moments")
        if cached is None:
            cached = request["_moments"] = _mesh_moments(request)
        return cached[moment]
    if from_poses(request):
        return _drawn_moments(request)[moment]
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


# How far a time may be off a frame's edge and still be on it: a time written
# in decimal ('0.04 s' at 25 frames a second) is not one in binary.
_EDGE = 1e-6


def frame_index(seconds, fps, count):
    """The frame being shown at 'seconds': the one whose time it is in, the last at the very end.

    Frame k is shown from k / fps until (k + 1) / fps, so a time names the frame
    it falls in (the floor) - 0.039 s is still frame 0 at 25 frames a second -
    and the end of the recording names its last frame.
    """
    return min(max(0, int(math.floor(seconds * fps + _EDGE))), max(0, count - 1))


def frame_range(start, end, fps, count):
    """'(first, last)': the frames a stretch from 'start' to 'end' touches, 'last' past the end.

    Every frame shown at some moment of it: from the one shown at 'start' to the
    one shown just before 'end' - '--from 4.99 --to 5' of a five-second
    recording at 25 frames a second is frame 124, which covers it.
    """
    first = max(0, int(math.floor(start * fps + _EDGE)))
    last = min(int(math.ceil(end * fps - _EDGE)), count)
    return first, last


def seconds_text(seconds, fps):
    """'seconds' as a length is said, to a frame's precision: '10.04 s' of a recording at 25 frames a second."""
    places = max(0, int(math.ceil(math.log10(max(float(fps), 1.0)) - 1e-9)))
    return ("%.*f" % (places, seconds)).rstrip("0").rstrip(".") if places else "%d" % round(seconds)


def frame_at(request, at):
    """The picture of the run at 'at': 'before', 'after', or a time in seconds, the frame of the recording then."""
    if at in ("before", "after"):
        return moment_picture(request, at)
    if isinstance(at, bool):
        raise OptionError("'at' is 'before', 'after' or a time in seconds, not %r" % (at,))
    try:
        seconds = float(at)
    except (TypeError, ValueError):
        raise OptionError("'at' is 'before', 'after' or a time in seconds, not %r" % (at,)) from None
    if from_mesh(request):
        return _mesh_at(request, seconds)
    if from_poses(request):
        return _drawn_at(request, seconds)
    found = recording(request)
    if not math.isfinite(seconds) or seconds < 0 or seconds > found["seconds"] + _EDGE:
        raise OptionError(
            "the recording of the run is %s s long, so there is no frame at %g s"
            % (seconds_text(found["seconds"], found["fps"]), seconds)
        )
    return frame_of(request, frame_index(seconds, found["fps"], found["count"]))


# How much of a sheet of a size asked for its text may take at the most: the
# pictures are the sheet, and the title, the captions and the legend give way to
# them - smaller, then cut short - before they give way to the text.
TEXT_SHARE = 1.0 / 3.0


def sheet(request):
    """The run on one sheet (5.2): a Pillow image, what it says and where ('legend.Drawn'), and its notes.

    **The pictures are the sheet.** With no size asked it is as large as it
    needs to be to show both at the size they were taken, the text around them
    at the size it is read at. With a size asked the text has a third of its
    height at the most: smaller to fit, down to the smallest that is read, then
    each row on one line cut short with '...', then without its least rows (the
    legend's last first, the title's, and whether the validation held last of
    all) - said once - and the pictures have the rest.
    """
    from PIL import Image

    said = request.get("sheet") or {}
    before = moment_picture(request, "before")
    after = moment_picture(request, "after")
    picture_w = max(before.size[0], after.size[0])
    picture_h = max(before.size[1], after.size[1])
    asked = bool(request.get("size"))
    rows_top = [{"text": said.get("title") or "", "role": "title"}] if said.get("title") else []
    if said.get("subtitle"):
        rows_top.append({"text": said["subtitle"], "role": "subtitle"})
    # The legend, unless the file type or the command line says not ('--no-legend').
    rows_bottom = [row for row in said.get("legend_rows") or [] if isinstance(row, dict) and row.get("text")]
    if request.get(_SCALE_ROW):
        # What a mesh run's colours are: its values on PartCAD's ramp, low to high.
        rows_bottom.append(request[_SCALE_ROW])
    if not _flag(request.get("legend"), True):
        rows_bottom = []
    captions = said.get("captions") or {}
    credit = wrapper_common.credit_wanted(request)

    if asked:
        width, height = render_raster.size_of(request)
        cap_max = legend.cap_for(width, height)
    else:
        cap_max = legend.cap_for(2 * picture_w, picture_h)
        width = None
    text, notes = _fit_sheet_text(rows_top, captions, rows_bottom, width, picture_w, cap_max, height if asked else None)
    cap, margin, gap = text["cap"], text["margin"], text["gap"]
    width = text["width"]
    column = (width - 2 * margin - gap) // 2
    if asked:
        corner = wrapper_common.credit_corner(width, height) if credit else None
        bottom_strip = max(margin, corner[1] if corner else 0)
        room = int(height - margin - bottom_strip - text["height"] - 2 * cap)
        room = max(room, 1)
    else:
        room = picture_h
        # Laid out first, then measured: the credit's corner of the sheet it makes.
        height = int(math.ceil(margin + text["height"] + 2 * cap + room))
        corner = wrapper_common.credit_corner(width, height + margin) if credit else None
        height += max(margin, corner[1] if corner else 0)
        corner = wrapper_common.credit_corner(width, height) if credit else None
    image = Image.new("RGB", (width, height), SHEET_BACKGROUND)
    drawn = legend.Drawn()
    y = legend.draw_rows(image, text["top"], (margin, margin, width - margin, height), cap, SHEET_BACKGROUND, drawn)
    y = int(round(y + cap))
    boxes = {}
    for moment, picture, left in (("before", before, margin), ("after", after, margin + column + gap)):
        if asked or picture.size[0] > column or picture.size[1] > room:
            fitted, box = legend.fitted(picture, column, int(room), SHEET_BACKGROUND)
        else:
            # At the size it was taken, centred in its column.
            fitted, box = legend.fitted(picture, picture.size[0], picture.size[1], SHEET_BACKGROUND)
            dx, dy = (column - picture.size[0]) // 2, (room - picture.size[1]) // 2
            box = (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)
            fitted_left, fitted_top = left + dx, y + dy
            image.paste(fitted, (fitted_left, fitted_top))
            boxes[moment] = (left + box[0], y + box[1], left + box[2], y + box[3])
            drawn.region(moment, boxes[moment])
            continue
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
    for moment, column_left in (("before", margin), ("after", margin + column + gap)):
        # Under its picture, from the picture's left edge, on one line that
        # ends where its column does.
        left = boxes[moment][0]
        room_right = column_left + column - left
        caption = legend.ellipsized(text["captions"][moment], cap, room_right)
        legend.draw_rows(
            image,
            [{"text": caption, "role": "line"}],
            (left, below, left + room_right, height),
            cap,
            SHEET_BACKGROUND,
            drawn,
        )
    y = below + text["caption_height"] + cap
    legend.draw_rows(image, text["bottom"], (margin, y, width - margin, height), cap, SHEET_BACKGROUND, drawn)
    if corner:
        drawn.region("credit", (0, height - corner[1], corner[0], height))
    return image, drawn, notes


def _fit_sheet_text(rows_top, captions, rows_bottom, width, picture_w, cap_max, height):
    """The sheet's text at the size it fits, and its frame: '({...}, notes)'.

    'width' and 'height' are the sheet's where a size was asked, None where it is
    laid out around the pictures ('picture_w' wide each), which leaves the text
    all the height it needs; with them it has TEXT_SHARE of the height at the
    most. Answers the cap height, the margin, the gap between the pictures, the
    sheet's width, the rows above and below the pictures as they are drawn, the
    captions, and how tall all of it is.
    """

    def frame(cap):
        margin = int(round(cap * 2.0))
        if width is None:
            gap = int(round(max(cap * 6.0, picture_w * 0.16)))
            sheet_w = 2 * margin + 2 * picture_w + gap
        else:
            sheet_w = width
            gap = int(round(max(cap * 6.0, width * 0.08)))
        return margin, gap, sheet_w, max(1, (sheet_w - 2 * margin - gap) // 2)

    def height_of(cap, top, bottom, single):
        margin, _gap, sheet_w, _column = frame(cap)
        rows = list(top) + list(bottom)
        if single:
            text = sum(legend.LEADING * cap * _size(row) for row in rows)
        else:
            text = legend.rows_height(rows, cap, sheet_w - 2 * margin)
        # And the captions, on one line.
        return text + legend.LEADING * cap

    budget = float("inf") if height is None else height * TEXT_SHARE
    notes = []
    top, bottom = list(rows_top), list(rows_bottom)
    # Smaller, as far as the smallest size that is read ...
    cap = max(float(cap_max), legend.FLOOR_CAP)
    while height_of(cap, top, bottom, False) > budget and cap > legend.FLOOR_CAP:
        cap = max(legend.FLOOR_CAP, cap * 0.92)
    single = height_of(cap, top, bottom, False) > budget
    if single and height_of(cap, top, bottom, True) > budget:
        # ... then each row on one line, cut short, and then without its least
        # rows: the legend's last first, whether the validation held last of all.
        _cap, kept, left_out = legend.fit(
            top + bottom,
            lambda kept, c: height_of(c, kept, [], True),
            budget,
            cap,
            floor=cap,
        )
        top = [row for row in top if any(row is k for k in kept)]
        bottom = [row for row in bottom if any(row is k for k in kept)]
        note = legend.left_out_note("sheet", left_out, frame(cap)[2], height or 0)
        if note:
            notes.append(note)
    margin, gap, sheet_w, column = frame(cap)
    inner = sheet_w - 2 * margin
    asked_for = top + bottom
    if single:
        top = [dict(row, text=legend.ellipsized(row["text"], cap * _size(row), inner)) for row in top]
        bottom = [dict(row, text=legend.ellipsized(row["text"], cap, inner)) for row in bottom]
    else:
        # A row that cannot be wrapped at all at this size is cut short on its own.
        top = [_wrapped_or_cut(row, cap * _size(row), inner) for row in top]
        bottom = [_wrapped_or_cut(row, cap, inner) for row in bottom]
    cut = [row for row, drawn in zip(asked_for, top + bottom) if drawn["text"] != row["text"]]
    if cut:
        notes.append(
            "the sheet of a picture %d by %d pixels cuts short what it has no room for whole beside its pictures: %s"
            % (sheet_w, height or 0, "; ".join("'%s'" % " ".join(row["text"].split())[:60] for row in cut))
        )
    shown = {moment: legend.ellipsized(captions.get(moment) or moment, cap, column) for moment in ("before", "after")}
    missing = legend.missing_note(top + bottom + [{"text": text} for text in shown.values()])
    if missing:
        notes.append(missing)
    caption_height = legend.LEADING * cap
    return (
        {
            "cap": cap,
            "margin": margin,
            "gap": gap,
            "width": sheet_w,
            "top": top,
            "bottom": bottom,
            "captions": shown,
            "height": legend.rows_height(top, cap, inner) + legend.rows_height(bottom, cap, inner) + caption_height,
            "caption_height": caption_height,
        },
        notes,
    )


def _size(row):
    """How much larger than a line a row is drawn: a title TITLE_SCALE of it."""
    return legend.TITLE_SCALE if row.get("role") == "title" else 1.0


def _wrapped_or_cut(row, cap, width):
    if legend.wrap(row.get("text", ""), cap, width) is None:
        return dict(row, text=legend.ellipsized(row["text"], cap, width))
    return row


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
    if start > found["seconds"] + _EDGE or end > found["seconds"] + _EDGE:
        raise OptionError(
            "the recording of the run is %s s long, so it has nothing from %g s to %g s"
            % (seconds_text(found["seconds"], found["fps"]), start, end)
        )
    if end <= start:
        raise OptionError("'to' (%g s) is not after 'from' (%g s)" % (end, start))
    fps = found["fps"]
    first, last = frame_range(start, end, fps, found["count"])
    if last <= first:
        raise OptionError("there is no frame of the recording from %g s to %g s" % (start, end))
    width, height = found["width"], found["height"]
    if request.get("size"):
        width, height = render_raster.size_of(request)
    # A video's frame is two pixels at a time each way: its colour is halved.
    width, height = width - width % 2, height - height % 2
    credit = wrapper_common.credit_frame_drawer(width, height, None) if wrapper_common.credit_wanted(request) else None

    # At fewer frames a second where 'fps' asks fewer (review H5 of the G re-check).
    recorded = fps
    fps = _drawn_rate(request, recorded)

    def stretch():
        for index, frame in enumerate(
            video_encode.decode_frames(request["video"], width, height, recorded, limit=last, duration=found["seconds"])
        ):
            if index >= first:
                yield frame

    def frames():
        for frame in _sampled(stretch(), recorded, fps):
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
        video_codec=video_codec(container, request),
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
        "from": first / float(recorded),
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
    if isinstance(value, bool):
        raise OptionError("'%s' is a time in seconds, not %r" % (key, value))
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        raise OptionError("'%s' is a time in seconds, not %r" % (key, value)) from None
    if not math.isfinite(seconds) or seconds < 0:
        raise OptionError("'%s' is a time of nought seconds or more, not %r" % (key, value))
    return seconds


# ---------------------------------------------------------------------------
# A run drawn from its poses
# ---------------------------------------------------------------------------

# Where a request names the directory of a run's frames, the run's first and
# last state, and whether the frames are still landing ('run_poses').
POSES_KEY = "poses"
STATES_KEY = "states"
LIVE_KEY = "poses_live"
# How far, in seconds of the run, a video drawn live for a watch may fall behind
# the newest frame landed before it goes to that frame ('run_poses.Poses.frames').
KEEP_UP_KEY = "poses_keep_up"

# Why a picture of a frame the run handed over and PartCAD refused cannot be
# drawn (review W1 of stage 9) - as the daemon says it ('partcad.run_render.refused_said').
REFUSED_SAID = (
    "frame %d of the run, at %g s, was refused when the run handed it over, as was said then: there is no "
    "picture of it - a picture of any frame the run kept can be drawn"
)
# How many frames the run has and at what rate, where it is over: what the feed's
# summary says ('partcad.feeds.Run.summary').
FRAMES_KEY = "feed_frames"
RATE_KEY = "feed_rate"
# '{"frames", "time"}' where the run's bound ('simulation.maxFrames') cut it.
CUT_KEY = "feed_cut"
# Where a video drawn live says it is ready - its scene loaded, waiting for the
# first frame - for the run to be started then (review H5 of the G re-check).
READY_KEY = "poses_ready"
# Where a video says how far it has got, beside its file ('record_render._drawn_watched').
PROGRESS_KEY = "progress"


def cut_said(request) -> str:
    """' (cut at t = 0.4 s by the 10 frames a run keeps, ...)' where the run's bound cut it, or ''."""
    cut = request.get(CUT_KEY)
    if not isinstance(cut, dict):
        return ""
    try:
        frames, time = int(cut["frames"]), float(cut["time"])
    except (KeyError, TypeError, ValueError):
        return ""
    return " (cut at t = %g s by the %d frames a run keeps: 'simulation.maxFrames', PC_SIMULATION_MAX_FRAMES)" % (
        time,
        frames,
    )


# Where the warnings of drawing a run gather on the request, said once each.
_WARNINGS = "_warnings"

# The size each of a sheet's two pictures is drawn at when no size is asked:
# the sheet is laid out around them.
PICTURE_SIZE = (800, 600)
# A frame's or a video's size when no size is asked: HD.
FRAME_SIZE = (1280, 720)


def from_poses(request):
    """Whether this run is drawn from its poses: it names its frames and carries its scene."""
    return bool(request.get(POSES_KEY)) and request.get("wrapped") is not None


def from_mesh(request):
    """Whether this run is drawn from a mesh feed: the frames it names are a mesh's ('run_mesh').

    Its frames are its geometry: the scene it ran in is not drawn.
    """
    if not request.get(POSES_KEY):
        return False
    cached = request.get("_from_mesh")
    if cached is None:
        import run_mesh

        cached = request["_from_mesh"] = run_mesh.is_mesh(request, POSES_KEY)
    return cached


def _mesh(request):
    import run_mesh

    return run_mesh.MeshFrames(request[POSES_KEY], _warnings(request))


def _mesh_length(request, frames):
    """'(count, rate, seconds)' of a mesh run over, as '_run_length' says a poses run's."""
    manifest = frames.manifest() or {}
    rate = float(request.get(RATE_KEY) or manifest.get("rate") or DEFAULT_RECORDING_FPS)
    count = request.get(FRAMES_KEY)
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        count = frames.count()
    return count, rate, count / rate


def _mesh_moments(request):
    """'{"before", "after"}' of a mesh run: its first and last frames drawn, framed on both, on one scale.

    And the row the sheet says that scale in ('_SCALE_ROW'), where the frames
    hold a value per point.
    """
    import run_mesh

    frames = _mesh(request)
    count, _rate, _length = _mesh_length(request, frames)
    kept = [index for index in range(count) if not frames.refused(index)]
    if not kept:
        raise OptionError("the run handed over no frame to take its states from")
    # Its first and last frames kept: a refused one has no picture.
    ends = [kept[0], kept[-1]] if len(kept) > 1 else kept
    surveyed = run_mesh.survey(frames.frames(ends, picture=True), request.get("range"))
    width, height = PICTURE_SIZE
    drawn = run_mesh.Drawn(request, width, height, surveyed, frames.manifest(), legend=False)
    pictures = [drawn.picture(frame) for frame in frames.frames(ends, picture=True)]
    row = drawn.scale_row()
    if row is not None:
        request[_SCALE_ROW] = row
    return {"before": pictures[0], "after": pictures[-1]}


# The row a sheet of a mesh run says its colours in, set as its pictures are drawn.
_SCALE_ROW = "_mesh_scale_row"


def _mesh_at(request, seconds):
    """A mesh run drawn as it was at 'seconds': the frame shown then, at the size asked or HD, with its legend."""
    import run_mesh

    frames = _mesh(request)
    count, rate, length = _mesh_length(request, frames)
    if not count or not math.isfinite(seconds) or seconds < 0 or seconds > length + _EDGE:
        raise OptionError(
            "the run is %s s long%s, so there is no frame at %g s"
            % (seconds_text(length, rate), cut_said(request), seconds)
        )
    index = frame_index(seconds, rate, count)
    if frames.refused(index):
        raise OptionError(REFUSED_SAID % (index, seconds))
    width, height = _frame_size(request)
    surveyed = run_mesh.survey(frames.frames([index], picture=True), request.get("range"))
    drawn = run_mesh.Drawn(request, width, height, surveyed, frames.manifest())
    (frame,) = list(frames.frames([index], picture=True))
    if frame is None:
        raise OptionError("the frame of the run at %g s is not there" % seconds)
    # What it says, and where - its legend - as a result's picture says it.
    said = legend.Drawn()
    request[_DRAWN] = said
    return drawn.picture(frame, drawn=said)


# What a picture of a mesh run at a time said, and where, set as it is drawn.
_DRAWN = "_drawn"


def _mesh_video(path, request):
    """Every frame of a mesh run from 'from' to 'to', drawn and encoded: on one scale, the camera still."""
    import numpy as np
    import run_mesh

    if request.get("at") is not None:
        raise OptionError("a video is a stretch of the run, not one moment: say '--from' and '--to', not '--at'")
    container = request.get("container_format")
    if container not in video_encode.CONTAINERS:
        raise OptionError(
            "'container_format' is one of %s, not %r" % (", ".join(sorted(video_encode.CONTAINERS)), container)
        )
    frames = _mesh(request)
    count, feed_rate, length = _mesh_length(request, frames)
    start = _seconds(request, "from", 0.0)
    end = _seconds(request, "to", length)
    if start > length + _EDGE or end > length + _EDGE:
        raise OptionError(
            "the run is %s s long, so it has nothing from %g s to %g s" % (seconds_text(length, feed_rate), start, end)
        )
    if end <= start and count > 1:
        raise OptionError("'to' (%g s) is not after 'from' (%g s)" % (end, start))
    first, last = frame_range(start, end, feed_rate, count)
    last = max(last, first + 1) if count else last
    rate = _drawn_rate(request, feed_rate)
    indices = list(_sampled(range(first, min(last, count)), feed_rate, rate))
    if not indices:
        raise OptionError("there is no frame of the run from %g s to %g s" % (start, end))
    width, height = _frame_size(request)
    width, height = width - width % 2, height - height % 2
    # A refused frame is the picture before it, held in its place, so that the
    # video lasts as long as the run (review W1 of stage 9); none before the
    # first frame kept, which the video starts at.
    kept = [index for index in indices if not frames.refused(index)]
    if not kept:
        raise OptionError("every frame of the run from %g s to %g s was refused as it was handed over" % (start, end))
    indices = indices[indices.index(kept[0]) :]
    surveyed = run_mesh.survey(frames.frames(kept), request.get("range"))
    drawn = run_mesh.Drawn(request, width, height, surveyed, frames.manifest())
    credit = wrapper_common.credit_frame_drawer(width, height, None) if wrapper_common.credit_wanted(request) else None
    told = _Told(request.get(PROGRESS_KEY), len(indices), width=width, height=height)

    def pictures():
        read = frames.frames(kept)
        last = None
        for index in indices:
            if frames.refused(index):
                yield last
                continue
            # A writable copy: the credit line is drawn into it.
            image = np.array(drawn.picture(next(read)), dtype=np.uint8)
            last = credit(image) if credit is not None else image
            yield last

    directory = os.path.dirname(os.path.abspath(path))
    target = os.path.join(directory, ".%s.partial" % os.path.basename(path))
    pipeline = video_encode.pipeline(
        target,
        container,
        width,
        height,
        rate,
        preset=request.get("preset") or video_encode.DEFAULT_PRESET,
        quality=video_encode.quality_of(request.get("quality")),
        video_codec=video_codec(container, request),
    )
    try:
        _before, written = pipeline.run(told.counting(pictures(), [len(indices)]))
        os.replace(target, path)
    finally:
        if os.path.exists(target):
            os.remove(target)
    result = {"success": True, "exception": None, "files": []}
    result["video"] = {
        "width": width,
        "height": height,
        "fps": rate,
        "frames": written,
        "seconds": written / float(rate),
        "from": first / float(feed_rate),
        "encoder": pipeline.backend,
        "drawn": True,
        "mesh": True,
    }
    notes = list(drawn.composer.notes)
    left_out = wrapper_common.credit_left_out(width, height) if wrapper_common.credit_wanted(request) else None
    if left_out:
        notes.insert(0, left_out)
    if notes:
        result["notes"] = list(dict.fromkeys(notes))
    warnings = request.get(_WARNINGS)
    if warnings:
        result["warnings"] = list(dict.fromkeys(warnings))
    return result


def _mesh_glb(path, request):
    """A mesh run as an animated glTF (4.5): morph targets of its points and colours, or a node per set of triangles."""
    import run_mesh

    if request.get("at") is not None:
        raise OptionError("a 3D video is a stretch of the run, not one moment: say '--from' and '--to', not '--at'")
    frames = _mesh(request)
    count, rate, length = _mesh_length(request, frames)
    start = _seconds(request, "from", 0.0)
    end = _seconds(request, "to", length)
    if start > length + _EDGE or end > length + _EDGE:
        raise OptionError(
            "the run is %s s long, so it has nothing from %g s to %g s" % (seconds_text(length, rate), start, end)
        )
    first, last = frame_range(start, end, rate, count)
    last = min(max(last, first + 1), count)
    indices = list(_sampled(range(first, last), rate, _drawn_rate(request, rate)))
    # A refused frame is left out: each frame's target is keyed at its own time.
    kept = [index for index in indices if not frames.refused(index)]
    if not kept:
        raise OptionError("every frame of the run from %g s to %g s was refused as it was handed over" % (start, end))
    held = run_mesh.write_glb(path, list(frames.frames(kept)), frames.manifest(), request)
    result = {"success": True, "exception": None, "files": [], "glb": held}
    warnings = request.get(_WARNINGS)
    if warnings:
        result["warnings"] = list(dict.fromkeys(warnings))
    return result


def _warnings(request):
    return request.setdefault(_WARNINGS, [])


def _frame_size(request):
    """The size a frame of a run is drawn at: 'size' (the command line's wins), the type's 'width'/'height', or HD.

    Whatever a picture of a run's poses does not read is said, as every option
    a file type does not read is: it is drawn shaded, whatever 'style' says.
    """
    style = request.get("style")
    if style is not None and style != "shaded" and "style" not in request.get(_TOLD, ()):
        request.setdefault(_TOLD, []).append("style")
        _warnings(request).append(
            "'style: %s' is not read by a picture of a run drawn from its poses, which is drawn shaded" % style
        )
    return render_raster.size_of(request, FRAME_SIZE)


# What has been said once of a request's options ('_frame_size').
_TOLD = "_told"


def _posed(request, width, height):
    import run_poses

    return run_poses.PosedRun(request, width, height, _warnings(request))


def _poses(request, live=False):
    import run_poses

    return run_poses.Poses(request[POSES_KEY], live=live, warnings=_warnings(request))


def _image(array):
    from PIL import Image

    return Image.fromarray(array, "RGB")


def _states(request):
    """'(before, after)': the bodies of the run's first and last state - the record's, or its first and last frame's."""
    said = request.get(STATES_KEY) or {}
    found = {}
    for moment in ("before", "after"):
        state = said.get(moment) if isinstance(said, dict) else None
        bodies = state.get("bodies") if isinstance(state, dict) else None
        if isinstance(bodies, dict) and bodies:
            found[moment] = bodies
    if len(found) < 2:
        import run_poses

        frames = list(run_poses.frames_of(_poses(request).frames()))
        if not frames:
            raise OptionError("the run left no state of its bodies and no frame to take one from")
        found.setdefault("before", frames[0]["bodies"])
        found.setdefault("after", frames[-1]["bodies"])
    return found["before"], found["after"]


def _drawn_moments(request):
    """'{"before": image, "after": image}': the run's two states drawn, framed on both, at the size of a sheet's picture."""
    cached = request.get("_moments")
    if cached is not None:
        return cached
    before, after = _states(request)
    width, height = PICTURE_SIZE
    run = _posed(request, width, height)
    manifest = _poses(request).manifest() or {}
    run.build(run.box([before, after]), manifest.get("added"))
    painter = run.painter()
    found = {"before": _image(run.draw(before, painter)), "after": _image(run.draw(after, painter))}
    request["_moments"] = found
    return found


def _run_length(request, poses):
    """'(count, rate, seconds)' of a run over: its frames, its rate and how long it is, from what the request says.

    As long as a recording of it would be - each frame shown for one frame's
    time - so that the stretch of the whole run takes its last frame too, and
    its length is said as a recording's is ('10.04 s' of 251 frames at 25).
    """
    manifest = poses.manifest() or {}
    rate = float(request.get(RATE_KEY) or manifest.get("rate") or DEFAULT_RECORDING_FPS)
    count = request.get(FRAMES_KEY)
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        count = sum(1 for _frame in poses.frames())
    return count, rate, count / rate


def _drawn_at(request, seconds):
    """The run drawn as it was at 'seconds': the frame shown then, at the size asked or HD."""
    poses = _poses(request)
    count, rate, length = _run_length(request, poses)
    if not count or not math.isfinite(seconds) or seconds < 0 or seconds > length + _EDGE:
        raise OptionError(
            "the run is %s s long%s, so there is no frame at %g s"
            % (seconds_text(length, rate), cut_said(request), seconds)
        )
    import run_poses

    index = frame_index(seconds, rate, count)
    found = poses.frame(index)
    if found is run_poses.REFUSED:
        raise OptionError(REFUSED_SAID % (index, seconds))
    if not found:
        raise OptionError("the frame of the run at %g s is not there" % seconds)
    assert isinstance(found, dict)
    width, height = _frame_size(request)
    run = _posed(request, width, height)
    run.build(run.box([found["bodies"]]), (poses.manifest() or {}).get("added"))
    return _image(run.draw(found["bodies"]))


def _drawn_video(path, request):
    """Every frame of the run from 'from' to 'to', drawn and encoded - as they land, where the run is still going."""
    import run_poses

    if request.get("at") is not None:
        raise OptionError("a video is a stretch of the run, not one moment: say '--from' and '--to', not '--at'")
    container = request.get("container_format")
    if container not in video_encode.CONTAINERS:
        raise OptionError(
            "'container_format' is one of %s, not %r" % (", ".join(sorted(video_encode.CONTAINERS)), container)
        )
    live = _flag(request.get(LIVE_KEY), False)
    poses = _poses(request, live=live)
    width, height = _frame_size(request)
    # A video's frame is two pixels at a time each way: its colour is halved.
    width, height = width - width % 2, height - height % 2
    start = _seconds(request, "from", 0.0)
    end = request.get("to")
    run = _posed(request, width, height)
    # How many frames have been taken from the run, passed over or not: what a
    # video drawn live says it has drawn of.
    pulled = [0]

    if live:
        # Its end is not known: the frames are taken as they come, and the
        # picture is framed on where the bodies start, with room around them.
        rate = float(request.get(RATE_KEY) or DEFAULT_RECORDING_FPS)
        first = max(0, int(math.floor(start * rate + _EDGE)))
        last = None if end is None else int(math.ceil(_seconds(request, "to", 0.0) * rate - _EDGE))
        source = poses.frames(first, last, keep_up=_keep_up(request), rate=rate)
        # Ready - its scene loaded - before its first frame: the run is started
        # once it says so, so that no frame waits for this (review H5).
        _say_ready(request)
        opening = next(source, None)
        if opening is None:
            raise OptionError("the run handed over no frame %s" % ("from %g s" % start if start else "at all"))
        # The first frame handed over is neither HELD nor REFUSED ('Poses.frames').
        assert isinstance(opening, dict)
        manifest = poses.manifest() or {}
        rate = float(manifest.get("rate") or rate)
        frame_box = run.roomier(run.box([opening["bodies"]]), run_poses.LIVE_ROOM)
        # Whether a body left that box: the same video drawn afterwards is then
        # framed on all the run went through, and this one is not its answer.
        left = []

        def taken():
            pulled[0] += 1
            yield opening
            for each in source:
                pulled[0] += 1
                if (
                    not left
                    and each is not run_poses.HELD
                    and each is not run_poses.REFUSED
                    and not run_poses.within(run.box([each["bodies"]]), frame_box)  # pyright: ignore[reportIndexIssue]
                ):
                    left.append(True)
                yield each

        feed_rate = rate
        rate = _drawn_rate(request, feed_rate)
        frames = _sampled(taken(), feed_rate, rate)
        told = _Told(request.get(PROGRESS_KEY), None, live=True, per=rate / float(feed_rate))
    else:
        count, rate, length = _run_length(request, poses)
        end = _seconds(request, "to", length)
        if start > length + _EDGE or end > length + _EDGE:
            raise OptionError(
                "the run is %s s long, so it has nothing from %g s to %g s" % (seconds_text(length, rate), start, end)
            )
        if end <= start and count > 1:
            raise OptionError("'to' (%g s) is not after 'from' (%g s)" % (end, start))
        first, last = frame_range(start, end, rate, count)
        last = max(last, first + 1) if count else last
        feed_rate = rate
        rate = _drawn_rate(request, feed_rate)
        frames = list(_sampled(poses.frames(first, min(last, count)), feed_rate, rate))
        if not frames:
            raise OptionError("there is no frame of the run from %g s to %g s" % (start, end))
        manifest = poses.manifest() or {}
        # Framed as a live drawing of it is - on where the bodies start, with
        # room - wherever the run stays inside that; on all it went through
        # where it does not (review H4 of the G re-check: a watch stored as the
        # run's video was framed otherwise than the same video drawn afterwards,
        # the stack half the size, so one request had two answers).
        kept = list(run_poses.frames_of(frames))
        frame_box = run.box([each["bodies"] for each in kept])
        at_rest = run.roomier(run.box([kept[0]["bodies"]]), run_poses.LIVE_ROOM)
        if run_poses.within(frame_box, at_rest):
            frame_box = at_rest
        told = _Told(request.get(PROGRESS_KEY), len(frames), width=width, height=height)
    run.build(frame_box, manifest.get("added"))
    credit = wrapper_common.credit_frame_drawer(width, height, None) if wrapper_common.credit_wanted(request) else None
    painters = [run.painter() for _ in range(_threads(request))]
    # Live, into the file asked for, which grows as the run goes; afterwards,
    # beside it, and put in its place once it is whole.
    directory = os.path.dirname(os.path.abspath(path))
    target = path if live else os.path.join(directory, ".%s.partial" % os.path.basename(path))
    pipeline = video_encode.pipeline(
        target,
        container,
        width,
        height,
        rate,
        preset=request.get("preset") or video_encode.DEFAULT_PRESET,
        quality=video_encode.quality_of(request.get("quality")),
        video_codec=video_codec(container, request),
        live=live,
    )
    try:
        # A watch's bound ('poses_keep_up'): no picture is handed to the encoder
        # later than that after its frame landed - one that would be is passed
        # over, the picture before it held (review V11 of stage 9).
        bound = _keep_up(request) if live else None
        # The video's frames shown as the picture before them - passed over by
        # the run's lead, or not drawn within the bound: counted in the video's
        # frames, as 'written' is (review V11 of stage 9: the feed's frames
        # passed over were counted, at 25 a second against a video's 5, and a
        # preview said "106 of its 50 frames").
        held_frames = [0]

        def held():
            held_frames[0] += 1

        drawn = _drawn_frames(run, frames, painters, credit, live, bound=bound, held=held)
        _before, written = pipeline.run(told.counting(drawn, pulled))
        skipped = held_frames[0] if live else 0
        if not live:
            os.replace(target, path)
        elif container in video_encode.MATROSKA_CONTAINERS:
            # Written as a stream, it says no length; whole now, it is written
            # again as a file that does, with its index (review D12) - and the
            # pieces that changed reach whoever grew a copy of it. A preview
            # says so in its title, which a player shows.
            video_encode.matroska_finish(path, title=preview_title(skipped, written) if skipped else None)
    finally:
        if not live and os.path.exists(target):
            os.remove(target)
    result = {"success": True, "exception": None, "files": []}
    result["video"] = {
        "width": width,
        "height": height,
        "fps": rate,
        "frames": written,
        "seconds": written / float(rate),
        "from": first / float(feed_rate),
        "encoder": pipeline.backend,
        "drawn": True,
    }
    if live:
        # How many of its frames a watch passed over to keep up with the run: a
        # preview where any, which is no answer to the request without 'live'.
        result["video"]["skipped"] = skipped
        # And whether a body left the picture, which is framed otherwise then
        # when it is drawn afterwards: no answer to that request either.
        result["video"]["left_frame"] = bool(left)
    if live and poses.ended() and poses.error:
        # The video plays what ran; whoever asked is told how the run ended.
        result["run_error"] = poses.error
    notes = []
    left_out = wrapper_common.credit_left_out(width, height) if wrapper_common.credit_wanted(request) else None
    if left_out:
        notes.append(left_out)
    if skipped:
        notes.append(
            "a preview: %d of its %d frames were passed over to keep up with the run, the picture before them held; "
            "the whole video is drawn when it is asked for" % (skipped, written)
        )
    if notes:
        result["notes"] = notes
    warnings = request.get(_WARNINGS)
    if warnings:
        result["warnings"] = list(dict.fromkeys(warnings))
    return result


def _drawn_rate(request, feed_rate) -> float:
    """The rate a run's video is drawn at: the feed's, or fewer frames a second where 'fps' asks fewer.

    What a watch asks for, by the size it is drawn at: no more frames a second
    than the renderer keeps up with there (review H5 of the G re-check). A video
    type's own 'fps', 30 for every one PartCAD has, asks for no fewer than a feed
    hands over.
    """
    try:
        asked = float(request.get("fps"))
    except (TypeError, ValueError):
        return float(feed_rate)
    if not math.isfinite(asked) or asked <= 0:
        return float(feed_rate)
    return min(float(feed_rate), asked)


def _sampled(frames, feed_rate, rate):
    """'frames' - a run's, 'feed_rate' a second - at 'rate': the video's frame k is the feed's nearest to k / rate.

    A frame passed over to keep up with the run ('run_poses.HELD') takes its
    place as any other, so that the video's time stays the run's.
    """
    if rate >= feed_rate - _EDGE:
        yield from frames
        return
    step = float(feed_rate) / float(rate)
    wanted = 0.0
    for position, frame in enumerate(frames):
        if position >= int(round(wanted)):
            wanted += step
            yield frame


def _say_ready(request) -> None:
    """Say, where the request asks it ('READY_KEY'), that a video drawn live is ready for the run to start."""
    path = request.get(READY_KEY)
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("ready\n")
    except OSError:
        # Nobody to tell: the run is started after a while all the same.
        pass


class _Told:
    """How far a run's video has got, written beside it where the request asks (review H5 of the G re-check).

    What a video of a result writes ('render_result._Progress', read by
    'record_render._drawn_watched'): '{"done", "of", "triangles", "work"}', at
    most once a second and once at the end, written whole and put in place.
    Drawn live, 'of' is not known: it says how many frames of the run it has
    taken ('landed') instead.
    """

    def __init__(self, path, of, live=False, width=0, height=0, per=1.0):
        # 'per': frames of the video to a frame of the run, where fewer are drawn.
        self.path, self.of, self.live, self.per = path, of, live, per
        self.work = (of or 0) * width * height
        self.said = None
        if path and of:
            self._write(0, None)

    def counting(self, images, pulled):
        """'images', each told of as it is handed on: how many have been drawn, of how many - or of how many taken."""
        done = 0
        for image in images:
            done += 1
            self.frame(done, pulled[0])
            yield image
        if self.path and done:
            self._write(done, pulled[0])

    def frame(self, done, landed=None):
        import time

        now = time.monotonic()
        if self.path and (self.said is None or now - self.said >= 1.0 or done == self.of):
            self.said = now
            self._write(done, landed)

    def _write(self, done, landed):
        import json

        said = {"done": done, "of": self.of, "triangles": None, "work": self.work}
        if self.live:
            said.update(live=True, landed=max(done, int(math.ceil((landed or 0) * self.per - _EDGE))))
        assert self.path is not None
        temporary = self.path + ".partial"
        try:
            with open(temporary, "w", encoding="utf-8") as f:
                json.dump(said, f)
            os.replace(temporary, self.path)
        except OSError:
            self.path = None


def preview_title(skipped, frames):
    """The title a preview is written with: how many of its frames were passed over to keep up with the run."""
    return "PartCAD preview: %d of %d frames passed over to keep up with the run" % (skipped, frames)


def _keep_up(request):
    """'poses_keep_up' as seconds of the run, or None where a video drawn live is not to keep up with it."""
    value = request.get(KEEP_UP_KEY)
    if value is None or isinstance(value, bool):
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def _stretch(request, poses):
    """'(first, last, rate)': the frames of the run from 'from' to 'to', which it has to have."""
    count, rate, length = _run_length(request, poses)
    start = _seconds(request, "from", 0.0)
    end = _seconds(request, "to", length)
    if start > length + _EDGE or end > length + _EDGE:
        raise OptionError(
            "the run is %s s long, so it has nothing from %g s to %g s" % (seconds_text(length, rate), start, end)
        )
    if end <= start and count > 1:
        raise OptionError("'to' (%g s) is not after 'from' (%g s)" % (end, start))
    first, last = frame_range(start, end, rate, count)
    return first, min(max(last, first + 1), count), rate


def _drawn_glb(path, request):
    """The run as an animated glTF (4.5): each body a node, its geometry once, its poses from 'from' to 'to' an animation.

    With 'at', the scene at that moment instead, still: each body's node where the
    run's state - or, at a time, its frame - puts it. 'before' and 'after' are the
    states every engine reports, so they need no feed.
    """
    import run_glb

    if not from_poses(request):
        raise OptionError(
            "a recording is pictures from one viewpoint, and no 3D video: a 'glb' of a run is made of the poses of "
            "a plugin that writes them ('feed: poses')"
        )
    at = request.get("at")
    if at is not None and (request.get("from") is not None or request.get("to") is not None):
        raise OptionError(
            "'--at' is one moment of the run, and '--from' and '--to' a stretch of it: say one or the other"
        )
    poses = _poses(request)
    import run_poses

    if at is not None:
        bodies = _bodies_at(request, poses, at)
        run = _posed(request, 64, 64)
        added = (poses.manifest() or {}).get("added") or _ground_touched(request, run)
        added = run._added_groups(added, run.box([bodies]))
        return _glb_result(request, run_glb.write(path, run, [], added, placed=bodies))
    first, last, _rate = _stretch(request, poses)

    # A refused frame is left out: each frame is placed at its own time.
    frames = list(run_poses.frames_of(poses.frames(first, last)))
    if not frames:
        raise OptionError("there is no frame of the run to animate")
    run = _posed(request, 64, 64)
    added = run._added_groups((poses.manifest() or {}).get("added"), run.box([each["bodies"] for each in frames]))
    return _glb_result(request, run_glb.write(path, run, frames, added))


# How far apart the heights of what touches a floor may be, against the size of the scene.
_LEVEL = 0.05


def _ground_touched(request, run):
    """The floor of a run whose engine did not say what it added to the scene, as a feed's 'added' says one; or None.

    An engine with no feed adds a ground plane and says nothing of it, and a
    body drawn resting on nothing reads as floating. What it does report is what
    acts on each body, its contacts with the 'world' among them. Where nothing of
    the scene is itself fixed to the world, what a body touched there is the
    engine's own, and where it was touched is how high it is: a level square is
    drawn there. Where the touches are at different heights it is not known to
    be a level floor, and nothing is drawn.
    """
    if any(owner is None for owner in run.owners):
        return None
    heights = []
    for state in (request.get(STATES_KEY) or {}).values():
        bodies = state.get("bodies") if isinstance(state, dict) else None
        for body in (bodies if isinstance(bodies, dict) else {}).values():
            loads = body.get("loads") if isinstance(body, dict) else None
            for load in loads if isinstance(loads, list) else ():
                if not isinstance(load, dict) or load.get("kind") != "contact" or load.get("from") != "world":
                    continue
                try:
                    height = float(load["at"][2])
                except (KeyError, IndexError, TypeError, ValueError):
                    continue
                if math.isfinite(height):
                    heights.append(height)
    if not heights:
        return None
    low, high = run.box([])
    if max(heights) - min(heights) > _LEVEL * math.dist(low, high):
        return None
    return [{"kind": "plane", "origin": [0.0, 0.0, sum(heights) / len(heights)], "normal": [0.0, 0.0, 1.0]}]


def _bodies_at(request, poses, at):
    """The bodies of the run at 'at': of the state it started from or ended at, or of the frame shown at a time."""
    if at in ("before", "after"):
        state = (request.get(STATES_KEY) or {}).get(at) or {}
        bodies = state.get("bodies") if isinstance(state, dict) else None
        posed = {
            name: {"pos": body["pos"], "quat": body.get("quat") or [1.0, 0.0, 0.0, 0.0]}
            for name, body in (bodies if isinstance(bodies, dict) else {}).items()
            if isinstance(body, dict) and isinstance(body.get("pos"), (list, tuple))
        }
        if not posed:
            raise OptionError("the state '%s' of the run says where no body is, so there is no scene to draw" % at)
        return posed
    import run_poses

    seconds = _seconds(request, "at", 0.0)
    count, rate, length = _run_length(request, poses)
    if not count or seconds > length + _EDGE:
        raise OptionError("the run is %s s long, so there is no frame at %g s" % (seconds_text(length, rate), seconds))
    index = frame_index(seconds, rate, count)
    found = poses.frame(index)
    if found is run_poses.REFUSED:
        raise OptionError(REFUSED_SAID % (index, seconds))
    if not found:
        raise OptionError("the frame of the run at %g s is not there" % seconds)
    return found["bodies"]


def _glb_result(request, held):
    """What a glTF of a run answers: what it holds, and what was said while it was made."""
    result = {"success": True, "exception": None, "files": [], "glb": held}
    warnings = request.get(_WARNINGS)
    if warnings:
        result["warnings"] = list(dict.fromkeys(warnings))
    return result


def _threads(request):
    """How many frames are drawn at once: 'threads', or one per core up to four."""
    default = max(1, min(4, os.cpu_count() or 1))
    return int(render_raster.number(request, "threads", default, low=1, high=64, integer=True))


def _drawn_frames(run, frames, painters, credit, live=False, bound=None, held=None):
    """Each of 'frames' drawn by 'run', by as many threads as there are 'painters', handed out in order.

    numpy lets go of the interpreter while it works on whole arrays, which is
    most of what drawing a frame is, so frames drawn side by side take less time
    than one after the other. Never more than two a painter ahead of the one
    being encoded: frames that are still landing are drawn as they land.

    'live': 'frames' are a run's as they land, and are taken by a thread of
    their own, so that a frame drawn is handed on at once - not once the
    window behind it has filled, which held a watch eight frames behind its
    run whatever drawing one cost (review H5 of the G re-check).

    'bound', in seconds, live: no picture is handed on later than that after
    its frame landed ('run_poses.LANDED_KEY'). One that would be - still being
    drawn when its time is up - is the picture before it, and 'held' is called
    (review V11 of stage 9: a watch skipped frames by how far behind the frame
    it took next was, while eight drawn or being drawn waited in front of the
    encoder, and fell 2.9 s behind). A watch within its bound is drawn as one
    with none: two frames a painter in flight, each handed on as it is drawn
    (review W3 of stage 9: one a painter, which kept nothing waiting for the
    bound to drop - see '_drawn_as_they_land').
    """
    import concurrent.futures
    import queue

    pool = queue.SimpleQueue()
    for painter in painters:
        pool.put(painter)

    import run_poses

    def draw(frame):
        if frame is run_poses.HELD or frame is run_poses.REFUSED:
            # Passed over to keep up with the run, or refused as it landed: the picture before it, in its place.
            return frame
        painter = pool.get()
        try:
            image = run.draw(frame["bodies"], painter)
        finally:
            pool.put(painter)
        return credit(image) if credit is not None else image

    last = None
    if live and bound is not None:
        # As many in flight as without a bound, and none handed on past it.
        yield from _drawn_as_they_land(frames, draw, len(painters), 2 * len(painters), bound=bound, held=held)
        return
    if len(painters) == 1:
        for frame in frames:
            image = draw(frame)
            last = last if image is run_poses.HELD or image is run_poses.REFUSED else image
            yield last
        return
    window = 2 * len(painters)
    if live:
        yield from _drawn_as_they_land(frames, draw, len(painters), window)
        return
    source = iter(frames)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(painters)) as executor:
        pending = []
        for frame in source:
            pending.append(executor.submit(draw, frame))
            if len(pending) >= window:
                break
        while pending:
            image = pending.pop(0).result()
            following = next(source, None)
            if following is not None:
                pending.append(executor.submit(draw, following))
            last = last if image is run_poses.HELD or image is run_poses.REFUSED else image
            yield last


def _drawn_as_they_land(frames, draw, threads, window, bound=None, held=None):
    """'frames' - landing as a run goes - each drawn by 'draw' on 'threads' threads, handed on in order as it is done.

    A thread of its own takes each frame as it lands and has it drawn, never
    more than 'window' ahead of the one handed on; this one hands on each
    drawing the moment it is done. A frame passed over ('run_poses.HELD') is
    the picture before it. With 'bound' (seconds) a drawing is waited for only
    until its frame is that long overdue - due when it landed, or, of a run
    handing frames over faster than it runs, when its time comes in the video
    (the first frame's hand-over and its time in the run set that clock):
    past it, the picture before it is handed on in its place and 'held'
    called - so that what is handed on is never more than 'bound' behind the
    run, however long a drawing takes. The first frame is always waited for:
    there is no picture before it; and a frame drawn by the time it is
    reached is handed on, however late: the picture before it would be no
    sooner.

    A watch that is that far behind drops the frames still waiting for a
    painter - each is the picture before it, and 'held' is called - so that
    the painters go on to frames that can still be shown in time (review W3
    of stage 9: a watch whose drawing fell just short of its run's rate
    stayed at its bound, each drawing done a moment past its deadline and
    passed over, its picture shown one frame late: 70 of 141 frames passed
    over at 640x360, where dropping what waited passes over a few at a time
    and draws the rest in time). One within its bound is drawn as it would
    be with none.
    """
    import concurrent.futures
    import queue
    import threading

    import run_poses

    done = object()
    stop = threading.Event()
    drawing = queue.Queue(maxsize=window)

    def put(item):
        while not stop.is_set():
            try:
                drawing.put(item, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as executor:

        def take():
            try:
                for frame in frames:
                    if stop.is_set() or not put((frame, executor.submit(draw, frame))):
                        return
            except BaseException as e:  # pylint: disable=broad-except
                put(e)
                return
            put(done)

        taker = threading.Thread(target=take, name="partcad-frames", daemon=True)
        taker.start()
        last = None
        # Drawings that were not done in time, oldest first: each becomes the
        # picture held once it is, so that a watch whose every drawing is late
        # still moves - shown in the place of a later frame, never late itself.
        late = []
        # When the first frame was handed on, and its time in the run.
        opened = None
        try:
            while True:
                item = drawing.get()
                if item is done:
                    break
                if isinstance(item, BaseException):
                    raise item
                frame, future = item
                while late and late[0].done():
                    finished = late.pop(0)
                    if not finished.cancelled() and finished.exception() is None:
                        image = finished.result()
                        last = last if image is run_poses.HELD or image is run_poses.REFUSED else image
                if future.cancelled():
                    # Dropped to catch up with the run: the picture before it.
                    if held is not None and last is not None:
                        held()
                    yield last
                    continue
                landed = frame.get(run_poses.LANDED_KEY) if isinstance(frame, dict) else None
                if landed is not None and isinstance(frame.get("time"), (int, float)) and opened is None:
                    # The first frame's hand-over starts the watch's clock.
                    opened = (time.time(), float(frame["time"]))
                if bound is not None and last is not None and landed is not None:
                    # Due when it landed - or, of a run handing frames over
                    # faster than it runs, when its time comes in the video:
                    # never before it can be shown.
                    due = landed
                    if opened is not None and isinstance(frame.get("time"), (int, float)):
                        due = max(landed, opened[0] + float(frame["time"]) - opened[1])
                    left = float(bound) - (time.time() - due)
                    try:
                        if future.done():
                            # Drawn: handed on, however late it was reached.
                            image = future.result()
                        elif left <= 0:
                            raise concurrent.futures.TimeoutError()
                        else:
                            image = future.result(timeout=left)
                    except concurrent.futures.TimeoutError:
                        # Too late to be shown as the run happens: the picture
                        # before it in its place - and its own kept for later
                        # where it is being drawn, not drawn where it is not.
                        if not future.cancel():
                            late.append(future)
                        if held is not None:
                            held()
                        # Behind by more than the bound: the frames waiting
                        # for a painter are dropped, rather than each drawn
                        # and passed over a moment late.
                        with drawing.mutex:
                            waiting = list(drawing.queue)
                        for each in waiting:
                            if isinstance(each, tuple) and isinstance(each[0], dict):
                                each[1].cancel()
                        yield last
                        continue
                else:
                    image = future.result()
                if image is run_poses.REFUSED:
                    # Refused as it landed: the picture before it, and not a
                    # frame passed over - a watch that held it is still whole.
                    yield last
                    continue
                if image is run_poses.HELD:
                    # Passed over by the run's lead: the picture before it.
                    if held is not None and last is not None:
                        held()
                    yield last
                    continue
                # Done in time: the drawings still late are older than it.
                late.clear()
                last = image
                yield last
        finally:
            stop.set()
            while True:
                try:
                    item = drawing.get_nowait()
                except queue.Empty:
                    break
                if isinstance(item, tuple):
                    item[1].cancel()
