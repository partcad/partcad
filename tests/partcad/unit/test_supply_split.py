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

import pytest

import partcad as pc
from partcad import supply_quote, supply_split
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

    async def stock_of(self, item):
        self.asked.append((item.sku, item.count))
        there = self.stock.get(item.sku, 0)
        return read_stock({"available": there >= item.count, "pieces": there if self.tells else None}, item)

    async def is_part_available(self, item):
        return (await self.stock_of(item)).all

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
    return asyncio.run(supply_split.split_lines(ctx, cart, preferred)), cart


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
    assert asyncio.run(supply_split.split_lines(None, cart, preferred)) == {
        "a#5": "shelf",
        "b#5": [("shelf", 2), ("shop", 3)],
        "c#5": "shelf",
        "d#5": "",
    }
    assert "No supplier found for 5 of the 5 d: the rest of the cart takes them" in caplog.text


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
    split = asyncio.run(supply_split.split_lines(None, cart, {"nut#8": "shop", "screw#8": "shop"}))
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
        async def stock_of(self, item):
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
    share = asyncio.run(supply_split.share(ctx, None, one, WEST, 7))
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


# --- one supplier alone ---


def test_a_provider_that_is_named_supplies_what_it_has(context, caplog):
    east = _Store(EAST, {"BOLT-1": 4})
    ctx = context(east, _Store(WEST, {"BOLT-1": 100}))
    cart = ProviderCart()
    asyncio.run(cart.add_objects(ctx, [BOLT + "#10"]))
    preferred = asyncio.run(ctx.select_supplier(east, cart))
    assert asyncio.run(supply_split.split_lines(ctx, cart, preferred)) == {BOLT + "#10": [(EAST, 4), ("", 6)]}
    assert "//east:store has only 4 of the 10 //:bolt" in caplog.text


# --- what each line costs ---


def _quote(ctx, path=BOLT, count=10):
    """'quote_async' of so many bolts: the assembly that has them is stood in for."""
    cart = ProviderCart()
    asyncio.run(cart.add_objects(ctx, ["%s#%d" % (path, count)]))
    item = cart.parts[path]
    asyncio.run(supply_quote.item_suppliers(ctx, item, cart))
    return item, asyncio.run(supply_quote.split_options(ctx, item, cart))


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
    suppliers = asyncio.run(supply_split.split_lines(ctx, cart, preferred))
    quotes = asyncio.run(ctx.supplier_carts_to_quotes(asyncio.run(ctx.prepare_supplier_carts(suppliers, cart))))
    assert {
        name: {part.removeprefix(BVB): item.count for part, item in quote.cart.parts.items()}
        for name, quote in quotes.items()
    } == {SHELF: from_the_shelf, GARAGE: from_the_store}
    assert (quotes[SHELF].result["price"], quotes[GARAGE].result["price"]) == (0.0, price)
