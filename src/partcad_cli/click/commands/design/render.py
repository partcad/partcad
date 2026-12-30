#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import typing

import rich_click as click

from ... import object_kind
from ...design import RENDER, design_command, design_options

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.command(
    help=(
        "Render parts, assemblies, scenes or sketches as a view for a person: a 2D projection (svg, dxf), a "
        "picture (png, jpeg), a video of the object turning, a document (readme, pdf, html), or a type a package "
        "declares under 'render:'. With no -t, every type the object declares under 'render:', and the documents. "
        "A file another tool goes on working with is 'pc design export'. "
        "OBJECT may be written '...:<name>' to mean every object of that name in this "
        "package and in every package below it. " + object_kind.LOOKED_UP
    ),
)
@design_options(RENDER)
@click.pass_obj
def cli(cli_ctx: "CliContext", **kwargs):
    """Write a view of the object for somebody to look at: from where, cut how, in what light, how large.

    Everything about the run is `design_command`, shared with `pc design
    export`; the verb is what holds `-t` to the types of `render:`, and what
    tells the daemon to say which options a file type does not read.
    """
    design_command(cli_ctx, RENDER, "design.render", kwargs)
