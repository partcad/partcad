#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from .. import config_option
from . import token_file


@click.command(help="Make a token called NAME, and print it: it is said once and kept nowhere")
@click.argument("name", type=str)
@click.option("--expires", type=str, default=None, metavar="TIME", help="How long it is good for: '90d', '12h', '30m'")
@config_option
def cli(name, expires, config_file) -> None:
    """Print the token alone on standard output, for a script to take, and what it is good for beside it."""
    from partcad_server.auth.token import TokenFileError, parse_lifetime

    try:
        lifetime = None if expires is None else parse_lifetime(expires)
    except ValueError as e:
        raise click.BadParameter(str(e), param_hint="'--expires'") from e
    tokens = token_file(config_file)
    try:
        token = tokens.add(name, lifetime)
    except TokenFileError as e:
        raise click.ClickException(str(e)) from e
    click.echo(token)
    click.echo(
        "Its holder is 'token:%s' to the server's 'roles'. %s holds only its hash." % (name, tokens.path), err=True
    )
