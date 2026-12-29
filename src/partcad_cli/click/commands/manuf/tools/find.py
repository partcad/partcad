#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import json

import rich_click as click

from partcad_utils import shops, tool_kinds
from partcad_utils.utils import canonical_instance_name

from ....service import run
from ....workshop import named, refusals, shop_option


@click.command(
    help=(
        "Find tools to put in a shop: the parts and assemblies with a 'tool:' section in the packages of this "
        "workspace, and PartCAD's own in '//builtin/tools'. The ones the shop has are marked with a '*'"
    )
)
@shop_option
@click.option(
    "-t",
    "--type",
    "kind",
    type=click.Choice(tool_kinds.NAMES),
    help="Find the tools of this type only",
    show_envvar=True,
)
@click.option("-j", "--json", "as_json", is_flag=True, help="Produce JSON output", show_envvar=True)
@click.pass_obj
def cli(cli_ctx, shop, kind, as_json):
    """The daemon knows the packages, and this machine which of the tools it found the shop has."""
    into = named(shop)
    with refusals():
        kept = {canonical_instance_name(tool["object"]) for tool in shops.load_tools(into)}
    result = run(cli_ctx, "tool.find", {}, needs_context=True) or {}
    tools = [
        {**tool, "kept": canonical_instance_name(tool["object"]) in kept}
        for tool in result.get("tools", [])
        if kind in (None, tool["type"])
    ]
    if as_json:
        click.echo(json.dumps({"shop": into, "tools": tools}, indent=4))
        return
    if not tools:
        click.echo("No tools%s are declared here." % (" of type '%s'" % kind if kind else ""))
        return
    width = max(len(tool["type"]) for tool in tools)
    order = {one: index for index, one in enumerate(tool_kinds.NAMES)}
    for tool in sorted(tools, key=lambda tool: order.get(tool["type"], len(order))):
        desc = tool["desc"].splitlines()[0] if tool["desc"] else ""
        click.echo(
            "%s %-*s  %s%s" % ("*" if tool["kept"] else " ", width, tool["type"], tool["object"], desc and "  " + desc)
        )
