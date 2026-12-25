#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The workers: the per-workspace daemons behind the gateway, started when asked for and stopped when idle.

A worker is the daemon every client uses, found and started through the launcher
every client uses (``partcad_client.client.start_daemon``), in the server's own
state directory, with one flag more: ``--server-policy``, the file that says which
workspace it serves and what a client may set. So everything the daemon learned the
hard way -- turns per connection, cancellation, the restart on a configuration
change, the lock and the stale socket -- is kept by not touching it.

**A worker is asked for its policy before anything is sent to it.** The workspace's
daemon could have been started by something else in this state directory -- the
server's own user typing ``pc`` -- and then it has none, and does whatever it is
asked. Such a daemon is asked to make way (``--replace-different``), and one that
does not is an error, never a worker.
"""

import asyncio
import hashlib
import json
import logging
import os
import tempfile
import time
from contextlib import suppress
from typing import Awaitable, Callable, Dict, Iterable, List, Optional

from partcad_client import client as pc_client
from partcad_client import daemon as pc_daemon
from partcad_utils.frame_stream import MAX_HEADER, parse_header
from partcad_utils.framing import encode_message
from partcad_utils.server_policy import ServerPolicy
from partcad_utils.workspace import is_listening, peer_problem, socket_path

from .config import ServerConfig, server_dir
from .workspaces import Workspace

_logger = logging.getLogger("partcad_server")

POLICY_FLAG = "--server-policy"

# How long a worker has to say how it was started. Its reader answers that beside
# whatever it is serving, so a worker that does not is one that is stuck.
_ANSWER_SECONDS = 60.0
# How long a worker is waited for when it is stopped.
_STOP_SECONDS = 15.0
# How much is read from a worker at a time.
READ_SIZE = 256 * 1024


class WorkerError(RuntimeError):
    """A worker cannot be had. The message is for the server's log: it can name directories of this machine."""


class NoRoom(RuntimeError):
    """As many workers run as may, and every one of them has a connection."""


class Connection:
    """One connection to a worker, counted against it until it is closed."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, released: Callable[[], None]):
        self.reader = reader
        self.writer = writer
        self._released: Optional[Callable[[], None]] = released

    async def close(self) -> None:
        released, self._released = self._released, None
        if released is None:
            return
        released()
        self.writer.close()
        with suppress(OSError, asyncio.TimeoutError):
            await asyncio.wait_for(self.writer.wait_closed(), 5)


class Worker:
    def __init__(self, name: str, root: str):
        self.name = name
        self.root = root
        self.connections = 0
        self.running = False
        # Of a workspace this server no longer has: stopped as soon as nobody is on it.
        self.retired = False
        self.used = time.monotonic()
        # Held while it is started or stopped: a connection that arrives meanwhile
        # waits, and finds it one or the other.
        self.lock = asyncio.Lock()


class WorkerPool:
    """Starts, finds, counts and stops the workers."""

    def __init__(
        self,
        config: ServerConfig,
        start: Optional[Callable[[str, str], str]] = None,
        stop: Optional[Callable[[str], bool]] = None,
    ):
        self._config = config
        self._workers: Dict[str, Worker] = {}
        # Which workers run, and how many may, is decided by one coroutine at a time.
        self._room = asyncio.Lock()
        self._start = start or self._start_daemon
        self._stop = stop or self._stop_daemon

    def reconfigure(self, config: ServerConfig) -> None:
        """Start and stop by ``config`` from now on. A worker whose policy it changed is replaced as somebody next connects."""
        self._config = config

    # ---- the daemons, as every client starts and stops them (blocking)

    def _start_daemon(self, root: str, policy: str) -> str:
        # Not as quiet as this process, which has no console to keep clean: what a
        # worker logs is what a client that states no level of its own is told.
        args = [flag for flag in pc_client.daemon_args() if flag != "--quiet"]
        args += [POLICY_FLAG, policy]
        return pc_client.start_daemon(
            cwd=root, extra_args=args, replace_different=True, state_dir=self._config.state_dir
        )

    def _stop_daemon(self, root: str) -> bool:
        return pc_daemon.stop_daemon(root, wait=_STOP_SECONDS, state_dir=self._config.state_dir)

    def _policy_file(self, root: str) -> str:
        """The file a worker of ``root`` is told its policy by, written if it is not there.

        Named after what it says, so that a policy that changed is another file,
        and a worker started with the old one was started differently.
        """
        text = json.dumps(ServerPolicy(root, self._config.client_allow).to_dict(), sort_keys=True)
        directory = os.path.join(server_dir(self._config.state_dir), "policies")
        path = os.path.join(directory, hashlib.sha256(text.encode("utf-8")).hexdigest()[:16] + ".json")
        os.makedirs(directory, mode=0o700, exist_ok=True)
        # Written each time: a worker reads what the server says now, whatever was
        # done to the file since.
        fd, temporary = tempfile.mkstemp(prefix=".policy-", dir=directory)
        with open(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(temporary, path)
        return path

    # ---- connecting

    async def connect(self, workspace: Workspace) -> Connection:
        """A connection to the worker of ``workspace``, started first if it is not running.

        Raises :class:`NoRoom`, or :class:`WorkerError`.
        """
        # By its root, which is what a daemon is keyed by: a workspace whose
        # directory became a link to somewhere else is another worker, and the one
        # it had is stopped as it falls idle.
        root = workspace.root
        worker = self._workers.get(root)
        if worker is None:
            worker = self._workers[root] = Worker(workspace.name, root)
        worker.retired = False
        # Counted before it is started, so that nothing stops it in between.
        worker.connections += 1

        def released() -> None:
            worker.connections -= 1
            worker.used = time.monotonic()

        try:
            async with worker.lock:
                if not worker.running:
                    await self._make_room(worker)
                reader, writer = await self._open(worker)
        except BaseException:
            released()
            raise
        return Connection(reader, writer, released)

    async def _open(self, worker: Worker):
        loop = asyncio.get_running_loop()
        try:
            policy = await loop.run_in_executor(None, self._policy_file, worker.root)
            # Straight to it where it listens, as every client does; the launcher
            # only where nothing answers, or what answers is not a worker.
            endpoint = socket_path(worker.root, self._config.state_dir)
            opened = await self._try(endpoint, policy)
            if opened is None:
                endpoint = await loop.run_in_executor(None, self._start, worker.root, policy)
                opened = await self._try(endpoint, policy)
        except (OSError, RuntimeError, ValueError) as e:
            worker.running = False
            raise WorkerError("The worker of '%s' could not be started: %s" % (worker.name, e)) from e
        if opened is None:
            worker.running = False
            raise WorkerError(
                "The daemon serving %s was not started by this server, and did not make way for one that was; "
                "'pc daemon stop' in that directory ends it" % worker.root
            )
        worker.running = True
        return opened

    async def _try(self, endpoint: str, policy: str):
        """A connection to the daemon at ``endpoint``, if there is one and it runs under ``policy``; else None."""
        try:
            reader, writer = await asyncio.open_unix_connection(endpoint, limit=READ_SIZE * 2)
        except OSError:
            return None
        try:
            problem = peer_problem(writer.get_extra_info("socket"), endpoint)
            if problem is not None:
                raise WorkerError(problem)
            for piece in encode_message({"jsonrpc": "2.0", "id": 0, "method": "daemon.settings", "params": {}}):
                writer.write(piece)
            await writer.drain()
            settings = await asyncio.wait_for(_read_settings(reader), _ANSWER_SECONDS)
            if runs_under(settings, policy):
                return reader, writer
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError):
            pass
        except BaseException:
            writer.close()
            raise
        writer.close()
        return None

    async def _make_room(self, worker: Worker) -> None:
        """Have one worker fewer than may run, by stopping the idle one used longest ago; :class:`NoRoom` if none is."""
        async with self._room:
            running = [other for other in self._workers.values() if other.running]
            if len(running) >= self._config.workers_max:
                idle = [other for other in running if not other.connections and not other.lock.locked()]
                if not idle:
                    raise NoRoom()
                await self._stop_worker(min(idle, key=lambda other: other.used))
            # Said now, so that another being started at the same moment counts it.
            worker.running = True

    # ---- stopping

    async def _stop_worker(self, worker: Worker) -> None:
        async with worker.lock:
            if not worker.running or worker.connections:
                return
            loop = asyncio.get_running_loop()
            with suppress(OSError):
                await loop.run_in_executor(None, self._stop, worker.root)
            worker.running = False
            _logger.info("Stopped the worker of '%s'", worker.name)

    async def stop_idle(self, now: Optional[float] = None) -> List[str]:
        """Stop each worker nobody has been connected to for ``workers.idleTimeout``; the names of those stopped."""
        now = time.monotonic() if now is None else now
        due = [
            worker
            for worker in self._workers.values()
            if worker.running
            and not worker.connections
            and (worker.retired or now - worker.used >= self._config.idle_timeout)
        ]
        await asyncio.gather(*(self._stop_worker(worker) for worker in due))
        return [worker.name for worker in due if not worker.running]

    async def reap(self, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        """Stop idle workers as they become so, for as long as the server runs."""
        while True:
            await sleep(min(max(self._config.idle_timeout / 4, 0.2), 30.0))
            await self.stop_idle()

    async def stop_all(self) -> None:
        """Stop every worker, whoever is still connected: the server is going."""

        async def stop(worker: Worker) -> None:
            loop = asyncio.get_running_loop()
            with suppress(OSError):
                await loop.run_in_executor(None, self._stop, worker.root)
            worker.running = False

        await asyncio.gather(*(stop(worker) for worker in self._workers.values() if worker.running))

    async def adopt(self, workspaces: Iterable[Workspace]) -> None:
        """Count the workers a server before this one left running ('shutdown.workers: keep'), so that they are stopped too.

        Whether each is a worker of this server's is asked when somebody connects.
        """
        loop = asyncio.get_running_loop()
        for workspace in workspaces:
            root = workspace.root
            endpoint = socket_path(root, self._config.state_dir)
            if root not in self._workers and await loop.run_in_executor(None, is_listening, endpoint):
                worker = self._workers[root] = Worker(workspace.name, root)
                worker.running = True

    # ---- what is said of them

    def in_use(self, workspace: Workspace) -> bool:
        worker = self._workers.get(workspace.root)
        return worker is not None and worker.connections > 0

    def retire(self, workspace: Workspace) -> None:
        """Have the worker of a workspace that is no longer served stop as soon as nobody is on it."""
        worker = self._workers.get(workspace.root)
        if worker is not None:
            worker.retired = True

    def running(self, workspace: Workspace) -> bool:
        worker = self._workers.get(workspace.root)
        return worker is not None and worker.running

    def status(self) -> List[dict]:
        return [
            {"workspace": worker.name, "connections": worker.connections}
            for worker in self._workers.values()
            if worker.running
        ]


def runs_under(settings, policy: str) -> bool:
    """Whether a daemon's launch settings say it was started with the policy in the file ``policy``."""
    if not isinstance(settings, list):
        return False
    return any(flag == POLICY_FLAG and value == policy for flag, value in zip(settings, settings[1:]))


async def _read_settings(reader: asyncio.StreamReader):
    """What the answer to 'daemon.settings' says. The first message of a connection, before any other is asked for."""
    head = await reader.readuntil(b"\r\n\r\n")
    if len(head) > MAX_HEADER:
        raise ValueError("a worker's answer has no end of its header")
    header = parse_header(head[:-4])
    answer = json.loads(await reader.readexactly(header.total))
    result = answer.get("result") if isinstance(answer, dict) else None
    return result.get("settings") if isinstance(result, dict) else None
