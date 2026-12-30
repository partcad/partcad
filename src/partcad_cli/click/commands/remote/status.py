#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_client.client import RemoteError, follow_workspace

from . import workspace_root


@click.command(help="Ask a remote who you are to it, what it runs and which workspaces it has for you")
@click.argument("name", type=str, required=False)
@click.pass_obj
def cli(cli_ctx, name) -> None:
    from partcad_client.remote.config import LOCAL, named
    from partcad_client.remote.status import report
    from partcad_utils.workspace import resolved_state_dir

    user_config = follow_workspace(getattr(cli_ctx, "path", None))
    asked = name or (user_config.remote if user_config.remote != LOCAL else None)
    try:
        if not asked:
            click.echo("This workspace is served by this machine; 'pc remote status <name>' asks a remote")
            return
        remote = named(user_config, asked)
        said, warnings = report(
            remote, resolved_state_dir(), None if name else _use(user_config, workspace_root(cli_ctx))
        )
    except RemoteError as e:
        raise click.ClickException(str(e)) from e
    for line in said:
        click.echo(line)
    for warning in warnings:
        click.echo("Warning: " + warning, err=True)


def _use(user_config, root):
    """How the workspace uses the remote it uses, and which file says so."""
    from partcad_client.remote.config import selected
    from partcad_client.remote.status import Use
    from partcad_utils import cache_place

    says = None
    if not user_config.is_remote_named():
        files = user_config.workspace_settings()
        path = {
            "checkout": files.checkout.path,
            "repository": files.repository.path,
            "user": user_config.get_config_path(),
        }.get(user_config.whose("remote"))
        whose = {"checkout": "this checkout's", "repository": "the repository's", "user": "your own"}
        says = "%s %s" % (whose[user_config.whose("remote")], path)
    try:
        reads = cache_place.place(user_config)
    except ValueError:
        # Not read, then, which every build says.
        reads = None
    return Use(root, says, selected(user_config) is None, cache_place.told(user_config), reads)
