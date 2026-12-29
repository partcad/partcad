#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_utils import garage

from ....parameters import param_option, param_params
from ....tools import described, said_of
from ....workshop import garage_option, named, refusals


@click.command(
    help=(
        "Put a tool in a garage. OBJECT is a part or an assembly with a 'tool:' section, which says what type of tool "
        "it is, and is kept by its full path. The first tool of a type is the default of that type unless "
        "'--no-default' says otherwise"
    )
)
@garage_option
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
def cli(cli_ctx, garage_name, package, default, params, object):
    """The object is the daemon's to read; the list is this machine's."""
    into = named(garage_name)
    tool = described(cli_ctx, package, object, param_params(params))
    name = tool["object"]
    with refusals(lambda: garage.tools_path(into)):
        with garage.changing_tools(into):
            tools = garage.load_tools(into)
            if any(one["object"] == name for one in tools):
                raise click.ClickException(
                    "'%s' is in the garage '%s' already: 'pc manuf tools update' changes it" % (name, into)
                )
            tools = garage.with_tool(tools, name, tool["type"], default)
            garage.save_tools(tools, into)
    click.echo("Added %s to the garage '%s': %s." % (name, into, said_of(tools, name)))
    if name.startswith("//:"):
        # '//' is whichever package is worked in, and this list is read from all of them.
        click.echo(
            "Its package has no name of its own, so this names a tool of whichever package it is read from: state a "
            "'name:' in its 'partcad.yaml', and add the tool again, to use it from others",
            err=True,
        )
