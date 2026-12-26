#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The keys an issuer signs with: fetched, remembered, and fetched again when a token names one that is not among them.

An issuer replaces its keys whenever it likes and says so nowhere, so an unknown
key's name is the news that they changed. It is also what anybody can write into a
token, so such a name causes one fetch in ten seconds at most, however many ask;
and a fetch that fails leaves the keys there were, since an identity provider that
is down for a minute has not taken anybody's access back.
"""

import asyncio
import json
import logging
import ssl
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional
from urllib.parse import urlsplit

_logger = logging.getLogger("partcad_service_json_rpc.server")

# How long a set is taken as it is, and how soon another is asked for at the soonest.
FRESH_SECONDS = 300.0
AGAIN_SECONDS = 10.0
# A key set is a few kilobytes, and an issuer that answers with more is not one.
_LARGEST = 1 << 20
_FETCH_SECONDS = 10.0

DISCOVERY = "/.well-known/openid-configuration"

Fetch = Callable[[str], Awaitable[Any]]


class KeysError(RuntimeError):
    """The keys cannot be had. The message is for the server's log."""


def fetcher(ca_file: Optional[str] = None) -> Fetch:
    """What reads a document of an issuer's: over TLS, as JSON, and following nobody elsewhere."""

    async def fetch(url: str) -> Any:
        import aiohttp

        try:
            context = ssl.create_default_context(cafile=ca_file)
            timeout = aiohttp.ClientTimeout(total=_FETCH_SECONDS)
            connector = aiohttp.TCPConnector(ssl=context)
            async with aiohttp.ClientSession(timeout=timeout, connector=connector, trust_env=True) as http:
                async with http.get(url, allow_redirects=False) as response:
                    if response.status != 200:
                        raise KeysError("%s answered %d" % (url, response.status))
                    body = await response.content.read(_LARGEST + 1)
                    while not response.content.at_eof() and len(body) <= _LARGEST:
                        body += await response.content.read(_LARGEST + 1)
                    if len(body) > _LARGEST:
                        raise KeysError("%s answered with more than a key set is" % url)
                    return json.loads(body)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
            raise KeysError("%s could not be read: %s" % (url, str(e) or type(e).__name__)) from e

    return fetch


class KeySet:
    """The keys at ``url``, or, where that is None, at the address the discovery document of ``issuer`` gives."""

    def __init__(
        self,
        url: Optional[str],
        issuer: str,
        fetch: Fetch,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._url = url
        self._issuer = issuer
        self._fetch = fetch
        self._clock = clock
        self._keys: List[Dict[str, Any]] = []
        self._fetched: Optional[float] = None
        self._tried: Optional[float] = None
        self._lock = asyncio.Lock()

    async def find(self, kid: Optional[str]) -> List[Dict[str, Any]]:
        """The keys called ``kid``; all of them where a token names none."""
        if self._is_stale() or not self._named(kid):
            async with self._lock:
                # Whoever waited here finds what the one before them fetched.
                if self._is_stale() or not self._named(kid):
                    await self._renew()
        return self._named(kid)

    def _named(self, kid: Optional[str]) -> List[Dict[str, Any]]:
        return [key for key in self._keys if kid is None or key.get("kid") == kid]

    def _is_stale(self) -> bool:
        return self._fetched is None or self._clock() - self._fetched >= FRESH_SECONDS

    async def _renew(self) -> None:
        now = self._clock()
        if self._tried is not None and now - self._tried < AGAIN_SECONDS:
            return
        self._tried = now
        try:
            document = await self._fetch(self._url or await self._discover())
            keys = document.get("keys") if isinstance(document, dict) else None
            if not isinstance(keys, list):
                raise KeysError("it is no key set")
        except KeysError as e:
            _logger.warning("The keys of the issuer %s could not be fetched: %s", self._issuer, e)
            return
        # A symmetric key in a public set would be a secret everybody has.
        self._keys = [
            key
            for key in keys
            if isinstance(key, dict) and key.get("kty") in ("RSA", "EC", "OKP") and key.get("use", "sig") == "sig"
        ]
        self._fetched = now

    async def _discover(self) -> str:
        """Where the issuer says its keys are. Asked each time: it can move them too."""
        document = await self._fetch(self._issuer.rstrip("/") + DISCOVERY)
        if not isinstance(document, dict) or document.get("issuer") != self._issuer:
            raise KeysError("its discovery document is another issuer's")
        url = document.get("jwks_uri")
        if not isinstance(url, str) or urlsplit(url).scheme != "https":
            raise KeysError("its discovery document names no 'jwks_uri' over https")
        return url
