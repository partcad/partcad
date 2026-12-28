#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc ops deps add NAME LOCATION`: declare a dependency of a package.

What `pc add dep` was (`ops.deps.add`, see `Project.add_import`): LOCATION is a
path to a package, a git URL or a tarball URL, as `partcad.dependency_location`
reads it -- on the daemon, which is where a path is looked for; a git
dependency is added tracking a branch, with `revision:` pinned to the commit
that branch is at now.
"""

import typing
from typing import Any

import rich_click as click

from ....replacing import replace_option
from ....service import run

if typing.TYPE_CHECKING:
    from ....cli_context import CliContext


def add(
    cli_ctx: "CliContext", package: str, name: str, location: str, track, rel_path=None, replace: bool = False
) -> dict:
    request: dict[str, Any] = {"package": package or ".", "name": name, "location": location}
    if replace:
        request["replace"] = True
    if track:
        request["track"] = track
    if rel_path:
        request["relPath"] = rel_path
    result = run(cli_ctx, "ops.deps.add", request, needs_context=True)
    if result is None:
        raise click.ClickException("%s was not added" % name)
    click.echo("Added %s to %s" % (name, result.get("package")))
    return result


@click.command(
    help=(
        "Declare the dependency NAME of the package -P selects, at LOCATION: a path to a package that exists "
        "(relative to the package's directory; 'C:\\pkgs\\std' and 'C:/pkgs/std' are paths too), a git URL "
        "('https://...', 'ssh://...', 'git@host:org/repo.git', 'file://...') or the URL of a '.tar.gz' or '.tgz' "
        "tarball. A git dependency is added tracking a branch, with 'revision:' pinned to the commit that branch is "
        "at now; 'pc ops deps update' moves the pin from then on."
    )
)
@click.option("--package", "-P", type=str, default="", show_envvar=True, help="The package, when not this one")
@click.option(
    "--track", type=str, default=None, help="The branch of a git dependency to track: its default one if not given"
)
@click.option(
    "--rel-path",
    type=str,
    default=None,
    help="The directory within the git repository or tarball that holds the package ('relPath:')",
)
@replace_option(
    "NAME",
    help_text="Replace the dependency the package declares as NAME already; without this, one that is there is refused",
)
@click.argument("name", type=str)
@click.argument("location", type=str)
@click.pass_obj
def cli(cli_ctx: "CliContext", package, track, rel_path, replace, name, location):
    add(cli_ctx, package, name, location, track, rel_path, replace=replace)
