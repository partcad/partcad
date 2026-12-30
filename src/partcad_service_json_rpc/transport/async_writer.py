#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Writing to a client whose connection is an event loop's: a named pipe, or a WebSocket.

``writer`` is what a socket is written by, from a thread of its own; this is the
same policy on a loop. What it writes to is anything with asyncio's ``write()``,
``drain()`` and ``transport.abort()``.
"""

import asyncio
import collections
import contextlib
from typing import Callable, Optional

from partcad_utils import framing

from .writer import MAX_BACKLOG, WRITE_TIMEOUT, backlog_behind, frame_size, joinable

# How much is written before waiting for the client to take it. A drain waits
# for the transport's buffer to empty, so this is what bounds the wait a reading
# client causes: WRITE_TIMEOUT is then "nothing taken", not "a big file slowly".
_PIECE = 1024 * 1024

# Frames smaller than this are written together, as the socket daemon joins them.
_JOIN_BELOW = 64 * 1024


class AsyncWriter:
    """What one connection is sent, written in order by a task of its own.

    The counterpart of ``transport.writer.SocketWriter`` for a connection an event
    loop holds, and bounded by the same policy for the same reasons (see that module): a client that takes
    nothing for ``WRITE_TIMEOUT`` seconds, or lets more than ``MAX_BACKLOG``
    bytes pile up behind the frame being written, is dropped -- the transport
    aborted, which the client sees as its connection closing. Before this the
    events of a request were written with no ``drain()`` at all, and one client
    that stopped reading had the transport buffer everything sent to it.

    :meth:`put` is for the loop's thread, :meth:`put_threadsafe` for any other;
    a frame is a list of chunks, as ``framing.encode_message`` makes them.
    """

    def __init__(
        self,
        writer,
        on_drop: Optional[Callable[[str], None]] = None,
        timeout: float = WRITE_TIMEOUT,
        max_backlog: int = MAX_BACKLOG,
    ):
        self._writer = writer
        self._on_drop = on_drop
        self._timeout = timeout
        self._max_backlog = max_backlog
        self._loop = asyncio.get_running_loop()
        self._frames: collections.deque = collections.deque()
        self._backlog = 0
        self._writing = False
        self._closing = False
        self._dropped: Optional[str] = None
        self._wake = asyncio.Event()
        self._idle = asyncio.Event()
        self._idle.set()
        self._task = self._loop.create_task(self._run())

    @property
    def dropped(self) -> Optional[str]:
        return self._dropped

    def put(self, frame: list) -> None:
        if self._closing or self._dropped is not None:
            return
        size = frame_size(frame)
        # As the socket daemon counts it: what is behind the frame being
        # written, or behind the next one when none is (see 'writer').
        behind = backlog_behind(self._frames, self._backlog, self._writing, size)
        if behind > self._max_backlog:
            self._drop("it stopped reading, and %d MB were waiting for it" % (behind // (1024 * 1024)))
            return
        self._frames.append((frame, size))
        self._backlog += size
        self._idle.clear()
        self._wake.set()

    def put_threadsafe(self, frame: list) -> None:
        with contextlib.suppress(RuntimeError):
            # The loop has closed: the daemon is on its way out, and there is
            # nobody left to tell.
            self._loop.call_soon_threadsafe(self.put, frame)

    async def sent(self, timeout: Optional[float] = None) -> None:
        """Wait until everything queued so far has been written (or dropped)."""
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._idle.wait(), timeout)

    async def close(self, timeout: Optional[float] = None) -> None:
        """Write what is queued, then end. Gives up after ``timeout``."""
        self._closing = True
        self._wake.set()
        try:
            await asyncio.wait_for(asyncio.shield(self._task), timeout)
        except asyncio.TimeoutError:
            self._task.cancel()

    def _take(self) -> list:
        frame, size = self._frames.popleft()
        self._backlog -= size
        if size >= _JOIN_BELOW or not joinable(frame):
            return frame
        pieces, total = list(frame), size
        while (
            self._frames and total < _JOIN_BELOW and self._frames[0][1] < _JOIN_BELOW and joinable(self._frames[0][0])
        ):
            more, more_size = self._frames.popleft()
            self._backlog -= more_size
            pieces.extend(more)
            total += more_size
        return [b"".join(pieces)]

    async def _run(self) -> None:
        while True:
            while not self._frames:
                self._idle.set()
                if self._closing or self._dropped is not None:
                    return
                self._wake.clear()
                await self._wake.wait()
            frame = self._take()
            self._writing = True
            try:
                for piece in frame:
                    # A file is read a chunk at a time as it is written (see
                    # 'framing.FileAttachment'), off the loop: a read of a disk
                    # is not the loop's to wait for.
                    chunks = framing.piece_chunks(piece)
                    while True:
                        chunk = await self._loop.run_in_executor(None, next, chunks, None)
                        if chunk is None:
                            break
                        view = memoryview(chunk).cast("B")
                        for start in range(0, max(len(view), 1), _PIECE):
                            self._writer.write(view[start : start + _PIECE])
                            await asyncio.wait_for(self._writer.drain(), self._timeout or None)
            except framing.AttachmentError as e:
                self._drop("a file it was being sent could not be read whole (%s)" % e)
            except asyncio.TimeoutError:
                self._drop("it accepted nothing it was sent for %gs" % self._timeout)
            except (ConnectionError, OSError, RuntimeError) as e:
                self._drop("it went away (%s)" % e)
            finally:
                self._writing = False

    def _drop(self, why: str) -> None:
        if self._dropped is not None:
            return
        self._dropped = why
        self._frames.clear()
        self._backlog = 0
        self._idle.set()
        self._wake.set()
        with contextlib.suppress(Exception):
            # Ends the connection at once; its reader sees the end of it.
            self._writer.transport.abort()
        if self._on_drop is not None:
            with contextlib.suppress(Exception):
                self._on_drop(why)
