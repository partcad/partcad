#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_utils import shops

from ....parameters import param_option, param_params
from ....tools import described, said_of
from ....workshop import named, refusals, shop_option


@click.command(
    help=(
        "Put a tool in a shop. OBJECT is a part or an assembly with a 'tool:' section, which says what type of tool "
        "it is, and is kept by its full path. The first tool of a type is the default of that type unless "
        "'--no-default' says otherwise"
    )
)
@shop_option
@click.option("-P", "--package", type=str, help="Package to retrieve the object from", show_envvar=True)
@click.option(
    "--default/--no-default",
    "default",
    default=None,
    help="Make it the default tool of its type, or not",
    show_envvar=True,
)
@param_option
@click.argument("object", type=str)
@click.pass_obj
def cli(cli_ctx, shop, package, default, params, object):
    """The object is the daemon's to read; the list is this machine's."""
    into = named(shop)
    tool = described(cli_ctx, package, object, param_params(params))
    name = tool["object"]
    with refusals(lambda: shops.tools_path(into)):
        with shops.changing_tools(into):
            tools = shops.load_tools(into)
            if any(one["object"] == name for one in tools):
                raise click.ClickException(
                    "'%s' is in the shop %s already: 'pc manuf tools update' changes it" % (name, shops.label(into))
                )
            tools = shops.with_tool(tools, name, tool["type"], default)
            shops.save_tools(tools, into)
    click.echo("Added %s to the shop %s: %s." % (name, shops.label(into), said_of(tools, name)))
    if name.startswith("//:"):
        # '//' is whichever package is worked in, and this list is read from all of them.
        click.echo(
            "Its package has no name of its own, so this names a tool of whichever package it is read from: state a "
            "'name:' in its 'partcad.yaml', and add the tool again, to use it from others",
            err=True,
        )
