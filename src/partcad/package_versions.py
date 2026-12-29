#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A package at a revision of its repository: '[<path>/]<name>@<revision>'.

A reference names a package by where it is loaded ('//pub/std/metric'), which is
whatever is checked out there: the working tree for the package the user is
standing in, the commit a dependency is pinned to for one PartCAD downloaded.
Writing '@<revision>' after the package's name names the package *as it was* at
that revision instead -- a commit id, a tag or a branch of the repository the
package's files are in -- so an object can point at the bracket of last week's
release while the bracket in the working tree moves on:

    //pub/std/metric@v1.2:m3-bolt
    ../brackets@3f2a9c1e:corner
    :widget                       (no revision: the package as loaded, as always)

**Every revision is a package of its own in the same context, named after its
commit.** '//pkg@v1.2' and '//pkg@main' resolve to a commit, and the package is
loaded once, as '//pkg@<the full commit id>' -- its objects are
'//pkg@<sha>:<name>', and a reference it makes to itself (relative, or by the
name it declares for itself, see 'Project.relocate') stays inside that revision.
Asked for by another name, it is that one package, not a second copy: two
spellings of one commit are one package, and two revisions of one package are
two. A shortened commit id is remembered as an alias ('Context.project_aliases');
a tag or a branch is resolved again each time, since it can move.

**The files come from '~/.partcad/git', never from the working tree.** The
commit's tree is written out of the repository's object database into a
directory named after the repository and the commit, beside the copies of the
dependencies PartCAD downloads, and read from there -- so uncommitted edits are
not part of any revision, and a revision is the same files however often it is
read. A package without '@' is loaded the way it always was, under its plain
name: the working tree's for the package the user is in, and the downloaded
copy's for a dependency.

A dependency PartCAD downloaded is itself checked out at a commit, and
'//pkg@<that commit>' is still written out and loaded on its own: the copy is the
package without a revision, which may be written to, and a revision never is
(see 'Context.get_versioned_project' and 'Project.not_written_to').

What a revision cannot reach is a relative reference *out of* the package
('../other:part'): that names the other package as it is loaded now, because the
revision is of this package's repository, and a sibling may be in another one.
"""

import hashlib
import os
import re
import shutil
import threading
import typing
import uuid

import pygit2
from filelock import FileLock
from pygit2.enums import FileMode

from . import logging as pc_logging

# What separates a package's name from the revision it is asked for at.
SEPARATOR = "@"

# How many characters of a commit id a person is shown.
SHORT_SHA = 8

# Written last into an exported revision, so that a directory that is there is
# told apart from one an interrupted export left behind.
GUARD = ".partcad.git.exported"

# How many commits a listing of a package's revisions goes back at most.
REVISIONS_LIMIT = 500

# The first line of a Git LFS pointer, which is what such a file's blob holds.
_LFS_POINTER = b"version https://git-lfs.github.com/spec/v1"

# What an LFS object id is: a SHA-256, in hex. Anything else in a pointer is not
# one, and is never made into a path -- 'oid sha256:/home/me/secret' would
# otherwise be read and written out into the revision.
_LFS_OID = re.compile(r"^[0-9a-f]{64}$")
# What may be a commit id, or the start of one.
_COMMIT_PREFIX = re.compile(r"^[0-9a-f]{4,40}$")

# How many commits a listing of a package's revisions looks at, at most, to find
# 'REVISIONS_LIMIT' that changed it: a package added late to a long history is
# not worth walking all of it for.
REVISIONS_SCAN_LIMIT = 20000

_export_locks: dict[str, threading.Lock] = {}
_export_locks_lock = threading.Lock()

# The two states of a package that are not commits: what the git index holds --
# which a new revision would be made of -- and the files on disk. Upper case, so
# that neither reads as a branch; a branch called so all the same is still
# reached as 'refs/heads/STAGED'. A package without '@' is the working tree, so
# '//pkg@WORKTREE' is '//pkg' by another name; '//pkg@STAGED' is loaded the way
# a revision is, out of the tree the index holds (see 'index_tree').
STAGED = "STAGED"
WORKTREE = "WORKTREE"
STATES = (STAGED, WORKTREE)

# The tree the index held, by the index file's path, with what the file looked
# like then: reading it again is one 'stat' while it does not change.
_index_trees: dict[str, tuple] = {}
_index_trees_lock = threading.Lock()


@typing.overload
def short(sha: str) -> str: ...


@typing.overload
def short(sha: None) -> None: ...


def short(sha: typing.Optional[str]) -> typing.Optional[str]:
    """The first 'SHORT_SHA' characters of a commit id, which is how one is shown."""
    return None if sha is None else sha[:SHORT_SHA]


def is_versioned(package_path: typing.Optional[str]) -> typing.TypeGuard[str]:
    """Whether a package path names a revision anywhere along it."""
    return isinstance(package_path, str) and SEPARATOR in package_path


def split(package_path: str) -> typing.Optional[tuple]:
    """'//a/b@rev' as ('//a/b', 'rev'); None for a path naming no revision.

    The revision is everything after the first '@': a branch may hold a '/'
    ('feature/x'). A package *inside* a revision ('//a@<sha>/sub', which is how
    the sub-packages and the dependencies of a revision are named) is told apart
    by 'candidates', which tries the longest revision first.
    """
    if not is_versioned(package_path):
        return None
    base, _, revision = package_path.partition(SEPARATOR)
    return base, revision


def candidates(package_path: str) -> list:
    """Every (package, revision, the rest of the path) 'package_path' can be read as, longest revision first.

    '//a@feature/x/sub' is the branch 'feature/x' and the package 'sub' in it,
    or the branch 'feature' and 'x/sub' -- which one only the repository can
    say, so both are offered, in that order.
    """
    found = split(package_path)
    if found is None:
        return []
    base, revision = found
    parts = revision.split("/")
    result = []
    for count in range(len(parts), 0, -1):
        result.append((base, "/".join(parts[:count]), "/".join(parts[count:])))
    return result


def selector_candidates(selector: str) -> list:
    """Every (revision, the rest of the path) what follows an '@' can be read as, longest revision first.

    A revision holds no '@' ('check_revision'), so a candidate that would is
    left out: in 'v1/dep@v2' the revision is 'v1', and 'dep@v2' is below it.
    """
    parts = selector.split("/")
    result = []
    for count in range(len(parts), 0, -1):
        revision = "/".join(parts[:count])
        if SEPARATOR in revision:
            continue
        result.append((revision, "/".join(parts[count:])))
    return result


def versioned_name(base: str, revision: str) -> str:
    """The name a package is loaded under at a revision."""
    return "%s%s%s" % (base, SEPARATOR, revision)


def is_state(revision: typing.Optional[str]) -> bool:
    """Whether a revision is one of the two states that are not commits ('STAGED', 'WORKTREE')."""
    return revision in STATES


def names_staged(package_path: typing.Optional[str]) -> bool:
    """Whether a package path names the staged state anywhere along it ('//pkg@STAGED', '//a@STAGED/sub').

    Such a name moves with the index: what it names is looked up again each
    time rather than remembered (see 'Context.get_versioned_project').
    """
    if not is_versioned(package_path):
        return False
    return any(part.split("/", 1)[0] == STAGED for part in package_path.split(SEPARATOR)[1:])


def unversioned(package_path: str) -> str:
    """The package a versioned name is a revision of, and the rest of its path ('//a@x/sub' -> '//a/sub')."""
    found = split(package_path)
    if found is None:
        return package_path
    base, revision = found
    rest = revision.split("/", 1)[1] if "/" in revision else ""
    if not rest:
        return base
    from partcad_utils.utils import get_child_project_path

    return get_child_project_path(base, rest)


def revision_root(package_name: str) -> typing.Optional[tuple]:
    """For a package loaded at a revision or inside one: (the package asked for, the revision it was loaded as).

    '//a@<sha>/sub' is ('//a', '//a@<sha>'): the package whose revision was
    asked for, and what it is called at that revision. None for a package that
    is not inside a revision.
    """
    found = split(package_name)
    if found is None:
        return None
    base, revision = found
    return base, versioned_name(base, revision.split("/", 1)[0])


def _is_builtin(package: str) -> bool:
    from .output import BUILTIN_ROOT_PACKAGE

    return package == BUILTIN_ROOT_PACKAGE or package.startswith(BUILTIN_ROOT_PACKAGE + "/")


def rebase(package_name: str, pattern: str) -> str:
    """A reference written inside a revision, pointed into that revision.

    A revision of '//a' was written against '//a', so what it says of '//a' and
    of the packages under it ('//a:x', '//a/sub:y') it says of itself:
    '//a@<sha>:x', '//a@<sha>/sub:y'. Anything else it names - a package beside
    it, PartCAD's built-in ones, a package already named at a revision - is left
    as it is. So is a relative reference, which is already read against the
    package's own, versioned, name.
    """
    root = revision_root(package_name)
    if root is None or not isinstance(pattern, str) or not pattern.startswith("/"):
        return pattern
    from partcad_utils.utils import split_resource_path

    package, rest = split_resource_path(pattern)
    if package is None:
        package, rest = pattern, None
    if is_versioned(package) or _is_builtin(package):
        return pattern
    base, versioned = root
    trimmed = base.rstrip("/")
    if package.rstrip("/") == trimmed or (base == "//" and package == "//"):
        rebased = versioned
    elif base == "//" and package.startswith("//"):
        rebased = versioned + "/" + package[2:]
    elif package.startswith(trimmed + "/"):
        rebased = versioned + package[len(trimmed) :]
    else:
        return pattern
    return rebased if rest is None else rebased + ":" + rest


def check_revision(revision: str) -> None:
    """Refuse a revision that cannot be one: empty, or holding what a reference uses as a separator."""
    if not revision:
        raise ValueError("No revision is given after '%s'" % SEPARATOR)
    for character in (":", ";", " ", SEPARATOR):
        if character in revision:
            raise ValueError("'%s' is not a revision: it contains '%s'" % (revision, character))


class Repository:
    """The git repository a package's files are in, and where in it the package is."""

    def __init__(self, repo: pygit2.Repository, relpath: str):
        self.repo = repo
        # The package's directory relative to the repository's working tree,
        # with '/' separators; '' for a package at its root.
        self.relpath = relpath

    @property
    def identity(self) -> str:
        """What names this repository in '~/.partcad/git': where it comes from, or where it is.

        Its origin's URL where it has one, so that a revision of a package is one
        directory however many copies of the repository it was asked through --
        the working tree, a dependency's download, a second download of it at
        another pin.
        """
        try:
            return self.repo.remotes["origin"].url or self.repo.path
        except (KeyError, ValueError):
            return self.repo.path

    def head(self) -> typing.Optional[str]:
        try:
            if self.repo.head_is_unborn:
                return None
            return str(self.repo.head.target)
        except pygit2.GitError:
            return None


def exported_sha(path: str) -> typing.Optional[str]:
    """The commit a directory was written out of, for one inside an exported revision; None otherwise.

    Found by the guard 'export' leaves at the top of what it writes, looked for
    in the directory and every directory above it.
    """
    if not path:
        return None
    here = os.path.abspath(path)
    while True:
        guard = os.path.join(here, GUARD)
        if os.path.isfile(guard):
            try:
                with open(guard, "r", encoding="utf-8") as f:
                    return f.read().strip() or None
            except OSError:
                return None
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent


def repository_of(config_dir: str) -> typing.Optional[Repository]:
    """The repository the directory 'config_dir' is in, or None when it is in none.

    None for a revision written out by 'export' too: it is a commit of a
    repository rather than a repository of its own, whatever happens to be
    around it (a home directory kept in git would otherwise answer for it).
    """
    if not config_dir or not os.path.isdir(config_dir):
        return None
    if exported_sha(config_dir) is not None:
        return None
    try:
        path = pygit2.discover_repository(config_dir)
    except Exception:  # pylint: disable=broad-except
        return None
    if path is None:
        return None
    try:
        repo = pygit2.Repository(path)
    except Exception:  # pylint: disable=broad-except
        return None
    if repo.is_bare or repo.workdir is None:
        return None
    workdir = os.path.realpath(repo.workdir)
    here = os.path.realpath(config_dir)
    if not (here == workdir or here.startswith(workdir.rstrip(os.sep) + os.sep)):
        return None
    relpath = os.path.relpath(here, workdir).replace(os.sep, "/")
    return Repository(repo, "" if relpath == "." else relpath)


def _local_commit(repo: pygit2.Repository, revision: str) -> typing.Optional[pygit2.Commit]:
    """What 'revision' names in what the repository already has: a commit id, a tag, a branch."""
    for candidate in (
        revision,
        "refs/tags/%s" % revision,
        "refs/heads/%s" % revision,
        "refs/remotes/origin/%s" % revision,
    ):
        try:
            found = repo.revparse_single(candidate)
        except (KeyError, ValueError, pygit2.GitError):
            continue
        try:
            return found.peel(pygit2.Commit)
        except (ValueError, pygit2.GitError):
            continue
    return None


def names_a_commit(repository: Repository, revision: str, sha: str) -> bool:
    """Whether 'revision' named the commit 'sha' by its id, or the start of it, rather than by a branch or a tag.

    What cannot move. A branch called 'cafe' that points at a commit 'cafe...'
    is still a branch: git resolves a reference before an abbreviated id, so
    the name says nothing about where it will point next.
    """
    revision = revision.lower()
    if not _COMMIT_PREFIX.match(revision) or not sha.lower().startswith(revision):
        return False
    repo = repository.repo
    for name in ("refs/tags/" + revision, "refs/heads/" + revision, "refs/remotes/origin/" + revision):
        try:
            repo.lookup_reference(name)
            return False
        except (KeyError, ValueError, pygit2.GitError):
            pass
    try:
        repo.lookup_reference_dwim(revision)
        return False
    except (KeyError, ValueError, pygit2.GitError):
        return True


def resolve(repository: Repository, revision: str, fetch: bool = False, user_config=None) -> str:
    """The commit id 'revision' names in the package's repository.

    With 'fetch', a revision the repository does not have is asked of its origin
    once -- which is what a downloaded dependency needs, since it holds the one
    commit it is pinned to and nothing else. The working tree of the package the
    user is in is never fetched into: what it lacks is theirs to fetch.
    """
    check_revision(revision)
    commit = _local_commit(repository.repo, revision)
    if commit is None and fetch:
        from . import project_factory_git as git

        try:
            git._fetch(repository.repo, revision, depth=1, user_config=user_config)
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("Could not fetch '%s': %s" % (revision, e))
        commit = _local_commit(repository.repo, revision)
    if commit is None:
        raise ValueError("There is no revision '%s' in the repository of this package" % revision)
    return str(commit.id)


def _index_identity(path: str) -> typing.Optional[tuple]:
    """What the index file holds, cheaply: its size and the checksum git ends it with; None when it cannot be read.

    Not its time and size, which a restored copy of another index can share.
    An index written with 'index.skipHash' ends in zeros instead, and is then
    told apart by a digest of all of it.
    """
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 32))
            trailer = f.read()
            if trailer[-20:].strip(b"\0"):
                return (size, trailer)
            f.seek(0)
            return _identity_of(f.read())
    except OSError:
        return None


def _identity_of(data: bytes) -> tuple:
    """'_index_identity' of an index file's bytes."""
    trailer = data[-32:]
    if trailer[-20:].strip(b"\0"):
        return (len(data), trailer)
    return (len(data), hashlib.sha256(data).hexdigest())


# The parent of a commit, written the way 'git' writes it: '<rev>~', '<rev>~1', '<rev>^', '<rev>^1'.
_PARENT = re.compile(r"^(?P<base>.+?)(?:~1?|\^1?)$")


def before_history(repository: Repository, revision: typing.Optional[str]) -> bool:
    """Whether 'revision' is the parent of a commit that has none ('<first commit>~1'): before the history, and empty.

    What a first commit is compared against -- nothing -- rather than a
    revision that is not there.
    """
    found = _PARENT.match(revision or "")
    if found is None:
        return False
    commit = _local_commit(repository.repo, found.group("base"))
    return commit is not None and not commit.parent_ids


def declares_package_at(repository: Repository, state: str) -> bool:
    """Whether the package's 'partcad.yaml' is in the repository at 'state' -- a commit-ish or 'STAGED'; False when unknown."""
    path = "/".join(part for part in (repository.relpath, "partcad.yaml") if part)
    repo = repository.repo
    try:
        if state == STAGED:
            tree = typing.cast(pygit2.Tree, repo[index_tree(repository)])
        else:
            commit = _local_commit(repo, state)
            if commit is None:
                return False
            tree = commit.tree
        return path in tree
    except (KeyError, ValueError, pygit2.GitError):
        return False


def index_tree(repository: Repository) -> str:
    """The id of the tree the git index holds: what 'git write-tree' prints, and a new revision would be made of.

    Raises ValueError while the index has conflicts, which no tree can hold.
    Read again only when what the index file holds has changed since.
    """
    repo = repository.repo
    path = os.path.join(repo.path, "index")
    seen = _index_identity(path)
    with _index_trees_lock:
        cached = _index_trees.get(path)
        if seen is not None and cached is not None and cached[0] == seen:
            return cached[1]
    # Read once: what it is kept under and the tree it holds come from the
    # same bytes, whatever git writes over the file meanwhile.
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        data = None
    index = _index_of(data) if data else None
    if index is None:
        # No index yet, or one that cannot be read apart from its repository
        # (a split index): the repository's own, and nothing kept of it.
        index, data = repo.index, None
        index.read(True)
    if index.conflicts is not None:
        raise ValueError("The index of %s has conflicts: resolve them before asking for %s" % (repo.workdir, STAGED))
    tree = str(index.write_tree(repo))
    if data is not None:
        with _index_trees_lock:
            _index_trees[path] = (_identity_of(data), tree)
    return tree


def _index_of(data: bytes) -> typing.Optional[pygit2.Index]:
    """The index whose file holds 'data', read from a copy of it; None where a copy cannot be read on its own."""
    import tempfile

    try:
        directory = tempfile.mkdtemp(prefix="partcad-index-")
    except OSError:
        return None
    try:
        copy = os.path.join(directory, "index")
        with open(copy, "wb") as f:
            f.write(data)
        return pygit2.Index(copy)
    except (OSError, ValueError, pygit2.GitError):
        return None
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def _lfs_object(repo: pygit2.Repository, data: bytes) -> typing.Optional[bytes]:
    """The file an LFS pointer stands for, when the repository has it locally."""
    if not data.startswith(_LFS_POINTER) or len(data) > 1024:
        return None
    oid = None
    for line in data.decode("utf-8", "replace").splitlines():
        if line.startswith("oid sha256:"):
            oid = line.split(":", 1)[1].strip()
    if not oid or not _LFS_OID.match(oid):
        return None
    path = os.path.join(repo.path, "lfs", "objects", oid[0:2], oid[2:4], oid)
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read()


def _write_tree(repo: pygit2.Repository, tree: pygit2.Tree, dest: str, top: bool = False) -> None:
    """Write 'tree' out under 'dest', the way a checkout would.

    At the top, an entry named as the guard 'export' writes is refused: it is
    PartCAD's, and a commit holding one -- a symbolic link, say -- would decide
    where the guard is written, or claim to be an export of another commit.
    """
    os.makedirs(dest, exist_ok=True)
    for entry in tree:
        # An entry of a tree always has a name.
        assert entry.name is not None
        # Without regard to case: on a file system that ignores it, a
        # '.Partcad.git.exported' is the guard's path all the same.
        if top and entry.name.lower() == GUARD.lower():
            raise ValueError("The commit holds '%s', which is PartCAD's own name for an exported revision" % GUARD)
        path = os.path.join(dest, entry.name)
        if os.path.lexists(path):
            # Two names of one tree that the file system takes for one ('A'
            # and 'a' where case is ignored): what is written second would be
            # written through what was written first -- a link to anywhere.
            raise ValueError(
                "The commit holds '%s' and another entry this file system takes for the same name" % entry.name
            )
        mode = entry.filemode
        if mode == FileMode.TREE:
            _write_tree(repo, typing.cast(pygit2.Tree, repo[entry.id]), path)
        elif mode == FileMode.COMMIT:
            # A submodule: its own repository, which this one only points at.
            os.makedirs(path, exist_ok=True)
        elif mode == FileMode.LINK:
            target = typing.cast(pygit2.Blob, repo[entry.id]).data.decode("utf-8", "replace")
            try:
                os.symlink(target, path)
            except (OSError, NotImplementedError):
                # A system that will not make one (Windows without the
                # privilege): what git writes there too, the target as text.
                with open(path, "w", encoding="utf-8") as f:
                    f.write(target)
        else:
            data = typing.cast(pygit2.Blob, repo[entry.id]).data
            # The pointer itself only where the object is not here: an empty
            # object is an empty file, not its pointer.
            resolved = _lfs_object(repo, data)
            if resolved is not None:
                data = resolved
            with open(path, "wb") as f:
                f.write(data)
            if mode == FileMode.BLOB_EXECUTABLE:
                os.chmod(path, 0o755)


# What the name of a revision written out by 'export' starts with. A copy of a
# downloaded dependency is named by 'cache_dir_name', which starts with a hex
# digest, so no copy's name starts with this.
EXPORT_PREFIX = "revision-"


def export_tree(repository: Repository, tree_id: str, git_cache_dir: str) -> str:
    """The directory the tree 'tree_id' -- the index's, see 'index_tree' -- is written out in, as 'export' writes a commit.

    Named after the tree, so that an index nobody has changed since is one
    directory, and a different one is another.
    """
    return export(repository, tree_id, git_cache_dir, tree=True)


def export(repository: Repository, sha: str, git_cache_dir: str, tree: bool = False) -> str:
    """The directory the commit 'sha' of 'repository' is written out in, writing it if it is not there yet.

    Kept in '~/.partcad/git' beside the copies of downloaded dependencies, so
    the healthcheck and 'pc system status' see both, and named after the
    repository and the commit as they are ('cache_dir_name') -- behind
    'EXPORT_PREFIX', which no copy's name starts with: a dependency pinned to
    this very commit is checked out under the name 'cache_dir_name' gives, and
    a copy and an export at one path would each take the other for something
    half written and delete it. Written into a temporary directory and moved
    into place, under a lock, so that two processes asking for one revision at
    once write it once and neither reads it half written.

    Returns the directory of the repository's working tree; the package is at
    'repository.relpath' under it.
    """
    from .project_factory_git import cache_dir_name

    os.makedirs(git_cache_dir, exist_ok=True)
    name = EXPORT_PREFIX + cache_dir_name(repository.identity, ("index-" + sha) if tree else sha)
    dest = os.path.join(git_cache_dir, name)
    guard = os.path.join(dest, GUARD)
    if os.path.exists(guard):
        return dest

    with _export_locks_lock:
        lock = _export_locks.setdefault(name, threading.Lock())
    with lock, FileLock(dest + ".lock"):
        if os.path.exists(guard):
            return dest
        found = repository.repo.get(sha)
        if found is None:
            raise ValueError("The %s %s is missing from %s" % ("tree" if tree else "commit", sha, repository.repo.path))
        written = found.peel(pygit2.Tree) if tree else found.peel(pygit2.Commit).tree
        staging = "%s.tmp-%s" % (dest, uuid.uuid4().hex[:8])
        try:
            _write_tree(repository.repo, written, staging, top=True)
            # Created, never opened: nothing at that name may be followed or
            # written through, whatever put it there.
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            with os.fdopen(os.open(os.path.join(staging, GUARD), flags, 0o644), "w", encoding="utf-8") as f:
                f.write(sha)
            if os.path.exists(dest):
                # An export that never finished: replaced, not read.
                from .project_factory_git import _remove_tree

                _remove_tree(dest)
            os.replace(staging, dest)
        finally:
            if os.path.exists(staging):
                from .project_factory_git import _remove_tree

                _remove_tree(staging)
        pc_logging.debug("Wrote out %s of %s in %s" % (short(sha), repository.identity, dest))
    return dest


def _subtree_id(commit: pygit2.Commit, relpath: str):
    """The id of the tree at 'relpath' in 'commit', or None where the commit has nothing there."""
    if not relpath:
        return commit.tree.id
    try:
        return commit.tree[relpath].id
    except (KeyError, ValueError):
        return None


class Revisions(list):
    """The rows 'revisions' found, and where the walk stopped.

    'scanned' is the commit the walk looked at last; 'truncated' that it
    stopped there because it had looked at 'REVISIONS_SCAN_LIMIT' commits, and
    not because the history ended -- so there may be more, after 'scanned'.
    """

    scanned: typing.Optional[str] = None
    truncated: bool = False


def revisions(repository: Repository, limit: int = REVISIONS_LIMIT, after: typing.Optional[str] = None) -> "Revisions":
    """The commits that changed the package, newest first, from the one checked out.

    A commit is listed when what it has at the package's directory differs from
    what its first parent had there -- 'git log --first-parent -- <dir>' -- so a
    package that shares its repository with others lists its own history and
    nobody else's, the commit that deleted its directory included. A package at
    the repository's root lists every commit. At most 'REVISIONS_SCAN_LIMIT'
    commits are looked at, which the answer says ('Revisions.truncated').

    Each is {'sha', 'short', 'summary', 'author', 'time'}: the time as seconds
    since the epoch, which is what a reader formats in its own time zone.

    'after' is the commit a page ended at -- one the checked out commit has on
    its first-parent line: the walk goes on from the one before it, with all of
    its budget, which is how a reader asks for every revision a page at a time.
    Refused, with ValueError, for a commit that is not on that line.
    """
    found = Revisions()
    head = repository.head()
    if head is None:
        return found
    start = head
    if after is not None:
        start = _first_parent_cursor(repository, head, after)
    try:
        walker = repository.repo.walk(start, pygit2.enums.SortMode.TOPOLOGICAL | pygit2.enums.SortMode.TIME)
        walker.simplify_first_parent()
    except (pygit2.GitError, ValueError, KeyError):
        return found
    relpath = repository.relpath
    scanned = 0
    for commit in walker:
        if after is not None and str(commit.id) == start:
            # The cursor itself was on the last page.
            continue
        if scanned >= REVISIONS_SCAN_LIMIT:
            found.truncated = True
            break
        scanned += 1
        found.scanned = str(commit.id)
        here = _subtree_id(commit, relpath)
        parents = commit.parent_ids
        before = None
        if parents:
            try:
                parent = typing.cast(pygit2.Commit, repository.repo[parents[0]])
            except (KeyError, ValueError):
                parent = None
            # A shallow copy stops here: the parent was never downloaded.
            before = _subtree_id(parent, relpath) if parent is not None else None
        if before == here:
            # Nothing of the package changed - or it is not there on either
            # side, which a directory deleted and made again later is, between
            # the two: the walk goes on past it, to the commits before.
            continue
        found.append(
            {
                "sha": str(commit.id),
                "short": short(str(commit.id)),
                "summary": commit.message.splitlines()[0] if commit.message else "",
                "author": commit.author.name if commit.author is not None else "",
                "time": commit.commit_time,
            }
        )
        if len(found) >= limit:
            break
    return found


def _first_parent_cursor(repository: Repository, head: str, after: str) -> str:
    """'after' as a full commit id, refused unless 'head' has it on its first-parent line, which a page ends on."""
    try:
        cursor = str(repository.repo.revparse_single(after).peel(pygit2.Commit).id)
    except (KeyError, ValueError, pygit2.GitError) as e:
        raise ValueError("There is no commit '%s' to go on from" % after) from e
    if cursor == head:
        return cursor
    # As far back as it takes: a cursor this history handed out can be deeper
    # than any one walk looks, a page at a time.
    commit = typing.cast(pygit2.Commit, repository.repo[head])
    while True:
        if not commit.parent_ids:
            break
        try:
            commit = typing.cast(pygit2.Commit, repository.repo[commit.parent_ids[0]])
        except (KeyError, ValueError):
            break
        if str(commit.id) == cursor:
            return cursor
    raise ValueError("'%s' is not a commit this history goes back through" % after)
