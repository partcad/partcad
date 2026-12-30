#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""One request to a supplier for all it is to supply, and what is made of one that is to be asked again later.

Against a shop of the test's own ('data/rationed'): a script, run in a sandbox, that
writes down every request it is handed.
"""

import asyncio
import json
import shutil
import time

import pytest

import partcad as pc
from partcad import supply_quote, supply_wait
from partcad.plugin_provider_data_cart import ProviderCart
from partcad.plugin_request_provider_quote import ProviderRequestQuote
from partcad_utils import ask_again

DATA = "tests/partcad/unit/data/rationed"
SHOP, OTHER = "//:shop", "//:other"
BOLT, PLATE, KNOB = "//:bolt", "//:plate", "//:knob"


@pytest.fixture
def package(tmp_path):
    root = tmp_path / "rationed"
    shutil.copytree(DATA, root)
    return root


def asked(package):
    path = package / "asked.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def _configured(package, **changes):
    """The package with the parameters of its shop changed."""
    path = package / "partcad.yaml"
    text = path.read_text()
    for name, value in changes.items():
        head, _, tail = text.partition("      %s:\n" % name)
        before, _, after = tail.partition("        default: ")
        text = "%s      %s:\n%s        default: %s\n%s" % (head, name, before, value, after.partition("\n")[2])
    path.write_text(text)
    return pc.Context(str(package))


def _quote_cart(ctx, *specs, asking=None):
    """What 'pc supply quote' does: the quotes of the suppliers preferred for what the specs come to."""
    cart = ProviderCart()
    asyncio.run(cart.add_objects(ctx, list(specs)))
    preferred = ctx.select_preferred_suppliers(asyncio.run(ctx.find_suppliers(cart)))
    carts = asyncio.run(ctx.prepare_supplier_carts(preferred, cart))
    return asyncio.run(ctx.supplier_carts_to_quotes(carts, asking=asking))


def _asked_until_answered(quote):
    """'quote', asked as often as it takes with what it answered the last time: the answers."""
    answers, known = [], None
    while True:
        asking = supply_wait.Quotes(can_wait=True, resume=json.loads(json.dumps(known)))
        result = quote(asking)
        rest = asking.rest()
        answers.append((result, rest))
        if not rest:
            return answers
        assert len(answers) < 5
        known = rest["resume"]
        time.sleep(rest["retryAfter"])


# --- one request to each supplier ---


def test_a_supplier_is_asked_once_for_all_the_parts_of_an_assembly(package):
    ctx = _configured(package, ration=10)
    quotes = _quote_cart(ctx, "//:kit")
    assert {name: quote.result["price"] for name, quote in quotes.items()} == {SHOP: 18.0}
    assert [one["parts"] for one in asked(package)] == [{BOLT: 2, KNOB: 1, PLATE: 1}]


def test_the_buy_tab_asks_a_supplier_once_for_all_the_parts_of_an_assembly(package):
    """And each line costs what the shop says it does, with its share of the fee for them all."""
    ctx = _configured(package, ration=10)
    result = asyncio.run(supply_quote.quote_async(ctx, "//:kit"))
    of_the_shop = {
        item["name"]: next(one for one in item["suppliers"] if one["name"] == SHOP) for item in result["items"]
    }
    # 2, 4 and 6 of the 12, and as much of the fee of 6.
    assert {name: one["price"] for name, one in of_the_shop.items()} == {BOLT: 3.0, PLATE: 6.0, KNOB: 9.0}
    assert all(one["together"] == {"price": 18.0, "items": [BOLT, PLATE, KNOB]} for one in of_the_shop.values())
    assert {one["cartId"] for one in of_the_shop.values()} == {"BOLT=2 KNOB=1 PLATE=1"}
    assert result["totals"] == [{"currency": "USD", "price": 18.0}]
    of_it = [one["parts"] for one in asked(package) if one["provider"] == SHOP]
    assert of_it == [{BOLT: 2, KNOB: 1, PLATE: 1}]


def test_a_supplier_that_gives_one_number_for_all_is_asked_about_each(package):
    """It is not asked for all of them again, for as long as it is loaded."""
    ctx = _configured(package, ration=10)
    for _again in (1, 2):
        result = asyncio.run(supply_quote.quote_async(ctx, "//:kit"))
    options = {item["name"]: {one["name"]: one for one in item["suppliers"]} for item in result["items"]}
    assert options[KNOB][OTHER]["price"] == 96.0 and "together" not in options[KNOB][OTHER]
    assert options[BOLT][OTHER]["price"] == 92.0
    assert OTHER not in options[PLATE]
    of_the_other = [one["parts"] for one in asked(package) if one["provider"] == OTHER]
    assert of_the_other == [{BOLT: 2, KNOB: 1}, {BOLT: 2}, {KNOB: 1}, {BOLT: 2}, {KNOB: 1}]


def test_one_part_is_asked_about_as_ever(package):
    ctx = _configured(package, ration=10)
    result = asyncio.run(supply_quote.quote_async(ctx, PLATE))
    ((option,),) = [item["suppliers"] for item in result["items"]]
    assert option["price"] == 10.0 and "together" not in option


@pytest.mark.parametrize(
    "price, prices, each",
    [
        (18.0, {"a": 4.0, "b": 8.0}, [6.0, 12.0]),
        # A discount on all of it is shared as well.
        (9.0, {"a": 4.0, "b": 8.0}, [3.0, 6.0]),
        # In stock already, and the postage to pay.
        (5.0, {"a": 0.0, "b": 0}, [2.5, 2.5]),
        # One of them is not said, or not a price.
        (18.0, {"a": 4.0}, None),
        (18.0, {"a": 4.0, "b": "eight"}, None),
        (18.0, {"a": 4.0, "b": -8.0}, None),
        (18.0, None, None),
        (None, {"a": 4.0, "b": 8.0}, None),
    ],
)
def test_what_is_asked_for_all_of_them_is_shared_out(price, prices, each):
    assert supply_quote._shared_out(price, prices, ["a", "b"]) == each


# --- a supplier that is to be asked again later ---


def test_a_quote_goes_on_where_it_was_left(package):
    ctx = _configured(package)
    (first, rest), (second, _none) = _asked_until_answered(lambda asking: _quote_cart(ctx, "//:kit", asking=asking))
    assert ask_again.seconds(first[SHOP].result) is not None
    assert rest["message"] == "//:shop: 2 of 3 are priced"
    assert [(one["supplier"], one["message"]) for one in rest["waiting"]] == [(SHOP, "2 of 3 are priced")]
    assert second[SHOP].result["price"] == 18.0
    # Nothing it was priced for is asked again, and none of this is in the quote that is shown.
    assert [one["knew"] for one in asked(package)] == [[], [BOLT, PLATE]]
    assert not {"canWait", "resume"} & set(second[SHOP].compose())


def test_the_buy_tab_shows_the_prices_there_are_until_all_are_in(package):
    ctx = _configured(package)
    answers = _asked_until_answered(lambda asking: asyncio.run(supply_quote.quote_async(ctx, "//:kit", asking=asking)))
    (first, _rest), (last, _none) = answers
    knob = next(item for item in first["items"] if item["name"] == KNOB)
    priced, to_come = knob["suppliers"]
    assert (priced["name"], priced["price"]) == (OTHER, 96.0)
    assert to_come["name"] == SHOP and "price" not in to_come and to_come["retryAfter"] == 0.01
    assert to_come["error"].startswith("2 of 3 are priced: there is a price in ")
    assert first["retryAfter"] == 0.01 and first["resume"]
    assert last["totals"] == [{"currency": "USD", "price": 18.0}] and "retryAfter" not in last
    # The other shop answered, and is not asked again.
    assert [one["parts"] for one in asked(package) if one["provider"] == OTHER] == [
        {BOLT: 2, KNOB: 1},
        {BOLT: 2},
        {KNOB: 1},
    ]


def test_whoever_cannot_wait_is_told_why_there_is_no_quote(package, caplog):
    ctx = _configured(package)
    assert _quote_cart(ctx, "//:kit")[SHOP].result is None
    assert "only 2 can be priced at a time" in caplog.text
    assert [one["canWait"] for one in asked(package)] == [False]


def test_a_script_that_asks_somebody_to_wait_who_cannot_has_failed(package, caplog):
    script = package / "shop.py"
    script.write_text(script.read_text().replace('if not request.get("canWait"):', "if False:"))
    assert _quote_cart(pc.Context(str(package)), "//:kit")[SHOP].result is None
    assert "//:shop: 2 of 3 are priced: ask it again in 1 second" in caplog.text


class _Supplier:
    """One that answers what it is told to, and remembers what it was asked with."""

    def __init__(self, name, *answers):
        self.name, self.answers, self.asked = name, list(answers), []

    async def query_quote(self, request):
        self.asked.append(request.resume)
        return self.answers.pop(0)


def _request(count=1):
    class Item:
        def compose(self):
            return {"count": count}

    cart = ProviderCart()
    cart.parts = {}
    request = ProviderRequestQuote(cart)
    cart.compose = lambda: {"parts": {"a": Item().compose()}}
    return request


def _ask(asking, *suppliers, count=1):
    async def all_of_them():
        return [await asking.ask_async(one, _request(count)) for one in suppliers]

    return asyncio.run(all_of_them())


def test_who_said_when_is_not_asked_before(monkeypatch):
    """Two are waited for: the first whose time comes is asked, and the other keeps its place."""
    soon = _Supplier("soon", {"retryAfter": 5, "resume": 1}, {"price": 1.0})
    late = _Supplier("late", {"retryAfter": 500, "resume": 2, "message": "busy"}, {"price": 2.0})
    there = _Supplier("there", {"price": 3.0, "expire": time.time() + 60})
    asking = supply_wait.Quotes(can_wait=True)
    _ask(asking, soon, late, there)
    rest = asking.rest()
    assert rest["retryAfter"] == 5 and [one["supplier"] for one in rest["waiting"]] == ["soon", "late"]
    assert rest["message"] == "soon: to be asked again later; late: busy"

    clock = time.time() + 6
    monkeypatch.setattr(supply_wait.time, "time", lambda: clock)
    asking = supply_wait.Quotes(can_wait=True, resume=rest["resume"])
    answers = _ask(asking, soon, late, there)
    assert answers[0] == {"price": 1.0} and answers[2]["price"] == 3.0
    assert 490 < answers[1]["retryAfter"] < 495 and answers[1]["resume"] == 2
    assert (soon.asked, late.asked, there.asked) == ([None, 1], [None], [None])

    # Its time comes as well, and the quote that was kept has run out by then.
    there.answers.append({"price": 4.0})
    monkeypatch.setattr(supply_wait.time, "time", lambda: clock + 600)
    asking = supply_wait.Quotes(can_wait=True, resume=asking.rest()["resume"])
    assert _ask(asking, soon, late, there) == [{"price": 1.0}, {"price": 2.0}, {"price": 4.0}]
    assert late.asked == [None, 2] and soon.asked == [None, 1] and asking.rest() == {}


def test_that_asking_again_brought_nothing_is_told(monkeypatch):
    """By what is the same from one time to the next, which the token with its times is not: see 'ask_again.Patience'."""
    shop = _Supplier("shop", *({"retryAfter": 5, "resume": {"done": done}} for done in (1, 1, 2)))
    rests, now = [], time.time()
    for turn in range(3):
        monkeypatch.setattr(supply_wait.time, "time", lambda turn=turn: now + 10 * turn)
        asking = supply_wait.Quotes(can_wait=True, resume=rests[-1]["resume"] if rests else None)
        _ask(asking, shop)
        rests.append(asking.rest())
    first, second, third = (one["progress"] for one in rests)
    assert first == second != third and rests[0]["resume"] != rests[1]["resume"]


def test_a_cart_that_changed_meanwhile_is_quoted_anew_from_what_is_known():
    shop = _Supplier("shop", {"retryAfter": 5, "resume": {"a": 1}}, {"price": 1.0})
    asking = supply_wait.Quotes(can_wait=True)
    _ask(asking, shop)
    assert _ask(supply_wait.Quotes(can_wait=True, resume=asking.rest()["resume"]), shop, count=2) == [{"price": 1.0}]
    assert shop.asked == [None, {"a": 1}]


@pytest.mark.parametrize("resume", [None, 3, [], {"x": 1}, {"x": {"supplier": "shop"}}, {"x": {"until": "noon"}}])
def test_what_is_handed_back_is_not_taken_for_more_than_it_is(resume):
    shop = _Supplier("shop", {"price": 1.0})
    assert _ask(supply_wait.Quotes(can_wait=True, resume=resume), shop) == [{"price": 1.0}]
