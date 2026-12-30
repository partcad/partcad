#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Core-side entry point for 'pc convert assembly'.

Converts an assembly between the two formats that can express one:

  * **to URDF** - the assembly is exported as a ``.urdf`` file plus a directory
    of the STL files it references, one per distinct shape in it, and the
    package's declaration switches to ``type: urdf``.

  * **to ASSY** - every URDF link becomes an ``stl`` part of the package and
    every URDF joint becomes a pair of PartCAD interfaces, so the resulting
    ``.assy`` places its parts with ``connect:`` rather than with hard-coded
    coordinates. The package's declaration switches to ``type: assy``.

The second direction is where the two models actually have to be reconciled, and
the mapping is described in docs/source/simulation.rst. In short: a URDF joint
relates two link frames, while PartCAD relates two *ports* that face each other,
so each joint becomes a "socket" interface the parent implements at the joint
origin and a "plug" interface the child implements at its own origin. The
socket's port carries the half turn that makes two ports face each other, so
that the frame a connection works in - the contact frame - *is* the URDF joint
frame: every parameter's 'dir' is the URDF axis as the URDF states it, and an
export puts every link frame back where the URDF had it. The degrees of freedom
are declared explicitly, 'motion: {dof: [...]}' naming the parameters that stay
free, so the units are the parameters' own and nothing is stated twice. Joints
that say the same thing share one pair of interfaces.
"""

import asyncio
import contextlib
import os
import typing
from pathlib import Path

import ruamel.yaml
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from partcad_utils import object_names
from partcad_utils.utils import resolve_resource_path

from ... import logging as pc_logging
from ... import records
from ... import requirements as pc_requirements
from ... import yaml_edit
from ...assembly import Assembly, AssemblyChild
from ...geom import Location
from ...project import REPLACE_HINT, Project, already_declared

if typing.TYPE_CHECKING:
    from ...shape import Shape

SUPPORTED_FORMATS = ("assy", "urdf")

# PartCAD connects two ports by turning one to face the other ('connect:'
# composes this half turn after the target port); a URDF joint instead has the
# two link frames coincide. The generated "socket" interface's port is this same
# half turn, and a half turn twice is no turn at all: the contact frame is the
# URDF joint frame, and the "plug" sits at the child link's own origin.
FACING = [[0.0, 0.0, 0.0], [0.71, 0.71, 0.0], 180.0]


def _yaml():
    yaml = ruamel.yaml.YAML()
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


def _flow(values):
    """A list rendered inline, so a location stays on one line."""
    seq = CommentedSeq(values)
    seq.fa.set_flow_style()
    return seq


def _flow_map(values):
    """A mapping rendered inline, as a hand-written 'toParams: {angle: -4.6}' is."""
    section = CommentedMap(values)
    section.fa.set_flow_style()
    return section


def _location(packed):
    return _flow([_flow(packed[0]), _flow(packed[1]), packed[2]])


def _section(values):
    """A properties section as YAML, with vectors kept on one line."""
    section = CommentedMap()
    for key, value in (values or {}).items():
        if isinstance(value, dict):
            section[key] = _section(value)
        elif isinstance(value, (list, tuple)):
            section[key] = _flow(list(value))
        else:
            section[key] = value
    return section


def is_identity(packed):
    """Whether a packed location is a no-op, within rounding noise."""
    translation, _, angle = Location(packed).as_packed()
    return all(abs(v) < 1e-9 for v in translation) and abs(angle) < 1e-9


def joint_signature(joint):
    """What makes two joints the same connection, and so share one interface."""
    return repr([sorted((joint.get("motion") or {}).items()), sorted((joint.get("physics") or {}).items())])


def build_interfaces(assembly_name, joints, used_joints):
    """The interface pair each distinct joint turns into.

    Returns ``(interfaces, by_joint)``: the ``interfaces:`` section to write, and
    a map from joint name to its ``(socket, plug)`` interface names. Joints that
    say the same thing share a pair - every fixed joint in a robot is the same
    connection, and so is every identical revolute one.
    """
    interfaces = CommentedMap()
    by_signature = {}
    by_joint = {}

    for joint_name in used_joints:
        joint = joints[joint_name]
        signature = joint_signature(joint)
        if signature in by_signature:
            socket, plug = by_signature[signature]
            interfaces[socket]["desc"] += ", %s" % joint_name
            by_joint[joint_name] = (socket, plug)
            continue

        base = "%s/%s" % (assembly_name, "fixed" if joint["type"] == "fixed" else joint_name)
        socket, plug = "%s-socket" % base, "%s-plug" % base
        # Every fixed joint is named "<assembly>/fixed", but two fixed joints
        # that state different physics are different connections and got here
        # with different signatures: they must not overwrite one another.
        suffix = 1
        while socket in interfaces or plug in interfaces:
            socket, plug = "%s-%d-socket" % (base, suffix), "%s-%d-plug" % (base, suffix)
            suffix += 1

        socket_config = CommentedMap()
        socket_config["desc"] = "URDF %s joint, as seen from the parent link. Used by: %s" % (
            joint["type"],
            joint_name,
        )
        # One port, which the parent implements at the joint origin. It is the
        # half turn the connection undoes, so that the contact frame - where
        # every parameter below is read - is the URDF joint frame.
        socket_config["ports"] = CommentedMap({"joint": _location(FACING)})

        # What the joint keeps free, as parameters named in 'dof': each one's
        # kind, its axis as the URDF states it, and its range - degrees for a
        # turn, millimetres for a move, as the reader converted them once on the
        # way in. 'physics' is what moving it costs, in the same names.
        parameters = movement_parameters(joint)
        if parameters:
            socket_config["parameters"] = parameters
        motion = CommentedMap()
        motion["dof"] = _flow(list(parameters))
        for field in ("softLimits", "mimic"):
            if (joint.get("motion") or {}).get(field):
                motion[field] = _section(joint["motion"][field])
        socket_config["motion"] = motion
        physics = _section(joint.get("physics"))
        if physics:
            socket_config["physics"] = physics

        plug_config = CommentedMap()
        plug_config["desc"] = "URDF %s joint, as seen from the child link" % joint["type"]
        # At the child link's own origin: the socket's half turn is what makes
        # the two face each other.
        plug_config["ports"] = CommentedMap({"joint": None})
        plug_config["mates"] = socket

        interfaces[socket] = socket_config
        interfaces[plug] = plug_config
        by_signature[signature] = (socket, plug)
        by_joint[joint_name] = (socket, plug)

    return interfaces, by_joint


def movement_parameters(joint):
    """The interface parameters a joint's degrees of freedom are, by name.

    One per freedom the reader found the joint to keep (its 'freedoms': none
    for a fixed joint, one for a revolute, continuous or prismatic one, three
    for a planar and six for a floating one), each a freedom-of-movement
    parameter of its kind along its axis. A bounded one states its range, and
    its default is where the joint starts: zero - where URDF's own zero
    configuration puts it - or the bound nearest zero when the range leaves zero
    out ('import_urdf.start_within'), which the connection then starts it at
    ('toParams', see 'urdf_to_assy'). An unbounded one (a continuous joint,
    every freedom of a planar or a floating one) states only its kind and its
    axis, which is what makes it unlimited as a degree of freedom. 'motion:
    {dof: [...]}' names them, and a connection that names one in 'toParams'
    poses the joint there.
    """
    parameters = CommentedMap()
    for freedom in joint.get("freedoms") or []:
        config = CommentedMap()
        config["type"] = freedom["kind"]
        config["dir"] = _flow([round(float(v), 12) for v in freedom["axis"]])
        lower, upper = freedom.get("lower"), freedom.get("upper")
        if lower is not None or upper is not None:
            lower = float(lower) if lower is not None else float(upper)
            upper = float(upper) if upper is not None else lower
            config["min"] = round(lower, 9)
            config["max"] = round(upper, 9)
            config["default"] = round(min(max(0.0, lower), upper), 9)
        parameters[freedom["name"]] = config
    return parameters


def link_order(links):
    """Link names, parents before children, so 'connect:' always has its target."""
    children = {}
    roots = []
    for name, link in links.items():
        parent = link.get("parent")
        if parent is None or parent not in links:
            roots.append(name)
        else:
            children.setdefault(parent, []).append(name)

    ordered = []
    stack = list(reversed(roots))
    while stack:
        name = stack.pop()
        ordered.append(name)
        stack.extend(reversed(children.get(name, [])))
    return ordered


def effective_joint(link, joints, warnings):
    """The joint that attaches a link to the part above it, or None.

    A link whose parent has no geometry of its own is attached through a chain
    of joints; the last one is the joint proper and the ones before it are just
    frames folded into its origin. If one of *those* moves, the movement is lost
    - which is worth saying out loud.
    """
    chain = link.get("joints") or []
    if not chain:
        return None
    for joint_name in chain[:-1]:
        if joints[joint_name]["type"] != "fixed":
            warnings.append(
                "The %s joint '%s' passes through a link with no geometry; it is folded into the "
                "placement of '%s' and stops being a joint of its own"
                % (joints[joint_name]["type"], joint_name, chain[-1])
            )
    return joints[chain[-1]]


def at_link_frame(project: Project, assembly_name: str, link_name: str, item: "Shape", shape_origin):
    """'item' seen from the link frame, so its mesh comes out in that frame.

    A link that is a sub-assembly already is in its own frame; a link that
    collapsed into a single part sits at that shape's ``<origin>`` instead, and
    has to be put back. Wrapping it either way keeps the caller uniform.
    """
    if is_identity(shape_origin):
        return item

    wrapper = Assembly(
        project.name,
        {"name": "%s:%s:frame" % (assembly_name, link_name), "child": True, "cache": False},
    )
    wrapper.cacheable = False
    wrapper.instantiate = lambda _self: True
    wrapper.children.append(AssemblyChild(item, link_name, Location(shape_origin)))
    return wrapper


def manufacturable_of(project: Project, kind: str, config: dict) -> bool:
    """Whether the object 'config' declares is a product: its own declaration's say, or its package's.

    What a converted declaration says, so that converting an object does not
    make it a product, or stop it being one ('Project._as_declared' leaves it
    out again where the package says the same).
    """
    return bool(config.get("manufacturable", project.declared_default(kind, "manufacturable")))


def urdf_to_assy(project: Project, assembly_name: str, config: dict, out_dir: Path):
    """Turn a URDF assembly into an ASSY one, with parts and interfaces.

    Every link becomes an ``stl`` part written into ``<assembly>/`` inside the
    package, carrying whatever the URDF said about it in its ``properties``
    section. Every joint becomes an interface pair, and the ``.assy`` connects
    the parts through them.
    """
    ctx = project.ctx
    assembly = project.get_assembly(assembly_name)
    if assembly is None:
        raise ValueError("Assembly '%s' not found in '%s'" % (assembly_name, project.name))
    factory = getattr(assembly, "import_factory", None)
    if factory is None:
        raise ValueError("Assembly '%s' is not a URDF assembly" % assembly_name)

    result = asyncio.run(factory.read_async())
    links = result["links"]
    joints = result["joints"]
    warnings = []

    if not links:
        raise ValueError("The URDF assembly '%s' has no geometry to convert" % assembly_name)

    ordered = link_order(links)
    used_joints = []
    for link_name in ordered:
        joint = effective_joint(links[link_name], joints, warnings)
        if joint is not None and links[link_name].get("parent") in links:
            used_joints.append(joint["name"])
    interfaces, interface_of_joint = build_interfaces(assembly_name, joints, used_joints)

    # Each link's shape as one STL beside the package, and the part that reads
    # it. A link may be a single part or a sub-assembly of several shapes; both
    # render to one mesh, and both are re-expressed in the link frame first so
    # that the connections below place the *link*, not one of its pieces.
    asyncio.run(assembly.do_instantiate())
    parts = CommentedMap()
    implements = {name: CommentedMap() for name in links}
    for link_name in ordered:
        item = factory.link_item(link_name)
        if item is None:
            raise ValueError("The URDF link '%s' produced no shape to convert" % link_name)

        relative = "%s/%s.stl" % (assembly_name, link_name)
        stl_path = out_dir / relative
        stl_path.parent.mkdir(parents=True, exist_ok=True)
        in_link_frame = at_link_frame(project, assembly_name, link_name, item, links[link_name]["shape_origin"])
        asyncio.run(in_link_frame.render_async(ctx, "stl", project=project, filepath=str(stl_path)))
        if not stl_path.exists():
            raise RuntimeError("Failed to write the mesh of the link '%s'" % link_name)

        entry = CommentedMap()
        entry["type"] = "stl"
        entry["path"] = relative
        entry["desc"] = "Link '%s' of '%s'" % (link_name, assembly_name)
        # What the link reports about itself, all under one 'properties:'
        # section: the appearance of its shape and its physics. Not
        # 'parameters:' - nothing here is asked of the 'stl' type below, it is
        # what the shape that type produces turns out to be made of.
        properties = _section(links[link_name].get("appearance"))
        physics = _section(links[link_name].get("physics"))
        if physics:
            properties["physics"] = physics
        if properties:
            entry["properties"] = properties
        parts["%s/%s" % (assembly_name, link_name)] = entry

    # Which interface each link implements, and where.
    for link_name in ordered:
        link = links[link_name]
        parent = link.get("parent")
        if parent is None or parent not in links:
            continue
        joint = effective_joint(link, joints, warnings)
        assert joint is not None  # a link with a parent is reached through a joint
        socket, plug = interface_of_joint[joint["name"]]
        # The parent carries the socket at the joint origin; the child carries
        # the plug at its own origin, and the plug's port supplies the flip.
        implements[parent].setdefault(socket, CommentedMap())[joint["name"]] = _location(link["origin"])
        implements[link_name][plug] = None

    for link_name, entries in implements.items():
        if entries:
            parts["%s/%s" % (assembly_name, link_name)]["implements"] = entries

    # The ASSY file itself.
    assy_links = CommentedSeq()
    for link_name in ordered:
        link = links[link_name]
        node = CommentedMap()
        node["part"] = ":%s/%s" % (assembly_name, link_name)
        node["name"] = link_name
        parent = link.get("parent")
        if parent is None or parent not in links:
            node["location"] = _location(link["origin"])
        else:
            joint = effective_joint(link, joints, warnings)
            assert joint is not None  # a link with a parent is reached through a joint
            socket, plug = interface_of_joint[joint["name"]]
            connect = CommentedMap()
            connect["with"] = plug
            connect["name"] = parent
            connect["to"] = socket
            connect["toInstance"] = joint["name"]
            if joint.get("freedoms"):
                # The joint keeps the URDF's name, which is what a 'mimic' and
                # a validation name it by, and what an export writes again.
                connect["joint"] = joint["name"]
            # A joint whose limits leave URDF's zero out starts at the bound
            # nearest it, the parameter's 'default': otherwise it would start
            # against its own stop, which fails the 'connect' check. So the
            # assembly is drawn with that joint there, as the robot can stand.
            starts = {f["name"]: f["start"] for f in joint.get("freedoms") or [] if f.get("start")}
            if starts:
                connect["toParams"] = _flow_map(starts)
            node["connect"] = connect
        assy_links.append(node)

    assy_path = out_dir / ("%s.assy" % assembly_name)
    document = CommentedMap()
    document["name"] = assembly_name
    if result.get("robot_name"):
        document["description"] = "Converted from the URDF robot '%s'" % result["robot_name"]
    document["links"] = assy_links
    with open(assy_path, "w", encoding="utf-8") as f:
        _yaml().dump(document, f)

    # 'effective_joint' is consulted more than once per link, so the same
    # observation can be recorded more than once.
    for warning in sorted(set(warnings)):
        pc_logging.warning("%s: %s" % (assembly_name, warning))

    assembly_config = CommentedMap({"type": "assy"})
    if config.get("desc"):
        assembly_config["desc"] = config["desc"]
    assembly_config["manufacturable"] = manufacturable_of(project, "assembly", config)
    try:
        assembly_config["path"] = str(assy_path.resolve().relative_to(Path(project.config_dir).resolve())).replace(
            "\\", "/"
        )
    except ValueError:
        assembly_config["path"] = str(assy_path)

    return {"assemblies": {assembly_name: assembly_config}, "parts": parts, "interfaces": interfaces}


def assy_to_urdf(project: Project, assembly_name: str, config: dict, out_dir: Path):
    """Export an assembly as a URDF file plus the STL files it references."""
    assembly = project.get_assembly(assembly_name)
    if assembly is None:
        raise ValueError("Assembly '%s' not found in '%s'" % (assembly_name, project.name))

    urdf_path = out_dir / ("%s.urdf" % assembly_name)
    urdf_path.parent.mkdir(parents=True, exist_ok=True)
    asyncio.run(assembly.render_async(project.ctx, "urdf", project=project, filepath=str(urdf_path)))
    if not urdf_path.exists():
        raise RuntimeError("Failed to write the URDF file for '%s'" % assembly_name)

    assembly_config = CommentedMap({"type": "urdf"})
    if config.get("desc"):
        assembly_config["desc"] = config["desc"]
    assembly_config["manufacturable"] = manufacturable_of(project, "assembly", config)
    try:
        assembly_config["path"] = str(urdf_path.resolve().relative_to(Path(project.config_dir).resolve())).replace(
            "\\", "/"
        )
    except ValueError:
        assembly_config["path"] = str(urdf_path)

    return {"assemblies": {assembly_name: assembly_config}}


# The sections a conversion or an import may write, and the object kind each
# one declares. Shared with the scene actions, which write 'scenes:' the way
# these write 'assemblies:'.
SECTION_KINDS = {
    "assemblies": "assembly",
    "scenes": "scene",
    "parts": "part",
    "interfaces": "interface",
}

# Every kind of object a name is one of, by the section that declares it: what
# 'guard_replacing' can take out of a section 'SECTION_KINDS' does not write.
KINDS_BY_SECTION = {section: kind for kind, section in object_names.SECTIONS.items()}


def on_disk(project: Project, strict: bool = False) -> dict:
    """'partcad.yaml' as it is on disk, rendered as loading renders it: see 'Project.config_on_disk'."""
    return project.config_on_disk(strict=strict)


def guard_replacing(project: Project, sections: dict, replace: bool, what: str, refusals=()) -> dict:
    """'sections' as 'apply_config' is to write them, refused where they would replace a declaration.

    An import writes what it read as declarations of the package, and every one
    of those used to replace whatever had its name without a word. Without
    'replace', 'AlreadyDeclared' names each declaration in the way (see
    'Project.declared_conflict'), with 'refusals' -- what else the caller found
    in the way, such as files; with it, the declarations of another kind that
    have one of the names are taken out too, since a name is one object of a
    package whatever its kind, and only a name an alias asks for, or one whose
    key only a template spells ('Project.replacing'), is refused. Two of the
    import's own declarations under one name are refused either way: no
    replacing makes one object of them. 'what' is what is imported, for the
    message. Asked of the file as it is on disk, so call it under the edit lock
    that the write is made under.
    """
    # Strict: a file that cannot be read is no file to say "nothing is in the
    # way" of, and the write reads it anew rather than what was loaded.
    config = on_disk(project, strict=True)
    written = project.written_on_disk(strict=True)
    refusals = list(refusals)
    removals: dict = {}
    planned: dict = {}
    for section, entries in sections.items():
        kind = SECTION_KINDS.get(section) or KINDS_BY_SECTION.get(section)
        for name, entry in (entries or {}).items():
            if entry is None or kind is None:
                continue
            if name in planned and planned[name] != kind:
                refusals.append(
                    "it would declare both %s and %s named '%s', and a name means one object of a package "
                    "whatever its kind" % (object_names.describe(planned[name]), object_names.describe(kind), name)
                )
                continue
            planned[name] = kind
            conflict = project.declared_conflict(kind, name, config, written)
            if conflict is None:
                continue
            if not replace or not conflict.endswith(REPLACE_HINT):
                refusals.append(conflict)
                continue
            taken_out, why = project.replacing(kind, name, config, written)
            if why is not None:
                refusals.append(why)
                continue
            for _, other_section in taken_out:
                removals.setdefault(other_section, {})[name] = None
    refused = already_declared(refusals, "Not importing %s" % what)
    if refused is not None and (not replace or not refused.replaceable):
        raise refused
    if not removals:
        return sections
    merged = {section: dict(entries or {}) for section, entries in sections.items()}
    for section, entries in removals.items():
        merged.setdefault(section, {}).update(entries)
    return merged


@contextlib.contextmanager
def standing_in(project: Project, kind: str, name: str, declaration: dict):
    """'declaration' as the '<kind>' 'name' of 'project' for the length of the body, in memory only.

    How an import reads a file through the object type that reads it -- the
    URDF as an assembly, a world as a scene -- wherever the file lies, without
    writing it into 'partcad.yaml'. What the package had under the name, its
    declaration and what was built from it, is set aside for the body and put
    back after it: a package that declares the name already (an import with
    'replace') would otherwise hand the converter the object it built before,
    of another type and from another file.

    So are the parts under the name ('<name>/<link>'), which reading the file
    materializes as it goes ('Project.materialize_part_by_config'): one the
    package built from an earlier import would be handed back for the new
    file's link of the same name, and one the reading made would stay in the
    package whether or not the import is written.
    """
    known = project.object_configs(kind)
    built = {"assembly": project.assemblies, "scene": project.scenes}[kind]
    replaced = known.get(name)
    replaced_object = built.pop(name, None)
    parts = project.objects("part")
    part_configs = project.object_configs("part")
    prefix = name + "/"
    set_aside = {key: parts.pop(key) for key in [key for key in parts if key.startswith(prefix)]}
    declared_parts = {key: part_configs.pop(key) for key in [key for key in part_configs if key.startswith(prefix)]}
    known[name] = declaration
    try:
        yield
    finally:
        # Whatever happened, the package must not be left declaring an object
        # that 'partcad.yaml' knows nothing about.
        known.pop(name, None)
        built.pop(name, None)
        if replaced is not None:
            known[name] = replaced
        if replaced_object is not None:
            built[name] = replaced_object
        for key in [key for key in parts if key.startswith(prefix)]:
            parts.pop(key, None)
        for key in [key for key in part_configs if key.startswith(prefix)]:
            part_configs.pop(key, None)
        parts.update(set_aside)
        part_configs.update(declared_parts)


def import_converted(project: Project, convert, replace: bool, what: str, stand_in=None) -> dict:
    """Run 'convert(out_dir)' into a folder of PartCAD's own, and only then into the package.

    What the URDF and the scene imports share. A converter writes files -- a
    mesh per link, the '.assy' -- and returns the declarations that name them;
    run in the package, it wrote over the package's own files before anything
    could say the import was refused. So it writes into a staging folder, and
    under the edit lock every declaration it returns and every file it wrote is
    asked about first (see 'guard_replacing'): a refused import changes nothing
    in the package, and with 'replace' the files are copied over the package's
    and the declarations written. Returns the sections as 'convert' gave them,
    their paths the package's. 'stand_in' is what the conversion runs inside
    (see 'standing_in'), and is left before anything is written.
    """

    root = Path(project.config_dir).resolve()
    staging_root = Path(project.ctx.user_config.internal_state_dir) / "import"
    staging_root.mkdir(parents=True, exist_ok=True)
    # Held through its descriptor ('records.staging'): what is listed and copied
    # into the package is what the converter wrote into the directory made.
    with records.staging("convert-", directory=staging_root) as held:
        staging = Path(str(held)).resolve()
        with stand_in if stand_in is not None else contextlib.nullcontext():
            sections = convert(staging)
        # A converter names its files relative to the package, which is where
        # it is used to writing them: the one it could not -- a file in no
        # package, here the staging folder -- it named in full.
        for entries in sections.values():
            for entry in (entries or {}).values():
                path = entry.get("path") if isinstance(entry, dict) else None
                if isinstance(path, str) and Path(path).is_absolute() and Path(path).resolve().is_relative_to(staging):
                    entry["path"] = Path(path).resolve().relative_to(staging).as_posix()
        written = sorted(staging / relative for relative in records.regular_files(held))
        with project._editing():
            if not Path(project.config_path).is_file():
                # Asked before a file is copied: the declarations have nowhere
                # to go, and the files would be left behind declared by nothing.
                raise ValueError("Not importing %s: '%s' has no 'partcad.yaml' to declare it in" % (what, project.name))
            different = []
            for path in written:
                relative = path.relative_to(staging)
                target = root / relative
                # A folder where a file goes is no file to replace, and neither
                # is a file where a folder of them goes.
                blocking = next(
                    (
                        root / ancestor
                        for ancestor in reversed(relative.parents)
                        if str(ancestor) != "." and (root / ancestor).exists() and not (root / ancestor).is_dir()
                    ),
                    None,
                )
                if blocking is not None:
                    different.append(
                        "'%s' is a file in the package, where the import writes a folder"
                        % blocking.relative_to(root).as_posix()
                    )
                elif target.is_dir():
                    different.append(
                        "'%s' is a folder in the package, where the import writes a file" % relative.as_posix()
                    )
                elif target.exists() and target.read_bytes() != records.read_written(str(path)):
                    different.append(
                        "'%s' is in the package already and is a different file: %s"
                        % (relative.as_posix(), REPLACE_HINT)
                    )
            merged = guard_replacing(project, sections, replace, what, refusals=different)
            for path in written:
                target = root / path.relative_to(staging)
                target.parent.mkdir(parents=True, exist_ok=True)
                records.copy_back(str(path), str(target))
            apply_config(project, merged)
    return sections


def apply_config(project: Project, sections: dict) -> None:
    """Merge the generated sections into the package's 'partcad.yaml'."""
    with project._editing():
        _apply_config(project, sections)


def _keep_requirements(replaced, entry) -> None:
    """Carry what was required of an object into the declaration that replaces it.

    A conversion writes the object's declaration anew -- 'type:', 'path:', what
    the format says -- but it is the same object, held to the same requirements,
    which belong to it and not to the format it is read from. 'replaced' is the
    declaration as the file held it when the lock was taken, so a requirement
    written while the conversion ran is kept as well. One the new declaration
    states itself is its own.
    """
    section = pc_requirements.SECTION
    if isinstance(replaced, dict) and isinstance(entry, dict) and section in replaced and section not in entry:
        entry[section] = replaced[section]


def _apply_config(project: Project, sections: dict) -> None:
    _refresh_config(project, _write_config(project, sections), sections)


def _write_config(project: Project, sections: dict):
    """Write 'sections' into 'partcad.yaml', in one replacement of the file, and return what it now holds.

    An entry of None removes the declaration of that name. Nothing of the file
    has changed if this raises; all of it has if it returns.
    """
    yaml = _yaml()
    with open(project.config_path, encoding="utf-8") as f:
        config = yaml.load(f)
    if config is None:
        config = CommentedMap()

    for section, entries in sections.items():
        if not entries:
            continue
        existing = config.get(section)
        # Made here, or emptied here: either way not a section to leave behind.
        removed = existing is None
        if existing is None:
            config[section] = CommentedMap()
            existing = config[section]
        for name, entry in entries.items():
            if entry is None:
                if name in existing:
                    yaml_edit.delete(existing, name)
                    removed = True
                continue
            _keep_requirements(existing.get(name), entry)
            # Changed into the new declaration rather than written over: what it
            # says already stays as it is written, comments and all.
            written = existing.get(name)
            yaml_edit.replace_entry(existing, name, project._as_declared(SECTION_KINDS[section], written, entry))
        if removed and not existing:
            # A section a removal emptied, or one made only to remove from,
            # goes, as 'Project.add_object_config' takes one out: an import
            # replacing the one sketch of a package leaves no 'sketches: {}'.
            yaml_edit.delete(config, section)

    # Through a temporary file in the same directory: opening the real one for
    # writing truncates the user's package configuration before the dump runs,
    # and what is in it cannot be recovered from the generated files.
    tmp_path = "%s.tmp" % project.config_path
    with open(tmp_path, "w", encoding="utf-8") as f:
        yaml.dump(config, f)
    os.replace(tmp_path, project.config_path)
    return config


def _refresh_config(project: Project, config, sections: dict) -> None:
    """Keep the loaded package in step with the 'config' '_write_config' wrote."""
    # Keep the loaded package in step with what was just written, so a daemon
    # that goes on serving this context sees the converted object rather than
    # the one it had already built.
    project.config_obj = config
    instantiated = {
        "assembly": project.assemblies,
        "scene": project.scenes,
        "part": project.parts,
        "interface": project.interfaces,
        "sketch": project.sketches,
        "software": project.software,
    }
    for section, entries in sections.items():
        # Every kind a name can be taken from: an import with 'replace' takes
        # a sketch or a piece of software out as surely as a part.
        kind = SECTION_KINDS.get(section) or KINDS_BY_SECTION[section]
        known = project._object_configs.get(kind)
        for name, entry in entries.items():
            # The objects the old declaration's 'aliases:' made go with it:
            # they stand for what it was, and the new one makes its own.
            old = known.get(name) if known is not None else None
            for alias in (old.get("aliases") or []) if isinstance(old, dict) else []:
                if isinstance(alias, str):
                    instantiated[kind].pop(alias, None)
                    project._implicit_aliases.get(kind, set()).discard(alias)
            project._alias_index.pop(kind, None)
            if known is not None and entry is None:
                known.pop(name, None)
            elif known is not None:
                known[name] = entry
            # Drop what was built from the old configuration; the next lookup
            # rebuilds it from the new one.
            instantiated[kind].pop(name, None)


def convert_assembly_action(
    project: Project,
    object_name: str,
    target_format: str | None = None,
    output_dir: str | None = None,
    dry_run: bool = False,
):
    """Convert an assembly to another format and update its declaration."""
    if target_format not in SUPPORTED_FORMATS:
        raise ValueError(
            "Assemblies convert between %s; '%s' is not one of them"
            % (" and ".join(sorted(SUPPORTED_FORMATS)), target_format)
        )

    package_name, assembly_name = resolve_resource_path(project.name, object_name)
    if package_name != project.name:
        found = project.ctx.get_project(package_name)
        if found is None:
            raise ValueError("Package '%s' not found for '%s'" % (package_name, assembly_name))
        project = found

    config = project.get_assembly_config(assembly_name)
    if config is None:
        raise ValueError("Assembly '%s' not found in '%s'" % (assembly_name, project.name))
    source_format = config.get("type")
    if source_format == target_format:
        pc_logging.info("Assembly '%s' is already '%s'; nothing to convert." % (assembly_name, target_format))
        return None
    if source_format not in SUPPORTED_FORMATS:
        raise ValueError("Assemblies of type '%s' cannot be converted" % source_format)

    out_dir = Path(output_dir).resolve() if output_dir else Path(project.config_dir).resolve()
    if dry_run:
        pc_logging.info(
            "[Dry Run] Would convert the assembly '%s' from '%s' to '%s' in %s"
            % (assembly_name, source_format, target_format, out_dir)
        )
        return None

    pc_logging.info(
        "Converting the assembly '%s': %s to %s (%s)" % (assembly_name, source_format, target_format, out_dir)
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    if target_format == "urdf":
        sections = assy_to_urdf(project, assembly_name, config, out_dir)
    else:
        sections = urdf_to_assy(project, assembly_name, config, out_dir)

    apply_config(project, sections)
    pc_logging.info("Conversion of the assembly '%s' is completed." % assembly_name)
    return sections
