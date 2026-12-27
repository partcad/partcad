#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import json
from typing import List

import rich_click as click

from partcad_utils import garage

from ...cli_context import CliContext
from ...service import run


@click.command(
    help=(
        "Find suppliers of what an object is procured as. What is built is looked for as what it is made of "
        "rather than as itself, as chosen in the IDE's Build vs Buy tab and saved on this machine"
    )
)
@click.option(
    "--json",
    "-j",
    "api",
    help="Produce JSON output",
    is_flag=True,
    show_envvar=True,
)
@click.option(
    "--qos",
    help="Requested quality of service",
    show_envvar=True,
)
@click.option(
    "--provider",
    help="Provider to use",
    show_envvar=True,
)
@click.option(
    "--list",
    "list_only",
    help=(
        "List the providers each item would be looked for at, in the order they would be asked, without asking "
        "any of them. Whether one of them has the item is not known"
    ),
    is_flag=True,
    show_envvar=True,
)
@click.option(
    "--recursive",
    "-r",
    help="Break every assembly down to its parts, instead of stopping at the assemblies that can be supplied assembled",
    is_flag=True,
    show_envvar=True,
)
@click.option(
    "--ignore-missing",
    "ignore_missing",
    help="Say what nobody supplies instead of failing. What a scene holds is always looked for this way",
    is_flag=True,
    show_envvar=True,
)
@click.argument(
    "specs",
    metavar="object[[,material],count]",
    nargs=-1,
)  # help="Part (default) or assembly to quote, with options"
@click.pass_obj
def cli(
    cli_ctx: CliContext,
    api: bool,
    qos: str,
    provider: str,
    list_only: bool,
    recursive: bool,
    ignore_missing: bool,
    specs: List[str],
) -> None:
    # On the daemon: a provider is a plugin, whose code runs in a sandbox or a
    # container the daemon owns. The readable listing is logged there.
    params = {
        "objects": list(specs),
        "qos": qos,
        "provider": provider,
        # Not 'recursive': on a request, that is a walk over packages.
        "break_down": recursive,
        "ignore_missing": ignore_missing,
        "json": api,
        # The Build vs Buy choices saved on this machine, every object's,
        # for the daemon to pick each object's (see 'partcad_utils.garage'):
        # what the user builds is not looked for.
        "bvb": garage.load_all_bvb(),
    }
    if list_only:
        # Who would be asked, and nobody asked: a method of its own, which a
        # daemon from before it refuses rather than asking them all.
        suppliers = run(cli_ctx, "supply.find.list", params, needs_context=True)
    else:
        suppliers = run(cli_ctx, "supply.find", params, needs_context=True)
    if api and suppliers is not None:
        print(json.dumps(suppliers))
