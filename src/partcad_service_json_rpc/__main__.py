#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The ``partcad-json-rpc`` executable.

Serves PartCAD over JSON-RPC 2.0. By default it runs the per-workspace **socket
daemon**: it prints the socket path to stdout and, if none is running, starts a
detached daemon serving a warm context. ``--stdio`` serves over stdin/stdout
(LSP-style framing) in the foreground; ``--http [ADDR]`` serves over HTTP
(JSON-RPC at ``/rpc``, notifications over SSE at ``/events``; no auth). The
option names mirror ``partcad-cli`` globals so the service is driven the way the
CLI is.
"""

import argparse
import os
import sys

from partcad_utils import output_encoding, process_role

from . import __version__, config_restart, debugger
from .core.session import Session
from .rpc.methods import build_registry
from .transport.stdio import serve_stdio

DEFAULT_HTTP_ADDRESS = "127.0.0.1:8017"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="partcad-json-rpc",
        description="JSON-RPC service interface to PartCAD.",
    )
    parser.add_argument("--version", action="version", version=f"partcad-json-rpc {__version__}")
    # Channel selection (default: the per-workspace socket daemon).
    parser.add_argument("--socket", action="store_true", help="Use the per-workspace socket daemon (default).")
    parser.add_argument("--stdio", action="store_true", help="Serve over stdin/stdout in the foreground.")
    parser.add_argument(
        "--http",
        nargs="?",
        const=DEFAULT_HTTP_ADDRESS,
        default=None,
        metavar="ADDR",
        help="Serve over HTTP at ADDR (default %s) in the foreground." % DEFAULT_HTTP_ADDRESS,
    )
    parser.add_argument(
        "--replace-different",
        action="store_true",
        help="Restart a running daemon that was started with different settings, instead of reusing it.",
    )
    # Internal: serve a specific named pipe (used by the detached Windows child).
    parser.add_argument("--serve-pipe", default=None, help=argparse.SUPPRESS)
    # Output options (mirror `pc --verbose/--quiet`).
    parser.add_argument("-v", "--verbose", action="store_true", help="Increase logging verbosity.")
    parser.add_argument("-q", "--quiet", action="store_true", help="Decrease logging verbosity.")
    # Dependency management options.
    parser.add_argument("--offline", action="store_true", help="Do not fetch anything from the network.")
    parser.add_argument(
        "--force-update",
        action="store_true",
        help="Force auto-update: fetch every git dependency again as it is loaded, following 'track:' past the pin.",
    )
    parser.add_argument(
        "--devel-index",
        action="store_true",
        help="Use the 'devel' branch of the public index instead of the released one.",
    )
    # Sandbox options.
    parser.add_argument("--python-sandbox", default=None, help="Python sandbox runtime for CAD scripts.")
    parser.add_argument("--javascript-sandbox", default=None, help="JavaScript sandbox runtime for CAD scripts.")
    return parser


def parse_args(argv=None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def build_settings(args: argparse.Namespace) -> dict:
    """Map CLI flags onto the setting keys the operations core understands."""
    settings = {}
    if args.python_sandbox:
        settings["pythonSandbox"] = args.python_sandbox
    if args.javascript_sandbox:
        settings["javascriptSandbox"] = args.javascript_sandbox
    if args.force_update:
        settings["forceUpdate"] = "true"
    if args.devel_index:
        settings["develIndex"] = "true"
    if args.offline:
        settings["offline"] = "true"
    if args.verbose:
        settings["verbosity"] = "debug"
    elif args.quiet:
        settings["verbosity"] = "error"
    else:
        settings["verbosity"] = "info"
    return settings


def settings_argv(args: argparse.Namespace) -> list:
    """The options that change how the *service* behaves, back as flags.

    Windows has no ``fork``, so the daemon there is a new process rather than a
    copy of this one, and anything this launcher was told has to be told to it
    again -- otherwise ``--python-sandbox conda`` stops at the launcher and the
    daemon it starts serves with the defaults.

    Channel selection (``--socket``/``--stdio``/``--http``/``--serve-pipe``) is
    deliberately absent: it is what the caller replaces. Everything else here is
    exactly what :func:`build_settings` reads, so a flag added there without one
    here is a setting the Windows daemon silently drops -- which is what
    ``test_main.py`` pins.
    """
    argv = []
    if args.verbose:
        argv.append("--verbose")
    if args.quiet:
        argv.append("--quiet")
    if args.offline:
        argv.append("--offline")
    if args.force_update:
        argv.append("--force-update")
    if args.devel_index:
        argv.append("--devel-index")
    if args.python_sandbox:
        argv.extend(["--python-sandbox", args.python_sandbox])
    if args.javascript_sandbox:
        argv.extend(["--javascript-sandbox", args.javascript_sandbox])
    return argv


def parse_host_port(address: str) -> tuple[str, int]:
    """Parse ``HOST:PORT`` or a bare ``PORT`` into ``(host, port)``."""
    if ":" in address:
        host, _, port = address.rpartition(":")
        return host or "127.0.0.1", int(port)
    return "127.0.0.1", int(address)


def _build_session(args: argparse.Namespace, log_dir: str = None) -> Session:
    # A process that builds the session is one that serves: every channel below
    # -- the socket daemon (in the detached grandchild, where this is called),
    # the Windows pipe child, stdio and HTTP -- comes through here, and the
    # launcher that merely starts a daemon and exits does not. Said once, here,
    # rather than at each of those four call sites, which is four chances for
    # the next channel to be added without it.
    #
    # What reads it is `partcad.context.probe_timeout()`: a daemon waits longer
    # before concluding it has no network, because it is long-lived, it caches
    # that conclusion for five minutes, and it holds it on behalf of every
    # client of the workspace rather than one command.
    process_role.mark_daemon()

    # Before anything reads the configuration, so that an edit made while the
    # session is being built still counts as one (see 'config_restart').
    config_restart.remember()

    # What this process found wrong with its own configuration as it read it --
    # a 'threadsMax' below the minimum, in the environment it inherited -- was
    # held, because nothing could render it yet (see
    # 'partcad_utils.logging.warning_once'). Said here, it goes to this
    # process's own stderr: the daemon's log, or the terminal of whoever ran
    # '--http'. Held any longer, it would go to the first client served, which
    # is the wrong reader twice over: that client started this process from the
    # same environment and has said so already, and its commands do not run
    # under this configuration at all -- they send their own. A '--stdio'
    # service is nothing but such a client's child, writing to that client's
    # terminal, so there it is not said a second time.
    #
    # Imported here rather than at the top: the launcher that merely finds a
    # live daemon never gets this far, and should not pay for what this pulls
    # in. 'remember()' above has imported it already, through the configuration.
    from partcad_utils import logging as pc_logging

    pc_logging.release_held_warnings(say=not args.stdio)

    # The same reasoning puts the debugger here: every serving process, and only
    # those, and before the session exists so that building it can be stepped
    # through. A no-op unless PC_DEBUGPY is set.
    debugger.attach_from_env()

    session = Session(settings=build_settings(args))
    # The per-workspace daemon keeps a rotating log file next to its socket; the
    # foreground channels (stdio/HTTP) stream to the client without a file.
    log_file = os.path.join(log_dir, "partcad.log") if log_dir else None
    session.start_remote_log(log_file=log_file)
    return session


def main(argv=None) -> int:
    # The daemon's standard streams are its 'daemon.log', and those of a
    # '--stdio' service are the standard error of the 'pc' that started it,
    # which writes UTF-8 to anything that is not a terminal: written the same
    # way here, or two processes would write one stream in two encodings.
    output_encoding.configure()
    args = parse_args(argv)

    # Internal: the detached Windows child serves a specific named pipe.
    if args.serve_pipe is not None:  # pragma: no cover - Windows only
        from .win_pipe import report_stacks_until_exit, serve_pipe

        serve_pipe(_build_session(args), build_registry(), args.serve_pipe, settings=settings_argv(args))
        # What is left is the interpreter's exit, which waits for the threads
        # this process still has: a daemon held there says where.
        report_stacks_until_exit()
        return 0

    if args.http is not None:
        from .transport.http import serve_http  # imported lazily to keep startup light

        host, port = parse_host_port(args.http)
        serve_http(_build_session(args), build_registry(), host, port)
        return 0

    if args.stdio:
        serve_stdio(_build_session(args), build_registry())
        return 0

    # Default: the per-workspace socket daemon. The session is built only in the
    # daemon child (after fork), so the fast path (a live daemon) stays cheap.
    from . import daemon

    daemon.ensure_daemon(
        lambda wdir: _build_session(args, wdir),
        daemon_argv=settings_argv(args),
        replace_different=args.replace_different,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
