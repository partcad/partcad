#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import os
from typing import Any

import rich_click as click

from partcad_utils.utils import looks_like_url

from ...replacing import replace_option
from ...service import run

# The assembly types that are a file in the package. 'alias' is deliberately
# absent: it is a reference to another assembly, not a file to point at.
ASSEMBLY_KINDS = ["assy", "step", "gltf", "ifc", "urdf"]


@click.command(help="Add an assembly")
@replace_option("the assembly")
@click.argument("kind", type=click.Choice(ASSEMBLY_KINDS))  # help="Type of the assembly"
@click.argument("path", type=str)  # help="Path to the file"
@click.pass_context
def cli(click_ctx: click.Context, replace: bool, kind: str, path: str):
    """Declare an existing file in the package as an assembly.

    The file is used where it lies and is not converted: a STEP, a glTF, an IFC
    or a URDF added this way stays what it is, and what it is made of - a STEP's
    components, a glTF's meshes, an IFC model's elements, a URDF's links -
    becomes parts of the package as it is read. Use
    'pc import assembly' to turn one into PartCAD's own objects instead.
    """
    cli_ctx = click_ctx.obj

    params: dict[str, Any] = {"obj_kind": "assembly", "kind": kind}
    if looks_like_url(path):
        # Fetched once, so the declaration can be pinned with its 'fileHash'.
        params["url"] = path
    else:
        # Absolute for the daemon (see add/part.py); reported back
        # package-relative.
        params["path"] = os.path.abspath(path)
    assert click_ctx.parent is not None
    package = click_ctx.parent.params.get("package")
    if package is not None:
        params["package"] = package
    if replace:
        params["replace"] = True

    result = run(cli_ctx, "add.object", params, span_name="add assembly", needs_context=True)
    if result and result.get("name"):
        click.echo(f"Assembly '{result['name']}' added to the project.")
