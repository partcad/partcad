#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_utils import shops

from ....tools import described, find, said_of
from ....workshop import named, refusals, shop_option


@click.command(
    help=(
        "Change a tool in a shop: make it the default of its type, or not, and read again what type of tool it is. "
        "TOOL is its full path, or its name alone where no other tool in the shop has it"
    )
)
@shop_option
@click.option(
    "--default/--no-default",
    "default",
    default=None,
    help="Make it the default tool of its type, or not; the type keeps its default otherwise",
    show_envvar=True,
)
@click.argument("tool", type=str)
@click.pass_obj
def cli(cli_ctx, shop, default, tool):
    into = named(shop)
    with refusals():
        with shops.changing_tools(into) as tools:
            name = find(tools, tool, into)
    kind = described(cli_ctx, None, name, {})["type"]
    with refusals(lambda: shops.tools_path(into)):
        with shops.changing_tools(into) as tools:
            if not any(one["object"] == name for one in tools):
                raise click.ClickException("'%s' is no longer in the shop %s" % (name, shops.label(into)))
            tools = shops.with_tool(tools, name, kind, default)
            shops.save_tools(tools, into)
    click.echo("Updated %s in the shop %s: %s." % (name, shops.label(into), said_of(tools, name)))
