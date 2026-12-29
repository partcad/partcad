#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_utils import garage

from ....workshop import refusals


@click.command(
    help=(
        "Remove the garage NAME. One that holds tools or Build vs Buy choices is removed with them only when "
        "'--force' says so. 'default' cannot be removed"
    )
)
@click.option("--force", is_flag=True, help="Remove what the garage holds as well", show_envvar=True)
@click.argument("name", type=str)
def cli(name, force):
    with refusals():
        with garage.changing_garages():
            try:
                garage.remove_garage(name, holding=force)
            except garage.GarageError as e:
                if force or name == garage.DEFAULT_GARAGE or not garage.garage_exists(name):
                    raise
                raise click.ClickException("%s: '--force' removes them with it" % e) from e
    click.echo("Removed the garage '%s'." % name)
