#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The quotes a shop has asked for, kept on the machine of whoever asked.

A quote takes a while: a supplier slices a model before it prices it, and one that gives so
many prices an hour has the rest the next hour. So what a request for one came to is
kept: how far it is, what the supplier's script needs to go on ('state': a cookie, a ticket,
the prices it has), and the quote once there is one. The next request has it with it, and
a supplier that has quoted is not asked again. One file for each, in the shop it was asked for:

    <internalStateDir>/shops/<shop>/quotes/<request id>.json
    {"id": "3f2a9c0de41b7a55", "provider": "//pub/svc/x3d:x3d", "status": "pending",
     "items": [{"name": "//:knob", "count": 2}], "state": {...}, "askAt": 1767100000, ...}

It is known by what it is of and where it goes ('partcad.quote_requests.request_id'), so
asking for the same thing twice is asking for one quote.

It is kept until it runs out: when the supplier says it does, and otherwise a week after
the supplier last said anything of it. Then the file is removed, by whoever looks next.

Like the rest of a shop ('partcad_utils.shops') it is written and read by **clients** only,
and never by a daemon, which can be remote and serves more than one of them: it is handed
what is kept with a request ('to_send'), and answers with what there is to keep ('keep').
The editor extension does the same in TypeScript ('ide/vscode/src/common/quotes.ts'), and
'tests/partcad_utils/data/shop_quotes.json' is what both are held to.

What a script needs to go on can be as good as a key to a session, and a quote says what somebody is
making and where they live, so the files are their owner's to read and nobody else's.
"""

import json
import os
import re
import tempfile
import time
from typing import Optional

from . import ask_again, shops
from .workspace import determine_root_path

# How long a quote is kept where its supplier does not say how long it holds.
KEPT_FOR = 7 * 24 * 3600

_ID = re.compile(r"[0-9a-f]{8,64}")

# What of a record a daemon is sent, for it to go on from (see 'to_send').
_SENT = ("status", "state", "answer", "message")
# And to ask for one of them again, whatever else it knows.
_ASKED = ("id", "provider", "items", "qos")


def quotes_dir(shop: str = shops.DEFAULT_SHOP, state_dir: Optional[str] = None) -> str:
    return os.path.join(shops.shop_dir(shop, state_dir), "quotes")


def quote_path(request_id: str, shop: str = shops.DEFAULT_SHOP) -> str:
    if not isinstance(request_id, str) or not _ID.fullmatch(request_id):
        raise shops.ShopError("'%s' is not the id of a request for a quote" % request_id)
    return os.path.join(quotes_dir(shop), request_id + ".json")


def _read(path: str) -> Optional[dict]:
    """A kept quote, or None for a file that does not hold one."""
    try:
        with open(path, encoding="utf-8") as f:
            quote = json.load(f)
    except (OSError, ValueError):
        return None
    if (
        not isinstance(quote, dict)
        or quote.get("id") != os.path.basename(path)[: -len(".json")]
        or quote.get("status") not in ask_again.STATUSES
        or not isinstance(quote.get("provider"), str)
        or not isinstance(quote.get("items"), list)
        or ask_again.number(quote.get("expires")) is None
    ):
        return None
    return quote


def load_quotes(shop: str = shops.DEFAULT_SHOP, now: Optional[float] = None) -> list:
    """The quotes of a shop that have not run out, the one that was heard of last first. Those that have are removed."""
    now = time.time() if now is None else now
    try:
        entries = os.listdir(quotes_dir(shop))
    except OSError:
        return []
    found = []
    for entry in entries:
        name, extension = os.path.splitext(entry)
        if extension != ".json" or not _ID.fullmatch(name):
            continue
        path = os.path.join(quotes_dir(shop), entry)
        quote = _read(path)
        if quote is None:
            continue
        if quote["expires"] <= now:
            try:
                os.remove(path)
            except OSError:
                pass  # Another one has just removed it, or it is not ours to remove: it has run out all the same.
            continue
        found.append(quote)
    found.sort(key=lambda quote: (-(ask_again.number(quote.get("updated")) or 0.0), quote["id"]))
    return found


def find_quote(quotes: list, request_id: str) -> dict:
    """The one of 'quotes' whose id is 'request_id', or starts with it.

    Raises:
        ShopError: none does, or more than one.
    """
    found = [quote for quote in quotes if quote["id"].startswith(request_id.strip().lower())] if request_id else []
    if len(found) == 1:
        return found[0]
    if found:
        raise shops.ShopError(
            "%d quotes start with '%s': %s" % (len(found), request_id, ", ".join(quote["id"] for quote in found))
        )
    raise shops.ShopError(
        "There is no quote '%s' in this shop: it has run out, or was asked for in another shop ('--shop')" % request_id
    )


def asked_in(quote: dict, root: str) -> None:
    """Make sure a quote is asked for again in the workspace it was asked for in: 'root' is the one it is about to be.

    The names in it are that workspace's. In another one they are nothing, or something else, and
    the price of that would be kept as this one's.

    Raises:
        ShopError: it was asked for in another one.
    """
    workspace = quote.get("workspace")
    if not workspace:
        return
    here = _directory(root)
    if here not in (_directory(workspace), _directory(determine_root_path(workspace))):
        raise shops.ShopError(
            "The quote '%s' was requested in %s, and can be asked for again only there" % (quote["id"], workspace)
        )


def _directory(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def as_sent(quote: dict, now: Optional[float] = None) -> dict:
    """What a daemon is sent of a quote: what was said, and in seconds from now how long to wait and how long it holds.

    In seconds rather than as times: a daemon can be on another machine, whose clock is its own.
    """
    now = time.time() if now is None else now
    sent = {key: quote[key] for key in _SENT if quote.get(key) is not None}
    ask_at = ask_again.number(quote.get("askAt"))
    if ask_at is not None:
        sent[ask_again.RETRY_AFTER] = max(ask_at - now, 0.0)
    sent[ask_again.EXPIRES_IN] = max(quote["expires"] - now, 0.0)
    return sent


def to_send(quotes: list, now: Optional[float] = None, stands=()) -> dict:
    """What a request that asks for quotes is sent of those there are, by their ids ('quotes' in its parameters).

    All of them, as the Build vs Buy choices are: which ones the request comes to is worked out on
    the daemon. One that failed is tried again, unless its id is among 'stands': whoever asks
    has just been told.
    """
    sent = {quote["id"]: as_sent(quote, now) for quote in quotes}
    for request_id in stands:
        if request_id in sent:
            sent[request_id].update(stands=True, error=next(q["error"] for q in quotes if q["id"] == request_id))
    return sent


def to_ask_again(quote: dict, now: Optional[float] = None) -> dict:
    """What 'supply.quote.request' is sent of the one quote it is about."""
    return {**as_sent(quote, now), **{key: quote[key] for key in _ASKED if quote.get(key) is not None}}


def keep(
    records,
    shop: str = shops.DEFAULT_SHOP,
    workspace: str = "",
    objects=(),
    now: Optional[float] = None,
) -> list:
    """Keep what a request said became of its quotes ('records' in its answer), and answer with all of them as kept.

    'workspace' is the package they were asked for in, which the names in them are read against, and
    'objects' what was named: both are for asking again, and for whoever looks at them.
    """
    now = time.time() if now is None else now
    kept = []
    for record in records or []:
        if not isinstance(record, dict) or record.get("status") not in ask_again.STATUSES:
            continue
        path = quote_path(record.get("id", ""), shop)
        before = _read(path) or {}
        if record.get("kept") and before:
            # There is nothing new to write down.
            kept.append(before)
            continue
        wait, left = ask_again.seconds(record), ask_again.number(record.get(ask_again.EXPIRES_IN))
        going_on = before.get("status") in ask_again.UNFINISHED
        quote = {
            "id": record["id"],
            "provider": record["provider"],
            "qos": record.get("qos"),
            "items": record["items"],
            "destination": record.get("destination") or "",
            "status": record["status"],
            "message": record.get("message") or "",
            "error": record.get("error") or "",
            "state": record.get("state"),
            "answer": record.get("answer"),
            "workspace": workspace or before.get("workspace") or "",
            "objects": list(objects) or before.get("objects") or [],
            # Since when it is waited for, and when the supplier last said something of it.
            "asked": before["asked"] if going_on and before.get("asked") else int(now),
            "updated": int(now),
            "askAt": None if wait is None else int(now + wait),
            "expires": int(now + (KEPT_FOR if left is None else left)),
        }
        _write(path, quote)
        kept.append(quote)
    return kept


def _write(path: str, quote: dict) -> None:
    """Write a quote for its owner alone to read, and never half of it."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    # Made as one that is readable by nobody else, rather than made so afterwards; and one for each
    # writer, as the MCP server can be keeping the same quote in two threads.
    descriptor, temporary = tempfile.mkstemp(
        prefix=os.path.basename(path) + ".", suffix=".tmp", dir=os.path.dirname(path)
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as f:
            json.dump(quote, f, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def forget(request_id: str, shop: str = shops.DEFAULT_SHOP) -> None:
    """Remove a quote, if it is there."""
    try:
        os.remove(quote_path(request_id, shop))
    except FileNotFoundError:
        pass


def replaced(asked: dict, records: list, shop: str = shops.DEFAULT_SHOP) -> bool:
    """Whether asking 'asked' again was asking for something else, as its part was changed since: 'records' is what came of it.

    An unfinished or a failed one is then of no use, and is removed. A quote stands: it is of what it says.
    """
    if not records or any(record.get("id") == asked["id"] for record in records):
        return False
    if asked["status"] != ask_again.COMPLETED:
        forget(asked["id"], shop)
    return True
