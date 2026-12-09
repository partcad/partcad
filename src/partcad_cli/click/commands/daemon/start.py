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
from partcad_utils.workspace import EndpointError


@click.command(help="Start the PartCAD daemon for this workspace (if needed) and print its endpoint")
def cli() -> None:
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
    # say why there is none.
    try:
        click.echo(client.start_daemon(replace_different=True))
    except EndpointError as e:
        raise click.ClickException("No PartCAD daemon can be started: %s" % e)
