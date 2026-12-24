#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Core-side entry point for 'pc convert scene'.

Converts a scene between ``assy`` -- PartCAD's own way of saying where things
are -- and any *file format* that says the same thing:

  * **to a file format** - the scene is exported as that format plus a
    directory of the mesh files it references, and the package's declaration
    switches to it. A Gazebo world (SDFormat) and an MJCF model are the two
    such formats today, and both are declared by a plugin package
    ('partcad/partcad-sim-gazebo' and 'partcad/partcad-sim-mujoco') rather than
    by PartCAD, so 'pc convert scene -t sim-gazebo:world' is how one is named.

  * **to assy** - every shape the file places becomes a part of the package and
    the arrangement becomes an ``.assy`` that places them, so the package ends
    up holding PartCAD's own objects. The declaration switches to
    ``type: assy``.

Which formats those are is therefore not a list here. It is whatever the
package graph declares under 'import:' with 'scene' among its 'kinds' - the same
question 'type:' on a scene asks, answered the same way - so a package that
teaches PartCAD a new arrangement format can convert to and from it without
PartCAD having heard of it.

This is the scene counterpart of 'pc convert assembly', and it is deliberately
the simpler of the two. Converting a URDF assembly to ASSY has to reconcile two
different models of *connection* - a URDF joint against a pair of PartCAD ports
- because an assembly says how it is put together. A scene says only where
things are, and a pose in SDFormat or MJCF is a placement just as an ASSY's
``location:`` is, so nothing has to be invented in either direction: what a
world's joints say is what a scene does not carry in the first place (see
'assembly_factory_imported').
"""

import asyncio
import shutil
from pathlib import Path

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from partcad_utils.utils import resolve_resource_path

from ... import logging as pc_logging
from ... import output
from ...project import Project
from ..assembly.convert import _location, _section, _yaml, apply_config, manufacturable_of

# PartCAD's own arrangement format, and the one end of every conversion here.
# It is not resolved through 'import:' because nothing reads it *in*: it is
# PartCAD's own objects placed by a PartCAD file, which is the thing the other
# end is being converted to and from.
ASSY = "assy"


def scene_format(project: Project, format_name: str | None, role: str):
    """The 'import:' declaration of a scene file format, or None for 'assy'.

    Raises where the name is neither, and says which of the two things is wrong:
    a format nobody declares is usually a missing dependency on the plugin that
    declares it, and one declared for assemblies only is a name that means
    something else than the caller thought.
    """
    if format_name == ASSY:
        return None
    impl = output.import_declaration(project.ctx, project, format_name)
    if impl is None:
        raise ValueError(
            "Scenes convert between '%s' and a file format that expresses an arrangement; "
            "nothing in this package graph declares '%s' as the %s format. A format a plugin "
            "package provides is named through it, as in 'sim-gazebo:world'." % (ASSY, format_name, role)
        )
    if "scene" not in output.import_kinds(impl):
        raise ValueError(
            "'%s' is not a scene format: it is declared for %s. A scene is an arrangement of "
            "products rather than one product." % (format_name, " and ".join(output.import_kinds(impl)))
        )
    return impl


def _relative_to_package(project: Project, path: Path) -> str:
    """A path as the package's configuration should carry it."""
    try:
        return str(path.resolve().relative_to(Path(project.config_dir).resolve())).replace("\\", "/")
    except ValueError:
        return str(path)


def _safe_stem(name: str) -> str:
    """A node name as a file name: the '/' that groups it is not a directory."""
    return str(name).replace("/", "_").replace("\\", "_") or "shape"


def file_to_assy(project: Project, scene_name: str, config: dict, out_dir: Path):
    """Turn a scene read from a file into an ASSY one, with parts of its own.

    Every shape the file places is copied into ``<scene>/`` inside the package
    and declared as a part of the format it already is - the file is copied
    rather than re-rendered, so no geometry is re-triangulated and what a mesh
    said stays exactly what it said. What the arrangement stated about a body
    (its mass, its friction, its colour) travels with the part, in the same
    ``properties:`` section every other PartCAD object carries it in.

    The arrangement itself becomes an ``.assy`` whose nesting is the file's: one
    node per model, holding one link per shape, each placed by the pose the file
    gave it.

    Nothing here knows which format it was. The reader has already turned it
    into the one tree every reader produces, and that is what is walked.
    """
    scene = project.get_scene(scene_name)
    if scene is None:
        raise ValueError("Scene '%s' not found in '%s'" % (scene_name, project.name))
    factory = getattr(scene, "import_factory", None)
    if factory is None:
        raise ValueError("Scene '%s' is not read from a file, so there is nothing to convert" % scene_name)

    result = asyncio.run(factory.read_async())
    root = result["root"]

    parts = CommentedMap()
    copied: dict = {}

    def part_entry(node):
        """Declare the part one shape node becomes, copying its file in."""
        part_name = "%s/%s" % (scene_name, node["name"])
        if part_name in parts:
            return part_name

        source = Path(node["part_file"])
        relative = "%s/%s%s" % (scene_name, _safe_stem(node["name"]), source.suffix)
        target = out_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        # One copy per source file: a world that repeats a shape (a row of
        # pallets, a bolt) should not fill the package with identical meshes.
        already = copied.get(str(source.resolve()))
        if already is None:
            shutil.copyfile(source, target)
            copied[str(source.resolve())] = relative
        else:
            relative = already

        entry = CommentedMap()
        entry["type"] = node["part_type"]
        entry["path"] = relative
        entry["desc"] = "Link '%s' of the scene '%s'" % (node.get("link") or node["name"], scene_name)
        scale = float(node.get("scale") or 1.0)
        if abs(scale - 1.0) > 1e-9:
            entry["scale"] = scale
        properties = CommentedMap()
        for key in ("material", "color"):
            if node.get(key):
                properties[key] = node[key]
        physics = _section(node.get("physics"))
        if physics:
            properties["physics"] = physics
        if properties:
            entry["properties"] = properties
        parts[part_name] = entry
        return part_name

    def build(node):
        entry = CommentedMap()
        if node["type"] == "assembly":
            entry["name"] = Path(node["name"]).name
            if node.get("location"):
                entry["location"] = _location(node["location"])
            entry["links"] = CommentedSeq([build(child) for child in node.get("links") or []])
            return entry
        entry["part"] = ":%s" % part_entry(node)
        entry["name"] = Path(node["name"]).name
        if node.get("location"):
            entry["location"] = _location(node["location"])
        return entry

    links = CommentedSeq([build(child) for child in root.get("links") or []])
    # Geometry the world defines but does not place - the visual shapes of a
    # link built from its collision geometry, and the other way round. They are
    # declared as parts, exactly as the world scene registers them, and are as
    # absent from the arrangement here as they were there.
    for node in root.get("parts") or []:
        part_entry(node)

    if not parts:
        raise ValueError("The scene '%s' has no geometry to convert" % scene_name)

    assy_path = out_dir / ("%s.assy" % scene_name)
    document = CommentedMap()
    document["name"] = scene_name
    # What the reader called the thing it read, in its own vocabulary: a
    # 'world_name' from SDFormat, a 'model_name' from MJCF. Whichever it
    # supplied, and nothing where it supplied neither.
    for key in ("world_name", "model_name", "robot_name"):
        if result.get(key):
            document["description"] = "Converted from '%s'" % result[key]
            break
    document["links"] = links
    with open(assy_path, "w", encoding="utf-8") as f:
        _yaml().dump(document, f)

    scene_config = CommentedMap({"type": "assy"})
    if config.get("desc"):
        scene_config["desc"] = config["desc"]
    scene_config["manufacturable"] = manufacturable_of(project, "scene", config)
    scene_config["path"] = _relative_to_package(project, assy_path)

    return {"scenes": {scene_name: scene_config}, "parts": parts}


def assy_to_file(project: Project, scene_name: str, config: dict, out_dir: Path, target_format: str, impl):
    """Export a scene as an arrangement file plus the meshes it references.

    ``target_format`` is written into the declaration exactly as the caller
    spelled it, package path and all: that spelling is what the declaration has
    to resolve through afterwards, and the bare name would only resolve for a
    format PartCAD ships an implementation of.
    """
    scene = project.get_scene(scene_name)
    if scene is None:
        raise ValueError("Scene '%s' not found in '%s'" % (scene_name, project.name))

    # The extension the format is stored in, from the declaration that knows it.
    # Falling back to the bare format name is what every other file type does
    # where nothing says otherwise.
    extension = impl.extension(output.split_format(project.name, target_format)[0])
    file_path = out_dir / ("%s.%s" % (scene_name, extension))
    file_path.parent.mkdir(parents=True, exist_ok=True)
    asyncio.run(scene.render_async(project.ctx, target_format, project=project, filepath=str(file_path)))
    if not file_path.exists():
        raise RuntimeError("Failed to write the '%s' file for '%s'" % (target_format, scene_name))

    scene_config = CommentedMap({"type": target_format})
    if config.get("desc"):
        scene_config["desc"] = config["desc"]
    scene_config["manufacturable"] = manufacturable_of(project, "scene", config)
    scene_config["path"] = _relative_to_package(project, file_path)

    return {"scenes": {scene_name: scene_config}}


def convert_scene_action(
    project: Project,
    object_name: str,
    target_format: str | None = None,
    output_dir: str | None = None,
    dry_run: bool = False,
):
    """Convert a scene to another format and update its declaration."""
    package_name, scene_name = resolve_resource_path(project.name, object_name)
    if package_name != project.name:
        found = project.ctx.get_project(package_name)
        if found is None:
            raise ValueError("Package '%s' not found for '%s'" % (package_name, scene_name))
        project = found

    config = project.get_scene_config(scene_name)
    if config is None:
        raise ValueError("Scene '%s' not found in '%s'" % (scene_name, project.name))
    source_format = config.get("type")
    if source_format == target_format:
        pc_logging.info("Scene '%s' is already '%s'; nothing to convert." % (scene_name, target_format))
        return None

    # Both ends, and in this order: the target is what the caller typed and is
    # the likelier of the two to be a name nobody declares, so it is the one
    # worth complaining about first.
    target_impl = scene_format(project, target_format, "target")
    scene_format(project, source_format, "source")
    if target_impl is None and source_format == ASSY:
        raise ValueError("Scenes convert between '%s' and a file format, not from '%s' to itself" % (ASSY, ASSY))

    out_dir = Path(output_dir).resolve() if output_dir else Path(project.config_dir).resolve()
    if dry_run:
        pc_logging.info(
            "[Dry Run] Would convert the scene '%s' from '%s' to '%s' in %s"
            % (scene_name, source_format, target_format, out_dir)
        )
        return None

    pc_logging.info("Converting the scene '%s': %s to %s (%s)" % (scene_name, source_format, target_format, out_dir))
    out_dir.mkdir(parents=True, exist_ok=True)

    if target_impl is not None:
        assert target_format is not None  # only a name has an implementation
        sections = assy_to_file(project, scene_name, config, out_dir, target_format, target_impl)
    else:
        sections = file_to_assy(project, scene_name, config, out_dir)

    apply_config(project, sections)
    pc_logging.info("Conversion of the scene '%s' is completed." % scene_name)
    return sections
