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
