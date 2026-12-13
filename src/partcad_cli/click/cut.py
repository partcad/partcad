#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The "cut" option: `--section`, a box the object is cut to before anything is drawn of it.

What the Digital Thread's section sliders ask for, on the command line: each
`--section AXIS=FROM:TO` keeps what lies between two planes across one axis, in
millimetres in the frame of the object's root, and the axes given together are
a box - `--section z=0:10 --section x=-5:5`, or `--section z=0:10,x=-5:5`. An
axis left out is not cut. It goes over the wire as the `section` the daemon's
`render.inline` already takes, `{"z": [0, 10], "x": [-5, 5]}`, and the cut is
made where every other is (see `partcad.shape_section`).

It is read here as far as can be without the daemon - an axis that is not one,
a bound that is not a number, a box that keeps nothing - so that a typo costs a
message rather than a round trip. The daemon checks the same things anyway: the
editor extension does not come through this parser.
"""

import math

import rich_click as click

PANEL = "Cut"

# The axes a section names; the twin of 'AXES' in 'partcad.shape_section', which
# the client does not import.
AXES = ("x", "y", "z")

HELP = (
    "Cut the object to a box before it is drawn, as AXIS=FROM:TO in millimetres in the frame of its root - "
    "'z=0:10' keeps what lies between those two planes. Repeat it, or separate several with commas, for a box; "
    "an axis left out is not cut. What the Digital Thread's section sliders ask for"
)


def parse_section(ctx, param, values):
    """Read every '--section' into the mapping the daemon takes, or None when none was given."""
    if not values:
        return None

    def refuse(reason, given):
        return click.BadParameter("%s: %s" % (reason, given), ctx=ctx, param=param)

    section = {}
    for value in values:
        for item in value.split(","):
            item = item.strip()
            if not item:
                continue
            axis, equals, bounds = item.partition("=")
            axis = axis.strip().lower()
            if not equals or axis not in AXES:
                raise refuse("expected AXIS=FROM:TO, the axis one of x, y and z", item)
            low, colon, high = bounds.partition(":")
            if not colon:
                raise refuse("expected AXIS=FROM:TO, two numbers with a ':' between them", item)
            try:
                pair = [float(low), float(high)]
            except ValueError:
                raise refuse("expected AXIS=FROM:TO, two numbers with a ':' between them", item) from None
            if not all(math.isfinite(bound) for bound in pair):
                raise refuse("the bounds of a section are finite numbers", item)
            if not pair[0] < pair[1]:
                raise refuse("a section keeps what is between FROM and TO, so FROM is below TO", item)
            if axis in section:
                raise refuse("the axis %s is cut twice" % axis, item)
            section[axis] = pair
    return section or None


def cut_options(command):
    """Add '--section' to a command."""
    command = click.option_panel(PANEL, options=["--section"])(command)
    return click.option(
        "--section",
        "section",
        help=HELP,
        type=str,
        multiple=True,
        metavar="AXIS=FROM:TO",
        callback=parse_section,
        show_envvar=True,
    )(command)


def cut_params(kwargs: dict) -> dict:
    """The option as JSON-RPC params, taken out of a command's keyword arguments: sent only when it cuts."""
    section = kwargs.pop("section")
    return {"section": section} if section else {}
