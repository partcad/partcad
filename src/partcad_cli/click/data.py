#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The "data" options: what a picture of a record says beside what it shows.

`--no-legend` leaves off the legend of a picture of an analysis's result (what
it is of, whether the test and the material failed, the scale) and of the sheet
of a simulation's run (whether its validation held, the criteria, the time
simulated, the plugin and the scene): the field `legend` of a `analysis: render:` or
`analysis: multibody: render:` file type, for one run (docs/design/export-and-render.md,
5.1, 5.2 and 7.2).

`--range` of a simulation's run is two numbers its colours span, for a run whose
plugin hands over a value per point (`feed: mesh`), which is otherwise coloured on
the values of what is drawn - a frame's own at `--at` (review V8 of stage 9).

`--field`, `--range` and `--deformation` are what a picture of an analysis's
result is coloured by, for a result that holds its values (the result record,
stage 6): which field, over which range - its own (`auto`), from nought to the
limit it was judged against (`allowable`), or two numbers - and how many times
its displacement the surface is drawn moved by. Fields `field`, `range` and
`deformation` of a `analysis: render:` file type. A result that holds a coloured
model alone has none to choose, and says so.
"""

import math
import re

import rich_click as click

PANEL = "Data"

NO_LEGEND = click.option(
    "--no-legend",
    is_flag=True,
    help=(
        "Leave off the legend a picture of a record carries: of a result, what it is of, whether the test and "
        "the material failed and the scale; of a run's sheet, whether its validation held and what was run. "
        "The 'legend' of the file type"
    ),
    show_envvar=True,
)


FIELD_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}\Z")


def parse_field(_ctx, _param, value):
    """A field's name as a result writes it ('von_mises'); None where not given."""
    if value is None:
        return None
    if not FIELD_NAME.match(value):
        raise click.BadParameter("names a field of the result, such as 'von_mises', not %r" % value)
    return value


def parse_range(_ctx, _param, value):
    """'auto', 'allowable' or '<low>:<high>' with low below high, as the daemon is sent it; None where not given."""
    if value is None:
        return None
    text = value.strip().lower()
    if text in ("auto", "allowable"):
        return text
    return _two_numbers(value, "is 'auto', 'allowable' or '<low>:<high>', not %r")


def _two_numbers(value, refused):
    """'<low>:<high>' with low below high, as the daemon is sent it; 'refused' (with the value) where it is no such pair."""
    parts = value.strip().lower().split(":")
    try:
        low, high = (float(part) for part in parts)
    except ValueError:
        raise click.BadParameter(refused % value) from None
    if not (math.isfinite(low) and math.isfinite(high)):
        raise click.BadParameter("is two finite numbers, '<low>:<high>': %r has an end that is no number" % value)
    if not low < high:
        raise click.BadParameter(
            "spans nothing: %r is '<low>:<high>', its low end first and below its high one - '%s:%s', perhaps"
            % (value, parts[1].strip(), parts[0].strip())
            if high < low
            else "spans nothing: %r has its two ends the same; a range is '<low>:<high>' with low below high" % value
        )
    return "%s:%s" % (low, high)


FIELD = click.option(
    "--field",
    callback=parse_field,
    metavar="NAME",
    help=(
        "The field of the result a picture is coloured by, as the result names it ('von_mises', "
        "'displacement'): what the analysis shows when not given. The 'field' of the file type"
    ),
    show_envvar=True,
)
RANGE = click.option(
    "--range",
    callback=parse_range,
    metavar="auto|allowable|LOW:HIGH",
    help=(
        "The values the colours span: the field's own ('auto'), from nought to the limit it was judged against "
        "('allowable'), or two numbers in the field's unit. The 'range' of the file type"
    ),
    show_envvar=True,
)


def parse_run_range(ctx, param, value):
    """'<low>:<high>' with low below high, as the daemon is sent it; None where not given (a run's own range).

    A run's values were judged against no limit, so 'allowable' is no range of one.
    """
    if value is not None and value.strip().lower() == "allowable":
        raise click.BadParameter(
            "of a simulation's run is '<low>:<high>': 'allowable' is of an analysis's result, and a run's values "
            "were judged against no limit"
        )
    if value is None or value.strip().lower() == "auto":
        return None
    # Two numbers and nothing else: what a run's range is (review W4 of stage
    # 9: '--range=5' was told "is 'auto', 'allowable' or '<low>:<high>'").
    return _two_numbers(value, "is '<low>:<high>', two numbers in the unit of what the run's plugin hands over, not %r")


# '--range' of 'pc qual sim render': two numbers, for a run whose plugin hands
# over a value per point (review V8 of stage 9).
RUN_RANGE = click.option(
    "--range",
    callback=parse_run_range,
    metavar="LOW:HIGH",
    help=(
        "The values a run's colours span, two numbers in the unit of what its plugin hands over, so that two "
        "pictures of one run compare: without it a picture at '--at' is on its frame's own lowest and highest "
        "value, and the sheet, a video and a glTF on those of what they show. Of a run whose plugin hands over a "
        "value per point ('feed: mesh'); refused for one that hands over none. The 'range' of the file type"
    ),
    show_envvar=True,
)
DEFORMATION = click.option(
    "--deformation",
    type=click.FloatRange(min=0),
    metavar="FACTOR",
    help=(
        "Draw the surface moved by its displacement times FACTOR, which the legend says (0 or not given: as it "
        "was; a mode in a video is moved by a factor chosen to show it). The 'deformation' of the file type"
    ),
    show_envvar=True,
)


def data_options(command, fields=False):
    """Add '--no-legend' to a command - and with 'fields' '--field', '--range' and '--deformation' - under a panel of its own."""
    names = ["--no-legend"] + (["--field", "--range", "--deformation"] if fields else [])
    command = click.option_panel(PANEL, options=names)(command)
    for option in reversed([NO_LEGEND] + ([FIELD, RANGE, DEFORMATION] if fields else [])):
        command = option(command)
    return command


def run_data_options(command):
    """'data_options' of a simulation's run: '--no-legend', and '--range' of a run that hands over values."""
    command = click.option_panel(PANEL, options=["--no-legend", "--range"])(command)
    for option in reversed([NO_LEGEND, RUN_RANGE]):
        command = option(command)
    return command


def field_data_options(command):
    """'data_options' with the result's fields: what 'pc cae render' takes."""
    return data_options(command, fields=True)


def data_params(kwargs: dict) -> dict:
    """The group as JSON-RPC params, taken out of a command's keyword arguments: sent only when it says something."""
    params = {"legend": False} if kwargs.pop("no_legend") else {}
    for option, key in (("field", "field"), ("range", "range"), ("deformation", "deformation")):
        value = kwargs.pop(option, None)
        if value is not None:
            params[key] = value
    return params
