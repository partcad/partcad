#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'pc supply open': what the daemon is asked, what is opened on this machine, and what is said of it.

The daemon is a recorder and the browser a stand-in, but for the last test,
which asks the example store through a real daemon. What the daemon does is
tested in 'tests/partcad_service_json_rpc/test_supply_commands.py', and how a
browser is started in 'tests/partcad_client/test_browser.py'.
"""

import json
import logging

import click
import pytest
from click.testing import CliRunner

from partcad_cli.click.command import cli
from partcad_cli.click.commands.supply import open as supply_open
from partcad_client import browser as pc_browser

URL = "https://shop.example.com/12"
DONE = {"provider": "//p:shop", "vendor": "acme", "sku": "12", "status": "done", "url": URL, "message": "20 left"}


@pytest.fixture
def machine(monkeypatch):
    class Machine:
        answer = DONE
        browser = pc_browser.Browser("firefox", ["/bin/firefox"])
        refuses = None
        log = None

        def __init__(self):
            self.asked, self.opened, self.named = [], [], []

        def run(self, cli_ctx, method, params, needs_context=False, on_event=None):
            self.asked.append((method, params, needs_context))
            if self.log:
                on_event("log", {"levelno": logging.INFO, "message": "asking"})
                on_event("log", {"levelno": logging.ERROR, "message": self.log})
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

        def choose(self, name=None):
            self.named.append(name)
            return self.browser

        def open_page(self, url, browser):
            self.opened.append((url, browser))
            if self.refuses:
                raise self.refuses
            return pc_browser.Opened(browser or pc_browser.Browser("the default browser", []))

        def pc(self, *args):
            result = CliRunner().invoke(cli, ["--no-ansi", "supply", "open", "--provider", "shop", *args])
            return result.exit_code, " ".join(result.output.split())

        def json(self, *args):
            result = CliRunner().invoke(cli, ["--no-ansi", "supply", "open", "--provider", "shop", "--json", *args])
            report = json.loads(result.stdout)
            assert (result.exit_code == 0) == report["ok"], result.output
            return report

    machine = Machine()
    monkeypatch.delenv("PC_LOGIN_BROWSER", raising=False)
    monkeypatch.setattr(supply_open, "run", machine.run)
    monkeypatch.setattr(pc_browser, "choose", machine.choose)
    monkeypatch.setattr(pc_browser, "open_page", machine.open_page)
    return machine


def test_the_page_opens_in_the_browser_a_login_uses(machine):
    assert machine.pc("bolt") == (0, "Opened %s in Firefox 20 left" % URL)
    assert machine.asked == [("supply.inventory", {"provider": "shop", "object": "bolt"}, True)]
    assert machine.opened == [(URL, machine.browser)] and machine.named == [None]

    machine.pc("--vendor", "acme", "--sku", "12", "--browser", "edge")
    assert machine.asked[-1][1] == {"provider": "shop", "vendor": "acme", "sku": "12"}
    assert machine.named[-1] == "edge"
    machine.pc()
    assert machine.asked[-1][1] == {"provider": "shop"}


def test_json_says_what_was_opened(machine):
    assert machine.json("bolt") == {
        "ok": True,
        "provider": "//p:shop",
        "vendor": "acme",
        "sku": "12",
        "url": URL,
        "message": "20 left",
        "opened": True,
        "browser": "Firefox",
    }


def test_with_no_browser_the_address_is_printed_and_nothing_opened(machine):
    assert machine.pc("--no-browser") == (0, "%s 20 left" % URL)
    assert machine.json("--no-browser")["opened"] is False
    assert machine.opened == []


def test_an_inventory_that_is_no_page_is_told(machine):
    machine.answer = {**DONE, "url": None, "message": "drawer 5"}
    assert machine.pc() == (0, "drawer 5")
    assert machine.opened == []


def test_a_supplier_that_wants_a_login_says_how(machine):
    machine.answer = {"provider": "//p:shop", "status": "login", "message": "no key"}
    code, said = machine.pc()
    assert code == 1 and "no key" in said and "pc login //p:shop" in said
    machine.answer["message"] = "no key: run 'pc login //p:shop'"
    report = machine.json()
    assert report["login"] is True and report["error"] == machine.answer["message"]


def test_a_supplier_with_none_and_one_that_failed(machine):
    machine.answer = {"provider": "//p:shop", "status": "unsupported", "message": "it has none"}
    assert machine.json() == {"ok": False, "provider": "//p:shop", "error": "it has none", "unsupported": True}
    machine.answer, machine.log = {"provider": "//p:shop", "status": "failed", "message": "it failed"}, "it is down"
    assert machine.json() == {"ok": False, "provider": "//p:shop", "error": "it failed", "log": ["it is down"]}
    code, said = machine.pc()
    assert code == 1 and "it failed" in said
    machine.answer, machine.log = click.UsageError("Provider shop not found"), None
    assert machine.json() == {"ok": False, "provider": "shop", "error": "Provider shop not found"}


def test_a_page_that_could_not_be_opened_here_is_still_named(machine):
    machine.browser, machine.refuses = None, OSError("there is no display here")
    code, said = machine.pc()
    assert code == 1 and "there is no display here" in said and URL in said
    assert machine.json()["url"] == URL
    # What is not a page is not handed on to be opened by other means.
    machine.refuses = ValueError("not a web page")
    assert machine.json()["url"] is None
    # A browser that was asked for by name is not replaced by another.
    machine.opened.clear()
    assert "no browser 'lynx'" in machine.json("--browser", "lynx")["error"]
    assert machine.opened == []


@pytest.mark.parametrize("args", [("--vendor", "acme"), ("--sku", "12"), ("bolt", "--vendor", "acme", "--sku", "12")])
def test_an_item_is_named_whole_and_once(machine, args):
    code, _ = machine.pc(*args)
    assert code == 2 and machine.asked == []


def test_the_example_store_opens_on_the_line_of_the_item(click_runner):
    """Through a real daemon, and the store's own 'open'."""
    result = click_runner.invoke(
        cli,
        ["--no-ansi", "--path", "examples/provider_store", "supply", "open", "--provider", "myGarage"]
        + ["--no-browser", "--json", "screw_m8_35mm"],
    )
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout.strip().splitlines()[-1])
    assert report["provider"] == "//pub/examples/partcad/provider_store:myGarage"
    assert report["url"].endswith("/examples/provider_store/stock.csv#L8")
    assert report["message"] == "iso ISO 4014 M8x35: 100 on the shelf"
