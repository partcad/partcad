#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_utils import garage

from ....tools import find
from ....workshop import garage_option, named, refusals


@click.command(
    help=(
        "Take a tool out of a garage; the object it is stays where it is. TOOL is its full path, or its name alone "
        "where no other tool in the garage has it"
    )
)
@garage_option
@click.argument("tool", type=str)
def cli(garage_name, tool):
    """The client's own file, so no daemon is asked: a tool whose package is gone is taken out like any other."""
    into = named(garage_name)
    with refusals(lambda: garage.tools_path(into)):
        with garage.changing_tools(into):
            tools = garage.load_tools(into)
            name = find(tools, tool, into)
            removed = next(one for one in tools if one["object"] == name)
            left = [one for one in tools if one["object"] != name]
            garage.save_tools(left, into)
    click.echo("Removed %s from the garage '%s'." % (name, into))
    if removed["default"] and any(one["type"] == removed["type"] for one in left):
        # Not chosen for them: which printer things are printed on is somebody's decision.
        click.echo("There is no default %s now: 'pc manuf tools update --default' makes one." % removed["type"])
