#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import typing

import rich_click as click

from ...service import run

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.command(help="Reset the internal data of the PartCAD daemon")
@click.option(
    "--repo-only",
    is_flag=True,
    help="Reset the cached dependencies only",
    show_envvar=True,
)
@click.option(
    "--sandbox-only",
    is_flag=True,
    help="Reset the sandboxed runtime environments only",
    show_envvar=True,
)
@click.option(
    "--cache-only",
    is_flag=True,
    help="Reset the filesystem cache only",
    show_envvar=True,
)
@click.option(
    "--yes",
    is_flag=True,
    help="Do not ask before resetting an internal state directory other users share",
)
@click.pass_obj
def cli(cli_ctx: "CliContext", repo_only: bool, sandbox_only: bool, cache_only: bool, yes: bool) -> None:
    """Reset the daemon's internal data.

    The counterpart of `pc system reset`, which only ever touches the machine
    the CLI runs on. The daemon has its own internal state directory and its own
    warm contexts, and clears both. It does so unconditionally: the caller has
    already decided, and a background daemon has nobody to ask -- so this asks
    first, when the state directory looks shared with other users: a local
    daemon's is this client's (`partcad_utils.workspace`).
    """
    from partcad_utils import state_dir
    from partcad_utils.user_config import user_config

    state_dir.confirm_reset(user_config.internal_state_dir, yes)
    run(
        cli_ctx,
        "daemon.reset",
        {"repo_only": repo_only, "sandbox_only": sandbox_only, "cache_only": cache_only},
        span_name="daemon reset",
    )
