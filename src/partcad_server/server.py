#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Running a server: its listeners, the token of its first run, and how it stops.

``SIGTERM`` drains (section 5.5 of ``docs/design/server.md``): ``/readyz`` answers
``503``, nothing new is taken, what is being served is given ``shutdown.grace`` to
finish, and then the workers are stopped, unless the server is being replaced in
place and ``shutdown.workers`` says to leave them.
"""

import asyncio
import contextlib
import logging
import os
import signal
import socket
import stat
import sys
from typing import Callable, List, Optional

from aiohttp import web

from .app import Gateway
from .auth.token import DEFAULT_NAME, TokenFileError
from .config import TOKEN, ConfigError, Listener, ServerConfig

_logger = logging.getLogger("partcad_server")


class AlreadyRunning(ConfigError):
    """Another server has this state directory, or this address."""


def _say(text: str) -> None:
    """To standard error: what somebody running the server by hand reads, and a service manager's journal keeps."""
    print("partcad-server: " + text, file=sys.stderr, flush=True)


def prepare_server_dir(config: ServerConfig) -> int:
    """Make the server's own directory, and hold it: the descriptor of its lock.

    One server per state directory. Two would each stop the workers the other has
    just started.
    """
    import fcntl

    directory = config.server_dir
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        status = os.stat(directory)
        if status.st_uid != os.geteuid() or status.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise ConfigError(
                "%s has to be this user's own, and written by nobody else: what says which workspace a worker "
                "serves is in it" % directory
            )
        fd = os.open(os.path.join(directory, "lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError as e:
        raise ConfigError("The server's directory %s cannot be used: %s" % (directory, e)) from e
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        os.close(fd)
        raise AlreadyRunning("Another PartCAD server runs in the state directory %s" % config.state_dir) from e
    return fd


def first_token(gateway: Gateway, say: Callable[[str], None] = _say) -> None:
    """Make the token of a first run, and say it once.

    Where a TCP listener asks for a token and there is no file of them: the server
    is then secure without a step anybody can skip. Written before it is said, so
    that what was said is a token that works.
    """
    config = gateway.config
    asked = any(not listener.is_unix and TOKEN in listener.auth for listener in config.listen)
    if not asked or config.token_value is not None or gateway.tokens.exists():
        return
    token = gateway.tokens.add(DEFAULT_NAME)
    say(
        "this server had no tokens, so one was made. It is said once and kept nowhere; %s holds only its hash.\n\n"
        "    %s\n\n"
        "Another is made with 'pc server token add <name>', and this one is taken back with "
        "'pc server token remove %s'." % (config.token_file, token, DEFAULT_NAME)
    )


def bind_unix(path: str) -> socket.socket:
    """A listening unix socket at ``path``, for its owner and its group; a stale one there is replaced."""
    if len(os.fsencode(path)) > 100:
        raise ConfigError("The path of the socket %s is too long: a socket's has to be 100 bytes at most" % path)
    with contextlib.suppress(FileNotFoundError):
        if not stat.S_ISSOCK(os.lstat(path).st_mode):
            raise ConfigError("There is something at %s that is not a socket, and it is left alone" % path)
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.settimeout(2)
            probe.connect(path)
        except (ConnectionRefusedError, FileNotFoundError):
            os.unlink(path)
        except OSError as e:
            raise AlreadyRunning("The socket %s is in use: %s" % (path, e)) from e
        else:
            raise AlreadyRunning("Something listens on the socket %s already" % path)
        finally:
            probe.close()
    listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    umask = os.umask(0o117)
    try:
        listening.bind(path)
    except OSError as e:
        listening.close()
        raise ConfigError("Cannot listen on the socket %s: %s" % (path, e)) from e
    finally:
        os.umask(umask)
    return listening


class Server:
    """One running server. ``addresses`` is where it came to listen, in the order of the configuration."""

    def __init__(self, gateway: Gateway):
        self.gateway = gateway
        self.addresses: List[str] = []
        self.diagnostics: Optional[str] = None
        self._runners: List[web.AppRunner] = []
        self._sockets: List[str] = []
        # What goes on beside the listeners: idle workers stopped, clones refreshed.
        self._minding: List[asyncio.Task] = []
        self._stopped = False

    async def start(self) -> None:
        config = self.gateway.config
        # Every certificate read before anything listens.
        contexts = [listener.ssl_context() for listener in config.listen]
        await self.gateway.pool.adopt(self.gateway.workspaces)
        try:
            for listener, context in zip(config.listen, contexts):
                app = self.gateway.app(listener)
                self.gateway.listening[-1].context = context
                self.addresses.append(await self._listen(app, listener, context))
            if config.diagnostics is not None:
                host, port = config.diagnostics
                own = Listener(address="%s:%d" % (host, port), auth=(), host=host, port=port)
                self.diagnostics = await self._listen(self.gateway.diagnostics_app(own), own, None)
        except BaseException:
            await self._close_listeners()
            raise
        self._minding = [
            asyncio.ensure_future(self.gateway.pool.reap()),
            asyncio.ensure_future(self.gateway.refresh()),
        ]

    async def _listen(self, app: web.Application, listener: Listener, context) -> str:
        # No access log: a request's line has its query string in it, which is
        # where somebody puts the credential this server does not read there.
        # And a call whose client has gone is given up, as a tunnel's is.
        runner = web.AppRunner(app, access_log=None, handler_cancellation=True, shutdown_timeout=5)
        await runner.setup()
        self._runners.append(runner)
        if listener.path is not None:
            os.makedirs(os.path.dirname(listener.path), mode=0o700, exist_ok=True)
            await web.SockSite(runner, bind_unix(listener.path)).start()
            self._sockets.append(listener.path)
            return "unix:" + listener.path
        try:
            await web.TCPSite(runner, listener.host, listener.port, ssl_context=context).start()
        except OSError as e:
            raise ConfigError("Cannot listen on %s: %s" % (listener.address, e)) from e
        address = runner.addresses[0]
        host = "[%s]" % address[0] if ":" in address[0] else address[0]
        return "%s://%s:%d" % ("https" if context is not None else "http", host, address[1])

    async def stop(self) -> None:
        """Drain, close and, unless they are to be kept, stop the workers. Asked twice, the second does nothing."""
        if self._stopped:
            return
        self._stopped = True
        config = self.gateway.config
        await self.gateway.drain(config.grace)
        for minding in self._minding:
            minding.cancel()
        await asyncio.gather(*self._minding, return_exceptions=True)
        await self._close_listeners()
        await asyncio.gather(*(workspace.close() for workspace in self.gateway.workspaces))
        if config.stop_workers:
            await self.gateway.pool.stop_all()
        self.gateway.audit.close()

    async def _close_listeners(self) -> None:
        for runner in self._runners:
            with contextlib.suppress(Exception):
                await runner.cleanup()
        self._runners.clear()
        for path in self._sockets:
            with contextlib.suppress(OSError):
                os.unlink(path)
        self._sockets.clear()


async def _serve(config: ServerConfig, again: Optional[Callable[[], ServerConfig]] = None) -> None:
    gateway = Gateway(config)
    server = Server(gateway)
    stopping, reloading = asyncio.Event(), asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stopping.set)
    if again is not None:
        loop.add_signal_handler(signal.SIGHUP, reloading.set)
    first_token(gateway)
    await server.start()
    for address in server.addresses:
        _say("listening on %s" % address)
    if server.diagnostics is not None:
        _say("metrics on %s/metrics" % server.diagnostics)
    minding = asyncio.ensure_future(_reload(gateway, reloading, again)) if again is not None else None
    try:
        await stopping.wait()
        if minding is not None:
            minding.cancel()
        _say("stopping: finishing what is being served, for %gs at most" % config.grace)
    finally:
        await server.stop()


async def _reload(gateway: Gateway, asked: asyncio.Event, again: Callable[[], ServerConfig]) -> None:
    """Read the configuration again each time SIGHUP asks for it. One that is wrong changes nothing, and is said."""
    while True:
        await asked.wait()
        asked.clear()
        try:
            await gateway.reconfigure(await asyncio.get_running_loop().run_in_executor(None, again))
            _say("the configuration was read again, and applies")
        except (ConfigError, OSError) as e:
            _say("the configuration was read again, and the server goes on with what it had: %s" % e)


def run(config: ServerConfig, again: Optional[Callable[[], ServerConfig]] = None) -> None:
    """Serve until told to stop. Raises :class:`ConfigError` where it cannot start.

    ``again`` reads the configuration as it is now, for SIGHUP.
    """
    fd = prepare_server_dir(config)
    try:
        # Read once here as well, so that a file that is wrong is said now and not
        # to the first caller, as a token that does not work.
        from .auth.token import TokenFile

        TokenFile(config.token_file).entries()
        asyncio.run(_serve(config, again))
    except TokenFileError as e:
        raise ConfigError(str(e)) from e
    finally:
        os.close(fd)
