#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The object-store tier of the cache ('cacheS3').

The furthest tier and the slowest, but the one that keeps what the others lose:
a memcached server evicts under pressure and a developer's cache directory goes
away with the machine, while a bucket holds a build's geometry for as long as
its lifecycle policy says. It is what a CI fleet warms and a new checkout reads
from before building anything itself.

One object per entry, at '<prefix><data type>/<name>'. The body is the entry as
every other tier stores it - for a shape, the zstd-compressed BREP frame - so
S3 receives exactly the bytes the core already holds, with no copy, no base64
and no transfer encoding of our own. 'cacheS3EndpointUrl' points the client at
something other than AWS, which is both how a MinIO or Ceph deployment is used
and how the tests drive it against a mock server.

The client library ('aioboto3') is an optional extra: pip install
'partcad[aws]'.
"""

import asyncio
from typing import Optional, cast

from . import logging as pc_logging
from . import telemetry
from .cache_backend import RemoteCacheBackend, missing_dependency

# The errors S3 answers a missing object with. Both are ordinary cache misses,
# not failures: a HEAD-less GET says NoSuchKey, and a bucket the caller may not
# list says 404.
_MISS_CODES = ("NoSuchKey", "404", "NoSuchBucket")

# What a lookup answered "no such object" with, before the answer is put
# together: absent from it, as a miss is everywhere else.
_ABSENT = object()


@telemetry.instrument()
class S3CacheBackend(RemoteCacheBackend):
    """Cache entries as S3 objects under a configured bucket and prefix."""

    name = "s3"
    max_entry_size_setting = "cacheS3MaxEntrySize"

    def __init__(self, user_config, data_type: str) -> None:
        super().__init__(
            user_config,
            data_type,
            min_entry_size=user_config.cache_s3_min_entry_size,
            max_entry_size=user_config.cache_s3_max_entry_size,
            min_build_seconds=getattr(user_config, "cache_s3_min_build_time", 0.0),
        )
        try:
            import aioboto3
        except ImportError:
            raise missing_dependency("cacheS3", "aioboto3", "aws")

        self.bucket = user_config.cache_s3_bucket
        if not self.bucket:
            raise ValueError("cacheS3Bucket is not set, but cacheS3 is enabled")
        prefix = user_config.cache_s3_prefix or ""
        if prefix and not prefix.endswith("/"):
            prefix += "/"
        self._prefix = "%s%s/" % (prefix, data_type)
        self._client_kwargs = _client_kwargs(user_config)
        # The session is not bound to a loop and caches the loaded service
        # model, so keeping it is what makes opening a client cheap.
        self._session = aioboto3.Session()

    @property
    def client_key(self) -> tuple:
        # The bucket is a parameter of each request, not of the client, so
        # every bucket and every data type at one endpoint shares one client:
        # one connection pool, and one TLS handshake per connection in it for
        # the life of the process.
        return ("s3",) + tuple(sorted(self._client_kwargs.items()))

    @property
    def location(self) -> tuple:
        return self.client_key + (self.bucket, self._prefix)

    def _key(self, name: str) -> str:
        return self._prefix + name

    async def _open(self):
        # An aioboto3 client is an async context manager over an HTTP session,
        # entered here and exited in '_close()' - both on the I/O loop, which
        # is the one loop the session's connections ever belong to.
        context = self._session.client("s3", **self._client_kwargs)
        return context, await context.__aenter__()

    async def _close(self, client) -> None:
        context, _ = client
        await context.__aexit__(None, None, None)

    async def _read_async(self, names: list[str]) -> dict[str, Optional[bytes]]:
        async with self.connected() as (_, client):

            async def task_item(name: str):
                try:
                    response = await client.get_object(Bucket=self.bucket, Key=self._key(name))
                except Exception as e:
                    if _is_miss(e):
                        return name, _ABSENT
                    pc_logging.debug("cache: %s: failed to read '%s': %s" % (self.name, name, e))
                    # Not a miss: nothing is known about the entry, and saying
                    # None (see 'CacheBackend._read_async') keeps it from being
                    # remembered as one.
                    return name, None
                async with response["Body"] as body:
                    return name, await body.read()

            results = await asyncio.gather(*[asyncio.create_task(task_item(name)) for name in names])
        return {name: cast(Optional[bytes], data) for name, data in results if data is not _ABSENT}

    async def _contains_async(self, names: list[str]) -> dict[str, Optional[bool]]:
        # HEAD, not GET: this tier is the furthest away and the one a shape is
        # biggest on, so downloading an object to find out that it is there is
        # exactly what an existence check exists to avoid.
        async with self.connected() as (_, client):

            async def task_item(name: str):
                try:
                    response = await client.head_object(Bucket=self.bucket, Key=self._key(name))
                except Exception as e:
                    if _is_miss(e):
                        return name, False
                    pc_logging.debug("cache: %s: failed to check '%s': %s" % (self.name, name, e))
                    # As for a read: not known, rather than not there.
                    return name, None
                return name, int(response.get("ContentLength", 0)) > 0

            results = await asyncio.gather(*[asyncio.create_task(task_item(name)) for name in names])
        return dict(results)

    async def _write_async(self, items: dict[str, bytes]) -> dict[str, bool]:
        async with self.connected() as (_, client):

            async def task_item(name: str, value: bytes):
                try:
                    await client.put_object(Bucket=self.bucket, Key=self._key(name), Body=value)
                    return name, True
                except Exception as e:
                    pc_logging.debug("cache: %s: failed to store '%s': %s" % (self.name, name, e))
                    return name, False

            results = await asyncio.gather(*[asyncio.create_task(task_item(n, v)) for n, v in items.items()])
        return {name: ok for name, ok in results if ok}


def _client_kwargs(user_config) -> dict:
    """The client options the user configured, leaving the rest to boto3.

    Anything not set here falls through to the standard AWS resolution chain -
    environment, profile, instance role - so a deployment that already has
    credentials needs nothing but the bucket name.
    """
    kwargs = {}
    if user_config.cache_s3_endpoint_url:
        kwargs["endpoint_url"] = user_config.cache_s3_endpoint_url
    if user_config.cache_s3_region:
        kwargs["region_name"] = user_config.cache_s3_region
    return kwargs


def _is_miss(error: Exception) -> bool:
    """Whether an S3 error means 'no such entry' rather than a real failure."""
    response = getattr(error, "response", None)
    if not isinstance(response, dict):
        return False
    code = str(response.get("Error", {}).get("Code", ""))
    status = str(response.get("ResponseMetadata", {}).get("HTTPStatusCode", ""))
    return code in _MISS_CODES or status == "404"
