#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""One request to a supplier for all it is to supply, what it is called, and what is made of one that takes a while.

Against a shop of the test's own ('data/rationed'): a script, run in a sandbox, that
writes down every request it is handed.
"""

import asyncio
import json
import shutil
import time

import pytest

import partcad as pc
from partcad import quote_requests, supply_quote
from partcad.plugin_provider_data_cart import ProviderCart
from partcad.plugin_request_provider_quote import ProviderRequestQuote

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


def _sent_back(records):
    """The records of an answer as whoever keeps them sends them with the next request (see 'partcad_utils.quotes')."""
    keys = ("status", "state", "answer", "message", "retryAfter", "expiresIn")
    records = json.loads(json.dumps(records))
    return {one["id"]: {key: one[key] for key in keys if one[key] is not None} for one in records}


def _asked_until_answered(ctx, quote):
    """'quote', asked as often as it takes with what became of it the last time: the answers."""
    answers, kept = [], {}
    while True:
        asking = quote_requests.Quotes(ctx, kept=kept)
        result = quote(asking)
        rest = asking.rest()
        answers.append((result, rest))
        if "retryAfter" not in rest:
            return answers
        assert len(answers) < 5
        kept = _sent_back(rest["records"])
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
    whole = {"price": 18.0, "items": [BOLT, PLATE, KNOB], "each": [2.0, 4.0, 6.0]}
    assert all(one["together"] == whole for one in of_the_shop.values())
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


def _line(name, *options):
    return {"name": name, "vendor": None, "sku": None, "suppliers": list(options)}


def _asked_together(price, total, each, currency="USD"):
    """What a shop asks for one of the lines it priced together."""
    whole = {"price": total, "items": ["//:a", "//:b"], "each": each}
    return {"name": SHOP, "price": price, "currency": currency, "requestId": "a1", "together": whole}


@pytest.mark.parametrize(
    "total, each, elsewhere, comes_to",
    [
        # One each, and ten for the postage, which is still to be paid for the one that is left.
        (12.0, [1.0, 1.0], 2.0, 13.0),
        # A discount on the two is not one on either.
        (6.0, [4.0, 4.0], 1.0, 5.0),
        # Both from the one shop.
        (12.0, [1.0, 1.0], None, 12.0),
    ],
)
def test_the_total_is_what_the_orders_come_to(total, each, elsewhere, comes_to):
    share = total / 2
    first = _asked_together(share, total, each)
    options = [first] if elsewhere is None else [{"name": OTHER, "price": elsewhere, "currency": "USD"}, first]
    items = [_line("//:a", *options), _line("//:b", _asked_together(share, total, each))]
    # What the one that is left costs by itself is for its supplier to say.
    estimated = {} if elsewhere is None else {"estimated": [SHOP]}
    assert supply_quote.totals(items) == [{"currency": "USD", "price": comes_to, **estimated}]
    # And a 'price:' requirement is held to the same.
    whom = [SHOP] if elsewhere is None else sorted([SHOP, OTHER])
    assert supply_quote.total_in(items, "USD") == (comes_to, whom)


def test_a_total_is_an_estimate_in_the_currency_it_is_one_in():
    euros = {"name": OTHER, "price": 3.0, "currency": "EUR"}
    items = [
        _line("//:a", {"name": OTHER, "price": 2.0, "currency": "USD"}, _asked_together(6.0, 12.0, [1.0, 1.0])),
        _line("//:b", _asked_together(6.0, 12.0, [1.0, 1.0])),
        _line("//:c", euros),
    ]
    assert supply_quote.totals(items) == [
        {"currency": "EUR", "price": 3.0},
        {"currency": "USD", "price": 13.0, "estimated": [SHOP]},
    ]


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


# --- a supplier that takes a while ---


def test_a_quote_goes_on_where_it_was_left(package):
    ctx = _configured(package)
    answers = _asked_until_answered(ctx, lambda asking: _quote_cart(ctx, "//:kit", asking=asking))
    (first, rest), (second, done) = answers
    assert first[SHOP].result is None
    assert rest["message"] == "//:shop: 2 of 3 are priced"
    (record,) = rest["records"]
    assert (record["provider"], record["status"], record["message"]) == (SHOP, "pending", "2 of 3 are priced")
    assert {item["name"]: item["count"] for item in record["items"]} == {BOLT: 2, KNOB: 1, PLATE: 1}
    assert second[SHOP].result["price"] == 18.0
    (whole,) = done["records"]
    assert (whole["id"], whole["status"], whole["state"]) == (record["id"], "completed", None)
    assert whole["answer"]["cartId"] == "BOLT=2 KNOB=1 PLATE=1" and "status" not in whole["answer"]
    # What the shop says each comes to is said of each.
    assert {item["name"]: item["price"] for item in whole["items"]} == {BOLT: 2.0, KNOB: 6.0, PLATE: 4.0}
    # Nothing it was priced for is asked again, and none of this is in the quote that is shown.
    assert [one["knew"] for one in asked(package)] == [[], [BOLT, PLATE]]
    assert not {"nonBlocking", "state", "requestId"} & set(second[SHOP].compose())


def test_the_buy_tab_shows_the_prices_there_are_until_all_are_in(package):
    ctx = _configured(package)
    (first, _rest), (last, _none) = _asked_until_answered(
        ctx, lambda asking: asyncio.run(supply_quote.quote_async(ctx, "//:kit", asking=asking))
    )
    knob = next(item for item in first["items"] if item["name"] == KNOB)
    priced, to_come = knob["suppliers"]
    assert (priced["name"], priced["price"]) == (OTHER, 96.0)
    assert to_come["name"] == SHOP and "price" not in to_come
    assert (to_come["status"], to_come["retryAfter"]) == ("pending", 0.01)
    assert to_come["error"].startswith("2 of 3 are priced: ask again in ")
    assert to_come["requestId"] in [one["id"] for one in first["records"] if one["status"] == "pending"]
    assert first["retryAfter"] == 0.01
    assert last["totals"] == [{"currency": "USD", "price": 18.0}] and "retryAfter" not in last
    # The other shop has quoted each on its own, and is asked for all of them once: that said nothing of each,
    # so it is nobody's quote.
    assert [one["parts"] for one in asked(package) if one["provider"] == OTHER] == [
        {BOLT: 2, KNOB: 1},
        {BOLT: 2},
        {KNOB: 1},
    ]
    assert sorted(len(one["items"]) for one in last["records"] if one["provider"] == OTHER) == [1, 1]


def test_looking_for_the_cheapest_waits_for_nobody_either(package, monkeypatch):
    """The prices the suppliers are chosen by are quotes too: kept, and asked for once."""
    monkeypatch.setattr(quote_requests, "WAITS", 0.5)
    monkeypatch.setattr(quote_requests, "BREATH", 0.0)
    ctx = _configured(package, ration=0)
    asking = quote_requests.Quotes(ctx, kept={})
    result = asyncio.run(supply_quote.quote_async(ctx, "//:kit", cheapest=True, asking=asking))
    of_the_shop = [one["parts"] for one in asked(package) if one["provider"] == SHOP]
    assert sorted(of_the_shop, key=len) == [{BOLT: 2}, {PLATE: 1}, {KNOB: 1}, {BOLT: 2, KNOB: 1, PLATE: 1}]
    pending = [one for one in result["records"] if one["provider"] == SHOP and one["status"] == "pending"]
    assert sorted(len(one["items"]) for one in pending) == [1, 1, 1, 3]


def test_whoever_keeps_no_quotes_is_answered_with_one(package):
    """'pc render', a requirement on a price, an older client: what does not take longer than a script may is waited for."""
    ctx = _configured(package)
    asking = quote_requests.Quotes(ctx)
    assert _quote_cart(ctx, "//:kit", asking=asking)[SHOP].result["price"] == 18.0
    assert asking.rest() == {}
    assert [one["knew"] for one in asked(package)] == [[], [BOLT, PLATE]]


def test_whoever_keeps_no_quotes_is_told_why_there_is_none(package, caplog, monkeypatch):
    monkeypatch.setattr(quote_requests, "WAITS", 0.0)
    ctx = _configured(package)
    assert _quote_cart(ctx, "//:kit")[SHOP].result is None
    assert "//:shop: 2 of 3 are priced: ask again in 1 second" in caplog.text


def test_a_script_that_has_failed_is_told_of_in_its_record_and_not_in_the_log(package, caplog):
    script = package / "shop.py"
    script.write_text(script.read_text().replace('if not request.get("nonBlocking"):', "if True:"))
    ctx = pc.Context(str(package))
    asking = quote_requests.Quotes(ctx, kept={})
    assert _quote_cart(ctx, "//:kit", asking=asking)[SHOP].result is None
    (record,) = asking.rest()["records"]
    assert (record["status"], record["error"]) == ("failed", "only 2 can be priced at a time")
    assert not [one for one in caplog.records if one.levelname == "ERROR"]


def test_a_script_that_is_to_wait_and_does_not_has_failed(package, caplog):
    """What asks a script in the old way is answered in the old way."""
    ctx = _configured(package)
    script = package / "shop.py"
    script.write_text(script.read_text().replace('if not request.get("nonBlocking"):', "if False:"))
    cart = ProviderCart()
    asyncio.run(cart.add_objects(ctx, ["//:kit"]))
    assert asyncio.run(ctx.get_provider(SHOP).query_quote(ProviderRequestQuote(cart))) is None
    assert "//:shop: 2 of 3 are priced: ask again in 1 second" in caplog.text


class _Supplier:
    """One that answers what it is told to, and remembers what it was asked with."""

    def __init__(self, name, *answers, **parameters):
        self.name, self.answers, self.asked, self.said = name, list(answers), [], []
        self.config = {"parameters": {key: {"type": "string", "default": one} for key, one in parameters.items()}}

    async def query_quote(self, request):
        self.asked.append(request.state)
        self.said.append(request.compose())
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class _Config:
    """What a context knows of whoever asks."""

    def __init__(self, **address):
        self._address = address

    def user_info(self):
        return {"country": "US", "currency": "USD", "language": "en"}

    def address(self):
        return self._address


class _Context:
    def __init__(self, **address):
        self.user_config = _Config(**address)


def _request(count=1, name="a", binary=None):
    class Item:
        def __init__(self):
            self.count, self.via = count, None

        def compose(self):
            return {"name": name, "count": count, **({"format": "step", "binary": binary} if binary else {})}

    cart = ProviderCart()
    cart.parts = {name: Item()}
    return ProviderRequestQuote(cart)


def _ask(asking, *suppliers, count=1):
    async def all_of_them():
        return [await asking.ask_async(one, _request(count)) for one in suppliers]

    return asyncio.run(all_of_them())


def _quotes(kept=None, **more):
    return quote_requests.Quotes(_Context(), kept={} if kept is None else kept, **more)


def test_the_script_is_told_what_it_said_and_what_the_request_is_called():
    shop = _Supplier("shop", {"status": "pending", "retryAfter": 0, "state": {"ticket": 7}}, {"price": 1.0})
    asking = _quotes()
    (first,) = _ask(asking, shop)
    (second,) = _ask(_quotes(_sent_back(asking.rest()["records"])), shop)
    assert first["id"] == second["id"] and second["answer"] == {"price": 1.0}
    said = [{key: value for key, value in one.items() if key != "cart"} for one in shop.said]
    assert said == [
        {"nonBlocking": True, "requestId": first["id"]},
        {"nonBlocking": True, "requestId": first["id"], "state": {"ticket": 7}},
    ]


def test_a_quote_holds_from_when_its_supplier_said_it(monkeypatch):
    """And not from when the last of the others had answered."""
    clock = [100.0]
    monkeypatch.setattr(quote_requests.time, "monotonic", lambda: clock[0])
    asking = _quotes()
    _ask(asking, _Supplier("quick", {"price": 1.0, "expiresIn": 60}))
    clock[0] += 45
    _ask(asking, _Supplier("slow", {"price": 2.0, "expiresIn": 60}))
    assert [one["expiresIn"] for one in asking.rest()["records"]] == [15.0, 60.0]


def test_who_said_when_is_not_asked_before():
    """Two are waited for: the first whose time comes is asked, and the other keeps its place."""
    soon = _Supplier("soon", {"status": "connecting", "retryAfter": 5, "state": 1}, {"price": 1.0})
    late = _Supplier("late", {"status": "pending", "retryAfter": 500, "state": 2, "message": "busy"}, {"price": 2.0})
    there = _Supplier("there", {"price": 3.0, "expiresIn": 60})
    asking = _quotes()
    _ask(asking, soon, late, there)
    rest = asking.rest()
    assert rest["retryAfter"] == 5 and rest["message"] == "soon: not reached yet; late: busy"
    kept = _sent_back(rest["records"])

    def later(seconds):
        for one in kept.values():
            for key in ("retryAfter", "expiresIn"):
                if key in one:
                    one[key] = max(one[key] - seconds, 0)

    later(5)
    asking = _quotes(kept)
    answers = _ask(asking, soon, late, there)
    assert answers[0]["answer"] == {"price": 1.0} and answers[2]["answer"]["price"] == 3.0
    assert (answers[1]["status"], answers[1]["retryAfter"], answers[1]["message"]) == ("pending", 495, "busy")
    assert (soon.asked, late.asked, there.asked) == ([None, 1], [None], [None])
    # Whoever keeps them has these two already.
    assert [one.get("kept", False) for one in answers] == [False, True, True]

    # Its time comes as well, and the quote that was kept has run out by then.
    kept = _sent_back(asking.rest()["records"])
    later(600)
    there.answers.append({"price": 4.0})
    asking = _quotes(kept)
    assert [one["answer"] for one in _ask(asking, soon, late, there)] == [
        {"price": 1.0},
        {"price": 2.0},
        {"price": 4.0},
    ]
    assert late.asked == [None, 2] and soon.asked == [None, 1] and "retryAfter" not in asking.rest()


def test_asking_anew_goes_on_from_nothing():
    shop = _Supplier("shop", {"price": 1.0}, {"price": 2.0})
    asking = _quotes()
    _ask(asking, shop)
    kept = _sent_back(asking.rest()["records"])
    assert _ask(_quotes(kept), shop)[0]["answer"] == {"price": 1.0}
    assert _ask(_quotes(kept, refresh=True), shop)[0]["answer"] == {"price": 2.0}


def test_what_failed_is_tried_again_unless_that_was_just_said():
    shop = _Supplier(
        "shop", RuntimeError("no key"), {"status": "failed", "error": "closed", "state": 4}, {"price": 1.0}
    )
    asking = _quotes()
    (first,) = _ask(asking, shop)
    assert (first["status"], first["error"]) == ("failed", "no key")
    kept = _sent_back(asking.rest()["records"])
    kept[first["id"]].update(stands=True, error="no key")
    (again,) = _ask(_quotes(kept), shop)
    assert (again["status"], again["error"], again["kept"], len(shop.asked)) == ("failed", "no key", True, 1)
    del kept[first["id"]]["stands"]
    asking = _quotes(kept)
    assert _ask(asking, shop)[0]["error"] == "closed"
    assert _ask(_quotes(_sent_back(asking.rest()["records"])), shop)[0]["answer"] == {"price": 1.0}
    assert shop.asked == [None, None, 4]


def test_that_asking_again_brought_nothing_is_told():
    """By what is the same from one time to the next: see 'ask_again.Patience'."""
    shop = _Supplier("shop", *({"status": "pending", "retryAfter": 0, "state": {"done": done}} for done in (1, 1, 2)))
    rests, kept = [], {}
    for _turn in range(3):
        asking = _quotes(kept)
        _ask(asking, shop)
        rests.append(asking.rest())
        kept = _sent_back(rests[-1]["records"])
    first, second, third = (one["progress"] for one in rests)
    assert first == second != third


@pytest.mark.parametrize("kept", [3, [], {"x": 1}, {"x": {"status": "pending"}}])
def test_what_is_handed_back_is_not_taken_for_more_than_it_is(kept):
    shop = _Supplier("shop", {"price": 1.0})
    assert _ask(_quotes(kept), shop)[0]["answer"] == {"price": 1.0}
    name = quote_requests.request_id(_Context(), shop, _request())
    for damaged in (3, {"status": "completed"}, {"status": "pending", "retryAfter": "noon"}, {"status": "?"}):
        shop.answers.append({"price": 2.0})
        assert _ask(_quotes({name: damaged}), shop)[0]["answer"] == {"price": 2.0}


# --- what a request is called ---


def _id(supplier=None, address=None, **request):
    supplier = supplier or _Supplier("shop", speed="standard", apiKey="one")
    return quote_requests.request_id(_Context(**(address or {})), supplier, _request(**request))


def test_the_same_thing_for_the_same_place_is_the_same_request():
    assert _id() == _id() and len(_id()) == 16
    different = [
        _id(count=2),
        _id(name="b"),
        _id(binary=b"ISO-10303-21; solid"),
        _id(address={"city": "Springfield"}),
        _id(supplier=_Supplier("other", speed="standard")),
        _id(supplier=_Supplier("shop", speed="overnight")),
    ]
    assert len({_id(), *different}) == 7
    # Whose key it is asked with is not in it, not even to tell it apart by.
    assert _id(supplier=_Supplier("shop", speed="standard", apiKey="another")) == _id()


def test_a_model_written_again_is_the_same_model():
    def step(at, what="#1 = CARTESIAN_POINT"):
        return ("ISO-10303-21;\nHEADER;\nFILE_NAME('Shape','%s',('Author'),(\n 'x'),'y');\n%s;" % (at, what)).encode()

    assert _id(binary=step("2026-12-30T10:00:00")) == _id(binary=step("2026-12-31T11:00:00"))
    assert _id(binary=step("2026-12-30T10:00:00")) != _id(binary=step("2026-12-30T10:00:00", "#1 = DIRECTION"))
