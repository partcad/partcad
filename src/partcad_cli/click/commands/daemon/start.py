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

With `--json` it answers what such a client needs besides, for the same reason: the
configuration of the workspace, which is resolved from the user's file, two of the
workspace's, the environment and this command line (`partcad_utils.workspace_config`).
A daemon reads none of the workspace's, so a client sends it as its session begins, as
`pc` does; which file outranks which is written in one language.
"""

import json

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
@click.option(
    "--only-config",
    is_flag=True,
    hidden=True,
    help="Start nothing: with --json, for a client that runs a service of its own",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Print an object: the endpoint, the configuration to begin a session with ('userConfig', which can have "
    "credentials in it), the files of the workspace it is from, and what to tell the user",
)
def cli(only_remote, only_config, as_json) -> None:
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
    say = _object if as_json else _endpoint
    if only_config:
        client.follow_workspace()
        say(None)
        return
    try:
        remote = client.selected_remote()
        if remote is not None:
            from partcad_client.remote import forwarder

            try:
                say(forwarder.start(remote, client.workspace_root(), resolved_state_dir()))
            except EndpointError as e:
                # Not 'NoDaemonHere': what a client does about that is run a service of
                # its own on this machine, which would answer from other files.
                raise click.ClickException("The remote '%s' cannot be served here: %s" % (remote.name, e)) from e
            return
        if only_remote:
            # The FreeCAD addon's question. It starts its daemon itself, with the
            # launcher, and so never restarts one the editor started another way.
            say(None)
            return
        endpoint = client.start_daemon(replace_different=True)
        client.verify_endpoint(endpoint)
        say(endpoint)
    except EndpointError as e:
        # Whoever runs a service of its own instead begins its session the same way.
        say(None)
        raise NoDaemonHere("No PartCAD daemon can be started: %s" % e)
    except client.RemoteError as e:
        said = client.repository_notice()
        raise click.ClickException("%s%s" % (said + ". " if said is not None else "", e)) from e


def _endpoint(endpoint) -> None:
    if endpoint is not None:
        click.echo(endpoint)
        said = client.repository_notice()
        if said is not None:
            # Not where the endpoint is read from.
            click.echo("Warning: " + said, err=True)


def _object(endpoint) -> None:
    from partcad_utils.user_config import user_config

    files = user_config.workspace_settings()
    said = {
        "endpoint": endpoint,
        "userConfig": user_config.to_dict(),
        # What changes the answer: a client that stays asks again once one of these does.
        "files": [files.repository.path, files.checkout.path] if files is not None else [],
        "notice": client.repository_notice(),
    }
    click.echo(json.dumps(said, default=str))
