#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import os
from pathlib import Path
from typing import Any

import rich_click as click

from partcad_client import object_types
from partcad_utils import part_kinds
from partcad_utils.utils import looks_like_url

from ...replacing import replace_option
from ...service import run

# TODO-93: @alexanderilyin: Make this optional and detect the kind from the PATH
# The daemon's 'add.object' refuses any other type, from the same list (see
# 'partcad_utils.part_kinds'); refusing it here as well is what puts the choices
# in '--help' and the error before a daemon is started.
PART_KINDS = [
    *part_kinds.FILE_PART_FACTORIES,
    # The native CAD formats PartCAD ships as declarations (see
    # `partcad_client.object_types`), 'iges' among them.
    *object_types.BUILTIN_PART_TYPE_EXTENSION,
]


@click.command(help="Add a part from a file or a URL")
@click.option(
    "--desc",
    "desc",
    type=str,
    help="The part description.",
    required=False,
    show_envvar=True,
)
@replace_option("the part")
@click.argument("kind", type=click.Choice(PART_KINDS))
@click.argument("path", type=str)  # help="Path to the file, or a URL to fetch it from"
@click.pass_context
def cli(click_ctx: click.Context, desc: str | None, replace: bool, kind: str, path: str):
    """
    CLI command to add a part to the project without copying.

    PATH is a file the package already has, or an http(s) URL. A URL is fetched
    once so that the declaration can be pinned with the 'fileHash' of what came
    back; the fetched copy is not kept (see 'partcad.actions.add').
    """
    cli_ctx = click_ctx.obj

    params: dict[str, Any] = {"obj_kind": "part", "kind": kind}
    if looks_like_url(path):
        params["url"] = path
    else:
        file_path = Path(path)
        if not file_path.exists():
            raise click.UsageError(f"ERROR: The part file '{file_path}' does not exist.")
        # Absolute: the daemon runs detached, with a different working directory.
        # It reports the path back relative to the package that receives it, and
        # rejects a path that is not inside that package.
        params["path"] = os.path.abspath(path)
    assert click_ctx.parent is not None
    package = click_ctx.parent.params.get("package")
    if package is not None:
        params["package"] = package
    if desc:
        params["desc"] = desc
    if replace:
        params["replace"] = True

    result = run(cli_ctx, "add.object", params, span_name="add part", needs_context=True)
    # No result means the daemon rejected the file (e.g. outside the package) and
    # already said why; do not follow that with a success line.
    if result and result.get("name"):
        click.echo(f"Part '{result['name']}' added to the project.")
