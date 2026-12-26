#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_client.client import RemoteError

from . import workspace_root


@click.command(help="List the remotes, and which of them serves this workspace")
@click.pass_obj
def cli(cli_ctx) -> None:
    from partcad_client.client import selected_remote
    from partcad_client.remote.config import load_remotes, parse
    from partcad_utils.user_config import user_config

    try:
        remotes = load_remotes(user_config)
    except RemoteError as e:
        raise click.ClickException(str(e)) from e
    if not remotes:
        click.echo("There are no remotes; 'pc remote add <name> <url>' makes one")
        return
    try:
        selected = selected_remote(getattr(cli_ctx, "path", None))
        serving = selected.name if selected is not None else None
    except RemoteError:
        # Said below, in the line of whichever is wrong.
        serving = None
    for name, entry in remotes.items():
        try:
            remote = parse(name, entry)
        except RemoteError as e:
            click.echo("%s\t%s" % (name, e))
            continue
        workspace = "" if remote.workspace is None else "\t" + remote.workspace
        click.echo("%s\t%s%s" % (remote.name, remote.url, workspace))
        if name == serving:
            click.echo("  serves %s" % workspace_root(cli_ctx))
