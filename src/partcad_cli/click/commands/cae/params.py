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
        "List the parameters of the implementation an analysis runs under -- the names '-I/--impl-param' "
        "takes -- with each one's type, default, bounds or allowed values, and description where declared. "
        "Without -i, the implementation 'pc cae ANALYSIS' would run: OBJECT's scenario's own, or the "
        "configured default. 'pc cae info' says everything else about it"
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
    """`cae.params`: the daemon reads the declaration, and prints it unless `--json` is asked."""
    engine.answer(
        cli_ctx,
        "cae.params",
        engine.cae_request(package, implementation, filter_name, analysis, object, params, assembly, scene),
        as_json,
    )
