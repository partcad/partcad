#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a supplier's script answers when it has no answer yet, and waiting until it has.

A quote is not always there when it is asked for. A service slices a model before it
prices it; one that gives so many prices an hour has the rest of them the next hour;
one that cannot be reached has said nothing at all. So a script does not wait. It
answers at once, with how far it is::

    {"status": "pending", "retryAfter": 740, "message": "30 of 45 are priced", "state": {...}}

'status' is one of four. ``completed`` is an answer, with what was asked for beside it - and
so is an answer that has no status, which is what every script said before there were
any. ``pending`` is one that is being worked on. ``connecting`` is a service that has not
been reached yet, or not let the script in yet. ``failed`` is one there will not be,
unless it is asked for again: 'error' says why, and a script that raises has failed too.

What the script has to know the next time - a cookie, a ticket, the prices it has - is its
'state', and is handed back to it as it was. It is kept by whoever asked, never by a daemon
(a quote's: 'partcad_utils.quotes'). 'retryAfter' says in how many seconds there is any
use in asking again.

A script is told whether to answer like that ('nonBlocking' in its request). To anybody
else a script waits as long as it can, and fails when it no longer can.

**The waiting is the client's**, where somebody asks for it. A script is stopped after three
minutes ('plugin.query.timeout'), and a daemon serves one request about a package at a time:
an hour slept in either would be an hour in which the editor gets no answer about
anything. So the daemon passes on what the script said, its request ends, and the client
asks again.

How long is the supplier's to say, and it says when its limit starts anew. What is added here
is what it cannot know ('Patience'): that two commands waiting for the same moment should
not come back at the very same one, and that asking again brought nothing - a service
that is down can say "too many" as well - so that the next wait is a longer one.

This module is what the two ends agree on.
"""

import json
import math
import random
import time
from typing import Any, Callable, Optional

# In a request to a provider's script: that it is to answer at once, what it said the
# last time to go on from, and what PartCAD calls the request.
NON_BLOCKING = "nonBlocking"
STATE = "state"
REQUEST_ID = "requestId"

# In what it answers, beside STATE.
STATUS = "status"
RETRY_AFTER = "retryAfter"
MESSAGE = "message"
ERROR = "error"
# Until when an answer holds: at a time, in seconds since 1970, or for so many seconds.
EXPIRE = "expire"
EXPIRES_IN = "expiresIn"

COMPLETED = "completed"
PENDING = "pending"
CONNECTING = "connecting"
FAILED = "failed"
STATUSES = (COMPLETED, PENDING, CONNECTING, FAILED)
# What is worth asking again for without being told to.
UNFINISHED = (PENDING, CONNECTING)

# When to ask again somebody who did not say.
UNSAID = 60.0

# In the daemon's answer, beside RETRY_AFTER and MESSAGE: what is the same for as long as
# nothing more is known.
PROGRESS = "progress"

# What is waited beyond what was asked for, in seconds, at random between the two.
JITTER = (1.0, 5.0)
# The wait when asking again brought nothing, the first time and at most.
NOTHING_NEW = 30.0
LONGEST_FOR_NOTHING = 900.0
# A wait shorter than this is not worth a word.
WORTH_SAYING = 15.0
# How long is slept at once. The clock is looked at in between: a laptop that was
# asleep for the hour has nothing left to wait for.
AT_ONCE = 20.0


def number(value: Any) -> Optional[float]:
    """'value' where it is a number that says something, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def seconds(answer: Any) -> Optional[float]:
    """How many seconds an answer asks for before it is asked again, or None for one that is an answer."""
    value = number(answer.get(RETRY_AFTER)) if isinstance(answer, dict) else None
    return None if value is None else max(value, 0.0)


def said(answer: dict, key: str = MESSAGE) -> str:
    """What an answer says for itself, in a line, or ''."""
    message = answer.get(key)
    return " ".join(message.split()) if isinstance(message, str) else ""


def outcome(answer: Any, error: str = "", now: Optional[float] = None) -> dict:
    """What a script answered, said one way: '{"status", "answer", "state", "retryAfter", "message", "error", "expiresIn"}'.

    'answer' is what there is of what was asked for, of one that is completed. 'expiresIn' is
    for how many seconds it says that holds, None where it does not say. An answer that is
    none ('None': the script raised, and 'error' is what it said) has failed.
    """
    found: dict = {
        STATUS: FAILED,
        "answer": None,
        STATE: None,
        RETRY_AFTER: None,
        MESSAGE: "",
        ERROR: error,
        EXPIRES_IN: None,
    }
    if not isinstance(answer, dict):
        found[ERROR] = error or "it did not answer"
        return found
    status = answer.get(STATUS)
    if status is None:
        # One from before there were statuses, that can say when to ask it again all the same.
        status = COMPLETED if seconds(answer) is None else PENDING
    if status not in STATUSES:
        found[ERROR] = "it answered with the status %r, which is none of %s" % (status, ", ".join(STATUSES))
        return found
    try:
        json.dumps(answer.get(STATE))
    except (TypeError, ValueError):
        # It is kept in a file, and comes back out of one.
        found[ERROR] = "its state is not something JSON can hold"
        return found
    found[STATUS] = status
    found[STATE] = answer.get(STATE)
    found[MESSAGE] = said(answer)
    found[ERROR] = ""
    until, left = number(answer.get(EXPIRE)), number(answer.get(EXPIRES_IN))
    if left is None and until is not None:
        left = until - (time.time() if now is None else now)
    found[EXPIRES_IN] = None if left is None else max(left, 0.0)
    if status == COMPLETED:
        # No more is needed to go on from: it is done.
        found[STATE] = None
        found["answer"] = {key: value for key, value in answer.items() if key not in _ABOUT_IT}
    elif status == FAILED:
        found[ERROR] = said(answer, ERROR) or found[MESSAGE] or error or "it did not say why"
    else:
        asked_for = seconds(answer)
        found[RETRY_AFTER] = UNSAID if asked_for is None else asked_for
    return found


# What of an answer is about the answer.
_ABOUT_IT = (STATUS, STATE, RETRY_AFTER, EXPIRES_IN, ERROR)


def in_words(found: dict) -> str:
    """How an 'outcome()' that is not completed is said: '30 of 45 are priced: more in 12 minutes'."""
    message = said(found).rstrip(".")
    if found.get(STATUS) == FAILED:
        return said(found, ERROR) or message or "it did not say why"
    default = "not reached yet" if found.get(STATUS) == CONNECTING else "expecting a result"
    wait = seconds(found)
    if not wait:
        return "%s: ask again now" % (message or default)
    return "%s: ask again in %s" % (message or default, duration(wait))


def duration(wait: float) -> str:
    """A wait in words: '40 seconds', '12 minutes'."""
    if wait < 90:
        count, unit = max(int(round(wait)), 1), "second"
    else:
        count, unit = int(math.ceil(wait / 60.0)), "minute"
    return "%d %s%s" % (count, unit, "" if count == 1 else "s")


class Patience:
    """How long to wait before each time something is asked again."""

    def __init__(self) -> None:
        self._known: Any = None
        self._asked = False
        self._at_least = 0.0

    def wait(self, asked_for: float, known: Any = None) -> float:
        """The seconds to wait, having been asked for 'asked_for' of them by somebody who knows 'known' by now.

        Told the same as the last time, there was nothing to come back for: the wait
        doubles from then on, until something is.
        """
        if self._asked and known == self._known:
            self._at_least = min(max(NOTHING_NEW, 2 * self._at_least), LONGEST_FOR_NOTHING)
        else:
            self._at_least = 0.0
        self._known, self._asked = known, True
        return max(asked_for, self._at_least) + random.uniform(*JITTER)


def pause(wait: float, sleep: Callable[[float], Any] = time.sleep, now: Callable[[], float] = time.time) -> None:
    """Wait until 'wait' seconds from now have passed on the clock on the wall, computer asleep or not."""
    until = now() + wait
    while True:
        left = until - now()
        if left <= 0:
            return
        sleep(min(left, AT_ONCE))


def until_answered(
    ask: Callable[[], Any],
    say: Callable[[str], Any],
    sleep: Callable[[float], Any] = time.sleep,
    now: Callable[[], float] = time.time,
) -> Any:
    """What 'ask' answers in the end, asked again for as long as it answers when to.

    What it knew by then is for 'ask' to remember. 'say' is told, in a sentence, what is waited
    for and until when.
    """
    patience = Patience()
    while True:
        answer = ask()
        asked_for = seconds(answer)
        if asked_for is None:
            return answer
        wait = patience.wait(asked_for, answer.get(PROGRESS))
        if wait >= WORTH_SAYING:
            why = said(answer)
            say(
                "%sAsking again in %s, at %s"
                % (
                    why.rstrip(".") + ". " if why else "",
                    duration(wait),
                    time.strftime("%H:%M:%S", time.localtime(now() + wait)),
                )
            )
        pause(wait, sleep, now)
