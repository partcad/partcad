#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The 'step' assembly type: a STEP assembly used directly as a PartCAD assembly.

A STEP file that carries an assembly structure already says what a PartCAD
assembly says: a tree of named components, each placed by a transform. Read it
and the result is the very same in-memory representation an ASSY file produces -
a tree of 'Assembly'/'AssemblyChild' objects wrapping 'Part's - so everything
downstream (rendering, export, BoM, inspection, caching) treats a STEP assembly
and an ASSY assembly identically.

Every component becomes one part, registered into the package as
``<assembly name>/<component name>``. Those parts are ordinary parts: they can
be inspected, rendered and exported on their own. They are not declared in
``partcad.yaml`` - the STEP file is what declares them - so a package resolves
such a name by building the assembly that owns it first (see
``Project._derived_part_owner``).

The reading is done by wrapper_import_assy inside a python sandbox, through
assembly_step_reader: STEP-CAF is OCCT, which the core process never loads. What
comes back here is plain data plus one STEP file per distinct shape, written
under PartCAD's own state directory.

A file that states how its parts move -- AP242's kinematics, ISO 10303-105 --
is a mechanism when it is used this way too, and is the same one 'pc import
assembly' writes: 'partcad.step_mechanism' lays it out for both. Each link is a
sub-assembly here, holding its parts where the file draws them, and each pair a
joint between two of them, stated on the child the way a reader of any other
format states one ('Joint.from_envelope'), so that an exporter -- URDF, MJCF,
SDFormat -- finds the joints, their ranges and where they start without an
'.assy' ever being written. A link no pair places is welded to the link it is
found in, and the ground and whatever no link holds to the assembly.

What the file says each product is (its PRODUCT's description) is the
description of the part made of it, and the root product's the assembly's,
unless 'partcad.yaml' gives it one.

This is the standing half of reading a STEP assembly. 'pc import assembly' is
the one-shot half: it runs the same reader but writes the parts and an '.assy'
file into the package, after which the package owns them and the STEP file is no
longer consulted. Declare 'type: step' when the STEP file is to stay the source
of truth (a vendor's file, one that is regenerated, one pulled from a URL); run
'pc import assembly' when the structure is to be taken over and edited.
"""

import asyncio
import hashlib
import os
import threading
import typing

from . import assembly_compound, assembly_step_reader
from . import joint as pc_joint
from . import logging as pc_logging
from . import source_key, step_mechanism, telemetry, wrapper
from .assembly import Assembly, AssemblyChild
from .assembly_factory_file import AssemblyFactoryFile
from .cache_hash import file_digest
from .exception import ObjectNameTakenError
from .geom import Location
from .part_config import PartConfiguration

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


def _from_product(product: dict) -> dict:
    """What a part's declaration says of what its STEP product says it is (see 'wrappers/step_products').

    Its identity and supply facts as they are stated ('stepProduct'); its
    density, from which PartCAD weighs it ('properties.physics.density', see
    'partcad.physics'); what the file measured of it ('validation'); and -- for
    a product the file says is bought, from an organization in a supplier's
    role -- the 'vendor' and the 'sku' PartCAD orders it by, the part number
    being what is ordered.

    A part that is one body of a product the file draws as several solids
    ('bodyOf') is weighed at that product's density and, where the product is
    bought, is one of the items of its SKU ('item_in_sku', and 'count_per_sku'
    the bodies of this one geometry it is made of): ordering the product once
    orders every body of it. What the product is otherwise is said of the
    group of its bodies (see '_stated'), and what the file measured of it is
    of all of it, which no one body is.
    """
    config = dict(_stated(product))
    config.update(_ordered_as(product))
    density = product.get("density")
    if isinstance(density, (int, float)) and density > 0:
        config["properties"] = {"physics": {"density": float(density)}}
    if isinstance(product.get("validation"), dict) and product["validation"]:
        config[VALIDATION_KEY] = dict(product["validation"])
    body_of = product.get("bodyOf")
    if isinstance(body_of, dict) and body_of.get("item"):
        ordered = _ordered_as(body_of)
        if ordered:
            config.update(ordered)
            config["item_in_sku"] = str(body_of["item"])
            config["count_per_sku"] = max(int(body_of.get("count") or 1), 1)
    return config


def _stated(product: dict) -> dict:
    """Which product it is, as the file states it ('stepProduct'): of a part, or of the group a product is split into."""
    facts = {key: product[key] for key in _PRODUCT_FACTS if product.get(key)}
    return {PRODUCT_KEY: facts} if facts else {}


def _ordered_as(product: dict) -> dict:
    """The 'vendor' and 'sku' of a product the file says is bought from an organization in a supplier's role."""
    organizations = product.get("organizations") or {}
    suppliers = [name for role in SUPPLIER_ROLES for name in organizations.get(role) or []]
    if product.get("makeOrBuy") == "bought" and suppliers and product.get("id"):
        return {"vendor": suppliers[0], "sku": product["id"]}
    return {}


def _mated_by(root) -> dict:
    """'{<occurrence>: mating}' of the occurrences the file mates to another one (see 'step_products.matings')."""
    mated = {}
    for mating in (root.get("matings") or {}).get("mated") or []:
        if mating.get("related") is not None and mating.get("relating") is not None:
            mated.setdefault(mating["related"], mating)
    return mated


class _SharedRead:
    """What reading a STEP file into one directory is doing and has found, for every factory that reads it there."""

    def __init__(self):
        self.lock = threading.Lock()
        # The event of the read under way, set when it is over, or None.
        self.reading: "threading.Event | None" = None
        # (file digest, precision, wrappers' source) -> (root, mechanism), of
        # the last read: every read writes over the files the others name.
        self.found = {}


_shared_reads = {}
_shared_reads_lock = threading.Lock()


def _shared_read(folder: str) -> _SharedRead:
    """The one '_SharedRead' of the directory 'folder', in this process."""
    with _shared_reads_lock:
        return _shared_reads.setdefault(os.path.abspath(folder), _SharedRead())


def _files_exist(tree) -> bool:
    """Whether every part file 'tree' names is still on disk."""
    if tree is None:
        return True
    if tree.get("part_file") and not os.path.exists(tree["part_file"]):
        return False
    return all(_files_exist(node) for node in tree.get("links") or [])


def _part_nodes(tree):
    """Every part node of 'tree', depth first, in the order 'handle_node' reaches them.

    A function rather than a method: 'telemetry.instrument' wraps every method
    of the class, and a generator is no span.
    """
    if tree is None:
        return
    if tree["type"] == "assembly":
        for node in tree.get("links") or []:
            yield from _part_nodes(node)
    else:
        yield tree


# The roles of an organization a part bought from it is bought from: the PDM
# Schema Usage Guide's for a supplier, a manufacturer and a reseller.
SUPPLIER_ROLES = ("supplier", "manufacturer", "vendor", "wholesaler")

# Where a part keeps what its STEP product says it is, beyond its name and its
# description: its part number ('id'), version, whether it is made or bought,
# its categories, who supplies or owns it, and its user-defined attributes.
PRODUCT_KEY = "stepProduct"
_PRODUCT_FACTS = ("id", "version", "makeOrBuy", "categories", "organizations", "attributes")

# What the file says it measured of a part (see 'qual.basic.validation').
VALIDATION_KEY = "validation"

# The named pose of the mechanism to build the assembly in (see '_posed').
POSE_PARAMETER = "pose"


@telemetry.instrument()
class AssemblyFactoryStep(AssemblyFactoryFile):
    WRAPPERS = ("import_assy.py",)
    # 'pose': which of the poses the file names the mechanism is built in -- its
    # 'MECHANISM_STATE_REPRESENTATION's. Unset, it is the one the file draws.
    ACCEPTED_OBJECT_TYPE_PARAMETERS = {**AssemblyFactoryFile.ACCEPTED_OBJECT_TYPE_PARAMETERS, POSE_PARAMETER: None}

    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config):
        with pc_logging.Action("InitSTEP", source_project.name, config["name"]):
            super().__init__(ctx, source_project, target_project, config, extension=".step")
            self._create(config)
            # Which parts a STEP file resolves to is only known once it has been
            # read, so the dependency set cannot be hashed up front - the same
            # reason the ASSY factory marks itself this way.
            self.assembly.cache_dependencies_broken = True
            for dep in self.config.get("dependencies", []):
                self.assembly.cache_dependencies.append(os.path.join(self.project.config_dir, dep))
            # Generated STEP file -> the Part registered for it. Keyed by the
            # file and not by the node: the reader deduplicates by geometry, so
            # the same shape placed twice is one part in two places.
            self._parts = {}
            # Every sub-assembly the build placed, with the node it is of: each
            # is a part as well once every part has its name (see
            # '_register_sub_assemblies').
            self._sub_assemblies = []
            # What the last read of the file found, with the digest of the file
            # it was read from, so that a listing of the package and a build of
            # the assembly read an unchanged file once between them (see
            # '_read_once_async'). The event is set by whoever is reading it.
            self._read = None
            # What a caller holds is the object, so it is what points back here,
            # as an 'import:' type's does ('import_factory').
            self.assembly.step_factory = self

    def instantiate(self, assembly: Assembly):
        asyncio.run(self.instantiate_async(assembly))

    async def instantiate_async(self, assembly: Assembly):
        await super().instantiate(assembly)

        with pc_logging.Action("STEP", assembly.project_name, assembly.name):
            root, mechanism = await self._read_once_async()
            if not self.config.get("desc") and root.get("description"):
                assembly.desc = root["description"]

            laid = self._laid(root, mechanism, report=True)
            if laid is None and self._pose_asked():
                # Said, as a pose the file does not name is: an asked-for pose
                # quietly not taken is a picture of something nobody asked for.
                pc_logging.error(
                    "%s: the file states no mechanism to pose as '%s': it is built as drawn"
                    % (self.name, self._pose_asked())
                )
            self._mated = _mated_by(root)
            self._sub_assemblies = []
            if laid is None:
                await self.handle_tree(assembly, root)
            else:
                await self.handle_mechanism(assembly, laid)
            self._register_sub_assemblies()
            self.report_components(self._parts_made())
            self._report_constraints(root)

            if not assembly.children:
                pc_logging.warning("Assembly is empty")

            self.count_instantiated()

    def sub_assembly_part_name(self, node) -> str:
        """The package-wide name of the part a sub-assembly is as well: ``<assembly>/<its name>``."""
        return "%s/%s" % (self.implicit_part_prefix(), os.path.basename(node.get("name") or ""))

    def _register_sub_assemblies(self) -> None:
        """Every sub-assembly the file's tree is made of, as one part as well, for the few that are wanted whole.

        What an assembly places is its parts, each one solid where it can be,
        and a sub-assembly is how they are put together; but some of what a
        file draws as several solids is one piece all the same - a moulding of
        two materials - or is wanted as one, and so each sub-assembly is also
        the compound of what it places ('assembly_compound.link_view'), at its
        own origin, under the name of its link. Made only when it is asked for,
        and listed nowhere: the listing is of what the assembly places
        ('implicit_parts_async').

        After every part, so that a sub-assembly never takes a name a part has:
        the part keeps it. The first of the sub-assemblies of one name is the
        one that has it, which for the instances of one sub-assembly is the
        same part. A component the file says is bought is bought as this part
        too, since its SKU is all of it.
        """
        taken = {part.name for part in self._parts.values()}
        for item, node in filter(None, self._sub_assemblies):
            if not os.path.basename(node.get("name") or ""):
                continue
            name = self.sub_assembly_part_name(node)
            if name in taken:
                continue
            taken.add(name)
            declared = {
                "desc": node.get("description")
                or "The sub-assembly '%s' of the STEP assembly '%s', as one part" % (node.get("name"), self.name),
            }
            if node.get("origin"):
                declared["offset"] = node["origin"]
            declared.update(_from_product(node.get("product") or {}))
            try:
                self.project.register_object("part", name, assembly_compound.link_view(item, name, declared))
            except ObjectNameTakenError:
                # Declared by the package, or registered by an earlier build of
                # this assembly: whichever it is, it is the one that stays.
                pass

    def _parts_made(self) -> list:
        return [part.name for part in self._parts.values()]

    def _report_constraints(self, root) -> None:
        """Say that the file states assembly constraints, which are not read into connections."""
        constraints = (root.get("matings") or {}).get("constraints") or {}
        if constraints:
            pc_logging.info(
                "%s: the file states %s; they say how its parts were mated in the CAD tool that wrote it, and "
                "are reported by 'pc info' rather than kept: what places each part is where the file draws it"
                % (
                    self.name,
                    ", ".join("%d %s" % (count, kind.replace("_", " ")) for kind, count in constraints.items()),
                )
            )

    def _laid(self, root, mechanism, report=False):
        """The mechanism the file states laid out over 'root', or None for a file that states none.

        'report' logs what the layout could not keep; only a build does, so
        that listing the package says nothing the build is not also going to say.
        """
        if not mechanism:
            return None
        laid = step_mechanism.layout(root, mechanism)
        if report:
            for warning in laid.warnings:
                if warning is laid.pose_warning:
                    continue
                pc_logging.warning("%s: %s" % (self.name, warning))
            if laid.states and not self._pose_asked():
                pc_logging.info(
                    "%s: the file names %d pose(s) (%s): it is built where the file draws it, and "
                    "'%s;%s=<name>' builds it in one of them"
                    % (
                        self.name,
                        len(laid.states),
                        ", ".join("'%s'" % state["name"] for state in laid.states),
                        self.name,
                        POSE_PARAMETER,
                    )
                )
        return laid if laid.trees else None

    def _pose_asked(self):
        """The pose this object is to be built in, or None for the one the file draws."""
        pose = self.assembly.get_object_type_parameter(POSE_PARAMETER)
        return pose if isinstance(pose, str) and pose else None

    def _posed(self, laid):
        """'({link: Location}, {link: Joint})' of the pose asked for, or two empty mappings.

        A pose the file does not name is an error, said with the ones it does:
        the assembly is then built as drawn rather than in something nobody
        asked for.
        """
        pose = self._pose_asked()
        if pose is None:
            return {}, {}
        try:
            placements, joints, warnings = step_mechanism.pose(laid, pose)
        except KeyError:
            named = ", ".join("'%s'" % state["name"] for state in laid.states) or "none"
            pc_logging.error(
                "%s: the file names no pose '%s' (it names %s): it is built as drawn" % (self.name, pose, named)
            )
            return {}, {}
        for warning in warnings:
            pc_logging.warning("%s: %s" % (self.name, warning))
        return placements, joints

    async def _read_once_async(self):
        """'_read_async', once for as long as the file holds what it held when it was read.

        A listing of the package asks which parts the file makes and a build
        then makes them, often in the same process, one after the other: the
        reader is a sandbox run, and the second one would be the first again.
        Keyed by the file's *content*, so a file that changed is read again
        however recently it was read.

        Two callers at once - the IDE's explorer listing the package while its
        3D view builds the assembly, or an assembly and an instance of it in
        another pose - share one read rather than each running the reader: it
        writes the part files into one directory, and a second run would be
        rewriting them while the first one's are being read. So what is shared
        is per *directory*, across every factory of the process
        ('_shared_read'), and not per factory. Only the last read is
        remembered - each writes over the files the others name, and one that
        fails may have written over some of them - and nothing remembered is
        used while a read is writing. What it found is used again only while
        the files it names are still there: a state directory can be cleared
        under a process that lives on.
        Waited for by polling, as a derived part's build is
        ('Project._materialize_derived_part_async'): the two are on different
        loops, and the wait is for a sandbox run.
        """
        await self.download_file_async(self.assembly)
        shared = _shared_read(self._generated_dir())
        precision = self.config.get("precision", 5)
        while True:
            digest = file_digest(self.path)
            # And the reader by source: a process lives on while a checkout's
            # wrappers are edited, and what they read now is not what they read.
            key = (digest, precision, source_key.wrappers_key())
            with shared.lock:
                reading = shared.reading
                if reading is None:
                    # Nothing is writing into the directory: what was found is
                    # as it was written.
                    found = shared.found.get(key)
                    if found is not None and _files_exist(found[0]):
                        self._read = (digest, found)
                        return found
                    # This read writes over the files every entry names, and
                    # may fail part way through doing it: none of them is to
                    # be used again, from now on.
                    shared.found = {}
                    shared.reading = done = threading.Event()
                    done.key = key  # pyright: ignore[reportAttributeAccessIssue]
            if reading is not None:
                # Somebody is writing into the directory: nothing found there is
                # to be read until they are done.
                while not reading.is_set():
                    await asyncio.sleep(0.01)
                # A read of the same question that failed failed for whoever was
                # waiting on it too: running it again for each of them is the
                # same failure again. One of another question is not this one's.
                if getattr(reading, "error", None) is not None and getattr(reading, "key", None) == key:
                    raise reading.error  # pyright: ignore[reportAttributeAccessIssue]
                continue
            try:
                found = await self._read_async()
                with shared.lock:
                    shared.found[key] = found
                self._read = (digest, found)
                return found
            except Exception as e:
                done.error = e  # pyright: ignore[reportAttributeAccessIssue]
                raise
            finally:
                with shared.lock:
                    shared.reading = None
                done.set()

    async def _read_async(self):
        """Run the STEP reader in a sandbox: its data tree, and the mechanism the file states (None if none)."""
        return await assembly_step_reader.read_assembly_tree(
            self.ctx,
            self.path,
            self._generated_dir(),
            precision=self.config.get("precision", 5),
            mechanism=True,
        )

    async def handle_tree(self, assembly: Assembly, root):
        """Add what a tree holds to 'assembly'.

        This assembly *is* the STEP file's root, so what it holds are the
        root's own components rather than the root wrapped in one more level. A
        file whose root is a single shape becomes an assembly of that one part
        - which is what 'pc import assembly' writes too - and one whose root is
        a single STEP product of several solids an assembly of one nested
        assembly, of its solids, which what the file says of that product is
        said of (see '_stated').
        """
        if root is None:
            return
        if root["type"] == "assembly" and not root.get("split"):
            await self.handle_node_list(assembly, root.get("links") or [])
        else:
            child = await self.handle_node(assembly, root)
            if child is not None:
                assembly.children.append(child)

    async def handle_mechanism(self, assembly: Assembly, laid):
        """Add a mechanism's links to 'assembly', each a sub-assembly, joined as 'laid' says.

        Every link sits at the origin, since it holds its parts where the file
        draws them, and its joint's steps multiply out to nothing at the values
        the file draws it at (see 'step_mechanism.envelope').
        """
        await self.handle_tree(assembly, laid.unclaimed)
        taken = {child.name for child in assembly.children}
        names = {}
        for link, _ in laid.order:
            name, suffix = link, 2
            while name in taken:
                name, suffix = "%s_%d" % (link, suffix), suffix + 1
            taken.add(name)
            names[link] = name

        placements, posed = self._posed(laid)
        built = set()
        for link, how in laid.order:
            how = posed.get(link, how)
            item = Assembly(
                assembly.project_name,
                {
                    "name": "%s:%s" % (self.name, names[link]),
                    "desc": "The link '%s' of %s"
                    % (link, "the mechanism '%s'" % laid.name if laid.name else "the mechanism"),
                    "child": True,
                    "cache": self.ctx.user_config.cache,
                    "cache_dependencies_ignore": self.ctx.user_config.cache_dependencies_ignore,
                },
            )
            item.cacheable = False
            item.instantiate = lambda _self: True
            await self.handle_tree(item, laid.trees[link])
            if not item.children:
                pc_logging.warning(
                    "%s: the link '%s' has no part that could be read, and is left out" % (self.name, link)
                )
                continue
            built.add(link)

            attachment = {}
            if how is not None and how.parent not in built:
                # Joined to a link that is not there: held where the file draws
                # it, as a link nothing leads to is, rather than by a joint to
                # nothing.
                pc_logging.warning(
                    "%s: the link '%s' is joined to '%s', which is left out: it is held where the file draws it"
                    % (self.name, link, how.parent)
                )
            elif isinstance(how, step_mechanism.Joint):
                record = step_mechanism.envelope(how)
                record.update(parent=names[how.parent], child=names[link])
                if any(entry["type"] == "free" for entry in record["steps"]):
                    attachment["joint"] = pc_joint.Joint.from_envelope(record)
                else:
                    attachment["attached"] = names[how.parent]
            elif isinstance(how, step_mechanism.Weld):
                attachment["attached"] = names[how.parent]
            assembly.children.append(AssemblyChild(item, names[link], placements.get(link, Location()), **attachment))

    def _trees(self, root, laid):
        """The trees the parts are registered from, in the order a build registers them.

        The file's own tree, or - for a mechanism - what no link holds and then
        each link's, which is the order 'handle_mechanism' walks them in. The
        order matters: products that share their geometry share a part, named
        and described after the first of them that is reached.
        """
        if laid is None:
            return [root]
        return [laid.unclaimed] + [laid.trees[link] for link, _ in laid.order]

    async def implicit_parts_async(self) -> dict:
        """'{name: config}' of the part each distinct shape of the STEP file becomes (see 'AssemblyFactory').

        From the tree the build registers them from, walked in the same order
        and keyed as it is - by the file the reader wrote for the shape - so
        the two cannot disagree about which parts there are, what each is
        called, or which product describes the ones that share a geometry.
        """
        root, mechanism = await self._read_once_async()
        parts = {}
        seen = set()
        for tree in self._trees(root, self._laid(root, mechanism)):
            for node in _part_nodes(tree):
                part_file = os.path.abspath(node["part_file"])
                if part_file in seen:
                    continue
                seen.add(part_file)
                config = self._part_config(node)
                parts[config["name"]] = config
        return parts

    async def implicit_parts_inputs_async(self):
        """The STEP file by content, and the code that reads it and lays it out (see 'AssemblyFactory')."""
        return {
            "files": [self.path],
            "scripts": [wrapper.get("import_assy.py"), __file__, step_mechanism.__file__],
            # Every wrapper's source, as a wrapper run is keyed: the reader
            # imports its helpers ('step_products', 'step_metadata', ...) by
            # name, and what they say is in the listing.
            "question": {"reader": "import_assy", "wrappers": source_key.wrappers_key()},
        }

    def info(self, shape: Assembly):
        """The usual shape info, plus the joints of the mechanism the file states, as an ASSY assembly shows its own.

        The file is read for it -- the parts it is split into come from the
        cache once it has been -- because nothing short of reading it says which
        of its parts move.
        """
        info = super().info(shape)
        try:
            asyncio.run(shape.do_instantiate())
        except Exception as e:
            pc_logging.error("%s: could not read the STEP file: %s" % (self.name, e))
            return info
        info.update(self.stated_info(shape))
        return info

    def stated_info(self, shape: Assembly) -> dict:
        """What 'pc info' adds for a built STEP assembly: its joints, its poses, its matings and its constraints."""
        info = {}
        joints = {joint.name: joint.info(prefix) for prefix, joint in shape.joints()}
        if joints:
            info["Joints"] = joints
        if self._read is not None:
            root, mechanism = self._read[1]
            poses = [state["name"] for state in (mechanism or {}).get("states") or []]
            if poses:
                info["Poses"] = poses
            matings = root.get("matings") or {}
            if matings.get("constraints"):
                info["AssemblyConstraints"] = dict(matings["constraints"])
        mated = [
            {"part": child.name, "to": child.connection["target"], "by": child.connection.get("mating") or []}
            for child in shape.connected_children()
            if isinstance(child.connection, dict) and "mating" in child.connection
        ]
        if mated:
            info["Matings"] = mated
        return info

    def _generated_dir(self):
        """Where the STEP file written for each distinct shape goes.

        Under PartCAD's own state directory rather than inside the package: the
        parts a STEP assembly is made of are derived data, and using an assembly
        should not drop files into the user's source tree. 'pc import assembly'
        is the command that deliberately materializes them into the package.
        """
        digest = hashlib.sha256(os.path.abspath(self.path).encode()).hexdigest()[:16]
        return os.path.join(self.ctx.user_config.internal_state_dir, "step", digest)

    async def handle_node_list(self, assembly: Assembly, nodes):
        placed = []
        for node in nodes:
            child = await self.handle_node(assembly, node)
            if child is not None:
                assembly.children.append(child)
                placed.append((node.get("occurrence"), child))
        self._mate(placed)

    def _mate(self, placed) -> None:
        """Hold each of 'placed' that the file says is mated to a sibling by what mates them.

        AP242's mating structure says which two occurrences of an assembly are
        joined and how - bolted, welded, glued, pressed (see
        'step_products.matings'). That is a connection: it says what holds the
        part, which is what an assembly that is to be made has to say of each
        part it does not start from (see 'qual.basic.connectivity'). It places
        nothing - the file's placement does - and it is rigid: the part is
        attached to the one it is mated to, and moves with it.
        """
        mated = getattr(self, "_mated", None)
        if not mated:
            return
        by_occurrence = {occurrence: child for occurrence, child in placed if occurrence is not None}
        for occurrence, child in placed:
            mating = mated.get(occurrence)
            if mating is None or mating["relating"] not in by_occurrence:
                continue
            target = by_occurrence[mating["relating"]]
            if target is child or child.joint is not None:
                continue
            types = mating.get("types") or []
            child.connection = {"target": target.name, "mating": list(types)}
            child.attached = target.name
            if not child.comment:
                child.comment = "Mated to %s by the STEP file%s" % (
                    target.name,
                    ": %s" % ", ".join(types) if types else "",
                )

    async def handle_node(self, assembly: Assembly, node):
        """Turn one node of the reader's tree into an AssemblyChild."""
        name = node.get("name")
        # Only a part node carries a placement: the reader folds each parent's
        # transform into the shapes below it, so a sub-assembly sits at the
        # origin and the placements it contains are already absolute.
        location = Location(node["location"]) if node.get("location") else Location()

        if node["type"] == "assembly":
            config = {
                # Named after the assembly it is in, as an ASSY file's container
                # is: a link of a mechanism holds what of a group is in it, so
                # two links can hold a group of one name, and two objects of one
                # name in one place are one object placed twice.
                "name": "%s:%s" % (assembly.name, name),
                "child": True,
                "cache": self.ctx.user_config.cache,
                "cache_dependencies_ignore": self.ctx.user_config.cache_dependencies_ignore,
            }
            if node.get("description"):
                config["desc"] = node["description"]
            # A STEP product split into its solids: which one it is. Its solids
            # are what the assembly orders, each an item of its SKU (see
            # '_from_product'), since an embedded assembly is not ordered by
            # name; as one part it is bought whole ('_register_sub_assemblies').
            if node.get("split"):
                config.update(_stated(node.get("product") or {}))
            item = Assembly(assembly.project_name, config)
            # Keep it uncacheable before the parts info is in the hashing context
            item.cacheable = False
            item.instantiate = lambda _self: True
            # Its place in the file is before whatever it holds, whose
            # sub-assemblies are reached first: the first of one name in the
            # file is the one that has it (see '_register_sub_assemblies').
            order = len(self._sub_assemblies)
            self._sub_assemblies.append(None)
            await self.handle_node_list(item, node.get("links") or [])
            if not item.children:
                return None
            self._sub_assemblies[order] = (item, node)
        else:
            item = self.part_for(node)
            if item is None:
                return None
            # Products that share their geometry share a part, described as
            # the first of them is: each of the others the file describes
            # otherwise says so itself, as an imported link does.
            description = node.get("description")
            if description and description != item.desc:
                return AssemblyChild(item, name, location, description=description)

        return AssemblyChild(item, name, location)

    def part_name(self, part_file):
        """The package-wide name of the part one shape of the STEP file becomes.

        ``<assembly>/<component name>``, taken from the file the reader wrote
        rather than from the node itself: STEP labels repeat freely across
        different geometry, and the reader has already made the file names
        unique (a second, different 'Plate' lands in 'Plate_1.step'). It is also
        exactly the name 'pc import assembly' gives the very same part.
        """
        return "%s/%s" % (self.implicit_part_prefix(), os.path.splitext(os.path.basename(part_file))[0])

    def implicit_part_prefix(self) -> str:
        """The declaration's name: a STEP file is never rendered, so every instance of it makes the same parts.

        'Arm;pose=reach' is the arm in another pose, made of the parts 'Arm/...'
        that 'Arm' is made of - not of parts named after a parameter.
        """
        return self.orig_name

    def _part_config(self, node) -> dict:
        """The declaration of the part one shape of the STEP file becomes, as it is registered.

        Shared by the build ('part_for') and the listing
        ('implicit_parts_async'), so that what a package lists is what it then
        makes.
        """
        part_file = os.path.abspath(node["part_file"])
        part_name = self.part_name(part_file)
        config = {
            "type": "step",
            "name": part_name,
            "orig_name": part_name,
            "path": part_file,
            "desc": node.get("description")
            or "Component '%s' of the STEP assembly '%s'" % (node.get("name") or part_name, self.name),
        }
        config.update(_from_product(node.get("product") or {}))
        return self.with_components(config)

    def part_for(self, node):
        """The Part for one shape of the STEP file, registering it on first use.

        The parts are registered in memory only - the STEP file is what declares
        them, not ``partcad.yaml`` - which is why 'Project.get_part' builds the
        owning assembly when it is handed one of these names.
        """
        part_file = os.path.abspath(node["part_file"])
        if part_file in self._parts:
            return self._parts[part_file]

        config = self._part_config(node)
        part_name = config["name"]
        full_name = "%s:%s" % (self.project.name, part_name)
        config = PartConfiguration.normalize(part_name, config, full_name, self.ctx.user_config)
        try:
            part = self.declared_part(part_name) or self.project.materialize_part_by_config(config)
        except Exception as e:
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
        self._parts[part_file] = part
        return part
