#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The object-store tier of the cache in Amazon S3, and in whatever speaks its API.

What 'cacheBucket: s3://...' names, and the older 'cacheS3' ('partcad_utils.cache_place'); the
other clouds' are in 'cache_backend_https'.

The furthest tier and the slowest, but the one that keeps what the others lose:
a memcached server evicts under pressure and a developer's cache directory goes
away with the machine, while a bucket holds a build's geometry for as long as
its lifecycle policy says. It is what a CI fleet warms and a new checkout reads
from before building anything itself.

One object per entry, at '<prefix><data type>/<name>'. The body is the entry as
every other tier stores it - for a shape, the zstd-compressed BREP frame - so
S3 receives exactly the bytes the core already holds, with no copy, no base64
and no transfer encoding of our own. 'cacheBucketEndpointUrl' points the client at
something other than AWS, which is both how a MinIO or Ceph deployment is used
and how the tests drive it against a mock server.

The client library ('aioboto3') is an optional extra: pip install
'partcad[aws]'.
"""

import asyncio
from typing import Optional, cast

from partcad_utils.cache_place import Place
from partcad_utils.credential_command import CredentialError

from . import logging as pc_logging
from . import telemetry
from .cache_backend import RemoteCacheBackend, missing_dependency

# The errors S3 answers a missing object with. Both are ordinary cache misses,
# not failures: a HEAD-less GET says NoSuchKey, and a bucket the caller may not
# list says 404.
_MISS_CODES = ("NoSuchKey", "404", "NoSuchBucket")

# botocore's own ways of saying that it found nobody to sign as, or somebody whose
# login has run out. By name: it is not a dependency of the module that imports this.
_NOBODY = (
    "NoCredentialsError",
    "PartialCredentialsError",
    "CredentialRetrievalError",
    "TokenRetrievalError",
    "SSOTokenLoadError",
    "UnauthorizedSSOTokenError",
)

# What a lookup answered "no such object" with, before the answer is put
# together: absent from it, as a miss is everywhere else.
_ABSENT = object()


@telemetry.instrument()
class S3CacheBackend(RemoteCacheBackend):
    """Cache entries as S3 objects under a configured bucket and prefix."""

    name = "s3"

    def __init__(self, user_config, data_type: str, place: Place) -> None:
        super().__init__(
            user_config,
            data_type,
            min_entry_size=place.min_entry_size,
            max_entry_size=place.max_entry_size,
            min_build_seconds=place.min_build_seconds,
        )
        self.max_entry_size_setting = place.max_entry_size_setting
        self.writable = place.write
        self.place = place
        try:
            import aioboto3
        except ImportError:
            raise missing_dependency(place.url, "aioboto3", "aws")

        self.bucket = place.bucket
        self._prefix = "%s%s/" % (place.prefix, data_type)
        self._client_kwargs = _client_kwargs(place)
        # The session is not bound to a loop and caches the loaded service
        # model, so keeping it is what makes opening a client cheap.
        try:
            self._session = aioboto3.Session(**({"profile_name": place.profile} if place.profile else {}))
        except Exception as e:
            # Of botocore's own kinds, one of which is that there is no such profile.
            raise ValueError("there is no AWS profile '%s' here: %s" % (place.profile, e)) from e

    @property
    def client_key(self) -> tuple:
        # The bucket is a parameter of each request, not of the client, so
        # every bucket and every data type at one endpoint shares one client:
        # one connection pool, and one TLS handshake per connection in it for
        # the life of the process.
        return ("s3", self.place.profile) + tuple(sorted(self._client_kwargs.items()))

    @property
    def location(self) -> tuple:
        return self.client_key + (self.bucket, self._prefix)

    def _key(self, name: str) -> str:
        return self._prefix + name

    def _told(self, error: Exception, verb: str) -> None:
        """Say once what is wrong with who this machine is to the store, where that is what is wrong."""
        response = getattr(error, "response", None)
        if isinstance(response, dict):
            status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if status in (401, 403):
                self.refused(self.place.url, verb, str(response.get("Error", {}).get("Code") or status))
        elif type(error).__name__ in _NOBODY:
            self.unanswered(self.place.url, CredentialError(str(error)))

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
                    self._told(e, "read")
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
                    self._told(e, "read")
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
                    self._told(e, "write")
                    return name, False

            results = await asyncio.gather(*[asyncio.create_task(task_item(n, v)) for n, v in items.items()])
        return {name: ok for name, ok in results if ok}


def _client_kwargs(place: Place) -> dict:
    """The client options the user configured, leaving the rest to boto3.

    Anything not set here falls through to the standard AWS resolution chain -
    environment, profile, instance role - so a deployment that already has
    credentials needs nothing but the bucket name.
    """
    kwargs = {}
    if place.endpoint:
        kwargs["endpoint_url"] = place.endpoint
    if place.region:
        kwargs["region_name"] = place.region
    return kwargs


def _is_miss(error: Exception) -> bool:
    """Whether an S3 error means 'no such entry' rather than a real failure."""
    response = getattr(error, "response", None)
    if not isinstance(response, dict):
        return False
    code = str(response.get("Error", {}).get("Code", ""))
    status = str(response.get("ResponseMetadata", {}).get("HTTPStatusCode", ""))
    return code in _MISS_CODES or status == "404"
