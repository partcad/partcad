#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""This machine's shops, as the commands read and change them.

A shop is the client's own: what is built and what is bought, and the tools it
is built with (`partcad_utils.shops`). The daemon keeps neither, so a command
whose answer depends on how something is made sends both with its request
('params'), and `pc manuf` changes them here.
"""

import contextlib

import rich_click as click

from partcad_utils import shops

shop_option = click.option(
    "--shop",
    "shop",
    type=str,
    metavar="SHOP",
    help="The shop to use, of 'pc manuf shops list'. The one the 'shop' user configuration option names "
    "otherwise, which is 'default' unless it was changed",
)


@contextlib.contextmanager
def refusals(where=None):
    """What cannot be done with a shop, as the error a command ends with.

    'where' says the file a change goes to, for one that cannot be written.
    """
    try:
        yield
    except shops.ShopError as e:
        raise click.ClickException(str(e)) from e
    except TimeoutError as e:
        raise click.ClickException("The shop is being changed by another command: try again") from e
    except OSError as e:
        path = where() if where is not None else shops.shops_root()
        raise click.ClickException("The shop cannot be kept in '%s': %s" % (path, e.strerror or e)) from e


def named(shop) -> str:
    """The shop a command is about: the one it was given, or the current one. It is there, or the command ends."""
    with refusals():
        return shops.require_shop(shop or shops.current())


def params(shop=None) -> dict:
    """What a request about how something is made is sent of a shop: its choices ('bvb') and its default tools."""
    with refusals():
        return shops.workshop(shop)
