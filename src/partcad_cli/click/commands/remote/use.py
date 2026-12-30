#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import os
import subprocess

import rich_click as click

from partcad_client.client import RemoteError
from partcad_utils.pcignore import PACKAGE_FILE

from . import workspace_root


@click.command(help="Have this workspace use a remote from now on, or with --local none")
@click.argument("name", type=str, required=False)
@click.option("--local", is_flag=True, help="Use no remote, whatever the repository says: this machine serves it")
@click.option(
    "--cache-only", is_flag=True, help="Have this machine go on serving the workspace, and read the remote's cache"
)
@click.option("--no-cache", is_flag=True, help="Have the remote serve the workspace, and leave its cache alone here")
@click.option(
    "--save",
    is_flag=True,
    help="Say it in the repository, in its '.partcad/config.yaml', for everybody who checks it out",
)
@click.pass_obj
def cli(cli_ctx, name, local, cache_only, no_cache, save) -> None:
    """Once for a checkout: its settings say so from then on, and the user's other workspaces are as they were.

    With '--save', once for a repository. What the server keeps its cache in comes with it,
    to be read and never written.
    """
    from partcad_client.remote import cache, edit
    from partcad_client.remote.config import named, selected
    from partcad_utils.workspace import resolved_state_dir

    if bool(name) == local:
        raise click.UsageError("Name a remote ('pc remote list'), or say '--local'")
    if local and (cache_only or no_cache):
        raise click.UsageError("'--cache-only' and '--no-cache' are of a remote: name it")
    if cache_only and no_cache:
        raise click.UsageError("'--cache-only' with '--no-cache' uses nothing of the remote: that is '--local'")
    root = workspace_root(cli_ctx)
    if (save or not local) and not os.path.isfile(os.path.join(root, PACKAGE_FILE)):
        # Every command in it would go to the server from then on, by a mistake nobody sees.
        raise click.UsageError(
            "%s is not a PartCAD workspace: there is no %s in it%s"
            % (
                root,
                PACKAGE_FILE,
                "" if local else ". 'pc --remote %s' runs one command there from anywhere" % name,
            )
        )
    state_dir = resolved_state_dir()
    place = unasked = None
    try:
        if not local:
            remote = named(edit.following(root, state_dir), name)
            try:
                place = cache.of(remote, state_dir)
            except RemoteError as e:
                # The workspace is given to it all the same, as it was when nobody asked.
                unasked = e
        used = edit.use(None if local else name, root, state_dir, unasked is None, place, cache_only, no_cache, save)
        # What applies now, whichever file has the last word.
        now = edit.following(root, state_dir)
        serves = selected(now)
    except RemoteError as e:
        raise click.ClickException(str(e)) from e
    click.echo(
        "%s is served by %s" % (root, "this machine" if serves is None else "the remote '%s'" % serves.name)
        + (", and reads the cache of the remote '%s'" % name if cache_only and place is not None else "")
    )
    if used.written:
        of = "" if save else ", and of this checkout alone"
        click.echo("%s says so (%s)%s" % (used.path, ", ".join(used.written), of))
    else:
        click.echo("What it said of a remote is out of %s" % used.path)
    if save:
        _of_the_commit(root, used)
    if place is not None and not no_cache:
        click.echo(
            "What this machine builds for it is looked for in %s first, which is read and never written" % place.url
        )
        for line in cache.advice(place):
            click.echo(line)
    if unasked is not None:
        click.echo(
            "Warning: its server could not be asked for its cache, and nothing was said of one. Run this again once "
            "it can be: %s" % unasked,
            err=True,
        )


def _of_the_commit(root, used) -> None:
    if not os.path.exists(used.path):
        click.echo("Nothing is left in it, and it is gone: commit that, for whoever checks this repository out")
        return
    click.echo("Commit %s, and whoever checks this repository out uses it too" % os.path.relpath(used.path, root))
    if _is_ignored(root, used.path):
        click.echo(
            "Warning: this repository's own rules have git ignore it. 'git add -f' adds it all the same, and "
            "'.partcad/*' with '!.partcad/config.yaml' under it, in place of '.partcad', ignores the rest alone",
            err=True,
        )


def _is_ignored(root, path) -> bool:
    try:
        asked = subprocess.run(
            ["git", "check-ignore", "-q", "--", path],
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        # No git here, and so no rules of its to say.
        return False
    return asked.returncode == 0
