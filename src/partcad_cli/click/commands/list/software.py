#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import typing

import rich_click as click

from ...exclude import exclude_option, exclude_params
from ...service import run

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.command(
    help="List available software. PACKAGE may end in '...' to reach every package below it",
)
@click.option(
    "-r",
    "--recursive",
    "recursive",
    is_flag=True,
    help="Recursively process all imported packages (older spelling of '<package>...')",
    show_envvar=True,
)
@exclude_option
@click.argument("package", type=str, required=False, default=".")  # help='Package to retrieve the object from'
@click.pass_obj
def cli(cli_ctx: "CliContext", recursive: bool, exclude, package: str) -> None:
    run(
        cli_ctx,
        "list.objects",
        {"kind": "software", "package": package, "recursive": recursive, **exclude_params(exclude)},
        needs_context=True,
    )
