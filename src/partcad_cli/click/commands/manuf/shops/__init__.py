#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc manuf shops`: the shops there are in this internal state directory."""

import os

import rich_click as click

from .. import ManufCommands


class ShopsCommands(ManufCommands):
    COMMANDS_FOLDER_PATH = os.path.join(ManufCommands.COMMANDS_FOLDER_PATH, "shops")
    COMMANDS_PACKAGE_NAME = ManufCommands.COMMANDS_PACKAGE_NAME + ".shops"


@click.command(
    cls=ShopsCommands,
    help=(
        "The shops you make things in: each has its own tools and its own Build vs Buy choices, a name to read and an "
        "alias it is referred to by. There is always one whose alias is 'default'. The 'shop' user configuration "
        "option (PC_SHOP) has the alias of the one that 'pc design cam', 'pc cae', 'pc bom', 'pc supply' and the "
        "rest read"
    ),
)
def cli() -> None:
    """The `pc manuf shops` group: `list`, `add`, `update` and `remove`."""
