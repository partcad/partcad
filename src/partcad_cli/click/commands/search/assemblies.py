import typing

import rich_click as click

from ... import fast_only
from ...search_scope import each_package_option, recursive_option
from ...service import run

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.command(help="Search assemblies by keyword")
@recursive_option
@each_package_option
@fast_only.option()
@click.option(
    "--package",
    "-P",
    type=str,
    default="//",
    show_envvar=True,
    help=(
        "Package to search the assemblies in, defaults to '//'(the root package). "
        "'<package>...' searches that package and every package below it"
    ),
)
@click.option(
    "-k",
    "--keyword",
    help="Search and filter assemblies using the specified keyword",
    type=str,
)
@click.option(
    "-i",
    "--interface",
    "interface",
    type=str,
    help=(
        "Search for the assemblies that implement this interface, or anything derived from it. "
        "A bare name is the one this package declares; '//package:name' is any other"
    ),
    show_envvar=True,
)
@click.pass_obj
def cli(
    cli_ctx: "CliContext",
    recursive: bool,
    each_package: bool,
    fast_only: bool,
    package: str,
    keyword: str,
    interface: str,
) -> None:
    if not keyword and not interface:
        raise click.UsageError("Nothing to search for: pass --keyword, --interface, or both")
    run(
        cli_ctx,
        "search.objects",
        {
            "kind": "assemblies",
            "package": package,
            "recursive": recursive,
            "each_package": each_package,
            "fast_only": fast_only,
            "keyword": keyword,
            "interface": interface,
        },
        needs_context=True,
    )
