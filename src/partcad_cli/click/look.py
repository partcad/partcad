#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The "look" options: how a picture of the object is drawn.

`--style` (lines or shaded), `--background` and `--no-visuals` (every part as
it is, never as the `visual:` it declares). Each is a field of the picture and
video file types of `//builtin/render` - `style`, `background`, `visuals` -
which a package declares once in its `render:` section and these override for
one run, so they mean exactly what the fields mean (`docs/design/export-and-
render.md`, 7.2). A file type that reads none of them says so in its `reads:`,
and a run that asks it for one is told (see `partcad.output.OPTION_GROUPS`).

The style names are inlined rather than imported for the reason `viewport.py`
gives: the client does not load the package that renders.
"""

import rich_click as click

PANEL = "Look"

# How a picture is drawn; the twin of 'STYLES' in '//builtin/render/render_raster.py'.
STYLES = ["lines", "shaded"]

STYLE = click.option(
    "--style",
    help=(
        "How a picture is drawn: lines (the projection's visible edges, what a PNG or a JPEG is by "
        "default) or shaded (lit and in perspective, as the Digital Thread's 3D view draws it - and "
        "as every frame of a video is drawn)"
    ),
    type=click.Choice(STYLES),
    show_envvar=True,
)
BACKGROUND = click.option(
    "--background",
    help=(
        "What a picture or a video is drawn on, as '#RRGGBB': white for a PNG or a JPEG, the editor's "
        "#1F1F1F for a video"
    ),
    type=str,
    show_envvar=True,
)
# '--background' of a record's picture, each saying what it is drawn on unasked
# - which is not the editor's #1F1F1F of a design's video (review V8 of stage 9).
RESULT_BACKGROUND = click.option(
    "--background",
    help=(
        "What a picture or a video of a result is drawn on, as '#RRGGBB': white unless given, as the built-in "
        "types draw a result, its legend in ink that reads on it"
    ),
    type=str,
    show_envvar=True,
)
RUN_BACKGROUND = click.option(
    "--background",
    help=(
        "What a picture or a video PartCAD draws of a run is drawn on, as '#RRGGBB'. Unless given: for a run "
        "drawn from its poses, the background its scene states, else white; a run whose plugin hands over a "
        "mesh is drawn as an analysis's result is, on white with its legend. A run's own recording is the "
        "plugin's picture, and takes none"
    ),
    type=str,
    show_envvar=True,
)
NO_VISUALS = click.option(
    "--no-visuals",
    "no_visuals",
    is_flag=True,
    help=(
        "Draw every part as it is, never as the 'visual:' it declares: the picture of what an export, a test "
        "and a simulation see. Without it a picture draws each part as its visual, and a drawing never does"
    ),
    show_envvar=True,
)


def look_options(command):
    """Add '--style', '--background' and '--no-visuals' to a command, in that order in '--help'."""
    command = click.option_panel(PANEL, options=["--style", "--background", "--no-visuals"])(command)
    for option in reversed((STYLE, BACKGROUND, NO_VISUALS)):
        command = option(command)
    return command


def visuals_params(no_visuals) -> dict:
    """'--no-visuals' as JSON-RPC params: sent only when it says something; absent, each file type decides."""
    return {"visuals": False} if no_visuals else {}


def look_params(kwargs: dict) -> dict:
    """The group as JSON-RPC params, taken out of a command's keyword arguments."""
    return {
        "style": kwargs.pop("style"),
        "background": kwargs.pop("background"),
        **visuals_params(kwargs.pop("no_visuals")),
    }
