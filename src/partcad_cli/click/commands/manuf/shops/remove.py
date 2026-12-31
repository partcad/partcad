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
        "Remove the shop with the alias SHOP. One that holds tools, quotes or Build vs Buy choices is removed with them only "
        "when '--force' says so. 'default' cannot be removed"
    )
)
@click.option("--force", is_flag=True, help="Remove what the shop holds as well", show_envvar=True)
@click.argument("shop", type=str)
def cli(shop, force):
    with refusals():
        with shops.changing_shops():
            said = shops.label(shop)
            try:
                shops.remove_shop(shop, holding=force)
            except shops.ShopError as e:
                if force or shop == shops.DEFAULT_SHOP or not shops.shop_exists(shop):
                    raise
                raise click.ClickException("%s: '--force' removes them with it" % e) from e
    click.echo("Removed the shop %s." % said)
