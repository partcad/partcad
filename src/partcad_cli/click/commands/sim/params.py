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
        "List the parameters of a simulation engine -- what a simulation's 'params:' sets -- with each one's "
        "type, default, bounds or allowed values, and description where declared. The engine is the one -e "
        "names, or the one OBJECT's simulation runs in. 'pc sim info' says everything else about it"
    )
)
@engine.sim_options
@click.pass_obj
def cli(cli_ctx: "CliContext", package, engine_name, filter_name, assembly, scene, as_json, object, params):
    """`sim.params`: the daemon reads the declaration, and prints it unless `--json` is asked."""
    request = engine.sim_request(package, engine_name, filter_name, assembly, scene, object, params)
    engine.answer(cli_ctx, "sim.params", request, as_json)
