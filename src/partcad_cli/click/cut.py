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

import rich_click as click

from partcad_utils import option_values

PANEL = "Cut"

# The axes a section names; the twin of 'AXES' in 'partcad.shape_section', which
# the client does not import.
AXES = option_values.AXES

HELP = (
    "Cut the object to a box before it is drawn, as AXIS=FROM:TO in millimetres in the frame of its root - "
    "'z=0:10' keeps what lies between those two planes. Repeat it, or separate several with commas, for a box; "
    "an axis left out is not cut. What the Digital Thread's section sliders ask for"
)


def parse_section(ctx, param, values):
    """Read every '--section' into the mapping the daemon takes, or None when none was given.

    Read by 'partcad_utils.option_values', which the MCP server's tools read a
    section with too.
    """
    if not values:
        return None
    try:
        return option_values.section(values)
    except ValueError as e:
        raise click.BadParameter(str(e), ctx=ctx, param=param) from None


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
