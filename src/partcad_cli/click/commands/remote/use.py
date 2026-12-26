#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import os

import rich_click as click

from partcad_client.client import RemoteError
from partcad_utils.pcignore import PACKAGE_FILE

from . import workspace_root


@click.command(help="Have a remote serve this workspace from now on, or with --local this machine's own daemon")
@click.argument("name", type=str, required=False)
@click.option("--local", is_flag=True, help="Have this machine's daemon serve this workspace again")
@click.option(
    "--workspace",
    type=str,
    default=None,
    help="Which of the server's workspaces this one is, by its name there. Default: the one the remote says",
)
@click.option(
    "--cache-only",
    is_flag=True,
    help="Have this machine build this workspace, and look in the server's cache first",
)
@click.option("--no-cache", is_flag=True, help="Leave the server's cache alone")
@click.option(
    "--cache-profile",
    type=str,
    default=None,
    help="The AWS profile this machine reads the server's cache as, where that is in S3",
)
@click.pass_obj
def cli(cli_ctx, name, local, workspace, cache_only, no_cache, cache_profile) -> None:
    """In the settings of the workspace, in the state directory: the user's other workspaces are as they were."""
    from partcad_client.client import follow_workspace
    from partcad_client.remote import cache, edit
    from partcad_client.remote.config import named
    from partcad_utils.workspace import resolved_state_dir

    if bool(name) == local:
        raise click.UsageError("Name a remote ('pc remote list'), or say '--local'")
    if local and workspace:
        raise click.UsageError("'--workspace' is one of a server's: name the remote")
    if (local or no_cache) and (cache_only or cache_profile) or (local and no_cache):
        raise click.UsageError(
            "'--cache-only' and '--cache-profile' are about the server's cache, which is not asked for"
        )
    if cache_only and workspace:
        raise click.UsageError(
            "With '--cache-only' this machine serves the workspace: '--workspace' is one of a server's"
        )
    root = workspace_root(cli_ctx)
    if not local and not os.path.isfile(os.path.join(root, PACKAGE_FILE)):
        # Every command in it would go to the server from then on, by a mistake nobody sees.
        raise click.UsageError(
            "%s is not a PartCAD workspace: there is no %s in it. 'pc --remote %s' runs one command there from anywhere"
            % (root, PACKAGE_FILE, name)
        )
    state_dir = resolved_state_dir()
    place = unasked = None
    try:
        if not local and not no_cache:
            remote = named(follow_workspace(getattr(cli_ctx, "path", None)), name)
            try:
                place = cache.of(remote, state_dir)
            except RemoteError as e:
                # The workspace is given to it all the same, as it was when nobody asked.
                if cache_only or cache_profile:
                    raise
                unasked = e
            if place is None and unasked is None and (cache_only or cache_profile):
                raise RemoteError("The server of the remote '%s' names no cache to read" % name)
        told = cache.settings(place, cache_profile) if place is not None else None
        path, written = edit.use(None if local or cache_only else name, root, state_dir, workspace, told)
    except RemoteError as e:
        raise click.ClickException(str(e)) from e
    if local:
        click.echo("%s is served by this machine" % root)
        click.echo("What 'pc remote use' says of a workspace is out of %s" % path)
        return
    which = " as its workspace '%s'" % workspace if workspace else ""
    if cache_only:
        click.echo("%s is served by this machine, which looks in the cache of the remote '%s' first" % (root, name))
    else:
        click.echo("%s is served by the remote '%s'%s" % (root, name, which))
    click.echo("%s says so (%s), and of this workspace alone" % (path, ", ".join(written)))
    if place is not None:
        click.echo(
            "What this machine builds for it is looked for in %s first, which is read and never written" % place.url
        )
        for line in cache.advice(place):
            click.echo(line)
    if unasked is not None:
        click.echo(
            "Warning: its server could not be asked for its cache, and none is set. Run this again once it can be: %s"
            % unasked,
            err=True,
        )
