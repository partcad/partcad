#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc manuf tools`: the tools in a shop, each a part or an assembly that says what kind of tool it is."""

import os

import rich_click as click

from .. import ManufCommands


class ToolsCommands(ManufCommands):
    COMMANDS_FOLDER_PATH = os.path.join(ManufCommands.COMMANDS_FOLDER_PATH, "tools")
    COMMANDS_PACKAGE_NAME = ManufCommands.COMMANDS_PACKAGE_NAME + ".tools"


@click.command(
    cls=ToolsCommands,
    help=(
        "The tools in a shop: printers, routers, lasers, screwdrivers, vises. Each is a part or an assembly with a "
        "'tool:' section, and one of each type may be the default, which is what things are made with: 'pc design "
        "cam', 'pc cae' and 'pc qual test' take a printed part that is built as the default printer prints it, and "
        "'pc instructions' shows the default driver and holder at the steps that take one"
    ),
)
def cli() -> None:
    """The `pc manuf tools` group: `list`, `find`, `add`, `update` and `remove`."""
