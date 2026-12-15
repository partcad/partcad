#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from ...analysis import analysis_command, analysis_options


@click.command(help="Run the computational fluid dynamics scenarios of a part and report their findings")
@analysis_options
@click.argument("object", type=str, required=True)  # The part to analyse
@click.pass_obj
def cli(
    cli_ctx,
    package,
    filter_name,
    implementation,
    remesh,
    no_remesh,
    output_dir,
    as_json,
    params,
    impl_params,
    object,
):
    """Ask the configured solver how the flow behaves through the part.

    The part is read as the fluid volume and says what its walls are in the
    scenarios of its own `cfd:` section; everything else about the run is
    `analysis_command`, shared with `pc cae fea`.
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
    )
