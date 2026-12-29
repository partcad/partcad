#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_utils import garage

from ....workshop import refusals


@click.command(help="Rename the garage NAME, with everything in it, or say what it is. 'default' keeps its name")
@click.option("--name", "new_name", type=str, help="What to call it from now on", show_envvar=True)
@click.option("--desc", type=str, help="What the garage is, in words; '' says nothing of it", show_envvar=True)
@click.argument("name", type=str)
def cli(name, new_name, desc):
    if new_name is None and desc is None:
        raise click.UsageError("Nothing to change: give a new '--name', or a '--desc'")
    with refusals():
        with garage.changing_garages():
            garage.require_garage(name)
            if new_name is not None:
                garage.rename_garage(name, new_name)
            if desc is not None:
                garage.describe_garage(new_name or name, desc)
    if new_name is not None and new_name != name:
        click.echo("The garage '%s' is called '%s' now." % (name, new_name))
    else:
        click.echo("Updated the garage '%s'." % name)
