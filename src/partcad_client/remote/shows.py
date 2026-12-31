#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A show of a server's, drawn by the editor on this machine (section 10.6 of ``docs/design/server.md``).

A show is not an answer: a daemon connects to the Digital Thread on its own
``127.0.0.1``. Behind a server that is the server's, so this end asks for the shows
of a request to be sent back (``partcad_utils.shows``) and does here what a daemon on
this machine would have: hands them to the editor, with ``partcad_ide_client``, which
offers it the geometry it may have already. The editor and the client know nothing of
it.

A client's answer waits for that. A local daemon answers once the editor has the show,
and ``pc ide view`` and the extension's own "shown" both mean it. Nothing else of the
connection waits: an editor that asks something about the object while it takes it is
answered.
"""

import asyncio
import io
import json
import logging
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from partcad_utils import shows
from partcad_utils.frame_stream import END, MAX_HEADER, FrameError, parse_header
from partcad_utils.framing import encode_message, read_message

from .paths import with_body

# How an answer begins, as a server writes one, and how a show does.
_ANSWER = re.compile(rb'\{"jsonrpc": ?"2\.0", ?"id": ?("(?:[^"\\]|\\.)*"|-?[0-9]+), ?"(?:result|error)":')
_SHOW = re.compile(rb'\{"jsonrpc": ?"2\.0", ?"method": ?"%s"' % shows.EVENT.encode("ascii"))

# Two connections of one process are one editor: what was shown last is the machine's.
_lock = threading.Lock()
_shown_last: Optional[Tuple[Any, Any]] = None


def asking(message: Any) -> Any:
    """``message``, asking for its shows where it is a request that can make one."""
    if not isinstance(message, dict) or "id" not in message or not shows.can_show(message.get("method")):
        return message
    params = message.get("params")
    if params is not None and not isinstance(params, dict):
        return message
    return {**message, "params": {**(params or {}), shows.RETURN: message["id"]}}


def answered(body: bytes) -> Optional[str]:
    """The id of the request a frame's body is the answer of, as ``json.dumps`` has it; None for anything else."""
    found = _ANSWER.match(body)
    return json.dumps(json.loads(found[1])) if found else None


def deliver(tree: Any, options: dict) -> List[str]:
    """Have the editor on this machine draw it; what there is to say where it did not. Never raises."""
    global _shown_last

    import partcad_ide_client

    known = _options(partcad_ide_client.show)
    # From a server newer than this: what this one does not know, its editor is not told.
    given = {key: value for key, value in options.items() if key in known}
    this = (given.get("package"), given.get("name"))
    with _lock:
        keep_camera, _shown_last = _shown_last == this, this
    try:
        partcad_ide_client.show(tree, keep_camera=keep_camera, **given)
        return []
    except partcad_ide_client.ViewerNotAvailable as e:
        return [str(e), "No PartCAD IDE with an open Digital Thread detected."]
    except Exception as e:  # pylint: disable=broad-except
        # As 'partcad.viewer.show' has it: a show is a side effect of browsing.
        return [str(e), "Failed to show '%s' in the Digital Thread." % (given.get("name") or "the shape")]


def _options(function) -> frozenset:
    """What of a show a server may say. Never 'port': where it is drawn is this machine's to say (#1150)."""
    import inspect

    return frozenset(inspect.signature(function).parameters) - {"obj", "keep_camera", "reply_timeout", "port"}


class Incoming:
    """What a server sends over one tunnel, on its way to the client: shows are delivered, and the rest is passed on.

    On the loop's own thread. ``write`` is given whole pieces in the order they are
    to be read, and ``over`` is told each time it is between two of them; ``rewrite`` is
    what becomes of a frame's body (:func:`.paths.answer_rewriter`). ``seen`` looks at
    each body first, with the id of the request it answers or None, and says whether it is
    to go no further.
    """

    def __init__(
        self,
        rewrite: Callable[[bytes], bytes],
        write: Callable[[bytes], None],
        take=deliver,
        seen: Callable[[Optional[str], bytes], bool] = lambda request_id, body: False,
        over: Callable[[], None] = lambda: None,
    ):
        self._rewrite = rewrite
        self._write = write
        self._take = take
        self._seen = seen
        self._over = over
        self._drop = False
        self._buffer = bytearray()
        # Of the frame that is arriving: what is left of its attachments, and where they go.
        self._left = 0
        self._kept: Optional[List[bytes]] = None
        self._show = False
        self._id: Optional[str] = None
        # The shows of a request that are not drawn yet, and its answer once it is here.
        self._drawing: Dict[str, List["asyncio.Task[None]"]] = {}
        self._held: Dict[str, bytes] = {}
        self._lines: List[bytes] = []

    @property
    def busy(self) -> bool:
        """Whether something of an answered request is still to be passed on."""
        return bool(self._drawing or self._held or self._lines)

    def close(self) -> None:
        """The client is gone: what is still being drawn is drawn, and nobody is told."""
        self._write = lambda piece: None

    def feed(self, data: bytes) -> None:
        self._buffer += data
        while self._buffer:
            if self._left:
                piece = bytes(self._buffer[: self._left])
                del self._buffer[: len(piece)]
                self._left -= len(piece)
                self._pass(piece)
            else:
                end = self._buffer.find(END, 0, MAX_HEADER + len(END))
                if end < 0:
                    if len(self._buffer) > MAX_HEADER:
                        raise FrameError("a message's header does not end")
                    return
                head = bytes(self._buffer[:end])
                header = parse_header(head)
                whole = end + len(END) + header.body
                if len(self._buffer) < whole:
                    return
                body = bytes(self._buffer[end + len(END) : whole])
                del self._buffer[:whole]
                self._left = header.segments
                self._begin(body)
                self._pass(with_body(head, body, self._rewrite(body)))
            if not self._left:
                self._end()

    def _begin(self, body: bytes) -> None:
        self._id = answered(body)
        self._drop = self._seen(self._id, body)
        self._show = self._id is None and _SHOW.match(body) is not None
        # A show is read here, and an answer whose show is being drawn waits for it.
        self._kept = [] if self._show or self._id in self._drawing else None

    def _pass(self, piece: bytes) -> None:
        if self._drop:
            return
        if self._kept is None:
            self._write(piece)
        else:
            self._kept.append(piece)

    def _end(self) -> None:
        """A frame is whole, and another may be written."""
        kept, self._kept = self._kept, None
        if self._drop:
            self._drop = False
        elif kept is not None:
            frame = b"".join(kept)
            if self._show:
                self._draw(frame)
            else:
                assert self._id is not None
                self._held[self._id] = frame
        self._release()

    def _draw(self, frame: bytes) -> None:
        message = read_message(io.BytesIO(frame))
        params = message.get("params") if isinstance(message, dict) else None
        if not isinstance(params, dict):
            return
        whose = json.dumps(params.get(shows.FOR))
        task = asyncio.ensure_future(self._drawn(whose, params.get(shows.TREE), params.get(shows.OPTIONS) or {}))
        self._drawing.setdefault(whose, []).append(task)

    async def _drawn(self, whose: str, tree: Any, options: dict) -> None:
        loop = asyncio.get_running_loop()
        try:
            # Its own thread: it waits for the editor. One request's are drawn in their order.
            before = list(self._drawing.get(whose, ()))
            for task in before[: before.index(asyncio.current_task())]:  # type: ignore[arg-type]
                await asyncio.wait([task])
            said = await loop.run_in_executor(None, self._take, tree, options)
        except Exception as e:  # pylint: disable=broad-except
            said = [str(e)]
        for line in said:
            self._say(line)
        tasks = self._drawing[whose]
        tasks.remove(asyncio.current_task())  # type: ignore[arg-type]
        if not tasks:
            del self._drawing[whose]
        self._release()

    def _say(self, text: str) -> None:
        """A warning, as the service logs one: with this request's own, before its answer."""
        params = {
            "kind": "log",
            "levelno": logging.WARNING,
            "levelname": "WARNING",
            "message": text,
            "created": time.time(),
        }
        self._lines.append(b"".join(encode_message({"jsonrpc": "2.0", "method": "log", "params": params})))

    def _release(self) -> None:
        """Pass on what waited and need not any more, unless a frame is part way through."""
        if self._left and self._kept is None:
            return
        while self._lines:
            self._write(self._lines.pop(0))
        for whose in [whose for whose in self._held if whose not in self._drawing]:
            self._write(self._held.pop(whose))
        self._over()

    async def finish(self) -> None:
        """The server has nothing more to say: what it showed is drawn all the same, and answers that waited go."""
        while self._drawing:
            await asyncio.wait([task for tasks in self._drawing.values() for task in tasks])
