#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from .. import configured
from . import file_options, token_file


@click.command(help="Make a token called NAME, and print it: it is said once and kept nowhere")
@click.argument("name", type=str)
@click.option("--expires", type=str, default=None, metavar="TIME", help="How long it is good for: '90d', '12h', '30m'")
@file_options
def cli(name, expires, config_file, file) -> None:
    """Print the token alone on standard output, for a script to take, and what it is good for beside it."""
    from partcad_service_json_rpc.server.auth.token import DEFAULT_NAME, TokenFileError, parse_lifetime

    try:
        lifetime = None if expires is None else parse_lifetime(expires)
    except ValueError as e:
        raise click.BadParameter(str(e), param_hint="'--expires'") from e
    tokens = token_file(config_file, file)
    try:
        token = tokens.add(name, lifetime)
    except TokenFileError as e:
        raise click.ClickException(str(e)) from e
    click.echo(token)
    click.echo(
        "Its holder is 'token:%s' to the server's 'roles'. %s holds only its hash." % (name, tokens.path), err=True
    )
    # A file made away from the server says nothing of what is configured there.
    if name != DEFAULT_NAME and file is None and configured(config_file).roles is None:
        click.echo(
            "The server's configuration has no 'roles', so this token holds none and sees no workspace: name "
            "'token:%s' under 'roles' (viewer, editor or administrator)" % name,
            err=True,
        )
