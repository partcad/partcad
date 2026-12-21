#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc adhoc ide`: what `pc ide` does for an object, done for a file outside any package."""

import os

import rich_click as click

from partcad_cli.click.loader import Loader


class AdhocIdeCommands(Loader):
    COMMANDS_FOLDER_PATH = os.path.join(Loader.COMMANDS_FOLDER_PATH, "adhoc/ide")
    COMMANDS_PACKAGE_NAME = Loader.COMMANDS_PACKAGE_NAME + ".adhoc.ide"


@click.command(cls=AdhocIdeCommands, help="Ad-hoc: open a file in another application, as 'pc ide' does an object.")
def cli() -> None:
    pass
