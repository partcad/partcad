#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_client.client import RemoteError


@click.command(help="Forget a remote, and what was logged in to it with")
@click.argument("name", type=str)
def cli(name) -> None:
    from partcad_client.remote import credentials, edit
    from partcad_utils.workspace import resolved_state_dir

    try:
        edit.remove(name)
    except RemoteError as e:
        raise click.ClickException(str(e)) from e
    credentials.forget(resolved_state_dir(), name)
    click.echo("The remote '%s' is forgotten; its server is as it was" % name)
