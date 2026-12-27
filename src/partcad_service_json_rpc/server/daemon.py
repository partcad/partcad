#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The daemon this server is: the session every workspace is served from, and who is on each of them.

One for the process (section 5.6 of ``docs/design/server.md``). It serves requests
exactly as the daemon of a user's own machine does -- the same registry, the same
turns, the same writer that drops a client that stopped reading -- and what makes a
client of it a client of a server is its connection's policy
(``core.serving.Client``). Nothing here runs on the thread that listens but the
bookkeeping: requests are served on ``transport.dispatch``'s threads.
"""

import asyncio
import contextlib
from collections import Counter
from typing import Any, Callable, Dict, Mapping, Optional

from partcad_utils.server_policy import ServerPolicy

from ..core import operations
from ..core.serving import Client
from ..core.session import Session
from ..rpc import turns
from ..rpc.dispatcher import Dispatcher, Handler
from ..transport.connection import Connection
from ..transport.dispatch import Dispatch, Hold, default_contexts
from .config import ServerConfig
from .workspaces import Workspace


class Leaving(Exception):
    """The turn of a workspace is not to be had any more: the server is about to end."""


# Asked by nobody but this: a method of the server's is answered by the gateway,
# and never handed on ('app.Gateway._own_method').
_WARM_UP = "server.warmup"


class Daemon:
    """Serves the workspaces of one server, and knows how many connections each has."""

    def __init__(
        self,
        config: ServerConfig,
        session: Optional[Session] = None,
        registry: Optional[Mapping[str, Handler]] = None,
    ):
        if registry is None:
            from ..rpc.methods import build_registry

            registry = {**build_registry(), _WARM_UP: operations.warm_up}
        self._config = config
        self.session = session if session is not None else Session()
        self.dispatch = Dispatch(
            Dispatcher(registry),
            self.session,
            name="partcad-server",
            requests=config.max_requests,
            contexts=config.max_contexts or default_contexts(),
        )
        # By the root each connection was opened on, which is what is served.
        self._connections: "Counter[str]" = Counter()
        self._clients: Dict[Connection, Client] = {}

    def reconfigure(self, config: ServerConfig) -> None:
        """Serve by ``config`` from now on, the connections that are open included."""
        narrowed = config.client_allow != self._config.client_allow
        self._config = config
        self.dispatch.limit(config.max_requests, config.max_contexts or default_contexts())
        if not narrowed:
            return
        for client in self._clients.values():
            client.policy = ServerPolicy(client.policy.root, config.client_allow)
        # And what was made from a configuration a client may not set any more is
        # made again: in the turn of whoever uses it.
        for turn in set(self.session.context_turns.values()):
            self._forget(turn)

    # ---- connections

    def connect(self, workspace: Workspace, write: Callable[[dict], None]) -> Connection:
        """One client's connection to ``workspace``, held to it; :meth:`disconnect` ends it."""
        root = workspace.root
        client = Client(ServerPolicy(root, self._config.client_allow))
        connection = Connection(self.session, self.dispatch, write, client=client)
        self._clients[connection] = client
        self._connections[root] += 1
        return connection

    def disconnect(self, connection: Connection) -> None:
        """The client has gone: what it asked for is stopped, there being nobody to read it."""
        client = self._clients.pop(connection, None)
        if client is None:
            return
        connection.requests.cancel_all()
        connection.close()
        root = client.policy.root
        self._connections[root] -= 1
        if self._connections[root] <= 0:
            del self._connections[root]

    # ---- a workspace's turn

    @contextlib.asynccontextmanager
    async def turn(self, workspace: Workspace):
        """The turn of ``workspace``: no request of anybody's is served on it meanwhile, and what runs has ended."""
        loop = asyncio.get_running_loop()
        had = loop.create_future()

        def entered() -> None:
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(lambda: had.done() or had.set_result(None))

        def dropped() -> None:
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(lambda: had.done() or had.set_exception(Leaving("the server is ending")))

        hold = Hold(turns.workspace_turn(workspace.root), entered, dropped)
        self.dispatch.hold(hold)
        try:
            await had
            yield
        finally:
            hold.release()

    async def warm_up(self, workspace: Workspace) -> Optional[str]:
        """Load ``workspace`` and build the sandboxes it asks for, in its turn, as its first request would; what failed."""
        loop = asyncio.get_running_loop()
        answered = loop.create_future()

        def write(message: dict) -> None:
            if "method" not in message:
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(lambda: answered.done() or answered.set_result(message))

        connection = self.connect(workspace, write)
        try:
            params = {"url": "file://" + workspace.root}
            connection.take({"jsonrpc": "2.0", "id": 1, "method": _WARM_UP, "params": params})
            message = await answered
        finally:
            self.disconnect(connection)
        if "error" in message:
            return str(message["error"].get("message"))
        return "; ".join(message["result"]["problems"]) or None

    def forget(self, workspace: Workspace) -> None:
        """Let go of what is loaded of ``workspace``, once nobody is using it."""
        self._forget(turns.workspace_turn(workspace.root))

    def _forget(self, turn: str) -> None:
        def entered() -> None:
            self.session.forget_contexts(turn)
            hold.release()

        hold = Hold(turn, entered)
        self.dispatch.hold(hold)

    # ---- what is said of them

    def connections(self, workspace: Workspace) -> int:
        return self._connections.get(workspace.root, 0)

    def warm(self, workspace: Workspace) -> bool:
        """Whether something of ``workspace`` is loaded."""
        turn = turns.workspace_turn(workspace.root)
        return any(self.session.context_turns.get(each) == turn for each in list(self.session.contexts))

    def status(self) -> Dict[str, Any]:
        return {"contexts": len(self.session.contexts), "requests": self.dispatch.counts()}

    # ---- stopping

    def serve_no_more(self, why: str, code: int) -> None:
        """Answer what waits for its turn with ``why``, and start nothing: what is running goes on."""
        self.dispatch.stop(why, code)

    def stop(self) -> None:
        """Serve nothing more, and stop what of the rest can be stopped."""
        for connection in list(self._clients):
            self.disconnect(connection)
        self.dispatch.stop()

    async def idle(self, seconds: float) -> bool:
        """Wait until nothing is being served; False if ``seconds`` ran out first."""
        deadline = asyncio.get_running_loop().time() + seconds
        while self.dispatch.counts()["running"]:
            if asyncio.get_running_loop().time() >= deadline:
                return False
            await asyncio.sleep(0.05)
        return True
