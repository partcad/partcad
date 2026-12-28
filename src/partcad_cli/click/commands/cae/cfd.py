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


@click.command(help="Run the computational fluid dynamics scenarios of a part or an assembly and report their findings")
@analysis_options
@functools.partial(subject_options, analysis="cfd")
@click.argument("object", type=str, required=True)  # The part or the assembly to analyse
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
    assembly=False,
):
    """Ask the configured solver how the flow behaves through the object, or around it.

    Each scenario of its `cfd:` section says where the fluid is (`domain:`): a
    part is the fluid volume itself unless it says otherwise, and an assembly
    always does. Everything else about the run is `analysis_command`, shared
    with `pc cae fea`.
    """
    analysis_command(
        cli_ctx,
        "cfd",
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
        assembly=assembly,
        whole=whole,
    )
