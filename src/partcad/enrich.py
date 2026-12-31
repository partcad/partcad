#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

"""What an 'enrich' declaration points at.

Shared by the part and the sketch enrich factories, which differ in nothing
here, and kept out of both so that the answer cannot come out differently for a
part and for a sketch.
"""

import typing

from partcad_utils.utils import format_parameterized_name

from . import logging as pc_logging
from . import reference
from .config import parameter_overrides
from .shape_config_store import STORE_PROPERTIES, resolve_store_properties

if typing.TYPE_CHECKING:
    from .project import Project
    from .shape import Shape

# The properties of an 'enrich' declaration that describe the reference itself
# rather than the object it resolves to: which object is being enriched, which
# package it is in, and how it is to be parametrized. They say nothing once the
# reference has been resolved - what the resolved object records instead is
# 'source', the fully qualified name of the instance behind it - so they are
# not carried onto it. Everything else an enrich declares ('desc', 'offset',
# 'scale', the render settings) describes the object it produces and is kept.
#
# 'package' and 'project' are two spellings of the same thing, and 'path' and
# 'type' come from the instance, which is what is actually built.
ENRICH_ONLY_PROPERTIES = frozenset({"type", "path", "orig_name", "source", "project", "package", "with"})

# What belongs to the object an enrich points at and to nothing else. An
# 'aliases:' entry is a name the *source's* package publishes for the source,
# and a package does not gain a part called 'box' because one of its enriches
# happens to point at something that has one. The enrich publishes its own
# aliases if it declares them - that is an ordinary property of the declaration,
# and it is kept.
#
# So are 'visual' and 'private', for the same reason. A 'visual:' is a reference
# written in the source's package, and read from the enrich's it names another
# part, or none; the enrich is drawn as the source is drawn without it (see
# 'partcad.visual'). And whether the source is kept to its package says nothing
# about the enrich, which is public unless it says otherwise, as an alias is
# (see 'partcad.privacy'). Either one the enrich declares itself is kept.
SOURCE_ONLY_PROPERTIES = frozenset({"aliases", "visual", "private"})

# What the object an enrich points at has already applied to itself by the time
# it hands its geometry back: 'get_wrapped()' places and scales what a factory
# produced, and the instance now materializes itself (see 'PartFactoryAlias').
# So an enrich reports the instance's parameters but not its placement, or it
# would apply it a second time. An enrich's own 'offset'/'scale' still apply,
# on top of what the instance produced.
INSTANCE_APPLIED_PROPERTIES = frozenset({"offset", "scale"})

# What an enrich cannot act on: everything that says how an object is *built*.
# An enrich does not build anything - it points at an instance of an object
# another declaration defines, and that declaration is what says where the file
# is, which interpreter and packages it is built with, and what it is built
# from. Declaring one of these on an enrich has never had an effect worth
# relying on, and now has none at all, so it is reported rather than ignored in
# silence.
#
# 'parameters' is here for the same reason: an enrich states which values it
# wants through 'with', and redeclaring the parameters of the object it points
# at does not change which instance of it that is.
#
# Deliberately a list of what is ignored rather than of what is honoured: a key
# that is neither describes the object an enrich produces ('desc', 'offset',
# the render settings), and those are carried onto it. Something new that
# belongs on this side has to be added here.
ENRICH_IGNORED_PROPERTIES = frozenset(
    {
        # Where the object's own definition is
        "path",
        "fileFrom",
        "fileUrl",
        # ... and which bytes that definition expects to be handed. An enrich
        # fetches nothing, so pinning a download from one pins nothing.
        "fileHash",
        "url",
        "dependencies",
        # What it is built with. Not 'requirements', which is what the object
        # an enrich produces is required to be, and describes it like 'desc'.
        "pythonRequirements",
        "javascriptRequirements",
        "javascriptVersion",
        "chili3dVersion",
        # How the script that builds it is run
        "cwd",
        "showObject",
        "method",
        "patch",
        # What the types that build one object out of another take
        "sketch",
        "depth",
        "axis",
        "ratio",
        # What a sketch is made of, and how a file-backed one is read
        "circle",
        "rectangle",
        "square",
        "slot",
        "inner",
        "include",
        "exclude",
        "flip-y",
        "ignore-visibility",
        "origin",
        # Two different things under one name: how a sketch merges its edges
        # into wires, and how precisely a 'step' part has to be made. An enrich
        # answers for neither - what it points at is what gets built, and what
        # gets made.
        "tolerance",
        "use-faces",
        "use-wires",
        # Asked for through 'with', not by redeclaring them
        "parameters",
    }
)


def warn_about_ignored_properties(target_project: "Project", config, source: str) -> None:
    """Report the properties of this enrich that nothing will act on.

    A warning and not an error: the declaration is still usable, and the object
    it produces is exactly the one it would have produced without them.
    """
    ignored = sorted(set(config) & ENRICH_IGNORED_PROPERTIES)
    if not ignored:
        return
    pc_logging.warning(
        "The enrich '%s:%s' ignores %s: what it points at is built as '%s' declares it"
        % (
            target_project.name,
            config["name"],
            ", ".join("'%s'" % name for name in ignored),
            source,
        )
    )


def adopt_source_config(obj: "Shape", source: "Shape", source_name: str) -> None:
    """Have this enrich report the instance it resolved to.

    The parameters it asked for are what a reader wants back from it - 'pc
    info' and the assemblies that use it read them from here - while what the
    enrich declares itself describes this object and not the instance it shares
    with every other enrich that asks for the same values.

    Done while the object is prepared rather than while it is instantiated,
    because a shape that comes out of the cache is never instantiated, and what
    it reports cannot depend on whether it was built or read back.

    The source's *final* config, so that an enrich pointing at an alias - or at
    a chain of them - reports what is at the end of it rather than the
    reference in the middle. Not its placement: the instance applies its own
    when it materializes itself, and this object's own applies on top of what
    came back.

    The purchasing record is the one thing not layered key by key: what an
    object is bought as is a (vendor, SKU, pack size) written together, so an
    enrich naming a vendor and an SKU of its own replaces the source's record
    whole rather than half of it (see 'resolve_store_properties'). The same
    resolution 'get_final_config()' performs, so that what this object reports
    and what it stores under 'config' cannot come out differently.
    """
    enrich_config = obj.config
    if "parameters" not in enrich_config:
        # Prepared again, it has them, and they are the source's all the same.
        obj.parameters_adopted = True
    source_config = resolve_store_properties(source.get_final_config(), enrich_config)
    obj.config = {
        key: value
        for key, value in source_config.items()
        if key not in INSTANCE_APPLIED_PROPERTIES and key not in SOURCE_ONLY_PROPERTIES
    }
    for prop_to_copy in enrich_config:
        if prop_to_copy in ENRICH_ONLY_PROPERTIES or prop_to_copy in STORE_PROPERTIES:
            continue
        obj.config[prop_to_copy] = enrich_config[prop_to_copy]
    obj.config["source"] = source_name
    # Kept in step with it: a consumer that walks the stored configuration
    # prefers 'source_resolved' where it is present ('pc convert'), and the one
    # the declaration carried was written before the source was resolved again
    # (see 'resolve_source_again').
    obj.config["source_resolved"] = source_name
    obj.config["orig_name"] = obj.name
    obj.config["name"] = enrich_config["name"]


def enriched_source_name(source_project: "Project", target_project: "Project", config) -> str:
    """'<package>:<object>;<param>=<value>,...' - the instance an enrich asks for.

    Which object is being enriched is spelled the same way an alias spells it:
    'source' names it, and 'package'/'project' say which package it is in, with
    the object's own name as the default when only a package is given. That is
    the shorthand that made enriching an object of another package replace it -
    the name defaulted to the source object's own, and the enriched instance
    used to be registered in the source package under it.

    The parameters come from three places, each overriding the one before it:
    the source name may carry some of its own ('cube;width=20.0'), 'with' is
    the shorthand an enrich is normally written with, and the user's own
    configuration overrides both for the object it names - the same override
    'Configuration.normalize' applies to an object that declares its parameters
    outright, which for an enrich has to be applied here instead, since what an
    enrich declares is which instance it wants rather than the parameters
    themselves.
    """
    source_name = reference.source_of(source_project, target_project.name, config, "object")

    parameters = dict(config.get("with") or {})
    # The overrides of the context this package was loaded into (see
    # 'config.parameter_overrides').
    overrides = parameter_overrides(getattr(getattr(target_project, "ctx", None), "user_config", None))
    parameters.update(overrides.get(f"{target_project.name}:{config['name']}", {}))
    # A CMF value names a declaration as the package writing this enrich sees
    # it (':stone'), and the instance is named by what it resolves to, so that
    # the same colour reached through two aliases is one item (see
    # 'partcad.cmf.canonical').
    from . import cmf

    parameters = cmf.canonical_parameters(
        getattr(target_project, "ctx", None), parameters, getattr(source_project, "name", "")
    )
    return format_parameterized_name(source_name, parameters)


def resolve_source_again(factory, declaration, source_attribute: str) -> None:
    """Point this enrich at whatever its declaration now names.

    The user's own parameter overrides ('config.parameter_overrides': the
    process-wide ones and the context's) can arrive after the package has been
    loaded: the CLI reads them from the
    command line, and a program using PartCAD as a library sets them against a
    context it already has. An override on an enrich says which instance of the
    source it wants and not merely what that instance reports, so the name is
    worked out once more here - where everything has been declared and nothing
    has been resolved yet - rather than only while the factory was constructed.

    Constructing it still resolves the source, because that is what makes a
    chain of enriches and aliases work in any order, and because 'pc convert'
    reads the resolved name off the declaration without preparing anything.
    """
    source = enriched_source_name(factory.project, factory.target_project, declaration)
    if source == factory.source:
        return
    factory.source = source
    # The package name is what precedes the first ':' - it is fully qualified
    # and holds none of its own - and the rest is the object, parameters and
    # all.
    factory.source_project_name, _, object_name = source.partition(":")
    setattr(factory, source_attribute, object_name)
    declaration["source_resolved"] = source
