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


@click.command(help="Run the finite element analysis scenarios of a part and report their findings")
@analysis_options
@functools.partial(subject_options, analysis="fea")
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
    """Ask the configured solver how the part holds up under what it carries.

    The part says what holds it and what it carries in the scenarios of its
    own `fea:` section; everything else about the run is `analysis_command`,
    shared with `pc cae cfd`.
    """
    analysis_command(
        cli_ctx,
        "fea",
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
