#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The options and the request of the four commands that describe an engine.

`pc cae info` and `pc cae params` describe the implementation an analysis runs
under, and `pc sim info` and `pc sim params` the engine a simulation runs in.
Each pair asks the same question twice -- everything about it, and the
parameters alone -- so each pair shares one set of options and one request, and
`--json` prints the daemon's answer as it is, where a person gets the daemon's
log.
"""

import json
import typing

import rich_click as click

from partcad_utils import impl_params

from .analysis import subject_options, subject_param
from .parameters import param_option, param_params
from .service import run

if typing.TYPE_CHECKING:
    from .cli_context import CliContext

_PACKAGE = click.option("-P", "--package", help="Package to retrieve OBJECT from", type=str, show_envvar=True)
_JSON = click.option("--json", "as_json", is_flag=True, help="Print the answer as a JSON object", show_envvar=True)

_CAE_OPTIONS = (
    _PACKAGE,
    click.option(
        "-i",
        "--implementation",
        help="The implementation, as '<package>:<file type>' or '<package>' for the file type named after ANALYSIS",
        type=str,
        show_envvar=True,
    ),
    click.option(
        "-f",
        "--filter",
        "filter_name",
        help="With OBJECT, the scenario whose 'implementation:' to read (the first, without it)",
        type=str,
        metavar="NAME",
        show_envvar=True,
    ),
    _JSON,
    click.argument("analysis", type=click.Choice(impl_params.ANALYSES)),
    click.argument("object", type=str, required=False),
)

_SIM_OPTIONS = (
    _PACKAGE,
    click.option(
        "-e",
        "--engine",
        "engine_name",
        help="The engine, as '<package>:<name>' of its package's 'analysis:' section",
        type=str,
        show_envvar=True,
    ),
    click.option(
        "-f",
        "--filter",
        "filter_name",
        help="With OBJECT, the simulation ('qual: sim:') whose engine to read (the first, without it)",
        type=str,
        metavar="NAME",
        show_envvar=True,
    ),
    click.option("--assembly", "-a", is_flag=True, show_envvar=True, help="OBJECT is an assembly"),
    click.option("--scene", "-S", is_flag=True, show_envvar=True, help="OBJECT is a scene"),
    _JSON,
    click.argument("object", type=str, required=False),
)


def _apply(options, command):
    # Reversed because click reverses what it collected: '--help' reads in this order.
    for option in reversed(options):
        command = option(command)
    return command


def cae_options(command):
    """The options of 'pc cae info' and 'pc cae params', '-p' for OBJECT's own parameters among them."""
    return _apply(_CAE_OPTIONS, subject_options(param_option(command)))


def sim_options(command):
    """The options of 'pc sim info' and 'pc sim params', '-p' for OBJECT's own parameters among them."""
    return _apply(_SIM_OPTIONS, param_option(command))


def answer(cli_ctx: "CliContext", method: str, request: dict, as_json: bool):
    """Ask the daemon, and print the answer as JSON when '--json' asked; the daemon logs it otherwise."""
    result = run(cli_ctx, method, {**request, "json": as_json}, needs_context=True)
    if result is None:
        raise click.ClickException("Nothing was found to describe")
    if as_json:
        click.echo(json.dumps(result, indent=2, default=str))
    return result


def cae_request(package, implementation, filter_name, analysis, object, params=(), assembly=False, scene=False) -> dict:
    return {
        "analysis": analysis,
        "package": package,
        "object": object,
        "scenario": filter_name,
        **subject_param((analysis,), assembly, scene),
        "implementation": implementation,
        **param_params(params),
    }


def sim_request(package, engine, filter_name, assembly, scene, object, params=()) -> dict:
    if assembly and scene:
        raise click.UsageError("OBJECT is an assembly or a scene, not both")
    if not engine and not object:
        raise click.UsageError("Name an engine with '-e <package>:<name>', or an object that declares a simulation")
    return {
        "package": package,
        "engine": engine,
        "object": object,
        "simulation": filter_name,
        "assembly": assembly,
        "scene": scene,
        **param_params(params),
    }
