#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The work behind ``pc update``: move each tracked dependency's pin, then fetch.

Loading a package never moves a git dependency: whatever was downloaded first
is what the package is built from, for as long as nothing asks for newer (see
``ProjectFactoryGit._wants_refresh``). ``pc update`` is what asks, and it moves
a dependency in the *file* rather than in the cache:

1. Every git dependency that says ``track: <branch>``, in a package of this
   workspace, has its ``revision:`` rewritten to the commit that branch is at
   now. That is the whole of the update: a change to ``partcad.yaml`` that
   ``git diff`` shows, that can be reviewed, committed and reverted, and that
   every other checkout of the package builds from as soon as it has it.
2. What the workspace imports -- every dependency it declares on a package
   outside it, tracked or not, or the ones the update was narrowed to -- is
   loaded again from the files as they now are, each import fetched anew. The
   new pins are downloaded, and a dependency that still names a branch the old
   way (``revision: main``, or no revision at all) is moved to that branch's
   newest commit -- which is what ``pc update`` always did for those, and still
   the most it can do for one that tracks nothing.

   That is the first level only: what those dependencies import in turn is
   loaded when something asks for it, from whatever was downloaded of it
   before. ``recursive`` fetches all of that anew as well -- every package
   below them, the whole tree for an update of the workspace, which is what
   ``pc update`` did before there was a choice, and which for a workspace
   importing ``//pub`` is every package of the public index.

Neither step asks a package what objects it holds. Listing a plugin-backed
package's parts is a round trip to its plugin, which a refresh makes again
rather than read from the cache, and across ``//pub`` that is millions of parts
listed only to be counted.

Both steps do their waiting side by side, on PartCAD's own pools
(``sync_threads``): one question to each remote at once for where its branches
are, and every import fetched at once -- with ``recursive``, each walked the
moment it has loaded rather than once all the others have.

"This workspace" is the packages whose files are the user's to edit: the root,
and every package reached from it through ``local`` dependencies and
subfolders. A package reached through an import is somebody else's release.
Its pins are its maintainers' to move, and its files are a copy in the cache
that the next download replaces, so nothing below an import is edited.
"""

import asyncio
import os
import typing

from partcad_utils import config_yaml, pcignore
from partcad_utils.utils import get_child_project_path

from ... import edit_lock
from ... import logging as pc_logging
from ... import project_factory_git as rfg
from ...context import dependency_path
from ...dependency_pin import TrackChanged, set_dependency_revision, yaml_scalar
from ...sync_threads import threadpool_manager

if typing.TYPE_CHECKING:
    from ...context import Context
    from ...project import Project


def _dependency_type(config: dict):
    """The transport a dependency declaration names, guessed the way an import guesses it."""
    if config.get("type"):
        return config["type"]
    if "url" in config:
        return "tar" if str(config["url"]).endswith(".tar.gz") else "git"
    if "path" in config:
        return "local"
    return None


def _local_children(project: "Project", is_root: bool) -> list[str]:
    """The packages below 'project' that are read from this workspace rather than imported."""
    children = []
    for name, config in (project.dependencies() or {}).items():
        if not isinstance(config, dict) or _dependency_type(config) != "local":
            continue
        if config.get("onlyInRoot", False) and not is_root:
            # Loaded only when the package declaring it is the root, as the
            # traversal does ('Context._import_all_recursive').
            continue
        children.append(dependency_path(project.name, name, config))

    config_dir = getattr(project, "config_dir", None)
    if config_dir and os.path.isdir(config_dir):
        for entry in sorted(os.scandir(config_dir), key=lambda e: e.name):
            if entry.is_dir() and pcignore.is_subpackage(entry.path):
                children.append(get_child_project_path(project.name, entry.name))
    return children


def workspace_packages(ctx: "Context") -> list:
    """The root package and every package reached from it without going through an import.

    Only what is local is loaded to find them, so nothing is downloaded: a git
    dependency is read off the declaration, never followed.
    """
    root = ctx.get_project(ctx.name)
    if root is None:
        return []
    packages = []
    seen = set()
    queue = [root]
    while queue:
        project = queue.pop(0)
        if project.name in seen:
            continue
        seen.add(project.name)
        packages.append(project)
        for child_path in _local_children(project, project is root):
            child = ctx.get_project_from(project, child_path)
            if child is not None:
                queue.append(child)
    return packages


def _declared_dependencies(ctx: "Context", package=None, names=None):
    """Every dependency a package of the workspace declares on something outside it, as (package, name, config, is_root).

    Git, tar, or served by a plugin: a 'local' one is a package of the
    workspace already. With 'package', only that package's; with 'names', only
    those declared under these names.
    """
    packages = workspace_packages(ctx)
    for project in packages:
        if package is not None and project.name != package:
            continue
        for name, config in (project.dependencies() or {}).items():
            if names and name not in names:
                continue
            if not isinstance(config, dict) or _dependency_type(config) == "local":
                continue
            yield project, name, config, project is packages[0]


def imported_dependencies(ctx: "Context", package=None, names=None) -> list[tuple]:
    """What this workspace imports, as (package, name, config): the first level of what it is built from.

    The dependencies '_declared_dependencies' finds, narrowed by 'package' and
    'names' as it is, but for an 'onlyInRoot' one of a package that is not the
    root: that is imported only where that package is the root, as the
    traversal has it ('Context._import_all_recursive').
    """
    return [
        (project, name, config)
        for project, name, config, is_root in _declared_dependencies(ctx, package=package, names=names)
        if is_root or not config.get("onlyInRoot", False)
    ]


def tracked_dependencies(ctx: "Context", package=None, names=None) -> list[tuple]:
    """Every git dependency this workspace declares with a 'track:', as (package, name, config).

    Narrowed by 'package' and 'names' as '_declared_dependencies' is.
    """
    return [
        (project, name, config)
        for project, name, config, _ in _declared_dependencies(ctx, package=package, names=names)
        if _dependency_type(config) == "git" and config.get("track")
    ]


def _branch_tips(ctx: "Context", branches) -> dict:
    """Where each '(url, track)' of 'branches' is now: what 'rfg.tracked_commit' answers, or the git error it raised.

    Every remote is asked at once, and each branch once however many
    declarations track it. A question is the network's time and nothing of
    this machine's, so it waits on the pool for work that only waits
    ('run_detached'), as an assembly waits for its parts.
    """
    branches = list(branches)
    if not branches:
        return {}

    async def tip(url, track):
        try:
            return await threadpool_manager.run_detached(rfg.tracked_commit, ctx.user_config, url, track)
        except rfg.GIT_ERRORS as e:
            return e

    async def ask():
        return await asyncio.gather(*(tip(url, track) for url, track in branches))

    return dict(zip(branches, asyncio.run(ask())))


def pin_tracked_dependencies(ctx: "Context", package=None, names=None) -> dict:
    """Step 1 of 'update': rewrite each tracked dependency's 'revision:' to where its branch is.

    Every one of the workspace, or -- with 'package' -- that package's alone,
    and -- with 'names' -- only the dependencies it declares under those names.
    Returns how many were moved ("pinned"), how many were where their branch
    is already ("current"), and how many could not be moved ("failed"), each of
    which has been reported.
    """
    stats = {"pinned": 0, "current": 0, "failed": 0}
    tracked = tracked_dependencies(ctx, package=package, names=names)
    if tracked and ctx.user_config.offline:
        pc_logging.error("Not moving %d tracked dependencies: PartCAD is configured to work offline" % len(tracked))
        stats["failed"] += len(tracked)
        return stats

    wanted = []
    for project, name, config in tracked:
        dependency = dependency_path(project.name, name, config)
        url = config.get("url")
        try:
            # As loading reads it, so that 'track: 2024' is the branch '2024'
            # and 'track: 1.10' an error rather than the branch '1.1'.
            track = rfg.ref_text(config["track"], "track", dependency)
        except ValueError as e:
            pc_logging.error("Failed to update %s: %s" % (dependency, e))
            stats["failed"] += 1
            continue
        if not url:
            pc_logging.error("Failed to update %s: it tracks '%s' but names no 'url'" % (dependency, track))
            stats["failed"] += 1
            continue
        wanted.append((project, name, config, dependency, url, track))

    # Asked all at once, and written one at a time, in the order they are
    # declared in: the writing is a moment's work on local files, several of
    # them to one 'partcad.yaml', and the log says what was pinned in an order
    # that does not depend on which remote answered first.
    tips = _branch_tips(ctx, {(url, track) for *_, url, track in wanted})
    for project, name, config, dependency, url, track in wanted:
        tip = tips[(url, track)]
        if isinstance(tip, Exception):
            pc_logging.error("Failed to find where '%s' of %s is: %s" % (track, url, tip))
            stats["failed"] += 1
            continue
        _, commit = tip

        current = config.get("revision")
        # 'spelling' rather than 'ref_text', which would refuse a pin YAML made
        # a float or a bool of: such a pin is where no branch is, so it is moved
        # like any other, and what replaces it is written to be read as text.
        current = None if current is None else config_yaml.spelling(current).strip()
        if current and rfg.looks_like_commit_id(current) and commit.startswith(current.lower()):
            pc_logging.debug("%s is at the tip of '%s' already: %s" % (dependency, track, commit))
            stats["current"] += 1
            continue

        # Under the lock every writer of 'partcad.yaml' takes: see 'edit_lock'.
        # Another edit holding it too long fails this pin, not the update.
        try:
            with project._editing():
                reason = set_dependency_revision(project.config_path, name, commit, track=track)
        except edit_lock.Busy as e:
            reason = str(e)
        if isinstance(reason, TrackChanged):
            # The commit is the tip of a branch the declaration no longer names.
            pc_logging.error("Not pinning %s: %s. Run 'pc update' again" % (dependency, reason))
            stats["failed"] += 1
            continue
        if reason is not None:
            pc_logging.error(
                "Failed to pin %s to the tip of '%s' in the 'partcad.yaml' of %s: %s. Set 'revision: %s' in it by hand."
                % (dependency, track, project.name, reason, yaml_scalar(commit))
            )
            stats["failed"] += 1
            continue

        pc_logging.info(
            "Pinned %s to %s, the tip of '%s'%s"
            % (dependency, commit, track, " (was '%s')" % current if current else "")
        )
        stats["pinned"] += 1
    return stats


def update(ctx: "Context", package=None, names=None, recursive: bool = False) -> dict:
    """Move every tracked dependency's pin to its branch, then fetch the dependencies again.

    'package' and 'names' narrow what is moved and what is fetched, as
    'imported_dependencies' says; 'recursive' fetches everything below them
    anew as well. Returns the counts 'pin_tracked_dependencies' returns, and
    "count", how many packages were fetched again.
    """
    stats = pin_tracked_dependencies(ctx, package=package, names=names)

    # From the files as they are now, and each import resolved anew: a warm
    # context has packages loaded long before, at what were the pins then.
    ctx.reload_all_packages()
    imported = imported_dependencies(ctx, package=package, names=names)
    ctx.refresh_imports = True
    try:
        stats["count"] = len(ctx.import_dependencies(imported, recursive=recursive))
    finally:
        ctx.refresh_imports = False
    return stats
