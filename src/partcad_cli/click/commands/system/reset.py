#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import os
import shutil
import typing

import rich_click as click

import partcad as pc
from partcad_utils import conda as pc_conda
from partcad_utils import state_dir
from partcad_utils.user_config import user_config

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.option(
    "--repo-only",
    is_flag=True,
    default=False,
    help="Remove the cached repositories only.",
)
@click.option(
    "--sandbox-only",
    is_flag=True,
    default=False,
    help="Remove the sandbox environments only.",
)
@click.option(
    "--cache-only",
    is_flag=True,
    default=False,
    help="Remove the filesystem caches only.",
)
@click.option(
    "--yes",
    is_flag=True,
    default=False,
    help="Do not ask before resetting an internal state directory other users share.",
)
@click.command(help="Reset all internal states maintained by PartCAD")
@click.pass_obj
def cli(cli_ctx: "CliContext", repo_only: bool, sandbox_only: bool, cache_only: bool, yes: bool) -> None:
    state_dir.confirm_reset(user_config.internal_state_dir, yes)
    with pc.telemetry.set_context(cli_ctx.otel_context):
        with pc.logging.Process("Reset", "global"):
            if repo_only or not (cache_only or sandbox_only):
                cached_import_types = ["git", "tar"]
                for import_type in cached_import_types:
                    cache_dir = os.path.join(user_config.internal_state_dir, import_type)
                    if os.path.exists(cache_dir):
                        with pc.logging.Action("Repos", import_type):
                            state_dir.remove_or_empty(cache_dir)
                            pc.logging.info(f"Removed cached {import_type} dependencies: '{cache_dir}'")

            if sandbox_only or not (repo_only or cache_only):
                sandbox_dir = os.path.join(user_config.internal_state_dir, "sandbox")
                if os.path.exists(sandbox_dir):
                    for subdir in os.listdir(sandbox_dir):
                        with pc.logging.Action("Sandbox", subdir):
                            sandbox_subdir = os.path.join(sandbox_dir, subdir)
                            shutil.rmtree(sandbox_subdir)
                            pc.logging.info(f"Removed sandbox: '{subdir}'")

                # The packages those environments were built from, which only the
                # conda a standalone bundle carries keeps here -- a host conda has
                # a package cache of its own, elsewhere, and PartCAD does not
                # empty caches it did not fill. It goes with the environments
                # rather than being left behind: it is the larger of the two, and
                # a reset that leaves gigabytes in place has not reset much.
                conda_dir = os.path.join(user_config.internal_state_dir, pc_conda.ROOT_PREFIX_SUBDIR)
                if os.path.exists(conda_dir):
                    with pc.logging.Action("Sandbox", "conda"):
                        state_dir.remove_or_empty(conda_dir)
                        pc.logging.info(f"Removed the conda package cache: '{conda_dir}'")

            if cache_only or not (repo_only or sandbox_only):
                cache_dir = os.path.join(user_config.internal_state_dir, "cache")
                if os.path.exists(cache_dir):
                    for subdir in os.listdir(cache_dir):
                        with pc.logging.Action("cache", subdir):
                            cache_subdir = os.path.join(cache_dir, subdir)
                            shutil.rmtree(cache_subdir)
                            pc.logging.info(f"Removed cache: '{subdir}'")
