#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Asking suppliers for quotes, each a request with an id, and saying what became of every one.

A supplier's script does not wait for its answer (see 'partcad_utils.ask_again'): it says
how far it is, and is asked again. What a request came to is a **record**: its status, what
the script needs to go on, and the quote once there is one. Records are kept by whoever
asked, on their own machine ('partcad_utils.quotes'), and come back with the next request, so
that a supplier that has quoted is not asked again, one that said when to come back is not
asked before it, and each goes on from where it was.

Nothing of it is kept here, where a daemon serves everybody.

A request is known by what it is of and where it goes ('request_id'): the same parts, as
many of each, for the same address are the same request, whoever asks and from wherever.
"""

import asyncio
import hashlib
import json
import re
import time
import typing

from partcad_utils import ask_again

from . import logging as pc_logging
from .plugin import hearing_errors
from .plugin_request_provider_quote import ProviderRequestQuote

if typing.TYPE_CHECKING:
    from .context import Context

# How long a caller that does not keep quotes is waited for on its behalf, in seconds:
# what a script that waited had before it was stopped ('plugin.query.timeout').
WAITS = 150.0
# The least there is between two times one supplier is asked for one quote, for such a caller.
BREATH = 1.0

# A parameter called like this is somebody's secret, or says who they are: it is not in an id.
_SECRET = re.compile(r"key|token|secret|passw|credential|cookie|login", re.IGNORECASE)
# When a STEP file was written, which is no part of what it is a model of.
_WRITTEN = re.compile(rb"FILE_NAME\s*\(.*?\)\s*;", re.DOTALL)
_HEADER = 4096


class Quotes:
    """The quotes one request to PartCAD asks for.

    'kept' is what whoever asked was told before, '{request id: record}', and None for
    somebody who keeps nothing: they are answered with a quote or with an error, and what
    takes a while is waited for here, as long as a script may take. 'refresh' has
    every supplier asked anew, whatever it said before.
    """

    def __init__(self, ctx: "Context", kept: typing.Any = None, refresh: bool = False):
        self.ctx = ctx
        self.keeps = kept is not None
        self._kept = kept if isinstance(kept, dict) else {}
        self._refresh = refresh
        # By request id, those of this request, and when each was said.
        self._records: dict = {}
        self._said: dict = {}
        self._began = time.monotonic()

    async def ask_async(self, provider, request: ProviderRequestQuote) -> dict:
        """What 'provider' says to 'request', as a record: "id", "provider", "items" and what 'ask_again.outcome' says.

        What goes wrong with it is said there, for somebody who keeps it, and raised or logged for anybody else.
        """
        name = request_id(self.ctx, provider, request)
        if name in self._records:
            # Asked for twice in one request: a cart of one line, and that line.
            return self._records[name]
        before = self._kept.get(name)
        before = before if isinstance(before, dict) and not self._refresh else {}
        record = _still_so(before)
        if record is None:
            record = await self._answer_async(provider, request, name, before.get(ask_again.STATE))
            self._said[name] = time.monotonic()
        self._records[name] = {
            "id": name,
            "provider": provider.name,
            "qos": request.cart.qos,
            "items": _items_of(request, record.get("answer")),
            "destination": place_of(self.ctx),
            **record,
        }
        pc_logging.debug("%s: %s: %s" % (provider.name, name, record[ask_again.STATUS]))
        return self._records[name]

    async def _answer_async(self, provider, request: ProviderRequestQuote, name: str, state) -> dict:
        """What the supplier says now, going on from 'state': an outcome. Waited for, for somebody who keeps none."""
        until = time.monotonic() + WAITS
        while True:
            found = await self._once_async(provider, request, name, state)
            if self.keeps or found[ask_again.STATUS] not in ask_again.UNFINISHED:
                return found
            wait = max(found[ask_again.RETRY_AFTER], BREATH)
            if time.monotonic() + wait > until:
                # Nobody is there to come back for it.
                found[ask_again.ERROR] = ask_again.in_words(found)
                found[ask_again.STATUS] = ask_again.FAILED
                provider.error("%s: %s" % (provider.name, found[ask_again.ERROR]))
                return found
            state = found[ask_again.STATE]
            await asyncio.sleep(wait)

    async def _once_async(self, provider, request: ProviderRequestQuote, name: str, state) -> dict:
        request.non_blocking, request.state, request.request_id = True, state, name
        errors: list = []
        try:
            if self.keeps:
                with hearing_errors() as errors:
                    answer = await provider.query_quote(request)
            else:
                answer = await provider.query_quote(request)
        except Exception as e:  # pylint: disable=broad-except
            if not self.keeps:
                raise
            answer, errors = None, [str(e) or type(e).__name__]
        finally:
            # Said to the supplier, and to nobody who is shown the request afterwards.
            request.non_blocking, request.state, request.request_id = False, None, None
        return ask_again.outcome(answer, _said_last(errors, provider.name))

    def forget(self, record: dict) -> None:
        """Leave out a quote nobody will be shown: the same is asked for in another way."""
        self._records.pop(record["id"], None)

    def rest(self) -> dict:
        """What whoever asked is answered beside the quotes: the records to keep, and when to ask again and why.

        Nothing for somebody who does not keep them.
        """
        if not self.keeps:
            return {}
        records = [self._as_of_now(record) for record in self._records.values()]
        found: dict = {"records": records}
        waiting = [record for record in records if record[ask_again.STATUS] in ask_again.UNFINISHED]
        if waiting:
            waiting.sort(key=lambda record: record[ask_again.RETRY_AFTER])
            found[ask_again.RETRY_AFTER] = waiting[0][ask_again.RETRY_AFTER]
            found[ask_again.MESSAGE] = "; ".join(
                "%s: %s" % (record["provider"], record[ask_again.MESSAGE] or _FOR_NOW[record[ask_again.STATUS]])
                for record in waiting
            )
            # How far each is, and not when it is to be asked again.
            known = {record["id"]: (record[ask_again.STATUS], record[ask_again.STATE]) for record in records}
            found[ask_again.PROGRESS] = _digest(json.dumps(known, sort_keys=True, default=str))
        return found

    def _as_of_now(self, record: dict) -> dict:
        """A record with how long its quote holds from now: the suppliers after it took their time."""
        left = record.get(ask_again.EXPIRES_IN)
        if left is None:
            return record
        since = time.monotonic() - self._said.get(record["id"], self._began)
        return {**record, ask_again.EXPIRES_IN: left - since}


_FOR_NOW = {ask_again.PENDING: "expecting a result", ask_again.CONNECTING: "not reached yet"}


def quote_of(record: dict) -> typing.Optional[dict]:
    """The quote a record holds, or None while there is none."""
    answer = record.get("answer")
    return answer if record[ask_again.STATUS] == ask_again.COMPLETED and isinstance(answer, dict) else None


def _still_so(before: dict) -> typing.Optional[dict]:
    """What was said before, where there is no use in asking again: a quote that holds, or a wait that is not over."""
    status = before.get(ask_again.STATUS)
    left = ask_again.number(before.get(ask_again.EXPIRES_IN))
    if status == ask_again.COMPLETED:
        if not isinstance(before.get("answer"), dict) or (left is not None and left <= 0):
            return None
    elif status == ask_again.FAILED:
        # Tried again, but for somebody who has just been told, and asks about the others.
        if not before.get("stands"):
            return None
    elif status not in ask_again.UNFINISHED or (ask_again.seconds(before) or 0.0) <= 1.0:
        return None
    said = {key: before.get(key) for key in (ask_again.STATUS, "answer", ask_again.STATE, ask_again.RETRY_AFTER)}
    # 'kept' tells whoever keeps it that there is nothing new to write down.
    why = {key: before.get(key) or "" for key in (ask_again.MESSAGE, ask_again.ERROR)}
    return {**said, **why, ask_again.EXPIRES_IN: left, "kept": True}


def _items_of(request: ProviderRequestQuote, answer) -> list:
    """What a request is for, for whoever is shown it and for asking it again: the parts, how many, and what each comes to."""
    prices = answer.get("prices") if isinstance(answer, dict) else None
    items = []
    for name, part in request.cart.parts.items():
        item = {"name": name, "count": part.count}
        via = getattr(part, "via", None)
        if via:
            item["via"] = via
        price = ask_again.number(prices.get(name)) if isinstance(prices, dict) else None
        if price is not None:
            item["price"] = price
        items.append(item)
    return items


def request_id(ctx: "Context", provider, request: ProviderRequestQuote) -> str:
    """What a quote is called: a digest of what is asked, of whom, and of where it is to go."""
    parameters = {}
    for name, parameter in ((getattr(provider, "config", None) or {}).get("parameters") or {}).items():
        if not _SECRET.search(name):
            parameters[name] = parameter.get("default") if isinstance(parameter, dict) else parameter
    what = {
        "provider": provider.name,
        "parameters": parameters,
        "contents": request_digest(request),
        "destination": destination_of(ctx),
    }
    return _digest(json.dumps(what, sort_keys=True, default=str))


def request_digest(request: ProviderRequestQuote) -> str:
    """What a quote is of, as one key: the parts, how many, and the models a manufacturer is sent, by their digests."""
    from .plugin_factory_provider_manufacturer import request_key

    composed = ProviderRequestQuote(request.cart).compose()
    for part in composed["cart"]["parts"].values():
        model = part.get("binary")
        if part.get("format") == "step" and isinstance(model, (bytes, bytearray)):
            # The same model written again is the same model.
            part["binary"] = _WRITTEN.sub(b"", bytes(model[:_HEADER]), count=1) + bytes(model[_HEADER:])
    return request_key(composed)


def destination_of(ctx: "Context") -> dict:
    """Where it is to go, as whoever quotes is told it: the address, and the country and the currency it is bought in."""
    config = ctx.user_config
    info = {key: value for key, value in config.user_info().items() if key != "language"}
    return {**info, "address": config.address()}


def place_of(ctx: "Context") -> str:
    """Where it is to go, for a person to tell it by: 'Springfield, IL, 62701, US'; '' where PartCAD was not told."""
    address = ctx.user_config.address()
    country = address.get("countryCode") or ctx.user_config.user_info().get("country")
    said = [address.get("city"), address.get("stateCode"), address.get("zipCode"), country]
    return ", ".join(str(one) for one in said if one)


def _digest(what: str) -> str:
    return hashlib.sha256(what.encode("utf-8")).hexdigest()[:16]


def _said_last(errors: list, name: str) -> str:
    """Why a plugin has no answer, out of what it reported: the last of it, which is what its script raised.

    What comes before that is where in the script it was raised, for whoever wrote it.
    """
    lines = [" ".join(str(error).split()) for error in errors]
    for line in lines:
        pc_logging.debug("%s: %s" % (name, line))
    said = [line[len(name) + 1 :].strip() if line.startswith(name + ":") else line for line in lines]
    return next((line for line in reversed(said) if line), "")
