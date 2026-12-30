#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc ops deps update [NAME...]`: move tracked dependencies to the tip of their branches.

What `pc update` was (`ops.deps.update`, see `partcad.actions.package.update`):
each git dependency that says `track: <branch>` has its `revision:` rewritten to
the commit that branch is at now, and the dependencies are fetched again. Of the
package `-P` selects -- only the NAMEs given, when any are -- or with `--all` of
every package of the workspace. Only those dependencies are fetched; with
`--recursive`, everything below them too, which is what `pc update` always did.
"""

import typing
from typing import Any

import rich_click as click

from ....service import run

if typing.TYPE_CHECKING:
    from ....cli_context import CliContext


def update(cli_ctx: "CliContext", package, names, everything: bool, recursive: bool = False) -> dict:
    request: dict[str, Any] = {"all": True} if everything else {"package": package or "."}
    if names:
        request["names"] = list(names)
    if recursive:
        request["recursive"] = True
    result = run(cli_ctx, "ops.deps.update", request, span_name="update", needs_context=True)
    if result is None:
        raise click.ClickException("Nothing was updated")
    return result


RECURSIVE_HELP = (
    "Fetch again everything the dependencies import as well, and what that imports, rather than the dependencies "
    "alone; with --all, every package of the tree"
)


@click.command(
    help=(
        "Move each tracked dependency of the package -P selects -- only NAME..., when given -- to the newest "
        "commit of its branch: its 'revision:' in partcad.yaml is rewritten, and those dependencies are fetched "
        "again. --all moves every tracked dependency of the workspace. What the dependencies import in turn is "
        "left as it was downloaded, unless --recursive."
    )
)
@click.option("--package", "-P", type=str, default="", show_envvar=True, help="The package, when not this one")
@click.option("--all", "everything", is_flag=True, help="Every tracked dependency of every package of the workspace")
@click.option("--recursive", "-r", is_flag=True, help=RECURSIVE_HELP)
@click.argument("names", type=str, nargs=-1)
@click.pass_obj
def cli(cli_ctx: "CliContext", package, everything, recursive, names):
    if everything and (package or names):
        raise click.UsageError("--all is every dependency of every package: give it alone")
    update(cli_ctx, package, names, everything, recursive)
