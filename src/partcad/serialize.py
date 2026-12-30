#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""An object's declaration, written back out of what the context holds of it.

What 'pc copy' writes, and what the IDE's Revisions tab compares two revisions of
an object by. It is the object *as PartCAD read it* -- the declaration after it
was rendered, parsed and normalized, with the user's parameter overrides applied
-- rather than the text of the 'partcad.yaml' it came from, so that a copy says
what the original meant and two revisions are compared by what they mean. A
comment, a YAML anchor, a Jinja2 loop: none of them survives, and that is the
point of reading it this way.

Three things are taken out again on the way, because they are PartCAD's and not
the declaration's:

* **What PartCAD derives.** The name an object is declared under ('name',
  'orig_name'), the reference an alias resolved to ('source_resolved'), and the
  properties making the object recorded into its declaration (the declaration's
  own 'properties:' are kept).
* **Defaults.** A value PartCAD would have used had the key not been there:
  'manufacturable' as the package says it, a parameter written out in the long
  form it is expanded to ('size: {type: int, default: 3}' is 'size: 3'), the
  type of a parameter that is a 'float' anyway, a 'path' that is the object's
  name and its type's extension, and a key with no value.
* **Where it was read.** A copy into another package refers to what the
  original referred to, so a relative reference ('source: :bolt') is written out
  in full, and a file the original reads is named from where the copy is.

The order of the keys is the declaration's own: normalizing and making an object
only ever *adds* keys, at the end, and those are the ones taken out.
"""

import copy
import glob
import io
import os
import typing

from partcad_utils.parameters import DEFAULT, VALUE, as_declared, normalize_parameters

from .assembly_config_manufacturing import METHOD_ASSY as ASSEMBLY_METHOD_ASSY
from .config import declared_parameter_type

if typing.TYPE_CHECKING:
    from .project import Project

# The keys PartCAD writes into a declaration as it reads it or makes the object.
DERIVED_KEYS = ("name", "orig_name", "source_resolved")

# The keys whose value names another object or a package, which a copy into
# another package has to spell out in full.
REFERENCE_KEYS = frozenset({"source", "sketch", "openings", "visual"})

# The keys that are prose, which are never read as a reference however they look.
PROSE_KEYS = frozenset({"desc", "docs", "requirements", "url", "fileUrl", "poc", "how"})

# The kinds 'Project.object_config' serves a normalized declaration of.
_DECLARED = ("sketch", "part", "assembly", "scene", "software", "provider", "repository")


def _declared_properties(project: "Project", kind: str, name: str):
    """The 'properties:' the declaration itself states, or None (see 'Project._remember_declared_properties')."""
    known = getattr(project, "_declared_properties", {}).get(kind, {}).get(name)
    if known is None:
        return False  # nothing remembered: keep what is there
    return copy.deepcopy(known[2])


def compact_parameter(declared):
    """A parameter declaration in the shortest form that reads back as the same declaration.

    The inverse of 'normalize_parameters', where it has one: '{type: int,
    default: 3}' is '3', and a 'float' needs no 'type' at all. Anything that says
    more than a type and a default stays as it is, less a 'type: float'.
    """
    if not isinstance(declared, dict):
        return declared
    result = dict(declared)
    declared_type = result.get("type")
    if set(result) <= {"type", DEFAULT} and DEFAULT in result:
        value = result[DEFAULT]
        if value is not None and declared_parameter_type(value) == declared_type:
            # Read back by 'normalize_parameters' as exactly this.
            probe = as_declared(normalize_parameters({"p": copy.deepcopy(value)}))
            if probe["p"] == {"type": declared_type, DEFAULT: value}:
                return value
    if declared_type == "float":
        del result["type"]
    return result


def _is_reference(value: str) -> bool:
    """Whether a string reads as '<package>:<object>' or a package path rather than as prose."""
    if not value or any(character.isspace() for character in value.partition(";")[0]):
        return False
    return ":" in value or value.startswith("/") or value.startswith(".")


def _spell_out(project: "Project", value):
    """A reference written in 'project', as one that reads the same from any package."""
    if not isinstance(value, str) or not _is_reference(value):
        if isinstance(value, str) and value and ":" not in value and not value.startswith("/"):
            # A bare name: an object of the package that wrote it.
            return "%s:%s" % (project.name, value)
        return value
    if value.startswith("//") and ":" in value:
        return project.relocate(value)
    try:
        return project.normalize(value)
    except Exception:  # pylint: disable=broad-except
        return value


def _spell_out_references(project: "Project", config: dict) -> None:
    """Write every reference in 'config' out in full, in place (see '_spell_out')."""
    if "package" in config or "project" in config:
        key = "package" if "package" in config else "project"
        package = config[key]
        if isinstance(package, str) and package not in ("this", ""):
            if not package.startswith("//"):
                from partcad_utils.utils import get_child_project_path

                config[key] = get_child_project_path(project.name, package)
        elif isinstance(package, str):
            config[key] = project.name
        # 'source' is relative to that package, which is now spelled out.
        return
    for key, value in list(config.items()):
        if key in PROSE_KEYS:
            continue
        if key in REFERENCE_KEYS:
            if isinstance(value, str):
                config[key] = _spell_out(project, value)
            elif isinstance(value, list):
                config[key] = [_spell_out(project, item) for item in value]
        elif isinstance(value, dict):
            _spell_out_references(project, value)


# The kinds whose declaration names a file of the package's: 'path', or its default.
_FILE_KINDS = ("part", "sketch", "assembly", "scene", "software")


def _object(project: "Project", kind: str, name: str):
    getter = {
        "part": project.get_part,
        "sketch": project.get_sketch,
        "assembly": project.get_assembly,
        "scene": project.get_scene,
        "software": project.get_software,
    }.get(kind)
    if getter is None:
        return None
    try:
        return getter(name, quiet=True)
    except Exception:  # pylint: disable=broad-except
        return None


def _file_path(project: "Project", kind: str, name: str, config: dict, target_project: "Project", target_name: str):
    """What 'path' says in the copy: None where it is the copy's default, the original's file otherwise."""
    if config.get("fileFrom") is not None:
        # Downloaded: 'path' is where it is kept, which the declaration says or not.
        return config.get("path")
    if (
        "path" not in config
        and target_name == name
        and os.path.realpath(target_project.config_dir) == os.path.realpath(project.config_dir)
    ):
        # Under the same name beside it: where the original found its file
        # without being told is where the copy finds it.
        return None
    if "path" not in config:
        # Where a file of its own would be if it had one: '<name>.<extension>'.
        # Nothing there, and nothing named, is an object with no file -- a basic
        # shape, an alias -- which there is no need to make to find that out.
        stem = os.path.join(project.config_dir, str(config.get("orig_name", name)))
        if not os.path.isfile(stem) and not glob.glob(glob.escape(stem) + ".*"):
            return None
    obj = _object(project, kind, name)
    source_file = getattr(obj, "path", None) if obj is not None else None
    if not isinstance(source_file, str) or not source_file:
        return config.get("path")
    source_file = os.path.normpath(os.path.abspath(source_file))
    extension = _default_extension(project, kind, config)
    if extension is not None:
        default = os.path.normpath(os.path.join(os.path.abspath(target_project.config_dir), target_name + extension))
        if default == source_file:
            return None
    return os.path.relpath(source_file, os.path.abspath(target_project.config_dir)).replace(os.sep, "/")


def _default_extension(project: "Project", kind: str, config: dict) -> typing.Optional[str]:
    """What the factory of the object's type puts after its name when no 'path' says where its file is.

    The type's, not the file's: a '.stp' part is read as '<name>.step' without a
    'path' to say otherwise, and raw software as '<name>', whatever the file it
    was declared at is called. None where that is not known, which keeps 'path'.
    """
    if kind == "software":
        # 'SoftwareFactoryRaw': a firmware image is a '.bin' or an '.img' or
        # neither, so the name is the whole default.
        return ""
    from .project import OBJECT_KIND_SECTIONS

    section = OBJECT_KIND_SECTIONS.get(kind)
    kind_type = config.get("type")
    if section is None or not isinstance(kind_type, str):
        return None
    try:
        extension = project.extension_for(section, kind_type)
    except Exception:  # pylint: disable=broad-except
        return None
    return None if not extension else "." + extension


def _same_cmf(project: "Project", target_project: "Project", kind: str, value: str) -> bool:
    """Whether the CMF reference 'value' names one declaration read from either package."""
    from . import cmf

    ctx = getattr(project, "ctx", None)
    try:
        return cmf.canonical(ctx, kind, value, project.name) == cmf.canonical(ctx, kind, value, target_project.name)
    except Exception:  # pylint: disable=broad-except
        return False


def _assy_file(project: "Project", kind: str, name: str, config: dict) -> typing.Optional[str]:
    """The ASSY file an assembly or a scene is read from, or None for one that is not."""
    if kind not in ("assembly", "scene") or config.get("type") != "assy":
        return None
    obj = _object(project, kind, name)
    path = getattr(obj, "path", None) if obj is not None else None
    if isinstance(path, str) and path:
        return path
    declared = config.get("path") or "%s.assy" % name
    return os.path.join(project.config_dir, declared)


def _links_not_portable(
    project: "Project", kind: str, name: str, config: dict, target_project: typing.Optional["Project"] = None
) -> typing.Optional[str]:
    """Why the ASSY file a copy in another package would read names other objects there, or None.

    The copy reads the original's file, and what a link of that file names
    without a package ('part: bolt'), or with one relative to the file's
    ('package: ../std'), or the interface a 'connect:' names without one, is
    read against the package that declares the assembly -- which for the copy
    is another package, and another bolt. So is a link written in full inside a
    revision: '//pkg:bolt' in a revision of '//pkg' is that revision's bolt
    ('package_versions.rebase'), and in the copy it would be today's. And so is
    a colour, a material or a finish a link's 'params:' give, which is read
    against the package of the assembly ('AssemblyFactoryAssy.node_params'):
    one that does not name the same declaration from 'target_project' as from
    'project' would be another one in the copy. Refused rather than rewritten:
    the file is the original's, shared with it.
    """
    path = _assy_file(project, kind, name, config)
    if path is None:
        return None
    import yaml

    from . import cmf, package_versions

    try:
        with open(path, "r", encoding="utf-8") as f:
            document = yaml.safe_load(f.read())
    except (OSError, yaml.YAMLError):
        return "its ASSY file %s cannot be read as YAML (a Jinja2 template is not), so its links cannot be checked" % (
            project.rel_path(path)
        )
    relative, revisions, cmf_values = [], [], []

    def absolute(value) -> bool:
        return isinstance(value, str) and value.startswith("//")

    def check(value) -> None:
        if not absolute(value):
            relative.append(str(value))
        elif package_versions.rebase(project.name, value) != value:
            revisions.append(value)

    def walk(node):
        if isinstance(node, dict):
            if any(key in node for key in ("part", "assembly", "scene")):
                named = next(node[key] for key in ("part", "assembly", "scene") if key in node)
                if absolute(node.get("package")):
                    check(node["package"])
                elif absolute(named) and ":" in str(named):
                    check(named)
                else:
                    relative.append(str(named))
                params = node.get("params")
                if isinstance(params, dict) and target_project is not None:
                    for cmf_kind in cmf.KINDS:
                        value = params.get(cmf_kind)
                        if (
                            isinstance(value, str)
                            and value.strip()
                            and not _same_cmf(project, target_project, cmf_kind, value)
                        ):
                            cmf_values.append("%s: %s" % (cmf_kind, value))
            connect = node.get("connect")
            if isinstance(connect, dict):
                for key in ("with", "to"):
                    if isinstance(connect.get(key), str):
                        check(connect[key])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(document)

    def listed(found) -> str:
        return ", ".join("'%s'" % each for each in found[:3]) + (
            " and %d more" % (len(found) - 3) if len(found) > 3 else ""
        )

    if relative:
        return (
            "its ASSY file %s names %s relative to its own package. Copy it within its own package, or write the"
            " names in full" % (project.rel_path(path), listed(relative))
        )
    if cmf_values:
        assert target_project is not None
        return "its ASSY file %s gives %s, which in %s names another declaration than in %s. Name it in full" % (
            project.rel_path(path),
            listed(cmf_values),
            target_project.name,
            project.name,
        )
    if revisions:
        return "its ASSY file %s names %s, which in %s are that revision's and in the copy would be as they are now" % (
            project.rel_path(path),
            listed(revisions),
            project.name,
        )
    return None


def config_of(project: "Project", kind: str, name: str):
    """The declaration of 'name' as the context holds it, normalized; None if there is none.

    An instance named with parameter values ('bracket;length=10') is the
    declaration as that instance has it, with its values: 'declaration' makes
    them its parameters' defaults.
    """
    if ";" in name:
        if kind in ("sketch", "part", "assembly", "scene"):
            instance = _object(project, kind, name)
        elif kind in ("color", "material", "finish"):
            # Its fields rendered with the values, which are its parameters'
            # values ('cmf.with_parameters').
            try:
                instance = project.get_cmf(kind, name, quiet=True)
            except Exception:  # pylint: disable=broad-except
                instance = None
        elif kind == "interface":
            # Its values canonicalized and applied as a reference's would be
            # ('Project._interface_object'); a command is never refused one.
            try:
                instance = project.get_interface(name)
            except Exception:  # pylint: disable=broad-except
                instance = None
        else:
            # No other kind takes parameter values.
            return None
        config = getattr(instance, "config", None) if instance is not None else None
        return config if isinstance(config, dict) else None
    if kind in _DECLARED:
        return project.object_config(kind, name)
    if kind == "interface":
        return project.normalized_interface_config(name, deep_copy=True)
    return project.object_configs(kind).get(name)


def declaration(
    project: "Project",
    kind: str,
    name: str,
    target_project: typing.Optional["Project"] = None,
    target_name: typing.Optional[str] = None,
):
    """The declaration of 'kind' 'name' of 'project', as a copy of it named 'target_name' in 'target_project' would say it.

    The copy defaults to the original itself -- the same name in the same
    package -- which is how the Revisions tab reads both sides of a comparison.
    Raises ValueError for an object the package does not declare.
    """
    target_project = project if target_project is None else target_project
    declared_name = name.partition(";")[0]
    target_name = declared_name if target_name is None else target_name
    config = config_of(project, kind, name)
    if config is None:
        raise ValueError("%s declares no %s '%s'" % (project.name, kind, name))
    if not isinstance(config, dict):
        # A short-form declaration that is a value of its own (a colour's hex).
        return copy.deepcopy(config)
    result = copy.deepcopy(config)

    for key in DERIVED_KEYS:
        result.pop(key, None)
    # A scene is an arrangement rather than a product, and is not manufacturable
    # unless it says so (see 'SceneConfiguration'); anything else is what the
    # package it is declared in is -- the copy's, for a copy into another one,
    # since that is what it would be read as without the key.
    default_manufacturable = False if kind == "scene" else getattr(target_project, "is_manufacturable", None)
    if "manufacturable" in result and result["manufacturable"] == default_manufacturable:
        result.pop("manufacturable")
    manufacturing = result.get("manufacturing")
    if kind == "assembly" and result.get("type") == "assy" and isinstance(manufacturing, dict):
        # An ASSY file's own instructions are how it is put together unless it
        # says otherwise (see 'AssemblyConfiguration.normalize').
        if manufacturing.get("method") == ASSEMBLY_METHOD_ASSY:
            manufacturing.pop("method")
        if not manufacturing:
            result.pop("manufacturing")
    declared = _declared_properties(project, kind, declared_name)
    if declared is not False:
        if declared is None:
            result.pop("properties", None)
        else:
            result["properties"] = declared
    parameters = result.get("parameters")
    if isinstance(parameters, dict):
        if ";" in name:
            # What an instance is named with ('bracket;length=10') is what a
            # copy of it declares as its defaults.
            for param in parameters.values():
                if isinstance(param, dict) and VALUE in param:
                    param[DEFAULT] = param[VALUE]
        # And nothing else of what this process builds an object with: an
        # override from the user's configuration is theirs, not the package's.
        parameters = as_declared(parameters)
        if kind != "interface":
            parameters = {key: compact_parameter(value) for key, value in parameters.items()}
        result["parameters"] = parameters

    if kind in _FILE_KINDS:
        path = _file_path(project, kind, declared_name, config, target_project, target_name)
        if path is None:
            result.pop("path", None)
        else:
            # Where it was if the declaration said so; after everything it
            # said, if the original found its file without being told.
            result["path"] = path

    if target_project is not project:
        _spell_out_references(project, result)
        why = _links_not_portable(project, kind, declared_name, config, target_project)
        if why is not None:
            raise ValueError(
                "%s:%s cannot be copied into %s: %s" % (project.name, declared_name, target_project.name, why)
            )

    for key in [key for key, value in result.items() if value is None]:
        del result[key]
    return result


def yaml_text(name: str, value) -> str:
    """'name: value' as YAML, keys in the order they are in, wide enough never to fold a line (see 'styled')."""
    import ruamel.yaml

    yaml = ruamel.yaml.YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.width = 4096
    stream = io.StringIO()
    yaml.dump(styled({name: value}), stream)
    return stream.getvalue()


# The most scalars a list is written on one line with: a location, a vector, a
# size. A longer one is a list somebody reads an item at a time.
_FLOW_ITEMS = 8


def _is_scalar(value) -> bool:
    return isinstance(value, (str, int, float, bool)) or value is None


def _flows(value) -> bool:
    """Whether a list is short and flat enough to be written on one line, as a location is: '[[0, 0, 0], [0, 0, 1], 0]'."""
    if not isinstance(value, (list, tuple)) or len(value) > _FLOW_ITEMS:
        return False
    for item in value:
        if isinstance(item, (list, tuple)):
            if len(item) > _FLOW_ITEMS or not all(_is_scalar(each) and not _multiline(each) for each in item):
                return False
        elif not _is_scalar(item) or _multiline(item):
            return False
    return True


def _multiline(value) -> bool:
    return isinstance(value, str) and "\n" in value


def styled(value):
    """'value' as ruamel writes it the way a person writes a 'partcad.yaml'.

    Every mapping a mapping and every sequence a list, which is all a dumper
    knows; a short flat list on one line, as a location or a vector is written;
    and text of several lines as a block ('|'), not as one line of escapes.
    """
    from ruamel.yaml.comments import CommentedMap, CommentedSeq
    from ruamel.yaml.scalarstring import LiteralScalarString

    if isinstance(value, dict):
        result = CommentedMap()
        for key, item in value.items():
            result[str(key)] = styled(item)
        return result
    if isinstance(value, (list, tuple)):
        result = CommentedSeq(styled(item) for item in value)
        if _flows(value):
            result.fa.set_flow_style()
        return result
    if _multiline(value):
        return LiteralScalarString(value)
    if _is_scalar(value):
        return value
    return str(value)
