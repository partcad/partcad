#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""One line of a cart from more than one supplier: what the first has of it, and the rest from the next.

A supplier is asked whether it has a line, and one that has all of it is given
all of it. One that has some can say how many ('pieces' in its answer to
"avail"): four screws on the shelf of the ten that are needed. It is then given
those four, and the six are asked of the suppliers after it, in the order they
are asked anyway. What is bought is worked out from the six - two bags of five,
or one if five of the ten were there - rather than from the ten.

It is the supplier's to offer. One that does not say how many it has is never the
first to be given a part of a line: it has all of it or it does not, which is all
there was to say before. It can still be given the rest of one: asked for ten and
saying no, it is asked again for the six that nobody before it has.

A line that is split is a list of '(supplier, count)' where one that is not is
the name of its supplier. By a list and not by one more key per part of it: two
suppliers can have as many each, and '<name>#5' twice is one key.
"""

import asyncio
import copy
import math
import typing

from . import logging as pc_logging

if typing.TYPE_CHECKING:
    from .context import Context


class Stock(typing.NamedTuple):
    """What a supplier has of what it was asked for."""

    # Whether it has all of it.
    all: bool
    # How many parts it has, whether or not that is enough, 0 for none; None when
    # it does not say. Parts, not SKUs: two bags of five screws are ten.
    pieces: typing.Optional[int] = None
    # What the count is of: two lines of a cart with the same are supplied from
    # the same ones.
    what: typing.Any = None
    # Whether 'pieces' is a count, rather than how many of this one line it said
    # yes to: who only says yes and no can have more, and is asked about each line.
    counted: bool = True


# A line's supplier: its name, '' when nobody has it, or a list of
# '(supplier, count)' for one that is split.
Shares = list[tuple[str, int]]
Supplier = typing.Union[str, Shares]


def read_stock(answer, item) -> Stock:
    """What a store's answer to "avail" says it has of 'item', a 'ProviderCartItem'.

    'answer' is whatever its script put in 'output'. A count that is no count is
    read as none given, and so is one that contradicts 'available': a store that
    has nine of the two asked for and will not sell them has a reason, and one
    that says yes to ten and counts three is taken at its yes.
    """
    if not isinstance(answer, dict):
        return Stock(False)
    everything = bool(answer.get("available"))
    pieces = answer.get("pieces")
    if isinstance(pieces, bool) or not isinstance(pieces, (int, float)) or not math.isfinite(pieces):
        pieces = None
    else:
        pieces = math.floor(pieces)
        if pieces < 0 or everything != (pieces >= item.count):
            pieces = None
    part = answer.get("part")
    what = part if isinstance(part, str) and part else (item.vendor, item.sku)
    # Each kind of thing in a set is counted on its own: one set holds four
    # nuts and six screws, and the nuts taken leave the screws where they are.
    return Stock(everything, pieces, (what, getattr(item, "item_in_sku", None)))


async def stock_of_async(provider, item) -> Stock:
    """What 'provider' has of 'item': all of it, some of it where it says how many, or nothing."""
    ask = getattr(provider, "stock_of_async", None)
    if ask is not None:
        return await ask(item)
    return Stock(bool(await provider.is_part_available(item)))


def some_of(item) -> Shares:
    """The suppliers that were asked about 'item' and have some of it, not all: [(name, how many)]."""
    stock = getattr(item, "stock_by_provider", None) or {}
    return [(name, has.pieces) for name, has in stock.items() if not has.all and has.pieces]


def in_words(shares: Shares) -> str:
    return ", ".join("%s has %d" % share for share in shares)


def shares_of(supplier: Supplier, count: int) -> Shares:
    """A line's supplier as shares: one of all 'count' of it where it is not split."""
    return [(supplier, count)] if isinstance(supplier, str) else list(supplier)


def missing(cart, suppliers: dict) -> dict:
    """How many of each line nobody supplies, by the name of the item; lines that are all supplied left out."""
    short = {}
    for name, item in cart.parts.items():
        if str(item) in suppliers:
            count = sum(count for who, count in shares_of(suppliers[str(item)], item.count) if not who)
            if count:
                short[name] = count
    return short


async def ask_for_the_rest_async(ctx: "Context", item, cart=None, taken: typing.Optional[dict] = None) -> None:
    """Ask who does not have all of 'item' for what is left of it once the suppliers before have given what they have.

    Only those that said no without saying how many they have: a shop out of ten
    may have the six that are not on the shelf. What each answers is recorded as
    the others' is, in 'ProviderCartItem.stock_by_provider'. Nobody is asked
    twice about a line that no supplier has a part of.

    'taken' is what the lines before it took of what each has (see 'take()'), for
    a line that is short of that: who said yes to the six is asked for the eight
    there are to find now, and still has the six where it says no.
    """
    needed = item.count
    for name, has in list(item.stock_by_provider.items()):
        more = has.pieces is None or not has.counted and has.pieces < needed
        if not has.all and more and needed < item.count:
            rest = copy.deepcopy(item)
            rest.count = needed
            try:
                await ctx.offer_at(ctx.get_provider(name), rest, cart)
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("Not asking %s about the rest of %s: %s" % (name, item.name, e))
            else:
                found = rest.stock_by_provider[name]
                if found.all and found.pieces is None:
                    found = found._replace(pieces=needed, counted=False)
                if found.pieces is not None or has.pieces is None:
                    has = item.stock_by_provider[name] = found._replace(all=False)
                    if name in rest.offer_by_provider:
                        item.offer_by_provider[name] = rest.offer_by_provider[name]
        there = _left_with(name, has, taken)
        needed -= needed if there is None else min(needed, there)
        if not needed:
            return


def _left_with(name: str, has: Stock, taken: typing.Optional[dict]) -> typing.Optional[int]:
    """How many the supplier has that no line before took; None for as many as are asked for.

    Out of what it said it has when it was asked about this line: the count it
    gave for the one before is older.
    """
    if has.pieces is None:
        return None if has.all else 0
    if not has.counted:
        return has.pieces
    return max(0, has.pieces - (taken or {}).get((name, has.what), 0))


def _stock(item) -> dict:
    """What each supplier has of 'item', by its name; empty for one that nobody was asked about."""
    return getattr(item, "stock_by_provider", None) or {}


def has_left(item, name: str, taken: typing.Optional[dict]) -> bool:
    """Whether the supplier has all of 'item' besides what the lines before it took: True for one that never said."""
    has = _stock(item).get(name)
    there = None if has is None else _left_with(name, has, taken)
    return there is None or there >= item.count


def share_out(item, taken: typing.Optional[dict] = None) -> Shares:
    """'item' over the suppliers that have it, in the order they were asked, each for what it has.

    'taken' is what the lines before it took of that (see 'take()'). The last
    share is '' for what nobody has.
    """
    needed, shares = item.count, []
    for name, has in _stock(item).items():
        there = _left_with(name, has, taken)
        count = needed if there is None else min(needed, there)
        if count > 0:
            shares.append((name, count))
            needed -= count
        if not needed:
            return shares
    return shares + [("", needed)]


async def allot_async(ctx: "Context", cart, item, taken: dict) -> tuple[Shares, dict]:
    """Who supplies how many of 'item', once the lines before it have theirs: '(shares, {supplier: item})'.

    The second is what each share of a line that is split is ordered as (see
    'share_async'); empty for a line that is not. Nothing is added to 'taken',
    which is what those lines took of what each supplier has: that is 'take()',
    for whoever settles on these shares.
    """
    shares = share_out(item, taken)
    if not shares[-1][0] and any((name, has.what) in taken for name, has in _stock(item).items()):
        # Short of what the lines before it took. Who was not asked for a part
        # of this line, since another had all of it, may have what is missing.
        await ask_for_the_rest_async(ctx, item, cart, taken)
        shares = share_out(item, taken)
    if len(shares) == 1:
        return shares, {}
    return shares, {name: await share_async(ctx, cart, item, name, count, taken) for name, count in shares if name}


def take(item, shares: Shares, ones: dict, taken: dict) -> None:
    """Add 'shares' of 'item' to 'taken': how many of what each supplier has are spoken for, '{(supplier, what): count}'.

    By the stock each share is ordered from, which is not always what the whole
    line was found as ('ones', see 'allot_async'): a pack of ten for the ten, and
    singles for the six. Nothing is counted of a supplier that does not count.
    """
    for name, count in shares:
        has = _stock(ones.get(name, item)).get(name)
        if has is not None and has.pieces is not None and has.counted:
            taken[(name, has.what)] = taken.get((name, has.what), 0) + count


def split_lines(ctx: "Context", cart, preferred: dict) -> dict:
    """'split_lines_async()', for a caller with no loop running."""
    return asyncio.run(split_lines_async(ctx, cart, preferred))


async def split_lines_async(ctx: "Context", cart, preferred: dict) -> dict:
    """'preferred', with every line split that no one supplier is to supply whole.

    'preferred' is 'Context.select_preferred_suppliers()': the supplier of each
    line by its spec, '' for nobody. It comes back with a list of '(supplier,
    count)' for a line that is split, the last of them '' when what is left of
    it is nobody's to supply. How each share is ordered is recorded on the item,
    as 'prepare_supplier_carts()' reads it ('offer_by_provider').

    A supplier that comes before the preferred one and has some of the line is
    given what it has: the suppliers are asked in the order the package names
    them, and "what is on the shelf, then the shops" is what that order says.

    Two lines can be supplied from the same parts - two objects with one SKU, or
    bought from two vendors and lying in one box - so what one line takes is gone
    for the next, as far as the supplier says how many there are.

    With 'cart.cheapest' a line is split only where that costs less than buying
    all of it from one supplier.
    """
    taken: dict = {}
    result = {}
    for item in cart.parts.values():
        spec = str(item)
        if spec not in preferred:
            continue
        if not _stock(item):
            result[spec] = preferred[spec]
            continue
        shares, ones = await allot_async(ctx, cart, item, taken)
        if ones and getattr(cart, "cheapest", False):
            whole = await _cheaper_whole_async(ctx, cart, item, shares, ones, taken)
            if whole is not None:
                shares, ones = [(whole, item.count)], {}
        take(item, shares, ones, taken)
        for name, one in ones.items():
            if name in one.offer_by_provider:
                item.offer_by_provider[name] = one.offer_by_provider[name]
        nobody = sum(count for name, count in shares if not name)
        if nobody and sum(item.count if has.all else has.pieces or 0 for has in _stock(item).values()) >= item.count:
            # Enough on its own, as far as each supplier was asked: other lines
            # of this cart took it. Any other shortage was reported when the
            # suppliers were asked.
            say = pc_logging.info if getattr(item, "optional", False) else pc_logging.error
            say(
                "No supplier found for %d of the %d %s: the rest of the cart takes them"
                % (nobody, item.count, item.name)
            )
        result[spec] = shares[0][0] if len(shares) == 1 else shares
    return result


async def _cheaper_whole_async(
    ctx: "Context", cart, item, shares: Shares, ones: dict, taken: dict
) -> typing.Optional[str]:
    """The supplier to buy all of 'item' from rather than 'shares' of it, or None where the shares cost less.

    One order rather than two where they cost the same. A price that is not
    known is no reason to prefer what has it, and neither are two that are not
    in one currency: there is no telling which is less.
    """
    whole = next((name for name, has in _stock(item).items() if has.all and has_left(item, name, taken)), None)
    if whole is None:
        return None
    at_once = item.price_by_provider.get(whole)
    split = 0.0
    currencies = set() if at_once is None else {item.currency_by_provider.get(whole)}
    for name, _count in shares:
        price, currency = await ctx.price_at_async(ctx.get_provider(name), ones[name], cart)
        currencies.add(currency)
        if price is None or len(currencies) > 1:
            return whole
        split += price
    return None if at_once is None or split < at_once else whole


async def share_async(ctx: "Context", cart, item, provider_name: str, count: int, taken: typing.Optional[dict] = None):
    """'count' of 'item' as one supplier is to supply them: a copy of it, ordered the way that supplier sells so many.

    Which pack is the one to buy is a question of how many (see
    'ProviderCartItem.candidates'), so a supplier that can sell it more than one
    way is asked again: a reel for the thousand is not a reel for the forty the
    shelf is short of. Unless the lines before it left too few of that ('taken'):
    then it is ordered as the supplier was found to have it.
    """
    one = copy.deepcopy(item)
    one.count = count
    if count != item.count and len(one.candidates()) > 1:
        again = copy.deepcopy(one)
        cheapest = bool(getattr(cart, "cheapest", False))
        await ctx.offer_at(ctx.get_provider(provider_name), again, cart, price=cheapest)
        if has_left(again, provider_name, taken):
            one = again
    one.use_offer_of(provider_name)
    return one
