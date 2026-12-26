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

from .. import ServerCommands, config_option, configured


class TokenCommands(ServerCommands):
    COMMANDS_FOLDER_PATH = os.path.join(ServerCommands.COMMANDS_FOLDER_PATH, "token")
    COMMANDS_PACKAGE_NAME = ServerCommands.COMMANDS_PACKAGE_NAME + ".token"


def file_options(command):
    """How a command here says which token file: a server's of this machine, or one for a server somewhere else."""
    command = click.option(
        "--file",
        "file",
        type=click.Path(dir_okay=False),
        default=None,
        help="The token file itself, instead of the one of a server here: for a server elsewhere that is given the "
        "file, such as a Secret of a cluster's",
    )(command)
    return config_option(command)


def token_file(config_file, file=None):
    """The token file that is meant."""
    from partcad_service_json_rpc.server.auth.token import TokenFile

    if file is not None:
        if config_file is not None:
            raise click.UsageError("'--file' names the token file, and '--config' a configuration that names one")
        return TokenFile(file)
    return TokenFile(configured(config_file).token_file)


@click.command(cls=TokenCommands, help="Manage the tokens a PartCAD server on this machine accepts")
def cli() -> None:
    pass
