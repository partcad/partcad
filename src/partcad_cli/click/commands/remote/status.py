#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_client.client import RemoteError, follow_workspace, selected_remote

from . import workspace_root


@click.command(help="Ask a remote who you are to it, what it runs and which workspaces it has for you")
@click.argument("name", type=str, required=False)
@click.pass_obj
def cli(cli_ctx, name) -> None:
    from partcad_client.remote.config import named
    from partcad_client.remote.status import report
    from partcad_utils import cache_place
    from partcad_utils.workspace import resolved_state_dir

    user_config = follow_workspace(getattr(cli_ctx, "path", None))
    try:
        reads = cache_place.place(user_config)
    except ValueError:
        # Not read, then, which every build says.
        reads = None
    settings = user_config.workspace_settings()
    its_own = settings is not None and bool(settings.values.get("cacheBucket"))
    try:
        remote = named(user_config, name) if name else selected_remote(getattr(cli_ctx, "path", None))
        if remote is None:
            click.echo("This workspace is served by this machine; 'pc remote status <name>' asks a remote")
            return
        serves = None if name else workspace_root(cli_ctx)
        said, warnings = report(remote, resolved_state_dir(), serves, (reads, its_own))
    except RemoteError as e:
        raise click.ClickException(str(e)) from e
    for line in said:
        click.echo(line)
    for warning in warnings:
        click.echo("Warning: " + warning, err=True)
