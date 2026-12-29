#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Any object type that is somebody else's file format, read by a plugin.

This is one factory for every ``import:`` type there is or ever will be -- the
three PartCAD ships (see 'builtin/import/'), and any a package supplies. Which
format it is reading is not a fact about this module: it is the declaration the
object's ``type:`` names, which says what the reader script is, what sandbox it
needs, which object kinds it may produce, and how to word what it could not
keep.

There used to be one of these per format -- 'assembly_factory_urdf',
'assembly_factory_mjcf', 'scene_factory_world' -- and they were the same file
three times over. Everything below the reader is format-independent: run it in
a sandbox, walk the tree of placed shapes it returns, register a part for each
leaf, report what was dropped. Only the reader knows XML. So the reader became
a plugin and this is what is left, which is also what makes a *new* format a
package rather than a patch to PartCAD.

**What the tree means.** A node is either an assembly (children under
``links``) or a part, and a part names the *file* its geometry is read from
rather than carrying geometry: the part factory for that file's own format
reads it afterwards, in its own runtime. So a mesh a URDF or an MJCF references
is never copied or rewritten, and what the source said about where it sits
stays a location in the tree instead of being baked into new geometry. Only a
format's primitives -- a box, a cylinder, a sphere -- have no file to name, and
the reader writes those out itself.

**Parts are registered in memory, not declared.** ``<object>/<node>`` is the
name each becomes, and the source file is what declares them, not
``partcad.yaml`` -- which is why 'Project.get_part' builds the owning object
when it is handed one of these names.

**Reading is not running.** An MJCF model is read here with the standard
library's XML parser and no MuJoCo; a URDF needs no ROS. Running a model is a
different thing entirely and is what a simulation plugin does (see
'partcad.simulation'). That is why the same package declares both and why
neither implies the other.
"""

import asyncio
import hashlib
import json
import os
import threading
import typing

from partcad_utils.parameters import parameter_value

from . import joint as pc_joint
from . import logging as pc_logging
from . import output, records, request_paths, shape_envelope, source_key, telemetry, wrapper
from .assembly import AssemblyChild
from .assembly_factory_file import AssemblyFactoryFile
from .cache_hash import file_digest
from .file_source import BinarySourceFile
from .geom import Location
from .part_config import PartConfiguration
from .process_crash import describe_exit_code
from .scene_factory import SceneFactoryMixin

if typing.TYPE_CHECKING:
    from .assembly import Assembly
    from .context import Context
    from .output import Implementation
    from .project import Project
    from .shape import Shape

# What a node of the reader's tree may say about the shape it becomes. A reader
# speaks its own format's vocabulary and keeps these side by side; a PartCAD
# configuration groups them under 'properties:', which is where every consumer
# of a shape - the export above all - looks for them.
NODE_PROPERTIES = ("physics", "material", "color")


def node_properties(node):
    """The 'properties:' section for one node of the reader's tree."""
    return {key: node[key] for key in NODE_PROPERTIES if node.get(key)}


def node_ports(node) -> dict:
    """The 'ports:' section for one part node of the reader's tree: '{name: [[x, y, z], [ax, ay, az], angle]}'.

    A reader states the ports of the part a node becomes, in the part's own
    frame, under 'ports'. One whose location is not three entries is not one.
    """
    ports = node.get("ports")
    if not isinstance(ports, dict):
        return {}
    return {
        str(name): [list(location[0]), list(location[1]), location[2]]
        for name, location in ports.items()
        if isinstance(location, (list, tuple)) and len(location) == 3
    }


def _part_nodes(nodes):
    """Every part node under 'nodes', depth first, in the order 'handle_node' reaches them.

    A function rather than a method: 'telemetry.instrument' wraps every method
    of the factory, and a generator is no span.
    """
    for node in nodes or []:
        if node.get("type") == "assembly":
            yield from _part_nodes(node.get("links"))
        else:
            yield node


def _files_exist(root) -> bool:
    """Whether every file the reader's tree names - what it places and what it does not - is still on disk."""
    if not isinstance(root, dict):
        return True
    nodes = list(_part_nodes(root.get("links"))) + list(root.get("parts") or [])
    return all(not node.get("part_file") or os.path.exists(node["part_file"]) for node in nodes)


class ImportedTypeError(Exception):
    """Nothing declares an 'import:' type by this name.

    Which is to say: an ordinary unknown type. 'factory.instantiate()' catches
    it and raises its own 'UnknownTypeException', whose message lists what this
    PartCAD does support - a better answer than anything here could give.
    """


class ImportedKindError(ImportedTypeError):
    """A type is declared, but not for the kind it was declared as.

    Worth its own message, unlike the case above: the package named something
    real and put it in the wrong section, and saying which section it belongs
    in is more use than a list of every type there is.
    """


async def run_reader_async(ctx: "Context", impl, request: dict, noun: typing.Optional[str] = None) -> dict:
    """Run the 'import:' reader 'impl' in its sandbox on 'request', and return what it answered.

    'request' is what the reader is handed (see 'wrappers/wrapper_import.py'):
    the file, the directory it was declared in, the folder to write into, and
    the reader's parameters. The script and the reader's package's cache
    directory are added here. Raises when the reader fails; 'noun' is what the
    message calls what it was reading.
    """
    noun = noun or impl.config.get("noun") or impl.format_name
    script = await output.materialize_script(ctx, impl)
    request = dict(request)
    request[output.SCRIPT_KEY] = os.path.abspath(script)
    # Where the reader's package keeps what it fetches for itself, as a
    # partType's script and an output implementation are told (see
    # 'output.package_cache_dir'): a reader that converts through a program
    # pip cannot install downloads it once, not once per object.
    request.setdefault("cache_dir", output.package_cache_dir(ctx, impl.project))
    request.setdefault("search_paths", [])
    # The object's own parameters, which a file read with no object of its own
    # behind it ('pc import') has none of: every reader finds the key.
    request.setdefault(output.IMPORT_PARAMETERS_KEY, {})

    # The sandbox image is the implementing package's too, for the reason it
    # is an output implementation's: what a reader needs to run is known to
    # whoever wrote it, and the package declaring the object never heard of it.
    runtime = ctx.get_python_runtime(
        version=impl.python_version(), image=impl.docker_image, **output.gpu_argument(impl)
    )
    # In a layer over the sandbox's own environment, as an output
    # implementation's are (see 'Shape._run_implementation_locked').
    session = runtime.get_session("%s:%s" % (impl.section, impl.format_name))
    output.use_index_urls(runtime, session, impl.python_index_urls)
    await runtime.prepare_for_package(impl.project, session=session)
    # Installed one at a time, not with asyncio.gather(): the order a
    # package declares its requirements in is part of what it declared.
    for dep in impl.python_requirements:
        await runtime.ensure_async(dep, session=session)

    # Every path the request names goes on the command line too, which is
    # what a sandbox that is sent files rather than sharing them sends and
    # rewrites; the request it cannot rewrite (see 'request_paths'). The
    # primitives a reader writes come back from the folder it writes them
    # into, which the tree then names.
    command = request_paths.carry(
        [wrapper.get("import.py"), os.path.abspath(impl.project.config_dir)],
        request,
        ("source_file", "base_dir", "output_folder", "search_paths", output.SCRIPT_KEY),
    )
    # Held while the reader writes into it ('records.held_output'): the
    # reader is somebody else's code, and what the tree names in a folder
    # something else took the place of is no primitive of this file's.
    with records.held_output(request["output_folder"]) as held:
        exitcode, response_serialized, errors = await runtime.run_async(
            command,
            shape_envelope.serialize(request),
            session=session,
            **request_paths.written(runtime, request["output_folder"]),
        )
        if not held.still_there():
            raise records.replaced(held, "what the %s's reader generated" % noun)
    # Only on a non-zero exit; see the note in 'partcad.simulation'. The
    # runtime clears stderr for a run it forgave, but decides that before
    # normalizing the Windows fault codes, so stderr alone is not a failure.
    if exitcode != 0:
        errors = errors or "reading the %s failed: %s" % (noun, describe_exit_code(exitcode))
        pc_logging.error(errors)
        raise Exception(errors)

    result = shape_envelope.deserialize(response_serialized)
    if not result.get("success", False):
        raise Exception(result.get("exception") or "reading the %s failed" % noun)
    return result


@telemetry.instrument()
class AssemblyFactoryImported(AssemblyFactoryFile):
    # 'OBJECT_KIND' - 'assembly' here, 'scene' under the mixin below - is
    # inherited from 'AssemblyFactory' and is what decides both which kind this
    # produces and which kind the declaration has to say it can produce.

    WRAPPERS = ("import.py",)
    # Set below, once the binary variant exists.
    BINARY_VARIANT: typing.ClassVar[type["AssemblyFactoryImported"]]

    @classmethod
    def create(cls, ctx: "Context", source_project: "Project", target_project: "Project", config):
        """Build an object of this 'import:' type, with the class its declaration calls for.

        This class for a format whose files are text, and so templates; its
        binary variant ('<cls>Binary', a 'BinarySourceFile') for a format the
        declaration says is bytes with 'binary: true'. Decided here, by what
        the declaration says, so that no file is ever opened to find out -- and
        the declaration is resolved once, here, and handed to the constructor.

        A type nothing declares reaches the constructor with no declaration,
        which raises the 'ImportedTypeError' the caller already handles.
        """
        impl = output.import_declaration(ctx, target_project, config.get("type"))
        factory_class = cls
        if impl is not None and output.as_flag(impl.config.get(output.IMPORT_BINARY_KEY)):
            factory_class = cls.BINARY_VARIANT
        return factory_class(ctx, source_project, target_project, config, impl=impl)

    def __init__(
        self,
        ctx: "Context",
        source_project: "Project",
        target_project: "Project",
        config,
        impl: typing.Optional["Implementation"] = None,
    ):
        impl = impl if impl is not None else output.import_declaration(ctx, target_project, config.get("type"))
        if impl is None:
            raise ImportedTypeError(
                "no 'import:' section declares the object type '%s'" % config.get("type"),
            )
        self.impl = impl
        kinds = output.import_kinds(self.impl)
        if self.OBJECT_KIND not in kinds:
            raise ImportedKindError(
                "the object type '%s' reads %s, so it cannot be declared as %s"
                % (
                    config.get("type"),
                    " or ".join("a %s" % kind for kind in kinds),
                    "an assembly" if self.OBJECT_KIND == "assembly" else "a scene",
                )
            )
        # What one of these is called in a log line. The declaration's word for
        # it, because 'reading the model' and 'reading the world' are what the
        # formats call themselves.
        self.noun = self.impl.config.get("noun") or self.impl.format_name
        self.dropped_labels = self.impl.config.get("dropped") or {}
        # Whether every part the reader registers is a solid, so that one that
        # is not fails rather than being built with a warning: what a reader
        # that converts bodies out of a native CAD format declares, where such a
        # part is one it read wrongly (see 'Shape._accepted_as_solid').
        self.solid_required = output.as_flag(self.impl.config.get(output.REQUIRE_SOLID_KEY), output.REQUIRE_SOLID_KEY)

        # One extension, or several for a format stored under more than one
        # (glTF's '.gltf' and '.glb'): see 'SourceFile.locate_source'.
        declared = self.impl.extension(self.impl.format_name)
        if isinstance(declared, (list, tuple)):
            extension = tuple("." + str(each).lstrip(".") for each in declared)
        else:
            extension = "." + str(declared).lstrip(".")
        with pc_logging.Action("Init:" + self.impl.format_name, source_project.name, config["name"]):
            super().__init__(ctx, source_project, target_project, config, extension=extension)
            self._create(config)
            # Which parts the file resolves to is only known once it is read, so
            # the dependency set cannot be hashed up front - the same reason the
            # ASSY factory marks itself this way.
            self.assembly.cache_dependencies_broken = True
            for dep in self.config.get("dependencies", []):
                self.assembly.cache_dependencies.append(os.path.join(self.project.config_dir, dep))
            # What a caller holds is the object, so it is what points back here.
            # 'pc convert' needs the per-node data, which only this factory has.
            self.assembly.import_factory = self
            # node name -> the Part registered for it.
            self._parts = {}
            # source element -> what it resolved to. See 'link_item'.
            self._items = {}
            # What the last read found: 'pc info' reports it and 'pc convert'
            # builds the ASSY file out of it.
            self.import_info = {}
            # What the last read of the file answered, with what it was read
            # from, so that listing the package and building the object read an
            # unchanged file once between them (see '_read_once_async').
            self._read = None
            self._read_lock = threading.Lock()
            self._reading = None

    def instantiate(self, assembly: "Assembly"):
        asyncio.run(self.instantiate_async(assembly))

    async def instantiate_async(self, assembly: "Assembly"):
        await super().instantiate(assembly)

        with pc_logging.Action(self.impl.format_name.upper(), assembly.project_name, assembly.name):
            result = await self._read_once_async()
            self._report(result)

            root = result["root"]
            await self.handle_node_list(assembly, root.get("links") or [])
            # Geometry the tree does not place: a link's visual shapes when it
            # was built from its collision geometry, and the other way round.
            # They are parts like any other - inspectable and exportable - they
            # are just not part of this static configuration.
            for node in root.get("parts") or []:
                self.part_for(node)
            self.report_components(part.name for part in self._parts.values())

            if not assembly.children:
                pc_logging.warning("%s is empty" % self.OBJECT_KIND.capitalize())

            self.count_instantiated()

    async def read_async(self):
        """Read the file and return the reader's full result.

        Public because ``pc convert`` needs the whole tree, not just the
        children the object is built from.
        """
        result = await self._read_once_async()
        self._report(result)
        return result

    def _read_key(self) -> tuple:
        """What a read of the file is a read of: the file as the reader is handed it, and what the object adds.

        The rendered source by content, the declared dependencies by content,
        the reader parameters the object gives, the object's own parameters
        (which a file that is no template does not change with), and PartCAD's
        own wrappers by source: a process lives on while a checkout's wrappers
        are edited, and what they would read now is not what they read then.
        """
        files = [self.rendered_source()] + [
            os.path.join(self.project.config_dir, dep) for dep in self.config.get("dependencies") or []
        ]
        digests = tuple(file_digest(path) if os.path.exists(path) else None for path in files)
        return digests + (
            repr(sorted(self._declared_parameters().items())),
            json.dumps(self._parameter_values(), sort_keys=True, default=str),
            source_key.wrappers_key(),
        )

    async def _read_once_async(self):
        """'_read_async', once for as long as what it reads is unchanged.

        For the reasons 'AssemblyFactoryStep._read_once_async' gives: a listing
        and a build are often one after the other in one process, and two at
        once would have the reader rewriting files the other is reading. A
        failed read is the failure of whoever was waiting on it for the same
        question too.
        """
        await self.download_file_async(self.assembly)
        # The reader too, by content: a package's own reader edited under a
        # process that lives on reads something else.
        script = await output.materialize_script(self.ctx, self.impl)
        while True:
            key = self._read_key() + (file_digest(script) if os.path.exists(script) else None,)
            with self._read_lock:
                # Reused only while the files it names are there: a state
                # directory can be cleared under a process that lives on.
                if self._read is not None and self._read[0] == key and _files_exist(self._read[1].get("root")):
                    return self._read[1]
                reading = self._reading
                if reading is None:
                    # This read writes over the files the last one named, and
                    # may fail part way through doing it: what the last one
                    # found is not to be used again, from now on.
                    self._read = None
                    self._reading = done = threading.Event()
                    done.key = key  # pyright: ignore[reportAttributeAccessIssue]
            if reading is not None:
                while not reading.is_set():
                    await asyncio.sleep(0.01)
                # A read of the same question that failed failed for whoever was
                # waiting on it too. One of another question - a reader edited
                # while it ran - is not this one's.
                if getattr(reading, "error", None) is not None and getattr(reading, "key", None) == key:
                    raise reading.error  # pyright: ignore[reportAttributeAccessIssue]
                continue
            try:
                found = await self._read_async()
                with self._read_lock:
                    self._read = (key, found)
                return found
            except Exception as e:
                done.error = e  # pyright: ignore[reportAttributeAccessIssue]
                raise
            finally:
                with self._read_lock:
                    self._reading = None
                done.set()

    async def implicit_parts_async(self) -> dict:
        """'{name: config}' of the part each node of the reader's tree becomes (see 'AssemblyFactory').

        From the tree a build registers them from: what it places, then the
        geometry it does not place ('parts'), each named and described by its
        first node, as 'part_for' keys them.
        """
        root = (await self._read_once_async()).get("root") or {}
        parts = {}
        seen = set()
        for node in list(_part_nodes(root.get("links"))) + list(root.get("parts") or []):
            if node.get("name") in seen or not node.get("part_file"):
                continue
            seen.add(node.get("name"))
            config = self._part_config(node)
            parts[config["name"]] = config
        return parts

    async def implicit_parts_inputs_async(self):
        """The file as the reader is handed it, what the object declares it depends on, and the reader.

        The reader script by content and by the version it reports, its
        declaration (which says what its parameters default to and what it is
        allowed to produce), the reader parameters this object gives it and the
        object's own parameters, where it has any. The files a reader opens
        beside its source - the meshes a URDF names, the buffers of a '.gltf' -
        are not keyed: what a part is called is in the source, and a mesh that
        changed changes the part, not its name.
        """
        script = await output.materialize_script(self.ctx, self.impl)
        return {
            "files": [self.rendered_source()]
            + [os.path.join(self.project.config_dir, dep) for dep in self.config.get("dependencies") or []],
            "scripts": [os.path.abspath(script), wrapper.get("import.py"), __file__],
            "question": {
                "reader": "%s:%s" % (self.impl.project.name if self.impl.project else "", self.impl.format_name),
                "declaration": {
                    key: value for key, value in (self.impl.config or {}).items() if key not in ("desc", "docs")
                },
                "parameters": self._declared_parameters(),
                **self._parameters_question(),
                "kind": self.OBJECT_KIND,
                # PartCAD's own wrappers by source, as a wrapper run is keyed:
                # the reader runs under 'wrapper_import', which imports them.
                "wrappers": source_key.wrappers_key(),
            },
        }

    def link_item(self, link_name):
        """What one element of the source resolved to: a part, or a sub-assembly.

        Only populated once the object has been built. ``pc convert -t assy``
        uses it to render one mesh per source element whatever that element is
        made of.
        """
        return self._items.get(link_name)

    async def _read_async(self):
        """Run the reader in a sandbox and return its data tree."""
        request = {
            # The file an object is declared by is a Jinja2 template like every
            # other, so what is parsed is the *rendered* file - which is the
            # file itself unless the template said something. 'base_dir' is the
            # directory the package declared it in, and is what the meshes and
            # included files it names are still resolved against.
            "source_file": os.path.abspath(self.rendered_source()),
            "base_dir": os.path.dirname(os.path.abspath(self.path)),
            "output_folder": self._generated_dir(),
            "kind": self.OBJECT_KIND,
            "object_name": self.name,
            "search_paths": self._search_paths(),
        }
        # Every parameter the declaration carries, then whatever the object
        # itself said about them: a package tunes a reader per object (a
        # 'strict', an 'ignoreCollision') the same way it tunes an exporter.
        request.update(self.impl.parameters)
        request.update(self._declared_parameters())
        # And the object's own parameters, at the values it is built with: what
        # a reader of a format that is no template - a script a program runs,
        # a file it fills in - sets them with.
        request[output.IMPORT_PARAMETERS_KEY] = self._parameter_values()
        return await run_reader_async(self.ctx, self.impl, request, self.noun)

    # What an object may call the extra roots it wants references resolved
    # against. One meaning, three spellings: 'package://' is what a URDF says
    # and 'model://' is what SDFormat says, so each format's users named the
    # setting after their own scheme long before there was one reader.
    SEARCH_PATH_KEYS = ("searchPaths", "packagePaths", "modelPaths")

    def _search_paths(self):
        """Roots to resolve the file's own references against.

        The package directory and the source file's own directory, plus whatever
        the object names. Outside a ROS workspace or a Gazebo installation there
        is no ROS_PACKAGE_PATH and no model database to consult, so this is what
        a standalone file gets.
        """
        paths = [self.project.config_dir, os.path.dirname(os.path.abspath(self.path))]
        for key in self.SEARCH_PATH_KEYS:
            for extra in self.config.get(key) or []:
                paths.append(extra if os.path.isabs(extra) else os.path.join(self.project.config_dir, extra))
        return paths

    def _declared_parameters(self):
        """What the object's own declaration says about the reader's parameters.

        Only the ones the reader has: an object's configuration carries a great
        deal that is not a reader parameter ('name', 'type', 'path', 'desc'),
        and handing all of it over would let a key of PartCAD's own quietly
        become one of the format's.
        """
        return {key: self.config[key] for key in self.impl.parameters if key in self.config}

    def _parameter_values(self) -> dict:
        """'{name: value}' of the object's own parameters: what its reader is handed as 'request["parameters"]'.

        What a partType's script is handed under the same key (see
        'TypeWrapperFactory.type_request'): every parameter the object
        declares, at the value it is built with -- its default, overridden by
        the configuration, by '--extra_param' and by the values its name gives
        ('//package:assembly;length=96'). A template is rendered with the same
        values ('template_params'); a reader of a file that is none, a binary
        one above all, has no other way to them.
        """
        return {name: parameter_value(param) for name, param in (self.config.get("parameters") or {}).items()}

    def _parameters_question(self) -> dict:
        """What a key of what is read from the file adds for the object's own parameters: nothing, without any.

        Not in a key at all when there are none, so that a declaration without
        parameters is keyed as it was before readers were handed them.
        """
        values = self._parameter_values()
        return {"objectParameters": values} if values else {}

    def _generated_dir(self):
        """Where geometry generated for a primitive is written.

        Under PartCAD's own state directory rather than inside the package: a
        shape built from a primitive is derived data, and instantiating an
        object should not drop files into the user's source tree. ``pc convert
        -t assy`` is the command that deliberately materializes them into the
        package.

        One directory per declaration, and per instance of one: the file, what
        its template is rendered with (the object's name and parameters), the
        reader parameters it gives, and the object's parameters, which its
        reader is handed whether the file is a template or not. A reader names
        what it writes after the file's elements, not after its parameters, so
        two declarations of one URDF, one of them 'ignoreCollision', would
        otherwise write the same paths with different geometry - and each would
        go on reading what the other wrote. Not one per content: a file that is edited is read into the
        directory it was read into before, not into one more.
        """
        question = {
            "source": os.path.abspath(self.path),
            "reader": self._declared_parameters(),
            **self._parameters_question(),
        }
        if self.TEMPLATE:
            question["template"] = self.template_params()
        digest = hashlib.sha256(json.dumps(question, sort_keys=True, default=str).encode()).hexdigest()[:16]
        return os.path.join(self.ctx.user_config.internal_state_dir, self.impl.format_name, digest)

    def info(self, shape: "Shape"):
        """The usual shape info, plus what the file said and what was dropped.

        The file is read here when it has not been read yet. Asking for a
        shape's info does not necessarily build it - its geometry may come
        straight from the cache - and then none of what follows would have
        anything to report, so 'pc info' would say less about an imported
        object the more often it had been used.

        What is reported *about the format* is the reader's own 'info' block,
        display-ready and in the format's vocabulary: PartCAD has no business
        deciding that a URDF's root link is interesting and an MJCF's timestep
        is not. The one thing the core words itself is 'dropped', because the
        reader counts and the declaration names.
        """
        info = super().info(shape)
        if not self.import_info:
            self._read_for_info()
        for key, value in (self.import_info.get("info") or {}).items():
            if value not in (None, "", [], {}):
                info[key] = value
        dropped = self.import_info.get("dropped") or {}
        if dropped:
            info["Dropped"] = {self.dropped_labels.get(key, key): count for key, count in sorted(dropped.items())}
        joints = self.joints_info()
        if joints:
            info["Joints"] = joints
        return info

    def joints_info(self) -> dict:
        """The joints the file states, as 'pc info' shows an ASSY assembly's, without building anything."""
        joints = {}
        for node in (self.import_info.get("root") or {}).get("links") or []:
            attachment = self.attachment(node) if isinstance(node, dict) else {}
            joint = attachment.get("joint")
            if joint is not None:
                joints[joint.name] = joint.info()
        return joints

    def _read_for_info(self):
        """Read the file just to populate 'import_info', reporting rather than raising.

        Driven with 'asyncio.run()' on the calling thread. Its one caller,
        'info()', is synchronous and is reached synchronously -- the daemon's
        'info' and 'info.object' operations are ordinary handlers -- so there is
        no loop here to collide with, and a thread of its own would be invisible
        to 'threads_max'.

        A file that cannot be read is a problem for building the object, not for
        describing it, so it is logged and the rest of the info still shows.
        """
        try:
            self._report(asyncio.run(self._read_once_async()))
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.error("%s: could not read the %s: %s" % (self.name, self.noun, e))

    def _report(self, result):
        """Record and log the reader's complaints and what could not be kept."""
        # Everything the reader said, not a chosen few keys: what is interesting
        # about a format is the format's business, and 'pc convert' reads the
        # per-node data straight out of here.
        self.import_info = {key: value for key, value in result.items() if key not in ("success", "exception")}

        for warning in self.import_info.get("warnings") or []:
            pc_logging.warning("%s: %s" % (self.name, warning))

        dropped = self.import_info.get("dropped") or {}
        if dropped:
            described = ", ".join(
                "%s: %d" % (self.dropped_labels.get(key, key), count) for key, count in sorted(dropped.items())
            )
            pc_logging.info(
                "%s: a PartCAD %s cannot hold all of what this %s says; dropped %s"
                % (self.name, self.OBJECT_KIND, self.noun, described)
            )

    async def handle_node_list(self, assembly: "Assembly", nodes):
        for node in nodes:
            child = await self.handle_node(assembly, node)
            if child is not None:
                assembly.children.append(child)

    async def handle_node(self, assembly: "Assembly", node):
        """Turn one node of the reader's tree into an AssemblyChild."""
        name = node.get("name")
        location = Location(node["location"]) if node.get("location") else Location()

        if node["type"] == "assembly":
            config = {
                "name": "%s:%s" % (self.name, name),
                "child": True,
                "cache": self.ctx.user_config.cache,
                "cache_dependencies_ignore": self.ctx.user_config.cache_dependencies_ignore,
            }
            # A sub-assembly that *is* a source element carries what that
            # element said about itself, so the export finds it where it
            # expects to.
            properties = node_properties(node)
            if properties:
                config[shape_envelope.KEY_PROPERTIES] = properties
            item = self.OBJECT_CLASS(assembly.project_name, config)
            # Keep it uncacheable before the parts info is in the hashing context
            item.cacheable = False
            item.instantiate = lambda _self: True
            await self.handle_node_list(item, node.get("links") or [])
            if not item.children:
                return None
            # A sub-assembly the reader says is one part as well (an IFC
            # element of several bodies, see 'import_ifc.py'): registered under
            # its own name for the few that are wanted whole, placed nowhere
            # and listed nowhere.
            if node.get("part_file"):
                self.part_for(dict(node, type="part"))
        else:
            item = self.part_for(node)
            if item is None:
                return None

        if node.get("link") and node["link"] not in self._items:
            self._items[node["link"]] = item

        return AssemblyChild(item, name, location, **self.attachment(node))

    def attachment(self, node) -> dict:
        """What holds one node to its siblings: its joint, or the sibling it is welded to.

        A reader that knows its format's joints states each on the node it
        moves - its name, the two links by name, and the steps from the
        parent's node to the child's in the form a joint travels to an exporter
        in ('partcad.joint.Joint.to_envelope') - so that the object is a
        mechanism as it is read, without converting it. A node on a joint that
        keeps no freedom names its parent under 'attached' instead: rigidly
        attached, and to that sibling's body when it moves. Nothing here knows
        any format; a reader that states neither is a rigid arrangement, as an
        imported object always was. A scene keeps neither, since every element
        of a scene is a body of its own.
        """
        if self.OBJECT_KIND != "assembly":
            return {}
        record = node.get(shape_envelope.KEY_JOINT)
        if isinstance(record, dict) and any(
            isinstance(step, dict) and step.get("type") == "free" for step in record.get("steps") or []
        ):
            return {"joint": pc_joint.Joint.from_envelope(record)}
        attached = node.get(shape_envelope.KEY_ATTACHED)
        return {"attached": attached} if isinstance(attached, str) and attached else {}

    def part_name(self, node_name):
        """The package-wide name of the part one node becomes.

        ``<object>/<element>`` for an element that is one shape, and
        ``<object>/<element>/<name or index>`` for one of several.
        """
        return "%s/%s" % (self.name, node_name)

    def _part_config(self, node) -> dict:
        """The declaration of the part one node becomes, as it is registered.

        Shared by the build ('part_for') and the listing
        ('implicit_parts_async'), so that what a package lists is what it then
        makes.
        """
        node_name = node["name"]
        part_name = self.part_name(node_name)
        part_file = os.path.abspath(node["part_file"])
        scale = float(node.get("scale") or 1.0)
        noun = node.get("element_noun") or "Element"
        config = {
            "type": node["part_type"],
            "name": part_name,
            "orig_name": part_name,
            "path": part_file,
            "desc": "%s '%s' of the %s %s '%s'"
            % (
                noun[:1].upper() + noun[1:],
                node.get("link") or node.get("body") or node_name,
                self.impl.format_name.upper(),
                self.OBJECT_KIND,
                self.name,
            ),
        }
        # What the file says the element is, where the reader says so
        # ('part_desc'): that describes the part better than where it is.
        if isinstance(node.get("part_desc"), str) and node["part_desc"].strip():
            config["desc"] = node["part_desc"].strip()
        # The ports the file gives the element, in the part's own frame, as a
        # part declares them: a format that connects its elements through named
        # points (IFC's ports) states them on the node.
        ports = node_ports(node)
        if ports:
            config["ports"] = ports
        # A format that states mesh coordinates in anything but millimetres has
        # the reader reduce its own units and the asset's own scale to a single
        # factor, which is 1.0 for the millimetre meshes PartCAD writes.
        if abs(scale - 1.0) > 1e-9:
            config["scale"] = scale
        properties = node_properties(node)
        if properties:
            config[shape_envelope.KEY_PROPERTIES] = properties
        # Which of what the file holds the part is, where one file is several
        # parts (an IFC element's bodies, see 'import_ifc.py'): the values the
        # part type is built with, declared as a part declares them.
        parameters = node.get("part_parameters")
        if isinstance(parameters, dict) and parameters:
            config["parameters"] = parameters
        return self.with_components(config)

    def part_for(self, node):
        """The Part for one node, registering it on first use."""
        node_name = node["name"]
        if node_name in self._parts:
            return self._parts[node_name]

        config = self._part_config(node)
        part_name = config["name"]
        part_file = config["path"]
        full_name = "%s:%s" % (self.project.name, part_name)
        config = PartConfiguration.normalize(part_name, config, full_name, self.ctx.user_config)
        try:
            # A part the package declares itself is its own declaration's to hold to
            # being a solid, not this reader's: it can be had without this object,
            # and is one part, under one key, either way.
            part = self.declared_part(part_name) or self.project.materialize_part_by_config(
                config, solid_required=self.solid_required
            )
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.error("%s: failed to add the part '%s': %s" % (self.name, part_name, e))
            return None

        if part is None:
            pc_logging.error("%s: the part '%s' failed to instantiate" % (self.name, part_name))
            return None
        # On a list of its own, and not on the one the assembly's key takes its
        # files from: this is a build, and it may come before the key is asked
        # for as well as after. The part files are made out of the assembly's
        # own, which is in the key already.
        self.assembly.cache_dependencies = [*self.assembly.cache_dependencies, part_file]
        self._parts[node_name] = part
        return part


@telemetry.instrument()
class SceneFactoryImported(SceneFactoryMixin, AssemblyFactoryImported):
    """The same reader, producing a scene.

    Which of the two a given file becomes is decided by the section that
    declares it, exactly as it is for an ASSY file: a model in ``assemblies:``
    is a product, one in ``scenes:`` is an arrangement of things. A format used
    for only one of them says so with ``kinds:`` in its declaration, and
    declaring it in the other section is then an error rather than a tree that
    comes out surprising.

    Everything that makes it a scene - the kind, the class, the counters - comes
    from 'SceneFactoryMixin', which is mixed in ahead of the factory so its
    values win.
    """


@telemetry.instrument()
class AssemblyFactoryImportedBinary(BinarySourceFile, AssemblyFactoryImported):
    """An assembly read from a binary file: its reader is handed the file as it is, never rendered."""


@telemetry.instrument()
class SceneFactoryImportedBinary(BinarySourceFile, SceneFactoryImported):
    """A scene read from a binary file: its reader is handed the file as it is, never rendered."""


# Set after the fact because each variant is a subclass of what points at it.
AssemblyFactoryImported.BINARY_VARIANT = AssemblyFactoryImportedBinary
SceneFactoryImported.BINARY_VARIANT = SceneFactoryImportedBinary
