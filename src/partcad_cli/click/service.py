#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Run a CLI command through the PartCAD daemon.

This is the seam the CLI migration turns on: a command's body calls
:func:`run` with a JSON-RPC method + params instead of importing ``partcad`` and
doing the work in-process. ``run`` ensures the workspace daemon, brackets the
call in a client-side telemetry span (reported directly by the CLI now that
``partcad_utils.telemetry`` is cheaply importable — no telemetry crosses the RPC
boundary, only a summary of the settings, so that a daemon reporting with other
ones can say so), streams the operation's forwarded log events into the shared local
renderer, and returns the result.
"""

import logging
import os
import typing
from pathlib import Path
from typing import Optional

import rich_click as click

import partcad_utils.logging_remote_client as _remote_client
import partcad_utils.telemetry as _telemetry
from partcad_client import client as _client
from partcad_utils import server_protocol
from partcad_utils.user_config import user_config as _user_config

if typing.TYPE_CHECKING:
    from .cli_context import CliContext

# Deliberate emitter.info()/warn()/error() notifications carry a bare string;
# render them as log lines through the same client-side renderer as the streamed
# `log` events (which carry a structured dict).
_LEVELS = {"info": logging.INFO, "warn": logging.WARNING, "error": logging.ERROR}


def _on_event(method, params) -> None:
    """Render a server-to-client notification through the shared logging setup."""
    if method == "log":
        _remote_client.handle(params or {})
    elif method in _LEVELS:
        message = params if isinstance(params, str) else str(params)
        _remote_client.handle({"kind": "log", "levelno": _LEVELS[method], "message": message})


# PartCAD-specific error codes (mirror operations.INVALID_CONFIG/USAGE_ERROR),
# rendered like the legacy in-process CLI did.
_INVALID_CONFIG = -32001
_USAGE_ERROR = -32002
# JSON-RPC's own: the daemon serves no such method - one from before it was added.
_METHOD_NOT_FOUND = -32601
# A server's: who is asking may not ask this of it.
_FORBIDDEN = server_protocol.FORBIDDEN


# The methods about files the user named on this machine, and about no package.
_OWN_FILES = "adhoc."


class Refusal(click.UsageError):
    """A usage error the daemon answered with data: what a command can ask the user about, and ask again.

    Still a 'click.UsageError', so a command that does not look at it exits as
    for any other refusal; 'pc ops rev new' reads 'data["code"]' to say what it
    needs agreed to.
    """

    def __init__(self, message: str, data):
        super().__init__(message)
        self.data = data


def run(
    cli_ctx: "CliContext",
    method: str,
    params: Optional[dict] = None,
    span_name: Optional[str] = None,
    needs_context: bool = False,
    older: Optional[str] = None,
    on_event=None,
    closing=None,
    instead=None,
):
    """Execute ``method`` on the daemon, wrapped in a client-side telemetry span.

    When ``needs_context`` is set, a context is created (or reused) on the daemon
    for this workspace's URL and its id is passed to the operation. Returns the
    operation result. Raises ``click.ClickException`` (so the CLI exits non-zero
    with a clean message) if the daemon reports an error.

    ``older`` is the method a daemon from before ``method`` serves the same
    request as - ``render.objects`` for ``design.export`` - asked instead when
    the daemon answers that it has no ``method``: a warm daemon outlives an
    upgrade of the client that started it.

    ``on_event`` is told of every notification of the request too, after the
    log has been: what a command that reads more of them than the log - a
    video written as it grows - hooks in with. ``closing`` is what the client
    waits for after a first Ctrl-C (``partcad_client.client.Client.call``).

    ``instead`` is what is asked where a *server* refuses the request for who asks
    it (``brought.Brought``): files that may not be written there are brought here.
    """
    # A package named with '-p' is what the command is about, and whether a remote
    # serves *it* is what decides where the command runs.
    where: dict = {}
    if getattr(cli_ctx, "path", None):
        where["workspace"] = cli_ctx.path
    if method.startswith(_OWN_FILES):
        where["own_files"] = True
    try:
        conn = _client.connect(**where)
    except _client.RemoteError as e:
        raise click.ClickException(str(e)) from e
    # What this command logs at is its own choice, whoever started the daemon (review G4).
    tell_level = getattr(conn, "tell_level", None)
    if tell_level is not None:
        tell_level()
    # And which editor window it is in, for what it shows to go there (#1150).
    tell_viewer_port = getattr(conn, "tell_viewer_port", None)
    if tell_viewer_port is not None:
        tell_viewer_port()

    def observe(event_method, event_params):
        _on_event(event_method, event_params)
        if on_event is not None:
            on_event(event_method, event_params)

    try:
        with _telemetry.start_as_current_span(span_name or method, attributes={"action": "cli " + method}):
            call_params = dict(params or {})
            if needs_context:
                # -p/--path (a partcad.yaml or directory), else the current dir,
                # as a file:// URL. The daemon persists the context and returns
                # its id, which context-aware operations carry. Path.as_uri()
                # produces a well-formed URL on every platform (Windows drive
                # letters and spaces included) -- "file://" + a raw path does not.
                path = getattr(cli_ctx, "path", None) or os.getcwd()
                url = Path(path).resolve().as_uri()
                # This invocation's resolved user configuration travels with the
                # request, and the daemon builds the context from it rather than
                # from its own. The daemon is warm and shared per workspace, so
                # its own configuration is whatever the environment held when
                # something first started it -- not what this command was
                # invoked with. Anything resolved here ('--devel-index',
                # '--force-update', '--offline', the 'PC_*' environment, the
                # config file) would otherwise be ignored the moment a daemon
                # was already running.
                #
                # Telemetry is the exception: a daemon sets it up once, when it
                # starts, and a request cannot change it. Its summary is sent so
                # that a daemon started with other settings warns, and says how
                # to get one started with these ('_check_telemetry').
                result = conn.call(
                    "context.create",
                    {
                        "url": url,
                        "userConfig": _user_config.to_dict(),
                        "telemetry": _user_config.telemetry_config.summary(),
                    },
                    on_event=_on_event,
                )
                call_params["context"] = result.get("context")
            waits = {} if closing is None else {"closing": closing}
            try:
                answer = conn.call(method, call_params, on_event=observe, **waits)
                # A server's connection says whose it is.
                remote = getattr(conn, "remote", None)
                if instead is not None and remote is not None:
                    instead.written_there(remote.name)
                return answer
            except _client.DaemonError as e:
                if instead is not None and getattr(e, "code", None) == _FORBIDDEN:
                    asked, said = instead.request(method, call_params, str(e))
                    return instead.take(conn.call(asked, said, on_event=observe, **waits))
                if older is None or getattr(e, "code", None) != _METHOD_NOT_FOUND:
                    raise
                return conn.call(older, call_params, on_event=observe, **waits)
    except (_client.DaemonStalled, _client.DaemonGone) as e:
        # The command is over either way; this only decides how it reads. A
        # ClickException exits 1 with one line, where the traceback a bare
        # RuntimeError produces would bury the report the client has already
        # written to the log -- and would suggest a fault in the CLI rather than
        # in the service it was waiting for.
        raise click.ClickException(str(e))
    except _client.DaemonError as e:
        code = getattr(e, "code", None)
        if code == _INVALID_CONFIG:
            # Match the legacy get_partcad_context behavior.
            raise click.ClickException("Invalid configuration file")
        if code == _USAGE_ERROR:
            # Match commands that raised click.UsageError (exit code 2).
            if getattr(e, "data", None):
                raise Refusal(str(e), e.data)
            raise click.UsageError(str(e))
        raise click.ClickException(str(e))
    finally:
        conn.close()
