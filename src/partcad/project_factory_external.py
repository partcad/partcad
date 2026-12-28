#
# PartCAD, 2025
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2023-08-19
#
# Licensed under Apache License, Version 2.0.
#

import hashlib
import json
import os
import threading
import typing
import weakref

from partcad_utils.utils import resolve_resource_path

from . import code_version
from . import logging as pc_logging
from . import project_factory as pf
from . import telemetry
from .cache import Cache
from .cache_hash import file_fingerprint, fingerprint_changed
from .project import Project
from .project_external_repository import ProjectExternalRepository

if typing.TYPE_CHECKING:
    from .context import Context

# The module-level name a repository plugin states its cache version with.
CACHE_VERSION_NAME = code_version.NAME

# One answer per plugin reference, per context: '(script path, its stat,
# version)'. The root of a plugin-backed hierarchy is created before its
# children and resolves the number first, so every child of it reads the same
# answer here without resolving anything - it need only stat the path the root
# found, and re-read *that* path if it has moved on. Without this the children
# would compute a different namespace from the root's and stop sharing its
# cache. Only a script that was found is remembered; see 'declared_cache_version'.
#
# Guarded by a stat rather than held outright, because a daemon keeps a context
# warm for as long as it runs and edits the packages under it in place: a memo
# that only remembered the number would go on reporting a version the script had
# stopped stating. 'Context.reload_changed_packages()' drops the *packages*
# whose configuration changed and keeps the context, so waiting for the context
# to go would be waiting for something that does not happen.
#
# A plugin-backed package is deliberately not one of the packages that reload
# looks at - it has no file to stat, and asking its repository is a round trip.
# The plugin's own script does have a file, and this is where it is watched.
_declared_versions: "weakref.WeakKeyDictionary[object, dict[str, tuple]]" = weakref.WeakKeyDictionary()
_declared_versions_lock = threading.Lock()


def _repository(ctx: "Context", parent: Project, plugin_ref: str):
    """(the package that declares a repository, its declaration), or (None, None)."""
    package_name, repository_name = resolve_resource_path(parent.name, plugin_ref)
    # The plugin almost always lives in the package that declares the dependency
    # ('plugin: :name'), and that package is 'parent' - which is loaded, because
    # it is what is being imported from. Reach for any other one only if asked.
    source = parent if package_name == parent.name else ctx.get_project(package_name)
    if source is None:
        pc_logging.debug("Cannot version the plugin cache: package not loaded: %s" % package_name)
        return None, None
    config = (source.config_obj.get("repositories") or {}).get(repository_name)
    return source, config if isinstance(config, dict) else None


def _enriched_reference(source: Project, name: str, config: dict) -> str:
    """The reference an 'enrich' repository points at, as 'PluginFactoryEnrich' resolves it.

    'source' names the repository it enriches - in the enrich's own package, or
    as '<package>:<repository>' in another - and 'project' the package, where
    it is given apart; resolved, as every reference, against the package that
    declares the enrich.
    """
    target = str(config.get("source") or name)
    project = config.get("project")
    if project and project != "this":
        return "%s:%s" % (project, target)
    return target if ":" in target else ":" + target


def _enrich_chain(ctx: "Context", parent: Project, plugin_ref: str):
    """Every repository a reference reaches, enrich by enrich, to the plugin with code.

    '(hops, end)': 'hops' the enriches on the way, each '(its package, its name,
    its declaration, the reference it points at)', and 'end' '(package, name,
    declaration)' of the plugin with code - or None where the chain cannot be
    followed to one: a package that is not loaded, a repository nobody
    declares, or enriches that come round to one already passed. As many hops
    as the loader follows ('PluginFactoryEnrich' takes the source's declaration
    as it finds it, an enrich again included), and no fewer: a hop left out
    would be a hop whose changes moved no cache.
    """
    hops, seen = [], set()
    while True:
        source, config = _repository(ctx, parent, plugin_ref)
        if config is None:
            return hops, None
        assert source is not None
        _, name = resolve_resource_path(parent.name, plugin_ref)
        if config.get("type") != "enrich":
            return hops, (source, name, config)
        if (source.name, name) in seen:
            return hops, None  # a circle of enriches, which the loader cannot load either
        seen.add((source.name, name))
        reference = _enriched_reference(source, name, config)
        hops.append((source, name, config, reference))
        parent, plugin_ref = source, reference


def _locate_plugin_script(ctx: "Context", parent: Project, plugin_ref: str):
    """The file the repository plugin is written in, or None.

    For an 'enrich' repository, which has no code of its own, the file of the
    plugin it enriches: it runs that plugin, so the version that plugin states
    is the version of its answers too, and a plugin that raises it moves every
    enrich of it, in whatever package, to a fresh cache along with itself. None
    when the package that hosts the repository is not loaded or declares no
    such repository.
    """
    _, end = _enrich_chain(ctx, parent, plugin_ref)
    if end is None:
        return None
    source, name, config = end
    # The script the loader runs, found the way the loader finds it
    # ('PluginFactoryFile'): by 'path', or as '<name>.py' beside the
    # configuration when it gives none. Reading only 'path' left every plugin
    # that relies on the default unversioned, whatever its script stated.
    return os.path.join(source.config_dir, config.get("path") or name + ".py")


def _enrich_declaration(ctx: "Context", parent: Project, plugin_ref: str):
    """What an 'enrich' repository declares of the plugin it runs, as text, and whether that is all of it.

    The parameters it gives ('with'), and what it enriches, for every enrich
    on the way to the plugin with code. Those are what its answers depend on
    beyond the plugin's code: a catalogue served by somebody else's plugin
    names its own site, its own index, its own everything in 'with', and has no
    version of its own to raise when one of them changes. So it is part of the
    repository's cache namespace (see 'repository_hash'), and changing it is
    what refreshes what was kept of its answers.

    '(text, True)' for a chain followed to the plugin with code, '("", True)'
    for a repository that is no enrich; '(text, False)' for an enrich whose
    chain breaks off further on, the text then saying only as much as was
    found; '(None, False)' when the reference itself cannot be resolved.
    """
    hops, end = _enrich_chain(ctx, parent, plugin_ref)
    declared = [{"source": reference, "with": config.get("with") or {}} for _, _, config, reference in hops]
    text = json.dumps(declared, sort_keys=True, default=str) if declared else ("" if end is not None else None)
    return text, end is not None


# The full object path of each plugin reference, per context - see
# 'plugin_object_path'. Memoized for the reason the cache version is: the root of
# a hierarchy resolves it, and every child reads the root's answer.
_plugin_paths: "weakref.WeakKeyDictionary[object, dict[str, str]]" = weakref.WeakKeyDictionary()


def plugin_object_path(ctx: "Context", parent: Project, plugin_ref: str) -> str:
    """The plugin's full object path: where the package that declares it is, and its name there.

    What a plugin-backed package's answers are kept under. The reference alone
    ('//:repo', '//parts:repo') names a plugin only within one project - every
    project's root package is '//' - so two projects declaring a plugin of one
    name shared one cache, and each was answered from the other's. The package's
    directory is where that name is unique: '<directory>:<plugin>'.

    Remembered per reference per context, so a hierarchy's children - which ask
    with the plugin-backed package as their parent, and may not be able to load
    the declaring package while it is loading - land in the root's namespace. A
    reference that cannot be resolved is not remembered, and is its own path.
    """
    with _declared_versions_lock:
        known = _plugin_paths.setdefault(ctx, {})
        path = known.get(plugin_ref)
    if path is not None:
        return path
    package_name, repository_name = resolve_resource_path(parent.name, plugin_ref)
    source = parent if package_name == parent.name else ctx.get_project(package_name)
    directory = getattr(source, "config_dir", None) if source is not None else None
    if not directory:
        pc_logging.debug("Cannot place the plugin's cache: package not loaded: %s" % package_name)
        return plugin_ref
    path = "%s:%s" % (os.path.normcase(os.path.realpath(directory)), repository_name)
    with _declared_versions_lock:
        return known.setdefault(plugin_ref, path)


def _read_declared_cache_version(path: str) -> int:
    """The cache version the script states, or 0 if it states none.

    The number says when the plugin's answers stopped meaning what they used to
    mean. It belongs to the plugin and to nobody else: a package that imports a
    plugin-backed library has no way of knowing that the library now serves its
    parts the other way up, and should not have to be told. So this is read out
    of the plugin, not out of the configuration of whoever imports it - the way
    every wrapper's and plugin's is (see 'code_version').

    It is *read* rather than asked for, because the answer is needed before the
    first question can be asked: it names both the cache the answers are kept in
    and the directory the plugin's own files are materialized into, and it is
    part of the cache key of every object the plugin serves.
    """
    return code_version.declared(path)


def repository_hash(plugin_path: str, cache_version: int = 0, declaration: str = "") -> str:
    """The name of a plugin-served repository's cache: its plugin's object path, the plugin's version and PartCAD's.

    And, for an 'enrich' repository, what it declares of the plugin it runs
    ('_enrich_declaration'): it has no version of its own, and what it gives
    that plugin is what its answers are of. See 'code_version.package_code_key',
    which keys every object such a repository serves on the same two numbers.
    """
    key = plugin_path if not cache_version else "%s@v%d" % (plugin_path, cache_version)
    key += "+%s@%d" % (code_version.PARTCAD, code_version.PACKAGE_CODE_VERSION)
    if declaration:
        key += "+with@" + hashlib.sha256(declaration.encode()).hexdigest()[:16]
    return hashlib.sha256(key.encode()).hexdigest()[:16]


# An 'enrich' repository's declaration ('_enrich_declaration'), per plugin
# reference, per context: memoized for the reason the version is - the root of
# a hierarchy resolves it, and a child that cannot reads the root's answer - and
# refreshed whenever whoever asks can resolve it, which the root of a hierarchy
# re-created after its package changed can.
_declarations: "weakref.WeakKeyDictionary[object, dict[str, str]]" = weakref.WeakKeyDictionary()


def declared_enrich(ctx: "Context", parent: Project, plugin_ref: str) -> str:
    """What an 'enrich' repository declares of the plugin it runs, as text; '' for a repository that is no enrich.

    Only a declaration followed all the way to the plugin with code is
    remembered, and it is what every later lookup that cannot follow it gets: a
    child of the hierarchy, which asks with its own parent and resolves
    nothing, and a lookup whose chain now breaks off further on - which would
    otherwise put the hierarchy's answers somewhere else until it no longer
    did. What such a lookup found is its answer only where nothing complete
    was ever found, and it still names an enrich: never the cache of a
    repository that is none.
    """
    found, complete = _enrich_declaration(ctx, parent, plugin_ref)
    with _declared_versions_lock:
        known = _declarations.setdefault(ctx, {})
        if complete:
            # A chain followed to the end always has its text.
            found = typing.cast(str, found)
            known[plugin_ref] = found
            return found
        return known.get(plugin_ref, found or "")


def declared_cache_version(ctx: "Context", parent: Project, plugin_ref: str) -> int:
    """The version the plugin states, read once per reference per context.

    Read again when the script has changed, so that a daemon holding a context
    open does not hold an answer the script has withdrawn, and from another
    script when the reference now leads to one - an enrich whose declaration
    names another plugin. A lookup that finds no script goes on reading the one
    already found: only the root of a hierarchy can resolve it; a child asks
    with its own parent and would come back empty, and writing that back would
    leave every later lookup, the root's included, reading 0 from a plugin that
    states a version.

    For the same reason a failure to locate the script is not remembered: there
    is nothing to fingerprint, so the entry could never expire, and the first caller
    that happened not to see the package would settle the answer for the rest.
    """
    with _declared_versions_lock:
        known = _declared_versions.setdefault(ctx, {})
        entry = known.get(plugin_ref)
    if entry is not None:
        path, fingerprint, version = entry
        # An enrich runs whichever plugin its declaration names now, and that
        # can change in a context a daemon holds open: the script found then
        # is the one to read. A lookup that cannot follow the chain - a child
        # of the hierarchy - goes on reading the one remembered.
        located = _locate_plugin_script(ctx, parent, plugin_ref)
        if located is not None and located != path:
            path = located
        elif not fingerprint_changed(path, fingerprint):
            return version
    else:
        path = _locate_plugin_script(ctx, parent, plugin_ref)
        if path is None:
            return 0
    fingerprint = file_fingerprint(path)
    # Read after its fingerprint is taken: an edit in between is then seen as a
    # change the next time, rather than remembered as the script that was read.
    version = _read_declared_cache_version(path)
    with _declared_versions_lock:
        known[plugin_ref] = (path, fingerprint, version)
    return version


class ExternalImportConfiguration:
    config_obj: dict

    def __init__(self):
        self.plugin = self.config_obj.get("plugin", ":plugin")
        # A child of a plugin-backed hierarchy carries the subfolder that scopes
        # its requests within the repository. Empty for a top-level package.
        self.subfolder = self.config_obj.get("subfolder", "")
        # 'cacheVersion' used to be declared here, by whoever imported the
        # plugin. Said by name, because an unknown key is otherwise refused
        # without saying which one it was or what replaced it.
        #
        # A warning and not an error: the package that still carries one is
        # somebody else's, published before this changed, and whoever runs into
        # it is usually in no position to fix it. Failing their command over it
        # would make one unmigrated dependency anywhere in the tree the end of
        # every command that reaches it.
        if "cacheVersion" in self.config_obj:
            pc_logging.warning(
                "'cacheVersion' is no longer a property of a dependency and is ignored here: "
                "a plugin states it itself, as a module-level '%s = <int>' in its own script." % CACHE_VERSION_NAME
            )


@telemetry.instrument()
class ProjectFactoryExternal(pf.ProjectFactory, ExternalImportConfiguration):
    def __init__(self, ctx: "Context", parent: Project, config):
        pf.ProjectFactory.__init__(self, ctx, parent, config)
        ExternalImportConfiguration.__init__(self)

        # 'plugin' is a resource reference ('<package>:<plugin>'), not a
        # filesystem path, so it has to be resolved against the parent's
        # package name. It used to be resolved against 'parent.path', which is
        # a directory on disk and never a valid package name.
        self.plugin = parent.normalize(self.plugin)

        # Find a place to store all temporary artifacts if any. The hash of the
        # plugin's full object path identifies this repository instance: two
        # vendored copies backed by different plugins get separate caches, and
        # so do two projects whose plugins share a name (see
        # 'plugin_object_path'). The version the plugin states in its own code
        # is folded in too, so raising it moves this repository and every child
        # of it to a fresh cache namespace at once - and so is PartCAD's own
        # for what it gives such code ('code_version.PACKAGE_CODE_VERSION'):
        # the objects it serves are keyed on that number, and an answer cached
        # before it moved would rebuild them as they were.
        self.cache_version = declared_cache_version(ctx, parent, self.plugin)
        self.plugin_path = plugin_object_path(ctx, parent, self.plugin)
        # An 'enrich' repository has no version of its own: what it gives the
        # plugin it runs is folded in instead, so that a package that changes
        # it - the index its catalogue is read from, the site - is not served
        # what was kept of the answers to what it declared before.
        self.declaration = declared_enrich(ctx, parent, self.plugin)
        repo_hash = repository_hash(self.plugin_path, self.cache_version, self.declaration)
        self.path = os.path.join(ctx.user_config.internal_state_dir, "external", repo_hash)
        # The package is served by a plugin and has no source tree of its own,
        # but it still needs a real directory: it is the base into which
        # file-backed objects are materialized (see ProjectExternalRepository).
        os.makedirs(self.path, exist_ok=True)
        # A cache scoped to this repository instance, shared by every child of
        # the plugin-backed package via 'ProjectExternalRepository.request()'.
        self.cache = Cache("external/" + repo_hash, ctx.user_config)

        pc_logging.debug(f"External project path: {self.path}")

        # Complement the config object here if necessary
        self._create(config)

        self._save()

    def _create_project(self, config):
        return ProjectExternalRepository(
            self.ctx,
            self.name,
            self.path,
            plugin_ref=self.plugin,
            subfolder=self.subfolder,
            cache=self.cache,
            cache_version=self.cache_version,
            inherited_config=self.inherited_config,
        )
