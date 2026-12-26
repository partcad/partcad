#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A clone of a repository, kept at a ref: what is behind a ``git`` workspace (section 6.2 of ``docs/design/server.md``).

With the ``git`` program, which knows this machine's certificates, proxies, credential
helpers and LFS, and is what whoever runs the server already gave access to the
repository. What the server's own user configuration says of a host (``git.auth``)
is offered to it as well; a client's never is, since none ever comes here.

**A working tree with something of its own in it is not moved.** PartCAD's own
commands write into it, and a file nobody committed is on no other machine. So
moving is a checkout, which refuses to write over a change, and only :meth:`sync`
with ``discard`` throws anything away.
"""

import asyncio
import contextlib
import logging
import os
import re
import shutil
import signal
import tempfile
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Tuple
from urllib.parse import urlsplit

_logger = logging.getLogger("partcad_service_json_rpc.server")

# How long a question of the clone itself may take, and a conversation with the
# repository's host. The second is for what is large: a transfer that has stopped is
# given up much sooner ('http.lowSpeedTime').
_LOCAL_SECONDS = 120.0
_REMOTE_SECONDS = 3600.0
_STALLED_SECONDS = 60
# How many changed files are named to whoever asked for a sync.
_NAMED = 20

# A ref as git takes one, and no option to it.
REF = re.compile(r"(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._/+-]{0,254}")
_SCP_LIKE = re.compile(r"(?P<user>[A-Za-z0-9_][A-Za-z0-9_.+-]*)@(?P<host>[A-Za-z0-9][A-Za-z0-9_.-]*):(?P<path>[^-].*)")
_COMMIT = re.compile(r"[0-9a-f]{7,64}")

# What is remembered in the clone's own configuration: the ref it was last moved to,
# and the commit that was. A branch that was rewritten has that commit no more, and
# it is still not a commit somebody made here.
_REF_KEY = "partcad.ref"
_AT_KEY = "partcad.commit"


class RepositoryError(RuntimeError):
    """The clone cannot be made or moved. The message is for the server's log: it says what git said."""


class Changed(RepositoryError):
    """The working tree has something of its own in it, and was left as it is."""

    def __init__(self, status: "Status"):
        super().__init__("it has changes of its own")
        self.status = status


class Status(NamedTuple):
    # Whole, and None for a repository with no commit at all.
    commit: Optional[str]
    # How many files the working tree has changed or added, and what a few of them are.
    changed: int
    changes: Tuple[str, ...]
    # How many commits the clone has that its ref has not, and the other way round.
    ahead: int
    behind: int

    @property
    def dirty(self) -> bool:
        return self.changed > 0 or self.ahead > 0


def url_problem(url: str) -> Optional[str]:
    """Why a workspace is not cloned from ``url``, or None.

    What is cloned is run: a CAD script is a program. So it is not fetched over a
    connection anybody on the way can write into, and nothing git would take for an
    option, or for the name of a program to run (``ext::``), is a URL here.
    """
    if _SCP_LIKE.fullmatch(url) or os.path.isabs(url):
        return None
    try:
        parts = urlsplit(url)
    except ValueError as e:
        return "is not a URL: %s" % e
    if parts.scheme not in ("https", "ssh", "file"):
        return "has to be 'https://', 'ssh://' or '<user>@<host>:<path>'"
    if parts.password is not None or (parts.scheme == "https" and parts.username is not None):
        return (
            "has a credential in it, which every report of the configuration would show: 'git.auth' is where one goes"
        )
    if parts.query or parts.fragment:
        return "has more after its path"
    if parts.scheme != "file" and (not parts.hostname or parts.hostname.startswith("-")):
        return "has no host"
    if parts.username is not None and parts.username.startswith("-"):
        return "has a user that is an option"
    return None


def _host(url: str) -> Tuple[str, str]:
    """The host of ``url``, and the part of it git matches a credential's configuration by."""
    found = _SCP_LIKE.fullmatch(url)
    if found:
        return found["host"], ""
    parts = urlsplit(url)
    return parts.hostname or "", "%s://%s" % (parts.scheme, parts.netloc)


def environment(url: str, auth: Mapping[str, Any], environ: Mapping[str, str], askpass: str) -> Dict[str, str]:
    """What git is run with: never asking anybody anything, and with the credential ``git.auth`` has for this host.

    A credential is in the environment and not in the arguments, which any user of
    the machine can list; and it is offered to this one host, so that a repository
    whose LFS files, or whose redirect, are somebody else's is not how to collect it.
    """
    env = {k: v for k, v in environ.items() if k not in ("GIT_ASKPASS", "SSH_ASKPASS", "GIT_DIR", "GIT_WORK_TREE")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    settings = [
        # A hook is a program of the repository's or of whoever last wrote into the clone.
        ("core.hooksPath", os.devnull),
        ("core.fsmonitor", "false"),
        ("protocol.ext.allow", "never"),
        ("submodule.recurse", "false"),
        ("advice.detachedHead", "false"),
        ("http.lowSpeedLimit", "1"),
        ("http.lowSpeedTime", str(_STALLED_SECONDS)),
    ]
    host, base = _host(url)
    entry = auth.get(host) or auth.get("default") or {}
    if base.startswith("https://") and entry.get("password"):
        name, password = str(entry.get("username") or "git"), str(entry["password"])
        if "\n" in name + password or "\0" in name + password:
            raise RepositoryError("'git.auth' has a credential for %s with a line break in it" % host)
        env.update(PARTCAD_GIT_USERNAME=name, PARTCAD_GIT_PASSWORD=password)
        helper = (
            '!f() { test "$1" = get && '
            'printf "username=%s\\npassword=%s\\n" "$PARTCAD_GIT_USERNAME" "$PARTCAD_GIT_PASSWORD"; }; f'
        )
        # The empty one first: it forgets the helpers named before it.
        settings += [("credential.%s.helper" % base, ""), ("credential.%s.helper" % base, helper)]
    if not base.startswith(("https://", "file://")):
        # With nobody to answer, a host nobody has met is refused rather than asked about.
        options = "-o BatchMode=yes"
        key = entry.get("sshKey")
        if key:
            key = os.path.expanduser(str(key))
            options = "-i %s -o IdentitiesOnly=yes " % _quoted(key)
            if entry.get("sshKeyPassphrase"):
                # 'BatchMode' would not ask even this.
                env.update(
                    PARTCAD_GIT_PASSPHRASE=str(entry["sshKeyPassphrase"]),
                    SSH_ASKPASS=askpass,
                    SSH_ASKPASS_REQUIRE="force",
                )
                options += "-o StrictHostKeyChecking=yes -o PasswordAuthentication=no -o NumberOfPasswordPrompts=1"
            else:
                options += "-o BatchMode=yes"
        env["GIT_SSH_COMMAND"] = "%s %s" % (env.get("GIT_SSH_COMMAND") or "ssh", options)
    count = int(env["GIT_CONFIG_COUNT"]) if env.get("GIT_CONFIG_COUNT", "").isdecimal() else 0
    for number, (key, value) in enumerate(settings, count):
        env["GIT_CONFIG_KEY_%d" % number], env["GIT_CONFIG_VALUE_%d" % number] = key, value
    env["GIT_CONFIG_COUNT"] = str(count + len(settings))
    return env


def _quoted(path: str) -> str:
    import shlex

    return shlex.quote(path)


class Repository:
    """The clone of ``url`` in ``directory``, meant to be at ``ref`` -- a branch, a tag or a commit; None for the default branch.

    ``turn`` is entered around what changes the files of one that is there: whoever
    reads them has finished by then, and nobody begins until it is done.
    """

    def __init__(
        self,
        url: str,
        ref: Optional[str],
        directory: str,
        auth: Optional[Mapping[str, Any]] = None,
        turn: Callable[[], Any] = contextlib.nullcontext,
    ):
        self._turn = turn
        self.url = url
        self.ref = ref
        self.directory = directory
        self._auth = auth
        # One thing at a time is done to a clone.
        self._lock = asyncio.Lock()
        # Whether 'ensure' found it good since this server started. A connection does
        # not wait for a fetch that happens to be under way.
        self._ensured = False

    # ---- running git

    def _environment(self) -> Dict[str, str]:
        auth = self._auth
        if auth is None:
            # The server's own configuration, and nobody else's: a client's 'git.auth'
            # is not among what is taken from it, and is never told to this.
            from partcad_utils.user_config import user_config

            auth = user_config.git_auth.to_dict()
        return environment(self.url, auth or {}, os.environ, self._askpass())

    def _askpass(self) -> str:
        """The program 'ssh' gets a key's passphrase from. Its text holds none."""
        path = os.path.join(os.path.dirname(self.directory), ".askpass")
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o700)
            with open(fd, "w", encoding="utf-8") as f:
                f.write('#!/bin/sh\nprintf "%s\\n" "$PARTCAD_GIT_PASSPHRASE"\n')
        return path

    async def _git(self, *args: str, cwd: Optional[str] = None, seconds: float = _LOCAL_SECONDS) -> str:
        """What git prints, or :class:`RepositoryError` with what it said."""
        env = await asyncio.get_running_loop().run_in_executor(None, self._environment)
        try:
            process = await asyncio.create_subprocess_exec(
                "git",
                *args,
                cwd=cwd or self.directory,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                # With what it starts -- 'ssh', 'git-lfs' -- it is one group, ended together.
                start_new_session=True,
            )
        except OSError as e:
            raise RepositoryError("'git' could not be run: %s" % e) from e
        try:
            out, err = await asyncio.wait_for(process.communicate(), seconds)
        except asyncio.TimeoutError as e:
            raise RepositoryError("'git %s' took more than %gs" % (args[0], seconds)) from e
        finally:
            if process.returncode is None:
                await _end(process)
        if process.returncode != 0:
            said = err.decode("utf-8", errors="replace").strip()
            raise RepositoryError("'git %s' failed (%d): %s" % (args[0], process.returncode, said[-2000:]))
        return out.decode("utf-8", errors="replace")

    async def _has(self, name: str) -> Optional[str]:
        """The commit ``name`` is, or None where the clone has none of that name."""
        try:
            return (await self._git("rev-parse", "--verify", "--quiet", "--end-of-options", name + "^{commit}")).strip()
        except RepositoryError:
            return None

    # ---- what is there

    def present(self) -> bool:
        return os.path.isdir(os.path.join(self.directory, ".git"))

    async def _target(self) -> Tuple[Optional[str], str]:
        """The branch and the commit the ref is, as they were last fetched; the branch is None for a tag or a commit."""
        ref = self.ref
        if ref is None:
            head = await self._git("symbolic-ref", "--short", "refs/remotes/origin/HEAD")
            ref = head.strip()[len("origin/") :]
        ref = ref[len("refs/heads/") :] if ref.startswith("refs/heads/") else ref
        commit = await self._has("refs/remotes/origin/" + ref)
        if commit is not None:
            return ref, commit
        commit = await self._has("refs/tags/" + ref)
        if commit is None and _COMMIT.fullmatch(ref):
            commit = await self._has(ref)
        if commit is None:
            raise RepositoryError("the repository has no branch, tag or commit '%s'" % ref)
        return None, commit

    async def status(self) -> Status:
        listed = await self._git("status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignore-submodules=all")
        changes: List[str] = []
        entries = iter(listed.split("\0"))
        for entry in entries:
            if not entry:
                continue
            changes.append(entry[3:])
            if entry[0] in "RC":
                # A rename says where it was from as well.
                next(entries, None)
        head = await self._has("HEAD")
        ahead = behind = 0
        if head is not None:
            with contextlib.suppress(RepositoryError):
                _, target = await self._target()
                counted = await self._git("rev-list", "--left-right", "--count", "%s...%s" % (head, target))
                ahead, behind = (int(count) for count in counted.split())
                if ahead:
                    # A commit another branch or a tag there has is on another machine too:
                    # what moving would lose is what nobody else has.
                    moved_to = await self._has(await self._remembered(_AT_KEY) or "refs/none")
                    known = [moved_to] if moved_to else []
                    own = await self._git("rev-list", "--count", head, "--not", *known, "--remotes=origin", "--tags")
                    ahead = int(own)
        return Status(head, len(changes), tuple(changes[:_NAMED]), ahead, behind)

    # ---- making it and moving it

    async def ensure(self) -> None:
        """Clone it if it is not there; and where the configuration names another ref than it was moved to, move it.

        The second only where nothing would be lost, and saying so where it is not:
        a workspace that was served yesterday is served today.
        """
        if self._ensured and self.present():
            return
        async with self._lock:
            if not self.present():
                await self._clone()
                self._ensured = True
                return
            origin = (await self._git("config", "--get", "remote.origin.url")).strip()
            if origin != self.url:
                raise RepositoryError(
                    "%s holds a clone of another repository: move it away, or give the workspace another name"
                    % self.directory
                )
            moved_to = await self._remembered(_REF_KEY)
            self._ensured = True
            if moved_to == (self.ref or ""):
                return
            try:
                await self._move(discard=False)
            except RepositoryError as e:
                _logger.warning(
                    "%s stays at '%s' and is not moved to '%s': %s", self.directory, moved_to, self.ref or "HEAD", e
                )

    async def sync(self, discard: bool = False) -> Tuple[Optional[str], Status]:
        """Fetch, and move the working tree to its ref: the commit it was at, and what it is now.

        :class:`Changed` where it has something of its own, unless ``discard`` throws
        that away.
        """
        async with self._lock:
            if not self.present():
                await self._clone()
                return None, await self.status()
            before = await self._has("HEAD")
            await self._move(discard)
            return before, await self.status()

    async def _remembered(self, key: str) -> str:
        try:
            return (await self._git("config", "--local", "--get", key)).strip()
        except RepositoryError:
            return ""

    async def _move(self, discard: bool) -> None:
        await self._git(
            "fetch",
            "--quiet",
            "--prune",
            "--force",
            "--tags",
            "origin",
            "+refs/heads/*:refs/remotes/origin/*",
            seconds=_REMOTE_SECONDS,
        )
        if self.ref is None:
            await self._git("remote", "set-head", "origin", "--auto", seconds=_REMOTE_SECONDS)
        elif _COMMIT.fullmatch(self.ref) and await self._has(self.ref) is None:
            # On no branch and no tag: a host may give it all the same, asked by its whole name.
            with contextlib.suppress(RepositoryError):
                await self._git("fetch", "--quiet", "origin", self.ref, seconds=_REMOTE_SECONDS)
        # What is above can take as long as a network does, and changes no file.
        branch, commit = await self._target()
        if discard:
            async with self._turn():
                await self._git("reset", "--quiet", "--hard")
                # What an ignored file is, the repository says is made again; it stays.
                await self._git("clean", "--quiet", "-ffd")
                await self._checkout(branch, commit, force=True)
            return
        await self._hold_clean()
        if commit == await self._has("HEAD") and await self._remembered(_REF_KEY) == (self.ref or ""):
            # Where it is meant to be: nobody is made to wait for nothing.
            return
        async with self._turn():
            # Looked at again: what had the turn before may have written, or committed.
            await self._hold_clean()
            await self._checkout(branch, commit)

    async def _hold_clean(self) -> None:
        status = await self.status()
        if status.dirty:
            raise Changed(status)

    async def _checkout(self, branch: Optional[str], commit: str, force: bool = False) -> None:
        """A checkout and not a reset: a file written since it was looked at is refused, not written over."""
        how = ["checkout", "--quiet", *(["--force"] if force else [])]
        if branch is not None:
            await self._git(*how, "-B", branch, "refs/remotes/origin/" + branch, seconds=_REMOTE_SECONDS)
        else:
            await self._git(*how, "--detach", commit, seconds=_REMOTE_SECONDS)
        await self._git("config", "--local", _REF_KEY, self.ref or "")
        await self._git("config", "--local", _AT_KEY, commit)

    async def _clone(self) -> None:
        """Beside where it goes, and moved there whole: what is in a workspace's place is a clone that ended well."""
        parent, name = os.path.split(self.directory)
        os.makedirs(parent, mode=0o700, exist_ok=True)
        if os.path.lexists(self.directory):
            raise RepositoryError("there is something at %s that is no clone, and it is left alone" % self.directory)
        for left in os.listdir(parent):
            # Of a server that was killed while it cloned: one server has this directory.
            if left.startswith(".cloning-%s-" % name):
                await asyncio.to_thread(_remove, os.path.join(parent, left))
        temporary = tempfile.mkdtemp(prefix=".cloning-%s-" % name, dir=parent)
        made = Repository(self.url, self.ref, os.path.join(temporary, name), self._auth)
        try:
            await self._git(
                "clone",
                "--quiet",
                "--no-checkout",
                "--",
                self.url,
                made.directory,
                cwd=temporary,
                seconds=_REMOTE_SECONDS,
            )
            if shutil.which("git-lfs"):
                # Written into the clone, so that whoever runs git in it later -- the
                # daemon, somebody by hand -- agrees with it about what has changed.
                for key, value in (
                    ("clean", "git-lfs clean -- %f"),
                    ("smudge", "git-lfs smudge -- %f"),
                    ("process", "git-lfs filter-process"),
                    ("required", "true"),
                ):
                    await made._git("config", "--local", "filter.lfs." + key, value)
            branch, commit = await made._target_or_fetch()
            await made._checkout(branch, commit)
            os.rename(made.directory, self.directory)
        finally:
            await asyncio.to_thread(_remove, temporary)

    async def _target_or_fetch(self) -> Tuple[Optional[str], str]:
        if self.ref is not None and _COMMIT.fullmatch(self.ref) and await self._has(self.ref) is None:
            with contextlib.suppress(RepositoryError):
                await self._git("fetch", "--quiet", "origin", self.ref, seconds=_REMOTE_SECONDS)
        return await self._target()


async def _end(process: asyncio.subprocess.Process) -> None:
    """Asked first: git removes its lock files on its way out, and one left behind stops the next that comes."""
    for how in (signal.SIGTERM, signal.SIGKILL):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, how)
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(process.wait(), 5)
            return


def _remove(path: str) -> None:
    shutil.rmtree(path, ignore_errors=True)
