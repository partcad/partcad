#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Core-side entry point for 'pc import assembly'.

An import reads a foreign file and leaves the package holding *PartCAD's own*
objects - parts it can render on their own and an ``.assy`` that places them -
rather than a declaration that points back at the foreign file. (Declaring one
is what ``pc add assembly`` is for.) Every supported format works that way:

  * **STEP** - the file is split into one zeroed STEP part per solid and an
    ``.assy`` that places them. A file that states how its parts move -- AP242's
    kinematics -- gets its links as assemblies and its pairs as joints between
    them (see 'import_mechanism').
  * **glTF** (``.gltf``, ``.glb``) - the file is split into one ``gltf`` part
    per mesh, a ``.glb`` each holding that mesh and its materials, by the
    reader the ``gltf`` assembly type uses (``builtin/import/import_gltf.py``),
    and an ``.assy`` that places them.
  * **IFC** (``.ifc``) - the file is split into one ``ifc`` part per
    element, an IFC file each holding that element - its geometry, material,
    property sets, styles and ports, at its own origin - by the reader the
    ``ifc`` assembly type uses (``builtin/import/import_ifc.py``). Each part
    declares the ports its element has, where the file states them and turned to
    face into the part (see 'ifc_model.FACING_IN'), and the
    ``.assy`` connects the parts the file connects by them (``connectPorts:``,
    turned and moved apart as the file has them with ``turnZ`` and ``moveZ``;
    see 'import_ports'), placing by its location only the first part of each
    connected group and any part a connection cannot place.
  * **URDF** - each link becomes an ``stl`` part carrying the physical
    properties the URDF stated, each joint becomes a pair of interfaces, and
    the ``.assy`` connects the parts through them.

The STEP-CAF reader and every other OCCT operation an assembly import needs run
in a sandbox (see assembly_step_reader and wrappers/wrapper_import_assy.py), so
this module never touches a live OCP object: PartCAD does not depend on a CAD
library to import an assembly. Here we register the STEP parts the reader wrote
and turn the plain-data tree it returns into an .assy file.

This is the one-shot half of reading a STEP assembly: it materializes the parts
and the .assy file into the package, and from then on the package owns them. The
'step' assembly type (assembly_factory_step) is the other half - it reads the
very same file through the very same reader, but keeps everything in memory.

``--compound`` imports the assembly as **one part** instead: its compound (see
'partcad.assembly_compound'). A STEP or a glTF file is that already when it is
read as a part - the 'step' and 'gltf' part types read every solid and every
mesh in the file into one shape - so the file is imported as a part of its own
type, as it is, and loses nothing. A URDF has no part type, being a robot rather
than a shape: it is read as the assembly it is and its compound is written into
the package as a STEP part, which keeps the colours and materials it states.
"""

import asyncio
import json
import os
from pathlib import Path
from typing import Optional

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from partcad_utils import object_names
from partcad_utils.config_template import literal

from ... import logging as pc_logging
from ... import records
from ...assembly_step_reader import read_assembly_tree
from ...exception import AlreadyDeclared
from ...project import REPLACE_HINT, Project, already_declared
from ..part import add_part_action, import_part_action
from ..part.import_part import declared_ports, part_file_path


def _instance_params(project: Project, cmf_override):
    """The link 'params:' that say an instance's own colour, or None (docs/design/cmf.md, section 7).

    A STEP occurrence's overriding style draws that instance in its colour
    whatever its definition says - outer wins, in STEP. PartCAD's rule is that
    inner wins, so the importer states the source's intent in PartCAD's: the
    colour as the link's 'color', and 'sourceCmf: color' so that it replaces
    the part's own rather than filling in for it. The colour is the
    declaration the package claims it with ('ids: {step: ...}'), or the
    display-only 'rgba' of it, which a link setting it makes a picture of the
    assembly anyway.
    """
    if not isinstance(cmf_override, dict) or not cmf_override.get("color"):
        return None
    from ...cmf_conventions import reference_for

    reference = reference_for(
        project.ctx, project.name, "color", cmf_override["color"], cmf_override.get("rgba"), "step"
    )
    if reference is None:
        return None
    return {"color": reference, "sourceCmf": "color"}


def import_urdf_action(project: Project, assembly_file: str, config: dict, replace: bool = False) -> str:
    """Import a URDF as the parts, interfaces and .assy that say the same thing.

    This is the same conversion ``pc convert assembly -t assy`` performs on a
    URDF assembly the package already declares, so it is done the same way: the
    URDF is registered as an assembly of the package for the length of the
    conversion and dropped again, leaving only what the conversion produced.
    Registering it in memory rather than writing it to 'partcad.yaml' first is
    what lets the source file live anywhere - the STEP import reads its file
    where it lies too. What it declares, and every file it writes, is refused
    where the package has it already, unless 'replace' -- before anything is
    written into the package (see 'import_converted').
    """
    from .convert import import_converted, standing_in, urdf_to_assy

    name = Path(assembly_file).stem
    what = "'%s'" % Path(assembly_file).name
    refused = already_declared([project.conflict_on_disk("assembly", name)], "Not importing " + what)
    if refused is not None and (not replace or not refused.replaceable):
        raise refused

    urdf_config = {"type": "urdf", "path": str(Path(assembly_file).resolve())}
    # What the URDF reader takes from an assembly's declaration. An import has
    # nowhere to put them yet, but they arrive through 'config' when a caller
    # (the JSON-RPC service, a test) supplies them.
    for key in ("desc", "ignoreCollision", "packagePaths", "strict"):
        if config.get(key) is not None:
            urdf_config[key] = config[key]

    sections = import_converted(
        project,
        lambda out_dir: urdf_to_assy(project, name, urdf_config, out_dir),
        replace,
        what,
        stand_in=standing_in(project, "assembly", name, urdf_config),
    )
    pc_logging.info(
        "Imported the URDF '%s' as %d parts and %d interfaces"
        % (name, len(sections["parts"]), len(sections["interfaces"]))
    )
    return name


def _read_gltf_tree(project: Project, assembly_file: str, name: str) -> dict:
    """The tree the 'gltf' assembly type reads 'assembly_file' as: a part per mesh, each a '.glb' it wrote.

    The file is declared as a 'gltf' assembly of the package for the length of
    the read and dropped again, as 'import_urdf_action' does with a URDF, so the
    very reader the type uses - in its sandbox, with its requirements - is the
    one that reads it here.
    """
    if project.get_assembly_config(name) is not None:
        raise ValueError(
            "The package already has an assembly named '%s'; rename the glTF file or remove it first" % name
        )
    known = project.object_configs("assembly")
    known[name] = {"type": "gltf", "path": str(Path(assembly_file).resolve())}
    try:
        assembly = project.get_assembly(name)
        factory = getattr(assembly, "import_factory", None)
        if factory is None:
            raise ValueError("'%s' could not be read as a glTF assembly" % assembly_file)
        result = asyncio.run(factory.read_async())
    finally:
        # Whatever happened, the package must not be left declaring an assembly
        # that 'partcad.yaml' knows nothing about.
        known.pop(name, None)
        project.assemblies.pop(name, None)
    return result["root"]


def _read_port_connected(project: Project, file_type: str, assembly_file: str, output_folder: str):
    """'(root, connections)': the tree the '<file_type>' reader reads 'assembly_file' as, and the ports it connects.

    Run as the assembly type runs it - the reader its 'import:' declaration
    names, with its requirements, in its sandbox - but into 'output_folder',
    which the import copies the parts out of.
    """
    from ... import output
    from ...assembly_factory_imported import run_reader_async

    impl = output.import_declaration(project.ctx, project, file_type)
    if impl is None:
        raise ValueError("No 'import:' section declares the '%s' format" % file_type)
    source = Path(assembly_file).resolve()
    request = dict(
        impl.parameters,
        source_file=str(source),
        base_dir=str(source.parent),
        output_folder=str(output_folder),
        kind="assembly",
        object_name=source.stem,
    )
    result = asyncio.run(run_reader_async(project.ctx, impl, request))
    for warning in result.get("warnings") or []:
        pc_logging.warning("%s: %s" % (source.name, warning))
    return result["root"], result.get("connections") or []


# The assembly formats whose file *is* the compound of the assembly when it is
# read as a part of the same type: one shape holding every solid or mesh in it,
# placed and coloured as the file has them.
COMPOUND_AS_PART = ("step", "gltf", "ifc")

# The assembly formats read by an 'import:' reader that writes a part file per
# part and says, of a file that connects its parts through ports, which ports
# it connects ('connections'): imported with 'connectPorts:' (see
# 'import_ports').
PORT_CONNECTED = ("ifc",)


def _part_name_refusal(project: Project, name: str, replace: bool = False, what: Optional[str] = None):
    """The refusal of a new part called 'name' in 'project' (an 'AlreadyDeclared'), or None.

    Read from 'partcad.yaml' as it is on disk, and only from it: what this
    process added since the package was loaded is there, and what it took out
    is not -- the package as loaded would still say so. With 'replace', only a
    name another declaration's 'aliases:' asks for is in the way. 'what' is what
    was being done, for the message.
    """
    refused = already_declared([project.conflict_on_disk("part", name)], what)
    if refused is not None and (not replace or not refused.replaceable):
        return refused
    return None


def import_compound_action(
    project: Project,
    file_type: str,
    assembly_file: str,
    config: dict,
    name: Optional[str] = None,
    replace: bool = False,
) -> str:
    """Import an assembly file as one part: the compound of the assembly it holds.

    See the module's docstring for which formats are imported as they are and
    which are written as the STEP of their compound. 'name' is the part's,
    the file's own name by default. Returns the part's name.
    """
    name = name or Path(assembly_file).stem
    refusal = _part_name_refusal(
        project, name, replace, "Not importing '%s' as the part '%s'" % (Path(assembly_file).name, name)
    )
    if refusal is not None:
        raise refusal
    if file_type in COMPOUND_AS_PART:
        import_part_action(project, file_type, name, assembly_file, config, compound=True, replace=replace)
        return name

    from ... import assembly_compound
    from .convert import standing_in

    # An assembly the package declares under the name was refused above,
    # unless 'replace': then the part takes the name, and the assembly is set
    # aside while the file is read under it ('standing_in').
    target = Path(project.config_dir).resolve() / ("%s.step" % name)
    if target.is_dir():
        raise ValueError("'%s' is a folder, where the compound of '%s' is written" % (target, assembly_file))
    if target.exists() and not replace:
        raise AlreadyDeclared(
            "'%s' is in the way; rename the %s file or remove it first, or say '--replace' to replace it"
            % (target, file_type.upper())
        )

    declaration = {"type": file_type, "path": str(Path(assembly_file).resolve())}
    for key in ("ignoreCollision", "packagePaths", "strict"):
        if config.get(key) is not None:
            declaration[key] = config[key]
    staging_root = Path(project.ctx.user_config.internal_state_dir) / "import"
    staging_root.mkdir(parents=True, exist_ok=True)
    # Held through its descriptor ('records.staging'), and read back through it.
    with records.staging("compound-", directory=staging_root) as staging:
        # Written beside the package and copied in only once it is there: a
        # failed export leaves no file at all, where with 'replace' one written
        # in place would leave the old 'target' to be declared as the new one.
        staged = Path(staging) / target.name
        with standing_in(project, "assembly", name, declaration):
            assembly = project.get_assembly(name)
            if assembly is None:
                raise ValueError("'%s' could not be read as a %s assembly" % (assembly_file, file_type.upper()))
            part = assembly_compound.view(assembly)
            rendered = asyncio.run(part.render_async(project.ctx, "step", project=project, filepath=str(staged)))
        # The export's word as well as the file: a failed export can leave one
        # behind, empty or half-written, without raising.
        answer = (rendered or {}).get("step") if isinstance(rendered, dict) else None
        if not records.is_written_file(str(staged)) or not isinstance(answer, dict) or not answer.get("success", False):
            raise RuntimeError("The compound of '%s' could not be written; the log says why" % assembly_file)
        # Asked again under the lock the copy and the declaration are made
        # under: what is in the way now is what is replaced.
        with project._editing():
            refusal = _part_name_refusal(
                project, name, replace, "Not importing '%s' as the part '%s'" % (Path(assembly_file).name, name)
            )
            if refusal is not None:
                raise refusal
            if target.is_dir() or (target.exists() and not replace):
                raise AlreadyDeclared(
                    "'%s' is in the way; rename the %s file or remove it first, or say '--replace' to replace it"
                    % (target, file_type.upper())
                )
            records.copy_back(str(staged), str(target))
            if not add_part_action(project, "step", str(target), config, replace=replace):
                raise ValueError("The part '%s' was not declared in '%s'" % (name, project.name))
    pc_logging.info("Imported the %s '%s' as one part" % (file_type.upper(), name))
    return name


def _part_nodes(node):
    """Every part node of a tree the reader returned."""
    if node is None:
        return
    if node["type"] == "part":
        yield node
    for child in node.get("links", []):
        yield from _part_nodes(child)


def _declared_nodes(node):
    """Every node of a tree the reader returned that the import declares a part of.

    Its part nodes, and each sub-assembly the reader says is one part as well
    (an IFC element of several bodies, which is a part per body and the whole
    element besides: see 'import_ifc.py').
    """
    if node is None:
        return
    if node["type"] == "part" or node.get("part_file"):
        yield node
    for child in node.get("links", []):
        yield from _declared_nodes(child)


def _declared(project: Project, strict: bool = False) -> dict:
    """'partcad.yaml' as it is on disk, rendered as loading renders it: see 'Project.config_on_disk'."""
    from .convert import on_disk

    return on_disk(project, strict=strict)


# The first line of every link's '.assy' an import writes: what says the file is
# the import's to write over when the same file is imported again, and not one
# its author made at that path. A YAML comment, so it is not part of what the
# file declares, and without a delimiter of a template in it.
LINK_MARK = "# Written by 'pc import assembly', which writes over it when the same file is imported again."

# The second line: the interfaces the import declared the link implementing, a
# JSON list. 'partcad.yaml' says which the link implements, and anybody can add
# one of their own there; this says which of those the import declared, and so
# which of the interfaces of those names are the import's to write over.
IMPLEMENTS_MARK = "# The interfaces the import declared it implementing:"


def _marked(path: Path) -> bool:
    """Whether the file at 'path' starts with 'LINK_MARK': whether an import wrote it."""
    try:
        with open(path, encoding="utf-8") as file:
            return file.readline().rstrip("\r\n") == LINK_MARK
    except (OSError, UnicodeDecodeError):
        return False


def _recorded_interfaces(path: Path) -> set:
    """The interfaces the file at 'path' records the import declared it implementing ('IMPLEMENTS_MARK'); none if not."""
    try:
        with open(path, encoding="utf-8") as file:
            file.readline()
            line = file.readline().rstrip("\r\n")
    except (OSError, UnicodeDecodeError):
        return set()
    if not line.startswith(IMPLEMENTS_MARK):
        return set()
    try:
        names = json.loads(line[len(IMPLEMENTS_MARK) :])
    except ValueError:
        return set()
    return {name for name in names if isinstance(name, str)} if isinstance(names, list) else set()


def _declared_files(config: dict, project_root: Path, besides=()) -> dict:
    """{file: (kind, name)} for every file a declaration in 'config' names, resolved, but the assemblies 'besides'.

    A declaration's 'path', and the '<name>.assy' an ASSY assembly that states
    none is read from.
    """
    files = {}
    for kind, section in object_names.SECTIONS.items():
        declarations = config.get(section)
        if not isinstance(declarations, dict):
            continue
        for name, declaration in declarations.items():
            if kind == "software" and isinstance(declaration, str):
                # The short form of a software object is the path of its file.
                declaration = {"path": declaration}
            if not isinstance(declaration, dict) or (kind == "assembly" and name in besides):
                continue
            path = declaration.get("path")
            if path is None and kind == "assembly" and declaration.get("type", "assy") == "assy":
                path = "%s.assy" % name
            if path is None:
                continue
            try:
                files.setdefault((project_root / str(path)).resolve(), (kind, str(name)))
            except (OSError, RuntimeError, ValueError):
                continue
    return files


def _imported_interfaces(assemblies: dict, project_root: Path, links) -> set:
    """The interfaces that 'links' implement as an import declared them to.

    Each is in the link's 'implements' and recorded in its file, which starts
    with 'LINK_MARK' ('IMPLEMENTS_MARK'): an interface somebody added to the
    declaration is not the import's, whatever it is named. 'links' are the
    links this import writes: what another import's links implement says
    nothing about whether this one declared it.
    """
    names = set()
    for name, declaration in assemblies.items():
        if (
            name in links
            and isinstance(declaration, dict)
            and declaration.get("type") == "assy"
            and declaration.get("path") is not None
            and isinstance(declaration.get("implements"), dict)
        ):
            path = (project_root / str(declaration["path"])).resolve()
            if _marked(path):
                names.update(set(declaration["implements"]) & _recorded_interfaces(path))
    return names


def _named(value):
    """Every string in 'value', and every key of a mapping in it."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _named(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _named(item)
    elif isinstance(value, str):
        yield value


def _obsolete_interfaces(config: dict, project_root: Path, plan) -> set:
    """The interfaces an earlier import of this file declared that this one does not: removed as it writes its own.

    Only those its links say it declared ('_imported_interfaces'), and only
    where no other declaration of the package names one -- an object that
    implements it, or an interface that mates or inherits it. A per-pair plug
    the file no longer bounds is one: left declared, nothing would say it is
    the import's when the file bounds the pair again.
    """
    links = {obj for obj, _ in plan.links}
    declared = config.get("interfaces") or {}
    obsolete = {
        name
        for name in _imported_interfaces(config.get("assemblies") or {}, project_root, links)
        if name in declared and name not in plan.interfaces
    }
    for section in object_names.SECTIONS.values():
        for name, declaration in (config.get(section) or {}).items():
            if obsolete and not (
                (section == "assemblies" and name in links) or (section == "interfaces" and name in obsolete)
            ):
                obsolete -= set(_named(declaration))
    return obsolete


def _plain(value):
    """'value' with every number a float and every sequence a list: as YAML reads back what was written."""
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return value


def _mechanism_refusals(project: Project, plan, project_root: Path) -> list:
    """Why the objects a mechanism is imported as cannot be written, one reason each; none if they can.

    A link's assembly is written over only where it is what an earlier import
    wrote: 'partcad.yaml' declares it as the '.assy' file it would be written
    to, that file starts with 'LINK_MARK', and no other declaration of the
    package names the file. An interface is written over only where it is
    declared with the ports, and the socket it mates, that this import declares
    it with, and a link of this file an import wrote implements it as the
    import declared it to. An assembly or an interface of that name declared otherwise, an
    object of another kind with its name, a file at a link's path that no such
    declaration owns or that is not marked, a file another declaration names,
    and one path two links come to are each in the way.
    """
    config = _declared(project)
    declared = config.get("assemblies") or {}
    declared_interfaces = config.get("interfaces") or {}
    # Every file the package's declarations name, but the links': two of those
    # on one file are two links on one path, which is said as such below.
    claims = _declared_files(config, project_root, besides={obj for obj, _ in plan.links})
    refusals = []
    destinations = {}
    for obj, _ in plan.links:
        path = (project_root / ("%s.assy" % obj)).resolve()
        if path in destinations:
            # Two names, one file: a link already there that leads elsewhere.
            refusals.append("the links '%s' and '%s' would both be written to '%s'" % (destinations[path], obj, path))
            continue
        destinations[path] = obj
        taken = project.name_taken("assembly", obj, config)
        if taken:
            refusals.append(taken)
            continue
        if path in claims:
            refusals.append(
                "'%s', the file of the link '%s', is the file of the %s '%s' too; rename it or remove it first"
                % (path, obj, *claims[path])
            )
            continue
        existing = declared.get(obj)
        declared_here = (
            isinstance(existing, dict)
            and existing.get("type") == "assy"
            and existing.get("path") is not None
            and (project_root / str(existing["path"])).resolve() == path
        )
        if existing is not None and not declared_here:
            refusals.append("the package already has an assembly named '%s' that is not a link of this file" % obj)
        elif declared_here and not _marked(path):
            # Declared as an import declares it, but nothing says an import
            # wrote the file: somebody can declare an assembly of that name.
            refusals.append(
                "the assembly '%s' is declared at '%s', which is not a file an import wrote; rename it or remove it "
                "first" % (obj, path)
            )
        elif existing is None and (path.exists() or (project_root / ("%s.assy" % obj)).is_symlink()):
            refusals.append("'%s' is in the way of the link '%s'; rename it or remove it first" % (path, obj))
    # What an earlier import of this file's links implement is this import's:
    # an interface that only looks like one -- its ports and the socket it
    # mates -- is not evidence, and neither is another import's link.
    imported = _imported_interfaces(declared, project_root, {obj for obj, _ in plan.links})
    for name, interface in plan.interfaces.items():
        taken = project.name_taken("interface", name, config)
        if taken:
            refusals.append(taken)
            continue
        existing = declared_interfaces.get(name)
        ours = (
            isinstance(existing, dict)
            and _plain(existing.get("ports")) == _plain(interface.get("ports"))
            and existing.get("mates") == interface.get("mates")
            and name in imported
        )
        if existing is not None and not ours:
            refusals.append(
                "the package already has an interface named '%s' that is not one this file's mechanism is "
                "imported with" % name
            )
    return refusals


def _write_links(project: Project, plan, links_of, yaml, project_root: Path, written: list) -> CommentedMap:
    """Write each link's '.assy' and return their declarations.

    Adds to 'written' each file, with what it held before -- None if it was
    not there -- before it is written, so that a caller can put it back.
    """
    from .convert import _location

    assemblies = CommentedMap()
    for obj, tree in plan.links:
        path = project_root / ("%s.assy" % obj)
        path.parent.mkdir(parents=True, exist_ok=True)
        description = literal(plan.descriptions[obj])
        resolved = path.resolve()
        written.append((resolved, resolved.read_bytes() if resolved.exists() else None))
        with open(path, "w", encoding="utf-8") as file:
            file.write(LINK_MARK + "\n")
            file.write("%s %s\n" % (IMPLEMENTS_MARK, json.dumps(sorted(plan.implements.get(obj, {})))))
            yaml.dump({"name": Path(obj).name, "description": description, "links": links_of(tree)}, file)
        declaration = CommentedMap()
        declaration["type"] = "assy"
        declaration["path"] = path.relative_to(project_root).as_posix()
        declaration["desc"] = description
        implements = CommentedMap()
        for interface, instances in plan.implements.get(obj, {}).items():
            implements[interface] = CommentedMap(
                (instance, _location(location)) for instance, location in instances.items()
            )
        if implements:
            declaration["implements"] = implements
        assemblies[obj] = declaration
    return assemblies


def _mechanism_nodes(plan) -> list:
    """The links of the top-level ``.assy`` that place a mechanism's links, as they are written."""
    from .convert import _flow, _flow_map, _location

    nodes = []
    for node in plan.nodes:
        node = CommentedMap(node)
        if "location" in node:
            node["location"] = _location(node["location"])
        connect = node.get("connect")
        if connect is not None:
            connect = node["connect"] = CommentedMap(connect)
            motion = connect.get("motion")
            if motion is not None:
                motion = connect["motion"] = CommentedMap(motion)
                if "limits" in motion:
                    motion["limits"] = _flow_map(motion["limits"])
                if "axis" in motion:
                    motion["axis"] = _flow(motion["axis"])
            if "toParams" in connect:
                connect["toParams"] = _flow_map(connect["toParams"])
            if "how" in connect:
                connect["how"] = _flow_map(connect["how"])
        nodes.append(node)
    return nodes


def _contents(path) -> Optional[bytes]:
    """What the file at 'path' holds, or None if it cannot be read."""
    try:
        return Path(path).read_bytes()
    except OSError:
        return None


def _identity(path) -> Optional[tuple]:
    """Which file is at 'path', as the file system tells them apart -- one put there in place of it is another --
    or None if it cannot be asked."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return stat.st_dev, stat.st_ino


def _replaced(path, before: tuple) -> Optional[bool]:
    """Whether the file at 'path' was replaced since it was 'before' ('_identity', '_contents'); None if unknown.

    Either is enough to say it was: a replacement gives the path another file,
    whatever it holds -- the same bytes, on a re-import that changes no
    declaration -- and a file that cannot be told from another still shows
    what it now holds. Only the identity can say it was not: the same bytes
    are what a replacement by them leaves too.
    """
    identity, contents = before
    now = _identity(path), _contents(path)
    if now == (None, None):
        return None
    if before == (None, None):
        # Nothing was there to be asked, and something is now.
        return True
    if None not in (contents, now[1]) and now[1] != contents:
        return True
    if None not in (identity, now[0]):
        return now[0] != identity
    return None


def _put_back_config(project: Project, before: Optional[bytes]) -> None:
    """Make 'partcad.yaml' hold 'before' again, in one replacement of it; said beside the failure if it cannot be."""
    if before is None or _contents(project.config_path) == before:
        return
    tmp_path = "%s.tmp" % project.config_path
    try:
        with open(tmp_path, "wb") as file:
            file.write(before)
        os.replace(tmp_path, project.config_path)
    except OSError as error:
        pc_logging.warning(
            "'%s' could not be put back as it was (%s): it declares the parts this import copied in"
            % (project.config_path, error)
        )


def _write_mechanism(project: Project, plan, links_of, root_file: Path, write_root, written: list):
    """Write the parts, the link assemblies and the interfaces a mechanism needs, and the top-level ``.assy``.

    Each link is an ``.assy`` of its own, holding its parts where the file
    draws them, and declared with the sockets and plugs it implements. The
    links of the top-level ``.assy`` -- what no link holds, and the links that
    place the mechanism's -- go to 'write_root', which writes 'root_file' with
    them and returns what it wrote; that is what this returns (see
    'import_mechanism'). 'links_of' registers each part it meets, adding its
    file to 'written' as every file this writes is. Called under the edit lock,
    once '_mechanism_refusals' has found nothing.
    """
    from .convert import _location, _refresh_config, _write_config

    # Unfolded: ruamel folds a long plain scalar - a link's description - and
    # leaves a space at the end of the line it folds.
    yaml = YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.width = 4096

    project_root = Path(project.config_dir).resolve()
    with project._editing():
        # Every file this import writes -- each part, each link and the
        # top-level '.assy' -- with what it held before, and 'partcad.yaml' as
        # it was: put back if the import fails before 'partcad.yaml' declares
        # the links. A file that was not there would be in the way of the next
        # attempt, and one an earlier import wrote is what the declarations
        # left in place say its object holds.
        original = _contents(project.config_path)
        placed = _mechanism_nodes(plan)
        # Asked before a link is written over: its file says what the last
        # import declared.
        obsolete = _obsolete_interfaces(_declared(project), project_root, plan)
        about_to_replace = None
        try:
            unclaimed = links_of(plan.unclaimed)
            assemblies = _write_links(project, plan, links_of, yaml, project_root, written)
            interfaces = CommentedMap()
            for name, interface in plan.interfaces.items():
                entry = CommentedMap(interface)
                entry["desc"] = literal(entry.get("desc"))
                entry["ports"] = CommentedMap(
                    (port, None if location is None else _location(location))
                    for port, location in interface["ports"].items()
                )
                interfaces[name] = entry
            sections = {
                "interfaces": dict(interfaces, **{name: None for name in sorted(obsolete)}),
                "assemblies": assemblies,
            }
            # The top-level '.assy' too: it names the interfaces' instances
            # the declarations below define, so it is replaced with them, and
            # put back with the links if they are not.
            root_file = Path(root_file).resolve()
            written.append((root_file, root_file.read_bytes() if root_file.exists() else None))
            root = write_root(unclaimed + placed)
            # Which file 'partcad.yaml' is, and what it holds, as it is about to
            # be replaced -- after the parts are declared, which writes it too:
            # something can fail after the replacement and before
            # '_write_config' returns, and only the file says which side of it
            # the failure came on.
            about_to_replace = _identity(project.config_path), _contents(project.config_path)
            config = _write_config(project, sections)
        except BaseException:
            replaced = None if about_to_replace is None else _replaced(project.config_path, about_to_replace)
            if replaced is None and about_to_replace is not None:
                pc_logging.warning(
                    "Whether '%s' was replaced, and so declares what this import wrote, cannot be told: "
                    "what it wrote is left as it is" % project.config_path
                )
                raise
            if replaced:
                # 'partcad.yaml' was replaced before what failed: it declares
                # the files, which are left as they are past here.
                raise
            for path, before in reversed(written):
                try:
                    if before is None:
                        path.unlink()
                    else:
                        path.write_bytes(before)
                except OSError as error:
                    # What failed the import is what is raised; this is said
                    # beside it, since the file is left as this import wrote it.
                    pc_logging.warning(
                        "'%s' could not be %s (%s): importing the file again writes it anew"
                        % (path, "removed" if before is None else "put back as it was", error)
                    )
            # Registering the parts declared them.
            _put_back_config(project, original)
            raise
        # Past here 'partcad.yaml' declares the files: whatever goes wrong
        # leaves them, as it leaves the declarations. Kept in memory as a load
        # reads them -- rendered -- rather than as written for that.
        for name, entry in assemblies.items():
            entry["desc"] = plan.descriptions[name]
        for name, entry in interfaces.items():
            entry["desc"] = plan.interfaces[name].get("desc")
        _refresh_config(project, config, sections)
    return root


def import_assy_action(
    project: Project,
    file_type: str,
    assembly_file: str,
    config: dict,
    compound: bool = False,
    replace: bool = False,
) -> str:
    """
    Imports an assembly into the project, supporting multiple file formats.

    Steps:
      1) A sandbox reads the assembly file, splits it into zeroed parts written
         as STEP files into a folder of PartCAD's own, and returns a
         hierarchical data tree.
      2) Each unique part is copied into the package and registered there.
      3) The tree is written out as an .assy file and added to the project.

    Supported formats:
      - STEP (.step, .stp)
      - glTF (.gltf, .glb), whose tree the 'gltf' assembly type's reader gives
      - IFC (.ifc), whose tree the 'ifc' assembly type's reader gives, with
        each part declaring its ports and connected by them ('import_ports')
      - URDF (.urdf), which takes the path through 'import_urdf_action'

    'compound' imports the file as one part instead, its compound
    ('import_compound_action'). Returns the name of what was imported: the one
    it is declared under ('Arm/arm' for 'Arm.step', whose root is 'arm').

    Every declaration it would write -- the assembly, each part -- is refused
    where the package declares that name already, and every file it would write
    where a different one is there, unless 'replace'.
    """
    config = config or {}

    file_path = Path(assembly_file)
    if not file_path.exists():
        raise FileNotFoundError(f"File '{assembly_file}' not found.")

    # Before the file is read: what reading it leads to is written into the
    # package, and a revision of one is never written to.
    why = project.not_written_to()
    if why is not None:
        raise ValueError(f"'{assembly_file}' cannot be imported into '{project.name}': {why}")

    pc_logging.info(f"Starting import of assembly: {project.rel_path(assembly_file)} (Type: {file_type})")

    if compound:
        return import_compound_action(project, file_type, assembly_file, config, replace=replace)

    if file_type == "urdf":
        return import_urdf_action(project, assembly_file, config, replace=replace)

    # The parts are read into a folder of PartCAD's own, and copied into the
    # package as each is registered: an import refused once the file has been
    # read writes nothing into the package, and replaces none of its parts.
    staging_root = Path(project.ctx.user_config.internal_state_dir) / "import"
    staging_root.mkdir(parents=True, exist_ok=True)
    # Held through its descriptor ('records.staging'), as the compound's beside
    # it is: the sandboxed reader writes the parts into it, and they are copied
    # into the package through what was made ('records.copy_back'), never by its
    # path - which a process the reader left behind can swap for a link.
    with records.staging("read-", directory=staging_root) as staging:
        return _import_tree(project, file_type, file_path, config, Path(staging), replace)


def _tree_refusals(project: Project, assembly_name: str, assy_file: Path, part_kind: str, parts) -> list:
    """What importing a tree would replace: declarations of its names, and files at its paths.

    'parts' is '(name, part_file)' of every part it declares.

    The '.assy' it writes is written anew whatever is there, so any file there
    is in the way unless the assembly of that name is (which says so already);
    a part's file is in the way only where it is not the same file.
    """
    config = _declared(project, strict=True)
    # What an edit by name could replace: a key only a template spells is not.
    written = project.written_on_disk(strict=True)
    refusals = []
    conflict = project.declared_conflict("assembly", assembly_name, config, written)
    if conflict is not None:
        refusals.append(conflict)
    if assy_file.is_dir():
        refusals.append("'%s' is a folder, where the import writes a file" % project.rel_path(assy_file))
    elif conflict is None and (assy_file.exists() or assy_file.is_symlink()):
        refusals.append("'%s' is in the package already: %s" % (project.rel_path(assy_file), REPLACE_HINT))
    seen = set()
    for name, part_file in parts:
        if name in seen:
            continue
        seen.add(name)
        if name == assembly_name:
            # The file's root is named as one of its parts, and both would be
            # declared under one name: no replacing makes one object of them.
            refusals.append(
                "it would declare both the assembly and its part '%s', and a name means one object of a package "
                "whatever its kind; import the file with 'pc import part' if it is the one part" % name
            )
            continue
        conflict = project.declared_conflict("part", name, config, written)
        if conflict is not None:
            refusals.append(conflict)
        # Asked whatever the declaration says: a folder is in the way of a
        # declaration replaced as much as of a new one.
        target = part_file_path(project, part_kind, name, part_file)
        if target.is_dir():
            refusals.append("'%s' is a folder, where the import writes a file" % project.rel_path(target))
        elif conflict is None and target.exists() and Path(part_file).read_bytes() != target.read_bytes():
            refusals.append(
                "'%s' is in the package already and is a different file: say '--replace' to replace it"
                % project.rel_path(target)
            )
    return refusals


def _import_tree(
    project: Project, file_type: str, file_path: Path, config: dict, staging: Path, replace: bool = False
) -> str:
    """The import of an assembly file that is read as a tree, its parts read into 'staging' first."""
    assembly_file = str(file_path)
    assembly_name = file_path.stem
    project_root = Path(project.config_dir).resolve()
    output_folder = project_root / assembly_name

    mechanism = None
    # How the parts are placed when the file connects them through ports.
    ports_plan = None
    root: dict
    if file_type == "gltf":
        root = _read_gltf_tree(project, assembly_file, assembly_name)
        part_kind = "gltf"
    elif file_type in PORT_CONNECTED:
        from .import_ports import plan as plan_ports

        root, connections = _read_port_connected(project, file_type, assembly_file, str(staging))
        part_kind = file_type
        nodes = [node for node in root.get("links") or [] if node.get("type") == "part"]
        # An element of several bodies, a part per body, connected by nothing:
        # its ports are the element's, and it is left whole when it has any.
        groups = [node for node in root.get("links") or [] if node.get("type") == "assembly"]
        ports_plan = plan_ports(nodes, connections)
        for warning in ports_plan.warnings:
            pc_logging.warning("%s: %s" % (assembly_name, warning))
        for note in ports_plan.notes:
            pc_logging.info("%s: %s" % (assembly_name, note))
        # In the order the '.assy' lists them: each connected part after the
        # one it is connected to.
        by_name = {node["name"]: node for node in nodes}
        root = dict(root, links=[by_name[name] for name in ports_plan.order] + groups)
        pc_logging.info(
            "Connecting %d of the %d parts of '%s' by the ports the file connects"
            % (ports_plan.connected(), len(nodes), file_path.name)
        )
    else:
        root, mechanism = asyncio.run(
            read_assembly_tree(
                project.ctx,
                str(file_path.resolve()),
                str(staging),
                file_type=file_type,
                precision=5,
                mechanism=True,
            )
        )
        part_kind = "step"
        held, _ = records.holder(str(staging))
        if held is not None and not held.still_there():
            # The reader - somebody else's code, in a sandbox - put something
            # else in the place of the folder it was handed: what is there now
            # is nothing it wrote, and nothing of it is imported.
            raise ValueError(
                "The folder '%s' the parts of '%s' were read into was replaced while they were: nothing of it is "
                "imported" % (staging, file_path.name)
            )

    def part_name(part_file: str) -> str:
        """The name the part 'part_file' is registered under.

        Every reader writes its parts outside the package -- a STEP file's into
        'staging', a glTF's where its reader keeps what it generates -- and
        registering one copies it into the assembly's folder.
        """
        return "%s/%s" % (assembly_name, Path(part_file).stem)

    def part_name_of(node) -> str:
        """The name the part a node becomes is declared under: its file's, or a body's own.

        One file can be several parts, each of it built with values of its own
        ('part_parameters': an IFC element's bodies, each the element's file
        read for one of them), and each is then named as the node is.
        """
        if node.get("part_parameters"):
            return "%s/%s" % (assembly_name, node["name"])
        return part_name(node["part_file"])

    # The joints, when the file states how its parts move.
    plan = None
    if mechanism:
        from .import_mechanism import plan as plan_mechanism

        # The names the parts and the whole file's assembly are given, which
        # no interface or link is: a component may be called 'pair-socket'.
        reserved = {part_name_of(node) for node in _declared_nodes(root)}
        reserved.add("%s/%s" % (assembly_name, Path(root["name"]).name))
        plan = plan_mechanism(root, mechanism, assembly_name, precision=5, reserved=reserved)
        for warning in plan.warnings:
            pc_logging.warning("%s: %s" % (assembly_name, warning))
        if not plan.links:
            plan = None
        else:
            pc_logging.info(
                "Importing the mechanism '%s': %d link(s) and %d joint(s)"
                % (
                    mechanism.get("name") or assembly_name,
                    len(plan.links),
                    sum(1 for node in plan.nodes if "connect" in node),
                )
            )

    # Register each unique part exactly once. The reader deduplicates by
    # geometry, so distinct nodes may point at the same part file; they share one
    # registered part and differ only by their location.
    #
    # '--desc' describes the assembly and nothing in it: each part is described
    # by what the file says of the product it is (see
    # 'step_metadata.descriptions'), and not at all where the file says nothing.
    #
    # Products that share their geometry share a part, described as the first
    # of them is; each of the others that the file describes otherwise says so
    # on its own link ('description').
    part_config = {key: value for key, value in config.items() if key != "desc"}
    registered: dict = {}
    # The files a mechanism's import writes, with what each held before (see
    # '_write_mechanism'); an import of no mechanism has nothing to put back.
    written = None if plan is None else []

    def register(node, description=None):
        """The name of the part 'node' is, registered on first use, and what that part is described as."""
        part_file = str(Path(node["part_file"]).resolve())
        name = part_name_of(node)
        if name in registered:
            return registered[name]
        if written is not None:
            target = part_file_path(project, part_kind, name, part_file)
            written.append((target, target.read_bytes() if target.exists() else None))
        declaration = dict(part_config, desc=literal(description)) if description else part_config
        parameters = node.get("part_parameters")
        if parameters:
            # Which of what the file holds the part is (see 'part_name_of').
            declaration = dict(declaration, parameters=parameters)
        elif ports_plan is not None:
            # Its ports, as the file states them: how two the file connects
            # differ is the connection's (see 'import_ports').
            ports = ports_plan.ports.get(Path(part_file).stem)
            if ports:
                declaration = dict(declaration, ports=declared_ports(ports))
        import_part_action(
            project,
            part_kind,
            name,
            part_file,
            declaration,
            # Asked for every part before the first was copied (see
            # '_tree_refusals'); one this import has copied is its own to
            # declare.
            replace=True,
            # Each part's ports are said above, or it has none.
            discover_ports=False,
        )
        registered[name] = name, description
        return registered[name]

    def build(node):
        if node["type"] == "assembly":
            group = {"type": "assembly", "name": node["name"]}
            if node.get("description"):
                group["description"] = literal(node["description"])
            if node.get("location"):
                # Where the file places it, where a reader says so (an IFC
                # element of several bodies, whose bodies are at its origin);
                # a STEP reader folds every placement into the parts instead.
                location = CommentedSeq(node["location"])
                location.fa.set_flow_style()
                group["location"] = location
            group["links"] = [build(child) for child in node.get("links", [])]
            if node.get("part_file") and part_name_of(node) != declared_name:
                # One part as well, placed nowhere: for the few that are wanted
                # whole. Not where the assembly has its name - a file of one
                # element - which is then that element, and its compound the one part.
                register(node, node.get("description") or node.get("part_desc"))
            return group
        location = CommentedSeq(node["location"])
        location.fa.set_flow_style()
        name, described = register(node, node.get("description") or node.get("part_desc"))
        link = {"type": "part", "name": node["name"], "part": name}
        if node.get("description") and node["description"] != described:
            link["description"] = literal(node["description"])
        placement = ports_plan.placements.get(node["name"]) if ports_plan is not None else None
        if placement is not None and "connectPorts" in placement:
            # Connected to a part listed before it, by the ports the file
            # connects, rather than placed by coordinates: turned about them
            # and moved along them as the file has them ('toParams').
            from .convert import _flow_map

            connect = dict(placement["connectPorts"])
            if connect.get("toParams"):
                connect["toParams"] = _flow_map(connect["toParams"])
            link["connectPorts"] = _flow_map(connect)
        else:
            link["location"] = location
        also = ports_plan.also.get(node["name"]) if ports_plan is not None else None
        if also:
            from .convert import _flow_map

            link["alsoConnectPorts"] = [_flow_map(entry) for entry in also]
        params = _instance_params(project, node.get("cmf"))
        if params:
            link["params"] = params
        return link

    def links_of(node):
        # When the STEP root is a single part rather than an assembly, reference
        # it as the sole link - otherwise the part is registered but never linked
        # and the .assy comes out empty, silently losing the import.
        if node is None:
            return []
        built = build(node)
        return built["links"] if built["type"] == "assembly" else [built]

    yaml = YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)

    assy_name = Path(root["name"]).name
    assy_file_path = output_folder / f"{assy_name}.assy"
    # The name the assembly is declared under: its '.assy' in the package,
    # without the extension -- 'Arm/arm' -- and not the root's own name.
    declared_name = project.object_name_for("assemblies", "assy", str(assy_file_path)) or assy_name

    # Under one lock from the question to the last write: what is asked of
    # 'partcad.yaml' is what it still says when the answer is acted on.
    with project._editing():
        # Before anything is copied into the package, so that an import refused
        # writes nothing into it. With 'replace', only what no replacing frees.
        refused = already_declared(
            _tree_refusals(
                project,
                declared_name,
                assy_file_path,
                part_kind,
                [
                    (part_name_of(node), node["part_file"])
                    for node in _declared_nodes(root)
                    if node["type"] == "part" or part_name_of(node) != declared_name
                ],
            ),
            "Not importing '%s'" % file_path.name,
        )
        if refused is not None and (not replace or not refused.replaceable):
            raise refused
        if plan is not None:
            # Before a part is registered -- each is copied into the package
            # then -- so that an import refused writes nothing into it.
            refusals = _mechanism_refusals(project, plan, project_root)
            if refusals:
                raise ValueError("The mechanism cannot be imported: %s" % "; ".join(refusals))

        output_folder.mkdir(parents=True, exist_ok=True)

        # What the file says its root product is describes the assembly
        # unless '--desc' says otherwise.
        if not config.get("desc") and root.get("description"):
            config = dict(config, desc=literal(root["description"]))

        def write_root(links) -> dict:
            """Write the top-level '.assy' with 'links', and return what it holds."""
            data = {
                "name": root["name"].replace("\\", "/"),
                "description": config.get("desc", ""),
                "links": links,
            }
            with open(assy_file_path, "w", encoding="utf-8") as file:
                yaml.dump(data, file)
            return data

        if plan is None:
            write_root(links_of(root))
        else:
            assert written is not None  # a list whenever there is a plan
            _write_mechanism(project, plan, links_of, assy_file_path, write_root, written)

        # Add assembly to the project. Pass the absolute path: Project._validate_path
        # resolves a relative one against the *process* working directory, which is
        # not the package directory when the work runs in the detached daemon (cwd=/).
        # It relativizes the path to the package itself before storing it.
        if not project.add_assembly("assy", str(assy_file_path), config, replace=True):
            raise ValueError("The assembly '%s' was not declared in '%s'" % (declared_name, project.name))

    pc_logging.info(f"Successfully created assembly file: {project.rel_path(assy_file_path)}")

    return declared_name
