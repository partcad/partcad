#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

"""``pc supply quote``: ask suppliers for quotes, and keep what they say in the shop.

A quote can take minutes, or an hour, so the command does not wait for one unless told to:
it says how far each is, keeps that in the shop ('partcad_utils.quotes'), and the next one goes
on from there - this command again, or '--request-id' about one of them. What is
kept is kept here, on the machine of whoever asked. The daemon is handed it, and hands back what there is new.
"""

import copy
import json
import os
import sys
import time

import rich_click as click

from partcad_utils import ask_again, quotes, shops
from partcad_utils.workspace import determine_root_path

from ... import waiting, workshop
from ...cli_context import CliContext
from ...service import run, say


def _when(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


def _of(quote: dict) -> str:
    """What a quote is of, in a few words."""
    items = ["%s#%d" % (item["name"], item["count"]) for item in quote["items"]]
    return ", ".join(items[:3]) + (" and %d more" % (len(items) - 3) if len(items) > 3 else "")


def _how_far(quote: dict) -> str:
    """What there is to say of a quote, in a line."""
    if quote["status"] == ask_again.COMPLETED:
        answer = quote.get("answer") or {}
        price = ask_again.number(answer.get("price"))
        said = "no price" if price is None else "%.2f %s" % (price, answer.get("currency") or "")
        return "%s, until %s" % (said, _when(quote["expires"]))
    if quote["status"] == ask_again.FAILED:
        return "failed: %s" % quote["error"]
    return "%s: %s" % (quote["status"], ask_again.in_words({**quote, **quotes.as_sent(quote)}))


def _list(shop: str, found: list, as_json: bool) -> None:
    """The quotes of a shop, without what is for the supplier alone."""
    if as_json:
        shown = [{key: value for key, value in quote.items() if key != "state"} for quote in found]
        click.echo(json.dumps({"quotes": shown}, indent=4))
        return
    if not found:
        click.echo("There are no quotes in the shop %s." % shops.label(shop))
    for quote in found:
        click.echo("%s  %s  %s" % (quote["id"], quote["provider"], _how_far(quote)))
        click.echo("    %s" % _of(quote))


@click.command(
    help=(
        "Get a quote from suppliers for what an object is procured as. What is built is quoted as what it is "
        "made of rather than as itself, as chosen with 'pc manuf bvb' or in the IDE's Build vs Buy tab. "
        "A supplier that takes a while is not waited for: the shop keeps how far each quote is, and the same command "
        "again, or '--request-id', goes on from there"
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
@waiting.wait_option(
    "Wait until every supplier has quoted or refused, which for one that gives so many prices an hour can be hours. "
    "What there is by then is kept, so Ctrl-C loses nothing"
)
@click.option(
    "--request-id",
    "-i",
    "request_id",
    metavar="ID",
    help="Go on with the quote of this id, or try it again where it failed, instead of naming objects. "
    "As much of the id as tells it from the others is enough",
    type=str,
    show_envvar=True,
)
@click.option(
    "--refresh",
    help="Ask the suppliers anew, instead of going on from what the shop keeps",
    is_flag=True,
    show_envvar=True,
)
@workshop.shop_option
@click.option("--list", "-l", "listing", help="List the quotes the shop keeps, and ask nobody", is_flag=True)
@click.option("--forget", metavar="ID", help="Remove the quote of this id from the shop, and ask nobody", type=str)
@click.argument(
    "specs",
    metavar="object[[,material],count]",
    type=str,
    nargs=-1,
)  # help="Part (default) or assembly to quote, with options",
@click.pass_obj
def cli(
    cli_ctx: CliContext,
    api,
    qos,
    provider,
    recursive,
    ignore_missing,
    cheapest,
    wait,
    request_id,
    refresh,
    shop,
    listing,
    forget,
    specs,
):
    """
    TODO-117: Implementing Network Error Handling
    """
    shop = workshop.named(shop)
    if sum(map(bool, (specs, request_id, listing, forget))) > 1:
        raise click.UsageError("Name objects to quote, or a quote with '--request-id' or '--forget', or say '--list'")
    if listing or forget:
        with workshop.refusals():
            kept = quotes.load_quotes(shop)
            if listing:
                _list(shop, kept, api)
                return
            quote = quotes.find_quote(kept, forget)
            quotes.forget(quote["id"], shop)
        click.echo("Removed the quote %s from the shop %s." % (quote["id"], shops.label(shop)))
        return
    if request_id:
        result = _again(cli_ctx, shop, request_id, refresh, wait, api)
    else:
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
            **workshop.params(shop),
        }
        result = _ask(cli_ctx, shop, params, refresh, wait)
    if api and result is not None:
        sys.stdout.write(json.dumps(result.get("quotes") or {}, indent=4) + "\n")
        sys.stdout.flush()


def _ask(cli_ctx: CliContext, shop: str, params: dict, refresh: bool, wait: bool):
    """Ask for the quotes of a cart, keep what comes of it, and with 'wait' until all of it has."""
    since, anew = int(time.time()), [refresh]
    # What failed in this very command is not tried again by it.
    failed: set = set()
    workspace = str(determine_root_path(getattr(cli_ctx, "path", None) or os.getcwd()))

    def ask():
        with workshop.refusals():
            sent = quotes.to_send(quotes.load_quotes(shop), stands=failed)
        result = run(
            cli_ctx,
            "supply.quote.cart",
            {**params, "quotes": sent, "refresh": anew[0], "wait": wait},
            needs_context=True,
        )
        # The first time, and not of what came of that.
        anew[0] = False
        if result is not None:
            with workshop.refusals(lambda: quotes.quotes_dir(shop)):
                kept = quotes.keep(result.get("records"), shop, workspace, params["objects"])
            failed.update(quote["id"] for quote in kept if quote["status"] == ask_again.FAILED)
            result["records"] = kept
        return result

    result = waiting.until_answered(ask, say) if wait else ask()
    if result is not None:
        _say_what_next(result["records"], since)
    return result


def _again(cli_ctx: CliContext, shop: str, request_id: str, refresh: bool, wait: bool, api: bool):
    """Ask for one quote again, by its id: of the supplier, the items and the package it was asked for in."""
    with workshop.refusals():
        about = [quotes.find_quote(quotes.load_quotes(shop), request_id)]
    path = getattr(cli_ctx, "path", None)
    if not path and os.path.isdir(about[0].get("workspace") or ""):
        # What is in it is called by the names of that package, wherever this is run.
        cli_ctx = copy.copy(cli_ctx)
        cli_ctx.path = about[0]["workspace"]
    else:
        with workshop.refusals():
            quotes.asked_in(about[0], determine_root_path(path or os.getcwd()))
    since, anew = int(time.time()), [refresh]

    def ask():
        asked = about[0]
        result = run(
            cli_ctx,
            "supply.quote.request",
            {"quote": quotes.to_ask_again(asked), "refresh": anew[0], "wait": wait, "json": api},
            needs_context=True,
        )
        anew[0] = False
        if result is not None:
            with workshop.refusals(lambda: quotes.quotes_dir(shop)):
                kept = quotes.keep(
                    result.get("records"), shop, asked.get("workspace") or "", asked.get("objects") or []
                )
                if quotes.replaced(asked, kept, shop):
                    say("What it is of has changed since, so it was asked for anew, as %s" % kept[0]["id"])
            about[:] = kept or about
            result["records"] = kept
        return result

    result = waiting.until_answered(ask, say) if wait else ask()
    if result is not None:
        _say_what_next(result["records"], since)
    return result


def _say_what_next(records: list, since: float) -> None:
    """Say what can be done about the quotes there are not, and how old those are that are from before 'since'."""
    unfinished = [quote for quote in records if quote["status"] in ask_again.UNFINISHED]
    if unfinished:
        soonest = min(unfinished, key=lambda quote: quote.get("askAt") or 0)
        say(
            "%d of %d quotes %s still to come. Go on from %s with the same command, or with "
            "'pc supply quote --request-id %s'; '--wait' waits for all of them"
            % (
                len(unfinished),
                len(records),
                "is" if len(unfinished) == 1 else "are",
                time.strftime("%H:%M:%S", time.localtime(soonest.get("askAt") or time.time())),
                soonest["id"],
            )
        )
    before = [quote for quote in records if quote["status"] == ask_again.COMPLETED and quote["updated"] < since]
    if before:
        say(
            "As quoted before, on %s: '--refresh' asks for new quotes"
            % ", ".join(dict.fromkeys(_when(quote["updated"]) for quote in before))
        )
