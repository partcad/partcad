#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The ``partcad-json-rpc`` executable.

Serves PartCAD over JSON-RPC 2.0. By default it runs the per-workspace **socket
daemon**: it prints the socket path to stdout and, if none is running, starts a
detached daemon serving a warm context. ``--stdio`` serves over stdin/stdout
(LSP-style framing) in the foreground. ``--http [ADDR]`` is a PartCAD server, for
clients of other machines (``server``): it authenticates whoever asks, serves the
workspaces its ``--config`` names, or the one it is started in, and runs in the
foreground until it is told to stop. The option names mirror ``partcad-cli``
globals so the service is driven the way the CLI is.
"""

import argparse
import os
import sys
from typing import Optional

from partcad_utils import process_role, stdio_encoding

from . import __version__, config_restart, debugger
from .core.session import Session
from .rpc.methods import build_registry
from .transport.stdio import serve_stdio

# A command line that asks for what is refused: argparse's own status for one it
# does not take.
USAGE_EXIT_STATUS = 2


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
        const="",
        default=None,
        metavar="ADDR",
        help=(
            "Run a PartCAD server, for clients of this machine or of others, in the foreground. ADDR is where it "
            "listens when its configuration does not say (default 127.0.0.1:8017); an address on a network needs a "
            "configuration, which says what its certificate is."
        ),
    )
    parser.add_argument(
        "--config",
        default=None,
        metavar="FILE",
        help=(
            "With --http: the server's configuration. Default: PC_SERVER_CONFIG, then /etc/partcad/server.yaml, then "
            "server/server.yaml in the state directory; with none of them, the workspace it is started in is served, "
            "to whoever has the token it makes."
        ),
    )
    parser.add_argument(
        "--check", action="store_true", help="With --http: say whether a server would start so configured, and exit."
    )
    parser.add_argument(
        "--replace-different",
        action="store_true",
        help="Restart a running daemon that was started with different settings, instead of reusing it.",
    )
    # Internal: serve a specific named pipe (used by the detached Windows child).
    parser.add_argument("--serve-pipe", default=None, help=argparse.SUPPRESS)
    # And which workspace that is, since the child runs at the root of its drive.
    parser.add_argument("--serve-root", default=None, help=argparse.SUPPRESS)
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
    parser.add_argument(
        "--internal-state-dir",
        default=None,
        metavar="DIR",
        help=(
            "Where PartCAD keeps its caches and sandboxes, and where the daemon's socket, pid and logs are "
            "(DIR/workspaces/). Each directory has daemons of its own. Default: PC_INTERNAL_STATE_DIR, then "
            "'internalStateDir' in ~/.partcad/config.yaml, then ~/.partcad."
        ),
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
    if args.internal_state_dir:
        settings["internalStateDir"] = args.internal_state_dir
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
    if args.internal_state_dir:
        argv.extend(["--internal-state-dir", args.internal_state_dir])
    if args.python_sandbox:
        argv.extend(["--python-sandbox", args.python_sandbox])
    if args.javascript_sandbox:
        argv.extend(["--javascript-sandbox", args.javascript_sandbox])
    return argv


def _build_server_session(args: argparse.Namespace, directory: str) -> Session:
    """The session of a server, whose log and whose model copies are in ``directory``, its own."""
    session = _build_session(args, log_file=os.path.join(directory, "partcad.log"))

    from .core import operations

    # One server has this directory: what is in it is a dead one's.
    operations.adopt_daemon_directory(session, directory)
    return session


def _build_session(args: argparse.Namespace, log_dir=None, log_file=None, root: Optional[str] = None) -> Session:
    """The session a service serves from. ``root`` is the workspace it is the daemon of: a server is of none."""
    # A process that builds the session is one that serves: every channel below
    # -- the socket daemon (in the detached grandchild, where this is called),
    # the Windows pipe child, stdio and a server -- comes through here, and the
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
    if root is None:
        config_restart.remember()
    else:
        from partcad_utils import workspace_config
        from partcad_utils.user_config import user_config

        # And what the workspace says over it, which is this daemon's configuration
        # as much as the user's file is (`partcad_utils.workspace_config`).
        config_restart.remember(workspace=workspace_config.path_of(root, user_config.internal_state_dir))
        user_config.follow_workspace(root)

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
    # The per-workspace daemon keeps a rotating log file next to its socket --
    # opened through the descriptor of its directory, which is what `log_dir`
    # is (`partcad_utils.workspace.DaemonDir`), and a server one in its own
    # (`log_file`); '--stdio' streams to its client without a file.
    if log_dir:
        log_file = log_dir.file("partcad.log")
    session.start_remote_log(log_file=log_file)
    if log_dir is not None:
        # The daemon of its workspace, one at a time (its lock): what a daemon
        # before it left in its directory and nobody holds now is a dead
        # process's, and goes before anything is served (review R5 of the N
        # re-check).
        from .core import operations

        operations.adopt_daemon_directory(session, log_dir.path)
    return session


def apply_state_dir(args: argparse.Namespace) -> str:
    """Make ``--internal-state-dir`` this process's state directory; return the one that applies.

    Before anything else reads the configuration: the launcher computes every
    path of the daemon from it (`partcad_utils.workspace`), and the daemon --
    a fork of this process, or on Windows a new one handed the same flag --
    keeps its caches there. Without the flag, the configuration's own answer
    applies: `PC_INTERNAL_STATE_DIR`, then the configuration file, then
    `~/.partcad`. Made absolute here, and handed on that way, so that a
    daemon working from another directory still means the same one.
    """
    from partcad_utils.user_config import absolute_state_dir, user_config

    if args.internal_state_dir:
        args.internal_state_dir = absolute_state_dir(args.internal_state_dir)
        user_config.apply("internal_state_dir", args.internal_state_dir)
    return user_config.internal_state_dir


def main(argv=None) -> int:
    # The daemon's standard streams are its 'daemon.log', and those of a
    # '--stdio' service are the standard error of the 'pc' that started it,
    # which writes UTF-8 to anything that is not a terminal: written the same
    # way here, or two processes would write one stream in two encodings.
    stdio_encoding.configure()
    args = parse_args(argv)
    if args.http is None and (args.config or args.check):
        print("partcad-json-rpc: --config and --check are of a server: say --http", file=sys.stderr, flush=True)
        return USAGE_EXIT_STATUS
    state_dir = apply_state_dir(args)
    # The workspace a daemon of this directory would serve. Now: it serves from '/'.
    from partcad_utils.workspace import determine_root_path

    root = determine_root_path()

    # Internal: the detached Windows child serves a specific named pipe.
    if args.serve_pipe is not None:  # pragma: no cover - Windows only
        from .win_pipe import report_stacks_until_exit, serve_pipe

        serve_pipe(
            _build_session(args, root=args.serve_root), build_registry(), args.serve_pipe, settings=settings_argv(args)
        )
        # What is left is the interpreter's exit, which waits for the threads
        # this process still has: a daemon held there says where.
        report_stacks_until_exit()
        return 0

    if args.http is not None:
        from .server.command import serve  # imported lazily to keep startup light

        return serve(
            args.config,
            lambda directory: _build_server_session(args, directory),
            state_dir=args.internal_state_dir,
            address=args.http or None,
            check=args.check,
            verbose=args.verbose,
        )

    if args.stdio:
        serve_stdio(_build_session(args, root=root), build_registry())
        return 0

    # Default: the per-workspace socket daemon. The session is built only in the
    # daemon child (after fork), so the fast path (a live daemon) stays cheap.
    from partcad_utils.workspace import ENDPOINT_EXIT_STATUS, EndpointError

    from . import daemon

    # Handed on as a flag even when it came from the environment or the file:
    # the daemon outlives this launcher, and has to keep meaning this directory
    # if either changes. It is also what `--replace-different` compares.
    if not args.internal_state_dir:
        args.internal_state_dir = state_dir
    try:
        daemon.ensure_daemon(
            lambda directory: _build_session(args, directory, root=root),
            daemon_argv=settings_argv(args),
            replace_different=args.replace_different,
            state_dir=state_dir,
        )
    except EndpointError as e:
        # Nothing is started anywhere else instead: a daemon in a directory
        # nobody asked for is the thing this refuses to do. The caller says
        # what to do about it (see `partcad_client.client.connect`).
        # Only the reason, which names the directory: the client quotes it.
        print(str(e), file=sys.stderr, flush=True)
        return ENDPOINT_EXIT_STATUS
    return 0


if __name__ == "__main__":
    sys.exit(main())
