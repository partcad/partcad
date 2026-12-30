#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc cae export`: the files an analysis's run kept, of one type, byte for byte.

An analysis leaves a record (docs/design/export-and-render.md, 3.2): the model
`pc cae fea` writes, and what the solver wrote in its own formats that the
implementation keeps - CalculiX's deck and results, OpenFOAM's case. This hands
those out, for the next tool: ParaView, the solver run again by hand, a report.
The run is the one `pc cae <analysis>` makes, read back from the cache when
nothing it depends on has changed; and an export judges nothing, so a finding
of the analysis is no failure of this command.
"""

import os
import typing

import rich_click as click

from partcad_utils import simulation_state

from ... import workshop
from ...analysis import chosen_kinds, kind_options, subject_options, subject_param
from ...exported import kind_option_check, write_files
from ...impl_params import impl_param_option, impl_param_params
from ...parameters import param_option, param_params
from ...service import run

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.command(
    help=(
        "Write the files an analysis's run kept, of one type - the solver's own deck, mesh or results - byte for "
        "byte, running the analysis if nothing of it is cached. A type the implementation does not keep is refused "
        "with the ones it does"
    )
)
@kind_options("Export from")
@click.option("-P", "--package", help="Package to retrieve the object from", type=str, show_envvar=True)
@click.option(
    "-f",
    "--filter",
    "filter_name",
    help="Only the scenario declared under this name",
    type=str,
    default=None,
    metavar="NAME",
    show_envvar=True,
)
@click.option(
    "--point",
    help="Only this point of a sweep, by the name its results have ('yaw=45'), instead of each of them",
    type=str,
    default=None,
    metavar="NAME",
    show_envvar=True,
)
@click.option(
    "-i",
    "--implementation",
    help="Who runs the analysis, as '<package>:<file type>', for this run (as on 'pc cae fea')",
    type=str,
    show_envvar=True,
)
@click.option(
    "-t",
    "--type",
    "format_name",
    required=True,
    callback=kind_option_check,
    help="The type of file the implementation keeps to write: 'inp', 'frd', 'msh', a case directory's name...",
    type=str,
    show_envvar=True,
)
@click.option(
    "-O",
    "--output-dir",
    help="Write into the given directory instead of the current one",
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
    show_envvar=True,
)
@click.option(
    "--at",
    type=click.Choice(list(simulation_state.MOMENTS)),
    default=None,
    help="With '--multibody', which state a 'yaml' or a 'json' is of: 'before' the run, or 'after' it (the default)",
    show_envvar=True,
)
@subject_options
@param_option
@impl_param_option
@click.argument("object", type=str, required=True)  # The object whose analysis to export from
@click.pass_obj
def cli(
    cli_ctx: "CliContext",
    package,
    filter_name,
    point,
    implementation,
    format_name,
    output_dir,
    params,
    impl_params,
    object,
    assembly=False,
    scene=False,
    at=None,
    **kinds,
):
    """Ask the daemon for what the run kept, and write it here.

    With none of the flags that name an analysis, every one the object declares
    (see `pc cae render`). The files are written as
    `<part>.<analysis>.<scenario>.<extension>` - or as a directory of that name
    for a type kept as several files or as a directory - under `-O` or the
    current directory: the daemon sends their bytes, and no path of its own.
    """
    # Each a flag, as 'pc qual test' chooses its subtypes.
    analyses = chosen_kinds(kinds)
    result = run(
        cli_ctx,
        "cae.export",
        {
            "package": package,
            "object": object,
            "analyses": analyses,
            "scenario": filter_name,
            **subject_param(analyses, assembly, scene),
            "implementation": implementation,
            "format": format_name,
            **({"point": point} if point else {}),
            # Only when said: a moment of a run in a world, which an analysis of a solid has none of.
            **({"at": at} if at else {}),
            **param_params(params),
            **workshop.params(),
            **impl_param_params(impl_params),
        },
        needs_context=True,
    )
    write_files(result, format_name, os.path.abspath(output_dir) if output_dir else None)
