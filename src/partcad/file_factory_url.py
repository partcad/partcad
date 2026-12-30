#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2024-04-17
#
# Licensed under Apache License, Version 2.0.
#

import asyncio
import os
import typing

import aiofiles
import aiohttp

from partcad_utils import net_retry
from partcad_utils.logging import debug
from partcad_utils.utils import redacted_url

from . import telemetry
from .file_factory import FileFactory
from .runtime import with_urls_redacted

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project

# How long a server may say nothing, before its answer or in the middle of it.
# aiohttp bounds only the whole download (five minutes), and a download ended by
# that is not told from one that was slow all along; one that went quiet is, and
# is asked for again. Under the five minutes a client waits for the daemon.
STALL_SECONDS = 120


def _retries(error: aiohttp.ClientError) -> int:
    """How many times a download that ended in 'error' is worth asking for again (see 'net_retry')."""
    if isinstance(error, aiohttp.ClientResponseError):
        return net_retry.RETRIES if error.status in net_retry.PASSING_STATUSES else 0
    if isinstance(error, aiohttp.ConnectionTimeoutError):
        return net_retry.UNANSWERED_RETRIES
    if isinstance(error, aiohttp.ClientConnectorError):
        # Nothing was reached: refused, or given up on by the system before 'sock_connect' was over, as Windows does
        # (WinError 121, which Python makes no 'TimeoutError' of, is how its event loop may say so).
        reason = error.os_error
        unanswered = isinstance(reason, TimeoutError) or getattr(reason, "winerror", None) == 121
        return net_retry.UNANSWERED_RETRIES if unanswered else 0
    if isinstance(error, (aiohttp.ClientOSError, aiohttp.ServerConnectionError, aiohttp.ClientPayloadError)):
        return net_retry.RETRIES
    return 0


def _again(url: str, attempt: int, error: aiohttp.ClientError):
    """'net_retry.again' for this URL, saying nothing of a password or a token in it or in one it redirected to."""
    return net_retry.again(
        "Downloading %s" % redacted_url(url), attempt, with_urls_redacted(str(error)), _retries(error)
    )


async def _fetch(url: str) -> bytes:
    """What the URL answers with, asked for once."""
    timeout = aiohttp.ClientTimeout(total=300, sock_connect=30, sock_read=STALL_SECONDS)
    # 'trust_env' is what makes aiohttp read HTTPS_PROXY/HTTP_PROXY and
    # NO_PROXY out of the environment. It is off by default, which makes
    # this the one downloader in PartCAD that ignores them: libgit2 is
    # asked for the same thing explicitly (project_factory_git._clone
    # passes proxy=True) and 'requests' does it on its own (the tar
    # transport). On a machine whose only route out is a proxy that
    # difference is invisible until it bites -- the package's git and tar
    # imports succeed and every 'fileFrom: url' download hangs until it
    # times out, with nothing saying why.
    async with aiohttp.ClientSession(trust_env=True, timeout=timeout) as session:
        r = await session.get(url)
        # A 404 answers with a page, not with nothing. Without this the body
        # of that page is written out as the file, and everything downstream
        # treats it as the real one: the object fails later with a baffling
        # parse error, and 'pc add' would pin the hash of an error page.
        r.raise_for_status()
        return await r.read()


@telemetry.instrument()
class FileFactoryUrl(FileFactory):
    url: typing.Optional[str] = None

    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config):
        super().__init__(ctx, source_project, target_project, config)

        # 'fileUrl' is what this factory exists for, so say which object is
        # missing it. Left to itself this is a bare KeyError with a traceback
        # and no hint of which declaration in 'partcad.yaml' is at fault.
        if "fileUrl" not in config:
            raise Exception("ERROR: '%s' declares 'fileFrom: url' but no 'fileUrl'" % config.get("name", "<unnamed>"))
        self.url = config["fileUrl"]

    async def _download(self, path):
        assert self.url is not None
        debug("Downloading file from %s to %s" % (self.url, path))

        dirs = os.path.dirname(path)
        if dirs != "" and not os.path.exists(dirs):
            os.makedirs(dirs)

        attempt = 0
        while True:
            try:
                content = await _fetch(self.url)
                break
            except aiohttp.ClientError as e:
                patience = _again(self.url, attempt, e)
                if patience is None:
                    raise
            await asyncio.sleep(patience)
            attempt += 1

        async with aiofiles.open(path, "wb") as f:
            await f.write(content)
