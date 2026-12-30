#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc cae render`: a picture of an analysis's result, drawn from its record.

A `png` or a `jpeg` is the coloured result with its legend - what it is of,
whether the test failed, whether the material did, and the scale - a `glb` the
coloured model itself, and a video a mode swinging, a transient playing its
steps, or one step turning (docs/design/export-and-render.md, 5.1 and 4.1).
`--field`, `--range`, `--deformation` and `--step` say what is coloured, over
what, how far moved, and of which step or mode. The run is
the one `pc cae <analysis>` makes, read back from the cache when nothing it
depends on has changed: drawing it from elsewhere, at another size or cut by a
section runs nothing again. A render judges nothing, so a finding is what its
legend says and no failure of this command.
"""

import os
import typing

import rich_click as click

from ... import workshop
from ...analysis import chosen_kinds, kind_options, subject_options, subject_param
from ...canvas import NO_CREDIT, QUALITY, SIZE, credit_params
from ...cut import cut_options, cut_params
from ...data import data_params, field_data_options
from ...exported import Growing, write_renders
from ...impl_params import impl_param_option, impl_param_params
from ...look import RESULT_BACKGROUND, STYLE
from ...moment import moment_options, moment_params, step_options, step_params
from ...parameters import param_option, param_params
from ...service import run
from ...video import result_video_options, result_video_params
from ...viewport import camera_options, camera_params

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.command(
    help=(
        "Draw an analysis's result from its record: as 'png' or 'jpeg', the coloured result with its legend - "
        "whether the test and the material failed, and the colour bar's numbers - as 'glb' the coloured model "
        "itself, and as a video ('webm', 'mp4', ...) a mode swinging, a transient's steps or the part turning. "
        "'--field', '--range', '--deformation' and '--step' choose what is coloured. Runs the analysis only if "
        "nothing of it is cached; another viewpoint, size, field or section draws again and solves nothing"
    )
)
@kind_options("Render")
@click.option("-P", "--package", help="Package to retrieve the object from", type=str, show_envvar=True)
@click.option(
    "-f",
    "--filter",
    "filter_name",
    help="Only the scenario declared under this name",
    type=str,
    default=None,
    metavar="NAME",
    show_envvar=True,
)
@click.option(
    "--point",
    help="Only this point of a sweep, by the name its results have ('yaw=45'), instead of each of them",
    type=str,
    default=None,
    metavar="NAME",
    show_envvar=True,
)
@click.option(
    "-i",
    "--implementation",
    help="Who runs the analysis, as '<package>:<file type>', for this run (as on 'pc cae fea')",
    type=str,
    show_envvar=True,
)
@click.option(
    "-t",
    "--type",
    "format_name",
    required=True,
    help="What to draw: 'png' or 'jpeg' (the result and its legend), 'glb' (the coloured model), a video "
    "('webm', 'mp4', 'mkv', ...), or a type a package declares under 'analysis: render:', as '<package>:<type>' or "
    "with '-e'",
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
    help="Package whose 'analysis: render:' section the file type is also read from",
    type=str,
    show_envvar=True,
)
@camera_options
@cut_options
@STYLE
@RESULT_BACKGROUND
@SIZE
@QUALITY
@NO_CREDIT
@field_data_options
@step_options
@moment_options
@result_video_options
@subject_options
@param_option
@impl_param_option
@click.argument("object", type=str, required=True)  # The object whose analysis to render
@click.pass_obj
def cli(cli_ctx: "CliContext", package, filter_name, point, implementation, format_name, output_dir,
        options_package, params, impl_params, object, assembly=False,
        scene=False, **kwargs):  # fmt: skip
    """Ask the daemon for the picture of each scenario's result, and write it here.

    With none of the flags that name an analysis, every one the object declares:
    how it warps among them only where it has a `warpage:` section, since every
    filament print can be asked, and what it does in a world only where it
    declares nothing else, since what a run leaves is drawn on its own
    (`--multibody`). Each is written as `<part>.<analysis>.<scenario>.<extension>`
    under `-O` or the current directory - and each point of a sweep as
    `<part>.<analysis>.<scenario>.<point>.<extension>`: the daemon sends the bytes, and no path
    of its own.
    """
    analyses = chosen_kinds(kwargs)
    request = {
        "package": package,
        "object": object,
        "analyses": analyses,
        "scenario": filter_name,
        "point": point,
        **subject_param(analyses, assembly, scene),
        "implementation": implementation,
        "format": format_name,
        "options_package": options_package,
        **camera_params(kwargs),
        **cut_params(kwargs),
        **data_params(kwargs),
        **step_params(kwargs),
        **moment_params(kwargs),
        **result_video_params(kwargs),
        **credit_params(kwargs.pop("no_credit")),
        **param_params(params),
        **workshop.params(),
        **impl_param_params(impl_params),
    }
    for key in ("style", "background", "size", "quality"):
        value = kwargs.pop(key)
        if value is not None:
            request[key] = value
    request = {key: value for key, value in request.items() if value is not None}
    extra = {}
    growing = None
    if analyses == ["multibody"]:
        # A video of a run drawn beside it is written here as it grows, as 'pc
        # qual sim render' writes it.
        request["live"] = True
        growing = Growing(os.path.abspath(output_dir) if output_dir else None)
        extra = {"on_event": growing.event, "closing": growing.closing}
    try:
        result = run(cli_ctx, "cae.render", request, needs_context=True, **extra)
    finally:
        if growing is not None:
            growing.close()
    write_renders(result, os.path.abspath(output_dir) if output_dir else None)
