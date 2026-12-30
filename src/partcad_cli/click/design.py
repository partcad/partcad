#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The options `pc design export` and `pc design render` take, and the request each turns into.

Two verbs over one subject (`docs/design/export-and-render.md`). **Export**
writes the object as data for the next tool - a STEP another CAD tool opens, an
STL a slicer reads, a URDF a simulator loads - and takes no viewpoint, no size
and no colour, because nobody is looking. **Render** writes a view of it for a
person - a picture, a drawing, a video, a document - and takes the options of
how it is seen.

Both are one daemon operation, `design.export` or `design.render` - which is
`render.objects` with the `verb` said, and what a daemon from before those two
names is asked instead: each
command accepts its own verb's file types and is refused the other's with the
command that writes them named (`pc design export -t png` answers `pc design
render -t png`), and with no `-t` each writes the types the object declares for
its verb - and `render` the documents besides. An option a file type does not
read is said rather than handed over to be ignored. All three are the daemon's
to decide, because a package may declare a type of its own in either section.

The options are the groups of the vocabulary every command that writes
something shares, one module each, so that a command gains a group by a
decorator and cannot spell any of it differently: `what.py`, `where_to.py`,
`subset.py`, the camera (`viewport.py`), `cut.py`, `look.py`, `canvas.py`,
`overlays.py`, `video.py` and `documents.py`. So the command modules are a name
and a docstring each, and this is the command - as `analysis.py` is for the four
analyses of `pc cae`.

`pc render` and `pc export` are what these were called before there were two
verbs, and stay as they were, hidden and silent (`commands/render.py`,
`commands/export.py`): the same groups, the request they always sent, and no
verb - so either writes any file type, of either section. `pc export` sends
`as_export` besides: every type as the object's data, and none with the credit
line (decided by the owner on 2026-12-15).
"""

import typing

import rich_click as click

from .brought import Brought
from .canvas import canvas_options, canvas_params
from .cut import cut_options, cut_params
from .documents import documents_options, documents_params
from .look import look_options, look_params
from .overlays import overlays_options, overlays_params
from .service import run
from .subset import subset_options, subset_params
from .video import video_group_options, video_group_params
from .viewport import camera_options, camera_params
from .what import what_options, what_params
from .where_to import where_to_options, where_to_params

if typing.TYPE_CHECKING:
    from .cli_context import CliContext

EXPORT = "export"
RENDER = "render"

# What the daemon's log line calls the run.
LABELS = {EXPORT: "Export", RENDER: "Render"}

# Each verb's groups, in the order they read in '--help'.
_GROUPS = {
    EXPORT: (
        (where_to_options(EXPORT), where_to_params),
        (what_options("Also export the objects of every package below it"), what_params),
        (subset_options, subset_params),
    ),
    RENDER: (
        (where_to_options(RENDER), where_to_params),
        (what_options("Also render the objects of every package below it"), what_params),
        (subset_options, subset_params),
        (camera_options, camera_params),
        (cut_options, cut_params),
        (look_options, look_params),
        (canvas_options, canvas_params),
        (overlays_options, overlays_params),
        (video_group_options, video_group_params),
        (documents_options, documents_params),
    ),
}


def design_options(verb: str):
    """Add every group of 'verb' to a command."""

    def decorate(command):
        for options, _ in reversed(_GROUPS[verb]):
            command = options(command)
        return command

    return decorate


def design_command(cli_ctx: "CliContext", verb: str, method: str, kwargs: dict):
    """Send the request of 'pc design <verb>' to the daemon, which writes the files and reports them.

    'method' is the daemon's for the verb, 'design.<verb>', named by the command
    itself: the boundary between the CLI and the daemon is read off each
    command's literals (tests/partcad_cli/unit/test_command_boundary.py), and
    one shared function holding both would credit each command with both.
    'kwargs' is every option the command was given, as click hands them over;
    each group takes its own out, and one that no group takes is a command
    offering an option it never sends, which is a mistake here rather than the
    user's.
    """
    params = {"verb": verb, "label": LABELS[verb]}
    for _, take in _GROUPS[verb]:
        params.update(take(kwargs))
    if kwargs:
        raise click.ClickException("pc design %s does not send: %s" % (verb, ", ".join(sorted(kwargs))))
    if method != "design.%s" % verb:
        raise click.ClickException("pc design %s asks the daemon for %s, which is another verb's" % (verb, method))
    if params.get("discard"):
        # Written nowhere, so asked of any server and of whoever may look. An older daemon that knows
        # neither would write the files: it is not asked in the older way.
        if params.pop("output_dir"):
            raise click.UsageError("'--build-only' writes no file, and '--output-dir' says where to: say one of them")
        answer = run(cli_ctx, method, {**params, "inline": True}, needs_context=True)
        made = (answer or {}).get("files") or []
        click.echo("Built: %d file%s, and none written" % (len(made), "" if len(made) == 1 else "s"), err=True)
        return
    run(cli_ctx, method, params, needs_context=True, older="render.objects", instead=Brought(params))
