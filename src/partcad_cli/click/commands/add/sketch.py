#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import os
from pathlib import Path
from typing import Any

import rich_click as click

from partcad_utils.part_kinds import SKETCHES_BY_NAME
from partcad_utils.utils import looks_like_url

from ...replacing import replace_option
from ...service import run

# The sketch types that are a file in the package, or that 'basic' names one.
SKETCH_KINDS = ["cadquery", "build123d", "dxf", "svg", "basic"]
# The types whose PATH is the sketch's name rather than a file (see there).
NOT_A_FILE = SKETCHES_BY_NAME


@click.command(help="Add a sketch from a file or a URL")
@click.option(
    "--desc",
    "desc",
    type=str,
    help="The sketch description.",
    required=False,
    show_envvar=True,
)
@replace_option("the sketch")
# TODO-93: @alexanderilyin: Make this optional and detect the kind from the PATH
@click.argument("kind", type=click.Choice(SKETCH_KINDS))  # help="Type of the sketch"
@click.argument("path", type=str)  # help="Path to the file, or a URL to fetch it from"
@click.pass_context
def cli(click_ctx: click.Context, desc: str | None, replace: bool, kind: str, path: str):
    """Declare a sketch of the package: a file it has, or one fetched from a URL.

    Daemon work ('add.object'), as 'pc add part' is: the daemon is what refuses a
    name the package declares already, and what the editor extension and an
    agent reach without this command. A URL is fetched once so the declaration
    can be pinned with the 'fileHash' of what came back; the fetched copy is not
    kept (see 'partcad.actions.add').
    """
    cli_ctx = click_ctx.obj

    params: dict[str, Any] = {"obj_kind": "sketch", "kind": kind}
    if looks_like_url(path):
        params["url"] = path
    elif kind in NOT_A_FILE:
        # PATH is the name the sketch is declared under, not a file.
        params["path"] = path
    else:
        if not Path(path).exists():
            raise click.UsageError(f"ERROR: The sketch file '{path}' does not exist.")
        # Absolute for the daemon (see add/part.py); reported back package-relative.
        params["path"] = os.path.abspath(path)
    assert click_ctx.parent is not None
    package = click_ctx.parent.params.get("package")
    if package is not None:
        params["package"] = package
    if desc:
        params["desc"] = desc
    if replace:
        params["replace"] = True

    result = run(cli_ctx, "add.object", params, span_name="add sketch", needs_context=True)
    if result and result.get("name"):
        click.echo(f"Sketch '{result['name']}' added to the project.")
