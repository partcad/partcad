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

import copy
import math
import typing

from . import logging as pc_logging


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


async def stock_of(provider, item) -> Stock:
    """What 'provider' has of 'item': all of it, some of it where it says how many, or nothing."""
    ask = getattr(provider, "stock_of", None)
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


async def ask_for_the_rest(ctx, item, cart=None) -> None:
    """Ask who does not have all of 'item' for what is left of it once the suppliers before have given what they have.

    Only those that said no without saying how many they have: a shop out of ten
    may have the six that are not on the shelf. What each answers is recorded as
    the others' is, in 'ProviderCartItem.stock_by_provider'. Nobody is asked
    twice about a line that no supplier has a part of.
    """
    needed = item.count
    for name, has in list(item.stock_by_provider.items()):
        if has.all:
            # It has the rest as well.
            return
        if has.pieces is None and needed < item.count:
            rest = copy.deepcopy(item)
            rest.count = needed
            try:
                await ctx.offer_at(ctx.get_provider(name), rest, cart)
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("Not asking %s about the rest of %s: %s" % (name, item.name, e))
                continue
            found = rest.stock_by_provider[name]
            if found.all and found.pieces is None:
                found = found._replace(pieces=needed)
            has = item.stock_by_provider[name] = found._replace(all=False)
            if name in rest.offer_by_provider:
                item.offer_by_provider[name] = rest.offer_by_provider[name]
        needed -= min(needed, has.pieces or 0)
        if not needed:
            return


def _left_with(name: str, has: Stock, left: dict) -> typing.Optional[int]:
    """How many the supplier has that no line before took; None for as many as are asked for."""
    if not has.all and has.pieces is None:
        return 0
    return left.get((name, has.what), has.pieces)


def share_out(item, left: typing.Optional[dict] = None) -> Shares:
    """'item' over the suppliers that have it, in the order they were asked, each for what it has.

    'left' is what the lines before it left of what each has. The last share is
    '' for what nobody has.
    """
    needed, shares = item.count, []
    for name, has in item.stock_by_provider.items():
        there = _left_with(name, has, left or {})
        taken = needed if there is None else min(needed, there)
        if taken > 0:
            shares.append((name, taken))
            needed -= taken
        if not needed:
            return shares
    return shares + [("", needed)]


async def split_lines(ctx, cart, preferred: dict) -> dict:
    """'preferred', with every line split that no one supplier is to supply whole.

    'preferred' is 'Context.select_preferred_suppliers()': the supplier of each
    line by its spec, '' for nobody. It comes back with a list of '(supplier,
    count)' for a line that is split, the last of them '' when what is left of
    it is nobody's to supply.

    A supplier that comes before the preferred one and has some of the line is
    given what it has: the suppliers are asked in the order the package names
    them, and "what is on the shelf, then the shops" is what that order says.

    Two lines can be supplied from the same parts - two objects with one SKU, or
    bought from two vendors and lying in one box - so what one line takes is gone
    for the next, as far as the supplier says how many there are.

    With 'cart.cheapest' a line is split only where that costs less than buying
    all of it from one supplier.
    """
    left: dict = {}
    result = {}
    for item in cart.parts.values():
        spec = str(item)
        if spec not in preferred:
            continue
        asked = getattr(item, "stock_by_provider", None)
        if not asked:
            result[spec] = preferred[spec]
            continue
        shares = share_out(item, left)
        if len(shares) > 1 and getattr(cart, "cheapest", False):
            shares = await _cheaper(ctx, cart, item, shares, left)
        for name, count in shares:
            there = _left_with(name, asked[name], left) if name else None
            if there is not None:
                left[(name, asked[name].what)] = there - count
        nobody = sum(count for name, count in shares if not name)
        if nobody and sum(item.count if has.all else has.pieces or 0 for has in asked.values()) >= item.count:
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


async def _cheaper(ctx, cart, item, shares: Shares, left: dict) -> Shares:
    """'shares', or all of 'item' from the one supplier asking the least, whichever costs less.

    One order rather than two where they cost the same. A price that is not
    known is no reason to prefer what has it.
    """
    whole = next(
        (
            name
            for name, has in item.stock_by_provider.items()
            if has.all and (_left_with(name, has, left) is None or _left_with(name, has, left) >= item.count)
        ),
        None,
    )
    if whole is None:
        return shares
    at_once = item.price_by_provider.get(whole)
    split = 0.0
    for name, count in shares:
        one = await share(ctx, cart, item, name, count)
        price = await ctx.price_at(ctx.get_provider(name), one, cart)
        if price is None:
            return [(whole, item.count)]
        split += price
    return shares if at_once is None or split < at_once else [(whole, item.count)]


async def share(ctx, cart, item, provider_name: str, count: int):
    """'count' of 'item' as one supplier is to supply them: a copy of it, ordered the way that supplier sells so many.

    Which pack is the one to buy is a question of how many (see
    'ProviderCartItem.candidates'), so a supplier that can sell it more than one
    way is asked again: a reel for the thousand is not a reel for the forty the
    shelf is short of.
    """
    one = copy.deepcopy(item)
    one.count = count
    await settle_share(ctx, cart, one, provider_name, item.count)
    return one


async def settle_share(ctx, cart, one, provider_name: str, whole: int) -> None:
    """Order 'one', which may be some of a line of 'whole', the way the supplier sells that many (see 'share')."""
    if one.count != whole and len(one.candidates()) > 1:
        await ctx.offer_at(ctx.get_provider(provider_name), one, cart, price=bool(getattr(cart, "cheapest", False)))
    one.use_offer_of(provider_name)
