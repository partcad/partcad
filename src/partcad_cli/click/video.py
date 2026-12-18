#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The "video" options: how long a video of an object is, how fast it turns, and how it is encoded.

`--fps`, `--duration`, `--speed`, `--append`, `--preset` and `--codec`, each a field of the
video file types of `//builtin/render` ('mp4', 'mov', 'webm', ...) - which a
package declares once in its 'render:' section and these override for one run,
so they mean exactly what the fields mean (`docs/design/export-and-render.md`,
7.2). What each one accepts is the implementation's to say; what is checked here
is only what can be checked without it, so that a typo costs a message rather
than a round trip to the daemon.

A video is drawn as a picture is, so it reads the "look" and "canvas" groups too
(`look.py`, `canvas.py`). Those were here before there were groups, and two
spellings of them stay here for the two commands that were written against
them: `video_options` - every picture and video option, which is what `pc render`
has always had - and `picture_options`, the four a picture reads, which is all
`pc adhoc render` writes. Both are made of the options of `look.py` and
`canvas.py`, so neither can come to spell one differently.

The preset names are inlined rather than imported for the reason `viewport.py`
gives: the client does not load the package that renders.
"""

import math

import rich_click as click

from .canvas import QUALITY, SIZE
from .look import BACKGROUND, STYLE
from .viewport import turn_vector

PANEL = "Video"

# x264's names for the trade between encoding time and file size, fastest
# first; the twin of 'PRESETS' in '//builtin/render/video_encode.py'.
PRESETS = ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"]

# The video codecs a container can be written in, by the names
# '//builtin/render/video_encode.py' gives them (the twin of its 'VIDEO_CODECS').
# Which of them a type's container carries is the renderer's to say, and to
# refuse naming those it does.
CODECS = ["h264", "h265", "vp9", "vp8", "theora", "mjpeg", "mpeg4", "wmv2"]

# Where a container carries more than one (review E1 of the N re-check): what
# the Digital Thread asks of a 'webm' it plays, since its player plays VP8 and
# not VP9, and what anybody may ask of one written to be played somewhere.
CODEC = click.option(
    "--codec",
    help=(
        "The video codec, where the container carries more than one: 'vp9' (the default) or 'vp8' in a WebM, "
        "'h264' (the default) or 'h265' in an MP4. The Digital Thread plays VP8 WebM"
    ),
    type=click.Choice(CODECS),
    show_envvar=True,
)


class FiniteRange(click.FloatRange):
    """A 'click.FloatRange' that is a finite number too: 'nan' passes every comparison a range makes (review K9).

    Refused here, as a usage error (exit 2), rather than by the renderer, after
    the run, as a failure (exit 1).
    """

    def convert(self, value, param, ctx):
        number = super().convert(value, param, ctx)
        if not math.isfinite(number):
            self.fail("%r is not a finite number" % (value,), param, ctx)
        return number


_VIDEO = (
    click.option(
        "--fps",
        help="Frames a second of a video (30 by default)",
        type=FiniteRange(min=1, max=240),
        show_envvar=True,
    ),
    click.option(
        "--duration",
        help="How many seconds long a video is. One turn of the fastest-turning axis by default",
        type=FiniteRange(min=0, min_open=True),
        show_envvar=True,
    ),
    click.option(
        "--speed",
        help=(
            "How fast the object turns in a video, in degrees a second about X, Y and Z, as 'X,Y,Z' -- "
            "or one number, about Z. 30 about Z by default, as the 3D view's Animate turns it"
        ),
        type=str,
        callback=turn_vector,
        show_envvar=True,
    ),
    click.option(
        "--append",
        help=(
            "Add to the video already at the output path instead of writing it again, carrying on its "
            "turn from where it stopped"
        ),
        is_flag=True,
        default=None,
        show_envvar=True,
    ),
    click.option(
        "--preset",
        help="The trade between how long a video takes to encode and how small it is (medium by default)",
        type=click.Choice(PRESETS),
        show_envvar=True,
    ),
)

# Every picture and video option, in the order 'pc render' has always listed them.
# Not '--codec', which came after it: an old name keeps what it had, and only that.
_OPTIONS = (STYLE, SIZE, BACKGROUND, *_VIDEO, QUALITY)

# The ones a picture reads, which is all 'pc adhoc render' writes: how it is
# drawn, its size and background, and a JPEG's quality.
_PICTURE_OPTIONS = (STYLE, SIZE, BACKGROUND, QUALITY)


# A video of an analysis's result ('pc cae render -t webm'): how many frames a
# second and how long - a mode swings once a second, a transient's steps play
# over the whole of it, one step turns once - and the encoder's preset. The
# twins of 'VIDEO_FPS', 'VIDEO_SECONDS', 'MAX_VIDEO_FPS' and 'MAX_VIDEO_SECONDS'
# in '//builtin/render/render_result.py', which reads them.
_RESULT_VIDEO = (
    click.option(
        "--fps",
        help="Frames a second of a video of the result (25 by default, at most 120)",
        type=FiniteRange(min=1, max=120),
        show_envvar=True,
    ),
    click.option(
        "--duration",
        help=(
            "How many seconds long a video of the result is (4 by default, at most 600): a mode swings once a "
            "second, a transient's steps play over all of it, a single step turns once"
        ),
        type=FiniteRange(min=0, max=600, min_open=True),
        show_envvar=True,
    ),
    click.option(
        "--preset",
        help="How long a video's encoding takes against how large it comes out ('medium' by default)",
        type=click.Choice(PRESETS),
        show_envvar=True,
    ),
    CODEC,
)


# A video of a run ('pc qual sim render -t webm'): at the run's own rate - the
# feed's, or its recording's - or at fewer frames a second, the frame of the run
# nearest each, so that it lasts as long as the run: what the Simulation tab
# asks a watch at, no faster than it is drawn at its pane's size (review H5 of
# the G re-check). More than the run hands over is the run's own.
RUN_FPS = click.option(
    "--fps",
    help="At most so many frames a second of a video of the run (the run's own rate by default)",
    type=FiniteRange(min=1, max=240),
    show_envvar=True,
)


def result_video_options(command):
    """Add '--fps', '--duration', '--preset' and '--codec' for a video of a result, in a panel of their own."""
    command = click.option_panel(PANEL, options=["--fps", "--duration", "--preset", "--codec"])(command)
    for option in reversed(_RESULT_VIDEO):
        command = option(command)
    return command


def result_video_params(kwargs: dict) -> dict:
    """Those four as JSON-RPC params, taken out of a command's keyword arguments: 'codec' only where it was given."""
    return {**{key: kwargs.pop(key) for key in ("fps", "duration", "preset")}, **_codec_param(kwargs)}


def video_group_options(command):
    """Add the group to a command: '--fps', '--duration', '--speed', '--append', '--preset' and '--codec'."""
    command = click.option_panel(PANEL, options=["--fps", "--duration", "--speed", "--append", "--preset", "--codec"])(
        command
    )
    for option in reversed((*_VIDEO, CODEC)):
        command = option(command)
    return command


def video_group_params(kwargs: dict) -> dict:
    """The group as JSON-RPC params, taken out of a command's keyword arguments: 'codec' only where it was given."""
    params = {key: kwargs.pop(key) for key in ("fps", "duration", "speed", "append", "preset")}
    return {**params, **_codec_param(kwargs)}


def _codec_param(kwargs: dict) -> dict:
    """'--codec' as a JSON-RPC param where it was given, and nothing where it was not: the type's own codec."""
    codec = kwargs.pop("codec")
    return {} if codec is None else {"codec": codec}


def video_options(command):
    """Add the picture and video options to a command, in the order they read in '--help'."""
    for option in reversed(_OPTIONS):
        command = option(command)
    return command


def picture_options(command):
    """Add the options a picture reads to a command that writes nothing else ('pc adhoc render')."""
    for option in reversed(_PICTURE_OPTIONS):
        command = option(command)
    return command


def picture_params(style, size, background, quality):
    """The picture options as JSON-RPC params, under the names 'video_params' sends them by."""
    return {"style": style, "size": size, "background": background, "quality": quality}


def video_params(style, size, background, fps, duration, speed, append, preset, quality):
    """The picture and video options as JSON-RPC params, so every caller sends the same names."""
    return {
        **picture_params(style, size, background, quality),
        "fps": fps,
        "duration": duration,
        "speed": speed,
        "append": append,
        "preset": preset,
    }
