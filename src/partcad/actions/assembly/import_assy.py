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
from pathlib import Path
from typing import Optional

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError

from partcad_utils import object_names
from partcad_utils.config_template import literal

from ... import logging as pc_logging
from ...assembly_step_reader import read_assembly_tree
from ...project import Project
from ..part import add_part_action, import_part_action


def _instance_params(project, cmf_override):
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


def import_urdf_action(project: Project, assembly_file: str, config: dict) -> str:
    """Import a URDF as the parts, interfaces and .assy that say the same thing.

    This is the same conversion ``pc convert assembly -t assy`` performs on a
    URDF assembly the package already declares, so it is done the same way: the
    URDF is registered as an assembly of the package for the length of the
    conversion and dropped again, leaving only what the conversion produced.
    Registering it in memory rather than writing it to 'partcad.yaml' first is
    what lets the source file live anywhere - the STEP import reads its file
    where it lies too.
    """
    from .convert import apply_config, urdf_to_assy

    name = Path(assembly_file).stem
    if project.get_assembly_config(name) is not None:
        raise ValueError(
            "The package already has an assembly named '%s'; rename the URDF file or remove it first" % name
        )

    urdf_config = {"type": "urdf", "path": str(Path(assembly_file).resolve())}
    # What the URDF reader takes from an assembly's declaration. An import has
    # nowhere to put them yet, but they arrive through 'config' when a caller
    # (the JSON-RPC service, a test) supplies them.
    for key in ("desc", "ignoreCollision", "packagePaths", "strict"):
        if config.get(key) is not None:
            urdf_config[key] = config[key]

    known = project.object_configs("assembly")
    known[name] = urdf_config
    try:
        sections = urdf_to_assy(project, name, urdf_config, Path(project.config_dir).resolve())
    finally:
        # Whatever happened, the package must not be left declaring a URDF
        # assembly that 'partcad.yaml' knows nothing about.
        known.pop(name, None)
        project.assemblies.pop(name, None)

    apply_config(project, sections)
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


# The assembly formats whose file *is* the compound of the assembly when it is
# read as a part of the same type: one shape holding every solid or mesh in it,
# placed and coloured as the file has them.
COMPOUND_AS_PART = ("step", "gltf")


def _part_name_refusal(project: Project, name: str):
    """Why a new part cannot be called 'name' in 'project', or None.

    Read from 'partcad.yaml' as it is on disk as well as from the package as it
    was loaded: what this process added since is in the file and not in the
    package, and adding a part writes over a part of the same name silently.
    """
    try:
        with open(project.config_path, encoding="utf-8") as f:
            config = YAML(typ="safe").load(f) or {}
    except OSError:
        config = {}
    if project.get_part_config(name) is not None or name in (config.get("parts") or {}):
        return "The package already has a part named '%s'; rename the file or remove it first" % name
    return project.name_taken("part", name, config)


def import_compound_action(
    project: Project, file_type: str, assembly_file: str, config: dict, name: Optional[str] = None
) -> str:
    """Import an assembly file as one part: the compound of the assembly it holds.

    See the module's docstring for which formats are imported as they are and
    which are written as the STEP of their compound. 'name' is the part's,
    the file's own name by default. Returns the part's name.
    """
    name = name or Path(assembly_file).stem
    refusal = _part_name_refusal(project, name)
    if refusal is not None:
        raise ValueError(refusal)
    if file_type in COMPOUND_AS_PART:
        import_part_action(project, file_type, name, assembly_file, config, compound=True)
        return name

    from ... import assembly_compound

    if project.get_assembly_config(name) is not None:
        raise ValueError(
            "The package already has an assembly named '%s'; rename the %s file or remove it first"
            % (name, file_type.upper())
        )
    target = Path(project.config_dir).resolve() / ("%s.step" % name)
    if target.exists():
        raise ValueError("'%s' is in the way; rename the %s file or remove it first" % (target, file_type.upper()))

    declaration = {"type": file_type, "path": str(Path(assembly_file).resolve())}
    for key in ("ignoreCollision", "packagePaths", "strict"):
        if config.get(key) is not None:
            declaration[key] = config[key]
    known = project.object_configs("assembly")
    known[name] = declaration
    try:
        assembly = project.get_assembly(name)
        if assembly is None:
            raise ValueError("'%s' could not be read as a %s assembly" % (assembly_file, file_type.upper()))
        part = assembly_compound.view(assembly)
        asyncio.run(part.render_async(project.ctx, "step", project=project, filepath=str(target)))
    finally:
        # Whatever happened, the package must not be left declaring an assembly
        # that 'partcad.yaml' knows nothing about.
        known.pop(name, None)
        project.assemblies.pop(name, None)
    if not target.exists():
        raise RuntimeError("The compound of '%s' could not be written; the log says why" % assembly_file)

    add_part_action(project, "step", str(target), config)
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


def _declared(project: Project) -> dict:
    """'partcad.yaml' as it is on disk: what this process added since the package was loaded is there and not in it.

    The package's own configuration where the file is not plain YAML -- one
    that only rendering makes YAML.
    """
    try:
        with open(project.config_path, encoding="utf-8") as f:
            return YAML(typ="safe").load(f) or {}
    except (OSError, YAMLError):
        return project.config_obj


# The first line of every link's '.assy' an import writes: what says the file is
# the import's to write over when the same file is imported again, and not one
# its author made at that path. A YAML comment, so it is not part of what the
# file declares, and without a delimiter of a template in it.
LINK_MARK = "# Written by 'pc import assembly', which writes over it when the same file is imported again."


def _marked(path: Path) -> bool:
    """Whether the file at 'path' starts with 'LINK_MARK': whether an import wrote it."""
    try:
        with open(path, encoding="utf-8") as file:
            return file.readline().rstrip("\r\n") == LINK_MARK
    except (OSError, UnicodeDecodeError):
        return False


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
    """The interfaces that 'links' implement, of those an import wrote -- their files start with 'LINK_MARK'.

    'links' are the links this import writes: what another import's links
    implement says nothing about whether this one declared it.
    """
    names = set()
    for name, declaration in assemblies.items():
        if (
            name in links
            and isinstance(declaration, dict)
            and declaration.get("type") == "assy"
            and declaration.get("path") is not None
            and isinstance(declaration.get("implements"), dict)
            and _marked((project_root / str(declaration["path"])).resolve())
        ):
            names.update(declaration["implements"])
    return names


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
    it with, and a link of this file an import wrote implements it. An assembly or an interface of that name declared otherwise, an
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


def _write_mechanism(project: Project, plan, links_of) -> list:
    """Write the link assemblies and the interfaces a mechanism needs, and return the links that place them.

    Each link is an ``.assy`` of its own, holding its parts where the file
    draws them, and declared with the sockets and plugs it implements; the
    links returned go into the top-level ``.assy`` (see 'import_mechanism').
    """
    from .convert import _flow, _flow_map, _location, _refresh_config, _write_config

    # Unfolded: ruamel folds a long plain scalar - a link's description - and
    # leaves a space at the end of the line it folds.
    yaml = YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.width = 4096

    project_root = Path(project.config_dir).resolve()
    with project._editing():
        # Asked of 'partcad.yaml' as it is now, under the lock the edit below
        # takes, and before a file is written: nothing of the package's is
        # written over unless it is what an import of this file wrote.
        refusals = _mechanism_refusals(project, plan, project_root)
        if refusals:
            raise ValueError("The mechanism cannot be imported: %s" % "; ".join(refusals))

        # Every link file this import writes, with what it held before: put
        # back if the import fails before 'partcad.yaml' is replaced. A file
        # that was not there would be in the way of the next attempt, and one
        # an earlier import wrote is what the declarations left in place say
        # its link holds.
        written = []
        try:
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
            sections = {"interfaces": interfaces, "assemblies": assemblies}
            config = _write_config(project, sections)
        except BaseException:
            for path, before in reversed(written):
                try:
                    if before is None:
                        path.unlink()
                    else:
                        path.write_bytes(before)
                except OSError:
                    pass
            raise
        # Past here 'partcad.yaml' declares the files: whatever goes wrong
        # leaves them, as it leaves the declarations.
        _refresh_config(project, config, sections)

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


def import_assy_action(
    project: Project,
    file_type: str,
    assembly_file: str,
    config: dict,
    compound: bool = False,
) -> str:
    """
    Imports an assembly into the project, supporting multiple file formats.

    Steps:
      1) A sandbox reads the assembly file, splits it into zeroed parts written
         as STEP files, and returns a hierarchical data tree.
      2) Each unique part is registered into the project.
      3) The tree is written out as an .assy file and added to the project.

    Supported formats:
      - STEP (.step, .stp)
      - glTF (.gltf, .glb), whose tree the 'gltf' assembly type's reader gives
      - URDF (.urdf), which takes the path through 'import_urdf_action'

    'compound' imports the file as one part instead, its compound
    ('import_compound_action'). Returns the name of what was imported.
    """
    config = config or {}

    file_path = Path(assembly_file)
    if not file_path.exists():
        raise FileNotFoundError(f"File '{assembly_file}' not found.")

    pc_logging.info(f"Starting import of assembly: {project.rel_path(assembly_file)} (Type: {file_type})")

    if compound:
        return import_compound_action(project, file_type, assembly_file, config)

    if file_type == "urdf":
        return import_urdf_action(project, assembly_file, config)

    assembly_name = Path(assembly_file).stem
    project_root = Path(project.config_dir).resolve()
    output_folder = project_root / assembly_name

    mechanism = None
    if file_type == "gltf":
        root = _read_gltf_tree(project, assembly_file, assembly_name)
        part_kind = "gltf"
    else:
        root, mechanism = asyncio.run(
            read_assembly_tree(
                project.ctx,
                str(file_path.resolve()),
                str(output_folder),
                file_type=file_type,
                precision=5,
                mechanism=True,
            )
        )
        part_kind = "step"

    def part_name(part_file: str) -> str:
        """The name the part 'part_file' is registered under."""
        try:
            # Written into the package already (a STEP import's parts).
            return Path(part_file).resolve().with_suffix("").relative_to(project_root).as_posix()
        except ValueError:
            # Written where the reader keeps what it generates (a glTF's), and
            # copied into the assembly's folder by the import.
            return "%s/%s" % (assembly_name, Path(part_file).stem)

    # The joints, when the file states how its parts move.
    plan = None
    if mechanism:
        from .import_mechanism import plan as plan_mechanism

        # The names the parts and the whole file's assembly are given, which
        # no interface or link is: a component may be called 'pair-socket'.
        reserved = {part_name(node["part_file"]) for node in _part_nodes(root)}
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

    def register(part_file: str, description=None):
        """The name of the part 'part_file' is, registered on first use, and what that part is described as."""
        part_file = str(Path(part_file).resolve())
        if part_file in registered:
            return registered[part_file]
        name = part_name(part_file)
        import_part_action(
            project,
            part_kind,
            name,
            part_file,
            dict(part_config, desc=literal(description)) if description else part_config,
        )
        registered[part_file] = name, description
        return registered[part_file]

    def build(node):
        if node["type"] == "assembly":
            group = {"type": "assembly", "name": node["name"]}
            if node.get("description"):
                group["description"] = literal(node["description"])
            group["links"] = [build(child) for child in node.get("links", [])]
            return group
        location = CommentedSeq(node["location"])
        location.fa.set_flow_style()
        name, described = register(node["part_file"], node.get("description"))
        link = {"type": "part", "name": node["name"], "part": name}
        if node.get("description") and node["description"] != described:
            link["description"] = literal(node["description"])
        link["location"] = location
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

    output_folder.mkdir(parents=True, exist_ok=True)
    assy_name = Path(root["name"]).name
    assy_file_path = output_folder / f"{assy_name}.assy"

    links = links_of(root) if plan is None else links_of(plan.unclaimed)
    if plan is not None:
        links += _write_mechanism(project, plan, links_of)

    # Prepare .assy file data. What the file says its root product is
    # describes the assembly unless '--desc' says otherwise.
    if not config.get("desc") and root.get("description"):
        config = dict(config, desc=literal(root["description"]))
    assembly_data = {
        "name": root["name"].replace("\\", "/"),
        "description": config.get("desc", ""),
        "links": links,
    }

    # Save assembly data to YAML format
    with open(assy_file_path, "w", encoding="utf-8") as file:
        yaml.dump(assembly_data, file)

    # Add assembly to the project. Pass the absolute path: Project._validate_path
    # resolves a relative one against the *process* working directory, which is
    # not the package directory when the work runs in the detached daemon (cwd=/).
    # It relativizes the path to the package itself before storing it.
    project.add_assembly("assy", str(assy_file_path), config)

    pc_logging.info(f"Successfully created assembly file: {project.rel_path(assy_file_path)}")

    return assembly_data["name"]
