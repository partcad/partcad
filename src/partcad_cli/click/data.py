#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The "data" options: what a picture of a record says beside what it shows.

`--no-legend` leaves off the legend of a picture of an analysis's result (what
it is of, whether the test and the material failed, the scale) and of the sheet
of a simulation's run (whether its validation held, the criteria, the time
simulated, the plugin and the scene): the field `legend` of a `cae: render:` or
`simulation: render:` file type, for one run (docs/design/export-and-render.md,
5.1, 5.2 and 7.2). The field, the range, the colour map and the deformation of
the group come with the results that hand over their fields (stage 6 of that
record), and are not offered before there is anything for them to choose.
"""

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


def data_options(command):
    """Add '--no-legend' to a command, under a panel of its own in '--help'."""
    command = click.option_panel(PANEL, options=["--no-legend"])(command)
    return NO_LEGEND(command)


def data_params(kwargs: dict) -> dict:
    """The group as JSON-RPC params, taken out of a command's keyword arguments: sent only when it says something."""
    return {"legend": False} if kwargs.pop("no_legend") else {}
