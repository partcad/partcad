#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""When a download that failed is worth asking for again, and how often.

A server that answers "busy, try later", or a transfer that stops part of the
way, says nothing about what was asked for: asked again a few seconds later, it
is usually there. Every download of PartCAD's that has no answer of its own to
that (as git imports do: 'git.clone.retry.max') asks here: a file from a URL, a
tarball import, an image, and 'pip', which retries within a request but gives up
on a download that stalls once it is under way.

What is asked for again is what was reached and then failed. Never an answer
about the thing itself (not found, not allowed, a certificate nobody trusts),
and not a server that was never reached: that is what a machine with no network
looks like, and each of the things it is without would only be reported later.
One that did not answer the connection in time is in between - a busy server
looks like that too - and is asked once more ('UNANSWERED_RETRIES').
"""

import re
from typing import Optional

from . import logging as pc_logging

# How many more times a download is asked for, and how long before the first of
# them, in seconds: what 'git.clone.retry.max' and 'git.clone.retry.patience' are
# for git. Each wait after it is 'BACKOFF' times the one before: 5, 15 and 45
# seconds, because a server too busy to answer is not done with it in ten - two
# tries five seconds apart met the same 503 three times.
RETRIES = 3
PATIENCE = 5.0
BACKOFF = 3
# The same for a connection nobody answered in time. Once: each costs the whole
# time a connection is given, and on a machine with no network it is for nothing.
UNANSWERED_RETRIES = 1

# "Try later", in the statuses of HTTP.
PASSING_STATUSES = frozenset({408, 429, 500, 502, 503, 504})

# The same, in the words of what only hands over text: 'pip', the Docker daemon.
_PASSING_TEXT = re.compile(
    "|".join(
        (
            # A transfer that stopped part of the way
            r"read timed out",
            r"ReadTimeoutError",
            r"IncompleteRead",
            r"connection reset",
            r"connection aborted",
            r"RemoteDisconnected",
            r"broken pipe",
            # Go's, for a stream that ended early; not Python's 'EOF when reading a line' or 'EOF while parsing'
            r"(: |unexpected )EOF\b(?! wh)",
            r"read tcp .*i/o timeout",
            r"TLS handshake timeout",
            # Not the one "while waiting for connection": nothing was reached
            r"request canceled \(Client\.Timeout",
            # "Try later": pip's wordings, then the Docker daemon's, then a proxy's
            r"\b(408|429|50[0234]) (server|client) error",
            r"http error (408|429|50[0234])\b",
            r"too many (408|429|50[0234]) error responses",
            r"unexpected (http )?status( code)?[^\n]*: (408|429|50[0234])\b",
            r"tunnel connection failed: 50[0234]\b",
        )
    ),
    re.IGNORECASE,
)


def says_passing(text) -> bool:
    """Whether 'text', the output or the message of what failed, says a download failed for the moment only."""
    return bool(_PASSING_TEXT.search(str(text or "")))


def again(what: str, attempt: int, why, retries: Optional[int] = None) -> Optional[float]:
    """The seconds to wait before asking for 'what' again, or None once it has been asked for often enough.

    'attempt' counts from 0, and 'retries' is how often is enough ('RETRIES'
    unless the caller knows better). Says so as a warning, and never as an error: an
    error logged fails the command, which the next attempt may well save.
    """
    if retries is None:
        retries = RETRIES
    if attempt >= retries:
        return None
    patience = PATIENCE * BACKOFF**attempt
    said = [line for line in str(why).splitlines() if line.strip()]
    # The line that says why, where pip's last one is only that it found nothing.
    said = [line for line in said if says_passing(line)] or said
    pc_logging.warning(
        "%s failed: %s. Trying again (%d/%d) in %g seconds...",
        what,
        said[-1].strip().rstrip(".") if said else type(why).__name__,
        attempt + 1,
        retries,
        patience,
    )
    return patience
