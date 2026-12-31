#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for `pc supply find` and `pc supply quote`, through the daemon.

Both are daemon commands ('supply.find', 'supply.quote.cart'): a provider is a
plugin, and its code runs in a sandbox or a container the daemon owns. What the
daemon does with a request is tested in-process in
'tests/partcad_service_json_rpc/test_supply_commands.py'; this is the command
line end of it, against a real daemon and a real store plugin.

The answer of 'find' is keyed by '<name>#<count>', the same with and without
'--provider', because the count is what a supplier is asked whether it can
supply.
"""

import json

import pytest

from partcad_cli.click.command import cli
from partcad_utils import shops

PART = "//pub/examples/partcad/provider_store:screw_m8_35mm#3"
PROVIDER = "//pub/examples/partcad/provider_store:myGarage"


@pytest.fixture(autouse=True)
def a_shop_of_its_own(monkeypatch, tmp_path):
    """A quote is kept in the shop, and the user's is not a test's to write."""
    monkeypatch.setattr(shops, "shops_root", lambda *args, **kwargs: str(tmp_path / "shops"))


def _supply(click_runner, command, *args):
    return click_runner.invoke(
        cli,
        ["--no-ansi", "--path", "examples/provider_store", "supply", command, "--json", *args, PART],
    )


def test_find_without_provider_lists_suppliers_by_spec(click_runner):
    result = _supply(click_runner, "find")
    assert result.exit_code == 0, result.output
    suppliers = json.loads(result.stdout.strip().splitlines()[-1])
    assert suppliers == {PART: [PROVIDER]}


def test_find_list_names_who_would_be_asked(click_runner):
    """In the shape 'find' answers in, for more than the store has: nobody was asked whether it has them."""
    many = PART.replace("#3", "#1000000")
    result = click_runner.invoke(
        cli, ["--no-ansi", "--path", "examples/provider_store", "supply", "find", "--list", "--json", many]
    )
    assert result.exit_code == 0, result.output
    suppliers = json.loads(result.stdout.strip().splitlines()[-1])
    assert suppliers == {many: [PROVIDER]}


def test_quote_prints_one_quote_per_supplier(click_runner):
    """The JSON '--json' has always printed: the quotes by supplier, the model a manufacturer was sent left out."""
    result = _supply(click_runner, "quote")
    assert result.exit_code == 0, result.output
    quotes = json.loads(result.stdout[result.stdout.index("{") :])
    assert list(quotes) == [PROVIDER]
    assert "binary" not in json.dumps(quotes)
