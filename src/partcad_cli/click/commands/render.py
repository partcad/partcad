#
# PartCAD, 2025
# OpenVMP, 2023-2024
#
# Author: Aleksandr Ilin (ailin@partcad.org)
# Created: Fri Nov 22 2024
#
# Licensed under Apache License, Version 2.0.
#
"""`pc render`: what `pc design render` was called before there were two verbs, kept as it was.

Hidden and silent (see `partcad_cli.click.shims`). It keeps every option it
had and sends the request it always sent: `render.objects` with no `verb`, so it
writes whatever file type it is asked for, of either section - `pc render -t
step` writes a STEP - and with no `-t` everything an object declares under
`render:` and `export:` alike, and the documents. It is made of the option groups
`pc design render` is made of, minus the two that came with it (`--compound`
and `--section`), so the two cannot come to spell an option differently.

The one option it gained since: `--no-credit` (the review of stage 4). Every
picture it writes carries "Rendered by PartCAD" unless that is forbidden
explicitly - the owner's rule is that only `pc render` draws the line, and that
it can be told not to - so the shim takes what `pc design render` takes for it.
Absent, it sends what it always sent.
"""

import typing

import rich_click as click

from .. import object_kind
from ..brought import Brought
from ..canvas import NO_CREDIT, credit_params, reproducible_option, reproducible_params
from ..documents import documents_options, documents_params
from ..link_filter import filter_option, filter_params
from ..look import NO_VISUALS, visuals_params
from ..overlays import overlays_options, overlays_params
from ..service import run
from ..shims import HIDDEN_HELP
from ..video import video_options, video_params
from ..viewport import camera_options, camera_params
from ..what import what_options, what_params
from ..where_to import where_to_options, where_to_params

if typing.TYPE_CHECKING:
    from ..cli_context import CliContext


@click.command(
    hidden=True,
    help=(
        HIDDEN_HELP % "pc design render"
        + ". OBJECT may be written '...:<name>' to mean every object of that name in this "
        "package and in every package below it. " + object_kind.LOOKED_UP
    ),
)
@where_to_options()
@documents_options
@camera_options
@reproducible_option
@NO_CREDIT
@NO_VISUALS
@what_options("Recursively render all imported packages")
@overlays_options
@video_options
@filter_option
@click.pass_obj
def cli(cli_ctx: "CliContext", **kwargs):
    params = {
        "label": "Render",
        **where_to_params(kwargs),
        **documents_params(kwargs),
        **camera_params(kwargs),
        **reproducible_params(kwargs.pop("reproducible")),
        **credit_params(kwargs.pop("no_credit")),
        # Sent only when it says something: absent, each file type decides.
        **visuals_params(kwargs.pop("no_visuals")),
        **video_params(*(kwargs.pop(key) for key in _VIDEO_KEYS)),
        **what_params(kwargs),
        **overlays_params(kwargs),
        **filter_params(kwargs.pop("link_filter")),
    }
    run(cli_ctx, "render.objects", params, needs_context=True, instead=Brought(params, "render.inline"))


# 'video_params' takes its options positionally, in this order.
_VIDEO_KEYS = ("style", "size", "background", "fps", "duration", "speed", "append", "preset", "quality")
