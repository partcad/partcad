#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Transport-agnostic PartCAD operations.

Each operation takes ``(session, params)``, performs PartCAD work through the
session's context, emits events through the session's emitter, and returns a
JSON-serializable result (or ``None``). The behavior mirrors the legacy VS Code
LSP server one-to-one so both backends stay identical; only the parameter shape
is normalized to named JSON-RPC params. Operations that require a loaded context
silently no-op when none is loaded, exactly as the legacy server did.
"""

import asyncio
import atexit
import collections
import contextlib
import functools
import hashlib
import itertools
import math
import os
import re
import shutil
import threading
import traceback
import typing
import weakref
from pathlib import Path
from typing import Any, Optional, Sequence, cast
from urllib.parse import urlparse
from urllib.request import url2pathname

import yaml
import yaml.parser
import yaml.scanner
from packaging.specifiers import SpecifierSet

from partcad_utils import ask_again
from partcad_utils import conda as pc_conda
from partcad_utils import config_report, framing
from partcad_utils import impl_params as impl_params_mod
from partcad_utils import parameters, shows, staging
from partcad_utils.server_policy import OutsideWorkspace
from partcad_utils.utils import (
    canonical_instance_name,
    directory_size_mb,
    parse_parameterized_name,
    split_recursive_object,
    split_recursive_package,
    split_resource_path,
)

from ..rpc.dispatcher import INVALID_PARAMS, JsonRpcError
from . import cancellation, events, serving

if typing.TYPE_CHECKING:
    from partcad.context import Context
    from partcad.output import Implementation
    from partcad.project import Project
    from partcad.shape import Shape

    from .session import Session

# PartCAD-specific JSON-RPC error code: a partcad.yaml could not be parsed. The
# CLI turns this into its "Invalid configuration file" message + exit code.
INVALID_CONFIG = -32001
# A user/usage error (bad argument, object not found, unsupported conversion).
# The CLI turns this into click.UsageError (exit code 2), matching the old
# in-process commands.
USAGE_ERROR = -32002
# An analysis that was asked and produced no answer: the implementation could
# not run here (no solver, no mesher, an unbuildable sandbox, a crash). The
# message is the report `partcad.cae.dysfunction_report()` wrote, and it is the
# answer to the user's question -- so it carries a code of its own rather than
# INTERNAL_ERROR, which would log a traceback on the daemon for something that
# is not a fault of the machinery. The CLI has no special case for it, which is
# what is wanted: an unrecognised code becomes a click.ClickException carrying
# the message, printed as it stands and exiting 1.
ANALYSIS_FAILED = -32003
# "Not yet -- build these first", the answer the first phase of an assembly
# build gives when the assembly places sub-assemblies that are not cached yet.
# Imported rather than spelled out: the client acts on it, so the two ends read
# it from one place (see partcad_utils.staging).
RETRY_LATER = staging.RETRY_LATER


def _ctx(session: "Session", params) -> Any:
    """Return the context this request operates on.

    Context-aware operations carry a ``context`` id (from ``context.create``);
    the daemon persists these indefinitely. When absent (e.g. the VS Code
    extension's single-context flow), it is the one this request's connection
    loaded last (see 'serving.Client').

    'Any', because a session that has no package yet has None there: an operation
    that is asked of one tests for it, and says 'Optional' where it keeps this.
    """
    context_id = params.get("context")
    ctx = _own_context(session) if context_id is None else _kept_context(session, context_id)
    if ctx is not None:
        _hold_to_its_threads(session, ctx.user_config)

        # Every operation on a context comes through here first, whichever
        # client sent it, and requests on one context are served in turn: this
        # is the point between commands, where nothing is using the packages a
        # reload replaces. A warm context would otherwise go on answering from
        # the 'partcad.yaml' it read first, until the daemon is stopped.
        packages, recursive = _config_check_targets(ctx, params)
        try:
            ctx.reload_changed_packages(packages, recursive=recursive)
        except (yaml.parser.ParserError, yaml.scanner.ScannerError) as e:
            # Reported as 'context.create' reports it. The context is kept, and
            # loads the root again on the next request (see the reload).
            raise JsonRpcError(INVALID_CONFIG, "Invalid configuration file", data={"detail": str(e)}) from e
        # A safe point (see 'cancellation'): a reload can take a while, and
        # what the request does next is the work it was asked for.
        cancellation.check()
    return ctx


def _kept_context(session, context_id):
    """The context the daemon keeps under 'context_id', made again if it was dropped.

    One is dropped with the client that named it still about to use it: another
    command added a part to the package, the editor had PartCAD loaded again.
    What it was made from is kept ('Session.context_sources'), so the request is
    answered from the workspace as it is now, rather than refused for what
    somebody else did.
    """
    source = session.context_sources.get(context_id)
    policy = session.policy
    if policy is not None and session.context_turns.get(context_id) != session.current_turn:
        # The name of a context is worked out from where its workspace is, and
        # anybody can do that: one of another workspace is answered as one that is
        # not there.
        raise JsonRpcError(USAGE_ERROR, "Unknown context: %s" % context_id)
    ctx = session.contexts.get(context_id)
    if ctx is not None:
        session.used_context(context_id)
        return ctx
    if source is None:
        # A stale id: the daemon restarted since the client got it. Reported
        # rather than passed over silently: the caller cannot otherwise tell
        # "unknown context" from "nothing to do".
        raise JsonRpcError(USAGE_ERROR, "Unknown context: %s" % context_id)
    path, user_config, fingerprint = source
    return _make_context(session, context_id, path, user_config, fingerprint)


def _make_context(session, context_id, path, user_config, fingerprint):
    """Load the workspace at 'path' and keep it under 'context_id'. In that context's own turn."""
    pc = session.ensure_partcad()
    # Before the context is built, which can already run a sandbox (a plugin
    # enumerating a package).
    _hold_to_its_threads(session, user_config)
    try:
        # Instantiate Context directly rather than via pc.init(): pc.init keeps
        # a module-level singleton keyed by path, so a second init of the same
        # path returns the first (now stale) context. The daemon serves many
        # independent, long-lived contexts and must read each one fresh from
        # disk -- especially after add/import mutate partcad.yaml.
        ctx = pc.Context(path, user_config=user_config)
    except (yaml.parser.ParserError, yaml.scanner.ScannerError) as e:
        raise JsonRpcError(INVALID_CONFIG, "Invalid configuration file", data={"detail": str(e)}) from e
    session.keep_context(context_id, ctx, (path, user_config, fingerprint))
    return ctx


def _own_context(session):
    """The context of a request that names none: what its connection loaded, or None where it loaded nothing."""
    ctx = session.partcad_ctx
    if ctx is not None:
        return ctx
    # Dropped since, by a reload of PartCAD somebody else asked for: made again,
    # as it was made.
    again = session.own_context_id
    if again is not None:
        ctx = session.partcad_ctx = _kept_context(session, again)
    return ctx


def _loaded_context(session, path, params=None):
    """The context 'package.load' is given for 'path': one for each root and configuration, warm as long as PartCAD is.

    Beside the one 'context.create' keeps for the same root, and not the same
    one: a command that changes the package drops its own, and a window goes on.
    """
    pc = session.ensure_partcad()
    policy = session.policy
    fingerprint, user_config = _caller_user_config(pc, params or {}, policy)
    own_id = _kept_as(policy, loaded_root(session, {"path": path})) + ":loaded"
    own_id = session.context_for(own_id, fingerprint)
    kept = session.contexts.get(own_id)
    if kept is None or not _root_loaded(kept):
        session.drop_context(own_id)
        kept = _make_context(session, own_id, path, user_config, fingerprint)
    session.used_context(own_id)
    session.partcad_ctx = kept
    session.own_context_id = own_id
    return kept


def _hold_to_its_threads(session, user_config) -> None:
    """Hold this request to the 'threadsMax' its caller is configured with.

    Of the daemon's own sandbox processes, whose number no request changes (see
    'sandbox_lock.limit'). Only while a request is served, which is in a context
    of its own: an operation called directly would leave its caller held to it.
    """
    if serving.current() is not None:
        session.partcad.sandbox_lock.limit(user_config)


def _config_check_targets(ctx: "Context", params):
    """The packages a request is about, and whether it reaches below them.

    What 'reload_changed_packages' checks, together with what those packages
    declare as dependencies. Read off the same parameters the operations read:
    'package' (the current package when absent), and an object - 'object' from
    the CLI, 'name' from the editor - that names a package of its own. A request
    about two objects ('pc compare') names the second as 'current', and its
    package is checked too - and so are those of the shop's default tools, whose
    declarations a print is worked out from.
    """
    package, object_name, recursive = _request(params)
    target = ctx.resolve_package_path(package)
    # A ':' in a parameter value ('room;medium=//pub/std:air') names no
    # package; only one before the parameters does.
    object_package = split_resource_path(object_name)[0] if isinstance(object_name, str) else None
    if object_package:
        target = ctx.resolve_package_path(object_package)
    targets = [target]
    name = params.get("name")
    name_package = split_resource_path(name)[0] if isinstance(name, str) else None
    if name_package:
        name_target = ctx.resolve_package_path(name_package)
        if object_name is None:
            # The editor's object, named by 'name' alone: its package is the one.
            targets = [name_target]
        elif object_package is None and name_target not in targets:
            # A method about the object given as 'object' uses 'name' for
            # something else -- a requirement of it ('requirements.add', where
            # '//lib:mount' is an interface), a test of it ('qual.add') -- so its
            # package is checked beside the object's, not in place of it.
            targets.append(name_target)
    other = params.get("current")
    other_package = split_resource_path(other)[0] if isinstance(other, str) else None
    if other_package:
        other_target = ctx.resolve_package_path(other_package)
        if other_target not in targets:
            targets.append(other_target)
    # 'pc supply find|quote' name any number of objects, each as
    # 'object[[,material],count]': the package of each is checked too.
    objects = params.get("objects")
    for entry in [objects] if isinstance(objects, str) else objects if isinstance(objects, list) else []:
        if not isinstance(entry, str):
            continue
        entry_package = split_resource_path(entry.split("#", 1)[0].split(",", 1)[0])[0]
        if entry_package:
            entry_target = ctx.resolve_package_path(entry_package)
            if entry_target not in targets:
                targets.append(entry_target)
    # And a quote that is asked for again names them in its 'items', beside the
    # supplier, whose configuration it is asked with.
    quote = params.get("quote")
    quote = quote if isinstance(quote, dict) else {}
    quoted = quote.get("items")
    for one_name in [
        quote.get("provider"),
        *(one.get("name") for one in (quoted if isinstance(quoted, list) else []) if isinstance(one, dict)),
    ]:
        one_package = split_resource_path(one_name)[0] if isinstance(one_name, str) else None
        if one_package:
            one_target = ctx.resolve_package_path(one_package)
            if one_target not in targets:
                targets.append(one_target)
    tools = params.get("tools")
    for tool in tools.values() if isinstance(tools, dict) else []:
        tool_package = split_resource_path(tool)[0] if isinstance(tool, str) else None
        if tool_package:
            tool_target = ctx.resolve_package_path(tool_package)
            if tool_target not in targets:
                targets.append(tool_target)
    return targets, recursive


def _qualified(package: str, name: str) -> str:
    return package + ":" + name


def _request(params, default: Optional[str] = "."):
    """The package, the object and whether the request reaches below that package.

    ``-r`` and a ``...`` suffix on a package name are the same request written
    two ways, and either turns recursion on: ``//pub/examples...`` is
    ``-P //pub/examples -r``, and ``...:bolt`` is every bolt from here down.
    The suffix can also say *where* the walk starts, which a flag cannot, so an
    object name carrying one selects the subtree -- exactly as a fully
    qualified object name already selects a package over ``--package``.

    Every operation that takes a package goes through this, so that one
    spelling cannot come to mean one thing to ``pc list`` and another to
    ``pc render``. ``default`` is what the operation reads an absent package
    as, which is not the same everywhere (``pc search`` walks from the root,
    ``pc lint`` from the current package).
    """
    package, object_name, recursive = split_recursive_object(
        params.get("package") if params.get("package") else default,
        params.get("object"),
    )
    return package, _assigned_name(params, object_name), recursive or bool(params.get("recursive"))


def _assigned(params) -> dict:
    """The parameter values a request assigns to its object, by parameter.

    ``params`` is ``-p``/``--param``: a list of ``<name>=<value>`` from ``pc``, a
    mapping from the editor, the FreeCAD addon or an agent. One reader, so that
    no method reads one shape and drops the other (see
    'partcad_utils.parameters.assignments').

    A value is written the way a name spells it, so that one instance has one
    name whichever client asked: '{"flat": true}' from the editor is the
    instance 'pc ... -p flat=true' asks for, 'flat=true', where the mapping's
    own value made it 'flat=True' -- a second object and a second cache entry.
    Not a list: the FreeCAD addon sends an array parameter as one, and a factory
    reading it takes it as it comes, where written into a name it would arrive
    as the text 'A,B'.
    """
    try:
        values = parameters.assignments(params.get("params"))
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    return {
        key: value if isinstance(value, (list, tuple)) else parameters.format_assignment(value)
        for key, value in values.items()
    }


def _assigned_name(params, object_name):
    """The object a request names, with the values it assigns written into the name.

    ``pc render bolt -p length=10`` is ``pc render "bolt;length=10"``: an
    instance of an object is named by its values, so this is all it takes for
    every operation that reads its object through ``_request`` or
    ``_resolve_object`` to take parameters -- and for a log line, a file name
    and a cache entry to say which instance they are about. A value given here
    wins over one the name already carries.

    Values with nothing to give them to are refused rather than dropped. Not when
    the request names its object as ``name``, which is how the editor's
    per-kind methods (``inspect.part`` and the rest) do it: those hand the
    values to the getter themselves, and come through here only to have their
    package found.
    """
    values = _assigned(params)
    if not values:
        return object_name
    if object_name is None:
        if params.get("name") is None:
            raise JsonRpcError(USAGE_ERROR, "Parameter values are given, but no object to give them to")
        return None
    return parameters.assign(object_name, values)


def _excluded(ctx: "Context", params) -> list:
    """The packages a walk over a subtree is to leave out ('-x'/'--exclude').

    Each is resolved the way '--package' is, so a relative name is relative to
    the current package, and a '...' on the end changes nothing: excluding a
    package always excludes everything below it. See 'Context.get_all_packages'.
    """
    excluded = []
    for name in params.get("exclude") or ():
        package, _ = split_recursive_package(name)
        excluded.append(ctx.resolve_package_path(package))
    return excluded


# The flags a request says what its object is with, as 'pc' sends them: '-s',
# '-i', '-a', '-S' and, for 'pc info', '-w'. A part has none, because it never
# needed one: it was what an object was when nothing was said.
_KIND_FLAGS = ("sketch", "interface", "assembly", "scene", "software")


def _object_kind(params):
    """The kind of object the flags of a request say its object is, or None for none.

    The same flags on every command that takes an object, read in the same
    order, so that ``pc render -s`` and ``pc qual test -s`` cannot disagree about
    what ``-s`` selects. Saying nothing is the ordinary case now: a name is one
    object of its package whatever its kind, so it is looked up instead (see
    ``_kind_of``), and a flag is only a way of skipping the lookup.
    """
    for kind in _KIND_FLAGS:
        if params.get(kind):
            return kind
    return None


# The flags 'pc info' says its object is a colour, a material or a finish with:
# '--color', '-m'/'--material' and '--finish', in the order CMF names the three
# kinds and every view lists them ('partcad.cmf.KINDS'). Read by 'info.object'
# alone, because it is the one method that reports on a declaration named the
# way an object is; every other method that takes an object makes, measures or
# builds it, and a declaration is nothing of the kind.
_CMF_FLAGS = ("color", "material", "finish")


def _info_kind(params):
    """The kind the flags of an 'info.object' request say its object is, or None for none.

    An object's kind flag as every command reads it (``_object_kind``), and
    then the three that say the name is a CMF declaration's.
    """
    said = _object_kind(params)
    if said is not None:
        return said
    for kind in _CMF_FLAGS:
        if params.get(kind):
            return kind
    return None


def _cmf_kinds(prj: Optional["Project"], name, said=None):
    """The kinds of CMF declaration of package ``prj`` that ``name`` names, in the order CMF lists them.

    What 'info.object' falls back on for a name no object of the package has.
    CMF declarations are not objects, and each of the three kinds keeps a
    namespace of its own -- a colour, a material and a finish may share a name,
    and often do ('Zinc-Plated' is the colour of a part and the finish that
    gives it that colour) -- so a name is every one of them that has it, rather
    than the first. ``said`` narrows it to one kind. Read from the declarations,
    so a declaration that cannot be made is found, and says why when it is.
    """
    if prj is None:
        return []
    kinds = _CMF_FLAGS if said is None else (said,)
    return [kind for kind in kinds if prj.declares_cmf(kind, name)]


def _said_kind(params):
    """The kind a method that takes ``kind`` was told, or None when it was told none.

    What the IDE sends -- it knows what it is showing -- and what an MCP tool
    sends when the agent says. Any kind is returned, including one the method
    does nothing with, so that the method refuses it in its own words.
    """
    kind = params.get("kind")
    return kind if isinstance(kind, str) and kind else None


def _kind_of(ctx: "Context", package, name, said=None, kinds=None):
    """What ``name`` in ``package`` is: as the request said, or as looked up. None if it is nothing.

    ``said`` is taken at its word and nothing is looked up, which is all a kind
    flag is for now: a caller that knows what the object is, and would rather
    not pay for being asked. Otherwise the package says, the cheap questions
    first and the slow ones -- a round trip to the repository of a
    plugin-backed package -- only after them, the most frequent kinds first
    (see ``Project.object_kind``). ``kinds`` is what the operation can do
    anything with; a name of another kind is then not found, rather than found
    and refused.

    None is "no such object", and every caller turns that into the getter of
    its first kind, so that the miss is reported by the same "is not found"
    line, naming the package, that it was reported by before any of this.
    """
    if said is not None:
        return said
    prj: Optional["Project"] = ctx.get_project(package)
    if prj is None:
        return None
    return prj.object_kind(name, kinds)


async def _kind_of_async(ctx: "Context", package, name, said=None, kinds=None):
    """``_kind_of`` for a caller already running on a loop.

    A plugin-backed package answers the slow half of the lookup with a fetch,
    which a coroutine has to await rather than wait for with its loop stopped
    (see ``Project.object_kind_async``).
    """
    if said is not None:
        return said
    prj: Optional["Project"] = ctx.get_project(package)
    if prj is None:
        return None
    return await prj.object_kind_async(name, kinds)


def _resolve_kind(ctx: "Context", params, package, name, allowed, refusal):
    """The kind of the one object a method that takes ``kind`` is about.

    As the request said it, or looked up when it said nothing; either way a
    kind outside ``allowed`` is refused with ``refusal % kind``, so that a
    sketch named where only a part will do is told so rather than reported
    missing. A name that is nothing at all is a part, whose getter then says
    that it is not found.
    """
    kind = _kind_of(ctx, package, name, _said_kind(params)) or "part"
    if kind not in allowed:
        raise JsonRpcError(USAGE_ERROR, refusal % kind)
    return kind


def _refuse_said_kind(params, allowed, refusal):
    """Refuse a kind the request said and the method does nothing with, before anything is resolved."""
    said = _said_kind(params)
    if said is not None and said not in allowed:
        raise JsonRpcError(USAGE_ERROR, refusal % said)


def _getter(ctx: "Context", kind):
    """The context accessor for one kind of object; a part's for a kind nothing names."""
    return {
        "sketch": ctx.get_sketch,
        "interface": ctx.get_interface,
        "assembly": ctx.get_assembly,
        "scene": ctx.get_scene,
    }.get(kind, ctx.get_part)


def _link_filter(params, what: str):
    """The link mask a request carries, or ``None`` when it carries none.

    What arrives is the data a client resolved out of its
    ``<filter-file|filter-expression>`` argument -- read there because the file
    is on the client's machine and this daemon may not even be on it. A client
    that sent the expression as text has it read here, as an expression and
    never as a path, which is what keeps a filename from being looked for in the
    daemon's filesystem.
    """
    from partcad_utils import assy_filter

    try:
        return assy_filter.of(params.get("filter"))
    except assy_filter.FilterError as e:
        raise JsonRpcError(USAGE_ERROR, "%s: %s" % (what, e)) from e


def _overlay(session: "Session", params):
    """The overlay a request asks for, or ``None`` for none.

    The four flags say *whether* the ports and the interfaces are drawn, and
    ``ports`` says *which* -- by the name each is reported under, which is the
    port's own name for a port of the object and the node path then the port for
    one inside it. One reader, so ``render.objects`` and ``render.inline`` cannot
    come to disagree about the parameter names (see 'partcad.render_overlay').

    The callouts are four more: ``with_component_names`` and
    ``with_component_prices`` put one on every component, and
    ``with_port_names``/``with_interface_names`` -- true unless they are sent
    false -- say whether the two overlays write their names. The prices come
    from here, the one place that asks the suppliers: the overlay carries
    '_component_prices_async' as where to find them, and asks it only for a
    picture that shows them. ``with_materials`` puts one on every cluster of a
    material, as close as the user's configuration says one cluster is.
    """
    from partcad.render_overlay import Overlay

    select = params.get("ports")
    if isinstance(select, str):
        select = [select]

    async def prices(ctx: "Context", shape):
        return await _component_prices_async(session.partcad, ctx, shape)

    return Overlay.of(
        ports=params.get("with_ports", False),
        interfaces=params.get("with_interfaces", False),
        all=params.get("with_all", False),
        internals=params.get("with_internals", False),
        select=None if select is None else [str(name) for name in select],
        component_names=bool(params.get("with_component_names", False)),
        component_prices=bool(params.get("with_component_prices", False)),
        port_names=params.get("with_port_names") is not False,
        interface_names=params.get("with_interface_names") is not False,
        prices=prices,
        materials=bool(params.get("with_materials", False)),
    )


def _targets(ctx: "Context", pc, packages, object_name, said=None, kinds=None, cmf=False):
    """The ``(package, object, kind)`` triples that a named object resolves to, where it exists.

    What a recursive run over a named object is: each package of the subtree is
    asked for its own object of that name, and the ones that have none are
    passed over in silence. Reporting them would mean thirty-seven "bolt is not
    found" lines and a non-zero exit for a tree in which three packages have a
    bolt, which is the opposite of what asking for ``...:bolt`` means.

    Each package says what its own one is. A name is one object of a package,
    not of a tree, so the ``bolt`` of one package can be a part and the
    ``bolt`` of the next an assembly, and both are what ``...:bolt`` asks for.
    ``said`` is a kind the request named with a flag, which narrows the walk to
    the objects of that kind and looks nothing else up; ``kinds`` narrows the
    lookup to what the operation can do anything with.

    Deduplicated, because a name that carries a package of its own
    (``//elsewhere:bolt``) resolves to the same pair whichever package it was
    reached from -- one target rather than forty.

    ``cmf`` is for 'info.object', which reports on colours, materials and
    finishes too: a package with no object of that name then contributes every
    CMF declaration of it (see ``_cmf_kinds``), and a ``said`` that is one of
    those kinds is looked for among them.

    An empty result is the one failure this has: the object is nowhere in the
    subtree, and the caller says so once.
    """
    targets = []
    seen = set()
    for package in packages:
        target, name = pc.utils.resolve_resource_path(package, object_name)
        if (target, name) in seen:
            continue
        seen.add((target, name))
        prj: Optional["Project"] = ctx.get_project(target)
        if prj is None:
            continue
        if said in _CMF_FLAGS:
            found = _cmf_kinds(prj, name, said)
        elif said is not None:
            found = [said] if prj.declares_object(said, name) else []
        else:
            kind = prj.object_kind(name, kinds)
            found = [kind] if kind is not None else (_cmf_kinds(prj, name) if cmf else [])
        targets.extend((target, name, kind) for kind in found)
    return targets


def _nowhere_message(object_name, package) -> str:
    """The one failure a walk over a named object can have, in words.

    One sentence, said once, wherever the walk was made from -- rather than the
    per-package "is not found" that a subtree of forty packages would otherwise
    produce thirty-seven of.
    """
    return "%s is not found in %s or in any package below it" % (object_name, package)


def _nowhere(pc, object_name, package) -> None:
    """Report that failure through the log, the way each operation reports its own."""
    pc.logging.error(_nowhere_message(object_name, package))


def _refuse_recursion(params) -> None:
    """Refuse a ``...`` on an operation whose answer is about one object.

    A bill of materials, an assembly instruction book, a CAE model, a quote, a
    viewer window and a converted declaration are each one thing about one
    object, so there is no obvious meaning for "all of them" to have: one
    merged answer and a sequence of answers are both defensible, and guessing
    between them is worse than saying so.

    Said outright rather than left to happen. Without this the suffix reaches
    ``resolve_resource_path``, which turns ``...`` into a ``*`` naming no
    package at all, and the user is told that ``//*:frame`` is not found --
    about a request nobody made.
    """
    _, _, recursive = _request(params)
    if recursive:
        raise JsonRpcError(
            USAGE_ERROR,
            "'...' asks about a whole subtree of packages; this command answers about one object. "
            "Name the object without the '...'.",
        )


def _resolve_object(ctx: "Context", pc, params):
    """The ``(package, name)`` of the object a request names.

    ``package`` is the package that *owns* the object, which is not always the
    one the request selected: an object given as ``//other/package:name`` is
    produced there, whatever ``--package`` said. Returns ``None`` when the
    selected package is not loaded, having said so, the way every other
    context-aware operation reports it.

    *One* object, so the operations that resolve through this are exactly the
    ones a ``...`` has no meaning for; see ``_refuse_recursion``.
    """
    object_name = params.get("object")
    if not object_name:
        raise JsonRpcError(USAGE_ERROR, "No object is given")
    _refuse_recursion(params)

    package = ctx.resolve_package_path(params.get("package") or ".")
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return None

    return pc.utils.resolve_resource_path(package_obj.name, _assigned_name(params, object_name))


def _root_loaded(ctx: "Context") -> bool:
    """Whether the context read a root package, as opposed to failing to.

    A ``Context`` has neither ``config_path`` nor ``broken``: both belong to the
    root ``Project`` it loaded, reachable as ``Context.root``. Reading them off
    the context raises ``AttributeError`` -- which is what made the extension
    report "No PartCAD package is detected" for a package that had in fact
    loaded perfectly. Guarding the attribute with ``getattr(..., "broken",
    False)`` does not help either: the guard then always says "not broken" and
    the very next line still raises. So the question is asked of the root: a
    missing or unparseable ``partcad.yaml`` leaves it ``None`` or ``broken``,
    and a context in that state answers every lookup with nothing.
    """
    root = getattr(ctx, "root", None)
    return root is not None and not root.broken


def _root_config_path(ctx) -> str:
    """The path of the ``partcad.yaml`` a context loaded as its root package.

    Raises if the root package did not load, so the caller reports why.
    """
    if not _root_loaded(ctx):
        raise Exception("Package configuration file is not found or is not valid")
    return ctx.root.config_path


# ---- two-phase assembly builds ---------------------------------------------


def _stage_subassemblies(session: "Session", ctx: "Context", assembly) -> None:
    """Phase one: refuse to build this assembly while its parts are not ready.

    Reads what the assembly places and asks which of those assemblies are not
    cached yet. None, and the caller goes on to build it, which is the usual
    case and costs one declaration read. Some, and nothing is built here:
    :data:`RETRY_LATER` goes back naming them, the client builds each one
    through ``assembly.instantiate`` and asks again (see
    ``partcad_utils.staging``).

    An assembly this daemon has already built on request is never named again,
    whatever the cache says about it now. That is what bounds the exchange: an
    entry too large to keep in memory and too large for a cache tier to accept
    would otherwise be reported as missing forever, and the client would stage
    it forever. Reported once, built once, and then built inline like anything
    else -- slower than it should be, but an answer.
    """
    import asyncio

    if assembly is None:
        return
    pending = [sub for sub in asyncio.run(assembly.get_uncached_subassemblies_async(ctx)) if sub not in session.staged]
    if not pending:
        # A safe point (see 'cancellation'): the last moment before the
        # assembly is built, which is the long part. A client stages one
        # sub-assembly per request, so between two of them is here too.
        cancellation.check()
        return

    items = [{"package": sub.project_name, "name": sub.name, staging.KIND: sub.kind} for sub in pending]
    # Said rather than logged quietly: it is the reason the client is about to
    # make several requests where it made one, and without it the exchange
    # looks like nothing happening.
    session.partcad.logging.info(
        "Building these sub-assemblies first: %s" % ", ".join(staging.identity(item) for item in items)
    )
    raise JsonRpcError(RETRY_LATER, staging.error_message(items), staging.error_data(items))


def _stage_named_object(session: "Session", ctx: "Context", pc, params, package, object_name, recursive) -> None:
    """Stage the object a single-object output request names.

    What is staged here is the *shape being instantiated*, which happens before
    an output file of any kind can be written from it and is the same work
    whichever kind that is. Whether the file this request ends in is an export
    or a render is a property of the file type rather than of this request (see
    'partcad.output.section_of'), and it does not reach this far: by the time
    anything is built, the question is only whether the geometry exists.

    Staged only for one *named* object, and only an assembly or a scene -- the
    two kinds that are built out of other objects. A part, a sketch or an
    interface is built from its own files, so there is nothing to build first.
    A request whose unit is a package is left alone: what it would have to name
    is everything it is about to build, and it already says where it has got
    to, object by object, as it goes. That is what ``recursive`` says, and it
    is the caller's answer rather than a flag read again here -- a walk is also
    asked for by a ``...`` on either name (see ``_request``), and reading the
    flag alone would take ``...:frame`` for one object and stage whichever
    package happened to be selected.

    Called after the output format has been checked, so that an unknown file
    type is still refused before anything is built rather than after.
    """
    if object_name is None or recursive:
        return
    # The object may name a package of its own, which is the one that produces
    # it whatever '--package' selected.
    owner, name = pc.utils.resolve_resource_path(package, object_name)
    kind = _kind_of(ctx, owner, name, _object_kind(params))
    if kind not in ("assembly", "scene"):
        # A sketch, an interface or a part, built out of its own files -- or
        # nothing at all, which the render says when it gets to it.
        return
    shape = _getter(ctx, kind)(_qualified(owner, name))
    if params.get("fast_only") and getattr(shape, "timeout", None) is not None:
        # Not built at all: '--fast-only' leaves it out, which the render says
        # when it gets to it. Staging it first would build exactly what was
        # asked not to be.
        return
    _stage_subassemblies(session, ctx, shape)


def instantiate_assembly(session: "Session", params):
    """Build an assembly on the daemon, leaving the result in its cache.

    What a client calls to get a sub-assembly out of the way before asking for
    the assembly that places it (see ``partcad_utils.staging``). With
    ``cacheOnly`` -- which is how the client always calls it -- the geometry
    stays here: the response says the assembly was built and nothing more.
    Without it, the result is also shown in the connected viewer, which is the
    one thing "send it over" means for an assembly.

    ``kind`` tells an assembly from a scene, which is built the same way out of
    the same files but registered apart by the package that declares it. It
    comes back from the first phase with the entry it belongs to, so a client
    never has to decide what it is looking at.

    Two-phase like any other assembly request: an assembly whose own
    sub-assemblies are not ready answers ``RETRY_LATER`` in its turn, and the
    client recurses.
    """
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    package, name = params["package"], params["name"]
    kind = params.get(staging.KIND) or staging.KIND_ASSEMBLY
    path = _qualified(package, name)
    with session.partcad.logging.Process("Instantiate", package, name):
        getter = ctx.get_scene if kind == "scene" else ctx.get_assembly
        assembly = getter(path, _assigned(params))
        if assembly is None:
            raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))
        _stage_subassemblies(session, ctx, assembly)
        asyncio.run(assembly.get_wrapped(ctx))
        # Only now, and whatever the cache did with it: this daemon has built
        # it, so it never goes back on the list of things to build first.
        session.staged.add(assembly)
        if not params.get(staging.CACHE_ONLY, True) and not _nowhere_to_show(session):
            assembly.show(ctx)
    # What was built, said the way it was asked for. Not "assembly": this
    # method builds a scene under exactly the same name.
    return {"object": path, staging.KIND: kind, "instantiated": True}


# ---- inspection ------------------------------------------------------------


# What a client of a server is told when it asks for a show and did not say that it takes one:
# one from before 'shows.RETURN', or one that speaks to the server by itself.
NOWHERE_TO_SHOW = (
    "This workspace is served by a PartCAD server on another machine, which cannot draw in the 3D view of an editor "
    "here, and this client did not ask for what there is to draw: a newer PartCAD on this machine does. The other tabs, "
    "renders and exports work; 'pc --remote local' uses this machine's own PartCAD"
)


def _nowhere_to_show(session) -> bool:
    """Whether a show would reach nobody, said once for the request: behind a server, the editor is elsewhere.

    'partcad.viewer' connects to the editor on the machine it runs on. A server's
    client is on another one, and where it did not ask for its shows
    ('partcad_utils.shows.RETURN') they are nobody's, and are not tessellated.
    """
    if session.policy is None or shows.wanted():
        return False
    session.partcad.logging.warning(NOWHERE_TO_SHOW)
    return True


def returned_show(session, wanted):
    """What sends the shows of a request to its client, as events of it ('partcad_utils.shows').

    Held to 'exportMaxSize', all of a request's together, as every other file a
    method hands out is: the geometry of an assembly is as large as its details
    are fine, and what a client reads of it whole is asked for by a request. Over
    it nothing is sent, and the request says so and why.
    """
    used = 0

    def take(ctx, tree, options) -> bool:
        nonlocal used
        event = {shows.FOR: wanted, shows.TREE: tree, shows.OPTIONS: options}
        # What is written, counted and not copied.
        size = framing.frame_size(framing.encode_message(event, attachments=True))
        budget = _export_budget(ctx)
        if used + size > budget.limit:
            session.partcad.logging.error(
                "%s is %s to draw, and at most %s is sent to a client (%s): show less of it, or with less detail"
                % (options.get("name") or "The shape", _size_text(size), _size_text(budget.limit), budget.whose)
            )
            return False
        used += size
        session.emitter.emit(shows.EVENT, event)
        return True

    return take


def inspect_part(session: "Session", params):
    """Instantiate and show a part in the connected CAD viewer.

    The context goes to 'show()' rather than being left to the module-level one
    'Shape.show_async()' falls back to. That fallback is a workaround for a client
    that cannot pass a context (see the comment on it), and this daemon is not one:
    it has the context in hand, it may be serving several, and whether the global
    happens to be set at all depends on how the session was brought up - which is
    how showing a sketch from the Explorer came to answer "A context is required to
    tessellate a shape tree" while the same sketch shown by 'pc ide view' worked.
    That path ('inspect_object') passed the context all along.

    Every one of the per-kind inspect operations below does the same, for the same
    reason.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    package, name = params["package"], params["name"]
    with session.partcad.logging.Process("Inspect", package, name):
        part = ctx.get_part(_qualified(package, name), _assigned(params))
        if part and not _nowhere_to_show(session):
            part.show(ctx)
    session.emitter.signal(events.SHOW_PART_DONE)
    return None


def inspect_sketch(session: "Session", params):
    """Instantiate and show a sketch."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    package, name = params["package"], params["name"]
    with session.partcad.logging.Process("Inspect", package, name):
        sketch = ctx.get_sketch(_qualified(package, name), _assigned(params))
        if sketch and not _nowhere_to_show(session):
            sketch.show(ctx)
    session.emitter.signal(events.SHOW_PART_DONE)
    return None


def inspect_interface(session: "Session", params):
    """Instantiate and show an interface."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    package, name = params["package"], params["name"]
    with session.partcad.logging.Process("Inspect", package, name):
        interface = ctx.get_interface(_qualified(package, name))
        if interface and not _nowhere_to_show(session):
            interface.show(ctx)
    session.emitter.signal(events.SHOW_PART_DONE)
    return None


def inspect_assembly(session: "Session", params):
    """Instantiate and show an assembly."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    package, name = params["package"], params["name"]
    with session.partcad.logging.Process("Inspect", package, name):
        assembly = ctx.get_assembly(_qualified(package, name), _assigned(params))
        if assembly and not _nowhere_to_show(session):
            _stage_subassemblies(session, ctx, assembly)
            assembly.show(ctx)
    session.emitter.signal(events.SHOW_PART_DONE)
    return None


def inspect_scene(session: "Session", params):
    """Instantiate and show a scene."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    package, name = params["package"], params["name"]
    with session.partcad.logging.Process("Inspect", package, name):
        scene = ctx.get_scene(_qualified(package, name), _assigned(params))
        if scene and not _nowhere_to_show(session):
            # A scene is an assembly and is placed out of assemblies, so it is
            # staged like one.
            _stage_subassemblies(session, ctx, scene)
            scene.show(ctx)
    session.emitter.signal(events.SHOW_PART_DONE)
    return None


def inspect_file(session: "Session", params):
    """Find the object defined by a file path and ask the client to inspect it."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    path = params.get("path", "")
    if path == "":
        path = _root_config_path(ctx)
    _inspect_by_path(session, ctx, path)
    return None


def _instances_of(objects, name):
    """The cache keys under which ``name`` (and only ``name``) is instantiated.

    ``Project.get_object()`` keys a parameterized instance as
    ``"<name>;<param>=<value>,..."`` (see ``result_name`` in
    ``src/partcad/project.py``), so ``";"`` is what separates an object
    from its parameters here; ``":"`` separates a *package* from an object and
    never appears in these per-project dicts. Matching a bare prefix instead
    would evict unrelated siblings (``bracket_v2`` when ``bracket`` was saved),
    and matching ``name + ":"`` would evict no parameterized instance at all.

    Returns a list, not a generator: the caller deletes these from ``objects``.
    """
    return [n for n in objects if n == name or n.startswith(name + ";")]


def _inspect_by_path(session: "Session", ctx: "Context", path):
    # The context comes from the caller: a request carrying a `context` id
    # must be served by that context, not by whichever one happens to be the
    # session default.
    with session.partcad.logging.Process("InspectFile", path):
        for prj_name, prj in ctx.projects.items():
            # Scenes first: an ASSY file a scene points at is not an assembly,
            # and opening it should inspect what the package says it is.
            for name, scene in prj.scenes.items():
                if hasattr(scene, "orig_name") and scene.name != scene.orig_name:
                    continue
                if scene.path is not None and os.path.exists(scene.path) and os.path.samefile(scene.path, path):
                    for paramed in _instances_of(prj.scenes, name):
                        del prj.scenes[paramed]
                    session.emitter.emit(
                        events.EXECUTE,
                        {"command": "partcad.inspectScene", "args": [{"name": name, "pkg": prj_name}, {}, True]},
                    )
                    return
            for name, assy in prj.assemblies.items():
                if hasattr(assy, "orig_name") and assy.name != assy.orig_name:
                    continue
                if assy.path is not None and os.path.exists(assy.path) and os.path.samefile(assy.path, path):
                    for paramed in _instances_of(prj.assemblies, name):
                        del prj.assemblies[paramed]
                    session.emitter.emit(
                        events.EXECUTE,
                        {"command": "partcad.inspectAssembly", "args": [{"name": name, "pkg": prj_name}, {}, True]},
                    )
                    return
            for name, part in prj.parts.items():
                if hasattr(part, "orig_name") and part.name != part.orig_name:
                    continue
                if part.path is not None and os.path.exists(part.path) and os.path.samefile(part.path, path):
                    for paramed in _instances_of(prj.parts, name):
                        del prj.parts[paramed]
                    session.emitter.emit(
                        events.EXECUTE,
                        {"command": "partcad.inspectPart", "args": [{"name": name, "pkg": prj_name}, {}, True]},
                    )
                    return
            for name, sketch in prj.sketches.items():
                if hasattr(sketch, "orig_name") and sketch.name != sketch.orig_name:
                    continue
                if sketch.path is not None and os.path.exists(sketch.path) and os.path.samefile(sketch.path, path):
                    if name in prj.sketches:
                        prj.sketches[name].shape = None
                        prj.sketches[name].components = []
                    for paramed in _instances_of(prj.sketches, name):
                        del prj.sketches[paramed]
                    session.emitter.emit(
                        events.EXECUTE,
                        {"command": "partcad.inspectSketch", "args": [{"name": name, "pkg": prj_name}, {}, True]},
                    )
                    return


# ---- export ----------------------------------------------------------------


def export_part(session: "Session", params):
    """Render a part to a file."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    package, name = params["package"], params["name"]
    with session.partcad.logging.Process("Export", package, name):
        part = ctx.get_part(_qualified(package, name), _assigned(params))
        if part:
            # An export, as its name says (decided by the owner on
            # 2026-12-15): a type that is both is the export, and no file
            # carries the credit line - the IDE Explorer's "Export to SVG".
            part.render(ctx, params["type"], filepath=params["path"], as_export=True)
    session.emitter.signal(events.EXPORT_PART_DONE)
    return None


def export_assembly(session: "Session", params):
    """Render an assembly to a file."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    package, name = params["package"], params["name"]
    with session.partcad.logging.Process("Export", package, name):
        assembly = ctx.get_assembly(_qualified(package, name), _assigned(params))
        if assembly:
            _stage_subassemblies(session, ctx, assembly)
            # An export, as its name says (decided by the owner on
            # 2026-12-15): a type that is both is the export, and no file
            # carries the credit line - the IDE Explorer's "Export to SVG".
            assembly.render(ctx, params["type"], filepath=params["path"], as_export=True)
    session.emitter.signal(events.EXPORT_PART_DONE)
    return None


def export_scene(session: "Session", params):
    """Render a scene to a file."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    package, name = params["package"], params["name"]
    with session.partcad.logging.Process("Export", package, name):
        scene = ctx.get_scene(_qualified(package, name), _assigned(params))
        if scene:
            _stage_subassemblies(session, ctx, scene)
            # An export, as its name says (decided by the owner on
            # 2026-12-15): a type that is both is the export, and no file
            # carries the credit line - the IDE Explorer's "Export to SVG".
            scene.render(ctx, params["type"], filepath=params["path"], as_export=True)
    session.emitter.signal(events.EXPORT_PART_DONE)
    return None


# ---- authoring -------------------------------------------------------------

# The 'code' of the data of a refusal to replace what a package declares
# already: what a client asks the user about -- "replace it?" -- and sends again
# with 'replace' (the editor extension does; see 'ide/vscode/src/extension.ts').
EXISTS = "exists"


def _replace(params) -> bool:
    """Whether the request says to replace what is there already: 'replace', false unless given."""
    return params.get("replace") is True


def _already_declared(error, prefix: str = "", **subject) -> JsonRpcError:
    """The usage error answering 'partcad.exception.AlreadyDeclared' 'error'.

    With the data a client asks the user about -- ``code: "exists"`` and what is
    in the way -- only where 'replace' would get past it: a name another
    declaration's 'aliases:' asks for is refused with no question to ask.
    """
    data = {"code": EXISTS, **subject} if error.replaceable else None
    return JsonRpcError(USAGE_ERROR, prefix + str(error), data=data)


def _refuse_replacing(project: "Project", kind: str, name, params) -> None:
    """Refuse adding the 'kind' called 'name' to 'project' where it declares that name already, unless 'replace'."""
    from partcad.project import already_declared

    if name is None:
        return
    refused = already_declared([project.declared_conflict(kind, name)])
    if refused is not None and (not _replace(params) or not refused.replaceable):
        raise _already_declared(refused, "ERROR: ", kind=kind, name=name, package=project.name)


def _add_declared(session: "Session", params, kind: str, section: str, process: str, add):
    """The editor's 'add.<kind>': declare the file 'path' of 'package' as a '<kind>', refused where it would replace.

    'add' is the 'Project' method, called as 'add(kind, path, config,
    replace=...)'. Answers '{"name": ...}', the name the object is declared
    under, or a usage error saying why it was not added; it used to answer
    nothing either way, and to replace a declaration of the same name.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        # Not 'null': the editor reads that as added, and goes on to open the
        # file as the new object of a package nothing has loaded.
        raise JsonRpcError(USAGE_ERROR, "ERROR: No package is loaded, so the %s was not added" % kind)
    path, package = params["path"], params["package"]
    project: Optional["Project"] = ctx.get_project(package)
    if not project:
        raise JsonRpcError(USAGE_ERROR, "ERROR: Package %s is not found" % package)
    name = project.object_name_for(section, params["kind"], path)
    _refuse_replacing(project, kind, name, params)
    session.emitter.info("Adding the %s %s" % (kind, project.rel_path(path)))
    try:
        with session.partcad.logging.Process(process, path):
            added = add(project)(params["kind"], path, params.get("config") or {}, replace=_replace(params))
    finally:
        _invalidate_context(session, params)
    if not added:
        raise JsonRpcError(USAGE_ERROR, "ERROR: '%s' was not added to %s; the log says why" % (path, project.name))
    return {"name": name}


def add_part(session: "Session", params):
    """Add a part to a package from an existing file."""
    return _add_declared(session, params, "part", "parts", "AddPart", lambda project: project.add_part)


def add_assembly(session: "Session", params):
    """Add an assembly to a package from an existing file."""
    return _add_declared(session, params, "assembly", "assemblies", "AddAssy", lambda project: project.add_assembly)


def add_scene(session: "Session", params):
    """Add a scene to a package from an existing file."""
    return _add_declared(session, params, "scene", "scenes", "AddScene", lambda project: project.add_scene)


def _invalidate_context(session: "Session", params):
    """Drop the cached context after a mutation so the next command re-reads it.

    PartCAD writes configuration changes straight to ``partcad.yaml`` without
    refreshing the live in-memory project registry, and the daemon keeps
    contexts warm indefinitely -- so a mutated context would keep serving the
    pre-mutation contents (``pc add part x`` followed by ``pc list parts``
    showing nothing). Evicting it makes the next ``context.create`` -- which the
    CLI issues before every command -- rebuild it from disk. This is why a
    package-mutating command has to be served by the daemon rather than run in
    the client: a client-side mutation is invisible to the warm context.
    """
    context_id = params.get("context")
    if context_id is None:
        return
    session.drop_context(context_id)


# The 'partcad.yaml' section each kind of object 'pc add' can create is
# declared in.
_ADD_SECTIONS = {
    "part": "parts",
    "assembly": "assemblies",
    "scene": "scenes",
    "sketch": "sketches",
    "software": "software",
}


def add_object(session: "Session", params):
    """Add a part, assembly, scene, sketch or piece of software to a package.

    A name the package declares already, of any kind, is refused -- as a usage
    error whose data's 'code' is 'exists' -- unless the request says
    ``replace``: true (``pc add ... --replace``). The answer is the name the
    object is declared under, which is its path in the package without the
    type's extension ('cad/Bracket_v2'), not the file's stem.

    Two forms. Given ``path``, the package is pointed at a file it already has:
    the CLI resolves it to an absolute path (it and the daemon do not share a
    working directory), ``Project._validate_path`` rejects anything outside the
    package, and messages report the path relative to the package.

    Given ``url``, there is no file yet. It is fetched once - here, because the
    daemon is what has the context and the network - so that the declaration can
    be written with the ``fileHash`` of what came back. See
    ``partcad.actions.add``.
    """
    import asyncio
    from pathlib import Path

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    obj_kind = params.get("obj_kind", "part")
    package = ctx.resolve_package_path(params.get("package") or ".")
    package_obj: Optional["Project"] = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return None

    if obj_kind == "part":
        # 'pc add part' refuses any other type before it gets here; the editor
        # extension and an agent's 'execute' do not, and a declaration of a type
        # nothing reads was written and reported as added, to fail only when the
        # part was built. One list for both ends: 'partcad_utils.part_kinds'.
        from partcad.actions.part import addable_part_kinds

        kinds = addable_part_kinds(ctx)
        if params.get("kind") not in kinds:
            raise JsonRpcError(
                USAGE_ERROR,
                "ERROR: A part cannot be added as %s. Its type is one of: %s."
                % ("'%s'" % params["kind"] if params.get("kind") else "no type", ", ".join(kinds)),
            )

    config = {}
    if params.get("desc"):
        config["desc"] = params["desc"]

    url = params.get("url")
    if url:
        from partcad.actions.add import add_object_from_url_async
        from partcad.exception import AlreadyDeclared

        section = _ADD_SECTIONS.get(obj_kind)
        if section is None:
            raise JsonRpcError(USAGE_ERROR, "ERROR: '%s' cannot be added from a URL." % obj_kind)
        try:
            name = asyncio.run(
                add_object_from_url_async(
                    ctx,
                    package_obj,
                    section,
                    url,
                    kind=params.get("kind"),
                    config=config,
                    replace=_replace(params),
                )
            )
        except AlreadyDeclared as e:
            # Refused before anything was fetched: the name is taken.
            raise _already_declared(e, "ERROR: ", kind=obj_kind) from e
        except Exception as e:  # pylint: disable=broad-except
            # Without the bytes there is no hash, and an unpinned declaration is
            # what fetching it here exists to avoid - so this fails rather than
            # writing one.
            raise JsonRpcError(USAGE_ERROR, "ERROR: Failed to fetch '%s': %s" % (url, e))
        finally:
            _invalidate_context(session, params)
        return {"name": name}

    path = params["path"]
    section = _ADD_SECTIONS.get(obj_kind)
    if section is None:
        raise JsonRpcError(USAGE_ERROR, "ERROR: '%s' is not a kind of object 'add.object' adds." % obj_kind)
    # A 'basic' sketch is no file: 'path' is the name to declare it under
    # ('pc add sketch basic outline'), which there is nothing to look for or touch.
    is_file = obj_kind != "sketch" or package_obj.extension_for(section, params.get("kind")) is not None
    if is_file and not Path(path).exists():
        raise JsonRpcError(USAGE_ERROR, "ERROR: The part file '%s' does not exist." % package_obj.rel_path(path))
    # The name it will be declared under, asked before anything is written:
    # what the answer names, and what a declaration already there is.
    name = package_obj.object_name_for(section, params.get("kind"), path)
    _refuse_replacing(package_obj, obj_kind, name, params)
    replace = _replace(params)

    try:
        if obj_kind == "part":
            from partcad.actions.part import add_part_action

            added = add_part_action(package_obj, params["kind"], path, config, replace=replace)
        elif obj_kind == "software":
            with pc.logging.Process("AddSoftware", package_obj.name):
                added = package_obj.add_software(path, config, replace=replace)
        else:
            method, process = {
                "scene": ("add_scene", "AddScene"),
                "sketch": ("add_sketch", "AddSketch"),
                "assembly": ("add_assembly", "AddAssy"),
            }[obj_kind]
            with pc.logging.Process(process, package_obj.name):
                added = getattr(package_obj, method)(params["kind"], path, config, replace=replace)
                if added and is_file:
                    Path(path).touch()
    finally:
        _invalidate_context(session, params)
    # Only report a name when the object was actually added, so the CLI does not
    # announce success for a rejected path (e.g. one outside the package).
    return {"name": name} if added else None


def import_object(session: "Session", params):
    """Import a part, assembly or scene into a package, copying (and maybe converting) it.

    Served by the daemon rather than the client because the work runs through
    sandboxed wrappers: importing an assembly or a scene drives the reader the
    ``import:`` declaration for that format names -- one PartCAD ships, or one a
    plugin package does -- and ``--target-format`` converts through the same
    machinery. Those runtimes belong to the daemon's environment and need not
    exist on the client side at all.

    ``compound``, for an assembly, imports it as one part -- its compound --
    rather than as parts and an ASSY that places them (``pc import assembly
    --compound``; see `partcad.actions.assembly.import_assy`). The answer then
    names that part, and says so under ``kind``. For a part it is what lets the
    file hold an assembly at all (``pc import part --compound``): a part import
    of a file that holds one is refused without it (see `partcad.assembly_file`),
    and the refusal says which of the two to use.
    """
    from pathlib import Path

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    obj_kind = params.get("obj_kind", "part")
    source = params["source"]
    if not Path(source).exists():
        raise JsonRpcError(USAGE_ERROR, "File '%s' not found." % source)

    package = ctx.resolve_package_path(params.get("package") or ".")
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return None

    name = Path(source).stem
    config = {"desc": params["desc"]} if params.get("desc") else {}
    from partcad.exception import AlreadyDeclared

    # 'replace' (`pc import ... --replace`): what the import declares replaces a
    # declaration of the same name, and what it copies a different file of the
    # same name. Refused otherwise ('AlreadyDeclared'), with the data
    # 'add.object' answers with.
    replace = _replace(params)

    try:
        if obj_kind == "part":
            from partcad.actions.part import import_part_action
            from partcad.assembly_file import AssemblyNotPart

            part_type = params["part_type"]
            compound = _compound(pc, params)
            try:
                import_part_action(
                    package_obj,
                    part_type,
                    name,
                    source,
                    config,
                    params.get("target_format"),
                    compound=compound,
                    replace=replace,
                )
                pc.logging.info("Successfully imported part: %s" % name)
            except AssemblyNotPart as e:
                # Nothing was imported, and what to do instead is the message.
                raise JsonRpcError(USAGE_ERROR, str(e)) from e
            except AlreadyDeclared as e:
                # A refusal, said in full; nothing went wrong to trace.
                raise _already_declared(e, kind=obj_kind) from e
            except Exception as e:  # pylint: disable=broad-except
                pc.logging.exception("Error importing part '%s' (%s)" % (name, part_type))
                raise JsonRpcError(USAGE_ERROR, "Error importing part '%s' (%s): %s" % (name, part_type, e)) from e
            return {"name": name}

        if obj_kind == "scene":
            from partcad.actions.scene import import_scene_action

            for key in ("ignoreCollision", "modelPaths"):
                if params.get(key) is not None:
                    config[key] = params[key]
            # Required, with no default. It used to default to 'world', which
            # was the only scene format PartCAD read; every arrangement format
            # now belongs to a simulation engine's plugin package, so a default
            # could only ever name a type that does not resolve -- and would
            # report that as a broken package rather than as a missing argument.
            scene_type = params.get("scene_type")
            if not scene_type:
                raise JsonRpcError(
                    USAGE_ERROR,
                    "Importing a scene needs the format to read it as ('scene_type'): a format a package "
                    "declares under 'import:' with 'scene' among its 'kinds', named through that package "
                    "(for example 'sim-gazebo:world').",
                )
            try:
                name = import_scene_action(package_obj, scene_type, source, config, replace=replace)
            except AlreadyDeclared as e:
                raise _already_declared(e, kind=obj_kind) from e
            except Exception as e:  # pylint: disable=broad-except
                pc.logging.exception("Error importing scene")
                raise JsonRpcError(USAGE_ERROR, "Error importing scene: %s" % e) from e
            return {"name": name}

        from partcad.actions.assembly import import_assy_action

        compound = _compound(pc, params)
        try:
            name = import_assy_action(
                package_obj, params["assembly_type"], source, config, compound=compound, replace=replace
            )
        except AlreadyDeclared as e:
            raise _already_declared(e, kind=obj_kind) from e
        except Exception as e:  # pylint: disable=broad-except
            pc.logging.exception("Error importing assembly")
            raise JsonRpcError(USAGE_ERROR, "Error importing assembly: %s" % e) from e
        return {"name": name, "kind": "part" if compound else "assembly"}
    finally:
        _invalidate_context(session, params)


# ---- package helpers -------------------------------------------------------


def package_path(session: "Session", params):
    """Resolve a package's directory and hand it back to a client callback."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    package = params["package"]
    callback = params["callback"]
    project = ctx.get_project(package)
    if not project:
        session.emitter.error(f"Failed to locate the package {package}")
        return None
    session.emitter.emit(
        events.EXECUTE,
        {
            "command": callback,
            "args": [
                {
                    "packageName": package,
                    "packagePath": project.path,
                    "isAbsolute": os.path.isabs(project.path),
                }
            ],
        },
    )
    return None


def test(session: "Session", params):
    """Run PartCAD tests for a package or a single object."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    package = params["package"]
    object_name = params.get("object", "")
    if object_name:
        object_name = _assigned_name(params, object_name)

    if object_name == "":
        with session.partcad.logging.Process("Qual", package):
            all_packages = ctx.get_all_packages(parent_name=package, has_stuff=True)
            for pkg_name in [p["name"] for p in all_packages]:
                with session.partcad.logging.Action("Qual", pkg_name):
                    ctx.projects[pkg_name].test_log_wrapper(ctx)
        return None

    project: Optional["Project"] = ctx.get_project(package)
    if not project:
        session.emitter.error("Failed to get the package: %s" % str(package))
        return None
    # Declared under the name without its parameter values; built under the
    # name with them.
    assert object_name is not None
    declared_name, _ = parse_parameterized_name(object_name)
    if project.get_interface_config(declared_name):
        obj = project.get_interface(object_name)
    elif project.get_sketch_config(declared_name):
        obj = project.get_sketch(object_name)
    elif project.get_part_config(declared_name):
        obj = project.get_part(object_name)
    elif project.get_assembly_config(declared_name):
        obj = project.get_assembly(object_name)
    elif project.get_scene_config(declared_name):
        obj = project.get_scene(object_name)
    else:
        session.emitter.error(f"Object {object_name} is not found in {package}")
        return None

    if obj:
        with session.partcad.logging.Process("Qual", object_name):
            obj.test_log_wrapper(ctx)
    return None


def info(session: "Session", params):
    """Report package statistics (the getStats operation)."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    # Absolute, as PartCAD has it. It used to be made relative to this
    # process's working directory, which is the client's only when the service
    # runs over stdio in the client's workspace. A POSIX daemon detaches into
    # '/', and the `str.replace` that did it then turned every separator into a
    # '.' - '/home/me/pkg/partcad.yaml' became '.home.me.pkg.partcad.yaml' in
    # the editor's Context view. What to show it relative to is for the client
    # to decide: it knows the workspace it opened, and a daemon may not even
    # share its filesystem (see `workspacePath` in the extension).
    path = _root_config_path(ctx)
    ctx.stats_recalc()
    session.emitter.emit(
        events.STATS,
        {
            "stats": {
                "path": path,
                "packages": ctx.stats_packages,
                "packagesInstantiated": ctx.stats_packages_instantiated,
                # Two numbers per kind: what the loaded packages declare, and
                # how many of those have been built. The '<kind>' keys carried
                # the first of those under a name that did not say so, and are
                # emitted beside the new ones so that an extension published
                # before this keeps working (see 'PartcadContext.ts', which
                # reads whichever it is given).
                "sketchesDeclared": ctx.stats_sketches_declared,
                "sketches": ctx.stats_sketches_declared,
                "sketchesInstantiated": ctx.stats_sketches_instantiated,
                "interfacesDeclared": ctx.stats_interfaces_declared,
                "interfaces": ctx.stats_interfaces_declared,
                "interfacesInstantiated": ctx.stats_interfaces_instantiated,
                "partsDeclared": ctx.stats_parts_declared,
                "parts": ctx.stats_parts_declared,
                "partsInstantiated": ctx.stats_parts_instantiated,
                "assembliesDeclared": ctx.stats_assemblies_declared,
                "assemblies": ctx.stats_assemblies_declared,
                "assembliesInstantiated": ctx.stats_assemblies_instantiated,
                "scenesDeclared": ctx.stats_scenes_declared,
                "scenes": ctx.stats_scenes_declared,
                "scenesInstantiated": ctx.stats_scenes_instantiated,
                "size": ctx.stats_memory,
            },
            "version": session.partcad.__version__,
        },
    )
    return None


def info_object(session: "Session", params):
    """Show detailed information about a part, assembly, scene, interface, sketch, or software -- or a colour, a
    material or a finish.

    Ported verbatim from the CLI `info` command: with no object name it reports
    the package's info, otherwise the object's configuration and info. Output is
    emitted through PartCAD logging so it renders exactly as before.

    A name is looked for among the package's objects first, as every command
    looks for one, so a name an object has is that object here too. Only a name
    no object of the package has is looked for among its CMF declarations, and
    it is every one of them that has it: the three kinds keep namespaces of
    their own (see ``_cmf_kinds``). ``color``, ``material`` and ``finish`` say
    which kind the name is, the way the object kind flags do, and are how a
    declaration that shares its name with an object is reached.

    With ``data`` the report is answered instead of logged, for a client that
    shows it where the object is shown (the IDE's Details drawer): ``{text,
    command, errors}``, the lines the command prints, the ``pc info`` that
    prints them, and what was said at ERROR, which is logged as ever. Without
    it nothing is answered, and what is logged is what it always was.
    """
    from pprint import pformat

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    said_as_data = _Said(pc) if params.get("data") else None
    if said_as_data is not None:
        pc = said_as_data

    def answer():
        if said_as_data is None:
            return None
        return {
            "text": "\n".join(said_as_data.lines),
            "command": _info_command(params),
            "errors": list(said_as_data.errors),
        }

    # '-p <name>=<value>' is in 'object_name' by now: '_request' writes the
    # values into the name, which is how every accessor below reads them.
    selected, object_name, recursive = _request(params, None)

    package_name = ctx.resolve_package_path(selected)
    package_obj = ctx.get_project(package_name)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package_name)
        return answer()
    package_name = package_obj.name

    if object_name is None:
        # '//pub/examples...' with no object: the package and every package
        # below it, each reported as this reports one.
        if recursive:
            packages = [
                p["name"]
                for p in ctx.get_all_packages(parent_name=package_name, has_stuff=False, exclude=_excluded(ctx, params))
            ]
        else:
            packages = [package_name]
        for name in packages:
            project = ctx.get_project(name)
            if project is None:
                continue
            if recursive:
                pc.logging.info("PACKAGE: %s" % name)
            for k, v in project.info().items():
                pc.logging.info("INFO: %s: %s" % (k, pformat(v)))
            _report_implementations(pc, project)
        return answer()

    # 'pc info' has no '-r' of its own; '...' is how it is asked for one, which
    # is the whole reason the recursion is written on the package rather than
    # spelled as a flag on every command that could want it.
    said = _info_kind(params)
    if recursive:
        packages = [
            p["name"]
            for p in ctx.get_all_packages(parent_name=package_name, has_stuff=False, exclude=_excluded(ctx, params))
        ]
        targets = _targets(ctx, pc, packages, object_name, said, cmf=True)
        if not targets:
            _nowhere(pc, object_name, package_name)
            return answer()
    else:
        # Resolve the object against the package '--package' names, not against
        # the current one: 'get_current_project_path()' as the base drops the
        # flag for every object name that does not carry a '//package:' prefix
        # of its own, which is the ordinary way to spell one. A name that does
        # carry a prefix still wins over the flag.
        package, name = pc.utils.resolve_resource_path(package_name, object_name)
        kind = _kind_of(ctx, package, name, said)
        # A name no object has may be a colour's, a material's or a finish's,
        # or several of those. A name that is nothing at all is a part, so that
        # the miss is reported by the part getter as it always was.
        found = [kind] if kind is not None else _cmf_kinds(ctx.get_project(package), name)
        targets = [(package, name, each) for each in found or ["part"]]

    for package, name, kind in targets:
        path = _qualified(package, name)

        if kind in _CMF_FLAGS:
            _report_declaration(ctx, pc, package, name, kind, recursive or len(targets) > 1)
            continue

        if kind == "assembly":
            obj = ctx.get_assembly(path)
        elif kind == "scene":
            obj = ctx.get_scene(path)
        elif kind == "interface":
            obj = ctx.get_interface(path)
        elif kind == "sketch":
            obj = ctx.get_sketch(path)
        elif kind == "software":
            # Resolved through the package rather than through a context
            # accessor: software is not a shape, and none of what 'ctx.get_*'
            # does for one - parameters, instantiation, the shape cache -
            # applies to a file.
            project = ctx.get_project(package)
            obj = project.get_software(name) if project is not None else None
        else:
            obj = ctx.get_part(path)

        if obj is None:
            pc.logging.error("Object %s not found" % path)
        else:
            if recursive:
                # Which of the objects that answered to the name this is. One
                # report needs no heading; several run into each other without
                # one.
                pc.logging.info("OBJECT: %s" % path)
            pc.logging.info("CONFIGURATION: %s" % pformat(obj.config))
            for k, v in obj.info().items():
                pc.logging.info("INFO: %s: %s" % (k, pformat(v)))
    return answer()


class _SaidLogging:
    """A session's logging with what goes out at INFO kept, and what goes out at ERROR kept and logged."""

    def __init__(self, logging, lines: list, errors: list):
        self._logging = logging
        self._lines = lines
        self._errors = errors

    def info(self, text, *args):
        self._lines.append(str(text) % args if args else str(text))

    def error(self, text, *args):
        self._errors.append(str(text) % args if args else str(text))
        self._logging.error(text, *args)

    def __getattr__(self, name):
        return getattr(self._logging, name)


class _Said:
    """The session's ``partcad`` for one request that is answered with what it would have logged.

    Of the one request and held by nothing else, as everything of a request has
    to be: the next one logs as ever.
    """

    def __init__(self, pc):
        self._pc = pc
        self.lines: list = []
        self.errors: list = []
        self.logging = _SaidLogging(pc.logging, self.lines, self.errors)

    def __getattr__(self, name):
        return getattr(self._pc, name)


# The flag 'pc info' says each kind with; a part is said with none.
_INFO_FLAGS = {
    "interface": "-i",
    "assembly": "-a",
    "sketch": "-s",
    "scene": "-S",
    "software": "-w",
    "material": "-m",
    "color": "--color",
    "finish": "--finish",
}


def _info_command(params) -> str:
    """The ``pc info`` that prints what an 'info.object' request with these parameters answers."""
    import shlex

    words = ["pc", "info"]
    if params.get("package"):
        words += ["-P", str(params["package"])]
    kind = _info_kind(params)
    if kind in _INFO_FLAGS:
        words.append(_INFO_FLAGS[kind])
    try:
        assigned = parameters.assignments(params.get("params"))
    except ValueError:
        assigned = {}
    for name, value in assigned.items():
        words += ["-p", "%s=%s" % (name, parameters.format_assignment(value))]
    if params.get("object"):
        words.append(str(params["object"]))
    return " ".join(shlex.quote(word) for word in words)


def _report_implementations(pc, project: "Project"):
    """The analyses and simulation engines a package implements, each with the parameters it declares.

    What 'pc info -P //pub/feature/cae/calculix' is asked for: the package is
    a solver, and what a user of it needs to know is what can be tuned. The
    rest of what each is -- what it runs in, what it reads -- is 'pc cae info'
    and 'pc sim info', which the line says.
    """
    from partcad import implementation_parameters

    config_obj = getattr(project, "config_obj", None) or {}
    for section_name, command in (("cae", "pc cae info %s -i"), ("simulation", "pc sim info -e")):
        section = config_obj.get(section_name)
        if not isinstance(section, dict):
            continue
        for format_name, declaration in section.items():
            if not isinstance(declaration, dict):
                continue
            name = "%s:%s" % (project.name, format_name)
            rows = implementation_parameters.rows(
                implementation_parameters.declarations(project, format_name, section_name)
            )
            said = command
            if section_name == "cae":
                # A file type named after an analysis runs it by default; any
                # other name runs whichever analysis is asked of it.
                said = command % (format_name if format_name in pc.cae.ANALYSES else "<analysis>")
            pc.logging.info(
                "INFO: %s: %s\n('%s %s' says the rest)"
                % ("analysis", implementation_parameters.table(name, rows), said, name)
            )


def _report_declaration(ctx: "Context", pc, package, name, kind, heading):
    """Report one colour, material or finish as 'info.object' reports an object.

    Its configuration -- with the values a parametric one was named with in it,
    and its fields rendered with them -- and then what it says of itself, as
    ``partcad.cmf.declaration_info`` says it: a material's physical facts, and
    an alias as itself with the facts of what it resolves to. ``heading`` is
    for a report one of several: the kind leads it, because the same name can
    be a colour and a finish of one package.

    Asked for out loud, so that a declaration a flag named and the package does
    not have, or one it cannot make, is said why by the package -- and then
    "not found" in the words a missing object is.
    """
    from pprint import pformat

    from partcad import cmf

    path = _qualified(package, name)
    project: Optional["Project"] = ctx.get_project(package)
    declaration = project.get_cmf(kind, name) if project is not None else None
    if declaration is None:
        pc.logging.error("Object %s not found" % path)
        return
    if heading:
        pc.logging.info("%s: %s" % (kind.upper(), path))
    pc.logging.info("CONFIGURATION: %s" % pformat(declaration.config))
    for k, v in cmf.declaration_info(ctx, declaration).items():
        pc.logging.info("INFO: %s: %s" % (k, pformat(v)))


def _compared_object(ctx: "Context", pc, params, key, what):
    """The ``(path, kind, shape)`` of one of the two objects ``compare.objects`` reads.

    Resolved the way ``_resolve_object`` resolves the one object of any other
    request: against the package ``--package`` selects, unless the name carries
    a package of its own. Only a part or an assembly has a volume and a mass, so
    anything else is refused by name rather than reported missing.
    """
    raw = params.get(key)
    if not isinstance(raw, str) or not raw:
        raise JsonRpcError(USAGE_ERROR, "No %s object is given: 'pc compare <reference> <current>'" % what)
    selected, name, recursive = split_recursive_object(params.get("package") or ".", raw)
    if recursive:
        raise JsonRpcError(
            USAGE_ERROR,
            "'...' asks about a whole subtree of packages; 'pc compare' reads one object against another. "
            "Name the %s object without the '...'." % what,
        )
    package_name = ctx.resolve_package_path(selected)
    package_obj = ctx.get_project(package_name)
    if not package_obj:
        raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % package_name)
    package, name = pc.utils.resolve_resource_path(package_obj.name, name)
    path = _qualified(package, name)
    kind = _kind_of(ctx, package, name)
    if kind is None:
        raise JsonRpcError(USAGE_ERROR, "The %s object %s is not found" % (what, path))
    if kind not in pc.compare.KINDS:
        raise JsonRpcError(
            USAGE_ERROR,
            "Only parts and assemblies have a volume, a mass and a surface to compare; the %s object %s is a %s"
            % (what, path, kind),
        )
    shape = _getter(ctx, kind)(path)
    if shape is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))
    return path, kind, shape


def _positive_number(params, key, what):
    """A parameter that has to be a positive number, or None when it is not given."""
    value = params.get(key)
    if value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError) as e:
        raise JsonRpcError(USAGE_ERROR, "%s has to be a number, not %r" % (what, params.get(key))) from e
    if not math.isfinite(value) or value <= 0:
        raise JsonRpcError(USAGE_ERROR, "%s has to be more than 0, not %s" % (what, params.get(key)))
    return value


def compare_objects(session: "Session", params):
    """Read one part or assembly against another: volume, mass, tolerance and, optionally, displacement and surface.

    ``object`` is the reference and ``current`` the object held to it, the order
    ``pc compare <reference> <current>`` names them in. Every difference is the
    current one's value less the reference's, and every percentage is of the
    reference's (see ``partcad.compare``). ``displacement`` measures what each
    would push aside if submerged -- its volume and every void sealed inside it
    -- which ``max_displacement_difference`` also does. ``surface_distance``
    measures the current object's surface from the reference's at points that
    many millimetres apart; ``max_volume_difference``,
    ``max_displacement_difference`` and ``max_mass_difference`` are limits in
    percent. What comes back is the report; ``passed`` is false when
    something it was held to does not hold, and null when it was held to nothing.
    Unless ``json`` is set the report is also printed, through PartCAD logging,
    so that every client shows the same lines.
    """
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    spacing = _positive_number(params, "surface_distance", "The distance between the points measured")
    limits = {}
    for amount, key in (
        ("volume", "max_volume_difference"),
        ("displacement", "max_displacement_difference"),
        ("mass", "max_mass_difference"),
    ):
        raw = params.get(key)
        if raw is None:
            continue
        limit = pc.compare.percent_limit(raw)
        if limit is None:
            raise JsonRpcError(USAGE_ERROR, "The %s limit has to be a percentage of 0 or more, not %r" % (amount, raw))
        limits[amount] = limit
    worst = params.get("worst", pc.compare.WORST)
    if isinstance(worst, bool) or not isinstance(worst, int) or worst < 0:
        raise JsonRpcError(USAGE_ERROR, "'worst' has to be a whole number of 0 or more, not %r" % (worst,))

    reference_path, reference_kind, reference = _compared_object(ctx, pc, params, "object", "reference")
    current_path, current_kind, current = _compared_object(ctx, pc, params, "current", "current")

    # What an assembly weighs, and its surface, are both worked out from the
    # tree it is built as: phase one first, for each, as for every request that
    # ends in building one.
    for kind, shape in ((reference_kind, reference), (current_kind, current)):
        if kind == "assembly":
            _stage_subassemblies(session, ctx, shape)

    package, name = current_path.split(":", 1)
    with pc.logging.Process("Compare", package, name):
        try:
            report = asyncio.run(
                pc.compare.compare_async(
                    ctx,
                    reference,
                    current,
                    spacing=spacing,
                    limits=limits,
                    worst=worst,
                    displacement=bool(params.get("displacement")),
                )
            )
        except ValueError as e:
            # The sandbox's refusal to measure -- too many points for the
            # spacing, a reference with no surface -- is the answer to a
            # question that was asked wrongly, and says how to ask it.
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
        if not params.get("json"):
            for line in pc.compare.format_report(report):
                pc.logging.info(line)
    return report


def open_tools(session: "Session", params):
    """The applications this workspace's packages declare, for `pc ide open`.

    The one thing `pc ide open` needs the package graph for, and the reason it is
    answered here: opening a file is deliberately client-side work -- the window
    belongs to whoever ran the command, and a daemon can be remote -- but
    *which* applications exist is a fact about the packages a workspace imports,
    and only this side has those. So the client asks what is declared, and still
    does the opening itself. There is no method for opening a file and there
    must not be one.

    Only what a package declares is returned. PartCAD's own applications ship in
    the wheel the client is running out of, which reads them straight off disk
    (see `partcad_client.external.builtin_tools`); sending them over the wire as
    well would mean a client whose daemon is a different release quietly gets
    that release's table.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    builtin = pc.output.BUILTIN_PACKAGES[pc.output.OPEN]
    declared = {}
    packages = {}
    # 'has_stuff=False': a plugin package declares implementations and no
    # objects at all, so the default filter - which keeps only packages holding
    # sketches, parts, assemblies or scenes - would drop precisely the ones this
    # is looking for.
    for package_name in ctx.get_all_packages(has_stuff=False):
        name = package_name["name"] if isinstance(package_name, dict) else package_name
        if name == builtin:
            continue
        project = ctx.get_project(name)
        section = getattr(project, "config_obj", {}).get(pc.output.OPEN) if project else None
        if not isinstance(section, dict):
            continue
        for tool_name, config in section.items():
            if isinstance(config, dict):
                declared[tool_name] = config
                packages[tool_name] = name
    # 'packages' says which package declared each: a scene is written for an
    # engine's application by that engine's package ('<package>:mjcf'), which
    # is the package that declares the application. A client from before it
    # reads 'tools' alone.
    return {"tools": declared, "packages": packages}


# What 'object.source' answers about: what can be written to a file, which is
# what an application on the client's machine is handed.
_OPENABLE = ("part", "assembly", "scene", "sketch")

# And what may say that it is a tool ('partcad.tool').
_TOOLS = ("part", "assembly")


def tool_info(session, params):
    """What a part or an assembly says it is as a tool ('tool:'): for ``pc manuf tools``, which keeps a shop's.

    The shop is the client's, on its own machine, and this neither reads nor
    writes one: it is asked what an object is before the client writes it down.
    Takes ``object``, ``package`` and ``params``, as every method naming one
    object does, and answers its full name as ``object``, its ``kind``, the
    ``type`` of tool it is, what that ``does``, its ``desc`` -- as a tool, or as
    the object it is -- the type it is ``declared`` with ('step'), its ``interfaces``
    -- by what each is for, the interface, the instance and its ports of each --
    and, for a '3d-printer', everything it says of how it prints as ``printer``
    ('partcad.tool'). ``problem`` is why programs written for that printer would
    not run on it, and None.

    A ``USAGE_ERROR`` is an object that is not there, that is no part and no
    assembly, that says nothing of being a tool, or whose section cannot be
    read or names an interface it does not have.
    """
    from partcad import tool as pc_tool
    from partcad.shape_config import final_config

    ctx = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    refusal = "Only a part or an assembly is a tool; '%s' is neither"
    _refuse_said_kind(params, _TOOLS, refusal)
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, name = resolved
    kind = _resolve_kind(ctx, params, package, name, _TOOLS, refusal)
    qualified = _qualified(package, name)
    obj = _getter(ctx, kind)(qualified)
    if obj is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), qualified))
    try:
        found = pc_tool.of_shape(obj)
        if found is None:
            raise pc_tool.ToolError("it is no tool: it has no '%s:' section" % pc_tool.SECTION)
        # What its declaration names is what it has once it is made: an alias's
        # interfaces are its source's.
        asyncio.run(obj.prepare_async())
        interfaces = pc_tool.interfaces_of(found, obj)
    except pc_tool.ToolError as e:
        raise JsonRpcError(USAGE_ERROR, "%s: %s" % (qualified, e)) from e
    config = final_config(obj)
    return {
        **found.to_data(),
        "object": qualified,
        "kind": kind,
        "desc": str(found.desc or config.get("desc") or "").strip(),
        "declared": config.get("type"),
        "interfaces": interfaces,
        "problem": found.printer.no_program() if found.printer is not None else None,
    }


def tool_find(session, params):
    """The tools there are to put in a shop: for ``pc manuf tools find``, and for the editor to offer.

    ``{"tools": [{"object", "kind", "type", "desc"}]}``: what the packages of
    the workspace declare with a ``tool:`` section, those of any other package
    the context has loaded by now, and ``//builtin/tools`` ('partcad.tool.declared').
    Nothing is downloaded or built to answer. Which of them are in a shop is the
    client's to know.
    """
    from partcad import tool as pc_tool

    ctx = _ctx(session, params)
    if ctx is None:
        return None
    return {"tools": pc_tool.declared(ctx)}


def object_source(session: "Session", params):
    """Which object a name is, and the file it is read from: for `pc ide open <object>`.

    The package-graph half of opening an object in a third-party application,
    and nothing more. Opening is the client's -- the window belongs to whoever
    ran the command, and a daemon can be remote -- so this opens nothing, and
    there is still no method that does. What the client needs from here is
    what only the package graph can say: which package owns the name, what kind
    of object it is, the type it is declared with, and the file it is read from.
    With that the client either opens the file itself -- and brings an edit
    back into it -- or, for an object with no file of its own it can use (a
    script, an alias, an extrude, an assembly, an object of a package this
    machine does not have the files of), asks ``render.inline`` for a copy in a
    format the application opens.

    Takes what every method naming one object takes: ``object``, ``package``,
    ``params`` and the kind flags (``sketch``, ``assembly``, ``scene``), or
    ``kind``. ``path`` is absolute, on this daemon's machine, and None for an
    object that is read from no file; ``parameters`` says the name assigns
    values, which no file holds. Nothing is built: a factory is made, and a
    script is not run. ``origin`` is a sketch's, as its declaration states it
    (``page`` or ``drawing``), and only where it does.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    refusal = "Only a part, an assembly, a scene or a sketch is opened in another application; '%s' is none of them"
    flagged = _object_kind(params)
    if flagged is not None and flagged not in _OPENABLE:
        raise JsonRpcError(USAGE_ERROR, refusal % flagged)
    _refuse_said_kind(params, _OPENABLE, refusal)

    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, name = resolved
    said = flagged or _said_kind(params)
    kind = _kind_of(ctx, package, name, said) or "part"
    if kind not in _OPENABLE:
        raise JsonRpcError(USAGE_ERROR, refusal % kind)
    qualified = _qualified(package, name)
    obj = _getter(ctx, kind)(qualified)
    if obj is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), qualified))

    config = getattr(obj, "config", None) or {}
    path = getattr(obj, "path", None)
    return {
        "object": qualified,
        "package": package,
        "name": name,
        "kind": kind,
        "type": config.get("type"),
        "path": os.path.abspath(path) if isinstance(path, str) and path else None,
        "parameters": ";" in name,
        # Where a sketch's (0, 0) is, where its declaration says: what its SVG
        # is converted for an application with, and an edit back into it.
        **({"origin": config["origin"]} if kind == "sketch" and config.get("origin") in ("page", "drawing") else {}),
    }


def adhoc_convert(session: "Session", params):
    """Convert a CAD or sketch file between formats, ad-hoc (no package/context).

    A pure file operation: input/output paths are already absolute (resolved by
    the CLI against the user's cwd). Missing types are inferred from extensions.

    ``compound``, for a part, reads the input as the assembly it holds and writes
    its compound (``pc adhoc convert part --compound``; see
    `partcad.adhoc.convert.convert_cad_file`).

    ``origin``, for a sketch, is where an SVG input's (0, 0) is, as the sketch it
    holds declares it (``page`` or ``drawing``): what ``pc ide open`` sends, so
    that an application is handed the sketch at the coordinates it has.
    """
    from pathlib import Path

    pc = session.ensure_partcad()
    kind = params.get("kind", "part")
    compound = _compound(pc, params)
    if compound and kind != "part":
        raise JsonRpcError(USAGE_ERROR, "Only an assembly file is converted as its compound, into a part")
    if kind == "part":
        from partcad.adhoc.convert import convert_cad_file as convert_fn
        from partcad.shape import PART_EXTENSION_MAPPING as mapping
    elif kind == "scene":
        # The third kind of object a file can hold: an arrangement rather than a
        # shape or a drawing. Nothing asks for it today -- `pc ide open` refuses a
        # scene it would have to convert, because every arrangement format
        # belongs to a plugin package an ad-hoc context cannot reach -- and it is
        # here because the machinery is the part conversion's. See
        # `partcad.adhoc.convert.convert_scene_file`.
        from partcad.adhoc.convert import convert_scene_file as convert_fn
        from partcad.shape import SCENE_EXTENSION_MAPPING as mapping
    else:
        from partcad.adhoc.convert import convert_sketch_file as convert_fn
        from partcad.shape import SKETCH_EXTENSION_MAPPING as mapping

    input_path = Path(params["input_filename"])
    output_filename = params.get("output_filename")
    output_path = Path(output_filename) if output_filename else None

    ext_to_type = {".%s" % v: k for k, v in mapping.items()}
    input_type = params.get("input_type") or ext_to_type.get(input_path.suffix.lower())
    output_type = params.get("output_type") or (ext_to_type.get(output_path.suffix.lower()) if output_path else None)

    # Sketch conversion says "input sketch type"; part conversion says
    # "input type" (matches the per-command CLI messages on devel, which the
    # behave scenarios assert on).
    noun = "sketch type" if kind == "sketch" else ("scene type" if kind == "scene" else "type")
    if not input_type:
        pc.logging.error("Cannot infer input %s. Please specify --input explicitly." % noun)
        return None
    if not output_type:
        pc.logging.error("Cannot infer output %s. Please specify --output explicitly." % noun)
        return None
    if output_path is None:
        output_path = input_path.with_suffix(".%s" % mapping[output_type])

    try:
        pc.logging.info("Converting %s (%s) to %s (%s)..." % (input_path, input_type, output_path, output_type))
        if compound:
            # A part's converter alone takes it: refused above for any other kind.
            convert_fn(
                str(input_path),
                input_type,
                str(output_path),
                output_type,
                compound=True,  # pyright: ignore[reportCallIssue]
            )
        elif kind == "sketch" and params.get("origin"):
            # Where an SVG's (0, 0) is, as the sketch declares it: 'pc ide
            # open' converts a sketch at the coordinates it has in PartCAD.
            convert_fn(
                str(input_path),
                input_type,
                str(output_path),
                output_type,
                origin=params["origin"],  # pyright: ignore[reportCallIssue]
            )
        else:
            convert_fn(str(input_path), input_type, str(output_path), output_type)
        pc.logging.info("Conversion complete: %s" % output_path)
    except ValueError as e:
        # A format that only means anything inside a package ('.urdf', '.assy')
        # is inferable from the filename, so it reaches here even though the
        # CLI's choices exclude it. That is a usage error, not a failed
        # conversion: nothing was attempted and nothing could have been.
        raise JsonRpcError(USAGE_ERROR, str(e))
    except Exception as e:  # pylint: disable=broad-except
        pc.logging.error("Failed to convert: %s" % e)
    return None


def adhoc_render(session: "Session", params):
    """Render a CAD or sketch file to a 2D projection, ad-hoc (no package/context).

    The sibling of ``adhoc_convert`` for the other thing an output file can be,
    and the same pure file operation: paths arrive absolute from the CLI, and a
    type the caller left unsaid is inferred from the file name. The input type
    comes from the part/sketch mappings as it does for a conversion; the *output*
    type comes from the projections instead, which is the whole difference.

    It takes what ``render.objects`` takes wherever that means something for a
    file outside any package:

    * ``view``, ``viewport_origin``, ``viewport_up`` and ``turn`` aim the
      projection, and ``reproducible`` picks the hidden-line algorithm, for this
      one render -- with no ``partcad.yaml`` to configure them in, this is the
      only way to say either;
    * ``style``, ``size``, ``background`` and ``quality`` are a picture's, as for
      ``render.objects`` (`VIDEO_OPTIONS`): a ``png`` or a ``jpeg`` drawn
      ``shaded`` is the 3D view's picture of a bare file;
    * ``params`` are parameter values of the input, which the throwaway package
      declares on it, so that a script reads them;
    * ``options_package`` is a package to read the file type from -- one in the
      public index, or a package directory -- which the throwaway package
      imports; the file type may then be one it declares. A name starting with
      ``//`` is a package and nothing else, and is never looked for on disk
      (see ``partcad.adhoc.adhoc.options_dependency``);
    * ``output_dir`` is where the file goes when ``output_filename`` is not
      given, under the input's name with its values (by default the input's
      own directory).
    """
    from pathlib import Path

    from partcad.shape import RENDER_EXTENSION_MAPPING

    pc = session.ensure_partcad()
    kind = params.get("kind", "part")
    if kind == "part":
        from partcad.adhoc.render import render_cad_file as render_fn
        from partcad.shape import PART_EXTENSION_MAPPING as input_mapping
    elif kind == "sketch":
        from partcad.adhoc.render import render_sketch_file as render_fn
        from partcad.shape import SKETCH_EXTENSION_MAPPING as input_mapping
    else:
        # Named rather than fallen through to the sketch renderer: an assembly
        # or a scene is exactly what cannot be rendered without the package
        # that names its contents, so answering with a sketch of it would be
        # answering a different question. The CLI offers the two subcommands
        # and nothing else; a client speaking the protocol directly can ask.
        raise JsonRpcError(USAGE_ERROR, "Cannot render '%s' ad-hoc. Supported kinds: part, sketch" % kind)

    input_path = Path(params["input_filename"])
    output_filename = params.get("output_filename")
    output_path = Path(output_filename) if output_filename else None
    output_dir = params.get("output_dir")
    if output_path is not None and output_dir:
        raise JsonRpcError(USAGE_ERROR, "Name the output file or give an output directory, not both")
    options_package = params.get("options_package")
    values = _assigned(params)

    input_ext_to_type = {".%s" % v: k for k, v in input_mapping.items()}
    # '.jpeg' alongside the '.jpg' the mapping declares: the mapping says what
    # extension a projection is *written* with and so holds one per format, but
    # a file already named '.jpeg' is just as clearly a JPEG.
    output_ext_to_type = {".%s" % v: k for k, v in RENDER_EXTENSION_MAPPING.items()}
    output_ext_to_type[".jpeg"] = "jpeg"

    input_type = params.get("input_type") or input_ext_to_type.get(input_path.suffix.lower())
    output_type = params.get("output_type") or (
        output_ext_to_type.get(output_path.suffix.lower()) if output_path else None
    )

    noun = "sketch type" if kind == "sketch" else "type"
    if not input_type:
        pc.logging.error("Cannot infer input %s. Please specify --input explicitly." % noun)
        return None
    if not output_type:
        pc.logging.error("Cannot infer the projection to render. Please specify --output explicitly.")
        return None
    if output_type not in RENDER_EXTENSION_MAPPING and not options_package:
        # A file type a package implements is checked once that package is
        # read, which is the ad-hoc render's to do; with none named, there is
        # nothing but the built-in projections it could be.
        raise JsonRpcError(
            USAGE_ERROR,
            "Cannot render to '%s'. Supported projections: %s"
            % (output_type, ", ".join(sorted(RENDER_EXTENSION_MAPPING))),
        )

    # The picture options too: 'style', 'size', 'background' and a JPEG's
    # 'quality' mean the same to a picture of a bare file as to an object's.
    options = {**_render_options(pc, params), **_video(params)}
    if values:
        options["parameters"] = values
    if options_package:
        options["options_package"] = options_package
    if output_path is None:
        # Named by the render, which knows the extension of whatever wrote it
        # (see 'partcad.adhoc.write_output_file').
        options["output_dir"] = str(Path(output_dir) if output_dir else input_path.parent)

    target = output_path if output_path is not None else "%s (%s)" % (options["output_dir"], output_type)
    try:
        pc.logging.info("Rendering %s (%s) to %s..." % (input_path, input_type, target))
        written = render_fn(
            str(input_path),
            input_type,
            str(output_path) if output_path is not None else None,
            output_type,
            **options,
        )
        pc.logging.info("Render complete: %s" % (written or output_path))
    except ValueError as e:
        # A format that only means anything inside a package ('.urdf', '.assy')
        # is inferable from the filename, so it reaches here even though the
        # CLI's choices exclude it -- and so does a package to read file types
        # from that an ad-hoc render cannot reach, or a type it does not
        # declare. Nothing was attempted and nothing could have been: a usage
        # error, not a failed render.
        raise JsonRpcError(USAGE_ERROR, str(e))
    except Exception as e:  # pylint: disable=broad-except
        pc.logging.error("Failed to render: %s" % e)
    return None


async def _test_package_async(pc, package, coroutine):
    """One package's tests in a recursive run, as an action of its own.

    So that, like every action, it ends in a ``DONE`` line with its duration
    (logged at DEBUG, so with ``--verbose``): a package whose tests all pass
    logs nothing else, and a long run's log otherwise said nothing below its
    total. The packages are tested together, so each duration counts from the
    start of the run and they overlap; the run takes as long as the slowest of
    them, not their sum. The 'Qual' process of the run is what a single
    package's tests already report under.
    """
    with pc.logging.Action("Qual", package):
        return await coroutine


async def _test_async(
    ctx: "Context",
    pc,
    packages,
    filter_prefix,
    said,
    object_name,
    fast_only=False,
    named=False,
    subtypes=None,
    impl_params=None,
    recorder=None,
):
    """Run the checks over what was selected: those of 'subtypes', all of them for none.

    ``said`` is the kind a flag named the object as, or None to have each
    package say what its object of that name is (see ``_kind_of``).

    ``named`` is whether one object was asked about on its own -- an object
    name and no walk below the package -- and reaches the checks as
    ``Qualification.NAMED``. ``...:bolt`` names an object too, but every one of that name
    in a tree, which is a walk and is tested as one.

    ``impl_params`` is ``--impl-param``, by name as written, which reaches the
    analysis checks as ``Qualification.IMPL_PARAMS``.

    ``recorder`` is the 'partcad.qual.receipt.Recorder' every verdict reached is
    noted on, for the receipts the run leaves (see 'qual_run').

    Returns what did not pass, by name -- a package run as a whole by the
    package's, an object by its own and the check's -- with what was asked
    for and not found: the verdict is read from the results, and not from
    whether anything was logged. A check can fail without a word, and a
    failure said once, as a package loaded, is not said again on a warm
    daemon's next run.
    """
    import asyncio

    from partcad.qual import receipt as qual_receipt
    from partcad.qual import registry as qual_registry
    from partcad.qual.qualification import Qualification

    test_ctx: dict[str, Any] = {Qualification.NAMED: True} if named else {}
    if impl_params:
        test_ctx[Qualification.IMPL_PARAMS] = dict(impl_params)
    # What is run, as (what the verdict names it, the coroutine), and what was
    # asked for and not found.
    tasks = []
    missing = []
    # The context's configuration -- the caller's -- rather than the daemon's
    # own, which says nothing about how this command was invoked.
    tests_to_run = qual_registry.select(qual_registry.builtin(), subtypes, filter_prefix)

    scheduled = set()
    for package in packages:
        # A safe point (see 'cancellation'): what is gathered below starts only
        # once every package has been looked at, which can take a while.
        cancellation.check()
        obj = object_name
        target = package
        if obj:
            # Resolve the object against the package being tested, not against
            # the current one. 'get_current_project_path()' as the base drops
            # '--package' for every object name without a '//package:' prefix of
            # its own, and on a recursive run it resolves every iteration to that
            # same current package -- so the one object was tested once per
            # package in the subtree instead of once in each of them. A name that
            # does carry a prefix still names its own package, exactly as a
            # recursive render resolves one (see '_render_packages_async').
            target, obj = pc.utils.resolve_resource_path(package, obj)
        # A '//elsewhere:name' resolves to the same pair whatever package it was
        # reached from, so a recursive run would otherwise schedule that one
        # object once per package in the subtree and report it as many times. An
        # unqualified name resolves to a different package each time, so it
        # still runs in each of them.
        if (target, obj) in scheduled:
            continue
        scheduled.add((target, obj))
        prj: Optional["Project"] = ctx.get_project(target)
        if prj is None:
            # Reachable through a qualified object name: '--package' is checked
            # by the caller, but '//elsewhere:name' names a package of its own.
            pc.logging.error("Package %s is not found" % target)
            missing.append(target)
            continue
        if not obj:
            task = prj.test_log_wrapper_async(
                ctx,
                tests=tests_to_run,
                fast_only=fast_only,
                subtypes=subtypes,
                prefix=filter_prefix,
                recorder=recorder,
                **({"test_ctx": test_ctx} if impl_params else {}),
            )
            tasks.append((target, _test_package_async(pc, target, task) if len(packages) > 1 else task))
            continue
        # Software is not tested: it is a file, not a shape.
        kind = await _kind_of_async(ctx, target, obj, said, _SHAPES)
        if kind == "interface":
            shape = prj.get_interface(obj)
            if shape is None:
                pc.logging.error("%s is not found" % obj)
                missing.append(_qualified(target, obj))
            elif not qual_registry.asks_interfaces(tests_to_run):
                # Building it is the one question an interface is asked, and
                # it is the 'cad' check's: '-f' or a subtype that leaves that
                # check out leaves the interface with nothing to answer.
                pc.logging.info(
                    "Nothing is asked of the interface %s: building it is the '%s' check, which this run does not ask"
                    % (_qualified(target, obj), qual_registry.INTERFACE_CHECK)
                )
            else:
                # Under the log wrapper, as every shape below and an interface
                # in a package's run are. Not asked whether it is 'finalized':
                # that is a shape's, and an interface has no such attribute,
                # so asking raised for every interface named on its own.
                tasks.append(
                    (
                        _qualified(target, obj),
                        qual_receipt.recorded_interface_async(
                            recorder, shape, shape.test_log_wrapper_async(ctx, tests_to_run)
                        ),
                    )
                )
        else:
            if kind == "sketch":
                shape = prj.get_sketch(obj)
            elif kind == "assembly":
                shape = prj.get_assembly(obj)
            elif kind == "scene":
                shape = prj.get_scene(obj)
            else:
                # Awaited, not 'get_part()': this is a coroutine, and a part a
                # URDF or STEP assembly produces has to have that assembly
                # built before it exists. See 'Project.get_part_async()'.
                shape = await prj.get_part_async(obj)
            if shape is None:
                pc.logging.error("%s is not found" % obj)
                missing.append(_qualified(target, obj))
            elif not shape.finalized:
                pc.logging.warning("%s is not finalized" % obj)
            elif fast_only and pc.fast_only.leaves_out(shape):
                continue
            else:
                shared = Qualification.of_one_object(test_ctx)
                tasks.extend(
                    (
                        "%s: %s" % (_qualified(target, obj), t.name),
                        qual_receipt.recorded_async(
                            recorder, t, shape, t.test_log_wrapper(tests_to_run, ctx, shape, shared)
                        ),
                    )
                    for t in qual_registry.for_shape(tests_to_run, shape, subtypes, filter_prefix)
                )

    verdicts = await asyncio.gather(*(task for _, task in tasks))
    return missing + [name for (name, _), verdict in zip(tasks, verdicts) if not verdict]


# The kinds of object that are shapes, which is what 'pc qual test' tests and the
# viewer shows: everything a command names but software, which is a file.
_SHAPES = ("part", "interface", "assembly", "sketch", "scene")


def _subtypes(params):
    """The subtypes of qualification a request asks for, None for all of them; a usage error for an unknown one."""
    from partcad.qual import config as qual_config

    selection = params.get("subtypes")
    if not selection:
        return None
    try:
        return qual_config.subtypes_of(selection)
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e))


def _in_workshop(method):
    """A method that works with the shop of whoever asks: their Build vs Buy choices, and their tools.

    ``bvb`` is every object's choices and ``tools`` the shop's default tool of
    each type, as ``partcad_utils.shops.workshop()`` gives the two. Which printer
    a printed part is printed on follows from them ('partcad.printers'): what is
    analysed, checked and routed is the part as that printer makes it. A client
    that sends no ``tools`` knows of no printer, and is answered of the part as it
    is declared. For this request alone, and every task it starts.
    """

    @functools.wraps(method)
    def working(session: "Session", params):
        from partcad import build_plan, workshop

        tools = params.get("tools") if isinstance(params, dict) else None
        if tools is not None and not isinstance(tools, dict):
            raise JsonRpcError(INVALID_PARAMS, "'tools' is the default tool of each type, by its full name: %r" % tools)
        token = build_plan.use_choices(params.get("bvb") if isinstance(params, dict) else None)
        try:
            with workshop.using_tools(tools):
                return method(session, params)
        finally:
            build_plan.reset_choices(token)

    return working


@_in_workshop
def qual_run(session: "Session", params):
    """Qualify a part/assembly/sketch/interface or a whole package: `pc qual test` and `pc qual test`.

    ``subtypes`` limits the run to the checks of those subtypes of qualification
    (``basic``, ``topology``, ``sim``, ``other``), all of them when absent.

    ``bvb`` is the user's Build vs Buy choices, every object's (see
    'partcad_utils.shops'): which of the parts a manufacturer makes to order
    are bought from it, and so tested by it (see 'ManufacturabilityTest'). A
    client that sends none has every such part bought, the default. ``tools`` is
    the default tool of each type in the user's shop: a printed part is
    checked as its printer prints it (see '_in_workshop').

    Answers the verdict, read from the results: ``ok``, and ``failed``, what
    did not pass by name (see '_test_async'). A client fails on it whether or
    not anything was logged: a check can fail without a word, and a failure
    said as a package loaded is not said again by a warm daemon.

    And ``receipts``: the qualification receipt the run left in each package of
    the workspace it qualified anything of (see 'partcad.qual.receipt'), as
    {``package``, ``file`` (inside the package), ``path``, ``changed``, and
    ``error`` when it could not be written}. Written here, by the process that
    holds the package graph, whoever asked: the editor and an agent leave the
    same receipt 'pc qual test' does. 'pc qual test --pre-commit' prints where
    each one is, for the git hook 'pc init' installs to ask git, on the
    client's machine, whether the commit carries it as it is.
    """
    import asyncio

    from partcad.qual import receipt as qual_receipt

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    selected, object_name, recursive = _request(params)
    subtypes = _subtypes(params)
    package = ctx.resolve_package_path(selected)
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return _verdict([package])
    package = package_obj.name

    with pc.logging.Process("Qual", package):
        if recursive:
            all_packages = ctx.get_all_packages(parent_name=package, exclude=_excluded(ctx, params))
            if ctx.stats_git_ops:
                pc.logging.info("Git operations: %s" % ctx.stats_git_ops)
            packages = [p["name"] for p in all_packages]
        else:
            packages = [package]

        if recursive and object_name:
            # Only the packages that have such an object. Without this, testing
            # one object over a subtree reports it missing from every package
            # that does not declare it -- which for a name like 'bolt' is most
            # of them, and is not what asking for every bolt means.
            targets = _targets(ctx, pc, packages, object_name, _object_kind(params), _SHAPES)
            if not targets:
                _nowhere(pc, object_name, package)
                return _verdict([object_name])
            packages = [target for target, _, _ in targets]

        impl_params = _impl_params(params)
        recorder = qual_receipt.Recorder({"impl_params": impl_params} if impl_params else None)

        async def qualify_async():
            failed = await _test_async(
                ctx,
                pc,
                packages,
                params.get("filter"),
                _object_kind(params),
                object_name,
                bool(params.get("fast_only")),
                named=bool(object_name) and not recursive,
                subtypes=subtypes,
                impl_params=impl_params,
                recorder=recorder,
            )
            # In the same loop, after every verdict is in: what an object is
            # made of is read off the shapes the checks prepared.
            return failed, await qual_receipt.write_async(ctx, recorder)

        failed, receipts = asyncio.run(qualify_async())
    return _verdict(failed, receipts)


def _verdict(failed: list, receipts: Sequence = ()) -> dict:
    """What 'qual.run' answers: whether everything asked passed, what did not, and the receipts it left."""
    return {"ok": not failed, "failed": list(failed), "receipts": list(receipts)}


def _impl_params(params):
    """'--impl-param' of a 'qual.run', as written: a usage error for one that is not '[<analysis>.]<name>=<value>'.

    Not split by analysis here: each analysis check takes its own share (see
    'partcad.qual.basic.cae'), because 'pc qual test' runs all of them.
    """
    value = params.get(impl_params_mod.REQUEST_KEY)
    if not value:
        return None
    try:
        # A list as 'pc' sends it, or a mapping as an agent does: one reading
        # of both, and then each name checked for its scope.
        values = parameters.assignments(value)
        for analysis in impl_params_mod.ANALYSES:
            impl_params_mod.for_analysis(values, analysis)
        return values
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e


async def _lint_async(ctx, pc, packages, filter_prefix):
    import asyncio

    from partcad.lint.all import get_linting_checks

    tasks = []
    # The caller's, as for the tests above.
    lint_checks = get_linting_checks()
    if filter_prefix:
        lint_checks = list(filter(lambda check: check.name.startswith(filter_prefix), lint_checks))

    for package in packages:
        prj = ctx.get_project(package)
        tasks.extend([c.lint_log_wrapper(ctx, prj, t) for c in lint_checks for t in c.get_targets(ctx, prj)])
    await asyncio.gather(*tasks)


def lint_run(session: "Session", params):
    """Run linting checks on files within a package (recursively when asked)."""
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    selected, _, recursive = _request(params, "")
    package = ctx.resolve_package_path(selected)
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return None
    package = package_obj.name

    with pc.logging.Process("Lint", package):
        if recursive:
            all_packages = ctx.get_all_packages(parent_name=package, exclude=_excluded(ctx, params))
            if ctx.stats_git_ops:
                pc.logging.info("Git operations: %s" % ctx.stats_git_ops)
            packages = [p["name"] for p in all_packages]
        else:
            packages = [package]
        asyncio.run(_lint_async(ctx, pc, packages, params.get("filter")))
    return None


def _simulation_asked(params, object_name) -> str:
    """What a 'qual.simulate' asked for, as a sentence says it: the simulation's name, and the object's.

    Only what names something: the 'assembly' and 'scene' flags the editor sends
    as booleans are no names, and were said as 'True' (review T13 of stage 8 B1).
    """
    said = []
    if params.get("filter"):
        said.append(("named '%s'" if params.get("exact") else "whose name starts with '%s'") % params["filter"])
    objects = [value for value in (object_name, params.get("assembly"), params.get("scene")) if isinstance(value, str)]
    objects = [value for value in objects if value]
    if objects:
        said.append("on %s" % ", ".join("'%s'" % value for value in objects))
    return " ".join(said) or "as asked"


def _simulations_named(params) -> str:
    """' named ...' or ' matching ...': how a refusal says which simulations were asked for, as '--exact' asked them."""
    if not params.get("filter"):
        return ""
    return " %s '%s'" % ("named" if params.get("exact") else "matching", params["filter"])


def _simulation_selected(name, filter_name, exact=False) -> bool:
    """Whether the simulation 'name' is one 'filter_name' asks for.

    By prefix, as '-f' selects everything else 'pc qual test' runs - or, with
    'exact', the one simulation of that name: what the Digital Thread's
    Multibody tab asks for when one is selected. By prefix, selecting
    'dropped' ran 'dropped_in_gazebo' as well, and drew what that one said over
    the run on screen (found taking the stage-8 screenshots).
    """
    if not filter_name:
        return True
    return name == filter_name if exact else name.startswith(filter_name)


async def _simulate_async(
    ctx: "Context",
    pc,
    packages,
    object_name,
    kind,
    filter_name,
    fast_only=False,
    plugin=None,
    viewport=None,
    recorder=None,
    impl_params=None,
    report=True,
    exact=False,
):
    """Run every declared simulation of what was selected, one after another.

    Sequentially, and deliberately: a simulation plugin is a whole simulator
    running a physics model, so the machine is what limits how many of them fit
    at once, not the event loop -- and two of them competing for it would make
    both slower and neither more informative. It is also what keeps the log
    readable, which for a command whose whole output is a verdict per run is
    most of what it is for.

    ``kind`` is what a named object is - "part", "assembly" or "scene" - as a
    flag said it, or None to have each package say what its object of that
    name is (see ``_kind_of``). Walking a package takes all three: a stack of
    blocks is an arrangement, so it is a scene, and it claims to stand like
    anything else.

    ``viewport`` is where every run's pictures are taken from instead of where
    its scene says (see 'partcad.simulation.snapshot_request').

    Each run is noted on ``recorder`` (see 'partcad.qual.receipt'), unless it was
    run with another ``plugin`` than its declaration names: that run says what
    another simulator makes of the claim, not whether the object meets it.
    """
    from partcad import simulation as pc_simulation
    from partcad.qual import receipt as qual_receipt

    targets = []
    if object_name:
        scheduled = set()
        for package in packages:
            # Resolved against the package being simulated, not against the
            # current one: 'get_current_project_path()' as the base drops
            # '--package' for every object name without a '//package:' prefix of
            # its own, and on a recursive run it resolves every iteration to
            # that same current package. The resolution a recursive test and a
            # recursive render already do -- and a '//elsewhere:name' that
            # resolves to one pair from every package is one simulation rather
            # than one per package.
            target, name = pc.utils.resolve_resource_path(package, object_name)
            if (target, name) in scheduled:
                continue
            scheduled.add((target, name))
            prj = ctx.get_project(target)
            if prj is None:
                raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % target)
            found = await _kind_of_async(ctx, target, name, kind, _SIMULATED) or "part"
            if found == "assembly":
                shape = prj.get_assembly(name)
            elif found == "scene":
                shape = prj.get_scene(name)
            else:
                # Awaited, not 'get_part()': this is a coroutine, and a part a URDF,
                # MJCF or STEP assembly produces has to have that assembly built
                # before it exists. See 'Project.get_part_async()'.
                shape = await prj.get_part_async(name)
            if shape is None:
                raise JsonRpcError(USAGE_ERROR, "%s is not found" % _qualified(target, name))
            targets.append((found, shape))
    else:
        for package in packages:
            prj = ctx.get_project(package)
            if prj is None:
                continue
            targets.extend(("part", shape) for shape in list(prj.parts.values()))
            targets.extend(("assembly", shape) for shape in list(prj.assemblies.values()))
            targets.extend(("scene", shape) for shape in list(prj.scenes.values()))

    if fast_only:
        targets = [(kind, shape) for kind, shape in targets if not pc.fast_only.leaves_out(shape)]

    results = []
    for kind, shape in targets:
        for declaration in pc_simulation.of_shape(shape):
            if not _simulation_selected(declaration.name, filter_name, exact):
                continue
            # A safe point (see 'cancellation'): between one simulation and the next.
            cancellation.check()
            # A viewpoint and one run's '--impl-param' only when there are
            # any, so that a run with neither is asked as it always was.
            extra = {"viewport": viewport} if viewport else {}
            if impl_params:
                extra["impl_params"] = impl_params
            if not report:
                # Not a verdict: what came of the run is said at DEBUG ('qual.sim.export').
                extra["report"] = False
            result = await pc_simulation.run_async(ctx, shape, kind, declaration, plugin=plugin, **extra)
            results.append(result)
            if recorder is not None and _declared_plugin(pc, shape, declaration, plugin):
                recorder.record_simulation(shape, declaration.name, qual_receipt.simulation_verdict(result))
    return results


def _declared_plugin(pc, shape: "Shape", declaration, plugin) -> bool:
    """Whether a run 'plugin' asked for is the one 'declaration' claims: no other named, or its own by another spelling.

    Both resolved from the object's package, as 'partcad.simulation' resolves
    them: ':mujoco' and '//sim:mujoco' are one plugin there.
    """
    if not plugin:
        return True
    if not declaration.simulation:
        return False
    try:
        return pc.utils.resolve_resource_path(shape.project_name, plugin) == pc.utils.resolve_resource_path(
            shape.project_name, declaration.simulation
        )
    except Exception:  # pylint: disable=broad-except
        return False


# The analysis that is a run in a world rather than a solve ('partcad.cae.MULTIBODY').
_MULTIBODY = "multibody"

# The kinds of object that declare what they are supposed to do ('multibody:').
_SIMULATED = ("part", "assembly", "scene")


@_in_workshop
def qual_simulate(session: "Session", params):
    """Run the simulations a part, an assembly or a scene declares, and validate them.

    ``view``, ``viewport_origin`` and ``viewport_up`` take the pictures of every
    run from there rather than from where its scene is rendered from: what the
    IDE's Multibody tab sends when its viewpoint is moved. With ``inline``, each
    run says where its pictures were taken from (``viewport``).

    ``impl_params`` is ``--impl-param``: parameters of the engine for these runs
    alone, bare or as ``multibody.<name>``. A run given any is another question
    than the declaration asks, and is recorded in no receipt.

    Each run is recorded in the qualification receipt of its object's package
    (see 'partcad.qual.receipt'), as ``qual.run`` records its checks, and the
    answer says which receipts were written (``receipts``, as ``qual.run``'s).

    Every run's record is held open until the answer is made (see
    'partcad.records.holding'): its pictures and its recording are read back,
    for ``inline``, through the directory the run opened, never by its path. Their
    paths are in the answer and in the log all the same, for whoever looks on this
    machine: each record is left where it is said to be until the next run of the
    simulation.

    ``pictures`` false, with ``inline``, hands back neither the pictures nor the
    recording: the verdict alone, at once - for a client that has watched the
    run's video as it was drawn and asks for its pictures when it shows them
    (review D4: the Digital Thread's verdict after a watch drew both pictures
    and a second video of the same run, 46 seconds in silence).
    """
    records = getattr(getattr(session, "partcad", None), "records", None)
    with records.holding(told=True) if records is not None else _nothing_held():
        return _qual_simulate(session, params)


def _validation():
    """'partcad.validation', imported as it is asked for: the daemon reloads 'partcad' in place."""
    from partcad import validation

    return validation


def _nothing_held():
    import contextlib

    return contextlib.nullcontext()


def _qual_simulate(session: "Session", params):
    """The body of 'qual_simulate', with the records it opens held."""
    import asyncio

    from partcad.qual import receipt as qual_receipt

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    selected, object_name, recursive = _request(params)
    viewport = _viewport(params)
    try:
        # Of the one analysis there is here: a value said to be another's is refused.
        impl_params = impl_params_mod.for_analysis(params.get(impl_params_mod.REQUEST_KEY), _MULTIBODY, strict=True)
    except ValueError as e:
        raise JsonRpcError(INVALID_PARAMS, str(e)) from e
    package = ctx.resolve_package_path(selected)
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return None
    package = package_obj.name

    with pc.logging.Process("Simulate", package):
        if recursive:
            all_packages = ctx.get_all_packages(parent_name=package, exclude=_excluded(ctx, params))
            packages = [p["name"] for p in all_packages]
        else:
            packages = [package]

        # '-a' and '-S' only: what declares simulations is a part, an
        # assembly or a scene.
        kind = "scene" if params.get("scene") else ("assembly" if params.get("assembly") else None)
        if recursive and object_name:
            # Only the packages that have such an object, so that walking a
            # subtree for one name is the simulations of the objects that
            # answer to it rather than a failure per package that does not.
            targets = _targets(ctx, pc, packages, object_name, kind, _SIMULATED)
            if not targets:
                # A usage error, the way naming one object that does not exist
                # already is ('_simulate_async' raises the same for it): what
                # was asked for is not there, and nothing was run.
                raise JsonRpcError(USAGE_ERROR, _nowhere_message(object_name, package))
            packages = [target for target, _, _ in targets]

        recorder = qual_receipt.Recorder()
        asked: dict = {"impl_params": impl_params} if impl_params else {}

        async def simulate_async():
            results = await _simulate_async(
                ctx,
                pc,
                packages,
                object_name,
                kind,
                params.get("filter"),
                bool(params.get("fast_only")),
                # Another simulation plugin than the declarations name, for
                # every simulation this runs ('pc qual test --simulation --plugin').
                params.get("plugin") or None,
                viewport or None,
                recorder=None if impl_params else recorder,
                exact=bool(params.get("exact")),
                **asked,
            )
            # In the same loop, as 'qual.run' writes its receipt.
            return results, await qual_receipt.write_async(ctx, recorder)

        results, receipts = asyncio.run(simulate_async())

    # Asking for something in particular and matching nothing is a failure;
    # walking a tree that happens to declare no simulation is not. The two look
    # identical here - an empty result list - and only the request tells them
    # apart, so it is the request that is consulted. Without this, 'pc qual test --simulation -a'
    # on a name that does not exist reports success and exits 0.
    asked_for = [object_name, params.get("assembly"), params.get("scene"), params.get("filter")]
    named_one = any(value for value in asked_for)

    unmatched = False
    if not results:
        if named_one:
            unmatched = True
            pc.logging.error(
                "Nothing here declares a simulation ('multibody:') %s" % _simulation_asked(params, object_name)
            )
        else:
            pc.logging.info("Nothing declares a simulation ('multibody:') here")
    for result in results:
        pc.logging.info(_simulation_line(result))
        # Which of its criteria hold, where it states several or names one.
        for line in _validation().criteria_lines(getattr(result, "verdict", None)):
            pc.logging.info("\t%s" % line)
        if result.snapshots:
            # Where to look, for whoever ran this from a terminal: the run
            # directory is under PartCAD's state directory, not the package.
            pc.logging.info(
                "%s: %s: snapshots: %s"
                % (
                    result.object_name,
                    result.name,
                    ", ".join("%s %s" % (moment, path) for moment, path in result.snapshots.items()),
                )
            )
        if result.video:
            pc.logging.info("%s: %s: video: %s" % (result.object_name, result.name, result.video))
    failed = [result for result in results if result.failed]

    simulations = [result.to_dict() for result in results]
    try:
        pictures = pc.output.as_flag(params["pictures"], "pictures") if params.get("pictures") is not None else True
    except ValueError as e:
        raise JsonRpcError(INVALID_PARAMS, str(e)) from e
    if params.get("inline"):
        # Held to the request's budget, as every file a method hands out is.
        budget = _export_budget(ctx)
        for entry, result in zip(simulations, results):
            _inline_run(pc, ctx, result, entry, budget, pictures=pictures)

    return {
        "simulations": simulations,
        "total": len(results),
        "failed": len(failed),
        # What the CLI exits non-zero on, said once here rather than derived
        # from the list by every caller.
        "ok": not failed and not unmatched,
        "receipts": receipts,
    }


def _inline_run(pc, ctx: "Context", result, entry, budget, pictures=True) -> None:
    """Put a run's pictures and video into its entry, as bytes as well as paths, and where they were taken from.

    Which is what the IDE's Multibody tabs need -- a webview has no file system in
    reach, and the daemon that wrote them may not be on the machine showing them
    -- and what 'pc qual test --simulation --video' saves. 'pictures' false says
    only where they were taken from.
    """
    if pictures:
        record = getattr(result, "record", None)
        if _fed(pc, result):
            # A plugin that writes its poses draws nothing: PartCAD draws
            # what the tab opens on, as renders ('run_render.pictures_async').
            entry["images"], recording = _drawn_pictures(pc, ctx, result, budget)
            if recording is not None:
                entry["recording"] = recording
        else:
            entry["images"] = _inline_snapshots(pc, record, entry.get("snapshots") or {}, budget)
        if entry.get("video"):
            recording = _inline_file(pc, record, entry["video"], "video", budget)
            if recording is not None:
                entry["recording"] = recording
    # And where they were taken from, for the viewpoint beside them.
    snapshot = getattr(result, "snapshot", None) or {}
    entry["viewport"] = (
        {"viewport_origin": snapshot["viewport_origin"], "viewport_up": snapshot["viewport_up"]}
        if snapshot.get("viewport_origin") and snapshot.get("viewport_up")
        else None
    )


def _answering_said(method):
    """A render or export method that hands back, as its answer's 'warnings', what the types it ran said beside their files.

    Each as it is logged, led by whom it is of - the object, the analysis's
    scenario, the simulation - and each once ('pc_logging.collecting_said'):
    the IDE's Save dialog shows an answer's warnings, and only 'render.inline'
    gave any (review V3 of stage 9), while what the type of an analysis's or a
    simulation's picture said reached only the log - a client started
    '--quiet', as one with no logging of its own is, never sees that. A method
    that answers nothing else ('render.objects', whose files are written where
    it was told) answers only them, where there are any.
    """
    import functools

    from partcad_utils import logging as utils_logging

    @functools.wraps(method)
    def answering(session: "Session", params):
        with utils_logging.collecting_said() as said:
            answer = method(session, params)
        if not said:
            return answer
        if answer is None:
            return {"warnings": list(said)}
        if isinstance(answer, dict):
            already = [str(each) for each in answer.get("warnings") or []]
            return {**answer, "warnings": already + [each for each in said if each not in already]}
        return answer

    return answering


@_in_workshop
@_answering_said
def qual_sim_export(session: "Session", params):
    """Hand out what a simulation's run kept, of one type: ``pc qual sim export``.

    The subject is one simulation of a part, an assembly or a scene - every
    one the object declares under ``multibody:``, or those ``filter`` names the
    way ``pc qual test --simulation -f`` does (with ``exact``, the one of that
    name: what the IDE's Multibody tab saves) - run with its declared plugin or
    with ``plugin``, and ``impl_params`` as parameters of the plugin for this
    run. Each is run, or read back from the cache when nothing it depends on has
    changed, and the answer is every file of ``format`` it kept, under
    ``exports``: one entry per run, with the stem its files are written under
    and each file's name and bytes (see 'cae_export').

    Two types are every run's: ``yaml`` and ``json``, the state it started from
    or ended at - ``at``, ``before`` or ``after`` (the default) - written the way
    ``pc qual test --simulation --before|--after`` writes it, by the same code
    (``partcad_utils.simulation_state``): one file, which a client writes as
    ``<object>.<simulation>.<at>.<type>``.
    Every other type is one the plugin keeps, declared by its ``keeps:``: one it
    does not keep is refused as a ``USAGE_ERROR`` naming the ones it does, before
    anything is run (specification 8).

    An export judges nothing: a validation that did not hold is no failure of
    this, and writes no qualification receipt. A run that failed is said once,
    where it failed, and named under ``failed``: a run that did not happen is no
    finding, and a client exits non-zero over it, after writing what the others
    kept. So is a run that handed out nothing of what was asked for - none of
    the type kept after all, or no state of that moment reported - said once,
    with why. No path on this machine is taken or returned
    (specification 20).
    """
    import asyncio

    from partcad_utils import simulation_state

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    from partcad import simulation as pc_simulation

    fmt = params.get("format")
    refused = _export_type_problem(pc, fmt)
    if refused:
        raise JsonRpcError(USAGE_ERROR, refused)
    state = fmt in simulation_state.FORMATS
    at = params.get("at")
    if at is not None and not state:
        raise JsonRpcError(
            USAGE_ERROR, "'--at' says which state to write, and '%s' is no state: ask for -t yaml or json" % fmt
        )
    at = at or "after"
    if at not in simulation_state.MOMENTS:
        raise JsonRpcError(USAGE_ERROR, "A run has a state 'before' and 'after', not '%s'" % at)

    _, named, _ = _request(params)
    if not named:
        raise JsonRpcError(USAGE_ERROR, "Name the object whose simulation to export")
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    kind = "scene" if params.get("scene") else ("assembly" if params.get("assembly") else None)
    plugin = params.get("plugin") or None
    impl_params = _plugin_params(params)

    # The object, as '_simulate_async' finds it: what the package says it is.
    project = ctx.get_project(package)
    if project is None:
        raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % package)
    found = _kind_of(ctx, package, object_name, kind, _SIMULATED) or "part"
    shape = {"assembly": project.get_assembly, "scene": project.get_scene}.get(found, project.get_part)(object_name)
    if shape is None:
        raise JsonRpcError(USAGE_ERROR, "%s is not found" % _qualified(package, object_name))
    declarations = [
        declaration
        for declaration in pc_simulation.of_shape(shape)
        if _simulation_selected(declaration.name, params.get("filter"), bool(params.get("exact")))
    ]
    if not declarations:
        raise JsonRpcError(
            USAGE_ERROR,
            "%s declares no simulation ('multibody:')%s"
            % (_qualified(package, object_name), _simulations_named(params)),
        )
    # Before anything runs: what each plugin keeps (specification 8), and that
    # it declares every parameter '-I' gives it. A type it does not keep may be
    # one PartCAD writes itself from the poses it hands over - the trajectory -
    # declared under 'simulation: export:' ('partcad.record_render').
    from partcad import record_render

    written = {}
    for declaration in declarations:
        try:
            impl = pc_simulation.plugin_of(ctx, shape, declaration, plugin)
        except Exception as e:  # pylint: disable=broad-except
            raise JsonRpcError(USAGE_ERROR, "%s: %s" % (declaration.name, e))
        assert impl.project is not None
        who = "%s:%s" % (impl.project.name, impl.format_name)
        if impl_params:
            from partcad import implementation_parameters

            try:
                implementation_parameters.check(
                    implementation_parameters.declarations(impl.project, impl.format_name, pc.output.SIMULATE),
                    impl_params,
                    who,
                    error=ValueError,
                    listed_by="pc sim params",
                )
            except ValueError as e:
                raise JsonRpcError(USAGE_ERROR, str(e)) from e
        if not state:
            # Read as an analysis's implementation's is: the plugin's own package's word.
            declared = pc.records.declaration(impl.project, impl.format_name, pc.output.SIMULATE)
            kept = pc.records.kept_declared(declared)
            if fmt not in kept:
                problem = pc.records.keeps_problem(declared)
                refusal = pc.records.not_kept(fmt, kept, "'%s'" % who, problem)
                try:
                    export_impl = record_render.getopts(
                        ctx,
                        record_render.SIMULATE,
                        fmt,
                        shape,
                        declaration.config,
                        impl_project=impl.project,
                        impl_name=impl.format_name,
                        verb=record_render.EXPORT,
                    )
                except record_render.RenderError:
                    raise JsonRpcError(USAGE_ERROR, refusal) from None
                if pc_simulation.feed_of(impl) != "poses":
                    raise JsonRpcError(
                        USAGE_ERROR,
                        "'%s' is written by PartCAD from the poses a plugin hands over ('feed: poses'), and '%s' "
                        "hands over %s; nor does it keep one: %s"
                        % (
                            fmt,
                            who,
                            (
                                "a mesh ('feed: mesh'), which has no bodies to write"
                                if pc_simulation.feed_of(impl) == "mesh"
                                else "none"
                            ),
                            refusal,
                        ),
                    )
                written[declaration.name] = export_impl

    # Each run's directory is held in use until its files are read: 'pc system
    # prune' leaves it (see 'records.hold'). What an earlier run handed out is
    # closed if a later one ends the request ('_closed_if_refused').
    exports = []
    with pc.records.holding(), _closed_if_refused(exports):
        budget = _export_budget(ctx)
        failed = []
        if written:
            with pc.logging.Process("Export", package, object_name):
                for declaration in declarations:
                    if declaration.name not in written:
                        continue
                    # A safe point (see 'cancellation'): between one simulation and the next.
                    cancellation.check()
                    stem = pc.records.stem_of(object_name, "." + re.sub(r"[^A-Za-z0-9_.-]", "_", declaration.name))
                    _export_fed_run(
                        pc,
                        ctx,
                        shape,
                        # The kind the object was found as, as a picture of the
                        # run names it: the same scene, so the same run.
                        found,
                        declaration,
                        written[declaration.name],
                        stem,
                        plugin,
                        impl_params,
                        budget,
                        exports,
                        failed,
                    )
            if len(written) == len(declarations):
                for export in exports:
                    for item in export["files"]:
                        pc.logging.info(
                            "%s: %s.%s: %s" % (_qualified(package, object_name), export["stem"], fmt, item["name"])
                        )
                return {"object": _qualified(package, object_name), "format": fmt, "exports": exports, "failed": failed}
        with pc.logging.Process("Export", package, object_name):
            results = asyncio.run(
                _simulate_async(
                    ctx,
                    pc,
                    [package],
                    object_name,
                    kind,
                    params.get("filter"),
                    plugin=plugin,
                    impl_params=impl_params,
                    # An export judges nothing: whether the validation held is
                    # 'pc qual test --simulation''s to say, not an error of this.
                    report=False,
                )
            )

        for result in results:
            if result.name in written:
                # Written above, from its poses.
                continue
            stem = pc.records.stem_of(object_name, "." + re.sub(r"[^A-Za-z0-9_.-]", "_", result.name))
            where = "%s: the simulation '%s'" % (result.object_name, result.name)
            if result.error is not None:
                # Said here, once: the run was asked not to report
                # ('report=False' keeps the validation's verdict out of an
                # export), which says its failure only at DEBUG -- and a client
                # tells its user the log says why.
                pc.logging.error("%s failed: %s" % (where, result.error))
                failed.append(where)
                continue
            if state:
                moment = (result.result or {}).get(at)
                if moment is None:
                    # Nothing of what was asked for: a failure of the export,
                    # said once, here, with why.
                    pc.logging.error("%s has no '%s': its plugin reported none" % (where, at))
                    failed.append(where)
                    continue
                exports.append(
                    {
                        "stem": "%s.%s" % (stem, at),
                        "whole": False,
                        "files": [
                            {"name": "state.%s" % fmt, "content": simulation_state.text(moment, fmt).encode("utf-8")}
                        ],
                    }
                )
                continue
            if _record_gone(pc, result.record, where):
                failed.append(where)
                continue
            manifest = pc.records.read(result.record)
            kept, problems = pc.records.files_of(result.record, manifest, fmt)
            layout = pc.records.exported(stem, fmt, kept) if kept else None
            answer = _exported_run(pc, result.record, layout, where, budget) if layout else None
            # Asked again once everything is read (see 'cae_export').
            if _record_gone(pc, result.record, where):
                _close_handed([answer])
                failed.append(where)
                continue
            for problem in problems:
                pc.logging.warning("%s: not handed out: %s" % (where, problem))
            if answer is None:
                # Nothing of what was asked for: a failure of the export, said
                # once, here, with why.
                pc.logging.error(
                    "%s: %s"
                    % (where, pc.records.not_written(fmt, manifest["kept"], "'%s'" % result.plugin_name, problems))
                )
                failed.append(where)
                continue
            exports.append(answer)
        for export in exports:
            for item in export["files"]:
                pc.logging.info("%s: %s.%s: %s" % (_qualified(package, object_name), export["stem"], fmt, item["name"]))
        return {"object": _qualified(package, object_name), "format": fmt, "exports": exports, "failed": failed}


def _export_fed_run(
    pc,
    ctx: "Context",
    shape: "Shape",
    kind,
    declaration,
    impl: "Implementation",
    stem,
    plugin,
    impl_params,
    budget,
    exports,
    failed,
):
    """One run's export that PartCAD writes from the poses its plugin handed over - the trajectory - added to 'exports'.

    The run is made, or read back from the cache with its frames, as a picture
    of it is ('partcad.run_render'), and 'impl' - a type of '//builtin/render's
    'simulation: export:' - writes it out. A run that failed is named under
    'failed', said once; so is one that handed over no frame to write.
    """
    import asyncio

    from partcad import run_render

    where = "%s: the simulation '%s'" % (_qualified(shape.project_name, shape.name), declaration.name)
    directory = pc.records.make_staging("partcad-export-")
    try:
        out = _drawn_into(directory, "run.%s" % impl.extension(impl.format_name))
        try:
            result, done = asyncio.run(
                run_render.render_async(
                    ctx, shape, kind, declaration, impl, {}, out, plugin=plugin, impl_params=impl_params
                )
            )
        except Exception as e:  # pylint: disable=broad-except
            pc.logging.error("%s: the %s could not be written: %s" % (where, impl.format_name, e))
            failed.append(where)
            return
        if result.error is not None:
            pc.logging.error("%s failed: %s" % (where, result.error))
            failed.append(where)
            return
        if done is None or not pc.records.is_written_file(out):
            pc.logging.error("%s: its plugin handed over no frame to write the %s of" % (where, impl.format_name))
            failed.append(where)
            return
        exports.append(_render_answer(pc, stem, out, budget, where, done))
    finally:
        pc.records.remove_staging(directory)


def _plugin_params(params) -> dict:
    """One run's '--impl-param' for a simulation plugin, by name: unscoped, as a plugin's parameters are."""
    from partcad_utils import parameters as pc_parameters

    try:
        return pc_parameters.assignments(params.get(impl_params_mod.REQUEST_KEY))
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e


def _fed(pc, result) -> bool:
    """Whether a run was made by a plugin that writes its poses ('run_render.fed')."""
    from partcad import run_render

    return result.error is None and run_render.fed(result)


def _drawn_pictures(pc, ctx: "Context", result, budget):
    """'(images, recording)': what the tab opens on for a run that fed, drawn by PartCAD, as '_inline_file' answers each."""

    from partcad import run_render

    directory = pc.records.make_staging("partcad-show-")
    try:
        try:
            drawn = asyncio.run(run_render.pictures_async(ctx, result, directory))
        except Exception as e:  # pylint: disable=broad-except
            # The verdict stands without them, as it does without a file that
            # could not be read.
            pc.logging.warning("%s: %s: its pictures could not be drawn: %s" % (result.object_name, result.name, e))
            return {}, None
        images = {}
        recording = None
        for moment, path in drawn.items():
            what = "video" if moment == "video" else "'%s' picture" % moment
            found = _inline_drawn(pc, path, what, budget)
            if found is None:
                continue
            if moment == "video":
                recording = found
            else:
                images[moment] = found
        return images, recording
    finally:
        pc.records.remove_staging(directory)


def _inline_drawn(pc, path: str, what: str, budget=None):
    """A file PartCAD drew into a directory of its own, as '_inline_file' answers one; held to the budget.

    Handed out from its file ('_handed_out'): a run's recording is the largest
    thing a request is answered with, and the daemon holds none of it whole.
    """
    content = _handed_out(path)
    if content is None:
        pc.logging.warning("The %s is not handed out: it is not a regular file reached through no link" % what)
        return None
    size = len(content) if isinstance(content, bytes) else content.size
    if budget is not None and budget.used + size > budget.limit:
        if not isinstance(content, bytes):
            content.close()
        pc.logging.warning(
            "The %s is not handed out: it is %s, more than the %s left of what this request may hand out (%s)"
            % (what, _size_text(size), _size_text(budget.limit - budget.used), budget.whose)
        )
        return None
    if budget is not None:
        budget.used += size
    return {
        "filename": os.path.basename(path),
        "extension": os.path.splitext(path)[1].lstrip(".").lower(),
        "content": content,
    }


def _inline_snapshots(pc, record, snapshots: dict, budget=None) -> dict:
    """Each snapshot of a run, as the file's name, extension and bytes (see '_inline_file')."""
    images = {}
    for moment, path in snapshots.items():
        image = _inline_file(pc, record, path, "'%s' snapshot" % moment, budget)
        if image is not None:
            images[moment] = image
    return images


def _inline_file(pc, record, path: str, what: str, budget=None):
    """A file a run wrote, as its name, extension and bytes; None, and a warning, if it cannot be read.

    Read through 'record', the run's directory as the run opened it and as it is
    still held ('records.Opened'), never by 'path' - which is for whoever looks:
    a process the run left behind can have swapped the path for a link, and a
    link followed here would hand out a file of this machine's. A run whose
    record is not held any more has nothing read back.

    The bytes go as an attachment to a client that reads them, and as base64 to
    any other (see 'partcad_utils.framing'), which is what this always sent -
    from the descriptor opened here, read as the answer is written
    ('framing.FileAttachment'), not from a copy in this process's memory.
    """
    from partcad import simulation as pc_simulation
    from partcad_utils import framing

    if record is None or not record.still_there():
        # As an export says it: a run whose directory was swapped hands nothing out.
        pc.logging.warning(
            "Failed to read the %s back: the run's directory was replaced since the run opened it, and nothing of "
            "it is handed out: %s" % (what, path)
        )
        return None
    name = pc_simulation.record_name(record, path)
    handle = pc.records.open_kept(record, name) if name is not None else None
    if handle is None:
        # The verdict stands without it; only the file is missing.
        pc.logging.warning(
            "Failed to read the %s back: it is not a regular file of the run's record, reached through no link: %s"
            % (what, path)
        )
        return None
    size = pc.records.size_of(handle)
    if budget is not None and budget.used + size > budget.limit:
        handle.close()
        # The verdict stands without it, as it does without a file that
        # could not be read; what it would have taken is said.
        pc.logging.warning(
            "The %s is not handed out: it is %s, more than the %s left of what this request may hand out (%s): %s"
            % (what, _size_text(size), _size_text(budget.limit - budget.used), budget.whose, path)
        )
        return None
    content = framing.FileAttachment(handle, size)
    if budget is not None:
        budget.used += size
    return {
        "filename": os.path.basename(path),
        "extension": os.path.splitext(path)[1].lstrip(".").lower(),
        "content": content,
    }


def qual_simulations(session: "Session", params):
    """The simulations one part, assembly or scene declares, without running any.

    What the IDE's Multibody tab (Qualification) is enabled by and lists: a ``multibody:``
    section is configuration, so reading it costs what reading the object's
    configuration costs -- nothing is built and nothing is run -- which is what
    makes it cheap enough to ask on every show. ``kind`` says whether
    ``object`` is a part, an assembly or a scene, as ``-a`` and ``-S`` do for
    ``pc qual test --simulation``, and is looked up when it is not given: a stack of blocks is an
    arrangement, so it is a scene, and it declares what it is supposed to do
    like anything else.

    An object that declares none answers with an empty list rather than an
    error: "nothing to simulate here" is the ordinary case.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    path = _qualified(package, object_name)

    kind = _kind_of(ctx, package, object_name, _said_kind(params), _SIMULATED)
    if kind not in _SIMULATED:
        kind = "part"
    getter = {"part": ctx.get_part, "assembly": ctx.get_assembly, "scene": ctx.get_scene}[kind]
    shape = getter(path)
    if shape is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))

    from partcad import simulation as pc_simulation

    return {
        "object": path,
        "kind": kind,
        "simulations": [
            {
                "name": declaration.name,
                "desc": declaration.desc,
                "scene": declaration.scene,
                # Who runs it unasked: the engine it names, or the configured one.
                "simulation": _engine_unasked(pc_simulation, ctx, declaration),
                "validation": _validation().text_of(declaration.validation),
            }
            for declaration in pc_simulation.of_shape(shape)
        ],
    }


def _engine_unasked(pc_simulation, ctx: "Context", declaration):
    """The engine a scenario is run by when nobody says otherwise, or None: one that names none, with none configured."""
    try:
        return pc_simulation.engine_of(ctx, declaration)[0]
    except pc_simulation.SimulationConfigError:
        # Said when it is run: listing what is declared fails on nothing.
        return None


def _simulation_line(result) -> str:
    """One run, as the single line the log reports it with."""
    if result.error is not None:
        verdict = "ERROR: %s" % result.error
    elif result.passed is None:
        verdict = "ran (no 'validation' to check it against)"
    else:
        verdict = "PASSED" if result.passed else "FAILED"
    return "%s: %s: %s" % (result.object_name, result.name, verdict)


def daemon_reset(session: "Session", params):
    """Reset the daemon's internal state (cached repos, sandboxes, filesystem cache).

    This is the daemon-side counterpart of `pc system reset`, which only ever
    touches the machine the CLI runs on. The daemon owns its own internal state
    directory and the warm contexts that reference it, so the context registry
    is cleared too and later commands rebuild from clean state.

    Runs unconditionally: the caller has already decided, and a background
    daemon has nobody to ask for confirmation.
    TODO: restrict this with some form of access control. It wipes state on
    behalf of whoever can reach the socket, which is fine while the daemon is
    per-user and local, and is not once it is reachable over HTTP or remotely.
    """
    import shutil

    from partcad_utils import state_dir

    pc = session.ensure_partcad()
    user_config = pc.user_config
    repo_only = params.get("repo_only", False)
    sandbox_only = params.get("sandbox_only", False)
    cache_only = params.get("cache_only", False)

    with pc.logging.Process("Reset", "global"):
        if repo_only or not (cache_only or sandbox_only):
            for import_type in ("git", "tar"):
                cache_dir = os.path.join(user_config.internal_state_dir, import_type)
                if os.path.exists(cache_dir):
                    with pc.logging.Action("Repos", import_type):
                        # Emptied where it is not this user's to remove: a
                        # shared state directory is sticky.
                        state_dir.remove_or_empty(cache_dir)
                        pc.logging.info("Removed cached %s dependencies: '%s'" % (import_type, cache_dir))

        if sandbox_only or not (repo_only or cache_only):
            sandbox_dir = os.path.join(user_config.internal_state_dir, "sandbox")
            if os.path.exists(sandbox_dir):
                for subdir in os.listdir(sandbox_dir):
                    with pc.logging.Action("Sandbox", subdir):
                        shutil.rmtree(os.path.join(sandbox_dir, subdir))
                        pc.logging.info("Removed sandbox: '%s'" % subdir)

            # The packages those environments were built from, which only the
            # conda a standalone bundle carries keeps here -- a host conda has a
            # package cache of its own, elsewhere, and PartCAD does not empty
            # caches it did not fill. Not nested under the directory above: the
            # cache outlives the environments, and a machine that has the one
            # without the other is what a previous half-reset leaves behind.
            conda_dir = os.path.join(user_config.internal_state_dir, pc_conda.ROOT_PREFIX_SUBDIR)
            if os.path.exists(conda_dir):
                with pc.logging.Action("Sandbox", "conda"):
                    state_dir.remove_or_empty(conda_dir)
                    pc.logging.info("Removed the conda package cache: '%s'" % conda_dir)

        if cache_only or not (repo_only or sandbox_only):
            cache_dir = os.path.join(user_config.internal_state_dir, "cache")
            if os.path.exists(cache_dir):
                for subdir in os.listdir(cache_dir):
                    with pc.logging.Action("cache", subdir):
                        shutil.rmtree(os.path.join(cache_dir, subdir))
                        pc.logging.info("Removed cache: '%s'" % subdir)

    # The warm contexts now reference deleted directories; drop them.
    session.drop_contexts()
    return None


def daemon_status(session: "Session", params):
    """Report the daemon's version and internal storage usage.

    The daemon-side counterpart of `pc system status`, which reports the same
    for the machine the CLI runs on. The two coincide while the daemon is local;
    they will not once it can be remote, which is why both exist.
    """
    pc = session.ensure_partcad()
    root = pc.user_config.internal_state_dir

    with pc.logging.Process("Status", "global"):
        pc.logging.info("PartCAD version: %s" % pc.__version__)
        pc.logging.info("Internal data storage location: %s" % root)
        with pc.logging.Action("Status", "total"):
            pc.logging.info("Total internal data storage size: %.2fMB" % directory_size_mb(root))
        with pc.logging.Action("Status", "git"):
            pc.logging.info("Git cache size: %.2fMB" % directory_size_mb(os.path.join(root, "git")))
        with pc.logging.Action("Status", "tar"):
            pc.logging.info("Tar cache size: %.2fMB" % directory_size_mb(os.path.join(root, "tar")))
        with pc.logging.Action("Status", "sandbox"):
            pc.logging.info("Sandbox environments size: %.2fMB" % directory_size_mb(os.path.join(root, "sandbox")))
        with pc.logging.Action("Status", "conda"):
            pc.logging.info(
                "Conda package cache size: %.2fMB" % directory_size_mb(os.path.join(root, pc_conda.ROOT_PREFIX_SUBDIR))
            )
    return None


def daemon_status_config(session: "Session", params):
    """Report the daemon's own effective configuration.

    The daemon-side counterpart of `pc system status config`. The two differ on
    purpose: a daemon is warm and shared per workspace, so this is whatever its
    environment held when something first started it -- which is exactly why a
    caller's configuration travels with every `context.create` and is what the
    work is actually done under. This is the fallback that a client sending none
    gets, and the thing to read when a command behaved as though it had been
    invoked somewhere else.

    Secrets are taken out here, on the daemon, so that a value the client has no
    business holding never reaches the wire.
    """
    pc = session.ensure_partcad()
    with pc.logging.Process("StatusConfig", "global"):
        for line in config_report.report_lines(pc.user_config):
            pc.logging.info(line)
    return None


def daemon_status_env(session: "Session", params):
    """Report the `PC_*` environment variables the daemon runs with.

    The daemon-side counterpart of `pc system status env`, and the report that
    cannot be worked out from the client at all: the daemon inherited the
    environment of whatever started it -- a shell, an editor, a previous day's
    session -- and nothing on the client side has a copy of it.

    `os.environ` rather than anything the configuration remembers: the question
    is what this process was handed, including the variables PartCAD binds no
    option to and the ones it does not recognise at all.
    """
    pc = session.ensure_partcad()
    with pc.logging.Process("StatusEnv", "global"):
        reported = list(config_report.environment())
        if not reported:
            pc.logging.info("No %s* environment variables are set" % config_report.ENV_PREFIX)
        for name, value in reported:
            pc.logging.info("%s=%s" % (name, value))
    return None


_TELEMETRY_SETTING = threading.Lock()


def daemon_set_telemetry(session: "Session", params):
    """Set a telemetry setting in the daemon's own configuration.

    The daemon-side counterpart of `pc system set telemetry ...`. It writes the
    configuration the daemon reads, which is a different file from the client's
    whenever the two are not the same machine.
    """
    pc = session.ensure_partcad()
    import partcad.actions.config as pc_actions_config

    key = params["key"]  # "type" | "env" | "sentryDsn"
    value = params["value"]
    process_name = {"type": "SysSetTelType", "env": "SysSetTelEnv", "sentryDsn": "SysSetTelDsn"}.get(key, "SysSet")
    # Read, changed and written back: one at a time, since it is served beside
    # whatever else is.
    with _TELEMETRY_SETTING, pc.logging.Process(process_name, "global"):
        yaml, config = pc_actions_config.system_config_get()
        if "telemetry" not in config:
            config["telemetry"] = {}
        config["telemetry"][key] = value
        if key == "type":
            if value == "none":
                pc.logging.info("Telemetry collection disabled")
            elif value == "sentry":
                pc.logging.info("Telemetry collection enabled with Sentry")
        elif key == "env":
            pc.logging.info("Telemetry environment set to %s" % value)
        elif key == "sentryDsn":
            pc.logging.info("Sentry DSN set to %s" % value)
        pc_actions_config.system_config_set(yaml, config)
    return None


@_in_workshop
def inspect_object(session: "Session", params):
    """Inspect an object: show it in the CAD viewer, or return a verbal summary.

    ``section`` shows it cut by a box (see `partcad.shape_section`): what the
    Digital Thread's section sliders ask for, by asking for the object on screen
    to be shown again. The viewer is told what it was cut to with the show
    itself ('partcad_ide_client.protocol.KEY_SECTION'). An interface is ports and
    has no geometry to cut, so a section of one is refused.

    ``extra_details`` (a bool) is the 3D view's "Extra details" box: the object as
    it is, finely, rather than each part in it drawn as its visual; left out, it
    is what the box starts out as for the object's kind -- ticked for a part or a
    sketch. ``detail`` (``"low"`` or ``"high"``) is a level of detail that outranks
    the one the box chooses. See `partcad.cam_view.representation`, which decides
    both; the show says which way the box was (``KEY_EXTRA_DETAILS``).

    ``cam`` -- ``{"machine": <its kind, or absent for the part's own>,
    "settings": {<key>: <value, or null to take it out>}}`` -- shows instead what
    a part's machine makes with those settings tried in place of what the part
    states: the CAM tab's drawing (`partcad.cam_view.product_async`). Only of a
    part made by following a route; nothing is written. Answered with what the
    product came to, ``{"stats": ...}``, and a setting the machine does not take
    is refused with the sentence that says why. Every other show answers null.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    # One object: the viewer shows a shape, and a verbal summary describes one.
    _refuse_recursion(params)
    # Checked before anything is built: a misspelt tab costs a message, not a
    # tessellation.
    tab = _viewer_tab(params)
    scenario = _viewer_scenario(params, tab)
    section = _section(params)
    drawn = _drawn_as(params)
    cam = _cam_request(params)
    package = ctx.resolve_package_path(params.get("package"))
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return None
    package = package_obj.name

    with pc.logging.Process("inspect", package):
        object_name = params.get("object")
        if object_name is None:
            pc.logging.error("No object specified. Provide a part, assembly, sketch, interface, or scene to inspect.")
            return None
        # '-p <name>=<value>', written into the name the way '_request' does it.
        object_name = _assigned_name(params, object_name)

        # Resolve the object against the package '--package' selected, not
        # against the current one: 'get_current_project_path()' as the base drops
        # the flag for every object name without a '//package:' prefix of its
        # own. 'package' still holds the selected package here -- it was resolved
        # and checked above. A name that does carry a prefix still wins over the
        # flag, which is why the owning package is read back off 'package' below
        # rather than assumed to be the selected one.
        package, object_name = pc.utils.resolve_resource_path(package, object_name)
        path = _qualified(package, object_name)
        # Software is not shown: it is a file, not a shape.
        kind = _kind_of(ctx, package, object_name, _object_kind(params), _SHAPES) or "part"
        # Whether what is asked for is built out of other assemblies, and so
        # goes through the two-phase build below.
        assembled = kind in ("assembly", "scene")
        obj = _getter(ctx, kind)(path)

        if obj is None:
            pc.logging.error("Object %s is not found" % path)
            return None
        if section is not None and kind == "interface":
            raise JsonRpcError(USAGE_ERROR, "%s is an interface: it is ports, and there is nothing to cut" % path)
        if cam is not None:
            from partcad import cam_view

            if not cam_view.made_by_machine(obj):
                raise JsonRpcError(USAGE_ERROR, cam_view.settings(ctx, obj).get("refused") or "%s is not a part" % path)
        if params.get("verbal"):
            # The object's own package. 'obj' having been found means it is
            # loaded, so this never comes back None.
            summary = obj.get_summary(ctx.get_project(package))
            pc.logging.info("Summary: %s" % summary)
            return {"summary": summary}
        if cam is None and _nowhere_to_show(session):
            # The CAM tab's question is answered all the same: what a route comes to
            # is in the answer, and only its picture is not.
            return None
        if assembled:
            # After the verbal answer above, which is read off the declaration
            # and builds nothing: there is nothing to stage for a question the
            # daemon answers without instantiating anything.
            _stage_subassemblies(session, ctx, obj)
        # Which tab of the viewer to open on ('pc ide view --design-2d'), and
        # which of its scenarios to select ('--scenario'). Both ride on the show
        # itself -- see 'partcad_ide_client.protocol.KEY_TAB'. So does the
        # section, which is passed only when there is one: a show of the whole
        # object is the call it always was. So are how it is drawn and what of
        # it, each only when the request says.
        options = dict(drawn)
        if section is not None:
            options["section"] = section
        if cam is not None:
            options["cam"] = cam
        try:
            shown = obj.show(ctx, tab=tab, scenario=scenario, **options)
        except (pc.cam.CamConfigError, pc.cam.CamFailed) as e:
            # The CAM tab's answer: the settings tried, or the part, say why
            # there is nothing to draw.
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
        except pc.runtime.SandboxUnavailable as e:
            raise JsonRpcError(
                ANALYSIS_FAILED,
                pc.cam.dysfunction_report(path, "the configured implementation", e, remedy=pc.cam.NO_RUNTIME_REMEDY),
            ) from e
    return shown if cam is not None else None


def _drawn_as(params) -> dict:
    """How 'inspect.object' is asked to draw: '{extra_details, detail}', each only where the request says; refused when not one."""
    from partcad import shape_gltf

    drawn = {}
    extra_details = params.get("extra_details")
    if extra_details is not None:
        if not isinstance(extra_details, bool):
            raise JsonRpcError(USAGE_ERROR, "'extra_details' is true or false, not %r" % (extra_details,))
        drawn["extra_details"] = extra_details
    detail = params.get("detail")
    if detail is not None:
        try:
            drawn["detail"] = shape_gltf.detail_of(detail)
        except ValueError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
    return drawn


def _cam_request(params):
    """What of a part's machine 'inspect.object' is asked to draw, '{machine, settings}', or None; refused when not one."""
    cam = params.get("cam")
    if cam is None:
        return None
    if not isinstance(cam, dict):
        raise JsonRpcError(USAGE_ERROR, '\'cam\' is {"machine": ..., "settings": {...}}, not %r' % (cam,))
    machine = cam.get("machine")
    settings = cam.get("settings")
    if settings is None:
        settings = {}
    if machine is not None and not isinstance(machine, str):
        raise JsonRpcError(USAGE_ERROR, "'cam: machine' is the name of a machine, not %r" % (machine,))
    if not isinstance(settings, dict) or not all(isinstance(key, str) for key in settings):
        raise JsonRpcError(USAGE_ERROR, "'cam: settings' maps a setting to its value, not %r" % (settings,))
    for key, value in settings.items():
        if isinstance(value, bool) or (value is not None and not isinstance(value, (str, int, float))):
            raise JsonRpcError(USAGE_ERROR, "'cam: settings: %s' is a number or a string, not %r" % (key, value))
    request: dict[str, Any] = {"settings": dict(settings)}
    if machine:
        request["machine"] = machine
    return request


def _viewer_tab(params):
    """The viewer tab 'inspect.object' was asked to open on, or None; refused when it is not one."""
    tab = params.get("tab")
    if tab is None:
        return None
    from partcad_ide_client.protocol import viewer_tab_ids

    if tab not in viewer_tab_ids():
        raise JsonRpcError(USAGE_ERROR, "Not a Digital Thread tab: %r (one of %s)" % (tab, ", ".join(viewer_tab_ids())))
    return tab


def _viewer_scenario(params, tab):
    """The scenario 'inspect.object' was asked to select on 'tab', or None; refused on a tab that lists none."""
    scenario = params.get("scenario")
    if scenario is None:
        return None
    from partcad_ide_client.protocol import SCENARIO_TABS

    if tab not in SCENARIO_TABS:
        raise JsonRpcError(
            USAGE_ERROR,
            "A scenario is selected on a tab that lists them (one of %s), not on %s"
            % (", ".join(SCENARIO_TABS), "no tab" if tab is None else repr(tab)),
        )
    return str(scenario)


def version(session: "Session", params):
    """Return the PartCAD Python module version - and, asked with ``exporter``, which exporter this daemon is.

    ``exporter`` is what a client stamps a copy the daemon converted for it
    with (`pc ide open`, see 'partcad_utils.exporter_identity'): the daemon's own
    version and code, not the client's, which may be another release or
    another checkout. Worked out when asked, from the files the daemon runs, so
    a checkout edited under a warm daemon is a different exporter at once.
    """
    pc = session.ensure_partcad()
    answer = {"partcad": pc.__version__}
    if params and params.get("exporter"):
        from partcad_utils import exporter_identity

        answer["exporter"] = exporter_identity.identity(pc.__version__)
    return answer


def healthcheck(session: "Session", params):
    """Run host health checks, streaming their output as log events."""
    pc = session.ensure_partcad()
    pc.healthcheck.tests.run_healthchecks(
        filters=params.get("filters"),
        fix=params.get("fix", False),
        dry_run=params.get("dry_run", False),
    )
    return {}


def _url_to_path(url: str) -> str:
    """Resolve a context URL to a local filesystem path.

    Only ``file://`` (and a bare path, treated as file://) is supported today —
    always the case for the CLI and the VS Code extension.
    TODO: extend to https:// and git URLs (fetch/clone into the sandbox, then
    load the resulting local directory).
    """
    parsed = urlparse(url)
    if parsed.scheme == "file":
        # url2pathname turns "/C:/x" back into "C:\x" on Windows and "/home/x"
        # into "/home/x" on POSIX, undoing Path.as_uri()'s encoding on both.
        path = url2pathname(parsed.path)
        if parsed.netloc and parsed.netloc.lower() != "localhost":
            # A UNC authority ("file://host/share/..."); keep it.
            path = "//%s%s" % (parsed.netloc, path)
        return path
    # A bare path. A Windows path parses as a one-letter "scheme" ("C:\\pkg" ->
    # scheme 'c'), and no real URL scheme is a single character, so treat that as
    # a path too rather than rejecting it as an unsupported scheme.
    if parsed.scheme == "" or len(parsed.scheme) == 1:
        return url
    raise JsonRpcError(INVALID_CONFIG, "Unsupported context URL scheme: %s" % (parsed.scheme,))


def context_id_of(root: str) -> str:
    """The name a workspace's root is known by to the daemon and its clients."""
    return hashlib.sha256(root.encode("utf-8")).hexdigest()[:16]


def root_of_context(context_id: str) -> str:
    """The name of the root the context ``context_id`` is of: of one root there is one for each configuration."""
    return re.split("[:-]", context_id, maxsplit=1)[0]


def _kept_as(policy, root: str) -> str:
    """What the context of ``root`` is kept as: its name, and one of the workspace's own for a package inside one.

    A package inside a server's workspace can be a workspace of its own as well,
    whose people are others, and whose turn is another: the two are two contexts.
    """
    if policy is None or root == policy.root:
        return context_id_of(root)
    return context_id_of("%s\n%s" % (policy.root, root))


def context_root(session, params) -> str:
    """The root 'context.create' is asked for, which is what its context is known by ('context_id_of')."""
    return os.path.abspath(_context_path(session, params))


def _context_path(session, params) -> str:
    # Path.as_uri(), not "file://" + path: the latter is not a valid URL for a
    # Windows path ("file://C:\\x" parses the drive as the authority), which
    # would build the context on the wrong root and give it an id that never
    # matches the one a client computes for the same directory.
    policy = getattr(session, "policy", None)
    url = params.get("url") or Path(policy.root if policy is not None else os.getcwd()).resolve().as_uri()
    path = _url_to_path(url)
    if policy is not None:
        try:
            path = policy.confine_root(path)
        except OutsideWorkspace as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
    return path


def loaded_root(session, params) -> str:
    """The root 'package.load' is asked for: the directory of the package it names, as 'context_root' names it."""
    policy = getattr(session, "policy", None)
    path = params.get("path") or (policy.root if policy is not None else os.getcwd())
    if policy is not None:
        path = policy.confine_root(path)
    path = os.path.abspath(path)
    # It may name the file, which 'Context' takes as well.
    return os.path.dirname(path) if os.path.basename(path) == "partcad.yaml" or os.path.isfile(path) else path


def session_config():
    """The configuration the running request's connection brought, None where it has brought none."""
    request = serving.current()
    client = request.client if request is not None else None
    return client.config if client is not None else None


def _caller_user_config(pc, params, policy=None):
    """The configuration a context has to be built from, and its fingerprint.

    The daemon's own ``user_config`` is the wrong answer here. It was resolved
    from the environment that happened to start the daemon, and the daemon then
    stays warm for every later command, so it says nothing about how *this*
    command was invoked -- a ``pc --devel-index`` or ``PC_FORCE_UPDATE=1`` would
    be silently dropped the moment a daemon was already running. A client that
    knows its own configuration therefore sends a copy of it, and the context is
    built from that copy instead.

    The fingerprint is what the copy is compared against later. It is the sent
    data itself rather than a hash of it: the payload is small, comparing it is
    exact, and a hash would only add a way to be wrong.

    Said once is said for the whole of a connection: a client that loads a
    package and goes on asking about it -- the VS Code extension, the FreeCAD
    addon -- brings what `pc` resolved for its workspace with 'package.load'.
    One that never sends any has the daemon's own configuration.

    Behind a server the answer turns round (``policy``, see
    ``partcad_utils.server_policy``): the client is somebody on another machine,
    whose sandbox, caches and credentials say nothing about this one, so the
    configuration is the daemon's own with only what a client may set of the
    sent one over it. The fingerprint is the result, so that two clients who
    differ only in what is not taken share one warm context.
    """
    data = params.get("userConfig")
    if data is None:
        data = session_config()
    if data is None:
        return None, pc.user_config
    if policy is not None:
        data = policy.client_config(pc.user_config, data if isinstance(data, dict) else None)
        config = pc.UserConfig.from_dict(data)
        # Already the whole of it: PartCAD lays a context's overrides over the
        # process's one parameter at a time, which would put this server's
        # credentials back beside what the client said of the same plugin
        # ('partcad.config.parameter_overrides').
        config.complete_parameters()
        return data, config
    data = _own_state_dir(pc, data)
    return data, pc.UserConfig.from_dict(data)


def _own_state_dir(pc, data: dict) -> dict:
    """The caller's configuration, with this daemon's internal state directory in it.

    A daemon belongs to one state directory: its socket is under it, and so is
    every cache and sandbox it has warmed (`partcad_utils.workspace`). A client
    on this machine finds a daemon *through* its state directory, so the two
    are the same one. A different one is a client that reached a daemon some
    other way -- over HTTP, from another machine, where its paths mean nothing
    -- and this daemon's own is used, with a warning naming both, rather than
    caches being written into a directory this daemon was not started for.
    """
    own = pc.user_config.internal_state_dir
    theirs = data.get("internalStateDir")
    if theirs == own:
        return data
    if theirs:
        pc.logging.warning(
            "This PartCAD daemon keeps its state in %s, and this command was configured with %s; the daemon's own "
            "is used. A daemon on this machine is found through its state directory, so this one was reached "
            "some other way." % (own, theirs)
        )
    data = dict(data)
    data["internalStateDir"] = own
    return data


def _check_telemetry(pc, params) -> None:
    """Warn when the client asked for telemetry other than what this daemon reports with.

    Telemetry is set up once per process, when the daemon starts
    (`partcad_utils.telemetry`), so a later client's `--telemetry-type none`
    -- or a `PC_TELEMETRY_*` this daemon was not started with -- does not
    reach the work done for it. That cannot be fixed per request; what can be
    done is to say so, and how to get a daemon started with the client's
    settings: a client starting one hands its own on
    (`UserConfig.telemetry_launch_environment`).
    """
    theirs = params.get("telemetry")
    if not isinstance(theirs, dict):
        return
    from partcad_utils.user_config import telemetry_differences

    ours = pc.user_config.telemetry_config.summary()
    differences = telemetry_differences(ours, theirs)
    if not differences:
        return
    shown = []
    for key in differences:
        if key == "sentryDsn":
            shown.append("sentryDsn (differs)")
        else:
            shown.append("%s: %s, not %s" % (key, ours[key], theirs[key]))
    pc.logging.warning(
        "The PartCAD daemon serving this workspace was started with other telemetry settings than this command's "
        "(%s), and reports with its own: a daemon sets telemetry up once, when it starts. Run 'pc daemon stop' "
        "and then the command again, to have a daemon started with this command's settings." % "; ".join(shown)
    )


def context_create(session: "Session", params):
    """Create (or reuse) a PartCAD context for a repository URL; return its id.

    The daemon persists contexts indefinitely, one for each root and configuration
    somebody uses it with, so later commands reuse the warm context by passing the
    returned id back as ``context``. An unparseable ``partcad.yaml`` surfaces as
    the ``INVALID_CONFIG`` error, which the CLI renders as "Invalid configuration
    file".
    TODO: expire contexts (evict idle/old ones) so the registry does not grow
    without bound.
    """
    pc = session.ensure_partcad()
    policy = session.policy
    path = _context_path(session, params)
    fingerprint, user_config = _caller_user_config(pc, params, policy)
    if policy is None:
        # A server reports with its own telemetry, and there is no daemon for its
        # client to stop.
        _check_telemetry(pc, params)

    # A warm context resolved its package graph -- which dependencies, from
    # which revisions, through which proxy -- against the configuration it was
    # built with. Reusing it for a caller configured differently would answer
    # this command from the other caller's graph, so each configuration has one
    # of its own, under a name of its own: two sessions with two of them are each
    # answered from theirs, however their requests fall. Nothing on disk is
    # discarded: the git cache keys each revision separately.
    own_id = session.context_for(_kept_as(policy, os.path.abspath(path)), fingerprint)
    kept = session.contexts.get(own_id)

    # A context whose root package did not load is dropped as well, and for a
    # sharper reason than staleness: it is a failure, and the errors saying so
    # were logged while it was being built. Kept, it would answer every later
    # command in this daemon with the same empty result, silently and with a zero
    # exit status -- so one command reports "configuration file is not found" and
    # exits 1, and every command after it looks like it worked. That is how two
    # spellings of one request come to look like one of them is broken: whichever
    # was typed second is the one that "works". Kept, it also means a
    # ``partcad.yaml`` written after that first command is never read, so ``pc
    # init`` in a directory a command has already visited leaves a package the
    # daemon goes on denying until it is stopped.
    #
    # Nothing is paid for re-reading it: a root that did not load imported no
    # dependencies, so there is no package graph behind it to rebuild.
    if kept is not None and not _root_loaded(kept):
        kept = None

    if kept is None:
        session.drop_context(own_id)
        kept = _make_context(session, own_id, path, user_config, fingerprint)

    # What this connection's requests that name no context are about from now on,
    # and nobody else's.
    session.used_context(own_id)
    session.partcad_ctx = kept
    session.own_context_id = own_id
    return {"context": own_id}


def warm_up(session, params):
    """Load a workspace and build the sandboxes it asks for, before anybody asks for anything of it.

    What a server does with the workspaces its configuration names ('warmup'), on a
    connection of its own: no client has a method for it.
    """
    created = context_create(session, params)
    ctx = _ctx(session, created)
    if not _root_loaded(ctx):
        return {**created, "problems": ["its package could not be loaded"]}
    from partcad import sandbox_warmup

    with session.partcad.logging.Process("WarmUp", "this"):
        return {**created, "problems": asyncio.run(sandbox_warmup.warm_up_async(ctx))}


def ensure_loaded(session: "Session", params):
    """Load the workspace context once (idempotent), warming the daemon.

    The legacy single-context entry point (still used by the VS Code extension).
    New CLI commands use ``context.create`` + a ``context`` id instead.
    """
    session.ensure_partcad()
    if _own_context(session) is None:
        _loaded_context(session, params.get("path") or os.getcwd(), params)
    return {"loaded": session.partcad_ctx is not None}


def install(session: "Session", params):
    """Prepare the package the way 'npm install' prepares a Node.js one.

    Two halves. First the imported packages are downloaded, exactly as before.
    Then every sketch, part and assembly is asked for its cache key, which is
    what pulls in the rest: the key hashes the files an object is built from,
    so computing it downloads every 'fileFrom' URL, and getting there resolves
    each alias, enrich, compound and assembly link - loading the packages the
    objects really depend on, which are not always the ones 'partcad.yaml'
    names. Nothing is built; no CAD script runs.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    selected, _, recursive = _request(params)
    package = ctx.resolve_package_path(selected)
    package_obj = ctx.get_project(package)
    if not package_obj:
        # A package the caller named by hand and that does not exist: a usage
        # error, so the CLI exits non-zero instead of reporting a clean install.
        raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % package)
    package = package_obj.name

    # "this" (not the package name) is what this process has always been
    # labelled with, and what scripts watching for "DONE: Install: this:" match.
    with pc.logging.Process("Install", "this"):
        # What the pins name, and nothing newer: downloading a dependency is an
        # install, moving one is 'pc update'. This used to force a refresh of
        # every import, which made installing the same package on two days two
        # different installs.
        all_packages = ctx.get_all_packages()
        if ctx.stats_git_ops:
            session.emitter.info("Git operations: %s" % ctx.stats_git_ops)

        if recursive:
            # A '/' has to follow the prefix, or '//sub' would also select the
            # unrelated sibling '//subwidget'.
            prefix = package if package.endswith("/") else package + "/"
            packages = [p["name"] for p in all_packages if p["name"] == package or p["name"].startswith(prefix)]
        else:
            packages = [package]
        stats = pc.actions.package.install(ctx, packages)

    session.emitter.info(
        "Installed %d sketches, %d parts, %d assemblies and %d software objects"
        % (stats["sketch"], stats["part"], stats["assembly"], stats["software"])
    )
    if stats["failed"]:
        session.emitter.error("Failed to install %d objects" % stats["failed"])
    if stats["failed_packages"]:
        session.emitter.error("Failed to install %d packages" % stats["failed_packages"])
    return stats


def update(session: "Session", params):
    """Move every tracked dependency's 'revision:' to its branch, then fetch every import again.

    See 'partcad.actions.package.update'. The refresh it makes is scoped to this
    call on the context itself ('Context.refresh_imports'), never left in the
    user configuration a warm daemon shares with every other context it keeps.

    The method of a 'pc update' that predates 'ops.deps.update', so it goes on
    doing what that client asked for: every import of the tree, recursively. A
    client of today asks 'ops.deps.update', where that is '--recursive'.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    with pc.logging.Process("Update", "this"):
        try:
            stats = pc.actions.package.update(ctx, recursive=True)
        except (yaml.parser.ParserError, yaml.scanner.ScannerError) as e:
            # The files are read again after the pins are written, so a file
            # that does not parse is reported here as 'context.create' would.
            raise JsonRpcError(INVALID_CONFIG, "Invalid configuration file", data={"detail": str(e)}) from e
        finally:
            # See 'ops.deps_update'.
            session.drop_contexts_beside(ctx)
    if ctx.stats_git_ops:
        session.emitter.info("Git operations: %s" % ctx.stats_git_ops)
    if stats["pinned"] or stats["current"]:
        session.emitter.info(
            "Pinned %d tracked dependencies to the tip of their branch, %d were there already"
            % (stats["pinned"], stats["current"])
        )
    if stats["failed"]:
        session.emitter.error("Failed to update %d tracked dependencies" % stats["failed"])
    session.emitter.info("Successfully updated %d packages" % stats["count"])
    return stats


# ---- lifecycle -------------------------------------------------------------


def activate(session: "Session", params):
    """Load PartCAD, verify version, run health checks, and signal readiness.

    Loading it again is everybody's (see 'rpc.turns'): every warm context stands
    on the modules it replaces. So on a server, which runs a release and serves
    people who did not ask for it, it reloads nothing.
    """
    try:
        if session.policy is None:
            session.load_partcad()
        else:
            session.ensure_partcad()
        if session.partcad.__version__ not in SpecifierSet(">=0.10.175"):
            session.emitter.error("Failed to activate PartCAD: PartCAD Python module is not up-to-date.")
            session.emitter.signal(events.ACTIVATE_FAILED)
            return None
        session.partcad.healthcheck.tests.run_healthchecks()
        session.emitter.signal(events.LOADED)
    except Exception as e:  # pylint: disable=broad-except
        # The traceback, not just the message. Activation covers importing (or
        # reloading) the whole of `partcad`, checking its version and running
        # every health check, so `str(e)` on its own can name neither the file
        # nor the operation: a reload failure reported exactly "'module' object
        # is not callable", which says nothing about where, and the client shows
        # this text as the only account of why the window is dead.
        #
        # Emitted rather than logged through `partcad.logging`: what failed may
        # be the import of `partcad` itself, in which case there is no logger.
        session.emitter.error(
            "Failed to activate PartCAD: %s.\nFollow instructions in the PartCAD's Explorer view.\n%s"
            % (e, traceback.format_exc())
        )
        session.emitter.signal(events.ACTIVATE_FAILED)
    return None


def init(session: "Session", params):
    """Create a new package and load it."""
    if session.partcad is None:
        session.emitter.signal(events.PACKAGE_LOAD_FAILED)
        session.emitter.error("Create a package while PartCAD is not loaded")
        return None
    try:
        path = params.get("path") or os.getcwd()
        if os.path.isdir(path):
            path = os.path.join(path, "partcad.yaml")
        if session.partcad.create_package(path):
            # The same "Render" command `pc init` adds, for the same reason: the
            # IDE shows it in "Run and Debug" as soon as the package exists.
            session.partcad.add_render_configuration(os.path.dirname(os.path.abspath(path)))
            ctx = _loaded_context(session, path, params)
            session.emitter.emit(
                events.PACKAGE_LOADED,
                {"configPath": _root_config_path(ctx), "root": ctx.name},
            )
            _load_package_contents(session, ctx.name)
        else:
            session.emitter.signal(events.PACKAGE_LOAD_FAILED)
            session.emitter.error("Failed to create package")
    except session.partcad.exception.NeedsUpdateException:
        session.emitter.signal(events.NEEDS_UPDATE)
    except Exception as e:  # pylint: disable=broad-except
        session.emitter.signal(events.PACKAGE_LOAD_FAILED)
        session.emitter.error("Failed to create package: %s" % e)
    return None


def package_load(session: "Session", params):
    """Load an existing package."""
    if session.partcad is None:
        session.emitter.signal(events.PACKAGE_LOAD_FAILED)
        session.emitter.error("Load a package while PartCAD is not loaded")
        return None
    try:
        ctx = _loaded_context(session, params.get("path") or os.getcwd(), params)
        # As 'list_all' lists it: it may be one made before, for this window or
        # for another, and a file edited since is read again.
        _ctx(session, {"package": ctx.name})
        session.emitter.emit(
            events.PACKAGE_LOADED,
            {"configPath": _root_config_path(ctx), "root": ctx.name},
        )
        _load_package_contents(session, ctx.name)
    except session.partcad.exception.NeedsUpdateException:
        session.emitter.signal(events.NEEDS_UPDATE)
    except Exception as e:  # pylint: disable=broad-except
        # Reported unconditionally: the guard this replaces suppressed the
        # message in exactly the cases that need it.
        session.emitter.signal(events.PACKAGE_LOAD_FAILED)
        session.emitter.error("Failed to load package: %s" % e)
    return None


def package_refresh(session: "Session", params):
    """Load every package not loaded yet, and report the contents again."""
    if session.partcad is None:
        session.emitter.error("Refreshing packages while PartCAD is not loaded")
        return None
    try:
        session.emitter.info("Beginning to refresh the packages...")
        with session.partcad.logging.Process("Refresh", "this"):
            # Loads what is not loaded yet, at what the pins name. It used to
            # force a refresh of every import as well, which is 'pc update' --
            # and that moves a dependency by editing 'partcad.yaml', which is
            # not what a button that says "Reload the package" should do.
            cast(Any, _own_context(session)).get_all_packages()
        _load_package_contents(session)
        session.emitter.info("Completed refreshing the packages")
    except session.partcad.exception.NeedsUpdateException:
        session.emitter.signal(events.NEEDS_UPDATE)
    except Exception as e:  # pylint: disable=broad-except
        session.emitter.error("Failed to refresh the package: %s" % e)
    return None


def list_all(session: "Session", params):
    """Load and report the contents (packages/sketches/interfaces/parts/assemblies/scenes/software)."""
    if session.partcad is None:
        session.emitter.error("Loading the package content while PartCAD is not loaded")
        return None
    name = params.get("name", "//")
    try:
        # Through '_ctx', as every operation on a context goes: a
        # 'partcad.yaml' edited since it was read is read again before it is
        # listed. The editor lists a package to find out what it declares now
        # -- whether an object may still be converted, before converting it --
        # and the conversion that follows does go through '_ctx'.
        #
        # As 'package': here 'name' is the package listed, where to the
        # editor's other methods it is an object, and a package name, having
        # no ':', names no package to '_config_check_targets'. The current
        # package was checked in its place, and a package below it that it
        # does not declare was listed from the file as it was first read.
        ctx = _ctx(session, {**params, "package": name})
        _load_package_contents(session, name, ctx)
    except session.partcad.exception.NeedsUpdateException:
        session.emitter.signal(events.NEEDS_UPDATE)
    except JsonRpcError as e:
        # A configuration that no longer parses, as '_ctx' reports it: with
        # where, which is what the user has to go and fix.
        detail = e.data.get("detail") if isinstance(e.data, dict) else None
        session.emitter.error(
            "Failed to load package contents: %s" % ("%s: %s" % (e.message, detail) if detail else e.message)
        )
    except Exception as e:  # pylint: disable=broad-except
        session.emitter.error("Failed to load package contents: %s" % e)
    return None


# The object kinds `pc list <kind>` renders identically (name + description
# table, optional package column when recursive). One operation serves them all;
# the CLI passes the kind. Output is emitted verbatim through PartCAD's logger so
# it renders exactly as the old in-process command did.
#
# The key is the name of the package attribute holding the objects, which is why
# 'software' looks singular here: the section is called that in both numbers.
_LIST_LABELS = {
    "colors": "PartCAD colors",
    "materials": "PartCAD materials",
    "finishes": "PartCAD finishes",
    "parts": "PartCAD parts",
    "sketches": "PartCAD sketches",
    "assemblies": "PartCAD assemblies",
    "scenes": "PartCAD scenes",
    "interfaces": "PartCAD interfaces",
    "software": "PartCAD software",
}

# The kind each section holds one of, for the accessors that are keyed by kind.
_LIST_KINDS = {
    "colors": "color",
    "materials": "material",
    "finishes": "finish",
    "parts": "part",
    "sketches": "sketch",
    "assemblies": "assembly",
    "scenes": "scene",
    "interfaces": "interface",
    "software": "software",
}

# The one section a listing still reads the objects of.
#
# An interface's description is a property of the *instance* rather than of the
# declaration: '//pub/std/metric/m' declares one interface whose description
# reads "Abstract %size%mm circular interface", and each parametrized instance
# of it substitutes its own size. There is nothing to substitute before the
# instance exists, so a listing of interfaces reads what the package has made.
# It costs nothing to: interfaces are created when the package loads, unlike
# the kinds that are shapes (see 'Project.LAZY_OBJECT_KINDS').
_LIST_FROM_OBJECTS = ("interfaces",)

# The kinds whose recursive listing walks every package rather than only the
# ones with geometry in them. A package of firmware images has nothing to render
# and would be filtered out of the walk exactly as a package of interfaces is
# (see 'Context.get_packages', and the TODO there about the two).
_LIST_EVERY_PACKAGE = ("interfaces", "software", "colors", "materials", "finishes")

# The three kinds of CMF declaration (see 'partcad.cmf'), listed alike: name,
# what it is drawn in, whether it is a claim that it can be had, and what it is.
_LIST_CMF = ("colors", "materials", "finishes")

# The same three, as the package contents the explorer is sent list them: each
# section under its own name, holding declarations of its kind.
_CMF_SECTIONS = tuple((section, _LIST_KINDS[section]) for section in _LIST_CMF)


def list_objects(session: "Session", params):
    """List a package's parts, sketches, assemblies, interfaces, materials or software."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    kind = params.get("kind", "parts")
    selected, _, recursive = _request(params)
    fast_only = bool(params.get("fast_only"))

    package = ctx.resolve_package_path(selected)
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return None
    package = package_obj.name  # '//' may resolve to a differently-named package
    excluded = _excluded(ctx, params)

    with pc.logging.Process("List" + kind.capitalize(), package):
        count = 0
        if recursive:
            # `list interfaces` and `list software` walk every package; the
            # others only those with content.
            has_stuff = kind not in _LIST_EVERY_PACKAGE
            packages = [
                p["name"] for p in ctx.get_all_packages(parent_name=package, has_stuff=has_stuff, exclude=excluded)
            ]
        else:
            packages = [package]

        # One round trip for the tree rather than one per package. A local
        # package has nothing to fetch and pays nothing; a plugin-backed one
        # would otherwise be asked for its enumeration as the walk below
        # reaches it, in turn, each wait end to end.
        ctx.prefetch_object_configs(package, [_LIST_KINDS[kind]], excluded)

        output = _LIST_LABELS.get(kind, "PartCAD objects") + ":\n"
        for project_name in packages:
            project = ctx.projects[project_name]
            if kind in _LIST_CMF:
                rows = _cmf_rows(ctx, project, _LIST_KINDS[kind])
            elif kind in _LIST_FROM_OBJECTS:
                # A snapshot, not the live dictionary: reading an object can
                # resolve another one into the package - an interface declared
                # as an alias takes its description from the interface it names
                # - and that registers it, which is a dictionary changing size
                # while it is being walked.
                rows = {name: obj.desc for name, obj in list(getattr(project, kind).items())}
            else:
                # From what the package declares, so that listing it does not
                # build it: a recursive listing of a catalog used to run a
                # factory per row (see 'Project.object_descriptions'). The parts
                # its objects make of their own files are its parts too, and
                # those are read off the files, once ('partcad.implicit_parts');
                # under '--fast-only', not off the file of an object it leaves
                # out.
                include = functools.partial(_not_left_out, pc.fast_only, project) if fast_only else None
                rows = project.object_descriptions(_LIST_KINDS[kind], include=include)
            if fast_only:
                # What a '--fast-only' run over the same tree would reach, read
                # from the same declarations and building nothing either.
                rows = {
                    name: desc
                    for name, desc in rows.items()
                    if not pc.fast_only.leaves_out_declared(project, _LIST_KINDS[kind], name, quiet=True)
                }
            for name, desc in sorted(rows.items()):
                line = "\t"
                if recursive:
                    line += "%s" % project_name + " " + " " * (35 - len(project_name))
                line += "%s" % name + " " + " " * (35 - len(name))
                desc = desc if desc is not None else ""
                desc = desc.replace("\n", "\n" + " " * (84 if recursive else 44))
                line += "%s" % desc
                output += line + "\n"
                count += 1

        if count > 0:
            output += "Total: %d\n" % count
        else:
            output += "\t<none>\n"
        pc.logging.info(output)
    return None


def _not_left_out(fast_only, project: "Project", kind: str, name: str) -> bool:
    """Whether a '--fast-only' run would reach the object 'name' of 'kind': it declares no 'timeout:'."""
    return not fast_only.leaves_out_declared(project, kind, name, quiet=True)


def _cmf_rows(ctx: "Context", project: "Project", kind: str) -> dict:
    """{name: description} of a package's CMF declarations, the description led by what they look like.

    'display' and 'manufacturable' first, the way every view shows a CMF
    declaration (docs/design/cmf.md, "One presentation"): a colour that is only
    a picture says so before anything else.
    """
    from partcad import cmf
    from partcad_utils.utils import escape_name

    rows = {}
    for name in project.object_names(kind):
        # The key as written; asked for as a reference, which spells a reserved
        # character escaped.
        declaration = project.get_cmf(kind, escape_name(name), quiet=True)
        if declaration is None:
            rows[name] = "<broken>"
            continue
        alias = ""
        desc = declaration.desc
        if declaration.is_alias and declaration.source is None:
            rows[name] = "<broken> (an alias naming nothing)"
            continue
        if declaration.is_alias:
            # Shown as what it names, with that declaration's look, so that a
            # display-only colour is marked so under every name it has.
            alias = " (alias of %s)" % declaration.source
            declaration = cmf.lookup(ctx, kind, declaration.source, declaration.project_name, quiet=True)
            if declaration is None:
                rows[name] = "<broken>%s" % alias
                continue
            # The alias's own description where it gives one, else what it names.
            desc = desc or declaration.desc
        # Parametric is a declaration listed without values: an instance of
        # one ('rgba;color=C91A09FF', which an alias may name) has a look.
        if declaration.config.get("parameters") and not declaration.parameter_values:
            look = "parametric"
        elif kind == "finish":
            look = declaration.cmf_info().get("Display", "-")
        else:
            rgba = cmf.display(ctx, declaration)
            look = cmf.css_color.to_hex(rgba) if rgba is not None else "-"
            texture = cmf.texture_of(ctx, declaration)
            if texture is not None:
                # Drawn with an image, and as that colour where only a colour can be.
                look += " (image %s)" % texture.name
            # And lit as it is: what it lets through, gives off and bends light by.
            words = cmf.look_words(cmf.look_of(ctx, declaration))
            if words:
                look += " (%s)" % ", ".join(words)
        made = "" if declaration.manufacturable else " (display only)"
        rows[name] = "%-11s%s%s%s" % (look, " " + desc if desc else "", made, alias)
    return rows


def cmf_info(session: "Session", params):
    """The colour, material and finish of an object, or what a colour, a material or a finish is.

    What the IDE's CMF tab is drawn from (docs/design/cmf.md, section 9). For
    a part, an assembly or a scene: ``items``, a row per item the ``cmf`` check
    judges -- the part itself, or every part an assembly holds and every
    sub-assembly it holds that is bought whole -- each with its CMF as ``pc
    info`` says it and what keeps it from being specified, the incomplete ones
    first; and for an assembly ``own``, the CMF it sets itself (see
    ``partcad.cmf.report_async``). What a part's source states is only known
    once the part is built, so it is: by the time anybody opens the tab, the
    3D view beside it has built all of it.

    For a declaration -- ``kind`` ``color``, ``material`` or ``finish``, which
    the IDE knows from the explorer row it opened, and which a name alone
    cannot say, since a declaration's name is no object's -- ``declaration``:
    what it is called, what it is drawn in, whether it is a claim or only a
    picture, and what other systems call it (see
    ``partcad.cmf.declaration_data``). Nothing is built for one.
    """
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    from partcad import cmf

    said = _said_kind(params)
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, name = resolved
    path = _qualified(package, name)

    if said in cmf.KINDS:
        from partcad_utils.utils import escape_name

        project: Optional["Project"] = ctx.get_project(package)
        if project is not None and name in project.object_names(said):
            # Asked for as the explorer lists it, by its key as written: a ';'
            # in a key is part of the name, not where its parameters start. A
            # reference that names parameters ('rgba;color=...') is no key.
            name = escape_name(name)
        declaration = project.get_cmf(said, name, quiet=True) if project is not None else None
        if declaration is None:
            failure = project.cmf_failure(said, name) if project is not None else None
            if failure is not None:
                raise JsonRpcError(USAGE_ERROR, "The %s %s cannot be made: %s" % (said, path, failure))
            raise JsonRpcError(USAGE_ERROR, "The %s %s is not found" % (said, path))
        return {"object": path, "kind": said, "declaration": cmf.declaration_data(ctx, declaration)}

    getters = {"part": ctx.get_part, "assembly": ctx.get_assembly, "scene": ctx.get_scene}
    refusal = (
        "Only parts, assemblies and scenes are made in a colour, a material and a finish, and only colours, "
        "materials and finishes are what they are made in; '%s' is none of them"
    )
    kind = _resolve_kind(ctx, params, package, name, getters, refusal)
    obj = getters[kind](path)
    if obj is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))
    with pc.logging.Process("CMF", package, name):
        report = asyncio.run(cmf.report_async(ctx, obj))
    return {"object": path, "kind": kind, **report}


def _cmf_item(project: "Project", kind: str, name: str) -> dict:
    """One colour, material or finish of a package, as the explorer lists it (see '_cmf_items'). Raises when it cannot be read."""
    from partcad import cmf
    from partcad_utils.utils import escape_name

    config = project.object_config(kind, name)
    if cmf.is_enrich(config) and _enriches_elsewhere(project, kind, config):
        # Made from another package's declaration, which making it
        # would load: described by what it says itself, as an alias is.
        row = {"name": name, "type": "enrich", "desc": config.get("desc") or "enrich of %s" % config["source"]}
        if isinstance(config.get("display"), str) and "%" not in config["display"]:
            row["display"] = config["display"]
        row["manufacturable"] = config.get("manufacturable", True) is not False
        return row
    # Asked for by reference, which spells a reserved character escaped.
    declaration = project.get_cmf(kind, escape_name(name), quiet=True)
    if declaration is None:
        raise Exception(project.cmf_failure(kind, escape_name(name)) or "the declaration cannot be read")
    row = {
        "name": name,
        "type": "alias" if declaration.is_alias else "enrich" if declaration.is_enrich else kind,
    }
    desc = declaration.desc or ("alias of %s" % declaration.source if declaration.is_alias else None)
    if desc:
        row["desc"] = desc
    if declaration.display_words() is not None:
        row["display"] = declaration.display_words()
    row["manufacturable"] = declaration.manufacturable
    return row


def _cmf_items(session: "Session", project: "Project", kind: str) -> list:
    """A package's colours, materials or finishes, as the explorer lists them.

    What the declaration says of itself and nothing it would have to look up
    elsewhere: an alias's target, or a display naming another package's colour,
    is in a package that may not have loaded yet, and listing a package must
    not load its neighbours. The CMF tab says the rest, once one is opened.
    """
    described = []
    for name in project.object_names(kind):
        try:
            described.append(_cmf_item(project, kind, name))
        except Exception as e:  # pylint: disable=broad-except
            session.emitter.warning("Skipping the %s '%s:%s': %s" % (kind, project.name, name, e))
    return described


def _enriches_elsewhere(project: "Project", kind: str, config) -> bool:
    """Whether making an enrich declaration reaches a package other than its own.

    Its source may be another of the package's own enriches or aliases, made
    from another package's declaration in turn, so the chain is followed for
    as long as it stays in the package - by what the declarations say, making
    nothing. A name one of them lists under 'aliases:' is that one. A source
    an expression gives ('%target%') is only known once the declaration's
    parameters render it, which is making it: it may name any package, so it
    is taken to name another.
    """
    from partcad import cmf, expr
    from partcad_utils.utils import parse_parameterized_name

    seen = set()
    while isinstance(config, dict) and config.get("type") in ("enrich", "alias"):
        source = config.get("source")
        if not isinstance(source, str) or not source.strip():
            return False
        # A reserved character's escape ('%3B') is no expression.
        if expr.has_expression(cmf._masked(source, True)):
            return True
        try:
            package, name = cmf._split(source.strip(), project.name)
        except Exception:  # pylint: disable=broad-except
            return False
        if package != project.name:
            return True
        name, _values = parse_parameterized_name(name)
        if name in seen:
            return False
        seen.add(name)
        config = project.object_config(kind, name)
        if config is None:
            owner = project._cmf_alias_owner(kind, name)
            if owner is not None and owner not in seen:
                seen.add(owner)
                config = project.object_config(kind, owner)
    return False


def list_packages(session: "Session", params):
    """List the packages below a package: its sub-packages, or with recursion all with something in them.

    Without recursion it is the package's own sub-packages - the folders and
    dependencies directly below it, every one, so that a package holding nothing
    but more packages is a step on the way down rather than a dead end. With it,
    it is every package below that has something to look at (a sketch, a part,
    an assembly or a scene, listed or found by its own search). With "all" it is
    the complete subtree, the package itself and every package below it whether
    or not it holds anything, by name; "all" implies recursion.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    selected, _, recursive = _request(params)
    complete = bool(params.get("all"))
    recursive = recursive or complete
    package = ctx.resolve_package_path(selected)
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return None
    package = package_obj.name

    with pc.logging.Process("ListPackages", package):
        pkg_count = 0
        if recursive:
            packages = [
                p["name"]
                for p in ctx.get_all_packages(
                    parent_name=package, has_stuff=not complete, exclude=_excluded(ctx, params)
                )
            ]
            if complete:
                # A tree, read top down: a package before the ones below it.
                packages.sort()
        else:
            packages = _sub_packages(ctx, package_obj, _excluded(ctx, params))

        output = "PartCAD packages:\n"
        for project_name in packages:
            project = ctx.projects[project_name]
            # A package served by a repository plugin says what it is in its
            # metadata, which a package reached by name has not asked for yet.
            if hasattr(project, "load_metadata"):
                project.load_metadata()
            line = "\t%s" % project_name
            padding_size = 60 - len(project_name)
            if padding_size < 4:
                padding_size = 4
            line += " " * padding_size
            desc = project.desc if project.desc is not None else ""
            if hasattr(project, "url"):
                desc += "\n%s" % project.url
            desc = desc.replace("\n", "\n" + " " * 68)
            line += "%s" % desc
            output += line + "\n"
            pkg_count += 1

        if pkg_count < 1:
            output += "\t<none>\n"
        pc.logging.info(output)
    return None


def _sub_packages(ctx: "Context", package_obj, exclude=()) -> list:
    """The names of the packages directly below a package - its folders and its dependencies - loaded.

    Only what is directly below is loaded, so listing the top of a large tree
    (the public index) costs its first level and no more.
    """
    from partcad.context import is_excluded

    names = []
    for child in package_obj.get_child_project_names() or []:
        if exclude and is_excluded(child, exclude):
            continue
        project = ctx.get_project(child)
        # A folder may also be declared as a dependency, which names it twice.
        if project is not None and not getattr(project, "skipped", False) and project.name not in names:
            names.append(project.name)
    return names


def list_providers(session: "Session", params):
    """List available providers."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    selected, _, recursive = _request(params)
    package = ctx.resolve_package_path(selected)
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return None
    package = package_obj.name

    with pc.logging.Process("ListProviders", package):
        provider_kinds = 0
        if recursive:
            projects = sorted(
                p["name"]
                for p in ctx.get_all_packages(package if package != "." else None, exclude=_excluded(ctx, params))
            )
        else:
            projects = [package]

        output = "PartCAD providers:\n"
        for project_name in projects:
            if not recursive and package != project_name:
                continue
            if (
                recursive
                and package != "//"
                and project_name != package
                and not project_name.startswith("%s/" % package)
            ):
                continue
            project = ctx.projects[project_name]
            for provider_name, provider in project.providers.items():
                line = "\t"
                if recursive:
                    line += "%s" % project_name + " " + " " * (35 - len(project_name))
                line += "%s" % provider_name + " " + " " * (35 - len(provider_name))
                desc = provider.desc if provider.desc is not None else ""
                desc = desc.replace("\n", "\n" + " " * (80 if recursive else 44))
                line += "%s" % desc
                output += line + "\n"
                provider_kinds += 1

        if provider_kinds > 0:
            output += "Total: %d\n" % provider_kinds
        else:
            output += "\t<none>\n"
        pc.logging.info(output)
    return None


def list_mates(session: "Session", params):
    """List available mating interfaces."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    selected, _, recursive = _request(params)
    package = ctx.resolve_package_path(selected)
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return None
    package = package_obj.name

    from partcad.context import is_excluded

    with pc.logging.Process("ListMates", package):
        mating_kinds = 0
        excluded = _excluded(ctx, params)
        if recursive:
            packages = [p["name"] for p in ctx.get_all_packages(parent_name=package, exclude=excluded)]
        else:
            packages = [package]

        # Instantiate interfaces so the mating data is finalized.
        for package_name in packages:
            prj = ctx.projects[package_name]
            for interface_name in prj.interfaces:
                prj.get_interface(interface_name).instantiate()

        output = "PartCAD mating interfaces:\n"
        for source_interface_name in ctx.mates:
            source_package_name = source_interface_name.split(":")[0]
            display_source = (
                source_interface_name if source_package_name != package else source_interface_name.split(":")[1]
            )
            for target_interface_name in ctx.mates[source_interface_name]:
                target_package_name = target_interface_name.split(":")[0]
                display_target = (
                    target_interface_name if target_package_name != package else target_interface_name.split(":")[1]
                )
                mating = ctx.mates[source_interface_name][target_interface_name]
                if (
                    recursive
                    and not source_package_name.startswith(package)
                    and not target_package_name.startswith(package)
                ):
                    continue
                if not recursive and source_package_name != package and target_package_name != package:
                    continue
                # 'ctx.mates' holds the mates of every package loaded, by
                # whatever loaded it -- an assembly elsewhere using a part of an
                # excluded package loads that package too. So leaving it out of
                # the walk above is not enough to leave its mates out.
                if is_excluded(source_package_name, excluded) or is_excluded(target_package_name, excluded):
                    continue
                line = "\t"
                line += "%s" % display_source + " " + " " * (35 - len(display_source))
                line += "%s" % display_target + " " + " " * (35 - len(display_target))
                desc = mating.desc if mating.desc is not None else ""
                desc = desc.replace("\n", "\n\t" + " " * 72)
                line += "%s" % desc
                output += line + "\n"
                mating_kinds += 1

        if mating_kinds > 0:
            output += "Total: %d mating interfaces\n" % mating_kinds
        else:
            output += "\t<none>\n"
        pc.logging.info(output)
    return None


def bom(session: "Session", params):
    """Print the bill of materials of a part, an assembly or a scene.

    Returns the line items so the CLI can render them as JSON; the human-readable
    table is emitted here, through PartCAD logging, the way `pc list` renders its
    own. What is listed is what has to be procured: see
    ``Assembly.get_bom_detailed_async`` and ``part_bom_detailed_async``.
    ``choices`` (or ``bvb``, see ``_choices``) are the user's Build vs Buy
    choices, which decide what of it is built and so procured as what it is
    made of (see ``_chosen_builds``). ``stop_at_purchasable`` is passed through
    and no longer changes anything.
    """
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    path = _qualified(package, object_name)

    with pc.logging.Process("BoM", package, object_name):
        # A scene lists what it holds the same way an assembly does, so it gets
        # the same bill of materials. Which one the name refers to is read from
        # the package's declarations rather than tried in turn: asking for the
        # assembly first would report "not found" for every scene.
        #
        # Under the name the object is declared as, which is the name without
        # its parameter values: 'bolt;length=10' is an instance of 'bolt', and
        # nothing declares it. Asked with the whole name, a part with values
        # was taken for an assembly and reported as missing.
        package_obj: Optional["Project"] = ctx.get_project(package)
        declared_name, _ = parse_parameterized_name(object_name)
        declared_assembly = package_obj is not None and package_obj.get_assembly_config(declared_name) is not None
        is_scene = (
            package_obj is not None
            and not declared_assembly
            and package_obj.get_scene_config(declared_name) is not None
        )
        # A part is what it is procured as: itself when it is bought, the stock
        # it is made from when it is made (see 'part_bom_detailed_async').
        is_part = (
            package_obj is not None
            and not declared_assembly
            and not is_scene
            and package_obj.get_part_config(declared_name) is not None
        )
        if is_part:
            part = ctx.get_part(path)
            if part is None:
                pc.logging.error("Part %s is not found" % path)
                return None
            from partcad.assembly import part_bom_detailed_async

            build = _chosen_builds(ctx, part, params, path)
            bom_items = asyncio.run(part_bom_detailed_async(ctx, part, build))
        else:
            assembly = ctx.get_scene(path) if is_scene else ctx.get_assembly(path)
            if assembly is None:
                # Name the kind that was looked for. 'is_scene' has already
                # decided which of the two this is, so there is nothing to be
                # vague about, and "Object" tells a user asking for an assembly
                # the least useful true thing: that something of some unnamed
                # kind is missing.
                pc.logging.error("%s %s is not found" % ("Scene" if is_scene else "Assembly", path))
                return None

            # A scene has no Build vs Buy table of its own to have chosen in.
            build = frozenset() if is_scene else _chosen_builds(ctx, assembly, params, path)
            bom_items = asyncio.run(
                assembly.get_bom_detailed_async(
                    ctx, stop_at_purchasable=bool(params.get("stop_at_purchasable")), build=build
                )
            )

        items = [{"name": name, **entry} for name, entry in sorted(bom_items.items())]
        # 'total' counts the hardware, as it always has; the software of an
        # assembly is counted separately rather than added into it. Two boards
        # and the one image both of them run is not five of anything.
        result = {
            "assembly": path,
            "items": items,
            "total": sum(item["count"] for item in items if item.get("kind") != "software"),
            "totalSoftware": sum(item["count"] for item in items if item.get("kind") == "software"),
        }

        if not params.get("json"):
            pc.logging.info(_bom_output(result))
    return result


def _bom_output(result: dict) -> str:
    """The human-readable rendering of a BoM: one line item per line.

    The columns are sized from the content, not fixed the way `pc list` sizes
    its own: every name here carries the package it comes from, so the names are
    long and their length varies a lot from one BoM to the next.

    Software is listed under a heading of its own rather than interleaved with
    the hardware. What its "source" column says is not a vendor and an SKU -
    nobody sells a firmware image - but the package it comes from and the
    revision of that package, which is what identifies the file.
    """
    items = result["items"]
    output = "Bill of materials of %s:\n" % result["assembly"]
    if not items:
        return output + "\t<none>\n"

    hardware = [item for item in items if item.get("kind") != "software"]
    software = [item for item in items if item.get("kind") == "software"]

    output += _bom_table(hardware)
    output += "Total: %d\n" % result["total"]
    if software:
        output += "Software:\n"
        output += _bom_table(software)
        output += "Software total: %d\n" % result.get("totalSoftware", 0)
    return output


def _bom_table(items: list) -> str:
    """One block of BoM line items, with the columns sized from the content."""
    if not items:
        return "\t<none>\n"

    rows = []
    for item in items:
        if item.get("kind") == "software":
            # The package and the commit it was read at: the same name in the
            # same package is a different file once the package publishes again.
            source = item.get("package") or ""
            if item.get("revision"):
                source = "%s@%s" % (source, item["revision"])
            elif item.get("fileHash"):
                # No revision to name it by -- a package with no source tree of
                # its own has none -- so the hash of the file it pins is what is
                # left to identify a fetched image with.
                source = "%s %s" % (source, item["fileHash"])
        elif item.get("vendor") and item.get("sku"):
            # What to order, for the items that say so: buying one needs the
            # vendor and the SKU, not the name PartCAD knows it by.
            source = "%s %s" % (item["vendor"], item["sku"])
        else:
            source = ""
        rows.append((item["name"], str(item["count"]), source, item.get("desc") or ""))

    name_width = max(len(row[0]) for row in rows)
    count_width = max(len(row[1]) for row in rows)
    source_width = max(len(row[2]) for row in rows)

    # Where a folded description continues, counting the leading tab as one.
    indent = 1 + name_width + 2 + count_width + 2 + (source_width + 2 if source_width else 0)
    output = ""
    for name, count, source, desc in rows:
        line = "\t%s  %s" % (name.ljust(name_width), count.rjust(count_width))
        if source_width:
            line += "  %s" % source.ljust(source_width)
        line += "  " + desc.replace("\n", "\n" + " " * indent)
        output += line.rstrip() + "\n"
    return output


def _as_made(ctx, shape, path):
    """'shape' as it is really made ('printers.as_made_async'); a USAGE_ERROR where its printer cannot be read."""
    from partcad import printers

    try:
        return asyncio.run(printers.as_made_async(ctx, shape, path))
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e


def _choices(params, path) -> dict:
    """The user's Build vs Buy choices for the object at 'path'.

    They are the client's, never this daemon's to read from disk (see
    'partcad_utils.shops'): the IDE sends the ones it holds as ``choices``,
    and the CLI - which does not know the fully qualified name the user's
    'OBJECT' resolves to - sends every object's as ``bvb``, for this to pick
    from once it does.
    """
    choices = params.get("choices")
    if not isinstance(choices, dict):
        bvb = params.get("bvb")
        choices = _canonical_bvb(bvb).get(canonical_instance_name(path)) if isinstance(bvb, dict) else None
    return dict(choices) if isinstance(choices, dict) else {}


def _canonical_bvb(bvb) -> dict:
    """Every object's choices, keyed by the name of the instance each is of (see 'canonical_instance_name')."""
    if not isinstance(bvb, dict):
        return {}
    return {canonical_instance_name(name): choices for name, choices in bvb.items() if isinstance(name, str)}


def _chosen_builds(ctx: "Context", obj, params, path) -> frozenset:
    """What the user's Build vs Buy choices for 'path' make built that would be bought.

    The set ``partcad.build_plan.chosen_builds`` answers, from the same tree
    the IDE's Build vs Buy table and the instruction book are drawn from, so
    that a bill of materials and a quote cannot disagree with either about
    what is built. Empty, at no cost, when nothing was chosen to be built.
    """
    choices = _choices(params, path)
    if "build" not in choices.values():
        return frozenset()

    import asyncio

    from partcad import build_plan

    return asyncio.run(build_plan.chosen_builds_async(ctx, obj, choices))


def _flag(params, name, default):
    """A boolean request parameter that an older client may not send at all."""
    value = params.get(name)
    return default if value is None else bool(value)


@_in_workshop
def assembly_guide(session: "Session", params):
    """Return the assembly instruction book of an assembly as plain data.

    The very document ``pc render -t html|pdf`` writes to a file (see
    ``Project.render_assembly_guide_async``), handed over as the renderer-
    independent model in ``partcad.document`` with every illustration inlined as
    a data URI. That is for a reader with no file system in reach: the IDE's
    viewer is a webview on the other side of this connection, and the pictures of
    an instruction book live in a temporary directory that is deleted as soon as
    the document has been built.

    ``subassemblies`` puts the steps of the sub-assemblies that are built into
    the book - ``pc instructions -r``, under a name of its own because
    ``recursive`` on a request is a walk over packages (see ``_request``) - and
    ``build_parts`` the making of the parts that are (see
    ``assembly_guide.build_guide_async``); both default to on, which is the book
    a client too old to send them always got. ``choices`` (or ``bvb``, see
    ``_choices``) are the user's Build vs Buy choices. ``format`` - "pdf" or
    "html" - also writes the same document down in that format and returns the
    file's bytes as ``file``, which is how ``pc instructions`` and the IDE's
    Assembly tab save it on their own side of a connection that may cross
    machines. ``plan`` and ``pages`` say which page explains which item of the
    build plan.

    Two parameters are about what crosses the wire rather than what is written.
    ``document: false`` leaves the model out, for a client that keeps only the
    file - ``pc instructions`` - and was sent every illustration twice, once in
    the model and once inside the file. ``image_bytes`` carries each picture of
    the model as its bytes and media type rather than as a data URI (see
    ``partcad.document.to_data``), for a client that reads attachments (see
    ``partcad_utils.framing``). A daemon older than either ignores it and sends
    what it always sent, which both clients still read.
    """
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    path = _qualified(package, object_name)

    from partcad.exception import AssemblyDocumentError

    project: Optional["Project"] = ctx.get_project(package)
    if project is None:
        pc.logging.error("Package %s is not found" % package)
        return None

    fmt = params.get("format") or None
    if fmt is not None:
        from partcad.assembly_guide import GUIDE_FORMATS

        if fmt not in GUIDE_FORMATS:
            raise JsonRpcError(
                USAGE_ERROR,
                "Assembly instructions are written as %s, not as '%s'" % (" or ".join(GUIDE_FORMATS), fmt),
            )

    with pc.logging.Process("Guide", package, object_name):
        try:
            guide = asyncio.run(
                project.assembly_guide_data_async(
                    object_name,
                    ignore_manufacturability=bool(params.get("ignore_manufacturability")),
                    recursive=_flag(params, "subassemblies", True),
                    build_parts=_flag(params, "build_parts", True),
                    choices=_choices(params, path),
                    format=fmt,
                    document=_flag(params, "document", True),
                    image_bytes=bool(params.get("image_bytes")),
                )
            )
        except AssemblyDocumentError as e:
            # Asking for the instructions of something that has no assembly
            # steps, or that is not meant to be built: what the user asked for,
            # not a failure of the machinery.
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
        if guide is None:
            pc.logging.error("Assembly %s:%s is not found" % (package, object_name))
            return None

    return {"assembly": path, **guide}


def _manufactured_object(ctx: "Context", pc, params):
    """The part or assembly a manufacturing request is about, and its full name.

    Which of the two is read from ``kind``, as the IDE knows it from what it is
    showing, or looked up when it is not given; nothing else is made or bought.
    """
    refusal = "Only parts and assemblies are built or bought; '%s' is neither"
    _refuse_said_kind(params, ("part", "assembly"), refusal)
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, name = resolved
    path = _qualified(package, name)
    kind = _resolve_kind(ctx, params, package, name, ("part", "assembly"), refusal)
    obj = ctx.get_assembly(path) if kind == "assembly" else ctx.get_part(path)
    if obj is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))
    return kind, path, obj


def manufacturing_tree(session: "Session", params):
    """The line items of a part or an assembly, and whether each is built or bought.

    What the IDE's Build vs Buy table is drawn from (see ``partcad.build_plan``):
    every link of the assembly and of its sub-assemblies, and the stock each
    part is made from, each saying whether it can be bought (a vendor and an
    SKU), built (manufacturing instructions, or links to put together), or both.
    Nothing is built to answer it, so it costs what a bill of materials costs.
    ``object`` is the name a client keeps the choices under, so it is the one
    spelling of the instance, whatever order its parameters were given in.
    """
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    found = _manufactured_object(ctx, pc, params)
    if found is None:
        return None
    kind, path, obj = found

    from partcad import build_plan

    with pc.logging.Process("BvB", *path.split(":", 1)):
        tree, _index = asyncio.run(build_plan.tree_async(ctx, obj))
    return {"object": canonical_instance_name(path), "kind": kind, "tree": tree}


def manufacturing_details(session: "Session", params):
    """A picture and the measurements of each of several objects.

    The rest of a row of the IDE's Build vs Buy table: ``objects`` are
    ``{"name": "//pkg:obj", "kind": "part"|"assembly"}``, and each comes back
    with an SVG thumbnail ``width`` by ``height`` pixels (bytes, which a client
    that reads no attachments is sent as base64; see ``partcad.thumbnail``,
    which keeps it in PartCAD's cache under the shape's key and the size), its
    size in millimetres, its volume, and - for a part
    whose mass is known, stated or worked out from what it is made of - its
    mass in grams.

    Several objects to one request, because the daemon answers one request at a
    time and a table of forty rows is forty pictures: one request per row would
    queue every other tab behind them. They are drawn together, as many at once
    as the machine has sandbox slots. One object failing is that object's
    ``error``, not the request's.
    """
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    width = int(params.get("width") or 64)
    height = int(params.get("height") or width)
    objects = [entry for entry in params.get("objects") or [] if isinstance(entry, dict) and entry.get("name")]

    resolved = []
    for entry in objects:
        kind = entry.get("kind") or "part"
        name = entry["name"]
        obj = ctx.get_assembly(name) if kind == "assembly" else ctx.get_part(name) if kind == "part" else None
        if kind == "assembly":
            # Phase one of an assembly build, as for every other request that
            # ends in one: see '_stage_named_object'.
            _stage_subassemblies(session, ctx, obj)
        resolved.append((name, kind, obj))

    from partcad import physics, thumbnail
    from partcad.sandbox_lock import process_slots

    async def details(name, kind, obj, budget):
        item = {"name": name, "kind": kind, "thumbnail": None, "size": None, "volume": None, "mass": None}
        if obj is None:
            item["error"] = "%s is not found" % name
            return item
        try:
            async with budget:
                # A safe point (see 'cancellation'): this row's turn has come.
                # Not caught below -- it is not an Exception -- so a cancelled
                # table stops rather than reporting every row left as failed.
                cancellation.check()
                picture = await thumbnail.svg_thumbnail_async(ctx, obj, width, height)
            if picture is not None:
                item["thumbnail"] = picture
            measured = await obj.get_measurements_async(ctx) or {}
            box = measured.get("bbox")
            if box:
                item["size"] = [box[axis + 3] - box[axis] for axis in range(3)]
            volume = measured.get("volume")
            if volume is not None:
                item["volume"] = volume
            # What 'pc info' says the part weighs - stated, or its solid at the
            # density of what it is made of - in kilograms, as PartCAD states a
            # mass, and in grams on the wire, which is what this table has
            # always been sent.
            mass = await physics.part_mass_async(ctx, obj)
            if mass is not None:
                item["mass"] = mass * 1000.0
        except Exception as e:  # pylint: disable=broad-except
            item["error"] = str(e)
        return item

    async def everything():
        budget = asyncio.Semaphore(max(1, process_slots.count))
        return await asyncio.gather(*[details(name, kind, obj, budget) for name, kind, obj in resolved])

    with pc.logging.Process("Details", "%d objects" % len(resolved)):
        items = asyncio.run(everything())
    return {"items": items}


@_in_workshop
def manufacturing_plan(session: "Session", params):
    """What has to be done to build a part or an assembly, in order.

    The IDE's Build tab: ``plan`` is what it lists on the left (see
    ``partcad.build_plan.plan``), given the user's Build vs Buy ``choices`` and
    ``subassemblies`` (the Build tab's "Recursively"). With ``document`` the pages each item is explained on come
    too - for an assembly, the very instruction book ``assembly.guide`` writes
    with the parts that are built included, and ``pages`` says which page is
    which item's, so that what the Build tab shows for a step is the page of
    the book for it. Without ``document`` nothing is built and the answer is
    quick, which is what lets the list appear before the pages are ready.
    ``image_bytes`` is ``assembly.guide``'s: the pictures of the pages as bytes.
    """
    import asyncio

    ctx = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    found = _manufactured_object(ctx, pc, params)
    if found is None:
        return None
    kind, path, obj = found
    package, name = path.split(":", 1)
    choices = _choices(params, path)
    # Not 'recursive', which every request that names an object reads as a
    # walk over the packages below it (see '_request').
    recursive = bool(params.get("subassemblies"))
    image_bytes = bool(params.get("image_bytes"))

    from partcad import build_plan
    from partcad.exception import AssemblyDocumentError

    result: dict[str, Any] = {"object": path, "kind": kind}
    with pc.logging.Process("Plan", package, name):
        if not params.get("document"):
            tree, _index = asyncio.run(build_plan.tree_async(ctx, obj))
            result["plan"] = build_plan.plan(tree, choices, recursive=recursive).to_data()
            return result

        project = ctx.get_project(package)
        try:
            if kind == "assembly":
                data = asyncio.run(
                    project.assembly_guide_data_async(
                        name,
                        ignore_manufacturability=_flag(params, "ignore_manufacturability", True),
                        recursive=recursive,
                        build_parts=True,
                        choices=choices,
                        image_bytes=image_bytes,
                    )
                )
            else:
                data = asyncio.run(project.part_plan_data_async(name, choices=choices, image_bytes=image_bytes))
        except AssemblyDocumentError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
    if data is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))
    result.update(data)
    return result


def cae_defaults(session: "Session", params):
    """Which implementation each CAE analysis runs under when nobody says otherwise.

    Needed by a client that offers to change it -- the IDE's analysis tabs have
    a field over the model -- because the answer is user configuration and
    not anything about the object on screen. Not context-aware: nothing here
    reads a package.
    """
    pc = session.partcad
    # '_caller_user_config' answers with the caller's configuration where one was
    # sent and the daemon's own where none was; either way the second half of the
    # pair is the configuration to read.
    _sent, config = _caller_user_config(pc, params, session.policy)
    return {analysis: config.cae_implementation(analysis) for analysis in pc.cae.ANALYSES}


def _cae_subject(ctx: "Context", path, params, analysis=None):
    """The object an analysis request is about: a part, or an object of another kind the analysis is asked of.

    Which kind is what the request says (``kind``) and is looked up by the
    object's name where it says nothing, as everywhere: a name is one object of
    its package, whatever its kind, so what a client written before an assembly
    was asked anything sends still names the part it named. What an analysis is
    asked of is one table (``partcad_utils.cae_kinds``); an object of another
    kind is a ``USAGE_ERROR`` saying so. ``analysis`` None is a request about
    every analysis, and refuses only an object none is asked of.
    """
    from partcad_utils import cae_kinds

    package, _, name = path.partition(":")
    kind = _said_kind(params) or _kind_of(ctx, package, name, None, cae_kinds.SUBJECTS) or cae_kinds.PART
    if analysis is not None and not cae_kinds.takes(analysis, kind):
        raise JsonRpcError(USAGE_ERROR, "%s: %s" % (path, cae_kinds.not_asked_of(analysis, kind)))
    if kind not in cae_kinds.SUBJECTS:
        raise JsonRpcError(USAGE_ERROR, "%s is %s, and nothing is analysed of one" % (path, cae_kinds.noun(kind)))
    shape = _getter(ctx, kind)(path)
    if shape is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))
    return shape


def _cae_target(session: "Session", params):
    """Which analysis implementation a ``cae.info``/``cae.params`` request is about, and why that one.

    The one ``pc cae`` would run: ``implementation`` (``-i``) if it is given,
    else -- with ``object`` -- the scenario's own ``implementation:`` (the one
    ``scenario`` names, or the first), else the caller's user configuration
    option named after the analysis. ``implementation`` may name a package
    alone, and the file type is then the analysis's own name.

    Returns ``(ctx, analysis, project, format_name, source, shape, scenarios)``
    -- ``source`` saying which of the three it was, ``shape`` and ``scenarios``
    None without an object -- or None when the context did not load. A
    ``USAGE_ERROR`` is an analysis PartCAD does not run, an implementation that
    cannot be resolved or does not declare the file type, and a part or
    scenario that is not there.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    analysis = params.get("analysis")
    if analysis not in pc.cae.ANALYSES:
        raise JsonRpcError(
            USAGE_ERROR,
            "Unknown analysis '%s'. PartCAD runs: %s" % (analysis, ", ".join(pc.cae.ANALYSES)),
        )
    from partcad_utils import cae_kinds

    option = cae_kinds.BY_NAME[analysis].option
    # Where an implementation of it is read from: 'cae:', or 'simulation:' for an engine ('partcad.analysis_section').
    section = cae_kinds.BY_NAME[analysis].plugins

    implementation = params.get("implementation") or None
    source = "'-i'" if implementation else "the user configuration's '%s'" % option
    shape = scenarios = None
    try:
        if params.get("object"):
            resolved = _resolve_object(ctx, pc, params)
            if resolved is None:
                return None
            path = _qualified(*resolved)
            shape = _cae_subject(ctx, path, params, analysis)
            declared = None
            scenarios = pc.cae.of_shape(shape, analysis)
            if scenarios:
                chosen = scenarios[0]
                if params.get("scenario"):
                    chosen = pc.cae.choose(scenarios, params["scenario"], path, analysis)
                # The scenario's own field, not its conditions: a scenario whose
                # conditions do not parse still says who runs it, and 'cae.info'
                # reports what is wrong with it in its own entry.
                declared = chosen.implementation
                if declared and not implementation:
                    source = "the 'implementation:' of the scenario '%s'" % chosen.name
            project, format_name = shape._analysis_implementation(ctx, analysis, implementation, declared=declared)
        else:
            # '-p' with no part to give the values to is refused, as everywhere.
            _assigned_name(params, None)
            if not implementation:
                implementation = ctx.user_config.cae_implementation(analysis)
            implementation = str(implementation).strip()
            if not implementation:
                # As the run refuses it ('Shape._analysis_implementation'),
                # rather than describing the current package's in its place.
                raise JsonRpcError(
                    USAGE_ERROR,
                    "No '%s' implementation is configured: set '%s' in the user configuration, or name one with '-i'"
                    % (analysis, option),
                )
            package, separator, format_name = implementation.rpartition(":")
            if not separator:
                package, format_name = format_name, analysis
            format_name = format_name or analysis
            project = ctx.get_project(ctx.resolve_package_path(package or "."))
            if project is None or getattr(project, "broken", False):
                raise JsonRpcError(USAGE_ERROR, "The package implementing '%s' is not found: %s" % (analysis, package))
    except pc.cae.CaeConfigError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    except JsonRpcError:
        raise
    except Exception as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e

    from partcad import implementation_parameters

    if not implementation_parameters.declared_in(project, format_name, section):
        raise JsonRpcError(
            USAGE_ERROR,
            "%s declares no '%s' %s in its 'analysis:' section"
            % (project.name, format_name, "engine ('kind: multibody')" if section == "simulation" else "analysis"),
        )
    return ctx, analysis, project, format_name, source, shape, scenarios


def _plugins_of(analysis: str) -> str:
    """The section of a package that implementations of an analysis are declared in: 'cae', or 'simulation' for an engine."""
    from partcad_utils import cae_kinds

    return cae_kinds.BY_NAME[analysis].plugins


def cae_params(session: "Session", params):
    """The parameters an analysis implementation declares: ``pc cae params``.

    The implementation is the one ``pc cae`` would run (see ``_cae_target``).
    The answer names it and lists every parameter it declares, in order:
    ``name``, ``type``, ``default``, ``min``/``max``/``enum`` and ``desc`` where
    declared, and ``partcad`` on the ones PartCAD reads itself (see
    ``partcad.implementation_parameters``). The same table is logged unless
    ``json``.
    """
    from partcad import implementation_parameters

    target = _cae_target(session, params)
    if target is None:
        return None
    _ctx_, analysis, project, format_name, _source, _shape, _scenarios = target
    name = "%s:%s" % (project.name, format_name)
    rows = implementation_parameters.rows(
        implementation_parameters.declarations(project, format_name, _plugins_of(analysis))
    )
    if not params.get("json"):
        session.partcad.logging.info(implementation_parameters.table(name, rows))
    return {"analysis": analysis, "implementation": name, "parameters": rows}


def cae_info(session: "Session", params):
    """Everything about one analysis: ``pc cae info``.

    Which implementation runs it and why that one (``source``), and what that
    implementation is (``partcad.implementation_info.describe``): its package,
    its description, its script and model format, what it reads, what it runs
    in, and every parameter it declares -- and ``measurements``, the names a
    scenario's ``validation:`` reads, with the unit of each (see
    ``partcad.cae.MEASUREMENTS``). With ``object``, the part's scenarios
    of the analysis too -- each one's description, feature, implementation,
    validation, conditions as PartCAD hands them over, and its ``params:`` -- and each
    parameter's ``value`` where the part's package re-tunes it. Logged as
    ``pc info`` logs an object unless ``json``; a scenario that cannot be read
    is reported in its entry rather than failing the rest.
    """
    import asyncio
    from pprint import pformat

    from partcad import implementation_info, implementation_parameters, scenario_conditions
    from partcad import simulation as pc_simulation
    from partcad import warpage

    target = _cae_target(session, params)
    if target is None:
        return None
    ctx, analysis, project, format_name, source, shape, scenarios = target
    pc = session.partcad

    section = _plugins_of(analysis)
    config = None
    if shape is not None and section == "cae":
        config, _output_dir = shape._output_getopts(
            ctx, format_name, "cae", ctx.get_project(shape.project_name), project
        )
    try:
        # What this user's configuration hands it over that: a credential among
        # them is said to be set, and not what it is.
        given = implementation_parameters.user_values(ctx, project, format_name, section)
    except pc.cae.CaeConfigError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    described = implementation_info.describe(project, format_name, section, config=config, given=given)
    result = {
        "analysis": analysis,
        "implementation": described["implementation"],
        "source": source,
        "described": described,
        "object": None,
        "scenarios": None,
        # The names a scenario's 'validation:' reads, in PartCAD's units: what
        # somebody writing one asks this for.
        "measurements": {
            name: {"unit": unit, "desc": desc} for name, (unit, desc) in pc.cae.MEASUREMENTS.get(analysis, {}).items()
        },
    }
    # And the ones this implementation says it works out, its own among them:
    # 'measured' is whether it does, where it says ('measures:').
    measures = described.get("measures")
    if measures is not None:
        for name, said in measures.items():
            result["measurements"].setdefault(name, dict(said))
        for name, measurement in result["measurements"].items():
            measurement["measured"] = name in measures
    if analysis == _MULTIBODY:
        # What a run reports is the state it began in and the one it ended in.
        result["state"] = dict(pc_simulation.STATE)
    if shape is not None:
        result["object"] = "%s:%s" % (shape.project_name, shape.name)
        result["scenarios"] = []
        for scenario in scenarios or []:
            entry = {
                "name": scenario.name,
                "desc": scenario.desc,
                "implementation": None,
                "params": {},
                "validation": None,
                "conditions": None,
                "asked_under": None,
                "error": None,
            }
            try:
                conditions = scenario.conditions()
                entry["implementation"] = conditions.implementation
                entry["params"] = {
                    name: implementation_parameters.reported(name, value) for name, value in conditions.params.items()
                }
                entry["feature"] = list(conditions.features)
                entry["validation"] = _validation().text_of(conditions.validation)
                entry["conditions"] = conditions.to_data()
                # And flat, resolved, as a requirement's 'conditions:' are held
                # to them ('partcad.scenario_conditions').
                entry["asked_under"] = [
                    each.to_dict() for each in asyncio.run(scenario_conditions.conditions_of(ctx, shape, scenario))
                ]
            except pc.cae.CaeConfigError as e:
                entry["error"] = str(e)
            except Exception as e:  # pylint: disable=broad-except
                # A scene that is not there, a medium nothing answers to: the
                # run's to fail, and no reason to say nothing of the rest.
                entry["error"] = str(e)
            result["scenarios"].append(entry)
        if analysis == pc.cae.WARPAGE:
            # What it is solved under is the printer's and the material's, which
            # no scenario has: what is stated, and what is still to be.
            result["process"] = warpage.process_rows(ctx, shape) if scenarios else []
            result["missing"] = warpage.inputs(ctx, shape).missing if scenarios else [warpage.locked(shape)]

    if not params.get("json"):
        pc.logging.info("INFO: Analysis: %s, run by %s (%s)" % (analysis, described["implementation"], source))
        for line in implementation_info.lines(described):
            pc.logging.info(line)
        for name, measurement in result["measurements"].items():
            pc.logging.info(
                "INFO: Measurement%s: %s, %s%s%s"
                % (
                    "" if analysis == pc.cae.WARPAGE else " a 'validation:' reads",
                    name,
                    "in %s" % measurement["unit"] if measurement["unit"] else "a number",
                    ": %s" % measurement["desc"] if measurement["desc"] else "",
                    "" if measurement.get("measured", True) else " (this implementation does not measure it)",
                )
            )
        for name, desc in (result.get("state") or {}).items():
            pc.logging.info("INFO: State a 'validation:' reads, in 'before' and 'after': %s: %s" % (name, desc))
        if shape is not None:
            pc.logging.info("INFO: Object: %s" % result["object"])
            for row in result.get("process") or []:
                pc.logging.info("INFO: %s: %s" % (row["label"], row["value"] or "not stated ('%s:')" % row["name"]))
            for missing in result.get("missing") or []:
                pc.logging.info("INFO: Missing: %s" % missing)
            if analysis == pc.cae.WARPAGE:
                pass
            elif not result["scenarios"]:
                pc.logging.info("INFO: Scenarios: none; it declares no '%s:' section" % analysis)
            for entry in result["scenarios"] if analysis != pc.cae.WARPAGE else []:
                for asked in entry["asked_under"] or []:
                    pc.logging.info(
                        "INFO: Scenario: %s: asked under %s: %s" % (entry["name"], asked["name"], asked["text"])
                    )
                shown = {key: value for key, value in entry.items() if key != "asked_under"}
                pc.logging.info("INFO: Scenario: %s: %s" % (entry["name"], pformat(shown)))
    return result


# The kinds of object that declare simulations ('multibody:').
_SIMULATED_KINDS = ("part", "assembly", "scene")


def _sim_target(session, params):
    """Which simulation engine a ``sim.info``/``sim.params`` request is about, and the object's simulations.

    ``engine`` (``-e``, ``<package>:<name>``) if it is given, resolved against
    the selected package; else -- with ``object`` -- the plugin the simulation
    ``simulation`` names (``-f``), or the object's first one, resolved against
    the object's own package as ``pc qual test --simulation`` resolves it. Returns
    ``(ctx, impl, source, shape, simulations)``, ``shape`` and ``simulations``
    None without an object, or None when the context did not load.
    """
    from partcad import simulation as pc_simulation

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    engine = params.get("engine") or None
    if not engine and not params.get("object"):
        raise JsonRpcError(
            USAGE_ERROR,
            "Name a simulation engine ('-e <package>:<name>') or an object that declares a simulation; "
            "'pc cae info multibody' describes the configured one",
        )
    shape = simulations = None
    source = "'-e'"
    try:
        if params.get("object"):
            resolved = _resolve_object(ctx, pc, params)
            if resolved is None:
                return None
            package, name = resolved
            path = _qualified(package, name)
            said = "scene" if params.get("scene") else ("assembly" if params.get("assembly") else None)
            kind = _kind_of(ctx, package, name, said, _SIMULATED_KINDS)
            shape = _shape_of_kind(ctx, kind, path) if kind else None
            if shape is None:
                raise JsonRpcError(USAGE_ERROR, "%s is not found" % path)
            simulations = pc_simulation.of_shape(shape)
            if not engine:
                chosen = simulations[:1]
                if params.get("simulation"):
                    chosen = [each for each in simulations if each.name == params["simulation"]]
                if not chosen:
                    raise JsonRpcError(
                        USAGE_ERROR,
                        "%s declares no simulation%s ('multibody:'). It declares: %s"
                        % (
                            path,
                            " '%s'" % params["simulation"] if params.get("simulation") else "",
                            ", ".join(each.name for each in simulations) or "none",
                        ),
                    )
                source = (
                    # As it is written: 'path:' in the older spellings.
                    "the '%s:' of the simulation '%s'"
                    % ("path" if "path" in chosen[0].config else "implementation", chosen[0].name)
                    if chosen[0].simulation
                    else "the user configuration's 'caeMultibodyImplementation'"
                )
                impl = pc_simulation.plugin_of(ctx, shape, chosen[0])
            else:
                impl = pc_simulation.resolve_plugin(ctx, ctx.resolve_package_path(params.get("package") or "."), engine)
        else:
            _assigned_name(params, None)
            # Given: a request with neither an engine nor an object is refused above.
            assert engine is not None
            impl = pc_simulation.resolve_plugin(ctx, ctx.resolve_package_path(params.get("package") or "."), engine)
    except JsonRpcError:
        raise
    except Exception as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    return ctx, impl, source, shape, simulations


def _shape_of_kind(ctx: "Context", kind, path):
    """The object of one kind at ``path``, by the context's getter for it."""
    getter = {
        "assembly": ctx.get_assembly,
        "scene": ctx.get_scene,
        "sketch": ctx.get_sketch,
        "interface": ctx.get_interface,
    }.get(kind, ctx.get_part)
    return getter(path)


def sim_params(session: "Session", params):
    """The parameters a simulation engine declares: ``pc sim params``.

    The engine is the one ``-e`` names, or the one an object's simulation does
    (see ``_sim_target``); the answer is ``cae.params``'s, for it.
    """
    from partcad import implementation_parameters

    target = _sim_target(session, params)
    if target is None:
        return None
    _ctx_, impl, _source, _shape, _simulations = target
    name = "%s:%s" % (impl.project.name, impl.format_name)
    rows = implementation_parameters.rows(
        implementation_parameters.declarations(impl.project, impl.format_name, "simulation")
    )
    if not params.get("json"):
        session.partcad.logging.info(implementation_parameters.table(name, rows))
    return {"engine": name, "parameters": rows}


def sim_info(session: "Session", params):
    """Everything about a simulation engine: ``pc sim info``.

    ``cae.info``'s answer for the engine -- which one and why, and what it is --
    and, with ``object``, every simulation the object declares: its
    description, feature, scene, offset, engine, validation and ``params:``.
    """
    from pprint import pformat

    from partcad import implementation_info
    from partcad import simulation as pc_simulation

    target = _sim_target(session, params)
    if target is None:
        return None
    _ctx_, impl, source, shape, simulations = target
    pc = session.partcad

    described = implementation_info.describe(impl.project, impl.format_name, "simulation")
    result = {
        "engine": described["implementation"],
        "source": source,
        "described": described,
        "object": None,
        "simulations": None,
    }
    if shape is not None:
        result["object"] = "%s:%s" % (shape.project_name, shape.name)
        result["simulations"] = [
            {
                "name": each.name,
                "desc": each.desc,
                "feature": list(each.features),
                "scene": each.scene,
                "offset": each.offset,
                # Who runs it unasked, as 'qual.simulations' says it.
                "engine": _engine_unasked(pc_simulation, _ctx_, each),
                "validation": _validation().text_of(each.validation),
                "params": dict(each.params or {}),
            }
            for each in simulations or []
        ]

    if not params.get("json"):
        pc.logging.info("INFO: Engine: %s (%s)" % (described["implementation"], source))
        for line in implementation_info.lines(described):
            pc.logging.info(line)
        if shape is not None:
            pc.logging.info("INFO: Object: %s" % result["object"])
            if not result["simulations"]:
                pc.logging.info("INFO: Simulations: none; it declares no 'multibody:'")
            for entry in result["simulations"]:
                pc.logging.info("INFO: Simulation: %s: %s" % (entry["name"], pformat(entry)))
    return result


def params_object(session: "Session", params):
    """The parameters an object declares: ``pc params``.

    The object is found as ``pc info`` finds it -- by its name whatever its
    kind, or of the kind a flag says -- and its ``parameters:`` are listed as
    ``pc cae params`` lists an implementation's: name, type, default,
    ``min``/``max``/``enum`` and ``desc`` where declared, and ``shared`` on a
    package-level one. What ``-p`` and ``<object>;<name>=<value>`` take. The
    table is logged unless ``json``.
    """
    import copy

    from partcad import implementation_parameters
    from partcad_utils import parameters as pc_parameters

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, name = resolved
    path = _qualified(package, name)
    kind = _kind_of(ctx, package, name, _object_kind(params), _SHAPES)
    obj = _shape_of_kind(ctx, kind, path) if kind else None
    if obj is None:
        raise JsonRpcError(USAGE_ERROR, "Object %s is not found" % path)

    # Resolved first: an alias ('fastener' of a parametric 'bolt') declares
    # nothing itself, and '-p' on it sets the parameters of what it resolves to.
    get_final_config = getattr(obj, "get_final_config", None)
    config = get_final_config() if callable(get_final_config) else None
    if not isinstance(config, dict) or not config.get("parameters"):
        config = obj.config or {}
    written = copy.deepcopy(config.get("parameters") or {})
    if not isinstance(written, dict):
        written = {}
    if kind == "interface":
        # Only what an interface is built with: its freedom of movement --
        # 'moveX: null', a range -- is what a connection may still do, and no
        # value '-p' assigns (see 'partcad.interface_config').
        from partcad import interface_config

        written = interface_config.construction_parameters(written)
    declared = pc_parameters.normalize_parameters(written)
    rows = implementation_parameters.rows(
        {name: each for name, each in declared.items() if isinstance(each, dict)} if isinstance(declared, dict) else {}
    )
    if not params.get("json"):
        pc.logging.info(implementation_parameters.table(path, rows))
    # What the object named is built with, an instance's values among them
    # ('bolt;length=10'): what the IDE's Parameters drawer starts from.
    applied = pc_parameters.applied_values(
        {name: each for name, each in declared.items() if isinstance(each, dict)} if isinstance(declared, dict) else {}
    )
    return {"object": path, "kind": kind, "parameters": rows, "applied": applied}


def _features_asked(params) -> tuple:
    """'run' and 'only' of a 'requirements.check': whether scenarios may be run, or for which features, and of which."""

    def names(value) -> bool:
        return isinstance(value, list) and all(isinstance(each, str) for each in value)

    run = params.get("run", True)
    run = True if run is None else run
    if not isinstance(run, bool) and not names(run):
        raise JsonRpcError(USAGE_ERROR, "'run' is true, false or a list of features, not %r" % (run,))
    only = params.get("only")
    if only is not None and not names(only):
        raise JsonRpcError(USAGE_ERROR, "'only' is a list of features, not %r" % (only,))
    return run, only


def requirements_check(session: "Session", params):
    """What an object is required to be and, with ``verify``, whether the model is it.

    What the IDE's Requirements tab is drawn from: the features, each with the
    ``qual: sim:`` entries that name it, and a line per port, interface and
    physical property required (see ``partcad.requirements``). Without
    ``verify`` nothing is built and every verdict is ``null`` -- a read of the
    declaration, cheap enough to ask on every show, which is how the tab knows
    whether there is anything to show at all. With it each requirement is
    checked by the code ``pc qual test``'s ``requirements`` test runs, so the two
    cannot disagree.

    A feature that states conditions takes a run of a scenario to check, and
    ``run`` says which may be made: ``true`` (the default) any, ``false`` none,
    and a list of features those features' alone. One that is not run and that
    nothing is known of is answered as ``not-run``, with ``slow`` for one whose
    kind says it takes long. ``only``, a list of features that state conditions,
    answers for those and for nothing else, which is how the tab asks for one at
    a time once everything that takes no run is drawn.

    And, with ``verify``, recorded as that test is: the qualification receipt of
    the object's package is written here too (see 'partcad.qual.receipt'), with
    the verdict the ``requirements`` test would have come to -- of the package
    itself, for a package's own requirements, which a run over the whole package
    checks as well. Not where the answer is not of all of it: with ``only``, and
    where something was not run.
    """
    import asyncio

    from partcad import requirements
    from partcad.qual import receipt as qual_receipt
    from partcad.qual.basic import requirements as requirements_check

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    verify = bool(params.get("verify"))
    run, only = _features_asked(params)
    if _said_kind(params) == "package":
        # A package's own 'requirements:': its features, and the yes-or-no
        # requirements said of every part it declares (see
        # 'requirements.check_package_async').
        project = _package_of_request(ctx, pc, {"package": params.get("package")})
        # None only for a request naming an object.
        assert project is not None

        async def package_async():
            report = await requirements.check_package_async(ctx, project, verify=verify)
            if verify and report.declaration is not None:
                recorder = qual_receipt.Recorder()
                recorder.record_package(project, requirements_check.NAME, requirements_check.verdict_of(report))
                await qual_receipt.write_async(ctx, recorder)
            return report

        with pc.logging.Process("Requirements", project.name):
            report = asyncio.run(package_async())
        answer = report.to_dict()
        answer.update(_package_requirements_sections(project))
        return answer
    getters = _requirement_getters(ctx)
    refusal = (
        "Only packages, parts, assemblies, scenes, sketches and software declare requirements; '%s' is none of them"
    )
    _refuse_said_kind(params, getters, refusal)
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, name = resolved
    path = _qualified(package, name)
    kind = _resolve_kind(ctx, params, package, name, getters, refusal)
    if kind == "software":
        # A file, and no shape: its features are sentences, so there is nothing
        # to build, to run or to record (see 'requirements.check_software').
        software = getters[kind](path)
        if software is None:
            raise JsonRpcError(USAGE_ERROR, "Software %s is not found" % path)
        answer = requirements.check_software(package, software, verify=verify).to_dict()
        answer.update(_requirements_sections(ctx, package, kind, name, software))
        return answer
    obj = getters[kind](path)
    if obj is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))

    declaration = requirements.of_shape(obj) if verify else None
    if verify and kind == "assembly":
        if declaration is not None and (declaration.physics or declaration.match):
            # What an assembly weighs is worked out from the tree it is built
            # as (see 'physics.resolved_async'), so checking a physical
            # requirement builds it: phase one first, as for every request that
            # ends in one. Its ports are read off its tree, which needs no build.
            _stage_subassemblies(session, ctx, obj)
    if declaration is not None and declaration.match:
        # And so does weighing an assembly a 'match:' requirement names.
        for reference in dict.fromkeys(requirement.reference for requirement in declaration.match):
            try:
                other, _why = asyncio.run(requirements.matched_object_async(ctx, obj, reference))
            except Exception as e:  # pylint: disable=broad-except
                # Staging is only an optimisation. The same lookup is made
                # again by the check itself, which reports a failure as that
                # one requirement failing rather than as the whole request.
                session.partcad.logging.debug("Not staging the object %s names: %s" % (reference, e))
                continue
            if other is not None and getattr(other, "kind", None) == "assembly":
                _stage_subassemblies(session, ctx, other)

    async def object_async():
        report = await requirements.check_async(ctx, obj, verify=verify, run=run, only=only)
        if report.complete:
            # In the same loop, as 'qual.run' writes its receipt: what an
            # object is made of is read off the shapes the check prepared.
            recorder = qual_receipt.Recorder()
            verdict = requirements_check.verdict_of(report)
            recorder.record(obj, requirements_check.NAME, verdict, features=report.ensured)
            await qual_receipt.write_async(ctx, recorder)
        return report

    with pc.logging.Process("Requirements", package, name):
        report = asyncio.run(object_async())
    answer = report.to_dict()
    answer.update(_requirements_sections(ctx, package, kind, name, obj))
    return answer


# The kinds of object a 'requirements:' section is read of, and so can be written to.
_REQUIRED_KINDS = ("part", "assembly", "scene", "sketch", "software")


def _requirement_getters(ctx: "Context") -> dict:
    """How each kind of object that declares requirements is found, by its qualified name."""

    def get_software(path):
        # Through its package: software is no shape, and nothing 'ctx.get_*'
        # does for one applies to a file (see 'info.object').
        package, _, name = path.rpartition(":")
        project = ctx.get_project(package)
        return project.get_software(name) if project is not None else None

    return {
        "part": ctx.get_part,
        "assembly": ctx.get_assembly,
        "scene": ctx.get_scene,
        "sketch": ctx.get_sketch,
        "software": get_software,
    }


def _requirements_sections(ctx: "Context", package, kind, name, obj: "Shape") -> dict:
    """What the object's requirements are as written, and whether 'requirements.add' can change them here.

    ``declared`` is the section the object is read with ('final_config', so an
    alias's is its source's), and ``section`` the one its own declaration holds:
    what 'pc req list' prints and what the IDE's forms are filled from. Both as
    a mapping, a paragraph or a list written before the section had structure
    being the features it is read as.
    ``editable`` is null when 'requirements.add' would write, and otherwise says
    why it would not -- so the IDE offers nothing it would then refuse. And what
    the forms offer, for an object of this kind ('requirements.REQUIRED_OF'):
    the kinds of requirement (``kinds``, as 'pc req add' names them), the
    physical properties a requirement may name, the yes-or-no requirements --
    ``labels`` where a kind of requirement is called something else of this
    kind of object, a sketch's physical properties being its size, and
    ``vector_axes`` where a vector has fewer axes to say -- the conditions a
    feature may state by kind of scenario
    (``condition_fields``), and the names a requirement is usually about -- the
    parameters the object declares (``parameter_names``), interfaces, objects to
    match and sketches (see 'requirements_edit.offered_names') -- though one may
    name a parameter the design does not declare yet, or what is in another package.
    """
    from partcad import requirements, requirements_edit, scenario_conditions
    from partcad.shape_config import final_config

    config = getattr(obj, "config", None)
    config = config if isinstance(config, dict) else {}
    # Software is no shape, and is nothing's alias: it is read with what it says.
    resolved = config if kind == "software" else final_config(obj)
    own = config.get("requirements")
    declared = resolved.get("requirements") if isinstance(resolved, dict) else None
    try:
        fields = requirements.physics_fields_of(kind)
    except Exception:  # pylint: disable=broad-except
        fields = {}
    offered = requirements.required_of(kind)
    sketch = kind == "sketch"

    project = ctx.get_project(package)

    def structured(section):
        # The free-form shapes the section had before it had structure, as the
        # features they are read as -- and as 'requirements.add' would write
        # them -- so a reader of this has one shape to know.
        return None if section is None else requirements_edit.section_as_data(requirements_edit.structured(section))

    return {
        "section": structured(own),
        "declared": structured(declared),
        "source": config.get("source_resolved"),
        "editable": _requirements_not_editable(ctx, package, kind, _declared_name(name), obj),
        "kinds": [name for name, section in requirements_edit.KINDS.items() if section in offered.sections],
        "physics_fields": fields,
        "has_names": requirements.has_names_of(kind),
        # A sketch's physical properties are its size, in its plane.
        "labels": {"physics": "Size"} if sketch else {},
        "vector_axes": {requirements.DIMENSIONS: ["x", "y"]} if sketch else {},
        "parameter_names": [] if kind == "software" else sorted(requirements.declared_parameters(obj)),
        # Software is not analysed: its feature is a sentence.
        "condition_fields": {} if kind == "software" else scenario_conditions.fields(),
        **requirements_edit.offered_names(getattr(project, "config_obj", None), resolved, _declared_name(name)),
    }


def _package_requirement_kinds() -> tuple:
    """The kinds of requirement a package's own section may hold, as 'pc req add' names them.

    The rest are of one object's geometry (see 'requirements.REQUIRED_OF').
    """
    from partcad import requirements, requirements_edit

    offered = requirements.required_of("package").sections
    return tuple(name for name, section in requirements_edit.KINDS.items() if section in offered)


def _package_requirements_sections(project: "Project") -> dict:
    """'_requirements_sections' of a package: its own section, which is the one it is read with."""
    from partcad import requirements, requirements_edit

    own = project.config_obj.get("requirements") if isinstance(project.config_obj, dict) else None
    section = None if own is None else requirements_edit.section_as_data(requirements_edit.structured(own))
    return {
        "section": section,
        "declared": section,
        "source": None,
        "editable": _package_not_editable(project),
        "physics_fields": requirements.physics_fields_of("package"),
        "has_names": requirements.has_names_of("package"),
        "labels": {},
        "vector_axes": {},
        "parameter_names": [],
        # A package's feature is a sentence: no scenario is run of a package.
        "condition_fields": {},
        "kinds": list(_package_requirement_kinds()),
    }


def _package_not_editable(project: "Project"):
    """Why a package's own requirements cannot be written into its 'partcad.yaml', or None when they can."""
    written = project.not_written_to()
    if written is not None:
        return written
    config_path = getattr(project, "config_path", None)
    if not config_path:
        return "it has no 'partcad.yaml' of its own"
    try:
        with open(config_path, encoding="utf-8") as fp:
            text = fp.read()
    except OSError as e:
        return "its 'partcad.yaml' cannot be read: %s" % e
    if any(opening in text for opening in ("{{", "{%", "{#")):
        return "its 'partcad.yaml' is a Jinja2 template, which is written by hand"
    return None


def _edit_package_requirements(session: "Session", params, edit, what):
    """'requirements.add' or 'requirements.remove' of a package's own section: (package, what was changed)."""
    from partcad import requirements_edit

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    project = _package_of_request(ctx, session.partcad, {"package": params.get("package")})
    # None only for a request naming an object.
    assert project is not None
    requirement = params.get("requirement")
    if requirement not in _package_requirement_kinds():
        raise JsonRpcError(
            USAGE_ERROR,
            "A package requires features and yes-or-no facts of its parts ('feature', 'has'), not '%s': require that"
            " of the objects themselves" % requirement,
        )
    why = _package_not_editable(project)
    if why is not None:
        raise JsonRpcError(USAGE_ERROR, "The requirements of %s cannot be changed: %s" % (project.name, why))
    try:
        said = project.edit_package_declaration(
            edit,
            what,
            keys=requirements_edit.TOUCHED,
            read_back=requirements_edit.read_back(requirement, params.get("name"), params.get("instances") or None),
        )
    except (requirements_edit.EditError, ValueError) as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    # Written behind the context's back, as 'copy.object' writes.
    ctx.reload_packages([project.name])
    return project, said


def _requirements_not_editable(ctx: "Context", package, kind, name, obj: "Shape"):
    """Why the requirements of an object cannot be written where it is declared, or None when they can."""
    from partcad import reference

    if kind not in _REQUIRED_KINDS:
        return "a %s declares no requirements" % kind
    config = getattr(obj, "config", None)
    config = config if isinstance(config, dict) else {}
    if config.get("type") in reference.REFERENCE_TYPES:
        # Its requirements are read off what it points at ('final_config'), so
        # what is written on it would be written and then never read.
        return "it is %s '%s', and its requirements are what that one requires: change them there" % (
            "an alias of" if config.get("type") == "alias" else "a reference to",
            config.get("source_resolved") or config.get("source") or "another object",
        )
    project: Optional["Project"] = ctx.get_project(package)
    if project is None:
        return "the package %s is not loaded" % package
    written = project.not_written_to()
    if written is not None:
        return written
    from partcad.project import OBJECT_KIND_SECTIONS

    section = OBJECT_KIND_SECTIONS.get(kind)
    declarations = project.config_obj.get(section) if isinstance(project.config_obj, dict) else None
    if isinstance(declarations, dict) and isinstance(declarations.get(name), str):
        return "it is declared in the short form, as '%s: %s': write it out as a mapping first" % (
            name,
            declarations[name],
        )
    if not isinstance(declarations, dict) or not isinstance(declarations.get(name), dict):
        return "it is not declared in its package's 'partcad.yaml', so there is nowhere to write its requirements"
    try:
        with open(project.config_path, encoding="utf-8") as fp:
            text = fp.read()
    except OSError as e:
        return "its package's 'partcad.yaml' cannot be read: %s" % e
    if any(opening in text for opening in ("{{", "{%", "{#")):
        return "its package's 'partcad.yaml' is a Jinja2 template, which is written by hand"
    return None


def _requirement_object(session: "Session", params):
    """(ctx, package, kind, name, object) for 'requirements.add' and 'requirements.remove'; None when not loaded."""
    ctx = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    getters = _requirement_getters(ctx)
    refusal = "Only parts, assemblies, scenes, sketches and software declare requirements; '%s' is none of them"
    _refuse_said_kind(params, getters, refusal)
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, name = resolved
    kind = _resolve_kind(ctx, params, package, name, getters, refusal)
    obj = getters[kind](_qualified(package, name))
    if obj is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), _qualified(package, name)))
    # What is written is the declaration, which every instance of the object
    # shares: an instance with other parameter values (the IDE shows one as
    # 'bracket;length=10') has the requirements of the object it is of.
    declared = _declared_name(name)
    why = _requirements_not_editable(ctx, package, kind, declared, obj)
    if why is not None:
        raise JsonRpcError(
            USAGE_ERROR, "The requirements of %s cannot be changed: %s" % (_qualified(package, name), why)
        )
    return ctx, package, kind, declared, obj


def _declared_name(name: str) -> str:
    """The name an object is declared under: 'bracket' of the instance 'bracket;length=10'."""
    from partcad_utils.utils import parse_parameterized_name

    return parse_parameterized_name(name)[0]


def _typed(value):
    """'value' with every string in it read as the same text typed into 'partcad.yaml' would be.

    What 'requirements.add' does with ``text: true``: a form has fields of text,
    and '5' typed into one is the number, as it is on the command line (see
    'config_yaml.scalar', which both go through).
    """
    from partcad_utils import config_yaml

    if isinstance(value, dict):
        return {key: _typed(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_typed(item) for item in value]
    return config_yaml.scalar(value) if isinstance(value, str) else value


def _typed_requirement(requirement, value):
    """'_typed' of what a form sent for one requirement: every value read as typed, and prose left as it is.

    A parameter's 'desc' says what it is for in words, as a feature's sentence
    does, and a sentence typed as '10' or 'yes' is still that sentence.
    """
    if requirement == "feature":
        if not isinstance(value, dict):
            return value
        # Its conditions are values; the rest is a sentence, and Python - or,
        # of what to expect, a list or a map of it.
        said = {key: _typed(item) if key == "conditions" else item for key, item in value.items()}
        expect = said.get("expect")
        if isinstance(expect, str) and expect.lstrip()[:1] in ("[", "{"):
            read = _typed(expect)
            said["expect"] = read if isinstance(read, (list, dict)) else expect
        return said
    if requirement == "param" and isinstance(value, dict):
        return {key: item if key == "desc" else _typed(item) for key, item in value.items()}
    return _typed(value)


def requirements_add(session: "Session", params):
    """Write one requirement into an object's declaration: ``pc req add``.

    ``requirement`` is its kind -- feature, param, port, interface, physics,
    match or has -- and ``name`` what it is called within it (a physical property as
    ``inertia.ixx``, a match by the object matched, a yes-or-no requirement as
    ``material``). ``value`` is what its place in the section holds, as YAML
    holds it, or each string in it read as YAML reads that text when ``text``
    says the strings are what somebody typed. ``instances`` writes ``value`` as
    where each of those instances of an interface has to be. One that is there
    already is refused unless ``replace``. See 'partcad.requirements_edit'.

    An interface is looked up, and an object to match is found, before anything
    is written: a requirement naming nothing would only fail every check after.
    """
    import asyncio

    from partcad import requirements, requirements_edit

    if _said_kind(params) == "package":
        # A package's own section: its features, and what every part it declares has.
        value = params.get("value")
        if params.get("text"):
            value = _typed_requirement(params.get("requirement"), value)
        edited = _edit_package_requirements(
            session,
            params,
            lambda declaration: requirements_edit.add(
                declaration,
                params.get("requirement"),
                params.get("name"),
                value,
                replace=bool(params.get("replace")),
                package=True,
            ),
            "its requirements",
        )
        if edited is None:
            return None
        project, said = edited
        session.partcad.logging.info("Required of %s: %s" % (project.name, said))
        return {"object": project.name, "kind": "package", "changed": said}

    found = _requirement_object(session, params)
    if found is None:
        return None
    ctx, package, kind, name, obj = found
    requirement = params.get("requirement")
    target = params.get("name")
    value = params.get("value")
    if params.get("text"):
        value = _typed_requirement(params.get("requirement"), value)
    instances = [str(instance) for instance in params.get("instances") or []]

    if requirement == "interface" and isinstance(target, str):
        project = ctx.get_project(package)
        full = project.normalize(target) if project is not None else target
        if ctx.get_interface(full) is None:
            raise JsonRpcError(USAGE_ERROR, "The interface '%s' is not found (as %s)" % (target, full))
    if requirement == "match" and isinstance(target, str):
        other, why = asyncio.run(requirements.matched_object_async(ctx, obj, target))
        if other is None:
            raise JsonRpcError(USAGE_ERROR, "The object to match, '%s', is not found: %s" % (target, why))

    project = ctx.get_project(package)
    try:
        said = project.edit_object_declaration(
            kind,
            name,
            lambda declaration: requirements_edit.add(
                declaration,
                requirement,
                target,
                value,
                instances=instances or None,
                replace=bool(params.get("replace")),
                of=kind,
            ),
            "its requirements",
            keys=requirements_edit.TOUCHED,
            read_back=requirements_edit.read_back(requirement, target, instances or None),
        )
    except (requirements_edit.EditError, ValueError) as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    _invalidate_context(session, params)
    session.partcad.logging.info("Required of %s: %s" % (_qualified(package, name), said))
    return {"object": _qualified(package, name), "kind": kind, "changed": said}


def requirements_remove(session: "Session", params):
    """Take one requirement out of an object's declaration: ``pc req remove``.

    Addressed as 'requirements.add' addresses it. ``instances`` takes only those
    instances of an interface out, ``amounts`` only those amounts of a match. A
    feature a 'qual: sim:' entry or an analysis scenario names is refused unless
    ``with_references``, which takes it out of those as well.
    """
    from partcad import requirements_edit

    if _said_kind(params) == "package":
        edited = _edit_package_requirements(
            session,
            params,
            lambda declaration: requirements_edit.remove(
                declaration,
                params.get("requirement"),
                params.get("name"),
                with_references=bool(params.get("with_references")),
            ),
            "its requirements",
        )
        if edited is None:
            return None
        project, said = edited
        session.partcad.logging.info("No longer required of %s: %s" % (project.name, said))
        return {"object": project.name, "kind": "package", "changed": said}

    found = _requirement_object(session, params)
    if found is None:
        return None
    ctx, package, kind, name, _obj = found
    project = ctx.get_project(package)
    try:
        said = project.edit_object_declaration(
            kind,
            name,
            lambda declaration: requirements_edit.remove(
                declaration,
                params.get("requirement"),
                params.get("name"),
                instances=[str(instance) for instance in params.get("instances") or []] or None,
                amounts=list(params.get("amounts") or []) or None,
                with_references=bool(params.get("with_references")),
            ),
            "its requirements",
            keys=requirements_edit.TOUCHED,
            read_back=requirements_edit.read_back(
                params.get("requirement"), params.get("name"), params.get("instances") or None
            ),
        )
    except (requirements_edit.EditError, ValueError) as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    _invalidate_context(session, params)
    session.partcad.logging.info("No longer required of %s: %s" % (_qualified(package, name), said))
    return {"object": _qualified(package, name), "kind": kind, "changed": said}


# The kinds whose declaration 'describe.edit' writes: the ones with a Requirements tab, a package among them.
_DESCRIBED_KINDS = ("part", "assembly", "scene", "sketch", "software")
# And the kinds 'describe.object' reads besides: everything the IDE's Digital Thread shows by name.
_HEADED_KINDS = _DESCRIBED_KINDS + ("interface",) + _CMF_FLAGS


def _described(session: "Session", params, kinds=_DESCRIBED_KINDS):
    """(ctx, project, kind, declared name, full name) of what a 'describe.*' request is about; None when not loaded.

    ``kind: package``, or no ``object``, is the package ``package`` names, with
    the declared name None. An instance ('bracket;length=10') is its
    declaration's: what is described is what is written. A colour, a material
    or a finish is found only when ``kind`` says it is one: its name is no
    object's.
    """
    ctx = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    if _said_kind(params) == "package" or not params.get("object"):
        project = _package_of_request(ctx, pc, {"package": params.get("package")})
        assert project is not None
        return ctx, project, "package", None, project.name
    refusal = "A %s is not described here"
    _refuse_said_kind(params, kinds, refusal)
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, name = resolved
    kind = _resolve_kind(ctx, params, package, name, kinds, refusal)
    project = ctx.get_project(package)
    declared = _declared_name(name)
    if kind in _CMF_FLAGS:
        if project is None or not project.declares_cmf(kind, declared):
            raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), _qualified(package, name)))
    elif project is None or project.object_config(kind, declared) is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), _qualified(package, name)))
    return ctx, project, kind, declared, _qualified(package, declared)


def _description_not_editable(ctx: "Context", project: "Project", kind, declared):
    """Why 'describe.edit' would not write, or None when it would: where the object's requirements are not written either."""
    if kind == "package":
        return _package_not_editable(project)
    if kind not in _DESCRIBED_KINDS:
        return "%s is described in its declaration, by hand" % (
            "an interface" if kind == "interface" else "a %s" % kind
        )
    obj = _requirement_getters(ctx)[kind](_qualified(project.name, declared))
    return _requirements_not_editable(ctx, project.name, kind, declared, obj)


def _package_listing(project: "Project") -> dict:
    """A package as the listing of the package above it describes it, less what it declares: what it is, and where.

    Its sections -- every object it declares -- are left out: a listing of the
    package is what says those.
    """
    declared = project.config_obj if isinstance(project.config_obj, dict) else {}
    return {
        **{key: value for key, value in declared.items() if not isinstance(value, (dict, list))},
        "item_path": project.config_path if hasattr(project, "config_path") else None,
        "item_dir": project.config_dir if hasattr(project, "config_dir") else project.path,
    }


def _object_listing(ctx: "Context", project: "Project", kind, declared) -> dict:
    """One object as its package's listing describes it ('list.all'): its declaration, and the file it is made from."""
    if kind in _CMF_FLAGS:
        return _cmf_item(project, kind, declared)
    path = _qualified(project.name, declared)
    obj = (
        project.get_software(declared)
        if kind == "software"
        else ctx.get_interface(path) if kind == "interface" else _shape_of_kind(ctx, kind, path)
    )
    config = getattr(obj, "config", None)
    if not isinstance(config, dict):
        config = project.object_config(kind, declared) or {}
    file = getattr(obj, "path", None) if kind != "interface" else None
    return {**config, "item_path": os.path.join(project.config_dir, file) if file else None}


def describe_object(session: "Session", params):
    """What an object, or a package, is as its declaration says it: what the IDE's object header is drawn from.

    Not a CLI command. Of a part, an assembly, a scene, a sketch, an interface
    or software by its name; of a colour, a material or a finish when ``kind``
    says which; of a package with ``kind: package`` or with no ``object``.
    Answers ``{object, kind, name, package, type, config, declared_in, desc,
    images, editable}``:

    * ``name`` and ``package`` are the two halves of the path -- of a package,
      its own name and the package above it. ``type`` is the declaration's.
    * ``config`` is the declaration as the listing of its package describes it
      (``list.all``): what it says, and ``item_path``, the file it is made from
      where it has one. The same answer whether the object was opened from a
      listing or by name, which is what the header is asked here for.
    * ``declared_in`` is the ``partcad.yaml`` that declares it, or null.
    * ``desc`` and ``images`` are what the Requirements tab opens with.
      ``images`` is null for a kind whose declaration has none, and otherwise an
      entry per image declared: ``{path, mime, content}`` with the file as
      base64 -- a client of a daemon elsewhere has no file to read -- ``{path,
      url}`` for one that is an address, and ``{path, error}`` for a file that
      is not there, is no picture, or is too large to hand out whole. Left out
      (null) unless ``images`` is asked for, since the header has no use for them.
    * ``editable`` is null where 'describe.edit' would write, and otherwise
      says why it would not.

    Nothing is built.
    """
    from partcad import description

    found = _described(session, params, _HEADED_KINDS)
    if found is None:
        return None
    ctx, project, kind, declared, qualified = found
    if kind == "package":
        config = _package_listing(project)
        name = project.name
        # The package above it, which is the root for one directly under it and nothing for the root.
        above = project.name.rstrip("/").rpartition("/")[0]
        package = None if project.name == "//" else above if above.strip("/") else "//"
    else:
        try:
            config = _object_listing(ctx, project, kind, declared)
        except JsonRpcError:
            raise
        except Exception as e:  # pylint: disable=broad-except
            raise JsonRpcError(USAGE_ERROR, "%s cannot be read: %s" % (qualified, e)) from e
        name = declared
        package = project.name
    said = description.read(config, kind)
    directory = getattr(project, "config_dir", None)
    images = said[description.IMAGES]
    if images is not None and params.get("images"):
        images = [description.image_data(directory, image) for image in images]
    elif images is not None:
        images = [{"path": image} for image in images]
    config_path = getattr(project, "config_path", None)
    return {
        "object": qualified,
        "kind": kind,
        "name": name,
        "package": package,
        "type": config.get("type") if isinstance(config.get("type"), str) else None,
        "config": config,
        "declared_in": config_path if config_path and os.path.isfile(config_path) else None,
        "desc": said[description.DESC],
        "images": images,
        "editable": _description_not_editable(ctx, project, kind, declared),
    }


def describe_edit(session: "Session", params):
    """Write an object's, or a package's, ``desc:`` and ``images:`` into its declaration.

    Not a CLI command: the Requirements tab's Description and Images. ``desc``
    is the text, and null or empty takes the key out; ``images`` is the whole
    list, files named relative to the package or addresses, and empty takes the
    key out. One that is not sent is left as it is. ``attach`` is files to
    copy into the package first, each ``{name, content}`` with the file as
    base64: an image picked from outside the package, which is written under
    ``images/`` of the package (a name taken there by other bytes gets a number)
    and added to the list. Written as 'requirements.add' writes -- the comments
    of the file kept -- and the package is read again. Answers ``{object, kind,
    changed, attached}``, ``attached`` the names the files were written under.
    """
    from partcad import description

    found = _described(session, params)
    if found is None:
        return None
    ctx, project, kind, declared, qualified = found
    why = _description_not_editable(ctx, project, kind, declared)
    if why is not None:
        raise JsonRpcError(USAGE_ERROR, "The description of %s cannot be changed: %s" % (qualified, why))
    changes = {key: params.get(key) for key in description.TOUCHED if key in params}
    directory = getattr(project, "config_dir", None)
    attach = params.get("attach") or []
    if not isinstance(attach, list) or not all(
        isinstance(each, dict) and isinstance(each.get("name"), str) and isinstance(each.get("content"), str)
        for each in attach
    ):
        raise JsonRpcError(USAGE_ERROR, "'attach' is a list of files, each {name, content}")
    if attach and not description.takes_images(kind):
        raise JsonRpcError(USAGE_ERROR, "%s has no 'images:' to attach a file to" % qualified)
    attached: list = []
    # The files this request wrote, to take back if the declaration is then not written.
    written: list = []

    def edit(declaration):
        # Under the package's edit lock, and of the declaration as the file has
        # it now: the list a file is added to is the one being written, not the
        # one this context read a while ago, which another request may have
        # added to since.
        if attach:
            if description.IMAGES not in changes:
                changes[description.IMAGES] = description.read(declaration, kind)[description.IMAGES] or []
            for each in attach:
                name, created = _attach_image(directory, each["name"], each["content"])
                attached.append(name)
                if created is not None:
                    written.append(created)
            changes[description.IMAGES] = list(changes[description.IMAGES] or []) + attached
        return description.edit(declaration, kind, changes, directory)

    try:
        # The lock is held from the copy to the cleanup, not only for the write
        # ('editing' is taken again inside it by the same thread): a request on
        # another context that finds this one's new file, and declares it, then
        # does so after this edit is written or after its file is gone again.
        with project._editing():
            try:
                if kind == "package":
                    said = project.edit_package_declaration(
                        edit, "its description", keys=description.TOUCHED, read_back=description.read_back(changes)
                    )
                else:
                    assert declared is not None
                    said = project.edit_object_declaration(
                        kind,
                        declared,
                        edit,
                        "its description",
                        keys=description.TOUCHED,
                        read_back=description.read_back(changes),
                    )
            except BaseException:
                # Nothing was declared, so nothing is left behind, whatever stopped it:
                # a file nobody names in the package is one nobody knows to remove.
                for path in written:
                    _detach_image(path)
                raise
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    except OSError as e:
        raise JsonRpcError(USAGE_ERROR, "The file could not be written: %s" % (e.strerror or e)) from e
    # Written behind the context's back, as 'copy.object' writes.
    ctx.reload_packages([project.name])
    _invalidate_context(session, params)
    session.partcad.logging.info("Described %s: %s" % (qualified, said))
    return {"object": qualified, "kind": kind, "changed": said, "attached": attached}


def _attach_image(directory, name: str, content: str) -> tuple:
    """Write one attached file into the package at 'directory': (the name it is declared by, the file written).

    Under 'description.ATTACHED_DIR'. A file of that name with these very bytes
    is the file already attached, and nothing is written (None); one with other
    bytes keeps its name, and this one gets a number.

    Nothing is written through a link. The directory has to be the package's
    own -- a link to somewhere else is refused -- and a name that is a link,
    dangling or not, is a name that is taken: the file is created only where
    nothing is, and never by following what is there.
    """
    import base64
    import binascii

    from partcad import description

    if not directory:
        raise ValueError("The package has no directory to copy a file into")
    base = os.path.basename(name.replace("\\", "/"))
    if not base or base in (".", ".."):
        raise ValueError("'%s' is not the name of a file" % name)
    try:
        data = base64.b64decode(content, validate=True)
    except (binascii.Error, ValueError) as e:
        raise ValueError("The file '%s' did not arrive whole: %s" % (name, e)) from e
    root = os.path.realpath(directory)
    folder = os.path.join(root, description.ATTACHED_DIR)
    if os.path.islink(folder) or (os.path.lexists(folder) and not os.path.isdir(folder)):
        raise ValueError(
            "'%s' of the package is not a directory of its own, so no file is copied into it" % description.ATTACHED_DIR
        )
    os.makedirs(folder, exist_ok=True)
    # The directory is opened once, not followed if it is a link, and every file
    # is looked at and made through that: one swapped for a link after the look
    # above is not the one written into. Where the system has no such handle
    # (Windows), the path is what there is.
    handle = None
    if os.open in os.supports_dir_fd and os.stat in os.supports_dir_fd and os.unlink in os.supports_dir_fd:
        try:
            handle = os.open(folder, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0))
        except OSError as e:
            raise ValueError(
                "'%s' of the package is not a directory of its own, so no file is copied into it"
                % description.ATTACHED_DIR
            ) from e
    try:
        return _attach_into(folder, handle, base, data)
    finally:
        if handle is not None:
            os.close(handle)


def _detach_image(path: str) -> None:
    """Take back a file '_attach_image' wrote, where it wrote it and nowhere else.

    Through the directory itself, opened without following a link, as the file
    was made: a directory swapped for a link since is not the one the file is
    in, and a file of that name wherever the link leads is not this one. Where
    the system has no such handle (Windows), the path is what there is.
    """
    folder, name = os.path.split(path)
    try:
        if os.open in os.supports_dir_fd and os.unlink in os.supports_dir_fd:
            handle = os.open(folder, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0))
            try:
                os.unlink(name, dir_fd=handle)
            finally:
                os.close(handle)
        else:
            os.remove(path)
    except OSError:
        pass


def _attach_into(folder: str, handle, base: str, data: bytes) -> tuple:
    """'_attach_image', once the directory is had: by 'handle' where there is one, by its path 'folder' otherwise."""
    import stat

    from partcad import description

    def at(candidate):
        return (candidate, {"dir_fd": handle}) if handle is not None else (os.path.join(folder, candidate), {})

    stem, extension = os.path.splitext(base)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    for count in range(0, 1000):
        candidate = base if count == 0 else "%s-%d%s" % (stem, count, extension)
        path = os.path.join(folder, candidate)
        declared_as = "%s/%s" % (description.ATTACHED_DIR, candidate)
        where, through = at(candidate)
        try:
            found = os.stat(where, follow_symlinks=False, **through)
        except FileNotFoundError:
            found = None
        if found is not None:
            # A link, dangling or not, and anything that is not a file: a name that is taken.
            if not stat.S_ISREG(found.st_mode):
                continue
            try:
                descriptor = os.open(
                    where, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), **through
                )
            except OSError:
                continue
            with os.fdopen(descriptor, "rb") as fp:
                if fp.read() != data:
                    continue
            return declared_as, None
        try:
            descriptor = os.open(where, flags, 0o644, **through)
        except FileExistsError:
            # Made between the look and the write: another name.
            continue
        try:
            with os.fdopen(descriptor, "wb") as fp:
                fp.write(data)
        except BaseException:
            # Half a file is not left where nobody declares it: the caller only
            # takes back the files it was told of.
            try:
                os.unlink(where, **through)
            except OSError:
                pass
            raise
        return declared_as, path
    raise ValueError("Too many files are called '%s' in '%s'" % (base, folder))


def _package_of_request(ctx: "Context", pc, params):
    """The package a package-level request names: '--package', or the package of the object it names."""
    package = params.get("package") or "."
    if params.get("object"):
        resolved = _resolve_object(ctx, pc, params)
        if resolved is None:
            return None
        package = resolved[0]
    else:
        package = ctx.resolve_package_path(package)
    project = ctx.get_project(package)
    if project is None:
        raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % package)
    return project


@_in_workshop
def qual_report(session: "Session", params):
    """Every check ``pc qual test <object>`` runs on one object and, with ``verify``, its verdict.

    What the IDE's Qualification tabs are drawn from -- Basic, Topology and Other,
    each asking for its own ``subtypes``: one line per check, in the order they
    run, each with its subtype, its verdict, what it said, what it left behind to
    be looked at -- the assembly the interference check puts together of two
    parts that overlap, the faces a part has no tolerance on -- the report an
    external tool wrote, and what the check is and how to act on it (see
    ``partcad.qual.report`` and ``partcad.qual.catalog``). Without ``verify``
    nothing is run: the list, with the checks that do not apply saying why, which
    is cheap enough to draw the tab with while the rest are running.

    The checks are run as ``pc qual test <object>`` runs them, through the same cache,
    so a verdict here and one on the command line are the same verdict. An
    assembly or a scene is staged first, as every request that builds one is.

    And, with ``verify``, recorded as ``pc qual test <object>`` records them: the
    qualification receipt of the object's package is written here too (see
    'partcad.qual.receipt'), so the receipt holds what the IDE's tabs found as
    well as what the command line did.
    """
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    getters = {
        "part": ctx.get_part,
        "assembly": ctx.get_assembly,
        "scene": ctx.get_scene,
        "sketch": ctx.get_sketch,
        "interface": ctx.get_interface,
    }
    refusal = "'%s' is not a kind of object 'pc qual test' tests"
    _refuse_said_kind(params, getters, refusal)
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, name = resolved
    path = _qualified(package, name)
    kind = _resolve_kind(ctx, params, package, name, getters, refusal)
    obj = getters[kind](path)
    if obj is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))

    from partcad.qual import report

    subtypes = _subtypes(params)
    verify = bool(params.get("verify"))
    if verify and kind in ("assembly", "scene"):
        _stage_subassemblies(session, ctx, obj)
    from partcad.qual import receipt as qual_receipt

    async def report_async():
        results = await report.run_async(ctx, obj, verify=verify, subtypes=subtypes)
        if verify:
            # In the same loop, as 'qual.run' writes its receipt: what an
            # object is made of is read off the shapes the checks prepared.
            recorder = qual_receipt.Recorder()
            qual_receipt.record_results(recorder, obj, results)
            await qual_receipt.write_async(ctx, recorder)
        return results

    with pc.logging.Process("Qual", package, name):
        results = asyncio.run(report_async())
    return report.to_dict(path, kind, results, verify, subtypes)


def qual_add(session: "Session", params):
    """Declare a qualification of one object: ``pc qual add``.

    Writes ``<object>.qual.<subtype>.<name>`` into the object's package: a check
    a plugin supplies (``path`` names the plugin), a scenario of the object's
    ``multibody:`` (``subtype`` ``multibody``, or ``sim`` as it was called, ``path``
    naming the engine, or left out for the configured one: written as
    ``<object>.multibody.<name>``, whichever it was asked as), or the parameters of a built-in
    check (``name`` is the check's, and there is no ``path``). Every
    other key of ``entry`` is written beside them as it is. An entry of that
    name that is there already is refused unless ``replace``. A plugin's check is
    resolved before anything is written, so that a declaration naming a plugin
    that is not there, or one of another subtype, is refused here rather than
    reported by the next run.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    from partcad.qual import config as qual_config
    from partcad.qual import plugin as qual_plugin
    from partcad.qual import registry as qual_registry

    subtype = (_subtypes({"subtypes": params.get("subtype") or qual_config.OTHER}) or (qual_config.OTHER,))[0]
    multibody = subtype == qual_config.SIM
    name = params.get("name")
    if not name or not isinstance(name, str):
        raise JsonRpcError(USAGE_ERROR, "a qualification needs a name")
    entry = dict(params.get("entry") or {})
    path = params.get("path")
    if multibody and qual_config.PATH in entry:
        # As the entry of a 'qual: sim:' would have it.
        path = path or entry[qual_config.PATH]
        del entry[qual_config.PATH]
    if path:
        entry[pc.cae.IMPLEMENTATION if multibody else qual_config.PATH] = path

    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    getters = {
        "part": ctx.get_part,
        "assembly": ctx.get_assembly,
        "scene": ctx.get_scene,
        "sketch": ctx.get_sketch,
    }
    refusal = "'%s' is not a kind of object that is qualified"
    _refuse_said_kind(params, getters, refusal)
    kind = _resolve_kind(ctx, params, package, object_name, getters, refusal)
    package_obj: Optional["Project"] = ctx.get_project(package)
    if package_obj is None:
        raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % package)

    builtin = qual_registry.builtin_names(subtype)
    if multibody:
        from partcad_utils import cae_kinds

        if not cae_kinds.takes(_MULTIBODY, kind):
            raise JsonRpcError(USAGE_ERROR, cae_kinds.not_asked_of(_MULTIBODY, kind))
        if any(each == name for each, _entry in qual_config.simulations(package_obj.object_config(kind, object_name))):
            if not params.get("replace"):
                raise JsonRpcError(USAGE_ERROR, "'%s' is declared already: say '--replace' to replace it" % name)
    elif path:
        if name in builtin:
            raise JsonRpcError(USAGE_ERROR, "'%s' is a built-in check; give the plugin's check another name" % name)
        try:
            impl = qual_plugin.resolve_plugin(ctx, package, path)
        except qual_plugin.QualPluginError as e:
            raise JsonRpcError(USAGE_ERROR, "The check '%s' %s" % (name, e))
        declared_subtype = impl.config.get("subtype") or qual_config.OTHER
        if declared_subtype != subtype:
            raise JsonRpcError(
                USAGE_ERROR,
                "The plugin '%s' supplies a check of the '%s' subtype, not '%s'" % (path, declared_subtype, subtype),
            )
    elif name not in builtin:
        raise JsonRpcError(
            USAGE_ERROR,
            "'%s' is not a built-in check of the '%s' subtype (%s); name the plugin that runs it with '--path'"
            % (name, subtype, ", ".join(builtin) or "there are none"),
        )

    if not package_obj.add_qual_config(
        kind,
        object_name,
        qual_config.MULTIBODY if multibody else subtype,
        name,
        entry,
        replace=bool(params.get("replace")),
    ):
        raise JsonRpcError(USAGE_ERROR, "Nothing was written: the reason is reported above")
    _invalidate_context(session, params)
    pc.logging.info(
        "Declared '%s: %s' on %s"
        % (
            qual_config.MULTIBODY if multibody else "%s: %s" % (qual_config.SECTION, subtype),
            name,
            _qualified(package, object_name),
        )
    )
    return {"object": _qualified(package, object_name), "kind": kind, "subtype": subtype, "name": name, "entry": entry}


@_in_workshop
def cae_analyze(session: "Session", params):
    """Run the scenarios of one CAE analysis a part declares, and return each one's model and findings.

    Backs ``pc cae fea``, ``pc cae dynamic``, ``pc cae thermal``, ``pc cae
    cfd`` and ``pc cae warpage``; ``analysis`` says which. The part declares its boundary conditions in
    a section named after the analysis, as a map of named scenarios (``fea:
    <name>:``, see ``partcad.cae``), and every one of them is run, one after
    another -- or only the one ``scenario`` names, which is ``pc cae fea -f`` and
    what the IDE's analysis tabs ask for, one scenario at a time. The
    implementation is whatever ``implementation`` -- or, failing that, the
    scenario's own ``implementation:``, or the caller's user configuration --
    names, as ``<package>:<file type>``. What the part is remade as before it
    is meshed is ``remesh`` -- a remesh plugin's full name, parameters and all,
    or ``{plugin, with}``, or ``false`` for none (``pc cae fea --remesh`` and
    ``--no-remesh``, the IDE's "Remeshed with") -- or, absent, the scenario's
    own ``remesh:`` (see ``partcad.cae_remesh``); each entry says which it was,
    under ``remesh``.

    Each model is written to ``<part>.<analysis>.<scenario>.<extension>`` beside
    the package, as it stands: which format that is, and whether it is 2D or 3D,
    is the implementation's decision and PartCAD does not convert it. ``inline``
    asks for its bytes to come back as well (an attachment, or base64 for a
    client that reads none: see ``partcad_utils.framing``), which is what the
    IDE's tabs need -- a webview has no file system in reach, so a model it
    cannot be handed is a model it cannot draw. What comes back is the model to
    draw: the whole result, or -- with ``section``, a box as ``inspect.object``
    takes one -- the result cut to it, from the volume a result drawn through
    ``cae_support`` keeps, without running the solver again, or as the surface it
    is, hollow, when it keeps none. ``sectionable`` says whether the model can be
    cut at all, ``solid`` whether a cut shows the inside of the part, and
    ``section_error`` why the model sent is whole (see
    ``partcad.cae.client_model_async``). A glTF, whole or cut, is sent as a ``.glb``
    holding everything it draws, since a webview may fetch nothing -- not even
    a ``data:`` URI. The file beside the package is the whole result either
    way, so a section is refused without ``inline``.

    The answer is the one ``qual.simulate`` gives for a part's simulations: an
    entry per scenario under ``analyses``, each carrying ``error`` -- the
    sentence that says why it produced no answer, or null -- and how many there
    were and how many failed, with every finding of every scenario under
    ``findings`` as well, tagged with its scenario, which is what ``pc cae
    --json`` prints. One scenario's failure is that entry's and does not stop
    the next: somebody fixing one wants to know about the others now.

    Each entry carries what its implementation ``measurements`` -- and, as
    ``results``, the rows a client shows them in: a label and a value, a range
    or a list of values, in a unit (see ``partcad.cae.results``) -- and, where
    the scenario states a ``validation:``, what that made of them (see
    ``partcad.cae.validate``) -- a validation that does not hold is listed among
    the findings too -- and ``ok``, the scenario's verdict by the rule
    ``pc qual test`` judges it by (``partcad.cae.judge``). The answer's ``ok`` is
    every entry's.

    A ``cfd`` scenario with ``domain: around`` may be a sweep: its measurements
    are then lists, and ``points`` has an entry for each point it was asked at -
    its name (``point``: ``yaw=45``), what that is (``at``), its own
    measurements, ``results``, ``quality`` and findings, and its model. The
    entry's own model is the first point's, or that of the one ``point`` names,
    which is what the IDE asks for as another is looked at; every point is
    answered either way, and each of them from the cache once it has been solved.

    ``warpage`` has no scenarios and needs no section: it is asked of any part
    printed on a filament printer, as the scenario ``default``, and its entry
    carries ``features`` -- each face and edge, how far out it is, its tolerance
    and whether it is ``within`` it, worst first -- with the ``tolerance``, a
    ``summary`` and the ``process`` it was solved under. A run of it can take
    hours, so ``stored`` asks only for what it last answered to this very
    question: an entry with ``not_run`` set, and no error, where there is nothing
    yet. No other analysis takes it.

    What is refused as a ``USAGE_ERROR`` is what leaves nothing to run: an
    analysis PartCAD does not run, a part that is not there, a part that
    declares no such section or one that cannot be read, and a ``scenario`` the
    section does not declare. Each carries the sentence that says which.

    Behind a server (``session.policy``), an ``inline`` run that names no
    ``output_dir`` writes nothing beside the package: it is what a viewer may ask
    for, and a viewer changes nothing in the workspace. It runs in a directory of
    this process's, and its answer names no file.
    """
    if session.policy is None or not params.get("inline") or params.get("output_dir"):
        return _cae_analyze(session, params)
    pc = session.ensure_partcad()
    staging_dir = pc.records.make_staging("partcad-cae-")
    try:
        return _cae_analyze(session, params, staging_dir)
    finally:
        pc.records.remove_staging(staging_dir)


def _cae_analyze(session, params, staging_dir=None):
    """``cae.analyze``, its models written into 'staging_dir' - the caller's to remove - where it is given."""
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    analysis = params.get("analysis")
    if analysis not in pc.cae.ANALYSES:
        raise JsonRpcError(
            USAGE_ERROR,
            "Unknown analysis '%s'. PartCAD runs: %s" % (analysis, ", ".join(pc.cae.ANALYSES)),
        )
    section = _section(params)
    if analysis == _MULTIBODY:
        # A run in a world: no model to cut, to colour or to keep, and pictures
        # of it instead.
        with pc.records.holding():
            return _cae_multibody(session, ctx, pc, params, named=staging_dir is None)
    if section is not None and not params.get("inline"):
        # The file on disk is the whole result, which is what 'pc cae' names;
        # a cut is only ever what is sent back.
        raise JsonRpcError(USAGE_ERROR, "A section cuts the model sent back with the answer: ask with 'inline'")
    if params.get("stored") and analysis != pc.cae.WARPAGE:
        raise JsonRpcError(USAGE_ERROR, "Only the '%s' analysis is asked for what it last answered" % pc.cae.WARPAGE)

    from partcad import warpage

    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    path = _qualified(package, object_name)

    shape = _cae_subject(ctx, path, params, analysis)

    try:
        scenarios = pc.cae.of_shape(shape, analysis)
        if not scenarios:
            raise pc.cae.CaeConfigError(
                warpage.nothing_to_run(shape, path)
                if analysis == pc.cae.WARPAGE
                else "%s declares no '%s:' section, so there is nothing to analyse" % (path, analysis)
            )
        if params.get("scenario"):
            scenarios = [pc.cae.choose(scenarios, params["scenario"], path, analysis)]
    except pc.cae.CaeConfigError as e:
        # "This part says nothing about FEA", "what it says does not parse" and
        # "it has no scenario of that name" are all answers, and all are what
        # the command prints.
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    # What it declares is asked of it as it is really made.
    shape = _as_made(ctx, shape, path)

    # '--impl-param': which of them are for this analysis, as written. Whether
    # each is one the implementation declares is asked of each scenario's, since
    # a scenario may name its own (see 'Shape.analyze_async').
    try:
        impl_params = impl_params_mod.for_analysis(params.get(impl_params_mod.REQUEST_KEY), analysis, strict=True)
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e

    entries = []
    # The whole model of each entry, where it is known already: a section is
    # cut from the result the run before it sent back - a copy held for it, by
    # its path, never its bytes (review N1).
    contents = []
    with pc.logging.Process(analysis.upper(), package, object_name):
        for scenario in scenarios:
            # A safe point (see 'cancellation'): between one solver run and the next.
            cancellation.check()
            run = _cae_run_key(ctx, path, analysis, scenario.name, params)
            kept = _kept_cae_result(session, run) if section is not None else None
            if kept is not None:
                entries.append(kept[0])
                contents.append(kept[1])
                continue
            # The run is known by what was asked ('_cae_run_key' above), so that a
            # directory made for this answer alone does not make it another run.
            asked = params if staging_dir is None else {**params, "output_dir": staging_dir}
            entries.append(
                asyncio.run(_cae_scenario_async(ctx, pc, shape, path, analysis, scenario, asked, impl_params))
            )
            contents.append(None)

    for entry, content, scenario in zip(entries, contents, scenarios):
        if entry["error"] is not None or entry.get("not_run"):
            # Nothing on screen to cut any more: the result before it is not this run's.
            _forget_cae_result(session, _cae_run_key(ctx, path, analysis, scenario.name, params))
            continue
        # The legend of 5.1, as a picture of the run says it: what the Analysis
        # tabs show beside the model, so that the tab and 'pc cae render' cannot
        # say two things of one run.
        entry["legend"] = _analysis_legend(pc, ctx, shape, path, analysis, _modelled(scenario, entry), entry)
        if "point" in entry:
            # A flow around the object, whose answer alone says which point it is
            # of - none, of one that is no sweep. What it is asked under lands on
            # no port, so 'boundary' does not say it: as a requirement's
            # conditions are held to it.
            from partcad import scenario_conditions

            under = asyncio.run(scenario_conditions.conditions_of(ctx, shape, scenario))
            entry["asked_under"] = [each.to_dict() for each in under]
        if staging_dir is not None:
            # Of each point of a sweep as well as of the entry, below.
            for point in entry.get("points") or ():
                point["filepath"] = None
        if params.get("inline") and entry.get("filepath") is None and content is None:
            # Solved, with no model to hand back - why was said (review K2): the
            # findings are the answer, and there is nothing on screen to cut.
            _forget_cae_result(session, _cae_run_key(ctx, path, analysis, scenario.name, params))
            entry["content"] = None
        elif params.get("inline"):
            run = _cae_run_key(ctx, path, analysis, scenario.name, params)
            filepath = entry["filepath"]
            if staging_dir is not None:
                # Gone by the time the answer is read, and no path of the workspace.
                entry["filepath"] = None
            try:
                if content is None:
                    # A copy of the whole model, held for the sections the tab
                    # asks of it next: copied, never read here (review N1).
                    content = _hold_cae_model(pc, filepath, entry.get("extension"), session, ctx)
                    _keep_cae_result(session, run, entry, content)
            except OSError as e:
                # Nor is the model kept for it from a run before this one.
                _forget_cae_result(session, run)
                # The findings are still worth having: an implementation that
                # reported them and then failed to leave the model where it said
                # it would has answered the more important half of the question.
                pc.logging.warning("Failed to read the %s model back: %s" % (analysis.upper(), e))
                entry["content"] = None
            else:
                # Whole, or cut to the section asked for, and whether it can be
                # cut at all: what the analysis tab's section sliders are
                # enabled by - made by a drawing process, and handed out from
                # the file it wrote (see 'partcad.cae.client_model_async').
                entry.update(_client_model(pc, ctx, shape, content, entry.get("extension"), section))
        if not params.get("json"):
            named = None if entry.get("legacy") else entry["scenario"]
            pc.logging.info(
                warpage.report(path, entry)
                if analysis == pc.cae.WARPAGE
                else pc.cae.findings_report(
                    path,
                    analysis,
                    entry["findings"],
                    scenario=named,
                    validated=bool(entry.get(pc.cae.VALIDATION)),
                    # Said as warnings as the run was answered: the summary under
                    # them does not say nothing was found (review G8).
                    unreported=len(entry.get("unreported") or ()),
                )
            )
            if entry.get("points"):
                pc.logging.info(pc.cae.points_report(analysis, named, entry["points"]))
            elif entry.get("asked_under") and not entry.get(pc.cae.VALIDATION):
                # Worked out here, so no solver has said it; a 'validation:' says it below.
                rows = pc.cae.numbers_line(entry.get(pc.cae.RESULTS_KEY))
                pc.logging.info("%s: %s" % (pc.cae.titled(analysis, named), rows))
            if entry.get(pc.cae.VALIDATION):
                pc.logging.info(
                    pc.cae.validation_report(
                        path,
                        analysis,
                        entry[pc.cae.VALIDATION],
                        entry.get(pc.cae.MEASUREMENTS_KEY) or {},
                        entry.get("implementation") or "the implementation",
                        scenario=named,
                    )
                )
            if entry.get("quality"):
                pc.logging.info(
                    "%s: how good that answer is, as %s says: %s"
                    % (
                        pc.cae.titled(analysis, named),
                        entry.get("implementation") or "its implementation",
                        ", ".join(
                            "%s %s%s"
                            % (
                                row["name"],
                                "%.4g" % row["value"] if isinstance(row["value"], float) else row["value"],
                                " " + row["unit"] if row["unit"] else "",
                            )
                            for row in entry.get("quality_rows") or []
                        ),
                    )
                )
            if staging_dir is not None:
                pass
            elif entry.get("points"):
                for point in entry["points"]:
                    pc.logging.info(
                        "%s model at %s: %s"
                        % (pc.cae.titled(analysis, named), point["point"], point.get("filepath") or "none")
                    )
            elif entry.get("filepath"):
                pc.logging.info("%s model: %s" % (pc.cae.titled(analysis, named), entry["filepath"]))
            else:
                # Why there is none was said as the run was answered, once (review N9).
                pc.logging.info("%s model: none" % pc.cae.titled(analysis, named))

    failed = [entry for entry in entries if entry["error"] is not None]
    findings = [dict(finding, scenario=entry["scenario"]) for entry in entries for finding in entry["findings"]]
    result = {
        "object": path,
        "analysis": analysis,
        "analyses": entries,
        "findings": findings,
        "total": len(entries),
        "failed": len(failed),
        # What the CLI exits non-zero on, said once here rather than derived
        # from the list by every caller: each scenario's verdict, which is its
        # 'validation:' where it states one and its findings where it does not
        # (see 'partcad.cae.judge') -- a finding is what the user asked about,
        # unless the part said what it is held to instead.
        "ok": not failed and all(entry["ok"] for entry in entries),
    }
    if len(entries) == 1:
        # The one scenario's model where a client written before there were
        # scenarios reads it, which is the whole of what it asked for.
        (entry,) = entries
        for key in (
            "implementation",
            "filepath",
            "extension",
            "measurements",
            "results",
            "quality",
            "quality_rows",
            "validation",
            "boundary",
            "scale",
            "bar",
            "choices",
            "legend",
            "content",
            "scenario",
            "sectionable",
            "solid",
            "section",
            "section_error",
            "features",
            "tolerance",
            "summary",
            "process",
            "not_run",
        ):
            if key in entry:
                result[key] = entry[key]
    return result


def _cae_multibody(session: "Session", ctx: "Context", pc, params, named=True):
    """'cae.analyze' of 'multibody': each scenario of an object placed in its world and run.

    Answered as every analysis is - an entry per scenario under ``analyses``,
    each with its verdict (``ok``, and ``validation`` with its criteria) - and an
    entry carries the state the run began and ended in (``before``, ``after``),
    everything the engine returned (``result``) and where its pictures are
    (``snapshots``, ``video``), instead of a model. With ``inline`` it carries
    them as bytes too, as ``qual.simulate`` does (``images``, ``recording``), and
    where they were taken from (``viewport``); ``pictures`` false leaves them out.
    ``view``, ``viewport_origin`` and ``viewport_up`` take them from elsewhere.

    ``named`` false names no file: whoever asked is on another machine, and has
    them as bytes ('cae_analyze', behind a server).

    It is the run, and no qualification: ``pc qual test`` is what holds an object
    to its scenarios and writes its receipt.
    """
    import asyncio

    from partcad import simulation as pc_simulation

    analysis = _MULTIBODY
    for option in ("section", "remesh", "stored"):
        if params.get(option):
            raise JsonRpcError(
                USAGE_ERROR, "'%s' is of an analysis of a solid, and '%s' runs a world" % (option, analysis)
            )
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    path = _qualified(package, object_name)
    shape = _cae_subject(ctx, path, params, analysis)
    scenarios = pc_simulation.of_shape(shape)
    if not scenarios:
        raise JsonRpcError(
            USAGE_ERROR,
            "%s declares no '%s:' section, so there is nothing to simulate" % (path, analysis),
        )
    if params.get("scenario"):
        try:
            scenarios = [pc.cae.choose(scenarios, params["scenario"], path, analysis)]
        except pc.cae.CaeConfigError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
    try:
        impl_params = impl_params_mod.for_analysis(params.get(impl_params_mod.REQUEST_KEY), analysis, strict=True)
        pictures = pc.output.as_flag(params["pictures"], "pictures") if params.get("pictures") is not None else True
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    viewport = _viewport(params)

    entries = []
    asked: dict = {"viewport": viewport} if viewport else {}
    budget = _export_budget(ctx) if params.get("inline") else None
    with pc.logging.Process(analysis.upper(), package, object_name):
        for scenario in scenarios:
            # A safe point (see 'cancellation'): between one run and the next.
            cancellation.check()
            entry = asyncio.run(
                _cae_scenario_async(
                    ctx,
                    pc,
                    shape,
                    path,
                    analysis,
                    scenario,
                    {key: value for key, value in params.items() if key != "output_dir"},
                    impl_params,
                    **asked,
                )
            )
            run = entry.pop(pc_simulation.RUN_KEY, None)
            if run is not None and params.get("inline"):
                _inline_run(pc, ctx, run, entry, budget, pictures=pictures)
            if not named and entry["error"] is None:
                entry.update(snapshots={}, video=None)
            entries.append(entry)
            if entry["error"] is None and not params.get("json"):
                title = pc.cae.titled(analysis, entry["scenario"])
                verdict = entry.get(pc.cae.VALIDATION)
                pc.logging.info(
                    "%s: %s ran%s"
                    % (
                        path,
                        title,
                        (
                            ""
                            if verdict is None
                            else ", and its 'validation' %s" % ("holds" if verdict["holds"] else "does not hold")
                        ),
                    )
                )
                for line in _validation().criteria_lines(verdict):
                    pc.logging.info("\t%s" % line)
                for moment, where in (entry.get("snapshots") or {}).items():
                    pc.logging.info("%s: %s: %s" % (title, moment, where))
                if entry.get("video"):
                    pc.logging.info("%s: video: %s" % (title, entry["video"]))
    failed = [entry for entry in entries if entry["error"] is not None]
    return {
        "object": path,
        "analysis": analysis,
        "analyses": entries,
        "findings": [dict(finding, scenario=entry["scenario"]) for entry in entries for finding in entry["findings"]],
        "total": len(entries),
        "failed": len(failed),
        "ok": not failed and all(entry["ok"] for entry in entries),
    }


# How many scenarios' whole results a session keeps to cut sections from.
CAE_RESULTS_KEPT = 4
CAE_RESULTS_KEPT_IN_ALL = 32


def _analysis_legend(pc, ctx: "Context", shape: "Shape", path, analysis, scenario, entry) -> list:
    """The rows of the legend of 5.1 of one scenario's answer, composed as 'cae.render' composes a picture's.

    Its scale is the one the model in the answer is coloured by ('scale'), where
    PartCAD drew it; none for a model the implementation drew itself, whose
    legend says the verdict and the findings. A legend that cannot be composed
    is said and left out: it is no reason to lose the run.
    """
    implementation = str(entry.get("implementation") or "")
    package, _, format_name = implementation.rpartition(":")
    try:
        project = ctx.get_project(package) if package and format_name else None
        label = (
            _implementation_label(pc, project, format_name, pc.output.CAE)
            if project is not None
            else implementation or "the implementation"
        )
        return result_legend(pc, ctx, shape, path, analysis, scenario, entry, label, scale=entry.get("scale"))
    except Exception as e:  # pylint: disable=broad-except
        pc.logging.warning("%s: %s: the legend could not be composed: %s" % (path, scenario.name, e))
        return []


# A number of each context's own, for as long as it lives: 'id()' is given to
# another object once this one has gone, and contexts come and go.
_CONTEXT_NUMBERS: "weakref.WeakKeyDictionary[Any, int]" = weakref.WeakKeyDictionary()
_NUMBERS = itertools.count(1)
_NUMBERING = threading.Lock()


def _number_of(ctx) -> int:
    with _NUMBERING:
        number = _CONTEXT_NUMBERS.get(ctx)
        if number is None:
            number = _CONTEXT_NUMBERS[ctx] = next(_NUMBERS)
        return number


def _modelled(scenario, entry):
    """The scenario as the model of 'entry' is of it: the point of its sweep that model is of, or itself."""
    points = entry.get("points") or ()
    shown = entry.get("point") or (points[0]["point"] if points else None)
    return next((one for one in scenario.at_points() if one.point == shown), scenario) if shown else scenario


def _cae_run_key(ctx: "Context", path, analysis, scenario, params):
    """Which run of a scenario a result is the answer to: whatever 'cae.analyze' runs it with, but its section.

    '--impl-param' among it: a section of a result solved on another mesh is
    not a section of this one.
    """
    import json

    given = impl_params_mod.for_analysis(params.get(impl_params_mod.REQUEST_KEY), analysis)
    return (
        _number_of(ctx),
        path,
        analysis,
        scenario,
        params.get("implementation") or None,
        params.get("output_dir") or None,
        json.dumps(given, sort_keys=True, default=str) if given else None,
        # The remesh asked for, as it was asked: another remesh is another
        # mesh, and a section of that is not a section of this one.
        json.dumps(params.get("remesh"), sort_keys=True, default=str) if params.get("remesh") is not None else None,
        # The point of a sweep whose model it is: each is another run's.
        params.get("point") or None,
        # What it is made on, and what of it is bought: a print is another
        # shape on another printer (see '_in_workshop').
        json.dumps([params.get("tools"), params.get("bvb")], sort_keys=True, default=str),
    )


# This process's directory of model copies ('_models_directory'): its path, and
# what holds it in use while the process lives.
_MODELS: dict[str, Any] = {"directory": None, "held": None}
_MODELS_LOCK = threading.Lock()


def sweep_held_models(pc, parent) -> tuple:
    """Remove from 'parent' every process's directory of model copies that no process holds: '(removed, in use)'.

    A directory nobody holds is a process's that ended without removing it
    ('workspace.HELD_MODELS_DIR'); one held is a live process's, and is left.
    Nothing below 'parent' is reached through a link ('records.removed_unless_in_use').
    """
    try:
        entries = os.listdir(parent) if os.path.isdir(parent) and not os.path.islink(parent) else []
    except OSError:
        entries = []
    stems = sorted(
        {
            entry[: -len(pc.records.LOCK_SUFFIX)] if entry.endswith(pc.records.LOCK_SUFFIX) else entry
            for entry in entries
        }
    )
    own = _MODELS["directory"]
    removed, in_use = [], []
    for stem in stems:
        directory = os.path.join(parent, stem)
        if own is not None and os.path.abspath(directory) == os.path.abspath(own):
            continue
        try:
            (removed if pc.records.removed_unless_in_use(directory) else in_use).append(stem)
        except OSError as e:
            pc.logging.debug("The model copies in %s could not be removed: %s" % (directory, e))
    if removed:
        pc.logging.debug(
            "Removed %d directory(ies) of model copies processes that ended left in %s" % (len(removed), parent)
        )
    return removed, in_use


def adopt_daemon_directory(session: "Session", wdir) -> None:
    """Say that 'session' is the daemon whose directory is 'wdir', and remove the model copies a daemon before it left.

    Asked as the daemon starts, before anything is served: a daemon is one
    per workspace (its lock), so what is not held there now is a process's
    that has ended.
    """
    import partcad as pc
    from partcad_utils import workspace

    session.daemon_directory = wdir
    sweep_held_models(pc, workspace.held_models_dir(wdir))
    # And the cache entries a process killed while it stored them left beside
    # them, which nothing else ever removes (review G5 of the D re-check).
    from partcad import cache_backend_files
    from partcad_utils.user_config import user_config

    state_dir = getattr(user_config, "internal_state_dir", None)
    if state_dir:
        count, size = cache_backend_files.sweep_partial(os.path.join(state_dir, "cache"))
        if count:
            pc.logging.debug("Removed %d partial cache entry(ies), %d bytes, processes that ended left" % (count, size))


def _models_directory(pc, session: "Session", ctx: "Context") -> Optional[str]:
    """This process's own directory of model copies, held in use while it lives - made, the first time, after removing
    what processes that ended left beside it (review R5 of the N re-check).

    Under the daemon's directory where 'session' is a daemon's
    ('adopt_daemon_directory'), and under its workspace's otherwise; in the
    system's temporary directory only where the state directory cannot be had.
    """
    import contextlib
    import secrets

    from partcad_utils import workspace

    with _MODELS_LOCK:
        own = _MODELS["directory"]
        if own is not None and os.path.isdir(own):
            return own
        state_dir = getattr(getattr(ctx, "user_config", None), "internal_state_dir", None)
        root = getattr(ctx, "root_path", None)
        wdir = getattr(session, "daemon_directory", None)
        if wdir is None and not (state_dir and root):
            # A context that cannot say its workspace or its state directory:
            # the temporary directory, as before.
            return None
        try:
            if wdir is None:
                # A directory of the workspace's, made as the launcher makes
                # one; no socket is bound in it here.
                assert state_dir and root
                workspace.prepare_user_dir(state_dir, for_socket=False)
                wdir = workspace.workspace_dir(root, state_dir)
            parent = workspace.held_models_dir(wdir)
            sweep_held_models(pc, parent)
            directory = os.path.join(parent, "%d-%s" % (os.getpid(), secrets.token_hex(4)))
            held = contextlib.ExitStack()
            held.enter_context(pc.records.hold(directory))
            try:
                os.makedirs(directory, mode=0o700, exist_ok=True)
            except BaseException:
                held.close()
                raise
        except (OSError, workspace.EndpointError) as e:
            pc.logging.debug("The model copies are kept in the temporary directory: %s" % e)
            return None
        _MODELS.update(directory=directory, held=held)
        return directory


def _release_models_directory(pc) -> None:
    """Remove this process's directory of model copies, as it ends: its hold let go first, so that it can go."""
    with _MODELS_LOCK:
        directory, held = _MODELS["directory"], _MODELS["held"]
        _MODELS.update(directory=None, held=None)
    if held is None:
        return
    held.close()
    try:
        pc.records.removed_unless_in_use(directory)
    except OSError:
        pass


def _hold_cae_model(pc, filepath, extension, session: Optional["Session"] = None, ctx: Optional["Context"] = None):
    """A copy of the model at 'filepath' in a directory PartCAD holds: its path ('records.HeldFile'), the bytes copied
    from file to file and never held here (review N1).

    In this process's own directory of copies ('_models_directory'), where a
    process that ends without removing it leaves it to be found and removed.
    """
    home = _models_directory(pc, session, ctx) if session is not None and ctx is not None else None
    held = pc.records.make_staging("partcad-model-", directory=home)
    name = "model." + str(extension or "glb").lower()
    try:
        with open(filepath, "rb") as source, pc.records.create_in(held, name) as target:
            shutil.copyfileobj(source, target)
    except BaseException:
        pc.records.remove_staging(held)
        raise
    path = pc.records.held_file(os.path.join(str(held), name))
    # Where no directory is held by a descriptor (Windows), 'held_file' answers
    # the bare path, and the copy has to carry its directory all the same:
    # '_release_cae_model' removes what a copy carries, and a bare path carried
    # nothing, so on Windows every copy stayed in the temporary directory.
    return path if getattr(path, "held", None) is not None else _HeldModel(path, held)


class _HeldModel(str):
    """The path of a model copy, carrying the directory '_hold_cae_model' made for it, where no descriptor holds it."""

    held: Any

    def __new__(cls, path, held):
        self = super().__new__(cls, path)
        self.held = held
        return self


def _client_model(pc, ctx: "Context", shape: "Shape", model, extension, section) -> dict:
    """What 'cae.analyze' answers of a model: 'content', a file handed out from where a drawing process wrote it - read
    by nobody here - and whether it can be cut, as 'cae.client_model_async' says.

    The file is opened as it is made an attachment ('framing.FileAttachment'),
    so the directory it was written in is gone by the time the answer is sent;
    one object, however many keys of the answer name it, so that it crosses
    once.
    """
    directory = pc.records.make_staging("partcad-client-")
    try:
        answer = asyncio.run(
            pc.cae.client_model_async(ctx, shape, model, extension, os.path.join(str(directory), "client.glb"), section)
        )
        written = answer.pop("path", None)
        handle = pc.records.open_written(written) if written else None
        answer["content"] = None if handle is None else framing.FileAttachment(handle)
        return answer
    finally:
        pc.records.remove_staging(directory)


def _release_cae_model(pc, model) -> None:
    """Remove the directory a model was held in ('_hold_cae_model')."""
    held = getattr(model, "held", None)
    if held is not None:
        pc.records.remove_staging(held)


# The sessions holding a model copy ('_keep_cae_result'), whose copies go as this
# process ends: on disk, unlike the bytes a session held before, they would
# otherwise outlive the daemon.
_HOLDING = weakref.WeakSet()


def let_go_of_held_models() -> None:
    """Remove every model copy this process keeps, as it ends."""
    sessions = list(_HOLDING)
    if not sessions and _MODELS["held"] is None:
        # Nothing held - and nothing to import at exit: the process that only
        # started the daemon ends here too, with no PartCAD loaded, and an
        # import while the interpreter shuts down fails noisily (review N11).
        return
    import partcad as pc

    for session in sessions:
        with session.cae_results_lock:
            kept = list(session.cae_results.values())
            session.cae_results.clear()
        for _entry, model in kept:
            _release_cae_model(pc, model)
    _release_models_directory(pc)


atexit.register(let_go_of_held_models)


def _release_kept(results, lock) -> None:
    """Remove every model copy in a session's 'cae_results': as the session is collected, or as this process ends."""
    with lock:
        kept = list(results.values())
        results.clear()
    if not kept:
        # Nothing to import for: see 'let_go_of_held_models'.
        return
    import partcad as pc

    for _entry, model in kept:
        _release_cae_model(pc, model)


def _keep_cae_result(session: "Session", run, entry, content) -> None:
    """Remember the whole model a run sent back, and its entry as the run answered it, as the last of 'run'.

    A section is a view of the result on screen, so it is cut from that one, as
    it is - not from a run made afresh for it, which is a whole solve again for
    every slider let go wherever the artifact cache cannot read the result back
    (a part with ``cache: false``, a cache turned off or emptied), and which may
    not even be the same result. 'content' is a copy of the model, held by its
    directory ('_hold_cae_model'): a path, never the bytes (review N1).
    """
    import partcad as pc

    dropped = []
    if session not in _HOLDING:
        _HOLDING.add(session)
        # And as the session goes, whenever that is: a session let go before the
        # process ends is out of '_HOLDING' by then, and what it kept would stay
        # in the temporary directory (review G10 of the D re-check).
        weakref.finalize(session, _release_kept, session.cae_results, session.cae_results_lock)
    with session.cae_results_lock:
        replaced = session.cae_results.get(run)
        if replaced is not None and replaced[1] is not content:
            dropped.append(replaced[1])
        session.cae_results[run] = (dict(entry), content)
        session.cae_results.move_to_end(run)
        # So many for each context: in a daemon that serves several, one person's
        # results are not the ones another's make room for.
        of_this = [key for key in session.cae_results if key[0] == run[0]]
        for key in of_this[:-CAE_RESULTS_KEPT]:
            dropped.append(session.cae_results.pop(key)[1])
        while len(session.cae_results) > CAE_RESULTS_KEPT_IN_ALL:
            dropped.append(session.cae_results.popitem(last=False)[1][1])
    for model in dropped:
        _release_cae_model(pc, model)


def _forget_cae_result(session: "Session", run) -> None:
    import partcad as pc

    with session.cae_results_lock:
        kept = session.cae_results.pop(run, None)
    if kept is not None:
        _release_cae_model(pc, kept[1])


def _kept_cae_result(session: "Session", run):
    """The entry and the whole model the last of 'run' sent back, or None when it is not kept."""
    with session.cae_results_lock:
        kept = session.cae_results.get(run)
        if kept is None:
            return None
        session.cae_results.move_to_end(run)
    entry, content = kept
    return dict(entry), content


def _cae_remesh_asked(pc, scenario, asked):
    """The full name of what a run of 'scenario' is remeshed with, as 'asked' (a run's 'remesh') says; None for none.

    Absent (None), the scenario's own; false or an empty name, none. A run's
    that cannot be read is spelled as it was written -- a mapping as its JSON
    -- beside the error its run then reports, so that it does not read as none.
    """
    if asked is None:
        return scenario.remesh.name if scenario.remesh is not None else None
    if asked is False or (isinstance(asked, str) and not asked.strip()):
        return None
    remesh = pc.cae.cae_remesh.lenient(asked)
    if remesh is not None:
        return remesh.name
    if isinstance(asked, str):
        return asked.strip()
    import json

    return json.dumps(asked, sort_keys=True, default=str)


# What of an entry of 'cae.analyze' is of all the points of a sweep, whichever
# one's model it holds. The rest is that point's: its model, what that is drawn
# from, and how good its answer is.
_OF_EVERY_POINT = ("findings", "measurements", "results", "notes", "unreported", "units")


async def _cae_scenario_async(
    ctx: "Context",
    pc,
    shape: "Shape",
    path,
    analysis,
    scenario,
    params,
    impl_params=None,
    record=False,
    kept_files=None,
    draw_model=True,
    viewport=None,
) -> dict:
    """One scenario's run, as its entry of 'cae.analyze': what it produced, or why it produced nothing.

    Every failure is said in the log as it is caught, by the report the command,
    the check and the IDE's tab all say for it -- which implementation was asked,
    what it said, and which machine it did not work on -- so that ``pc cae
    fea``, ``pc qual test -f fea`` and the FEA tab tell a user the same thing about
    the same machine.
    """
    from partcad import warpage

    named = None if scenario.legacy else scenario.name
    entry = {
        "object": path,
        "analysis": analysis,
        "scenario": scenario.name,
        "desc": scenario.desc,
        "legacy": scenario.legacy,
        "implementation": params.get("implementation") or scenario.implementation,
        # What the part is remade as before it is meshed, as this run asks:
        # its own remesh over the scenario's, a 'false' one meaning none. A run
        # that answers says what it used, over this; one that fails says this.
        "remesh": _cae_remesh_asked(pc, scenario, params.get("remesh")),
        "filepath": None,
        "extension": None,
        "findings": [],
        "measurements": {},
        # What was measured as the rows a client shows it in (see 'partcad.cae.results').
        "results": [],
        # How good those are, as the implementation says, and as rows too.
        "quality": {},
        "quality_rows": [],
        "validation": None,
        "boundary": [],
        "error": None,
        "ok": False,
    }
    try:
        result = await shape.analyze_async(
            ctx,
            analysis,
            implementation=params.get("implementation") or None,
            output_dir=params.get("output_dir") or None,
            scenario=scenario.name,
            # Only when there are any, so that a shape that predates them is asked as it always was.
            **({"impl_params": impl_params} if impl_params else {}),
            # An export reads the files the run kept, which a cached answer may
            # not hold; a render reads the model alone, which it always holds.
            **({"kept_files": True} if (record if kept_files is None else kept_files) else {}),
            # The run's remesh over the scenario's: a name or '{plugin, with}',
            # or false (or '') for none. Absent, or null, the scenario decides.
            **({"remesh": params["remesh"]} if params.get("remesh") is not None else {}),
            # A render draws its own model from the record: the run's is not
            # drawn as well (review N13).
            **({"draw_model": False} if not draw_model else {}),
            **({"stored": True} if params.get("stored") else {}),
            **({"viewport": viewport} if viewport else {}),
            # What reads one record is about one point of a sweep, and runs no other.
            **({"point": scenario.point} if record and scenario.point else {}),
        )
    except warpage.NotRun:
        # Not a failure: there is nothing to show yet, and whether to start a
        # run that can take hours is the user's to say.
        entry["not_run"] = True
        return entry
    except pc.cae.CaeConfigError as e:
        # The scenario is wrong: the sentence names it, and is what the tab
        # prints where the model would have been.
        entry["error"] = str(e)
    except pc.runtime.SandboxUnavailable as e:
        # No sandbox to run the analysis in is the same answer as an
        # implementation that was asked and could not run: the part has no
        # result, and the machine is why. Reported the way 'pc qual test' reports
        # it, with both remedies.
        entry["error"] = pc.cae.dysfunction_report(
            path,
            analysis,
            params.get("implementation") or scenario.implementation or "the configured implementation",
            e,
            remedy=pc.cae.NO_RUNTIME_REMEDY,
            scenario=named,
        )
    except pc.cae.CaeFailed as e:
        # The implementation was asked and did not deliver. Reported as
        # `Shape.analyze_async()` wrote it.
        entry["error"] = str(e)
    except Exception as e:
        # Raised before the implementation was asked: it could not be resolved
        # -- not a dependency, misspelt, a package that did not load. Wrong
        # wherever the package is opened, and this scenario's alone: the next
        # may name another one.
        entry["error"] = "%s: the %s implementation could not be resolved: %s" % (
            path,
            pc.cae.titled(analysis, named),
            e,
        )
    else:
        # Where the run's record is is this machine's, and no client's to be
        # told (specification 20): kept only for 'cae.export', which reads it.
        kept_at = result.pop(RECORD_KEY, None)
        for point in result.get("points") or ():
            point.pop(RECORD_KEY, None)
        entry.update(result)
        if params.get("point") and not record:
            # The model of the point asked for, over what was answered of all of them.
            chosen = [point for point in entry.get("points") or () if point["point"] == params["point"]]
            if chosen:
                entry.update({key: value for key, value in chosen[0].items() if key not in _OF_EVERY_POINT})
        # A validation that does not hold is listed among the findings, where a
        # reader looks for what to act on: what '--json' prints, and what the
        # IDE's tab shows under the model.
        finding = pc.cae.validation_finding(entry.get(pc.cae.VALIDATION))
        if finding is not None:
            entry["findings"] = list(entry["findings"]) + [finding]
        entry["legacy"] = scenario.legacy
        if record:
            entry[RECORD_KEY] = kept_at
        entry["error"] = None
        # This scenario's verdict, said once here by the rule 'pc qual test'
        # judges it by, so that no client works it out from the findings: under
        # a 'validation:' the implementation's findings do not decide.
        entry["ok"] = pc.cae.judge(entry)
        return entry
    pc.logging.error(entry["error"])
    return entry


# Where a run's record is, under the key 'Shape.analyze_async' answers it with:
# this machine's to read, and no client's to be told. A copy of
# 'partcad.records.KEY', held to it by a test.
RECORD_KEY = "record"


class _ExportBudget:
    """What one export may still hand out, in bytes: its 'exportMaxSize', less what it has handed out.

    A file handed out is sent from its file, read as it is written
    ('partcad_utils.framing.FileAttachment'), so the daemon holds none of them
    whole; a client reads a whole frame before it writes it, though, so the sum
    of an export's files is still what is bounded, across all its runs, and
    asked of the file system before any of them is handed out.
    """

    def __init__(self, limit, whose=None):
        self.limit = limit
        self.used = 0
        # Who set the limit that holds, as a refusal names it: this daemon's
        # configuration, or the client's smaller one sent with the request.
        self.whose = whose or (
            "'exportMaxSize', or PC_EXPORT_MAX_SIZE, as the PartCAD service was started with - a request may ask "
            "for less"
        )


def _export_budget(ctx: "Context") -> _ExportBudget:
    """How much one export may read into memory: this daemon's own 'exportMaxSize', or less where the request asks.

    The memory is the daemon's, so the limit is too - read from the
    configuration it was started with, not from the one a client sends with
    its request ('ctx.user_config', which is the client's): a client's larger
    'PC_EXPORT_MAX_SIZE' took a daemon started without one to three gigabytes.
    A request may ask for less, and never for more.
    """
    from partcad_utils import user_config as own
    from partcad_utils.user_config import EXPORT_MAX_SIZE

    limit = getattr(own.user_config, "export_max_size", None) or EXPORT_MAX_SIZE
    asked = getattr(getattr(ctx, "user_config", None), "export_max_size", None)
    if asked and asked < limit:
        return _ExportBudget(
            asked,
            "'exportMaxSize', or PC_EXPORT_MAX_SIZE, as the client asked for with this request - the PartCAD "
            "service would hand out up to %s" % _size_text(limit),
        )
    return _ExportBudget(limit)


def _size_text(size) -> str:
    """'size' bytes as a refusal says it: '2.0 GB (2147483648 bytes)'."""
    for unit, scale in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if size >= scale:
            return "%.1f %s (%d bytes)" % (float(size) / scale, unit, size)
    return "%d bytes" % size


def _record_gone(pc, record, where) -> bool:
    """Whether a run's record cannot be handed out - replaced while the run had it, or since - said once if so.

    The record is read through the directory the run opened ('records.Opened'),
    wherever its path points by then; but a path that no longer names that
    directory is a record somebody swapped, and nothing of it is handed out.
    """
    if record is None or (isinstance(record, pc.records.Opened) and not record.still_there()):
        pc.logging.error("%s: its record was replaced since the run opened it, so nothing of it is handed out" % where)
        return True
    return False


def _exported_run(pc, record, layout, where, budget):
    """One run's export as a client is answered with it, the files read from 'record' as 'records.open_kept' opens them.

    '{"stem", "whole", "files": [{"name", "content"}]}' (and "model", the name
    the run's model has beside it, which a client does not write over): bytes,
    never a path - the daemon may be on another machine, so a file crosses as
    its content (specification 20), and a client that reads no attachments is
    sent base64 under the same key (see 'partcad_utils.framing'). A file that
    is not a regular file reached through no link by the time it is opened, or
    that changes size while it is read, is left out and said; None where
    nothing is left.

    Every file is opened, and its size asked of the file system, before any is
    handed out: a run whose files would take the export over 'budget' is
    refused, as a USAGE_ERROR naming the size and the setting, with nothing of it
    read. A file is handed out as the descriptor this opened, read as the answer
    is written ('framing.FileAttachment'), never into this process's memory: what
    a client is sent is that file, as many bytes as it held when it was opened.
    """
    from partcad_utils import framing

    opened = []
    handed = False
    try:
        with pc.records.one_wait():
            for name, held in layout["files"]:
                handle = pc.records.open_kept(record, held)
                if handle is None:
                    pc.logging.warning(
                        "%s: '%s' is not handed out: it is no longer a regular file reached through no link"
                        % (where, held)
                    )
                    continue
                opened.append((name, held, handle, pc.records.size_of(handle)))
        size = sum(length for _, _, _, length in opened)
        if budget.used + size > budget.limit:
            raise JsonRpcError(
                USAGE_ERROR,
                "%s: the files to hand out are %s%s, more than the %s an export may hand out (%s): nothing of them is read"
                % (
                    where,
                    _size_text(size),
                    ", after %s already read for this export" % _size_text(budget.used) if budget.used else "",
                    _size_text(budget.limit),
                    budget.whose,
                ),
            )
        files = []
        for name, held, handle, length in opened:
            content = framing.FileAttachment(handle)
            if content.size != length:
                # Measured as it was opened, and not that size now: one that
                # changed since is not handed out half old and half new.
                pc.logging.warning("%s: '%s' is not handed out: it changed while it was read" % (where, held))
                content.close()
                continue
            files.append({"name": name, "content": content})
        if not files or (not layout["whole"] and len(files) != 1):
            return None
        budget.used += sum(item["content"].size for item in files)
        answer = {key: layout[key] for key in ("stem", "whole", "model") if key in layout}
        answer["files"] = files
        handed = True
        return answer
    finally:
        if not handed:
            for _, _, handle, _ in opened:
                handle.close()


def _close_handed(answers) -> None:
    """Close every file the export answers 'answers' hand out from a descriptor: answers nobody will be sent.

    A file handed out is held open until the answer is written
    ('framing.FileAttachment'). Dropped instead, it stayed open until it was
    collected - and the error that dropped it holds every answer of the
    request in its traceback for as long as the error is kept. On Windows a
    file that is open cannot be written over or removed, so the next run over
    it - the same export asked again with a larger limit - failed with "being
    used by another process" (CI, Windows, Python 3.15).
    """
    from partcad_utils import framing

    for answer in answers:
        if not isinstance(answer, dict):
            continue
        for item in answer.get("files") or []:
            content = item.get("content") if isinstance(item, dict) else None
            if isinstance(content, framing.FileAttachment):
                content.close()


@contextlib.contextmanager
def _closed_if_refused(exports):
    """What the runs already in 'exports' hand out, closed when the request ends in an error rather than an answer.

    A later run over the budget, a cancellation between two runs, or any
    other error: none of what is in 'exports' is sent then (see '_close_handed').
    """
    try:
        yield exports
    except BaseException:
        _close_handed(exports)
        raise


def _export_type_problem(pc, fmt):
    """The refusal of an export type that is no type's name, or None."""
    if not fmt:
        return "Name the type of file to export with '-t'"
    from partcad_utils import exported_names

    reason = exported_names.kind_problem(fmt)
    if reason is not None:
        return "%r is no type of a kept file: %s" % (fmt, reason)
    return None


class _MultibodyOnly(Exception):
    """What an export, a render or a listing with no analysis named comes to for an object that declares multibody alone."""


def _as_multibody(pc, params, unasked=False):
    """A 'cae.export', a 'cae.render' or an 'output.formats' about an object's multibody, as the 'qual.sim.*' one it is.

    Which is the same run, answered with the same files under the same names:
    ``analyses`` naming 'multibody' alone, ``scenario`` the one to run, exactly,
    ``implementation`` the engine and ``kind`` what the object is. None for a
    request about anything else, unless 'unasked' says that is what one naming
    no analysis came to ('_MultibodyOnly'). With another analysis it is refused:
    a run's files, its moments and its options are of no analysis of a solid.
    """
    asked = [analysis for analysis in params.get("analyses") or () if analysis]
    if not unasked:
        if _MULTIBODY not in asked:
            return None
        if len(asked) > 1:
            raise JsonRpcError(USAGE_ERROR, "'%s' is asked for on its own: what it leaves is a run" % _MULTIBODY)
    if params.get("point"):
        raise JsonRpcError(USAGE_ERROR, "'--point' is one of a sweep ('cfd:'); a run in a world has none")
    left_out = ("analyses", "scenario", "implementation", "kind", impl_params_mod.REQUEST_KEY)
    mapped = {key: value for key, value in params.items() if key not in left_out}
    if params.get("scenario"):
        mapped.update(filter=params["scenario"], exact=True)
    if params.get("implementation"):
        mapped["plugin"] = params["implementation"]
    kind = _said_kind(params)
    mapped.update(assembly=kind == "assembly", scene=kind == "scene")
    try:
        given = impl_params_mod.for_analysis(params.get(impl_params_mod.REQUEST_KEY), _MULTIBODY, strict=bool(asked))
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    if given:
        mapped[impl_params_mod.REQUEST_KEY] = given
    return mapped


def _requested_analyses(pc, shape: "Shape", path, params, doing="export") -> list:
    """The analyses a 'cae.export' or a 'cae.render' asks for: the ones it names, each declared, or every one declared.

    'warpage' is had by every part printed on a filament printer, declared or
    not, and is a run of hours: one that is not declared is only what is asked
    for by its name. So is 'multibody' of an object that declares another as
    well; of one that declares nothing else it is what there is ('_MultibodyOnly').
    """
    from partcad import warpage

    declared, implied = [], []
    for analysis in pc.cae.ANALYSES:
        if analysis == _MULTIBODY:
            continue
        try:
            scenarios = pc.cae.of_shape(shape, analysis)
            if scenarios:
                (implied if all(scenario.implied for scenario in scenarios) else declared).append(analysis)
        except pc.cae.CaeConfigError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
    asked = [analysis for analysis in params.get("analyses") or () if analysis]
    unknown = [analysis for analysis in asked if analysis not in pc.cae.ANALYSES]
    if unknown:
        raise JsonRpcError(
            USAGE_ERROR, "Unknown analysis '%s'. PartCAD runs: %s" % (unknown[0], ", ".join(pc.cae.ANALYSES))
        )
    if not asked:
        if not declared and pc.cae.of_shape(shape, _MULTIBODY):
            raise _MultibodyOnly()
        if not declared:
            raise JsonRpcError(
                USAGE_ERROR,
                "%s declares no analysis, so there is nothing to %s%s"
                % (
                    path,
                    doing,
                    "".join(
                        "; it is analysed for %s when that is asked for by name ('--%s')" % (a, a) for a in implied
                    ),
                ),
            )
        return declared
    missing = [analysis for analysis in asked if analysis not in declared + implied]
    if missing == [pc.cae.WARPAGE]:
        raise JsonRpcError(USAGE_ERROR, warpage.nothing_to_run(shape, path))
    if missing:
        raise JsonRpcError(
            USAGE_ERROR,
            "%s declares no '%s:' section, so there is nothing to %s" % (path, missing[0], doing),
        )
    return asked


@_in_workshop
@_answering_said
def cae_export(session: "Session", params):
    """Hand out the files an analysis's run kept, of one type, byte for byte: ``pc cae export``.

    The subject is one scenario of one analysis of a part - every one the part
    declares, of every analysis ``analyses`` names (``--fea``, ``--dynamic``,
    ``--thermal``, ``--cfd``, ``--warpage``) or of all of them, narrowed to the scenario
    ``scenario`` names (``-f``). Each is run as ``pc cae <analysis>`` runs it -
    ``implementation`` and ``impl_params`` as there - or read back from the
    cache when nothing it depends on has changed, and what its implementation
    kept in its record of ``format`` (see 'partcad.records') is answered with:
    under ``exports``, one entry per run, with the stem its files are written
    under and each file's name and bytes (see '_exported_run' and
    'partcad_utils.exported_names', which a client composes the names it writes
    out of).

    An export judges nothing: a finding of the analysis is no failure of this,
    and its run's verdict is ``pc cae <analysis>``'s to give. A run that produced
    nothing is: it is said once, in the log, and named under ``failed``.

    Before anything runs, every run is held to what it can answer: its
    implementation resolves (as ``pc cae <analysis>`` resolves it, and is refused
    with the same sentence), takes the parameters ``impl_params`` gives it, and
    keeps the type - declared by its ``keeps:``; a type it does not keep is
    refused as a ``USAGE_ERROR`` naming the types it does (specification 8).
    With no analysis named, the runs whose implementations keep the type are
    exported and the others said at INFO; only when none does is it refused.
    Each point of a sweep (a ``cfd`` one, ``domain: around``) is a run of its
    own, with a record of its own, and is written under a name of its own -
    ``<part>.cfd.<scenario>.<point>`` - unless ``point`` names the one to write.
    A run that kept none of the type after all - one its implementation keeps,
    and that this run did not write or that none of can be handed out - has
    written nothing of what was asked for, which is a failure of the export: it
    is said once, with why, and named under ``failed``, and a client exits
    non-zero over it after writing what the others kept. No path on this
    machine is taken or returned (specification 20).
    """

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    fmt = params.get("format")
    refused = _export_type_problem(pc, fmt)
    if refused:
        raise JsonRpcError(USAGE_ERROR, refused)

    multibody = _as_multibody(pc, params)
    if multibody is not None:
        return qual_sim_export(session, multibody)
    try:
        resolved = _cae_runs(ctx, pc, params)
    except _MultibodyOnly:
        return qual_sim_export(session, _as_multibody(pc, params, unasked=True))
    if params.get("at") is not None:
        raise JsonRpcError(USAGE_ERROR, "'--at' is a moment of a run in a world ('--multibody'); an analysis has none")
    if resolved is None:
        return None
    package, object_name, path, shape, named_analyses, runs = resolved

    # Before anything runs: whether each run's implementation keeps the type at
    # all (specification 8).
    keeping, not_keeping = [], []
    for analysis, scenario, impl_params, named, project, format_name in runs:
        who = "'%s:%s'" % (project.name, format_name)
        declared = pc.records.declaration(project, format_name, pc.output.CAE)
        kept = pc.records.kept_declared(declared)
        if fmt in kept or fmt in WRITTEN_FROM_RESULT:
            # Kept by the solver, or written by PartCAD from its result: which
            # of the two is known once it has run ('_cae_export_run').
            keeping.append((analysis, scenario, impl_params, named))
        else:
            not_keeping.append((named, pc.records.not_kept(fmt, kept, who, pc.records.keeps_problem(declared))))
    if not_keeping and (named_analyses or not keeping):
        raise JsonRpcError(USAGE_ERROR, "%s: %s: %s" % (path, not_keeping[0][0], not_keeping[0][1]))
    for named, refusal in not_keeping:
        # No analysis asked for: the ones that keep it are exported.
        pc.logging.info("%s: %s: not exported: %s" % (path, named, refusal))

    exports = []
    budget = _export_budget(ctx)
    # What could not be run, named: a run that did not happen is no finding, and
    # the client exits non-zero over it once it has written what the others kept.
    # Its reason is in the log already, said once where it was caught.
    failed = []
    with pc.logging.Process("Export", package, object_name), _closed_if_refused(exports):
        for analysis, scenario, impl_params, named in keeping:
            # A safe point (see 'cancellation'): between one solver run and the next.
            cancellation.check()
            # The run's record is held in use until its files are read: 'pc
            # system prune' leaves it (see 'records.hold').
            with pc.records.holding():
                answer = _cae_export_run(
                    ctx, pc, shape, path, analysis, scenario, params, impl_params, named, object_name, fmt, budget
                )
            if answer is _FAILED:
                failed.append("%s: %s" % (path, named))
            else:
                exports.append(answer)
    return {"object": path, "format": fmt, "exports": exports, "failed": failed}


def _cae_runs(ctx: "Context", pc, params, doing="export", unloaded=None):
    """The runs a 'cae.export' or a 'cae.render' is about, each resolved before anything runs; None without a context.

    '(package, object name, path, shape, analyses named, runs)', a run being
    '(analysis, scenario, impl_params, named, project, format name)': every
    scenario the part declares of every analysis 'analyses' names (or of all of
    them), narrowed to 'scenario', with who answers it - resolved as 'pc cae
    <analysis>' resolves it, and refused with the same sentence - and the
    parameters '-I' gives it, checked against its declaration.

    'unloaded' is the list 'without_fetching()' names a package it did not
    fetch in ('output.formats'): a run whose implementation is one of them has
    the project None, rather than being refused.
    """
    from partcad import implementation_parameters

    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    path = _qualified(package, object_name)
    named_analyses = [analysis for analysis in params.get("analyses") or () if analysis]
    # Held to the one analysis asked for; several, or none, are each asked below
    # whether this object declares them.
    known = [analysis for analysis in named_analyses if analysis in pc.cae.ANALYSES]
    shape = _cae_subject(ctx, path, params, known[0] if len(known) == len(named_analyses) == 1 else None)
    analyses = _requested_analyses(pc, shape, path, params, doing)
    runs = []
    for analysis in analyses:
        try:
            scenarios = pc.cae.of_shape(shape, analysis)
            if params.get("scenario"):
                named = [scenario for scenario in scenarios if scenario.name == params["scenario"]]
                if not named and len(analyses) == 1:
                    # One analysis asked for: what it says of the name it does not know.
                    pc.cae.choose(scenarios, params["scenario"], path, analysis)
                scenarios = named
        except pc.cae.CaeConfigError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
        try:
            impl_params = impl_params_mod.for_analysis(
                params.get(impl_params_mod.REQUEST_KEY), analysis, strict=len(analyses) == 1
            )
        except ValueError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
        if doing != "list":
            # Each point of a sweep is a run of its own, with a record of its own.
            scenarios = _at_points(pc, scenarios, params.get("point") or None)
        runs.extend((analysis, scenario, impl_params) for scenario in scenarios)
    if not runs and params.get("point"):
        raise JsonRpcError(USAGE_ERROR, "%s has no point '%s' in %s" % (path, params["point"], ", ".join(analyses)))
    if not runs:
        raise JsonRpcError(
            USAGE_ERROR,
            "%s declares no scenario '%s' in %s" % (path, params.get("scenario"), ", ".join(analyses)),
        )
    if doing != "list":
        shape = _as_made(ctx, shape, path)

    # Before anything runs: who answers each run, and the parameters '-I' gives it.
    found = []
    for analysis, scenario, impl_params in runs:
        named = scenario.title
        before = len(unloaded) if unloaded is not None else 0
        try:
            project, format_name = shape._analysis_implementation(
                ctx, analysis, params.get("implementation") or None, declared=scenario.implementation
            )
            # As 'pc cae <analysis>' resolves it, so that a missing
            # implementation is refused with the sentence that command says.
            shape.analysis_getopts(ctx, analysis, format_name, ctx.get_project(package), None, project, None, scenario)
        except Exception as e:  # pylint: disable=broad-except
            if unloaded is not None and len(unloaded) > before:
                found.append((analysis, scenario, impl_params, named, None, None))
                continue
            raise JsonRpcError(USAGE_ERROR, "%s: %s: %s" % (path, named, e))
        who = "'%s:%s'" % (project.name, format_name)
        if impl_params:
            try:
                implementation_parameters.check(
                    implementation_parameters.declarations(project, format_name),
                    impl_params,
                    who.strip("'"),
                    error=ValueError,
                )
            except ValueError as e:
                raise JsonRpcError(USAGE_ERROR, "%s: %s: %s" % (path, named, e)) from e
        found.append((analysis, scenario, impl_params, named, project, format_name))
    return package, object_name, path, shape, named_analyses, found


def _at_points(pc, scenarios, point) -> list:
    """'scenarios' with each sweep as its points, or only the one named 'point' of whichever has it.

    One scenario asked for a point it has not is refused with the ones it has.
    """
    found, known = [], []
    for scenario in scenarios:
        each = scenario.at_points()
        known.extend(one.point for one in each if one.point is not None)
        found.extend(one for one in each if point is None or one.point == point)
    if not found and len(scenarios) == 1:
        raise JsonRpcError(
            USAGE_ERROR,
            "'%s:' has no point '%s'%s"
            % (
                scenarios[0].label,
                point,
                ": it has %s" % ", ".join("'%s'" % name for name in known) if known else ", and is no sweep",
            ),
        )
    return found


# A run that could not be made, as '_cae_export_run' answers it.
_FAILED = object()


# What PartCAD writes of an analysis's result itself, from its record, where
# the solver keeps none of it (11.4): a VTU, for ParaView - Elmer's own where
# it keeps one.
WRITTEN_FROM_RESULT = ("vtu",)


def _written_from_result(ctx: "Context", pc, shape: "Shape", record, manifest, fmt, stem, model, where, budget):
    """'fmt' written from the result 'record' holds, as an export's entry; None where it holds none, '_FAILED' on a refusal said.

    Written by a drawing process, not here (review K1): the result is copied
    into a staging directory, the process writes the VTU beside it - a step at
    a time, and no more bytes than the request has left to hand out, nor than
    a drawing may write ('drawMaxSize') - and its size is asked of the file
    system before anything of it is read into the answer.
    """
    with pc.records.staging("partcad-vtu-") as directory:
        result_path, unread = pc.records.result_copy(record, directory, manifest, limit=pc.cae.result_max_size(ctx))
        if result_path is None and unread is not None:
            pc.logging.error("%s: the run's result cannot be written as '%s': %s" % (where, fmt, unread))
            return _FAILED
        if result_path is None:
            return None
        target = os.path.join(directory, "result.%s" % fmt)
        try:
            prepared = asyncio.run(pc.cae.prepare_result_async(ctx, shape, fmt, result_path, target))
        except Exception as e:  # pylint: disable=broad-except
            pc.logging.error("%s: the run's result cannot be written as '%s': %s" % (where, fmt, e))
            return _FAILED
        for problem in prepared["problems"]:
            pc.logging.warning("%s: the run's result: %s" % (where, problem))
        refused = prepared["unread"] or prepared["error"]
        if refused is not None:
            pc.logging.error("%s: the run's result cannot be written as '%s': %s" % (where, fmt, refused))
            return _FAILED
        # Handed out from the descriptor opened now, read as the answer is
        # written ('_handed_out'): never whole in this process's memory.
        content = _handed_out(target)
        if content is None:
            pc.logging.error("%s: the run's result was written as no '%s'" % (where, fmt))
            return _FAILED
        size = len(content) if isinstance(content, bytes) else content.size
        try:
            _over_budget(budget, size, where, "a VTU of the result", then="it is not handed out")
        except JsonRpcError:
            if not isinstance(content, bytes):
                content.close()
            raise
    budget.used += size
    answer = {"stem": stem, "whole": False, "files": [{"name": "result.%s" % fmt, "content": content}]}
    if model:
        answer["model"] = model
    return answer


def _cae_export_run(
    ctx: "Context", pc, shape: "Shape", path, analysis, scenario, params, impl_params, named, object_name, fmt, budget
):
    """One scenario of a 'cae.export': its answer, or '_FAILED' where it could not run or handed out nothing of 'fmt'."""
    import asyncio

    entry = asyncio.run(_cae_scenario_async(ctx, pc, shape, path, analysis, scenario, params, impl_params, record=True))
    if entry["error"] is not None:
        return _FAILED
    if entry.get("not_run"):
        pc.logging.error("%s: %s: it has not been analysed yet, so there is nothing to export" % (path, named))
        return _FAILED
    record = entry.get(RECORD_KEY)
    if _record_gone(pc, record, "%s: %s" % (path, named)):
        return _FAILED
    manifest = pc.records.read(record)
    kept, problems = pc.records.files_of(record, manifest, fmt)
    stem = pc.records.stem_of(object_name, pc.cae.model_suffix(analysis, scenario))
    model = "%s.%s" % (stem, entry["extension"]) if entry.get("extension") else None
    layout = pc.records.exported(stem, fmt, kept, model=model) if kept else None
    answer = _exported_run(pc, record, layout, "%s: %s" % (path, named), budget) if layout else None
    if answer is None and not kept and fmt in WRITTEN_FROM_RESULT:
        # The solver keeps none: written by PartCAD from the result its record holds.
        answer = _written_from_result(
            ctx, pc, shape, record, manifest, fmt, stem, model, "%s: %s" % (path, named), budget
        )
        if answer is _FAILED:
            return _FAILED
    # Asked again once everything is read: a path swapped meanwhile is a record
    # nobody hands out, whatever the descriptor read.
    if _record_gone(pc, record, "%s: %s" % (path, named)):
        _close_handed([answer])
        return _FAILED
    for problem in problems:
        pc.logging.warning("%s: %s: not handed out: %s" % (path, named, problem))
    if answer is None:
        # Nothing of what was asked for: a failure of the export, said once,
        # here, with why.
        if not kept and fmt in WRITTEN_FROM_RESULT and not problems:
            pc.logging.error(
                "%s: %s: '%s' is written from the result a run's record holds, and '%s' wrote none - its solver "
                "hands over a coloured model, not its values - nor kept one"
                % (path, named, fmt, entry["implementation"])
            )
            return _FAILED
        pc.logging.error(
            "%s: %s: %s"
            % (path, named, pc.records.not_written(fmt, manifest["kept"], "'%s'" % entry["implementation"], problems))
        )
        return _FAILED
    # Neither None nor '_FAILED' by now: an export's answer.
    for item in cast(dict, answer)["files"]:
        pc.logging.info("%s: %s: %s" % (path, named, item["name"]))
    return answer


# ---------------------------------------------------------------------------
# Renders of a record: 'cae.render' and 'qual.sim.render'
# ---------------------------------------------------------------------------
#
# A picture of what a run left, drawn by a file type of '<domain>: render:'
# from the run's record (see 'partcad.record_render'): the run is made as 'pc
# cae <analysis>' and 'pc qual test --simulation' make it, or read back from
# the cache, and never made again for another viewpoint, size or style. The
# answer is the export's - one entry per run, '{stem, whole, files}' with each
# file's bytes - so that a client writes a render as it writes an export, and
# no path on the daemon's machine is taken or returned (specification 20).


def _said(value) -> str:
    """'value' as a request wrote it, for a sentence that refuses it: JSON, as it was sent."""
    import json

    try:
        return json.dumps(value)
    except (TypeError, ValueError):
        return repr(value)


def _is_time(value) -> bool:
    """Whether 'value' is a time in seconds as a request may write one: a number, or a number as text - never a flag."""
    if isinstance(value, bool):
        return False
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number) and number >= 0


def _check_record_render_params(params, names):
    """Refuse, as INVALID_PARAMS with a sentence each, what a render of a record cannot take as it was sent.

    A list where one name is asked ('format: ["png"]') was a -32603 "unhashable
    type", and 'at: true' was taken as one second and named the file
    'block.stays.True'. 'names' are the parameters naming one thing this method
    takes - the file type, and the scenario or the simulation.
    """
    for key, what in names:
        value = params.get(key)
        if value is not None and not isinstance(value, str):
            raise JsonRpcError(INVALID_PARAMS, "'%s' is %s, as a string, not %s" % (key, what, _said(value)))
    analyses = params.get("analyses")
    if analyses is not None and (not isinstance(analyses, list) or not all(isinstance(each, str) for each in analyses)):
        raise JsonRpcError(INVALID_PARAMS, "'analyses' is a list of analyses' names, not %s" % _said(analyses))
    at = params.get("at")
    if at is not None and at not in ("before", "after") and not _is_time(at):
        raise JsonRpcError(
            INVALID_PARAMS, "'at' is 'before', 'after' or a time in seconds, nought or more, not %s" % _said(at)
        )
    for key in ("from", "to"):
        if params.get(key) is not None and not _is_time(params[key]):
            raise JsonRpcError(
                INVALID_PARAMS, "'%s' is a time in seconds, nought or more, not %s" % (key, _said(params[key]))
            )


def _record_render_options(pc, params) -> dict:
    """The command line's layer of a record's render: only what the request says."""
    options = _render_options(pc, params)
    options.update(_video(params))
    if params.get("legend") is not None:
        try:
            if not pc.output.as_flag(params["legend"], "legend"):
                options["legend"] = False
        except ValueError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
    for key in ("at", "from", "to"):
        if params.get(key) is not None:
            options[key] = params[key]
    options.update(_result_options(params))
    return options


# What a picture of a result is asked to show beyond the run (5.1, 7.2): which
# field, over what range, how far deformed, and of which step or mode.
RESULT_OPTIONS = ("field", "range", "deformation", "step")


def _result_options(params) -> dict:
    """'--field', '--range', '--deformation' and '--step' as the request says them, each of the kind it is; a USAGE_ERROR otherwise."""
    options = {}
    field = params.get("field")
    if field is not None:
        if not isinstance(field, str) or not re.match(r"[A-Za-z][A-Za-z0-9_]{0,63}\Z", field):
            raise JsonRpcError(
                USAGE_ERROR, "'--field' names a field of the result, such as 'von_mises': not %r" % (field,)
            )
        options["field"] = field
    span = params.get("range")
    if span is not None:
        ok = isinstance(span, str) and (
            span in ("auto", "allowable") or re.match(r"\s*-?[0-9.eE+-]+\s*:\s*-?[0-9.eE+-]+\s*\Z", span)
        )
        if isinstance(span, (list, tuple)) and len(span) == 2:
            ok = all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in span)
            span = "%s:%s" % (span[0], span[1])
        if not ok:
            raise JsonRpcError(
                USAGE_ERROR, "'--range' is 'auto', 'allowable' or '<low>:<high>', not %r" % (params.get("range"),)
            )
        if span not in ("auto", "allowable"):
            assert isinstance(span, str)
            ends = span.split(":")
            low, high = (float(part) for part in ends)
            if not (math.isfinite(low) and math.isfinite(high)):
                raise JsonRpcError(USAGE_ERROR, "'--range %s' has an end that is no finite number" % span)
            if not low < high:
                raise JsonRpcError(
                    USAGE_ERROR,
                    (
                        (
                            "'--range %s' spans nothing: it is '<low>:<high>', its low end first - '%s:%s', perhaps"
                            % (span, ends[1].strip(), ends[0].strip())
                        )
                        if high < low
                        else "'--range %s' spans nothing: its two ends are the same" % span
                    ),
                )
            span = "%s:%s" % (low, high)
        options["range"] = span
    deformation = params.get("deformation")
    if deformation is not None:
        if (
            isinstance(deformation, bool)
            or not isinstance(deformation, (int, float))
            or not math.isfinite(deformation)
            or deformation < 0
        ):
            raise JsonRpcError(USAGE_ERROR, "'--deformation' is a factor, nought or more: not %r" % (deformation,))
        options["deformation"] = float(deformation)
    step = params.get("step")
    if step is not None:
        if isinstance(step, bool) or not isinstance(step, int) or step < 0:
            raise JsonRpcError(USAGE_ERROR, "'--step' is a step or a mode's number, nought or more: not %r" % (step,))
        options["step"] = step
    return options


class _NoSuchRender(JsonRpcError):
    """A record's render asked for a type no render of the record declares: an export type, or nobody's."""


# What only a render of a record reads: left out when a type asked as either
# verb turns out to be an export ('_either_export').
_RECORD_RENDER_ONLY = frozenset(
    {"view", "viewport_origin", "viewport_up", "turn", "section", "style", "background", "size", "quality"}
    | {"reproducible", "credit", "legend", "field", "range", "deformation", "step", "fps", "duration", "speed"}
    | {"preset", "from", "to", "codec", "live", "close_on_cancel", "keep_up", "either"}
)


def _either_export(params) -> dict:
    """A record's render request, asked as either verb ('either'), as the export of the type it names.

    What "Save to ..." sends for a type typed that names no entry of its list:
    taken as the hidden 'pc render -t' takes a type, by whichever verb declares
    it - the render where both do - rather than guessed by the client from the
    names it was listed (review T4 of stage 8 part B1).
    """
    return {key: value for key, value in params.items() if key not in _RECORD_RENDER_ONLY}


def _as_either(drawn, export):
    """The export of a type no render of a record declares ('either'); one that no run keeps either is refused with
    both lists - what the record draws and what it keeps - so that 'jpg' learns of 'jpeg' (the review of T, U5)."""
    try:
        return export()
    except JsonRpcError as kept:
        if kept.code != USAGE_ERROR or isinstance(kept, _NoSuchRender):
            raise
        raise JsonRpcError(USAGE_ERROR, "%s; nor is it a file kept: %s" % (drawn.message, kept.message)) from kept


def _record_impl(
    pc,
    ctx: "Context",
    domain,
    fmt,
    shape: "Shape",
    declaration,
    params,
    impl_project=None,
    impl_name=None,
    analysis=None,
):
    """The render type 'fmt' of a record, layered; refused as a USAGE_ERROR that lists the types there are."""
    from partcad import record_render

    name, named_package = pc.output.split_format(shape.project_name, fmt)
    named_project = None
    if named_package is not None:
        named_project = ctx.get_project(named_package)
        if named_project is None:
            raise JsonRpcError(USAGE_ERROR, "The package implementing '%s' is not found: %s" % (name, named_package))
    options_project = None
    if params.get("options_package"):
        options_project = ctx.get_project(ctx.resolve_package_path(params["options_package"]))
        if options_project is None:
            raise JsonRpcError(USAGE_ERROR, "The package %s is not found" % params["options_package"])
    try:
        impl = record_render.getopts(
            ctx,
            domain,
            name,
            shape,
            declaration,
            impl_project=impl_project,
            impl_name=impl_name,
            named_project=named_project,
            options_project=options_project,
            analysis=analysis,
        )
    except record_render.NotDeclared as e:
        raise _NoSuchRender(USAGE_ERROR, str(e)) from e
    except record_render.RenderError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    return impl


def _say_unread(pc, impl: "Implementation", options, where) -> dict:
    """Say, once, each option asked for that the render type 'impl' reads not, as it is typed; 'options' without them.

    "It is not used" is what it says, and then it is not: the type is handed
    the options it reads alone, so that '-t mp4 --at 2' is one warning and a
    video of the run - not a warning and then a failure because of '--at'.
    """
    reads = pc.output.option_reads(impl._declared(pc.output.READS_KEY))
    unread = pc.output.unread_options(reads, options)
    for field in unread:
        typed = "--no-legend" if field == "legend" else "--" + field.replace("_", "-")
        pc.logging.warning("%s: '%s' reads no %s; it is not used" % (where, impl.format_name, typed))
    return {key: value for key, value in options.items() if key not in unread}


def _over_budget(budget, size, where, what, at_least=False, then="nothing of it is read"):
    """Refuse, as a USAGE_ERROR naming the size and the setting, 'size' more bytes than 'budget' has left.

    'at_least' where 'size' is a bound below what the file would be rather than
    its size - a VTU not written yet - which the sentence says, rather than a
    size the file is not (review of stage 6, L6); 'then' what is not done.
    """
    if budget.used + size > budget.limit:
        raise JsonRpcError(
            USAGE_ERROR,
            "%s: the file to hand out is %s%s%s, more than the %s %s may hand out (%s): %s"
            % (
                where,
                "at least " if at_least else "",
                _size_text(size),
                ", after %s already read for this request" % _size_text(budget.used) if budget.used else "",
                _size_text(budget.limit),
                what,
                budget.whose,
                then,
            ),
        )


def _drawn_into(directory, name) -> str:
    """Where a render of a record is drawn in the staging 'directory': as 'name', in a directory of its own.

    Its own, so that what else its type writes beside it ('output.FILES_KEY')
    comes back with it from a sandbox that is sent files ('Shape'), and nothing
    of what it was drawn from - a model, a plan - beside it goes back and forth.
    """
    own = os.path.join(str(directory), "drawn")
    os.mkdir(own)
    return os.path.join(own, name)


def _render_answer(pc, stem, path, budget, where, drawn=None):
    """One run's render, as an export's entry is: '{stem, whole, files: [{name, content}]}'.

    Held to the request's budget as an export is ('_export_budget'): one budget
    for everything a method hands out, its size asked of the file system before
    anything is read - a render answered 160 KB of model past a limit of 1000
    bytes that refused the export of the same run. Handed out from its file
    ('_handed_out'), never read into this process's memory.

    And every file the type said it wrote beside it ('output.FILES_KEY' of
    'drawn', its answer), each a file of the same directory: 'vmesh' writes
    the grid its bitstream is coded on as '<file>.json' (review V3 of stage
    9). A run of several files is answered whole, as an export of several is,
    and a client writes it as the directory '<stem>.<type>/' holding them
    ('exported_names.whole'): 'render.vmesh' and 'render.vmesh.json'.
    """
    from partcad_utils import exported_names

    files = []
    names = [os.path.basename(path)]
    listed = drawn.get(pc.output.FILES_KEY) if isinstance(drawn, dict) else None
    for name in listed if isinstance(listed, list) else ():
        name = str(name)
        if name in names:
            continue
        reason = exported_names.problem(name, one_part=True)
        if reason is not None:
            raise RuntimeError("%s: the type named a file it wrote beside its render %r: %s" % (where, name, reason))
        names.append(name)
    for index, name in enumerate(names):
        item = os.path.join(os.path.dirname(path), name)
        content = _handed_out(item)
        if content is None and index:
            # Said, and the render answered without it: a sandbox that is sent
            # files and sends back only what it is asked for - an older
            # 'partcad-service-remote-docker' - keeps what it was not.
            pc.logging.warning(
                "%s: the type said it wrote '%s' beside its render, and it did not come back from where it ran"
                % (where, name)
            )
            continue
        if content is None:
            raise RuntimeError("%s: the render is not a regular file reached through no link: %s" % (where, item))
        size = len(content) if isinstance(content, bytes) else content.size
        _over_budget(budget, size, where, "a render")
        budget.used += size
        files.append({"name": name, "content": content})
    return {"stem": stem, "whole": len(files) > 1, "files": files}


def _handed_out(path):
    """The file 'path', drawn into a directory removed once the answer is made, as an answer hands it out; None where there is none.

    What code PartCAD ran wrote, so read as 'records.open_written' reads it: a
    regular file reached through no link, through the directory PartCAD made
    and holds for it ('records.staging') - never by that directory's path, which
    a process left behind can have swapped for a link to anywhere on this
    machine, nor through a link left where the file should be.

    Opened now and sent from that descriptor as the answer is written
    ('partcad_utils.framing.FileAttachment'): the directory can go, and the
    file with it, while the descriptor still reads it. Not on Windows, where a
    file that is open cannot be removed, and the directory would be left behind:
    there it is read into memory now, as every answer was before.
    """
    from partcad import records
    from partcad_utils import framing

    handle = records.open_written(path)
    if handle is None:
        return None
    if os.name == "nt":
        with handle:
            return handle.read()
    return framing.FileAttachment(handle)


def _quantity_text(pc, value, unit) -> str:
    """A number of a finding as a reader reads it: a stress in MPa, everything else in its own unit.

    To three figures, with no exponent a person would not write - 2910 MPa, not
    2.91e+03 MPa - as the colour bar's labels are ('cae_result.figures').
    """
    return pc.cae.quantity_text(value, unit)


# How many findings a legend lists one by one under its verdict, beyond what its
# material row says; the rest are counted and left to 'pc cae <analysis>'.
LEGEND_FINDINGS = 3

# The severities a legend draws as a failure, in the failure's colour and with no
# word before it; every other finding says its kind in a word at its start, so
# that a reader who cannot tell the colours apart - or a picture printed in grey -
# still can (see '_finding_kind').
_SEVERE = ("error", "critical")

# The word a finding of a severity is said with, where it is no error: a log's
# 'info' is a note to whoever reads a picture.
_KIND_WORDS = {"warning": ("warning", "warnings"), "info": ("note", "notes")}


def _finding_order(finding) -> int:
    """Where a finding goes among the others: errors first, then warnings, then the rest, as 'pc cae' ranks them."""
    return {"error": 0, "critical": 0, "warning": 1, "info": 2}.get(str(finding.get("severity", "")).lower(), 1)


def _finding_kind(finding) -> str:
    """A finding's severity as 'pc cae' prints it: its own word, 'warning' where it says none."""
    return str(finding.get("severity") or "warning").strip().lower() or "warning"


def _kind_words(kind) -> tuple:
    """'(singular, plural)' a kind of finding is counted with."""
    if kind in _SEVERE:
        return ("error", "errors")
    return _KIND_WORDS.get(kind, (kind, kind + "s"))


def _counted(counts) -> str:
    """'1 error, 2 warnings and 1 note': each kind of finding there is, counted, worst first."""
    parts = []
    for kind, number in counts:
        singular, plural = _kind_words(kind)
        parts.append("%d %s" % (number, singular if number == 1 else plural))
    return parts[0] if len(parts) == 1 else "%s and %s" % (", ".join(parts[:-1]), parts[-1])


def legend_fails(entry) -> bool:
    """Whether a picture of a run says it failed: where 'pc cae <analysis>' exits 1 for it.

    That command reads the scenario's verdict off the daemon's answer, 'ok',
    which 'cae.judge' gives - the validation, where the scenario states one, and
    otherwise any finding - and an older answer that has none by its findings
    ('partcad_cli.click.analysis'). The legend reads the same thing the same way,
    and a test holds the two together ('test_the_legend_s_verdict_is_the_command_s_exit')
    rather than a second rule here.
    """
    return not entry.get("ok", not entry.get("findings"))


def result_legend(
    pc, ctx: "Context", shape: "Shape", path, analysis, scenario, entry, implementation, scale=None
) -> list:
    """The rows of the legend of a picture of one scenario's result (5.1), as PartCAD says them.

    What it is of; the verdict 'pc cae <analysis>' gives (see 'legend_fails') -
    passed, or failed and how many findings of which kind; whether the material
    failed, naming it, its limit and the peak, only where a finding carries those
    numbers; and then every finding no row above says, worst first, the kind of
    each said in a word at its start where it is no error - the first few of
    them, and how many more.

    Every finding is said once. The one the material row says is not said again
    in its own words beside it (a picture said the part yields twice, once as the
    worst finding and once as the material failing), and two findings that say
    the same are one line, which says how many it stands for. Nothing is said
    that the run did not say: no "the material held" from a run that handed over
    no peak - a solver that only writes a sentence, or computes no stress, has
    not said it held (that row is stage 6's, from a record that says the peak).
    """
    rows = [{"text": "%s - %s" % (path, scenario.title), "role": "title"}]
    if scenario.desc:
        rows.append({"text": scenario.desc, "role": "subtitle"})
    rows.append({"text": "Analysed by %s" % implementation, "role": "subtitle"})
    # What a warpage analysis comes to: how many faces and edges are out, of how many.
    summary = entry.get("summary")
    findings = entry.get("findings") or []
    # Under a 'validation:' the implementation's own thresholds decide nothing:
    # the part has said what it is held to ('cae.deciding'). What they found is
    # still said, as what it is - not deciding.
    validation = entry.get(pc.cae.VALIDATION)
    deciding = pc.cae.deciding(findings, validated=bool(validation))
    # Past their limits with no finding saying so: never under a headline that
    # says nothing was found (review D14).
    unreported = pc.cae.unreported_limits((scale or {}).get("limits"), findings)
    if getattr(scenario, "point", None) and scenario.validation and not validation:
        # Read from one record: what the criteria are over is every point, and
        # neither "passed" nor "failed" is this one's to say.
        rows.append(
            {"text": "One point of a sweep, whose criteria are over all of it: not judged by itself", "role": "line"}
        )
    elif not legend_fails(entry):
        if validation:
            rows.append({"text": "Passed: the validation holds", "role": "passed"})
        elif unreported:
            rows.append(
                {
                    "text": "Passed: %s reported no finding - %s from its record"
                    % (scenario.title, _counted([("warning", len(unreported))])),
                    "role": "passed",
                }
            )
        else:
            found = summary or "%s found nothing to report" % scenario.title
            rows.append({"text": "Passed: %s" % found, "role": "passed"})
    else:
        counts = {}
        for finding in sorted(deciding or findings, key=_finding_order):
            kind = _finding_kind(finding)
            kind = "error" if kind in _SEVERE else kind
            counts[kind] = counts.get(kind, 0) + 1
        rows.append({"text": "Failed: %s" % (summary or _counted(list(counts.items()))), "role": "failed"})
    if validation:
        rows.append(
            {
                "text": "Criteria: %s" % _validation().one_line(scenario.validation or validation.get("expression")),
                "role": "line",
            }
        )
    yielded = [
        f for f in findings if f.get("kind") == "yield" and f.get("peak") is not None and f.get("threshold") is not None
    ]
    said = []
    limits = (scale or {}).get("limits") or []
    # The stress the material is judged by, whatever is drawn; and the limit of
    # the field drawn, where that is another.
    material_limit = next(
        (one for one in limits if one.get("field") is not None and pc.cae.limit_category(one) == "stress"), None
    )
    drawn_limit = next((one for one in limits if one.get("field") == (scale or {}).get("field")), None)
    # And what is said of the run as a whole rather than of a field - its first
    # natural frequency, its flow rate - which no colour shows: a limit 'of' the
    # run, as the record says it ('record.Result.limit').
    whole = [one for one in limits if one.get("of") == _OF_RUN]
    for limit in [material_limit] + ([drawn_limit] if drawn_limit is not material_limit else []) + whole:
        if limit is None:
            continue
        # The record's own numbers: the peak it found, the limit it was
        # judged against, held or not - and the margin. The findings that say
        # the same of it are said by it, once.
        matched = pc.cae.findings_of_limit(limit, findings)
        if pc.cae.limit_category(limit) != "deviation":
            # A deviation's are each of another face or edge, which the limit
            # does not name: they are listed below it, the furthest out first.
            said.extend(matched)
        rows.append(_limit_row(pc, ctx, shape, scale, limit, deciding, matched, validated=bool(validation)))
        yielded = []
    # A limit the record holds that is not read - one that contradicts itself
    # is never drawn as held - is said where the limits are.
    for unread in (scale or {}).get("unread_limits") or ():
        rows.append({"text": "%s: %s" % (_kind_words("warning")[0].capitalize(), unread), "role": "line"})
    if yielded:
        found = yielded[0]
        said.append(found)
        material = shape.get_material(ctx)
        named = getattr(material, "name", None) if material is not None else None
        counts_against = any(found is f for f in deciding)
        rows.append(
            {
                "text": "%s: %s - %s peaks at %s, past its yield strength of %s"
                % (
                    # Under a validation that replaced the yield as the limit,
                    # what the material did is said and decides nothing.
                    "Material failed" if counts_against else "Not deciding",
                    named or "the part's material",
                    found.get("quantity") or "the stress",
                    _quantity_text(pc, found["peak"], found.get("unit")),
                    _quantity_text(pc, found["threshold"], found.get("unit")),
                ),
                "role": "failed" if counts_against else "line",
            }
        )
    # The rest, worst first, each by its own words once, with its kind.
    listed, lines = [], {}
    for finding in sorted((f for f in findings if not any(f is s for s in said)), key=_finding_order):
        kind = _finding_kind(finding)
        # As 'cae' normalized it: every finding has a message by now.
        message = " ".join(str(finding.get("message") or finding).split())
        counts_against = any(finding is f for f in deciding)
        if not counts_against:
            # A threshold of the implementation's, which the validation replaced.
            message = "Not deciding: %s" % message
        elif kind not in _SEVERE:
            message = "%s: %s" % (_kind_words(kind)[0].capitalize(), message)
        if message in lines:
            lines[message]["count"] += 1
            continue
        line = {"text": message, "role": "failed" if kind in _SEVERE and counts_against else "line", "count": 1}
        lines[message] = line
        listed.append(line)
    for line in listed:
        count = line.pop("count")
        if count > 1:
            # One line for findings that say the same - and it says so, or a
            # headline of two findings stood over one line.
            line["text"] = "%s (%d findings)" % (line["text"], count)
    rows.extend(listed[:LEGEND_FINDINGS])
    if len(listed) > LEGEND_FINDINGS:
        rows.append(
            {
                "text": "and %d more: 'pc cae %s' lists every one" % (len(listed) - LEGEND_FINDINGS, analysis),
                "role": "note",
            }
        )
    return rows


# What a finding of PartCAD's verdicts ('cae_support') is about, by its 'kind':
# a limit of a result about the same is the finding said with its numbers.
# What a limit of the run as a whole, not of a field, says it is of ('record.RUN').
_OF_RUN = "run"


def _limit_row(pc, ctx: "Context", shape: "Shape", scale, limit, deciding, matched, validated=False) -> dict:
    """The row a result's limit is said in: the material, where the limit is a stress, held or not, with its numbers.

    'Material held: <material> - von Mises stress peaks at 120 MPa, under its
    yield strength over a safety factor of 1.5 of 167 MPa (28% to spare)'.
    Past it, the row is the worst of the findings that say the same ('matched'),
    with their numbers: 'Material failed: ... past its ...' for an error, the
    kind's word for a warning ('Warning: steel - ... past its ...'), and 'Not
    deciding' where a validation replaced it as the limit. Past it with no
    finding of the run saying so, it is a warning of its own, and says that the
    run reported none (review D14: "Material failed" under "Passed: ... found
    nothing to report") - or, under a validation, decides nothing. A limit of
    anything else - a displacement, a temperature - is said of what it is, with
    no material.
    """
    drawn = scale.get("field") == limit.get("field")
    quantity = (scale.get("quantity") if drawn else None) or limit.get("quantity") or limit.get("field")
    unit = limit.get("unit") or (scale.get("unit") if drawn else "") or ""
    peak, threshold = float(limit["peak"]), float(limit["threshold"])
    name = limit.get("name") or "limit"
    # A floor - a lowest frequency allowed - is held above it, and its peak is the lowest found.
    floor = limit.get("bound") == "lower"
    # Worked out by the reader from these numbers ('record.limit_held'), never what the record said.
    held = limit.get("held") is True
    stress = pc.cae.limit_category(limit) == "stress"
    material = ""
    if stress:
        # Named as the drawing's title block names it ('Shape.material_name').
        material = shape.material_name(ctx) or "the part's material"
    worst = sorted(matched, key=_finding_order)[0] if matched else None
    unreported = ""
    if held:
        verdict, role = ("Material held" if stress else "Held"), "passed"
    elif worst is None:
        # The record says so and the run reported nothing of it: no verdict
        # PartCAD makes up, but not hidden either.
        verdict, role = ("Not deciding" if validated else _kind_words("warning")[0].capitalize()), "line"
        unreported = "; the run reported no finding of it"
    elif not any(worst is f for f in deciding):
        # A threshold the validation replaced: what it found is said and decides nothing.
        verdict, role = "Not deciding", "line"
    elif _finding_kind(worst) in _SEVERE:
        verdict, role = ("Material failed" if stress else "Failed"), "failed"
    else:
        verdict, role = _kind_words(_finding_kind(worst))[0].capitalize(), "line"
    margin = ((peak - threshold) if floor else (threshold - peak)) / threshold * 100.0 if threshold else None
    spare = (" (%.0f%% to spare)" % margin) if held and margin is not None else ""
    # A peak where nothing drawn is - a flow's over every cell, drawn on its
    # boundary; a node inside the part - is past the colours, and said to be.
    shown = scale.get("shown") if drawn else None
    hidden = ""
    if isinstance(shown, list) and len(shown) == 2:
        tolerance = 1e-6 * max(abs(peak), abs(shown[0]), abs(shown[1]), 1e-12)
        if (peak < shown[0] - tolerance) if floor else (peak > shown[1] + tolerance):
            hidden = "; the %s is %s, not on what is drawn" % (
                "lowest" if floor else "peak",
                limit.get("where") or "inside the part",
            )
    text = "%s: %s%s %s %s, %s its %s of %s%s%s%s" % (
        verdict,
        "%s - " % material if stress else "",
        quantity,
        "is" if floor else "peaks at",
        _quantity_text(pc, peak, unit),
        ("above" if held else "under") if floor else ("under" if held else "past"),
        name,
        _quantity_text(pc, threshold, unit),
        spare,
        hidden,
        unreported,
    )
    return {"text": text, "role": role}


def _implementation_label(pc, project: "Project", format_name, section) -> str:
    """'<nickname> (<package>:<type>)', or the path alone where the declaration has no nickname."""
    declared = pc.records.declaration(project, format_name, section) or {}
    nickname = declared.get(pc.output.NICKNAME_KEY) if isinstance(declared, dict) else None
    who = "%s:%s" % (project.name, format_name)
    return "%s (%s)" % (nickname, who) if nickname else who


@_in_workshop
@_answering_said
def cae_render(session: "Session", params):
    """Draw an analysis's result from its record: ``pc cae render``.

    The subject is the scenarios 'cae.export' names (see '_cae_runs'), each run
    as ``pc cae <analysis>`` runs it or read back from the cache - and then drawn,
    from the model the run left in its record, by the file type ``format`` of
    ``cae: render:`` (see 'partcad.record_render'): ``png`` and ``jpeg`` a picture
    with the legend of 5.1 unless ``legend`` is false, ``glb`` the coloured model
    itself. ``section`` cuts the result first, from the record, as the IDE's
    section sliders do. The camera, the size, the background and the credit are
    the command line's for this picture alone, and in no key of the run.
    ``stored``, true, draws what was last answered and runs nothing, for
    ``warpage`` alone, whose runs can take hours (see 'cae.analyze').

    Answered as an export is: under ``exports`` one entry per run, its stem and
    its file's bytes; a run that could not be made or drawn is said once and
    named under ``failed``. A render judges nothing: a finding is what its legend
    says, and no failure of this.

    ``either``, true, asks for ``format`` as whichever verb declares it, the
    render where both do: a type no render of the record declares is answered
    as ``cae.export`` answers it. What "Save to ..." sends for a type typed in
    that names none of the types it listed.
    """
    import asyncio
    import shutil

    _check_record_render_params(
        params,
        (
            ("format", "the name of one file type"),
            ("scenario", "the name of one scenario"),
            ("point", "the name of one point of a sweep ('yaw=45')"),
        ),
    )
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    from partcad import record_render

    fmt = params.get("format")
    if not fmt:
        raise JsonRpcError(USAGE_ERROR, "Name the type of file to render with '-t'")
    multibody = _as_multibody(pc, params)
    if multibody is not None:
        return qual_sim_render(session, multibody)
    # Every option read before anything is resolved or run: one that is not one
    # is said first, whatever else the request would have found.
    options = _record_render_options(pc, params)
    if params.get("stored") and params.get("analyses") != [pc.cae.WARPAGE]:
        raise JsonRpcError(USAGE_ERROR, "Only the '%s' analysis is asked for what it last answered" % pc.cae.WARPAGE)
    section = _section(params)
    try:
        resolved = _cae_runs(ctx, pc, params, doing="render")
    except _MultibodyOnly:
        return qual_sim_render(session, _as_multibody(pc, params, unasked=True))
    for key in ("at", "from", "to"):
        if key in options:
            raise JsonRpcError(
                USAGE_ERROR, "'--%s' is a moment of a simulation's run; an analysis's result has none" % key
            )
    if resolved is None:
        return None
    package, object_name, path, shape, _named_analyses, runs = resolved

    # Before anything runs: the render type of every run, and what it reads.
    planned = []
    for analysis, scenario, impl_params, named, project, format_name in runs:
        try:
            impl = _record_impl(
                pc,
                ctx,
                record_render.CAE,
                fmt,
                shape,
                {record_render.RENDER: scenario.render},
                params,
                impl_project=project,
                impl_name=format_name,
                analysis=analysis,
            )
        except _NoSuchRender as drawn:
            if params.get("either"):
                # No render of the record is of that name: the export - and
                # a type that is neither is refused with both lists.
                return _as_either(drawn, lambda: cae_export(session, _either_export(params)))
            raise
        used = _say_unread(pc, impl, options, "%s: %s" % (path, named))
        planned.append((analysis, scenario, impl_params, named, project, format_name, impl, used))

    exports, failed = [], []
    budget = _export_budget(ctx)
    with pc.logging.Process("Render", package, object_name):
        for analysis, scenario, impl_params, named, project, format_name, impl, used in planned:
            cancellation.check()
            where = "%s: %s" % (path, named)
            directory = pc.records.make_staging("partcad-render-")
            try:
                with pc.records.holding():
                    entry = asyncio.run(
                        _cae_scenario_async(
                            ctx,
                            pc,
                            shape,
                            path,
                            analysis,
                            scenario,
                            params,
                            impl_params,
                            record=True,
                            kept_files=False,
                            draw_model=False,
                        )
                    )
                    if entry["error"] is not None:
                        failed.append(where)
                        continue
                    if entry.get("not_run"):
                        # Asked for what was last answered ('stored'), as the
                        # Warpage tab's controls ask, and nothing was.
                        pc.logging.error("%s: it has not been analysed yet, so there is nothing to draw" % where)
                        failed.append(where)
                        continue
                    record = entry.get(RECORD_KEY)
                    if _record_gone(pc, record, where):
                        failed.append(where)
                        continue
                    extension = entry.get("extension") or "glb"
                    # A result the solver wrote as values: coloured here, for
                    # the field, the step and the range asked (a picture, a
                    # 'glb'), or handed to the renderer to colour frame by frame
                    # (a video). A record that holds a coloured model only is
                    # drawn as that model is.
                    asked = _result_asked(pc, used, impl, entry)
                    drawn = _result_drawn(ctx, pc, shape, record, asked, impl, directory, where, section)
                    if drawn is False:
                        failed.append(where)
                        continue
                    unread = None
                    if isinstance(drawn, _Unread):
                        unread, drawn = drawn, None
                    scale = result_path = None
                    besides = {}
                    if drawn is not None:
                        model_path, extension, scale, result_path, besides = drawn
                    else:
                        held = os.path.basename(pc.records.model_in(record, "." + extension))
                        handle = pc.records.open_kept(record, held)
                        if handle is None:
                            if unread is not None and entry.get("no_model"):
                                # Why was said as the run was answered: the
                                # failure is that there is nothing to draw (N9).
                                pc.logging.error("%s: the run has no model to draw" % where)
                            elif unread is not None:
                                pc.logging.error(
                                    "%s: the run's result cannot be read: %s - and it wrote no model beside it to "
                                    "draw instead" % (where, unread.reason)
                                )
                            else:
                                pc.logging.error("%s: the run's model is not in its record to draw" % where)
                            failed.append(where)
                            continue
                        if not _said_without_fields(pc, used, impl, where, unread):
                            handle.close()
                            failed.append(where)
                            continue
                        model_path = os.path.join(directory, "model." + extension)
                        with handle:
                            # Drawn - and cut - from a copy, read by the renderer
                            # and the drawing process: never the whole of it in the
                            # daemon's memory (review N1). Written into the
                            # directory held, never by its path.
                            with pc.records.create_in(directory, os.path.basename(model_path)) as f:
                                shutil.copyfileobj(handle, f)
                    if _record_gone(pc, record, where):
                        failed.append(where)
                        continue
                if section is not None and result_path is not None:
                    pc.logging.error("%s: a result that moves is not cut: '--section' draws one picture of it" % where)
                    failed.append(where)
                    continue
                if section is not None and drawn is None:
                    # A record that holds a coloured model only: cut by a
                    # drawing process, from the copy, into the directory held.
                    model = asyncio.run(
                        pc.cae.client_model_async(
                            ctx, shape, model_path, extension, os.path.join(directory, "cut.glb"), section
                        )
                    )
                    if model.get("section_error") or model.get("path") is None:
                        pc.logging.error("%s: %s" % (where, model.get("section_error") or "the cut wrote no model"))
                        failed.append(where)
                        continue
                    model_path, extension = model["path"], "glb"
                stem = pc.records.stem_of(object_name, pc.cae.model_suffix(analysis, scenario))
                out_ext = impl.extension({"jpeg": "jpg"}.get(impl.format_name, impl.format_name))
                out = _drawn_into(directory, "render." + out_ext)
                request = dict(asked)
                request["legend_rows"] = result_legend(
                    pc,
                    ctx,
                    shape,
                    path,
                    analysis,
                    scenario,
                    entry,
                    _implementation_label(pc, project, format_name, pc.output.CAE),
                    scale=scale,
                )
                request["model_extension"] = extension
                # What the renderer may hold, make and draw, as whoever asked set
                # it ('draw_bound', review K1) - a video reads the result itself.
                request["draw_limits"] = pc.cae.draw_limits(ctx)
                request["max_bytes"] = pc.cae.result_max_size(ctx)
                if scale is not None:
                    # What the colour bar says: the quantity, its unit, its ends
                    # and the limit marked on it ('cae_result.coloured').
                    request["scale"] = {key: value for key, value in scale.items() if key != "problems"}
                for key in RESULT_OPTIONS:
                    # Drawn into the model already; a video is handed them.
                    if result_path is None:
                        request.pop(key, None)
                inputs = {"model": model_path} if result_path is None else {"result": result_path}
                if result_path is not None and pc.output.takes_frames(impl) == "mesh":
                    # An analysis's steps or modes are a mesh sequence already:
                    # made into frames where the type runs, by the reader of
                    # results, from the result it is handed (4.2, stage 9).
                    request["mesh_frames_from"] = "result"
                plan = os.path.join(str(directory), "plan.json")
                if result_path is not None and pc.records.is_written_file(plan):
                    # The plan the legend was composed from, handed to the
                    # renderer rather than worked out again (review N4).
                    inputs["plan"] = plan
                try:
                    drawn = asyncio.run(record_render.render_async(ctx, shape, impl, inputs, request, out, who=where))
                except Exception as e:  # pylint: disable=broad-except
                    pc.logging.error("%s: the %s could not be drawn: %s" % (where, impl.format_name, e))
                    failed.append(where)
                    continue
                answer = _render_answer(pc, stem, out, budget, where, drawn)
                answer["files"][0]["name"] = "render.%s" % out_ext
                # What a client that draws the legend itself - a 'glb' has none
                # in it - says beside it: the rows a picture's legend says, the
                # scale its colours are, and what else there is to draw.
                answer["legend"] = request["legend_rows"]
                answer["scale"] = request.get("scale")
                answer["bar"] = besides.get("bar")
                answer["choices"] = besides.get("choices")
                exports.append(answer)
                pc.logging.info("%s: %s.%s" % (where, stem, out_ext))
            except JsonRpcError:
                # What the request may hand out, said once for all of it.
                raise
            except Exception as e:  # pylint: disable=broad-except
                # Whatever was raised drawing this scenario is this scenario's
                # failure, said with its name, and the others are drawn (review
                # K3: one 'ToolFailed' failed the whole request, naming none).
                pc.logging.error("%s: it could not be drawn: %s" % (where, e))
                failed.append(where)
            finally:
                pc.records.remove_staging(directory)
    return {
        "object": path,
        "format": fmt,
        "extension": _answer_extension(exports),
        "exports": exports,
        "failed": failed,
    }


def _result_asked(pc, used, impl: "Implementation", entry) -> dict:
    """What a result is drawn by: the options 'used', and the field, range, deformation and step each from the first
    of the command line, the render type's own parameters, and - for the range - the run.

    One answer for the picture coloured here and the video the renderer
    colours, so that the two draw the same: a range a render type declares
    reached the video's renderer and not a picture. And a run that asked for
    its model up to the allowable ('scale_to_allowable', 'pc cae fea -I ...')
    is drawn up to it by 'pc cae render' too, unless '--range' says otherwise
    ('cae.MODEL_RANGE_KEY').
    """
    asked = dict(used)
    for key in RESULT_OPTIONS:
        if asked.get(key) is None and impl.parameters.get(key) is not None:
            asked[key] = impl.parameters[key]
    if asked.get("range") is None and entry.get(pc.cae.MODEL_RANGE_KEY) == "allowable":
        asked["range"] = "allowable"
    return asked


def _result_drawn(
    ctx: "Context", pc, shape: "Shape", record, used, impl: "Implementation", directory, where, section=None
):
    """What a result the record holds as values is drawn from: '(model, extension, scale, result, besides)'.

    None where the record holds no result - a solver that wrote a coloured
    model only - and False where it holds one that cannot be drawn as asked,
    which is said. Nothing of the result is read here (review K1), nor of the
    model made from it (review N1): it is copied into 'directory' and a drawing
    process reads it ('cae.prepare_result_async') - for a picture or a 'glb' it
    colours the field asked and writes the model there, cut to 'section' where
    one is asked; for a video it plans it ('cae_result.video_plan') and the
    renderer colours it frame by frame. What comes back here is the scale the
    legend is composed from, what is said beside its bar and what else there is to draw (the fifth,
    a dict), and what of the result was left out.
    """
    result_path, unread = pc.records.result_copy(record, directory, limit=pc.cae.result_max_size(ctx))
    if result_path is None:
        # One named and not read is drawn as one that cannot be read is
        # ('_Unread'): from the model beside it, the run having said why.
        return None if unread is None else _Unread(unread)
    # A type that takes mesh frames ('frames: mesh') is handed the result, as
    # a video is, and has its frames made of it where it runs
    # ('wrappers/mesh_frames.py'): planned here as a video is, for its scale.
    video = (
        str(impl.parameters.get("output_format") or "").lower() == "video" or pc.output.takes_frames(impl) is not None
    )
    target = os.path.join(directory, "plan.json" if video else "model.glb")
    try:
        prepared = asyncio.run(
            pc.cae.prepare_result_async(
                ctx,
                shape,
                "plan" if video else "model",
                result_path,
                target,
                field=used.get("field"),
                step=used.get("step"),
                range=used.get("range"),
                deformation=used.get("deformation"),
                section=None if video else section,
            )
        )
    except Exception as e:  # pylint: disable=broad-except
        pc.logging.error("%s: the result could not be drawn: %s" % (where, e))
        return False
    if prepared["unread"] is not None:
        # Drawn as a package that has not moved is - from the model beside it,
        # where there is one - as 'pc cae fea' hands that back ('_Unread').
        return _Unread(prepared["unread"])
    for problem in prepared["problems"]:
        pc.logging.warning("%s: the run's result: %s" % (where, problem))
    if prepared["error"] is not None or prepared["scale"] is None:
        pc.logging.error("%s: %s" % (where, prepared["error"] or "the result's drawing said nothing of its scale"))
        return False
    scale = prepared["scale"]
    for problem in scale.get("problems") or ():
        pc.logging.warning("%s: %s" % (where, problem))
    # What is said beside the model by a client that draws it: the legend's
    # words on its bar, and what else of the result there is to draw.
    besides = {"bar": prepared["bar"], "choices": prepared["choices"]}
    if video:
        return None, "glb", scale, result_path, besides
    if section is not None and prepared["section_error"] is not None:
        pc.logging.error("%s: %s" % (where, prepared["section_error"]))
        return False
    return target, "glb", scale, None, besides


class _Unread:
    """A result the record holds that cannot be read: 'reason', the sentence why. Drawn from the model beside it."""

    def __init__(self, reason):
        self.reason = reason


def _said_without_fields(pc, used, impl: "Implementation", where, unread=None) -> bool:
    """Say once that a result holding a coloured model only has no field, range, step or deformation to choose.

    Or, with 'unread', that the run's result could not be read - why - and that
    the model beside it is drawn instead, those options with it not used.
    """
    asked = [key for key in RESULT_OPTIONS if key in used]
    options = "%s %s not used" % (", ".join("'--%s'" % key for key in asked), "is" if len(asked) == 1 else "are")
    if unread is not None:
        # Why the result is not used has been said by the run ('Shape._model_from_result'); what of what was
        # asked is not used is this command's to say.
        if asked:
            pc.logging.warning(
                "%s: the run's result cannot be read, so the model it wrote beside it is drawn, and %s"
                % (where, options)
            )
    elif asked:
        pc.logging.warning(
            "%s: this result holds a coloured model and no fields - its solver has not moved onto the result "
            "record - so %s" % (where, options)
        )
    if str(impl.parameters.get("output_format") or "").lower() == "video":
        if unread is not None:
            pc.logging.error(
                "%s: a video of a result is drawn from its fields, and this run's result cannot be read: %s"
                % (where, unread.reason)
            )
        else:
            pc.logging.error(
                "%s: a video of a result is drawn from its fields, and this result holds a coloured model only: "
                "ask for a picture ('-t png') or a 'glb'" % where
            )
        return False
    return True


def _answer_extension(exports):
    """The extension every file of a render's answer has: what a client writes them as ('<stem>.<extension>')."""
    for export in exports:
        for item in export.get("files") or ():
            name = item.get("name") or ""
            if "." in name:
                return name.rsplit(".", 1)[1]
    return None


def run_legend(pc, result, plugin_label) -> dict:
    """What the sheet of a run says (5.2): its title, the two captions and the legend's rows."""
    declaration = result.declaration
    named = "%s - simulation '%s'" % (result.object_name, declaration.name)
    sheet = {"title": declaration.desc or named}
    if declaration.desc:
        sheet["subtitle"] = named
    answer = result.result if isinstance(result.result, dict) else {}
    times = {}
    for moment in ("before", "after"):
        reading = answer.get(moment)
        if isinstance(reading, dict) and isinstance(reading.get("time"), (int, float)):
            times[moment] = float(reading["time"])
    sheet["captions"] = {
        moment: ("%s, at %g s" % (moment.capitalize(), times[moment])) if moment in times else moment.capitalize()
        for moment in ("before", "after")
    }
    rows = []
    if not declaration.validation:
        rows.append({"text": "No criteria stated: the run is shown, and nothing is judged of it", "role": "line"})
    elif result.passed:
        rows.append({"text": "Validation held", "role": "passed"})
    else:
        # What went wrong, without the object and the simulation it names for a
        # log: the title says both, and a sheet that said them again in red
        # under it said its error twice.
        from partcad import simulation as pc_simulation

        problem = " ".join(str(result.problem or "").split())
        prefix = pc_simulation.validation_problem_prefix(result.object_name, declaration.name)
        if problem.startswith(prefix):
            text = "Validation " + problem[len(prefix) :]
        else:
            text = "Validation failed" + (": " + problem if problem else "")
        rows.append({"text": text, "role": "failed"})
    if declaration.validation:
        rows.append({"text": "Criteria: %s" % _validation().one_line(declaration.validation), "role": "line"})
    simulated = None
    if "before" in times and "after" in times:
        simulated = times["after"] - times["before"]
    elif isinstance(answer.get("duration"), (int, float)):
        simulated = float(answer["duration"])
    if simulated is not None:
        rows.append({"text": "Time simulated: %g s" % simulated, "role": "line"})
    from partcad import feeds as pc_feeds

    cut = pc_feeds.cut_of(answer.get("feed"))
    if cut is not None:
        # What is drawn of the run ends there, whatever was simulated.
        rows.append(
            {
                "text": "Drawn up to t = %g s: a run keeps %d frames ('simulation.maxFrames')"
                % (cut["time"], cut["frames"]),
                "role": "line",
            }
        )
    rows.append({"text": "Simulated by %s" % plugin_label, "role": "line"})
    rows.append({"text": "Scene: %s" % declaration.scene, "role": "line"})
    sheet["legend_rows"] = rows
    return sheet


def _run_inputs(pc, result, directory, where):
    """The pictures and the recording a run left, copied out of its record into 'directory': '{key: path}', or None.

    Each read through the run's record as it was opened ('records.open_kept'),
    so that a path swapped for a link reaches nothing; what the run did not
    leave is left out, and the renderer says what it needed.
    """
    from partcad import simulation as pc_simulation

    record = result.record
    left = {"before": result.snapshots.get("before"), "after": result.snapshots.get("after"), "video": result.video}
    inputs = {}
    for key, path in left.items():
        if not path:
            continue
        # By its name in the record, which a picture in a directory of its
        # own has too, and never by the path.
        name = pc_simulation.record_name(record, path) or os.path.basename(path)
        handle = pc.records.open_kept(record, name)
        if handle is None:
            pc.logging.error(
                "%s: '%s' is no longer a regular file of its record, reached through no link" % (where, name)
            )
            return None
        copy = os.path.join(directory, "%s-%s" % (key, name.rsplit("/", 1)[-1]))
        # Into the directory held, never by its path ('records.create_in').
        with handle, pc.records.create_in(directory, os.path.basename(copy)) as f:
            shutil.copyfileobj(handle, f)
        inputs[key] = copy
    return inputs


def _still_scene(impl: "Implementation", options) -> bool:
    """Whether what is asked is the scene at the start or the end of a run, as a glTF: drawn from its state, with no feed."""
    made = str(impl.parameters.get("output_format") or "").lower()
    return made == "glb" and options.get("at") in ("before", "after")


def _draw_fed_run(
    pc,
    ctx: "Context",
    shape: "Shape",
    kind,
    declaration,
    impl: "Implementation",
    impl_plugin,
    used,
    stem,
    plugin,
    impl_params,
    live,
    budget,
    exports,
    failed,
    closes=True,
    keep_up=False,
):
    """One run of a plugin that writes its poses, drawn by PartCAD ('partcad.run_render'): its answer added to 'exports'.

    Made, or read back from the cache with its frames; a video asked of a run
    made now is drawn beside it and grows as it goes, and with 'live' the client
    is told of each frame and of each piece the video grew by, on this request's
    notification stream ('partcad_utils.feed'). A run that fails halfway leaves
    the video of what ran: it is answered, and the run is named under 'failed'.
    Cancelled, the video of what ran is closed for whoever cancelled it, unless
    'closes' is false: then it is stopped at once ('close_on_cancel'). With
    'keep_up' (a watch) a video drawn live keeps up with the run, passing over
    frames where it falls behind: such a preview says how many in its answer
    ('skipped').
    """
    import asyncio
    import base64

    from partcad import run_render
    from partcad_utils import feed as pc_feed

    where = "%s: the simulation '%s'" % (_qualified(shape.project_name, shape.name), declaration.name)
    out_ext = impl.extension({"jpeg": "jpg"}.get(impl.format_name, impl.format_name))
    name = "%s.%s" % (stem, out_ext)
    label = _implementation_label(pc, impl_plugin.project, impl_plugin.format_name, pc.output.SIMULATE)
    request = dict(used)

    def events(event):
        if event.get("kind") == pc_feed.END_EVENT and "video_size" in event:
            # Told last, once the video drawn beside the run was handed on to
            # its end: which file it is, which the client cuts to that size.
            event = dict(event, name=name)
        pc.logging.feed_event(dict(event, simulation=declaration.name))

    def on_video(offset, data):
        pc.logging.feed_event(
            pc_feed.event(
                pc_feed.VIDEO_EVENT,
                simulation=declaration.name,
                name=name,
                offset=offset,
                data=base64.b64encode(data).decode("ascii"),
            )
        )

    directory = pc.records.make_staging("partcad-render-")
    try:
        out = _drawn_into(directory, "render." + out_ext)
        try:
            result, drawn = asyncio.run(
                run_render.render_async(
                    ctx,
                    shape,
                    kind,
                    declaration,
                    impl,
                    request,
                    out,
                    plugin=plugin,
                    impl_params=impl_params,
                    # The client is told of the feed only where it asked ('live').
                    events=events if live else None,
                    on_video=on_video if live else None,
                    after_run=lambda result: {"sheet": run_legend(pc, result, label)},
                    closing=run_render.CLOSE_SECONDS if closes else 0,
                    keep_up=keep_up and live,
                )
            )
        except Exception as e:  # pylint: disable=broad-except
            pc.logging.error("%s: the %s could not be drawn: %s" % (where, impl.format_name, e))
            failed.append(where)
            return
        if result.error is not None:
            if drawn is None or not pc.records.is_written_file(out):
                pc.logging.error("%s failed: %s" % (where, result.error))
                failed.append(where)
                return
            seconds = ((drawn or {}).get("video") or {}).get("seconds")
            pc.logging.error(
                "%s failed: %s; the video plays what ran%s"
                % (where, result.error, " (%.3g s)" % seconds if isinstance(seconds, (int, float)) else "")
            )
            failed.append(where)
        answer = _render_answer(pc, stem, out, budget, where, drawn)
        skipped = ((drawn or {}).get("video") or {}).get("skipped")
        if isinstance(skipped, int) and not isinstance(skipped, bool) and skipped > 0:
            # A preview: the frames a watch passed over to keep up with the run.
            answer["skipped"] = skipped
        exports.append(answer)
        pc.logging.info("%s: %s" % (where, name))
    finally:
        pc.records.remove_staging(directory)


# What names which run a recording is of - where it was recorded from - rather
# than asking the recording for something it cannot be ('record_render.asked_view').
_RUN_VIEWPOINT = ("--view", "--viewport-origin", "--viewport-up", "--turn")


@_in_workshop
@_answering_said
def qual_sim_render(session: "Session", params):
    """Draw a simulation's run from what it left: ``pc qual sim render``.

    The subject is the simulations 'qual.sim.export' names, each run or read back
    from the cache, and drawn by the file type ``format`` of ``simulation:
    render:`` (see 'partcad.record_render') from the pictures and the recording
    its plugin left in its run directory - never by running it again. A ``png``
    or a ``jpeg`` is the sheet of 5.2, or with ``at`` one frame: ``before``,
    ``after`` (the two the sheet is made of), or a time, picked from the
    recording; a video type is the recording, trimmed to ``from`` and ``to`` and
    encoded again. A recording is from one viewpoint, fixed when the run was asked
    for, so the viewpoint is part of which run it is: ``view``,
    ``viewport_origin``, ``viewport_up`` and ``turn`` name the run made from there
    - the one ``qual.simulate`` made when it was asked from there, which is what
    the IDE's Multibody tab shows and saves - read back from the cache or run as
    any run is. A section or a look is refused, naming the viewpoint the run is
    from; a time past its end is refused with its length.

    With ``live`` the client is told of each frame and each piece of the video
    as they land; such a request cancelled closes the video of what ran, which
    is answered - unless ``close_on_cancel`` is false, when it is stopped at
    once: the Digital Thread's watch, which nobody waits on once it is stopped.
    With ``keep_up`` too - the watch again, which shows the run as it happens -
    the video goes to the newest frame wherever its drawing falls more than a
    second behind the run, and is then a preview: its answer says how many
    frames were passed over (``skipped``), as does the feed's end, and its title.
    A video drawn live that passed over none is stored as the answer to the
    same request without ``live``, so that saving it after watching it draws
    nothing again (review G3 of the D re-check).

    Answered as 'cae.render' is - and, with ``either``, a type no render of the
    run declares as 'qual.sim.export' answers it. A render judges nothing:
    whether the validation held is what the sheet says, and no failure of this.
    """
    import asyncio

    _check_record_render_params(
        params,
        (
            ("format", "the name of one file type"),
            ("filter", "the beginning of a simulation's name"),
            ("plugin", "one plugin's name"),
        ),
    )
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    from partcad import record_render
    from partcad import simulation as pc_simulation

    fmt = params.get("format")
    if not fmt:
        raise JsonRpcError(USAGE_ERROR, "Name the type of file to render with '-t'")
    _, named, _ = _request(params)
    if not named:
        raise JsonRpcError(USAGE_ERROR, "Name the object whose simulation to render")
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    kind = "scene" if params.get("scene") else ("assembly" if params.get("assembly") else None)
    plugin = params.get("plugin") or None
    impl_params = _plugin_params(params)
    options = _record_render_options(pc, params)
    for key in RESULT_OPTIONS:
        # A range is of a run's values too - of one whose plugin hands over a
        # value per point (review V8 of stage 9), which the renderer knows and
        # refuses it of any other.
        if key in options and key != "range":
            raise JsonRpcError(
                USAGE_ERROR, "'--%s' is of an analysis's result, which has fields; a simulation's run has none" % key
            )
    if options.get("range") == "auto":
        # What a run is coloured on when nothing is asked.
        options.pop("range")
    elif options.get("range") == "allowable":
        raise JsonRpcError(
            USAGE_ERROR,
            "'--range allowable' is of an analysis's result: a simulation's run has no limit its values were "
            "judged against - '--range <low>:<high>' colours it on two numbers of your own",
        )
    # Read with every other option, before anything is resolved, so that one
    # that is no section is said first; no run is cut (refused below).
    cut = _section(params)
    # The camera: a run drawn from its poses is drawn from wherever it is asked
    # for, and a recording is of the run made from where it is asked for - as
    # 'qual.simulate' runs it from there (review T2 of stage 8 part B1).
    camera = dict((key, options.pop(key)) for key in ("viewport_origin", "viewport_up", "turn") if key in options)
    viewport = _viewport(params) or None
    try:
        live = pc.output.as_flag(params["live"], "live") if params.get("live") is not None else False
        # Whether a video drawn live is closed when the request is cancelled -
        # the video of what ran, which 'pc' keeps after Ctrl-C - or stopped at
        # once: a client that watched it grow and stopped watching is waiting for
        # nothing of it (review D2).
        closes = (
            pc.output.as_flag(params["close_on_cancel"], "close_on_cancel")
            if params.get("close_on_cancel") is not None
            else True
        )
        # Said by a client that watches the run as it happens: a video drawn
        # live goes to the newest frame where it falls behind, and is then a
        # preview (review G3 of the D re-check).
        keep_up = pc.output.as_flag(params["keep_up"], "keep_up") if params.get("keep_up") is not None else False
    except ValueError as e:
        raise JsonRpcError(INVALID_PARAMS, str(e)) from e

    project = ctx.get_project(package)
    if project is None:
        raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % package)
    found = _kind_of(ctx, package, object_name, kind, _SIMULATED) or "part"
    shape = {"assembly": project.get_assembly, "scene": project.get_scene}.get(found, project.get_part)(object_name)
    if shape is None:
        raise JsonRpcError(USAGE_ERROR, "%s is not found" % _qualified(package, object_name))
    declarations = [
        declaration
        for declaration in pc_simulation.of_shape(shape)
        if _simulation_selected(declaration.name, params.get("filter"), bool(params.get("exact")))
    ]
    if not declarations:
        raise JsonRpcError(
            USAGE_ERROR,
            "%s declares no simulation ('multibody:')%s"
            % (_qualified(package, object_name), _simulations_named(params)),
        )
    planned = {}
    for declaration in declarations:
        try:
            impl_plugin = pc_simulation.plugin_of(ctx, shape, declaration, plugin)
        except Exception as e:  # pylint: disable=broad-except
            raise JsonRpcError(USAGE_ERROR, "%s: %s" % (declaration.name, e))
        if impl_params:
            from partcad import implementation_parameters

            assert impl_plugin.project is not None
            who = "%s:%s" % (impl_plugin.project.name, impl_plugin.format_name)
            try:
                implementation_parameters.check(
                    implementation_parameters.declarations(
                        impl_plugin.project, impl_plugin.format_name, pc.output.SIMULATE
                    ),
                    impl_params,
                    who,
                    error=ValueError,
                    listed_by="pc sim params",
                )
            except ValueError as e:
                raise JsonRpcError(USAGE_ERROR, str(e)) from e
        try:
            impl = _record_impl(
                pc,
                ctx,
                record_render.SIMULATE,
                fmt,
                shape,
                declaration.config,
                params,
                impl_project=impl_plugin.project,
                impl_name=impl_plugin.format_name,
            )
        except _NoSuchRender as drawn:
            if params.get("either"):
                # As 'cae.render' does: the export of a type no render declares.
                return _as_either(drawn, lambda: qual_sim_export(session, _either_export(params)))
            raise
        where = "%s: the simulation '%s'" % (_qualified(package, object_name), declaration.name)
        # A plugin that writes its poses, or a mesh, has its run drawn by
        # PartCAD, from any viewpoint (specifications 5 and 15).
        feeding = pc_simulation.feed_of(impl_plugin) is not None
        if not feeding and _still_scene(impl, options):
            # The scene as the run's state has it: made of the scene PartCAD
            # wrote and the state every engine reports, whatever it recorded.
            feeding = True
        # A recording is from the viewpoint the run was asked for, and pictures
        # of it are picked, not drawn (specification 13): the viewpoint names
        # the run, and a section or a look is no picture of any. Refused before
        # anything runs.
        asked = [typed for typed in record_render.asked_view(params) if typed not in _RUN_VIEWPOINT]
        # Whether the run asked for has to be run to be drawn: no run of it is
        # recorded from the viewpoint it is asked from.
        unrecorded = False
        if not feeding:
            # Where a run of it is recorded from, reading nothing back and
            # running nothing (the review of T, U3). Asked for no viewpoint, the
            # run asked for is the one recorded from where the declaration says -
            # the simulation's own 'render:', else its scene's, else the built-in
            # corner - served if it is recorded and run if not; a viewpoint named
            # is served from a run recorded from there and refused otherwise. Never
            # the picture of a run from anywhere else (review H3 of the G re-check:
            # the run recorded last was served, from wherever it was recorded).
            probe = asyncio.run(
                pc_simulation.run_async(
                    ctx,
                    shape,
                    found,
                    declaration,
                    plugin=plugin,
                    report=False,
                    viewpoints_only=True,
                    **({"impl_params": impl_params} if impl_params else {}),  # pyright: ignore[reportArgumentType]
                    **({"viewport": viewport} if viewport else {}),
                )
            )
            recorded = list(probe.recorded)
            here = pc_simulation.viewpoint_of(probe.snapshot) if probe.snapshot else None
            named = (
                " or ".join(record_render.recording_viewpoint(one) for one in recorded)
                if recorded
                else record_render.recording_viewpoint(probe.snapshot)
            )
            if asked:
                raise JsonRpcError(
                    USAGE_ERROR,
                    "%s: '%s' asks for %s, and the run is recorded from one viewpoint - %s - at one size: its pictures "
                    "are picked from what it recorded, not drawn again"
                    % (where, impl.format_name, ", ".join(asked), named),
                )
            if viewport and here not in recorded:
                raise JsonRpcError(
                    USAGE_ERROR,
                    "%s: %s - not %s: its pictures and its recording are picked from what it recorded, not "
                    "drawn again - ask for the viewpoint it was recorded from, or record a run from this one: %s"
                    % (
                        where,
                        (
                            "no run of it is recorded"
                            if not recorded
                            else (
                                "the run is recorded from one viewpoint - %s" % named
                                if len(recorded) == 1
                                else "its runs are recorded from %d viewpoints - %s" % (len(recorded), named)
                            )
                        ),
                        record_render.recording_viewpoint(probe.snapshot),
                        _recorded_from_where(declaration),
                    ),
                )
            unrecorded = here not in recorded
        if cut and feeding:
            # Drawn from its poses, a run is drawn whole: nothing cuts it, and a
            # section said and dropped was a picture of something else.
            raise JsonRpcError(
                USAGE_ERROR,
                "%s: a run drawn from its poses is drawn whole - '--section' cuts a design or an analysis's "
                "result, not a simulation's run" % where,
            )
        used = _say_unread(pc, impl, dict(options, **camera) if feeding else options, where)
        if feeding and not camera and not any((impl.config or {}).get(key) for key in pc_simulation.VIEWPOINT_KEYS):
            # Asked no viewpoint, and none of its type's layers says one: drawn
            # from where its pictures are taken - the simulation's own 'render:',
            # over its scene's (specification 15, review E2 of the N re-check) -
            # as the tab's pictures of it are; where neither says, from the
            # drawing's own corner, as before.
            default = pc_simulation.said_viewpoint(ctx, shape, found, declaration)
            if default:
                used = dict(used, **default)
        planned[declaration.name] = (impl, impl_plugin, used, feeding, probe.snapshot if unrecorded else None)

    with pc.records.holding():
        with pc.logging.Process("Render", package, object_name):
            exports, failed = [], []
            budget = _export_budget(ctx)
            for declaration in declarations:
                # A safe point (see 'cancellation'): between one simulation and the next.
                cancellation.check()
                impl, impl_plugin, used, feeding, unrecorded = planned[declaration.name]
                stem = pc.records.stem_of(object_name, "." + re.sub(r"[^A-Za-z0-9_.-]", "_", declaration.name))
                at = used.get("at")
                if at is not None:
                    stem = "%s.%s" % (stem, re.sub(r"[^A-Za-z0-9_.-]", "_", str(at)))
                if feeding:
                    _draw_fed_run(
                        pc,
                        ctx,
                        shape,
                        found,
                        declaration,
                        impl,
                        impl_plugin,
                        used,
                        stem,
                        plugin,
                        impl_params,
                        live,
                        budget,
                        exports,
                        failed,
                        closes=closes,
                        keep_up=keep_up,
                    )
                    continue
                extra: dict[str, Any] = {"impl_params": impl_params} if impl_params else {}
                if viewport:
                    # The run made from there: the same question 'qual.simulate'
                    # asks with the same viewpoint, so the same cached answer.
                    extra["viewport"] = viewport
                if unrecorded is not None:
                    # Said, as any render says what it has to make first: the
                    # run the declaration describes, recorded from where it says.
                    pc.logging.info(
                        "%s: no run of the simulation '%s' is recorded %s, so it is run to draw it"
                        % (
                            _qualified(package, object_name),
                            declaration.name,
                            record_render.recording_viewpoint(unrecorded),
                        )
                    )
                result = asyncio.run(
                    pc_simulation.run_async(ctx, shape, found, declaration, plugin=plugin, report=False, **extra)
                )
                where = "%s: the simulation '%s'" % (result.object_name, result.name)
                if result.error is not None:
                    pc.logging.error("%s failed: %s" % (where, result.error))
                    failed.append(where)
                    continue
                if _record_gone(pc, result.record, where):
                    failed.append(where)
                    continue
                directory = pc.records.make_staging("partcad-render-")
                try:
                    # What the run left, read out of its record through the
                    # directory the run opened - never by its path, which a
                    # process the plugin left behind could have swapped - and
                    # drawn from the copies.
                    inputs = _run_inputs(pc, result, directory, where)
                    if inputs is None or _record_gone(pc, result.record, where):
                        failed.append(where)
                        continue
                    out_ext = impl.extension({"jpeg": "jpg"}.get(impl.format_name, impl.format_name))
                    out = _drawn_into(directory, "render." + out_ext)
                    request = dict(used)
                    request["sheet"] = run_legend(
                        pc,
                        result,
                        _implementation_label(pc, impl_plugin.project, impl_plugin.format_name, pc.output.SIMULATE),
                    )
                    request["recording_fps"] = pc_simulation.VIDEO_FPS
                    try:
                        drawn = asyncio.run(
                            record_render.render_async(ctx, shape, impl, inputs, request, out, who=where)
                        )
                    except Exception as e:  # pylint: disable=broad-except
                        pc.logging.error("%s: the %s could not be drawn: %s" % (where, impl.format_name, e))
                        failed.append(where)
                        continue
                    if _record_gone(pc, result.record, where):
                        failed.append(where)
                        continue
                    exports.append(_render_answer(pc, stem, out, budget, where, drawn))
                    pc.logging.info("%s: %s.%s" % (where, stem, out_ext))
                finally:
                    pc.records.remove_staging(directory)
    return {
        "object": _qualified(package, object_name),
        "format": fmt,
        "extension": _answer_extension(exports),
        "exports": exports,
        "failed": failed,
    }


def cae_list(session: "Session", params):
    """The scenarios one part or assembly declares for each analysis, without running any.

    What the IDE's Analysis tabs are enabled by and list: an analysis section is
    configuration, so reading it costs what reading the part's configuration
    costs -- nothing is built and nothing is run -- which is what makes it cheap
    enough to ask on every show, the way ``qual.simulations`` is for the Simulation
    tab. Every analysis PartCAD runs is answered, with an empty list for one the
    part declares nothing for: "nothing to analyse here" is the ordinary case. A
    section that cannot be read is answered under ``errors`` with the sentence
    that says why, and lists nothing.

    ``warpage`` is listed for every part printed on a filament printer, and
    ``locked`` says why it is not for any other; ``process`` is how such a part
    says it is printed, a label and a value each, None for what it does not state
    (see ``partcad.warpage.process_rows``).
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    path = _qualified(package, object_name)
    shape = _cae_subject(ctx, path, params)
    kind = getattr(shape, "kind", None) or "part"

    analyses = {}
    errors = {}
    for analysis in pc.cae.ANALYSES:
        try:
            analyses[analysis] = [scenario.to_dict() for scenario in pc.cae.of_shape(shape, analysis)]
        except pc.cae.CaeConfigError as e:
            analyses[analysis] = []
            errors[analysis] = str(e)
    from partcad import warpage
    from partcad_utils import cae_kinds

    locked = warpage.locked(shape)
    return {
        "object": path,
        "kind": kind,
        # The analyses an object of this kind is asked at all, in order: what a
        # client says "only a part is analysed by FEA" by.
        "asked": list(cae_kinds.of_subject(kind)),
        "analyses": analyses,
        "errors": errors,
        "locked": {} if locked is None else {pc.cae.WARPAGE: locked},
        "process": warpage.process_rows(ctx, shape) if locked is None else [],
    }


@_in_workshop
def cam_route(session: "Session", params):
    """Produce the route files of the objects that declare one, and say where they went.

    Backs ``pc cam``. An object declares what is to be cut in its own
    ``manufacturing:`` section (see ``partcad.cam``), and the implementation is
    whatever
    ``implementation`` -- or, failing that, the object's own ``implementation:``,
    or the caller's ``camImplementation`` -- names, as ``<package>:<file type>``.

    ``object`` routes that one object and refuses if it declares nothing. With no
    ``object`` every sketch and part of the package that says how it is made --
    a machine or a job parameter under ``manufacturing:`` -- is routed and
    everything else is passed over in silence, which is
    what makes the command usable in a package where three parts of forty are
    cut. ``recursive`` does the same through the packages below this one.

    A whole-package run reports every object and then fails if any of them
    failed, rather than stopping at the first. A route is a file: an object
    whose section is wrong must not cost the other nineteen theirs, and a user
    who ran this over a package wants the list rather than the first line of it.

    ``materialize`` also writes what each machine makes by following its route
    into the part's own file (``Shape.materialize_async``): its ``path:``, else
    its name with the extension of the format it is kept in. With no
    ``object`` it is every part of the package whose geometry is what its
    manufacturing makes (``part_config_manufacturing.implied_type``).

    ``inline`` hands each route back rather than writing it here: written into
    a directory PartCAD holds and removes, read back through it, and answered
    as ``files`` (``name`` and bytes) in place of ``filepath`` - no path on this
    machine goes out (specification 20). It is what the MCP ``design_cam`` tool
    asks; ``output_dir`` and ``materialize``, which write here, are refused
    beside it.
    """
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    inline = params.get("inline")
    if inline is not None:
        try:
            inline = pc.output.as_flag(inline, "inline")
        except ValueError as e:
            raise JsonRpcError(INVALID_PARAMS, str(e)) from e
    if inline and (params.get("output_dir") or params.get("materialize")):
        raise JsonRpcError(
            INVALID_PARAMS,
            "'inline' hands the routes back; '%s' writes on the daemon's machine: ask for one or the other"
            % ("output_dir" if params.get("output_dir") else "materialize"),
        )

    selected, object_name, recursive = _request(params)
    package = ctx.resolve_package_path(selected)
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return None
    package = package_obj.name

    # Which of an object's machines to write for. None lets each object take the
    # one it names, and refuses the ones that name several -- the sentence says
    # which they are, because a default nobody picked is a program for the wrong
    # machine.
    machine = params.get("machine")
    if recursive:
        packages = [
            p["name"] for p in ctx.get_all_packages(parent_name=package, has_stuff=True, exclude=_excluded(ctx, params))
        ]
    else:
        packages = [package]

    if recursive and object_name:
        # Only the packages that have such an object. A package of the subtree
        # that declares no object of that name has not failed to route one, and
        # counting it as a failure is what would make '...:panel' over a tree
        # exit non-zero for every tree but the one where every package has a
        # panel.
        targets = _targets(ctx, pc, packages, object_name, _routed_kind(params), _ROUTED)
        if not targets:
            _nowhere(pc, object_name, package)
            # Named among the failures as it was written, not qualified with the
            # package the walk started from: it is in none of them.
            return {"routes": [], "failed": [object_name]}
        packages = [target for target, _, _ in targets]

    staging = pc.records.make_staging("partcad-cam-") if inline else None
    try:
        with pc.logging.Process("CAM", package):
            results, failures = asyncio.run(
                _route_packages_async(
                    pc,
                    ctx,
                    packages,
                    object_name,
                    kind=_routed_kind(params),
                    implementation=params.get("implementation") or None,
                    machine=machine,
                    output_dir=staging or params.get("output_dir") or None,
                    quiet_misses=bool(recursive and object_name),
                    materialize=bool(params.get("materialize")),
                )
            )
        if inline:
            budget = _export_budget(ctx)
            results = [_route_handed_back(pc, result, failures, budget) for result in results]
            results = [result for result in results if result is not None]
    finally:
        if staging is not None:
            pc.records.remove_staging(staging)

    if not params.get("json"):
        for result in results:
            if result.get("filepath") or result.get("files"):
                pc.logging.info(pc.cam.route_report(result["object"], result))
            if result.get("written"):
                pc.logging.info("Materialized %s into %s" % (result["object"], result["written"]))
        if not results and not failures and not object_name:
            # Nothing was wrong and nothing was produced, which is a real answer
            # and one a user acting on an empty command line needs said out
            # loud: `pc cam` in a package where nothing says how it is made
            # otherwise looks exactly like a route that went somewhere the user
            # did not notice.
            #
            # Only where no object was named. A name that resolved to nothing
            # has already been reported as the object it is -- which is what the
            # user typed -- and saying that the package declares no
            # `manufacturing:` section on top of it answers a question nobody
            # asked, about a package that may be full of them.
            pc.logging.info("Nothing in %s declares how it is made, so no route was produced" % package)

    # The routes that were produced are returned whether or not others failed,
    # and the failure travels beside them as a name rather than as an exception.
    # Raising here discarded them at the RPC boundary: `pc cam --json` over a
    # package where one object of twenty is misconfigured printed nothing at
    # all, and the nineteen files on disk had no machine-readable record. What
    # the caller does with the pair is the caller's -- the CLI prints the array
    # and then exits non-zero, which is the behaviour this always documented.
    return {
        "routes": results,
        "failed": sorted(name for name, _ in failures),
    }


def _route_handed_back(pc, result, failures, budget):
    """A route written into the held staging directory, as an inline answer hands it back: its file's name and bytes,
    and no path; None, and a failure said, where nothing was written there or it is more than 'budget' hands out."""
    path = result.pop("filepath", None)
    result.pop("written", None)
    content = pc.records.read_written(path, limit=budget.limit) if path else None
    if content is None:
        pc.logging.error(
            "%s: no route was handed back: none was written, or it is more than one request may hand out (%s: %s)"
            % (result.get("object"), _size_text(budget.limit), budget.whose)
        )
        failures.append((result.get("object"), None))
        return None
    result["files"] = [{"name": os.path.basename(path), "content": content}]
    return result


# The kinds of object a machine cuts: a sketch is a profile, a part a solid.
_ROUTED = ("part", "sketch")


def _routed_kind(params):
    """'-s' when it was given, and None to have the name looked up."""
    return "sketch" if params.get("sketch") else None


async def _route_packages_async(
    pc,
    ctx: "Context",
    packages,
    object_name,
    kind,
    implementation,
    output_dir,
    machine=None,
    quiet_misses=False,
    materialize=False,
):
    """Route the objects of every package named, reporting each as it lands.

    Bounded the way a recursive render is bounded, and for the same reason: what
    keeps the machine busy is the sandbox process budget, so enough objects to
    keep that budget full is all the concurrency there is any use for.

    Nothing is cancelled when one object fails. A route is a file, and a package
    interrupted half way through writing them is worse than one that finishes
    and reports.

    ``quiet_misses`` is a walk of a subtree for one name ('...:panel'). There a
    package that has the object but does not say how it is made has not failed
    to route anything -- it was never asked -- so it goes unreported, and only a
    walk that routed nothing at all is the failure.
    """
    import asyncio

    from partcad import printers
    from partcad.sandbox_lock import process_slots

    # The packages PartCAD ships inside itself are loaded on demand, by the
    # first thing that asks what file types exist. Ask once here, before
    # anything runs, so that several objects arriving at that question together
    # do not each import them -- the same thing a recursive render does.
    pc.output.all_formats(ctx)

    shapes = []
    unresolved = []
    seen = set()
    for package in packages:
        target, obj = package, object_name
        if obj:
            # Resolved against the package being routed rather than the current
            # one: a '//elsewhere:name' names its own package whichever package
            # it was reached from, and an unqualified name means one object in
            # each of them. The same resolution a recursive render and a
            # recursive test do.
            target, obj = pc.utils.resolve_resource_path(package, obj)
            if (target, obj) in seen:
                continue
            seen.add((target, obj))
        prj: Optional["Project"] = ctx.get_project(target)
        if prj is None:
            pc.logging.error("Package %s is not found" % target)
            if obj:
                # The same rule as the `not named` case below, one step
                # earlier: naming an object is asking about it, so failing to
                # find the *package* it named is as much a failure as failing
                # to find the object in a package that exists. Without this,
                # `pc cam //missing:panel` logged the error and exited 0.
                unresolved.append("%s:%s" % (target, obj))
            continue
        if obj is None:
            # The whole package: every sketch and part of it that says how it
            # is made, under 'manufacturing:' -- or, materializing, every part
            # whose geometry is what its manufacturing makes.
            if materialize:
                shapes.extend(await _materializable_shapes_async(prj))
            else:
                shapes.extend(await prj.routable_shapes_async())
            continue

        if materialize:
            found = await prj.get_part_async(obj, quiet=True)
            named = [found] if found is not None else []
        elif await _kind_of_async(ctx, target, obj, kind, _ROUTED) == "sketch":
            named = await prj.routable_shapes_async(sketches=[obj])
        else:
            named = await prj.routable_shapes_async(parts=[obj])
        if not named:
            # The getter has already said which object it could not find, and
            # in which package. What this adds is the failure itself: without
            # it a typo came back as an empty *success*, and a caller reading
            # the result rather than the log -- the IDE, or anything piping
            # `--json` -- saw a package where nothing needed routing.
            if not quiet_misses:
                unresolved.append("%s:%s" % (target, obj))
            continue
        shapes.extend(named)

    if quiet_misses and not shapes:
        # A walk of the subtree that routed nothing: the name is the one thing
        # that was asked about, so it is the one thing reported, once.
        unresolved.append(object_name)

    at_once = asyncio.Semaphore(max(1, process_slots.count))

    async def route(shape: "Shape"):
        async with at_once:
            # A safe point (see 'cancellation'): this object's turn has come.
            cancellation.check()
            if materialize:
                made = await shape.materialize_async(
                    ctx,
                    machine=machine,
                    implementation=implementation,
                    write=True,
                    output_dir=output_dir,
                    discard_route=False,
                )
                await _say_for_no_printer_async(ctx, pc, shape, made)
                # What travels back is what was written and what it came to:
                # the product itself is the file.
                return {
                    "object": "%s:%s" % (shape.project_name, shape.name),
                    "filepath": made.get("route"),
                    "written": made.get("written"),
                    "stats": made.get("stats") or {},
                    "warnings": [],
                }
            try:
                # For the printer it is printed on, where the shop or the
                # service it is bought from says which ('partcad.printers').
                shape = await printers.as_made_async(ctx, shape)
            except ValueError as e:
                raise pc.cam.CamConfigError("%s:%s: %s" % (shape.project_name, shape.name, e)) from e
            return await shape.route_async(ctx, implementation=implementation, output_dir=output_dir, machine=machine)

    produced = await asyncio.gather(*[route(shape) for shape in shapes], return_exceptions=True)

    results = []
    failures: list[tuple[str, Optional[BaseException]]] = [(name, None) for name in unresolved]
    for shape, result in zip(shapes, produced):
        name = "%s:%s" % (shape.project_name, shape.name)
        if not isinstance(result, BaseException):
            results.append(result)
            continue
        if isinstance(result, (pc.cam.CamConfigError, pc.cam.CamFailed)):
            # Both are answers to the user's question rather than faults of the
            # machinery: the section is wrong, or the implementation was asked
            # and did not deliver. Reported as the sentence each carries.
            pc.logging.error(str(result))
        elif isinstance(result, pc.runtime.SandboxUnavailable):
            # No sandbox to produce the route in is the same answer as an
            # implementation that was asked and could not run: the object has no
            # route, and the machine is why. Reported the way `pc cae` reports
            # it, with both remedies rather than a traceback.
            pc.logging.error(
                pc.cam.dysfunction_report(
                    name,
                    implementation or "the configured implementation",
                    result,
                    remedy=pc.cam.NO_RUNTIME_REMEDY,
                )
            )
        else:
            raise result
        failures.append((name, result))
    return results, failures


async def _say_for_no_printer_async(ctx, pc, shape, made) -> None:
    """Say that a route written with a part's own file is not the one its printer runs, where there is such a printer.

    The file is the part's, on every machine, whatever is in anybody's shop: so
    it is made of the part as it is declared, and so is the route beside it.
    """
    from partcad import printers

    if not made.get("route"):
        return
    try:
        printed = await printers.as_made_async(ctx, shape)
    except ValueError as e:
        pc.logging.debug("%s: which printer it is printed on cannot be told: %s" % (shape.name, e))
        return
    printer = printers.of_part(printed)
    if printer is not None:
        pc.logging.warning(
            "%s:%s: '%s' is the route of the part as it is declared, which its file is made of, and not a program for %s:"
            " 'pc design cam' without '--materialize' writes that one"
            % (shape.project_name, shape.name, os.path.basename(made["route"]), printer["printer"])
        )


async def _materializable_shapes_async(prj: "Project"):
    """The parts of a package whose geometry is what their manufacturing makes, in a stable order."""
    from partcad.part_config_manufacturing import IMPLIED_TYPE_KEY, implied_type

    shapes = []
    for name, config in sorted((prj.object_configs("part") or {}).items()):
        if not isinstance(config, dict):
            continue
        if not config.get(IMPLIED_TYPE_KEY) and not implied_type(config):
            continue
        part = await prj.get_part_async(name, quiet=True)
        if part is not None:
            shapes.append(part)
    return shapes


def _cam_part(ctx: "Context", pc, params):
    """The part a CAM tab request names, and its full name; refused when it names no part."""
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None, None
    package, object_name = resolved
    path = _qualified(package, object_name)
    part = ctx.get_part(path)
    if part is None:
        raise JsonRpcError(USAGE_ERROR, "Part %s is not found" % path)
    return part, path


@_in_workshop
def cam_settings(session: "Session", params):
    """What the Digital Thread's CAM tab shows of a part: how it is made, and every setting of its machine.

    Not a CLI command. ``package`` and ``object`` name the part. Read off its
    declaration and the configuration schema -- nothing is built or run -- which
    is what makes it cheap enough to ask on every show of a part, the way
    ``cae.list`` is for the Analysis tabs; the tab is enabled by its answer.

    Answers ``{object, method, description, machine, machines, declared, design,
    instructions, error, controls, materialized}`` (`partcad.cam_view.settings`):
    ``controls`` is a row per setting the machine takes, in the order the schema
    states them -- ``key``, ``type`` (``length``, ``feed``, ``count``,
    ``fraction``, ``number``, ``axis``, ``choice`` or ``text``), ``choices``,
    ``minimum``/``maximum``, ``description``, the ``value`` the part states as
    it is written, and the ``default`` taken where it states none -- and
    ``materialized`` is ``{path, exists}`` for a part whose geometry is what its
    machine makes. ``printer`` names the printer a printed part is printed on,
    where the shop or whoever it is bought from has one, and the defaults are
    that printer's. For a part that is not made by following a route the answer
    is ``{object, method, description, refused}``, ``refused`` saying why.
    """
    from partcad import cam_view, printers

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    part, _ = _cam_part(ctx, session.partcad, params)
    if part is None:
        return None
    try:
        part = asyncio.run(printers.as_made_async(ctx, part))
    except ValueError as e:
        # Its settings are shown all the same, and why nothing is made with them.
        return {**cam_view.settings(ctx, part), "error": str(e)}
    return cam_view.settings(ctx, part)


def _restore_cam_config(project: "Project", config_path: str, before: bytes, saved: bytes) -> None:
    """Restore an unchanged saved declaration as complete bytes, under its edit lock."""
    import contextlib
    import shutil
    import tempfile

    with project._editing():
        if os.path.realpath(project.config_path) != config_path:
            raise ValueError("partcad.yaml changed its target since the settings were saved")
        try:
            current = Path(config_path).read_bytes()
        except FileNotFoundError:
            raise ValueError("partcad.yaml changed since the settings were saved: the file no longer exists") from None
        if current != saved:
            raise ValueError("partcad.yaml changed since the settings were saved")
        temporary = None
        try:
            # Binary output preserves the snapshot's line endings and encoding.
            # Close the temporary file before replacing it, including on Windows.
            with tempfile.NamedTemporaryFile(mode="wb", dir=os.path.dirname(config_path), delete=False) as f:
                temporary = f.name
                f.write(before)
            shutil.copymode(config_path, temporary)
            os.replace(temporary, config_path)
        finally:
            if temporary is not None:
                with contextlib.suppress(OSError):
                    os.remove(temporary)


def cam_save(session: "Session", params):
    """Write the CAM tab's settings into a part's declaration, and its product again where it was materialized.

    Not a CLI command: the CAM tab's Save. ``package`` and ``object`` name the
    part; ``machine`` is which of its machines the settings are of (absent: the
    one it names, else its method's usual one); ``settings`` maps each setting to
    its value as typed -- ``"20%"``, ``"0.2 mm"``, ``3`` -- or to null to take it
    out. They are written into the part's ``manufacturing: <machine>:`` section of
    its package's ``partcad.yaml``, the rest of the file kept as it was
    (`partcad.cam_view.save_settings`), and refused, with nothing written, when
    the machine does not take them.

    A daemon method because it writes a declaration, like every other
    package-mutating command; the package is then read again, and where the
    part's geometry was materialized -- its file is there -- what the machine
    makes with the saved settings is written over it
    (``Shape.materialize_async(write=True)``), so that the declaration and the
    file cannot come to disagree.

    Where the product cannot be made again, the declaration is put back as it was
    only if it still holds what this Save wrote. A later edit is kept instead,
    and the Save refused with why the settings were not restored: the declaration
    and the materialized file can now disagree. Snapshot, save and comparison
    use the package's edit lock; the rebuild holds no edit lock.

    Answers ``{object, config, materialized, stats}``: the file written, where the
    product went (or null), and what it came to.
    """
    import asyncio

    from partcad import cam_view

    ctx = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    part, path = _cam_part(ctx, pc, params)
    if part is None:
        return None
    if not cam_view.made_by_machine(part):
        # Said of every part a machine does not make.
        raise JsonRpcError(USAGE_ERROR, cast(str, cam_view.settings(ctx, part).get("refused")))
    settings = params.get("settings")
    if settings is None:
        settings = {}
    machine = params.get("machine") or None
    checked = _cam_request({"cam": {"machine": machine, "settings": settings}})
    assert checked is not None
    project = ctx.get_project(part.project_name)
    config_path = getattr(project, "config_path", None)
    before = None
    try:
        with project._editing():
            if config_path and os.path.isfile(config_path):
                config_path = os.path.realpath(config_path)
                before = Path(config_path).read_bytes()
            written = cam_view.save_settings(ctx, part, machine=checked.get("machine"), values=checked["settings"])
            if before is not None:
                assert config_path is not None
                saved = Path(config_path).read_bytes()
    except pc.cam.CamConfigError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    pc.logging.info("Saved the settings of %s into %s" % (path, written))
    # The package as it now reads: what is materialized is what the saved
    # declaration makes, and what the next request about it sees. Reloaded
    # because it was written here, not because a stat says so: one inside the
    # same tick as the file's last write, at the same size, says nothing
    # changed (see 'Context.reload_packages').
    ctx.reload_packages([part.project_name])
    fresh = ctx.get_part(path) or part
    answer = {"object": path, "config": written, "materialized": None, "stats": None}
    try:
        made = asyncio.run(cam_view.rematerialize_async(ctx, fresh, machine=checked.get("machine")))
    except Exception as e:  # pylint: disable=broad-except
        # A rebuild can take minutes. Another writer must not lose its edit
        # because this Save's earlier snapshot predates it.
        if before is not None:
            restore_failure = None
            assert config_path is not None
            try:
                _restore_cam_config(project, config_path, before, saved)
            except (OSError, ValueError) as restore_error:
                restore_failure = str(restore_error)
            try:
                ctx.reload_packages([part.project_name])
            except Exception as reload_error:  # pylint: disable=broad-except
                # An intervening edit can itself be unreadable. It must not
                # hide why Save failed or leave the old preview cached.
                pc.logging.warning("Could not reload %s after the failed Save: %s" % (config_path, reload_error))
            finally:
                cam_view.forget_products()
            if restore_failure is not None:
                raise JsonRpcError(
                    USAGE_ERROR,
                    "The part's file could not be rebuilt (%s). Settings were not restored: %s."
                    " The declaration and the materialized file may disagree." % (e, restore_failure),
                ) from e
            pc.logging.info("Put the settings of %s back as they were in %s" % (path, config_path))
        if isinstance(e, (pc.cam.CamConfigError, pc.cam.CamFailed)):
            raise JsonRpcError(
                USAGE_ERROR,
                "What the machine makes with these settings could not be written over the part's file, so the"
                " settings are as they were: %s" % e,
            ) from e
        raise
    if made is not None:
        answer["materialized"] = made["written"]
        answer["stats"] = made["stats"]
        pc.logging.info("Materialized %s into %s" % (path, made["written"]))
    return answer


def _commented(ctx: "Context", pc, params, name=None):
    """``(project, kind, declared name, full name, instance)`` of what a comment request is about.

    ``object`` (or ``name``, for one of a list) names a declaration, of the
    ``kind`` the request says or of the kind its name is, looked up among the
    kinds a bare name can be; no object at all is the package ``package`` names,
    with kind and declared name None. A parametrized name ('bolt;length=10') is
    its declaration's: the comments are on what is written. ``instance`` is the
    full name as asked, values and all: what is built to say where a thread's
    face is, so that it is pinned on the bolt the view shows.
    """
    from partcad.project import OBJECT_KIND_SECTIONS
    from partcad_utils.utils import parse_parameterized_name

    if name is None and not params.get("object"):
        package = ctx.resolve_package_path(params.get("package") or ".")
        project = ctx.get_project(package)
        if project is None:
            raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % package)
        return project, None, None, project.name, project.name
    if name is None:
        resolved = _resolve_object(ctx, pc, params)
        if resolved is None:
            raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % (params.get("package") or "."))
        package, object_name = resolved
        said = _said_kind(params)
    else:
        package, object_name = pc.utils.resolve_resource_path(
            ctx.resolve_package_path(params.get("package") or "."), name
        )
        said = None
    project = ctx.get_project(package)
    if project is None:
        raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % package)
    declared, _ = parse_parameterized_name(object_name)
    kind = _kind_of(ctx, package, declared, said)
    if kind is None:
        raise JsonRpcError(USAGE_ERROR, "%s is not found" % _qualified(package, object_name))
    # Every kind a package declares carries comments, and nothing else does.
    if kind not in OBJECT_KIND_SECTIONS:
        raise JsonRpcError(USAGE_ERROR, "A %s carries no comments of its own" % kind)
    return project, kind, declared, _qualified(package, declared), _qualified(package, object_name)


def _comment_file(project: "Project") -> dict:
    """Where a package's comments are written, and whether they can be: ``{config, directory, template}``."""
    path = getattr(project, "config_path", None)
    template = False
    if path and os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as stream:
                text = stream.read()
            template = any(opening in text for opening in ("{{", "{%", "{#"))
        except OSError:
            path = None
    else:
        path = None
    return {"config": path, "directory": getattr(project, "config_dir", None), "template": template}


def _comments_of(project: "Project", kind, declared, qualified, file) -> dict:
    """What one declaration (or the package, with kind None) says in its ``comments:``, as ``comment.list`` answers it."""
    from partcad.project import OBJECT_KIND_SECTIONS
    from partcad_utils import comments as pc_comments

    if kind is None:
        declaration = project.config_obj
        writable = True
    else:
        declaration = project.object_config(kind, declared)
        # Written only where this package's own file declares it: an object a
        # plugin supplies has nowhere to keep a comment.
        section = (getattr(project, "config_obj", None) or {}).get(OBJECT_KIND_SECTIONS.get(kind, ""))
        writable = isinstance(section, dict) and declared in section
    threads = []
    for index, thread in enumerate(pc_comments.threads(declaration)):
        if not thread:
            continue
        ref = pc_comments.thread_ref(thread)
        threads.append({"index": index, "ref": ref, "about": pc_comments.describe_ref(ref), "comments": thread})
    return {
        "object": qualified,
        "kind": kind,
        "package": project.name,
        "config": file["config"],
        "directory": file["directory"],
        "writable": bool(writable and file["config"] and not file["template"]),
        "threads": threads,
    }


def _attachment(project: "Project", item):
    """One attachment as a comment keeps it: relative to the package, '/'-separated.

    A client sends a file it was given on its command line as an absolute path,
    as 'pc add' does, since it does not share the daemon's working directory;
    one inside the package is written relative to it, and one outside refused --
    a comment is read wherever the package is, and an absolute path is read on
    one machine. A relative one is taken to be relative to the package already.
    Either is inside the package only where it still is once every '..' and
    every link on the way to it is followed -- 'photos/../../x.png', or a link
    out of the package, is not -- and is written as the file so found.
    """
    if not isinstance(item, str) or not item.strip():
        raise JsonRpcError(USAGE_ERROR, "An attachment is named by its file name, not by %r" % (item,))
    item = item.strip()
    directory = getattr(project, "config_dir", None) or ""
    # Rooted however this machine roots a path: '/x' is no file of the package
    # on Windows either, where Python 3.13 stopped calling it absolute (it is
    # on the current drive), and nor is 'C:x'.
    rooted = os.path.isabs(item) or item.startswith(("/", "\\")) or bool(os.path.splitdrive(item)[0])
    given = item if rooted else item.replace("\\", "/")
    inside = None
    if directory:
        root = os.path.realpath(directory)
        path = given if rooted else os.path.join(directory, *given.split("/"))
        try:
            inside = os.path.relpath(os.path.realpath(path), root).replace(os.sep, "/")
        except ValueError:
            # Windows: a path on another drive is relative to nothing here.
            inside = None
    if inside is None or inside in (".", "..") or inside.startswith("../") or os.path.isabs(inside):
        raise JsonRpcError(
            USAGE_ERROR,
            "'%s' is not inside the package '%s', and an attachment is a file of the package: copy it in first"
            % (item, project.name),
        )
    # As it was checked, with every link followed: 'jump/../x' read lexically
    # is 'x', and with 'jump' a link it is somewhere else altogether.
    return inside


async def _anchor_threads_async(ctx: "Context", shape: "Shape", threads) -> None:
    """Pin each thread of a part's or a sketch's that names a face or an edge: its ``at``, in the shape's own frame."""
    from partcad import measure
    from partcad_utils import comments as pc_comments
    from partcad_utils import selector_refs

    refs = [
        thread["ref"]
        for thread in threads
        if pc_comments.parse_element_ref(thread["ref"]) is not None or selector_refs.style(thread["ref"]) is not None
    ]
    if not refs:
        return
    tree = await shape.get_wrapped(ctx)
    if tree is None:
        return
    found = await measure.element_anchors(ctx, tree, refs, cacheable=shape.artifacts_cacheable())
    for thread in threads:
        at = found.get(thread["ref"]) if thread["ref"] else None
        if at is not None:
            thread["at"] = at


def comment_list(session: "Session", params):
    """The comments of objects, or of a package: ``pc comment list``.

    ``object`` names one declaration (of ``kind`` where the request says, as
    for every method that takes one); ``objects`` names several, each by its
    full name -- what the IDE's 3D view sends, one per distinct object its tree
    draws; neither is the package ``package`` names. Answers ``{"objects":
    {<full name>: {object, kind, package, config, directory, writable,
    threads}}}``: where each is declared, whether a comment can be written there
    (it is declared in its package's own file, and that file is not a Jinja2
    template), and its threads, each ``{index, ref, about, comments}`` -- its
    position in the declaration's list, which a reply names, what it is about
    and in words, and every comment of it oldest first. A name that is not
    found is answered ``{"object", "error"}`` rather than failing the rest.

    With ``anchors`` true, each thread of a part or a sketch that is about a
    face or an edge carries ``at``, a point on it in the shape's own frame in
    millimetres: what the 3D view pins its callout to. Worked out in a sandbox,
    and only then, since the shape has to be built for it.
    """
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    names = params.get("objects")
    if names is not None and (not isinstance(names, list) or not all(isinstance(n, str) and n for n in names)):
        raise JsonRpcError(USAGE_ERROR, "'objects' is a list of object names")
    anchors = bool(params.get("anchors"))
    files = {}
    answer = {}

    def one(name):
        # A safe point (see 'cancellation'): what follows can build a shape, and
        # the view that asked may have moved on to another object since.
        cancellation.check()
        project, kind, declared, qualified, instance = _commented(ctx, pc, params, name)
        if project.name not in files:
            files[project.name] = _comment_file(project)
        found = _comments_of(project, kind, declared, qualified, files[project.name])
        if anchors and kind in ("part", "sketch") and found["threads"]:
            shape = _getter(ctx, kind)(instance)
            if shape is not None:
                try:
                    asyncio.run(_anchor_threads_async(ctx, shape, found["threads"]))
                except Exception as e:  # pylint: disable=broad-except
                    # The threads are still worth showing, on the object as a
                    # whole, when where their faces are cannot be worked out.
                    pc.logging.warning("Where the comments on %s are could not be worked out: %s" % (qualified, e))
        return found

    if names is None:
        found = one(None)
        answer[found["object"]] = found
    else:
        for name in dict.fromkeys(names):
            try:
                answer[name] = one(name)
            except JsonRpcError as e:
                answer[name] = {"object": name, "error": str(e)}
    for found in answer.values():
        for thread in found.get("threads") or []:
            pc.logging.debug("%s: %s: %d comment(s)" % (found["object"], thread["about"], len(thread["comments"])))
    return {"objects": answer}


def comment_add(session: "Session", params):
    """Write a comment on an object, or on a package: ``pc comment add``.

    ``object`` (and ``kind``) name the declaration, as for ``comment.list``, and
    no object the package ``package`` names. ``thread`` is the index of the
    thread the comment answers, as ``comment.list`` gave it, and absent starts a
    thread of its own. ``answering`` is the first comment of that thread as
    ``comment.list`` gave it, and a reply that sends it is refused where the
    thread at ``thread`` no longer starts with it: a thread is named by its
    position, which moves when one before it is removed. ``ref`` is what inside
    the object it is about ('face:12',
    a link name: see 'partcad_utils.comments'). ``name`` is who wrote it, which
    the *client* reads from its own git configuration -- a daemon can be on
    another machine, whose configuration names somebody else -- and is refused
    when absent; ``date`` is when, and now when absent. ``text`` is Markdown, and
    ``attachments`` the files that go with it, relative to the package.

    A daemon method because it writes a declaration, like every other
    package-mutating command; the package is then read again. Answers
    ``{object, kind, config, thread, comment}``: the file written, the index of
    the thread the comment is in, and the comment as it was written.
    """
    from partcad_utils import comments as pc_comments

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    project, kind, declared, qualified, _ = _commented(ctx, pc, params)
    attachments = params.get("attachments")
    if attachments is not None and not isinstance(attachments, list):
        raise JsonRpcError(USAGE_ERROR, "'attachments' is a list of file names")
    attachments = [_attachment(project, item) for item in attachments or []]
    thread = params.get("thread")
    if thread is not None and (isinstance(thread, bool) or not isinstance(thread, int)):
        raise JsonRpcError(USAGE_ERROR, "'thread' is the index of a thread, as 'pc comment list' gives it")
    answering = params.get("answering")
    if answering is not None and (
        thread is None
        or not isinstance(answering, dict)
        or not all(isinstance(answering.get(k), str) for k in ("name", "date", "text"))
    ):
        raise JsonRpcError(
            USAGE_ERROR, "'answering' is the first comment of the thread 'thread' names, as 'comment.list' gave it"
        )
    try:
        written = pc_comments.entry(
            params.get("name"),
            params.get("text"),
            ref=params.get("ref"),
            attachments=attachments,
            when=params.get("date"),
        )
        index = project.add_comment(kind, declared, written, thread=thread, answering=answering)
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    pc.logging.info(
        "Commented on %s%s in %s"
        % (
            "the package %s" % qualified if kind is None else qualified,
            "" if "ref" not in written else " (%s)" % pc_comments.describe_ref(written["ref"]),
            project.config_path,
        )
    )
    # The package as it now reads, for whatever is asked next -- above all the
    # 3D view listing the comments again to show the one just written.
    ctx.reload_packages([project.name])
    _invalidate_context(session, params)
    return {"object": qualified, "kind": kind, "config": project.config_path, "thread": index, "comment": written}


def comment_locate(session: "Session", params):
    """Which face or edge of a part or a sketch a point is on, as a comment names it.

    Not a CLI command: what the IDE's 3D view asks when somebody clicks a part
    with "Comments" ticked, to say what the comment they are about to write is
    about. ``point`` is where the click landed, in the shape's own frame in
    millimetres, and ``tolerance`` how far from it, in millimetres, an edge
    still counts as clicked -- a few pixels' worth where it landed, which only
    the view knows. Answers ``{object, kind, ref, element, index, at, distance,
    numbered, style, about}``: what the comment is about, the element's two
    halves, the point of it nearest the click, how far that is, the element by
    its number, how ``ref`` is written, and ``ref`` in words. Worked out in a
    sandbox.

    ``ref`` is written the way the object's script selects things: a CadQuery
    selection of that one element for a part or a sketch made by CadQuery
    (``faces(">Z")``), a build123d one for one made by build123d
    (``faces().sort_by(Axis.Z)[-1]``), and its number (``face:12``) for
    anything else, or where no selection singles it out. ``style`` --
    ``cadquery``, ``build123d`` or ``number`` -- says which instead of the
    object's type.
    """
    import asyncio

    from partcad import measure
    from partcad_utils import comments as pc_comments
    from partcad_utils import selector_refs

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    point = params.get("point")
    if (
        not isinstance(point, list)
        or len(point) != 3
        or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in point)
    ):
        raise JsonRpcError(USAGE_ERROR, "'point' is [x, y, z] in millimetres")
    tolerance = params.get("tolerance") or 0.0
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not math.isfinite(tolerance):
        raise JsonRpcError(USAGE_ERROR, "'tolerance' is a length in millimetres")
    style = params.get("style")
    if style not in (None, selector_refs.CADQUERY, selector_refs.BUILD123D, _BY_NUMBER):
        raise JsonRpcError(
            USAGE_ERROR,
            "'style' is '%s', '%s' or '%s'" % (selector_refs.CADQUERY, selector_refs.BUILD123D, _BY_NUMBER),
        )
    refusal = "Only a part's or a sketch's faces and edges are located; '%s' is neither"
    _refuse_said_kind(params, ("part", "sketch"), refusal)
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    kind = _resolve_kind(ctx, params, package, object_name, ("part", "sketch"), refusal)
    path = _qualified(package, object_name)
    shape = _getter(ctx, kind)(path)
    if shape is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))
    if style is None:
        style = _selection_style(shape)
    asked = style if style in (selector_refs.CADQUERY, selector_refs.BUILD123D) else None

    async def locate():
        tree = await shape.get_wrapped(ctx)
        if tree is None:
            return None
        return await measure.locate_element(ctx, tree, point, float(tolerance), style=asked)

    found = asyncio.run(locate())
    if found is None:
        raise JsonRpcError(USAGE_ERROR, "%s has no face and no edge to comment on" % path)
    found["object"] = path
    found["kind"] = kind
    found["numbered"] = found.get("numbered") or found["ref"]
    found["style"] = selector_refs.style(found["ref"]) or _BY_NUMBER
    about = pc_comments.describe_ref(found["ref"])
    if found["style"] != _BY_NUMBER:
        # What the selection comes to, beside it: the reader sees which face it is.
        about = "%s (%s)" % (about, pc_comments.describe_ref(found["numbered"]))
    found["about"] = about
    return found


# What 'comment.locate' names an element by where no library's selection is wanted.
_BY_NUMBER = "number"


def _selection_style(shape: "Shape"):
    """How a comment on 'shape' selects a face or an edge: as its script would -- CadQuery's or build123d's way -- or by number.

    The type the object is finally made by: an alias or an enrich of a CadQuery
    part is CadQuery geometry, and is selected the way that part's script would.
    """
    from partcad_utils import selector_refs

    final = getattr(shape, "get_final_config", None)
    config = final() if callable(final) else getattr(shape, "config", None)
    made_by = (config or {}).get("type") if isinstance(config, dict) else None
    if made_by == "cadquery":
        return selector_refs.CADQUERY
    if made_by == "build123d":
        return selector_refs.BUILD123D
    return _BY_NUMBER


def supply_quote(session: "Session", params):
    """Where to buy what an object is made of, and for how much.

    One line item per thing to order -- a part, or a sub-assembly that is sold
    assembled, exactly as ``pc supply quote`` fills its cart -- and, under each,
    every supplier that has it, cheapest first. An object that is itself a part
    is one line item with its own suppliers under it.

    A supplier is asked once, for all it has of them, and an option's price is what
    that comes to for its line, with its share of the postage: ``together`` says what
    the whole quote is of and for, which is what its ``cartId`` orders. One that does
    not say what each comes to is asked about each on its own (see 'partcad.supply_quote').

    With ``quotes``, what the client keeps of them, the answer has ``records``: what became of
    each request to a supplier, for the client to keep. One that takes a while is not waited
    for: its option says so (``status``), and the answer when to ask again (``retryAfter``,
    in seconds). Whoever asked waits, and not this daemon (see 'partcad_utils.ask_again').

    ``choices`` (or ``bvb``, see ``_choices``) are the user's Build vs Buy
    choices: what they build is not quoted, what it is made of is (see
    ``ProviderCart.add_object``).
    """
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    path = _qualified(package, object_name)

    with pc.logging.Process("Supply", package, object_name):
        result = asyncio.run(
            _supply_quote_async(
                pc,
                ctx,
                path,
                qos=params.get("qos") or None,
                recursive=bool(params.get("recursive")),
                cheapest=bool(params.get("cheapest")),
                choices=_choices(params, path),
                asking=_quotes(ctx, params),
            )
        )
    result["object"] = path
    return result


def _quotes(ctx: "Context", params):
    """The quotes a request asks for, those its client has kept among them (see 'partcad.quote_requests').

    ``quotes`` is what the client keeps of them, by request id. A client that says nothing of
    it keeps none, and is waited for as long as a supplier's script is. ``refresh`` has
    every supplier asked anew.
    """
    from partcad.quote_requests import Quotes

    return Quotes(ctx, kept=params.get("quotes"), refresh=bool(params.get("refresh")))


async def _supply_quote_async(pc, ctx: "Context", path, qos, recursive, cheapest=False, choices=None, asking=None):
    """The body of 'supply_quote', once the request has been made sense of: 'partcad.supply_quote.quote_async'."""
    from partcad import supply_quote

    try:
        return await supply_quote.quote_async(
            ctx, path, qos=qos, recursive=recursive, cheapest=cheapest, choices=choices, asking=asking
        )
    except supply_quote.QuoteError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e


async def _item_suppliers(pc, ctx: "Context", cart_item, cart):
    """The suppliers of one line item, without complaining when there are none: see 'supply_quote.item_suppliers'."""
    from partcad import supply_quote

    return await supply_quote.item_suppliers(ctx, cart_item, cart)


# How long a client waits on 'supply.find' and 'supply.quote.cart' while they
# fill the cart and ask the suppliers about it: every supplier is a plugin, run
# in a sandbox that its first request may have to start (on Windows, minutes of
# silence), a manufacturer is handed models a CAD wrapper exports, and a store
# asks a service on the network. Run in the client, none of that was bounded;
# on the daemon, a client hearing nothing for its default five minutes gave up
# on a first 'pc supply find' that was merely starting the store's sandbox. A
# bound on the client's wait only: nothing here stops a supplier that is slow.
SUPPLY_WINDOW_SECONDS = 900.0


def _supply_window(pc, reason):
    """The window 'supply.find' and 'supply.quote.cart' do their work in (see SUPPLY_WINDOW_SECONDS)."""
    return pc.logging.Timeout(SUPPLY_WINDOW_SECONDS, "this", None, reason=reason)


async def _supply_cart_async(pc, ctx: "Context", params, cheapest=False):
    """The cart 'pc supply find' and 'pc supply quote' fill, from what the request names.

    ``objects`` are the command's ``object[[,material],count]`` arguments, each
    resolved against the context's current package; ``break_down`` breaks every
    assembly down to its parts (``-r``: not ``recursive``, which on a request
    is a walk over the packages below one); ``ignore_missing`` lets a quote go without what
    nobody supplies. ``bvb`` is every object's Build vs Buy choices, as the
    client read them on its own machine (see 'partcad_utils.shops'): the cart
    applies the ones of each object it is filled from, so that what the user
    builds is not looked for or quoted (see 'ProviderCart.add_object').
    """
    from partcad.plugin_provider_data_cart import ProviderCart

    objects = params.get("objects") or []
    if isinstance(objects, str):
        objects = [objects]
    if not objects:
        raise JsonRpcError(USAGE_ERROR, "Name at least one part, assembly or scene to supply")
    bvb = params.get("bvb")
    cart = ProviderCart(
        qos=params.get("qos") or None,
        ignore_missing=bool(params.get("ignore_missing")),
        cheapest=cheapest,
    )
    from partcad import procurement

    with procurement.hearing_why() as nobody_makes:
        try:
            await cart.add_objects(
                ctx,
                [str(spec) for spec in objects],
                recursive=bool(params.get("break_down")),
                bvb=_canonical_bvb(bvb) or None,
            )
        except Exception as e:
            raise JsonRpcError(USAGE_ERROR, "Nothing to supply: %s" % e) from e
    _say_who_makes_none(pc, ctx, cart, nobody_makes, params.get("provider"))
    return cart


def _say_who_makes_none(pc, ctx, cart, nobody_makes: dict, named) -> None:
    """Say of the parts no manufacturer makes, and that are not in the cart for it, why each does not.

    An error where the supplier the user named is one of them, or where
    nothing is left to buy: they asked for just that. A part that is bought as
    what it is made from is what it always was, and is not worth a word.
    """
    from partcad import procurement

    provider = ctx.get_provider(named) if named and nobody_makes else None
    for name, refusals in nobody_makes.items():
        if provider is not None and provider.name in refusals:
            pc.logging.error("%s does not make %s: %s" % (provider.name, name, refusals[provider.name]))
        elif not cart.parts:
            pc.logging.error("Nobody makes %s: %s" % (name, procurement.in_words(refusals)))
        else:
            pc.logging.debug("Not bought made to order: %s: %s" % (name, procurement.in_words(refusals)))
    if not cart.parts and not nobody_makes:
        pc.logging.info("Nothing is to be bought: what was named is made, and not from anything it names")


def supply_find(session: "Session", params):
    """``pc supply find``: who supplies each thing the objects are procured as.

    On the daemon rather than in the client because a provider is a plugin:
    asking one runs its code, in a sandbox or a container this daemon owns, and
    a manufacturer is handed the part's model, which a CAD wrapper exports.
    See ``_supply_cart_async`` for what the cart is filled with. ``provider``
    asks that one provider alone, as ``--provider`` does. Returns
    ``{cart item: [provider, ...]}``, the ones that have all of it - or, where
    no one has, the ones that have it together - and logs the same as the
    readable listing unless ``json`` is set. The listing also has the ones that
    have some of it, with how many. None when the provider named is not found or
    cannot supply a line that has to be had, after saying so.
    Who there is to ask, before anybody is, is ``supply_find_list``.
    """
    from partcad import procurement, supply_split

    ctx = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    qos = params.get("qos") or None

    with pc.logging.Process("SupplyFind", "this"), _supply_window(pc, "asking the suppliers"):
        cart = asyncio.run(_supply_cart_async(pc, ctx, params))

        suppliers = {}
        provider_name = params.get("provider")
        if provider_name:
            provider = ctx.get_provider(provider_name)
            if not provider:
                pc.logging.error(f"Provider {provider_name} not found.")
                return None
            if not provider.is_qos_available(qos):
                pc.logging.error(f"Provider {provider.name} cannot provide qos: {qos}.")
            # Whichever way it sells each line, as without '--provider': its own
            # SKU, or an alias's that the provider's package publishes, which
            # counts once that package is loaded (see 'Context.offer_at').
            procurement.load_suppliers(ctx, {provider.name: {}})
            for part_spec in cart.parts.values():
                suppliers[str(part_spec)] = []
                part_spec.refresh_offers(ctx)
                if asyncio.run(ctx.offer_at(provider, part_spec, cart)) is None:
                    if part_spec.optional:
                        pc.logging.info(f"Provider {provider.name} cannot provide {part_spec.name}: left out.")
                        continue
                    some = "".join(f": it has {n} of the {part_spec.count}" for _, n in supply_split.some_of(part_spec))
                    why = part_spec.refusal_by_provider.get(provider.name)
                    some = some or (f": {why}" if why else "")
                    pc.logging.error(f"Provider {provider.name} cannot provide {part_spec.name}{some}.")
                    return None
                suppliers[str(part_spec)].append(provider.name)
        else:
            suppliers = asyncio.run(ctx.find_suppliers(cart))
            pc.logging.debug(f"Suppliers: {suppliers}")
            # What no one has all of and some have together is had from them.
            for part_spec in cart.parts.values():
                shares = supply_split.share_out(part_spec)
                if not suppliers.get(str(part_spec)) and all(name for name, _count in shares):
                    suppliers[str(part_spec)] = [name for name, _count in shares]

        if not params.get("json"):
            pc.logging.info("The requested parts are available through the following suppliers:")
            items = {str(item): item for item in cart.parts.values()}
            for spec_str, supplier_list in suppliers.items():
                # In the order they were asked, which is the order a line is
                # taken in: what the first has of it, and the rest from the next.
                some = dict(supply_split.some_of(items[spec_str]))
                asked = [name for name in items[spec_str].stock_by_provider if name in some or name in supplier_list]
                suppliers_str = ""
                for supplier in asked + [name for name in supplier_list if name not in asked]:
                    of = f" ({some[supplier]} of {items[spec_str].count})" if supplier in some else ""
                    suppliers_str += "\n\t\t" + str(supplier) + of
                pc.logging.info(f"{spec_str}:{suppliers_str}")
    return suppliers


def supply_find_list(session: "Session", params):
    """``pc supply find --list``: who would be asked about each line of the cart, and nobody asked.

    Takes what ``supply_find`` takes and answers in the same shape: the
    providers of each line, in the order they would be asked, whether or not
    they have it. An empty list is a line nobody would be asked about, which is
    an answer here and not an error.

    A method of its own rather than a parameter of ``supply.find``: a daemon
    from before it - a warm one outlives an upgrade of the client that started
    it - ignores a parameter it does not know, and would ask every supplier,
    which is the one thing a client asking for this is told does not happen. A
    method it does not have it refuses.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    # In a window too: nobody is asked, but a supplier's package that is not
    # here yet is fetched to learn what it sells.
    with pc.logging.Process("SupplyList", "this"), _supply_window(pc, "looking up the suppliers"):
        return _suppliers_to_ask(pc, ctx, params)


def _suppliers_to_ask(pc, ctx, params):
    """What 'supply_find_list' answers and logs."""
    from partcad import procurement

    provider = None
    provider_name = params.get("provider")
    if provider_name:
        provider = ctx.get_provider(provider_name)
        if not provider:
            pc.logging.error(f"Provider {provider_name} not found.")
            return None

    async def look_up():
        # Filling the cart is where a manufacturer would be asked first, about
        # what it works: whether a part is bought made to order or as its stock.
        with procurement.asking_nobody():
            cart = await _supply_cart_async(pc, ctx, params)
            if provider is None:
                return {str(item): await ctx.suppliers_to_ask_async(item, cart) for item in cart.parts.values()}
            # Named, it is the one asked, whoever the packages name.
            asked = [provider.name] if provider.is_qos_available(cart.qos) else []
            return {str(item): list(asked) for item in cart.parts.values()}

    suppliers = asyncio.run(look_up())
    if not params.get("json"):
        pc.logging.info("The requested parts would be looked for at the following suppliers:")
        for spec, names in suppliers.items():
            pc.logging.info("%s:%s" % (spec, "".join("\n\t\t" + name for name in names) or " no supplier"))
    return suppliers


def supply_inventory(session: "Session", params):
    """One step of ``pc supply open``: where a supplier's inventory is, or an item in it, for the client to open.

    **Nothing is opened here, and no method opens anything**: a daemon can be
    remote, and the page belongs on the screen of whoever asked. The supplier
    is a plugin, which runs where every plugin does, and what it answers is an
    address (see 'Provider.open_inventory_async'). The client opens it, in the
    browser ``pc login`` signs in with ('partcad_client.browser.open_page').

    ``provider`` is the supplier. The item is optional, and is either ``vendor``
    and ``sku``, or ``object``, a part or an assembly - with the ``package`` it
    is in and the ``params`` it is made with, as anywhere - which is asked about
    by the vendor and the SKU it is ordered from that supplier by: its own, or
    an alias's that the supplier sells (see 'Context.offer_at').

    Answers ``{"provider": name, "vendor": ..., "sku": ..., "status": ...}``:

        "done"          'url' is what to open, or None for an inventory that is
                        no page, and 'message' what the supplier says of it
        "login"         'message' is what it needs the user to log in for
        "unsupported"   it has no 'open', which is optional: 'message' says so
        "failed"        'message' says what; what the plugin said is in the log
    """
    from partcad.plugin_provider import InventoryUnsupported

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    name = params.get("provider")
    if not name or not isinstance(name, str):
        raise JsonRpcError(USAGE_ERROR, "Name the supplier whose inventory to open")
    vendor, sku, spec = params.get("vendor"), params.get("sku"), params.get("object")
    if spec and (vendor or sku):
        raise JsonRpcError(USAGE_ERROR, "Name the item as an object, or by its vendor and SKU, not both")
    if bool(vendor) != bool(sku):
        raise JsonRpcError(USAGE_ERROR, "An item is named by its vendor and its SKU: name both")
    if spec:
        resolved = _resolve_object(ctx, pc, params)
        if resolved is None:
            return None
        spec = "%s:%s" % resolved

    # The window of 'supply.find', for its reason: a supplier's first request
    # can be minutes of silence, starting the sandbox it runs in.
    with pc.logging.Process("SupplyOpen", "this"), _supply_window(pc, "asking the supplier"):
        provider = ctx.get_provider(name)
        if not provider:
            raise JsonRpcError(USAGE_ERROR, "Provider %s not found" % name)

        answer = {"provider": provider.name, "vendor": vendor, "sku": sku}

        async def ask():
            if spec:
                # Known from here on, whatever the supplier makes of it.
                answer["vendor"], answer["sku"] = await _ordered_from_async(ctx, provider, spec)
            return await provider.open_inventory_async(answer["vendor"], answer["sku"])

        try:
            found = asyncio.run(ask())
        except InventoryUnsupported as e:
            return {**answer, "status": "unsupported", "message": str(e)}
        except RuntimeError as e:
            return {**answer, "status": "failed", "message": str(e)}
    if "login" in found:
        return {**answer, "status": "login", "message": found["login"]}
    return {**answer, "status": "done", "url": found["url"], "message": found["message"]}


async def _ordered_from_async(ctx: "Context", provider, spec):
    """The (vendor, SKU) the object 'spec' is ordered from 'provider' by.

    Its own record where there is no other way to order it. Where there is - an
    alias the supplier's package publishes, a store's own SKU of a standard
    part - it is the one the supplier has. Where it has none, it is still its
    own, which is what its package publishes: the user asked to look, and what
    is out of stock is there to be looked at. The first where there is neither.
    """
    from partcad import procurement
    from partcad.context import _is_within
    from partcad.plugin_provider_data_cart import ProviderCartItem, resolve_cart_object

    shape = resolve_cart_object(ctx, spec)
    if shape is None:
        raise JsonRpcError(USAGE_ERROR, "Part or assembly '%s' not found" % spec)
    # The aliases its package publishes count once it is loaded.
    procurement.load_suppliers(ctx, {provider.name: {}})
    item = ProviderCartItem()
    item.set_shape(shape, ctx=ctx)
    offers = item.candidates()
    if offers:
        chosen = None
        if len(offers) > 1:
            found = await ctx.offer_at(provider, item)
            if found is not None:
                chosen = found[0]
            else:
                sold_by = split_resource_path(provider.name)[0]
                names = [name for name, _record in offers]
                chosen = next((name for name in names if _is_within(split_resource_path(name)[0], sold_by)), None)
        item.use_offer(chosen or offers[0][0])
    if not item.vendor or not item.sku:
        raise JsonRpcError(
            USAGE_ERROR,
            "'%s' has no vendor and SKU to look it up by, nor has an alias of it: leave it out to open the inventory "
            "itself" % item.name,
        )
    return str(item.vendor), str(item.sku)


def _scrubbed_quote(value):
    """A quote as plain data: every 'ProviderRequestQuote' composed, and no 'binary'.

    What ``pc supply quote --json`` has always printed: the binary is the model
    a manufacturer was handed, which is no part of a price.
    """
    from partcad.plugin_request_provider_quote import ProviderRequestQuote

    if isinstance(value, ProviderRequestQuote):
        value = value.compose()
    if isinstance(value, dict):
        return {key: _scrubbed_quote(item) for key, item in value.items() if key != "binary"}
    if isinstance(value, (list, tuple)):
        return [_scrubbed_quote(item) for item in value]
    return value


def supply_quote_cart(session: "Session", params):
    """``pc supply quote``: one quote per supplier, for the cart the objects fill.

    Not ``supply.quote``, which is the IDE's Buy tab and asks every supplier of
    each line item: this one puts the whole cart to the suppliers chosen for its
    items, a cart per supplier, as an order would be placed - which is what its
    ``cartId`` is for. On the daemon for the reason 'supply_find' is. Takes
    what ``_supply_cart_async`` takes, ``provider`` as ``--provider`` and
    ``cheapest`` as ``--cheapest``.

    Returns ``{"quotes": {supplier: quote}, "leftOut": [{"name", "count"}]}``,
    the quotes as ``pc supply quote --json`` prints them - each with the ``status`` it
    has, and its ``requestId`` - and what nobody supplies that the cart may go without. The
    readable listing is logged unless ``json`` is set. None when the provider named is not found.

    A line the first supplier has some of is in more than one of the quotes,
    each for what that supplier is to supply of it (see 'supply_split').

    ``quotes`` and ``refresh`` are those of ``supply.quote``, and so are ``records`` and
    ``retryAfter`` in the answer. A quote that failed is an error in the log. ``wait`` is said by
    a client that asks again until there is no ``retryAfter``: nothing is listed to it before.
    """
    from partcad import supply_split

    ctx = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    with pc.logging.Process("SupplyQuote", "this"), _supply_window(pc, "asking the suppliers for quotes"):
        cart = asyncio.run(_supply_cart_async(pc, ctx, params, cheapest=bool(params.get("cheapest"))))
        pc.logging.debug("Cart: %s" % str(cart.parts))
        # Those that are asked for to choose by are quotes as well.
        asking = cart.asking = _quotes(ctx, params)

        provider_name = params.get("provider")
        if provider_name:
            provider = ctx.get_provider(provider_name)
            if not provider:
                pc.logging.error(f"Provider {provider_name} not found.")
                return None
            preferred_suppliers = asyncio.run(ctx.select_supplier(provider, cart))
            pc.logging.debug("Selected suppliers: %s" % str(preferred_suppliers))
        else:
            suppliers = asyncio.run(ctx.find_suppliers(cart))
            pc.logging.debug("Suppliers: %s" % str(suppliers))
            preferred_suppliers = ctx.select_preferred_suppliers(suppliers)
            pc.logging.debug("Preferred suppliers: %s" % str(preferred_suppliers))

        # What one supplier has some of is taken from it, and the rest from the next.
        preferred_suppliers = supply_split.split_lines(ctx, cart, preferred_suppliers)
        pc.logging.debug("Split between suppliers: %s" % str(preferred_suppliers))

        # What a scene holds, and with 'ignore_missing' anything, is quoted
        # without what nobody supplies: said here, and not a failure.
        missing = supply_split.missing(cart, preferred_suppliers)
        preferred_suppliers, left_out = ctx.drop_unsupplied_optional(cart, preferred_suppliers)
        supplier_carts = asyncio.run(ctx.prepare_supplier_carts(preferred_suppliers, cart))
        quotes = asyncio.run(ctx.supplier_carts_to_quotes(supplier_carts, asking=asking))
        pc.logging.debug("Quotes: %s" % str(quotes))
        rest = asking.rest()
        # Whoever waits asks again: it is listed to them once, when it is done.
        listed = not params.get("json") and not (params.get("wait") and ask_again.RETRY_AFTER in rest)

        if listed:
            pc.logging.info("The following quotes are received:")
            for supplier in sorted(quotes.keys(), reverse=True):
                needed = {name: item.count for name, item in cart.parts.items()}
                _list_quote(pc, supplier, quotes[supplier], needed)
        _say_what_failed(pc, quotes)
        if listed:
            if left_out:
                pc.logging.info("Left out, as nobody supplies them:")
                for name in left_out:
                    pc.logging.info(f"\t\t\t{name}#{missing.get(name, cart.parts[name].count)}")

    return {
        "quotes": {name: _quote_for_json(quote) for name, quote in quotes.items()},
        "leftOut": [{"name": name, "count": missing.get(name, cart.parts[name].count)} for name in left_out],
        **rest,
    }


def _list_quote(pc, supplier: str, quote, needed=None) -> None:
    """List one supplier's quote, or how far it is, and what it is of. 'needed' is how many of each the cart is for."""
    from partcad.render_overlay import price_label
    from partcad.supply_quote import as_price

    record = quote.record or {}
    status = record.get(ask_again.STATUS)
    if not supplier:
        pc.logging.info("No provider found:")
    elif quote.result:
        price = as_price(quote.result.get("price"))
        cart_id = quote.result.get("cartId")
        # In the currency it is in, which PartCAD has made sure
        # every quote says (see 'plugin_provider.with_currency').
        currency = quote.result.get("currency")
        # A quote may come with no price: a supplier that publishes
        # none says in its message what to ask for instead.
        label = "no price" if price is None else price_label(price, currency)
        pc.logging.info(f"\t\t{supplier}: {cart_id}: {label}")
        # What the price is of, where the supplier says: the
        # parts alone, before shipping and tax, say.
        if quote.result.get("message"):
            pc.logging.info(f"\t\t\t{quote.result['message']}")
    elif status in ask_again.UNFINISHED:
        pc.logging.info(f"\t\t{supplier}: {ask_again.in_words(record)}")
    else:
        pc.logging.info(f"\t\t{supplier}: No quote received")
        if not status:
            return
    if record.get("id"):
        pc.logging.info(f"\t\t\trequest {record['id']}")

    for part in quote.cart.parts.values():
        # Which SKU, where it is not the part's own: an alias's,
        # the pack or the store the supplier sells it as.
        via = getattr(part, "via", None)
        sold_as = f" (as {via}: {part.vendor} {part.sku})" if via else ""
        # And of how many, where the rest is another supplier's.
        all_of_it = (needed or {}).get(part.name, part.count)
        of = f" (of {all_of_it})" if all_of_it != part.count else ""
        pc.logging.info(f"\t\t\t{part.name}#{part.count}{of}{sold_as}")


def _say_what_failed(pc, quotes: dict) -> None:
    """An error for each supplier that did not quote: what the client keeps says why, and a script reads the exit code."""
    for supplier, quote in quotes.items():
        record = quote.record or {}
        # Said once, to somebody who asks again about the others.
        if supplier and record.get(ask_again.STATUS) == ask_again.FAILED and not record.get("kept"):
            pc.logging.error("%s did not quote: %s" % (supplier, record.get("error") or "it did not say why"))


def _quote_for_json(quote) -> dict:
    """A quote as ``--json`` prints it: what it is of, the answer, and where the request for it is."""
    printed: Any = _scrubbed_quote(quote)
    record = quote.record
    if record:
        printed["requestId"] = record["id"]
        printed[ask_again.STATUS] = record[ask_again.STATUS]
        said = (ask_again.RETRY_AFTER, ask_again.MESSAGE, ask_again.ERROR, ask_again.EXPIRES_IN)
        printed.update({key: record[key] for key in said if record.get(key)})
    return printed


def supply_quote_request(session: "Session", params):
    """Ask one supplier again for one quote: to go on with it, to retry it, or to have it anew.

    ``pc supply quote --request-id``, and "Resume" and "Request again" in the IDE's Quotes view.
    ``quote`` is the record the client keeps of it (see 'partcad_utils.quotes'): its
    ``provider``, ``items`` and ``qos`` say what to ask, and its ``state`` where the supplier
    was. With ``refresh`` it is asked for as if it never had been.

    Answers what ``supply.quote.cart`` does, about the one. Its ``id`` is another where what is
    asked for is no longer the same - the part was changed, or goes elsewhere: that is a
    request of its own, which starts anew.
    """
    from partcad.plugin_provider_data_cart import ProviderCart, ProviderCartItem
    from partcad.plugin_request_provider_quote import ProviderRequestQuote
    from partcad.quote_requests import Quotes, quote_of

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    record = params.get("quote")
    items = record.get("items") if isinstance(record, dict) else None
    if (
        not isinstance(record, dict)
        or not isinstance(record.get("provider"), str)
        or not isinstance(items, list)
        or not items
        or not all(isinstance(one, dict) and one.get("name") and isinstance(one.get("count"), int) for one in items)
    ):
        raise JsonRpcError(USAGE_ERROR, "Name the quote to ask for again: its 'provider', and the 'items' it is of")

    async def fill(provider):
        # What this supplier's own cart held, line by line: nothing is to be chosen again.
        cart = ProviderCart(qos=record.get("qos") or None)
        for one in items:
            item = ProviderCartItem()
            await item.set_spec(ctx, "%s#%d" % (one["name"], one["count"]))
            item.refresh_offers(ctx)
            item = cart.add_item(item)
            if one.get("via") and not item.use_offer(one["via"]):
                raise ValueError("'%s' is no longer sold as '%s'" % (one["name"], one["via"]))
            await provider.load(item)
        return cart

    async def ask(provider):
        request = ProviderRequestQuote(await fill(provider))
        request.record = await asking.ask_async(provider, request)
        request.set_result(quote_of(request.record))
        return request

    with pc.logging.Process("SupplyQuote", "this"), _supply_window(pc, "asking the supplier for the quote"):
        from partcad import procurement

        provider = ctx.get_provider(record["provider"])
        if not provider:
            raise JsonRpcError(USAGE_ERROR, "Provider %s not found" % record["provider"])
        # The aliases its package publishes count once it is loaded.
        procurement.load_suppliers(ctx, {provider.name: {}})
        asking = Quotes(ctx, kept={str(record.get("id")): record}, refresh=bool(params.get("refresh")))
        try:
            quote = asyncio.run(ask(provider))
        except Exception as e:  # pylint: disable=broad-except
            raise JsonRpcError(USAGE_ERROR, "It cannot be asked for again: %s" % e) from e
        rest = asking.rest()
        if not params.get("json") and not (params.get("wait") and ask_again.RETRY_AFTER in rest):
            _list_quote(pc, provider.name, quote)
        _say_what_failed(pc, {provider.name: quote})
    return {"quotes": {provider.name: _quote_for_json(quote)}, "leftOut": [], **rest}


# What can be bought, and so priced: see 'supply_prices'.
_PRICED = ("part", "assembly", "scene")


def supply_prices(session: "Session", params):
    """What each component of an object costs: its share of the object's quote.

    What the IDE's 3D view writes on every component when "Component prices" is
    ticked, and what ``pc render --with-component-prices`` writes on a picture:
    the quote ``supply.quote`` answers -- one line item per thing to order, each
    supplier asked once for all of them it has -- shared out over what the object is made
    of, by the rule in `partcad.component_prices`. Answered by the full name of
    each object (``<package>:<name>``), which is what every node of the tree the
    viewer shows carries, so a part placed a hundred times is one entry:
    ``{"object": ..., "prices": {name: {"price": <number>, "currency": <code or
    None>}}}``. A component nobody quoted is absent rather than free, and so is one that
    a supplier is still to quote: ``quotes``, ``records`` and ``retryAfter`` are those of
    ``supply.quote``, and what that was told is not asked for again.
    """
    import asyncio

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    refusal = "Only parts, assemblies and scenes are bought; '%s' is none of them"
    _refuse_said_kind(params, _PRICED, refusal)
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    path = _qualified(package, object_name)
    kind = _resolve_kind(ctx, params, package, object_name, _PRICED, refusal)
    shape = _getter(ctx, kind)(path)
    if shape is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))

    with pc.logging.Process("Prices", package, object_name):
        asking = _quotes(ctx, params)
        prices = asyncio.run(_component_prices_async(pc, ctx, shape, qos=params.get("qos") or None, asking=asking))
    return {"object": path, "prices": prices, **asking.rest()}


# What is made of a material: what has faces for the "Materials" callout to find.
_MADE_OF = ("part", "assembly", "scene")


def assembly_explode(session: "Session", params):
    """How far each item of an assembly moves when the assembly is pulled apart.

    Not a CLI command: what the explode slider of the Digital Thread's 3D view
    asks, once somebody moves it. The items are on screen already, so they are
    moved there, by the slider's share of the answer, and nothing is drawn again.
    ``package`` and ``object`` name the assembly. Answers ``{"object": ...,
    "offsets": [[x, y, z], ...], "ports": {...}}``: one offset per item of the assembly, in the
    order its tree lists them, in millimetres in the frame their locations are in
    -- the offsets ``exploded=true`` draws the assembly with
    (`partcad.assembly_explode`), so that the slider's far end is that view.
    ``ports`` is which item, by its index, each port the assembly maps from one
    is on: those are drawn as the assembly's own, and move with that item.

    Only an assembly has items joined to one another: anything else is refused, a
    scene included, and so is an assembly that is drawn exploded already.
    """
    import asyncio

    from partcad import assembly_explode as pc_explode
    from partcad import assembly_ports as pc_ports

    async def answer():
        offsets = await pc_explode.view_async(ctx, assembly)
        return {"object": path, "offsets": offsets, "ports": await pc_ports.items_of_ports_async(assembly, ctx)}

    ctx = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    refusal = "Only an assembly can be pulled apart; '%s' is not one"
    _refuse_said_kind(params, ("assembly",), refusal)
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    path = _qualified(package, object_name)
    _resolve_kind(ctx, params, package, object_name, ("assembly",), refusal)
    assembly = ctx.get_assembly(path)
    if assembly is None:
        raise JsonRpcError(USAGE_ERROR, "Assembly %s is not found" % path)
    # Where an item goes is worked out from how big it is, which building it says.
    _stage_subassemblies(session, ctx, assembly)
    with pc.logging.Process("Explode", package, object_name):
        try:
            return asyncio.run(answer())
        except ValueError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e


def cmf_clusters(session: "Session", params):
    """Where each material of an object is: its clusters, one callout each.

    What the IDE's 3D view writes when "Materials" is ticked, and what ``pc render
    --with-materials`` writes on a picture: the faces of one material, of one part
    or of several, that touch or are closer than ``distance`` millimetres --
    ``materialClusterDistance`` from the user configuration unless the request
    says -- gathered into clusters by the rule in the wrappers'
    ``material_clusters``, which runs in a sandbox. ``{"object": ..., "distance":
    <mm>, "clusters": [{"material", "name", "at", "nodes", "faces"}, ...]}``: each
    cluster's material and what a person reads it as, the point of it the callout
    is pinned to in the frame of the object, the path of every node of the
    object's tree with a face in it (the paths the viewer's tree names its nodes
    by), and how many faces it is. A face nothing names a material for is in none,
    and an object none of whose faces has one is said, as a WARNING, in the words
    ``pc render --with-materials`` says it in (``render_overlay.NO_MATERIALS``).

    ``section`` is the cross-section the 3D view shows the object cut to, as
    ``render.inline`` takes one: the tree is cut to it first, so that a callout
    names only what is drawn. A cut keeps every node where it was, so the paths
    are the uncut tree's.
    """
    import asyncio

    from partcad import render_overlay

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    distance = params.get("distance")
    if distance is None:
        distance = render_overlay.material_distance(ctx)
    elif (
        isinstance(distance, bool)
        or not isinstance(distance, (int, float))
        or not math.isfinite(distance)
        or distance < 0
    ):
        # Infinity among them, which JSON's '1e400' decodes to: every pair of
        # pieces of a material would be measured apart.
        raise JsonRpcError(USAGE_ERROR, "'distance' is a length in millimetres, nought or more: %r" % (distance,))
    section = _section(params)

    refusal = "Only parts, assemblies and scenes are made of materials; '%s' is none of them"
    _refuse_said_kind(params, _MADE_OF, refusal)
    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, object_name = resolved
    path = _qualified(package, object_name)
    kind = _resolve_kind(ctx, params, package, object_name, _MADE_OF, refusal)
    shape = _getter(ctx, kind)(path)
    if shape is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))
    if kind in ("assembly", "scene"):
        # The clusters are found from the object's tree, so an assembly is
        # built for them: phase one of that build, as for every other request
        # that ends in one (see '_stage_named_object').
        _stage_subassemblies(session, ctx, shape)

    with pc.logging.Process("Materials", package, object_name):
        clusters = asyncio.run(_material_clusters_async(ctx, shape, float(distance), section))
        materials = {cluster.get("material") for cluster in clusters}
        if clusters:
            pc.logging.info(
                "%s: %d cluster(s) of %d material(s), %g mm apart at most"
                % (path, len(clusters), len(materials), float(distance))
            )
        else:
            # Asked for the materials and given none: said here, in the log,
            # where every client hears it - the IDE shows a warning of the
            # daemon's in front of the user - and in the words 'pc render
            # --with-materials' says it in, rather than by each client.
            pc.logging.warning("%s: %s" % (path, render_overlay.NO_MATERIALS))
    return {"object": path, "distance": float(distance), "section": section, "clusters": clusters}


async def _material_clusters_async(ctx: "Context", shape, distance, section=None):
    """The clusters of each material of 'shape', cut to 'section' first if there is one: see 'cmf_clusters'."""
    from partcad import measure, shape_section

    cacheable = shape.artifacts_cacheable()
    tree = await shape.get_wrapped(ctx)
    if tree is None:
        return []
    if section is not None:
        tree = await shape_section.section_async(ctx, tree, section, cacheable=cacheable, owner=shape.section_owner())
    return await measure.material_clusters(ctx, tree, distance, cacheable=cacheable)


async def _component_prices_async(pc, ctx: "Context", shape, qos=None, asking=None):
    """What each component of 'shape' costs, by full name: see 'supply_prices'.

    The price source a render's overlay carries, too, so that a picture and the
    3D view beside it cannot come to price one part two ways. Only a part, an
    assembly or a scene is ever bought; anything else has no components to
    price, and is answered with none rather than with a quote that fails.
    """
    from partcad import component_prices

    if getattr(shape, "kind", None) not in _PRICED:
        return {}
    path = "%s:%s" % (shape.project_name, shape.name)
    quote = await _supply_quote_async(pc, ctx, path, qos=qos, recursive=False, asking=asking)
    names = await component_prices.component_names_async(shape)
    return await component_prices.prices_async(ctx, names, quote["items"])


def plugin_login(session: "Session", params):
    """One step of 'pc login <package>:<plugin>': ask the plugin, and say what it answered.

    The plugin runs here, in the daemon's sandbox, because that is where every
    plugin runs. The browser it may ask for does not open here, and there is no
    method that opens one: a daemon can be remote, and a sign-in window belongs
    on the screen of whoever typed 'pc login'. So a step that needs the browser
    is answered with what the browser is to do, the client does it, and calls
    this again with the result appended to 'browser' -- the plugin's own
    'partcad_login.open_browser' then returns it (see 'wrappers/plugin_login.py').

    Answers {"plugin": "<package>:<plugin>", "status": ...}:

        "done"          logged in; 'parameters' are what to save as the user's
                        overrides of the plugin, under 'plugin', and 'message' says so;
                        those named in 'shared' are the package's, and are saved
                        under 'package' instead
        "browser"       'spec' is what the browser is to do
        "instructions"  'non_interactive' was asked for and the plugin needs
                        what only a person can get: 'spec' is what the browser
                        would have been asked, with the plugin's 'instructions'
        "failed"        'message' says why; what the plugin said is in the log

    'check' only checks the credentials there are; 'values' ({capture name:
    value}, 'pc login --set') answers the plugin's request for the browser.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    spec = params.get("plugin") or ""
    if ":" not in spec:
        raise JsonRpcError(USAGE_ERROR, "Name the plugin as '<package>:<plugin>', not '%s'" % spec)
    browser = params.get("browser") or []
    if not isinstance(browser, list) or not all(isinstance(result, dict) for result in browser):
        raise JsonRpcError(USAGE_ERROR, "'browser' must be a list of the results of the browser steps")
    values = params.get("values") or {}
    if not isinstance(values, dict) or not all(isinstance(v, (str, int, float)) for v in values.values()):
        raise JsonRpcError(USAGE_ERROR, "'values' must map capture names to values")

    package_name, plugin_name = pc.utils.resolve_resource_path(ctx.current_project_path, spec)
    project: Optional["Project"] = ctx.get_project(package_name)
    if project is None:
        raise JsonRpcError(USAGE_ERROR, "Package not found: %s" % package_name)
    full_name = "%s:%s" % (project.name, plugin_name)
    # Asked by its declaration first, so that a provider and a repository of
    # the same name are not mistaken for one another, and a name that is
    # neither costs no factory.
    if project.get_repository_config(plugin_name) is not None:
        plugin = project.get_repository(plugin_name)
    elif project.get_provider_config(plugin_name) is not None:
        plugin = project.get_provider(plugin_name)
    else:
        raise JsonRpcError(USAGE_ERROR, "'%s' declares no repository or provider '%s'" % (project.name, plugin_name))
    if plugin is None:
        return {"plugin": full_name, "status": "failed", "message": "%s could not be loaded" % full_name}

    from partcad.plugin import LoginUnsupported

    with pc.logging.Process("Login", full_name):
        try:
            step = asyncio.run(
                plugin.login(
                    browser,
                    check=bool(params.get("check", False)),
                    non_interactive=bool(params.get("non_interactive", False)),
                    values=values,
                )
            )
        except LoginUnsupported as e:
            return {"plugin": full_name, "status": "failed", "message": str(e)}
        except RuntimeError as e:
            return {"plugin": full_name, "status": "failed", "message": str(e)}
    if "browser" in step:
        return {"plugin": full_name, "status": "browser", "spec": step["browser"]}
    if "instructions" in step:
        return {"plugin": full_name, "status": "instructions", "spec": step["instructions"]}
    answer = {"plugin": full_name, "status": "done", "parameters": step["parameters"], "message": step["message"]}
    # The parameters the plugin shares with the rest of its package are the
    # package's to keep, not the plugin's: said here, because only the daemon
    # has read the declarations, and saved by the client under the package
    # ('partcad_utils.parameters.place_saved_overrides'), so that logging in
    # through one plugin logs in every plugin sharing them.
    declared = (getattr(plugin, "config", None) or {}).get("parameters") or {}
    shared = sorted(name for name in step["parameters"] or {} if parameters.is_shared(declared.get(name)))
    if shared:
        answer["package"] = project.name
        answer["shared"] = shared
    return answer


def _supply_totals(items):
    """What ordering every line item from its cheapest supplier would come to: see 'supply_quote.totals'."""
    from partcad import supply_quote

    return supply_quote.totals(items)


def search_objects(session: "Session", params):
    """Search parts/sketches/assemblies/interfaces/packages by keyword or interface."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    kind = params.get("kind", "parts")
    selected, _, recursive = _request(params, "//")
    keyword = params.get("keyword", "")
    # What the object connects by, rather than what its declaration says: the
    # shapes that implement this interface or anything derived from it. Only the
    # kinds that have ports take it; "packages" and "interfaces" do not.
    interface = params.get("interface") or None
    # At most this many from each package whose repository plugin searches
    # itself (see 'ProjectExternalRepository.search'); a package matched
    # locally reports everything that matches, as it always has.
    limit = params.get("limit") or None
    package = ctx.resolve_package_path(selected)

    from partcad.actions.package import search_packages
    from partcad.actions.shape import (
        search_assemblies,
        search_interfaces,
        search_parts,
        search_scenes,
        search_sketches,
    )

    search_fns = {
        "parts": search_parts,
        "sketches": search_sketches,
        "assemblies": search_assemblies,
        "scenes": search_scenes,
        "interfaces": search_interfaces,
        "packages": search_packages,
    }
    search_fn = search_fns.get(kind, search_parts)
    takes_interface = kind in ("parts", "sketches", "assemblies", "scenes")
    if interface and not takes_interface:
        pc.logging.error("Searching %s by interface is not supported" % kind)
        return None

    # Passed only when asked for, so that a search function that predates it is called as it always was.
    each_package = {"each_package": True} if params.get("each_package") else {}
    count = 0
    if interface and keyword:
        output = "PartCAD %s implementing '%s' with '%s' keyword:\n" % (kind, interface, keyword)
    elif interface:
        output = "PartCAD %s implementing '%s':\n" % (kind, interface)
    else:
        output = "PartCAD %s with '%s' keyword:\n" % (kind, keyword)
    with pc.logging.Process("Search " + kind.capitalize(), package):
        found = (
            search_fn(ctx, package, recursive, keyword, interface, limit, **each_package)
            if takes_interface
            else search_fn(ctx, package, recursive, keyword)
        )
        if params.get("fast_only") and kind in ("assemblies", "scenes"):
            # Quietly, as a listing does: a row left out because it was asked
            # to be is not news.
            found = [obj for obj in found if getattr(obj, "timeout", None) is None]
        for obj in found:
            if kind == "packages":
                line = "\t%s" % obj.name
                padding_size = 60 - len(obj.name)
                if padding_size < 4:
                    padding_size = 4
                line += " " * padding_size
                desc = obj.desc if obj.desc is not None else ""
                if obj.config_obj.get("url"):
                    desc += "\n%s" % obj.config_obj["url"]
                desc = desc.replace("\n", "\n" + " " * 68)
                line += "%s" % desc
            else:
                # Interfaces expose their package as `.project`; parts, sketches,
                # assemblies and scenes carry a flat `.project_name` (matches the
                # per-command CLI behavior on devel).
                project_name = obj.project.name if kind == "interfaces" else obj.project_name
                line = "\t" + "%s %s" % (project_name, obj.name)
                line += " " + " " * (84 - len(line))
                desc = obj.desc if obj.desc is not None else ""
                # A hit a repository plugin found is a name to instantiate, and
                # where it came from is worth a line of its own: it is the page
                # a person looks at before deciding it is the one.
                url = getattr(obj, "url", None) if getattr(obj, "is_search_hit", False) else None
                if isinstance(url, str) and url:
                    desc = (desc + "\n" + url) if desc else url
                desc = desc.replace("\n", "\n\t" + " " * (len(line) - 1))
                line += "%s" % desc
            output += line + "\n"
            count += 1

        if count > 0:
            output += "Matches: %d\n" % count
        else:
            output += "\t<none>\n"
    pc.logging.info(output)
    return None


def _verb(pc, params):
    """Which of the two verbs a request asks for, 'export' or 'render', or None for both.

    ``pc design export`` and ``pc design render`` send it; ``pc render``, ``pc
    export`` and every client from before there were two verbs send none, and are
    answered as they always were: any file type, whichever section declares it.
    """
    verb = params.get("verb")
    if verb is None:
        return None
    if verb not in pc.output.SECTIONS:
        raise JsonRpcError(USAGE_ERROR, "'verb' is one of %s, not %r" % (", ".join(pc.output.SECTIONS), verb))
    return verb


def _hold_to_verb(pc, ctx: "Context", fmt, bare, verb, packages, impl_project=None):
    """Refuse, before anything is built, a file type the other verb writes whatever the object.

    'pc design export -t png' is a request for data the next tool reads, and a
    PNG is a picture for a person: rather than writing it anyway, as 'pc export
    -t png' does, the answer is the command to ask instead. Only for a type
    whose verb no object can change ('output.fixed_section'): a package's own,
    a built-in one, a document. A type packages declare for themselves is each
    object's to say, by the layers 'Shape' configures it by, and is held to the
    verb object by object as it is written ('Project.render_async'); a run
    nothing of was this verb's is refused once it is over ('_say_tally').
    """
    projects = [ctx.get_project(package) for package in packages if package]
    section = pc.output.fixed_section(ctx, bare, impl_project, projects, verb)
    if section is None or section == verb:
        return
    raise JsonRpcError(USAGE_ERROR, _other_verb(bare, fmt, section, verb))


def _hold_named_object_to_verb(pc, ctx: "Context", params, package, object_name, recursive, fmt, verb, options_package):
    """Refuse, before anything is built, a file type the one object a request names writes as the other verb.

    Which verb a package's own type is, is the object's to say, by its
    declaration, its package and the '-e' package ('output.type_section') -
    none of which needs the object built. So a single named object is held to
    the verb here, before its sub-assemblies are staged: '-t sheet' of an
    assembly whose package declares 'render: sheet:' is answered with the
    command that writes it, not with "build these sub-assemblies first" and the
    same answer after them. A run over packages decides object by object as it
    writes them ('Project.render_async').

    A document a render writes of an assembly or a scene (its README, its
    instruction book) is left to the run, which writes it even where a package
    names a script of its own under the same name, for the other verb.
    """
    if verb is None or fmt is None or object_name is None or recursive:
        return
    bare, package_path = pc.output.split_format(package, fmt)
    if package_path is not None:
        # The named package says, whatever the object: '_hold_to_verb' has.
        return
    implementing = ctx.get_project(options_package) if options_package else None
    if implementing is not None and pc.output.implements(ctx, implementing, bare):
        # And so does an '-e' package that implements the type: it is '-t P:T'
        # ('_validate_options_format' has held it to the verb).
        return
    owner, name = pc.utils.resolve_resource_path(package, object_name)
    kind = _kind_of(ctx, owner, name, _object_kind(params))
    if kind not in ("part", "assembly", "sketch", "scene"):
        return
    if verb == pc.output.RENDER and bare in pc.output.NON_WRAPPER_FORMATS and kind in ("assembly", "scene"):
        return
    project = ctx.get_project(owner)
    shape = _getter(ctx, kind)(_qualified(owner, name))
    if project is None or shape is None:
        # Nothing to judge: the run says what is missing when it gets to it.
        return
    options_project = ctx.get_project(options_package) if options_package else None
    configs = (shape.config, project.config_obj, options_project.config_obj if options_project else None)
    section = pc.output.type_section(ctx, bare, configs, None, verb)
    if section != verb:
        raise JsonRpcError(USAGE_ERROR, _other_verb(bare, fmt, section, verb))


def _other_verb(bare, fmt, section, verb, options_package=None) -> str:
    """The refusal of a file type of the other verb, which names the command that writes it.

    With the '-e' package the type was asked for by: the command named keeps it,
    since without it the same name is somebody else's type ('-e //builtin/draft
    -t pdf' is a drawing, '-t pdf' the instruction book).
    """
    return "'%s' is %s %s type%s, not %s %s one: pc design %s%s -t %s" % (
        bare,
        _article(section),
        section,
        " of %s" % options_package if options_package else "",
        _article(verb),
        verb,
        section,
        " -e %s" % options_package if options_package else "",
        fmt,
    )


def _validate_options_format(pc, ctx: "Context", fmt, packages, verb, options_package):
    """'_validate_output_format', with what '-e' says under 'pc design export|render'.

    With a verb - 'pc design export|render', and 'cae'/'sim' where '-e' is
    taken - an '-e' package that declares no such type, or declares it only
    under the other verb, is refused by name, with a hint that keeps the
    package: it would be silently no part of the run, and 'pc design export
    -e //builtin/draft -t svg' wrote PartCAD's projection as if the package had
    not been named. Without one - the shims, 'pc render' and 'pc export' - an
    '-e' package is the layer it always was: one that declares no such type
    contributes nothing, and nothing is said (review M3, as on devel).
    """
    bare, package_path = pc.output.split_format(ctx.name, fmt) if fmt else (fmt, None)
    project = ctx.get_project(options_package) if options_package and fmt and package_path is None else None
    if project is None or verb is None:
        _validate_output_format(pc, ctx, fmt, packages, verb)
        return
    declared = {section: pc.output.format_names(project.config_obj.get(section)) for section in pc.output.SECTIONS}
    if not any(bare in names for names in declared.values()):
        everything = sorted({name for names in declared.values() for name in names})
        raise JsonRpcError(
            USAGE_ERROR,
            "The package '%s' given with '-e' declares no '%s' file type. It declares: %s"
            % (project.name, bare, ", ".join(everything) or "none"),
        )
    # The packages whose objects are asked for say more than '-e' does where
    # they give the type a script of their own (review M1): theirs is the type,
    # and the object's own verb is held to it as the object is written.
    owners = [ctx.get_project(name) for name in packages if name and name != options_package]
    if any(owner is not None and pc.output.gives_script(owner.config_obj, bare) for owner in owners):
        _validate_output_format(pc, ctx, fmt, packages, verb)
        return
    if pc.output.implements(ctx, project, bare):
        section = pc.output.type_section(ctx, bare, (), project, verb)
        if section != verb:
            raise JsonRpcError(USAGE_ERROR, _other_verb(bare, bare, section, verb, project.name))
        _validate_output_format(pc, ctx, "%s:%s" % (project.name, bare), packages, verb)
        return
    if verb is not None and not any(
        bare in declared.get(section, ()) for section in pc.output.config_sections(verb, bare, verb, project.name)
    ):
        other = pc.output.RENDER if verb == pc.output.EXPORT else pc.output.EXPORT
        raise JsonRpcError(USAGE_ERROR, _other_verb(bare, bare, other, verb, project.name))
    _validate_output_format(pc, ctx, fmt, packages, verb)


def _article(word: str) -> str:
    return "an" if word[:1] in "aeiou" else "a"


def _validate_output_format(pc, ctx: "Context", fmt, packages, verb=None):
    """Reject a file type nothing implements, instead of quietly writing nothing.

    The set is not fixed: on top of what `//builtin/export` and `//builtin/render`
    implement, a package may declare a file type of its own in its `export:` or
    `render:` section, and that has to be nameable on the command line.

    A file type may also be named by its full path, `sim-gazebo:world`, which is
    how one that no package *here* declares is reached -- an engine's own scene
    format lives in that engine's plugin package, and the object being exported
    belongs to somebody else's. That is checked against the package it names
    rather than against this set: the set answers "which types can I write", and
    a path is already an answer to it.

    'verb', when the request says one, holds the type to it as well
    ('_hold_to_verb'): a type the other command writes is refused, naming it.
    """
    if fmt is None:
        return

    bare, package_path = pc.output.split_format(ctx.name, fmt)
    if package_path is not None:
        package_obj = ctx.get_project(package_path)
        if package_obj is None:
            raise JsonRpcError(
                USAGE_ERROR,
                "The package implementing the '%s' file type is not found: %s. "
                "Is it imported by this workspace?" % (bare, package_path),
            )
        declared = set()
        for section in pc.output.SECTIONS:
            declared.update(pc.output.format_names(package_obj.config_obj.get(section)))
        if bare not in declared:
            raise JsonRpcError(
                USAGE_ERROR,
                "The package '%s' declares no '%s' file type. It declares: %s"
                % (package_path, bare, ", ".join(sorted(declared)) or "none"),
            )
        if verb is not None:
            _hold_to_verb(pc, ctx, fmt, bare, verb, (), package_obj)
        return

    known = set(pc.output.all_formats(ctx)) | pc.output.NON_WRAPPER_FORMATS
    for package in packages:
        package_obj = ctx.get_project(package)
        if package_obj is None:
            continue
        for section in pc.output.SECTIONS:
            known.update(pc.output.format_names(package_obj.config_obj.get(section)))
    if fmt not in known:
        raise JsonRpcError(
            USAGE_ERROR,
            "Unknown output file type '%s'. Known types: %s" % (fmt, ", ".join(sorted(known))),
        )
    if verb is not None:
        _hold_to_verb(pc, ctx, fmt, fmt, verb, packages)


# The options of a run that say how the ports and interfaces are drawn, by the
# request parameter, which is also the field of the file type each sets (see
# 'output.OPTION_GROUPS', the 'overlays' group). The two '*_names' say something
# only when they are false; the rest only when they are true.
_OVERLAY_OPTIONS = (
    "with_ports",
    "with_interfaces",
    "ports",
    "with_internals",
    "with_component_names",
    "with_component_prices",
    "with_materials",
)
_OVERLAY_SWITCHES_OFF = ("with_port_names", "with_interface_names")


def _asked_options(pc, params, render_opts) -> dict:
    """The options of one run a file type may or may not read, by field, each named as it was typed.

    A warning names the option a person typed rather than the field it set:
    '--view' sets 'viewport_origin' and 'viewport_up' and is what a warning
    about either says, unless the vector was given outright; '--with-all' is
    'with_ports' and 'with_interfaces'; 'visuals' is only ever asked for as
    '--no-visuals', and a switch that says something when off by its '--no-'
    or '--without-' half.
    """
    asked = {}
    for field in render_opts or {}:
        if field not in pc.output.OPTION_FIELDS:
            continue
        if field == "visuals":
            asked[field] = "--no-visuals"
        elif field == pc.output.CREDIT_KEY:
            asked[field] = "--no-credit"
        elif field == pc.output.REPRODUCIBLE_KEY and render_opts[field] is False:
            asked[field] = "--no-reproducible"
        else:
            asked[field] = "--" + field.replace("_", "-")
    if params.get("view") is not None:
        for field in ("viewport_origin", "viewport_up"):
            if params.get(field) is None:
                asked[field] = "--view"
    for key in _OVERLAY_OPTIONS:
        if params.get(key):
            asked[key] = "--port" if key == "ports" else "--" + key.replace("_", "-")
    if params.get("with_all"):
        asked.setdefault("with_ports", "--with-all")
        asked.setdefault("with_interfaces", "--with-all")
    for key in _OVERLAY_SWITCHES_OFF:
        if params.get(key) is False:
            asked[key] = "--without-" + key[len("with_") :].replace("_", "-")
    return asked


def _either(names) -> str:
    """'--a', '--b' or '--c': the options a warning names, sorted, quoted and joined."""
    quoted = ["'%s'" % name for name in sorted(names)]
    return quoted[0] if len(quoted) == 1 else "%s or %s" % (", ".join(quoted[:-1]), quoted[-1])


# How many objects a warning names before it counts the rest: a recursive run
# over a large tree would otherwise print every one of them on one line.
_NAMED_AT_MOST = 3


def _both(things) -> str:
    """'a', 'a and b', 'a, b and c' - and 'a, b, c and 4 more' past '_NAMED_AT_MOST'."""
    things = list(things)
    if len(things) > _NAMED_AT_MOST:
        return "%s and %d more" % (", ".join(things[:_NAMED_AT_MOST]), len(things) - _NAMED_AT_MOST)
    return things[0] if len(things) == 1 else "%s and %s" % (", ".join(things[:-1]), things[-1])


def _say_tally(pc, params, fmt, verb, tally, render_opts):
    """Say what a run held to a verb passed over and which of its options went unread, once it is over.

    A run naming a file type nothing of which was this verb's is refused,
    naming the command that writes it, as a type of the other verb whatever the
    object is refused before anything is built ('_hold_to_verb'). Where some of
    it was, each package that had objects passed over is said once, with them.

    Then every option asked for that a file type written does not read, where
    it used to be handed over and ignored without a word: 'pc design render -t
    dxf --style shaded' draws the DXF it always drew, and now says that a DXF
    has no style. What a type reads is its 'reads:', as the declaration that
    chose its script for that object says ('output.declared_reads'); one that
    says nothing is never warned about. With a file type named, every option it
    does not read is said, and for which objects where that is not all of them.
    With none, an option is said only when no type the run writes reads it:
    '--style shaded' over a package declaring an SVG and a PNG is the PNG's, and
    saying that the SVG ignores it is noise.

    A 'reads:' entry that is no option is said once, with the type and the
    package that declares it, and only where the run asked for an option -
    which is the only time 'reads:' is read ('output.VerbTally.asked').

    Only for a request that names its verb: 'pc render' and 'pc export' say
    what they always said, and nothing more.
    """
    if tally is None:
        return
    other = pc.output.RENDER if verb == pc.output.EXPORT else pc.output.EXPORT
    if fmt is not None and tally.passed_over:
        bare = pc.output.split_format("", fmt)[0]
        if not tally.written and not tally.documents:
            raise JsonRpcError(USAGE_ERROR, _other_verb(bare, fmt, other, verb))
        for package in sorted(tally.passed_over):
            objects = ["the %s '%s'" % (kind, name) for kind, name, _ in tally.passed_over[package]]
            pc.logging.warning(
                "'%s' is %s %s type for %s of '%s', which %s not written: pc design %s -t %s"
                % (
                    bare,
                    _article(other),
                    other,
                    _both(objects),
                    package,
                    "is" if len(objects) == 1 else "are",
                    other,
                    fmt,
                )
            )

    for format_name, package, entry in sorted(tally.unknown_reads, key=str):
        pc.logging.warning(
            "'reads:' of the file type '%s' of '%s' names %r, which is no option group (%s) and no option: "
            "it is read as if it were not there" % (format_name, package, entry, ", ".join(pc.output.OPTION_GROUPS))
        )

    asked = _asked_options(pc, params, render_opts)
    if not asked or not tally.written:
        return

    def unread_names(reads):
        return frozenset(asked[field] for field in pc.output.unread_options(reads, asked))

    def pronoun(names):
        return "them" if len(names) > 1 else "it"

    if fmt is not None:
        bare = pc.output.split_format("", fmt)[0]
        by_names = {}
        for package, kind, name, _, reads in tally.written:
            by_names.setdefault(unread_names(reads), []).append("the %s '%s:%s'" % (kind, package, name))
        everyone = len(by_names) == 1
        for names in sorted(by_names, key=sorted):
            if not names:
                continue
            if everyone:
                pc.logging.warning(
                    "'%s' reads no %s: it is written without %s" % (bare, _either(names), pronoun(names))
                )
            else:
                objects = by_names[names]
                pc.logging.warning(
                    "'%s' reads no %s for %s: %s written without %s"
                    % (
                        bare,
                        _either(names),
                        _both(objects),
                        "it is" if len(objects) == 1 else "they are",
                        pronoun(names),
                    )
                )
        return

    read = set()
    for _, _, _, _, reads in tally.written:
        if reads is None:
            # A file type that does not say what it reads may read any of them.
            return
        read.update(reads)
    names = unread_names(frozenset(read))
    if names:
        types = sorted({pc.output.split_format("", name)[0] for _, _, _, name, _ in tally.written})
        pc.logging.warning(
            "No file type this run writes reads %s (it writes %s): %s ignored"
            % (_either(names), ", ".join(types), "they are" if len(names) > 1 else "it is")
        )


def design_export(session: "Session", params):
    """``pc design export``: ``render.objects`` with the verb said, or with ``inline`` ``render.inline``.

    The method the command is named after (docs/design/export-and-render.md,
    section 9), so that what it writes is the export whichever ``verb`` the
    request carried: a type that is both (``svg``, ``dxf``) is written as data,
    and a render type is refused with the command that writes it.
    """
    return _design(session, params, "export")


def design_render(session: "Session", params):
    """``pc design render``: ``render.objects`` with the verb said, or with ``inline`` ``render.inline``."""
    return _design(session, params, "render")


def _design(session: "Session", params, verb):
    # A dict or a list where one name is asked was a -32603 "unhashable type:
    # 'dict'" (the review of T, U7): refused in a sentence, as a record's
    # render refuses it ('_check_record_render_params').
    _check_record_render_params(
        params,
        (
            ("format", "the name of one file type"),
            ("output_dir", "the path of one directory"),
            ("options_package", "the path of one package"),
        ),
    )
    params = {**params, "verb": verb}
    if not params.get("inline"):
        return render_objects(session, params)
    _, name, recursive = _request(params)
    if params.get("format") and name and not recursive and not params.get("discard"):
        return render_inline(session, params)
    return _design_run_inline(session, params, verb)


def _design_run_inline(session, params, verb):
    """What a run of 'pc design export|render' over more than one file writes, handed back and written nowhere here.

    For whoever may not write into the workspace, which is everybody where it is
    read-only. The run is the one that writes, with ``-O`` a directory of this
    request's own, and ``files`` is what it left there: ``name``, relative to it,
    and ``content``. All of it together is held to 'exportMaxSize', as one file is.

    ``discard`` hands back their names alone: the objects are built, and with them
    whatever this server's cache keeps, for others to find.

    A README is of its package's directory - what it links to is beside it - so
    none is written: one asked for by name is refused, and a run that names no
    file type leaves them out, and says so.
    """
    if params.get("output_dir"):
        raise JsonRpcError(INVALID_PARAMS, "'inline' hands the files back, and 'output_dir' writes them: ask for one")
    if params.get("format") == "readme":
        raise JsonRpcError(
            USAGE_ERROR,
            "A README is written into its package, which this request writes nothing into: write it where the "
            "package can be changed",
        )
    ctx = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    directory = pc.records.make_staging("partcad-design-")
    try:
        render_objects(session, {**params, "output_dir": str(directory), "readmes": False})
        names = sorted(pc.records.regular_files(directory))
        if verb == "render" and not params.get("format"):
            pc.logging.info("No README is among the files: each is written into its package, where that may be changed")
        if params.get("discard"):
            return {"files": [{"name": name} for name in names]}
        files, budget = [], _export_budget(ctx)
        for name in names:
            path = os.path.join(str(directory), *name.split("/"))
            handle = pc.records.open_written(path)
            if handle is None:
                raise RuntimeError("'%s' is no longer a regular file" % name)
            with handle:
                size = pc.records.size_of(handle)
            _over_budget(budget, size, name, "an export" if verb == "export" else "a render")
            content = pc.records.read_written(path, limit=size)
            if content is None or len(content) != size:
                raise RuntimeError("'%s' changed while it was read" % name)
            budget.used += size
            files.append({"name": name, "content": content})
        return {"files": files}
    finally:
        pc.records.remove_staging(directory)


@_answering_said
def render_objects(session: "Session", params):
    """Render/export parts, assemblies, scenes, sketches, or interfaces to files.

    Backs both `pc export` (3D formats) and `pc render` (2D projections); the CLI
    passes the ``format`` and the ``label`` ("Export"/"Render"). ``output_dir``,
    when given, is resolved to an absolute path by the CLI so it lands in the
    user's working directory (the daemon runs elsewhere). ``options_package``
    names a further package whose ``export:``/``render:`` sections are read on
    top of the built-in ones, which is how a custom implementation declared in
    one package is used against the objects of another.

    ``view``, ``viewport_origin`` and ``viewport_up`` re-aim the projection for
    this one run, and ``turn`` turns the object in front of it. They resolve to
    the very parameters a ``render:`` file type configures, so the override
    lands on top of the configuration rather than beside it, and a file type
    that does not project never reads them.

    ``style``, ``size``, ``background``, ``fps``, ``duration``, ``speed``,
    ``append``, ``preset`` and ``quality`` do the same for a picture and a video
    (`VIDEO_OPTIONS`): they are fields of the raster and video file types of
    ``//builtin/render``, handed to every file type rendered like the viewport,
    so ``quality`` sets a JPEG's as well.

    ``filter`` keeps only some of the links of one assembly or scene, so that
    what is written is a view of it (see `partcad.assembly_filter`). It writes
    nothing into the package -- ``pc filter`` is what declares such a view as an
    object of its own -- and it asks about one named object, which is why it is
    refused for a whole package and for a subtree. A ``filter:`` on a file type
    says the same thing permanently, and this overrides it.

    ``ports`` narrows the overlay to the ports it names, by the name each is
    reported under; see `partcad.render_overlay`.

    ``compound`` writes every assembly and scene as its compound -- one part, every
    item it places in it -- rather than as the tree of what it places (``pc export
    --compound``; see `partcad.assembly_compound`). A part or a sketch is one shape
    already and is written as it is. A file type that declares ``compound: true``
    is written that way whether or not this asks.

    ``visuals``, false, draws every part as it is, never as its ``visual:`` -- ``pc
    render --no-visuals`` -- as ``render.inline`` takes it.

    ``verb``, ``export`` or ``render``, is which of ``pc design export`` and ``pc
    design render`` asks (see `_verb`). A file type the other verb writes is
    written for no object, and a run nothing of was this verb's is refused,
    naming the command that writes it -- which of the two a type is, is each
    object's own configuration's to say, by the layers it is written by (see
    `_hold_to_verb`); a run that names no file type writes the declared types
    of its verb, and for ``render`` the documents too;
    and an option a file type does not read is said rather than ignored (see
    `_say_tally`). Without it a request is what it always was: ``pc render`` and
    ``pc export`` send none, and write any file type, of either section --
    ``pc export`` with ``as_export``, which asks for each as the object's data
    and none with the credit line (see `_as_export`).

    ``section`` cuts every shape by a box before it is written, as it does for
    ``render.inline`` (``pc design render --section``; see `partcad.shape_section`).
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    verb = _verb(pc, params)
    section = _section(params)
    compound = _compound(pc, params)
    selected, object_name, recursive = _request(params)
    package = ctx.resolve_package_path(selected)
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        return None
    package = package_obj.name

    fmt = params.get("format")
    output_dir = params.get("output_dir")
    ignore_manufacturability = params.get("ignore_manufacturability", False)
    options_package = params.get("options_package")
    if options_package:
        options_package = ctx.resolve_package_path(options_package)
        if ctx.get_project(options_package) is None:
            raise JsonRpcError(USAGE_ERROR, "Options package %s is not found" % options_package)

    # A view nobody offers, or a vector that is not one: the request cannot be
    # made sense of, so nothing is rendered rather than something aimed
    # somewhere else.
    render_opts = _render_options(pc, params)
    render_opts.update(_video(params))
    # Handed to every 'Shape.render_async' of the run with the rest of these,
    # where it is a parameter of its own rather than an export parameter.
    if _visuals(pc, params) is False:
        render_opts["visuals"] = False

    from partcad.exception import AssemblyDocumentError

    # "--with-ports"/"--with-interfaces"/"--with-all"/"--port": draw the
    # connection metadata on top of the projection. Only 'pc render' offers
    # them, and only the 'render:' file types act on them (see
    # Shape._output_request).
    overlay = _overlay(session, params)

    link_filter = _link_filter(params, "the filter")
    if link_filter is not None:
        if object_name is None or recursive:
            raise JsonRpcError(
                USAGE_ERROR,
                "A filter selects the links of one assembly or scene; name that object, without a '...'",
            )
        owner, name = pc.utils.resolve_resource_path(package, object_name)
        if _kind_of(ctx, owner, name, _object_kind(params)) not in ("assembly", "scene"):
            raise JsonRpcError(
                USAGE_ERROR,
                "Only an assembly or a scene has links to filter, and '%s' is neither" % object_name,
            )

    with pc.logging.Process(params.get("label", "Render"), package):
        try:
            _render_objects(
                session,
                pc,
                ctx,
                params,
                package,
                fmt,
                output_dir,
                object_name,
                options_package,
                ignore_manufacturability,
                overlay,
                render_opts,
                recursive,
                link_filter,
                compound,
                verb=verb,
                section=section,
            )
        except AssemblyDocumentError as e:
            # Asking for an assembly instruction book of something that has no
            # assembly steps, or that is not meant to be built: what the user
            # asked for, not a failure of the machinery.
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
    return None


def render_formats(session: "Session", params):
    """List the file types a package declares under ``render:``.

    What the IDE's Draft tab offers in its format list: a package such as
    ``//pub/feature/render/draftwright`` supplies its own implementations of
    some file types (a drawing as PDF, SVG and DXF), and which ones is written
    in that package's ``render:`` section and nowhere else. Each entry carries
    the type's name, which is what ``render.inline`` takes, and what the package
    says about it.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    package = ctx.resolve_package_path(params.get("package") or ".")
    project = ctx.get_project(package)
    if project is None:
        raise JsonRpcError(
            USAGE_ERROR,
            "The package %s is not found. Is it imported by this workspace?" % package,
        )
    section = project.config_obj.get(pc.output.RENDER) or {}
    formats = []
    for name in pc.output.format_names(section):
        config = section.get(name)
        config = config if isinstance(config, dict) else {}
        formats.append({"name": name, "desc": config.get("desc"), "extension": config.get("extension") or name})
    return {"package": project.name, "formats": formats}


# The subjects 'output.formats' answers for, by the commands that write them,
# and the verbs each one's types are of.
FORMATS_SUBJECTS = ("design", "cae", "simulation", "cam")
_FORMATS_VERBS = {"design": ("export", "render"), "cae": ("export", "render"), "simulation": ("export", "render")}


def output_formats(session: "Session", params):
    """Every file type the context can write for a subject, from declarations, building and fetching nothing (section 9).

    What "Save to ..." lists, and what an agent asks before it names a type:
    each entry is a file type - ``name``; ``type``, what a command's ``-t``
    takes for it (the name, or ``<package>:<name>`` for a type another package
    implements); ``nickname`` (made from the name where nothing declares one)
    and ``desc``; ``package``, whose script writes it for this subject, as the
    layering resolves it (null for what PartCAD writes itself: a document, a
    run's state, a file written from a result); ``verb``, ``export`` or
    ``render`` (``cam`` for a route); ``extension``, the one written; ``reads``,
    the option groups it reads - and fields outside a whole group - or null for
    a type that says nothing; and ``excluded``, true where the object's own
    layers leave its kind out of the type (the command line refuses it; a tab's
    render does not ask); ``kind``, what sort of thing the file is - ``picture``,
    ``drawing``, ``model``, ``video``, ``document`` or ``data`` (every export) -
    worked out from the verb, what the type reads and the extension it writes
    (``_type_kind``), which is what "Save to ..." groups its list by. One entry
    per ``type`` and verb, and no two of one
    answer make the same ``<nickname> (<package>)``: the type's name is added
    to a nickname where two would. ``groups`` is what each group a ``reads``
    names holds, field by field (``output.OPTION_GROUPS``), so that a client
    asking whether a type reads ``size`` - a tab enabling its controls (section
    10.2) - reads the answer rather than a copy of the groups of its own.

    ``subject`` is ``design`` (the default: ``pc design export|render``),
    ``cae`` (``pc cae export|render``: ``object`` and its ``analyses``,
    ``scenario`` and ``implementation``, resolved as those commands resolve
    them - who runs each scenario, and so what it keeps), ``simulation`` (``pc
    qual sim export|render``: ``object``, ``filter``, ``plugin``) or ``cam``
    (``pc design cam``). ``verb`` keeps only the types of one verb.

    Nothing is built, run, fetched or started: it reads what the context has
    loaded, and a local package from its folder (``partcad.context.without_fetching``).
    A package it would have to fetch is not, and is named under
    ``not_loaded``: what does not depend on it is listed, and what does is not
    - so that a caller can say "run it, or load it, to list its types". A
    package that cannot be loaded, and an object that is not there or not of
    the ``kind`` said, are refused in words. ``render.formats``, which answers
    for one package's ``render:`` section, stays as it is.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        # Said rather than answered with nothing: "Save to ..." read a null as
        # "no file type is listed for it" (review T12 of stage 8 part B1).
        raise JsonRpcError(
            USAGE_ERROR,
            "No PartCAD package is open here, so there is nothing to list the file types of: open a folder "
            "with a 'partcad.yaml', or create a context first ('context.create')",
        )
    pc = session.partcad
    subject = params.get("subject") or "design"
    if subject not in FORMATS_SUBJECTS:
        raise JsonRpcError(INVALID_PARAMS, "'subject' is one of %s, not %r" % (", ".join(FORMATS_SUBJECTS), subject))
    verbs = _FORMATS_VERBS.get(subject, (pc.output.CAM,))
    verb = params.get("verb")
    if verb is not None and verb not in verbs:
        raise JsonRpcError(
            INVALID_PARAMS,
            "'verb' of the subject '%s' is %s, not %r" % (subject, " or ".join("'%s'" % v for v in verbs), verb),
        )
    listed = _FormatList(pc)
    with pc.context.without_fetching() as not_loaded:
        if subject == "cae":
            _cae_formats(ctx, pc, params, listed, not_loaded)
        elif subject == "simulation":
            _simulation_formats(ctx, pc, params, listed, not_loaded)
        else:
            _design_formats(ctx, pc, params, subject, listed, not_loaded)
    formats = [entry for entry in listed.finished() if verb is None or entry["verb"] == verb]
    named = list(dict.fromkeys(not_loaded))
    return {
        "subject": subject,
        "formats": formats,
        # A package that is named because something below it is waited for is
        # not named too: the one the declaration waits for is (review T15 of
        # stage 8 B1), and fetching it fetches what is above it.
        "not_loaded": [name for name in named if not any(other.startswith(name.rstrip("/") + "/") for other in named)],
        "groups": {group: list(fields) for group, fields in pc.output.OPTION_GROUPS.items()},
    }


class _FormatList:
    """The entries 'output.formats' answers: one per type and verb, each with a nickname no other entry's matches."""

    def __init__(self, pc):
        self.pc = pc
        self.entries = []
        self.seen = set()

    def groups(self, fields):
        """Fields read, as the groups read whole and the fields outside them; None for a type that says nothing."""
        if fields is None:
            return None
        groups = [group for group, members in self.pc.output.OPTION_GROUPS.items() if set(members) <= fields]
        covered = {field for group in groups for field in self.pc.output.OPTION_GROUPS[group]}
        return groups + sorted(fields - covered)

    def reads(self, declared):
        """A 'reads:' as 'groups' answers it."""
        return self.groups(self.pc.output.option_reads(declared))

    def add(self, name, package, verb, declaration=None, typed=None, reads=False, extension=None, kind=None, **extra):
        """List '-t <typed>' of 'verb' once; 'declaration' gives what is said of it, 'reads' False reads it from there."""
        name = str(name)
        typed = typed or name
        if (verb, typed) in self.seen:
            return
        self.seen.add((verb, typed))
        declaration = declaration if isinstance(declaration, dict) else {}
        nickname = declaration.get(self.pc.output.NICKNAME_KEY)
        desc = declaration.get("desc")
        entry = {
            "name": name,
            "type": typed,
            "nickname": nickname if isinstance(nickname, str) and nickname.strip() else name.upper(),
            "desc": desc if isinstance(desc, str) else None,
            "package": package,
            "verb": verb,
            "extension": str(extension or declaration.get("extension") or name),
            "reads": self.reads(declaration.get(self.pc.output.READS_KEY)) if reads is False else reads,
            "excluded": False,
        }
        entry["kind"] = kind or _type_kind(self.pc, entry)
        entry.update(extra)
        self.entries.append(entry)

    def finished(self):
        """The entries, a nickname widened by the type's name - then by the verb - where two would read the same."""

        def label(entry):
            return (entry["nickname"], entry["package"])

        for widen in (lambda entry: entry["name"], lambda entry: entry["verb"]):
            counts = collections.Counter(label(entry) for entry in self.entries)
            for entry in self.entries:
                if counts[label(entry)] > 1:
                    entry["nickname"] = "%s, %s" % (entry["nickname"], widen(entry))
        counts = collections.Counter(label(entry) for entry in self.entries)
        numbered = collections.Counter()
        for entry in self.entries:
            if counts[label(entry)] > 1:
                numbered[label(entry)] += 1
                entry["nickname"] = "%s (%d)" % (entry["nickname"], numbered[label(entry)])
        return self.entries


# The extensions of what a type writes, by the sort of thing it is: what
# '_type_kind' tells a model, a video and a picture apart by where the type's
# 'reads' does not.
_VIDEO_EXTENSIONS = frozenset({"mp4", "webm", "mkv", "mov", "qt", "avi", "ogv", "m4v", "wmv", "asf"})
_MODEL_EXTENSIONS = frozenset({"glb", "gltf", "usd", "usda", "usdc", "usdz", "obj", "stl", "3mf", "ply", "wrl", "x3d"})
_PICTURE_EXTENSIONS = frozenset({"png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff"})
_DRAWING_EXTENSIONS = frozenset({"svg", "dxf", "pdf"})
# The fields only a video reads.
_VIDEO_FIELDS = frozenset({"fps", "duration", "speed", "preset", "codec"})


def _type_kind(pc, entry) -> str:
    """What sort of file an 'output.formats' entry writes: 'picture', 'drawing', 'model', 'video' or 'data'.

    Every export is data. A render that reads a video's fields is a video; one
    PartCAD's drawing writes, or one that writes a drawing's file without being
    aimed by a camera, is a drawing; otherwise its extension says, a picture
    where it says nothing better (review T7 of stage 8 part B1).
    """
    if entry["verb"] != pc.output.RENDER:
        return "data"
    fields = set()
    for read in entry.get("reads") or ():
        fields.update(pc.output.OPTION_GROUPS.get(read, (read,)))
    extension = str(entry.get("extension") or entry["name"]).rsplit(".", 1)[-1].lower()
    if fields & _VIDEO_FIELDS or extension in _VIDEO_EXTENSIONS:
        return "video"
    if extension in _MODEL_EXTENSIONS:
        return "model"
    if entry.get("package") == pc.output.BUILTIN_DRAFT_PACKAGE:
        return "drawing"
    if extension in _DRAWING_EXTENSIONS and entry.get("reads") is not None and "viewport_origin" not in fields:
        return "drawing"
    return "picture"


def _loaded_projects(ctx: "Context"):
    """The packages this context has loaded, by name: what it declares, without loading any more."""
    return [project for _, project in sorted(ctx.projects.items()) if project is not None]


def _formats_package(ctx: "Context", pc, path, not_loaded):
    """The package a listing is about, had without fetching it: None where it would have to be (it is then named).

    One that cannot be loaded - a 'partcad.yaml' that does not parse, a
    package that is not there - is refused in words, rather than listed for as
    if it declared nothing.
    """
    before = len(not_loaded)
    try:
        project = ctx.get_project(path)
    except Exception as e:  # pylint: disable=broad-except
        raise JsonRpcError(USAGE_ERROR, "The package %s could not be loaded: %s" % (path, _load_problem(e))) from e
    if project is None:
        if len(not_loaded) > before:
            return None
        raise JsonRpcError(USAGE_ERROR, "The package %s is not found. Is it imported by this workspace?" % path)
    if getattr(project, "broken", False):
        raise JsonRpcError(
            USAGE_ERROR,
            "The package %s could not be loaded: its 'partcad.yaml' could not be read, as the log above says. "
            "Fix it, and its file types are listed" % project.name,
        )
    _declared_dependencies(ctx, pc, project)
    return project


def _declared_dependencies(ctx: "Context", pc, project: "Project") -> None:
    """Have what 'project' and every package above it declare as dependencies, where nothing has to be fetched for it.

    A dependency that is a folder on this machine is loaded, so that the types
    it declares are listed; one that would have to be cloned, downloaded or
    asked of a repository is not, and is named in 'not_loaded' by the
    listing's 'without_fetching' (review V9 of stage 9: '//vdmc', declared and
    not yet used, was neither listed nor named until something had loaded it).
    Only the direct dependencies of these packages: what the listing is about
    can name a type of any of them.
    """
    from partcad.context import _dependency_package_name  # pylint: disable=import-outside-toplevel

    names = [project.name]
    while names[-1] not in ("//", ""):
        names.append(names[-1].rsplit("/", 1)[0] if names[-1].count("/") > 2 else "//")
    for name in names:
        above = ctx.projects.get(name)
        if above is None or getattr(above, "broken", False):
            continue
        for dependency, config in list(above.dependencies().items()):
            child = _dependency_package_name(above.name, dependency, config)
            if child in ctx.projects:
                continue
            try:
                ctx.get_project(child)
            except Exception as e:  # pylint: disable=broad-except
                pc.logging.debug("The dependency %s of %s could not be had: %s" % (child, above.name, e))


def _load_problem(error) -> str:
    """Why a package did not load, in a sentence: where its 'partcad.yaml' stops being YAML, or what was raised."""
    mark = getattr(error, "problem_mark", None)
    if isinstance(error, yaml.YAMLError) and mark is not None:
        return "its 'partcad.yaml' is not valid YAML (line %d, column %d: %s)" % (
            mark.line + 1,
            mark.column + 1,
            getattr(error, "problem", None) or "it does not parse",
        )
    return str(error) or type(error).__name__


def _formats_object(ctx: "Context", pc, params, not_loaded, kinds=None):
    """The object a listing is about, from its declaration: '(package project, name, kind, declaration)', or None.

    None where its package would have to be fetched (named in 'not_loaded').
    One that is not there, or is not of the 'kind' said, is refused in words.
    """
    _refuse_recursion(params)
    selected = ctx.resolve_package_path(params.get("package") or ".")
    package, name = pc.utils.resolve_resource_path(selected, _assigned_name(params, params["object"]))
    project = _formats_package(ctx, pc, package, not_loaded)
    if project is None:
        return None
    path = _qualified(project.name, name)
    found = project.object_kind(name, kinds)
    said = params.get("kind")
    if found is None:
        raise JsonRpcError(USAGE_ERROR, "%s is not found" % path)
    if said is not None and said != found:
        raise JsonRpcError(USAGE_ERROR, "%s is %s %s, not %s %s" % (path, _article(found), found, _article(said), said))
    declaration = project.object_config(found, name)
    return project, name, found, declaration if isinstance(declaration, dict) else {}


# The plural a kind of object is excluded by ('exclude: [parts]').
_KIND_PLURALS = {"part": "parts", "assembly": "assemblies", "scene": "scenes", "sketch": "sketches"}

# What PartCAD writes itself rather than a script, for the subject it is the
# document of: a package's README, and an assembly's instruction book.
_DOCUMENTS = {
    # What each is of, its nickname, what it is, and the extension it is
    # written with: a package's README is 'README.md' (review T15 of stage 8 B1).
    "readme": ("package", "README", "The package's document", "md"),
    "pdf": ("assembly", "Assembly instructions, PDF", "The assembly's instruction book", "pdf"),
    "html": ("assembly", "Assembly instructions, HTML", "The assembly's instruction book", "html"),
}


def _design_layers(ctx: "Context", pc, name, verb, layers):
    """Every layer of '-t <name>' of 'verb' that declares it, the built-in package's first: '[(project, entry)]'."""
    builtin = pc.output.builtin_project(ctx, verb, name)
    found = []
    for project, config_obj in ([(builtin, builtin.config_obj)] if builtin is not None else []) + list(layers):
        if project is None or not isinstance(config_obj, dict):
            continue
        for section_name in pc.output.config_sections(verb, name, verb, project.name):
            section_obj = config_obj.get(section_name)
            if isinstance(section_obj, dict) and name in section_obj:
                found.append((project, pc.output.stamp(pc.output.normalize(section_obj[name]), project.name)))
    return found


def _design_type(ctx: "Context", pc, listed, name, verb, layers, kind, typed=None):
    """List '-t <typed>' of 'verb' as the layering resolves it for the subject, if anything implements it.

    The package is the one whose script runs ('Shape._output_layers': the top
    layer naming a 'path'), what is said of the type is every layer merged,
    the extension the one written ('Shape.render_async'), and 'excluded' whether
    a layer leaves the subject's kind out ('Shape.output_exclusions').
    """
    stack = _design_layers(ctx, pc, name, verb, layers)
    merged = {}
    for _project, entry in stack:
        merged = pc.output.merge(merged, entry)
    implementing = pc.output.implementation_key(ctx, merged)
    if implementing is None:
        return None
    plural = _KIND_PLURALS.get(kind)
    excluded = plural is not None and any(plural in (entry.get("exclude") or []) for _project, entry in stack)
    shape_module = pc.shape
    extension = merged.get("extension") or (
        shape_module.RENDER_EXTENSION_MAPPING.get(name)
        or shape_module.PART_EXTENSION_MAPPING.get(name)
        or shape_module.SKETCH_EXTENSION_MAPPING.get(name, name)
    )
    reads = pc.output.declared_reads(ctx, name, layers, None, verb=verb) if verb != pc.output.CAM else None
    listed.add(
        name,
        implementing[0],
        verb,
        merged,
        typed=typed,
        reads=listed.groups(reads),
        extension=extension,
        excluded=excluded,
    )
    return implementing[0]


def _design_formats(ctx: "Context", pc, params, subject, listed, not_loaded):
    """The types of a design ('cam': its routes): the subject's own, by name as the layering resolves each, then the
    drawing's and every loaded package's that implements one (gives it a script), by '<package>:<type>'."""
    kind = None
    if params.get("object"):
        found = _formats_object(ctx, pc, params, not_loaded, ("part", "assembly", "scene", "sketch"))
        if found is None:
            return
        project, name, kind, declaration = found
        layers = [(project, project.config_obj), (project, declaration)]
        if subject == "cam" and not isinstance(declaration.get(pc.output.CAM), dict):
            raise JsonRpcError(
                USAGE_ERROR,
                "%s says nothing about being cut, so there is nothing to route" % _qualified(project.name, name),
            )
    else:
        project = _formats_package(ctx, pc, ctx.resolve_package_path(params.get("package") or "."), not_loaded)
        layers = [(project, project.config_obj)] if project is not None else []
    verbs = (pc.output.CAM,) if subject == "cam" else (pc.output.EXPORT, pc.output.RENDER)
    configs = [config for _project, config in reversed(layers)]

    names = set()
    for verb in verbs:
        names.update(pc.output.builtin_formats(ctx, verb))
        for _project, config in layers:
            names.update(pc.output.format_names(config.get(verb)))
    for verb in verbs:
        for name in sorted(names):
            if verb != pc.output.CAM:
                if pc.output.type_section(ctx, name, configs, None, verb) != verb:
                    continue
                document = _DOCUMENTS.get(name)
                if document is not None and not any(pc.output.gives_script(config, name) for config in configs):
                    continue  # PartCAD's own document, listed below for what it is the document of
            _design_type(ctx, pc, listed, name, verb, layers, kind)

    if subject == "cam":
        return
    for name, (of, nickname, desc, extension) in _DOCUMENTS.items():
        if (of == "package" and kind is None and project is not None) or of == kind:
            if not any(pc.output.gives_script(config, name) for config in configs):
                listed.add(
                    name,
                    None,
                    pc.output.RENDER,
                    {"nickname": nickname, "desc": desc},
                    reads=None,
                    extension=extension,
                    kind="document",
                )

    own = project.name if project is not None else None
    draft = ctx.get_project(pc.output.BUILTIN_DRAFT_PACKAGE)
    if draft is not None and kind in (None, "part", "assembly", "sketch"):
        # PartCAD's own drawing sheet, reached by its package's name whatever
        # the subject declares ('//builtin/draft:pdf').
        for name in pc.output.format_names(draft.config_obj.get(pc.output.RENDER)):
            _design_type(
                ctx,
                pc,
                listed,
                name,
                pc.output.RENDER,
                [(draft, draft.config_obj)] + layers,
                kind,
                typed="%s:%s" % (draft.name, name),
            )
    for other in _loaded_projects(ctx):
        if other.name in pc.output.BUILTIN_PATHS or other.name == own or getattr(other, "broken", False):
            continue
        for section in verbs:
            declared = other.config_obj.get(section) if isinstance(other.config_obj, dict) else None
            for name in pc.output.format_names(declared if isinstance(declared, dict) else {}):
                assert declared is not None
                if not _implements(ctx, pc, other, declared.get(name)):
                    continue  # a tuning of somebody else's type, or of its script: nothing of its own
                verb = pc.output.type_section(ctx, name, (), other, section)
                stack = [(other, other.config_obj)] + layers
                implementing = pc.output.implementing_layer(ctx, name, verb, stack[1:], other, verb)[0]
                if getattr(implementing, "name", None) != other.name:
                    continue  # the subject's own layers name another script for it: '-t <name>' is that one
                _design_type(ctx, pc, listed, name, verb, stack, kind, typed="%s:%s" % (other.name, name))


def _implements(ctx: "Context", pc, project: "Project", declaration) -> bool:
    """Whether 'project' implements a type by 'declaration': gives it a script of its own.

    Not a tuning of a type somebody else implements, and not a configuration
    of another package's script ('package: //pub/feature/render/draftwright')
    - that one is listed once, under the package whose script it is.
    """
    entry = pc.output.normalize(declaration)
    if not isinstance(entry, dict) or not entry.get("path"):
        return False
    implementing = pc.output.implementation_key(ctx, pc.output.stamp(entry, project.name))
    return implementing is not None and implementing[0] == project.name


def _record_formats(
    ctx: "Context",
    pc,
    domain,
    shape: "Shape",
    declaration,
    impl_project,
    impl_name,
    analysis,
    listed,
    writable,
    narrow=None,
):
    """The types a record of 'domain' is written as, each as its layers resolve it and only where 'writable' says
    the declarations let it be; then every loaded package's that implements one, by '<package>:<type>'. 'narrow'
    takes what a type reads ('_FormatList.reads') to what it reads of this record, where that is less."""
    from partcad import record_render

    def reads(declared):
        found = listed.reads(declared)
        return found if narrow is None else narrow(found)

    found = {"impl_project": impl_project, "impl_name": impl_name, "analysis": analysis}
    for verb in (record_render.EXPORT, record_render.RENDER):
        for name in record_render.formats(ctx, domain, shape=shape, declaration=declaration, verb=verb, **found):
            try:
                impl = record_render.getopts(ctx, domain, name, shape, declaration, verb=verb, **found)
            except record_render.RenderError:
                continue  # declared, and no script writes it
            if not writable(name, impl):
                continue
            assert impl.project is not None
            own = record_render.section(impl.project.config_obj, domain, verb).get(name)
            listed.add(
                name,
                impl.project.name,
                verb,
                impl.config,
                reads=reads((own or {}).get(pc.output.READS_KEY) if isinstance(own, dict) else None),
                extension=impl.extension(name),
            )
        for project in _loaded_projects(ctx):
            if project.name in pc.output.BUILTIN_PATHS or getattr(project, "broken", False):
                continue
            section = record_render.section(project.config_obj, domain, verb)
            for name in pc.output.format_names(section):
                entry = pc.output.normalize(section.get(name))
                if not _implements(ctx, pc, project, entry):
                    continue
                try:
                    impl = record_render.getopts(
                        ctx, domain, name, shape, declaration, verb=verb, named_project=project, **found
                    )
                except record_render.RenderError:
                    continue
                if impl.project is not project or not writable(name, impl):
                    continue
                listed.add(
                    name,
                    project.name,
                    verb,
                    impl.config,
                    typed="%s:%s" % (project.name, name),
                    reads=reads(entry.get(pc.output.READS_KEY)),
                    extension=impl.extension(name),
                )


def _cae_formats(ctx: "Context", pc, params, listed, not_loaded):
    """'output.formats' of an analysis: what each scenario's implementation keeps, what PartCAD writes from a result,
    and the record's render and export types - each where the implementation's declaration says it can be."""
    if params.get("object"):
        package = ctx.resolve_package_path(params.get("package") or ".")
        owner = pc.utils.resolve_resource_path(package, params["object"])[0]
        if _formats_package(ctx, pc, owner, not_loaded) is None:
            return
    multibody = _as_multibody(pc, params)
    if multibody is not None:
        _simulation_formats(ctx, pc, multibody, listed, not_loaded)
        return
    try:
        found = _cae_runs(ctx, pc, params, doing="list", unloaded=not_loaded)
    except _MultibodyOnly:
        _simulation_formats(ctx, pc, _as_multibody(pc, params, unasked=True), listed, not_loaded)
        return
    if found is None:
        return
    _package, _object_name, _path, shape, _named, runs = found
    for analysis, scenario, _impl_params, _named_run, project, format_name in runs:
        # How a print warps is a result PartCAD writes itself, from comparing
        # what the solver answered with the design, whatever the solver says -
        # and whether or not what it says can be read yet.
        values = analysis == pc.cae.WARPAGE
        if project is None:
            # Its implementation would have to be fetched: what PartCAD draws of
            # any result is still listed, and nothing that depends on what the
            # implementation says it hands over.
            format_name = None
        else:
            declared = pc.records.declaration(project, format_name, pc.output.CAE)
            values = values or (
                isinstance(declared, dict) and declared.get(pc.output.RESULT_DECLARED_KEY) == pc.output.RESULT_VALUES
            )
            for kind, kept in sorted(pc.records.kept_declared(declared).items()):
                listed.add(
                    kind, project.name, pc.output.EXPORT, kept if isinstance(kept, dict) else None, reads=[], kept=True
                )
        if values:
            # Written by PartCAD from the result, for an implementation that
            # says it hands one over ('result: values'): of one that hands over
            # a coloured model there is nothing to write it from.
            for kind in WRITTEN_FROM_RESULT:
                listed.add(kind, None, pc.output.EXPORT, {"desc": "Written by PartCAD from the run's result"}, reads=[])

        def writable(name, impl: "Implementation", values=values, loaded=project is not None):
            if values:
                return True
            drawn = str(impl.parameters.get("output_format") or "")
            # A video of a result is drawn from its fields, frame by frame: of
            # a coloured model there are none ('cae.render' refuses it).
            return drawn != "video" if loaded else drawn in ("png", "jpeg", "glb")

        _record_formats(
            ctx, pc, pc.output.CAE, shape, scenario.config, project, format_name, analysis, listed, writable
        )


# What no picture of a run its plugin recorded reads, whatever its type says: where it is looked at from.
_RECORDING_UNREAD = ("camera", "viewport_origin", "viewport_up", "turn")


def _simulation_formats(ctx: "Context", pc, params, listed, not_loaded):
    """'output.formats' of a simulation: the states every run has, what each plugin keeps, and the record's types -
    a feed's only where the plugin says it hands one over ('feed: poses')."""
    from partcad import simulation as pc_simulation
    from partcad_utils import simulation_state

    _, named, _ = _request(params)
    if not named:
        raise JsonRpcError(USAGE_ERROR, "Name the object whose simulation's file types to list")
    found = _formats_object(ctx, pc, params, not_loaded, _SIMULATED)
    if found is None:
        return
    project, object_name, kind, _declaration = found
    shape = {"assembly": project.get_assembly, "scene": project.get_scene}.get(kind, project.get_part)(object_name)
    path = _qualified(project.name, object_name)
    if shape is None:
        raise JsonRpcError(USAGE_ERROR, "%s is not found" % path)
    declarations = [
        declaration
        for declaration in pc_simulation.of_shape(shape)
        if _simulation_selected(declaration.name, params.get("filter"), bool(params.get("exact")))
    ]
    if not declarations:
        raise JsonRpcError(
            USAGE_ERROR,
            "%s declares no simulation ('multibody:')%s" % (path, _simulations_named(params)),
        )
    for state in simulation_state.FORMATS:
        listed.add(state, None, pc.output.EXPORT, {"desc": "The state a run started from or ended at"}, reads=["at"])
    for declaration in declarations:
        before = len(not_loaded)
        try:
            impl = pc_simulation.plugin_of(ctx, shape, declaration, params.get("plugin") or None)
        except Exception as e:  # pylint: disable=broad-except
            if len(not_loaded) > before:
                impl = None
            else:
                raise JsonRpcError(USAGE_ERROR, "%s: %s" % (declaration.name, e))
        if impl is None:
            # Its plugin would have to be fetched: what PartCAD draws of any run
            # from its pictures still is; what depends on the plugin is not.
            def writable(name, record_impl):  # pyright: ignore[reportRedeclaration]
                return str(record_impl.parameters.get("output_format") or "") in ("png", "jpeg")

            _record_formats(ctx, pc, pc.output.SIMULATE, shape, declaration.config, None, None, None, listed, writable)
            continue
        assert impl.project is not None
        declared = pc.records.declaration(impl.project, impl.format_name, pc.output.SIMULATE)
        for kept_kind, kept in sorted(pc.records.kept_declared(declared).items()):
            listed.add(
                kept_kind,
                impl.project.name,
                pc.output.EXPORT,
                kept if isinstance(kept, dict) else None,
                reads=[],
                kept=True,
            )
        fed = pc_simulation.feed_of(impl)
        poses = fed is not None

        def writable(name, record_impl, fed=fed):
            # A trajectory and a 3D video are made of the poses a plugin hands
            # over; a recording is pictures from one viewpoint ('qual.sim.export'
            # and 'qual.sim.render' refuse both without a 'feed: poses'). A mesh
            # feed is drawn as poses are, and has a 3D video - its glTF's morph
            # targets - but no bodies to write a trajectory of.
            made_of = str(record_impl.parameters.get("output_format") or "")
            if fed == "mesh":
                return made_of != "trajectory"
            return fed == "poses" or made_of not in ("trajectory", "glb")

        def narrow(reads, poses=poses):
            # A recording is from one viewpoint, fixed when the run was asked
            # for, and a picture of it is picked from it, not drawn
            # (specification 13): a type reads the camera of a run PartCAD draws
            # from its poses, and of no other - which is what the IDE's
            # Multibody tab offers its viewpoint by (10.2).
            if poses or reads is None:
                return reads
            return [read for read in reads if read not in _RECORDING_UNREAD]

        _record_formats(
            ctx,
            pc,
            pc.output.SIMULATE,
            shape,
            declaration.config,
            impl.project,
            impl.format_name,
            None,
            listed,
            writable,
            narrow,
        )


def render_readme(session: "Session", params):
    """Return the package document ``pc design render`` leaves, rather than write it.

    What the IDE's Contents tab of a package shows: the README the package is
    rendered to (see ``Project.readme_page_async``), as its own ``render:``
    section configures it -- which objects it lists (``readme: exclude:``) and
    which file type pictures them -- without the "Generated by PartCAD" line at
    its bottom, and written nowhere. A picture ``pc design render`` has not written yet
    is rendered for it, into a temporary directory that is removed afterwards
    (the cache keeps it for the next time), unless ``render_missing`` is false.

    The answer: ``markdown``, the document; ``images``, each picture it links
    to by the link it is written with (``src``), with its media type and its
    bytes (an attachment to a client that reads them, base64 to any other, see
    ``partcad_utils.framing``); ``packages``, each local sub-package's link by
    the package it is to; and ``directory``, where the document's other relative
    links -- a part's source file, a file of the package -- are relative to, on
    the daemon's machine: the reader is the one to open them, and may be on
    another machine, or none.
    """
    import mimetypes

    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    project = _package_of_request(ctx, pc, {"package": params.get("package")})
    if project is None:
        return None
    render_missing = params.get("render_missing")
    if render_missing is not None:
        try:
            render_missing = pc.output.as_flag(render_missing, "render_missing")
        except ValueError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e

    # The pictures rendered for it are drawn into a directory held through its
    # descriptor ('records.staging'), and read back through it.
    scratch = pc.records.make_staging("partcad-readme-")
    try:
        with pc.logging.Process("Readme", project.name):
            page = asyncio.run(
                project.readme_page_async(
                    scratch,
                    render_missing=render_missing is not False,
                    # Between file types: what renders the pictures is the long part.
                    checkpoint=cancellation.check,
                )
            )
        images = []
        for src, file in page["images"].items():
            if pc.records.holder(file)[0] is not None:
                # Drawn now, by code PartCAD ran: through what is held.
                content = pc.records.read_written(file)
                if content is None:
                    continue
            else:
                # The package's own picture, as the package has it.
                with open(file, "rb") as f:
                    content = f.read()
            images.append(
                {
                    "src": src,
                    "type": mimetypes.guess_type(file)[0] or "application/octet-stream",
                    "content": content,
                }
            )
    finally:
        pc.records.remove_staging(scratch)
    return {
        "package": project.name,
        "markdown": "".join(line + "\n" for line in page["lines"]),
        "directory": os.path.dirname(page["path"]),
        "images": images,
        "packages": page["packages"],
    }


# The kinds of object 'render.inline' draws, and how each is found. An interface
# is not here: it is a set of ports rather than a shape, and has no file of its
# own to be rendered to.
_RENDERABLE = ("part", "assembly", "scene", "sketch")


def render_inline(session: "Session", params):
    """Render one object to one file type and return the file itself.

    What the IDE's 2D and Draft tabs show and save: ``format`` is the file type
    (``png``, ``svg``, ...), ``kind`` what the object is (looked up when it is
    not given), and ``options_package`` a package whose ``render:`` section
    supplies the implementation -- ``pc render -e``, which is how a drawing by
    ``//pub/feature/render/draftwright`` is asked for.

    ``filter``, the four ``with_*`` flags and ``ports`` are the panel beside the
    drawing, as the same two things ``pc render`` offers: the links of the object
    to keep (an assembly or a scene -- a part has none, and naming one is refused
    rather than ignored) and which of the object's ports and interfaces are drawn
    on top of the projection. They are what the ticked boxes of that panel
    resolve to, so the tab and the command line produce the same picture.

    ``view``, ``viewport_origin``, ``viewport_up`` and ``turn`` aim the
    projection for this one picture, exactly as they do for ``render.objects``:
    what the panel's viewpoint fields and its orientation gizmo say. The picture
    and video options of ``render.objects`` (`VIDEO_OPTIONS`) are taken too. ``single_view`` names the
    one view a drawing of something flat is laid out with (the Draft tab of a
    sketch): the viewport, unless one is given, and ``views`` for the drawing
    implementation. ``section`` cuts the object
    by a box first -- ``{"x": [lo, hi], ...}`` in millimetres in the frame of the
    object's root, an axis left out not cut (see `partcad.shape_section`) --
    which is what the panel's section sliders ask for. ``compound`` writes an
    assembly or a scene as its compound, as ``render.objects`` does.

    The file is written into a temporary directory on the daemon's machine, read
    back, and the directory removed. A path would not do: the daemon may be on
    another machine, and the client decides where the file is kept -- the IDE
    holds it in a temporary file of its own until the user saves it somewhere.
    What comes back is the bytes, the file name PartCAD chose, and its
    extension, which is what says how to show it; under ``beside``, every other
    file the type wrote, named as that one refers to it (a glTF's ``.bin``
    beside its ``.json``) -- and, where the
    implementation says, the viewpoint the picture was drawn from
    (``viewport``: ``viewport_origin`` and ``viewport_up``, whoever chose them),
    and the section it was cut to, normalized, or None. The bytes go as an
    attachment to a client that reads them, and as base64 to any other (see
    ``partcad_utils.framing``).

    ``visuals``, false, draws every part as itself whatever the file type: what
    the Draft tab asks, because a dimensioned drawing is of the object as it is
    and never of a part's ``visual:`` (see `partcad.visual`). Left out, or true,
    a file type that draws pictures - PartCAD's own PNG, JPEG and SVG, which is
    what the 2D tab shows - draws each part as its visual, and one that draws
    geometry draws the geometry.

    An implementation that writes nothing has said why in the log, which the
    client is streaming; the error here says only that there is no file.

    An implementation that writes more than one file -- a model and the meshes
    it refers to, side by side -- is answered with all of them too, as
    ``files``: ``name``, relative to where they were written, and ``content``
    each. ``content`` is still the newest, for a client that reads one file.
    `pc ide open` writes them all out, so the file it opens finds the others.
    """
    import asyncio

    ctx = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    fmt = params.get("format")
    if not fmt:
        raise JsonRpcError(USAGE_ERROR, "No file type is given")
    refusal = "Only parts, assemblies, scenes and sketches can be rendered to a file; '%s' is none of them"
    _refuse_said_kind(params, _RENDERABLE, refusal)

    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    package, name = resolved
    path = _qualified(package, name)
    kind = _resolve_kind(ctx, params, package, name, _RENDERABLE, refusal)
    getter = _getter(ctx, kind)

    options_package = params.get("options_package")
    if options_package:
        options_package = ctx.resolve_package_path(options_package)
        if ctx.get_project(options_package) is None:
            raise JsonRpcError(
                USAGE_ERROR,
                "The package %s is not found. Is it imported by this workspace?" % options_package,
            )
    # The verb, where 'design.export' or 'design.render' said it: held to as
    # 'render.objects' holds a run to it, and handed on, so that an inline
    # export is the export - before this, 'design.export' with 'inline'
    # answered with the picture. None from the IDE's 2D and Draft tabs and
    # every older client: the picture, as it always was.
    verb = params.get("verb")
    _validate_options_format(
        pc, ctx, fmt, [package] + ([options_package] if options_package else []), verb, options_package
    )
    # 'pc export' of one object, as the MCP 'export' tool asks it: any type, the
    # export of a type that is both, and none with the credit line (decided by
    # the owner on 2026-12-15; see '_as_export').
    as_export = _as_export(pc, params)

    link_filter = _link_filter(params, "the filter")
    if link_filter is not None and kind not in ("assembly", "scene"):
        raise JsonRpcError(
            USAGE_ERROR,
            "Only an assembly or a scene has links to filter; '%s' has none" % kind,
        )
    section = _section(params)
    compound = _compound(pc, params)
    render_opts = {**_render_options(pc, params), **_video(params)}
    single_view = params.get("single_view")
    if single_view:
        # A drawing of something flat - a sketch, on the IDE's Draft tab - is one
        # view of its plane, face on, rather than the three planes and the
        # perspective a solid is laid out with. Said twice: as the viewport
        # PartCAD aims every render with, and as the list of views a drawing
        # implementation lays out ('views'), which one that lays out several
        # reads and one that draws a single view ignores.
        if not params.get("view") and not params.get("viewport_origin"):
            render_opts.update(_viewport({"view": single_view}))
        render_opts["views"] = [single_view]
    visuals = _visuals(pc, params)

    # Read with every other option, before the object is looked for: one that
    # is not one is said first (review Q1 of stage 8 part A).
    overlay = _overlay(session, params)
    ignore_manufacturability = bool(params.get("ignore_manufacturability", False))
    # A document PartCAD writes itself rather than a script (a package's
    # README, an assembly's instruction book): the book of an assembly comes
    # back like any file; anything else is said in words, never attempted.
    document = _inline_document(pc, ctx, fmt, package, name, kind, options_package)

    if kind in ("assembly", "scene"):
        # Phase one of an assembly build, as for every other request that ends
        # in one: see '_stage_named_object'.
        _stage_subassemblies(session, ctx, getter(path))
    shape = getter(path)
    if shape is None:
        raise JsonRpcError(USAGE_ERROR, "%s %s is not found" % (kind.capitalize(), path))
    # No exclusion is asked here (review M1, as on devel): a type's 'exclude'
    # says which objects a run over a package writes ('Project._excludes', the
    # command), and a tab shows the object it is asked to show - a package
    # with 'svg: {exclude: [sketches]}' still draws a sketch in the 2D tab.

    # Held through its descriptor from the moment it is made ('records.staging'):
    # what is listed and read back of it is what is in the directory made,
    # never what its path names by then.
    directory = pc.records.make_staging("partcad-render-")
    try:
        with pc.logging.Process("Render", package, name):
            if document:
                from partcad.exception import AssemblyDocumentError

                results = None
                try:
                    book = asyncio.run(
                        ctx.get_project(package).render_assembly_guide_async(
                            name,
                            fmt,
                            output_dir=str(directory),
                            shape=shape,
                            ignore_manufacturability=ignore_manufacturability,
                        )
                    )
                except AssemblyDocumentError as e:
                    raise JsonRpcError(USAGE_ERROR, str(e)) from e
                if book is None:
                    raise JsonRpcError(USAGE_ERROR, "Assembly %s is not found" % path)
            else:
                results = asyncio.run(
                    shape.render_async(
                        ctx,
                        fmt,
                        output_dir=directory,
                        options_package=options_package,
                        overlay=overlay,
                        link_filter=link_filter,
                        section=section,
                        compound=compound,
                        visuals=visuals,
                        **({"verb": verb} if verb else {}),
                        **({"as_export": True} if as_export else {}),
                        **render_opts,
                    )
                )
        # Found rather than predicted: which extension a file type writes, and
        # under which name, is the implementation's configuration to decide.
        # Every file the type wrote is answered with (specification 9): a glTF
        # is its '.json' and the '.bin' it refers to. The one 'filename' and
        # 'content' name - what the IDE shows - is the file the type is written
        # as, where the others sit beside it.
        written = sorted(
            os.path.join(str(directory), *relative.split("/")) for relative in pc.records.regular_files(directory)
        )
        if not written:
            raise JsonRpcError(USAGE_ERROR, "No %s file was produced for %s; the log says why." % (fmt, path))
        filepath = (
            os.path.join(str(directory), os.path.relpath(book, str(directory)))
            if document
            else _inline_main_file(pc, ctx, shape, fmt, options_package, directory, verb, written)
        )
        # Held to the request's budget as every export and render is: one budget
        # for everything a method hands out, asked of the file system first.
        sizes = {}
        for item in written:
            handle = pc.records.open_written(item)
            if handle is None:
                raise RuntimeError("%s: '%s' is no longer a regular file" % (path, os.path.basename(item)))
            with handle:
                sizes[item] = pc.records.size_of(handle)
        _over_budget(
            _export_budget(ctx),
            sum(sizes.values()),
            path,
            "an export" if (as_export or verb == "export") else "a render",
        )

        def read(item):
            data = pc.records.read_written(item, limit=sizes[item])
            if data is None or len(data) != sizes[item]:
                raise RuntimeError("%s: '%s' changed while it was read" % (path, os.path.basename(item)))
            return data

        data = {item: read(item) for item in written}
        content = data[filepath]
        beside = []
        for item in written:
            if item != filepath:
                name = os.path.relpath(item, os.path.dirname(filepath)).replace(os.sep, "/")
                beside.append({"name": name, "content": data[item]})
        # Every file again, each by its name in the directory it was written
        # into, when there is more than one: what 'pc ide open' writes an
        # object's copy from (an MJCF model and the meshes it names), as a
        # client of 0.10.113 on reads it. The same bytes as 'beside' and
        # 'content', which a message carries once (see 'framing.encode_message').
        files = (
            [
                {"name": os.path.relpath(item, str(directory)).replace(os.sep, "/"), "content": data[item]}
                for item in written
            ]
            if len(written) > 1
            else None
        )
    finally:
        pc.records.remove_staging(directory)

    filename = os.path.basename(filepath)
    # One file type was asked for, so there is one answer, under whatever name
    # it was asked for by.
    answered = next((result for result in (results or {}).values() if isinstance(result, dict)), None) or {}
    viewport = answered.get("viewport")
    # What the implementation said beside the file - a sheet's sizes of hole it
    # does not dimension - in the answer, which every client reads: a log line
    # reaches a client only at the verbosity its daemon was started with, and
    # one started '--quiet' passes warnings over (as a client that set up no
    # logging of its own starts it).
    warnings = pc.output.messages(answered, pc.output.WARNINGS_KEY)
    answer = {
        "object": path,
        "format": fmt,
        "filename": filename,
        "extension": os.path.splitext(filename)[1].lstrip(".").lower(),
        "content": content,
        # Every other file the type wrote, each by its name relative to the one
        # above - which refers to them by it - and only where there are any.
        **({"beside": beside} if beside else {}),
        "viewport": viewport if isinstance(viewport, dict) else None,
        "section": section,
        **({"warnings": warnings} if warnings else {}),
    }
    if files is not None:
        answer["files"] = files
    return answer


def _inline_document(pc, ctx: "Context", fmt, package, name, kind, options_package) -> bool:
    """Whether 'fmt' is a document PartCAD writes itself that comes back inline: True for an assembly's book.

    False for any type a script writes - a package may take 'pdf' over for a
    drawing of its own. A package's README is refused in words, and so is an
    instruction book of anything but an assembly: neither is a file of this
    object, and asked inline they used to end in an internal error.
    """
    if fmt not in pc.output.NON_WRAPPER_FORMATS:
        return False
    project: Optional["Project"] = ctx.get_project(package)
    configs = [getattr(project, "config_obj", None)]
    if project is not None:
        configs.append(project.object_config(kind, name))
    if options_package:
        configs.append(getattr(ctx.get_project(options_package), "config_obj", None))
    if any(pc.output.gives_script(config, fmt) for config in configs):
        return False
    path = _qualified(package, name)
    if fmt in ("readme", "markdown"):
        raise JsonRpcError(
            USAGE_ERROR,
            "'%s' is a package's document, not a file of %s: 'pc design render -t readme' writes it into the "
            "package, and it does not come back as one object's file" % (fmt, path),
        )
    if kind != "assembly":
        raise JsonRpcError(
            USAGE_ERROR,
            "'%s' is an assembly's instruction book, and %s is %s %s: PartCAD's own drawing of it as a PDF is "
            "'//builtin/draft:pdf'" % (fmt, path, _article(kind), kind),
        )
    return True


def _inline_main_file(pc, ctx: "Context", shape: "Shape", fmt, options_package, directory, verb, written):
    """Which of the files 'written' into 'directory' is the file type's own: where PartCAD puts it, else the newest."""
    try:
        options_project = ctx.get_project(options_package) if options_package else None
        _impl, expected = shape.output_getopts(
            ctx, fmt, options_project=options_project, output_dir=directory, **({"verb": verb} if verb else {})
        )
        expected = os.path.abspath(expected)
        if expected in written:
            return expected
    except Exception as e:  # pylint: disable=broad-except
        pc.logging.debug("Which file of %s is the type's own is not known: %s" % (fmt, e))
    return max(written, key=os.path.getmtime)


def _compound(pc, params) -> bool:
    """Whether a request asks for assemblies and scenes as their compounds; refused when it is not a flag.

    A boolean, or nothing, is the answer as it stands; text ("false" from a client
    that is not JSON-typed) is read by 'output.as_flag', the one reader of the
    protocol's flags.
    """
    value = params.get("compound")
    if value is None or isinstance(value, bool):
        return bool(value)
    try:
        return pc.output.as_flag(value, "compound")
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e


def _visuals(pc, params):
    """What a request says about drawing parts as their visuals: False for never, None for as the file type says.

    Read with 'output.as_flag', like every boolean of the protocol, so that a
    "false" from a JSON-RPC client is false. True is None: a file type that
    draws geometry is not made to draw pictures by being asked (see
    'Shape.render_async').
    """
    if params.get("visuals") is None:
        return None
    try:
        return None if pc.output.as_flag(params["visuals"], "visuals") else False
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e


def _recorded_from_where(declaration) -> str:
    """How a run of 'declaration' comes to be recorded from another viewpoint (reviews D13 and E2): the ways there are.

    A run is recorded from where the simulation's own 'render:' says - its
    'qual: sim:' entry's, the object's or its package's 'simulation: render:'
    ('record_render.own_viewpoint') - and, where that says nothing, from where
    the scene it runs in is rendered from (specification 15,
    'simulation.snapshot_request'); and it is run again for it, since the
    viewpoint is part of the run's question. The built-in world a simulation
    that names no scene runs in says none, and is nobody's to edit: there the
    other way is a scene of the package's own.
    """
    from partcad import simulation as pc_simulation

    again = "and run the simulation again ('pc qual test --simulation')"
    own = (
        "say this viewpoint in the simulation's own 'render:' - 'viewport_origin' and 'viewport_up' under its "
        "'qual: sim: %s: render: png:', or its package's 'analysis: multibody: render: png:' -" % declaration.name
    )
    if declaration.scene == pc_simulation.DEFAULT_SCENE:
        return (
            "a run is recorded from where the simulation's own 'render:' says, and else from where the scene it "
            "runs in is rendered from - the built-in '%s', which says no viewpoint: %s or name a scene of the "
            "package's own for it ('scene:') and say it under that scene's 'render: png:', %s"
            % (declaration.scene, own, again)
        )
    return (
        "a run is recorded from where the simulation's own 'render:' says, and else from where its scene '%s' is "
        "rendered from: %s or say it under that scene's 'render: png:', %s" % (declaration.scene, own, again)
    )


def _section(params):
    """The cross-section a request asks for, normalized, or None; refused when it is not one."""
    from partcad import shape_section

    try:
        return shape_section.normalize(params.get("section"))
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e


# What a request may say about a picture or a video, for this one run: the
# fields of the raster and video file types of '//builtin/render' that 'pc
# render' offers as options (see 'partcad_cli.click.video'). Handed on as export
# parameters, like the viewport, so that each overrides what the file type's
# configuration says, and handed to every file type the run renders: what one
# means is the file type's to say - 'style', 'size' and 'background' are a PNG's
# and a JPEG's as much as a video's, and 'quality' is a JPEG's quality too.
# 'codec' is what an editor's player plays asked of a video type that carries more than one (review E1 of the N
# re-check: the Digital Thread asks its WebM in VP8, which VS Code's webview plays, and VP9 it does not).
VIDEO_OPTIONS = ("style", "size", "background", "fps", "duration", "speed", "append", "preset", "quality", "codec")


def _video(params):
    """The picture and video overrides a request asks for, as export parameters: only the ones it gives."""
    options = {}
    for key in VIDEO_OPTIONS:
        value = params.get(key)
        if value is None or (key == "append" and value is False):
            continue
        options[key] = value
    return options


def _render_options(pc, params):
    """What a request overrides of a projection for one run, as export parameters.

    The viewport (see '_viewport') and 'reproducible', the hidden-line algorithm
    the projection is drawn through: an explicit argument, so it lands on top of
    what the file type declares (see 'Shape._run_together_locked'). Absent, it
    is not sent, and the declaration stands. Read with 'output.as_flag', the one
    reader of that field, so that the text "false" from a JSON-RPC client is
    false here too.
    """
    options = _viewport(params)
    if params.get("reproducible") is not None:
        try:
            options[pc.output.REPRODUCIBLE_KEY] = pc.output.as_flag(params["reproducible"])
        except ValueError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
    # 'credit' the same way: 'pc design render --no-credit', and a client asking
    # for a picture without "Rendered by PartCAD" in its corner. Only a 'false'
    # says anything - a render carries the line unless told not to - so only a
    # 'false' is sent on, and a request without it is the one it always was.
    if params.get("credit") is not None:
        try:
            if not pc.output.as_flag(params["credit"], pc.output.CREDIT_KEY):
                options[pc.output.CREDIT_KEY] = False
        except ValueError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
    return options


def _as_export(pc, params) -> bool:
    """Whether a request is 'pc export''s: every file type as the object's data, and none with the credit line.

    What a request with no 'verb' may ask (the shims are lax about '-t'); with a
    verb it says nothing the verb does not, and is refused as a contradiction
    where it is set beside 'render'.
    """
    value = params.get("as_export")
    if value is None:
        return False
    try:
        flag = pc.output.as_flag(value, "as_export")
    except ValueError as e:
        raise JsonRpcError(USAGE_ERROR, str(e)) from e
    if flag and params.get("verb") == pc.output.RENDER:
        raise JsonRpcError(USAGE_ERROR, "'as_export' asks for exports, and 'verb' for renders: ask for one")
    return flag


def _viewport(params):
    """The viewport overrides a request asks for ('view', 'viewport_origin', 'viewport_up', 'turn'), as export parameters."""
    from partcad.render import resolve_viewport

    try:
        return resolve_viewport(
            params.get("view"),
            params.get("viewport_origin"),
            params.get("viewport_up"),
            params.get("turn"),
        )
    except ValueError as e:
        # A view nobody offers, or a vector that is not one: nothing is drawn
        # rather than something aimed somewhere else.
        raise JsonRpcError(USAGE_ERROR, str(e)) from e


def _render_objects(
    session: "Session",
    pc,
    ctx: "Context",
    params,
    package,
    fmt,
    output_dir,
    object_name,
    options_package,
    ignore_manufacturability,
    overlay=None,
    render_opts=None,
    recursive=False,
    link_filter=None,
    compound=False,
    verb=None,
    section=None,
):
    """The body of 'render_objects', once the request has been made sense of."""
    import asyncio

    if recursive:
        packages = [
            p["name"] for p in ctx.get_all_packages(parent_name=package, has_stuff=True, exclude=_excluded(ctx, params))
        ]
    else:
        packages = [package]

    if recursive and object_name is not None:
        # Only the packages that have such an object. A package of the subtree
        # that declares none was not asked to render one, and asking it anyway
        # ends the whole run: 'Project.render_async()' raises 'EmptyShapesError'
        # for a name it cannot resolve, so one package without a 'bolt' used to
        # cost every other package its render.
        targets = _targets(ctx, pc, packages, object_name, _object_kind(params), _SHAPES)
        if not targets:
            _nowhere(pc, object_name, package)
            return
        packages = [target for target, _, _ in targets]

    # An object named as '<package>:<name>' is produced by that package, not
    # by the one '--package' selected, so its file types count as known too.
    validated_packages = list(packages)
    if object_name is not None:
        validated_packages += [pc.utils.resolve_resource_path(p, object_name)[0] for p in packages]
    if options_package:
        validated_packages.append(options_package)
    _validate_options_format(pc, ctx, fmt, validated_packages, verb, options_package)
    _hold_named_object_to_verb(pc, ctx, params, package, object_name, recursive, fmt, verb, options_package)
    _stage_named_object(session, ctx, pc, params, package, object_name, recursive)
    # What each object was written as, and what was passed over as the other
    # verb's: whether a file type is an export or a render is each object's own
    # layers' to say, so it is known only as each is written ('_say_tally').
    tally = pc.output.VerbTally(_asked_options(pc, params, render_opts)) if verb is not None else None

    asyncio.run(
        _render_packages_async(
            pc,
            ctx,
            params,
            packages,
            fmt,
            output_dir,
            object_name,
            options_package,
            ignore_manufacturability,
            overlay,
            render_opts,
            link_filter,
            compound,
            verb,
            section,
            tally,
        )
    )
    _say_tally(pc, params, fmt, verb, tally, render_opts)


async def _render_packages_async(
    pc,
    ctx: "Context",
    params,
    packages,
    fmt,
    output_dir,
    object_name,
    options_package,
    ignore_manufacturability,
    overlay=None,
    render_opts=None,
    link_filter=None,
    compound=False,
    verb=None,
    section=None,
    tally=None,
):
    """Render the given packages, several at a time.

    A package used to be rendered by its own 'asyncio.run()' after the previous
    one had finished, so a recursive render cost the sum of its packages even
    though nothing relates one package's files to another's. They are gathered
    here instead, the way a recursive test and a recursive lint already gather
    theirs.

    Bounded, because a package admits every one of its shapes and every file
    type of each at once: what keeps the machine busy is the sandbox process
    budget (see partcad.sandbox_lock), and enough packages to keep that budget
    full is all the concurrency there is any use for.

    Nothing is cancelled when one package fails. A render writes files, and a
    package interrupted half way through writing them is worse than one that
    finishes and reports; the first failure is raised once they are all done,
    which is what the caller would have seen anyway.
    """
    import asyncio

    from partcad.sandbox_lock import process_slots

    # The packages PartCAD ships inside itself are loaded on demand, by the
    # first thing that asks what file types exist (see
    # Context._get_builtin_project). Ask once here, before anything runs, so
    # that several packages arriving at that question together do not each
    # import them.
    pc.output.all_formats(ctx)

    fast_only = bool(params.get("fast_only"))
    at_once = asyncio.Semaphore(max(1, process_slots.count))
    # 'pc export' (and only it, of the CLI): each file type as the object's
    # data, and no credit line - decided by the owner on 2026-12-15 (see
    # 'Shape.render_async').
    as_export = _as_export(pc, params)
    # Not where the files are handed back ('_design_run_inline').
    readmes = params.get("readmes") is not False

    async def render_package(package):
        object_in_package = object_name
        if object_in_package is not None:
            package, object_in_package = pc.utils.resolve_resource_path(package, object_in_package)

        async with at_once:
            # A safe point (see 'cancellation'): this package's turn has come,
            # and nothing of it has been rendered yet.
            cancellation.check()
            if object_in_package is None:
                await ctx.render_async(
                    project_path=package,
                    format=fmt,
                    output_dir=output_dir,
                    options_package=options_package,
                    ignore_manufacturability=ignore_manufacturability,
                    overlay=overlay,
                    render_opts=render_opts,
                    fast_only=fast_only,
                    compound=compound,
                    verb=verb,
                    section=section,
                    tally=tally,
                    readmes=readmes,
                    **({"as_export": True} if as_export else {}),
                )
            else:
                sketches, interfaces, parts, assemblies, scenes = [], [], [], [], []
                # What this package's object of that name is: one name is one
                # object of a package, and the next package's may be another
                # kind. Nothing at all is a part, so that the miss is reported
                # by the part getter as it always was.
                kind = await _kind_of_async(ctx, package, object_in_package, _object_kind(params), _SHAPES)
                by_kind: dict[Optional[str], list] = {
                    "sketch": sketches,
                    "interface": interfaces,
                    "assembly": assemblies,
                    "scene": scenes,
                }
                by_kind.get(kind, parts).append(object_in_package)
                prj: Optional["Project"] = ctx.get_project(package)
                if prj is None:
                    # A package that does not resolve, reported as what it is.
                    # Without this the next line raises "'NoneType' object has
                    # no attribute 'render_async'", which names neither the
                    # package nor the request that asked for it. The way in is
                    # an object name that carries a package of its own -
                    # 'resolve_resource_path' above cuts the package out of it
                    # - so a mistyped or shell-mangled name arrives here rather
                    # than being rejected earlier.
                    raise JsonRpcError(USAGE_ERROR, "Package '%s' is not found" % package)
                await prj.render_async(
                    sketches=sketches,
                    interfaces=interfaces,
                    parts=parts,
                    assemblies=assemblies,
                    scenes=scenes,
                    format=fmt,
                    output_dir=output_dir,
                    options_package=options_package,
                    ignore_manufacturability=ignore_manufacturability,
                    overlay=overlay,
                    render_opts=render_opts,
                    fast_only=fast_only,
                    link_filter=link_filter,
                    compound=compound,
                    verb=verb,
                    **({"as_export": True} if as_export else {}),
                    section=section,
                    tally=tally,
                    readmes=readmes,
                )

    results = await asyncio.gather(*[render_package(package) for package in packages], return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result


def filter_object(session: "Session", params):
    """Write a filtered copy of an assembly or a scene as another object."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad

    source = params.get("object")
    target = params.get("target")
    if not source:
        raise JsonRpcError(USAGE_ERROR, "No source object is given")
    if not target:
        raise JsonRpcError(USAGE_ERROR, "No target object is given")
    # One object in, one object out: there is nothing for a subtree of packages
    # to mean here.
    _refuse_recursion(params)
    _refuse_recursion({"package": params.get("package"), "object": target})

    mask = _link_filter(params, "the filter")
    if mask is None:
        raise JsonRpcError(USAGE_ERROR, "No filter is given")

    package = ctx.resolve_package_path(params.get("package") or ".")
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % package)

    from partcad.actions import filter_object_action

    kind = _object_kind(params)
    # Only an assembly or a scene has links. Left unsaid, the kind follows the
    # source object (see 'actions.filter._detect_kind'), which is what makes a
    # filtered scene a scene without the user saying so twice.
    if kind not in ("assembly", "scene"):
        kind = None

    with pc.logging.Process("Filter", package, source):
        try:
            return filter_object_action(
                package_obj,
                mask,
                source,
                target,
                kind=kind,
                dry_run=bool(params.get("dry_run", False)),
            )
        except ValueError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e


# What 'pc copy' copies: every kind of object a package declares by name, and the
# three kinds of CMF declaration, which are named the same way.
_COPIED_KINDS = ("part", "assembly", "scene", "sketch", "interface", "software", "material", "color", "finish")


def copy_object(session: "Session", params):
    """Declare a second object as a copy of the first, written from the context rather than from the file.

    ``pc copy <object-from> <object-to>``: the new object's declaration is the
    first one's as PartCAD read it -- rendered, normalized, with what is only a
    default left out, in the order it was declared in (see
    ``partcad.serialize``). The source may be in any package the context
    reaches, a revision of one included (``//pkg@v1.2:bracket``); the target is
    written into the package ``--package`` selects, or the one it names. A
    daemon method, as every command that writes a declaration is.
    """
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    source = params.get("object")
    target = params.get("target")
    if not source:
        raise JsonRpcError(USAGE_ERROR, "No object to copy is given")
    if not target:
        raise JsonRpcError(USAGE_ERROR, "No name to copy it to is given")
    _refuse_recursion(params)
    _refuse_recursion({"package": params.get("package"), "object": target})

    resolved = _resolve_object(ctx, pc, params)
    if resolved is None:
        return None
    source_package, source_name = resolved
    source_project: Optional["Project"] = ctx.get_project(source_package)
    if source_project is None:
        raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % source_package)
    kind = _said_kind(params) or _object_kind(params)
    # By the name it is declared under: '-p' makes 'source_name' an instance
    # ('bracket;length=10'), which is what is copied, of the object it is of.
    declared_source = source_name.partition(";")[0]
    if kind is None:
        kind = source_project.object_kind(declared_source)
    if kind is None:
        found = _cmf_kinds(source_project, declared_source)
        kind = found[0] if found else None
    if kind is None:
        raise JsonRpcError(USAGE_ERROR, "%s:%s is not found" % (source_project.name, source_name))
    if kind not in _COPIED_KINDS:
        raise JsonRpcError(USAGE_ERROR, "A %s cannot be copied" % kind)

    # In the package the source was resolved against, which is loaded.
    resolved_target = _resolve_object(ctx, pc, {"package": params.get("package"), "object": target})
    assert resolved_target is not None
    target_package, target_name = resolved_target
    target_project = ctx.get_project(target_package)
    if target_project is None:
        raise JsonRpcError(USAGE_ERROR, "Package %s is not found" % target_package)

    from partcad.actions import copy_object_action

    with pc.logging.Process("Copy", target_project.name, target_name):
        try:
            result = copy_object_action(
                source_project,
                kind,
                source_name,
                target_project,
                target_name,
                dry_run=bool(params.get("dry_run", False)),
            )
        except ValueError as e:
            raise JsonRpcError(USAGE_ERROR, str(e)) from e
    if result.get("written"):
        # Written behind the context's back: what it holds of the package is
        # what it read before, and a fingerprint may not tell (see 'reload_packages').
        ctx.reload_packages([target_project.name])
    return result


def convert_object(session: "Session", params):
    """Convert a part, sketch, assembly or scene to another format and update its type."""
    ctx: Optional["Context"] = _ctx(session, params)
    if ctx is None:
        return None
    pc = session.partcad
    kind = params.get("kind", "part")
    object_name = params["object_name"]
    target_format = params.get("target_format")
    output_dir = params.get("output_dir")
    dry_run = params.get("dry_run", False)

    # One object, and rewriting a declaration at that. The object arrives as
    # 'object_name' here rather than as 'object', so the check is given the
    # name under the key it reads.
    _refuse_recursion({"package": params.get("package"), "object": object_name})

    if kind in ("part", "assembly", "scene"):
        package = ctx.resolve_package_path(params.get("package") or ".")
    else:
        package = params.get("package") if params.get("package") is not None else "."
    package_obj = ctx.get_project(package)
    if not package_obj:
        pc.logging.error("Package %s is not found" % package)
        raise JsonRpcError(USAGE_ERROR, "Failed to retrieve the project.")

    from partcad.actions.part import convert_part_action
    from partcad.actions.sketch import convert_sketch_action

    if kind == "assembly":
        from partcad.actions.assembly import convert_assembly_action

        action = convert_assembly_action
        starting_msg = "Starting assembly conversion: '%s' -> '%s', dry_run=%s" % (
            object_name,
            target_format,
            dry_run,
        )
        done_msg = "Assembly conversion of '%s' completed." % object_name
    elif kind == "scene":
        from partcad.actions.scene import convert_scene_action

        action = convert_scene_action
        starting_msg = "Starting scene conversion: '%s' -> '%s', dry_run=%s" % (
            object_name,
            target_format,
            dry_run,
        )
        done_msg = "Scene conversion of '%s' completed." % object_name
    elif kind == "part":
        action = convert_part_action
        starting_msg = "Starting conversion: '%s' -> '%s', dry_run=%s" % (object_name, target_format, dry_run)
        done_msg = "Conversion of '%s' completed." % object_name
    else:
        action = convert_sketch_action
        starting_msg = "Starting sketch conversion: '%s' -> '%s', dry_run=%s" % (object_name, target_format, dry_run)
        done_msg = "Sketch conversion of '%s' completed." % object_name

    # The package written: every conversion goes to the one the object names
    # before it writes, which for '//lib:cube' asked of '//app' is '//lib'.
    written = pc.utils.resolve_resource_path(package_obj.name, object_name)[0]

    pc.logging.info(starting_msg)
    try:
        action(package_obj, object_name, target_format, output_dir=output_dir, dry_run=dry_run)
    except (ValueError, FileNotFoundError) as e:
        # A missing source file is the object's, not the daemon's: a part with
        # no file of its own ('basic', 'extrude') or an alias of one has nothing
        # to convert, and the message says which file was looked for.
        raise JsonRpcError(USAGE_ERROR, str(e))
    finally:
        if not dry_run:
            # Written behind the context's back, as 'filter.object' and
            # 'copy.object' write: what it holds of the package is what it read
            # before, and a fingerprint may not tell (see 'reload_packages'). Whatever
            # the outcome, because a conversion that fails part-way may already
            # have rewritten the declaration. The editor extension re-reads the
            # package's contents right after this answers, to show the part as
            # it now is.
            ctx.reload_packages([written])
    pc.logging.info(done_msg)
    return None


def _load_package_contents(session: "Session", name="//", ctx: Any = None):
    ctx = ctx if ctx is not None else session.partcad_ctx
    with session.partcad.logging.Process("Load", name):
        project = ctx.get_project(name)
        if project is None or project.broken:
            # The legacy LSP server guarded this message with
            # `project is not None and not project.broken`, which is
            # unreachable inside this branch -- the failure signal fired with
            # no explanation. Report the package that failed to load.
            session.emitter.error("Failed to load the package: %s" % name)
            session.emitter.signal(events.PACKAGE_LOAD_FAILED)
            return

        def pkg_obj(pkg):
            return {
                **pkg.config_obj,
                "item_path": pkg.config_path if hasattr(pkg, "config_path") else None,
                "item_dir": pkg.config_dir if hasattr(pkg, "config_dir") else pkg.path,
            }

        # Per child, so one unloadable sub-package does not cost the user the
        # whole tree. ``get_project()`` returns None for a package that could
        # not be loaded, which ``pkg_obj()`` would then fail on.
        packages = []
        for child_name in project.get_child_project_names():
            try:
                child = ctx.get_project(child_name)
                if child is None:
                    raise Exception("the package could not be loaded")
                packages.append(pkg_obj(child))
            except session.partcad.exception.NeedsUpdateException:
                # Not per-package: this says PartCAD itself is too old, and the
                # caller turns it into the "update PartCAD" prompt.
                raise
            except Exception as e:  # pylint: disable=broad-except
                session.emitter.warning("Skipping the package '%s': %s" % (child_name, e))

    def item_objs(objects, with_path=True):
        """Describe each object for the client, skipping any that cannot be described.

        Per object, so that one that misbehaves costs the user that row rather
        than the whole listing.
        """
        described = []
        for object_name, obj in list(objects.items()):
            try:
                path = getattr(obj, "path", None) if with_path else None
                described.append(
                    {**obj.config, "item_path": (os.path.join(project.config_dir, path) if path else None)}
                )
            except Exception as e:  # pylint: disable=broad-except
                session.emitter.warning("Skipping '%s:%s': %s" % (name, object_name, e))
        return described

    sketches = item_objs(project.sketches)
    interfaces = item_objs(project.interfaces, with_path=False)
    parts = item_objs(project.parts)
    # And the parts its objects make that it does not declare - a STEP
    # assembly's components, a URDF's links - as 'pc list parts' lists them,
    # whether or not anything has built the object yet. A built one has
    # registered them already, and that row is the one kept. No 'item_path':
    # the file one is read from is derived data in PartCAD's own state
    # directory, and nothing to open in an editor.
    listed = {part.get("name") for part in parts}
    try:
        for part_name, config in sorted(project.implicit_parts().items()):
            if part_name not in listed:
                parts.append({**config, "name": part_name, "item_path": None})
    except Exception as e:  # pylint: disable=broad-except
        session.emitter.warning("Skipping the parts '%s' makes of its objects' files: %s" % (name, e))
    assemblies = item_objs(project.assemblies)
    scenes = item_objs(project.scenes)
    software = item_objs(project.software)
    # The package's colours, materials and finishes, which the explorer lists
    # beside its objects and opens in a Digital Thread of their own (see
    # docs/design/cmf.md, section 9). From the declarations, as 'pc list colors'
    # reads them: there is nothing to make of one.
    cmf_kinds = {section: _cmf_items(session, project, kind) for section, kind in _CMF_SECTIONS}

    # Objects the package declares but PartCAD could not create - most often one
    # written against a PartCAD that still had a feature since retired (the
    # 'ai-*' part types the public index still carries). They are reported
    # alongside the working ones because a package that lists nothing is
    # indistinguishable from an empty one and gives the user nothing to act on.
    broken = [
        {"kind": kind, "name": object_name, "reason": reason}
        for kind, objects in getattr(project, "broken_objects", {}).items()
        for object_name, reason in objects.items()
    ]
    if broken:
        session.emitter.warning(
            "%d object(s) in '%s' could not be loaded. See the PartCAD Explorer for which, and why."
            % (len(broken), name)
        )

    session.emitter.emit(
        events.ITEMS,
        {
            "name": name,
            "packages": packages,
            "sketches": sketches,
            "interfaces": interfaces,
            "parts": parts,
            "assemblies": assemblies,
            "scenes": scenes,
            "software": software,
            **cmf_kinds,
            "broken": broken,
        },
    )
    info(session, {})
