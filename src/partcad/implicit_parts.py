#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The parts a package has that nothing in its 'partcad.yaml' declares, listed.

A STEP assembly's components, a URDF's links, a glTF's meshes, an IFC model's
elements: an object whose source file *is* a set of parts makes each of them a
part of its package, named ``<object>/<element>`` (see 'Project.get_part', which
builds the object when it is handed one of those names). They are as much the
package's parts as any it declares, so whatever lists the package's parts lists
them too -- 'pc list parts', 'pc list all', the IDE's explorer, 'pc search', the
MCP server's 'list' tool -- and not only once something has happened to build
the object that makes them.

**The object says which parts it makes** ('Assembly.implicit_parts_async',
which each factory answers from the very tree its build registers the parts
from), so a listing and a build cannot come to disagree about a name. That is
true of every format at once: the STEP factory answers for STEP, and the one
factory of every 'import:' type -- the readers PartCAD ships and the ones a
package supplies -- answers for all of those, by walking the tree its reader
returns. A reader needs nothing new to be listed.

**Knowing them means reading the file**, which is a sandbox run, so each
object's answer is cached ('ctx.cache_artifacts', with every switch the other
artifacts take) under what it depends on: the object's declaration, the files
it reads by content, and the code that reads them by content and by the version
it reports (see 'AssemblyFactory.implicit_parts_inputs_async'). A listing of a
package whose sources have not changed reads none of them. A file that changed
is read once more, and the object reads a file at most once between a listing
and a build in one process (each factory's '_read_once_async').

What a listing reports of each part is the declaration it is registered with,
short of the 'path' its geometry is written to, which is derived data in
PartCAD's own state directory and nothing a reader of the listing should open.
"""

import asyncio
import hashlib
import json
import os
import typing

from . import cache_artifacts
from . import logging as pc_logging
from .cache_hash import file_digest

if typing.TYPE_CHECKING:
    from .project import Project

# Raised with any change to what an entry holds or how the key is made, so that
# nothing written before is read as what it never was.
VERSION = 1

# The kinds of declaration whose objects make parts of their own (see
# 'project.produces_own_parts').
OWNER_KINDS = ("assembly", "scene")

# What a listed part says that it is not declared, and which object makes it:
# '<kind>:<name>', the kind being 'assembly' or 'scene'.
OWNER_KEY = "implicitOf"

# The keys of a part's declaration a listing does not report (see the module).
_UNLISTED_KEYS = ("path", "orig_name")


def owners(project: "Project") -> list:
    """'[(kind, name)]' of the objects 'project' declares that make parts of their own, from the declarations alone."""
    from .project import produces_own_parts  # Project imports this module.

    found = []
    for kind in OWNER_KINDS:
        try:
            configs = project.object_configs(kind) or {}
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("%s: cannot read the %s declarations: %s" % (project.name, kind, e))
            continue
        for name, config in list(configs.items()):
            # Read before normalization, as '_derived_part_owner' reads them: a
            # bare string is an alias's short form, which makes nothing.
            if isinstance(config, dict) and produces_own_parts(kind, config.get("type")):
                if project.get_skipped_object_clause(kind, name) is None:
                    found.append((kind, name))
    return found


def _listed(config: dict, kind: str, name: str) -> dict:
    listed = {key: value for key, value in config.items() if key not in _UNLISTED_KEYS}
    listed[OWNER_KEY] = "%s:%s" % (kind, name)
    return listed


def _file_key(path: str) -> str:
    if not path or not os.path.exists(path):
        return "missing:%s" % os.path.basename(path or "")
    return file_digest(path).hex()


def _declaration(owner) -> dict:
    """What of the object's declaration a listing is keyed on: all of it but what describes it."""
    from .shape import _NON_GEOMETRIC_CONFIG_KEYS

    return {
        key: value
        for key, value in (owner.config or {}).items()
        # 'name' is non-geometric to a shape and is the very prefix here; it is
        # keyed below as the object's name.
        if key not in _NON_GEOMETRIC_CONFIG_KEYS
    }


async def _hash_async(project: "Project", owner, kind: str, name: str):
    """The key the parts 'owner' makes are cached under, or None when they are not to be cached."""
    if (owner.config or {}).get("cache") is False:
        return None
    inputs_async = getattr(owner, "implicit_parts_inputs_async", None)
    if inputs_async is None:
        return None
    inputs = await inputs_async()
    if not inputs:
        return None
    digests = [_file_key(path) for path in inputs.get("files") or []]
    subject = "files:" + hashlib.sha256(json.dumps(digests).encode()).hexdigest()
    question = {
        "implicit-parts": VERSION,
        "package": project.name,
        "kind": kind,
        "name": name,
        "declaration": _declaration(owner),
        "question": inputs.get("question") or {},
    }
    return cache_artifacts.question_hash(
        "implicit-parts:%s:%s" % (project.name, name), subject, question, files=inputs.get("scripts") or []
    )


def _valid(entry) -> typing.Optional[dict]:
    parts = entry.get("parts") if isinstance(entry, dict) else None
    if not isinstance(parts, dict) or not all(isinstance(config, dict) for config in parts.values()):
        return None
    return parts


async def of_owner_async(project: "Project", kind: str, name: str) -> dict:
    """'{part name: config}' of the parts the object 'name' of 'kind' makes, from the cache where it can be.

    Raises what reading the object's file raises: the caller decides whether a
    listing goes on without it ('of_project_async' does).
    """
    owner = project.get_scene(name) if kind == "scene" else project.get_assembly(name)
    if owner is None:
        return {}
    cache = getattr(project.ctx, "cache_artifacts", None)
    hash = await _hash_async(project, owner, kind, name)
    parts = _valid(await cache_artifacts.restore_async(cache, hash))
    if parts is not None:
        return parts
    # Inside the window the object's 'timeout:' declares, as building it is
    # (see 'Shape.locked'): reading a file that takes long to read is what that
    # declaration says, and a client waiting on a listing is told so.
    with pc_logging.Timeout(getattr(owner, "timeout", None), project.name, name):
        made = await owner.implicit_parts_async()
    parts = {part: _listed(config, kind, name) for part, config in made.items()}
    await cache_artifacts.store_async(cache, hash, {"parts": parts})
    return parts


async def of_project_async(project: "Project", include=None) -> dict:
    """'{part name: config}' of every part 'project' has that it does not declare.

    'include', when given, is asked '(kind, name)' of each object that makes
    parts, and the parts of one it says no to are left out without its file
    being read: a '--fast-only' listing leaves out what a slow object makes.

    A name the package also declares as a part is the declared part's, and is
    left out here. An object whose file cannot be read is reported and its
    parts left out, so that one bad file does not cost the user the listing of
    the whole package; building it says the rest.
    """
    asked = [owner for owner in owners(project) if include is None or include(*owner)]
    if not asked:
        return {}
    answers = await asyncio.gather(
        *(of_owner_async(project, kind, name) for kind, name in asked), return_exceptions=True
    )
    declared = set(project.object_names("part"))
    found = {}
    for (kind, name), answer in zip(asked, answers):
        if isinstance(answer, BaseException):
            if not isinstance(answer, Exception):
                raise answer
            pc_logging.warning("%s: cannot list the parts the %s '%s' makes: %s" % (project.name, kind, name, answer))
            continue
        for part, config in answer.items():
            if part not in declared and part not in found:
                found[part] = config
    return found


def of_project(project: "Project", include=None) -> dict:
    """'of_project_async' for a caller with no event loop of its own.

    A coroutine awaits 'of_project_async' instead, for the reason
    'Project.get_part' gives: driving a sandbox run from inside a running loop
    would block it.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(of_project_async(project, include))
    raise RuntimeError(
        "%s: cannot list the parts a package's objects make from a coroutine; await of_project_async()" % project.name
    )


async def of_name_async(project: "Project", part_name: str) -> typing.Optional[dict]:
    """The listed config of the undeclared part 'part_name', or None when no object of 'project' makes it.

    Only the one object whose name prefixes it is asked, so that asking about
    one name reads one file at most.
    """
    owner = project._derived_part_owner(part_name)
    if owner is None:
        return None
    kind, name = owner
    try:
        parts = await of_owner_async(project, kind, name)
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s: cannot list the parts the %s '%s' makes: %s" % (project.name, kind, name, e))
        return None
    return parts.get(part_name.split(";")[0])
