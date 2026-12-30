#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import json
import sys

import rich_click as click

from partcad_utils import ask_again

from ... import waiting, workshop
from ...cli_context import CliContext
from ...service import run, say


@click.command(
    help=(
        "Get a quote from suppliers for what an object is procured as. What is built is quoted as what it is "
        "made of rather than as itself, as chosen with 'pc manuf bvb' or in the IDE's Build vs Buy tab"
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
    "-q",
    help="Requested quality of service",
    type=str,
    show_envvar=True,
)
@click.option(
    "--provider",
    "-p",
    help="Provider to use",
    type=str,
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
    help="Quote what can be supplied and leave out what nobody supplies, instead of failing. "
    "What a scene holds is always quoted this way",
    is_flag=True,
    show_envvar=True,
)
@click.option(
    "--cheapest",
    help="Price every way each part can be ordered at each supplier - its own SKU, and every pack or store an "
    "alias of it names - and order the cheapest, rather than the first way a supplier has it, and split a part "
    "between suppliers only where that costs less",
    is_flag=True,
    show_envvar=True,
)
@waiting.no_wait_option
@click.argument(
    "specs",
    metavar="object[[,material],count]",
    type=str,
    nargs=-1,
)  # help="Part (default) or assembly to quote, with options",
@click.pass_obj
def cli(cli_ctx: CliContext, api, qos, provider, recursive, ignore_missing, cheapest, no_wait, specs):
    """
    TODO-117: Implementing Network Error Handling
    """
    # On the daemon: a provider is a plugin, whose code runs in a sandbox or a
    # container the daemon owns, and a manufacturer is handed the part's model,
    # which a CAD wrapper exports. The readable listing is logged there.
    params = {
        "objects": list(specs),
        "qos": qos,
        "provider": provider,
        # Not 'recursive': on a request, that is a walk over packages.
        "break_down": recursive,
        "ignore_missing": ignore_missing,
        "cheapest": cheapest,
        "json": api,
        # The Build vs Buy choices saved on this machine, every object's,
        # for the daemon to pick each object's (see 'partcad_utils.shops'):
        # what the user builds is not quoted.
        **workshop.params(),
        ask_again.CAN_WAIT_PARAM: not no_wait,
    }

    # A supplier that gives so many prices an hour says when to ask it for the rest.
    # That is waited for here, between two requests, and not on the daemon.
    def ask(known):
        return run(
            cli_ctx,
            "supply.quote.cart",
            {**params, ask_again.RESUME_PARAM: known} if known else params,
            needs_context=True,
        )

    result = waiting.until_answered(ask, say)
    if api and result is not None:
        sys.stdout.write(json.dumps(result.get("quotes") or {}, indent=4) + "\n")
        sys.stdout.flush()
