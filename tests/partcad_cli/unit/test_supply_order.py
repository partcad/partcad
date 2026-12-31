#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for `pc supply order`: nothing is ordered before the person ordering has seen the total and agreed.

Against the example store, 'examples/provider_store', whose 'order' takes
nothing off its shelf. Every request the provider is handed is recorded, which
is how a test tells "asked what it comes to" from "ordered".
"""

import asyncio
import json
import re

import pytest

import partcad as pc
from partcad.plugin_factory_provider_store import PluginFactoryProviderStore
from partcad.plugin_request_provider_order import ProviderRequestOrder
from partcad_cli.click.command import cli
from partcad_cli.click.commands.supply import order as order_command

PROVIDER = "myGarage"
NUT = "gobilda:2811-0004-0007:1"  # the id the store's quote answers for one pack of nuts


@pytest.fixture
def asked(monkeypatch):
    """What the provider is handed, request by request, but for whether it can say to ask again later."""
    requests = []
    compose = ProviderRequestOrder.compose

    def recording(self):
        composed = compose(self)
        requests.append({key: value for key, value in composed.items() if key != "nonBlocking"})
        return composed

    monkeypatch.setattr(ProviderRequestOrder, "compose", recording)
    return requests


def _order(click_runner, *args, input=None):
    return click_runner.invoke(
        cli,
        ["--no-ansi", "--path", "examples/provider_store", "supply", "order", "--provider", PROVIDER, *args],
        input=input,
    )


def _said(result):
    """What the command printed, with the frame an error is drawn in taken away and its lines joined."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    return " ".join(re.sub(r"[\u2500-\u257f]", " ", text).split())


def _json(result):
    text = result.stdout
    return json.loads(text[text.index("{") : text.rindex("}") + 1])


def test_a_dry_run_says_what_it_comes_to_and_orders_nothing(click_runner, asked):
    result = _order(click_runner, "--dry-run", "--json", NUT)
    assert result.exit_code == 0, result.output
    answer = _json(result)
    assert answer["dryRun"] is True and answer["total"] == 0.01 and answer["currency"] == "USD"
    assert asked == [{"cartId": NUT, "dryRun": True}]


def test_yes_orders_for_no_more_than_the_total_it_was_told(click_runner, asked):
    result = _order(click_runner, "--yes", "--json", NUT)
    assert result.exit_code == 0, result.output
    answer = _json(result)
    assert answer["orderId"].startswith("garage-") and answer["total"] == 0.01
    assert asked == [
        {"cartId": NUT, "dryRun": True},
        {"cartId": NUT, "dryRun": False, "maxTotal": 0.01, "currency": "USD"},
    ]


def test_with_nobody_to_ask_nothing_is_ordered(click_runner, asked):
    result = _order(click_runner, NUT)
    assert result.exit_code != 0
    assert "nothing was ordered: there is nobody here to ask whether to pay $0.01" in _said(result)
    assert asked == [{"cartId": NUT, "dryRun": True}]


def test_a_person_who_says_no_orders_nothing(click_runner, asked, monkeypatch):
    monkeypatch.setattr(order_command, "_interactive", lambda: True)
    result = _order(click_runner, NUT, input="n\n")
    assert result.exit_code == 0, result.output
    assert "Order it, for $0.01?" in result.output
    assert asked == [{"cartId": NUT, "dryRun": True}]


def test_a_person_who_says_yes_orders_it(click_runner, asked, monkeypatch):
    monkeypatch.setattr(order_command, "_interactive", lambda: True)
    result = _order(click_runner, NUT, input="y\n")
    assert result.exit_code == 0, result.output
    assert asked == [
        {"cartId": NUT, "dryRun": True},
        {"cartId": NUT, "dryRun": False, "maxTotal": 0.01, "currency": "USD"},
    ]


def test_a_provider_that_cannot_say_what_it_comes_to_is_not_asked_to_order(click_runner, asked):
    result = _order(click_runner, "--yes", "gobilda:2811-0004-0007:900")
    assert result.exit_code != 0
    assert "did not say what the order comes to" in _said(result)
    assert asked == [{"cartId": "gobilda:2811-0004-0007:900", "dryRun": True}]


def test_a_provider_that_is_not_there_is_reported(click_runner, asked):
    result = click_runner.invoke(
        cli, ["--no-ansi", "--path", "examples/provider_store", "supply", "order", "--provider", "nobody", NUT]
    )
    assert result.exit_code != 0
    assert asked == []


def test_an_order_request_is_a_dry_run_or_has_a_total_agreed_to_in_a_currency():
    with pytest.raises(ValueError, match="maxTotal"):
        ProviderRequestOrder("cart")
    with pytest.raises(ValueError, match="cartId"):
        ProviderRequestOrder("", dry_run=True)
    with pytest.raises(ValueError, match="currency"):
        ProviderRequestOrder("cart", max_total=12.5)
    assert ProviderRequestOrder("cart", max_total=12.5, currency="eur").compose() == {
        "cartId": "cart",
        "dryRun": False,
        "maxTotal": 12.5,
        "currency": "EUR",
    }


#
# What the provider answers is held to what was agreed
#


@pytest.fixture
def answers(monkeypatch):
    """Make the store answer the dry run and then the order with what a test says, ordering nothing itself.

    An exception for an answer is raised, as a provider whose call fails does.

    'query_script', which 'query_order' looks up as it is called: a store an
    earlier test in this worker made keeps the 'query_order' it was made with.
    """
    said = {}
    original = PluginFactoryProviderStore.query_script

    async def query_script(self, plugin, api, request):
        if api != "order":
            return await original(self, plugin, api, request)
        answer = said["dry run" if request.get("dryRun") else "order"]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(PluginFactoryProviderStore, "query_script", query_script)
    return said


@pytest.mark.parametrize("total", [float("nan"), float("inf"), -1.0])
def test_a_total_that_is_no_sum_of_money_is_not_agreed_to(click_runner, answers, total):
    answers["dry run"] = {"dryRun": True, "total": total, "currency": "USD"}
    result = _order(click_runner, "--yes", NUT)
    assert result.exit_code != 0
    assert "which is not a sum anybody can agree to pay: nothing was ordered" in _said(result)


def test_a_failed_order_may_have_been_ordered(click_runner, answers):
    answers["dry run"] = {"dryRun": True, "total": 0.01, "currency": "USD"}
    answers["order"] = None
    result = _order(click_runner, "--yes", NUT)
    assert result.exit_code != 0
    said = _said(result)
    assert "did not answer the order" in said
    assert "it may have been ordered all the same: check with" in said and "before ordering again" in said
    assert "nothing was ordered" not in said


def test_an_order_that_raises_may_have_been_ordered(click_runner, answers):
    """The call may have failed after the order was taken - on the way back, say."""
    answers["dry run"] = {"dryRun": True, "total": 0.01, "currency": "USD"}
    answers["order"] = RuntimeError("the connection was reset")
    result = _order(click_runner, "--yes", NUT)
    assert result.exit_code != 0
    said = _said(result)
    assert "did not answer the order (the connection was reset)" in said
    assert "it may have been ordered all the same: check with" in said and "before ordering again" in said
    assert "Traceback" not in result.output


def test_a_store_whose_order_answers_nothing_may_have_ordered(click_runner, tmp_path, caplog):
    """A script that ends with no answer at all, rather than one PartCAD reads as an error and stops at."""
    (tmp_path / "partcad.yaml").write_text("providers:\n  mute:\n    type: store\n")
    (tmp_path / "mute.py").write_text(
        "# Says what an order comes to, and answers nothing once asked to place it.\n"
        "if 'request' not in globals():\n"
        "    request = {'api': 'caps'}\n"
        "if __name__ == 'caps':\n"
        "    output = {}\n"
        "elif __name__ == 'order':\n"
        "    if request.get('dryRun'):\n"
        "        output = {'dryRun': True, 'total': 0.01, 'currency': 'USD'}\n"
        "    else:\n"
        "        output = None\n"
        "else:\n"
        "    raise Exception('Unknown API: %s' % __name__)\n"
    )
    result = click_runner.invoke(
        cli, ["--no-ansi", "--path", str(tmp_path), "supply", "order", "--provider", "mute", "--yes", "cart-1"]
    )
    assert result.exit_code != 0
    said = _said(result)
    assert "did not answer the order" in said
    assert "it may have been ordered all the same: check with" in said and "before ordering again" in said
    # What 'as reported above' points to.
    assert "mute: answered nothing to 'order'" in caplog.text


def test_a_muted_store_whose_order_answers_nothing_says_why(click_runner, tmp_path, caplog):
    """A provider configured 'mute' logs nothing, so the failure itself says what went wrong."""
    (tmp_path / "partcad.yaml").write_text("providers:\n  quiet:\n    type: store\n    mute: true\n")
    (tmp_path / "quiet.py").write_text(
        "if 'request' not in globals():\n"
        "    request = {'api': 'caps'}\n"
        "if __name__ == 'caps':\n"
        "    output = {}\n"
        "elif __name__ == 'order':\n"
        "    if request.get('dryRun'):\n"
        "        output = {'dryRun': True, 'total': 0.01, 'currency': 'USD'}\n"
        "    else:\n"
        "        output = None\n"
        "else:\n"
        "    raise Exception('Unknown API: %s' % __name__)\n"
    )
    result = click_runner.invoke(
        cli, ["--no-ansi", "--path", str(tmp_path), "supply", "order", "--provider", "quiet", "--yes", "cart-1"]
    )
    assert result.exit_code != 0
    said = _said(result)
    assert "did not answer the order (//:quiet: answered nothing to 'order'): it may have been ordered" in said
    assert "as reported above" not in said
    # Muted: kept, not logged.
    assert "answered nothing to 'order'" not in caplog.text


@pytest.mark.parametrize(
    "answer, says",
    [
        ({}, "without saying it took it (no 'orderId'), so it may or may not have"),
        (
            {"orderId": "o-1", "currency": "USD"},
            "did not say what the order comes to ('total'): it may have been ordered all the same",
        ),
        # Not filled in from the store's configuration, which says what it
        # quotes in and not what it took this order in.
        ({"orderId": "o-1", "total": 0.01}, "says it ordered o-1 without saying what currency it was taken in"),
        (
            {"orderId": "o-1", "total": 0.01, "currency": "dollars"},
            "says it ordered o-1 without saying what currency it was taken in",
        ),
        ({"orderId": "o-1", "total": 0.02, "currency": "USD"}, "for $0.02, more than the $0.01 agreed to"),
        ({"orderId": "o-1", "total": 0.01, "currency": "EUR"}, "in EUR, not the USD the total was agreed in"),
    ],
)
def test_an_order_answer_that_does_not_hold_up_is_not_reported_as_ordered(click_runner, answers, answer, says):
    answers["dry run"] = {"dryRun": True, "total": 0.01, "currency": "USD"}
    answers["order"] = answer
    for args in (["--yes"], ["--yes", "--json"]):
        result = _order(click_runner, *args, NUT)
        assert result.exit_code != 0
        said = _said(result)
        assert says in said and "before ordering again" in said
        assert "ordered as" not in said


def test_the_store_orders_nothing_in_another_currency_or_beyond_its_shelf():
    ctx = pc.Context("examples/provider_store")
    store = ctx.get_provider(PROVIDER)
    assert asyncio.run(store.query_order(ProviderRequestOrder(NUT, max_total=1.0, currency="EUR"))) is None
    # One nut on the shelf, asked for on two lines.
    twice = "%s;%s" % (NUT, NUT)
    assert asyncio.run(store.query_order(ProviderRequestOrder(twice, dry_run=True))) is None
    assert asyncio.run(store.query_order(ProviderRequestOrder(NUT, max_total=1.0, currency="USD")))["orderId"]


def test_a_store_configured_in_lower_case_orders_in_the_currency_it_answered():
    """It answers 'USD' for 'currency: usd', and is held to what 'pc supply order' spells back."""
    ctx = pc.Context("examples/provider_store")
    store = ctx.get_provider(PROVIDER, {"currency": "usd"})
    priced = asyncio.run(store.query_order(ProviderRequestOrder(NUT, dry_run=True)))
    assert priced["currency"] == "USD"
    assert asyncio.run(store.query_order(ProviderRequestOrder(NUT, max_total=1.0, currency="USD")))["orderId"]
