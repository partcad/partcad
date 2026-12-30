#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import functools
import typing

import rich_click as click

from ...analysis import SCENARIO_OPTIONS, analysis_command, analysis_options, subject_options

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.command(help="Find how far a printed part warps, and hold each face and edge to its design's tolerance")
@functools.partial(analysis_options, without=SCENARIO_OPTIONS)
@functools.partial(subject_options, analysis="warpage")
@click.argument("object", type=str, required=True)  # The part to analyse
@click.pass_obj
def cli(
    cli_ctx: "CliContext",
    package,
    implementation,
    output_dir,
    as_json,
    whole,
    params,
    impl_params,
    object,
):
    """Ask the configured solver how far the print comes off the bed from its design.

    For any part printed on a filament printer ('manufacturing: fff:'), which
    says what it is printed at there: nothing about the print is an option here.
    Everything else about the run is `analysis_command`, shared with `pc cae fea`.
    """
    analysis_command(
        cli_ctx,
        "warpage",
        package,
        None,
        implementation,
        output_dir,
        as_json,
        params,
        object,
        impl_params,
        whole=whole,
    )
