#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc supply quote` and `pc supply order` of a supplier that gives so much at a time: kept, gone on with, waited for.

Against the shop of 'tests/partcad/unit/data/rationed', which prices and takes two parts of
the three each time it is asked.
"""

import json
import shutil

import pytest

from partcad_cli.click.command import cli
from partcad_utils import ask_again, quotes, shops
from partcad_utils.user_config import user_config

LINES = "BOLT=2 KNOB=1 PLATE=1"


@pytest.fixture
def shop(tmp_path, monkeypatch):
    """The package, and a shop with nothing in it, waited for without the little more that is waited for real."""
    monkeypatch.setattr(ask_again, "JITTER", (0.0, 0.0))
    monkeypatch.setattr(shops, "shops_root", lambda *args, **kwargs: str(tmp_path / "shops"))
    monkeypatch.setattr(user_config, "shop", shops.DEFAULT_SHOP)
    shutil.copytree("tests/partcad/unit/data/rationed", tmp_path / "rationed")
    return tmp_path / "rationed"


def _said(result):
    """What a command said, on one line: an error is wrapped in a box, wherever the paths in it leave room to."""
    return " ".join(result.output.replace("│", " ").split())


def _supply(click_runner, shop, *args):
    return click_runner.invoke(cli, ["--no-ansi", "--path", str(shop), "supply", *args])


def _asked(shop, api):
    lines = (shop / "asked.jsonl").read_text().splitlines()
    return [one for one in map(json.loads, lines) if one["api"] == api]


def _json(result):
    return json.loads(result.stdout[result.stdout.index("{") : result.stdout.rindex("}") + 1])


def test_a_quote_is_not_waited_for_and_the_same_command_goes_on_with_it(click_runner, shop):
    result = _supply(click_runner, shop, "quote", "//:kit")
    # It is no failure that a supplier takes its time.
    assert result.exit_code == 0, result.output
    (kept,) = quotes.load_quotes()
    assert (kept["provider"], kept["status"], kept["message"]) == ("//:shop", "pending", "2 of 3 are priced")
    assert kept["workspace"] == str(shop) and kept["objects"] == ["//:kit"] and kept["state"]
    assert "1 of 1 quotes is still to come" in result.output
    assert "pc supply quote --request-id %s" % kept["id"] in result.output

    result = _supply(click_runner, shop, "quote", "--json", "//:kit")
    assert result.exit_code == 0, result.output
    quote = _json(result)["//:shop"]
    assert (quote["requestId"], quote["status"], quote["result"]["price"]) == (kept["id"], "completed", 18.0)
    # What the script goes on from can be as good as a key: it is in the shop, and in nothing that is shown.
    assert "state" not in quote and "nonBlocking" not in quote
    (done,) = quotes.load_quotes()
    assert (done["id"], done["status"], done["state"], done["asked"]) == (kept["id"], "completed", None, kept["asked"])

    # It has been quoted, and is not asked for again but when it is to be.
    assert _json(_supply(click_runner, shop, "quote", "--json", "//:kit"))["//:shop"]["result"]["price"] == 18.0
    asked = _asked(shop, "quote")
    # One request for all of it, and one more for the part there was no price left for.
    assert [(len(one["parts"]), len(one["knew"])) for one in asked] == [(3, 0), (3, 2)]
    result = _supply(click_runner, shop, "quote", "--refresh", "//:kit")
    assert result.exit_code == 0 and len(_asked(shop, "quote")) == 3
    assert quotes.load_quotes()[0]["status"] == "pending"


def test_a_quote_is_gone_on_with_by_its_id_from_anywhere(click_runner, shop, tmp_path, monkeypatch):
    _supply(click_runner, shop, "quote", "//:kit")
    (kept,) = quotes.load_quotes()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    result = click_runner.invoke(cli, ["--no-ansi", "supply", "quote", "--request-id", kept["id"][:6]])
    assert result.exit_code == 0, result.output
    (done,) = quotes.load_quotes()
    assert (done["id"], done["status"], done["answer"]["price"]) == (kept["id"], "completed", 18.0)
    assert done["workspace"] == str(shop) and done["objects"] == ["//:kit"]
    assert [one["knew"] for one in _asked(shop, "quote")][0] == []

    # Nor in a package it is not of, where the same names are something else.
    (elsewhere / "partcad.yaml").write_text((shop / "partcad.yaml").read_text())
    result = _supply(click_runner, elsewhere, "quote", "--request-id", kept["id"])
    assert result.exit_code != 0 and "can be asked for again only there" in _said(result)
    assert not (elsewhere / "asked.jsonl").exists() and quotes.load_quotes() == [done]

    result = click_runner.invoke(cli, ["--no-ansi", "supply", "quote", "--request-id", "ffff"])
    assert result.exit_code != 0 and "There is no quote 'ffff'" in _said(result)


def test_a_quote_whose_part_has_changed_is_asked_for_as_what_it_is_now(click_runner, shop):
    _supply(click_runner, shop, "quote", "//:kit")
    (kept,) = quotes.load_quotes()
    package = shop / "partcad.yaml"
    package.write_text(package.read_text().replace("default: 2\n", "default: 3\n"))
    result = _supply(click_runner, shop, "quote", "--request-id", kept["id"])
    assert result.exit_code == 0, result.output
    (now,) = quotes.load_quotes()
    assert now["id"] != kept["id"] and "so it was asked for anew, as %s" % now["id"] in result.output


def test_a_quote_is_waited_for_when_it_is_to_be(click_runner, shop):
    result = _supply(click_runner, shop, "quote", "--wait", "--json", "//:kit")
    assert result.exit_code == 0, result.output
    quote = _json(result)["//:shop"]
    assert quote["result"]["cartId"] == LINES and quote["result"]["price"] == 18.0
    assert [len(one["knew"]) for one in _asked(shop, "quote")] == [0, 2]


def test_what_there_was_when_a_wait_was_interrupted_is_kept(click_runner, shop, monkeypatch):
    def interrupted(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(ask_again, "pause", interrupted)
    assert _supply(click_runner, shop, "quote", "--wait", "//:kit").exit_code != 0
    assert [quote["status"] for quote in quotes.load_quotes()] == ["pending"]


@pytest.mark.parametrize("wait", [[], ["--wait"]])
def test_a_quote_that_failed_is_kept_as_one_that_did(click_runner, shop, wait):
    script = shop / "shop.py"
    script.write_text(script.read_text().replace('if not request.get("nonBlocking"):', "if True:"))
    result = _supply(click_runner, shop, "quote", *wait, "//:kit")
    assert result.exit_code != 0
    assert result.output.count("only 2 can be priced at a time") >= 1
    (kept,) = quotes.load_quotes()
    assert (kept["status"], kept["error"]) == ("failed", "only 2 can be priced at a time")
    assert len(_asked(shop, "quote")) == 1


def test_the_quotes_of_a_shop_are_listed_and_forgotten(click_runner, shop):
    assert click_runner.invoke(cli, ["manuf", "shops", "add", "lab"]).exit_code == 0
    _supply(click_runner, shop, "quote", "--shop", "lab", "//:kit")
    assert quotes.load_quotes() == []
    (kept,) = quotes.load_quotes("lab")
    asked = len(_asked(shop, "quote"))

    listed = _supply(click_runner, shop, "quote", "--shop", "lab", "--list")
    assert listed.exit_code == 0 and kept["id"] in listed.output and "2 of 3 are priced" in listed.output
    (shown,) = _json(_supply(click_runner, shop, "quote", "--shop", "lab", "--list", "--json"))["quotes"]
    assert shown["id"] == kept["id"] and "state" not in shown
    assert "1 quote" in click_runner.invoke(cli, ["manuf", "shops", "list"]).output

    assert _supply(click_runner, shop, "quote", "--shop", "lab", "--forget", kept["id"]).exit_code == 0
    assert quotes.load_quotes("lab") == [] and len(_asked(shop, "quote")) == asked
    assert "There are no quotes" in _supply(click_runner, shop, "quote", "--list").output
    assert _supply(click_runner, shop, "quote", "--list", "//:kit").exit_code == 2


def test_an_order_is_waited_for_when_it_is_to_be(click_runner, shop):
    result = _supply(click_runner, shop, "order", "--provider", "//:shop", "--yes", "--wait", "--json", LINES)
    assert result.exit_code == 0, result.output
    answer = _json(result)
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
    result = _supply(click_runner, shop, "order", "--provider", "//:shop", "--yes", "--wait", LINES)
    assert result.exit_code != 0
    assert "it may have been ordered all the same: check with //:shop" in _said(result)
    assert len(_asked(shop, "order")) == 2


def test_an_order_is_not_waited_for_unless_it_is_to_be(click_runner, shop):
    result = _supply(click_runner, shop, "order", "--provider", "//:shop", "--yes", LINES)
    assert result.exit_code != 0
    assert "only 2 can be ordered at a time" in _said(result)
