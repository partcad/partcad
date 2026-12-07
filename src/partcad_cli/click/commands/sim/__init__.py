#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import os

import rich_click as click

from partcad_cli.click.loader import Loader


class SimCommands(Loader):
    COMMANDS_FOLDER_PATH = os.path.join(Loader.COMMANDS_FOLDER_PATH, "sim")
    COMMANDS_PACKAGE_NAME = Loader.COMMANDS_PACKAGE_NAME + ".sim"


@click.command(
    cls=SimCommands,
    help="Describe the simulation engines an object's simulations run in ('pc qual test --simulation' runs them)",
)
def cli() -> None:
    """The `pc sim` group: what a simulation engine is, and the parameters it takes."""
