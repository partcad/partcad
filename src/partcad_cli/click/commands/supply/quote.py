#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import asyncio
import copy
import json
import sys

import rich_click as click

import partcad as pc
from partcad.render_overlay import price_label
from partcad_utils import garage

from ...cli_context import CliContext


@click.command(
    help=(
        "Get a quote from suppliers for what an object is procured as. What is built is quoted as what it is "
        "made of rather than as itself, as chosen in the IDE's Build vs Buy tab and saved on this machine"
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
    "alias of it names - and order the cheapest, rather than the first way a supplier has it",
    is_flag=True,
    show_envvar=True,
)
@click.argument(
    "specs",
    metavar="object[[,material],count]",
    type=str,
    nargs=-1,
)  # help="Part (default) or assembly to quote, with options",
@click.pass_obj
def cli(cli_ctx: CliContext, api, qos, provider, recursive, ignore_missing, cheapest, specs):
    """
    TODO-117: Implementing Network Error Handling
    """
    with pc.telemetry.set_context(cli_ctx.otel_context):
        ctx: pc.Context = cli_ctx.get_partcad_context()

        with pc.logging.Process("SupplyQuote", "this"):
            cart = pc.ProviderCart(qos=qos, ignore_missing=ignore_missing, cheapest=cheapest)
            # The Build vs Buy choices saved on this machine (see
            # 'partcad_utils.garage'): what the user builds is not bought.
            asyncio.run(cart.add_objects(ctx, specs, recursive=recursive, bvb=garage.load_all_bvb()))
            pc.logging.debug("Cart: %s" % str(cart.parts))

            if provider:
                provider_obj = ctx.get_provider(provider)
                if not provider_obj:
                    pc.logging.error(f"Provider {provider} not found.")
                    return
                preferred_suppliers = asyncio.run(ctx.select_supplier(provider_obj, cart))
                pc.logging.debug("Selected suppliers: %s" % str(preferred_suppliers))
            else:
                suppliers = asyncio.run(ctx.find_suppliers(cart))
                pc.logging.debug("Suppliers: %s" % str(suppliers))
                preferred_suppliers = ctx.select_preferred_suppliers(suppliers)
                pc.logging.debug("Preferred suppliers: %s" % str(preferred_suppliers))

            # What a scene holds, and with '--ignore-missing' anything, is quoted
            # without what nobody supplies: said here, and not a failure.
            preferred_suppliers, left_out = ctx.drop_unsupplied_optional(cart, preferred_suppliers)
            supplier_carts = asyncio.run(ctx.prepare_supplier_carts(preferred_suppliers, cart))
            quotes = asyncio.run(ctx.supplier_carts_to_quotes(supplier_carts))
            pc.logging.debug("Quotes: %s" % str(quotes))

            if api:

                def scrub(x):
                    # Handle ProviderRequestQuote
                    if isinstance(x, pc.ProviderRequestQuote):
                        x = x.compose()

                    ret = copy.deepcopy(x)
                    # Handle dictionaries. Scrub all values
                    if isinstance(x, dict):
                        for k, v in copy.copy(list(ret.items())):
                            if k == "binary":
                                del ret[k]
                            else:
                                ret[k] = scrub(v)
                    elif isinstance(x, list):
                        # Handle lists. Scrub all values
                        for i, v in enumerate(ret):
                            ret[i] = scrub(v)

                    # Finished scrubbing
                    return ret

                ret = json.dumps(scrub(quotes), indent=4)
                sys.stdout.write(ret + "\n")
                sys.stdout.flush()
            else:
                pc.logging.info("The following quotes are received:")
                for supplier in sorted(quotes.keys(), reverse=True):
                    quote = quotes[supplier]
                    if supplier:
                        if not quote.result:
                            pc.logging.info(f"\t\t{supplier}: No quote received")
                            continue
                        price = quote.result["price"]
                        cart_id = quote.result["cartId"]
                        # In the currency it is in, which PartCAD has made sure
                        # every quote says (see 'plugin_provider.with_currency').
                        currency = quote.result.get("currency")
                        pc.logging.info(f"\t\t{supplier}: {cart_id}: {price_label(price, currency)}")
                    else:
                        pc.logging.info("No provider found:")

                    for part in quote.cart.parts.values():
                        # Which SKU, where it is not the part's own: an alias's,
                        # the pack or the store the supplier sells it as.
                        via = getattr(part, "via", None)
                        sold_as = f" (as {via}: {part.vendor} {part.sku})" if via else ""
                        pc.logging.info(f"\t\t\t{part.name}#{part.count}{sold_as}")
                if left_out:
                    pc.logging.info("Left out, as nobody supplies them:")
                    for name in left_out:
                        pc.logging.info(f"\t\t\t{name}#{cart.parts[name].count}")
