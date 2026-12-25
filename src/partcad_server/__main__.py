#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The ``partcad-server`` executable.

Serves the workspaces of this machine to clients of other machines, or of other
users of this one: ``partcad_server`` says what it is, and ``docs/design/server.md``
why. ``pc server run`` and ``pc server check`` are this, run in the ``pc`` that was typed.
"""

import argparse
import logging
import os
import sys
from typing import Mapping, Optional

from partcad_utils import stdio_encoding

from . import __version__
from .config import CONFIG_VARIABLE, ENV_PREFIX, ConfigError, ServerConfig, load

# A configuration the server does not start with: argparse's own status for a
# command line it does not take, and what a service manager is told not to restart on.
CONFIG_EXIT_STATUS = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="partcad-server",
        description="Serve the PartCAD workspaces of this machine to clients elsewhere.",
    )
    parser.add_argument("--version", action="version", version=f"partcad-server {__version__}")
    parser.add_argument(
        "--config",
        default=None,
        metavar="FILE",
        help=(
            "The server's configuration. Default: %s, then /etc/partcad/server.yaml, then server/server.yaml in the "
            "state directory; with none of them, a unix socket in the state directory, for this user." % CONFIG_VARIABLE
        ),
    )
    parser.add_argument(
        "--check", action="store_true", help="Say whether a server would start with the configuration, and exit."
    )
    parser.add_argument(
        "--internal-state-dir",
        default=None,
        metavar="DIR",
        help="Where the server and its workers keep their state. Default: as for every PartCAD process.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Increase logging verbosity.")
    return parser


def configuration(
    config_file: Optional[str], state_dir: Optional[str], environ: Optional[Mapping[str, str]] = None
) -> ServerConfig:
    """The configuration that applies, with the environment that said part of it forgotten.

    ``PC_SERVER_*`` can hold a token, and a worker inherits this process's
    environment, and the sandboxes of a worker its. ``environ`` is what it was, for a
    configuration that is read again.
    """
    from partcad_utils.user_config import absolute_state_dir, user_config

    if state_dir:
        user_config.apply("internal_state_dir", absolute_state_dir(state_dir))
    config = load(absolute_state_dir(user_config.internal_state_dir), config_file, environ)
    for name in [name for name in os.environ if name.startswith(ENV_PREFIX)]:
        del os.environ[name]
    return config


def main(argv=None) -> int:
    stdio_encoding.configure()
    args = build_parser().parse_args(argv)
    return serve(args.config, args.internal_state_dir, check=args.check, verbose=args.verbose)


def serve(config_file: Optional[str], state_dir: Optional[str], check: bool = False, verbose: bool = False) -> int:
    """Check the configuration or serve with it; the status to exit with."""
    if os.name == "nt":
        print(
            "partcad-server: a PartCAD server runs on Linux and macOS: it is told by a unix socket who is calling, and "
            "reaches its workers through one. On Windows, run it in WSL or in a container.",
            file=sys.stderr,
            flush=True,
        )
        return CONFIG_EXIT_STATUS
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("partcad_server").setLevel(logging.DEBUG if verbose else logging.INFO)
    # What a worker is started to log at ('partcad_client.client.daemon_args').
    logging.getLogger("partcad").setLevel(logging.DEBUG if verbose else logging.INFO)
    try:
        environ = {name: value for name, value in os.environ.items() if name.startswith(ENV_PREFIX)}
        config = configuration(config_file, state_dir)
        if check:
            for listener in config.listen:
                listener.ssl_context()
            print("%s: a server starts with this" % (config.source or "the default configuration"), flush=True)
            return 0

        from .server import run

        run(config, again=lambda: configuration(config_file, state_dir, environ))
    except ConfigError as e:
        print("partcad-server: %s" % e, file=sys.stderr, flush=True)
        return CONFIG_EXIT_STATUS
    return 0


if __name__ == "__main__":
    sys.exit(main())
