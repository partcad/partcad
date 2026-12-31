#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What buying an object costs: where to buy each thing it is made of, and for how much.

One line item per thing to order -- a part, or a sub-assembly that is sold
assembled, exactly as ``pc supply quote`` fills its cart -- and, under each,
every supplier that has it, cheapest first, with what that supplier asked. An
object that is itself a part is one line item with its own suppliers under it.

This is the one place PartCAD asks the market what something costs. The IDE's
Buy tab and ``pc supply quote`` read it through the daemon's ``supply.quote``;
the prices on every component of a render are its answer shared out (see
'partcad.component_prices'); and a ``price:`` requirement is held to its total
(see 'partcad.requirements'). Two places asking would be two answers to what
one bracket costs.

A supplier is asked once, for every line item it has ('_ask_together'): a
manufacturer that limits how often it is asked is asked once for an assembly, and
postage is paid once for a parcel. What one line costs is what the supplier says each
of them comes to ('prices' in its answer), with its share of what is asked for the
lot of them - the postage, a fee for a small order - so that the lines add up to the quote.
A supplier that gives one number for all of it says nothing about any one of them, and
is asked about each on its own; so are the items of a set, which is one thing to order
however many of its items there are, and a line that another took the last of.

A line that a supplier has some of, and says how many, can be bought from it and
the ones after it (see 'supply_split'): that is one more option, whose price is
what they ask together and whose 'split' is what each supplies. The lines share
what a supplier has, as they do in the cart that is ordered: what the best offer
for one takes is gone for those after it, in the order the cart holds them.
"""

import copy
import itertools
import math
import typing

from partcad_utils import ask_again

from . import logging as pc_logging
from . import supply_split
from .quote_requests import Quotes, quote_of

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


class QuoteError(ValueError):
    """An object nothing can be supplied for: said to whoever asked, nothing quoted."""


async def quote_async(
    ctx: "Context",
    path: str,
    qos=None,
    recursive: bool = False,
    cheapest: bool = False,
    choices=None,
    currency=None,
    asking: typing.Optional[Quotes] = None,
) -> dict:
    """``{"items": [...], "totals": [...]}``: each line item of 'path' with every supplier's option, and what they add up to.

    'recursive' breaks every assembly down to its parts; 'cheapest' asks each
    supplier for its cheapest option; 'choices' are the user's Build vs Buy
    choices for the object (see 'ProviderCart.add_object'): what they build is
    not quoted, what it is made of is. 'totals' is 'totals()' of the items.
    'currency' is the one all of it is to be bought in: what a line takes of what
    a supplier has is by its cheapest option in it, not by its cheapest number.
    'asking' is for somebody who keeps quotes (see 'quote_requests'): the option of a supplier
    that has none yet says so, in its 'status' and its 'retryAfter', and the answer carries
    'asking.rest()'.
    """
    from .plugin_provider_data_cart import ProviderCart, resolve_cart_object

    cart = ProviderCart(qos=qos)
    cart.cheapest = cheapest
    try:
        await cart.add_object(ctx, path, recursive=recursive, bvb={path: choices or {}})
    except Exception as e:
        raise QuoteError("Nothing to supply for %s: %s" % (path, e)) from e

    # Those that are asked for to choose by are quotes as well.
    asking = cart.asking = asking or Quotes(ctx)
    suppliers = {name: await item_suppliers(ctx, cart_item, cart) for name, cart_item in cart.parts.items()}
    together = await _ask_together(ctx, cart, suppliers, qos, asking)

    items = []
    # What the lines so far take of what each supplier has.
    taken: dict = {}
    for name, cart_item in cart.parts.items():
        options = []
        for supplier_name in suppliers[name]:
            if not supply_split.has_left(cart_item, supplier_name, taken):
                continue
            option = together.get((supplier_name, name))
            if option is None:
                option = await supplier_option(ctx, cart_item, supplier_name, qos, asking)
            if option is not None:
                options.append(option)
        shares, ones = await supply_split.allot_async(ctx, cart, cart_item, taken)
        options.extend(await split_options(ctx, cart_item, shares, ones, qos, asking))
        # Cheapest first: what this is read for is which of them to order from.
        # A supplier that answered with no price at all sorts last rather than
        # winning by comparing as zero.
        options.sort(key=lambda option: (option.get("price") is None, option.get("price") or 0.0))
        best = next(
            (
                option
                for option in options
                if "error" not in option and (currency is None or (option.get("currency") or "") == currency)
            ),
            None,
        )
        if best is not None:
            whole = "split" not in best
            supply_split.take(
                cart_item, [(best["name"], cart_item.count)] if whole else shares, {} if whole else ones, taken
            )

        # What the line item is, for the reader: a cart item carries the store
        # data and nothing that says what the thing is.
        shape = resolve_cart_object(ctx, name)
        items.append(
            {
                "name": name,
                "kind": getattr(shape, "kind", None),
                "desc": getattr(shape, "desc", None),
                "count": cart_item.count,
                "vendor": cart_item.vendor,
                "sku": cart_item.sku,
                "count_per_sku": cart_item.count_per_sku,
                "item_in_sku": getattr(cart_item, "item_in_sku", None),
                "suppliers": options,
            }
        )

    items.sort(key=lambda item: item["name"])
    return {"items": items, "totals": totals(items), **asking.rest()}


async def _ask_together(ctx: "Context", cart, suppliers: dict, qos, asking: Quotes) -> dict:
    """What each supplier asks for each line it has, from one request to it for all of them: '{(supplier, line): option}'.

    'suppliers' are those of each line of 'cart', by its name. A line is left out,
    for 'quote_async()' to ask about on its own where it comes to that:

    * of a set ('item_in_sku'), and of one SKU with another line: it is one thing to
      order, and what each of them needs of it is not a share of it ('set_offers');
    * that the supplier has too few of once the lines before it have theirs;
    * and every line of a supplier it is the only one of, or that did not say what each of
      them comes to - or would not quote them together, which one of them can be the reason of.
    """
    together: dict = {}
    for supplier_name in dict.fromkeys(name for names in suppliers.values() for name in names):
        provider = ctx.get_provider(supplier_name)
        # Found out the first time it is asked, for as long as it is loaded.
        if provider is None or getattr(provider, "prices_each", None) is False:
            continue
        lines: dict = {}
        taken: dict = {}
        ordered = set()
        for name, cart_item in cart.parts.items():
            if supplier_name not in suppliers[name]:
                continue
            sold_as = _sold_as(cart_item, supplier_name)
            if sold_as is False or sold_as in ordered or not supply_split.has_left(cart_item, supplier_name, taken):
                continue
            if sold_as:
                ordered.add(sold_as)
            supply_split.take(cart_item, [(supplier_name, cart_item.count)], {}, taken)
            lines[name] = cart_item
        if len(lines) < 2:
            continue
        options = await _options_together(provider, supplier_name, list(lines.values()), qos, asking)
        for name, option in zip(lines, options or []):
            together[(supplier_name, name)] = option
    return together


def _sold_as(cart_item, provider_name: str):
    """What a line is ordered from one supplier as: (vendor, SKU), None for a part made to order, False for one of a set."""
    item = copy.copy(cart_item)
    if hasattr(item, "use_offer_of"):
        item.use_offer_of(provider_name)
    if getattr(item, "item_in_sku", None):
        return False
    return (item.vendor, item.sku) if item.vendor and item.sku else None


async def _options_together(provider, provider_name: str, lines: list, qos, asking: Quotes):
    """The option of each of 'lines' at one supplier, asked for all of them at once; None where they are to be asked for one by one."""
    from .plugin_provider_data_cart import ProviderCart
    from .plugin_request_provider_quote import ProviderRequestQuote

    cart = ProviderCart(qos=qos)
    try:
        items = [await _loaded(cart, provider, provider_name, cart_item) for cart_item in lines]
        record = await asking.ask_async(provider, ProviderRequestQuote(cart))
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("No quote from %s for %d items together: %s" % (provider_name, len(lines), e))
        return None
    options = [{**_offer(provider, provider_name, item), "requestId": record["id"]} for item in items]
    if record["status"] in ask_again.UNFINISHED:
        return [_to_come(option, record) for option in options]
    result = quote_of(record)
    if result is None:
        pc_logging.debug("No quote from %s for %d items together: %s" % (provider_name, len(lines), record["error"]))
        asking.forget(record)
        return None
    price, prices = as_price(result.get("price")), result.get("prices")
    names = [item.name for item in items]
    if price is None and isinstance(prices, dict):
        # There is no price of all of it because there is none of some of it.
        return [
            {
                **_quoted(option, result),
                "price": as_price(prices.get(name)),
                "together": {"price": None, "items": names},
            }
            for name, option in zip(names, options)
        ]
    each = _shared_out(price, prices, names)
    if each is None or not isinstance(prices, dict):
        provider.prices_each = False
        asking.forget(record)
        pc_logging.debug("%s does not say what each of several items comes to: asked for one at a time" % provider_name)
        return None
    whole = {"price": price, "items": names, "each": [as_price(prices.get(name)) for name in names]}
    return [{**_quoted(option, result), "price": share, "together": whole} for option, share in zip(options, each)]


def _shared_out(price: typing.Optional[float], prices, names: list) -> typing.Optional[list]:
    """What each of 'names' costs of a quote of 'price' for all of them, or None where the quote does not say.

    'prices' is what the supplier says each comes to on its own account. What it asks
    beyond their sum - or, with a discount, below it - is for all of them, and each has
    the share of it that it has of the sum.
    """
    if price is None or not isinstance(prices, dict):
        return None
    said = [as_price(prices.get(name)) for name in names]
    each = [one for one in said if one is not None and one >= 0]
    if len(each) != len(names):
        return None
    total = sum(each)
    if total <= 0:
        return [price / len(each)] * len(each)
    return [price * one / total for one in each]


async def item_suppliers(ctx, cart_item, cart) -> list:
    """The suppliers of one line item, without complaining when there are none.

    ``Context.find_part_suppliers()`` reports "no suppliers" as an error, which
    is right for ``pc supply find`` -- it was asked to find one -- but not here:
    this is asked about whatever the viewer happens to be showing, and a package
    that declares no supplier is the ordinary case rather than a failure. In the
    IDE an error is a modal popup, one per part.
    """
    from partcad_utils.utils import resolve_resource_path

    project_name, _ = resolve_resource_path(ctx.current_project_path, cart_item.name)
    project: typing.Optional["Project"] = ctx.get_project(project_name)
    if project is None:
        return []
    # A part bought through an alias is sold by whoever the alias's package
    # names, though nothing else names a supplier for it.
    via_alias = any(name != cart_item.name for name, _record in getattr(cart_item, "offers", None) or [])
    if not getattr(cart_item, "suppliers", None) and not await project.get_suppliers_async() and not via_alias:
        # And a part made to order by whichever manufacturer a loaded package
        # declares, though its own names none (see 'procurement.manufacturer_candidates').
        from . import procurement
        from .plugin_provider_data_cart import resolve_cart_object

        obj = resolve_cart_object(ctx, cart_item.name)
        if not (procurement.can_be_made_to_order(obj, ctx) and procurement.loaded_manufacturer_names(ctx)):
            return []
    return await ctx.find_part_suppliers(cart_item, cart)


async def _loaded(cart, provider, provider_name: str, cart_item):
    """'cart_item' added to a cart for one supplier, ready to be quoted: the item as it is in there."""
    item = cart.add_item(cart_item)
    # Ordered the way this supplier was found to have it: its own SKU, or the
    # alias's it sells it as (see 'Context.offer_at').
    if hasattr(item, "use_offer_of"):
        item.use_offer_of(provider_name)
    # Loading is what makes it a supplier cart rather than a plain one: a
    # manufacturer needs the CAD model in a format it accepts before it can
    # say what making the part would cost.
    await provider.load(item)
    return item


def _offer(provider, provider_name: str, item) -> dict:
    """An option before there is a quote: who it is from, and what the item is ordered as there."""
    option = {
        "name": provider_name,
        "desc": getattr(provider, "desc", None) or None,
        "url": getattr(provider, "url", None),
        "currency": provider_currency(provider),
    }
    if getattr(item, "via", None):
        option.update({"via": item.via, "vendor": item.vendor, "sku": item.sku, "count_per_sku": item.count_per_sku})
    return option


def _quoted(option: dict, result: dict) -> dict:
    """An option with what its quote says."""
    return {
        **option,
        # What the quote says it is in, which PartCAD makes sure it says
        # ('plugin_provider.with_currency'); the configuration's only
        # where there was no quote to say it.
        "currency": result.get("currency") or option["currency"],
        "price": as_price(result.get("price")),
        "cartId": result.get("cartId"),
        "expire": result.get("expire"),
        "etaMin": result.get("etaMin"),
        "etaMax": result.get("etaMax"),
        "qos": result.get("qos"),
    }


def _to_come(option: dict, record: dict) -> dict:
    """An option of a supplier that has no quote yet: how far it is, and when to ask it again."""
    return {
        **option,
        ask_again.STATUS: record[ask_again.STATUS],
        ask_again.RETRY_AFTER: record[ask_again.RETRY_AFTER],
        "error": ask_again.in_words(record),
    }


async def supplier_option(
    ctx: "Context", cart_item, provider_name: str, qos=None, asking: typing.Optional[Quotes] = None
):
    """What one supplier asks for one line item: a dict with its 'price' and 'currency', or its 'error'."""
    from .plugin_provider_data_cart import ProviderCart
    from .plugin_request_provider_quote import ProviderRequestQuote

    provider = ctx.get_provider(provider_name)
    if provider is None:
        return None

    cart = ProviderCart(qos=qos)
    item = None
    try:
        item = await _loaded(cart, provider, provider_name, cart_item)
        record = await (asking or Quotes(ctx)).ask_async(provider, ProviderRequestQuote(cart))
    except Exception as e:
        # One supplier that will not quote is not a failure of the request: the
        # others still have prices, and why this one did not is worth showing.
        pc_logging.debug("No quote from %s for %s: %s" % (provider_name, cart_item.name, e))
        return {**_offer(provider, provider_name, item or cart.parts.get(cart_item.name)), "error": str(e)}

    option = {**_offer(provider, provider_name, item), "requestId": record["id"]}
    if record["status"] in ask_again.UNFINISHED:
        return _to_come(option, record)
    if record["status"] == ask_again.FAILED and record["error"]:
        return {**option, "error": record["error"]}
    return _quoted(option, quote_of(record) or {})


async def split_options(
    ctx: "Context", cart_item, shares, ones, qos=None, asking: typing.Optional[Quotes] = None
) -> list:
    """The option of buying a line item from more than one supplier: a list of one, or of none where it is not split.

    'shares' and 'ones' are 'supply_split.allot_async()' of it. Where even
    together they do not have all of it, there is nothing to order: then an
    option for each that has some, which says so as its 'error'.
    """
    if not all(name for name, _count in shares):
        return _too_few(cart_item, dict(shares))
    if len(shares) == 1:
        # One supplier has all of it, and is an option already.
        return []

    split = []
    for name, count in shares:
        option = await supplier_option(ctx, ones[name], name, qos, asking)
        if option is None:
            return []
        split.append({**option, "count": count})
    option = {"name": " + ".join(one["name"] for one in split), "count": cart_item.count, "split": split}
    in_currencies = sorted({one.get("currency") or "" for one in split})
    unquoted = ["%s: %s" % (one["name"], one["error"]) for one in split if "error" in one]
    if unquoted:
        option["error"] = "; ".join(unquoted)
    elif len(in_currencies) > 1:
        option["error"] = "they quote in %s, which cannot be added up" % " and ".join(in_currencies)
    else:
        prices = [one.get("price") for one in split]
        option["currency"] = in_currencies[0] or None
        option["price"] = None if None in prices else sum(prices)
    return [option]


def _too_few(cart_item, given: dict) -> list:
    """An option for each supplier that has any of a line nobody can supply, saying how many of it: 'given'."""
    options = []
    for name, has in (getattr(cart_item, "stock_by_provider", None) or {}).items():
        if not has.all and not has.pieces:
            continue
        count = given.get(name, 0)
        error = "it has %d of the %d" % (count, cart_item.count)
        if has.all or count < has.pieces:
            error += " once the other items have theirs"
        options.append({"name": name, "count": count, "error": error})
    return options


def as_price(value):
    """A quoted price as a number, or None when the provider did not give one.

    A quote is whatever a provider's own script put in it, and everything
    downstream of here treats the price as a number: the options are sorted by
    it and the cheapest of each are added up. A string where a number belongs
    would fail the whole request rather than the one supplier that sent it, so it
    is read as "no price" instead.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    # A quote of NaN or infinity sorts and sums as nonsense.
    return price if math.isfinite(price) else None


def provider_currency(provider):
    """What a provider quotes in, when its configuration says.

    A quote carries 'price' as a bare number, so the unit has to come from
    somewhere else; a store declares it as a parameter (see
    ``examples/provider_store``).
    """
    from .plugin_provider import declared_currency

    return declared_currency(getattr(provider, "config", None))


def totals(items) -> list:
    """What ordering every line item from its cheapest supplier would come to: ``[{"currency", "price", "estimated"}]``.

    Kept per currency rather than added up into one number: two suppliers that
    quote in different currencies cannot be summed without an exchange rate, and
    PartCAD has none.

    The items of one set - line items naming the same vendor and SKU, each as
    the 'item_in_sku' it is - are counted once, as one order of the set from one
    supplier: the cheapest of those that quoted every item of it - or from the
    suppliers one of its items is split between (see 'set_offers'). A set that
    cannot be had that way is left out, as an item nobody priced is.

    Of the items one supplier quoted together, some can be cheapest from another: those left are
    what the supplier says each comes to, and all it asks for beside them (see '_together_costs').
    'estimated' names the suppliers that is so of, and is not there where there are none.
    """
    chosen: dict = {}
    for item in items:
        if _in_set(item):
            continue
        best = item["suppliers"][0] if item["suppliers"] else None
        if best is None or best.get("price") is None:
            continue
        chosen.setdefault(best.get("currency") or "", []).append((item["name"], best))
    added = {currency: _added_up(lines) for currency, lines in chosen.items()}
    found = {currency: price for currency, (price, _estimated) in added.items()}
    for members in _sets(items):
        offers = set_offers(members)
        if offers:
            price, currency, _name = min(offers)
            found[currency] = found.get(currency, 0.0) + price
    return [
        {
            "currency": currency or None,
            "price": price,
            **({"estimated": added[currency][1]} if added.get(currency, (0.0, []))[1] else {}),
        }
        for currency, price in sorted(found.items())
    ]


def _added_up(chosen) -> tuple:
    """(what the lines 'chosen' come to, the suppliers whose part in it is an estimate): '[(line, its option)]'."""
    price = 0.0
    together: dict = {}
    for name, option in chosen:
        whole = option.get("together")
        if whole and whole.get("price") is not None:
            _whole, lines = together.setdefault((option["name"], option.get("requestId")), (whole, {}))
            lines[name] = option["price"]
        else:
            price += option["price"]
    for whole, lines in together.values():
        price += _together_costs(whole, lines)
    return price, sorted({name for (name, _id), (whole, lines) in together.items() if len(lines) < len(whole["items"])})


def _together_costs(whole: dict, chosen: dict) -> float:
    """What the lines 'chosen' cost of those one supplier priced together: '{line: its share of the price}'.

    All of them cost what was quoted. Fewer have the postage or the small-order fee of the whole to
    themselves, and no discount that was for all of them: as near as can be said without asking again.
    """
    if len(chosen) == len(whole["items"]):
        return whole["price"]
    each = dict(zip(whole["items"], whole.get("each") or []))
    if not all(name in each for name in chosen):
        return sum(chosen.values())
    return sum(each[name] for name in chosen) + max(whole["price"] - sum(each.values()), 0.0)


def _in_set(item) -> bool:
    """Whether a line item is one item of a set: what it names is bought with others under one vendor and SKU."""
    return bool(item.get("item_in_sku") and item.get("vendor") and item.get("sku"))


def _sets(items) -> list:
    """The line items of each set, a list per vendor and SKU, in the order they first appear."""
    sets = {}
    for item in items:
        if _in_set(item):
            sets.setdefault((item["vendor"], item["sku"]), []).append(item)
    return list(sets.values())


def set_offers(members) -> list:
    """``[(price, currency, supplier)]``: what each supplier that quoted every item of one set asks for the set.

    Each item was quoted on its own, and each quote is for as many whole sets as
    that item needs: added up, a shaft and the clip it comes with would pay for
    the set twice. What is ordered is the set, as many times as the most
    demanding item needs (see 'skus_to_order()'), so what one supplier asks for
    it is the largest of its quotes for the items -- of the items it orders
    under one SKU. A supplier can sell one item of the set under another SKU
    (an alias's, see 'Context.offer_at'), and that is another order: each SKU it
    orders is priced on its own, and they are added up. So is each supplier's
    where an item is split between several ('split_options'), and the others are
    then had from the same ones.
    """
    return [(price, currency, " + ".join(map(str, names))) for price, currency, names in _set_orders(members)]


def _set_orders(members) -> list:
    """'set_offers()', with whom each is ordered from as a tuple of names.

    The set is looked for at one supplier, and at the suppliers one of its items
    is split between: there another item can be had from any of them, whole or
    split (see '_cheapest_together').
    """
    ways = [
        [
            (option.get("currency") or "", _orders(item, option))
            for option in item["suppliers"]
            if option.get("price") is not None
        ]
        for item in members
    ]
    found = {}
    for currency, group in dict.fromkeys((cur, _suppliers(orders)) for options in ways for cur, orders in options):
        there = [
            [orders for cur, orders in options if cur == currency and _suppliers(orders) <= group] for options in ways
        ]
        if not all(there):
            continue
        chosen = _cheapest_together(there)
        names = tuple(dict.fromkeys(name for orders in chosen for name, *_what in orders))
        found[(_cost(chosen), currency, names)] = None
    return list(found)


# The most combinations of what the items of a set can be bought as that are all tried.
_ALL_TRIED = 4096


def _cheapest_together(there: list) -> list:
    """One of the options of each item, such that together they cost the least.

    An option that is dearer on its own can cost nothing more, being in a set
    that is bought for another item anyway, so every combination is tried. Where
    those are too many, it is settled one item at a time from the cheapest of
    each, which can come to more than the least there is.
    """
    if math.prod(map(len, there)) <= _ALL_TRIED:
        return list(min(itertools.product(*there), key=_cost))
    chosen = [min(options, key=lambda orders: _cost([orders])) for options in there]
    cost, before = _cost(chosen), math.inf
    while cost < before:
        before = cost
        for index, options in enumerate(there):
            chosen[index] = min(
                [chosen[index]] + options,
                key=lambda orders, index=index: _cost(chosen[:index] + [orders] + chosen[index + 1 :]),
            )
        cost = _cost(chosen)
    return chosen


def _orders(item, option) -> dict:
    """What an option of an item of a set orders, and for how much: '{(supplier, vendor, SKU): price}'."""
    return {
        (one.get("name"), one.get("vendor") or item.get("vendor"), one.get("sku") or item.get("sku")): one["price"]
        for one in option.get("split") or [option]
    }


def _suppliers(orders: dict) -> frozenset:
    return frozenset(name for name, _vendor, _sku in orders)


def _cost(chosen: typing.Iterable[dict]) -> float:
    """What the orders of the items of a set come to: each once, for the item that needs the most of it."""
    most: dict = {}
    for orders in chosen:
        for order, price in orders.items():
            most[order] = max(price, most.get(order, price))
    return sum(most.values())


def _bought_from(option) -> set:
    """The names of the suppliers an option is ordered from: its own, or each of a split's."""
    return {one.get("name") for one in option.get("split") or [option]}


def unpriced(items) -> list:
    """The names of the line items 'totals' leaves out: nobody priced them, or no one supplier priced their set whole."""
    missing = []
    for item in items:
        if _in_set(item):
            continue
        best = item["suppliers"][0] if item["suppliers"] else None
        if best is None or best.get("price") is None:
            missing.append(item["name"])
    for members in _sets(items):
        if not set_offers(members):
            missing.extend(item["name"] for item in members)
    return missing


def currencies(items) -> list:
    """Every currency some supplier quoted a line item in, '' for one a supplier did not name."""
    return sorted(
        {
            option.get("currency") or ""
            for item in items
            for option in item["suppliers"]
            if option.get("price") is not None
        }
    )


def total_in(items, currency: str):
    """(what ordering every line item in 'currency' comes to, [whom from]), or None where something is not quoted in it.

    Each line item from the cheapest supplier quoting it in that currency, and
    each set from the cheapest that quoted the whole of it in it ('set_offers').
    The cheapest of several currencies is not a thing PartCAD can say -- it has
    no exchange rate -- so a total is of one currency or none: what buying the
    object in US dollars costs, and whether it can be bought in them at all.
    Where the items are quoted in more than one, they are to be those of
    'quote_async()' in this one: only there is what a supplier has counted once.
    Of what one supplier quoted together, it is what 'totals()' says as well.
    """
    chosen = []
    suppliers = set()
    for item in items:
        if _in_set(item):
            continue
        offers = [
            option
            for option in item["suppliers"]
            if option.get("price") is not None and (option.get("currency") or "") == currency
        ]
        if not offers:
            return None
        best = min(offers, key=lambda option: option["price"])
        chosen.append((item["name"], best))
        suppliers.update(_bought_from(best))
    total, _estimated = _added_up(chosen)
    for members in _sets(items):
        offers = [offer for offer in _set_orders(members) if offer[1] == currency]
        if not offers:
            return None
        # One order rather than two where they cost the same.
        price, _currency, names = min(offers, key=lambda offer: (offer[0], len(offer[2]), offer[2]))
        total += price
        suppliers.update(names)
    return total, sorted(str(name) for name in suppliers)
