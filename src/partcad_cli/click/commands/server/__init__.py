#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc server` -- a PartCAD server **on this machine**: run it, check its configuration, hand out its tokens.

Not where a client is pointed at one somewhere else. What it runs is
`partcad_server`, in this very process: a server is a service of the machine it
is on, like the daemon `pc daemon` manages, and there is no JSON-RPC method for any of
this.
"""

import os

import rich_click as click

from partcad_cli.click.loader import Loader


class ServerCommands(Loader):
    COMMANDS_FOLDER_PATH = os.path.join(Loader.COMMANDS_FOLDER_PATH, "server")
    COMMANDS_PACKAGE_NAME = Loader.COMMANDS_PACKAGE_NAME + ".server"


config_option = click.option(
    "--config",
    "config_file",
    type=click.Path(dir_okay=False),
    default=None,
    help="The server's configuration file. Default: PC_SERVER_CONFIG, then /etc/partcad/server.yaml, then "
    "'server/server.yaml' in the internal state directory",
)


@click.command(cls=ServerCommands, help="Run a PartCAD server on this machine, for clients elsewhere")
def cli() -> None:
    pass
