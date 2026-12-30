#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import typing

import rich_click as click

from ... import engine

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.command(
    help=(
        "Show everything about an analysis: which implementation runs it and why that one, what that "
        "implementation is -- its package, script, model format, what it reads and runs in -- and every "
        "parameter it declares. With OBJECT, its scenarios of the analysis too, each with its "
        "conditions and parameters. 'pc cae params' lists the parameters alone"
    )
)
@engine.cae_options
@click.pass_obj
def cli(
    cli_ctx: "CliContext",
    package,
    implementation,
    filter_name,
    as_json,
    analysis,
    object,
    params,
    assembly=False,
    scene=False,
):
    """`cae.info`: the daemon describes it, and prints it unless `--json` is asked."""
    engine.answer(
        cli_ctx,
        "cae.info",
        engine.cae_request(package, implementation, filter_name, analysis, object, params, assembly, scene),
        as_json,
    )
