#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The object-store tier of the cache in Google Cloud Storage and in Azure Blob Storage.

What the S3 tier is ('cache_backend_s3'), over the other two clouds' own APIs: one
object for each entry, under the bucket's prefix, whose body is the entry as every tier
stores it. Both take a bearer token on a plain HTTPS request, so both are asked with
aiohttp and neither cloud's library is a dependency. Where the token comes from is
'cache_tokens'; which bucket it is, 'partcad_utils.cache_place'.
"""

import asyncio
from email.utils import formatdate
from typing import Dict, Optional, cast
from urllib.parse import quote

from partcad_utils.cache_place import AZ, Place

from . import logging as pc_logging
from . import telemetry
from .cache_backend import RemoteCacheBackend
from .cache_tokens import Tokens

GOOGLE = "https://storage.googleapis.com"
AZURE = "https://%s.blob.core.windows.net"
# The version of Blob Storage's API that is spoken: one from after bearer tokens were
# taken. A service goes on answering an old one for years.
AZURE_VERSION = "2021-12-02"

# How long a store may say nothing, and how often it is asked again when what it says is
# "not now".
SILENCE_SECONDS = 60.0
AGAIN_SECONDS = (0.2, 1.0)
_NOT_NOW = (408, 429, 500, 502, 503, 504)

_ABSENT = object()


class StoreError(Exception):
    """The store answered, and not with the entry nor with "no such entry"."""


class _Client:
    """The connections to one store, and the token it is asked with."""

    def __init__(self, session, tokens: Tokens):
        self.session = session
        self.tokens = tokens


@telemetry.instrument()
class HttpsCacheBackend(RemoteCacheBackend):
    """Cache entries as objects of Google's or Azure's, by HTTPS."""

    def __init__(self, user_config, data_type: str, place: Place) -> None:
        super().__init__(
            user_config,
            data_type,
            min_entry_size=place.min_entry_size,
            max_entry_size=place.max_entry_size,
            min_build_seconds=place.min_build_seconds,
        )
        self.name = place.scheme
        self.max_entry_size_setting = place.max_entry_size_setting
        self.writable = place.write
        self.place = place
        self._prefix = "%s%s/" % (place.prefix, data_type)
        base = place.endpoint or (AZURE % place.account if place.scheme == AZ else GOOGLE)
        if place.endpoint and place.scheme == AZ:
            # An emulator has every account at one address.
            base = "%s/%s" % (base, place.account)
        self._objects = "%s/%s/" % (base, quote(place.bucket, safe="$"))

    @property
    def client_key(self) -> tuple:
        # Every bucket of a store that is asked as the same somebody shares its connections
        # and its token.
        return (self.place.scheme, self.place.account, self.place.endpoint, self.place.command)

    @property
    def location(self) -> tuple:
        return self.client_key + (self.place.bucket, self._prefix)

    async def _open(self):
        import aiohttp

        timeout = aiohttp.ClientTimeout(total=None, sock_connect=SILENCE_SECONDS, sock_read=SILENCE_SECONDS)
        # The proxy of the environment, where there is one: the stores are on the internet.
        return _Client(aiohttp.ClientSession(timeout=timeout, trust_env=True), Tokens(self.place))

    async def _close(self, client) -> None:
        await client.session.close()

    def _headers(self, token: str, writes: bool) -> Dict[str, str]:
        headers = {"Authorization": "Bearer " + token}
        if self.place.scheme == AZ:
            headers["x-ms-version"] = AZURE_VERSION
            headers["x-ms-date"] = formatdate(usegmt=True)
            if writes:
                headers["x-ms-blob-type"] = "BlockBlob"
        if writes:
            headers["Content-Type"] = "application/octet-stream"
        return headers

    async def _ask(self, client: _Client, method: str, name: str, data: Optional[bytes] = None):
        """``(status, body, length)`` of one request, asked again where the store says "not now"."""
        import aiohttp
        from yarl import URL

        # Encoded here, and left as it is: what is made of a path on its way is another object.
        url = URL(self._objects + quote(self._prefix + name, safe="/"), encoded=True)
        token = await client.tokens.get(client.session)
        renewed = False
        for wait in (*AGAIN_SECONDS, None):
            try:
                async with client.session.request(
                    method, url, headers=self._headers(token, data is not None), data=data, allow_redirects=False
                ) as response:
                    status = response.status
                    body = await response.read() if method == "GET" and status == 200 else b""
                    length = response.headers.get("Content-Length")
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
                if wait is None:
                    raise
                await asyncio.sleep(wait)
                continue
            if status == 401 and not renewed:
                # Taken back before it ran out, or a clock that is wrong.
                renewed, token = True, await client.tokens.get(client.session, instead_of=token)
                continue
            if status in _NOT_NOW and wait is not None:
                await asyncio.sleep(wait)
                continue
            return status, body, int(length) if length and length.isdecimal() else 0
        raise StoreError("the store did not take the token")

    def _unlike(self, status: int, verb: str) -> StoreError:
        if status in (401, 403):
            self.refused(self.place.url, verb, str(status))
        return StoreError("the store answered %d" % status)

    async def _each(self, names, one, verb: str) -> dict:
        async with self.connected() as client:

            async def task_item(name: str):
                try:
                    return name, await one(client, name)
                except Exception as e:  # pylint: disable=broad-except
                    # Not a miss: nothing is known about the entry, and saying None (see
                    # 'CacheBackend._read_async') keeps it from being remembered as one.
                    pc_logging.debug("cache: %s: failed to %s '%s': %s" % (self.name, verb, name, _said(e)))
                    self.unanswered(self.place.url, e)
                    return name, None

            return dict(await asyncio.gather(*[asyncio.create_task(task_item(name)) for name in names]))

    async def _read_async(self, names: list[str]) -> dict[str, Optional[bytes]]:
        async def one(client, name):
            status, body, _ = await self._ask(client, "GET", name)
            if status == 404:
                return _ABSENT
            if status != 200:
                raise self._unlike(status, "read")
            return body

        found = await self._each(names, one, "read")
        return {name: cast(Optional[bytes], data) for name, data in found.items() if data is not _ABSENT}

    async def _contains_async(self, names: list[str]) -> dict[str, Optional[bool]]:
        async def one(client, name):
            status, _, length = await self._ask(client, "HEAD", name)
            if status == 404:
                return False
            if status != 200:
                raise self._unlike(status, "read")
            return length > 0

        return await self._each(names, one, "check")

    async def _write_async(self, items: dict[str, bytes]) -> dict[str, bool]:
        async def one(client, name):
            status, _, _ = await self._ask(client, "PUT", name, items[name])
            if status not in (200, 201):
                raise self._unlike(status, "write")
            return True

        return {name: True for name, stored in (await self._each(items, one, "store")).items() if stored}


def _said(error: Exception) -> str:
    return str(error) or type(error).__name__
