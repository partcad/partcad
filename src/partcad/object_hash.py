#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The one hash an object has: what `pc ops hash` prints, a qualification receipt records and the caches key on.

An object's hash is what the object *is*, and nothing about where or when it was
looked at, so it is the same on every machine that has the same files, and it
changes when anything the object is made of does. There is one of it. A sketch,
a part, an assembly and a scene have theirs as they are made ('Shape.hash', read
with 'Shape.get_hash_async'), because their cache entries are kept under it:

* the declaration, less what only describes the object
  ('shape._NON_GEOMETRIC_CONFIG_KEYS'), and the content of every file it is
  built from, whatever its line ends are ('cache_hash.file_digest');
* the environment and the code that build it: the Python it runs on and what is
  installed there, as the package's declaration, the object's and the stack
  PartCAD pins come out together ('runtime_python.environment_requirements'),
  and the versions of the wrappers, the plugin and PartCAD's own format;
* how it is manufactured, which is this module's ('key_on_manufacturing_async');
* and the hash of everything it is made of: an alias's source, an extrusion's
  sketch, the parts an assembly links to ('Shape.add_cache_key_of').

An interface is not a shape and is never cached, so it has none of that kept
anywhere: 'of_interface_async' works it out, of the same things, and so it is for
software and for an object that could not be made ('of_declaration').

**By hash, not by name.** Whatever an object is manufactured from is in its hash
as that object's hash: the stock renamed is the same stock, and the stock edited
is another part. A name is all there is of what resolves to nothing, so that is
what stands for it until it does. (What a declaration names elsewhere -- the
sketch an extrusion is of -- is in it by hash too, and by name as well, as part of
the declaration that is hashed whole.)
"""

import os
import typing

from partcad_utils import parameters as pc_parameters

from . import logging as pc_logging
from .cache_hash import CacheHash

if typing.TYPE_CHECKING:
    from .context import Context
    from .interface import Interface
    from .project import Project
    from .shape import Shape

SHAPE_KINDS = ("sketch", "part", "assembly", "scene")

# What tells the 'manufacturing:' section apart in a hash from anything a shape
# may be keyed on beside it.
_MANUFACTURING_TAG = "manufacturing"

# The keys of that section that are other objects, taken in by their hashes: the
# design or the stock, and what says how it is worked. An object has one name in
# its package whatever its kind ('partcad_utils.object_names'), so at most one of
# the kinds each may be of answers.
_REFERENCES = {"source": ("part",), "instructions": ("sketch", "part")}

# Its keys that say nothing about what is made: what people say about a machine,
# and whether the part is worked on at all -- one that is not is its source, and
# carries no section by the time it is hashed ('part_config_manufacturing.SKIP_KEY').
_UNREAD = frozenset({"comments", "desc", "skip"})


def _without_prose(value) -> typing.Any:
    if isinstance(value, dict):
        return {key: _without_prose(item) for key, item in value.items() if key not in _UNREAD}
    if isinstance(value, (list, tuple)):
        return [_without_prose(item) for item in value]
    return value


def described_manufacturing(config) -> typing.Tuple[typing.Optional[dict], dict]:
    """What the 'manufacturing:' of 'config' says of itself, and the other objects it names: '(section, references)'.

    '(None, {})' for an object that has no such section. The section is as it
    is read: a shorthand method spelled out, beside the word it was written
    with, and nothing in it that is only said about it. The references are
    '{key: what is written there}', worked out over the object's parameters.
    """
    from .part_config_manufacturing import expand_shorthand, instance_values, resolved_source

    written = config.get("manufacturing") if isinstance(config, dict) else None
    if not isinstance(written, dict) or not written:
        return None, {}
    section, _error = expand_shorthand(written)
    references = {}
    for key in _REFERENCES:
        named = section.get(key)
        if key == "source":
            named = resolved_source(section, instance_values(config), str(config.get("name") or ""))
        if isinstance(named, str) and named.strip():
            references[key] = named.strip()
    described = _without_prose({key: value for key, value in section.items() if key not in references})
    # Said beside what it is spelled out as, because the two are not judged
    # alike: an engraving with no depth is a mistake, and a cut with none is not.
    described["method"] = [section.get("method"), written.get("method")]
    return described, references


async def key_on_manufacturing_async(ctx: "Context", shape: "Shape", config=None) -> None:
    """Take how 'shape' is manufactured into its hash: its 'manufacturing:', with what it names by that object's hash.

    'config' is the declaration to read it from where that is not the shape's
    own: a reference that says how the object it points at is made here.

    Called as the shape is prepared, before anything else is added to its hash,
    because what the section names is resolved here, which loads the package it
    is in. What it names is remembered as something the shape is made of
    ('Shape.made_from'), so that a context kept warm makes the part again when
    its stock is edited. It is hashed and no more: a part with a geometry of its
    own is cached whether or not its stock may be.
    """
    described, references = described_manufacturing(shape.config if config is None else config)
    if described is None:
        return
    made_from = {}
    for key, reference in sorted(references.items()):
        found = await _resolve_async(ctx, shape, reference, _REFERENCES[key])
        if found is None:
            made_from[key] = ["unresolved", reference]
        elif found is shape:
            # A part that is its own design. It is not made of anything else.
            made_from[key] = ["itself"]
        else:
            made_from[key] = [found.kind, await _made_of_async(shape, found, reference)]
    shape.hash.add_dict({_MANUFACTURING_TAG: described, "from": made_from})


async def _resolve_async(ctx: "Context", shape: "Shape", reference: str, kinds):
    """The object 'reference' names, one of 'kinds'; None, quietly, for one that is not there or could not be had."""
    from .qual.basic.manufacturability_reference import resolve_reference

    for kind in kinds:
        try:
            found = await resolve_reference(ctx, shape, reference, kind)
        except Exception as e:  # pylint: disable=broad-except
            # What it is made from being out of reach is the checks' to report.
            # The part is still a part that can be shown, measured and exported.
            pc_logging.debug("%s:%s: '%s' did not resolve: %s" % (shape.project_name, shape.name, reference, e))
            continue
        if found is not None:
            return found
    return None


async def _made_of_async(shape: "Shape", found, reference: str) -> typing.Optional[str]:
    """The hash of 'found', which 'shape' is manufactured from; 'shape' has none itself where that has none."""
    shape.made_from.append(found)
    try:
        value = await found.get_hash_async()
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug(
            "%s:%s: '%s', which it is made from, was not prepared: %s" % (shape.project_name, shape.name, reference, e)
        )
        return "unprepared:%s" % reference
    if value is None:
        shape.hash_unknown = True
    return value


def described_material(ctx: "Context", shape: "Shape") -> typing.Optional[list]:
    """What 'shape' is made of, and what that is declared as; None for one that says nothing.

    Not what the shape is -- the same geometry in another material is the same
    shape -- and so in no object's hash: for a test's, where what is asked is
    how it behaves (see 'qual.qualification.Qualification.identity_async').

    A part that names no material is weighed at the one its source makes every
    solid of ('physics.source_material'), which only its geometry says. It is not
    built to be asked: its source is in its hash already, and what a material
    stated there comes to be is declared in the packages it is converted by
    ('cmf.conversion_scope'), so those declarations stand for it. That leaves out
    one thing: a script that names a material of some other package outright,
    whose density is then corrected there.
    """
    from . import cmf as pc_cmf

    reference = shape.material_reference()
    if reference is None:
        scope = pc_cmf.conversion_scope(ctx, shape) if getattr(shape, "kind", None) == "part" else {}
        return [None, scope] if scope else None
    found = shape.get_material(ctx)
    return [reference, _without_prose(found.config) if found is not None else None]


async def described_matter_async(ctx: "Context", shape: "Shape") -> typing.Optional[list]:
    """What decides how 'shape' behaves and is in no hash of it; None where nothing it holds says anything of it.

    What it states of its physics, and what it is made of, and the same of
    everything placed in it, in the order it is placed: the masses, the
    centres of mass and the friction a simulator is handed are worked out of
    these and the geometry (see 'partcad.physics').
    """
    return await _matter_async(ctx, shape, {}, ())


async def _matter_async(ctx: "Context", shape, known: dict, within: tuple) -> typing.Optional[list]:
    if any(shape is one for one in within):
        return None
    if id(shape) in known:
        return known[id(shape)]
    stated = (shape._shape_properties() or {}).get("physics") or None
    placed = []
    if getattr(shape, "kind", None) in ("assembly", "scene"):
        await shape.do_instantiate()
        placed = [
            await _matter_async(ctx, child.item, known, (*within, shape))
            for child in shape.children
            if getattr(child.item, "kind", None) in SHAPE_KINDS
        ]
    material = described_material(ctx, shape)
    said = stated is not None or material is not None or any(one is not None for one in placed)
    known[id(shape)] = [stated, material, placed] if said else None
    return known[id(shape)]


def _hashed_keys(config):
    """'config', a declaration as its package wrote it, less the keys no hash covers; 'manufacturing:' is hashed (above)."""
    from .shape import _NON_GEOMETRIC_CONFIG_KEYS

    if not isinstance(config, dict):
        return config
    return {
        key: value for key, value in config.items() if key not in _NON_GEOMETRIC_CONFIG_KEYS or key == "manufacturing"
    }


def _hash_config(cache_hash: CacheHash, config) -> None:
    from .shape import _NON_GEOMETRIC_CONFIG_KEYS

    if isinstance(config, dict):
        hashed = {key: value for key, value in config.items() if key not in _NON_GEOMETRIC_CONFIG_KEYS}
        if isinstance(hashed.get("parameters"), dict):
            # What it is made with, not what it declares it defaults to, as a shape is hashed.
            hashed["parameters"] = pc_parameters.as_built(hashed["parameters"])
        cache_hash.add_dict(hashed)


async def of_interface_async(ctx: "Context", interface) -> typing.Optional[str]:
    """The hash of an interface: its declaration, and the hashes of the interfaces it inherits and the sketches it draws.

    What it mates with is in it by name alone: that is what this interface says,
    and not something it is made of -- and two interfaces that mate say it of
    each other.
    """
    return await _of_interface_async(ctx, interface, set())


async def _of_interface_async(ctx: "Context", interface: "Interface", seen: set) -> typing.Optional[str]:
    from . import usage

    key = (interface.project.name, interface.name)
    if key in seen:
        return None
    result = CacheHash("%s:%s" % key, cache=True)
    result.add_string("interface")
    _hash_config(result, interface.config)
    named = {
        (usage._canonical(ctx, package), name)
        for package, name, how in usage.references_how(interface.project, "interface", interface.config)
        if how != "mate"
    }
    for package, name in sorted(named - {key}):
        value = None
        kind = usage._kind_of(ctx, package, name)
        try:
            if kind == "interface":
                used = ctx.get_interface("%s:%s" % (package, name))
                value = await _of_interface_async(ctx, used, seen | {key}) if used is not None else None
            elif kind == "sketch":
                used = ctx.get_sketch("%s:%s" % (package, name))
                value = await used.get_hash_async() if used is not None else None
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("%s:%s: no hash of '%s:%s': %s" % (key + (package, name, e)))
        result.add_string(value if value is not None else "unresolved:%s:%s" % (package, name))
    return result.get()


def of_declaration(project: "Project", kind: str, name: str) -> typing.Optional[str]:
    """The hash of an object there is only a declaration of: software, or one that could not be made.

    The declaration as its package holds it and the content of the files it
    names. None for one the package does not declare.
    """
    from . import changes

    base = name.partition(";")[0]
    try:
        config = project.object_config(kind, base)
    except Exception:  # pylint: disable=broad-except
        config = None
    if config is None:
        return None
    result = CacheHash("%s:%s" % (project.name, name), cache=True)
    result.add_string(kind)
    # The parameter values of an instance, which the declaration has the defaults of.
    result.add_string(name.partition(";")[2])
    if isinstance(config, dict):
        _hash_config(result, config)
    else:
        result.add_string(str(config))
    for rel in changes.object_files(project, kind, base):
        result.add_filename(os.path.join(project.config_dir, *rel.split("/")))
    return result.get()


async def of_async(ctx: "Context", project: "Project", kind: str, name: str, held=None) -> typing.Optional[str]:
    """The hash of '<project>:<name>', a '<kind>', instance parameters and all; None where there is none to tell.

    'held' is the object itself when the caller has it. Otherwise it is made,
    which is not building it. One that cannot be made, or prepared -- a file it
    names is not there, or what it links to -- is told by its declaration: it is
    what its package says it is, if not something anybody can have.
    """
    if kind == "software":
        return of_declaration(project, kind, name)
    subject = held
    if subject is None:
        subject = await _object_async(project, kind, name)
    if subject is None:
        return of_declaration(project, kind, name)
    try:
        if kind == "interface":
            return await of_interface_async(ctx, subject)
        return await subject.get_hash_async()
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s:%s could not be prepared: %s" % (project.name, name, e))
        return of_declaration(project, kind, name)


async def _object_async(project: "Project", kind: str, name: str):
    broken = (getattr(project, "broken_objects", None) or {}).get(kind)
    if isinstance(broken, dict) and name.partition(";")[0] in broken:
        # Asked for once already, and said why it could not be made.
        return None
    try:
        if kind == "part":
            return await project.get_part_async(name, quiet=True)
        getter = {
            "sketch": project.get_sketch,
            "interface": project.get_interface,
            "assembly": project.get_assembly,
            "scene": project.get_scene,
        }.get(kind)
        return getter(name) if getter is not None else None
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s:%s could not be made: %s" % (project.name, name, e))
        return None


async def uses_async(ctx: "Context", project: "Project", kind: str, name: str, held=None) -> dict:
    """What '<kind> <name>' of 'project' uses: {(package, name): (kind, the object where it is held)}.

    What it was found to be made of as it was prepared ('Shape.made_from': an
    alias's source, an extrusion's sketch, the parts an assembly links to, a
    part's stock), and every object its declaration names
    ('usage.references_how': the interfaces it implements, ...) in what is
    hashed of it. What it names under a key its hash leaves out is not in it --
    the model a stand-in is drawn as ('visual:'), the scene it is simulated in
    ('qual:') -- since nothing of that is the object, and nothing that happens to
    it moves the object's hash. Nor is asking free: a model whose files only a
    build finds ('Shape.get_hash_async') was built, for a receipt, by a run that
    draws nothing. Not PartCAD's own '//builtin' packages, which are PartCAD
    rather than something a package depends on, as 'object_dependencies' counts
    them too.
    """
    from . import object_dependencies, usage

    base = name.partition(";")[0]
    found: dict = {}
    if held is not None and kind in SHAPE_KINDS:
        try:
            await held.prepare_async(wait=True)
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("%s:%s: not prepared to tell what it uses: %s" % (project.name, name, e))
        for made_from in list(getattr(held, "made_from", None) or ()):
            package = getattr(made_from, "project_name", None)
            used = getattr(made_from, "name", None)
            if not package or not used or (package == project.name and used == name):
                continue
            found.setdefault((package, used), (getattr(made_from, "kind", None), made_from))
    try:
        # As the package wrote it: an interface's own configuration has had
        # what it names spelled out in place.
        declared = (getattr(project, "_object_configs", None) or {}).get(kind)
        raw = declared.get(base) if isinstance(declared, dict) else None
        if raw is None:
            raw = project.object_config(kind, base)
        named = usage.references_how(project, kind, _hashed_keys(raw)) if raw is not None else []
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s:%s: could not tell what it names: %s" % (project.name, name, e))
        named = []
    # A reference is told by the name of what it is an instance of. Where the
    # instance itself was found above, that one is what is used.
    instantiated = {(package, used.partition(";")[0]) for package, used in found}
    for package, used, _how in named:
        package = usage._canonical(ctx, package)
        if (package, used) in found or (package, used) in instantiated:
            continue
        if package == project.name and used == base:
            continue
        used_kind = usage._kind_of(ctx, package, used)
        if used_kind is None:
            # Not an object: a plugin a 'path:' names, a simulation's
            # implementation. What does not resolve to anything is the
            # checks' to report, not a dependency.
            continue
        found[(package, used)] = (used_kind, None)
    return {key: value for key, value in found.items() if not object_dependencies.is_builtin(key[0])}


async def dependencies_async(ctx: "Context", project, kind: str, name: str, held=None) -> dict:
    """The hash of each object '<kind> <name>' of 'project' uses ('uses_async'), by full name, in the order of the names."""
    hashes = {}
    uses = await uses_async(ctx, project, kind, name, held)
    for (package, used), (used_kind, used_object) in sorted(uses.items(), key=lambda item: item[0]):
        owner = ctx.get_project(package)
        if owner is not None:
            hashes["%s:%s" % (package, used)] = await of_async(ctx, owner, used_kind, used, used_object)
    return hashes


async def described_async(
    ctx: "Context", project: "Project", kind: str, name: str, held=None
) -> typing.Tuple[typing.Optional[str], dict]:
    """The hash of '<project>:<name>', and of everything it uses: '(hash, {full name: hash})'."""
    subject = held
    if subject is None and kind != "software":
        subject = await _object_async(project, kind, name)
    return (
        await of_async(ctx, project, kind, name, subject),
        await dependencies_async(ctx, project, kind, name, subject),
    )
