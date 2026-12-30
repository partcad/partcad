#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The workspaces a server has: a name, a directory of this machine, where its files come from, and who may use it.

Section 6 of ``docs/design/server.md``. The directory is an ordinary PartCAD
workspace; what is here is which name is which directory, whether it can be served
now, and the list as it is changed while the server runs.
"""

import asyncio
import json
import logging
import os
import tempfile
from typing import Any, Callable, Dict, List, Optional, Set

from partcad_utils.pcignore import PACKAGE_FILE
from partcad_utils.workspace import determine_root_path

from .auth import Principal
from .config import ConfigError, ServerConfig, WorkspaceConfig, hold_workspaces, workspace_entry
from .repository import Repository, RepositoryError, Status
from .roles import Roles, role_on

_logger = logging.getLogger("partcad_service_json_rpc.server")

# Not cloned yet: it is, when somebody asks for it.
ABSENT = "absent"
CLONING = "cloning"
READY = "ready"
DIRTY = "dirty"
FAILED = "failed"

DIRECTORY = "directory"
GIT = "git"

# How long somebody who asks for a workspace waits for its clone. Past it they are
# told to come back, and it goes on being made: a proxy in front of the server gives
# up on an answer after about a minute.
CLONE_WAIT_SECONDS = 45.0


# How long a server that stops waits for a clone to be moved.
_CLOSE_SECONDS = 10.0


# Entered around what changes a workspace's files.
Turn = Callable[["Workspace"], Any]


class Preparing(RuntimeError):
    """The workspace is being cloned, and is not there yet."""


class Workspace:
    """One workspace: ``directory`` as it was configured, ``root`` as every process means it."""

    source = DIRECTORY

    def __init__(self, config: WorkspaceConfig):
        self.name = config.name
        self.directory = config.directory
        self.access = config.access
        self.read_only = config.read_only

    @property
    def root(self) -> str:
        """The directory with every link followed: what a daemon started in it finds itself in, and is keyed by."""
        return os.path.realpath(self.directory)

    def _problem(self) -> Optional[str]:
        """Why it cannot be served as it is now, or None.

        Asked each time rather than once: a share can be mounted after the server
        started, and a package can be written into an empty directory.
        """
        root = self.root
        if not os.path.isdir(root):
            return "its directory %s is not there" % root
        if not os.path.isfile(os.path.join(root, PACKAGE_FILE)):
            return "there is no %s in %s" % (PACKAGE_FILE, root)
        found = determine_root_path(root)
        if found != root:
            # PartCAD would load the outer package, which this connection is not to have.
            return "its directory %s is inside another package, %s: a '.pcignore' file in it keeps them apart" % (
                root,
                found,
            )
        return None

    async def problem(self) -> Optional[str]:
        return await asyncio.to_thread(self._problem)

    async def prepare(self) -> Optional[str]:
        """Have it there to be served; why it cannot be, or None. May raise :class:`Preparing`."""
        return await self.problem()

    async def describe(self) -> Dict[str, Any]:
        """What ``server.workspace.list`` says of it beside its name."""
        return {"source": self.source, "state": READY if await self.problem() is None else FAILED}

    async def close(self) -> None:
        """Give up what is being done to it."""


class GitWorkspace(Workspace):
    """A workspace the server cloned, and moves to its ref when it is asked to."""

    source = GIT

    def __init__(self, config: WorkspaceConfig, root: str, turn: Turn):
        super().__init__(config)
        assert config.git is not None
        # Beside the clones' own names, none of which begins with a dot.
        self.repository = Repository(
            config.git.url, config.git.ref, os.path.join(root, config.name), turn=lambda: turn(self)
        )
        self.refresh = config.git.refresh
        self._making: Optional["asyncio.Task[None]"] = None
        # Whether the last attempt to fetch it went wrong, which leaves it served as it was.
        self._stale = False
        self._moving: Set["asyncio.Task[Any]"] = set()

    async def prepare(self) -> Optional[str]:
        if self._making is None or self._making.done():
            self._making = asyncio.ensure_future(self.repository.ensure())
            self._making.add_done_callback(self._made)
        try:
            # Whoever asks may give up, and it goes on: the next one finds more of it done.
            await asyncio.wait_for(asyncio.shield(self._making), CLONE_WAIT_SECONDS)
        except asyncio.TimeoutError as e:
            raise Preparing("the workspace '%s' is being cloned" % self.name) from e
        except RepositoryError as e:
            return str(e)
        return await self.problem()

    def _made(self, making: "asyncio.Task[None]") -> None:
        # Said here, since whoever asked for it may have gone.
        if not making.cancelled() and making.exception() is not None:
            _logger.error("The workspace '%s' could not be cloned: %s", self.name, making.exception())

    async def sync(self, discard: bool = False):
        """See :meth:`Repository.sync`. Gone through with though whoever asked goes: a checkout is not left half done."""
        moving = asyncio.ensure_future(self._sync(discard))
        self._moving.add(moving)
        moving.add_done_callback(self._moving.discard)
        return await asyncio.shield(moving)

    async def _sync(self, discard: bool):
        self._stale = True
        try:
            moved = await self.repository.sync(discard)
        except RepositoryError as e:
            self._stale = not getattr(e, "status", None)
            raise
        self._stale = False
        return moved

    async def describe(self) -> Dict[str, Any]:
        said: Dict[str, Any] = {"source": self.source, "ref": self.repository.ref}
        if self._making is not None and not self._making.done():
            return {**said, "state": CLONING if not self.repository.present() else READY}
        if not self.repository.present():
            failed = self._making is not None and not self._making.cancelled() and self._making.exception() is not None
            return {**said, "state": FAILED if failed else ABSENT}
        try:
            status = await self.repository.status()
        except RepositoryError as e:
            _logger.warning("The clone of the workspace '%s' cannot be read: %s", self.name, e)
            return {**said, "state": FAILED}
        said.update(standing(status), stale=self._stale)
        if await self.problem() is not None:
            return {**said, "state": FAILED}
        return {**said, "state": DIRTY if status.dirty else READY}

    async def close(self) -> None:
        if self._moving:
            await asyncio.wait(self._moving, timeout=_CLOSE_SECONDS)
        doing = [*self._moving, *([self._making] if self._making is not None else [])]
        for task in doing:
            task.cancel()
        await asyncio.gather(*doing, return_exceptions=True)


def standing(status: Status) -> Dict[str, Any]:
    """Where a clone is against its ref, for whoever asks."""
    return {"commit": status.commit, "changes": status.changed, "ahead": status.ahead, "behind": status.behind}


class Workspaces:
    """Every workspace the server knows, by name: the configured ones, and those added to it while it runs.

    The second are in a file of the server's own, so that a server started again has
    them. One that is in the configuration as well is what the configuration says.
    """

    def __init__(self, config: ServerConfig, turn: Turn, keeping: Optional["Workspaces"] = None):
        """``turn`` is what is entered to change the files of a workspace (``Daemon.turn``).

        ``keeping`` is the list before this one: what is the same in both goes on, a clone being made included.
        """
        self._turn = turn
        self._config = config
        self._configured = {workspace.name for workspace in config.workspaces}
        self._path = os.path.join(config.server_dir, "workspaces.yaml")
        self._added: Dict[str, Any] = {}
        workspaces = list(config.workspaces)
        kept_apart = self._read()
        if kept_apart and config.workspaces_fixed:
            _logger.warning(
                "The list of workspaces is the configuration's alone ('workspaces.fixed'): what was added to this "
                "server while it was not, in %s, is not served",
                self._path,
            )
            kept_apart = []
        for entry in kept_apart:
            made = workspace_entry(config, entry)
            if made.name in self._configured:
                _logger.warning("The workspace '%s' is in the configuration, and is as it says there", made.name)
                continue
            self._added[made.name] = entry
            workspaces.append(made)
        hold_workspaces(workspaces)
        self._entries: Dict[str, WorkspaceConfig] = {made.name: made for made in workspaces}
        self._by_name: Dict[str, Workspace] = {}
        for made in workspaces:
            same = keeping is not None and keeping._entries.get(made.name) == made
            kept = keeping.get(made.name) if same and keeping is not None else None
            self._by_name[made.name] = kept if kept is not None else self._make(made)

    def _make(self, config: WorkspaceConfig) -> Workspace:
        if config.git is None:
            return Workspace(config)
        return GitWorkspace(config, self._config.workspaces_root, self._turn)

    def _read(self) -> List[Any]:
        import yaml

        try:
            with open(self._path, encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except FileNotFoundError:
            return []
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise ConfigError("The workspaces added to this server cannot be read from %s: %s" % (self._path, e)) from e
        entries = data.get("list") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise ConfigError("%s is not a list of workspaces this server wrote" % self._path)
        return entries

    def _write(self, added: Dict[str, Any]) -> None:
        fd, temporary = tempfile.mkstemp(prefix=".workspaces-", dir=os.path.dirname(self._path))
        try:
            with open(fd, "w", encoding="utf-8") as f:
                f.write("# Written by 'server.workspace.add' and 'remove': the server reads it as it starts.\n")
                # JSON is YAML, and is written the same by every version of everything.
                json.dump({"list": list(added.values())}, f, indent=2)
                f.write("\n")
            os.replace(temporary, self._path)
        except BaseException:
            os.unlink(temporary)
            raise

    def __iter__(self):
        return iter(list(self._by_name.values()))

    def get(self, name: str) -> Optional[Workspace]:
        return self._by_name.get(name)

    def visible_to(self, principal: Principal, roles: Roles) -> List[Workspace]:
        """Those ``principal`` holds a role on, by name."""
        return [
            workspace
            for _, workspace in sorted(self._by_name.items())
            if role_on(principal, roles, workspace.access) is not None
        ]

    def add(self, entry: Any) -> Workspace:
        """One more, kept for the next start as well; :class:`ConfigError` where it cannot be one."""
        made = workspace_entry(self._config, entry)
        hold_workspaces([*self._entries.values(), made])
        added = {**self._added, made.name: entry}
        self._write(added)
        self._added = added
        self._entries[made.name] = made
        workspace = self._by_name[made.name] = self._make(made)
        return workspace

    def remove(self, name: str) -> Workspace:
        """Take one that was added out of the list; its files stay where they are."""
        if name in self._configured:
            raise ConfigError(
                "The workspace '%s' is in the server's configuration, which is where it is removed" % name
            )
        added = {other: entry for other, entry in self._added.items() if other != name}
        self._write(added)
        self._added = added
        del self._entries[name]
        return self._by_name.pop(name)
