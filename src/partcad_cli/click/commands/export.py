#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc export`: what `pc design export` was called before there were two verbs, kept as it was.

Hidden and silent (see `partcad_cli.click.shims`). It keeps every option it
had - which are exactly the options of `pc design export` - and sends the request
it always sent: `render.objects` with no `verb`, so it writes whatever file type
it is asked for, of either section, and with no `-t` everything an object
declares under `export:` and `render:` alike. That is the one difference from
`pc design export`, and the reason this is not an alias of it.
"""

import rich_click as click

from .. import object_kind
from ..service import run
from ..shims import HIDDEN_HELP
from ..subset import subset_options, subset_params
from ..what import what_options, what_params
from ..where_to import where_to_options, where_to_params


@click.command(
    hidden=True,
    help=(
        HIDDEN_HELP % "pc design export"
        + ". OBJECT may be written '...:<name>' to mean every object of that name in this "
        "package and in every package below it. " + object_kind.LOOKED_UP
    ),
)
@where_to_options()
@what_options("Recursively export all imported packages")
@subset_options
@click.pass_obj
def cli(cli_ctx, **kwargs):
    run(
        cli_ctx,
        "render.objects",
        {
            "label": "Export",
            **where_to_params(kwargs),
            **what_params(kwargs),
            **subset_params(kwargs),
        },
        needs_context=True,
    )
