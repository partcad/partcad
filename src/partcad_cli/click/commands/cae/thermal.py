#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import functools
import typing

import rich_click as click

from ...analysis import analysis_command, analysis_options, subject_options

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.command(help="Run the heat transfer analysis scenarios of a part and report their findings")
@analysis_options
@functools.partial(subject_options, analysis="thermal")
@click.argument("object", type=str, required=True)  # The part to analyse
@click.pass_obj
def cli(
    cli_ctx: "CliContext",
    package,
    filter_name,
    implementation,
    remesh,
    no_remesh,
    output_dir,
    as_json,
    whole,
    params,
    impl_params,
    object,
):
    """Ask the configured solver how hot the part gets, heated and cooled as it is.

    The part says where it is held at a temperature, heated and cooled in the
    scenarios of its own `thermal:` section; everything else about the run is
    `analysis_command`, shared with `pc cae fea`.
    """
    analysis_command(
        cli_ctx,
        "thermal",
        package,
        filter_name,
        implementation,
        output_dir,
        as_json,
        params,
        object,
        impl_params,
        remesh=remesh,
        no_remesh=no_remesh,
        whole=whole,
    )
