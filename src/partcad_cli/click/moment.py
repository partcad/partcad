#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The "moment" options: which moment of a simulation's run a picture is of, and which stretch a video is.

`--at` is one moment - `before` the run, `after` it, or a time in seconds - and
with it a `png` or a `jpeg` is that one frame rather than the run's sheet;
`--from` and `--to` are the stretch of the recording a video is cut to. Fields of
a `simulation: render:` file type (`at`, `from`, `to`), for one run
(docs/design/export-and-render.md, 7.2).
"""

import math

import rich_click as click

PANEL = "Moment"

MOMENTS = ("before", "after")


def parse_at(_ctx, _param, value):
    """'before', 'after', or a time of nought seconds or more, as a number; None where not given."""
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in MOMENTS:
        return text
    try:
        seconds = float(text)
    except ValueError:
        raise click.BadParameter("is 'before', 'after' or a time in seconds, not %r" % value) from None
    if not math.isfinite(seconds) or seconds < 0:
        raise click.BadParameter("is a time of nought seconds or more, not %r" % value)
    return seconds


AT = click.option(
    "--at",
    callback=parse_at,
    metavar="before|after|SECONDS",
    help=(
        "One moment of the run instead of its sheet: 'before' or 'after' - the two pictures the sheet is made "
        "of - or a time in seconds, the frame of the run's recording then"
    ),
    show_envvar=True,
)
FROM = click.option(
    "--from",
    "start",
    type=click.FloatRange(min=0),
    help="Where in the run's recording a video starts, in seconds (its start by default)",
    show_envvar=True,
)
TO = click.option(
    "--to",
    "end",
    type=click.FloatRange(min=0),
    help="Where in the run's recording a video ends, in seconds (its end by default)",
    show_envvar=True,
)


STEP = click.option(
    "--step",
    type=click.IntRange(min=0),
    metavar="N",
    help=(
        "The step of an analysis's result drawn, or the mode by its number: a picture is of that one, and a "
        "video of a mode is that mode swinging (its frequency in the legend). The 'step' of the file type"
    ),
    show_envvar=True,
)


def step_options(command):
    """Add '--step' to a command, under the moment panel in '--help'."""
    command = click.option_panel(PANEL, options=["--step"])(command)
    return STEP(command)


def step_params(kwargs: dict) -> dict:
    """'--step' as a JSON-RPC param, taken out of a command's keyword arguments: only when given."""
    step = kwargs.pop("step")
    return {} if step is None else {"step": step}


def moment_options(command):
    """Add '--at', '--from' and '--to' to a command, in that order in '--help'."""
    command = click.option_panel(PANEL, options=["--at", "--from", "--to"])(command)
    for option in reversed((AT, FROM, TO)):
        command = option(command)
    return command


def moment_params(kwargs: dict) -> dict:
    """The group as JSON-RPC params, taken out of a command's keyword arguments: only what was given."""
    params = {}
    for option, key in (("at", "at"), ("start", "from"), ("end", "to")):
        value = kwargs.pop(option)
        if value is not None:
            params[key] = value
    return params
