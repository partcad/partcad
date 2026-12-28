#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import json
import typing

import rich_click as click

from .. import object_kind
from ..parameters import param_option, param_params
from ..service import run

if typing.TYPE_CHECKING:
    from ..cli_context import CliContext


@click.command(
    help=(
        "List the parameters an object declares -- what '-p <name>=<value>' and '<object>;<name>=<value>' set -- "
        "with each one's type, default, bounds or allowed values, and description where declared. "
        "'pc info' says everything else about the object. " + object_kind.LOOKED_UP + "."
    ),
)
@click.option("-P", "--package", type=str, help="Package to retrieve the object from", show_envvar=True)
@click.option("-i", "--interface", is_flag=True, help=object_kind.flag_help("an interface"), show_envvar=True)
@click.option("-a", "--assembly", is_flag=True, help=object_kind.flag_help("an assembly"), show_envvar=True)
@click.option("-s", "--sketch", is_flag=True, help=object_kind.flag_help("a sketch"), show_envvar=True)
@click.option("-S", "--scene", is_flag=True, help=object_kind.flag_help("a scene"), show_envvar=True)
@click.option("--json", "as_json", is_flag=True, help="Print the parameters as a JSON object", show_envvar=True)
@param_option
@click.argument("object", type=str)
@click.pass_obj
def cli(cli_ctx: "CliContext", package, interface, assembly, sketch, scene, as_json, params, object):
    """`params.object`: the daemon reads the declaration, and prints it unless `--json` is asked."""
    result = run(
        cli_ctx,
        "params.object",
        {
            "package": package,
            "interface": interface,
            "assembly": assembly,
            "sketch": sketch,
            "scene": scene,
            "object": object,
            **param_params(params),
            "json": as_json,
        },
        needs_context=True,
    )
    if result is None:
        raise click.ClickException("No object was found")
    if as_json:
        click.echo(json.dumps(result, indent=2, default=str))
