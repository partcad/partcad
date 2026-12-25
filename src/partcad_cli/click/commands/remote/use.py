#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_client.client import RemoteError

from . import workspace_root


@click.command(help="Have a remote serve this workspace from now on, or with --local this machine's own daemon")
@click.argument("name", type=str, required=False)
@click.option("--local", is_flag=True, help="Have this machine's daemon serve this workspace again")
@click.pass_obj
def cli(cli_ctx, name, local) -> None:
    from partcad_client.remote import edit

    if bool(name) == local:
        raise click.UsageError("Name a remote ('pc remote list'), or say '--local'")
    root = workspace_root(cli_ctx)
    try:
        left = edit.use(None if local else name, root)
    except RemoteError as e:
        raise click.ClickException(str(e)) from e
    if local:
        click.echo("%s is served by this machine%s" % (root, "" if left else ", as it was"))
    else:
        click.echo("%s is served by the remote '%s'" % (root, name))
