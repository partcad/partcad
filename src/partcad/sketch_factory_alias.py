#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-04-20
#
# Licensed under Apache License, Version 2.0.
#

import copy
import typing

from partcad_utils.utils import format_parameterized_name

from . import logging as pc_logging
from . import reference, telemetry
from .sketch_factory import SketchFactory

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project
    from .shape import Shape


@telemetry.instrument()
class SketchFactoryAlias(SketchFactory):
    REFERENCE = True

    source_sketch_name: str
    source_project_name: typing.Optional[str]
    source: str

    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config):
        with pc_logging.Action("InitAlias", target_project.name, config["name"]):
            super().__init__(ctx, source_project, target_project, config)
            # Complement the config object here if necessary
            self._create(config)

            self.sketch.get_final_config = self.get_final_config
            self.sketch.get_cacheable = self.get_cacheable

            # A reference has no cache key of its own until it has taken the
            # one of the object it points at (see 'prepare_async'), and is not
            # cacheable before that: what it would hash until then is its own
            # 'offset', which identifies nothing.
            self.keyed = False

            # Where this points, by the rules every reference spells it with
            # (see 'partcad.reference'). Recorded on the declaration as well,
            # because 'pc convert' follows the stored configuration rather than
            # the object, and a listing reads its description off it without
            # building anything.
            self.source = reference.source_of(source_project, target_project.name, config, "sketch")
            self.source_project_name, self.source_sketch_name = reference.split(self.source)
            # Parameters handed to an alias are passed on to what it points
            # at. An alias declares no parameters of its own, so it has nothing
            # to apply them to - it is a reference, and a reference to an object
            # with other parameter values is a reference to another instance of
            # it. This is what lets aliases and enriches be chained in any
            # order: the parameters travel down the chain until they reach the
            # object that declares them ('Project.get_object' puts them in
            # 'with' when it parametrizes a reference).
            if config.get("with"):
                self.source_sketch_name = format_parameterized_name(self.source_sketch_name, config["with"])
                self.source = self.source_project_name + ":" + self.source_sketch_name
            config["source_resolved"] = self.source

            self.sketch.desc = config.get("desc") or reference.describe(
                config["type"], target_project.name, self.source
            )

            # pc_logging.debug("Initialized an alias to %s" % self.source)

    async def prepare_async(self, obj: "Shape") -> None:
        """Resolve the source, then prepare it.

        Resolving is the point: the source may live in another package, and
        asking the context for it loads - and so downloads - that package.
        """
        source = self.ctx._get_sketch(self.source, referrer=self.project.name)
        if not source:
            raise Exception(f"The alias source {self.source} is not found")
        await source.prepare_async()

        # What this object is, taken from what it points at: its key, and the
        # properties that describe where the geometry came from. Here rather
        # than in 'instantiate()' because a shape that comes out of the cache
        # is never instantiated, and this is what tells it which entry that is.
        await self.key_on_reference_async(obj, source)
        self.keyed = True
        if source.path:
            obj.path = source.path
        obj.cacheable = source.cacheable and obj.cacheable
        obj.cache_dependencies = copy.copy(source.cache_dependencies)
        obj.cache_dependencies_broken = source.cache_dependencies_broken

    async def instantiate(self, obj: "Shape"):
        with pc_logging.Action("Alias", obj.project_name, f"{obj.name}:{self.source_sketch_name}"):

            source = self.ctx._get_sketch(self.source, referrer=self.project.name)
            if not source:
                pc_logging.error(f"The alias source {self.source} is not found")
                return None

            # Ask the source object to materialize itself, rather than running
            # its factory against this one. The source is a single object, and
            # everything pointing at it - every alias, and so every enrich -
            # has to get the geometry it has rather than build another copy of
            # it. Running the factory here left the source's own '_wrapped'
            # unset, so the next reference to it built it again, and it also
            # skipped the source's cache entry, which is the only one there is:
            # a reference is not cacheable in its own right.
            #
            # This object then wraps what came back in its own name and applies
            # its own 'offset'/'scale' to it, which is what 'get_wrapped()'
            # does with whatever a factory returns.
            wrapped = await source.get_wrapped(self.ctx)
            # The pieces a compound reports separately from its own shape,
            # which the source resolved along with it...
            obj.components = copy.copy(source.components)
            # ...and, for the same reason, whatever the source recorded about
            # the geometry while building it: how big it is and what its drawing
            # said, which an alias to it answers identically because it is the
            # same geometry (see 'Shape.take_side_data_from').
            obj.take_side_data_from(source)
            return wrapped

    def get_final_config(self):
        """The declaration this reference resolves to.

        The source's, whole. The part and assembly references resolve one thing
        of their own on the way through - the purchasing record, which a
        reference may restate (see 'PartFactoryAlias.get_final_config') - and
        there is deliberately no counterpart here: the schema gives 'vendor' and
        'sku' to parts and assemblies alone, so a sketch has nothing to restate.
        """
        source = self.ctx._get_sketch(self.source, referrer=self.project.name)
        if not source:
            raise Exception(f"The alias source {self.source} is not found")
        return source.get_final_config()

    def get_cacheable(self) -> bool:
        # Cacheable once it knows which entry it shares: a reference keys on
        # the object it points at, and has nothing to be looked up or stored
        # under before it has resolved it (see 'prepare_async'). What it says
        # about itself still applies - 'cache: false' on a reference is the
        # user asking for this object not to be cached.
        obj = self.sketch
        return self.keyed and obj.cacheable and not obj.get_cache_dependencies_broken()
