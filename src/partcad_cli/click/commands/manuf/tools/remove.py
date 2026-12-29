#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_utils import shops

from ....tools import find
from ....workshop import named, refusals, shop_option


@click.command(
    help=(
        "Take a tool out of a shop; the object it is stays where it is. TOOL is its full path, or its name alone "
        "where no other tool in the shop has it"
    )
)
@shop_option
@click.argument("tool", type=str)
def cli(shop, tool):
    """The client's own file, so no daemon is asked: a tool whose package is gone is taken out like any other."""
    into = named(shop)
    with refusals(lambda: shops.tools_path(into)):
        with shops.changing_tools(into):
            tools = shops.load_tools(into)
            name = find(tools, tool, into)
            removed = next(one for one in tools if one["object"] == name)
            left = [one for one in tools if one["object"] != name]
            shops.save_tools(left, into)
    click.echo("Removed %s from the shop %s." % (name, shops.label(into)))
    if removed["default"] and any(one["type"] == removed["type"] for one in left):
        # Not chosen for them: which of the others things are made with is somebody's decision.
        click.echo("There is no default %s now: 'pc manuf tools update --default' makes one." % removed["type"])
