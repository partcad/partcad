#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc server workspace` -- the workspaces of a running server: which there are, and moving a clone to its ref.

Asked of the server itself, which is the one that knows: this machine's, through
its unix socket, or with `--remote <name>` the one that remote is.
"""

import os
from urllib.parse import quote

import rich_click as click

from partcad_client.client import RemoteError

from .. import ServerCommands


class WorkspaceCommands(ServerCommands):
    COMMANDS_FOLDER_PATH = os.path.join(ServerCommands.COMMANDS_FOLDER_PATH, "workspace")
    COMMANDS_PACKAGE_NAME = ServerCommands.COMMANDS_PACKAGE_NAME + ".workspace"


def _this_server(config_file):
    """This machine's server as something to connect to, or the usage error saying why it cannot be."""
    from partcad_client.remote.config import parse
    from partcad_server.__main__ import configuration
    from partcad_server.config import PEER, ConfigError

    try:
        config = configuration(config_file, None)
    except ConfigError as e:
        raise click.UsageError(str(e)) from e
    for listener in config.listen:
        if listener.path is not None and PEER in listener.auth:
            return parse("server", {"url": "unix://" + quote(listener.path)})
    raise click.UsageError(
        "This machine's server listens on no unix socket for the users of the machine, which is how it is asked: give it "
        "a listener with 'auth: [peer]', or name a remote it is ('pc --remote <name> server workspace ...')"
    )


def ask(config_file, method: str, params: dict):
    """What the server answers one of its own methods: the one `--remote` names, else this machine's."""
    from partcad_client.remote.config import LOCAL, named
    from partcad_client.remote.status import ask as ask_server
    from partcad_utils.user_config import user_config
    from partcad_utils.workspace import resolved_state_dir

    try:
        # Only where it is said, and not because this directory is served by a
        # remote: these commands change a server, and which one is not to be guessed.
        chosen = user_config.remote if user_config.remote != LOCAL else None
        remote = named(user_config, chosen) if chosen else _this_server(config_file)
        if remote.address.scheme == "ssh":
            raise click.UsageError("The remote '%s' is reached over SSH, where there is no server to ask" % remote.name)
        return ask_server(remote, resolved_state_dir(), method, params)
    except RemoteError as e:
        raise click.ClickException(str(e)) from e


def standing(entry: dict) -> str:
    """Where a clone is against its ref, in a few words."""
    said = []
    if entry.get("commit"):
        said.append("at %s%s" % (entry["commit"][:12], " (%s)" % entry["ref"] if entry.get("ref") else ""))
    if entry.get("behind"):
        said.append("%d behind" % entry["behind"])
    if entry.get("ahead"):
        said.append("%d of its own" % entry["ahead"])
    if entry.get("changes"):
        said.append("%d file(s) changed" % entry["changes"])
    if entry.get("stale"):
        said.append("the last fetch failed")
    return ", ".join(said)


@click.command(cls=WorkspaceCommands, help="Manage the workspaces of a running PartCAD server")
def cli() -> None:
    pass
