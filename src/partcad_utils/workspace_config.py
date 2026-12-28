#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The settings of one workspace: two configuration files of its own, read over the user's.

``docs/design/server.md``, section 10.7::

    defaults  <  the user's        ~/.partcad/config.yaml
              <  the repository's  <root>/.partcad/config.yaml
              <  the checkout's    <state dir>/workspaces/<uid>/<hash>/config.yaml
              <  PC_*  <  the command line

So a repository can come with its PartCAD server and its cache already said, and whoever
checks it out can say otherwise for that one checkout: ``pc remote use`` writes the
checkout's, and with ``--save`` the repository's.

**The repository's is somebody else's.** A clone brings it, and it is read on the first
command, before anybody has looked at it. So of it only which server and which cache is
taken (:func:`carried`), and every other key is passed over with a warning that names it:
no command is run, no file read and nothing about this machine decided because a clone
said so. What it says is also kept apart from what this user said of the same server
(:func:`laid_over`): a way to log in is for the address it was written beside.

**The checkout's is this user's**, with any key of the user's own file. It is kept where
only this user's PartCAD writes, by the path of the workspace, and is opened as whatever
else is in that directory is (``workspace.open_daemon_dir``): without following a link,
and only where it is this user's and nobody else can write it.

**Here, and in no other place**, because every client reads them, and two readers would
come to disagree. ``UserConfig`` is what takes them: ``user_config.follow_workspace(root)``.
A daemon reads neither -- each session brings the configuration its client resolved --
and nor does a server.
"""

import contextlib
import io
import os
import re
import stat
from typing import Any, Callable, Dict, Mapping, NamedTuple, Optional, Sequence, Tuple, Union
from urllib.parse import urlsplit

from . import workspace

FILE = "config.yaml"
# Where a repository keeps its own, beside the 'partcad.yaml' of the workspace's root.
REPOSITORY_FILE = os.path.join(".partcad", FILE)
_PACKAGE_FILE = "partcad.yaml"

# What no workspace can say, for the file is found by it.
REFUSED = {"internalStateDir": "it says where this very file is"}

REMOTES = "remotes"
# What 'remote' names the daemon of this machine by.
LOCAL = "local"
# A remote's name is part of a file name and of a socket's path, which has a limit.
REMOTE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}")
REMOTE_WORKSPACE = re.compile(r"[A-Za-z0-9._-]+")

# What is read of a repository's file, at the most.
_REPOSITORY_BYTES = 1 << 16
# How many of the keys it may not say are named, at the most.
_NAMED = 20

# How long a write of the file waits for another one to finish.
_LOCK_TIMEOUT = 60

# A key of the file, or the keys that lead to one.
Path = Union[str, Tuple[str, ...]]


class WorkspaceConfigError(ValueError):
    """The file cannot be read, or cannot be written; the message names it and says why."""


class Settings(NamedTuple):
    """What a file says, and which file that is. ``values`` is empty where there is none."""

    path: str
    values: Dict[str, Any]
    # What tells one state of the file from another; None where there is none.
    seen: Optional[tuple] = None


class Files(NamedTuple):
    """The two files of a workspace, each without what it may not say."""

    root: str
    repository: Settings
    checkout: Settings

    @property
    def seen(self) -> tuple:
        """What tells one state of the two from another."""
        return (self.repository.path, self.repository.seen, self.checkout.path, self.checkout.seen)

    @property
    def says(self) -> bool:
        return bool(self.repository.values or self.checkout.values)


def path_of(root: str, state_dir: str) -> str:
    """Where this user's settings of the checkout at ``root`` are, whether or not there are any."""
    return os.path.join(workspace.workspace_dir(root, state_dir), FILE)


def repository_path(root: str) -> str:
    """Where the repository at ``root`` says its own, whether or not it does."""
    return os.path.join(root, REPOSITORY_FILE)


def _refused(key: Any) -> Optional[str]:
    """Why ``key`` cannot be said of a workspace, or None. Case is nobody's to be let through by."""
    key = key[0] if isinstance(key, tuple) else key
    for name, why in REFUSED.items():
        if str(key).lower() == name.lower():
            return why
    return None


@contextlib.contextmanager
def _directory(root: str, state_dir: str):
    """The workspace's directory, checked and held open: a descriptor, or None on Windows, which has none."""
    if os.name == "nt":
        yield None
        return
    try:
        held = workspace.open_daemon_dir(state_dir, workspace.workspace_dir(root, state_dir))
    except (workspace.EndpointError, OSError) as e:
        raise WorkspaceConfigError("%s is not used: %s" % (path_of(root, state_dir), e)) from e
    try:
        yield held
    finally:
        held.close()


def _bytes(held, path: str) -> Optional[tuple]:
    """The file's content and what tells this state of it from another; None where there is none."""
    try:
        if held is None:
            if os.path.islink(path):
                raise WorkspaceConfigError("%s is not used: it is a link" % path)
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        else:
            # Not blocking: a pipe somebody put there would be waited for.
            fd = held.open_fd(FILE, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise WorkspaceConfigError("%s is not used: %s" % (path, e.strerror or e)) from e
    # Asked of what was opened, and not of the name again.
    info = os.fstat(fd)
    why = None
    if not stat.S_ISREG(info.st_mode):
        why = "it is no ordinary file"
    elif held is not None and info.st_uid != os.getuid():
        why = "it belongs to user %d" % info.st_uid
    elif held is not None and info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        why = "other users can write it ('chmod 600' it)"
    if why is not None:
        os.close(fd)
        raise WorkspaceConfigError("%s is not used: %s" % (path, why))
    with os.fdopen(fd, "rb") as f:
        return f.read(), (info.st_ino, info.st_size, info.st_mtime_ns)


def files(root: str, state_dir: str, user_file: str, warn: Callable[[str], None]) -> Files:
    """What the two files of the workspace at ``root`` say that they may; ``warn`` is told of whatever is passed over.

    ``user_file`` is the user's own configuration, which in their home directory is
    where a repository's would be.
    """
    checkout = Settings(path_of(root, state_dir), {})
    try:
        checkout = read(root, state_dir)
        checkout = checkout._replace(values=usable(checkout, warn))
    except WorkspaceConfigError as e:
        warn(str(e))
    repository = Settings(repository_path(root), {})
    try:
        repository = read_repository(root, user_file)
        repository = repository._replace(values=carried(repository, warn))
    except WorkspaceConfigError as e:
        warn(str(e))
    return Files(root, repository, checkout)


def read_repository(root: str, user_file: str) -> Settings:
    """What the repository at ``root`` says, whole; :class:`WorkspaceConfigError` where there is a file not to be used.

    :func:`carried` is what is taken of it.
    """
    path = repository_path(root)
    nothing = Settings(path, {})
    if not os.path.lexists(path) or not os.path.isfile(os.path.join(root, _PACKAGE_FILE)):
        return nothing
    with contextlib.suppress(OSError):
        if os.path.samefile(path, user_file):
            return nothing
    try:
        # A link in a clone can lead to anything there is here, a terminal among it.
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise WorkspaceConfigError("%s is not used: it is no ordinary file" % path)
            content = f.read(_REPOSITORY_BYTES + 1)
    except OSError as e:
        raise WorkspaceConfigError("%s is not used: %s" % (path, e.strerror or e)) from e
    if len(content) > _REPOSITORY_BYTES:
        raise WorkspaceConfigError("%s is not used: it is larger than any configuration" % path)
    return Settings(path, _parsed(path, content), (info.st_ino, info.st_size, info.st_mtime_ns))


def _parsed(path: str, content: bytes) -> Dict[str, Any]:
    import yaml

    try:
        values = yaml.safe_load(content.decode("utf-8"))
    except (ValueError, RecursionError, yaml.YAMLError) as e:
        raise WorkspaceConfigError("%s is not used: it is no YAML (%s)" % (path, _shown_text(e))) from e
    if values is None:
        return {}
    if not isinstance(values, dict):
        raise WorkspaceConfigError("%s is not used: it has to be a mapping of options" % path)
    return values


def read(root: str, state_dir: str) -> Settings:
    """What this user says of the checkout at ``root``; :class:`WorkspaceConfigError` where a file is not to be used.

    What is refused in one (``REFUSED``) is still in ``values``: :func:`usable` is
    what takes it out, and says so.
    """
    path = path_of(root, state_dir)
    if not os.path.lexists(path):
        # Nearly every workspace, and nothing is made or opened for it.
        return Settings(path, {})
    with _directory(root, state_dir) as held:
        found = _bytes(held, path)
    if found is None:
        return Settings(path, {})
    content, seen = found
    return Settings(path, _parsed(path, content), seen)


def usable(settings: Settings, warn) -> Dict[str, Any]:
    """``settings.values`` without what cannot be said of a workspace, each of which ``warn`` is told of."""
    kept = {}
    for key, value in settings.values.items():
        why = _refused(key)
        if why is None:
            kept[str(key)] = value
        else:
            warn("'%s' in %s is passed over: %s" % (key, settings.path, why))
    return kept


# ---- what a repository's file may say


def _shown(key: Any) -> str:
    """A key as a message may quote it: a file somebody else wrote is not to draw on this terminal."""
    text = "".join(character if character.isprintable() else "?" for character in str(key))
    return text if len(text) <= 60 else text[:57] + "..."


def _shown_text(e: Exception) -> str:
    line = (str(e).splitlines() or [type(e).__name__])[0]
    return "".join(character if character.isprintable() else "?" for character in line)[:300]


def _https(value: Any) -> bool:
    """Whether ``value`` is an 'https://' URL and nothing but one."""
    # As it is written: 'urlsplit' drops a line break and goes on.
    if not isinstance(value, str) or not re.fullmatch(r"[\x21-\x7e]+", value):
        return False
    try:
        parts = urlsplit(value)
        parts.port
    except ValueError:
        return False
    return (
        parts.scheme.lower() == "https"
        and bool(parts.hostname)
        and parts.username is None
        and parts.password is None
        and not parts.query
        and not parts.fragment
    )


def _word(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[\x21-\x7e]{1,256}", value) is not None


# What a repository's file may say of a remote and of how to log in to it: what each has
# to be, and what a message calls that.
_AUTH: Dict[str, Tuple[Callable[[Any], bool], str]] = {
    "type": (lambda value: value in ("oidc", "token"), "'oidc' or 'token'"),
    "issuer": (_https, "an 'https://' address"),
    "clientId": (_word, "a word"),
    "loginToken": (lambda value: value in ("access", "id"), "'access' or 'id'"),
}
_REMOTE: Dict[str, Tuple[Callable[[Any], bool], str]] = {
    "url": (_https, "an 'https://' address with no user, no query and no fragment in it"),
    "workspace": (lambda value: isinstance(value, str) and bool(REMOTE_WORKSPACE.fullmatch(value)), "a name"),
}
_SETTINGS: Dict[str, Tuple[Callable[[Any], bool], str]] = {
    "remote": (lambda value: isinstance(value, str) and bool(REMOTE_NAME.fullmatch(value)), "the name of a remote"),
    "remoteCacheOnly": (lambda value: isinstance(value, bool), "true or false"),
    "remoteNoCache": (lambda value: isinstance(value, bool), "true or false"),
}
_BUCKET = "cacheBucket"
# What of a bucket such a file says, and what 'cache_place.told_by_a_server' calls it.
_OF_ITS_BUCKET = {"cacheBucketRegion": "region", "cacheBucketEndpointUrl": "endpointUrl"}
_BUCKET_WRITE = "cacheBucketWrite"


class _Passed:
    """What was passed over, and why, said once for each key and not for each of thousands."""

    def __init__(self, path: str, warn: Callable[[str], None]):
        self._path, self._warn = path, warn
        self.keys: list = []

    def over(self, key: str, why: str) -> None:
        self.keys.append(key)
        if len(self.keys) <= _NAMED:
            self._warn("'%s' in %s is passed over: %s" % (key, self._path, why))
        elif len(self.keys) == _NAMED + 1:
            self._warn("More in %s is passed over than is named here" % self._path)


_NOT_ITS = "a repository says which server and which cache, and nothing else of whoever checks it out"


def _taken(mapping: Mapping[Any, Any], known: Mapping[str, tuple], under: str, passed: _Passed, also=()) -> dict:
    """What of ``mapping`` is one of ``known`` and what that has to be, by the name it has there; ``also`` unlooked at."""
    spelled = {name.lower(): name for name in (*known, *also)}
    result = {}
    for key, value in mapping.items():
        name = spelled.get(key.lower()) if isinstance(key, str) else None
        if name is None:
            passed.over(under + _shown(key), _NOT_ITS)
        elif name in known and not known[name][0](value):
            passed.over(under + name, "there it has to be %s" % known[name][1])
        else:
            result[name] = value
    return result


def _cache(said: Any, key: str, passed: _Passed) -> Optional[Dict[str, str]]:
    """A cache as somebody else says it: a place, held to what a server may say, and nothing else; or None."""
    from .cache_place import told_by_a_server

    try:
        return told_by_a_server(said).said()
    except ValueError as e:
        passed.over(key, _shown_text(e))
        return None


def _remote(entry: Any, under: str, passed: _Passed) -> Optional[Dict[str, Any]]:
    """One remote as a repository may say it; None where it says nothing that is taken."""
    if not isinstance(entry, Mapping):
        passed.over(under[:-1], "a remote is a mapping")
        return None
    result = _taken(entry, _REMOTE, under, passed, also=("auth", "cache"))
    if "url" not in result and any(isinstance(key, str) and key.lower() == "url" for key in entry):
        # Where it is was not taken, and the rest is of that.
        return None
    if "auth" in result:
        auth = result.pop("auth")
        if not isinstance(auth, Mapping):
            passed.over(under + "auth", "it is a mapping")
        else:
            auth = _taken(auth, _AUTH, under + "auth.", passed)
            if "type" in auth:
                result["auth"] = auth
    if "cache" in result:
        cache = _cache(result.pop("cache"), under + "cache", passed)
        if cache is not None:
            result["cache"] = cache
    return result or None


def carried(settings: Settings, warn: Callable[[str], None]) -> Dict[str, Any]:
    """What is taken of a repository's file, by the names options have; ``warn`` is told of the rest, key by key."""
    passed = _Passed(settings.path, warn)
    bucket = (_BUCKET, _BUCKET_WRITE, *_OF_ITS_BUCKET)
    result = _taken(settings.values, _SETTINGS, "", passed, also=(REMOTES, *bucket))
    remotes = result.pop(REMOTES, None)
    if remotes is not None and not isinstance(remotes, Mapping):
        passed.over(REMOTES, "it is a mapping of names to remotes")
    elif remotes:
        taken = {}
        for name, entry in remotes.items():
            if not isinstance(name, str) or not REMOTE_NAME.fullmatch(name) or name == LOCAL:
                passed.over("%s.%s" % (REMOTES, _shown(name)), "that cannot be the name of a remote")
                continue
            entry = _remote(entry, "%s.%s." % (REMOTES, name), passed)
            if entry is not None:
                taken[name] = entry
        if taken:
            result[REMOTES] = taken
    said = {key: result.pop(key) for key in bucket if key in result}
    if not said:
        return result
    if _BUCKET not in said:
        # Of whichever bucket this user has: its address, its region, whether they write it.
        for key in said:
            passed.over(key, "there it is of a 'cacheBucket' beside it, and there is none")
        return result
    place = {"url": said[_BUCKET], **{name: said[key] for key, name in _OF_ITS_BUCKET.items() if key in said}}
    found = _cache(place, _BUCKET, passed)
    if found is None:
        return result
    result[_BUCKET] = found["url"]
    result.update({key: found[name] for key, name in _OF_ITS_BUCKET.items() if name in found})
    if isinstance(said.get(_BUCKET_WRITE), bool):
        result[_BUCKET_WRITE] = said[_BUCKET_WRITE]
    elif _BUCKET_WRITE in said:
        passed.over(_BUCKET_WRITE, "there it has to be true or false")
    return result


def why_not_carried(name: str, entry: Mapping[str, Any]) -> Optional[str]:
    """What of the remote ``name`` a repository's file may not say, or None where it may say all of it."""
    passed = _Passed("", lambda message: None)
    # Its cache is held to the same whoever says it ('cache_place'), and can be said to be none.
    _remote({key: value for key, value in entry.items() if key != "cache"}, "", passed)
    return ", ".join("'%s.%s.%s'" % (REMOTES, name, key) for key in passed.keys) or None


# ---- writing one


def change(root: str, state_dir: str, values: Mapping[Path, Any]) -> str:
    """Set ``values`` in the checkout's file, taking out each that is None; the file's path.

    A key is an option, or the keys that lead to a part of one: ``("remotes", "farm",
    "cache")``. Everything else in it stays as it is, comments included, and a file with
    nothing left in it is removed. In one step, and readable by this user alone.
    """
    from filelock import FileLock

    for key in values:
        why = _refused(key)
        if why is not None:
            raise WorkspaceConfigError("'%s' is no setting of a workspace: %s" % (key, why))
    path = path_of(root, state_dir)
    try:
        workspace.prepare_user_dir(state_dir, for_socket=False)
        if os.name == "nt":
            os.makedirs(os.path.dirname(path), exist_ok=True)
    except (workspace.EndpointError, OSError) as e:
        raise WorkspaceConfigError("%s cannot be written: %s" % (path, e)) from e
    with _directory(root, state_dir) as held, FileLock(path + ".lock", timeout=_LOCK_TIMEOUT, mode=0o600):
        found = _bytes(held, path)
        # Its directory is named after a hash of the root, which nobody can read back.
        begins = "The settings of the workspace %s, over the user's own" % root
        content = _changed(path, found[0] if found is not None else None, values, begins)
        try:
            if content is not None:
                _replace(held, path, content)
            elif found is not None:
                os.unlink(path) if held is None else held.unlink(FILE)
        except OSError as e:
            raise WorkspaceConfigError("%s cannot be written: %s" % (path, e)) from e
    return path


def change_repository(root: str, values: Mapping[Path, Any]) -> str:
    """The same of the repository's own file, made with its directory where there is none; the file's path.

    An ordinary file of the tree, for everybody who reads the tree. One reached through a
    link is somewhere else, and is left alone.
    """
    path = repository_path(root)
    directory = os.path.dirname(path)
    if os.path.islink(directory) or os.path.islink(path):
        raise WorkspaceConfigError("%s is not written: it is reached through a link" % path)
    try:
        found = None
        if os.path.lexists(path):
            with open(path, "rb") as f:
                found = f.read()
        begins = "Of this repository, for everybody who checks it out: which PartCAD server serves it, and its cache"
        content = _changed(path, found, values, begins)
        if content is not None:
            os.makedirs(directory, exist_ok=True)
            temporary = "%s.%d.tmp" % (path, os.getpid())
            with open(temporary, "wb") as f:
                f.write(content)
            os.replace(temporary, path)
        elif found is not None:
            os.unlink(path)
            with contextlib.suppress(OSError):
                # Where nothing else is in it.
                os.rmdir(directory)
    except OSError as e:
        raise WorkspaceConfigError("%s cannot be written: %s" % (path, e.strerror or e)) from e
    return path


def _changed(path: str, content: Optional[bytes], values: Mapping[Path, Any], begins: str) -> Optional[bytes]:
    """The file with ``values`` in it, or None where nothing is left in it. A new one ``begins`` with that comment."""
    from ruamel.yaml import YAML
    from ruamel.yaml.comments import CommentedMap
    from ruamel.yaml.error import YAMLError

    yaml = YAML()
    yaml.preserve_quotes = True
    try:
        document = yaml.load(content.decode("utf-8")) if content is not None else None
    except (ValueError, RecursionError, YAMLError) as e:
        raise WorkspaceConfigError("%s is no YAML, and is left as it is" % path) from e
    if document is None:
        document = CommentedMap()
        document.yaml_set_start_comment(begins)
    if not isinstance(document, dict):
        raise WorkspaceConfigError("%s is not a mapping, and is left as it is" % path)
    for key, value in values.items():
        _put(path, document, (key,) if isinstance(key, str) else key, value)
    if not document:
        return None
    text = io.StringIO()
    yaml.dump(document, text)
    return text.getvalue().encode("utf-8")


def _put(path: str, section: dict, keys: Sequence[str], value: Any) -> None:
    """Set what ``keys`` lead to, or take it out for None, and each section that leaves empty with it."""
    # By the spelling that is there: two of one key would be two answers.
    name = next((each for each in section if str(each).lower() == keys[0].lower()), keys[0])
    if len(keys) == 1:
        if value is not None:
            section[name] = value
        else:
            section.pop(name, None)
        return
    within = section.get(name)
    if within is None:
        if value is None:
            return
        within = section[name] = {}
    if not isinstance(within, dict):
        raise WorkspaceConfigError("'%s' in %s is not a mapping, and is left as it is" % (name, path))
    _put(path, within, keys[1:], value)
    if not within:
        del section[name]


def _replace(held, path: str, content: bytes) -> None:
    temporary = "%s.%d.tmp" % (FILE, os.getpid())
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    if held is None:
        beside = os.path.join(os.path.dirname(path), temporary)
        with open(beside, "wb") as f:
            f.write(content)
        os.replace(beside, path)
        return
    with os.fdopen(held.open_fd(temporary, flags, 0o600), "wb") as f:
        # A leftover of somebody's umask is made what a new one is.
        os.fchmod(f.fileno(), 0o600)
        f.write(content)
    os.rename(temporary, FILE, src_dir_fd=held.fd, dst_dir_fd=held.fd)


# ---- one file over another

# What a file says of its own bucket, and of no other: a region, an address, or who to be
# there. 'cacheS3' is a bucket itself, in its older spelling.
_OF_A_BUCKET = (
    "cacheBucketRegion",
    "cacheBucketEndpointUrl",
    "cacheBucketCredentialCommand",
)


def same_address(one: Any, other: Any) -> bool:
    """Whether two URLs of a remote lead to one server, however each is spelled."""
    return isinstance(one, str) and isinstance(other, str) and address_of(one) == address_of(other)


def address_of(url: str) -> str:
    """One spelling of the address a remote's URL is: what a credential is kept for."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return url
    scheme = parts.scheme.lower()
    if scheme not in ("https", "http"):
        return url
    port = port if port is not None else {"https": 443, "http": 80}[scheme]
    return "%s://%s:%d%s" % (scheme, (parts.hostname or "").rstrip("."), port, parts.path.rstrip("/"))


def laid_over(under: Mapping[str, Any], over: Mapping[str, Any], of_the_repository: bool = False) -> Dict[str, Any]:
    """One file with another over it: a section a key at a time, anything else whole.

    But for two things, each of which is one thing though it is several keys:

    * a **bucket**: where ``over`` names one, what ``under`` says of another is not of this
      one. It would be asked in the wrong region, or as somebody whose credential is for
      elsewhere.
    * a **remote**: where ``over`` says another address for one, nothing ``under`` says of
      it is left. How to log in, a command that prints a token among it, is for the
      address it was written beside. At the same address its keys are taken one by one and
      each whole, and where ``over`` is a repository's, how this user already logs in to
      that server stands.
    """
    named = {str(key).lower() for key, value in over.items() if value}
    if "cachebucket" in named:
        others = {"caches3"}
        if any(str(key).lower() == "cachebucket" and value for key, value in under.items()):
            others |= {key.lower() for key in _OF_A_BUCKET}
        under = {key: value for key, value in under.items() if str(key).lower() not in others}
    result = merged(under, over)
    beneath, above = _section(under, REMOTES), _section(over, REMOTES)
    if beneath and above:
        remotes = dict(beneath)
        for name, entry in above.items():
            there = remotes.get(name)
            if isinstance(there, Mapping) and isinstance(entry, Mapping):
                entry = _remote_over(there, entry, of_the_repository)
            remotes[name] = entry
        result[next(key for key in result if str(key).lower() == REMOTES)] = remotes
    return result


def address_in(values: Mapping[str, Any], name: str) -> Any:
    """What one file says the address of the remote ``name`` is, or None."""
    entry = _section(values, REMOTES).get(name)
    return entry.get("url") if isinstance(entry, Mapping) else None


def _section(values: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    found = next((value for key, value in values.items() if str(key).lower() == name), None)
    return found if isinstance(found, Mapping) else {}


def _remote_over(under: Mapping[str, Any], over: Mapping[str, Any], of_the_repository: bool) -> Dict[str, Any]:
    if over.get("url") is not None and not same_address(under.get("url"), over["url"]):
        return dict(over)
    result = {**under, **over}
    if of_the_repository and under.get("auth") is not None:
        result["auth"] = under["auth"]
    return result


def merged(under: Mapping[str, Any], over: Mapping[str, Any]) -> Dict[str, Any]:
    """``over`` laid over ``under``: a section a key at a time, anything else whole. Neither is changed.

    A key is found whatever its case, as every reader of the configuration finds one:
    two spellings of it side by side would leave which one counts to chance.
    """
    result = dict(under)
    for key, value in over.items():
        there = next((name for name in result if str(name).lower() == str(key).lower()), None)
        if there is None:
            result[key] = value
        elif isinstance(value, Mapping) and isinstance(result[there], Mapping):
            result[there] = merged(result[there], value)
        else:
            result[there] = value
    return result


# ---- what is said once for a checkout


def first_time(root: str, state_dir: str, what: str) -> bool:
    """Whether ``what`` has not been said of the checkout at ``root`` yet; from now on it has.

    Beside its settings. One that cannot be kept is said again, which is the safer of
    the two.
    """
    name = "said"
    path = os.path.join(workspace.workspace_dir(root, state_dir), name)
    line = _shown_line(what)
    try:
        workspace.prepare_user_dir(state_dir, for_socket=False)
        if os.name == "nt":
            os.makedirs(os.path.dirname(path), exist_ok=True)
        with _directory(root, state_dir) as held:
            flags = os.O_RDWR | os.O_CREAT | os.O_APPEND
            fd = os.open(path, flags, 0o600) if held is None else held.open_fd(name, flags | os.O_NONBLOCK, 0o600)
            with os.fdopen(fd, "r+b", buffering=0) as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    return True
                if line in f.read(_REPOSITORY_BYTES).splitlines():
                    return False
                f.write(line + b"\n")
    except (WorkspaceConfigError, workspace.EndpointError, OSError):
        pass
    return True


def _shown_line(what: str) -> bytes:
    return " ".join(what.split()).encode("utf-8")
