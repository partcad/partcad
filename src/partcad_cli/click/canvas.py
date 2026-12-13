#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The "canvas" options: what a picture or a video is drawn on, and how faithfully.

`--size`, `--quality` and `--reproducible/--no-reproducible`. Each is a field of
the render file types of `//builtin/render` - `size`, `quality`, `reproducible`
- overridden for one run (`docs/design/export-and-render.md`, 7.2): a PNG and a
video have a size, a JPEG and a video a quality, and a projection is drawn
through the exact hidden-line algorithm or the polygonal one. A file type that
reads one of them says so in its `reads:`; asked for one it does not read, a
run says so rather than handing it over to be ignored.

`--reproducible` is the `reproducible:` key of a file type, passed for one
command instead of written down, exactly as `--view` is its `viewport_origin`/
`viewport_up`. Left unset, the file type's own setting stands. The two
algorithms draw one geometry as different shapes and different numbers of them
-- one arc where the other has several short ones, an arc where the other has a
run of short lines -- which is why measuring a drawing means drawing it both
ways (see the `des-sketch-gen` skill).
"""

import rich_click as click

PANEL = "Canvas"

SIZE = click.option(
    "--size",
    help=(
        "The size of a picture or a video, by where it is going: reels (a video's default: also shorts, "
        "tiktok, story, vertical), portrait, square, pinterest, landscape (also youtube), 720p, 1080p, "
        "1440p, 4k, 4:3, 21:9 -- or WIDTHxHEIGHT (a picture's default is 512x512)"
    ),
    type=str,
    show_envvar=True,
)
QUALITY = click.option(
    "--quality",
    help=(
        "How much of the picture survives a JPEG's or a video's encoder, 0 to 100 (85 for a JPEG, 65 for a "
        "video, by default)"
    ),
    type=click.FloatRange(min=0, max=100),
    show_envvar=True,
)

REPRODUCIBLE_HELP = (
    "Draw the projection through the exact hidden-line algorithm (--reproducible) or the polygonal one "
    "(--no-reproducible) for this run: the 'reproducible' of a render file type in 'partcad.yaml'. "
    "Unset, the file type's own setting stands"
)


def reproducible_option(command):
    """Add `--reproducible/--no-reproducible` to a command that writes a projection."""
    return click.option(
        "--reproducible/--no-reproducible",
        "reproducible",
        default=None,
        help=REPRODUCIBLE_HELP,
        show_envvar=True,
    )(command)


def reproducible_params(value) -> dict:
    """The option as JSON-RPC params: nothing when it was not given, so the configuration stands."""
    return {} if value is None else {"reproducible": bool(value)}


def canvas_options(command):
    """Add '--size', '--quality' and '--reproducible/--no-reproducible' to a command, in that order in '--help'."""
    command = click.option_panel(PANEL, options=["--size", "--quality", "--reproducible"])(command)
    command = reproducible_option(command)
    for option in reversed((SIZE, QUALITY)):
        command = option(command)
    return command


def canvas_params(kwargs: dict) -> dict:
    """The group as JSON-RPC params, taken out of a command's keyword arguments."""
    return {
        "size": kwargs.pop("size"),
        "quality": kwargs.pop("quality"),
        **reproducible_params(kwargs.pop("reproducible")),
    }
