#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#
"""``pc supply order``: order a quote, once the person ordering has seen what it comes to and agreed to it.

An order is two calls to the provider (see 'ProviderRequestOrder'). The first is
a dry run: what ordering the quote would come to now, delivered and taxed, with
nothing ordered. That total is printed and the person is asked; only a yes
orders it, and then for at most that total, which the provider holds to. With
nobody to ask - no terminal - nothing is ordered unless '--yes' says it was
agreed to beforehand.

It runs here, in the process of whoever typed it, and never on a daemon: there
is no JSON-RPC method that orders, so nothing that reaches PartCAD through one
- an editor, an agent's 'execute' - can spend anybody's money.
"""

import asyncio
import json
import sys

import rich_click as click

import partcad as pc
from partcad.plugin_provider import declared_currency
from partcad.plugin_request_provider_order import ProviderRequestOrder
from partcad.render_overlay import price_label

from ...cli_context import CliContext


def _interactive() -> bool:
    """Whether there is somebody to ask: a terminal, rather than a script or an agent."""
    return sys.stdin.isatty()


def _ask(provider_obj, request: ProviderRequestOrder, what: str) -> dict:
    """The provider's answer to 'request', or a ClickException saying that it did not give one."""
    answer = asyncio.run(provider_obj.query_order(request))
    if not isinstance(answer, dict):
        raise click.ClickException("%s did not %s, as reported above: nothing was ordered" % (provider_obj.name, what))
    return answer


def _total(answer: dict, provider_obj, what: str):
    total = answer.get("total")
    if isinstance(total, bool) or not isinstance(total, (int, float)):
        raise click.ClickException(
            "%s did not say what %s comes to ('total'): nothing was ordered" % (provider_obj.name, what)
        )
    return float(total)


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
@click.argument("cart_id", metavar="CART_ID", type=str)
@click.pass_obj
def cli(cli_ctx: CliContext, provider: str, agreed: bool, dry_run: bool, api: bool, cart_id: str) -> None:
    with pc.telemetry.set_context(cli_ctx.otel_context):
        ctx: pc.Context = cli_ctx.get_partcad_context()

        with pc.logging.Process("SupplyOrder", "this"):
            provider_obj = ctx.get_provider(provider)
            if not provider_obj:
                raise click.ClickException("Provider %s not found" % provider)

            # What it comes to, ordering nothing.
            priced = _ask(provider_obj, ProviderRequestOrder(cart_id, dry_run=True), "say what the order comes to")
            total = _total(priced, provider_obj, "the order")
            currency = priced.get("currency") or declared_currency(provider_obj.config)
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

            # Ordered for at most what was agreed to.
            ordered = _ask(provider_obj, ProviderRequestOrder(cart_id, max_total=total), "take the order")
            if api:
                click.echo(json.dumps(ordered, indent=4))
                return
            order_id = ordered.get("orderId")
            paid = ordered.get("total")
            paid_label = price_label(paid, ordered.get("currency") or currency) if paid is not None else label
            pc.logging.info(
                "%s: ordered%s, for %s"
                % (provider_obj.name, " as %s" % order_id if order_id else "", paid_label)
            )
            if ordered.get("message"):
                pc.logging.info("\t%s" % ordered["message"])
            if ordered.get("url"):
                pc.logging.info("\t%s" % ordered["url"])
