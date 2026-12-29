#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import json

import rich_click as click

from partcad_utils import garage

from ....workshop import refusals


@click.command(help="List the garages of the current internal state directory, and what each holds")
@click.option("-j", "--json", "as_json", is_flag=True, help="Produce JSON output", show_envvar=True)
def cli(as_json):
    """The client's own files, so no daemon is asked."""
    with refusals():
        current = garage.current()
        found = [{**garage.garage_info(name), "current": name == current} for name in garage.list_garages()]
    if as_json:
        click.echo(json.dumps({"garages": found}, indent=4))
        return
    width = max(len(one["name"]) for one in found)
    for one in found:
        held = "%d tool%s, choices for %d object%s" % (
            one["tools"],
            "" if one["tools"] == 1 else "s",
            one["choices"],
            "" if one["choices"] == 1 else "s",
        )
        click.echo(
            "%s %-*s  %s%s"
            % ("*" if one["current"] else " ", width, one["name"], held, "  %s" % one["desc"] if one["desc"] else "")
        )
    if not any(one["current"] for one in found):
        # Named by the configuration, and not there: every command that reads it says so.
        click.echo("The 'garage' user configuration option names '%s', which is none of them." % current)
