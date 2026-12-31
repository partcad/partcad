#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import json

import rich_click as click

from partcad_utils import shops

from ....workshop import refusals


@click.command(help="List the shops of the current internal state directory, and what each holds")
@click.option("-j", "--json", "as_json", is_flag=True, help="Produce JSON output", show_envvar=True)
def cli(as_json):
    """The client's own files, so no daemon is asked."""
    with refusals():
        current = shops.current()
        found = [{**shops.shop_info(alias), "current": alias == current} for alias in shops.list_shops()]
    if as_json:
        click.echo(json.dumps({"shops": found}, indent=4))
        return
    aliases = max(len(one["alias"]) for one in found)
    names = max(len(one["name"]) for one in found)
    for one in found:
        held = "%d tool%s, choices for %d object%s" % (
            one["tools"],
            "" if one["tools"] == 1 else "s",
            one["choices"],
            "" if one["choices"] == 1 else "s",
        )
        if one["quotes"]:
            held += ", %d quote%s" % (one["quotes"], "" if one["quotes"] == 1 else "s")
        click.echo(
            "%s %-*s  %-*s  %s%s"
            % (
                "*" if one["current"] else " ",
                aliases,
                one["alias"],
                names,
                one["name"],
                held,
                "  %s" % one["desc"] if one["desc"] else "",
            )
        )
    if not any(one["current"] for one in found):
        # Named by the configuration, and not there: every command that reads it says so.
        click.echo("The 'shop' user configuration option names '%s', which is none of them." % current)
