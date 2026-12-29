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
        "Change what the shop with the alias SHOP is called, what it is, or its alias. Everything in it stays. "
        "'default' keeps its alias"
    )
)
@click.option("--name", type=str, help="What to call it; '' for what it was called at first", show_envvar=True)
@click.option("--desc", type=str, help="What the shop is, in words; '' says nothing of it", show_envvar=True)
@click.option("--alias", type=str, help="What to refer to it by from now on", show_envvar=True)
@click.argument("shop", type=str)
def cli(shop, name, desc, alias):
    if name is None and desc is None and alias is None:
        raise click.UsageError("Nothing to change: give a new '--name', '--desc' or '--alias'")
    with refusals():
        with shops.changing_shops():
            shops.require_shop(shop)
            problem = shops.name_problem(name) if name else None
            if problem:
                # Before the alias is changed, so that nothing is changed by half.
                raise click.ClickException(problem)
            if alias is not None:
                shops.change_alias(shop, alias)
            shops.describe_shop(alias or shop, name=name, desc=desc)
        now = shops.shop_info(alias or shop)
    click.echo("The shop '%s' is called '%s' now." % (now["alias"], now["name"]))
    if alias is not None and alias != shop and shops.current() == shop:
        click.echo(
            "The 'shop' user configuration option (PC_SHOP) still names '%s', which is no longer there." % shop,
            err=True,
        )
