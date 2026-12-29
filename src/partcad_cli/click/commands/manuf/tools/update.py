#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_utils import garage

from ....tools import described, find, said_of
from ....workshop import garage_option, named, refusals


@click.command(
    help=(
        "Change a tool in a garage: make it the default of its type, or not, and read again what type of tool it is. "
        "TOOL is its full path, or its name alone where no other tool in the garage has it"
    )
)
@garage_option
@click.option(
    "--default/--no-default",
    "default",
    default=None,
    help="Make it the default tool of its type, or not; the type keeps its default otherwise",
    show_envvar=True,
)
@click.argument("tool", type=str)
@click.pass_obj
def cli(cli_ctx, garage_name, default, tool):
    into = named(garage_name)
    with refusals():
        name = find(garage.load_tools(into), tool, into)
    kind = described(cli_ctx, None, name, {})["type"]
    with refusals(lambda: garage.tools_path(into)):
        with garage.changing_tools(into):
            tools = garage.load_tools(into)
            if not any(one["object"] == name for one in tools):
                raise click.ClickException("'%s' is no longer in the garage '%s'" % (name, into))
            tools = garage.with_tool(tools, name, kind, default)
            garage.save_tools(tools, into)
    click.echo("Updated %s in the garage '%s': %s." % (name, into, said_of(tools, name)))
