#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The cache of a remote, read by a workspace on this machine: what ``pc remote use`` writes beside the remote itself.

A server that keeps its cache in a bucket says which (``server.info``), and what is built
here for a workspace given to that server is looked for there first. Read, and never
written: whoever can write a bucket is trusted by everybody who reads it, and that is the
server (``docs/design/server.md``, section 13.2).
"""

import asyncio
import importlib.util
from typing import Any, Dict, List, Optional

from partcad_client.client import RemoteError
from partcad_utils import cache_place
from partcad_utils.cache_place import AZ, GS, S3, Place

from .config import Remote
from .status import _with

# What of a workspace's settings is the cache of its remote.
OPTIONS = ("cacheBucket", "cacheBucketRegion", "cacheBucketEndpointUrl", "cacheBucketWrite", "cacheBucketProfile")

_LOGIN = {
    S3: "'aws sso login', or whichever way you are somebody to AWS",
    GS: "'gcloud auth application-default login'",
    AZ: "'az login'",
}


def of(remote: Remote, state_dir: str) -> Optional[Place]:
    """The bucket the server of ``remote`` has its cache in, None where it has none; asked of the server."""
    if remote.address.scheme == "ssh":
        return None
    _, (info,) = asyncio.run(_with(remote, state_dir, [("server.info", {})]))
    return told(remote, info)


def told(remote: Remote, info: Any) -> Optional[Place]:
    """The same, of an answer that is here already."""
    said = info.get("cache") if isinstance(info, dict) else None
    if not said:
        return None
    try:
        return cache_place.told_by_a_server(said)
    except ValueError as e:
        raise RemoteError("The cache of the remote '%s' is not used: %s" % (remote.name, e)) from e


def settings(place: Place, profile: Optional[str] = None) -> Dict[str, Any]:
    """What a workspace that reads ``place`` says in its settings."""
    if profile and place.scheme != S3:
        raise RemoteError("The cache is %s: a profile is what AWS calls somebody" % place.url)
    return {
        "cacheBucket": place.url,
        "cacheBucketRegion": place.region or None,
        "cacheBucketEndpointUrl": place.endpoint or None,
        "cacheBucketWrite": False,
        "cacheBucketProfile": profile or None,
    }


def advice(place: Place) -> List[str]:
    """What it takes to read ``place`` that ``pc remote login`` does not give."""
    said = ["Reading it needs a login of yours to that cloud, with the right to read it: %s" % _LOGIN[place.scheme]]
    if place.scheme == S3 and importlib.util.find_spec("aioboto3") is None:
        said.append("And this PartCAD cannot read S3 yet: pip install 'partcad[aws]'")
    said.append("'pc healthcheck --filters cache' says whether it can be read")
    return said
