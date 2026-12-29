#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc design`: what is written of an object -- for the next tool, for a person, and for a machine.

The Digital Thread's Design phase on the command line, as `pc req`, `pc cae`,
`pc qual` and `pc ops` are its other phases: `pc design export` writes the
object as data the next tool goes on working with, `pc design render` writes a
view of it for a person, and `pc design cam` the program a machine cuts it with.
See `partcad_cli.click.design` for the two verbs.

`pc export`, `pc render` and `pc cam` are what the three were called before,
and still run as they did - hidden from the help and silent, because they are in
CI logs, in every `launch.json` `pc init` wrote, and in the READMEs of the index.
"""

import os

import rich_click as click

from partcad_cli.click.loader import Loader


class DesignCommands(Loader):
    COMMANDS_FOLDER_PATH = os.path.join(Loader.COMMANDS_FOLDER_PATH, "design")
    COMMANDS_PACKAGE_NAME = Loader.COMMANDS_PACKAGE_NAME + ".design"


@click.command(
    cls=DesignCommands,
    help=(
        "Write an object out: as data for the next tool (export), as a view for a person (render), or as the "
        "program a machine cuts it with (cam)"
    ),
)
def cli() -> None:
    """The `pc design` group: `export`, `render` and `cam`."""
