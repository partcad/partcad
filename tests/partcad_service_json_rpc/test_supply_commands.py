#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'supply.find' and 'supply.quote.cart': 'pc supply find' and 'pc supply quote' on the daemon.

In-process, against a real context: the cart they fill is PartCAD's own, and
only the suppliers are stood in for where asking a real one would run a plugin.
"""

import pytest

import partcad as pc
from partcad.plugin_provider import Provider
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
    assert registry["supply.quote.cart"].__wrapped__ is operations.supply_quote_cart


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
    monkeypatch.setattr(ctx, "supplier_carts_to_quotes", lambda carts: _none())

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
    monkeypatch.setattr(ctx, "supplier_carts_to_quotes", lambda carts: _none())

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
    assert provider.loaded == [["//:spacer"]]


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


def test_quote_with_a_provider_that_is_not_there_says_so(caplog):
    session = _session(MADE)
    _with_provider(session, _Provider())
    with caplog.at_level("ERROR"):
        assert operations.supply_quote_cart(session, {"objects": ["//:spacer"], "provider": "//:nobody"}) is None
    assert "Provider //:nobody not found." in caplog.text


class _Quote:
    def __init__(self, result, parts):
        self.result = result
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

    async def quotes(carts):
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
