#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A ``DaemonClient`` of a server: a tunnel, under the blocking streams a client reads and writes.

In this very process: no daemon, no forwarder, nothing left running, which is what
a CI job wants. The tunnel is asyncio's, on a thread of its own, so that it answers
a server's pings while the client is busy between two calls.
"""

import asyncio
import threading
from typing import Optional

from partcad_client import client as pc_client
from partcad_client.client import RemoteError
from partcad_utils.frame_stream import FrameError

from .config import Remote
from .paths import MappedFrames, PathMap, answer_rewriter, request_rewriter
from .shows import Incoming, asking
from .tunnel import open_tunnel

# How much of an answer is held for a client that is not reading it: past that, the
# server is left to wait.
_HELD = 32 << 20


class LinkStream:
    """What a client reads and writes: messages out, messages in, each mapped on its way."""

    def __init__(self, remote: Remote, root: str, state_dir: str):
        self._remote = remote
        self._timeout: Optional[float] = None
        self._condition = threading.Condition()
        self._received = bytearray()
        self._ended = False
        self._error: Optional[str] = None
        self._to_send = bytearray()
        self._room: Optional[asyncio.Event] = None
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="partcad-remote", daemon=True)
        self._thread.start()
        self._closed = False
        try:
            self._tunnel = self._run(open_tunnel(remote, state_dir))
            paths = PathMap([root], self._tunnel.root)
            self._outgoing = MappedFrames(request_rewriter(paths, asking))
            self._incoming = Incoming(answer_rewriter(paths), self._arrived)
            self._reading = asyncio.run_coroutine_threadsafe(self._receive(), self._loop)
        except BaseException:
            self._stop_loop()
            raise

    def _run(self, coroutine, timeout: Optional[float] = None):
        future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        try:
            return future.result(timeout)
        except BaseException:
            # Ctrl-C while the server starts a daemon, or a client's own bound.
            future.cancel()
            raise

    def _arrived(self, piece: bytes) -> None:
        with self._condition:
            self._received += piece
            self._condition.notify_all()

    async def _receive(self) -> None:
        self._room = asyncio.Event()
        try:
            while True:
                data = await self._tunnel.receive()
                if data is None:
                    break
                self._incoming.feed(data)
                with self._condition:
                    self._room.clear() if len(self._received) > _HELD else self._room.set()
                await self._room.wait()
            await self._incoming.finish()
        except (OSError, FrameError, ValueError) as e:
            self._error = str(e)
        finally:
            with self._condition:
                self._ended = True
                self._condition.notify_all()

    # ---- as a binary file: what 'framing' reads and writes

    def settimeout(self, seconds: Optional[float]) -> None:
        self._timeout = seconds if seconds and seconds > 0 else None

    def _wait_for(self, ready) -> None:
        """Wait, with the lock held, until ``ready``; TimeoutError where nothing at all has come for the bound."""
        while not ready():
            before = len(self._received)
            if not self._condition.wait(self._timeout) and len(self._received) == before and not ready():
                raise TimeoutError("nothing came from the remote '%s'" % self._remote.name)

    def _take(self, count: int) -> bytes:
        data = bytes(self._received[:count])
        del self._received[:count]
        if self._room is not None and len(self._received) <= _HELD:
            self._loop.call_soon_threadsafe(self._room.set)
        return data

    def readline(self) -> bytes:
        with self._condition:
            self._wait_for(lambda: self._ended or b"\n" in self._received)
            at = self._received.find(b"\n")
            return self._take(at + 1 if at >= 0 else len(self._received))

    def read(self, count: int = -1) -> bytes:
        with self._condition:
            self._wait_for(lambda: self._ended or (0 <= count <= len(self._received)) or len(self._received) > _HELD)
            return self._take(count if count >= 0 else len(self._received))

    def write(self, data) -> int:
        self._to_send += data
        return len(data)

    def flush(self) -> None:
        data, self._to_send = bytes(self._to_send), bytearray()
        if not data:
            return
        mapped = b"".join(self._outgoing.feed(data))
        if self._ended:
            raise OSError("the connection to the remote '%s' is closed: %s" % (self._remote.name, self.why_closed))
        self._run(self._tunnel.send(mapped), self._timeout)

    @property
    def why_closed(self) -> str:
        return self._error or self._tunnel.why_closed

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._reading.cancel()
            self._run(self._tunnel.close(), 15)
        except Exception:  # pylint: disable=broad-except
            pass
        finally:
            self._stop_loop()

    def _stop_loop(self) -> None:
        async def finish() -> None:
            pending = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            await self._loop.shutdown_default_executor()

        try:
            asyncio.run_coroutine_threadsafe(finish(), self._loop).result(10)
        except Exception:  # pylint: disable=broad-except
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(10)
        if not self._thread.is_alive():
            self._loop.close()


class RemoteClient(pc_client.DaemonClient):
    """A client of a server, which has no log or pid on this machine to point at."""

    def __init__(self, stream: LinkStream, remote: Remote, timeout: float):
        super().__init__(
            stream,
            stream,
            closer=stream.close,
            timeout=timeout,
            endpoint=remote.url,
            settimeout=stream.settimeout,
        )
        self._stream = stream
        self.remote = remote

    def _call(self, method, params=None, on_event=None, closing=None):
        try:
            return super()._call(method, params, on_event, closing)
        except TimeoutError:
            raise
        except OSError as e:
            # Found as the request was sent rather than as its answer was read,
            # which one it is being a matter of when the server went.
            raise pc_client.DaemonGone(
                "The connection to the server was lost before '%s' was asked of it.\n%s"
                % (method, self._where_to_look(stalled=False))
            ) from e

    def _where_to_look(self, stalled: bool = True) -> str:
        lines = ["  remote:    %s (%s)" % (self.remote.name, self.remote.url)]
        if stalled:
            lines.append("  PC_DAEMON_IDLE_TIMEOUT=<seconds> waits longer, 0 forever; the server's own log says more.")
        else:
            lines.append("  reason:    %s" % self._stream.why_closed)
        return "\n".join(lines)


def connect(remote: Remote, root: str, state_dir: str) -> RemoteClient:
    """A client of ``remote`` for the workspace at ``root`` here. Raises :class:`RemoteError`."""
    try:
        stream = LinkStream(remote, root, state_dir)
    except (OSError, ValueError) as e:
        raise RemoteError("The remote '%s' (%s) cannot be used: %s" % (remote.name, remote.url, e)) from e
    timeout = pc_client.idle_timeout()
    stream.settimeout(timeout)
    return RemoteClient(stream, remote, timeout)
