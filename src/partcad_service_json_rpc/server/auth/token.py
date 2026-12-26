#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""``token``: PartCAD's own bearer tokens, ``pc_<id>_<secret>``, and the file that knows them.

The file holds a line per token -- its id, the SHA-256 of its secret, when it
expires and its name -- and **no secret**, so that it can be read back, backed up,
and mounted from a secret store as it is. A plain hash is enough because the
secret is 192 random bits, not something a person chose.

It is read again whenever it changed, so a token added or removed counts for the
next request, without a restart. One that cannot be read admits nobody.
"""

import contextlib
import datetime
import hashlib
import hmac
import os
import re
import secrets
import tempfile
import threading
import time
from typing import Dict, List, NamedTuple, Optional

from . import Principal, Refused, Request, bearer

PREFIX = "pc"
# The one the server makes on its first run, and the one 'auth.token.value' is.
DEFAULT_NAME = "default"

_TOKEN = re.compile(r"pc_([0-9a-f]{12})_([A-Za-z0-9_-]{32,})")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]{0,62}")
_NEVER = "never"
_HEADER = "# PartCAD server tokens: id, SHA-256 of the secret, expiry, name. Written by 'pc server token'.\n"


class TokenFileError(ValueError):
    """The token file cannot be used; the message names it and says why."""


class Entry(NamedTuple):
    id: str
    digest: str
    expires: Optional[float]
    name: str

    def line(self) -> str:
        return "%s %s %s %s\n" % (self.id, self.digest, _date(self.expires), self.name)


def _date(expires: Optional[float]) -> str:
    if expires is None:
        return _NEVER
    return datetime.datetime.fromtimestamp(expires, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def parse(text: str, path: str) -> List[Entry]:
    """The entries of a token file. A line that is not one is an error, not a token that silently does not work."""
    entries: List[Entry] = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split()
        problem = None
        expires: Optional[float] = None
        if len(parts) != 4:
            problem = "it has to be an id, a hash, an expiry and a name"
        elif not re.fullmatch(r"[0-9a-f]{12}", parts[0]) or not re.fullmatch(r"[0-9a-f]{64}", parts[1]):
            problem = "its id or its hash is not one"
        elif not _NAME.fullmatch(parts[3]):
            problem = "its name is not one"
        elif any(entry.id == parts[0] for entry in entries):
            problem = "its id is on a line before it"
        elif parts[2] != _NEVER:
            try:
                parsed = datetime.datetime.strptime(parts[2], "%Y-%m-%dT%H:%M:%SZ")
                expires = parsed.replace(tzinfo=datetime.timezone.utc).timestamp()
            except ValueError:
                problem = "its expiry is neither 'never' nor a date"
        if problem is not None:
            raise TokenFileError("%s, line %d is not a token: %s" % (path, number, problem))
        entries.append(Entry(parts[0], parts[1], expires, parts[3]))
    return entries


class TokenFile:
    """The tokens in one file, as it is now."""

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._seen: Optional[tuple] = None
        self._entries: Dict[str, Entry] = {}

    def exists(self) -> bool:
        return os.path.lexists(self.path)

    def entries(self) -> Dict[str, Entry]:
        """The tokens, by their id. Raises :class:`TokenFileError` where they cannot be read."""
        with self._lock:
            try:
                status = os.stat(self.path)
                seen = (status.st_ino, status.st_size, status.st_mtime_ns)
                if seen != self._seen:
                    with open(self.path, encoding="utf-8") as f:
                        self._entries = {entry.id: entry for entry in parse(f.read(), self.path)}
                    self._seen = seen
            except FileNotFoundError:
                self._seen, self._entries = None, {}
            except (OSError, ValueError) as e:
                self._seen, self._entries = None, {}
                if isinstance(e, TokenFileError):
                    raise
                raise TokenFileError("The token file %s cannot be read: %s" % (self.path, e)) from e
            return dict(self._entries)

    def add(self, name: str, lifetime: Optional[float] = None) -> str:
        """A new token called ``name``, which is returned once and kept nowhere; its line is added to the file."""
        if not _NAME.fullmatch(name):
            raise TokenFileError(
                "'%s' cannot be the name of a token: it has to be letters, digits, '.', '_', '@' and '-'" % name
            )
        entries = list(self.entries().values())
        if any(entry.name == name for entry in entries):
            # Two tokens of one name are one principal, and one of them could not
            # be taken back by its name.
            raise TokenFileError(
                "There is a token called '%s' already; remove it, or give this one another name" % name
            )
        token_id, secret = secrets.token_hex(6), secrets.token_urlsafe(24)
        expires = None if lifetime is None else float(int(time.time() + lifetime))
        self._write([*entries, Entry(token_id, _digest(secret), expires, name)])
        return "%s_%s_%s" % (PREFIX, token_id, secret)

    def remove(self, name: str) -> bool:
        """Take back the token called ``name``; whether there was one."""
        entries = list(self.entries().values())
        kept = [entry for entry in entries if entry.name != name]
        if len(kept) == len(entries):
            return False
        self._write(kept)
        return True

    def _write(self, entries: List[Entry]) -> None:
        """The file, whole, for its owner alone: through a temporary one, so that no reader finds half of it."""
        directory = os.path.dirname(self.path) or "."
        try:
            os.makedirs(directory, mode=0o700, exist_ok=True)
            # 'mkstemp' makes it 0600, whatever the umask.
            fd, temporary = tempfile.mkstemp(prefix=".tokens-", dir=directory)
            try:
                with open(fd, "w", encoding="utf-8") as f:
                    f.write(_HEADER + "".join(entry.line() for entry in entries))
                os.replace(temporary, self.path)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(temporary)
                raise
        except OSError as e:
            raise TokenFileError("The token file %s cannot be written: %s" % (self.path, e)) from e


class TokenAuthenticator:
    """Admits a bearer token the file knows, or the one the environment gave."""

    name = "token"

    def __init__(self, tokens: TokenFile, value: Optional[str] = None):
        self._tokens = tokens
        self._value = None if value is None else _digest(value)

    def authenticate(self, request: Request) -> Optional[Principal]:
        credential = bearer(request)
        if credential is None:
            return None
        if self._value is not None and hmac.compare_digest(_digest(credential), self._value):
            return Principal(id="token:%s" % DEFAULT_NAME, name=DEFAULT_NAME, auth=self.name)
        matched = _TOKEN.fullmatch(credential)
        if matched is None:
            # Somebody else's kind of token, which the next authenticator may know.
            return None
        token_id, secret = matched.groups()
        try:
            entry = self._tokens.entries().get(token_id)
        except TokenFileError as e:
            raise Refused(str(e)) from e
        # Compared either way, so that how long a refusal takes does not say which
        # ids there are.
        known = entry.digest if entry is not None else "0" * 64
        same = hmac.compare_digest(_digest(secret), known)
        if entry is None or not same:
            raise Refused("a token nobody was given")
        if entry.expires is not None and time.time() >= entry.expires:
            raise Refused("the token '%s' has expired" % entry.name)
        return Principal(
            id="token:%s" % entry.name,
            name=entry.name,
            auth=self.name,
            expires=entry.expires,
            still_valid=lambda: self._still_there(entry),
        )

    def _still_there(self, entry: Entry) -> bool:
        try:
            return self._tokens.entries().get(entry.id) == entry
        except TokenFileError:
            return False


def parse_lifetime(text: str) -> float:
    """'90d', '12h', '30m' or '45s' in seconds; ValueError for anything else."""
    matched = re.fullmatch(r"([0-9]{1,6})([smhd])", text.strip())
    if matched is None or int(matched.group(1)) == 0:
        raise ValueError("'%s' is not how long a token is good for: '90d', '12h' or '30m'" % text)
    return int(matched.group(1)) * {"s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0}[matched.group(2)]
