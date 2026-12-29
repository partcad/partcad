#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc manuf`: how this user makes things -- what they build and buy, where, and with which tools.

The Digital Thread's Manufacturing phase on the command line, as `pc req`,
`pc design`, `pc cae`, `pc qual` and `pc ops` are its other phases. All of it is
kept on this machine, in a *garage* (see `partcad_utils.garage`): `pc manuf
garage` lists and changes the garages, `pc manuf tools` the tools in one, and
`pc manuf bvb` what of an object is built there and what is bought.

`pc bvb` is what the last one was called before, and still runs: hidden, and
silent (see `partcad_cli.click.shims`).
"""

import os

import rich_click as click

from partcad_cli.click.loader import Loader


class ManufCommands(Loader):
    COMMANDS_FOLDER_PATH = os.path.join(Loader.COMMANDS_FOLDER_PATH, "manuf")
    COMMANDS_PACKAGE_NAME = Loader.COMMANDS_PACKAGE_NAME + ".manuf"


@click.command(
    cls=ManufCommands,
    help=(
        "How you make things, kept on this machine: what is built and what is bought (bvb), the workshops you build "
        "in (garage), and the tools in them (tools)"
    ),
)
def cli() -> None:
    """The `pc manuf` group: `bvb`, `garage` and `tools`."""
