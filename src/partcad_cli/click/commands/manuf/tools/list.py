#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import json

import rich_click as click

from partcad_utils import shops, tool_kinds

from ....workshop import named, refusals, shop_option


@click.command(help="List the tools in a shop, the default of each type marked with a '*'")
@shop_option
@click.option(
    "-t",
    "--type",
    "kind",
    type=click.Choice(tool_kinds.NAMES),
    help="List the tools of this type only",
    show_envvar=True,
)
@click.option("-j", "--json", "as_json", is_flag=True, help="Produce JSON output", show_envvar=True)
def cli(shop, kind, as_json):
    """The client's own file, so no daemon is asked: what a tool is was said by its object as it was added."""
    name = named(shop)
    with refusals():
        tools = [tool for tool in shops.load_tools(name) if kind in (None, tool["type"])]
    if as_json:
        click.echo(json.dumps({"shop": name, "tools": tools}, indent=4))
        return
    if not tools:
        click.echo("There are no tools%s in the shop %s." % (" of type '%s'" % kind if kind else "", shops.label(name)))
        return
    click.echo("Tools in the shop %s:" % shops.label(name))
    width = max(len(tool["type"]) for tool in tools)
    # By type, in the order the types are listed everywhere.
    order = {one: index for index, one in enumerate(tool_kinds.NAMES)}
    for tool in sorted(tools, key=lambda tool: order.get(tool["type"], len(order))):
        click.echo("  %s %-*s  %s" % ("*" if tool["default"] else " ", width, tool["type"], tool["object"]))
