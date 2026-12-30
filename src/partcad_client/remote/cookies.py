#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The cookies a remote's load balancer set, sent back with the next connection.

A server can be several machines behind a load balancer that keeps each user on the one
that served them last, which has what they work on loaded: section 13.1 of
``docs/design/server.md``. It does that with a cookie, and ``pc`` is a new process every
time, so they are kept in ``<state dir>/remotes/<name>/cookies.json``, beside the login and
as private. Where a request is sent is all they say: a server reads none, and none is a
login.

Only this remote's: what is kept says which URL it is of, and a remote given another one
begins with none.
"""

import contextlib
import json
import os
import tempfile
import time
from email.utils import parsedate_to_datetime
from http.cookies import CookieError, SimpleCookie
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlsplit

from .config import Remote
from .credentials import directory

# What is kept at the most: a balancer sets one or two.
_COOKIES = 32
_BYTES = 4096


def path_of(state_dir: str, name: str) -> str:
    return os.path.join(directory(state_dir, name), "cookies.json")


def _expires(morsel, now: float) -> Optional[float]:
    """When a cookie ends, as seconds since the epoch; None for one that says nothing of it."""
    if morsel["max-age"]:
        with contextlib.suppress(ValueError):
            return now + int(morsel["max-age"])
    if morsel["expires"]:
        with contextlib.suppress(ValueError, TypeError, OverflowError):
            return parsedate_to_datetime(morsel["expires"].replace("-", " ")).timestamp()
    return None


class Cookies:
    """What the server of one remote set, as it was kept and as it answers."""

    def __init__(self, remote: Remote, state_dir: str):
        self._url = remote.url
        self._host = (urlsplit(remote.address.base).hostname or "").lower()
        self._secure = remote.address.scheme == "https"
        self._path = path_of(state_dir, remote.name)
        self._kept: Dict[str, Dict[str, Any]] = {}
        for one in self._read():
            self._kept[one["name"]] = one

    def _read(self) -> List[Dict[str, Any]]:
        try:
            with open(self._path, encoding="utf-8") as f:
                data = json.load(f)
            if data["url"] != self._url:
                return []
            return [
                {
                    "name": str(one["name"]),
                    "value": str(one["value"]),
                    "path": str(one["path"]),
                    "expires": one["expires"],
                }
                for one in data["cookies"]
            ]
        except (OSError, ValueError, KeyError, TypeError):
            # None yet, or none that can be read: whoever is sent there next is a stranger, once.
            return []

    def header(self, path: str, now: Optional[float] = None) -> Optional[str]:
        """What a request of ``path`` says, or None."""
        now = time.time() if now is None else now
        said = [
            "%s=%s" % (one["name"], one["value"])
            for one in self._kept.values()
            if (one["expires"] is None or one["expires"] > now)
            and (path == one["path"] or path.startswith(one["path"].rstrip("/") + "/"))
        ]
        return "; ".join(said) or None

    def heard(self, set_cookies: Iterable[str], now: Optional[float] = None) -> None:
        """Take what an answer set, and keep it for whoever comes next. Nothing here is worth failing a command for."""
        now = time.time() if now is None else now
        before = dict(self._kept)
        for line in set_cookies:
            with contextlib.suppress(CookieError):
                for name, morsel in SimpleCookie(line).items():
                    self._take(name, morsel, now)
        if self._kept == before:
            return
        with contextlib.suppress(OSError):
            self._write()

    @property
    def leads_somewhere(self) -> bool:
        """Whether there is any: whoever has one is kept on a machine."""
        return bool(self._kept)

    def forget(self) -> None:
        """Be a stranger to the load balancer: the machine these lead to is not one to go back to."""
        self._kept = {}
        with contextlib.suppress(OSError):
            os.unlink(self._path)

    def _take(self, name: str, morsel, now: float) -> None:
        domain = morsel["domain"].lstrip(".").lower()
        if domain and domain != self._host and not self._host.endswith("." + domain):
            # Of somebody else, whom this is not the way to.
            return
        if morsel["secure"] and not self._secure:
            return
        expires = _expires(morsel, now)
        if expires is not None and expires <= now:
            self._kept.pop(name, None)
            return
        # As it was written: a value a balancer quoted is one it reads quoted.
        value = morsel.coded_value
        if len(name) + len(value) > _BYTES or (name not in self._kept and len(self._kept) >= _COOKIES):
            return
        path = morsel["path"] if morsel["path"].startswith("/") else "/"
        self._kept[name] = {"name": name, "value": value, "path": path, "expires": expires}

    def _write(self) -> None:
        where = os.path.dirname(self._path)
        os.makedirs(where, mode=0o700, exist_ok=True)
        # 'mkstemp' makes it 0600, whatever the umask.
        fd, temporary = tempfile.mkstemp(prefix=".cookies-", dir=where)
        try:
            with open(fd, "w", encoding="utf-8") as f:
                json.dump({"url": self._url, "cookies": list(self._kept.values())}, f)
            os.replace(temporary, self._path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
            raise
