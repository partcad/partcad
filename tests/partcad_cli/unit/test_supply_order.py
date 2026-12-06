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

import json
import re

import pytest

from partcad.plugin_request_provider_order import ProviderRequestOrder
from partcad_cli.click.command import cli
from partcad_cli.click.commands.supply import order as order_command

PROVIDER = "myGarage"
NUT = "gobilda:2811-0004-0007:1"  # the id the store's quote answers for one pack of nuts


@pytest.fixture
def asked(monkeypatch):
    """What the provider is handed, request by request."""
    requests = []
    compose = ProviderRequestOrder.compose

    def recording(self):
        composed = compose(self)
        requests.append(dict(composed))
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
    assert asked == [{"cartId": NUT, "dryRun": True}, {"cartId": NUT, "dryRun": False, "maxTotal": 0.01}]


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
    assert asked == [{"cartId": NUT, "dryRun": True}, {"cartId": NUT, "dryRun": False, "maxTotal": 0.01}]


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


def test_an_order_request_is_a_dry_run_or_has_a_total_agreed_to():
    with pytest.raises(ValueError, match="maxTotal"):
        ProviderRequestOrder("cart")
    with pytest.raises(ValueError, match="cartId"):
        ProviderRequestOrder("", dry_run=True)
    assert ProviderRequestOrder("cart", max_total=12.5).compose() == {
        "cartId": "cart",
        "dryRun": False,
        "maxTotal": 12.5,
    }
