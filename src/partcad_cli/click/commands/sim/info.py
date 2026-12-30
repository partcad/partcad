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
        "Show everything about a simulation engine: which one and why, what it is -- its package, script, "
        "the format a scene reaches it in, what it runs in -- and every parameter it declares. With OBJECT, "
        "every simulation the object declares too. The engine is the one -e names, or the one OBJECT's "
        "simulation runs in. 'pc sim params' lists the parameters alone"
    )
)
@engine.sim_options
@click.pass_obj
def cli(cli_ctx: "CliContext", package, engine_name, filter_name, assembly, scene, as_json, object, params):
    """`sim.info`: the daemon describes it, and prints it unless `--json` is asked."""
    request = engine.sim_request(package, engine_name, filter_name, assembly, scene, object, params)
    engine.answer(cli_ctx, "sim.info", request, as_json)
