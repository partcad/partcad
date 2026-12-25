#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc daemon start` -- ensure this workspace's daemon and print its endpoint.

Also the VS Code extension's way in. The extension does not derive socket paths
or probe liveness itself: it runs this command, reads the endpoint from stdout,
and connects. One implementation of "where is the daemon", in
`partcad_client`, rather than one per language.
"""

import rich_click as click

from partcad_client import client
from partcad_utils.workspace import ENDPOINT_EXIT_STATUS, EndpointError, resolved_state_dir


class NoDaemonHere(click.ClickException):
    """No daemon can serve from this internal state directory.

    Exits with the status the launcher uses for the same answer, so that a
    caller can tell it from a daemon that failed: the editor extension runs a
    service of its own over stdio on this one, and reports any other.
    """

    exit_code = ENDPOINT_EXIT_STATUS


@click.command(help="Start the PartCAD daemon for this workspace (if needed) and print its endpoint")
@click.option(
    "--only-remote",
    is_flag=True,
    hidden=True,
    help="Print the endpoint of the remote serving this workspace, and nothing where none does",
)
def cli(only_remote) -> None:
    # Every platform, including Windows: the daemon is an AF_UNIX socket on
    # POSIX and a named pipe there (`partcad_service_json_rpc.daemon`
    # implements both), and the endpoint is printed the same way either way.
    # This used to answer Windows with a sentence saying there was no daemon --
    # on stdout, with a zero exit status, which is where the endpoint goes. The
    # editor extension connected to the sentence.
    #
    # `replace_different`: this command is asked for a daemon started a
    # particular way -- the extension's settings arrive as these globals and
    # nowhere else -- so one already running some other way is restarted
    # rather than handed back with the flags dropped.
    #
    # The flags are `client.daemon_args()`, the same ones every other way a
    # client starts a service uses -- the internal state directory among them.
    # One no daemon can serve from is an error here, not a fallback: this
    # command was asked for a daemon, and the caller (the extension) has to
    # say why there is none -- and, by the exit status, that it is this.
    #
    # And the endpoint is checked to be this user's daemon before it is handed
    # on (`client.verify_endpoint`), since the extension cannot ask that itself.
    #
    # In a workspace a remote serves ('pc remote use', '--remote') there is no daemon
    # to start: what is printed is the endpoint of a forwarder, this machine's end of
    # the server, which speaks to whoever connects as the daemon does. So the
    # extension works against a server without knowing of one, and a server that
    # cannot be used is an error here, not a daemon instead.
    try:
        remote = client.selected_remote()
        if remote is not None:
            from partcad_client.remote import forwarder

            try:
                click.echo(forwarder.start(remote, client.workspace_root(), resolved_state_dir()))
            except EndpointError as e:
                # Not 'NoDaemonHere': what a client does about that is run a service of
                # its own on this machine, which would answer from other files.
                raise click.ClickException("The remote '%s' cannot be served here: %s" % (remote.name, e)) from e
            return
        if only_remote:
            # The FreeCAD addon's question. It starts its daemon itself, with the
            # launcher, and so never restarts one the editor started another way.
            return
        endpoint = client.start_daemon(replace_different=True)
        client.verify_endpoint(endpoint)
        click.echo(endpoint)
    except EndpointError as e:
        raise NoDaemonHere("No PartCAD daemon can be started: %s" % e)
    except client.RemoteError as e:
        raise click.ClickException(str(e)) from e
