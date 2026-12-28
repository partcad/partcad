#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which bucket the cache's furthest tier is, and how it is used: 'cacheBucket', or the older 'cacheS3*'.

'cacheBucket' names the place as a URL, whichever cloud it is in:

    s3://<bucket>/<prefix>
    gs://<bucket>/<prefix>
    az://<account>/<container>/<prefix>

The 'cacheS3*' options are the older spelling of the first of these and mean what
they always did. One tier either way: there is one furthest place.

Here, and not beside the tier ('partcad.cache_backend'), because who names the place is
not only who reads it: a server says which bucket is its cache, and 'pc remote use' has a
workspace of another machine read it.
"""

import re
import shlex
from typing import Any, Dict, NamedTuple, Optional, Tuple
from urllib.parse import urlsplit

from . import logging as pc_logging
from .server_protocol import is_loopback

S3 = "s3"
GS = "gs"
AZ = "az"

# What a store takes for a name, more or less: enough that one cannot be a piece of
# somebody else's URL, or an option. The store itself says the rest.
_BUCKET = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{1,221}")
_ACCOUNT = re.compile(r"[a-z0-9]{3,24}")
_CONTAINER = re.compile(r"\$root|\$web|[a-z0-9](?:-?[a-z0-9]){2,62}")
_PREFIX = re.compile(r"[A-Za-z0-9!_.*'()/=+@:,-]*")

_FORMS = "'s3://<bucket>/<prefix>', 'gs://<bucket>/<prefix>' or 'az://<account>/<container>/<prefix>'"


class Place(NamedTuple):
    """One bucket and what is said of it, whichever options said so."""

    scheme: str
    # The bucket; of Azure's, the container.
    bucket: str
    # What every object's name begins with: empty, or ending in a slash.
    prefix: str = ""
    # Azure's storage account.
    account: str = ""
    region: str = ""
    endpoint: str = ""
    # Google's and Azure's: a command that prints a token.
    command: Tuple[str, ...] = ()
    write: bool = True
    min_entry_size: int = 0
    max_entry_size: int = 0
    min_build_seconds: float = 0.0
    # The option that says how large an entry may be, for a message that says one was too large.
    max_entry_size_setting: str = "cacheBucketMaxEntrySize"

    @property
    def url(self) -> str:
        return "%s://%s%s/%s" % (self.scheme, self.account + "/" if self.account else "", self.bucket, self.prefix)

    @property
    def where(self) -> tuple:
        """What tells one place from another."""
        return (self.scheme, self.account, self.bucket, self.prefix, self.endpoint)

    def said(self) -> Dict[str, str]:
        """What a server says of it, and a configuration of a remote's: 'told_by_a_server' reads it back."""
        said = {"url": self.url, "region": self.region, "endpointUrl": self.endpoint}
        return {key: value for key, value in said.items() if value}


def parse(url: str) -> Place:
    """The place a 'cacheBucket' names, or ValueError saying what is wrong with it."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError as e:
        raise ValueError("cacheBucket is no URL: %s" % e) from e
    scheme = parts.scheme.lower()
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        # Not quoted: what is there may be a key, or a shared access signature.
        raise ValueError(
            "cacheBucket has more in it than a place: a credential is never put in the URL (see "
            "'cacheBucketCredentialCommand')"
        )
    if scheme not in (S3, GS, AZ) or port is not None:
        raise ValueError("cacheBucket is '%s', and has to be %s" % (url, _FORMS))
    # As it was written, and not as 'hostname' lowers it.
    host, path, account = parts.netloc, parts.path.strip("/"), ""
    if scheme == AZ:
        account = host
        host, _, path = path.partition("/")
        if not _ACCOUNT.fullmatch(account) or not _CONTAINER.fullmatch(host):
            raise ValueError("cacheBucket is '%s', and one of Azure's is 'az://<account>/<container>/<prefix>'" % url)
    elif not _BUCKET.fullmatch(host):
        raise ValueError("cacheBucket is '%s', and has to be %s" % (url, _FORMS))
    segments = path.split("/") if path else []
    if not _PREFIX.fullmatch(path) or any(segment in ("", ".", "..") for segment in segments):
        # '..' is taken out of a URL on its way, and what is left is another place.
        raise ValueError("cacheBucket is '%s', whose prefix is no name an object could begin with" % url)
    return Place(scheme, host, path + "/" if path else "", account)


def _command(value) -> Tuple[str, ...]:
    if not value:
        return ()
    if isinstance(value, str):
        return tuple(shlex.split(value))
    if isinstance(value, (list, tuple)) and all(isinstance(word, str) for word in value):
        return tuple(value)
    raise ValueError("cacheBucketCredentialCommand has to be a command, or a list of its words")


def _endpoint(url: str, scheme: str) -> str:
    """Where a store is asked in place of the cloud's own address; a token is sent nowhere in the clear."""
    if not url or scheme == S3:
        # Its requests are signed, and boto3 has always taken any.
        return url
    parts = urlsplit(url)
    if parts.scheme != "https" and not (parts.scheme == "http" and is_loopback(parts.hostname or "")):
        raise ValueError("cacheBucketEndpointUrl has to be 'https://': a token is sent there")
    return url.rstrip("/")


def _older(user_config) -> Optional[Place]:
    """The place 'cacheS3*' name, or None where that tier is off."""
    if not getattr(user_config, "cache_s3", False):
        return None
    if not user_config.cache_s3_bucket:
        raise ValueError("cacheS3Bucket is not set, but cacheS3 is enabled")
    prefix = user_config.cache_s3_prefix or ""
    return Place(
        S3,
        user_config.cache_s3_bucket,
        prefix if not prefix or prefix.endswith("/") else prefix + "/",
        region=user_config.cache_s3_region or "",
        endpoint=user_config.cache_s3_endpoint_url or "",
        min_entry_size=user_config.cache_s3_min_entry_size,
        max_entry_size=user_config.cache_s3_max_entry_size,
        min_build_seconds=getattr(user_config, "cache_s3_min_build_time", 0.0),
        max_entry_size_setting="cacheS3MaxEntrySize",
    )


def told_by_a_server(said) -> Place:
    """The place a server says its cache is, checked before anything of this machine's is pointed there; or ValueError.

    A server is not this machine's user. What it may name is a bucket, and for S3 the
    address of something that speaks its API: a request there is signed, and what is
    signed is of no use to anybody else. The other two are sent a token -- the user's own
    login to that cloud, where that is what they have -- so they are asked at their
    cloud's address and at no other.
    """
    if not isinstance(said, dict) or not isinstance(said.get("url"), str):
        raise ValueError("what it says of its cache is no place")
    found = parse(said["url"])
    region, endpoint = said.get("region") or "", said.get("endpointUrl") or ""
    if not isinstance(region, str) or not re.fullmatch(r"[A-Za-z0-9-]{0,64}", region) or not isinstance(endpoint, str):
        raise ValueError("what it says of its cache is no place")
    if endpoint and found.scheme != S3:
        raise ValueError("its cache is at an address of its own, where your login to that cloud would be sent")
    parts = urlsplit(endpoint)
    if endpoint and (parts.scheme != "https" or parts.username is not None or parts.query or parts.fragment):
        raise ValueError(
            "its cache is not reached over TLS (%s), and whoever is between could answer for it: set "
            "'cacheBucketEndpointUrl' yourself if you trust that network"
            % endpoint.partition("?")[0].rpartition("@")[2]
        )
    return found._replace(region=region, endpoint=endpoint.rstrip("/"), write=False)


def _of_the_remote(user_config) -> Tuple[Optional[Place], bool]:
    """The cache of the remote this workspace uses, and whether it is what is read here.

    Only a client's configuration has one, which followed a workspace: a server writes a
    cache of its own, and a daemon is handed what its client resolved (:func:`handed_over`).
    """
    ask = getattr(user_config, "cache_of_the_remote", None)
    said, name, wanted = ask() if ask is not None else (None, None, False)
    if not said:
        return None, False
    try:
        return told_by_a_server(said), wanted
    except ValueError as e:
        message = "The cache of the remote '%s' is not used: %s" % (name, e)
        pc_logging.warning_once(("cache-of-a-remote", name, str(e)), message)
        return None, False


def told(user_config) -> Optional[Place]:
    """The cache the remote of this workspace is said to have, read here or not; None where none is said."""
    return _of_the_remote(user_config)[0]


def configured(user_config) -> bool:
    """Whether anything says there is such a tier; what it says may still be wrong ('place')."""
    theirs, wanted = _of_the_remote(user_config)
    own = bool(getattr(user_config, "cache_bucket", "") or getattr(user_config, "cache_s3", False))
    if theirs is None or wanted or not own:
        return own or wanted
    try:
        return place(user_config) is not None
    except ValueError:
        return True


def place(user_config) -> Optional[Place]:
    """The place the configuration names, None where it names none; ValueError where what it says is wrong.

    Of a workspace that uses a remote with a cache, that one: read here, and never
    written, whatever a file says, since it is its server's.
    """
    theirs, wanted = _of_the_remote(user_config)
    if theirs is not None and wanted:
        # A command that prints a token is of the bucket it was said beside.
        command = "" if user_config.cache_bucket else user_config.cache_bucket_credential_command
        return theirs._replace(
            command=_command(command),
            min_entry_size=user_config.cache_bucket_min_entry_size,
            max_entry_size=user_config.cache_bucket_max_entry_size,
            min_build_seconds=user_config.cache_bucket_min_build_time,
        )
    found = _own(user_config)
    if found is None or theirs is None or found.where != theirs.where:
        return found
    # The remote's by another way in: read alone, and not at all where it is to be left alone.
    return None if user_config.remote_no_cache else found._replace(write=False)


def handed_over(user_config) -> Dict[str, Any]:
    """What a client's configuration says of the bucket, for the daemon it asks ('UserConfig.to_dict').

    As options, and each of them where there is a bucket: the daemon reads the user's own
    file under what it is sent, and an option left out would be one of another bucket.
    """
    if _of_the_remote(user_config)[0] is None:
        if not getattr(user_config, "cache_bucket", ""):
            return {}
        return {
            "cacheS3": bool(user_config.cache_s3),
            "cacheBucketRegion": user_config.cache_bucket_region or "",
            "cacheBucketEndpointUrl": user_config.cache_bucket_endpoint_url or "",
            "cacheBucketCredentialCommand": user_config.cache_bucket_credential_command or "",
        }
    try:
        found = place(user_config)
    except ValueError:
        # Of the user's own, which the daemon says as well.
        return {}
    return {
        "cacheBucket": found.url if found is not None else "",
        "cacheS3": False,
        "cacheBucketWrite": found is not None and found.write,
        "cacheBucketRegion": found.region if found is not None else "",
        "cacheBucketEndpointUrl": found.endpoint if found is not None else "",
        "cacheBucketCredentialCommand": list(found.command) if found is not None and found.command else "",
    }


def _own(user_config) -> Optional[Place]:
    url = getattr(user_config, "cache_bucket", "")
    if not url:
        return _older(user_config)
    found = parse(url)
    found = found._replace(
        region=user_config.cache_bucket_region or "",
        endpoint=_endpoint(user_config.cache_bucket_endpoint_url or "", found.scheme),
        command=_command(user_config.cache_bucket_credential_command),
        write=user_config.cache_bucket_write,
        min_entry_size=user_config.cache_bucket_min_entry_size,
        max_entry_size=user_config.cache_bucket_max_entry_size,
        min_build_seconds=user_config.cache_bucket_min_build_time,
    )
    try:
        older = _older(user_config)
    except ValueError:
        # Of a tier that is not used.
        older = None
    if older is not None and older.where != found.where:
        message = "The cache is in two places at once: 'cacheBucket' (%s) is used, and 'cacheS3' (%s) is not" % (
            found.url,
            older.url,
        )
        pc_logging.warning_once(("cache-two-places", found.where, older.where), message)
    return found
