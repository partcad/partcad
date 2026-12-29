#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""``pc supply open``: open a supplier's inventory, or an item of it, in the browser 'pc login' signs in with.

Two halves, as 'pc login' has. **Where the inventory is, is the supplier's to
say**, and a supplier is a plugin, so it is asked on the daemon, like every
other thing a supplier is asked: 'supply.inventory' answers with an address and
opens nothing. **Opening it is this machine's**, from this process: a daemon can
be remote, where the page would come up on somebody else's screen, signed in as
nobody. There is no method that opens a page, and none may be added (see
"Command boundary" in src/partcad_cli/AGENTS.md).

The browser is 'pc login''s, on the profile it signs in with
('partcad_client.browser.open_page'), so a supplier that was logged in to is
shown as the user sees it. It stays open when this is over.
"""

import json
import logging
from typing import Any

import rich_click as click

from ...cli_context import CliContext
from ...service import run


@click.command(
    help=(
        "Open a supplier's inventory in the browser 'pc login' signs in with. With OBJECT, a part or an assembly, "
        "or with --vendor and --sku, it is opened on that item"
    )
)
@click.option(
    "--provider",
    "-p",
    help="The supplier whose inventory to open, as 'pc supply find' names it",
    type=str,
    required=True,
    show_envvar=True,
)
@click.option("--vendor", help="The vendor of the item, with --sku, in place of an object", type=str, show_envvar=True)
@click.option("--sku", help="The vendor's SKU of the item, with --vendor", type=str, show_envvar=True)
@click.option(
    "--browser",
    "browser_name",
    type=str,
    envvar="PC_LOGIN_BROWSER",
    help="The browser to open it in: a path, a command, or chrome, edge, brave, chromium or firefox. "
    "Defaults to the one 'pc login' uses",
    show_envvar=True,
)
@click.option(
    "--no-browser",
    "no_browser",
    help="Only print the address, and open nothing",
    is_flag=True,
    show_envvar=True,
)
@click.option(
    "--json",
    "-j",
    "api",
    help="Produce JSON output: what was opened, or why nothing was",
    is_flag=True,
    show_envvar=True,
)
@click.argument("object", metavar="[OBJECT]", type=str, required=False)
@click.pass_context
def cli(
    click_ctx: click.Context,
    provider: str,
    vendor: str,
    sku: str,
    browser_name: str,
    no_browser: bool,
    api: bool,
    object: str,
) -> None:
    if object and (vendor or sku):
        raise click.UsageError("Name the item as an object, or by --vendor and --sku, not both")
    if bool(vendor) != bool(sku):
        raise click.UsageError("An item is named by its vendor and its SKU: pass both --vendor and --sku")

    cli_ctx: CliContext = click_ctx.obj
    request: dict[str, Any] = {"provider": provider}
    if object:
        request["object"] = object
    if vendor:
        request.update(vendor=vendor, sku=sku)

    # What a supplier that failed says is logged, as anything a plugin says is:
    # on the screen of a person, and nowhere for whoever reads the JSON alone.
    said = []

    def listen(method, params):
        if method == "log" and (params or {}).get("levelno", 0) >= logging.ERROR and params.get("message"):
            said.append(str(params["message"]))

    report: dict[str, Any] = {"ok": False, "provider": provider}
    try:
        answer = run(cli_ctx, "supply.inventory", request, needs_context=True, on_event=listen)
        report.update(_open(answer, provider, browser_name, no_browser))
    except click.ClickException as e:
        if not api:
            raise
        # An answer like any other to whoever reads JSON - the editor, a script
        # - which has nothing to parse in a sentence on standard error.
        report["error"] = e.format_message()
    if said and not report["ok"]:
        report["log"] = said
    if api:
        click.echo(json.dumps(report))
    elif report["ok"]:
        if report["opened"]:
            click.echo("Opened %s in %s" % (report["url"], report["browser"]))
        elif report["url"]:
            click.echo(report["url"])
        if report["message"]:
            click.echo(report["message"])
    else:
        raise click.ClickException(report["error"])
    if not report["ok"]:
        click_ctx.exit(1)


def _open(answer, provider: str, browser_name: str, no_browser: bool) -> dict[str, Any]:
    """Open what the supplier answered with, unless told not to. What to report of it: 'ok', or the 'error'."""
    if not answer:
        raise click.ClickException("%s was not asked, as reported above" % provider)
    status, message = answer.get("status"), answer.get("message") or ""
    report: dict[str, Any] = {"provider": answer.get("provider") or provider}
    for key in ("vendor", "sku"):
        if answer.get(key):
            report[key] = answer[key]
    if status != "done":
        report["error"] = message or "%s did not say where its inventory is" % report["provider"]
        if status == "login":
            # Which plugin to log in to is said by most suppliers themselves.
            report["login"] = True
            if "pc login" not in report["error"]:
                report["error"] += "\nLog in to it first: pc login %s" % report["provider"]
        elif status == "unsupported":
            report["unsupported"] = True
        return report

    report.update(ok=True, url=answer.get("url"), message=message, opened=False)
    if not report["url"] or no_browser:
        return report

    from partcad_client import browser as pc_browser

    chosen = pc_browser.choose(browser_name)
    if browser_name and chosen is None:
        return {**report, "ok": False, "error": "There is no browser '%s' here" % browser_name}
    try:
        opened = pc_browser.open_page(report["url"], chosen)
    except OSError as e:
        return {**report, "ok": False, "error": "%s\nThe page is %s" % (e, report["url"])}
    except ValueError as e:
        # Not a page's address, which is no address to hand on either.
        return {**report, "ok": False, "url": None, "error": str(e)}
    return {**report, "opened": True, "browser": opened.browser.name}
