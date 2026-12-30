#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import typing

import rich_click as click

from ... import object_kind
from ...design import EXPORT, design_command, design_options

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.command(
    help=(
        "Export parts, assemblies, scenes or sketches as data for the next tool: a CAD file another tool opens "
        "(step, brep, iges), a mesh (stl, 3mf, obj, gltf, threejs), a robot description (urdf), or a type a "
        "package declares under 'export:'. With no -t, every type the object declares under 'export:'. "
        "A picture, a drawing, a video or a document is 'pc design render'. "
        "OBJECT may be written '...:<name>' to mean every object of that name in this "
        "package and in every package below it. " + object_kind.LOOKED_UP
    ),
)
@design_options(EXPORT)
@click.pass_obj
def cli(cli_ctx: "CliContext", **kwargs):
    """Write the object as data another tool reads back in and goes on working with.

    Everything about the run is `design_command`, shared with `pc design
    render`; the verb is what holds `-t` to the types of `export:`.
    """
    design_command(cli_ctx, EXPORT, "design.export", kwargs)
