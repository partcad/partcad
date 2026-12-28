#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2023-09-30
#
# Licensed under Apache License, Version 2.0.
#

import copy
import typing

from . import cmf, factory
from . import logging as pc_logging
from . import telemetry
from .assembly import Assembly
from .shape_config import NO_DEFAULT
from .shape_factory import ShapeFactory

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project

# What an object that makes parts of its own file may add to each of them (see
# 'AssemblyFactory.with_components'), and what of a part it may not change.
COMPONENTS_KEY = "components"
FIXED_COMPONENT_KEYS = ("type", "name", "orig_name", "path")


@telemetry.instrument()
class AssemblyFactory(ShapeFactory):
    # TODO(clairbee): Make the next line work for assembly_factory_file only
    path: typing.Optional[str] = None
    assembly: Assembly
    # Each type's own: what fills in an assembly's children.
    instantiate: typing.Callable[[Assembly], typing.Any]

    # What this factory produces: the kind a package registers it under, the
    # class that holds it, and the pair of context counters it is tallied in.
    #
    # A scene is built exactly the way an assembly is - the same ASSY files,
    # the same tree of placed shapes - and differs only in what a package calls
    # it and in what its source file is allowed to say. So every scene factory
    # is the matching assembly factory with these three changed and nothing
    # else (see scene_factory.py), which is what keeps the two from drifting
    # apart the way two copies of the ASSY reader would.
    #
    # 'self.assembly' keeps its name whatever the kind is: a Scene *is* an
    # Assembly, and renaming the attribute would touch every factory here for
    # no gain.
    OBJECT_KIND = "assembly"
    OBJECT_CLASS = Assembly
    STATS_INSTANTIATED = "stats_assemblies_instantiated"

    # The object-type parameters of an assembly: the names PartCAD gives a
    # meaning to on the types that can honour it, and refuses on the others -
    # the same arrangement a part has (see 'PartFactory.ACCEPTED_OBJECT_TYPE_PARAMETERS',
    # which says why a name outside this registry stays free, forever).
    #
    # 'exploded' is the assembly drawn with its items pulled apart (see
    # 'Assembly.exploded'). Only a type that knows what its items are joined to
    # can do that, which is 'assy'; an assembly read from a STEP file holds
    # geometry, not connections.
    #
    # The CMF parameters (see 'partcad.cmf') every assembly type accepts, as
    # every part type does. An assembly's are passed on to its links as their
    # parameters (docs/design/cmf.md), and are its own claim only when it is
    # bought whole - when it declares a 'vendor' and an 'sku'.
    POLICED_OBJECT_TYPE_PARAMETERS: typing.FrozenSet[str] = frozenset({"exploded", *cmf.TYPE_PARAMETERS})
    ACCEPTED_OBJECT_TYPE_PARAMETERS: typing.Dict[str, typing.Any] = {name: NO_DEFAULT for name in cmf.TYPE_PARAMETERS}

    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config, extension=""):
        super().__init__(ctx, source_project, config)
        self.target_project = target_project
        self.name = config["name"]
        self.orig_name = config["orig_name"]
        self._validate_object_type_parameters(config)

    def _validate_object_type_parameters(self, config) -> None:
        """Refuse an object-type parameter this assembly type does not accept.

        From the constructor, before anything is registered, for the reason
        'PartFactory._validate_object_type_parameters' gives: the refusal is
        then filed against this one object and enforced, rather than reported
        about an object that goes on being built. An alias and an enrich are let
        through: they stand for another object, whose type is the one asked.
        """
        parameters = config.get("parameters") or {}
        if not isinstance(parameters, dict) or config.get("type") in ("alias", "enrich"):
            return
        for name in sorted(parameters):
            if name in self.POLICED_OBJECT_TYPE_PARAMETERS and name not in self.ACCEPTED_OBJECT_TYPE_PARAMETERS:
                raise factory.ObjectTypeParameterException(
                    self.OBJECT_KIND, config.get("type"), config.get("name"), name
                )

    def _create(self, config) -> None:
        self.assembly = self.OBJECT_CLASS(self.target_project.name, config)
        # What this type contributes, so reading one of them off the assembly
        # applies the type's default (see 'ShapeConfiguration.get_object_type_parameter').
        self.assembly.object_type_parameters = self.ACCEPTED_OBJECT_TYPE_PARAMETERS
        # An exploded view is a picture of the assembly with every item pulled
        # out of what holds it, not one more thing to make: it drops the
        # 'manufacturable' it was declared with or inherited (see
        # 'assembly_explode'). On the object only, never in 'config': that is
        # the declaration a parameterized instance is copied from
        # ('Project.get_object'), so writing it there would leave
        # 'logo;exploded=false' unmanufacturable when 'logo' defaults to true.
        if self.assembly.exploded:
            self.assembly.is_manufacturable = False
        self.assembly.instantiate = lambda assembly_self: self.instantiate(assembly_self)
        self.assembly._prepare = lambda shape_self: self.prepare_shape_async(shape_self)
        self.assembly._subassemblies = lambda assembly_self: self.subassemblies_async(assembly_self)
        self.assembly._implicit_parts = lambda: self.implicit_parts_async()
        self.assembly.implicit_parts_inputs_async = lambda: self.implicit_parts_inputs_async()
        self.assembly.info = lambda: self.info(self.assembly)
        self.assembly.with_ports = self.with_ports
        # Registered once the factory is built, not here (see 'factory._RegisteredOnceBuilt').
        self.register_when_built(self.OBJECT_KIND, self.assembly)

        self.apply_environment_cache_key(self.assembly)
        self.post_create()

    def count_instantiated(self) -> None:
        setattr(self.ctx, self.STATS_INSTANTIATED, getattr(self.ctx, self.STATS_INSTANTIATED) + 1)

    def get_source_object(self, name, params=None):
        """The object of this kind that 'name' refers to, from any package.

        The indirection an alias and an enrich resolve their source through, so
        that a scene alias points at a scene and an assembly alias at an
        assembly rather than both reaching for assemblies.

        A reference this factory's package wrote, so an object another package
        keeps to itself is refused here (see 'partcad.privacy').
        """
        return self.ctx._get_assembly(name, params, referrer=self.project.name)

    async def subassemblies_async(self, assembly) -> list:
        """The assemblies this one places directly, resolved but not built.

        None by default, and that is the answer for most formats: a STEP file,
        a URDF or a mesh holds geometry rather than references to other PartCAD
        objects, so there is nothing to build before it. The formats that do
        reference them override this - an ASSY file's links, and the object an
        alias or an enrich stands for.

        Called through 'Assembly.get_subassemblies_async()', which prepares the
        assembly first: that is what has resolved the references by the time
        this reads them.
        """
        return []

    async def implicit_parts_async(self) -> dict:
        """'{name: config}' of the parts this object makes of its own source file, which nothing declares.

        Empty by default, which is the answer for every format that places
        other objects rather than making parts of its own: an ASSY file, an
        alias, an enrich. A format whose file *is* the parts - a STEP assembly,
        or any 'import:' type - says which, from the very tree its build
        registers them from, so that a listing and a build name every part the
        same way (see 'partcad.implicit_parts').

        Reading the file is allowed here and nothing more: the object is not
        built, and no geometry but what the reader writes for itself is made.
        """
        return {}

    def with_components(self, config: dict) -> dict:
        """'config', the declaration of a part this object makes, with what 'components:' adds to it.

        A file says what its parts are; it does not say everything a package
        wants said of them -- what one is made of, how it is made, the ports it
        connects by, a tolerance, who sells it. ``components: {<name>:
        {...}}`` in the object's declaration says that for the part
        ``<object>/<name>``, without taking the part over (see
        'docs/source/config_assemblies.rst', ``assembly_step``). What it may not
        change is what the part *is* -- its type, its name, the file it is read
        from -- which is the source's. 'properties' are merged one level deep, so
        a material added keeps the density the file states.
        """
        declared = self.config.get(COMPONENTS_KEY)
        if not isinstance(declared, dict):
            return config
        entry = declared.get(config["name"][len(self.implicit_part_prefix()) + 1 :])
        if not isinstance(entry, dict):
            return config
        merged = dict(config)
        for key, value in entry.items():
            if key in FIXED_COMPONENT_KEYS:
                continue
            # A copy: a part is free to write into what it is declared with (a
            # colour it records, say), and that must not reach the object's
            # declaration, which the listing of the package is keyed on.
            value = copy.deepcopy(value)
            if key == "properties" and isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key] = {**merged[key], **value}
            else:
                merged[key] = value
        return merged

    def implicit_part_prefix(self) -> str:
        """What the parts this object makes of its file are named under: '<this>/<element>'.

        The object's own name, parameters and all, by default: a source that is
        a template makes other parts for other values. A format whose source is
        never rendered makes the same parts whatever its instance says, and
        names them after its declaration instead.
        """
        return self.name

    def report_components(self, made) -> None:
        """Say what of 'components:' names no part this object made, or what it may not change.

        'made' is the names of the parts the build registered. Said once, by the
        build, so that listing the package does not repeat it.
        """
        declared = self.config.get(COMPONENTS_KEY)
        if not isinstance(declared, dict):
            return
        made = {name[len(self.implicit_part_prefix()) + 1 :] for name in made}
        for name, entry in declared.items():
            if name not in made:
                pc_logging.warning(
                    "%s: 'components' names '%s', which is no part its file makes (%s)"
                    % (self.name, name, ", ".join(sorted(made)) or "it makes none")
                )
            elif isinstance(entry, dict):
                fixed = sorted(key for key in entry if key in FIXED_COMPONENT_KEYS)
                if fixed:
                    pc_logging.warning(
                        "%s: 'components: %s' cannot change %s: what the part is, is its file's"
                        % (self.name, name, ", ".join("'%s'" % key for key in fixed))
                    )

    def declared_part(self, part_name: str):
        """The part the package itself declares under 'part_name', or None.

        A package that declares one of the names its object makes a part under
        has taken that part over: the object places the package's part, as the
        listing lists it (see 'partcad.implicit_parts'). Created through the
        package's own lookup and not through 'get_part', which would build this
        very object to find it.
        """
        if part_name not in self.project.object_names("part"):
            return None
        return self.project._part_object(part_name)

    async def implicit_parts_inputs_async(self) -> typing.Optional[dict]:
        """What the answer of 'implicit_parts_async' depends on besides the declaration, or None.

        ``{"files": [...], "scripts": [...], "question": {...}}``: the files
        whose *content* decides which parts there are (the source itself, and
        whatever else the reader is known to read), the scripts that read them
        (keyed by their content and the 'CACHE_VERSION' each reports, see
        'code_version'), and anything else that changes the answer. A listing
        of the package is cached under that (see 'partcad.implicit_parts'), so
        what it leaves out is an answer that goes stale. None, the default, is a
        format with nothing to cache - which is every one that makes no parts.
        """
        return None

    def post_create(self) -> None:
        # This is a base class catch-all method
        pass
