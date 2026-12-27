#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Starting a server: ``partcad-json-rpc --http``, which ``pc server run`` and ``pc server check`` are too.

Serves the workspaces of this machine to clients of other machines, or of other
users of this one. What it is, is ``partcad_service_json_rpc.server``; why,
``docs/design/server.md``.
"""

import logging
import os
import sys
from typing import Callable, Mapping, Optional

from ..core.session import Session
from .config import ENV_PREFIX, ConfigError, ServerConfig, load

# A configuration the server does not start with: argparse's own status for a
# command line it does not take, and what a service manager is told not to restart on.
CONFIG_EXIT_STATUS = 2

# What a server ends with that is to be started again ('daemon.restart'): sysexits' "temporary
# failure". Not nought, which a service manager told to restart on a failure takes for a
# server that was done. Every unit PartCAD writes restarts on it, which a test holds.
RESTART_EXIT_STATUS = 75


def configuration(
    config_file: Optional[str],
    state_dir: Optional[str],
    environ: Optional[Mapping[str, str]] = None,
    address: Optional[str] = None,
    here: Optional[str] = None,
) -> ServerConfig:
    """The configuration that applies, with the environment that said part of it forgotten.

    ``PC_SERVER_*`` can hold a token, and the sandboxes this process starts inherit its
    environment. ``environ`` is what it was, for a configuration that is read again.
    """
    from partcad_utils.user_config import absolute_state_dir, user_config

    if state_dir:
        user_config.apply("internal_state_dir", absolute_state_dir(state_dir))
    if address is not None and address.lstrip(":").isdecimal():
        # A port alone, which is this machine's.
        address = "127.0.0.1:" + address.lstrip(":")
    config = load(absolute_state_dir(user_config.internal_state_dir), config_file, environ, address, here)
    for name in [name for name in os.environ if name.startswith(ENV_PREFIX)]:
        del os.environ[name]
    return config


def serve(
    config_file: Optional[str],
    session: Callable[[str], Session],
    state_dir: Optional[str] = None,
    address: Optional[str] = None,
    check: bool = False,
    verbose: bool = False,
) -> int:
    """Check the configuration or serve with it; the status to exit with.

    ``session`` makes the daemon's, given the server's own directory to keep its log in.
    """
    if os.name == "nt":
        print(
            "partcad-json-rpc: a PartCAD server runs on Linux and macOS: it is told by a unix socket who is calling. "
            "On Windows, run it in WSL or in a container.",
            file=sys.stderr,
            flush=True,
        )
        return CONFIG_EXIT_STATUS
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("partcad_service_json_rpc.server").setLevel(logging.DEBUG if verbose else logging.INFO)
    # The workspace of a server nobody configured is the one it is started in.
    here = os.getcwd()
    try:
        environ = {name: value for name, value in os.environ.items() if name.startswith(ENV_PREFIX)}
        config = configuration(config_file, state_dir, None, address, here)
        if check:
            for listener in config.listen:
                listener.ssl_context()
            print("%s: a server starts with this" % (config.source or "the default configuration"), flush=True)
            return 0

        from .daemon import Daemon
        from .server import run

        ended = run(
            config,
            again=lambda: configuration(config_file, state_dir, environ, address, here),
            daemon=lambda: Daemon(config, session(config.server_dir)),
        )
    except ConfigError as e:
        print("partcad-json-rpc: %s" % e, file=sys.stderr, flush=True)
        return CONFIG_EXIT_STATUS
    status = 0
    if ended.restarting:
        status = RESTART_EXIT_STATUS
        print(
            "partcad-json-rpc: ended, with status %d for whatever keeps this server running to start it again" % status,
            file=sys.stderr,
            flush=True,
        )
    if not ended.idle:
        _leave(status)
    return status


def _leave(status: int) -> None:
    """End now, though something is still running: the interpreter would wait for its threads, for as long as it takes."""
    from ..core import operations

    operations.let_go_of_held_models()
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(status)
