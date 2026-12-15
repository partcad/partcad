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
CACHE_VERSION = 2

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
    notes = []
    if at is None:
        image, drawn, notes = sheet(request)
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
    if isinstance(value, bool):
        raise OptionError("'%s' is a time in seconds, not %r" % (key, value))
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        raise OptionError("'%s' is a time in seconds, not %r" % (key, value)) from None
    if not math.isfinite(seconds) or seconds < 0:
        raise OptionError("'%s' is a time of nought seconds or more, not %r" % (key, value))
    return seconds
