#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_client import client, daemon
from partcad_utils.server_protocol import RESTART_METHOD
from partcad_utils.workspace import EndpointError, resolved_state_dir


@click.command(
    help=(
        "Restart the PartCAD daemon serving this workspace, or the server where a remote serves it. What it is doing is "
        "finished first. A server restarts for everybody on it, and is asked to by its administrators alone"
    )
)
def cli() -> None:
    try:
        remote = client.selected_remote()
        if remote is not None:
            _restart_server(remote)
            return
        had = daemon.restart_daemon()
        # Beside the one that is finishing, which nobody new reaches.
        client.start_daemon(replace_different=True)
    except (EndpointError, client.RemoteError) as e:
        raise click.ClickException(str(e)) from e
    click.echo(
        "PartCAD daemon restarted" if had else "No PartCAD daemon was running for this workspace: one was started"
    )


def _restart_server(remote) -> None:
    from partcad_client.remote.status import ask

    if remote.address.scheme == "ssh":
        raise click.ClickException(
            "The remote '%s' is reached over SSH, where the service runs for each command alone: nothing is there to restart"
            % remote.name
        )
    said = ask(remote, resolved_state_dir(), RESTART_METHOD, {})
    click.echo(
        "The server of the remote '%s' restarts (%s): what it is serving has %g s to finish, and its clients are told to "
        "ask another server or this one once it is back" % (remote.name, said["node"], said["seconds"])
    )
