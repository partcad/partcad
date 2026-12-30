#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Being told to ask again later, and waiting until then.

A supplier can limit how often it is asked: so many prices an hour, say. A quote
of more parts than that is not one it refuses. It is one that takes until the next hour.
So a provider's script that ran out of what it is allowed answers, in place of a
quote or an order, when to ask it again and what it already knows::

    {"retryAfter": 740, "message": "30 of 45 are priced", "resume": {...}}

and is asked again then, with 'resume' handed back to it as it was, so that nothing
it has a price of is asked for twice. It answers that only to somebody who said they
can wait (``canWait`` in its request); to anybody else it is a failure, which says so.

**The waiting is the client's.** A script is stopped after three minutes
('plugin.query.timeout'), and a daemon serves one request about a package at a time:
an hour slept in either would be an hour in which the editor gets no answer about
anything. So the daemon passes the answer on ('partcad.supply_wait'), its request ends,
and the client asks again, with what it was handed.

How long is the supplier's to say, and it says when its limit starts anew. What is added here
is what it cannot know ('Patience'): that two commands waiting for the same moment should
not come back at the very same one, and that asking again brought nothing - a service
that is down can say "too many" as well - so that the next wait is a longer one.

This module is what the two ends agree on.
"""

import math
import random
import time
from typing import Any, Callable, Optional

# In a request to a provider's script, and in what it answers.
CAN_WAIT = "canWait"
RESUME = "resume"
RETRY_AFTER = "retryAfter"
MESSAGE = "message"

# The same in a request to the daemon, whose parameters are spelled like this.
CAN_WAIT_PARAM = "can_wait"
RESUME_PARAM = "resume"
# In the daemon's answer, beside RETRY_AFTER and RESUME: who is waited for, a list of
# '{"supplier", "retryAfter", "message"}'.
WAITING = "waiting"
# And what is the same for as long as nothing more is known: the token has times in it.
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


def seconds(answer: Any) -> Optional[float]:
    """How many seconds an answer asks for before it is asked again, or None for one that is an answer."""
    if not isinstance(answer, dict):
        return None
    value = answer.get(RETRY_AFTER)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return max(float(value), 0.0)


def said(answer: dict) -> str:
    """What an answer says about why it is to be asked again, in a line, or ''."""
    message = answer.get(MESSAGE)
    return " ".join(message.split()) if isinstance(message, str) else ""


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
    ask: Callable[[Any], Any],
    say: Callable[[str], Any],
    sleep: Callable[[float], Any] = time.sleep,
    now: Callable[[], float] = time.time,
) -> Any:
    """What 'ask' answers in the end, asked again for as long as it answers when to.

    'ask' is handed what it answered to resume from, None the first time. 'say' is told, in
    a sentence, what is waited for and until when.
    """
    patience = Patience()
    known = None
    while True:
        answer = ask(known)
        asked_for = seconds(answer)
        if asked_for is None:
            return answer
        known = answer.get(RESUME)
        wait = patience.wait(asked_for, answer.get(PROGRESS, known))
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
