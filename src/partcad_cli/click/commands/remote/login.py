#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import sys

import rich_click as click

from partcad_client.client import RemoteError
from partcad_utils import stdio_encoding


@click.command(
    help="Log in to a remote: with its identity provider, in a browser, or with the token its server gave you, read from "
    "standard input"
)
@click.argument("name", type=str)
@click.option(
    "--token-file", type=click.Path(exists=True, dir_okay=False), default=None, help="A file to read the token from"
)
@click.option("--device-code", is_flag=True, help="Log in by typing a code into a page on any machine: no browser here")
def cli(name, token_file, device_code) -> None:
    """The token is never an argument: what is on a command line is in the shell's history and in the list of processes."""
    from partcad_client.remote import credentials
    from partcad_client.remote.config import OIDC, TOKEN, named
    from partcad_client.remote.status import whoami
    from partcad_utils.user_config import user_config
    from partcad_utils.workspace import resolved_state_dir

    state_dir = resolved_state_dir()
    try:
        remote = named(user_config, name)
        if remote.repository:
            # Whoever types this has a server in mind, by a name a clone can have put at
            # another address: what they log in with would be sent there.
            for own in user_config.own_addresses_of_a_remote(name):
                raise click.ClickException(
                    "Your remote '%s' is at %s, and this repository says that '%s' is at %s: nothing was sent. If you "
                    "mean the repository's, 'pc remote add <another name> %s' and 'pc remote use <another name>'"
                    % (name, own, name, remote.url, remote.url)
                )
            click.echo("This repository says that the remote '%s' is at %s" % (name, remote.url), err=True)
        if remote.auth_type == OIDC:
            if token_file is not None:
                raise click.UsageError(
                    "The remote '%s' is logged in to with its identity provider, and no token" % name
                )
            credential = _with_the_provider(remote, device_code)
        elif remote.auth_type == TOKEN:
            if device_code:
                raise click.UsageError(
                    "The remote '%s' takes a token; 'pc remote add --replace --auth oidc' is for one with an identity "
                    "provider" % name
                )
            credential = credentials.Credential(credentials.usable(_token(remote, token_file)))
        else:
            raise click.UsageError(
                "The remote '%s' takes no login: its 'auth' is '%s'" % (name, remote.auth_type)
                if remote.address.scheme != "ssh"
                else "The remote '%s' is reached over SSH, which does its own authentication" % name
            )
        # Before it is kept: a login that does not work is one to be told of now.
        principal = whoami(remote, credential)
        # For the address it was got for, and for no other a file may say later.
        credentials.save(state_dir, remote, credential)
    except UnicodeDecodeError as e:
        raise click.BadParameter(stdio_encoding.not_utf8(e)) from e
    except RemoteError as e:
        raise click.ClickException(str(e)) from e
    click.echo("Logged in to the remote '%s' as %s" % (name, principal["id"]))


def _token(remote, token_file) -> str:
    if token_file is not None:
        with open(token_file, encoding="utf-8") as f:
            return f.read()
    if sys.stdin.isatty():
        return click.prompt("The token for %s" % remote.url, hide_input=True, err=True)
    return sys.stdin.read()


def _with_the_provider(remote, device_code: bool):
    import webbrowser

    from partcad_client import wakeup
    from partcad_client.remote import oidc
    from partcad_client.remote.tunnel import info

    def say(text: str) -> None:
        click.echo(text, err=True)

    async def login():
        whom = oidc.known(remote) or oidc.provider(remote, await info(remote))
        if device_code:
            return await oidc.with_a_code(whom, say)
        return await oidc.in_a_browser(whom, webbrowser.open, say)

    return wakeup.run(login())
