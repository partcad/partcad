#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from . import file_options, token_file


@click.command(help="Take back the token called NAME: its next request is refused")
@click.argument("name", type=str)
@file_options
def cli(name, config_file, file) -> None:
    from partcad_service_json_rpc.server.auth.token import TokenFileError

    tokens = token_file(config_file, file)
    try:
        removed = tokens.remove(name)
    except TokenFileError as e:
        raise click.ClickException(str(e)) from e
    if not removed:
        raise click.ClickException("There is no token called '%s' in %s" % (name, tokens.path))
    click.echo("The token '%s' is taken back" % name)
