#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""One client's connection to a remote, which outlives the tunnel it goes over.

A tunnel ends while its client stays: an hour's token runs out, or the server is stopped
or restarted (section 5.5 of ``docs/design/server.md``). The client is not to know.
So what it asked and was not answered is kept here, and so is what made the connection what
it is -- how it wants to be logged to, which package it loaded -- and another tunnel is
given both.

A server that goes says so to everybody, whether it comes back or not. From then on nothing more is asked of it; what
it finishes in the time it has is answered as always, and what it does not is asked of
whoever a new connection reaches: another machine behind the same load balancer, once this
end has forgotten the cookie that leads back to the first, or the same one once it is back.
**Once, and only what writes nothing**: a request that writes may have been done in part, and
whoever asked is told to look and to ask again.

:mod:`.link` and :mod:`.forwarder` each have one of these for a client.
"""

import asyncio
import json
import logging
import re
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from partcad_client.client import RemoteError
from partcad_utils import timeouts
from partcad_utils.framing import encode_message
from partcad_utils.server_policy import VIEWER, required_role
from partcad_utils.server_protocol import RESTARTING, RESTARTING_EVENT

from .paths import MappedFrames, PathMap, answer_rewriter, request_rewriter
from .shows import Incoming, asking
from .tunnel import Unavailable

_logger = logging.getLogger("partcad")

# How much longer than the server said it takes, another is looked for.
BEYOND_SECONDS = 60.0
# How often.
AGAIN_SECONDS = 1.0

INTERNAL_ERROR = -32603
REQUEST_CANCELLED = -32800
CANCEL = "$/cancelRequest"
LOG_MODE = "log.mode"
# What a connection's requests that name no context are about: what is said again to another
# server, which made none of them.
_LOADS = ("context.create", "package.load")
_LOADED_AT_MOST = 16

_RESTARTING = re.compile(rb'\{"jsonrpc": ?"2\.0", ?"method": ?"%s"' % RESTARTING_EVENT.encode("ascii"))


class _Asked:
    """One message of the client's: a request until it is answered, a notification until it is sent."""

    __slots__ = ("frame", "id", "method", "params", "held", "again", "cancelled", "answered", "made")

    def __init__(self, frame: bytes, message: Any):
        self.frame = frame
        said = message if isinstance(message, dict) else {}
        self.id: Optional[str] = json.dumps(said["id"]) if "id" in said else None
        self.method = said.get("method")
        self.params = said.get("params")
        # The tunnel it went over, None while there is none for it.
        self.held: Optional["_Held"] = None
        # Whether it was asked a second time already.
        self.again = False
        self.cancelled = False
        # Of one this end asks itself: told its answer.
        self.answered: Optional["asyncio.Future[dict]"] = None
        # Of one that loaded a package: the context it made, once it did, '' for one without a name.
        self.made: Optional[str] = None

    @property
    def writes(self) -> bool:
        """Whether it changes something, by what the server itself decides who may ask it."""
        return required_role(self.method, self.params) != VIEWER


# How long, in seconds, a message that could not be sent waits for the reader of its
# tunnel to say why: longer than a tunnel takes to close (10 seconds, 'tunnel').
_WHY_SECONDS = 15.0


class _Held:
    """A tunnel, and what is on its way over it in each direction."""

    def __init__(self, line: "Line", tunnel: Any):
        paths = PathMap([line.root], tunnel.root)
        self.tunnel = tunnel
        # The names its server has for the contexts the client knows by another.
        self.contexts: Dict[str, str] = {}
        self.outgoing = MappedFrames(request_rewriter(paths, lambda message: asking(self._renamed(message))))
        self.incoming = Incoming(
            answer_rewriter(paths),
            lambda piece: line._pass(self, piece),
            seen=lambda request_id, body: line._seen(self, request_id, body),
            over=lambda: line._over(self),
        )
        self.sending = asyncio.Lock()
        # What the server said as it told of its restart; None for one that goes on.
        self.restarting: Optional[dict] = None
        self.reading: Optional["asyncio.Task[None]"] = None

    def _renamed(self, message: Any) -> Any:
        params = message.get("params") if isinstance(message, dict) else None
        if not self.contexts or not isinstance(params, dict) or params.get("context") not in self.contexts:
            return message
        return {**message, "params": {**params, "context": self.contexts[params["context"]]}}

    async def send(self, frame: bytes) -> None:
        async with self.sending:
            for piece in self.outgoing.feed(frame):
                await self.tunnel.send(piece)

    async def close(self) -> None:
        self.incoming.close()
        if self.reading is not None and self.reading is not asyncio.current_task():
            self.reading.cancel()
            await asyncio.gather(self.reading, return_exceptions=True)
        await self.tunnel.close()


class Line:
    """A client's messages out, and what is said to it in: over one tunnel after another.

    ``open_tunnel`` makes one, told whether this client is to be a stranger to the load
    balancer. ``write`` is given what the client is to read, whole messages in whole
    pieces. ``ready`` waits until more may be read for it, and ``over`` is called once,
    with why, when there is nothing more to come.
    """

    def __init__(
        self,
        name: str,
        root: str,
        open_tunnel: Callable[[bool], Awaitable[Any]],
        write: Callable[[bytes], None],
        ready: Callable[[], Awaitable[None]],
        over: Callable[[str], None],
    ):
        self.root = root
        self._name = name
        self._open = open_tunnel
        self._write = write
        self._ready = ready
        self._ended_with = over
        self._ended = False
        self._current: Optional[_Held] = None
        # Every tunnel that is open: the ones of a server that is restarting besides.
        self._all: List[_Held] = []
        self._asked: Dict[str, _Asked] = {}
        # What waits for a tunnel, in the order it is to be sent.
        self._waiting: List[_Asked] = []
        self._moving: Optional["asyncio.Task[None]"] = None
        # The last server that said it restarts, and until when another is looked for.
        self._left: Optional[dict] = None
        self._until = 0.0
        self._modes: Dict[bool, Tuple[_Asked, bytes]] = {}
        self._loads: Dict[str, _Asked] = {}
        # Whose message is part way through being written, and what the others have meanwhile.
        self._writing: Any = None
        self._later: List[tuple] = []

    @property
    def ended(self) -> bool:
        return self._ended

    async def connect(self) -> None:
        """Connect, or raise :class:`RemoteError`; left out, the first message does."""
        self._take_up(await self._open(False))

    async def close(self) -> None:
        self._ended = True
        self._write = lambda piece: None
        if self._moving is not None:
            self._moving.cancel()
            await asyncio.gather(self._moving, return_exceptions=True)
        for held in list(self._all):
            await held.close()

    def _take_up(self, tunnel: Any) -> _Held:
        held = _Held(self, tunnel)
        self._all.append(held)
        self._current = held
        held.reading = asyncio.ensure_future(self._read(held))
        return held

    # ---- from the client

    async def send(self, frame: bytes, message: Any) -> None:
        """Send one whole message of the client's. It waits for no connection to be made, which may take a while."""
        asked = _Asked(frame, message)
        if asked.method == CANCEL and asked.id is None:
            await self._cancel(asked)
            return
        self._remember(asked)
        if asked.id is not None:
            self._asked[asked.id] = asked
        held = self._current
        if held is not None and self._idle_but_for(asked) and not held.incoming.busy and held.tunnel.runs_out:
            # Between two requests, and unseen: a client that is connected all day
            # is not to lose its connection with every hour's token.
            self._current = None
            self._all.remove(held)
            await held.close()
            held = None
        if held is None or self._waiting:
            self._wait(asked)
            return
        asked.held = held
        try:
            await held.send(frame)
        except OSError:
            # Its reader finds out why, and what is to become of this.
            if held.restarting is None and not self._closing(held):
                # And has found out before the client is told that it could not be sent:
                # what it is told then is why ('over'). An 'ssh' that could not connect has
                # ended before the first message is written to it, and which of the two
                # notices first, the writer or the reader, is a matter of timing.
                if held.reading is not None:
                    await asyncio.wait([held.reading], timeout=_WHY_SECONDS)
                raise

    def _idle_but_for(self, asked: _Asked) -> bool:
        return all(other is asked for other in self._asked.values()) and not self._waiting

    def _remember(self, asked: _Asked) -> None:
        params = asked.params if isinstance(asked.params, dict) else {}
        if asked.method == LOG_MODE:
            # As a notification: said again, for no answer the client did not ask for.
            message = {"jsonrpc": "2.0", "method": LOG_MODE, "params": asked.params}
            self._modes[set(params) == {"level"}] = (asked, b"".join(encode_message(message)))
        elif asked.method in _LOADS and asked.id is not None:
            key = json.dumps([asked.method, params.get("url"), params.get("path")])
            self._loads.pop(key, None)
            self._loads[key] = asked
            while len(self._loads) > _LOADED_AT_MOST:
                self._loads.pop(next(iter(self._loads)))

    async def _cancel(self, cancel: _Asked) -> None:
        """Where the request is, or here if it is nowhere: a client that gives up does not wait for a connection either."""
        params = cancel.params if isinstance(cancel.params, dict) else {}
        asked = self._asked.get(json.dumps(params.get("id")))
        if asked is None:
            return
        asked.cancelled = True
        if asked.held is not None:
            try:
                await asked.held.send(cancel.frame)
            except OSError:
                # It is stopped there with its connection.
                pass
            return
        self._waiting = [other for other in self._waiting if other is not asked]
        self._answer(asked, REQUEST_CANCELLED, "Request cancelled")

    # ---- to the client

    def _pass(self, whose: Any, piece: bytes) -> None:
        """Write a piece of a message, or keep it until the message somebody else is writing is whole."""
        if self._writing is None or self._writing is whose:
            self._writing = whose
            self._write(piece)
        else:
            self._later.append((whose, piece))

    def _over(self, whose: Any) -> None:
        """``whose`` is between two messages: what the others have is next, each message whole."""
        if self._writing is None:
            return
        if self._writing is not whose:
            self._later.append((whose, None))
            return
        self._writing = None
        while self._later and self._writing is None:
            next_one = self._later[0][0]
            kept, self._later = self._later, []
            for index, (other, piece) in enumerate(kept):
                if other is not next_one:
                    self._later.append((other, piece))
                elif piece is None:
                    self._writing = None
                    self._later += kept[index + 1 :]
                    break
                else:
                    self._writing = next_one
                    self._write(piece)

    def _say(self, message: dict) -> None:
        self._pass(self, b"".join(encode_message(message)))
        self._over(self)

    def _answer(self, asked: _Asked, code: int, why: str) -> None:
        """Answer the client here, for a server that did not."""
        if asked.id is None or self._asked.pop(asked.id, None) is None:
            return
        self._say({"jsonrpc": "2.0", "id": json.loads(asked.id), "error": {"code": code, "message": why}})

    def _seen(self, held: _Held, request_id: Optional[str], body: bytes) -> bool:
        """Look at what a server said before the client does; whether it is for this end alone."""
        if request_id is None:
            if _RESTARTING.match(body) is None:
                return False
            params = json.loads(body).get("params")
            self._leave(held, params if isinstance(params, dict) else {})
            return True
        asked = self._asked.get(request_id)
        if asked is None or asked.held is not held:
            # Answered here since, or asked by nobody.
            return asked is not None or held.restarting is not None
        if b"%d" % RESTARTING in body[:400] and _code(body) == RESTARTING:
            # What this end asks for itself as well: a server that stops as it is told who
            # this is has refused nothing, and the next one is told.
            self._leave(held, {})
            self._not_finished(asked)
            return True
        if asked.answered is not None:
            del self._asked[request_id]
            if not asked.answered.done():
                asked.answered.set_result(json.loads(body))
            return True
        del self._asked[request_id]
        if asked.method in _LOADS:
            answer = json.loads(body)
            asked.made = None if "error" in answer else _context_of(answer) or ""
        return False

    # ---- a server that goes

    def _leave(self, held: _Held, said: dict) -> None:
        """Ask nothing more of ``held``, whose server is about to go; what it still finishes is read."""
        if held.restarting is None:
            held.restarting = said
            seconds = timeouts.seconds(said.get("seconds")) or 0.0
            self._left = said
            self._until = time.monotonic() + seconds + BEYOND_SECONDS
        if self._current is held:
            self._current = None

    def _machine(self) -> str:
        node = self._left.get("node") if self._left else None
        return " (%s)" % node[:100] if isinstance(node, str) and node else ""

    def _not_finished(self, asked: _Asked) -> None:
        """Ask it again of whoever is reached next, or say why not."""
        asked.held = None
        if asked.cancelled:
            self._answer(asked, REQUEST_CANCELLED, "Request cancelled")
        elif asked.answered is not None:
            self._asked.pop(asked.id or "", None)
            if not asked.answered.done():
                asked.answered.set_exception(Unavailable("the server that was asked next is stopping as well"))
        elif asked.writes:
            why = "The server of the remote '%s' was stopped%s before '%s' was finished. " % (
                self._name,
                self._machine(),
                asked.method,
            )
            self._answer(asked, RESTARTING, why + "It may have been done in part, and is not repeated: run it again")
        elif asked.again:
            why = "The server of the remote '%s' was stopped, and so was the one asked after it%s: run it again"
            self._answer(asked, RESTARTING, why % (self._name, self._machine()))
        else:
            asked.again = True
            self._wait(asked)

    def _wait(self, asked: _Asked) -> None:
        self._waiting.append(asked)
        if self._moving is None:
            self._moving = asyncio.ensure_future(self._move())

    async def _move(self) -> None:
        """Connect again, say again what this connection is, and send what waits."""
        try:
            if self._left is not None:
                self._say(
                    _log(
                        "The server of the remote '%s' is stopping%s: what it did not finish is asked again, of another "
                        "server or of this one once it is back" % (self._name, self._machine())
                    )
                )
            while self._waiting and not self._ended:
                await self._moved()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # pylint: disable=broad-except
            # Whatever it is, the client is waiting for an answer.
            if not isinstance(e, (RemoteError, OSError)):
                _logger.exception("The connection to the remote '%s' could not be made again", self._name)
            why = str(e) or type(e).__name__
            if self._left is not None:
                why = "The server of the remote '%s' was stopped%s, and no other took its place: %s" % (
                    self._name,
                    self._machine(),
                    why,
                )
            waiting, self._waiting = self._waiting, []
            for asked in waiting:
                self._answer(asked, INTERNAL_ERROR, why)
            self._end(why)
        finally:
            self._moving = None

    async def _moved(self) -> None:
        """One connection, and what waits sent over it; it may be a server that restarts as well."""
        restarted = self._left is not None
        window = None
        if restarted:
            # However long this takes, the client is to wait for it.
            seconds = max(self._until - time.monotonic(), 1.0)
            window = (seconds, "finding another server for the remote '%s'" % self._name)
            self._say(_log_event(timeouts.event(timeouts.START, window[0], None, None, window[1])))
        try:
            held = self._take_up(await self._reach(restarted))
            try:
                await self._introduce(held)
            except Unavailable:
                # It restarts as well.
                await asyncio.sleep(AGAIN_SECONDS)
                return
            except OSError:
                await self._over_with(held)
                return
        finally:
            if window is not None:
                self._say(_log_event(timeouts.event(timeouts.END, window[0], None, None, window[1])))
        if held.restarting is None:
            self._left = None
        while self._waiting and self._current is held:
            asked = self._waiting.pop(0)
            asked.held = held
            try:
                await held.send(asked.frame)
            except OSError:
                await self._over_with(held)
                return

    @staticmethod
    async def _over_with(held: _Held) -> None:
        """Wait until the reader of a tunnel that takes nothing has found out why, and seen to what went over it."""
        if held.reading is not None:
            await asyncio.wait([held.reading])

    async def _reach(self, restarted: bool) -> Any:
        while True:
            try:
                return await self._open(restarted)
            except Unavailable:
                if not restarted or time.monotonic() >= self._until:
                    raise
            await asyncio.sleep(AGAIN_SECONDS)

    async def _introduce(self, held: _Held) -> None:
        """Say to a new server what this connection said to the one before it."""
        for mode, frame in self._modes.values():
            if mode not in self._waiting:
                await held.send(frame)
        for number, load in enumerate(list(self._loads.values())):
            if load.made is None:
                # Not answered yet: it is among what waits. Or it failed, and made nothing.
                continue
            request_id = "partcad-again-%d-%d" % (id(held), number)
            message = {"jsonrpc": "2.0", "id": request_id, "method": load.method, "params": load.params}
            again = _Asked(b"".join(encode_message(message)), message)
            again.answered = asyncio.get_running_loop().create_future()
            again.held = held
            self._asked[again.id or ""] = again
            await held.send(again.frame)
            answer = await again.answered
            if "error" in answer:
                raise RemoteError(
                    "The remote '%s' was connected to again, and answered: %s"
                    % (self._name, answer["error"].get("message"))
                )
            now = _context_of(answer)
            if now is not None and load.made and now != load.made:
                held.contexts[load.made] = now

    # ---- what a server says

    @staticmethod
    def _closing(held: _Held) -> bool:
        return bool(getattr(held.tunnel, "restarting", False))

    async def _read(self, held: _Held) -> None:
        """Pass on what the server says until it closes the tunnel, and see to what it left."""
        why = None
        try:
            while True:
                data = await held.tunnel.receive()
                if data is None:
                    break
                held.incoming.feed(data)
                await self._ready()
            await held.incoming.finish()
        except asyncio.CancelledError:
            raise
        except (OSError, ValueError) as e:
            # 'FrameError' is a ValueError.
            why = str(e)
        self._all.remove(held)
        await held.tunnel.close()
        if why is None and self._writing is not held and (held.restarting is not None or self._closing(held)):
            self._leave(held, {})
            for asked in [asked for asked in self._asked.values() if asked.held is held]:
                self._not_finished(asked)
            return
        self._end(why or held.tunnel.why_closed)

    def _end(self, why: str) -> None:
        """There is nothing more to come, and the client sees its connection go."""
        if self._ended:
            return
        self._ended = True
        for asked in self._asked.values():
            if asked.answered is not None and not asked.answered.done():
                asked.answered.set_exception(RemoteError(why))
        self._ended_with(why)


def _code(body: bytes) -> Any:
    error = json.loads(body).get("error")
    return error.get("code") if isinstance(error, dict) else None


def _context_of(answer: dict) -> Optional[str]:
    result = answer.get("result")
    context = result.get("context") if isinstance(result, dict) else None
    return context if isinstance(context, str) else None


def _log_event(params: dict) -> dict:
    return {"jsonrpc": "2.0", "method": "log", "params": params}


def _log(text: str) -> dict:
    """A line as the service logs one."""
    return _log_event(
        {
            "kind": "log",
            "levelno": logging.WARNING,
            "levelname": "WARNING",
            "message": text,
            "created": time.time(),
        }
    )
