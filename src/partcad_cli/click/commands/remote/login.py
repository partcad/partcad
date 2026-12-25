#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import sys

import rich_click as click

from partcad_client.client import RemoteError
from partcad_utils import stdio_encoding


@click.command(help="Log in to a remote with the token its server gave you, read from standard input")
@click.argument("name", type=str)
@click.option(
    "--token-file", type=click.Path(exists=True, dir_okay=False), default=None, help="A file to read the token from"
)
def cli(name, token_file) -> None:
    """Never an argument: what is on a command line is in the shell's history and in the list of processes."""
    from partcad_client.remote import credentials
    from partcad_client.remote.config import TOKEN, named
    from partcad_client.remote.status import whoami
    from partcad_utils.user_config import user_config
    from partcad_utils.workspace import resolved_state_dir

    state_dir = resolved_state_dir()
    try:
        remote = named(user_config, name)
        if remote.auth_type != TOKEN:
            raise click.UsageError(
                "The remote '%s' takes no token: its 'auth' is '%s'" % (name, remote.auth_type)
                if remote.address.scheme != "ssh"
                else "The remote '%s' is reached over SSH, which does its own authentication" % name
            )
        if token_file is not None:
            with open(token_file, encoding="utf-8") as f:
                text = f.read()
        elif sys.stdin.isatty():
            text = click.prompt("The token for %s" % remote.url, hide_input=True, err=True)
        else:
            text = sys.stdin.read()
        credential = credentials.Credential(credentials.usable(text))
        # Before it is kept: a token that does not work is one to be told of now.
        principal = whoami(remote, credential)
        credentials.save(state_dir, name, credential)
    except UnicodeDecodeError as e:
        raise click.BadParameter(stdio_encoding.not_utf8(e)) from e
    except RemoteError as e:
        raise click.ClickException(str(e)) from e
    click.echo("Logged in to the remote '%s' as %s" % (name, principal["id"]))
