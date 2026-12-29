#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_utils import shops

from ....workshop import refusals


@click.command(
    help=(
        "Make an empty shop. ALIAS is what it is referred to by, here and in the configuration: letters, digits, '.', "
        "'_' and '-'"
    )
)
@click.option("--name", type=str, help="What to call it, in any words; its alias otherwise", show_envvar=True)
@click.option("--desc", type=str, help="What the shop is, in words", show_envvar=True)
@click.argument("alias", type=str)
def cli(alias, name, desc):
    with refusals():
        with shops.changing_shops():
            shops.add_shop(alias, name=name, desc=desc)
        said = shops.label(alias)
    click.echo("Added the shop %s." % said)
