#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A command that prints a credential: run, read, and never quoted.

Two things of PartCAD's take one from a command of the user's, so that nothing is kept:
a remote (``pc remote add --credential-command``) and the cache's bucket
(``cacheBucketCredentialCommand``). It prints the token and nothing else, or JSON with
``token`` and ``expiry``. What it printed is in no message of this, since that is where
the token would be; what it wrote to standard error is for a person, and is said.
"""

import datetime
import json
import subprocess
from typing import NamedTuple, Optional, Sequence

# How long one may take: it can ask a slow service, and nobody is typing.
SECONDS = 60.0


class CredentialError(RuntimeError):
    """There is no credential to be had; the message says why, and holds none."""


class Printed(NamedTuple):
    token: str
    # Seconds since the epoch, or None where the command does not say.
    expires: Optional[float] = None

    def __repr__(self) -> str:
        # What a traceback and a debugging line would otherwise say.
        return "Printed(..., expires=%r)" % self.expires


def usable(token: str) -> str:
    """``token`` as a header holds it, or :class:`CredentialError`: what a pipe or a file adds is taken off."""
    token = token.strip()
    if not token or not token.isascii() or any(character.isspace() for character in token):
        # Not said what it was.
        raise CredentialError("That is not a token: it has to be one word of ASCII")
    return token


def expiry(value) -> Optional[float]:
    """When a token expires: seconds since the epoch, or an ISO 8601 date."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    try:
        # 'Z' is not read by 'fromisoformat' before Python 3.11.
        parsed = datetime.datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError as e:
        raise CredentialError("the 'expiry' it printed is neither a number of seconds nor a date") from e
    return (parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=datetime.timezone.utc)).timestamp()


def run(command: Sequence[str], of: str, seconds: float = SECONDS) -> bytes:
    """What ``command`` prints, or :class:`CredentialError`. ``of`` is what it has the credential of, for the message."""
    where = "The command that has the credential of %s (%s)" % (of, command[0])
    try:
        result = subprocess.run(
            list(command), stdin=subprocess.DEVNULL, capture_output=True, timeout=seconds, check=False
        )
    except FileNotFoundError as e:
        raise CredentialError("%s is not there" % where) from e
    except subprocess.TimeoutExpired as e:
        raise CredentialError("%s was still running after %gs" % (where, seconds)) from e
    except OSError as e:
        raise CredentialError("%s could not be run: %s" % (where, e)) from e
    if result.returncode != 0:
        said = result.stderr.decode("utf-8", errors="replace").strip()[-2000:]
        raise CredentialError("%s failed with status %d%s" % (where, result.returncode, ":\n" + said if said else ""))
    return result.stdout


def ask(command: Sequence[str], of: str, seconds: float = SECONDS) -> Printed:
    """The credential ``command`` prints: a token, or JSON with ``token`` and ``expiry``."""
    printed = run(command, of, seconds)
    try:
        text = printed.decode("utf-8").strip()
        data = json.loads(text) if text.startswith("{") else {"token": text}
        if not isinstance(data.get("token"), str):
            raise CredentialError("it printed JSON with no 'token'")
        return Printed(usable(data["token"]), expiry(data.get("expiry")))
    except (CredentialError, ValueError) as e:
        reason = str(e) if isinstance(e, CredentialError) else "it printed neither a token nor JSON"
        raise CredentialError(
            "The command that has the credential of %s (%s) did not give one: %s" % (of, command[0], reason)
        ) from e
