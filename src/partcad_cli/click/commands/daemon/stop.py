#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_client import client, daemon


@click.command(
    help=(
        "Stop the PartCAD daemon serving this workspace, or with --all every one of yours in the internal state "
        "directory that applies"
    )
)
@click.option(
    "--all",
    "stop_all",
    is_flag=True,
    help=(
        "Stop every workspace's PartCAD daemon of this user in the internal state directory that applies, and "
        "those of releases that kept them in ~/.partcad/workspaces, and wait for each to exit. Daemons started "
        "under another state directory are stopped with 'pc --internal-state-dir <dir> daemon stop --all'"
    ),
)
def cli(stop_all: bool) -> None:
    if stop_all:
        _stop_all()
        return
    # In a workspace a remote serves, what runs on this machine is a forwarder, and
    # that is what is stopped: nothing on the server is, and the server is not asked.
    try:
        remote = client.selected_remote()
    except client.RemoteError as e:
        raise click.ClickException(str(e)) from e
    if remote is not None:
        endpoint = daemon.forwarder_endpoint(remote.name, client.workspace_root(), daemon.resolved_state_dir())
        if daemon.stop_forwarder(endpoint):
            click.echo("Stopped the connection to the remote '%s'; its server goes on running" % remote.name)
        else:
            click.echo("No connection to the remote '%s' was running for this workspace" % remote.name)
        return
    # `stop_daemon` knows both transports -- the AF_UNIX socket and the Windows
    # named pipe -- so there is nothing to decide here. It answered Windows with
    # "nothing to stop" while `pc daemon start` was starting one.
    if daemon.stop_daemon():
        click.echo("PartCAD daemon stopped")
    else:
        click.echo("No PartCAD daemon was running for this workspace")


def _stop_all() -> None:
    """What an uninstaller runs before it removes the files a daemon runs from.

    A daemon is started per workspace and outlives whatever started it -- the
    editor, a `pc` command -- so removing an installation can find one or more
    of them still executing out of it. On Windows that makes the removal fail:
    an executable that is running cannot be deleted. This is `pc upgrade`'s way
    of stopping them (see `partcad_client.daemon.stop_all_daemons`), asked for
    by name: each daemon is told to stop and then waited for, which a kill
    would not do.

    "Every one" is every one of this user's in the state directory that applies
    -- the uninstallers run this from the installation they remove, so it is the
    configured default -- plus any an older release left in
    `~/.partcad/workspaces` (`partcad_client.daemon`).

    Exits non-zero when a daemon did not go, so that the caller knows to deal
    with it before deleting anything.
    """
    running = daemon.live_daemon_dirs(include_legacy=True)
    if not running and daemon.live_forwarders():
        daemon.stop_all_daemons()
        click.echo("Stopped the connections to remotes; no PartCAD daemon was running")
        return
    if not running:
        click.echo("No PartCAD daemon was running in %s" % daemon.resolved_state_dir())
        return
    # Counted against what was running here, not just counted: the helper looks
    # again before it stops anything, and a daemon that started in between and
    # stopped must not make up for one from this list that did not.
    stopped = set(running).intersection(daemon.stop_all_daemons())
    click.echo("Stopped %d of %d PartCAD daemon(s)" % (len(stopped), len(running)))
    if len(stopped) < len(running):
        raise click.ClickException("%d PartCAD daemon(s) did not stop" % (len(running) - len(stopped)))
