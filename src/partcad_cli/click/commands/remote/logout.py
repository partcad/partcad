#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_client.client import RemoteError


@click.command(help="Forget what was logged in to a remote with")
@click.argument("name", type=str)
def cli(name) -> None:
    from partcad_client.remote import credentials
    from partcad_utils.workspace import resolved_state_dir

    try:
        forgotten = credentials.forget(resolved_state_dir(), name)
    except RemoteError as e:
        raise click.ClickException(str(e)) from e
    if forgotten:
        click.echo("Logged out of the remote '%s'. A token is good until its server takes it back" % name)
    else:
        click.echo("Nobody was logged in to the remote '%s'" % name)
