#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from .. import config_option
from . import configured


@click.command(help="Make a token called NAME, and print it: it is said once and kept nowhere")
@click.argument("name", type=str)
@click.option("--expires", type=str, default=None, metavar="TIME", help="How long it is good for: '90d', '12h', '30m'")
@config_option
def cli(name, expires, config_file) -> None:
    """Print the token alone on standard output, for a script to take, and what it is good for beside it."""
    from partcad_server.auth.token import DEFAULT_NAME, TokenFile, TokenFileError, parse_lifetime

    try:
        lifetime = None if expires is None else parse_lifetime(expires)
    except ValueError as e:
        raise click.BadParameter(str(e), param_hint="'--expires'") from e
    config = configured(config_file)
    tokens = TokenFile(config.token_file)
    try:
        token = tokens.add(name, lifetime)
    except TokenFileError as e:
        raise click.ClickException(str(e)) from e
    click.echo(token)
    click.echo(
        "Its holder is 'token:%s' to the server's 'roles'. %s holds only its hash." % (name, tokens.path), err=True
    )
    if config.roles is None and name != DEFAULT_NAME:
        click.echo(
            "The server's configuration has no 'roles', so this token holds none and sees no workspace: name "
            "'token:%s' under 'roles' (viewer, editor or administrator)" % name,
            err=True,
        )
