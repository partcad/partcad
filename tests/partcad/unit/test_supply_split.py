#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""One line of a cart from two suppliers: what the first has of it, and the rest from the next.

Ten bolts, four of them in the east store: it is given the four and the west
store the six ('partcad.supply_split'). The stores are stood in for, and say how
many they have or only whether they have enough; the example the documentation
points at is quoted for real at the end.
"""

import asyncio
import types

import pytest

import partcad as pc
from partcad import requirements, supply_quote, supply_split
from partcad.plugin_provider_data_cart import ProviderCart, ProviderCartItem
from partcad.supply_split import Stock, read_stock

PACKAGE = "tests/partcad/unit/data/two_stores/partcad.yaml"
EAST, WEST = "//east:store", "//west:store"
BOLT = "//:bolt"


class _Store:
    """A store with so many of each SKU, at so much for each: 'tells' says how many, or only whether it is enough."""

    def __init__(self, name, stock, price=1.0, tells=True, currency="USD"):
        self.name, self.stock, self.price, self.tells, self.currency = name, stock, price, tells, currency
        self.asked, self.quoted = [], []

    def is_qos_available(self, qos):
        return True

    async def load(self, item):
        pass

    async def stock_of_async(self, item):
        self.asked.append((item.sku, item.count))
        there = self.stock.get(item.sku, 0)
        return read_stock({"available": there >= item.count, "pieces": there if self.tells else None}, item)

    async def is_part_available(self, item):
        return (await self.stock_of_async(item)).all

    async def query_quote(self, request):
        self.quoted.append({name: item.count for name, item in request.cart.parts.items()})
        packs = sum(-(-item.count // int(item.count_per_sku or 1)) for item in request.cart.parts.values())
        price = None if self.price is None else self.price * packs
        return {"price": price, "currency": self.currency, "cartId": "%s of %d" % (self.name, packs)}


@pytest.fixture
def context():
    def made(east, west):
        ctx = pc.Context(PACKAGE)
        stores = {EAST: east, WEST: west}
        ctx.get_provider = lambda name, extra=None: stores.get(name)
        return ctx

    return made


def _split(ctx, *specs, cheapest=False, optional=False):
    """(who supplies what, the cart) of what the specs come to."""
    cart = ProviderCart()
    cart.cheapest = cheapest
    asyncio.run(cart.add_objects(ctx, list(specs)))
    for item in cart.parts.values():
        item.optional = optional
    preferred = ctx.select_preferred_suppliers(asyncio.run(ctx.find_suppliers(cart)))
    return supply_split.split_lines(ctx, cart, preferred), cart


def _carts(ctx, suppliers, cart):
    carts = asyncio.run(ctx.prepare_supplier_carts(suppliers, cart))
    return {name: {part: item.count for part, item in one.parts.items()} for name, one in carts.items()}


# --- what a store says it has ---


@pytest.mark.parametrize(
    "answer, all_of_it, pieces",
    [
        ({"available": True}, True, None),
        ({"available": False}, False, None),
        ({"available": False, "pieces": 4}, False, 4),
        ({"available": True, "pieces": 12}, True, 12),
        ({"available": False, "pieces": 0}, False, 0),
        ({"available": False, "pieces": 4.7}, False, 4),
        # What an older plugin said is a count of SKUs, or of what it would take.
        ({"available": False, "count": 4}, False, None),
        # No count, or one that says otherwise than 'available'.
        ({"available": False, "pieces": "4"}, False, None),
        ({"available": False, "pieces": True}, False, None),
        ({"available": False, "pieces": -1}, False, None),
        ({"available": False, "pieces": float("inf")}, False, None),
        ({"available": False, "pieces": 10}, False, None),
        ({"available": True, "pieces": 3}, True, None),
        (None, False, None),
        ("yes", False, None),
    ],
)
def test_what_a_store_says_it_has(answer, all_of_it, pieces):
    item = ProviderCartItem()
    item.count = 10
    assert read_stock(answer, item)[:2] == (all_of_it, pieces)


# --- who supplies what ---


def test_the_next_supplier_is_asked_for_what_the_first_does_not_have(context):
    east, west = _Store(EAST, {"BOLT-1": 4}), _Store(WEST, {"BOLT-1": 100})
    ctx = context(east, west)
    suppliers, cart = _split(ctx, BOLT + "#10")

    assert suppliers == {BOLT + "#10": [(EAST, 4), (WEST, 6)]}
    assert _carts(ctx, suppliers, cart) == {EAST: {BOLT: 4}, WEST: {BOLT: 6}}


def test_a_supplier_that_has_all_of_it_is_given_all_of_it(context):
    ctx = context(_Store(EAST, {"BOLT-1": 10}), _Store(WEST, {"BOLT-1": 100}))
    assert _split(ctx, BOLT + "#10")[0] == {BOLT + "#10": EAST}
    # And one asked first is not passed over for one that has some.
    ctx = context(_Store(EAST, {"BOLT-1": 100}), _Store(WEST, {"BOLT-1": 4}))
    assert _split(ctx, BOLT + "#10")[0] == {BOLT + "#10": EAST}


def test_a_supplier_that_does_not_say_how_many_is_not_given_a_part_of_a_line(context):
    ctx = context(_Store(EAST, {"BOLT-1": 4}, tells=False), _Store(WEST, {"BOLT-1": 100}))
    assert _split(ctx, BOLT + "#10")[0] == {BOLT + "#10": WEST}


def test_one_that_did_not_have_ten_is_asked_for_the_six(context):
    """It has eight, and says only that it has not ten: it is asked again, about what is left."""
    west = _Store(WEST, {"BOLT-1": 8}, tells=False)
    suppliers, _cart = _split(context(_Store(EAST, {"BOLT-1": 4}), west), BOLT + "#10")
    assert suppliers == {BOLT + "#10": [(EAST, 4), (WEST, 6)]}
    assert west.asked == [("BOLT-1", 10), ("BOLT-1", 6)]


def test_nobody_is_asked_again_about_what_no_one_has_a_part_of(context, caplog):
    west = _Store(WEST, {"BOLT-1": 8}, tells=False)
    suppliers, _cart = _split(context(_Store(EAST, {}), west), BOLT + "#10")
    assert suppliers == {BOLT + "#10": ""}
    assert west.asked == [("BOLT-1", 10)]
    assert "No supplier found for //:bolt" in caplog.text


def test_what_nobody_has_the_rest_of_is_an_error_that_says_who_has_how_many(context, caplog):
    ctx = context(_Store(EAST, {"BOLT-1": 4}), _Store(WEST, {"BOLT-1": 5}))
    suppliers, cart = _split(ctx, BOLT + "#10")
    assert suppliers == {BOLT + "#10": [(EAST, 4), (WEST, 5), ("", 1)]}
    said = [record for record in caplog.records if record.levelname == "ERROR"]
    assert [record.getMessage() for record in said] == [
        "Not enough of //:bolt, 10 needed: //east:store has 4, //west:store has 5"
    ]
    assert supply_split.missing(cart, suppliers) == {BOLT: 1}
    # It is quoted all the same, with what nobody has under no provider.
    assert _carts(ctx, suppliers, cart) == {EAST: {BOLT: 4}, WEST: {BOLT: 5}, "": {BOLT: 1}}


def test_what_may_go_unsupplied_goes_without_the_rest(context, caplog):
    ctx = context(_Store(EAST, {"BOLT-1": 4}), _Store(WEST, {"BOLT-1": 5}))
    suppliers, cart = _split(ctx, BOLT + "#10", optional=True)
    assert not [record for record in caplog.records if record.levelname == "ERROR"]
    kept, left_out = ctx.drop_unsupplied_optional(cart, suppliers)
    assert kept == {BOLT + "#10": [(EAST, 4), (WEST, 5)]} and left_out == [BOLT]


def test_two_suppliers_with_some_have_all_of_it_together(context, caplog):
    ctx = context(_Store(EAST, {"BOLT-1": 4}), _Store(WEST, {"BOLT-1": 7}))
    assert _split(ctx, BOLT + "#10")[0] == {BOLT + "#10": [(EAST, 4), (WEST, 6)]}
    assert not [record for record in caplog.records if record.levelname == "ERROR"]


def _lines(*lines):
    """A cart of lines as the suppliers were found to have them: (name, count, {supplier: Stock})."""
    cart = ProviderCart()
    for name, count, stock in lines:
        item = ProviderCartItem()
        item.name, item.count, item.stock_by_provider = name, count, stock
        cart.parts[name] = item
    return cart


def test_what_one_line_takes_is_gone_for_the_next(caplog):
    """Two objects bought as one thing: the seven on the shelf are not seven for each."""
    cart = _lines(
        ("a", 5, {"shelf": Stock(True, 7, "BOLT"), "shop": Stock(True)}),
        ("b", 5, {"shelf": Stock(True, 7, "BOLT"), "shop": Stock(True)}),
        ("c", 5, {"shelf": Stock(True, 7, "NUT"), "shop": Stock(True)}),
        ("d", 5, {"shelf": Stock(True, 7, "BOLT")}),
    )
    preferred = {"a#5": "shelf", "b#5": "shelf", "c#5": "shelf", "d#5": "shelf"}
    assert supply_split.split_lines(None, cart, preferred) == {
        "a#5": "shelf",
        "b#5": [("shelf", 2), ("shop", 3)],
        "c#5": "shelf",
        "d#5": "",
    }
    assert "No supplier found for 5 of the 5 d: the rest of the cart takes them" in caplog.text


def test_what_is_left_is_of_what_the_supplier_said_last():
    """Ten when it was asked about the first line, three when it was asked about the second: two of them are taken."""
    cart = _lines(
        ("a", 2, {"shelf": Stock(True, 10, "BOLT"), "shop": Stock(True)}),
        ("b", 6, {"shelf": Stock(False, 3, "BOLT"), "shop": Stock(True)}),
    )
    split = supply_split.split_lines(None, cart, {"a#2": "shelf", "b#6": "shop"})
    assert split == {"a#2": "shelf", "b#6": [("shelf", 1), ("shop", 5)]}


def test_two_parts_of_a_supplier_that_only_says_yes_are_not_one_stock():
    """A manufacturer that makes six of anything makes six of each."""

    class _Makes:
        name = "maker"

        async def is_part_available(self, item):
            return item.count <= 6

    class _Asks:
        def get_provider(self, name):
            return _Makes()

        async def offer_at(self, provider, item, cart=None):
            item.stock_by_provider[provider.name] = await supply_split.stock_of_async(provider, item)

    cart = _lines(
        ("a", 10, {"shelf": Stock(False, 4, "A"), "maker": Stock(False)}),
        ("b", 10, {"shelf": Stock(False, 4, "B"), "maker": Stock(False)}),
    )
    for item in cart.parts.values():
        asyncio.run(supply_split.ask_for_the_rest_async(_Asks(), item))
    assert supply_split.split_lines(_Asks(), cart, {"a#10": "", "b#10": ""}) == {
        "a#10": [("shelf", 4), ("maker", 6)],
        "b#10": [("shelf", 4), ("maker", 6)],
    }


@pytest.mark.parametrize("has, shares", [(8, [("shelf", 2), ("shop", 8)]), (7, [("shelf", 2), ("shop", 6), ("", 2)])])
def test_who_said_yes_to_a_part_of_a_line_is_asked_for_more_of_it(has, shares):
    """Four on the shelf leave six to find, which the shop says yes to; another line takes two of the four."""

    class _Shop:
        name = "shop"

        async def is_part_available(self, item):
            return item.count <= has

    class _Asks:
        def get_provider(self, name):
            return _Shop()

        async def offer_at(self, provider, item, cart=None):
            item.stock_by_provider[provider.name] = await supply_split.stock_of_async(provider, item)

    cart = _lines(
        ("a", 2, {"shelf": Stock(True, 4, "BOLT")}),
        ("b", 10, {"shelf": Stock(False, 4, "BOLT"), "shop": Stock(False)}),
    )
    for item in cart.parts.values():
        asyncio.run(supply_split.ask_for_the_rest_async(_Asks(), item))
    assert item.stock_by_provider["shop"].pieces == 6
    assert supply_split.split_lines(_Asks(), cart, {"a#2": "shelf", "b#10": ""}) == {"a#2": "shelf", "b#10": shares}


def test_who_could_not_be_asked_again_still_has_what_it_had():
    """Eight to find: the shop has six and cannot be asked for more, so the last one is asked for two, which it has."""

    class _Maker:
        name = "maker"

        async def is_part_available(self, item):
            return item.count <= 2

    class _Asks:
        def get_provider(self, name):
            return _Maker() if name == "maker" else None

        async def offer_at(self, provider, item, cart=None):
            if provider is None:
                raise ConnectionError("no answer")
            item.stock_by_provider[provider.name] = await supply_split.stock_of_async(provider, item)

    six = Stock(False, 6, "BOLT", counted=False)
    cart = _lines(("a", 10, {"shelf": Stock(False, 2, "BOLT"), "shop": six, "maker": Stock(False)}))
    (item,) = cart.parts.values()
    asyncio.run(supply_split.ask_for_the_rest_async(_Asks(), item))
    assert supply_split.share_out(item) == [("shelf", 2), ("shop", 6), ("maker", 2)]


def test_who_was_not_asked_for_a_part_of_a_line_is_asked_for_what_the_lines_before_took(context):
    """Seven on the shelf are enough for either line and not for both: the shop has not five, and has three."""
    shelf, shop = _Store(EAST, {"BOLT-1": 7}), _Store(WEST, {"BOLT-1": 3}, tells=False)
    ctx = context(shelf, shop)
    cart = _lines(
        ("a", 5, {EAST: Stock(True, 7, "BOLT-1"), WEST: Stock(False)}),
        ("b", 5, {EAST: Stock(True, 7, "BOLT-1"), WEST: Stock(False)}),
    )
    for item in cart.parts.values():
        item.vendor, item.sku = "maker", "BOLT-1"
    assert supply_split.split_lines(ctx, cart, {"a#5": EAST, "b#5": EAST}) == {
        "a#5": EAST,
        "b#5": [(EAST, 2), (WEST, 3)],
    }
    assert shelf.asked == [] and shop.asked == [("BOLT-1", 3)]


class _Sells:
    """A context whose one store sells an item as 'singles' and as 'tens', so many of each."""

    def __init__(self, **pieces):
        self.pieces = pieces

    def get_provider(self, name):
        return name

    async def offer_at(self, provider, item, cart=None, price=False):
        way = next(name for name, _record in item.offers if name != "tens" or item.count % 10 == 0)
        there = self.pieces[way]
        item.stock_by_provider[provider] = Stock(there >= item.count, there, way)
        item.offer_by_provider[provider] = way
        return (way, None) if there >= item.count else None


def _found_as_tens(name, count, **stock):
    """A line the shop was found to have as tens, sold there singly as well."""
    item = ProviderCartItem()
    item.name, item.count = name, count
    record = ProviderCartItem()
    item.offers = [("tens", record), ("singles", record)]
    item.stock_by_provider = {**stock, "shop": Stock(True, 100, "tens")}
    item.offer_by_provider = {"shop": "tens"}
    return item


@pytest.mark.parametrize(
    "singles, ordered_as, for_the_other",
    [
        # Six singles of the eight: the other line, all singles, has two of them.
        (8, "singles", [("shop", 2), ("", 4)]),
        # Too few singles for the six: as it was found to have it.
        (5, "tens", [("shop", 5), ("", 1)]),
    ],
)
def test_a_share_is_taken_from_the_stock_it_is_ordered_from(caplog, singles, ordered_as, for_the_other):
    first = _found_as_tens("a", 10, shelf=Stock(False, 4, "BOX"))
    other = ProviderCartItem()
    other.name, other.count = "b", 6
    other.stock_by_provider = {"shop": Stock(singles >= 6, singles, "singles")}
    cart = ProviderCart()
    cart.parts = {"a": first, "b": other}
    split = supply_split.split_lines(_Sells(singles=singles, tens=100), cart, {"a#10": "shop", "b#6": "shop"})
    assert split == {"a#10": [("shelf", 4), ("shop", 6)], "b#6": for_the_other}
    # Which is what the shop's cart is made with.
    assert first.offer_by_provider["shop"] == ordered_as


def test_a_share_is_not_ordered_from_what_another_line_took():
    """The first line has the singles: the six of the second are a pack of ten, rather than singles there are none of."""
    first = ProviderCartItem()
    first.name, first.count = "a", 8
    first.stock_by_provider = {"shop": Stock(True, 10, "singles")}
    second = _found_as_tens("b", 10, shelf=Stock(False, 4, "BOX"))
    cart = ProviderCart()
    cart.parts = {"a": first, "b": second}
    split = supply_split.split_lines(_Sells(singles=10, tens=100), cart, {"a#8": "shop", "b#10": "shop"})
    assert split == {"a#8": "shop", "b#10": [("shelf", 4), ("shop", 6)]}
    assert second.offer_by_provider["shop"] == "tens"


def test_each_kind_in_a_set_is_counted_on_its_own():
    """One kit of four nuts and six screws on the shelf, and two needed: what is left of both is one more kit."""
    from partcad.shape_config_store import skus_to_order

    items = []
    for kind, count, per_kit in (("nut", 8, 4), ("screw", 8, 6)):
        item = ProviderCartItem()
        item.name, item.count, item.vendor, item.sku = kind, count, "maker", "F-10"
        item.count_per_sku, item.item_in_sku = per_kit, kind
        item.stock_by_provider = {
            "shelf": read_stock({"available": False, "pieces": per_kit}, item),
            "shop": Stock(True),
        }
        items.append(item)
    cart = ProviderCart()
    cart.parts = {item.name: item for item in items}
    split = supply_split.split_lines(None, cart, {"nut#8": "shop", "screw#8": "shop"})
    assert split == {"nut#8": [("shelf", 4), ("shop", 4)], "screw#8": [("shelf", 6), ("shop", 2)]}
    for position, supplier in enumerate(("shelf", "shop")):
        shares = [split["%s#8" % item.name][position] for item in items]
        assert {name for name, _count in shares} == {supplier}
        lines = [
            (item.vendor, item.sku, item.item_in_sku, item.count_per_sku, count)
            for item, (_name, count) in zip(items, shares)
        ]
        assert skus_to_order(lines)[("maker", "F-10")]["count"] == 1


def test_the_rest_is_ordered_in_the_pack_that_suits_it(context):
    """The west store sells the screw singly here, and the east one in tens: each share is settled for its count."""
    asked = []

    class _Packs(_Store):
        async def stock_of_async(self, item):
            asked.append((item.via, item.count))
            return Stock(True) if item.count % int(item.count_per_sku or 1) == 0 else Stock(False)

    ctx = context(_Store(EAST, {}), _Packs(WEST, {}))
    one = ProviderCartItem()
    asyncio.run(one.set_spec(ctx, "//:board#20"))
    # Loads the stores' packages, whose aliases are the ways to order it.
    asyncio.run(ctx.find_part_suppliers(one))
    ways = [name for name, _record in one.candidates()]
    assert len(ways) > 1
    asked.clear()
    share = asyncio.run(supply_split.share_async(ctx, None, one, WEST, 7))
    assert share.count == 7 and share.count_per_sku in (None, 1)
    assert asked and {count for _via, count in asked} == {7}
    assert one.count == 20


# --- the cheapest ---


@pytest.mark.parametrize(
    "east, west, supplied",
    [
        # The four are free: the other six cost less than ten.
        (0.0, 1.0, [(EAST, 4), (WEST, 6)]),
        # The west store is the cheaper by the piece, and has all of it.
        (2.0, 1.0, WEST),
        # As much either way: one order rather than two.
        (1.0, 1.0, WEST),
        # Unknown is not free.
        (None, 1.0, WEST),
    ],
)
def test_cheapest_splits_a_line_only_where_that_costs_less(context, east, west, supplied):
    ctx = context(_Store(EAST, {"BOLT-1": 4}, price=east), _Store(WEST, {"BOLT-1": 100}, price=west))
    assert _split(ctx, BOLT + "#10", cheapest=True)[0] == {BOLT + "#10": supplied}


def test_cheapest_takes_the_cheaper_ones_first(context):
    """The one asked last is the cheaper, and has some: what it has is taken from it first."""
    ctx = context(_Store(EAST, {"BOLT-1": 100}, price=2.0), _Store(WEST, {"BOLT-1": 4}, price=1.0))
    assert _split(ctx, BOLT + "#10")[0] == {BOLT + "#10": EAST}
    assert _split(ctx, BOLT + "#10", cheapest=True)[0] == {BOLT + "#10": [(WEST, 4), (EAST, 6)]}


def test_cheapest_does_not_compare_two_currencies(context):
    """Four euros' worth and six dollars' are not less than ten dollars': all of it from the one that has it."""
    ctx = context(_Store(EAST, {"BOLT-1": 4}, price=0.1, currency="EUR"), _Store(WEST, {"BOLT-1": 100}))
    assert _split(ctx, BOLT + "#10", cheapest=True)[0] == {BOLT + "#10": WEST}


def test_who_has_some_is_taken_from_though_it_quotes_in_another_currency(context):
    """Where nobody has all of it there is nothing to compare: in the order they are asked."""
    ctx = context(
        _Store(EAST, {"BOLT-1": 6}, price=2.0, currency="EUR"), _Store(WEST, {"BOLT-1": 6}, price=1.0, currency="USD")
    )
    assert _split(ctx, BOLT + "#10", cheapest=True)[0] == {BOLT + "#10": [(EAST, 6), (WEST, 4)]}


# --- one supplier alone ---


def test_a_provider_that_is_named_supplies_what_it_has(context, caplog):
    east = _Store(EAST, {"BOLT-1": 4})
    ctx = context(east, _Store(WEST, {"BOLT-1": 100}))
    cart = ProviderCart()
    asyncio.run(cart.add_objects(ctx, [BOLT + "#10"]))
    preferred = asyncio.run(ctx.select_supplier(east, cart))
    assert supply_split.split_lines(ctx, cart, preferred) == {BOLT + "#10": [(EAST, 4), ("", 6)]}
    assert "//east:store has only 4 of the 10 //:bolt" in caplog.text


# --- what each line costs ---


def _quote(ctx, path=BOLT, count=10):
    """'quote_async' of so many bolts: the assembly that has them is stood in for."""
    cart = ProviderCart()
    asyncio.run(cart.add_objects(ctx, ["%s#%d" % (path, count)]))
    item = cart.parts[path]
    asyncio.run(supply_quote.item_suppliers(ctx, item, cart))
    shares, ones = asyncio.run(supply_split.allot_async(ctx, cart, item, {}))
    return item, asyncio.run(supply_quote.split_options(ctx, item, shares, ones))


def test_a_line_that_is_split_is_one_option_with_a_price(context):
    ctx = context(_Store(EAST, {"BOLT-1": 4}, price=0.0), _Store(WEST, {"BOLT-1": 100}, price=0.5))
    _item, (option,) = _quote(ctx)
    assert (option["name"], option["price"], option["currency"], option["count"]) == (
        "//east:store + //west:store",
        3.0,
        "USD",
        10,
    )
    assert [(one["name"], one["count"], one["price"], one["cartId"]) for one in option["split"]] == [
        (EAST, 4, 0.0, "//east:store of 4"),
        (WEST, 6, 3.0, "//west:store of 6"),
    ]


def test_an_object_costs_what_its_split_lines_do(context):
    """What 'price:' is held to, the Buy tab's total and what each component costs are one quote."""
    ctx = context(_Store(EAST, {"BOLT-1": 1}, price=0.0), _Store(WEST, {"BOLT-1": 100}, price=0.5))
    item, options = _quote(ctx, count=4)
    items = [{"name": BOLT, "count": item.count, "suppliers": options}]
    assert supply_quote.totals(items) == [{"currency": "USD", "price": 1.5}]
    assert supply_quote.unpriced(items) == []
    assert supply_quote.total_in(items, "USD") == (1.5, [EAST, WEST])
    from partcad.component_prices import unit_prices

    assert unit_prices(items)[BOLT]["price"] == pytest.approx(1.5 / 4)


def test_a_line_nobody_has_the_rest_of_has_no_price(context, caplog):
    ctx = context(_Store(EAST, {"BOLT-1": 4}), _Store(WEST, {}))
    _item, options = _quote(ctx)
    assert options == [{"name": EAST, "count": 4, "error": "it has 4 of the 10"}]
    assert supply_quote.unpriced([{"name": BOLT, "count": 10, "suppliers": options}]) == [BOLT]


def test_two_currencies_are_not_added_up(context):
    ctx = context(_Store(EAST, {"BOLT-1": 4}, currency="EUR"), _Store(WEST, {"BOLT-1": 100}))
    _item, (option,) = _quote(ctx)
    assert "price" not in option and option["error"] == "they quote in EUR and USD, which cannot be added up"


def test_a_line_one_supplier_has_all_of_is_not_split(context):
    ctx = context(_Store(EAST, {"BOLT-1": 10}), _Store(WEST, {"BOLT-1": 4}))
    assert _quote(ctx)[1] == []


def _assembly_of(monkeypatch, ctx, *names, count=10):
    """Have every cart be of an assembly of so many of each: lines that are all the one bolt the stores have."""

    async def add_object(self, ctx, path, recursive=False, bvb=None):
        for name in names:
            item = ProviderCartItem()
            await item.set_spec(ctx, "%s#%d" % (BOLT, count))
            self.parts[name] = item

    monkeypatch.setattr(ProviderCart, "add_object", add_object)


def _quote_lines(monkeypatch, ctx, *names, count=10):
    _assembly_of(monkeypatch, ctx, *names, count=count)
    return asyncio.run(supply_quote.quote_async(ctx, "//:frame"))


@pytest.mark.parametrize(
    "has, prices", [(10, {"EUR": (20.0, [WEST])}), (20, {"EUR": (20.0, [WEST]), "USD": (40.0, [EAST])})]
)
def test_the_price_in_a_currency_counts_what_a_supplier_has_once(context, monkeypatch, has, prices):
    """Ten for two lines of ten do not buy both in dollars, though it is the euros that are fewer."""
    ctx = context(_Store(EAST, {"BOLT-1": has}, price=2.0), _Store(WEST, {"BOLT-1": 100}, price=1.0, currency="EUR"))
    _assembly_of(monkeypatch, ctx, "b", "a")
    frame = types.SimpleNamespace(kind="assembly", project_name="//", name="frame")
    assert asyncio.run(requirements.price_async(ctx, frame)) == (prices, None)


def test_the_lines_of_an_object_share_what_a_supplier_has(context, monkeypatch):
    """Four on the shelf are four for one of the two lines, whichever the cart holds first."""
    ctx = context(_Store(EAST, {"BOLT-1": 4}, price=0.5), _Store(WEST, {"BOLT-1": 100}, price=1.0))
    quote = _quote_lines(monkeypatch, ctx, "b", "a")
    assert [item["name"] for item in quote["items"]] == ["a", "b"]
    offers = {item["name"]: [(one["name"], one["price"]) for one in item["suppliers"]] for item in quote["items"]}
    assert offers == {"b": [(EAST + " + " + WEST, 8.0), (WEST, 10.0)], "a": [(WEST, 10.0)]}
    assert quote["totals"] == [{"currency": "USD", "price": 18.0}]


def test_a_supplier_that_has_enough_for_one_line_only_is_no_offer_for_the_next(context, monkeypatch, caplog):
    ctx = context(_Store(EAST, {"BOLT-1": 12}, price=0.5), _Store(WEST, {}))
    first, second = _quote_lines(monkeypatch, ctx, "a", "b")["items"]
    assert [(one["name"], one["price"]) for one in first["suppliers"]] == [(EAST, 5.0)]
    assert second["suppliers"] == [
        {"name": EAST, "count": 2, "error": "it has 2 of the 10 once the other items have theirs"}
    ]


def test_an_offer_that_is_not_the_cheapest_takes_nothing(context, monkeypatch):
    """The shelf is the dearer here: nothing is bought from it, so it is offered for the second line as well."""
    ctx = context(_Store(EAST, {"BOLT-1": 12}, price=2.0), _Store(WEST, {"BOLT-1": 100}, price=1.0))
    quote = _quote_lines(monkeypatch, ctx, "a", "b")
    assert [[one["name"] for one in item["suppliers"]] for item in quote["items"]] == [[WEST, EAST]] * 2
    assert quote["totals"] == [{"currency": "USD", "price": 20.0}]


def _of_a_set(name, shelf, shop, whole=None, **alias):
    """One item of a set, split between the shelf and the shop, which can sell it as something else.

    'whole' is what each supplier that has all of it asks, and all there is where nothing is split.
    """
    offers = [{"name": one, "currency": "USD", "price": price} for one, price in (whole or {}).items()]
    if shelf is not None:
        split = [{"name": "shelf", "price": shelf}, {"name": "shop", "price": shop, **alias}]
        offers.append({"name": "shelf + shop", "currency": "USD", "price": shelf + shop, "split": split})
    return {"name": name, "count": 10, "item_in_sku": name, "vendor": "v", "sku": "kit", "suppliers": offers}


@pytest.mark.parametrize(
    "shaft, clip, price",
    [
        # One order of the set from each: the more demanding item's.
        (_of_a_set("shaft", 0.0, 6.0), _of_a_set("clip", 2.0, 3.0), 8.0),
        # The shop sells them apart: two orders there.
        (_of_a_set("shaft", 0.0, 6.0, vendor="w", sku="A"), _of_a_set("clip", 0.0, 3.0, vendor="w", sku="B"), 9.0),
    ],
)
def test_a_set_that_is_split_is_ordered_from_each_supplier(shaft, clip, price):
    items = [shaft, clip]
    assert supply_quote.set_offers(items) == [(price, "USD", "shelf + shop")]
    assert supply_quote.totals(items) == [{"currency": "USD", "price": price}]
    assert supply_quote.total_in(items, "USD") == (price, ["shelf", "shop"])


@pytest.mark.parametrize(
    "nut, screw, price",
    [
        # All the nuts on the shelf, and some of the screws: a kit less from the shop.
        (
            _of_a_set("nut", None, None, {"shelf": 0.0, "shop": 20.0}),
            _of_a_set("screw", 0.0, 10.0, {"shop": 20.0}),
            10.0,
        ),
        # Nobody has the whole set, and the two have it together.
        (_of_a_set("nut", None, None, {"shelf": 0.0}), _of_a_set("screw", 0.0, 10.0), 10.0),
        # The nuts are dearer at the shop, and come with the screws that are bought there anyway.
        (_of_a_set("nut", None, None, {"shelf": 5.0, "shop": 6.0}), _of_a_set("screw", 0.0, 6.0), 6.0),
    ],
)
def test_a_set_is_had_from_the_suppliers_one_of_its_items_is_split_between(nut, screw, price):
    items = [nut, screw]
    assert supply_quote.totals(items) == [{"currency": "USD", "price": price}]
    assert supply_quote.total_in(items, "USD") == (price, ["shelf", "shop"])
    assert supply_quote.unpriced(items) == []


def test_a_set_costs_the_least_its_items_come_to_together():
    """The screws cost as much at either, and nothing more at the shop, which the nuts it has are bought from."""
    nut = _of_a_set("nut", 0.0, 2.0, {"shelf": 3.0})
    screw = _of_a_set("screw", None, None, {"shelf": 2.0, "shop": 2.0})
    assert supply_quote.total_in([nut, screw], "USD") == (2.0, ["shelf", "shop"])


def test_a_set_of_many_items_is_priced_without_trying_every_combination():
    """Two to the thirtieth of them: each half on the shelf, or all of it from the shop that sells the set for ten."""
    items = [_of_a_set("item%d" % index, 0.0, 6.0, {"shop": 10.0}) for index in range(30)]
    assert supply_quote.total_in(items, "USD") == (6.0, ["shelf", "shop"])


def test_a_set_that_costs_the_same_is_ordered_from_one():
    items = [_of_a_set(name, 0.0, 10.0, {"zed": 10.0}) for name in ("nut", "screw")]
    assert supply_quote.total_in(items, "USD") == (10.0, ["zed"])


def test_a_set_nobody_has_whole_is_not_made_up_of_two():
    """Where nothing is split, it is one order or none: two suppliers are two sets."""
    items = [_of_a_set("nut", None, None, {"shelf": 1.0}), _of_a_set("screw", None, None, {"shop": 1.0})]
    assert supply_quote.set_offers(items) == [] and supply_quote.unpriced(items) == ["nut", "screw"]


# --- the example, for real ---

EXAMPLE = "examples/feature_inventory"
FRAME = "//pub/examples/partcad/feature_inventory:frame"
SHELF = "//pub/examples/partcad/feature_inventory:shelf"
GARAGE = "//pub/examples/partcad/provider_store:myGarage"
BVB = "//pub/examples/partcad/feature_bvb:"


@pytest.mark.parametrize(
    "choices, from_the_shelf, from_the_store, price",
    [
        ({}, {"beam": 1, "bracket": 1, "screw": 2}, {"bracket": 1}, 12.5),
        ({BVB + "bracket": "build"}, {"beam": 1, "plate": 4, "screw": 4}, {"screw": 6}, 2.0),
    ],
)
def test_the_example_costs_what_its_readme_says(choices, from_the_shelf, from_the_store, price):
    ctx = pc.Context(EXAMPLE)
    cart = ProviderCart()
    asyncio.run(cart.add_object(ctx, FRAME, bvb={FRAME: choices}))
    preferred = ctx.select_preferred_suppliers(asyncio.run(ctx.find_suppliers(cart)))
    suppliers = supply_split.split_lines(ctx, cart, preferred)
    quotes = asyncio.run(ctx.supplier_carts_to_quotes(asyncio.run(ctx.prepare_supplier_carts(suppliers, cart))))
    assert {
        name: {part.removeprefix(BVB): item.count for part, item in quote.cart.parts.items()}
        for name, quote in quotes.items()
    } == {SHELF: from_the_shelf, GARAGE: from_the_store}
    assert (quotes[SHELF].result["price"], quotes[GARAGE].result["price"]) == (0.0, price)
