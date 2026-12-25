#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import os
import shutil
from pathlib import Path
from typing import Optional

from ... import assembly_file
from ... import logging as pc_logging
from ... import records
from ...adhoc.convert import convert_cad_file
from ...exception import AlreadyDeclared
from ...part_factory_file import companion_inside
from ...part_factory_gltf import GLB_MAGIC, gltf_companions
from ...part_factory_obj import obj_companions
from ...project import Project, already_declared
from .add import add_part_action


def _is_glb(source_path: Path) -> bool:
    try:
        with records.open_back(str(source_path)) as f:
            return f.read(len(GLB_MAGIC)) == GLB_MAGIC
    except OSError:
        return False


# The files a part of each type is read with, beside the one it is: a '.gltf''s
# buffers and images, an OBJ's material libraries.
COMPANIONS = {"gltf": gltf_companions, "obj": obj_companions}


def _companions_to_copy(source_path: Path, target_path: Path, kind: str) -> list:
    """(source, target) of every file the part's file names beside itself, refusing any that would replace another's."""
    package_dir = target_path.parent.resolve()
    pairs = []
    companions = COMPANIONS.get(kind)
    for relative in companions(source_path) if companions is not None else []:
        source = source_path.parent / relative
        # What each type names is held to this already; said again here, where
        # the copy is made, for every type there is and will be: a link out of
        # the file's directory would copy what it leads to into the package.
        if not companion_inside(source_path.parent, relative):
            raise ValueError(f"'{relative}', which '{source_path.name}' names, is not a file beside it")
        target = (target_path.parent / relative).resolve()
        if not target.is_relative_to(package_dir):
            raise ValueError(f"'{relative}', which '{source_path.name}' names, would be written outside the package")
        if not target.exists():
            pairs.append((source, target))
        elif not source.samefile(target) and records.read_back(str(source)) != target.read_bytes():
            # Not even with '--replace': what '.gltf' files name beside them is
            # theirs to share, and another part of the package may name this one.
            raise ValueError(
                f"'{relative}', which '{source_path.name}' names, would replace the package's own, which "
                "'--replace' does not replace; rename it in the file and beside it, or import it into another package"
            )
    return pairs


def file_ports(project: Project, kind: str, source_path, element: Optional[str] = None) -> dict:
    """The ports a part of type 'kind' read from the file at 'source_path' has, as 'ports:' declares them; {} if none.

    See 'file_part', which this is the ports of.
    """
    return node_ports_of(file_part(project, kind, source_path, element))


def node_ports_of(node) -> dict:
    from ...assembly_factory_imported import node_ports

    return node_ports(node or {})


def file_part(project: Project, kind: str, source_path, element: Optional[str] = None) -> dict:
    """What the reader of 'kind' says a part read from the file at 'source_path' is: its node, '{}' if nothing.

    The node's 'ports' are the ports such a part has, and its 'part_desc' what
    the file says the part is.

    Asked of the reader the format's 'import:' declaration names, where it says
    it answers it ('partPorts', see 'output.PART_PORTS_KEY'): the ports the file
    defines, in the part's own frame, which is where the part type puts its
    geometry - so that a part declared with them is connected where the file
    connects it. 'element' asks for one element of what the file holds, as the
    part type's own 'element' parameter does. A file that cannot be read for
    them is said, and has none: the part is imported all the same.
    """
    import asyncio

    from ... import output
    from ...assembly_factory_imported import run_reader_async

    impl = output.import_declaration(project.ctx, project, kind)
    if impl is None:
        return {}
    try:
        if not output.as_flag(impl.config.get(output.PART_PORTS_KEY), output.PART_PORTS_KEY):
            return {}
    except ValueError:
        return {}
    source_path = Path(source_path).resolve()
    staging_root = Path(project.ctx.user_config.internal_state_dir) / "import"
    staging_root.mkdir(parents=True, exist_ok=True)
    # Held through its descriptor, as every directory a reader writes into is
    # ('records.staging'): what the reader writes is read back from the one made.
    with records.staging("ports-", directory=str(staging_root)) as staging:
        request = dict(
            impl.parameters,
            source_file=str(source_path),
            base_dir=str(source_path.parent),
            output_folder=str(staging),
            kind="part",
            object_name=source_path.stem,
            as_part=True,
        )
        if element:
            request["element"] = element
        try:
            result = asyncio.run(run_reader_async(project.ctx, impl, request))
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.warning(f"The ports '{source_path.name}' defines could not be read, and are not declared: {e}")
            return {}
    root = result.get("root")
    return root if isinstance(root, dict) else {}


def element_of(config: dict) -> Optional[str]:
    """The element of its file a declaration says the part is ('parameters: element:'), or None for all of it."""
    element = (config.get("parameters") or {}).get("element") if isinstance(config, dict) else None
    if isinstance(element, dict):
        element = element.get("default")
    return element if isinstance(element, str) and element.strip() else None


def without_element(config: dict) -> dict:
    """'config' without the 'element' parameter 'element_of' reads, and without 'parameters' if that was all."""
    parameters = {key: value for key, value in (config.get("parameters") or {}).items() if key != "element"}
    result = {key: value for key, value in config.items() if key != "parameters"}
    if parameters:
        result["parameters"] = parameters
    return result


def declared_ports(ports: dict):
    """'ports' ('{name: [[x, y, z], [ax, ay, az], angle]}') as a 'ports:' section is written: a location a line."""
    from ruamel.yaml.comments import CommentedMap

    # Here and not at the top: the assembly actions import this module.
    from ..assembly.convert import _location

    return CommentedMap((name, _location(location)) for name, location in ports.items())


def part_file_path(project: Project, kind: str, name: str, source_path) -> Path:
    """Where importing the file 'source_path' as the part 'name' of type 'kind' writes it in 'project'."""
    # Under the name the type looks for a file under: 'fcstd' parts are
    # '.FCStd' files, and a CadQuery script is a '.py' one.
    extension = project.extension_for("parts", kind)
    if kind == "gltf" and _is_glb(Path(source_path)):
        # A binary glTF keeps its own extension: '<name>.glb' is what the type
        # finds by default too (see 'part_factory_gltf').
        extension = "glb"
    return (Path(project.path) / f"{name}.{extension}").resolve()


def import_part_action(
    project: Project,
    kind: str,
    name: str,
    source_path: str | Path,
    config: Optional[dict] = None,
    target_format: Optional[str] = None,
    compound: bool = False,
    replace: bool = False,
    discover_ports: bool = True,
):
    """Import an existing part into the project, optionally converting it first using ad-hoc conversion.

    A part of a type whose files define the ports their objects are connected
    by (IFC's) is declared with them ('file_ports'), unless 'config' says which
    ports it has or 'discover_ports' is off: an assembly import says the ports
    of each part it writes itself.

    A file that holds an assembly rather than a part (see 'partcad.assembly_file')
    is refused, because reading it as a part throws away what it is made of,
    unless 'compound' asks for exactly that: the whole assembly as one part, its
    compound (see 'partcad.assembly_compound'). A STEP or a glTF assembly is then
    imported as a part of its own type, which reads every solid or mesh in the
    file into one shape; a URDF, which no part type reads, is written into the
    package as the STEP of its compound - or converted to 'target_format', if one
    is given.

    Refused, with ValueError and before anything is copied, where the package
    declares the name already, of any kind, or where a different file is at the
    path the part would be copied to -- unless 'replace', which replaces both.
    """
    config = config or {}
    if records.holder(os.path.abspath(source_path))[0] is not None:
        # Written by code PartCAD ran into a directory it holds - an assembly's
        # parts, read by the sandboxed reader: read through what was made, and
        # never resolved through a link put in its place.
        source_path = Path(os.path.abspath(source_path))
        there = records.is_written_file(str(source_path))
    else:
        source_path = Path(source_path).resolve()
        there = source_path.exists()
    original_source = source_path

    pc_logging.info(f"Importing '{name}' ({kind}) from '{project.rel_path(source_path)}'")

    if not there:
        raise ValueError(f"Source file '{source_path}' not found.")

    # Of the file as it is on disk: what was declared since the package was
    # loaded is there and not in it, and a refusal after the copy would leave
    # the copy behind.
    refused = already_declared(
        [project.conflict_on_disk("part", name)],
        f"Not importing '{source_path.name}' as the part '{name}'",
    )
    if refused is not None and (not replace or not refused.replaceable):
        raise refused

    holds = assembly_file.assembly_in(source_path, kind)
    if holds is not None and not compound:
        raise assembly_file.AssemblyNotPart(
            f"'{source_path.name}' holds an assembly ({holds}), not a part. Import it with '--compound' to make one "
            "part of the whole assembly, or with 'pc import assembly' to keep its items and where each is placed."
        )
    if holds is not None:
        pc_logging.info(f"'{source_path.name}' holds an assembly ({holds}): importing it as one part, its compound")
    if kind in assembly_file.ASSEMBLY_ONLY_TYPES and not target_format:
        # Here and not at the top: the assembly import imports this module.
        from ..assembly.import_assy import import_compound_action

        return import_compound_action(project, kind, str(source_path), config, name=name, replace=replace)

    # The ports the file defines, which the part is declared with: what a file
    # whose objects connect through named points - IFC's ports - says the part
    # can be connected by. Read from the file as it is, before a conversion,
    # which moves no geometry: they are where the part is connected whatever
    # file it is read from. A caller that says which ports it has is not second-guessed.
    if discover_ports and "ports" not in config:
        node = file_part(project, kind, source_path, element_of(config))
        ports = node_ports_of(node)
        if ports:
            pc_logging.info(f"Declaring the {len(ports)} port(s) '{source_path.name}' defines: {', '.join(ports)}")
            config = dict(config, ports=declared_ports(ports))
        # And what the file says the part is, unless the caller said it.
        if not config.get("desc") and isinstance(node.get("part_desc"), str) and node["part_desc"].strip():
            config = dict(config, desc=node["part_desc"].strip())

    temp_dir = None
    held_dir = None
    try:
        # If a target format is specified, perform ad-hoc conversion before adding to project
        if target_format and target_format != kind:
            # Held through its descriptor ('records.staging'): what is copied into
            # the package is what the converter wrote into the directory made.
            held_dir = records.make_staging("partcad-import-")
            temp_dir = Path(str(held_dir))
            converted_path = temp_dir / f"{name}.{target_format}"

            pc_logging.info(f"Performing ad-hoc conversion: {kind} -> {target_format}")
            if kind in assembly_file.ASSEMBLY_ONLY_TYPES:
                # Read as the assembly it is, and written as its compound.
                convert_cad_file(str(source_path), kind, str(converted_path), target_format, compound=True)
            else:
                # The element the declaration names, if it names one: what is
                # converted is that element, at its own origin - the part, and
                # the frame its ports were read in above - not the whole file.
                element = element_of(config)
                convert_cad_file(
                    str(source_path),
                    kind,
                    str(converted_path),
                    target_format,
                    parameters={"element": element} if element else None,
                )
                if element:
                    # Which element is a question about the file it was read
                    # from; the converted file is that element and nothing else.
                    config = without_element(config)

            if not records.is_written_file(str(converted_path)):
                raise RuntimeError(f"Ad-hoc conversion failed: {source_path} -> {converted_path}")

            kind, source_path = target_format, converted_path
            pc_logging.info(f"Ad-hoc conversion successful: {converted_path}")

        # From the last question to the declaration, under the lock every writer
        # of 'partcad.yaml' takes: what was asked is what is still true when the
        # file is copied in and declared, so a refusal leaves nothing behind.
        with project._editing():
            refused = already_declared(
                [project.conflict_on_disk("part", name)],
                f"Not importing '{original_source.name}' as the part '{name}'",
            )
            if refused is not None and (not replace or not refused.replaceable):
                raise refused
            target_path = part_file_path(project, kind, name, source_path)
            if target_path.is_dir():
                raise ValueError(
                    f"Not importing '{original_source.name}' as the part '{name}': "
                    f"'{project.rel_path(target_path)}' is a folder, where the part's file is written"
                )
            if (
                not replace
                and target_path.exists()
                and not source_path.samefile(target_path)
                and records.read_back(str(source_path)) != target_path.read_bytes()
            ):
                raise AlreadyDeclared(
                    f"Not importing '{original_source.name}' as the part '{name}': "
                    f"'{project.rel_path(target_path)}' is in the package already and is a different file: "
                    "say '--replace' to replace it"
                )
            if not target_path.exists() or not source_path.samefile(target_path):
                # Checked before anything is copied, so a refusal leaves nothing behind.
                companions = _companions_to_copy(source_path, target_path, kind)
                try:
                    records.copy_back(str(source_path), str(target_path), shutil.copy2)
                except shutil.Error as e:
                    raise ValueError(f"Failed to copy '{source_path}' -> '{target_path}': {e}")
                for companion_source, companion_target in companions:
                    companion_target.parent.mkdir(parents=True, exist_ok=True)
                    records.copy_back(str(companion_source), str(companion_target), shutil.copy2)

            if not add_part_action(project, kind, str(target_path), config, replace=replace):
                # Said why already; the copy stays, being the file it would declare.
                raise ValueError(f"The part '{name}' was not declared in '{project.name}'")
        pc_logging.info(f"Part '{name}' imported successfully.")
    finally:
        # Whether or not the import went through: the conversion is PartCAD's own.
        if temp_dir is not None:
            try:
                records.remove_staging(held_dir)
                pc_logging.info(f"Cleaned up temporary conversion directory: {temp_dir}")
            except Exception as e:
                pc_logging.warning(f"Failed to remove temp directory '{temp_dir}': {e}")
