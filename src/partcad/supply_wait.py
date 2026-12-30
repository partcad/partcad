#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Asking suppliers for quotes on behalf of somebody who can wait for one, and asks again until all are in.

A supplier that limits how often it is asked answers when to ask it again (see
'partcad_utils.ask_again'). What it already knows by then goes back to whoever
asked, together with what the other suppliers answered, as one token: asked again
with that ('Quotes(resume=...)'), those that answered are not asked twice, those that
said when to come back are not asked before it, and each continues from where it was.

Nothing of it is kept here, where a daemon serves everybody: the token is all there is.
"""

import json
import math
import time
import typing

from partcad_utils import ask_again

from . import logging as pc_logging
from .plugin_request_provider_quote import ProviderRequestQuote

# What one supplier's part of the token holds: its answer, or when to ask it again and with what.
_ANSWER = "answer"
_UNTIL = "until"


class Quotes:
    """The quotes one request asks for, those it was handed from the last time included.

    'can_wait' says that whoever asked will ask again when told to. Nobody else is answered
    with a wait: to them a supplier says why there is no quote, as an error.
    """

    def __init__(self, can_wait: bool = False, resume: typing.Any = None):
        self.can_wait = can_wait
        self._before = resume if can_wait and isinstance(resume, dict) else {}
        self._now: dict = {}
        self._waiting: dict = {}

    async def ask_async(self, provider, request: ProviderRequestQuote):
        """What 'provider' answers to 'request': its quote, None, or 'ask_again's answer where it is to be asked later."""
        if not self.can_wait:
            return await provider.query_quote(request)
        from .cache_artifacts import content_key

        name = provider.name
        what = content_key("%s\n%s" % (name, request_digest(request)))
        before = self._before.get(what)
        before = before if isinstance(before, dict) else None
        if before is not None and _still_holds(before.get(_ANSWER)):
            self._now[what] = before
            return before[_ANSWER]

        left = (_number(before.get(_UNTIL)) or 0.0) - time.time() if before is not None else 0.0
        if before is not None and left > 1.0:
            # Its time has not come: this is about another of them, whose has.
            answer = {ask_again.RETRY_AFTER: left, **{key: before[key] for key in _SAID if key in before}}
        else:
            request.can_wait = True
            # Of another cart at the same supplier, where this very one is new: the
            # model it was sent can have been written anew since. What of it is of use is for the script to tell.
            request.resume = (before or self._other(name) or {}).get(ask_again.RESUME)
            try:
                answer = await provider.query_quote(request)
            finally:
                # Said to the supplier, and to nobody who is shown the request afterwards.
                request.can_wait, request.resume = False, None

        wait = ask_again.seconds(answer)
        if wait is None:
            if answer is not None:
                self._now[what] = {"supplier": name, _ANSWER: answer}
            return answer
        entry = {"supplier": name, _UNTIL: time.time() + wait}
        entry.update({key: answer[key] for key in _SAID if answer.get(key) is not None})
        self._now[what] = entry
        self._waiting[what] = {"supplier": name, "retryAfter": wait, "message": ask_again.said(answer)}
        pc_logging.debug("%s is to be asked again in %.0f seconds" % (name, wait))
        return answer

    def _other(self, name: str):
        for entry in self._before.values():
            if isinstance(entry, dict) and entry.get("supplier") == name and ask_again.RESUME in entry:
                return entry
        return None

    def rest(self) -> dict:
        """What whoever asked is answered beside the quotes there are: when to ask again, who is waited for, and the token.

        Empty once there is nobody to wait for.
        """
        if not self._waiting:
            return {}
        from .cache_artifacts import content_key

        waiting = sorted(self._waiting.values(), key=lambda one: one["retryAfter"])
        # Who answered, and how far the others are: not when they are to be asked again.
        known = {what: entry.get(ask_again.RESUME, _ANSWER in entry) for what, entry in self._now.items()}
        return {
            ask_again.RETRY_AFTER: waiting[0]["retryAfter"],
            ask_again.MESSAGE: "; ".join(
                dict.fromkeys(
                    "%s: %s" % (one["supplier"], one["message"] or "to be asked again later") for one in waiting
                )
            ),
            ask_again.WAITING: waiting,
            ask_again.RESUME: self._now,
            ask_again.PROGRESS: content_key(json.dumps(known, sort_keys=True, default=str)),
        }


# What of a supplier's own answer is kept for when it is asked again.
_SAID = (ask_again.RESUME, ask_again.MESSAGE)


def request_digest(request: ProviderRequestQuote) -> str:
    """What a quote is of, as one key: the parts, how many, and the models a manufacturer is sent, by their digests."""
    from .plugin_factory_provider_manufacturer import request_key

    return request_key(ProviderRequestQuote(request.cart).compose())


def _number(value) -> typing.Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _still_holds(answer) -> bool:
    """Whether a quote from the last time is one still: it is there, and has not run out."""
    if not isinstance(answer, dict):
        return False
    until = _number(answer.get("expire"))
    return until is None or until > time.time()
