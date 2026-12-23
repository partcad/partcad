#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import os

import rich_click as click

from .. import QualCommands


class SimCommands(QualCommands):
    COMMANDS_FOLDER_PATH = os.path.join(QualCommands.COMMANDS_FOLDER_PATH, "sim")
    COMMANDS_PACKAGE_NAME = QualCommands.COMMANDS_PACKAGE_NAME + ".sim"


@click.command(
    cls=SimCommands,
    help="What a simulation leaves: export the files its run kept, or the state it started from or ended at",
)
def cli() -> None:
    """The `pc qual sim` group: `pc qual sim export` (docs/design/export-and-render.md, 7.1).

    A simulation is run and judged by `pc qual test --simulation`; what is here
    reads what a run left, and judges nothing. It has no `run`: running one is
    `pc qual test --simulation`'s (decided).
    """
