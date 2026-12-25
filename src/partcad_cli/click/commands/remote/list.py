#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_client.client import RemoteError


@click.command(help="List the remotes, and the workspaces of this machine each serves")
def cli() -> None:
    from partcad_client.remote.config import load_remotes, parse
    from partcad_utils.user_config import user_config

    try:
        remotes = load_remotes(user_config)
    except RemoteError as e:
        raise click.ClickException(str(e)) from e
    if not remotes:
        click.echo("There are no remotes; 'pc remote add <name> <url>' makes one")
        return
    for name, entry in remotes.items():
        try:
            remote = parse(name, entry)
        except RemoteError as e:
            click.echo("%s\t%s" % (name, e))
            continue
        workspace = "" if remote.workspace is None else "\t" + remote.workspace
        click.echo("%s\t%s%s" % (remote.name, remote.url, workspace))
        for root in remote.roots:
            click.echo("  serves %s" % root)
