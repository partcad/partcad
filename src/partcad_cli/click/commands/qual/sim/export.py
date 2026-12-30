#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc qual sim export`: what a simulation's run kept, of one type, or the state it started from or ended at.

A simulation leaves a record (docs/design/export-and-render.md, 3.2): the run
directory, holding what its plugin keeps - the model exactly as it was simulated,
the scene a simulator was started with - and the two states the run reports.
This hands them out: a kept type byte for byte, and a state as YAML or JSON,
written the way `pc qual test --simulation --before|--after` writes it. The run is
the one `pc qual test --simulation` makes, read back from the cache when nothing
it depends on has changed; an export judges nothing, so a validation that did
not hold is no failure of this command, and no receipt is written.
"""

import functools
import os
import typing

import rich_click as click

from partcad_utils import simulation_state

from .... import object_kind, workshop
from ....exported import kind_option_check, write_files
from ....impl_params import impl_param_option, impl_param_params
from ....parameters import param_option, param_params
from ....service import run

if typing.TYPE_CHECKING:
    from ....cli_context import CliContext

# '-I' as a simulation reads it: a parameter of the plugin, not of an analysis's implementation.
IMPL_PARAM_HELP = (
    "Set a parameter of the simulation plugin for this run, as <name>=<value>, and repeat it for several. Over "
    "what the simulation declares; 'pc sim params' lists them, and an unknown name is an error"
)


@click.command(
    help=(
        "Write what a simulation's run kept, of one type - the model as it was simulated, the scene the simulator "
        "was started with - or, as 'yaml' or 'json', the state it started from or ended at (--at). Runs the "
        "simulation if nothing of it is cached. A type the plugin does not keep is refused with the ones it does"
    )
)
@click.option("-P", "--package", help="Package to retrieve the object from", type=str, show_envvar=True)
@click.option("--assembly", "-a", is_flag=True, show_envvar=True, help=object_kind.flag_help("an assembly"))
@click.option("--scene", "-S", is_flag=True, show_envvar=True, help=object_kind.flag_help("a scene"))
@click.option(
    "-f",
    "--filter",
    "filter_name",
    help="Only the simulations whose name starts with this (as 'pc qual test --simulation -f')",
    type=str,
    default=None,
    metavar="NAME",
    show_envvar=True,
)
@click.option(
    "--plugin",
    help="Run with this simulation plugin, as '<package>:<name>', instead of the one each simulation names",
    type=str,
    show_envvar=True,
)
@click.option(
    "-t",
    "--type",
    "format_name",
    required=True,
    callback=kind_option_check,
    help="What to write: a type the plugin keeps ('mjcf', 'world'...), or 'yaml' or 'json' for a state",
    type=str,
    show_envvar=True,
)
@click.option(
    "--at",
    type=click.Choice(list(simulation_state.MOMENTS)),
    default=None,
    help="Which state a 'yaml' or a 'json' is of: 'before' the run, or 'after' it (the default)",
    show_envvar=True,
)
@click.option(
    "-O",
    "--output-dir",
    help="Write into the given directory instead of the current one",
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
    show_envvar=True,
)
@param_option
@functools.partial(impl_param_option, help=IMPL_PARAM_HELP)
@click.argument("object", type=str, required=True)  # The part, assembly or scene whose simulation to export from
@click.pass_obj
def cli(
    cli_ctx: "CliContext",
    package,
    assembly,
    scene,
    filter_name,
    plugin,
    format_name,
    at,
    output_dir,
    params,
    impl_params,
    object,
):
    """Ask the daemon for what the run kept, and write it here.

    The files are written as `<object>.<simulation>.<extension>`, and a state as
    `<object>.<simulation>.<at>.<type>`, under `-O` or the current directory:
    the daemon sends their bytes, and no path of its own. `-I` gives the
    plugin a parameter for this run, as its declaration names it (`pc sim
    params` lists them).
    """
    if assembly and scene:
        raise click.UsageError("OBJECT is an assembly or a scene, not both")
    result = run(
        cli_ctx,
        "qual.sim.export",
        {
            "package": package,
            "object": object,
            "assembly": assembly,
            "scene": scene,
            "filter": filter_name,
            "plugin": plugin,
            "format": format_name,
            # Only when said: a state's moment, and nothing for a kept type.
            **({"at": at} if at else {}),
            **param_params(params),
            **workshop.params(),
            **impl_param_params(impl_params),
        },
        needs_context=True,
    )
    write_files(result, format_name, os.path.abspath(output_dir) if output_dir else None)
