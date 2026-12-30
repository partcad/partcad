#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#
"""`pc update`: what `pc ops deps update --all` is called now, kept so that it goes on working.

Hidden from the help: the command to learn is `pc ops deps update`, which this
says before doing what that does -- every tracked dependency of the workspace
moved to the tip of its branch, then the workspace's dependencies fetched again,
and with `-r` everything below them too.
"""

import typing

import rich_click as click

from .ops.deps.update import RECURSIVE_HELP, update

if typing.TYPE_CHECKING:
    from ..cli_context import CliContext


@click.command(
    hidden=True,
    help="Move every tracked dependency to the newest commit of its branch: 'pc ops deps update --all'.",
)
@click.option("--recursive", "-r", is_flag=True, help=RECURSIVE_HELP)
@click.pass_obj
def cli(cli_ctx: "CliContext", recursive):
    click.echo("'pc update' is 'pc ops deps update --all%s' now" % (" -r" if recursive else ""), err=True)
    result = update(cli_ctx, None, (), True, recursive)
    click.echo("Successfully updated %d packages" % (result.get("count") or 0))
