#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc qual sim render`: a simulation's run, drawn from what it left.

A `png` or a `jpeg` is the run on one sheet - its description, the picture
before and the one after with an arrow between them, and whether its validation
held - or with `--at` one frame of it; a video type is the run's recording,
trimmed to `--from` and `--to` and encoded again (docs/design/export-and-render.md,
5.2 and 4.4). The run is the one `pc qual test --simulation` makes, read back from
the cache when nothing it depends on has changed: nothing is simulated again. A
recording is from one viewpoint at one size, so another viewpoint, a section or
a look is refused, saying which viewpoint it is from.

A plugin that writes its poses (`feed: poses`) has its run drawn by PartCAD, from
any viewpoint (`--view`), at any size and over any stretch, afterwards and without
running it again. A video of such a run made now is drawn as it goes, and grows
here while it does (`Growing`); a run that fails halfway leaves the video of what
ran, and the command fails.
"""

import functools
import os
import typing

import rich_click as click

from .... import object_kind, workshop
from ....canvas import NO_CREDIT, QUALITY, SIZE, credit_params
from ....cut import cut_options, cut_params
from ....data import data_params, run_data_options
from ....exported import Growing, write_renders
from ....impl_params import impl_param_option, impl_param_params
from ....look import RUN_BACKGROUND, STYLE
from ....moment import moment_options, moment_params
from ....parameters import param_option, param_params
from ....service import run
from ....video import CODEC, PRESETS, RUN_FPS
from ....viewport import camera_options, camera_params
from .export import IMPL_PARAM_HELP

if typing.TYPE_CHECKING:
    from ....cli_context import CliContext


@click.command(
    help=(
        "Draw a simulation's run from what it left: as 'png' or 'jpeg' its sheet - the description, before and "
        "after, whether the validation held - or one frame (--at); as 'webm', 'mp4' or another video type its "
        "recording, trimmed (--from, --to). A run whose plugin writes its poses is drawn by PartCAD, from any "
        "viewpoint (--view), at any size, a video of it growing as the run goes. Runs the simulation only if "
        "nothing of it is cached"
    )
)
@click.option("-P", "--package", help="Package to retrieve the object from", type=str, show_envvar=True)
@click.option("--assembly", "-a", is_flag=True, show_envvar=True, help=object_kind.flag_help("an assembly"))
@click.option("--scene", "-S", is_flag=True, show_envvar=True, help=object_kind.flag_help("a scene"))
@click.option(
    "-f",
    "--filter",
    "filter_name",
    help="Only the simulations whose name starts with this (as 'pc qual test --simulation -f')",
    type=str,
    default=None,
    metavar="NAME",
    show_envvar=True,
)
@click.option(
    "--plugin",
    help="Run with this simulation plugin, as '<package>:<name>', instead of the one each simulation names",
    type=str,
    show_envvar=True,
)
@click.option(
    "-t",
    "--type",
    "format_name",
    required=True,
    help="What to draw: 'png' or 'jpeg' (the sheet, or a frame with --at), a video type ('webm', 'mp4', ...), "
    "or a type a package declares under 'analysis: multibody: render:'",
    type=str,
    show_envvar=True,
)
@click.option(
    "-O",
    "--output-dir",
    help="Write into the given directory instead of the current one",
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
    show_envvar=True,
)
@click.option(
    "-e",
    "--options-package",
    help="Package whose 'analysis: multibody: render:' section the file type is also read from",
    type=str,
    show_envvar=True,
)
@camera_options
@cut_options
@STYLE
@RUN_BACKGROUND
@SIZE
@QUALITY
@NO_CREDIT
@run_data_options
@moment_options
@click.option(
    "--preset",
    type=click.Choice(PRESETS),
    help="How long a video's encoding takes against how large it comes out ('medium' by default)",
    show_envvar=True,
)
@RUN_FPS
@CODEC
@param_option
@functools.partial(impl_param_option, help=IMPL_PARAM_HELP)
@click.argument("object", type=str, required=True)  # The part, assembly or scene whose simulation to render
@click.pass_obj
def cli(cli_ctx: "CliContext", package, assembly, scene, filter_name, plugin, format_name, output_dir, options_package, params,
        impl_params, object, **kwargs):  # fmt: skip
    """Ask the daemon for each run's picture or video, and write it here.

    Each is written as `<object>.<simulation>.<extension>` - with `--at`,
    `<object>.<simulation>.<at>.<extension>` - under `-O` or the current
    directory: the daemon sends the bytes, and no path of its own.
    """
    if assembly and scene:
        raise click.UsageError("OBJECT is an assembly or a scene, not both")
    request = {
        "package": package,
        "object": object,
        "assembly": assembly,
        "scene": scene,
        "filter": filter_name,
        "plugin": plugin,
        "format": format_name,
        "options_package": options_package,
        **camera_params(kwargs),
        **cut_params(kwargs),
        **data_params(kwargs),
        **moment_params(kwargs),
        **credit_params(kwargs.pop("no_credit")),
        **param_params(params),
        **workshop.params(),
        **impl_param_params(impl_params),
    }
    for key in ("style", "background", "size", "quality", "preset", "fps", "codec"):
        value = kwargs.pop(key)
        if value is not None:
            request[key] = value
    # Told of the feed as it lands: a video the daemon draws beside its run is
    # written here as it grows, and an older daemon says nothing of it.
    request["live"] = True
    growing = Growing(os.path.abspath(output_dir) if output_dir else None)
    try:
        result = run(
            cli_ctx,
            "qual.sim.render",
            {key: value for key, value in request.items() if value is not None},
            needs_context=True,
            on_event=growing.event,
            # A first Ctrl-C waits for the video of what ran to be closed; a second leaves.
            closing=growing.closing,
        )
    finally:
        growing.close()
    write_renders(result, os.path.abspath(output_dir) if output_dir else None)
