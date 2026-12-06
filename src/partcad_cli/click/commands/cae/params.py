#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import json

import rich_click as click

from partcad_utils import impl_params

from ...service import run


@click.command(
    help=(
        "List the parameters of the implementation an analysis runs under -- the names '-I/--impl-param' "
        "takes -- with each one's type, default, bounds or allowed values, and description where declared. "
        "Without -i, the implementation 'pc cae ANALYSIS' would run: OBJECT's scenario's own, or the "
        "configured default"
    )
)
@click.option("-P", "--package", help="Package to retrieve OBJECT from", type=str, show_envvar=True)
@click.option(
    "-i",
    "--implementation",
    help="The implementation, as '<package>:<file type>' or '<package>' for the file type named after ANALYSIS",
    type=str,
    show_envvar=True,
)
@click.option(
    "-f",
    "--filter",
    "filter_name",
    help="With OBJECT, the scenario whose 'implementation:' to read (the first, without it)",
    type=str,
    metavar="NAME",
    show_envvar=True,
)
@click.option("--json", "as_json", is_flag=True, help="Print the parameters as a JSON object", show_envvar=True)
@click.argument("analysis", type=click.Choice(impl_params.ANALYSES))
@click.argument("object", type=str, required=False)
@click.pass_obj
def cli(cli_ctx, package, implementation, filter_name, as_json, analysis, object):
    """`cae.parameters`: the daemon reads the declaration, and prints it unless `--json` is asked."""
    result = run(
        cli_ctx,
        "cae.parameters",
        {
            "analysis": analysis,
            "package": package,
            "object": object,
            "scenario": filter_name,
            "implementation": implementation,
            "json": as_json,
        },
        needs_context=True,
    )
    if result is None:
        raise click.ClickException("No implementation was found")
    if as_json:
        click.echo(json.dumps(result, indent=2))
