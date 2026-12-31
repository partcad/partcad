#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The toolkit PartCAD gives a provider that is an inventory system: 'partcad_inventory'.

What a plugin says is how its system is asked; everything PartCAD is answered is
the toolkit's ('wrappers/plugin_inventory.py'), so it is held to that here, with
an inventory system that is two dictionaries. The plugins of real ones - InvenTree,
ERPNext, Odoo, Zoho Inventory - are packages of their own, tested where they are.
"""

import asyncio
import json
import logging
import os
import runpy
import subprocess
import sys
import textwrap
import urllib.error

import pytest

import partcad as pc
from partcad import wrapper as pc_wrapper
from partcad.plugin_provider_data_cart import ProviderCartItem

WRAPPERS = os.path.dirname(pc_wrapper.get("plugin.py"))

# An inventory system: what is on its shelves, who sells what, and what was ordered.
SCRIPT = textwrap.dedent("""
    import json
    import os

    i = partcad_inventory  # noqa: F821

    WORLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "world.json")


    class Shelves(i.Inventory):
        NAME = "shelves"
        TITLE = "The Shelves"
        URL = "https://shelves.example.com"
        VENDOR_ALIASES = ("mine",)
        CREDENTIALS = {"url": "SHELVES_URL", "api_key": "SHELVES_KEY", "team": "SHELVES_TEAM"}
        OPTIONAL = ("team",)
        LOGIN_PAGE = "https://shelves.example.com/help"
        PAGES = ("api", "app")

        @property
        def world(self):
            with open(WORLD) as f:
                return json.load(f)

        def change(self, **what):
            world = {**self.world, **what}
            with open(WORLD, "w") as f:
                json.dump(world, f)

        def find_items(self, line):
            rows = self.world["items"]
            return [
                i.Item(n, n, url=row.get("page"), row=row)
                for n, row in sorted(rows.items())
                if (i.same_number(n, line.sku) if self.is_own(line.vendor)
                    else any(i.same_maker(line.vendor, o["vendor"]) and i.same_number(o["sku"], line.sku)
                             for o in row["offers"]))
            ]

        def lots(self, item):
            if item.extra["row"].get("serial"):
                item.why_not = "it has serial numbers"
                return []
            return [i.Lot(place, *lot, place=place) for place, lot in item.extra["row"]["lots"].items()]

        def offers(self, line):
            return [
                i.Offer("%s/%d" % (item.id, n), item, offer["vendor"], offer["vendor"], offer["sku"],
                        **{k: v for k, v in offer.items() if k not in ("vendor", "sku")})
                for item in self.find_items(line)
                for n, offer in enumerate(item.extra["row"]["offers"])
                if self.is_own(line.vendor) or i.same_maker(line.vendor, offer["vendor"])
            ]

        def take(self, picks, marker):
            items = self.world["items"]
            for pick in picks:
                for lot, quantity in pick.taken:
                    items[pick.item.id]["lots"][lot.id][0] -= i.number(quantity)
            self.change(items=items, ordered=self.world["ordered"] + [marker])
            return [i.Placed("slip 1")]

        def draft(self, vendor_id, buys, marker):
            if vendor_id in self.world["refuses"]:
                raise i.SiteError("shelves: %s is closed" % vendor_id)
            orders = self.world["ordered"] + [marker]
            self.change(ordered=orders)
            total = sum(buy.total for buy in buys) + i.decimal(self.world["markup"])
            return i.Placed("PO-%d" % len(orders), len(orders), None, total, buys[0].offer.currency)

        def place(self, placed):
            self.change(placed=self.world["placed"] + [placed.reference])

        def ordered(self, marker):
            return ["PO-%d" % (n + 1) for n, said in enumerate(self.world["ordered"]) if said == marker]

        def headers(self):
            return {"Authorization": "Key " + self.said["api_key"]}

        def asks(self):
            asks = {"url": ("Where it is", False), "api_key": ("Its key", True)}
            if "team" in self.base:
                asks["team"] = ("The team", False)
            return asks

        def token_page(self, base):
            return base + "/keys"

        def account(self):
            if self.said["api_key"] != "good":
                raise i.NeedsCredentials("shelves: no")
            return "somebody at %s" % self.base


    if __name__ in ("login", "avail", "quote", "caps", "order", "open"):
        output = i.serve(Shelves)
    """)


def _offer(vendor, sku, *breaks, **more):
    return dict({"vendor": vendor, "sku": sku, "breaks": breaks, "currency": "USD"}, **more)


WORLD = {
    "items": {
        "SCREW": {
            "lots": {"A": [40, 0.09, "USD"], "B": [30, 0.11, "USD"]},
            "offers": [
                _offer("McMaster-Carr", "91290A113", (1, 9.5), (5, 8.25), pack=100),
                _offer("Bolt Depot", "BD-1", (1, 0.12)),
            ],
        },
        "CHIP": {
            "lots": {"A": [12, None, None]},
            "offers": [
                _offer("DigiKey", "296-1", (1, 0.45), (100, 0.21)),
                _offer("Mouser", "595-1", (1, 0.5), preferred=True),
                _offer("Free Samples", "FS-1"),
            ],
        },
        "SCALE": {"serial": True, "lots": {}, "offers": [_offer("Wurth", "W-1", (1, 9), currency="EUR", minimum=3)]},
    },
    "ordered": [],
    "placed": [],
    "refuses": [],
    "markup": 0,
}

WHO = {"url": "https://shelves.example.com", "api_key": "good"}
STOCK = dict(WHO, role="stock")
BUY = dict(WHO, role="purchasing")


@pytest.fixture
def toolkit(monkeypatch, tmp_path):
    """The wrappers a sandbox has on its path, as modules: (plugin_callbacks, plugin_inventory)."""
    monkeypatch.syspath_prepend(WRAPPERS)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    for name in ("SHELVES_URL", "SHELVES_KEY", "SHELVES_TEAM"):
        monkeypatch.delenv(name, raising=False)
    import plugin_callbacks  # pyright: ignore[reportMissingImports]
    import plugin_inventory  # pyright: ignore[reportMissingImports]

    return plugin_callbacks, plugin_inventory


class Shop:
    def __init__(self, path, callbacks):
        self.script = path / "shelves.py"
        self.script.write_text(SCRIPT)
        self.file = path / "world.json"
        self.set()
        self.callbacks = callbacks

    def set(self, **more):
        self.file.write_text(json.dumps({**WORLD, **more}))

    @property
    def world(self):
        return json.loads(self.file.read_text())

    def ask(self, api, parameters, login=None, **request):
        request = dict(request, api=api, parameters=parameters)
        callback = self.callbacks.InventoryCallback(request, login)
        said = {"request": request, "partcad_inventory": callback}
        return runpy.run_path(str(self.script), said, run_name=api)["output"]

    def order(self, parameters, quote, **more):
        dry = self.ask("order", parameters, cartId=quote["cartId"], dryRun=True)
        more = {"maxTotal": dry["total"], "currency": dry["currency"], **more}
        return self.ask("order", parameters, cartId=quote["cartId"], **more)


@pytest.fixture
def shop(tmp_path, toolkit):
    return Shop(tmp_path, toolkit[0])


def cart(*rows):
    parts, skus = {}, []
    for vendor, sku, count, per_sku in rows:
        name = "//test:%s" % sku
        parts[name] = {"vendor": vendor, "sku": sku, "count": count, "count_per_sku": per_sku}
        skus.append({"vendor": vendor, "sku": sku, "count": -(-count // per_sku), "parts": [name]})
    return {"parts": parts, "skus": skus, "qos": None}


# --- names and numbers ---


@pytest.mark.parametrize(
    "vendor, company, same",
    [
        ("mcmaster", "McMaster-Carr", True),
        ("onsemi", "ON Semiconductor", True),
        ("Würth", "Wurth Elektronik", True),
        ("Texas Instruments", "texas instruments inc.", True),
        ("Bolt Depot Inc.", "Bolt Depot LLC", True),
        ("Acme", "Acme Fasteners", True),
        ("Acme Electronics", "Acme Fasteners", False),
        ("Acme Co", "Company", False),
        ("TE", "Texas Instruments", False),
        ("ti", "Titan", False),
        ("", "Titan", False),
    ],
)
def test_same_maker(toolkit, vendor, company, same):
    assert toolkit[1].same_maker(vendor, company) is same


def test_a_part_number_is_no_other(toolkit):
    same = toolkit[1].same_number
    assert same("91290a113", " 91290A113 ") and not same("A-12", "A1-2") and not same("", "")


def test_numbers(toolkit):
    i = toolkit[1]
    assert i.decimal("0.450000") == i.decimal(0.45) and i.decimal("nan") is None and i.decimal(True) is None
    assert (i.plain(i.decimal("12.000000")), i.plain(100)) == ("12", "100")
    assert i.like("A_1%") == "A\\_1\\%"
    assert [i.truth(said) for said in ("true", "false", "", None, True, 1)] == [True, False, False, False, True, True]


# --- stock ---


def test_the_shelf_has_a_part_when_all_of_it_is_there(shop):
    assert shop.ask("avail", STOCK, vendor="mcmaster", sku="91290A113", count=70)["available"]
    said = shop.ask("avail", STOCK, vendor="mcmaster", sku="91290A113", count=71)
    assert said == {
        "available": False,
        "pieces": 70,
        "part": "SCREW",
        "reason": "The Shelves has 70 of SCREW free, not 71",
    }
    said = shop.ask("avail", STOCK, vendor="mouser", sku="91290A113", count=1)
    assert said["reason"] == "The Shelves knows no part 91290A113 of 'mouser'"
    for own in ("shelves", "The Shelves", "mine"):
        assert shop.ask("avail", STOCK, vendor=own, sku="screw", count=1)["available"]
    said = shop.ask("avail", STOCK, vendor="mine", sku="SCALE", count=1)
    assert said["reason"] == "The Shelves will not say which SCALE to take: it has serial numbers"


def test_the_shelf_says_how_many_it_has(shop):
    """In parts, whatever they are bought in: what PartCAD takes from the shelf before it asks the next supplier."""
    ask = lambda **request: shop.ask("avail", STOCK, **request)  # noqa: E731
    # Enough or not, and none at all.
    assert ask(vendor="mcmaster", sku="91290A113", count=10, count_per_sku=100)["pieces"] == 70
    assert ask(vendor="mcmaster", sku="91290A113", count=500, count_per_sku=100)["pieces"] == 70
    assert ask(vendor="mouser", sku="91290A113", count=1)["pieces"] == 0
    assert ask(vendor="mine", sku="SCALE", count=1)["pieces"] == 0
    # A set lies on the shelf as a set: twelve of them have 48 of a part there are four of in each.
    said = ask(vendor="mine", sku="CHIP", count=60, count_per_sku=4, item_in_sku="nut")
    assert (said["available"], said["pieces"]) == (False, 48)


def test_a_vendor_sells_as_many_as_are_wanted(shop):
    said = shop.ask("avail", BUY, vendor="mcmaster", sku="91290A113", count=500, count_per_sku=100)
    assert said["available"] and "pieces" not in said


def test_what_is_there_of_a_line_can_be_quoted_and_ordered(shop):
    """Seventy of the hundred: a quote of the seventy, and an order that takes them."""
    said = shop.ask("avail", STOCK, vendor="mcmaster", sku="91290A113", count=100, count_per_sku=100)
    of = cart(("mcmaster", "91290A113", said["pieces"], 100))
    shop.order(STOCK, shop.ask("quote", STOCK, cart=of))
    assert [lot[0] for lot in shop.world["items"]["SCREW"]["lots"].values()] == [0, 0]


def test_what_is_there_is_free_unless_its_cost_is_asked_for(shop):
    of = cart(("mcmaster", "91290A113", 50, 100))
    said = shop.ask("quote", STOCK, cart=of, userInfo={"currency": "eur"})
    assert (said["price"], said["currency"]) == (0.0, "EUR")
    said = shop.ask("quote", dict(STOCK, useCost=True), cart=of)
    assert said["price"] == pytest.approx(40 * 0.09 + 10 * 0.11) and said["currency"] == "USD"


def test_an_unknown_cost_is_not_a_cost_of_nothing(shop):
    """A price of None ranks last, and one of 0 first: the shelf would win over every store by not knowing."""
    said = shop.ask("quote", dict(STOCK, useCost=True), cart=cart(("mine", "CHIP", 1, 1)))
    assert said["price"] is None and said["message"] == "The Shelves has no cost for CHIP"
    assert "currency" not in said
    # Beside one that has a cost, that one's is in the currency the shelf has it in.
    of = cart(("mine", "CHIP", 1, 1), ("mcmaster", "91290A113", 50, 100))
    partly = shop.ask("quote", dict(STOCK, useCost=True), cart=of, userInfo={"currency": "eur"})
    assert (partly["price"], partly["currency"]) == (None, "USD")
    with pytest.raises(RuntimeError, match="no cost for CHIP: enter it there, or turn 'useCost' off"):
        shop.order(dict(STOCK, useCost=True), said)


def test_two_lines_do_not_take_the_same_ones(shop):
    """One shelf under two vendors' numbers: what the first line takes is gone for the second."""
    shop.ask("quote", STOCK, cart=cart(("mcmaster", "91290A113", 40, 1), ("Bolt Depot", "BD-1", 30, 1)))
    with pytest.raises(RuntimeError, match="has 30 of SCREW free, not 31"):
        shop.ask("quote", STOCK, cart=cart(("mcmaster", "91290A113", 40, 1), ("Bolt Depot", "BD-1", 31, 1)))


def test_an_order_from_stock(shop):
    quote = shop.ask("quote", dict(STOCK, useCost=True), cart=cart(("mcmaster", "91290A113", 50, 100)))
    dry = shop.ask("order", dict(STOCK, useCost=True), cartId=quote["cartId"], dryRun=True)
    assert dry["total"] == 4.7 and "40 of SCREW from A, 10 of SCREW from B" in dry["message"]
    assert shop.world == json.loads(json.dumps(WORLD)), "a dry run changes nothing"
    done = shop.order(dict(STOCK, useCost=True), quote)
    assert (done["orderId"], done["total"], done["currency"]) == ("slip 1", 4.7, "USD")
    assert {place: lot[0] for place, lot in shop.world["items"]["SCREW"]["lots"].items()} == {"A": 0, "B": 20}


def test_a_place_is_said_once_however_many_lots_it_has(toolkit):
    i = toolkit[1]
    taken = [(i.Lot(n, 40, place=place), i.Decimal(40)) for n, place in enumerate(("A", "A", None))]
    assert i.Inventory.taking([i.Pick(None, i.Item(1, "SCREW"), taken)]) == "80 of SCREW from A, 40 of SCREW from stock"


# --- purchasing ---


@pytest.mark.parametrize(
    "vendor, sku, count, per_sku, quantity, price",
    [
        ("mcmaster", "91290A113", 430, 100, 5, 41.25),  # packs, at the break of five
        ("mcmaster", "91290A113", 430, 1, 5, 41.25),  # by the system's pack, whatever the part says
        ("Bolt Depot", "BD-1", 430, 100, 500, 60.0),  # singles, as many as fill the packs the part is sold in
        ("digikey", "296-1", 99, 1, 99, 44.55),
        ("digikey", "296-1", 100, 1, 100, 21.0),
        ("wurth", "W-1", 1, 1, 3, 27.0),  # no less than the vendor sells
        ("mine", "CHIP", 1, 1, 1, 0.5),  # the preferred vendor, though another is cheaper
        ("mine", "SCREW", 100, 1, 1, 9.5),  # the cheaper one, with none preferred
    ],
)
def test_what_is_bought(shop, vendor, sku, count, per_sku, quantity, price):
    said = shop.ask("quote", BUY, cart=cart((vendor, sku, count, per_sku)))
    assert (said["lines"][0]["quantity"], said["price"]) == (quantity, pytest.approx(price))


def test_fewer_than_the_first_break_are_at_the_first_break(toolkit):
    """As InvenTree prices them. No fewer than that many are bought only where the vendor's minimum says so."""
    i = toolkit[1]
    item, line = i.Item(1, "CHIP"), i.Line("digikey", "296-1", 1, 1)
    offer = i.Offer(1, item, 7, "DigiKey", "296-1", breaks=[(100, "0.21"), (500, "0.18")])
    assert (i.Buy(line, offer).quantity, i.Buy(line, offer).unit) == (1, i.Decimal("0.21"))
    offer = i.Offer(1, item, 7, "DigiKey", "296-1", breaks=[(100, "0.21"), (500, "0.18")], minimum=100)
    assert (i.Buy(line, offer).quantity, i.Buy(line, offer).total) == (100, i.Decimal("21.00"))


def test_a_set_is_counted_in_sets(shop):
    of = cart(("mcmaster", "91290A113", 6, 3))
    of["parts"]["//test:91290A113"]["item_in_sku"] = "nut"
    assert shop.ask("quote", STOCK, cart=of)["lines"][0]["quantity"] == 2


def test_no_price_is_said_and_not_ordered(shop):
    said = shop.ask("quote", BUY, cart=cart(("Free Samples", "FS-1", 1, 1)))
    assert said["price"] is None and "no price for FS-1 of Free Samples" in said["message"]
    with pytest.raises(RuntimeError, match="no price for FS-1 of Free Samples: enter it there, and order again"):
        shop.order(BUY, said)


def test_a_quote_says_what_each_part_comes_to(shop):
    """PartCAD asks once for all the parts of an assembly, and shows this beside each."""
    of = cart(("mcmaster", "91290A113", 50, 100), ("Bolt Depot", "BD-1", 10, 1))
    said = shop.ask("quote", dict(STOCK, useCost=True), cart=of)
    assert set(said["prices"]) == set(of["parts"]) and sum(said["prices"].values()) == pytest.approx(said["price"])
    assert set(shop.ask("quote", STOCK, cart=of)["prices"].values()) == {0.0}
    of = cart(("Free Samples", "FS-1", 1, 1), ("digikey", "296-1", 1, 1))
    said = shop.ask("quote", BUY, cart=of)["prices"]
    assert said["//test:FS-1"] is None and said["//test:296-1"] > 0


def test_several_parts_of_one_sku_have_no_price_of_their_own(shop):
    """A set is bought once for all of them."""
    of = cart(("digikey", "296-1", 1, 1))
    of["parts"]["//test:lid"] = dict(of["parts"]["//test:296-1"], item_in_sku="lid")
    of["skus"][0]["parts"].append("//test:lid")
    said = shop.ask("quote", BUY, cart=of)
    assert said["prices"] == {} and said["price"] > 0


def test_a_quote_is_in_one_currency(shop):
    with pytest.raises(RuntimeError, match="prices of this in EUR and USD"):
        shop.ask("quote", BUY, cart=cart(("wurth", "W-1", 3, 1), ("digikey", "296-1", 1, 1)))


def test_an_order_is_a_draft_per_vendor_unless_it_is_placed(shop):
    of = cart(("mcmaster", "91290A113", 500, 100), ("digikey", "296-1", 100, 1))
    quote = shop.ask("quote", BUY, cart=of)
    done = shop.order(BUY, quote)
    assert (done["orderId"], done["total"], shop.world["placed"]) == ("PO-1, PO-2", 62.25, [])
    assert "left as a draft" in done["message"]
    places = dict(BUY, placeOrders=True)
    done = shop.order(places, shop.ask("quote", places, cart=of))
    assert done["orderId"] == "PO-3, PO-4" and shop.world["placed"] == ["PO-3", "PO-4"]


# --- what an order is held to ---


def test_a_quote_is_ordered_once(shop):
    quote = shop.ask("quote", BUY, cart=cart(("digikey", "296-1", 1, 1)))
    shop.order(BUY, quote)
    with pytest.raises(RuntimeError, match="this quote was ordered already, as PO-1"):
        shop.order(BUY, quote)
    # The same things quoted again are another order.
    shop.order(BUY, shop.ask("quote", BUY, cart=cart(("digikey", "296-1", 1, 1))))
    assert len(set(shop.world["ordered"])) == 2


@pytest.mark.parametrize(
    "more, why",
    [
        ({"maxTotal": 0.44}, "it comes to 0.45 USD now, more than the 0.44 agreed to: nothing was ordered"),
        ({"maxTotal": "nan"}, "more than the None agreed to"),
        ({"maxTotal": None}, "nothing is ordered without a total somebody agreed to"),
        ({"currency": "EUR"}, "the total was agreed in EUR and this is in USD: nothing was ordered"),
        ({"currency": None}, "nothing was ordered"),
    ],
)
def test_no_more_than_was_agreed_to(shop, more, why):
    quote = shop.ask("quote", BUY, cart=cart(("digikey", "296-1", 1, 1)))
    with pytest.raises(RuntimeError, match=why):
        shop.order(BUY, quote, **more)
    assert shop.world["ordered"] == []


def test_a_draft_that_came_to_more_is_left_a_draft(shop):
    """What the system made of the order is asked of it: a price of its own could be another."""
    places = dict(BUY, placeOrders=True)
    quote = shop.ask("quote", places, cart=cart(("digikey", "296-1", 1, 1)))
    shop.set(markup=5)
    with pytest.raises(RuntimeError, match="PO-1 came to 5.45 USD in The Shelves, more than the 0.45 agreed to"):
        shop.order(places, quote)
    assert shop.world["ordered"] and not shop.world["placed"]


def test_an_order_that_does_not_say_what_it_came_to_is_left_a_draft(shop):
    """What was agreed to cannot be held to a total nobody knows, and a draft can still be looked at."""
    places = dict(BUY, placeOrders=True)
    of = cart(("digikey", "296-1", 1, 1))
    script = shop.script.read_text()
    for said in ("len(orders), None, None, buys", "len(orders), None, total, None and buys"):
        shop.script.write_text(script.replace("len(orders), None, total, buys", said))
        with pytest.raises(
            RuntimeError, match=r"does not say what PO-\d came to, so nothing was placed: PO-\d left as"
        ):
            shop.order(places, shop.ask("quote", places, cart=of))
    assert not shop.world["placed"]
    # A draft is what it was going to be.
    assert shop.order(BUY, shop.ask("quote", BUY, cart=of))["orderId"] == "PO-3"


def test_orders_that_did_get_made_are_all_named(shop):
    """'PO-2 is locked' is about one of three: the others are out there, one of them placed."""
    places = dict(BUY, placeOrders=True)
    of = cart(("digikey", "296-1", 1, 1), ("mcmaster", "91290A113", 1, 1), ("Bolt Depot", "BD-1", 1, 1))
    script = shop.script.read_text()
    shop.script.write_text(
        script.replace(
            "def place(self, placed):",
            """def place(self, placed):
        if placed.reference == "PO-2":
            raise i.SiteError("shelves: PO-2 is locked")""",
        )
    )
    with pytest.raises(
        RuntimeError, match="PO-2 is locked. PO-1 was placed before that. PO-3 was made, as a draft, before that$"
    ):
        shop.order(places, shop.ask("quote", places, cart=of))
    assert shop.world["placed"] == ["PO-1"]


def test_a_reference_is_not_one_it_begins(toolkit):
    names = toolkit[1].Inventory.names
    assert names("shelves: PO-1 is locked", "PO-1") and names("closed: PO-1.", "PO-1")
    assert not names("shelves: PO-10 is locked", "PO-1") and not names("WH/PO-1", "PO-1")


def test_a_quote_ordered_twice_at_once_is_ordered_once(shop, tmp_path):
    """By two processes, as two commands would: the second waits for the first, and finds its order."""
    script = shop.script.read_text()
    slow = "def draft(self, vendor_id, buys, marker):\n        import time; time.sleep(1)"
    shop.script.write_text(script.replace("def draft(self, vendor_id, buys, marker):", slow))
    quote = shop.ask("quote", BUY, cart=cart(("digikey", "296-1", 1, 1)))
    request = {"api": "order", "parameters": BUY, "cartId": quote["cartId"], "maxTotal": 0.45, "currency": "USD"}
    import ocp_serialize  # pyright: ignore[reportMissingImports]

    command = [sys.executable, os.path.join(WRAPPERS, "wrapper_plugin.py"), str(shop.script), str(tmp_path)]
    both = [subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) for _ in range(2)]
    for one in both:
        one.stdin.write(ocp_serialize.dumps(request).encode("utf-8"))
        one.stdin.close()
    said = [json.loads(one.stdout.read()) for one in both]
    assert [one.wait() for one in both] == [0, 0]
    assert sorted(answer.get("orderId", "") for answer in said) == ["", "PO-1"], said
    assert "ordered already, as PO-1" in json.dumps(said)
    assert len(shop.world["ordered"]) == 1


def test_an_order_does_not_wait_for_ever(shop, toolkit, monkeypatch):
    quote = shop.ask("quote", BUY, cart=cart(("digikey", "296-1", 1, 1)))
    monkeypatch.setattr(toolkit[1], "ORDER_WAIT", 0.2)

    class Another(toolkit[1].Inventory):
        NAME, TITLE, URL = "shelves", "The Shelves", "https://shelves.example.com"

    with Another({}).alone():
        # What an order would come to is asked all the same: it changes nothing.
        assert shop.ask("order", BUY, cartId=quote["cartId"], dryRun=True)["total"] == 0.45
        with pytest.raises(RuntimeError, match="another order is still being made: nothing was ordered, try again"):
            shop.order(BUY, quote)
    assert shop.order(BUY, quote)["orderId"] == "PO-1"


def test_half_an_order_says_what_was_made(shop):
    of = cart(("digikey", "296-1", 1, 1), ("mcmaster", "91290A113", 1, 1))
    quote = shop.ask("quote", BUY, cart=of)
    shop.set(refuses=["McMaster-Carr"])
    with pytest.raises(RuntimeError, match="McMaster-Carr is closed. PO-1 was made, as a draft, before that"):
        shop.order(BUY, quote)


@pytest.mark.parametrize("cut", [slice(0, -4), slice(4, None), slice(0, 0)])
def test_a_cart_id_is_whole_and_of_this_provider(shop, cut):
    quote = shop.ask("quote", BUY, cart=cart(("digikey", "296-1", 1, 1)))
    with pytest.raises(RuntimeError, match="not a whole quote id|not the id of a quote"):
        shop.ask("order", BUY, cartId=quote["cartId"][cut], dryRun=True)
    with pytest.raises(RuntimeError, match="is not the id of a quote from the 'stock' provider of shelves"):
        shop.ask("order", STOCK, cartId=quote["cartId"], dryRun=True)


# --- the wire ---


class _Said:
    def __init__(self, status, body, url="https://shelves.example.com/x", headers=None):
        self.status, self.body, self.url, self.headers = status, body, url, headers or {}

    def read(self):
        return self.body

    def geturl(self):
        return self.url

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *said):
        return False


class _Opener:
    """urllib's, answering from a list: a _Said, or an exception to raise."""

    def __init__(self, *said):
        self.said = list(said)
        self.asked = []

    def open(self, request, timeout=None):
        self.asked.append(request)
        said = self.said.pop(0)
        if isinstance(said, Exception):
            raise said
        if said.status >= 300:
            raise urllib.error.HTTPError(request.full_url, said.status, "", said.headers, said)
        return said


@pytest.fixture
def inventory(toolkit):
    class Wired(toolkit[1].Inventory):
        NAME, TITLE, URL = "wired", "Wired", "https://shelves.example.com"
        CREDENTIALS = {"url": "WIRED_URL", "token": "WIRED_TOKEN"}

    return Wired({"parameters": {"url": "https://shelves.example.com", "token": "t"}, "plugin": "//mine:wired"})


@pytest.mark.parametrize("said", [TimeoutError("timed out"), _Said(502, b"<html>Bad gateway</html>")])
def test_what_changes_something_is_sent_once(toolkit, inventory, monkeypatch, said):
    """A server that did not answer may have done it: sent again, it would be done twice."""
    once = _Opener(said, _Said(200, b"{}"))
    monkeypatch.setattr(toolkit[1], "_ONCE", once)
    with pytest.raises(toolkit[1].Unanswered):
        inventory.write("POST", "/orders", "an order", {"n": 1})
    assert len(once.asked) == 1


def test_an_order_that_was_not_answered_says_what_to_look_for(shop):
    quote = shop.ask("quote", BUY, cart=cart(("digikey", "296-1", 1, 1)))
    shop.script.write_text(SCRIPT.replace("raise i.SiteError(", "raise i.Unanswered("))
    shop.set(refuses=["DigiKey"])
    with pytest.raises(RuntimeError, match="may have been done all the same: look for PartCAD-[0-9a-f]{12} in The Sh"):
        shop.order(BUY, quote)


def test_a_redirect_is_not_an_order(toolkit, inventory):
    """urllib makes a GET of a redirected POST, and the page it comes to answers 200."""
    handler = toolkit[1]._NoRedirects()
    assert handler.redirect_request(None, None, 302, "Found", {}, "https://elsewhere.example.com") is None
    moved = toolkit[1].pm.Response(302, {"Location": "https://elsewhere.example.com"}, b"", "")
    with pytest.raises(toolkit[1].SiteError, match=r"sent the request elsewhere \(https://elsewhere.example.com\)"):
        inventory.answer(moved, "an order")


@pytest.mark.parametrize(
    "status, body, why",
    [
        (401, b'{"detail": "Bad token."}', r"\(Bad token.\): 'pc login //mine:wired', or set WIRED_URL and WIRED_TOK"),
        (403, b'{"message": "No."}', "this account may not do that: No."),
        (400, b'{"items": [{"n": ["Too many"]}]}', "HTTP 400: items: n: Too many"),
        (200, b"<html>Hello</html>", "did not answer with JSON. Is 'url' the address of Wired?"),
    ],
)
def test_what_went_wrong_is_said(toolkit, inventory, status, body, why):
    with pytest.raises(toolkit[1].SiteError, match=why):
        inventory.answer(toolkit[1].pm.Response(status, {}, body, ""), "an order")


def test_what_is_read_is_read_once_and_again_after_a_change(toolkit, inventory, monkeypatch):
    reads = _Opener(_Said(200, b"1"), _Said(200, b"2"))
    monkeypatch.setattr(toolkit[1].pm, "_OPENER", reads)
    monkeypatch.setattr(toolkit[1], "_ONCE", _Opener(_Said(204, b"")))
    assert [inventory.read("/n", "n"), inventory.read("/n", "n")] == [1, 1]
    inventory.write("DELETE", "/n", "n")
    assert inventory.read("/n", "n") == 2


def test_what_is_kept_on_disk_is_for_quoting_alone(toolkit, inventory, monkeypatch):
    reads = _Opener(_Said(200, b"1"), _Said(200, b"2"))
    monkeypatch.setattr(toolkit[1].pm, "_OPENER", reads)
    request = inventory.request
    type(inventory).READ_TTL = 60
    assert [type(inventory)(request).read("/n", "n") for _ in range(2)] == [1, 1]
    ordering = type(inventory)(request)
    ordering.fresh = True
    assert ordering.read("/n", "n") == 2


@pytest.mark.skipif(os.name == "nt", reason="modes are POSIX")
def test_what_is_kept_is_the_users_own(toolkit, inventory):
    path = os.path.join(inventory.http.root, "tokens", "one")
    inventory.keep(path, "secret")
    assert inventory.kept(path, 60) == "secret" and os.stat(path).st_mode & 0o777 == 0o600
    assert inventory.kept(path, 0) is None


@pytest.mark.parametrize(
    "said, address",
    [
        ("shelves.example.com", "https://shelves.example.com"),
        (" http://10.0.0.1:8000/ ", "http://10.0.0.1:8000"),
        ("https://example.com/shelves/app/items/1?x=1#y", "https://example.com/shelves"),
        ("https://example.com/api", "https://example.com"),
        ("https://example.com/apiary", "https://example.com/apiary"),
        ("", ""),
    ],
)
def test_the_address_in_what_a_browser_shows(toolkit, said, address):
    class Paged(toolkit[1].Inventory):
        NAME, PAGES = "paged", ("api", "app")

    assert Paged({}).address(said) == address


# --- logging in ---


class _Login:
    non_interactive = False

    def __init__(self, handed=None, **types):
        self.values = handed or {}
        self.types = types
        self.asked = []

    def open_browser(self, url, capture, **more):
        names = [one["name"] for one in capture]
        self.asked.append((url, names))
        return {name: self.values.get(name) or self.types[name] for name in names}


def test_a_login_asks_where_it_is_and_then_for_what_it_takes(shop):
    login = _Login(url="shelves.example.com/app", api_key="good")
    said = shop.ask("login", {"role": "stock"}, login=login)["result"]
    assert said["parameters"] == WHO and said["message"] == (
        "Logged in to The Shelves as somebody at https://shelves.example.com"
    )
    assert login.asked == [
        ("https://shelves.example.com/help", ["url"]),
        ("https://shelves.example.com/keys", ["api_key"]),
    ]
    # What is asked depends on what is found there.
    login = _Login(url="team.example.com", api_key="good", team="blue")
    assert shop.ask("login", {"role": "stock"}, login=login)["result"]["parameters"]["team"] == "blue"


def test_a_login_that_is_good_already_asks_nothing(shop):
    login = _Login()
    assert "Already logged in" in shop.ask("login", STOCK, login=login)["result"]["message"]
    assert login.asked == []


def test_a_login_handed_something_else_is_a_new_one(shop):
    """'pc login --set url=...' is somebody moving to another server, and not a question about this one."""
    said = shop.ask("login", STOCK, login=_Login({"url": "http://other.example.com/app"}, api_key="good"))["result"]
    assert said["parameters"]["url"] == "http://other.example.com" and "Logged in to" in said["message"]
    with pytest.raises(RuntimeError, match="does not take what the login captured"):
        shop.ask("login", STOCK, login=_Login({"api_key": "bad"}))
    login = _Login({"url": "shelves.example.com/app", "api_key": "good"})
    assert "Already logged in" in shop.ask("login", STOCK, login=login)["result"]["message"]


# --- opening it ---


def test_the_inventory_is_opened_on_the_item_or_as_it_is(shop):
    items = json.loads(json.dumps(WORLD["items"]))
    items["SCREW"]["page"] = "https://shelves.example.com/part/1"
    shop.set(items=items)
    # Either role is of the one system.
    for who in (STOCK, BUY):
        assert shop.ask("open", who) == {"url": "https://shelves.example.com"}
        assert shop.ask("open", who, vendor="mcmaster", sku="91290A113") == {
            "url": "https://shelves.example.com/part/1",
            "message": "mcmaster 91290A113 is SCREW in The Shelves",
        }
    # An item with no page of its own, and one that is not there: the system is opened, and it is said.
    chip = shop.ask("open", STOCK, vendor="mine", sku="CHIP")
    assert chip == {"url": "https://shelves.example.com", "message": "mine CHIP is CHIP in The Shelves"}
    nothing = shop.ask("open", STOCK, vendor="acme", sku="X1")
    assert nothing["url"] == "https://shelves.example.com" and "X1" in nothing["message"]


def test_an_inventory_nobody_logged_in_to_is_not_opened(shop):
    """Where it is comes from 'pc login', and so does the key an item is looked up with."""
    assert "pc login" in shop.ask("open", {"role": "stock"})["login"]
    assert "'api_key'" in shop.ask("open", dict(STOCK, api_key=""), vendor="mine", sku="CHIP")["login"]
    # Its own page takes none: the browser is signed in to it, not PartCAD.
    assert shop.ask("open", dict(STOCK, api_key="")) == {"url": "https://shelves.example.com"}


# --- through PartCAD ---


def test_the_wrapper_hands_every_plugin_the_toolkit(tmp_path, toolkit):
    """As a real subprocess, the way a sandbox runs it; and nothing is imported for a plugin that asks for nothing."""
    import ocp_serialize  # pyright: ignore[reportMissingImports]

    def ask(script, **request):
        (tmp_path / "plugin.py").write_text(script)
        (tmp_path / "world.json").write_text(json.dumps(WORLD))
        finished = subprocess.run(
            [sys.executable, os.path.join(WRAPPERS, "wrapper_plugin.py"), str(tmp_path / "plugin.py"), str(tmp_path)],
            input=ocp_serialize.dumps(request).encode("utf-8"),
            capture_output=True,
        )
        assert finished.returncode == 0, finished.stderr
        return json.loads(finished.stdout)

    said = ask(SCRIPT, api="avail", parameters=STOCK, vendor="mine", sku="SCREW", count=71)
    assert said["reason"] == "The Shelves has 70 of SCREW free, not 71"
    said = ask("import sys\noutput = {'loaded': 'plugin_inventory' in sys.modules}\n", api="avail", parameters={})
    assert said == {"loaded": False}


PACKAGE = textwrap.dedent("""
    name: //inventory_test
    providers:
      stock:
        type: store
        path: shelves.py
        parameters:
          role: {type: string, enum: [stock], default: stock}
          url: {type: string, default: "https://shelves.example.com", shared: true}
          api_key: {type: string, default: %s, shared: true}
    """)


@pytest.fixture
def provider(tmp_path):
    def made(key):
        (tmp_path / "partcad.yaml").write_text(PACKAGE % key)
        (tmp_path / "shelves.py").write_text(SCRIPT)
        (tmp_path / "world.json").write_text(json.dumps(WORLD))
        return pc.init(str(tmp_path), user_config=pc.UserConfig()).get_provider("//inventory_test:stock")

    return made


def _screws(count):
    item = ProviderCartItem()
    item.vendor, item.sku, item.count_per_sku, item.count = "mine", "SCREW", 1, count
    return item


def test_a_shelf_says_why_it_has_no_part(provider, caplog):
    stock, item = provider("good"), _screws(71)
    with caplog.at_level(logging.INFO, logger="partcad"):
        assert asyncio.run(stock.is_part_available(item)) is False
    assert "//inventory_test:stock: The Shelves has 70 of SCREW free, not 71" in caplog.text
    item.count = 70
    assert asyncio.run(stock.is_part_available(item)) is True


def test_a_plugin_is_told_what_it_is_called(provider, caplog):
    """The name is its importer's, so only PartCAD can say it: 'pc login' has to be told the right one."""
    with caplog.at_level(logging.ERROR, logger="partcad"):
        assert asyncio.run(provider('""').is_part_available(_screws(1))) is False
    assert "'api_key' is not set: 'pc login //inventory_test:stock'" in caplog.text
