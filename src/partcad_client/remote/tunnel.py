#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The connection to a server, as bytes: a WebSocket, or ``ssh`` running the service on the host.

Both carry exactly what the daemon's socket carries (sections 5.3 and 10.2 of
``docs/design/server.md``). A coroutine each, because one of them is what a client's
own call goes over (:mod:`.link`) and many of them are what a forwarder holds
(:mod:`.forwarder`).

A server that cannot be used is a :class:`~partcad_client.client.RemoteError` naming
the remote and what to do about it, whichever of the ways there are to be turned away.
"""

import asyncio
import contextlib
import shlex
import ssl
import subprocess
import sys
from typing import Optional
from urllib.parse import quote, unquote

import aiohttp

from partcad_client.client import RemoteError
from partcad_utils.server_protocol import (
    CLOSE_CREDENTIAL_EXPIRED,
    CLOSE_RESTARTING,
    PROTOCOL,
    PROTOCOL_HEADER,
    PROTOCOL_MAXIMUM,
    PROTOCOL_MINIMUM,
    SERVER_VERSION_HEADER,
    WORKSPACE_ROOT_HEADER,
)

from .config import MTLS, Remote
from .cookies import Cookies
from .credentials import Credential, credential_for

# How long a server has to take the connection. It starts the workspace's daemon
# before it does, which on a cold machine takes a while.
CONNECT_SECONDS = 120.0
# What a network is given to be there at all.
REACH_SECONDS = 15.0


class Unavailable(RemoteError):
    """Nobody serves there right now, which may pass: a server that is starting, or one a load balancer has none for."""


class NotLoggedIn(RemoteError):
    """The server does not take the credential it was sent."""


def _said(remote: Remote) -> str:
    return "the remote '%s' (%s)" % (remote.name, remote.url)


def ssl_context(remote: Remote) -> Optional[ssl.SSLContext]:
    """How ``remote``'s certificate is verified: as every other one, and by ``caFile`` where it names an authority."""
    if remote.address.scheme != "https":
        return None
    try:
        context = ssl.create_default_context(cafile=remote.ca_file)
        if remote.auth_type == MTLS:
            context.load_cert_chain(remote.auth["certFile"], remote.auth["keyFile"])
        return context
    except (OSError, ssl.SSLError) as e:
        raise RemoteError(
            "A certificate the remote '%s' names cannot be used (%s): %s"
            % (remote.name, ", ".join(filter(None, (remote.ca_file, remote.auth.get("certFile")))), e)
        ) from e


def session(remote: Remote) -> aiohttp.ClientSession:
    """An HTTP session that reaches ``remote``: through its socket, or as this machine's proxies say."""
    # What a balancer sets is kept by 'cookies', and by nobody besides.
    jar = aiohttp.DummyCookieJar()
    if remote.address.scheme == "unix":
        if not hasattr(asyncio.AbstractEventLoop, "create_unix_connection") or sys.platform == "win32":
            raise RemoteError("The remote '%s' is a unix socket, and this machine has none" % remote.name)
        return aiohttp.ClientSession(
            connector=aiohttp.UnixConnector(path=remote.address.path), cookie_jar=jar, trust_env=False
        )
    context = ssl_context(remote)
    connector = aiohttp.TCPConnector(ssl=context) if context is not None else None
    # A proxy is for what is elsewhere: 'http' is this machine alone.
    return aiohttp.ClientSession(connector=connector, cookie_jar=jar, trust_env=remote.address.scheme == "https")


def headers(credential: Optional[Credential]) -> dict:
    sent = {PROTOCOL_HEADER: str(PROTOCOL)}
    if credential is not None:
        sent["Authorization"] = "Bearer " + credential.token
    return sent


def refused(remote: Remote, status: int, answered) -> RemoteError:
    """What an answer that was no upgrade says, and what to do about it."""
    who = _said(remote)
    if status == 401:
        return NotLoggedIn(
            "Not logged in to %s: it does not take the credential it was sent. 'pc remote login %s' takes another"
            % (who, remote.name)
        )
    if status == 403:
        return RemoteError(
            "%s refused the request: it does not know itself by that name ('serverNames' in its configuration)"
            % who.capitalize()
        )
    if status == 404:
        return RemoteError(
            "There is no workspace '%s' for you on %s; 'pc remote status %s' lists the ones there are"
            % (remote.workspace, who, remote.name)
        )
    if status == 426:
        theirs = answered.get("Upgrade-Range") or answered.get(PROTOCOL_HEADER) or "another"
        return RemoteError(
            "%s does not speak this client's protocol: it speaks %s, and this PartCAD %s. The older of the two has to "
            "be upgraded" % (who.capitalize(), theirs, _range(PROTOCOL_MINIMUM, PROTOCOL_MAXIMUM))
        )
    if status == 429:
        wait = answered.get("Retry-After")
        return RemoteError(
            "%s was sent too many wrong credentials from here, and answers nobody of this address%s"
            % (who.capitalize(), " for %s s" % wait if wait else " for a while")
        )
    if status in (502, 503, 504):
        wait = answered.get("Retry-After")
        return Unavailable(
            "%s cannot serve the workspace '%s' now (%d)%s; its log says why"
            % (who.capitalize(), remote.workspace, status, ", try again in %s s" % wait if wait else "")
        )
    return RemoteError(
        "%s answered %d, which is not a PartCAD server's answer: something in front of it may want a person to log in, "
        "or the URL is another service's" % (who.capitalize(), status)
    )


def _range(least, most) -> str:
    return "%s to %s" % (least, most) if least != most else str(least)


class WebSocketTunnel:
    """A tunnel to one workspace of a server, or with no workspace to the server itself."""

    def __init__(self, http, ws, remote: Remote, credential: Optional[Credential] = None):
        self._credential = credential
        self._http = http
        self._ws = ws
        self._remote = remote
        answered = ws._response.headers  # aiohttp offers no other way to them
        self.version = answered.get(SERVER_VERSION_HEADER)
        self.root = unquote(answered.get(WORKSPACE_ROOT_HEADER) or "")

    @classmethod
    async def open(
        cls,
        remote: Remote,
        state_dir: str,
        workspace: Optional[str],
        credential: Optional[Credential] = None,
        stranger: bool = False,
    ) -> "WebSocketTunnel":
        """``credential`` is one to try; left out, it is the one this remote has.

        ``stranger`` for a connection that is to reach whichever machine the load balancer
        would choose for somebody new.
        """
        if credential is None:
            # Off the loop: it can run a command.
            loop = asyncio.get_running_loop()
            credential = await loop.run_in_executor(None, credential_for, remote, state_dir)
        path = "/v1/connect" + ("" if workspace is None else "/" + quote(workspace, safe=""))
        sent = headers(credential)
        # Nowhere to keep one is a credential being tried, which is nobody's connection yet.
        cookies = Cookies(remote, state_dir) if state_dir else None
        if stranger and cookies is not None:
            cookies.forget()
        cookie = cookies.header(path) if cookies is not None else None
        if cookie is not None:
            # Whichever machine it was that served this user last has their workspace loaded.
            sent["Cookie"] = cookie
        http = session(remote)
        try:
            try:
                ws = await asyncio.wait_for(
                    http.ws_connect(
                        remote.address.base + path,
                        headers=sent,
                        max_msg_size=0,
                        compress=0,
                    ),
                    CONNECT_SECONDS,
                )
            except aiohttp.WSServerHandshakeError as e:
                if cookies is not None and e.headers is not None:
                    cookies.heard(e.headers.getall("Set-Cookie", []))
                answered = dict(e.headers or {})
                if e.status == 426:
                    answered["Upgrade-Range"] = await _speaks(http, remote) or ""
                raise refused(remote, e.status, answered) from None
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError) as e:
                raise unreachable(remote, e) from e
            if cookies is not None:
                cookies.heard(ws._response.headers.getall("Set-Cookie", []))
            tunnel = cls(http, ws, remote, credential)
            if ws._response.headers.get(PROTOCOL_HEADER) is None:
                await ws.close()
                raise refused(remote, 101, {})
            return tunnel
        except BaseException:
            await http.close()
            raise

    @property
    def runs_out(self) -> bool:
        """Whether the credential this was opened with is about to end, and with it what the server still answers here."""
        return self._credential is not None and not self._credential.fresh()

    @property
    def restarting(self) -> bool:
        """Whether the server closed this to start again."""
        return self._ws.close_code == CLOSE_RESTARTING

    async def send(self, data: bytes) -> None:
        await self._ws.send_bytes(data)

    async def receive(self) -> Optional[bytes]:
        """What came next, or None once the server has closed the tunnel."""
        while True:
            message = await self._ws.receive()
            if message.type == aiohttp.WSMsgType.BINARY:
                return message.data
            if message.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.CLOSED):
                return None
            if message.type == aiohttp.WSMsgType.ERROR:
                return None

    @property
    def why_closed(self) -> str:
        """What the server said as it closed the tunnel, for the error a client then shows."""
        code = self._ws.close_code
        if code == CLOSE_CREDENTIAL_EXPIRED:
            return "the credential it was opened with is no longer good: 'pc remote login %s'" % self._remote.name
        if code == CLOSE_RESTARTING:
            return "the server is restarting"
        if code == 1001:
            return "the server is stopping"
        if code == 1006 or code is None:
            return "the connection was lost"
        return "closed with code %s" % code

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self._ws.close(), 10)
        await self._http.close()


async def info(remote: Remote) -> dict:
    """What the server of ``remote`` says to anybody: how one logs in to it."""
    http = session(remote)
    try:
        timeout = aiohttp.ClientTimeout(total=REACH_SECONDS)
        async with http.get(remote.address.base + "/v1/info", timeout=timeout) as answer:
            said = await answer.json() if answer.status == 200 else None
            if not isinstance(said, dict) or said.get("server") != "partcad":
                raise refused(remote, answer.status, answer.headers)
            return said
    except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError) as e:
        raise unreachable(remote, e) from e
    finally:
        await http.close()


async def _speaks(http: aiohttp.ClientSession, remote: Remote) -> Optional[str]:
    """The protocols the server speaks, as it says to anybody."""
    with contextlib.suppress(aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError, KeyError, TypeError):
        async with http.get(
            remote.address.base + "/v1/info", timeout=aiohttp.ClientTimeout(total=REACH_SECONDS)
        ) as answer:
            spoken = (await answer.json())["protocol"]
            return _range(spoken["minimum"], spoken["maximum"])
    return None


def unreachable(remote: Remote, error: BaseException) -> RemoteError:
    """Nobody answered, or not whom it was thought to be."""
    if isinstance(error, (aiohttp.ClientConnectorCertificateError, ssl.SSLError, aiohttp.ClientSSLError)):
        return RemoteError(
            "The certificate of %s is not trusted here: %s. A server with an authority of its own needs a 'caFile'"
            % (_said(remote), error)
        )
    reason = "it did not answer in time" if isinstance(error, (asyncio.TimeoutError, TimeoutError)) else str(error)
    return Unavailable(
        "%s cannot be reached: %s. Nothing was run: this workspace is served there, and '--remote local' runs a "
        "command on this machine instead" % (_said(remote).capitalize(), reason)
    )


class SshTunnel:
    """The service itself, run on the host by ``ssh`` in the workspace's directory; nothing listens there."""

    def __init__(self, process: asyncio.subprocess.Process, remote: Remote):
        self._process = process
        self._remote = remote
        self.root = remote.address.path
        self.version = None
        self.runs_out = False

    @classmethod
    async def open(cls, remote: Remote, batch: bool = False) -> "SshTunnel":
        """``batch`` for a process nobody is watching, where ``ssh`` is told not to ask anything."""
        argv = ssh_argv(remote, batch)
        try:
            process = await asyncio.create_subprocess_exec(
                *argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, limit=1 << 20
            )
        except OSError as e:
            raise RemoteError(
                "The remote '%s' is reached over SSH, and 'ssh' could not be run: %s" % (remote.name, e)
            ) from e
        return cls(process, remote)

    async def send(self, data: bytes) -> None:
        assert self._process.stdin is not None
        self._process.stdin.write(data)
        await self._process.stdin.drain()

    async def receive(self) -> Optional[bytes]:
        assert self._process.stdout is not None
        return await self._process.stdout.read(256 * 1024) or None

    @property
    def why_closed(self) -> str:
        status = self._process.returncode
        if status == 255:
            return "ssh could not connect, and says why above"
        if status in (126, 127):
            return "'%s' is not on the host's PATH: say where it is with 'service'" % self._remote.service
        return "the service on the host ended%s" % ("" if status is None else " with status %d" % status)

    async def close(self) -> None:
        process = self._process
        if process.stdin is not None:
            with contextlib.suppress(OSError):
                process.stdin.close()
        try:
            # The service ends with its input, and 'ssh' with the service.
            await asyncio.wait_for(process.wait(), 10)
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()


def ssh_argv(remote: Remote, batch: bool = False) -> list:
    """The command that runs the service of the workspace of ``remote`` on its host."""
    address = remote.address
    argv = ["ssh", "-T"]
    if batch:
        argv += ["-o", "BatchMode=yes"]
    if address.port is not None:
        argv += ["-p", str(address.port)]
    # One word for the host's shell, whatever is in the directory's name. 'service'
    # is the user's own, and may be more than a program.
    command = "cd %s && exec %s --stdio" % (shlex.quote(address.path), remote.service)
    return [*argv, "--", address.destination, command]


async def open_tunnel(remote: Remote, state_dir: str, batch: bool = False, stranger: bool = False):
    """The tunnel to the workspace ``remote`` names; ``stranger``: :meth:`WebSocketTunnel.open`."""
    if remote.address.scheme == "ssh":
        return await SshTunnel.open(remote, batch)
    if remote.workspace is None:
        raise RemoteError(
            "The remote '%s' does not say which workspace of the server it is: 'pc remote status %s' lists them, and "
            "'pc remote add --replace %s %s --workspace <name>' says it"
            % (remote.name, remote.name, remote.name, remote.url)
        )
    try:
        return await WebSocketTunnel.open(remote, state_dir, remote.workspace, stranger=stranger)
    except Unavailable:
        if stranger or not Cookies(remote, state_dir).leads_somewhere:
            raise
    # The machine this user was kept on takes nobody: it restarts, or leaves. A load balancer
    # goes on leading them back until it has noticed, which takes one minutes, and there are others.
    return await WebSocketTunnel.open(remote, state_dir, remote.workspace, stranger=True)
