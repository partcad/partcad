#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import datetime
import time

import rich_click as click

from . import file_options, token_file


@click.command(help="List the tokens: their names and when they expire, never the tokens themselves")
@file_options
def cli(config_file, file) -> None:
    from partcad_service_json_rpc.server.auth.token import TokenFileError

    tokens = token_file(config_file, file)
    try:
        entries = tokens.entries().values()
    except TokenFileError as e:
        raise click.ClickException(str(e)) from e
    for entry in entries:
        until = "does not expire"
        if entry.expires is not None:
            date = datetime.datetime.fromtimestamp(entry.expires, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            until = ("expired %s" if entry.expires <= time.time() else "until %s") % date
        click.echo("%s\t%s\t%s" % (entry.name, entry.id, until))
