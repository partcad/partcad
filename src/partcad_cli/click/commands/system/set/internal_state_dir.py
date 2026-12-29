#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc system set internal-state-dir` -- the default state directory of every client of this user.

Written to the configuration file, which every PartCAD client reads -- `pc`,
`pc mcp`, the editor extension, the FreeCAD addon -- where nothing more specific
says otherwise (see `partcad_utils.state_dir`). The installers that offer a
choice of directory end by running this.

It moves no cache. A sandbox has its own absolute path built into it, so a
moved one is a broken one; the new directory starts without them and fills as it
is used. What it does carry over is the Build vs Buy choices
(`partcad_utils.shops`): a few small files that are decisions a person made,
not something PartCAD can make again -- copied, where the new directory has
none of its own, and left in the old one too.
"""

import os
import shlex
import shutil

import rich_click as click

from partcad_client import daemon
from partcad_utils import shops, state_dir
from partcad_utils.user_config import absolute_state_dir
from partcad_utils.workspace import endpoint_problem


@click.command(help="Set the default internal state directory, where PartCAD keeps caches, sandboxes and daemons")
@click.argument("directory", required=False, metavar="DIR")
@click.option("--default", "to_default", is_flag=True, help="Remove the setting: back to ~/.partcad")
def cli(directory: str, to_default: bool) -> None:
    if bool(directory) == to_default:
        raise click.UsageError("Give either a directory or --default")

    old = state_dir.configured() or state_dir.default()
    if to_default:
        new = state_dir.default()
    else:
        new = absolute_state_dir(directory)
        try:
            os.makedirs(new, exist_ok=True)
        except OSError as e:
            raise click.ClickException("Cannot create %s: %s" % (new, e))
        if not os.access(new, os.W_OK | os.X_OK):
            raise click.ClickException("%s is not writable by this user" % new)

    problem = endpoint_problem(new)
    if problem:
        click.echo(
            "Warning: %s. Until then, commands run without a daemon: correctly, but with nothing kept warm "
            "between them." % problem,
            err=True,
        )
    free = state_dir.free_bytes(new)
    if free is not None and state_dir.low_on_space(free):
        click.echo(
            "Warning: %s has %.1f GB free; PartCAD needs at least %d GB for its sandboxes and caches."
            % (new, free / 1e9, state_dir.MIN_FREE_GB),
            err=True,
        )

    if os.path.normcase(old) != os.path.normcase(new):
        # Before the file changes: every daemon restarts when it does
        # ('config_restart'), and these would restart in the directory being
        # left -- nothing finds them there any more.
        daemon.stop_all_daemons(state_dir=old, include_legacy=False)

    path = state_dir.set_default(None if to_default else new)
    click.echo("The internal state directory is now %s (was %s), in %s." % (new, old, path))
    if free is not None:
        click.echo("%.1f GB are free there." % (free / 1e9))
    if os.path.normcase(old) != os.path.normcase(new):
        _carry_shops(old, new)
        click.echo(
            "No cache was moved: sandboxes are built again and dependencies fetched again as they are next used. "
            "%s was left as it is; 'pc --internal-state-dir %s system reset' empties it." % (old, shlex.quote(old))
        )
    if os.environ.get(state_dir.ENV):
        click.echo(
            "Note: %s is set in this environment, to %s, and wins over this setting wherever it is set."
            % (state_dir.ENV, os.environ[state_dir.ENV])
        )


def _carry_shops(old: str, new: str) -> None:
    """Copy the shops -- the Build vs Buy choices and the tools -- into ``new``, unless it has shops of its own."""
    source = shops.shops_root(old)
    target = shops.shops_root(new)
    if not os.path.isdir(source):
        return
    if os.path.exists(target):
        click.echo("The shops in %s were kept; those in %s were not copied over them." % (target, source))
        return
    try:
        shutil.copytree(source, target)
    except OSError as e:
        click.echo(
            "Warning: the shops (Build vs Buy choices and tools) could not be copied to %s: %s" % (target, e), err=True
        )
        return
    click.echo("The shops (Build vs Buy choices and tools) were copied to %s." % target)
