#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc manuf garage`: the garages there are in this internal state directory."""

import os

import rich_click as click

from .. import ManufCommands


class GarageCommands(ManufCommands):
    COMMANDS_FOLDER_PATH = os.path.join(ManufCommands.COMMANDS_FOLDER_PATH, "garage")
    COMMANDS_PACKAGE_NAME = ManufCommands.COMMANDS_PACKAGE_NAME + ".garage"


@click.command(
    cls=GarageCommands,
    help=(
        "The garages you build in: each has its own tools and its own Build vs Buy choices. "
        "There is always one called 'default'. The 'garage' user configuration option (PC_GARAGE) names the one that "
        "'pc design cam', 'pc cae', 'pc bom', 'pc supply' and the rest read"
    ),
)
def cli() -> None:
    """The `pc manuf garage` group: `list`, `add`, `update` and `remove`."""
