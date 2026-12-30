#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc supply quote` and `pc supply order` of a supplier that gives so much at a time: waited for, and told to go on.

Against the shop of 'tests/partcad/unit/data/rationed', which prices and takes two parts of
the three each time it is asked.
"""

import json
import shutil

import pytest

from partcad_cli.click.command import cli
from partcad_utils import ask_again

LINES = "BOLT=2 KNOB=1 PLATE=1"


@pytest.fixture
def shop(tmp_path, monkeypatch):
    """The package, waited for without the little more that is waited for real."""
    monkeypatch.setattr(ask_again, "JITTER", (0.0, 0.0))
    shutil.copytree("tests/partcad/unit/data/rationed", tmp_path / "rationed")
    return tmp_path / "rationed"


def _supply(click_runner, shop, *args):
    return click_runner.invoke(cli, ["--no-ansi", "--path", str(shop), "supply", *args])


def _asked(shop, api):
    lines = (shop / "asked.jsonl").read_text().splitlines()
    return [one for one in map(json.loads, lines) if one["api"] == api]


def test_a_quote_is_waited_for(click_runner, shop):
    result = _supply(click_runner, shop, "quote", "--json", "//:kit")
    assert result.exit_code == 0, result.output
    quotes = json.loads(result.stdout[result.stdout.index("{") :])
    assert quotes["//:shop"]["result"]["cartId"] == LINES and quotes["//:shop"]["result"]["price"] == 18.0
    assert "resume" not in quotes["//:shop"] and "canWait" not in quotes["//:shop"]
    asked = _asked(shop, "quote")
    # One request for all of it, and one more for the part there was no price left for.
    assert [len(one["parts"]) for one in asked] == [3, 3]
    assert [len(one["knew"]) for one in asked] == [0, 2]


def test_a_quote_is_not_waited_for_when_it_is_not_to_be(click_runner, shop):
    result = _supply(click_runner, shop, "quote", "--no-wait", "//:kit")
    assert result.exit_code != 0
    assert "only 2 can be priced at a time" in result.output
    assert [one["canWait"] for one in _asked(shop, "quote")] == [False]


def test_an_order_is_waited_for(click_runner, shop):
    result = _supply(click_runner, shop, "order", "--provider", "//:shop", "--yes", "--json", LINES)
    assert result.exit_code == 0, result.output
    answer = json.loads(result.stdout[result.stdout.index("{") : result.stdout.rindex("}") + 1])
    assert answer["orderId"] == "order-bolt, order-knob, order-plate"
    asked = _asked(shop, "order")
    assert [(one["dryRun"], one["knew"]) for one in asked] == [
        (True, []),
        (False, []),
        (False, ["BOLT=2", "KNOB=1"]),
    ]


def test_an_order_that_is_not_waited_for_may_have_been_placed(click_runner, shop, monkeypatch):
    """Ctrl-C while it waits: what was ordered by then stands, so nobody is told that nothing was."""

    def interrupted(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(ask_again, "pause", interrupted)
    result = _supply(click_runner, shop, "order", "--provider", "//:shop", "--yes", LINES)
    assert result.exit_code != 0
    assert "it may have been ordered all the same: check with //:shop" in result.output
    assert len(_asked(shop, "order")) == 2


def test_an_order_is_not_waited_for_when_it_is_not_to_be(click_runner, shop):
    result = _supply(click_runner, shop, "order", "--provider", "//:shop", "--yes", "--no-wait", LINES)
    assert result.exit_code != 0
    assert "only 2 can be ordered at a time" in result.output
