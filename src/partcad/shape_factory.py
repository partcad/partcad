#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2024-02-19
#
# Licensed under Apache License, Version 2.0.
#

import typing

from . import code_version, factory, object_hash, sandbox_versions
from . import software as pc_software
from . import telemetry
from .file_factory import FileFactory
from .port import WithPorts

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project
    from .shape import Shape


@telemetry.instrument()
class ShapeFactory(factory.Factory):
    fileFactory: FileFactory | None

    # The Python a factory's sandbox runs, for the factories whose sandbox is
    # fixed rather than resolved from the package's configuration. None means
    # this factory produces its shape without a sandbox at all - an alias, an
    # enrich, an assembly - and so has no environment to cache under.
    PYTHON_SANDBOX_VERSION: str | None = None

    # The wrappers this factory's sandbox runs to produce its shape, by the name
    # 'wrapper.get()' takes. What each of them reports is part of the shape's
    # key (see 'code_versions'), so a factory that runs a wrapper has to name it
    # here; 'tests/partcad/unit/test_code_version.py' holds every factory to
    # that.
    WRAPPERS: tuple[str, ...] = ()

    # The versions of the code that produces the shape in *this* process, for a
    # factory that produces it without any wrapper: '(name, version)' pairs,
    # keyed exactly as a wrapper's 'CACHE_VERSION' is (see 'code_versions').
    # Only 'basic' sketches and parts are built that way (see 'basic_shapes').
    CODE_VERSIONS: tuple[tuple[str, int], ...] = ()

    def __init__(self, ctx: "Context", project: "Project", config) -> None:
        super().__init__()

        self.ctx = ctx
        self.project = project
        self.config = config

        if "manufacturable" not in config:
            config["manufacturable"] = project.is_manufacturable

        if "fileFrom" in config:
            self.fileFactory = factory.instantiate("file", config["fileFrom"], ctx, project, project, config)
        else:
            self.fileFactory = None

        # The software this shape ships with, resolved against the package that
        # *authored* the declaration. Resolved here because this is the only
        # place that knows which package that is: an alias hands its source's
        # configuration on unchanged and an enrich copies it, so by the time a
        # bill of materials reads it there is no telling where a bare 'firmware'
        # was written. Left alone when it is already there, which is what makes
        # a reference survive being handed on (see 'software.RESOLVED_KEY').
        if pc_software.RESOLVED_KEY not in config:
            resolved = pc_software.declared_software_refs(project.name, config)
            if resolved:
                config[pc_software.RESOLVED_KEY] = resolved
                config[pc_software.RESOLVED_BY_KEY] = project.name

        self.with_ports = WithPorts(config["name"], project, config)

    # Whether what this factory makes is another object under another name - an
    # alias, an enrich - whose hash it takes, how it is manufactured included,
    # rather than having one of its own (see 'Shape.take_cache_key_from').
    REFERENCE: bool = False
    # And whether it may say itself how that object is made ('key_on_reference_async').
    RESTATES_MANUFACTURING: bool = False

    async def prepare_shape_async(self, shape: "Shape") -> None:
        """Everything a shape's hash needs before it is read: what 'Shape.prepare_async' runs, once.

        How the shape is manufactured is the same question whatever makes its
        geometry, and is taken in here, first ('object_hash'); the rest is the
        factory's own ('prepare_async').
        """
        if not self.REFERENCE:
            await object_hash.key_on_manufacturing_async(self.ctx, shape)
        await self.prepare_async(shape)

    async def key_on_reference_async(self, shape: "Shape", source: "Shape") -> None:
        """Take the hash of 'source', which 'shape' is another name for, with how it is made here where it says so.

        A reference to a part may state a 'manufacturing:' of its own: the same
        geometry, made another way in this package (see
        'PartFactoryAlias.get_final_config'). It is another object then, and has
        a hash and a cache entry of its own.
        """
        restates = self.RESTATES_MANUFACTURING and bool(
            isinstance(self.config, dict) and self.config.get("manufacturing")
        )
        await shape.take_cache_key_from(source, restates=restates)
        if restates:
            await object_hash.key_on_manufacturing_async(self.ctx, shape, self.config)

    async def prepare_async(self, shape) -> None:
        """Fetch what this shape needs before its cache key can be computed.

        Overridden by the factories that have something to fetch: the file
        factories download whatever 'fileFrom' points at, and the factories
        that reference another object (alias, enrich, compound, assy) resolve
        it, which loads the package holding it. The default is to do nothing -
        a shape defined entirely by its own package has nothing to fetch.
        """
        return None

    def environment_cache_key(self) -> str | None:
        """The environment this factory produces its shape in, or None.

        Every shape built by a sandboxed interpreter belongs to the versions
        that built it, so the environment is part of what it is cached under
        (see Shape.set_environment_cache_key). The default covers the factories
        whose sandbox is a fixed interpreter carrying the stack PartCAD pins;
        the ones that resolve either from configuration - the script types -
        override it.
        """
        if self.PYTHON_SANDBOX_VERSION is None:
            return None
        return sandbox_versions.environment_cache_key(
            "python", self.PYTHON_SANDBOX_VERSION, sandbox_versions.PINNED_REQUIREMENTS
        )

    def code_versions(self) -> str | None:
        """The versions the code producing this shape reports, as one key, or None.

        A shape belongs to the code that made it as much as to what it is made
        of, and the code says when what it makes has changed by raising the
        'CACHE_VERSION' it states (see 'code_version'). Here that is every
        wrapper the factory runs (or the code in this process that stands in for
        one, 'CODE_VERSIONS'), 'transform.py' too when the shape is moved or
        scaled on the way out ('Shape.get_wrapped'), and the repository plugin
        that serves the package, for every object a plugin serves: it built
        them, or said how - with PartCAD's own version for what it gives such
        code ('code_version.PACKAGE_CODE_VERSION'). None when none of them
        states a version, which keeps the key it had before there was such a
        thing.

        A factory whose code is only known once the shape is prepared - a
        partType's script - adds that in its 'prepare_async'.
        """
        names = list(self.WRAPPERS)
        if "offset" in self.config or "scale" in self.config:
            names.append("transform.py")
        versions = [(name, code_version.wrapper(name)) for name in names]
        versions += list(self.CODE_VERSIONS)
        plugin_ref = getattr(self.project, "plugin_ref", None)
        if plugin_ref is not None:
            versions = code_version.package_code(
                versions + [(plugin_ref, getattr(self.project, "plugin_cache_version", 0))]
            )
        return code_version.key(versions)

    def apply_environment_cache_key(self, shape: "Shape") -> None:
        """Stamp the environment, and the code's versions, onto a shape as it is created.

        Called from every shape kind's '_create()', so a factory only has to say
        what its environment is and which wrappers it runs, and never has to
        remember to record either. Must happen before the hash is used, which
        creation time guarantees.
        """
        environment_cache_key = self.environment_cache_key()
        if environment_cache_key is not None:
            shape.set_environment_cache_key(environment_cache_key)
        versions = self.code_versions()
        if versions is not None:
            shape.add_code_versions(versions)

    def info(self, shape: "Shape"):
        """This is the default implementation of the get_info method for factories.

        'Url' is where to read about the object: the one it states itself - a
        vendor's product page, a datasheet - and the package's where it states
        none.
        """
        info: dict = shape.shape_info(self.ctx)
        own_url = shape.config.get("url") if isinstance(shape.config, dict) else None
        if own_url:
            info["Url"] = own_url
        elif "url" in self.project.config_obj and self.project.config_obj["url"] is not None:
            info["Url"] = self.project.config_obj["url"]
        if "importUrl" in self.project.config_obj and self.project.config_obj["importUrl"] is not None:
            info["ImportUrl"] = self.project.config_obj["importUrl"]
        info["Path"] = self.project.name
        return info
