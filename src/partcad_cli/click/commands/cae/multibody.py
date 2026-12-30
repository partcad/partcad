#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc cae multibody` -- place an object in a world, switch the world on, and say what became of it.

One kind of analysis among the others (`partcad_utils.cae_kinds`), and unlike
them in what it leaves: a state before and a state after, pictures and a video
of the run, and no model. So it takes no `--remesh` and no `--output-dir`, and
`--json` prints the runs -- what each criterion came to, and both states --
where the others print their findings. The files of a run are `pc cae export
--multibody` and `pc cae render --multibody`.

It is the run. `pc qual test -f multibody` holds the object to its scenarios and
writes the receipt; `pc qual test --simulation`, which was how one was run before
a simulation was an analysis, still does both.
"""

import functools
import json
import typing

import rich_click as click

from ... import workshop
from ...analysis import analysis_options, subject_options, subject_param
from ...impl_params import impl_param_params
from ...parameters import param_params
from ...service import run

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.command(
    help=(
        "Run the multibody scenarios of a part, an assembly or a scene: each places it in a world, runs the world in "
        "an engine, and says whether the scenario's criteria hold over the state it ended in"
    )
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    show_envvar=True,
    help="Print the runs as a JSON array: each scenario's, with what became of its criteria ('validation'), the states "
    "'before' and 'after' it, everything the engine answered ('result') and where its pictures and its video are. "
    "The exit status is the verdict",
)
@functools.partial(analysis_options, without=("remesh", "no_remesh", "output_dir", "as_json", "whole"))
@functools.partial(subject_options, analysis="multibody")
@click.argument("object", type=str, required=True)  # The part, the assembly or the scene to run
@click.pass_obj
def cli(
    cli_ctx: "CliContext", package, filter_name, implementation, as_json, params, impl_params, object, assembly, scene
):
    """`cae.analyze` of `multibody`: the daemon runs each scenario, and says what came of it unless `--json` is asked."""
    result = run(
        cli_ctx,
        "cae.analyze",
        {
            "analysis": "multibody",
            "package": package,
            "object": object,
            "scenario": filter_name,
            **subject_param(("multibody",), assembly, scene),
            **param_params(params),
            **workshop.params(),
            **impl_param_params(impl_params),
            "implementation": implementation,
            "json": as_json,
        },
        needs_context=True,
    )
    if as_json:
        click.echo(json.dumps((result or {}).get("analyses") or [], indent=2, default=str))
    if result and result.get("failed"):
        # Each one's reason is in the log already, said by the daemon.
        raise click.ClickException(
            "%d of %d multibody scenario(s) did not run" % (result["failed"], result.get("total", 0))
        )
    if result and not result.get("ok", True):
        raise SystemExit(1)
