#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc server token` -- who may call this machine's server with a token of PartCAD's own.

These write the token file the server's configuration names, and a running server
reads it again as it changes. The file holds no secret: a token is said once, when
it is made.
"""

import os

import rich_click as click

from .. import ServerCommands


class TokenCommands(ServerCommands):
    COMMANDS_FOLDER_PATH = os.path.join(ServerCommands.COMMANDS_FOLDER_PATH, "token")
    COMMANDS_PACKAGE_NAME = ServerCommands.COMMANDS_PACKAGE_NAME + ".token"


def configured(config_file):
    """The configuration of the server ``config_file`` configures, or the usage error saying what is wrong with it."""
    from partcad_server.__main__ import configuration
    from partcad_server.config import ConfigError

    try:
        return configuration(config_file, None)
    except ConfigError as e:
        raise click.UsageError(str(e)) from e


def token_file(config_file):
    """The token file of that server."""
    from partcad_server.auth.token import TokenFile

    return TokenFile(configured(config_file).token_file)


@click.command(cls=TokenCommands, help="Manage the tokens a PartCAD server on this machine accepts")
def cli() -> None:
    pass
