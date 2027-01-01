#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'supply.find' and 'supply.quote.cart': 'pc supply find' and 'pc supply quote' on the daemon.

In-process, against a real context: the cart they fill is PartCAD's own, and
only the suppliers are stood in for where asking a real one would run a plugin.
"""

import json
import shutil
import time

import pytest

import partcad as pc
from partcad.plugin_provider import InventoryUnsupported, Provider
from partcad.supply_split import Stock
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError
from partcad_service_json_rpc.rpc.methods import build_registry

STORE = "examples/provider_store"
PART = "//pub/examples/partcad/provider_store:screw_m8_35mm#3"
PROVIDER = "//pub/examples/partcad/provider_store:myGarage"

# Parts made from stock that is bought: the spacer is sold, and could be cut
# from the sheet (see 'tests/partcad/unit/test_made_from_stock.py').
MADE = "tests/partcad/unit/data/made_from_stock/partcad.yaml"
# Made to order by manufacturers of the package's own: 'printer', which it names
# as its supplier, and the others (see 'tests/partcad/unit/test_made_to_order.py').
TO_ORDER = "tests/partcad/unit/data/made_to_order/partcad.yaml"
# An assembly of three parts of a shop that gives two prices at a time (see
# 'tests/partcad/unit/test_quote_requests.py').
RATIONED = "tests/partcad/unit/data/rationed"
# A screw with the east store's SKU, which the west store sells under an alias
# (see 'tests/partcad/unit/test_offer_per_supplier.py').
TWO_STORES = "tests/partcad/unit/data/two_stores/partcad.yaml"
# Parts in colours a shop has, and in ones it has not (see 'tests/partcad/unit/test_supply_colours.py').
COLOURS = "tests/partcad/unit/data/colours/partcad.yaml"


def _session(path):
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(path)
    return session


def _asked(session):
    """Answer every supplier lookup with one store, and remember what was asked about."""
    asked = []

    async def find_suppliers(cart):
        asked.append({name: item.count for name, item in cart.parts.items()})
        return {str(item): ["//:store"] for item in cart.parts.values()}

    session.partcad_ctx.find_suppliers = find_suppliers
    return asked


def test_they_are_methods_of_the_daemon():
    registry = build_registry()
    assert registry["supply.find"].__wrapped__ is operations.supply_find
    # A daemon from before it answers that it has no such method, and asks nobody.
    assert registry["supply.find.list"].__wrapped__ is operations.supply_find_list
    assert registry["supply.quote.cart"].__wrapped__ is operations.supply_quote_cart
    assert registry["supply.quote.request"].__wrapped__ is operations.supply_quote_request
    assert registry["supply.inventory"].__wrapped__ is operations.supply_inventory
    # The address is what is answered: whose screen it is opened on is the client's to know.
    assert not [name for name in registry if name.startswith("supply.") and "open" in name]


def test_find_asks_the_suppliers_about_the_qos(monkeypatch):
    """The QoS goes on the cart, which is where every supplier is asked about it."""
    asked = []

    def is_qos_available(self, qos):
        asked.append(qos)
        return qos == "priority"

    monkeypatch.setattr(Provider, "is_qos_available", is_qos_available)

    answer = operations.supply_find(_session(STORE), {"objects": [PART], "qos": "priority", "json": True})
    assert asked and set(asked) == {"priority"}
    assert answer == {PART: [PROVIDER]}


@pytest.mark.parametrize(
    "choice, looked_for",
    [
        ("buy", {"//:spacer": 2}),
        # Built: the sheets it is cut from are looked for, and it is not.
        ("build", {"//:sheet": 2}),
    ],
)
def test_find_looks_for_what_is_bought_and_not_what_is_built(choice, looked_for):
    session = _session(MADE)
    asked = _asked(session)
    bvb = {"//:spacer": {"//:spacer": choice}}

    operations.supply_find(session, {"objects": ["//:spacer#2"], "json": True, "bvb": bvb})
    assert asked == [looked_for]


@pytest.mark.parametrize(
    "choice, carted",
    [
        ("buy", {"//:sheet": 3, "//:spacer": 1, "//:plate": 1}),
        ("build", {"//:sheet": 4, "//:plate": 1}),
    ],
)
def test_quote_fills_its_cart_with_the_build_vs_buy_choices(monkeypatch, choice, carted):
    session = _session(MADE)
    asked = _asked(session)
    ctx = session.partcad_ctx
    # Nobody to put the carts to: the cart is what is under test.
    monkeypatch.setattr(ctx, "prepare_supplier_carts", lambda preferred, cart: _none())
    monkeypatch.setattr(ctx, "supplier_carts_to_quotes", lambda carts, asking=None: _none())

    answer = operations.supply_quote_cart(
        session, {"objects": ["//:kit"], "json": True, "bvb": {"//:kit": {"//:spacer": choice}}}
    )
    assert asked == [carted]
    assert answer == {"quotes": {}, "leftOut": []}


async def _none():
    return {}


def test_nothing_named_is_a_usage_error():
    with pytest.raises(JsonRpcError) as caught:
        operations.supply_find(_session(MADE), {"objects": []})
    assert caught.value.code == operations.USAGE_ERROR


def test_an_object_that_is_not_there_is_a_usage_error():
    with pytest.raises(JsonRpcError) as caught:
        operations.supply_quote_cart(_session(MADE), {"objects": ["//:nothing"]})
    assert caught.value.code == operations.USAGE_ERROR
    assert "Nothing to supply" in str(caught.value)


def test_the_quote_is_plain_data_without_the_model():
    from partcad.plugin_provider_data_cart import ProviderCart
    from partcad.plugin_request_provider_quote import ProviderRequestQuote

    request = ProviderRequestQuote(ProviderCart())
    scrubbed = operations._scrubbed_quote({"//:store": request, "other": [{"binary": b"x", "keep": 1}]})
    assert scrubbed["//:store"] == operations._scrubbed_quote(request.compose())
    assert scrubbed["other"] == [{"keep": 1}]


def test_the_choices_of_an_instance_are_found_whatever_order_its_parameters_are_in():
    """'spacer;width=20,length=10' typed by hand is the instance the IDE saved as 'spacer;length=10,width=20'."""
    bvb = {"//p:spacer;length=10,width=20": {"//p:spacer": "build"}}
    assert operations._choices({"bvb": bvb}, "//p:spacer;width=20,length=10") == {"//p:spacer": "build"}
    assert operations._choices({"bvb": bvb}, "//p:other") == {}


def test_every_package_the_objects_name_is_checked_for_edits():
    """What 'reload_changed_packages' looks at: the package of each object, not only the current one."""

    class _Ctx:
        def resolve_package_path(self, package):
            return "//" if package in (None, ".") else package

    targets, recursive = operations._config_check_targets(
        _Ctx(), {"objects": ["//vendor:widget,steel#3", "//other:bolt#2", ":local"], "break_down": True}
    )
    assert targets == ["//", "//vendor", "//other"]
    # Breaking assemblies down is not a walk over packages.
    assert recursive is False
    # Those of a quote that is asked for again as well.
    quote = {"provider": "//shop:shop", "items": [{"name": "//vendor:widget", "count": 1}, {"name": "//:kit"}, None]}
    # And that of the supplier, whose configuration it is asked with.
    assert operations._config_check_targets(_Ctx(), {"quote": quote})[0] == ["//", "//shop", "//vendor"]


def test_the_suppliers_are_asked_inside_a_window_the_client_waits_out(monkeypatch):
    """A first request may start a supplier's sandbox: minutes of silence a client must not give up on."""
    opened = []

    class _Window:
        def __init__(self, seconds, package, item=None, reason=None):
            opened.append((seconds, reason))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(pc.logging, "Timeout", _Window)
    session = _session(MADE)
    _asked(session)
    ctx = session.partcad_ctx
    monkeypatch.setattr(ctx, "prepare_supplier_carts", lambda preferred, cart: _none())
    monkeypatch.setattr(ctx, "supplier_carts_to_quotes", lambda carts, asking=None: _none())

    operations.supply_find(session, {"objects": ["//:spacer"], "json": True})
    operations.supply_quote_cart(session, {"objects": ["//:spacer"], "json": True})

    assert [seconds for seconds, _reason in opened] == [operations.SUPPLY_WINDOW_SECONDS] * 2
    assert all(reason and "suppliers" in reason for _seconds, reason in opened)
    # Longer than a client waits by default, or it would change nothing.
    assert operations.SUPPLY_WINDOW_SECONDS > 300


#
# '--provider': one provider asked, not the suppliers the packages name
#


class _Provider:
    """A provider that answers without a plugin, saying it has what 'has' names."""

    def __init__(self, has=(), qos_ok=True):
        self.name = "//:shop"
        self.has = set(has)
        self.qos_ok = qos_ok
        self.loaded = []

    def is_qos_available(self, qos):
        return self.qos_ok

    async def load(self, cart):
        self.loaded.append(sorted(cart.parts))

    async def is_part_available(self, item):
        return item.name in self.has


def _with_provider(session, provider):
    session.partcad_ctx.get_provider = lambda name, params=None: provider if name == "//:shop" else None


def test_find_asks_the_provider_it_is_given_alone(caplog):
    session = _session(MADE)
    provider = _Provider(has={"//:spacer"})
    _with_provider(session, provider)

    # One object may come as a string rather than a list of one.
    with caplog.at_level("INFO"):
        answer = operations.supply_find(session, {"objects": "//:spacer#2", "provider": "//:shop"})
    # The readable listing, logged for the client unless JSON was asked for.
    assert "available through the following suppliers" in caplog.text
    assert answer == {"//:spacer#2": ["//:shop"]}
    # Asked whether it has it, which takes no model of it.
    assert provider.loaded == []


def test_find_asks_the_provider_it_is_given_about_every_way_it_sells_a_part():
    """A store named with '--provider' has what plain 'find' says it has: the screw is an alias's SKU there."""
    session = _session(TWO_STORES)

    class _West(_Provider):
        async def is_part_available(self, item):
            return (item.vendor, item.sku) == ("west", "W-SCREW")

    west = _West()
    west.name = "//west:store"
    session.partcad_ctx.get_provider = lambda name, params=None: west if name == west.name else None

    answer = operations.supply_find(session, {"objects": ["//:screw"], "provider": "//west:store", "json": True})
    assert answer == {"//:screw#1": ["//west:store"]}


def test_find_asks_a_manufacturer_it_is_given(monkeypatch):
    """It is asked by its capabilities, and is handed no model: 'load' puts one into a line of a cart, not into the cart."""
    session = _session(TO_ORDER)
    printer = session.partcad_ctx.get_provider("//:printer")

    async def get_caps():
        return {"formats": ["step"], "methods": ["additive"]}

    monkeypatch.setattr(printer, "get_caps", get_caps)
    answer = operations.supply_find(session, {"objects": ["//:knob"], "provider": "//:printer", "json": True})
    assert answer == {"//:knob#1": ["//:printer"]}


def test_find_with_a_provider_that_is_not_there_says_so(caplog):
    session = _session(MADE)
    _with_provider(session, _Provider())
    with caplog.at_level("ERROR"):
        assert operations.supply_find(session, {"objects": ["//:spacer"], "provider": "//:nobody"}) is None
    assert "Provider //:nobody not found." in caplog.text


def test_find_with_a_provider_that_cannot_supply_a_line_says_so(caplog):
    session = _session(MADE)
    _with_provider(session, _Provider(has=(), qos_ok=False))
    with caplog.at_level("ERROR"):
        assert operations.supply_find(session, {"objects": ["//:spacer"], "provider": "//:shop", "qos": "fast"}) is None
    assert "cannot provide qos: fast" in caplog.text
    assert "cannot provide //:spacer" in caplog.text


def test_find_with_a_provider_leaves_out_what_may_go_unsupplied(caplog):
    session = _session(MADE)
    _with_provider(session, _Provider(has={"//:sheet"}))
    with caplog.at_level("INFO"):
        answer = operations.supply_find(
            session, {"objects": ["//:kit"], "provider": "//:shop", "ignore_missing": True, "json": True}
        )
    # The sheets are had, and what nobody has is said and left out.
    assert answer["//:sheet#3"] == ["//:shop"]
    assert answer["//:plate#1"] == []
    assert "cannot provide //:plate: left out" in caplog.text


#
# '--list': who would be asked, and nobody asked
#


@pytest.fixture
def nobody_asked(monkeypatch):
    """Every script of a provider is refused, and what was run is remembered."""
    from partcad.plugin_factory_provider_manufacturer import PluginFactoryProviderManufacturer
    from partcad.plugin_factory_provider_store import PluginFactoryProviderStore

    ran = []

    async def query_script(self, plugin, api, request):
        ran.append((plugin.name, api))
        raise AssertionError("%s was asked for '%s'" % (plugin.name, api))

    for factory in (PluginFactoryProviderManufacturer, PluginFactoryProviderStore):
        monkeypatch.setattr(factory, "query_script", query_script)
    return ran


def test_list_names_the_store_and_asks_it_nothing(nobody_asked, caplog):
    with caplog.at_level("INFO"):
        answer = operations.supply_find_list(_session(STORE), {"objects": [PART]})
    assert answer == {PART: [PROVIDER]}
    assert nobody_asked == []
    assert "would be looked for at the following suppliers" in caplog.text
    assert "%s:\n\t\t%s" % (PART, PROVIDER) in caplog.text


def test_list_names_every_manufacturer_of_a_part_that_can_be_made_to_order(nobody_asked):
    """Whether one makes it is what it is not asked, so the part is not its stock either."""
    answer = operations.supply_find_list(_session(TO_ORDER), {"objects": ["//:panel"], "json": True})
    # The package's own supplier first, then every other one, as they would be
    # asked; not 'shop', which is only there to be enriched.
    assert list(answer) == ["//:panel#1"]
    assert answer["//:panel#1"][0] == "//:printer"
    assert sorted(answer["//:panel#1"]) == ["//:farm", "//:meshes", "//:printer", "//:router", "//:vault"]
    assert nobody_asked == []


def test_list_leaves_the_manufacturers_to_be_asked_the_next_time(nobody_asked):
    """What is taken for granted while listing is not remembered afterwards."""
    session = _session(TO_ORDER)
    operations.supply_find_list(session, {"objects": ["//:panel"], "json": True})
    operations.supply_find(session, {"objects": ["//:panel"], "json": True, "ignore_missing": True})
    assert ("//:router", "caps") in nobody_asked


def test_list_is_what_find_asks_in_the_order_it_asks():
    """One list of candidates, and the answer of 'find' is the ones of it that have the part."""
    session = _session(TWO_STORES)
    asked = []

    class _Store(_Provider):
        def __init__(self, name):
            super().__init__(has={"//:bolt"})
            self.name = name

        async def is_part_available(self, item):
            asked.append(self.name)
            return await super().is_part_available(item)

    stores = {name: _Store(name) for name in ("//east:store", "//west:store")}
    session.partcad_ctx.get_provider = lambda name, params=None: stores.get(name)

    listed = operations.supply_find_list(session, {"objects": ["//:bolt"], "json": True})
    assert listed == {"//:bolt#1": ["//east:store", "//west:store"]}
    assert asked == []

    assert operations.supply_find(session, {"objects": ["//:bolt"], "json": True}) == listed
    assert asked == listed["//:bolt#1"]


def test_list_of_what_nobody_would_be_asked_about_is_an_answer(caplog):
    """No error, which would fail the command and pop up in the editor: who there is was asked, not who has it."""
    session = _session(MADE)
    with caplog.at_level("INFO"):
        answer = operations.supply_find_list(session, {"objects": ["//:spacer"]})
    assert answer == {"//:spacer#1": []}
    assert "//:spacer#1: no supplier" in caplog.text
    assert not [record for record in caplog.records if record.levelname == "ERROR"]


def test_list_with_a_provider_names_that_one_alone(nobody_asked, caplog):
    session = _session(TO_ORDER)
    asked = {"objects": ["//:spacer"], "json": True}
    assert operations.supply_find_list(session, {**asked, "provider": "//:farm"}) == {"//:spacer#1": ["//:farm"]}
    assert nobody_asked == []

    with caplog.at_level("ERROR"):
        assert operations.supply_find_list(session, {**asked, "provider": "//:nobody"}) is None
    assert "Provider //:nobody not found." in caplog.text


@pytest.mark.parametrize("provider", [None, "//:shop"])
def test_list_leaves_out_who_does_not_offer_the_qos(provider):
    """Such a supplier is not asked by 'find' either."""
    session = _session(TO_ORDER)
    session.partcad_ctx.get_provider = lambda name, params=None: _Provider(qos_ok=False)
    params = {"objects": ["//:spacer"], "json": True, "qos": "fast", "provider": provider}
    assert operations.supply_find_list(session, params) == {"//:spacer#1": []}


def test_quote_with_a_provider_that_is_not_there_says_so(caplog):
    session = _session(MADE)
    _with_provider(session, _Provider())
    with caplog.at_level("ERROR"):
        assert operations.supply_quote_cart(session, {"objects": ["//:spacer"], "provider": "//:nobody"}) is None
    assert "Provider //:nobody not found." in caplog.text


class _Quote:
    def __init__(self, result, parts):
        self.result, self.record = result, None
        self.cart = type("_Cart", (), {"parts": parts})()


class _Item:
    def __init__(self, name, count, via=None):
        self.name, self.count, self.via = name, count, via
        self.vendor, self.sku = "acme", "S-1"


def test_quote_asks_the_provider_it_is_given_and_lists_what_came_back(monkeypatch, caplog):
    session = _session(MADE)
    ctx = session.partcad_ctx
    _with_provider(session, _Provider())
    asked = []

    async def select_supplier(provider, cart):
        asked.append(provider.name)
        return {name: provider.name for name in cart.parts}

    async def prepare(preferred, cart):
        return {}

    async def quotes(carts, asking=None):
        return {
            "//:shop": _Quote(
                {"price": 1.5, "cartId": "C-1", "currency": "USD"},
                {"//:spacer": _Item("//:spacer", 2, via="//:spacer-pack")},
            ),
            "//:closed": _Quote(None, {}),
            # A supplier that publishes no prices, and says what to ask for.
            "//:maker": _Quote(
                {"price": None, "cartId": "AKR135G=2", "currency": "EUR", "message": "Ask the maker for 2 x AKR135G."},
                {"//:bracket": _Item("//:bracket", 2)},
            ),
            "": _Quote(None, {"//:plate": _Item("//:plate", 1)}),
        }

    monkeypatch.setattr(ctx, "select_supplier", select_supplier)
    monkeypatch.setattr(ctx, "prepare_supplier_carts", prepare)
    monkeypatch.setattr(ctx, "supplier_carts_to_quotes", quotes)
    monkeypatch.setattr(ctx, "drop_unsupplied_optional", lambda cart, preferred: (preferred, ["//:spacer"]))

    with caplog.at_level("INFO"):
        answer = operations.supply_quote_cart(session, {"objects": ["//:spacer#2"], "provider": "//:shop"})

    assert asked == ["//:shop"]
    assert answer["leftOut"] == [{"name": "//:spacer", "count": 2}]
    assert set(answer["quotes"]) == {"//:shop", "//:closed", "//:maker", ""}
    text = caplog.text
    assert "The following quotes are received:" in text
    assert "//:shop: C-1:" in text
    assert "//:maker: AKR135G=2: no price" in text
    assert "Ask the maker for 2 x AKR135G." in text
    assert "//:spacer#2 (as //:spacer-pack: acme S-1)" in text
    assert "//:closed: No quote received" in text
    assert "No provider found:" in text
    assert "Left out, as nobody supplies them:" in text


#
# A line two suppliers share: 'examples/feature_inventory', where the shelf has
# four of the ten screws (see 'tests/partcad/unit/test_supply_split.py')
#

SHARED = "examples/feature_inventory"
SHELF = "//pub/examples/partcad/feature_inventory:shelf"
SCREWS = "//pub/examples/partcad/feature_inventory:screw"


def test_find_says_who_has_some_of_a_line_and_how_many(caplog):
    session = _session(SHARED)
    with caplog.at_level("INFO"):
        answer = operations.supply_find(session, {"objects": [SCREWS + "#10"]})
    # The answer names those that have all of it, as it always did; the listing, in the order they are taken in.
    assert answer == {SCREWS + "#10": [PROVIDER]}
    assert "%s#10:\n\t\t%s (4 of 10)\n\t\t%s" % (SCREWS, SHELF, PROVIDER) in caplog.text


def test_find_names_those_that_have_a_line_together(monkeypatch, caplog):
    """Nobody has all ten, and it is not a line nobody has."""
    session = _session(SHARED)
    garage = session.partcad_ctx.get_provider(PROVIDER)

    async def stock_of_async(item):
        return Stock(False, 6)

    monkeypatch.setattr(garage, "stock_of_async", stock_of_async)
    with caplog.at_level("INFO"):
        answer = operations.supply_find(session, {"objects": [SCREWS + "#10"]})
    assert answer == {SCREWS + "#10": [SHELF, PROVIDER]}
    assert "%s (4 of 10)\n\t\t%s (6 of 10)" % (SHELF, PROVIDER) in caplog.text and "ERROR" not in caplog.text


def test_quote_lists_a_line_under_everybody_who_supplies_some_of_it(caplog):
    session = _session(SHARED)
    with caplog.at_level("INFO"):
        answer = operations.supply_quote_cart(session, {"objects": [SCREWS + "#10"]})
    assert {name: quote["result"]["price"] for name, quote in answer["quotes"].items()} == {SHELF: 0.0, PROVIDER: 2.0}
    assert answer["leftOut"] == []
    assert SCREWS + "#4 (of 10)" in caplog.text and SCREWS + "#6 (of 10)" in caplog.text
    assert "ERROR" not in caplog.text


def test_quote_of_a_provider_that_has_some_of_a_line_is_of_what_it_has(caplog):
    session = _session(SHARED)
    asked = {"objects": [SCREWS + "#10"], "provider": SHELF}
    with caplog.at_level("INFO"):
        answer = operations.supply_quote_cart(session, asked)
    # The rest is under no provider, and a failure: 'pc' exits with an error.
    assert {name: list(quote["cart"]["parts"].values())[0]["count"] for name, quote in answer["quotes"].items()} == {
        SHELF: 4,
        "": 6,
    }
    assert "%s has only 4 of the 10 %s" % (SHELF, SCREWS) in caplog.text

    caplog.clear()
    with caplog.at_level("INFO"):
        answer = operations.supply_quote_cart(session, {**asked, "ignore_missing": True})
    assert list(answer["quotes"]) == [SHELF] and answer["leftOut"] == [{"name": SCREWS, "count": 6}]
    assert "ERROR" not in caplog.text and "%s#6" % SCREWS in caplog.text


@pytest.mark.parametrize(
    "choice, line, prices, total, estimated",
    [
        # Two brackets at $12.50, and one of them on the shelf.
        ("buy", "bracket", {SHELF + " + " + PROVIDER: 12.5, PROVIDER: 25.0}, 12.5, {}),
        # Built, ten screws are two bags, and so are the six that are not on the
        # shelf: at one price, one order comes before two. The store was asked for the beam and the
        # plates as well, which are on the shelf: what it wants for only the screws, it has not said.
        ("build", "screw", {PROVIDER: 2.0, SHELF + " + " + PROVIDER: 2.0}, 2.0, {"estimated": [PROVIDER]}),
    ],
)
def test_the_buy_tab_offers_a_shared_line_at_what_it_costs(choice, line, prices, total, estimated):
    session = _session(SHARED)
    asked = {
        "package": SHELF.partition(":")[0],
        "object": "frame",
        "choices": {"//pub/examples/partcad/feature_bvb:bracket": choice},
    }
    said = operations.supply_quote(session, asked)
    items = {item["name"].rpartition(":")[2]: item for item in said["items"]}
    assert [(one["name"], one["price"]) for one in items[line]["suppliers"]] == list(prices.items())
    (split,) = [one for one in items[line]["suppliers"] if "split" in one]
    assert [one["name"] for one in split["split"]] == [SHELF, PROVIDER]
    assert sum(one["count"] for one in split["split"]) == items[line]["count"]
    assert not any("split" in one for one in items["beam"]["suppliers"])
    assert said["totals"] == [{"currency": "USD", "price": total, **estimated}]


#
# A supplier that is to be asked again later (see 'partcad_utils.ask_again')
#


@pytest.mark.parametrize(
    "method, params, priced",
    [
        (
            operations.supply_quote_cart,
            {"objects": ["//:kit"], "json": True},
            lambda said: said["quotes"]["//:shop"].get("result"),
        ),
        (operations.supply_quote, {"package": "//", "object": "kit"}, lambda said: said["totals"]),
    ],
)
def test_who_keeps_quotes_is_told_what_became_of_each_and_goes_on_from_there(tmp_path, caplog, method, params, priced):
    shutil.copytree(RATIONED, tmp_path / "rationed")
    session = _session(str(tmp_path / "rationed"))
    first = method(session, {**params, "quotes": {}})
    assert first["retryAfter"] == 0.01 and "//:shop: 2 of 3 are priced" in first["message"]
    (pending,) = [one for one in first["records"] if one["status"] == "pending"]
    assert (pending["provider"], pending["message"]) == ("//:shop", "2 of 3 are priced")
    before = priced(first)

    time.sleep(first["retryAfter"])
    second = method(session, {**params, "quotes": _sent_back(first["records"])})
    assert "retryAfter" not in second and priced(second) != before
    assert {one["id"]: one["status"] for one in second["records"]}[pending["id"]] == "completed"
    # And a third time nobody is asked: it is what was quoted.
    asked = (tmp_path / "rationed" / "asked.jsonl").read_text()
    third = method(session, {**params, "quotes": _sent_back(second["records"])})
    assert priced(third) == priced(second) and all(one["kept"] for one in third["records"])
    assert (tmp_path / "rationed" / "asked.jsonl").read_text() == asked
    assert not [record for record in caplog.records if record.levelname == "ERROR"]


def _sent_back(records):
    """What a client that keeps 'records' sends of them, as it crosses to it and back."""
    keys = ("status", "state", "answer", "message", "retryAfter", "expiresIn")
    records = json.loads(json.dumps(records))
    return {one["id"]: {key: one[key] for key in keys if one[key] is not None} for one in records}


def test_the_prices_a_supplier_is_chosen_by_are_not_waited_for_either(tmp_path, caplog):
    """'--cheapest' asks for a quote of each part alone: one that is to come is kept, and the choice is made again."""
    shutil.copytree(RATIONED, tmp_path / "rationed")
    package = tmp_path / "rationed" / "partcad.yaml"
    package.write_text(package.read_text().replace("default: 2\n", "default: 0\n"))
    session = _session(str(tmp_path / "rationed"))
    began = time.monotonic()
    answer = operations.supply_quote_cart(
        session, {"objects": ["//:kit"], "cheapest": True, "json": True, "quotes": {}}
    )
    assert time.monotonic() - began < 60
    ours = [one for one in answer["records"] if one["provider"] == "//:shop"]
    assert len(ours) > 1 and {one["status"] for one in ours} == {"pending"} and answer["retryAfter"] == 0.01


def test_a_supplier_that_is_named_and_does_not_make_it_says_why(caplog):
    session = _session(COLOURS)
    operations.supply_quote_cart(
        session, {"objects": ["//:another_shops_black"], "provider": "//store:shop", "json": True, "quotes": {}}
    )
    (said,) = [record.getMessage() for record in caplog.records if record.levelname == "ERROR"]
    assert said.startswith("//store:shop does not make //:another_shops_black: it does not make '//store:pla'")
    assert "in the colour '//other:black': it has '//store:black'" in said


def test_who_keeps_no_quotes_is_answered_when_there_is_one(tmp_path, caplog):
    """An older client: what does not take long is waited for, and nothing of how is in the answer."""
    shutil.copytree(RATIONED, tmp_path / "rationed")
    session = _session(str(tmp_path / "rationed"))
    answer = operations.supply_quote_cart(session, {"objects": ["//:kit"], "json": True})
    assert answer["quotes"]["//:shop"]["result"]["price"] == 18.0
    assert not {"retryAfter", "records", "message"} & set(answer)


def test_one_quote_is_asked_for_again_by_what_was_kept_of_it(tmp_path, caplog):
    shutil.copytree(RATIONED, tmp_path / "rationed")
    session = _session(str(tmp_path / "rationed"))
    ((record,),) = [operations.supply_quote_cart(session, {"objects": ["//:kit"], "quotes": {}})["records"]]
    time.sleep(record["retryAfter"])
    kept = json.loads(json.dumps({**record, "retryAfter": 0, "expiresIn": 3600}))
    answer = operations.supply_quote_request(session, {"quote": kept, "json": True})
    (done,) = answer["records"]
    assert (done["id"], done["status"], done["answer"]["price"]) == (record["id"], "completed", 18.0)
    assert answer["quotes"]["//:shop"]["requestId"] == record["id"] and "retryAfter" not in answer
    # Anew, from nothing.
    (again,) = operations.supply_quote_request(session, {"quote": done, "refresh": True, "json": True})["records"]
    assert (again["id"], again["status"]) == (record["id"], "pending")
    knew = [json.loads(line)["knew"] for line in (tmp_path / "rationed" / "asked.jsonl").read_text().splitlines()]
    assert [len(one) for one in knew] == [0, 2, 0]


@pytest.mark.parametrize(
    "changes, why",
    [
        ({"provider": "//:nobody"}, "//:nobody"),
        ({"items": [{"name": "//:gone", "count": 1}]}, "//:gone"),
        ({"items": []}, "items"),
        ({"items": [{"name": "//:bolt", "count": "many"}]}, "items"),
        ({"provider": None}, "provider"),
    ],
)
def test_a_quote_that_cannot_be_asked_for_again_says_why(tmp_path, caplog, changes, why):
    shutil.copytree(RATIONED, tmp_path / "rationed")
    session = _session(str(tmp_path / "rationed"))
    quote = {"id": "00000000000000a1", "provider": "//:shop", "items": [{"name": "//:bolt", "count": 1}], **changes}
    with pytest.raises(JsonRpcError) as refused:
        operations.supply_quote_request(session, {"quote": quote})
    assert why in str(refused.value) + caplog.text
    assert not (tmp_path / "rationed" / "asked.jsonl").exists()


def _opening(monkeypatch, answer):
    """Answer 'open' for every provider with 'answer', and remember what each was asked for."""
    asked = []

    async def open_inventory_async(self, vendor=None, sku=None):
        asked.append((self.name, vendor, sku))
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(Provider, "open_inventory_async", open_inventory_async)
    return asked


PAGE = {"url": "https://shop.example.com/", "message": "20 left"}


def test_an_inventory_is_opened_on_the_item_the_supplier_has():
    """An object is asked about by what it is ordered from that supplier by, which is an alias's where it sells one."""
    asked = []

    class Store:
        """One that has its own SKUs, and says where each of them is."""

        def __init__(self, vendor):
            self.vendor, self.name = vendor, "//%s:store" % vendor

        async def is_part_available(self, item):
            return item.vendor == self.vendor

        async def open_inventory_async(self, vendor=None, sku=None):
            asked.append((vendor, sku))
            return PAGE

    stores = {"//east:store": Store("east"), "//west:store": Store("west")}
    session = _session(TWO_STORES)
    session.partcad_ctx.get_provider = stores.get

    def ask(store, **item):
        name = "//%s:store" % store
        answer = operations.supply_inventory(session, {"provider": name, **item})
        assert answer == {"provider": name, "vendor": asked[-1][0], "sku": asked[-1][1], "status": "done", **PAGE}
        return asked[-1]

    assert ask("east") == (None, None)
    assert ask("east", vendor="acme", sku="7") == ("acme", "7")
    # Its own record; that of the alias another store sells it as; and an alias of what says nothing of it itself.
    assert ask("east", object="//:screw") == ("east", "E-SCREW")
    assert ask("west", object="//:screw") == ("west", "W-SCREW")
    assert ask("east", object="//:board") == ("east", "E-B")
    assert ask("west", object="//:board") == ("west", "W-B")
    # One that neither store has is looked at as what it is, out of stock or not.
    assert ask("east", object="//:bolt") == ("acme", "BOLT-1")


def test_what_a_store_is_out_of_is_opened_by_its_own_sku():
    """What it publishes says what is its own, where no answer about its stock does."""
    asked = []

    class Empty:
        def __init__(self, name):
            self.name = name

        async def is_part_available(self, item):
            return False

        async def open_inventory_async(self, vendor=None, sku=None):
            asked.append((vendor, sku))
            return PAGE

    session = _session(TWO_STORES)
    session.partcad_ctx.get_provider = Empty
    for store, part, expected in (
        ("//east:store", "screw", ("east", "E-SCREW")),
        ("//west:store", "screw", ("west", "W-SCREW")),
        ("//west:store", "board", ("west", "W-B")),
        # One whose name only starts like the other's publishes none of it: the part's own record.
        ("//wes:store", "screw", ("east", "E-SCREW")),
        # Nor is there anything of its own where the part has one record alone.
        ("//west:store", "bolt", ("acme", "BOLT-1")),
    ):
        answer = operations.supply_inventory(session, {"provider": store, "object": "//:" + part})
        assert (answer["status"], asked[-1]) == ("done", expected), (store, part)


def test_the_object_to_open_is_the_one_every_method_reads(monkeypatch):
    """Of the package the request selects, with the parameter values it assigns."""
    looked_up = []

    async def ordered_from(ctx, provider, spec):
        looked_up.append(spec)
        return "acme", "7"

    monkeypatch.setattr(operations, "_ordered_from_async", ordered_from)
    _opening(monkeypatch, PAGE)
    session = _session(STORE)
    here = PART.split(":")[0]
    for item in (
        {"object": "nut"},
        {"object": "nut;length=5", "params": {"length": 10}},
        {"object": "nut", "package": "//"},
        {"object": "//elsewhere:nut", "package": "//"},
    ):
        operations.supply_inventory(session, {"provider": PROVIDER, **item})
    root = session.partcad_ctx.root.name
    assert looked_up == ["%s:nut" % here, "%s:nut;length=10" % here, "%s:nut" % root, "//elsewhere:nut"]


def test_what_an_object_was_looked_up_by_is_said_whatever_came_of_it(monkeypatch):
    for said in (InventoryUnsupported("it has none"), RuntimeError("it failed"), {"login": "no key"}):
        _opening(monkeypatch, said)
        answer = operations.supply_inventory(_session(STORE), {"provider": PROVIDER, "object": PART.split("#")[0]})
        assert answer["vendor"] and answer["sku"], answer


def test_what_a_supplier_wants_lacks_or_fails_at_is_an_answer(monkeypatch):
    session = _session(STORE)
    for said, status, message in (
        ({"login": "no key"}, "login", "no key"),
        (InventoryUnsupported("it has none"), "unsupported", "it has none"),
        (RuntimeError("it failed"), "failed", "it failed"),
        ({"url": None, "message": "drawer 5"}, "done", "drawer 5"),
    ):
        _opening(monkeypatch, said)
        answer = operations.supply_inventory(session, {"provider": PROVIDER, "vendor": "a", "sku": "b"})
        assert (answer["provider"], answer["status"], answer["message"]) == (PROVIDER, status, message)
        assert not answer.get("url")


def test_the_inventory_of_nobody_or_on_nothing_is_a_usage_error(monkeypatch):
    asked = _opening(monkeypatch, PAGE)
    session = _session(STORE)
    for params, why in (
        ({}, "Name the supplier"),
        ({"provider": "//nowhere:store"}, "not found"),
        ({"provider": PROVIDER, "vendor": "a"}, "name both"),
        ({"provider": PROVIDER, "vendor": "a", "sku": "b", "object": "nut"}, "not both"),
        ({"provider": PROVIDER, "object": "nothing-like-it"}, "not found"),
    ):
        with pytest.raises(JsonRpcError, match=why):
            operations.supply_inventory(session, params)
    with pytest.raises(JsonRpcError, match="no vendor and SKU"):
        operations.supply_inventory(_session(TO_ORDER), {"provider": "//:printer", "object": "knob"})
    assert asked == []


def test_find_and_quote_need_a_context():
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = None
    assert operations.supply_find(session, {"objects": ["//:spacer"]}) is None
    assert operations.supply_quote_cart(session, {"objects": ["//:spacer"]}) is None


def test_the_tree_names_an_instance_the_one_way_its_choices_are_kept_under(tmp_path):
    """What a client saves the choices as: two orders of one instance's parameters would be two files."""
    (tmp_path / "partcad.yaml").write_text(
        "name: //made\nparts:\n  bar:\n    type: cadquery\n    parameters: {length: 1.0, width: 1.0}\n"
    )
    (tmp_path / "bar.py").write_text("")
    session = _session(str(tmp_path))
    for asked in ("bar;width=3.0,length=5.0", "bar;length=5.0,width=3.0"):
        assert operations.manufacturing_tree(session, {"object": asked})["object"] == "//made:bar;length=5.0,width=3.0"
