#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#
"""``pc supply order``: order a quote, once the person ordering has seen what it comes to and agreed to it.

An order is two calls to the provider (see 'ProviderRequestOrder'). The first is
a dry run: what ordering the quote would come to now, delivered and taxed, with
nothing ordered. That total is printed and the person is asked; only a yes
orders it, and then for at most that total, in its currency, which the provider
holds to. With nobody to ask - no terminal - nothing is ordered unless '--yes'
says it was agreed to beforehand.

What the second call answers is held to what was agreed before it is reported
as an order: an order has an id, and was taken for no more than the total, in
its currency. And a second call that fails is not "nothing was ordered": the
provider may have taken the order before it failed, so the person is told to
look before ordering again.

It runs here, in the process of whoever typed it, and never on a daemon: there
is no JSON-RPC method that orders, so nothing that reaches PartCAD through one
- an editor, an agent's 'execute' - can spend anybody's money.
"""

import asyncio
import json
import math
import re
import sys

import rich_click as click

import partcad as pc
from partcad.plugin_provider import declared_currency
from partcad.plugin_request_provider_order import ProviderRequestOrder
from partcad.render_overlay import price_label
from partcad_utils import ask_again

from ... import waiting
from ...cli_context import CliContext


def _interactive() -> bool:
    """Whether there is somebody to ask: a terminal, rather than a script or an agent."""
    return sys.stdin.isatty()


def _ask(provider_obj, request: ProviderRequestOrder, what: str, failed: str, wait: bool = False) -> dict:
    """The provider's answer to 'request', or a ClickException saying that it did not give one, and 'failed'.

    However it did not: an answer that is not one, or a call that raised - which
    may be after the order was taken, so 'failed' is said either way. Why it did
    not is said too: a provider configured 'mute' keeps what went wrong in its
    'errors' rather than logging it, so there is nothing "above" to point to.

    With 'wait', one that is to be asked again later is ('partcad_utils.ask_again'), and what it
    did until then it is told again. Without, a provider that cannot order all of it now orders
    none of it: half an order is not left standing for want of somebody waiting.
    """
    reported = len(provider_obj.errors)
    request.non_blocking = wait

    def ask():
        answer = asyncio.run(provider_obj.query_order(request))
        if not wait or not isinstance(answer, dict):
            return answer
        found = ask_again.outcome(answer)
        request.state = found[ask_again.STATE]
        if found[ask_again.STATUS] in ask_again.UNFINISHED:
            return {
                ask_again.RETRY_AFTER: found[ask_again.RETRY_AFTER],
                ask_again.MESSAGE: found[ask_again.MESSAGE],
                ask_again.PROGRESS: request.state,
            }
        if found[ask_again.STATUS] == ask_again.FAILED:
            raise RuntimeError(found[ask_again.ERROR])
        return found["answer"]

    try:
        answer = waiting.until_answered(ask, pc.logging.info) if wait else ask()
    except KeyboardInterrupt:
        pc.logging.warning("%s was not waited for: %s" % (provider_obj.name, failed))
        raise
    except Exception as e:  # pylint: disable=broad-except
        raise click.ClickException("%s did not %s (%s): %s" % (provider_obj.name, what, e, failed)) from e
    if not isinstance(answer, dict):
        kept = provider_obj.errors[reported:]
        why = " (%s)" % "; ".join(kept) if kept else ", as reported above"
        raise click.ClickException("%s did not %s%s: %s" % (provider_obj.name, what, why, failed))
    return answer


def _sum(value):
    """'value' as a sum of money, or None: a number, finite and not below zero - not a flag, not NaN."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return float(value)


def _total(answer: dict, provider_obj, what: str, failed: str = "nothing was ordered") -> float:
    total = answer.get("total")
    summed = _sum(total)
    if summed is None:
        if isinstance(total, (int, float)) and not isinstance(total, bool):
            raise click.ClickException(
                "%s says %s comes to %r, which is not a sum anybody can agree to pay: %s"
                % (provider_obj.name, what, total, failed)
            )
        raise click.ClickException("%s did not say what %s comes to ('total'): %s" % (provider_obj.name, what, failed))
    return summed


def _currency(answer: dict, provider_obj):
    """What the answer says its total is in, else what the provider's configuration declares; None if neither."""
    said = answer.get("currency")
    if isinstance(said, str) and re.fullmatch(r"[A-Za-z]{3}", said.strip()):
        return said.strip().upper()
    return declared_currency(provider_obj.config)


def _held_to(ordered: dict, provider_obj, total: float, currency: str) -> None:
    """Raise a ClickException unless 'ordered' is an order taken for at most 'total', in 'currency'.

    Asked of what the second call answered, before anything reports it as an
    order: its id, what it was taken for ('total') and in what ('currency'),
    each said by the answer itself - not filled in from the configuration,
    which says what a provider charges in and not what it charged. Whatever is
    wrong with it, the provider may have taken the order, so the person is sent
    to look rather than told that nothing was ordered.
    """
    check = "check with %s before ordering again" % provider_obj.name
    order_id = ordered.get("orderId")
    if not isinstance(order_id, str) or not order_id.strip():
        raise click.ClickException(
            "%s answered the order without saying it took it (no 'orderId'), so it may or may not have: %s"
            % (provider_obj.name, check)
        )
    paid = _total(ordered, provider_obj, "the order", "it may have been ordered all the same: %s" % check)
    said = ordered.get("currency")
    if not isinstance(said, str) or not re.fullmatch(r"[A-Za-z]{3}", said.strip()):
        raise click.ClickException(
            "%s says it ordered %s without saying what currency it was taken in ('currency'), so it may have "
            "been for another sum than the %s agreed to: %s"
            % (provider_obj.name, order_id, price_label(total, currency), check)
        )
    if said.strip().upper() != currency:
        raise click.ClickException(
            "%s says it ordered %s in %s, not the %s the total was agreed in: %s"
            % (provider_obj.name, order_id, said, currency, check)
        )
    if paid > total:
        raise click.ClickException(
            "%s says it ordered %s for %s, more than the %s agreed to: %s"
            % (provider_obj.name, order_id, price_label(paid, currency), price_label(total, currency), check)
        )


@click.command(
    help=(
        "Order a quote CART_ID from the provider that made it. Asks the provider what the order comes to now, "
        "prints it, and asks before ordering it for at most that total"
    )
)
@click.option(
    "--provider",
    "-p",
    help="The provider the quote is from, as 'pc supply quote' named it",
    type=str,
    required=True,
    show_envvar=True,
)
@click.option(
    "--yes",
    "-y",
    "agreed",
    help="Order without asking, for the total the provider says it comes to now: the only way to order with no "
    "terminal to ask in",
    is_flag=True,
)
@click.option(
    "--dry-run",
    "dry_run",
    help="Only say what the order would come to, and order nothing",
    is_flag=True,
)
@click.option(
    "--json",
    "-j",
    "api",
    help="Produce JSON output: the provider's answer",
    is_flag=True,
)
@waiting.wait_option(
    "Wait for a provider that takes so many orders an hour, and go on ordering then. Without it, one that cannot "
    "order all of the quote at once orders nothing"
)
@click.argument("cart_id", metavar="CART_ID", type=str)
@click.pass_obj
def cli(cli_ctx: CliContext, provider: str, agreed: bool, dry_run: bool, api: bool, wait: bool, cart_id: str) -> None:
    with pc.telemetry.set_context(cli_ctx.otel_context):
        ctx: pc.Context = cli_ctx.get_partcad_context()

        with pc.logging.Process("SupplyOrder", "this"):
            provider_obj = ctx.get_provider(provider)
            if not provider_obj:
                raise click.ClickException("Provider %s not found" % provider)

            # What it comes to, ordering nothing.
            priced = _ask(
                provider_obj,
                ProviderRequestOrder(cart_id, dry_run=True),
                "say what the order comes to",
                "nothing was ordered",
                wait=wait,
            )
            total = _total(priced, provider_obj, "the order")
            currency = _currency(priced, provider_obj)
            if currency is None:
                # A number is not a sum of money without its currency, and
                # nobody is asked to agree to one.
                raise click.ClickException(
                    "%s did not say what currency the order comes to %s in ('currency'), nor does its "
                    "configuration: nothing was ordered" % (provider_obj.name, total)
                )
            label = price_label(total, currency)
            if dry_run:
                if api:
                    click.echo(json.dumps(priced, indent=4))
                else:
                    pc.logging.info("%s: %s: %s" % (provider_obj.name, cart_id, label))
                    if priced.get("message"):
                        pc.logging.info("\t%s" % priced["message"])
                return

            pc.logging.info("%s would order %s for %s" % (provider_obj.name, cart_id, label))
            if priced.get("message"):
                pc.logging.info("\t%s" % priced["message"])
            if not agreed:
                if not _interactive():
                    raise click.ClickException(
                        "nothing was ordered: there is nobody here to ask whether to pay %s. Run it in a terminal, "
                        "or say '--yes' to agree to it beforehand" % label
                    )
                if not click.confirm("Order it, for %s?" % label, default=False):
                    pc.logging.info("Nothing was ordered")
                    return

            # Ordered for at most what was agreed to, in what it was agreed in.
            ordered = _ask(
                provider_obj,
                ProviderRequestOrder(cart_id, max_total=total, currency=currency),
                "answer the order",
                "it may have been ordered all the same: check with %s before ordering again" % provider_obj.name,
                wait=wait,
            )
            _held_to(ordered, provider_obj, total, currency)
            if api:
                click.echo(json.dumps(ordered, indent=4))
                return
            paid_label = price_label(ordered["total"], currency)
            pc.logging.info("%s: ordered as %s, for %s" % (provider_obj.name, ordered["orderId"], paid_label))
            if ordered.get("message"):
                pc.logging.info("\t%s" % ordered["message"])
            if ordered.get("url"):
                pc.logging.info("\t%s" % ordered["url"])
