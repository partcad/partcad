#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc remote` -- the PartCAD servers on other machines this one's workspaces may be served by.

A remote is a named server and how to log in to it, in this user's configuration, as
a Docker context is. A command runs against one when `--remote` or `PC_REMOTE` names
it, or when the workspace was given to it with `pc remote use`, in settings of its own; otherwise against the
daemon of this machine, as always. Its own group, and not part of `pc server`, which
manages a server *on this machine*.
"""

import os

import rich_click as click

from partcad_cli.click.loader import Loader


class RemoteCommands(Loader):
    COMMANDS_FOLDER_PATH = os.path.join(Loader.COMMANDS_FOLDER_PATH, "remote")
    COMMANDS_PACKAGE_NAME = Loader.COMMANDS_PACKAGE_NAME + ".remote"


def workspace_root(cli_ctx) -> str:
    """The workspace a command is about: the one of '-p', else the current directory's."""
    from partcad_client import client

    return client.workspace_root(getattr(cli_ctx, "path", None))


@click.command(cls=RemoteCommands, help="Use PartCAD servers on other machines")
def cli() -> None:
    pass
