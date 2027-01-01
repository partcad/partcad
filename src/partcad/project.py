#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2023-08-19
#
# Licensed under Apache License, Version 2.0.

from __future__ import annotations

import asyncio
import contextlib
import copy
import functools
import inspect
import io
import os
import re
import shutil
import threading
import typing
import urllib.parse

# from pprint import pformat
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional

import ruamel.yaml
import ruamel.yaml.comments
from ruamel.yaml.scalarstring import SingleQuotedScalarString

from partcad_utils import assy_filter, object_names
from partcad_utils import parameters as pc_parameters
from partcad_utils import pcignore
from partcad_utils.utils import (
    escape_name,
    format_parameterized_name,
    normalize_resource_path,
    parse_parameterized_name,
    redacted_url,
    resolve_resource_path,
)

from . import (
    assembly,
    assembly_config,
)
from . import assembly_factory_alias as afa
from . import (
    assembly_guide,
    cmf,
)
from . import config as pc_config
from . import (
    dependency_location,
)
from . import document as pc_document
from . import (
    edit_lock,
    factory,
)
from . import fast_only as fast_only_mod
from . import (
    implicit_parts,
    interface,
    interface_config,
)
from . import logging as pc_logging
from . import (
    material,
    material_config,
    output,
    package_versions,
    part_config,
    part_config_manufacturing,
)
from . import part_factory_alias as pfa
from . import (
    plugin_config,
    plugin_provider,
    plugin_repository,
    printers,
    privacy,
    project_config,
    records,
    reference,
    round_trip_yaml,
    scene,
    scene_config,
)
from . import scene_factory as scnf
from . import (
    sketch,
    sketch_config,
)
from . import sketch_factory_alias as sfa
from . import software as pc_software
from . import (
    software_config,
)
from . import tags as pc_tags
from . import (
    telemetry,
)
from .config import Configuration
from .dependency_pin import plain_reads_back
from .document_pdf import render_pdf_async
from .enrich import enriched_source_name
from .exception import AlreadyDeclared, EmptyShapesError, NeedsUpdateException, ObjectNameTakenError
from .part import Part
from .part_factory import SOLID_REQUIRED
from .render import render_cfg_merge
from .shape_config import NO_DEFAULT
from .shared_parameters import SharedParameters

if TYPE_CHECKING:
    from partcad.context import Context
    from partcad.shape import Shape


# The kinds of first-class objects a package may contain, mapped to the
# 'partcad.yaml' section that declares them. Kept as data so that introducing a
# new kind of object does not require touching the per-kind accessor plumbing.
OBJECT_KINDS = (
    "material",
    "color",
    "finish",
    "interface",
    "sketch",
    "part",
    "assembly",
    "scene",
    "provider",
    "repository",
    "software",
    "partType",
    "sketchType",
)
OBJECT_KIND_SECTIONS = {
    # What a part is made of, rather than a part: a 'Material' is not a shape
    # and nothing constructs it, so it has neither a factory nor a 'type'.
    "material": "materials",
    # The other two kinds of CMF declaration (see 'partcad.cmf'): data like a
    # material, each in a namespace of its own.
    "color": "colors",
    "finish": "finishes",
    "interface": "interfaces",
    "sketch": "sketches",
    "part": "parts",
    "assembly": "assemblies",
    # A scene is a placed arrangement rather than a product, built out of the
    # very same files an assembly is; see 'partcad.scene'.
    "scene": "scenes",
    "provider": "providers",
    "repository": "repositories",
    # 'software' is the one kind of object that is neither a shape nor a plugin:
    # a file the product ships with (a firmware image, a binary) rather than
    # geometry or a way of getting geometry. The section is named the same in
    # the singular and the plural, which is why this entry looks like a no-op.
    "software": "software",
    # A 'partType' is a package-defined way to construct parts (e.g. a wrapper
    # script). It is enumerable like any other object, but it is not a shape and
    # is never instantiated: parts whose 'type' references it are constructed by
    # PartFactoryWrapper, which looks the definition up here.
    "partType": "partTypes",
    # The same for sketches: a 'sketchType' is how a package teaches PartCAD to
    # build a sketch, and sketches whose 'type' references it are constructed by
    # SketchFactoryWrapper (see 'partcad.type_wrapper').
    "sketchType": "sketchTypes",
}

# The object kinds a package creates on demand rather than when it loads.
#
# The four that are shapes, and the expensive ones: a catalog package declares
# thousands of them, and creating one runs a factory. Which of them a command
# wants is the command's business -- 'pc list assemblies' wants assemblies, 'pc
# render //pkg:bolt' wants one part -- and a package that made all four as it
# loaded answered every one of those questions by doing all of the work. So the
# dictionaries below are filled per kind, the first time somebody reads the one
# they are after (see '_lazy_objects'), and a lookup by name creates just the
# object named (see 'get_object').
#
# The kinds that are not here stay eager, and are not an oversight: materials
# and software are data rather than shapes, and interfaces and mates are what
# the shapes are declared in terms of - a package has a handful of each, and
# the parts that name them are created after them, which is the order
# '_instantiate_objects' sets out.
LAZY_OBJECT_KINDS = ("sketch", "part", "assembly", "scene")

# The kinds of object a command names, in the order a name of unknown kind is
# looked for in: the most frequent first. They share one namespace -- a name is
# one object of a package, whatever its kind -- which is what lets a command take
# a bare name and find out what it is ('Project.object_kind') instead of being
# told with '-a', '-s' and the rest. See 'partcad_utils.object_names', which
# both ends of the wire read this rule from, and '_refuse_duplicate_names' for
# what happens to a package that breaks it.
NAMED_OBJECT_KINDS = object_names.NAMED_KINDS

# The object types that are references to another object rather than an object
# of their own. Parametrizing one of these does not mean applying the values to
# it - it declares no parameters to apply them to - but asking for the instance
# of what it points at that has them, so the values are handed to it in 'with'
# and it passes them on (see 'PartFactoryAlias', 'PartFactoryEnrich'). That is
# what makes a chain of aliases and enriches work in any order.
PARAMETER_PASSING_TYPES = ("alias", "enrich")

# Why an alias that declares a 'map:' is not created, of whatever kind (see
# 'init_object_by_config'). An enrich of the same 'source' is what gives the
# object it names names of its own, and means what the map on an alias used to.
ALIAS_TAKES_NO_MAP = (
    "an alias is the object it names under another name and takes no 'map:'; "
    "to give it names of its own, declare it 'type: enrich' with the same 'source'"
)


def unless_skipped(factory_name: str, config):
    """'config', or the reference to its source that a part whose manufacturing is skipped is instead.

    Asked by every path that hands a part's declaration to 'factory.instantiate'
    -- a name, a parametrized name, an instance the package resolved itself --
    so that 'top;length=96' is its stock for the same reason 'top' would be. See
    'part_config_manufacturing.instead_of_skipped'.
    """
    if factory_name != "part":
        return config
    return part_config_manufacturing.instead_of_skipped(config)


def refuse_a_mapped_alias(config) -> None:
    """Raise 'ALIAS_TAKES_NO_MAP' if 'config' is an alias that declares a 'map:'.

    Asked by every path that hands a declaration to 'factory.instantiate' - a
    name, a parametrized name and an instance the package resolved itself - so
    that ':a;width=2' is refused for the same reason ':a' is, rather than built
    from the declaration ':a' is refused for. Each of them records the refusal
    against the object it was making ('record_broken_object').
    """
    if config.get("type") == "alias" and "map" in config:
        raise ValueError(ALIAS_TAKES_NO_MAP)


# Object types whose parts the object itself materializes, rather than the
# package declaring them: a STEP assembly's components become the parts
# '<assembly>/<component>', a URDF's links the parts '<assembly>/<link>', a
# Gazebo world's links the parts '<scene>/<model>/<link>', and an MJCF model's
# geoms the parts '<object>/<body>'. Such a part is only
# in 'Project.parts' once the object has been built, so 'get_part' builds it on
# demand (see '_materialize_derived_part').
# 'step' is the one built-in factory that does it. Every other one is an
# 'import:' type - a URDF, an MJCF model, a Gazebo world, or whatever a plugin
# package teaches PartCAD to read next - and those cannot be listed here,
# because the whole point of the section is that PartCAD does not know what is
# in it (see 'output.IMPORT').
#
# So the test is by exclusion: a type no built-in factory is registered for is
# an imported one. That is exact for a working package, and for a broken one -
# a typo in 'type:' - it means this claims the object and the build then fails
# with the type error, which is the same failure the object was going to
# produce anyway and says the same thing.
#
# It has to stay a dictionary lookup and nothing more: '_derived_part_owner()'
# runs on every part lookup, and resolving the declaration would need a context
# and a package fetch to answer a question asked thousands of times.
PART_PRODUCING_BUILTIN_TYPES = ("step",)


def produces_own_parts(kind: str, type_name) -> bool:
    """Whether objects of this type materialize their own parts."""
    if not isinstance(type_name, str) or not type_name:
        return False
    if type_name in PART_PRODUCING_BUILTIN_TYPES:
        return True
    return type_name not in factory.all.get(kind, {})


# How often a caller waiting on somebody else's derived-part build looks again.
# It waits for a CAD build, so the granularity costs nothing next to what it is
# waiting for; what matters is that the wait yields to the loop instead of
# occupying a thread.
_DERIVED_PART_POLL_SECONDS = 0.01


def _has_running_loop() -> bool:
    """Whether this thread is already running an event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


# What every refusal to replace a declaration ends with: the one spelling of the
# option, '--replace', across 'pc add', 'pc import', 'pc ops deps add' and
# 'pc qual add' (and 'replace' in the daemon's requests, and in the MCP tools').
# Only a refusal '--replace' gets past ends with it, which is what
# 'already_declared' tells a replaceable one by.
REPLACE_HINT = "say '--replace' to replace it"


def _written_key(written, section: str, name: str) -> bool:
    """Whether the document an edit reads has 'name' as a key of its own under 'section'.

    Not a key a template spells, which is a different key until it renders,
    and not one a YAML merge ('<<: *base') provides -- alone, or beneath a key
    of the mapping's own that overrides it: taking either out by name would
    leave the merged declaration where it is written.
    """
    keys = written.get(section) if isinstance(written, dict) else None
    if not isinstance(keys, dict) or name not in keys:
        return False
    own = getattr(keys, "non_merged_items", None)
    if own is not None and not any(key == name for key, _ in own()):
        return False
    for merged in getattr(keys, "merge", None) or ():
        # ruamel's merge is the merged mappings, or (position, mapping) pairs.
        merged = merged[1] if isinstance(merged, tuple) else merged
        if isinstance(merged, dict) and name in merged:
            return False
    return True


def already_declared(conflicts, what: typing.Optional[str] = None) -> typing.Optional[AlreadyDeclared]:
    """The refusal of 'what' over 'conflicts' (each from 'Project.declared_conflict', or None); None for none.

    One error for every name in the way, so that an import says all of them at
    once rather than one per attempt. Replaceable only where '--replace' gets
    past every one of them (see 'REPLACE_HINT').
    """
    conflicts = [conflict for conflict in conflicts if conflict]
    if not conflicts:
        return None
    text = "; ".join(conflicts)
    return AlreadyDeclared(
        "%s: %s" % (what, text) if what else text,
        replaceable=all(conflict.endswith(REPLACE_HINT) for conflict in conflicts),
    )


# The file extension each object kind is written to, where it is not the kind's
# own name. 'None' means the kind is not file-backed at all, so what the user
# names is the object rather than a path. Lifted out of the 'add_*' methods
# because the URL form of 'pc add' has to derive the same name from the last
# segment of a URL, and two copies of these would name one file two ways.
SECTION_EXTENSIONS = {
    "sketches": {"cadquery": "py", "build123d": "py", "basic": None},
    "parts": {"cadquery": "py", "build123d": "py", "chili3d": "chili", "sdf": "py", "basic": None},
    "assemblies": {},
}


# What '_skipped_by' returns for a declaration whose 'unless' PartCAD could not
# read. Not a clause - nothing excluded it - but the object is dropped all the
# same, and recorded as broken so that the reason reaches the user.
INVALID_UNLESS = "<invalid 'unless'>"


def _one_edit_at_a_time(method):
    """'method' reads this package's 'partcad.yaml', changes it and replaces it: done under 'Project._editing'."""

    @functools.wraps(method)
    def locked(self, *args, **kwargs):
        with self._editing():
            return method(self, *args, **kwargs)

    return locked


class _Restoring:
    """A 'Project.restored_on_failure' guard: the file as it opened, and what each write under it wrote.

    'overtaken' is that something else changed the file while it was open: a
    write found the file other than the guard last knew it -- as it opened,
    or as its last write left it -- and so wrote that change back with its
    own. Putting the file back as it opened would then lose the change.
    """

    def __init__(self, before):
        self.thread = threading.get_ident()
        self.before = before
        self.written = []
        self.overtaken = False

    def replacing(self, found) -> None:
        """A write under this guard is about to replace 'found', the file as it is now."""
        if found != (self.written[-1] if self.written else self.before):
            self.overtaken = True


def _as_read(value):
    """A string of a comment, written so that PartCAD reads it back as that string.

    'ruamel' writes YAML 1.2 and PartCAD reads YAML 1.1, so a comment that says
    'yes', 'off' or '0123' written plain would be read back as a boolean or a
    number: such a value is quoted. One of more than one line is a literal block,
    stripped of the line break after it ('|-'), the way somebody writing Markdown
    by hand would write it -- and a block is text whatever it holds.
    """
    from ruamel.yaml.scalarstring import LiteralScalarString

    from partcad_utils import config_yaml

    if not isinstance(value, str):
        return value
    if "\n" in value:
        return LiteralScalarString(value)
    if config_yaml.scalar(value) != value:
        return SingleQuotedScalarString(value)
    return value


def _readme_cfg(render_cfg) -> dict:
    """The package document's own file type configuration: 'readme:' under 'render:', as a mapping."""
    cfg = (render_cfg or {}).get("readme", {})
    if isinstance(cfg, str):
        cfg = {"path": cfg}
    return cfg if isinstance(cfg, dict) else {}


def _readme_picture_cfg(render_cfg, *export_cfgs) -> dict:
    """An object's merged 'render:' configuration, with a file type for its picture in the package document.

    The one the configuration declares, and SVG where it declares none: a
    package that says nothing of pictures has not said that its document is to
    list nothing. That SVG is configured by 'export:' where it is declared there,
    which is read for it as well and says where it is written ('prefix'):
    'export_cfgs' are those sections, the package's and then the object's. None
    of them is changed.
    """
    if any(image_format in render_cfg for image_format in ("svg", "png", "jpeg")):
        return render_cfg
    export_cfg = {}
    for cfg in export_cfgs:
        if isinstance(cfg, dict) and "svg" in cfg:
            export_cfg = render_cfg_merge(export_cfg, {"svg": copy.deepcopy(cfg["svg"])})
    return {**render_cfg, "svg": export_cfg.get("svg")}


def _readme_scratch_file(render_dir, test_path, number) -> str:
    """Where in 'render_dir' a picture the document expects at 'test_path' is rendered: always inside it.

    An absolute 'prefix', or one that leads out of the output directory, is not
    followed: it says where 'pc design render' writes, and this is not its output.
    """
    path = os.path.normpath(test_path)
    if os.path.isabs(path) or os.path.splitdrive(path)[0] or path.split(os.sep)[0] == os.pardir:
        path = "picture-%d%s" % (number, os.path.splitext(path)[1])
    return os.path.join(render_dir, path)


def _readme_image_markup(src, name) -> str:
    """The '<img>' markup for the projection of the shape called 'name', found at 'src'."""
    return '<img src="%s" alt="%s" style="%s">' % (src, name, pc_document.MARKDOWN_IMAGE_STYLE)


# The pictures a package document can show by linking to them: what a browser
# draws from a file, by its extension.
_README_PICTURE_EXTENSIONS = (".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp")

_README_HTML_PICTURE = re.compile(r"""<img\b[^>]*?\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_README_MARKDOWN_PICTURE = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")


# A reference definition, '[label]: target' on a line of its own, and a picture
# that names one: '![alt][label]', '![label][]' or '![label]'.
_README_REFERENCE_DEFINITION = re.compile(r"^ {0,3}\[([^\]]+)\]:[ \t]*<?([^\s>]+)>?", re.MULTILINE)
_README_PICTURE_REFERENCE = re.compile(r"!\[([^\]]*)\](?:\[([^\]]*)\]|(?![\[(]))")


def _readme_label(label) -> str:
    """A reference label as markdown matches it: whatever its case and its runs of white space."""
    return " ".join(label.split()).casefold()


def _readme_picture_links(lines) -> list:
    """Every picture the lines of a package document link to, as the link is written: HTML and markdown alike.

    A reference-style picture is the target of the definition it names, and a
    definition only a link names is no picture.
    """
    text = "\n".join(lines)
    links = []
    for match in _README_HTML_PICTURE.finditer(text):
        links.append(match.group(1) if match.group(1) is not None else match.group(2))
    links.extend(match.group(1) for match in _README_MARKDOWN_PICTURE.finditer(text))
    definitions = {}
    for match in _README_REFERENCE_DEFINITION.finditer(text):
        # The first definition of a label is the one markdown uses.
        definitions.setdefault(_readme_label(match.group(1)), match.group(2))
    for match in _README_PICTURE_REFERENCE.finditer(text):
        label = match.group(2) if match.group(2) else match.group(1)
        target = definitions.get(_readme_label(label))
        if target is not None:
            links.append(target)
    return links


def _readme_local_picture(link, document_dir):
    """The file a picture link of a package document names, relative to the document as a browser reads it, or None.

    None for what is not a file next to the document: an address, an absolute
    link, a fragment, anything but a picture, and a file that is not there.
    """
    if not link or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", link) or link.startswith(("/", "\\", "#")):
        return None
    relative = urllib.parse.unquote(re.split(r"[?#]", link, maxsplit=1)[0])
    if not relative or not relative.lower().endswith(_README_PICTURE_EXTENSIONS):
        return None
    file = os.path.normpath(os.path.join(document_dir, relative))
    return file if os.path.isfile(file) else None


def _readme_cell(text) -> str:
    """A value made safe to put in one cell of a generated markdown table."""
    text = "" if text is None else str(text)
    return text.replace("|", "\\|").replace("\n", "<br/>")


def declare_object_type_parameters(factory_name: str, config: dict, params: dict) -> None:
    """Declare the object-type parameters a reference sets but the object does not.

    An object-type parameter belongs to the *type* rather than to the
    declaration (see 'factory.accepted_object_type_parameters'), so it is there
    to be set whether or not the package that wrote the object thought to
    mention it. Without this, 'bends;include=BEND_UP,BEND_DOWN' would be refused
    by the two checks below - the object "has no parameters", and then the
    parameter "is not declared in" it - and a DXF sketch could only be read
    layer by layer if every combination of layers had been declared in advance,
    which is the opposite of what a parameter is for.

    Only the names this reference actually sets are declared, and only where the
    object declares nothing of that name itself: a declaration that is there is
    the one that carries the 'desc', the 'enum' and the default its author
    meant. The type's own default goes in as the default, so an unset parameter
    reads back exactly as it did before anything was declared, and the type
    witnesses its type ('config.declared_parameter_type').

    A name the type does not contribute is left alone, and is rejected moments
    later by 'apply_parameter_values' with the message it has always had. That
    is the point of the registry: every other parameter name is the object's own
    invention, and inventing a declaration for one would turn a typo into a
    parameter nothing reads.
    """
    accepted = factory.accepted_object_type_parameters(factory_name, config.get("type"))
    if not accepted:
        return
    parameters = config.get("parameters")
    for name in params:
        if name not in accepted:
            continue
        if isinstance(parameters, dict) and name in parameters:
            continue
        if not isinstance(parameters, dict):
            parameters = {}
            config["parameters"] = parameters
        default = accepted[name]
        # The default is the type's witness of what the parameter is, which is
        # how it is read everywhere else ('shape_config.object_type_parameter').
        # A parameter that has none - 'material' and 'color', where absent means
        # absent - leaves the type unstated, and an unstated type is the one
        # case 'coerce_parameter_value' takes the value exactly as written:
        # right for both of them, and better than guessing at a type here.
        declaration = {"type": pc_config.declared_parameter_type(default)}
        if default is not NO_DEFAULT:
            declaration["default"] = default
        parameters[name] = declaration


# The enriches each thread is in the middle of making, outermost first, as
# (package, kind, instance) - see 'Project._get_enrich'.
_ENRICHING = threading.local()


def _shared_by_alias(document, declaration, keys) -> typing.Optional[str]:
    """What of 'declaration' the document reaches from more than one place: 'itself', a key, or None.

    Counted by identity: a YAML alias is the very object its anchor is, and so
    is what a '<<:' merge brings in. Only the declaration itself and what is
    under 'keys' are asked about; every container is counted, but the walk does
    not go into one it has been in, so a cycle of aliases ends.
    """
    seen: dict = {}
    stack = [document]
    while stack:
        node = stack.pop()
        if not isinstance(node, (dict, list)):
            continue
        seen[id(node)] = seen.get(id(node), 0) + 1
        if seen[id(node)] > 1:
            continue
        stack.extend(node.values() if isinstance(node, dict) else node)

    def shared_under(node, visited) -> bool:
        if not isinstance(node, (dict, list)) or id(node) in visited:
            return False
        visited.add(id(node))
        if seen.get(id(node), 0) > 1:
            return True
        return any(shared_under(item, visited) for item in (node.values() if isinstance(node, dict) else node))

    if seen.get(id(declaration), 0) > 1:
        return "itself"
    for key in keys:
        if key in declaration and shared_under(declaration[key], set()):
            return "its '%s:'" % key
    return None


def _enriches_being_made() -> list:
    making = getattr(_ENRICHING, "stack", None)
    if making is None:
        making = _ENRICHING.stack = []
    return making


def _named_objects(sketches, interfaces, parts, assemblies, scenes) -> list:
    """The objects a request names, as (kind, name), in the order 'render_async' takes the kinds in."""
    return [
        (kind, name)
        for kind, names in (
            ("sketch", sketches),
            ("interface", interfaces),
            ("part", parts),
            ("assembly", assemblies),
            ("scene", scenes),
        )
        for name in names or []
    ]


def _unfinalized_reason(shape) -> typing.Optional[str]:
    """Why a run over its whole package leaves 'shape' out, or None when it does not.

    A shape that is not finalized is left out of what its package produces and
    qualifies as a whole: 'pc render', 'pc export' and 'pc qual test' naming no
    object, and every run over a subtree. Only a 'kicad' part is not finalized
    unless it says otherwise (see 'Shape.__init__'), which is how CI's runs over
    every example were kept from building the board when 'finalized' was
    introduced (#354, "handle test lock up"). Naming the object is asking for
    it, and 'render_async' then writes it like any other.
    """
    if getattr(shape, "finalized", True):
        return None
    if "finalized" in (shape.config or {}):
        return "it declares 'finalized: false'"
    return "a '%s' part is not finalized, and a run over its whole package leaves it out" % shape.config.get("type")


def _leaves_out_unfinalized(shape, hint: typing.Optional[str] = None) -> bool:
    """Whether a run over its whole package passes over 'shape', saying so when it does.

    It used to be passed over without a word, which is how a render of the
    KiCad example ended well having written nothing. Said at the level
    '--fast-only' says the same kind of thing at (see 'fast_only.leaves_out').
    """
    reason = _unfinalized_reason(shape)
    if reason is None:
        return False
    pc_logging.info(
        "Skipping the %s '%s:%s': %s%s"
        % (shape.kind, shape.project_name, shape.name, reason, "; %s" % hint if hint else "")
    )
    return True


@telemetry.instrument()
class Project(project_config.Configuration):
    providers: dict[str, plugin_provider.Provider]
    repositories: dict[str, plugin_repository.Repository]
    software: dict[str, pc_software.Software]

    # The commit this package was read at, and the package it is a revision of,
    # for a package loaded as '<name>@<revision>' (see 'partcad.package_versions');
    # None for every other package, which is read from wherever it is loaded.
    revision_sha: typing.Optional[str] = None
    revision_of: typing.Optional[str] = None
    # For the package as the git index holds it ('<name>@STAGED'): the tree it
    # was read out of, which it is answered for while the index still holds it.
    revision_tree: typing.Optional[str] = None
    # The 'partcad.yaml' of a package read from a file ('ProjectLocal').
    config_path: str

    class MaterialLock(object):
        """The lock of one CMF declaration ('partcad.cmf'): materials, colours and finishes alike.

        Keyed by kind and name, since the three kinds have namespaces of their
        own and a colour may well share its name with a material.
        """

        def __init__(self, prj: Project, material_name: str, kind: str = "material"):
            prj.material_locks_lock.acquire()
            key = (kind, material_name)
            if key not in prj.material_locks:
                prj.material_locks[key] = threading.Lock()
            self.lock = prj.material_locks[key]
            prj.material_locks_lock.release()

        def __enter__(self, *_args):
            self.lock.acquire()

        def __exit__(self, *_args):
            self.lock.release()

    class InterfaceLock(object):
        def __init__(self, prj: Project, interface_name: str):
            prj.interface_locks_lock.acquire()
            if interface_name not in prj.interface_locks:
                prj.interface_locks[interface_name] = threading.Lock()
            self.lock = prj.interface_locks[interface_name]
            prj.interface_locks_lock.release()

        def __enter__(self, *_args):
            self.lock.acquire()

        def __exit__(self, *_args):
            self.lock.release()

    class SketchLock(object):
        def __init__(self, prj: Project, sketch_name: str):
            prj.sketch_locks_lock.acquire()
            if sketch_name not in prj.sketch_locks:
                prj.sketch_locks[sketch_name] = threading.Lock()
            self.lock = prj.sketch_locks[sketch_name]
            prj.sketch_locks_lock.release()

        def __enter__(self, *_args):
            self.lock.acquire()

        def __exit__(self, *_args):
            self.lock.release()

    class PartLock(object):
        def __init__(self, prj: Project, part_name: str):
            prj.part_locks_lock.acquire()
            if part_name not in prj.part_locks:
                prj.part_locks[part_name] = threading.Lock()
            self.lock = prj.part_locks[part_name]
            prj.part_locks_lock.release()

        def __enter__(self, *_args):
            self.lock.acquire()

        def __exit__(self, *_args):
            self.lock.release()

    class AssemblyLock(object):
        def __init__(self, prj: Project, assembly_name: str):
            prj.assembly_locks_lock.acquire()
            if assembly_name not in prj.assembly_locks:
                prj.assembly_locks[assembly_name] = threading.Lock()
            self.lock = prj.assembly_locks[assembly_name]
            prj.assembly_locks_lock.release()

        def __enter__(self, *_args):
            self.lock.acquire()

        def __exit__(self, *_args):
            self.lock.release()

    class SceneLock(object):
        def __init__(self, prj: Project, scene_name: str):
            prj.scene_locks_lock.acquire()
            if scene_name not in prj.scene_locks:
                prj.scene_locks[scene_name] = threading.Lock()
            self.lock = prj.scene_locks[scene_name]
            prj.scene_locks_lock.release()

        def __enter__(self, *_args):
            self.lock.acquire()

        def __exit__(self, *_args):
            self.lock.release()

    # Which lock guards one object of a kind. The bulk pass takes the same one a
    # lookup by name takes (see 'get_object'), which is what makes the two safe
    # to run at once.
    OBJECT_KIND_LOCKS: typing.ClassVar[dict] = {}

    class ProviderLock(object):
        def __init__(self, prj: Project, provider_name: str):
            prj.provider_locks_lock.acquire()
            if provider_name not in prj.provider_locks:
                prj.provider_locks[provider_name] = threading.Lock()
            self.lock = prj.provider_locks[provider_name]
            prj.provider_locks_lock.release()

        def __enter__(self, *_args):
            self.lock.acquire()

        def __exit__(self, *_args):
            self.lock.release()

    class RepositoryLock(object):
        def __init__(self, prj: Project, repository_name: str):
            prj.repository_locks_lock.acquire()
            if repository_name not in prj.repository_locks:
                prj.repository_locks[repository_name] = threading.Lock()
            self.lock = prj.repository_locks[repository_name]
            prj.repository_locks_lock.release()

        def __enter__(self, *_args):
            self.lock.acquire()

        def __exit__(self, *_args):
            self.lock.release()

    class SoftwareLock(object):
        def __init__(self, prj: Project, software_name: str):
            prj.software_locks_lock.acquire()
            if software_name not in prj.software_locks:
                prj.software_locks[software_name] = threading.Lock()
            self.lock = prj.software_locks[software_name]
            prj.software_locks_lock.release()

        def __enter__(self, *_args):
            self.lock.acquire()

        def __exit__(self, *_args):
            self.lock.release()

    def __init__(
        self,
        ctx: Context,
        name: str,
        path: str,
        config_obj: dict | None = None,
        inherited_config: dict | None = None,
    ):
        super().__init__(
            name,
            path,
            config_obj=config_obj,
            inherited_config=inherited_config,
        )
        self.ctx = ctx

        # Protect the critical sections from access in different threads
        self.lock = threading.Lock()
        # The 'restored_on_failure' guards open on this package (see '_Restoring').
        self._restoring = []

        # Objects this package declares but could not instantiate, as
        # {kind: {name: reason}}. They are kept rather than dropped so that the
        # package can say what is missing and why: an object that vanishes with
        # nothing but a line in a log leaves the user staring at an empty
        # package with no way to tell an empty one from a broken one.
        self.broken_objects: dict[str, dict[str, str]] = {kind: {} for kind in OBJECT_KINDS}
        # Of those, the ones that are broken because *PartCAD* retired their
        # type. Kept apart because the two call for opposite things: a broken
        # object is a failure to report, and a retired one is a declaration
        # nobody can now make work, which every command that merely walks the
        # package has to be able to walk past. See 'record_broken_object'.
        self.retired_objects: dict[str, set] = {kind: set() for kind in OBJECT_KINDS}

        # Objects this package declares but which do not apply here, as
        # {kind: {name: clause}} - the 'unless' clause of theirs that excluded
        # them, as text. Kept apart from 'broken_objects': nothing failed, and
        # nothing is to be fixed. See 'partcad.tags'.
        self.skipped_objects: dict[str, dict[str, str]] = {kind: {} for kind in OBJECT_KINDS}

        # option: "unless"
        # description: the conditions this package does not work under
        # values: a tag, or a list whose entries are tags (any one excludes) and
        #         lists of tags (all of which must hold together to exclude)
        # default: none
        #
        # Decided here rather than in 'Configuration', which has no context and
        # therefore no tags to decide against. A malformed 'unless' is reported
        # and then ignored: raising would take the whole package - and every
        # package underneath it - out of the tree over a typo, which is a far
        # worse outcome than loading a package that meant to exclude itself.
        try:
            self.skipped_by = pc_tags.excluded_by(self.config_obj, ctx.tags, self.name)
        except ValueError as e:
            pc_logging.error(str(e))
            self.skipped_by = None
        self.skipped = self.skipped_by is not None
        if self.skipped:
            pc_logging.info("Skipping the package '%s': excluded by 'unless' (%s)" % (self.name, self.skipped_by))

        # self._object_configs[kind] holds the declared configuration of every
        # object of that kind. 'None' means "not enumerated yet": a local
        # package knows everything from its parsed 'partcad.yaml' and populates
        # all kinds here, while a plugin-backed package (see ProjectPlugin)
        # leaves them None and fills them on demand through the accessors
        # (object_config / object_configs / object_names).
        self._object_configs: dict[str, typing.Optional[dict]] = {
            kind: self._initial_object_configs(kind) for kind in OBJECT_KINDS
        }

        # {kind: {interface name: [objects that implement it]}}, built on the
        # first search that asks for one and never while a package loads:
        # 'pc list' does not ask, and must not pay for an index it does not
        # read. See 'partcad.shape_ports.interface_index'.
        self.interface_indexes: dict[str, dict] = {}

        # The instantiated objects of each kind, filled lazily by the getters.
        self.materials = {}
        self.material_locks = {}
        self.material_locks_lock = threading.Lock()
        self.colors = {}
        self.finishes = {}
        # Why each CMF instance that was asked for and could not be made was
        # not, by (kind, instance key): 'get_cmf' answers None either way, and
        # an enrich of one, or a part made in one, has to be able to say why.
        self.cmf_failures: dict[tuple, str] = {}

        self.interfaces = {}
        self.interface_locks = {}
        self.interface_locks_lock = threading.Lock()

        # The four lazy kinds (see 'LAZY_OBJECT_KINDS'). Held under private
        # names because the ones the rest of the world reads are properties
        # that fill them first.
        self._sketches: dict[str, sketch.Sketch] = {}
        self.sketch_locks = {}
        self.sketch_locks_lock = threading.Lock()

        self._parts: dict[str, Part] = {}
        self.part_locks = {}
        self.part_locks_lock = threading.Lock()

        self._assemblies: dict[str, assembly.Assembly] = {}
        self.assembly_locks = {}
        self.assembly_locks_lock = threading.Lock()

        self._scenes: dict[str, scene.Scene] = {}
        self.scene_locks = {}
        self.scene_locks_lock = threading.Lock()

        # Which of the lazy kinds have been created in bulk already, and the
        # lock that makes "have they" and "create them" one answer.
        #
        # One lock for all four kinds rather than one lock each: a factory
        # making an object of one kind may ask for an object of another, and
        # two locks taken in whatever order that happens to produce are two
        # threads deadlocking on one package. Re-entrant, because that same
        # factory registers what it makes into the very dictionary this is
        # filling, and because a kind that resolves into itself (an alias to a
        # part of this package) comes back through here on the same thread.
        # '_instantiating_kinds' is what stops that from recursing: it is only
        # ever read by the thread holding the lock, since every other thread is
        # still waiting for it.
        self._instantiated_kinds: set[str] = set()
        self._instantiating_kinds: set[str] = set()
        self._instantiate_lock = threading.RLock()
        # Which declaration each implicitly declared alias belongs to, per kind
        # and built on demand. See 'alias_declared_by'.
        self._alias_index: dict[str, dict] = {}
        # The names that exist because another object's 'aliases' asked for
        # them, per kind, as they are created. See 'init_objects'.
        self._implicit_aliases: dict[str, set] = {}
        # The declarations already normalized, per kind. See '_normalized'.
        self._normalized_configs: dict[str, set] = {}
        # What each declaration states of the shape it produces, as the package
        # states it, per kind: '{name: (declaration, its properties dictionary,
        # a copy of it)}'. See '_remember_declared_properties'.
        self._declared_properties: dict[str, dict] = {}
        self._declared_properties_lock = threading.Lock()

        self.providers = {}
        self.provider_locks = {}
        self.provider_locks_lock = threading.Lock()

        self.repositories = {}
        self.repository_locks = {}
        self.repository_locks_lock = threading.Lock()

        self.software = {}
        self.software_locks = {}
        self.software_locks_lock = threading.Lock()

        # The objects already built to materialize a part of theirs (see
        # '_materialize_derived_part'), and the lock that keeps two threads from
        # building the same one. Keyed by '(kind, name)': 'assemblies:' and
        # 'scenes:' are separate sections, and both hold types that produce
        # parts.
        self._derived_parts_attempted: set[tuple] = set()
        # owner -> the event its builder sets when the build is over. A second
        # caller for the same owner waits on this instead of looking the part
        # up while 'children' is still being filled.
        self._derived_parts_building: dict[tuple, threading.Event] = {}
        self._derived_parts_lock = threading.Lock()

        # Declarations refused because another kind of object of this package
        # has their name, as {kind: {name: reason}}. Checked here, before any
        # object is made: interfaces are made as the package loads, and one
        # made under a name that is not its own would already be in use. See
        # '_refuse_duplicate_names'.
        self._refused_names: dict[str, dict[str, str]] = {}
        # What this package's own top-level 'mates:' section asked for and could
        # not have, as the sentences that said so (see 'init_mates'). Said once,
        # as the package loads, and kept so that qualifying the package says it
        # again: a warm daemon loaded it for an earlier command.
        self.mate_problems: list[str] = []
        self._refuse_duplicate_names()
        # The package-level parameters: one value per name for every object
        # declaring it 'shared: true', and the declarations refused for not
        # agreeing about one. Before any object is made, for the same reason as
        # the names above. See 'partcad.shared_parameters'.
        self.shared_parameters = SharedParameters(self)
        self._refuse_shared_parameter_disagreements()

        if (
            "desc" in self.config_obj
            and self.config_obj["desc"] is not None
            and isinstance(self.config_obj["desc"], str)
        ):
            self.desc = self.config_obj["desc"].strip()
        else:
            self.desc = ""

        if not self.skipped:
            self._instantiate_objects()

    def _initial_object_configs(self, kind: str):
        """The configs of the given kind known at construction time.

        A local package returns everything its configuration declares. A
        plugin-backed package overrides this to return None, deferring
        enumeration until the data is actually requested.
        """
        if self.skipped:
            # A skipped package declares nothing here. Emptying it at the source
            # is what makes every consumer downstream - the listings, the
            # counts, the getters - agree that there is nothing in it, without
            # any of them having to know about tags.
            return {}
        cfg = self.config_obj.get(OBJECT_KIND_SECTIONS[kind])
        return {} if cfg is None else self._filter_skipped(kind, cfg)

    def _skipped_by(self, kind: str, name: str, config) -> typing.Optional[str]:
        """The 'unless' clause excluding this object here, remembering it, or None.

        A malformed 'unless' is recorded as a broken object rather than raised:
        the object is dropped either way, and going through 'broken_objects'
        is what puts the reason in front of the user instead of in a traceback.
        Returns a value in that case too, because the object must not be
        instantiated from a declaration PartCAD could not read.
        """
        try:
            clause = pc_tags.excluded_by(config, self.ctx.tags, "%s:%s" % (self.name, name))
        except ValueError as e:
            self.record_broken_object(kind, name, e)
            return INVALID_UNLESS
        if clause is None:
            return None
        self.skipped_objects.setdefault(kind, {})[name] = clause
        pc_logging.info("Skipping the %s '%s:%s': excluded by 'unless' (%s)" % (kind, self.name, name, clause))
        return clause

    def _filter_skipped(self, kind: str, configs: dict) -> dict:
        """'configs' without the objects that do not apply to this context."""
        if not configs:
            return configs
        return {name: config for name, config in configs.items() if self._skipped_by(kind, name, config) is None}

    def get_skipped_object_clause(self, kind: str, name: str) -> typing.Optional[str]:
        """The 'unless' clause an object was excluded on, or None if it was not.

        The clause as text ('arm64', or 'arm and useDocker'), which is what
        every caller needs it for and what the user will recognize from their
        own configuration.
        """
        return self.skipped_objects.get(kind, {}).get(name)

    def _instantiate_objects(self):
        """Instantiate the package's objects.

        Split out of the constructor so that a plugin-backed package can
        override it to instantiate lazily, on demand, instead of enumerating
        and instantiating everything up front.
        """
        # First: software is a file the package ships, not geometry, so nothing
        # here depends on it having been read, and a part that references one
        # resolves it by name when asked rather than at load time.
        self.init_software()
        # Before the objects that name one: a material is data, so reading it
        # cannot fail on anything that is not read yet, and having them all in
        # place first means a part's 'material' resolves without a second pass.
        self.init_materials()
        # An interface may be defined by a sketch, which it asks for by name
        # ('Interface.__init__'); that creates the one sketch it names rather
        # than every sketch the package has, which is what "after sketches"
        # used to mean here.
        self.init_interfaces()
        self.init_mates()  # After interfaces
        self.init_providers()
        self.init_suppliers()  # after providers
        self.init_repositories()
        # The four kinds that are shapes are NOT created here; they are created
        # when something asks for them (see 'LAZY_OBJECT_KINDS'). The order
        # their 'init_*' used to be called in was a dependency order and it
        # still holds - a sketch before the part that extrudes it, a part
        # before the assembly that places it - but it is now kept by the
        # resolution itself rather than by this sequence: whatever an object
        # names is asked for by name while it is being made, and 'get_object'
        # creates that one thing on the spot. What this order was really
        # protecting is the kinds above, which is why they stayed.

    # The generic object-access layer. Every read of a package's declared
    # objects goes through these three methods so that a plugin-backed package
    # can source the same data lazily without changing any caller.

    def object_configs(self, kind: str) -> dict:
        """All declared configs of 'kind', enumerating on demand if needed."""
        configs = self._object_configs.get(kind)
        if configs is None:
            configs = {} if self.skipped else self._filter_skipped(kind, self._enumerate_object_configs(kind))
            self._object_configs[kind] = configs
            if kind in NAMED_OBJECT_KINDS:
                # A kind a plugin-backed package has only now listed: its names
                # are compared with the kinds known so far, and either side may
                # be the one to lose a name (see '_refuse_duplicate_names').
                self._refuse_duplicate_names()
                configs = self._object_configs[kind]
                assert configs is not None
        return configs

    def _normalized(self, kind: str, name: str, config):
        """'config' with the fields every reader of a declaration expects.

        A declaration gains its 'name' and 'orig_name', its parameter sections
        expanded and the user's overrides applied, when it is normalized - and
        because normalizing happens in place, that used to be a side effect of
        the package creating all of its objects as it loaded. It no longer
        creates them (see 'LAZY_OBJECT_KINDS'), so the accessor does it: a
        declaration read from a package is a normalized one whether or not
        anything has been made out of it.

        Done once per object and remembered, because normalizing is not free -
        it expands the parameter sections and applies the user's overrides - and
        this accessor is read per object by every bulk pass over a kind.

        Only the kinds that have a configuration class here; an interface and a
        material have normalizations of their own (see
        'normalized_interface_config'), and a 'partType' is not an object.
        """
        config_class = self.OBJECT_KIND_CONFIG_CLASSES.get(kind)
        if config_class is None or config is None:
            return config
        done = self._normalized_configs.setdefault(kind, set())
        configs = self._object_configs.get(kind)
        if name in done and configs is not None and configs.get(name) is config:
            return config
        try:
            try:
                normalized = config_class.normalize(name, config, f"{self.name}:{name}", self.ctx.user_config)
            except pc_config.ParameterValueError as e:
                # Only this one of what normalizing may raise: the rest is the
                # caller's to report, as it always was.
                raise ValueError(str(e)) from e
            self.bind_shared_parameters(name, normalized)
        except ValueError as e:
            # A declaration whose parameters cannot hold their own bounds (a
            # default outside its 'min' and 'max', or not one of its 'enum'),
            # or one the package's shared parameter refuses: the object is not
            # served, and says why where it is looked for.
            self._refused_names.setdefault(kind, {})[name] = str(e)
            if configs is not None:
                configs.pop(name, None)
            self.record_broken_object(kind, name, e)
            return None
        if kind in LAZY_OBJECT_KINDS and isinstance(normalized, dict) and "manufacturable" not in normalized:
            # What the package says about anything it produces, written onto the
            # declaration rather than only onto the object. 'ShapeFactory' puts
            # it there as it creates one, which used to mean every declaration
            # carried it once the package had loaded - and 'pc convert' reads
            # the declaration rather than the object, so resolving one part
            # copied the field out of a declaration that nothing had asked for.
            normalized["manufacturable"] = self.is_manufacturable
        if configs is not None and configs.get(name) is not normalized:
            # A short-form declaration ('cube: //other:cube') normalizes into a
            # new dictionary rather than in place, and the package should hold
            # the one every reader is handed.
            configs[name] = normalized
        self._remember_declared_properties(kind, name, normalized)
        done.add(name)
        return normalized

    def _remember_declared_properties(self, kind: str, name: str, declaration) -> None:
        """Keep what 'declaration' states under 'properties:' as the package states it, before anything is made.

        The declaration is the config of the object made out of it, and making
        one records more there: what a part was asked to be made of and drawn
        in, from its 'material' and 'color' parameters
        ('PartFactory.record_object_type_properties'). An instance named with
        parameters is a copy of the declaration, so without this it started
        from what making the object *without* them had recorded - and as what
        is recorded already outranks a parameter (a reader that found the
        material in the file knows better than the request), 'box;color=:red'
        went on reporting the colour 'box' was drawn in, once 'box' had been
        asked for. See '_restore_declared_properties'.

        Taken once per declaration, the first time it is normalized - which is
        before it is made into anything, since every object is made from the
        normalized declaration - and again only for a declaration that states
        its properties afresh. A package that hands the same dictionary back
        keeps what it said the first time; so does a plugin-backed one that
        hands back a new copy of it each time with the same 'properties:'
        inside, which is where making the object recorded into
        ('ProjectExternalRepository._augment'); and one whose every answer is
        new throughout says it again.

        Under a lock of its own, the look and the copy together: lookups run on
        several threads, and one switched out between finding nothing
        remembered and copying would otherwise copy what another had since
        made the object from and recorded.
        """
        if not isinstance(declaration, dict):
            return
        from . import shape_envelope

        properties = declaration.get(shape_envelope.KEY_PROPERTIES)
        with self._declared_properties_lock:
            remembered = self._declared_properties.setdefault(kind, {})
            known = remembered.get(name)
            if known is not None and (known[0] is declaration or (properties is not None and known[1] is properties)):
                return
            remembered[name] = (declaration, properties, copy.deepcopy(properties))

    def _restore_declared_properties(self, kind: str, name: str, config: dict) -> None:
        """Give 'config', a copy of the declaration 'name', back the 'properties:' the declaration states itself.

        What an instance named with parameters is made from: everything the
        declaration says, its own 'properties:' included, and nothing that
        making another object out of it recorded since. The instance records
        what its own parameters ask for as it is made, as the object without
        them did. A declaration nothing remembered - a kind with no
        normalization here - is left as it is.
        """
        known = self._declared_properties.get(kind, {}).get(name)
        if known is None:
            return
        from . import shape_envelope

        declared = known[2]
        if declared is None:
            config.pop(shape_envelope.KEY_PROPERTIES, None)
        else:
            config[shape_envelope.KEY_PROPERTIES] = copy.deepcopy(declared)

    def object_config(self, kind: str, name: str):
        """The config of a single object, fetched individually when possible.

        For a plugin-backed package this avoids a full enumeration: it asks the
        plugin for just this one object and only falls back to listing
        everything if the targeted fetch is not supported.
        """
        if name in self._refused_names.get(kind, ()):
            # Refused for a name another kind of object has, and dropped from
            # 'configs' for it. Asked here as well, because a plugin-backed
            # package would otherwise serve it again through the fetch below.
            return None
        configs = self._object_configs.get(kind)
        if configs is not None and name in configs:
            return self._normalized(kind, name, configs[name])
        # Not in the (possibly already enumerated) set: try a targeted single
        # fetch. A plugin-backed package can serve objects beyond what it
        # enumerates - e.g. the first page of a large, paginated catalog - so
        # any addressable object remains reachable even when it was not listed.
        one = None if self.skipped else self._fetch_object_config(kind, name)
        if one is not None:
            # Filtered here as well as in the enumeration above: an object a
            # plugin-backed package serves without listing reaches the caller
            # through this path only, and 'unless' has to hold on both.
            if self._skipped_by(kind, name, one) is not None:
                return None
            return self._normalized(kind, name, one)
        if configs is None:
            return self._normalized(kind, name, self.object_configs(kind).get(name))
        return None

    def object_names(self, kind: str) -> list:
        return list(self.object_configs(kind).keys())

    def object_descriptions(self, kind: str, implicit: bool = True, include=None) -> dict:
        """What a listing prints beside each name, creating nothing.

        A listing wants two columns and neither of them needs the object: the
        name is the declaration's, and the description is the declaration's
        too, apart from the reference types that declare none - an alias, an
        enrich and a compound are then described by what they point at, and
        that is resolved from the declaration as well (see
        'partcad.reference').

        So a listing does not build a package to print it, which is the whole
        point: 'pc list parts -r //pub' over a catalog of twenty thousand parts
        used to run a factory per row. What that also means is that a listing
        no longer reports a declaration PartCAD cannot use - it does not look
        closely enough to find out. That is 'pc qual test's question, and it asks it
        of every object.

        The parts include the ones no declaration names - a STEP assembly's
        components, a URDF's links - unless 'implicit' is false: they are the
        package's parts as much as the declared ones are, and they are listed
        from what reading the objects that make them says, which is cached (see
        'partcad.implicit_parts'). That is the one thing a listing reads a file
        for. 'include' is asked '(kind, name)' of each such object, and the
        parts of one it refuses are not listed.
        """
        descriptions = {}
        for name, config in list(self.object_configs(kind).items()):
            config = self._normalized(kind, name, config)
            if not isinstance(config, dict):
                descriptions[name] = None
                continue
            desc = config.get("desc")
            # A reference that says what it is keeps its own word for it, the
            # same answer 'PartFactoryAlias' gives the object.
            if config.get("type") in reference.REFERENCE_TYPES and not desc:
                try:
                    desc = reference.describe(config["type"], self.name, self._reference_source(config))
                except Exception as e:
                    # A reference that says nothing about what it points at.
                    # Reported by whoever tries to build it; a listing says what
                    # it can and prints the row.
                    pc_logging.debug("%s: cannot describe '%s': %s" % (self.name, name, e))
            descriptions[name] = desc.strip() if isinstance(desc, str) else desc

        # And the names that exist because another declaration's 'aliases'
        # asked for them. They have no declaration to read, which is why they
        # are listed from the index of who claimed them (see
        # 'alias_declared_by') - and they are listed, because a package really
        # does have an object under each of them.
        for alias, owner in self._aliases_declared(kind).items():
            if alias in descriptions:
                # Refused when it was created: the package declares something
                # else under that name, and that is what it has.
                continue
            descriptions[alias] = reference.describe("alias", self.name, self.name + ":" + owner)

        if kind == "part" and implicit:
            for name, config in self.implicit_parts(include=include).items():
                if name not in descriptions:
                    desc = config.get("desc")
                    descriptions[name] = desc.strip() if isinstance(desc, str) else desc
        return descriptions

    def implicit_parts(self, include=None) -> dict:
        """'{name: config}' of the parts this package's objects make that it does not declare.

        See 'partcad.implicit_parts', which this is the synchronous accessor
        of; a coroutine awaits 'implicit_parts_async'.
        """
        return implicit_parts.of_project(self, include)

    async def implicit_parts_async(self, include=None) -> dict:
        """'implicit_parts' for a caller already on a loop."""
        return await implicit_parts.of_project_async(self, include)

    def _reference_source(self, config: dict) -> str:
        """The '<package>:<object>' a reference declaration resolves to.

        The same answer its factory works out, by the same rules: an enrich
        names an instance, so its parameters are part of which object it points
        at ('enriched_source_name'), while an alias and a compound pass any
        'with' on to what they name.
        """
        if config.get("type") == "enrich":
            return enriched_source_name(self, self, config)
        source = reference.source_of(self, self.name, config, config.get("type", "object"))
        with_parameters = config.get("with")
        if with_parameters:
            package_name, object_name = reference.split(source)
            source = package_name + ":" + format_parameterized_name(object_name, with_parameters)
        return source

    def declares_object(self, kind: str, name: str) -> bool:
        """Whether this package has an object of that kind under that name to offer.

        The question a recursive run asks of every package it walks: an
        unqualified object name means "the one in this package, if it has one",
        and a package that has none is passed over rather than reported. Only a
        run that found none anywhere is an error -- which is what makes
        '//pub/examples...:bolt' usable over a tree where three packages of
        forty declare a bolt.

        Cheap by construction: the declaration is read, nothing is built and
        nothing is instantiated. Asking each package for the object instead
        would build it, and would log a "not found" for each of the
        thirty-seven that do not have one.

        Parameters are the caller's, not part of the name an object is declared
        under, so they are cut off before looking.
        """
        base, _ = parse_parameterized_name(name)
        if self.object_config(kind, base) is not None:
            return True
        if self.alias_declared_by(kind, name) is not None or self.alias_declared_by(kind, base) is not None:
            # A name another declaration's 'aliases:' asks for: it has no
            # declaration of its own, and it is created all the same.
            return True
        if kind == "part" and "/" in base:
            # A part an assembly materializes -- '<assembly>/<link>' of a URDF
            # or of a STEP assembly, '<scene>/<model>/<link>' of a Gazebo world
            # -- is declared nowhere: it exists once that object has been built.
            # It is still nameable, and naming one is how it is asked for, so
            # the package that declares the object it comes out of is the
            # package that has it.
            if self._derived_part_owner(base) is not None:
                return True
            return self.object_config("assembly", base.split("/")[0]) is not None
        return False

    def object_kind(self, name: str, kinds=None) -> typing.Optional[str]:
        """Which kind of object of this package 'name' is, or None if it is none of them.

        What a command asks of a name it was handed without being told what it
        names: a name is one object of a package whatever its kind (see
        'NAMED_OBJECT_KINDS'), so the name is enough to find it, and the kind is
        looked up rather than asked for. 'kinds' narrows the search to what the
        caller can do anything with -- 'pc qual test --simulation' simulates parts, assemblies and
        scenes, and a sketch called 'bolt' is not one -- and is searched in the
        order of 'NAMED_OBJECT_KINDS' whatever order it is given in.

        Two passes, and the second only when the first has no answer. The first
        reads what is in memory and nothing else -- the declarations a package
        already holds, the objects it has made, the names their 'aliases:' ask
        for and the parts an assembly produces -- every kind before any slow
        question is asked. For a package read from a 'partcad.yaml' that is the
        whole answer, since it parsed every declaration as it loaded. The second
        asks the way a lookup by name does ('declares_object'), which is where a
        plugin-backed package goes to its repository: one kind at a time, the
        most frequent first, so that a part -- the usual answer -- costs the one
        round trip it costs when the kind is given.

        Parameters are not part of the name an object is declared under, and
        are cut off before looking; the object they make is of the kind the
        declaration is.
        """
        kinds = NAMED_OBJECT_KINDS if kinds is None else [kind for kind in NAMED_OBJECT_KINDS if kind in kinds]
        for kind in kinds:
            if self._knows_object(kind, name):
                return kind
        for kind in kinds:
            if self.declares_object(kind, name):
                return kind
        return None

    async def object_kind_async(self, name: str, kinds=None) -> typing.Optional[str]:
        """'object_kind()' for a caller already running on a loop.

        The cheap pass is the same dictionary lookups. The slow one awaits what
        a plugin-backed package fetches for each kind before asking it, so that
        the synchronous question then finds the answer memoized, rather than
        waiting for the fetch with the loop stopped (see
        'Context._warm_project_async' for what that costs).
        """
        kinds = NAMED_OBJECT_KINDS if kinds is None else [kind for kind in NAMED_OBJECT_KINDS if kind in kinds]
        for kind in kinds:
            if self._knows_object(kind, name):
                return kind
        base, _ = parse_parameterized_name(name)
        for kind in kinds:
            await self._warm_object_config_async(kind, base)
            if self.declares_object(kind, name):
                return kind
        return None

    def _knows_object(self, kind: str, name: str) -> bool:
        """Whether what this package holds in memory already says 'name' is of 'kind'.

        The cheap half of 'object_kind': dictionary lookups, and the pass over
        declarations already read that builds the index of the names
        'aliases:' ask for. Nothing is fetched, nothing is enumerated and
        nothing is made, so a kind a plugin-backed package has not listed yet
        answers "no" here and is asked properly by the second pass.
        """
        if name in self._refused_names.get(kind, ()):
            return False
        base, _ = parse_parameterized_name(name)
        objects = self.objects(kind)
        if name in objects or base in objects:
            return True
        if kind == "part" and self._derived_part_owner(base) is not None:
            # Read off the assemblies and scenes already known, which is the
            # reason it is cheap enough to ask on every part lookup.
            return True
        configs = self._object_configs.get(kind)
        if configs is None:
            return False
        if base in configs:
            return True
        aliases = self._aliases_declared(kind)
        return name in aliases or base in aliases

    def _refuse_duplicate_names(self) -> None:
        """Keep one object per name across the kinds a command names.

        A name is one object of a package whatever its kind, and this is where
        a package that declares one name twice -- a sketch and an interface
        both called 'm3', an alias of a part called what a scene is -- is made
        to hold to that. The declaration of the kind earlier in
        'NAMED_OBJECT_KINDS' keeps the name, which is also the object a bare
        name resolves to, and every other one is refused: dropped from the
        declarations this package serves, and recorded as broken with the
        reason, so that the log, 'pc qual test' and the Explorer all say what is
        wrong and what to do about it. Refusing it rather than letting one
        silently shadow the other is the point: otherwise a name would mean one
        object to 'pc render' and another to whatever named it with a flag.

        Run as the package loads, before any object is made, over every kind it
        knows; and again each time a plugin-backed package lists a kind it had
        not listed before, which can take a name away from a kind listed
        earlier. An object that package has already made under that name stays
        made -- nothing here takes an object back -- and a single object such a
        package serves without listing it is compared with nothing, since
        finding out would mean listing every other kind. What is refused stays
        refused, and is said once.
        """
        sections = {kind: self._object_configs.get(kind) for kind in NAMED_OBJECT_KINDS}
        found = object_names.duplicates(sections)
        if not found:
            return
        for duplicate in found:
            refused = self._refused_names.setdefault(duplicate.kind, {})
            if duplicate.name in refused:
                continue
            reason = object_names.message(duplicate)
            refused[duplicate.name] = reason
            if duplicate.alias_of is None:
                # A name is a duplicate only among the kinds listed already.
                section = sections[duplicate.kind]
                assert section is not None
                section.pop(duplicate.name, None)
            self.record_broken_object(duplicate.kind, duplicate.name, reason)
        # Built out of the declarations, and built again without what was just
        # refused the next time a lookup misses (see 'alias_declared_by').
        self._alias_index.clear()

    def _refuse_shared_parameter_disagreements(self) -> None:
        """Refuse the declarations that disagree about a parameter the package shares.

        Within one package every declaration of a parameter name says
        'shared: true', or none of them does, and the shared ones agree on
        everything but 'desc' (see 'partcad_utils.parameters', whose words these
        are, and which 'pc lint' reads too). Which of them is the mistake is not
        something PartCAD can tell, so every object declaring the name is
        refused: dropped from the declarations this package serves and recorded
        as broken with the reason, as '_refuse_duplicate_names' does with a name
        two kinds of object claim.

        Over what the package declares as it loads. A plugin-backed package
        lists its objects later, one kind at a time; its shared declarations
        are held to the first one of each name as they are bound instead (see
        'SharedParameters.bind').
        """
        sections = {kind: self._object_configs.get(kind) for kind in pc_parameters.PARAMETERIZED_SECTIONS}
        for problem in self.shared_parameters.load(sections):
            for declaration in problem.declarations:
                refused = self._refused_names.setdefault(declaration.kind, {})
                if declaration.object in refused:
                    continue
                refused[declaration.object] = problem.message
                configs = self._object_configs.get(declaration.kind)
                if configs is not None:
                    configs.pop(declaration.object, None)
                self.record_broken_object(declaration.kind, declaration.object, problem.message)
        self._alias_index.clear()

    def bind_shared_parameters(self, name: str, config) -> None:
        """Make the shared parameters 'config' declares the package's own (see 'SharedParameters.bind')."""
        self.shared_parameters.bind(name, config)

    def name_taken(self, kind: str, name: str, config_obj=None) -> typing.Optional[str]:
        """Why 'name' cannot be given to a new object of 'kind' here, or None if it can.

        The rule '_refuse_duplicate_names' holds a loaded package to, asked
        before a declaration is written rather than after it is read: a command
        that adds an object refuses a name another kind of object already has,
        instead of writing a declaration the next load refuses. 'config_obj' is
        the configuration to look in, which is the file about to be written when
        the caller has it open; the package's own otherwise.
        """
        claimed = self.claimed_by_another_kind(kind, name, config_obj)
        if claimed is None:
            return None
        other, alias_of = claimed
        return object_names.message(object_names.Duplicate(kind, name, None, other, alias_of))

    def claimed_by_another_kind(self, kind: str, name: str, config_obj=None) -> typing.Optional[tuple]:
        """'(kind, alias_of)' of the object of another kind than 'kind' that has 'name' here, or None."""
        if kind not in NAMED_OBJECT_KINDS:
            return None
        if config_obj is None:
            config_obj = self.config_obj
        for other in NAMED_OBJECT_KINDS:
            if other == kind:
                continue
            for claimed, alias_of in object_names.claimed_names(config_obj.get(object_names.SECTIONS[other])):
                if claimed == name:
                    return other, alias_of
        return None

    def replacing(self, kind: str, name: str, rendered: dict, written) -> tuple:
        """What replacing whatever has 'name' with the '<kind>' 'name' takes out of 'written'.

        '(taken_out, why)': '(kind, section)' of every declaration of 'name' of
        another kind than 'kind' -- all of them, so that the package is left with one object of
        the name however many claimed it -- and why it cannot be replaced, or
        None. 'rendered' is 'partcad.yaml' as loading reads it, which says what
        has the name; 'written' is the document an edit is made to, whose keys
        are what is taken out or written over. A declaration whose key only a
        template spells is not in 'written' under the name, and editing by the
        name would leave it there, so it is refused rather than left behind.
        """
        own = object_names.SECTIONS.get(kind) or OBJECT_KIND_SECTIONS.get(kind)
        taken_out = []
        # Across the kinds that share one namespace; a material, a provider and
        # the like keep their own, and replacing one touches nothing else.
        sections = object_names.SECTIONS.items() if kind in NAMED_OBJECT_KINDS else ([(kind, own)] if own else [])
        for other, section in sections:
            declared = rendered.get(section) if isinstance(rendered, dict) else None
            if not any(
                claimed == name and alias_of is None for claimed, alias_of in object_names.claimed_names(declared)
            ):
                continue
            if not _written_key(written, section, name):
                return taken_out, (
                    "'%s' declares %s named '%s' through a template or a YAML merge, which only an edit of "
                    "'partcad.yaml' can replace" % (self.name, object_names.describe(other), name)
                )
            if section != own:
                taken_out.append((other, section))
        return taken_out, None

    def config_on_disk(self, strict: bool = False) -> dict:
        """'partcad.yaml' as it is on disk: what was declared since the package was loaded is there and not in it.

        Rendered as loading the package renders it, so that a path a template
        spells is the path the package loads ('project_local.render_config').
        What the commands that add or import ask 'declared_conflict' of before
        they write anything, under the edit lock where they hold it.

        Where the file cannot be read that way, the package's own configuration
        -- unless 'strict', which raises ValueError instead. A check of what a
        write would replace is strict: the configuration loaded before is the
        one thing it must not be asked of, since the declaration in the way is
        the one written since, and the write that follows reads the file anew.
        """
        from jinja2 import TemplateError
        from ruamel.yaml.error import YAMLError

        from .project_local import render_config

        try:
            with open(self.config_path, encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            # No 'partcad.yaml' declares nothing: there is nothing a write
            # could replace. Only the file itself: a template it includes that
            # is not found is a file that cannot be read, below.
            return {} if strict else self.config_obj
        except OSError as e:
            return self._unreadable(e, strict)
        try:
            rendered = render_config(
                text,
                self.config_dir,
                getattr(self, "include_paths", None),
                getattr(self, "render_name", self.name),
            )
            return ruamel.yaml.YAML(typ="safe").load(rendered) or {}
        except (OSError, YAMLError, TemplateError) as e:
            return self._unreadable(e, strict)

    def _unreadable(self, error: Exception, strict: bool) -> dict:
        """What 'config_on_disk' answers for a 'partcad.yaml' it cannot read: see there."""
        if strict:
            raise ValueError(
                "'%s' cannot be read as loading the package reads it (%s), so what it declares cannot be "
                "checked and nothing is written into it" % (self.config_path, error)
            ) from error
        return self.config_obj

    def declared_conflict(self, kind: str, name: str, config_obj=None, written=None) -> typing.Optional[str]:
        """What declaring a new 'kind' called 'name' would replace here, said as a refusal; None if nothing.

        The question every command that adds an object asks before it writes:
        'pc add', 'pc import', the daemon's 'add.object' and 'import.object'.
        Each used to replace what was there without a word -- a part declared by
        hand, an assembly of the same name -- and now refuses unless it is told
        to replace it ('--replace', 'replace' in a request), which is what the
        message says. A name another declaration's 'aliases:' asks for cannot be
        replaced by replacing anything, and the message says that instead (see
        'name_taken'); neither can one whose key only a template spells, given
        'written', the document an edit would be made to (see 'replacing').

        'config_obj' is 'partcad.yaml' as loading renders it; by default the
        file as it is now ('config_on_disk'), with 'written' read beside it, so
        that what a client is first told -- replaceable or not -- is what
        replacing would find.
        """
        if config_obj is None:
            config_obj = self.config_on_disk()
            if written is None:
                written = self.written_on_disk()
        conflict = self._declared_conflict(kind, name, config_obj)
        if conflict is not None and written is not None and conflict.endswith(REPLACE_HINT):
            _, why = self.replacing(kind, name, config_obj, written)
            if why is not None:
                return why
        return conflict

    def conflict_on_disk(self, kind: str, name: str) -> typing.Optional[str]:
        """'declared_conflict' of 'partcad.yaml' as it is now, read strictly: refused where it cannot be read.

        The question an import asks before it copies anything: a file that
        renders but cannot be edited raises here, rather than in the write
        after the copy.
        """
        return self.declared_conflict(kind, name, self.config_on_disk(strict=True), self.written_on_disk(strict=True))

    def written_on_disk(self, strict: bool = False):
        """'partcad.yaml' as an edit reads it: its keys as written, templates unrendered.

        A file that is not there declares nothing. One that does not parse
        without rendering -- a '{% if %}' around a section -- cannot be edited
        by key at all: 'strict', as a write asks before it writes anything, it
        is refused; otherwise it reads as declaring no key an edit could
        replace.
        """
        try:
            with open(self.config_path, encoding="utf-8") as fp:
                return round_trip_yaml.editor(width=4096).load(fp) or {}
        except FileNotFoundError:
            return {}
        except (OSError, ruamel.yaml.YAMLError) as e:
            if strict:
                raise ValueError(
                    "'%s' cannot be read as an edit reads it, without rendering its templates (%s), so nothing "
                    "is written into it" % (self.config_path, e)
                )
            return {}

    def _declared_conflict(self, kind: str, name: str, config_obj) -> typing.Optional[str]:
        # An alias first, the same kind's included: what replacing takes out is
        # declarations, and an 'aliases:' asking for the name would be left
        # claiming it beside the new one, whatever else has it too. Across the
        # kinds that share one namespace only; a material, a provider and the
        # like keep their own, where only their own kind's aliases count.
        section = object_names.SECTIONS.get(kind) or OBJECT_KIND_SECTIONS.get(kind)
        owners = object_names.SECTIONS.items() if kind in NAMED_OBJECT_KINDS else ([(kind, section)] if section else [])
        for owner_kind, owner_section in owners:
            for claimed_name, alias_of in object_names.claimed_names(config_obj.get(owner_section)):
                if claimed_name == name and alias_of is not None:
                    return object_names.message(object_names.Duplicate(kind, name, None, owner_kind, alias_of))
        declared = config_obj.get(section) if section else None
        if isinstance(declared, dict) and name in declared:
            return "'%s' already declares the %s '%s': %s" % (self.name, kind, name, REPLACE_HINT)
        claimed = self.claimed_by_another_kind(kind, name, config_obj)
        if claimed is None:
            return None
        other, alias_of = claimed
        if alias_of is not None:
            return self.name_taken(kind, name, config_obj)
        return "'%s' already declares %s named '%s', and a name means one object of a package whatever its kind: %s" % (
            self.name,
            object_names.describe(other),
            name,
            REPLACE_HINT,
        )

    # Hooks for plugin-backed packages. Never reached for a local package,
    # whose '_object_configs' are all populated at construction.
    def _enumerate_object_configs(self, kind: str) -> dict:
        return {}

    def _fetch_object_config(self, kind: str, name: str):
        return None

    def resolves_instances(self, kind: str) -> bool:
        """Whether this package resolves the parametrized instances of 'kind' itself.

        Every package derives an instance ('<base>;<param>=<value>,...') from
        its base declaration, with the parameters' defaults set to the values
        the name gives - unless it says otherwise. A package served by a
        repository plugin can (see 'ProjectExternalRepository'), because what
        it serves may differ by more than the parameter values: another file,
        in another format.
        """
        return False

    def _fetch_object_instance_config(self, kind: str, name: str):
        """The declaration of the instance 'name', for a package that 'resolves_instances(kind)', or None."""
        return None

    def searches(self, kind: str) -> bool:
        """Whether this package answers a search for 'kind' itself, rather than being matched locally."""
        return False

    def searches_tree(self, kind: str) -> bool:
        """Whether this package's own search for 'kind' answers for every package below it too.

        A local package matches its own declarations only. A repository plugin
        that searches a whole catalogue in one request says so (see
        'ProjectExternalRepository.searches_tree'), and a recursive search then
        asks it once rather than once per package of its tree.
        """
        return False

    def load_metadata(self):
        """Have everything this package says about itself - its 'desc' - in hand.

        A local package read it with its 'partcad.yaml'; a plugin-backed one
        asks its repository (see 'ProjectExternalRepository').
        """

    def search(self, kind: str, text: str, limit: typing.Optional[int] = None) -> list:
        """The objects of 'kind' this package finds for 'text', when it 'searches()' that kind."""
        return []

    def dependencies(self) -> dict:
        """The declared child-package dependencies of this package.

        Routed through an accessor so that a plugin-backed package can source
        its children from the repository (see ProjectExternalRepository) instead
        of from a 'dependencies' section on disk.
        """
        deps = self.config_obj.get("dependencies")
        return deps if deps else {}

    async def ensure_enumerated_async(self):
        """Warm any lazily-enumerated data from within an async context.

        A no-op for a local package (enumerated at construction). A plugin-backed
        package overrides this to await its repository, so the synchronous
        consumers downstream only ever hit the cache. Called from the import
        traversal (see Context._import_all_recursive).
        """
        return None

    async def prefetch_object_configs_async(self, kinds) -> None:
        """Warm the enumerations of 'kinds' from within an async context.

        A no-op for a local package, whose objects are known at construction. A
        plugin-backed package overrides this to fetch several kinds at once and
        concurrently, so that a caller which then reads them one after another
        through the synchronous accessors pays one round trip's latency rather
        than one per kind (see Context.get_all_packages).
        """
        return None

    def object_count(self, kind: str) -> int:
        """Number of declared objects of a kind, without instantiating them."""
        return len(self.object_configs(kind))

    def object_count_known(self, kind: str) -> int:
        """Number of declared objects of a kind, without enumerating either.

        "Known", rather than "declared": for a local package the two are the
        same, because its 'partcad.yaml' was parsed when it loaded, and for a
        plugin-backed one this is whatever has been asked for so far. The
        difference is a round trip to the repository, and the caller is a report
        of what is loaded ('pc info') - which must not go to the network to make
        its own numbers larger.
        """
        configs = self._object_configs.get(kind)
        return len(configs) if configs else 0

    def known_object_configs(self, kind: str) -> list:
        """The '(name, config)' of every object of a kind known so far, without enumerating either.

        Known in the sense of 'object_count_known': what the package declared,
        for a local package, and what has been asked of it so far, for a
        plugin-backed one - together with the objects created so far, which for
        the latter include the ones fetched one by one and never listed. A
        created object reports its own configuration, which is the declaration
        it was made from and what making it recorded (an alias's
        'source_resolved').
        """
        configs = dict(self._object_configs.get(kind) or {})
        try:
            objects = list(self.objects(kind).items())
        except ValueError:
            objects = []
        for name, obj in objects:
            config = getattr(obj, "config", None)
            if config is not None:
                configs[name] = config
        return list(configs.items())

    def known_declarations(self, kind: str) -> list:
        """The '(name, declaration)' of every object of a kind this package is known to declare, as written.

        'known_object_configs' without the objects made so far: a made object
        reports the configuration it was made from, and for an 'enrich' that is
        the configuration of what it enriches - its type, and whatever else
        that says about itself, an 'abstract: true' included. What the package
        wrote is what is asked here (see 'procurement.loaded_manufacturer_names').
        Nothing is enumerated or fetched to answer.
        """
        return list((self._object_configs.get(kind) or {}).items())

    def known_object_count(self, kind: str) -> int:
        """A number that changes whenever 'known_object_configs(kind)' gains an entry, and is cheap to ask."""
        try:
            created = len(self.objects(kind))
        except ValueError:
            created = 0
        return self.object_count_known(kind) + created

    # Backward-compatible views onto the object-access layer. These keep the
    # historical 'self.<kind>_configs' attribute name working (now sourced
    # through the accessor, so plugin packages enumerate lazily here too).
    @property
    def material_configs(self) -> dict:
        return self.object_configs("material")

    @property
    def interface_configs(self) -> dict:
        return self.object_configs("interface")

    @property
    def sketch_configs(self) -> dict:
        return self.object_configs("sketch")

    @property
    def part_configs(self) -> dict:
        return self.object_configs("part")

    @property
    def assembly_configs(self) -> dict:
        return self.object_configs("assembly")

    @property
    def scene_configs(self) -> dict:
        return self.object_configs("scene")

    @property
    def provider_configs(self) -> dict:
        return self.object_configs("provider")

    @property
    def repository_configs(self) -> dict:
        return self.object_configs("repository")

    @property
    def software_configs(self) -> dict:
        return self.object_configs("software")

    # TODO(clairbee): Implement get_cover()
    # def get_cover(self):
    #     if not "cover" in self.config_obj or self.config_obj["cover"] is None:
    #         return None
    #     if isinstance(self.config_obj["cover"], str):
    #         return os.path.join(self.config_dir, self.config_obj["cover"])
    #     elif "package" in self.config_obj["cover"]:
    #         return self.ctx.get_project(
    #             self.path + "/" + self.config_obj["cover"]["package"]
    #         ).get_cover()

    def info(self) -> dict:
        """Return package-level information (name, description, URLs).

        Mirrors the object factories' ``info()`` so that ``pc info`` can render
        a package the same way it renders parts, sketches and assemblies. It
        intentionally does not enumerate the package's objects.
        """
        info = {"Path": self.name}
        if self.skipped:
            # Stated here as well as in the log line at load: by the time
            # somebody asks a package what it is, the line explaining why it is
            # empty has long scrolled past.
            info["Skipped"] = "excluded by 'unless' (%s)" % self.skipped_by
        if "url" in self.config_obj and self.config_obj["url"] is not None:
            info["Url"] = self.config_obj["url"]
        if "importUrl" in self.config_obj and self.config_obj["importUrl"] is not None:
            info["ImportUrl"] = self.config_obj["importUrl"]
        if self.desc:
            info["Desc"] = self.desc
        return info

    def matches(self, keyword: str) -> bool:
        if not keyword:
            return False
        keyword = keyword.lower()

        if keyword in str(self.config_obj).lower() or keyword in self.name.lower():
            return True
        return False

    def relocate(self, pattern: str) -> str:
        """Rewrites a reference this package authored to where what it names is loaded.

        Against the name the package declares for itself (see
        '_relocate_declared'), and then -- for a package loaded at a revision,
        or inside one -- into that revision: '//pkg@<sha>' and every package
        under it read '//pkg:widget' as '//pkg@<sha>:widget', because the
        revision was written against itself (see 'package_versions.rebase').
        """
        return package_versions.rebase(self.name, self._relocate_declared(pattern))

    def _relocate_declared(self, pattern: str) -> str:
        """Rewrites a reference this package authored against its own name.

        A package declares its identity ('name' in its configuration) but may
        be loaded at a different location, e.g. when it is vendored into
        another package tree. References it makes to itself are written using
        the identity, because that is what resolves while the package is being
        developed standalone. Point them back at wherever this instance
        actually lives, so that a vendored copy uses itself instead of pulling
        a second instance in from the package it was copied from.

        The rewrite is per-instance state: two copies of the same package
        loaded at two locations relocate independently and never interact.
        """
        declared_name = self.declared_name
        if not declared_name or declared_name == self.name:
            # The common case: loaded exactly where it says it belongs.
            return pattern

        if (
            pattern == declared_name
            or pattern.startswith(declared_name + "/")
            or pattern.startswith(declared_name + ":")
        ):
            relocated = self.name + pattern[len(declared_name) :]
            pc_logging.debug("%s: relocated the reference '%s' to '%s'" % (self.name, pattern, relocated))
            return relocated

        return pattern

    def resolve(self, pattern: str):
        """Resolves a reference authored by this package into (package, item)."""
        return resolve_resource_path(self.name, self.relocate(pattern))

    def normalize(self, pattern: str) -> str:
        """Resolves a reference authored by this package into 'package:item'."""
        return normalize_resource_path(self.name, self.relocate(pattern))

    def get_child_project_names(self, absolute: bool = True):
        if self.broken:
            pc_logging.info("Ignoring the broken package: %s" % self.name)
            return

        # Skipping a package skips what it brings in, subfolders and declared
        # dependencies alike. It already said so once, when it was loaded.
        if self.skipped:
            return []

        children = list()
        if os.path.isdir(self.config_dir):
            # Sorted, because this list reaches a generated README: 'os.scandir'
            # yields whatever order the filesystem stores, so without this the
            # sub-package section of 'feature_monorepo/README.md' came out in a
            # different order on a different machine and the rendered-examples
            # check failed on a tree nobody had touched.
            sub_folders = sorted(f.name for f in os.scandir(self.config_dir) if f.is_dir())
            for subdir in list(sub_folders):
                if pcignore.is_subpackage(os.path.join(self.config_dir, subdir)):
                    children.append(self.name + "/" + subdir if absolute else subdir)

        dependencies = self.dependencies()
        if dependencies:
            if not self.config_obj.get("isRoot", False):
                dependencies = [
                    x for x in dependencies if "onlyInRoot" not in dependencies[x] or not dependencies[x]["onlyInRoot"]
                ]
            if absolute:
                children.extend([self.name + "/" + project_name for project_name in dependencies])
            else:
                children.extend(list(dependencies))
        return children

    def init_mates(self):
        def report(message: str) -> None:
            # Logged as it always was, and kept: a mating this package declares
            # and cannot have keeps it from qualifying ('_run_test_async').
            self.mate_problems.append(message)
            pc_logging.error(message)

        mates = self.config_obj.get("mates", {})
        for source_interface_name, mate_config in mates.items():
            if ":" not in source_interface_name:
                source_interface_name = self.name + ":" + source_interface_name
            source_package_name, short_source_interface_name = self.resolve(source_interface_name)

            # Short-circuit the case when the source package is the current one
            # to avoid recursive package loading
            if source_package_name == self.name:
                source_package = self
            else:
                source_package = self.ctx.get_project(source_package_name)

            # A package that is not found fails here, as it always has.
            source_interface = typing.cast(Project, source_package).get_interface(short_source_interface_name)
            if source_interface is None:
                raise Exception("Failed to find the source interface to mate: %s" % source_interface_name)
            source_interface.add_mates(self, mate_config, report=report)

    def get_interface_config(self, interface_name):
        return self.object_config("interface", interface_name)

    def init_materials(self):
        """Build every CMF declaration of this package: its colours, materials and finishes.

        All but the enriches, which are built when they are first asked for
        ('get_cmf'): an enrich is made from a declaration that may be in another
        package, and reading a package must not load its neighbours - nor its
        own declarations through the context, which has not registered it yet.
        """
        for kind in cmf.KINDS:
            for name in self.object_names(kind):
                config = self.object_config(kind, name)
                if cmf.is_enrich(config):
                    continue
                # Per object, exactly as 'init_objects' does it and for the same
                # reason: an unreadable declaration costs the user that one
                # declaration rather than every one declared after it.
                try:
                    self.init_cmf_by_config(kind, config, name)
                except Exception as e:
                    self.record_broken_object(kind, name, e)

    def init_cmf_by_config(self, kind: str, config, name: str, parameter_values=None):
        """Build one CMF declaration - or an instance of a parametric one - and put it in this package."""
        if kind == "material":
            return self.init_material_by_config(config, name, parameter_values=parameter_values)
        declaration = self._make_cmf(kind, config, name, parameter_values)
        self.register_object(kind, declaration.name, declaration)
        return declaration

    def init_material_by_config(
        self, config, material_name=None, source_project: Optional[Project] = None, parameter_values=None
    ):
        """Build one material and put it in this package.

        Built here rather than through 'init_object_by_config' because that
        dispatches on a 'type' to a factory, and a material has neither: it is
        declared data, like an interface. Normalization still happens - it is
        what expands the short form - and it happens before the name is read
        back out, because in the short form the declaration is a string and has
        no name in it yet.
        """
        if source_project is None:
            source_project = self
        if material_name is None:
            material_name = config["name"]
        found = self._make_cmf("material", config, material_name, parameter_values, project_name=source_project.name)
        self.register_object("material", found.name, found)
        return found

    def _make_cmf(self, kind: str, config, name: str, parameter_values=None, project_name=None):
        """One CMF declaration - or an instance of a parametric one - made, and not put anywhere yet.

        Its parameters set and its fields rendered with them, and, for an
        enrich, the fields of the instance it is made from taken (see
        'cmf.enriched'). A material's numbers are then held to their ranges
        (see 'material.number_problems'), whether written or computed: an
        instance whose density came out negative is refused here, naming it,
        rather than weighing a part at it.
        """
        object_name = "%s:%s" % (self.name, name)
        # With the caller's configuration: a daemon builds each context from
        # its caller's, and the parameter overrides are there.
        if kind == "material":
            config = material_config.MaterialConfiguration.normalize(
                name, copy.deepcopy(config), object_name, self.ctx.user_config
            )
        else:
            config = Configuration.normalize(
                name, copy.deepcopy(cmf.normalize(kind, config)), object_name, self.ctx.user_config
            )
        # A parametric declaration named without values is its defaults: its
        # fields rendered with them, as a reference that gives some renders the
        # rest ('//builtin/color:rgba' is drawn in its default colour).
        if parameter_values or config.get("parameters"):
            config = cmf.with_parameters(config, parameter_values or {}, object_name)
        instance_name = cmf.instance_key(name, parameter_values)
        config_dir = self.config_dir
        source = None
        if cmf.is_enrich(config):
            source = self._enrich_source(kind, config)
            config, display_inherited = cmf.enriched(kind, config, source)
            if display_inherited and getattr(source, "config_dir", None):
                # An image the source is drawn with is a file of its package.
                config_dir = source.config_dir
        if kind == "material":
            config = material.read_numbers(config)
        made = {"color": cmf.Color, "finish": cmf.Finish, "material": material.Material}[kind]
        declaration = made(
            instance_name,
            project_name or self.name,
            config,
            base_name=name,
            parameter_values=parameter_values,
            config_dir=config_dir,
        )
        if source is not None:
            declaration.enriches = source.reference()
        if kind == "material":
            problems = material.number_problems(config)
            if problems:
                raise ValueError(
                    "The material '%s' cannot be used: %s" % (declaration.reference(), "; ".join(problems))
                )
        return declaration

    def _enrich_source(self, kind: str, config: dict):
        """The declaration an enrich of this package is made from: its 'source' with its 'with', aliases followed.

        Both as rendered with the enrich's own parameters, which is what lets
        an enrich state parameters of its own and pass on what they come to.
        """
        source = config.get("source")
        if not isinstance(source, str) or not source.strip():
            raise ValueError("is an enrich with no 'source'")
        values = config.get("with") or {}
        if not isinstance(values, dict):
            raise ValueError("is an enrich whose 'with' is %r, not a mapping of parameter values" % (values,))
        reference = cmf.enrich_source_reference(source.strip(), values, self.name)
        found = cmf.lookup(self.ctx, kind, reference, self.name, quiet=True)
        if found is None:
            package_name, name = reference.split(":", 1)
            project = self if package_name == self.name else self.ctx.get_project(package_name)
            failure = project.cmf_failure(kind, name) if project is not None else None
            if failure is not None:
                # Declared, and refused for the values it was asked for: said
                # as the instance said it, which names the value and the bound.
                raise ValueError("is an enrich of '%s', which cannot be made: %s" % (reference, failure))
            why = cmf.why_unresolved(self.ctx, kind, reference, self.name)
            raise ValueError("is an enrich of '%s', and %s" % (reference, why or "it resolves to nothing"))
        return found

    def cmf_failure(self, kind: str, name: str) -> typing.Optional[str]:
        """Why the instance of 'kind' a reference names as 'name' could not be made, or None if nothing said so.

        A name among a declaration's 'aliases:' is that declaration (see
        'get_cmf'), whose failure is kept under its own name.
        """
        base, values = parse_parameterized_name(name)
        failure = self.cmf_failures.get((kind, cmf.instance_key(base, values)))
        if failure is None and self.object_config(kind, base) is None:
            owner = self._cmf_alias_owner(kind, base)
            if owner is not None:
                failure = self.cmf_failures.get((kind, cmf.instance_key(owner, values)))
        return failure

    def get_cmf(self, kind: str, name: str, quiet: bool = False):
        """The colour, material or finish of this package called 'name', or None.

        'name' may give parameter values ('rgba;color=C91A09FF'), which makes an
        instance of a parametric declaration, kept under that name like every
        parametrized object. A name the package declares as one of a
        declaration's 'aliases' is that declaration.
        """
        base, values = parse_parameterized_name(name)
        instance_name = cmf.instance_key(base, values)
        objects = self.objects(kind)
        with self.lock:
            existing = objects.get(instance_name)
        if existing is not None:
            return existing

        config = self.object_config(kind, base)
        if cmf.is_enrich(config):
            return self._get_enrich(kind, config, base, values, instance_name, quiet)
        if config is None:
            # One of a declaration's 'aliases:', which is that declaration:
            # asked for outside this name's lock, which nothing here needs. The
            # owner may be an enrich made from this very name, and making it
            # asks for the name again on this thread, which would wait on its
            # own lock rather than reach the enrich's loop check.
            owner = self._cmf_alias_owner(kind, base)
            if owner is not None:
                # Asked for by reference, which spells a reserved character escaped.
                return self.get_cmf(
                    kind, cmf.instance_key(owner, values) if values else escape_name(owner), quiet=quiet
                )

        with Project.MaterialLock(self, instance_name, kind):
            if objects.get(instance_name) is not None:
                return objects[instance_name]
            if config is None:
                if not quiet:
                    pc_logging.error("The %s '%s' is not found in '%s'" % (kind, base, self.name))
                return None
            try:
                return self.init_cmf_by_config(kind, config, base, parameter_values=values or None)
            except Exception as e:
                self._cmf_failed(kind, instance_name, e, quiet)
                return None

    def _get_enrich(self, kind: str, config: dict, base: str, values: dict, instance_name: str, quiet: bool):
        """The instance of an enrich, made on first asking (see 'get_cmf').

        Made outside the declaration's lock, unlike every other: making it asks
        for the declaration it is made from, which may be another enrich, in
        this package or another, and a chain of them that leads back to where it
        started would wait on a lock its own thread holds - or, asked from two
        threads at once, on each other's. Unlocked, the thread itself notices:
        it keeps the enriches it is making ('_ENRICHING'), and one asked for
        again before it is made is a loop, refused naming every link of it.
        Two threads making the same enrich at once make it twice, and the
        first one registered is the one both get.
        """
        key = (self.name, kind, instance_name)
        making = _enriches_being_made()
        if key in making:
            chain = making[making.index(key) :] + [key]
            raise cmf.EnrichCycleError(kind, ["%s:%s" % (package, name) for package, _kind, name in chain])
        making.append(key)
        try:
            try:
                declaration = self._make_cmf(kind, config, base, values or None)
            finally:
                making.pop()
        except cmf.EnrichCycleError as e:
            if making:
                # Inside another enrich's making: the one the loop started from
                # says so, once, with the whole of it.
                raise
            self._cmf_failed(kind, instance_name, e, quiet, prefixed=False)
            return None
        except Exception as e:
            self._cmf_failed(kind, instance_name, e, quiet)
            return None
        with Project.MaterialLock(self, instance_name, kind):
            existing = self.objects(kind).get(instance_name)
            if existing is not None:
                return existing
            self.register_object(kind, instance_name, declaration)
            self.cmf_failures.pop((kind, instance_name), None)
            return declaration

    def _cmf_failed(self, kind: str, instance_name: str, error: Exception, quiet: bool, prefixed: bool = True) -> None:
        self.cmf_failures[(kind, instance_name)] = str(error)
        if not quiet:
            if prefixed:
                pc_logging.error("%s: %s '%s': %s" % (self.name, kind, instance_name, error))
            else:
                pc_logging.error(str(error))

    def declares_cmf(self, kind: str, name: str) -> bool:
        """Whether this package has a colour, material or finish of 'kind' that 'name' names, building nothing.

        'name' as a reference spells it -- escaped, and with any parameter
        values, which are cut off before looking -- and a name a declaration
        lists among its 'aliases' is that declaration's, as 'get_cmf' has it.
        What 'pc info' asks of a name no object of the package has: the
        declaration is read and not made, so a declaration that cannot be made
        is still found, and says why when it is asked for.
        """
        base, _ = parse_parameterized_name(name)
        return self.object_config(kind, base) is not None or self._cmf_alias_owner(kind, base) is not None

    def _cmf_alias_owner(self, kind: str, name: str):
        """The declaration of 'kind' that lists 'name' among its 'aliases', or None."""
        for candidate in self.object_names(kind):
            config = self.object_config(kind, candidate)
            aliases = config.get("aliases") if isinstance(config, dict) else None
            if isinstance(aliases, str):
                aliases = [aliases]
            if isinstance(aliases, list) and name in [str(alias) for alias in aliases]:
                return candidate
        return None

    def get_color(self, name: str, quiet: bool = False):
        return self.get_cmf("color", name, quiet=quiet)

    def get_finish(self, name: str, quiet: bool = False):
        return self.get_cmf("finish", name, quiet=quiet)

    def get_material(self, material_name, quiet=False) -> Optional[material.Material]:
        """The material of this package called 'material_name', or None.

        A material is one of the three kinds of CMF declaration, and is found
        the way every one of them is ('get_cmf'): by name, as an instance of a
        parametric one ('abs;butadiene=0.2'), under one of its 'aliases', and as
        an enrich made on first asking.
        """
        return self.get_cmf("material", material_name, quiet=quiet)

    def get_material_config(self, material_name):
        return self.object_config("material", material_name)

    def init_interfaces(self):
        for interface_name in self.object_names("interface"):
            # Per interface, exactly as 'init_objects' does it and for the same
            # reason: a declaration PartCAD cannot read costs the user that one
            # interface rather than every object declared after it.
            try:
                self.init_interface_by_config(self.normalized_interface_config(interface_name))
            except Exception as e:
                self.record_broken_object("interface", interface_name, e)

    def normalized_interface_config(self, interface_name: str, deep_copy: bool = False):
        """The declaration of one interface, with its parameter section expanded.

        Normalized in place, on the configuration the package holds, so that the
        interface itself and every parametrized instance derived from it read
        one expanded declaration rather than each expanding its own copy.
        'deep_copy' hands back a copy of it instead, for a parametrized instance
        - which fills values in, and would otherwise be filling them into the
        template every other instance derives from.

        The normalizing is under the package lock rather than the interface's
        own, because the interface locks that guard the objects are keyed by the
        *instance* name: two threads resolving 'm-thru;size=3' and
        'm-thru;size=4' hold two different locks and would be rewriting the one
        declaration they both derive from at the same time. Fetching the
        declaration stays outside it: for a plugin-backed package that is a
        request to the plugin, and this lock is not one to hold across I/O.
        """
        config = self.get_interface_config(interface_name)
        with self.lock:
            config = interface_config.InterfaceConfiguration.normalize(
                interface_name, config, f"{self.name}:{interface_name}", self.ctx.user_config
            )
            self.bind_shared_parameters(interface_name, config)
            return copy.deepcopy(config) if deep_copy else config

    def init_interface_by_config(self, config, source_project: Optional[Project] = None):
        if source_project is None:
            source_project = self

        interface_name: str = config["name"]
        self.register_object("interface", interface_name, interface.Interface(interface_name, source_project, config))

    def get_interface(self, interface_name, func_params=None, referrer=None) -> typing.Optional[interface.Interface]:
        """The interface of this package called 'interface_name', or None.

        'referrer' is the package the name was written in, for a reference one
        of its objects makes: a private interface is refused to any other (see
        'partcad.privacy'). None for a command, which is never refused for it.

        The name may carry parameter values - 'm-thru;size=4,depth=3' - exactly
        as a part's or a sketch's does ('pc info -i m-thru -p size=4' asks for
        'm-thru;size=4'), and 'func_params' adds to whatever the name already
        says. Each distinct set of values is a distinct interface object,
        registered under the canonical spelling of its name, so that two
        references asking for the same values get the one interface and mate
        with each other.

        Built here rather than through 'get_object' for the reason
        'get_material' gives: there is no factory to dispatch on a 'type'. What
        an interface does share with a shape is the parametrization, and that
        part is shared code - 'parse_parameterized_name',
        'format_parameterized_name' and 'apply_parameter_values' - rather than
        a second implementation of it.
        """
        return self.visible_to(
            "interface", self._interface_object(interface_name, func_params), referrer, interface_name
        )

    def _interface_object(self, interface_name, func_params=None) -> typing.Optional[interface.Interface]:
        """'get_interface', short of whether the one asking may see it."""
        base_name, params = parse_parameterized_name(interface_name)
        if func_params:
            params = {**params, **func_params}
        if params:
            # Spelled the one way, before anything is looked up under it: an
            # interface's name is what a mating is registered under, so
            # 'm-thru;size=4' and 'm-thru;size=4.0' being two objects would be
            # two halves of a connection that never find each other.
            # Read before normalization, and so possibly still in a short form:
            # an interface declared as a bare string is an alias, and an alias
            # has no parameters of its own to canonicalize against.
            declaration = self.get_interface_config(base_name)
            declared = (
                interface_config.construction_parameters(declaration.get(interface_config.PARAMETERS))
                if isinstance(declaration, dict)
                else {}
            )
            params = pc_config.canonical_parameter_values(declared, params, f"{self.name}:{base_name}")
        result_name = format_parameterized_name(base_name, params)

        # Released before the interface's own lock is taken, for the reason
        # 'get_object' gives: 'init_interface_by_config' registers, and
        # 'register_object' takes this lock.
        with self.lock:
            existing = self.interfaces.get(result_name)
        if existing is not None:
            return existing

        with Project.InterfaceLock(self, result_name):
            # The same second look 'get_object' takes, for the same reason: the
            # interface may have been created while this thread waited for the
            # lock, and creating another would collide with it.
            if self.interfaces.get(result_name) is not None:
                return self.interfaces[result_name]

            if base_name not in self.interface_configs:
                # We don't know anything about such a interface
                pc_logging.error(
                    "Interface '%s' not found in '%s'",
                    base_name,
                    self.name,
                )
                return None
            # This is not yet created (invalidated?)
            if not params:
                try:
                    self.init_interface_by_config(self.normalized_interface_config(base_name))
                except Exception as e:
                    self.record_broken_object("interface", base_name, e)
                    return None
                return self.interfaces.get(result_name)

            # A parametrized instance: the declaration is a template that every
            # instance derives from, so it is copied rather than filled in -
            # writing the values into it would make the next reference, and the
            # unparametrized interface itself, inherit them.
            try:
                config = self.normalized_interface_config(base_name, deep_copy=True)
                full_object_name = f"{self.name}:{result_name}"
                config = interface_config.InterfaceConfiguration.normalize(
                    result_name, config, full_object_name, self.ctx.user_config
                )
            except pc_config.ParameterValueError as e:
                self.record_broken_object("interface", result_name, e)
                return None
            config["orig_name"] = base_name
            # The construction half of 'parameters:' - the values the interface
            # is built from. The other half of that section is the freedom of
            # movement a connection keeps, which a reference does not set; see
            # 'partcad.interface_config'.
            declared = config.get(interface_config.PARAMETERS) or {}
            construction = interface_config.construction_parameters(declared)
            if not construction:
                pc_logging.error(
                    "Attempt to parametrize the interface '%s' of '%s', which declares no parameters to set",
                    base_name,
                    self.name,
                )
                return None
            try:
                pc_config.apply_parameter_values(construction, params, result_name, package_name=self.name)
            except Exception as e:
                self.record_broken_object("interface", result_name, e)
                return None
            declared.update(construction)

            try:
                self.init_interface_by_config(config)
            except Exception as e:
                self.record_broken_object("interface", result_name, e)
                return None
            return self.interfaces.get(result_name)

    def get_sketch_config(self, sketch_name):
        return self.object_config("sketch", sketch_name)

    def set_sketch_config(self, sketch_name, sketch_config):
        """Write 'sketch_config' as the sketch's declaration: see 'replace_object_declaration'."""
        self.replace_object_declaration("sketch", sketch_name, sketch_config)

    def get_part_config(self, part_name):
        return self.object_config("part", part_name)

    def get_assembly_config(self, assembly_name):
        return self.object_config("assembly", assembly_name)

    def get_scene_config(self, scene_name):
        return self.object_config("scene", scene_name)

    def get_provider_config(self, provider_name):
        return self.object_config("provider", provider_name)

    def get_repository_config(self, repository_name):
        return self.object_config("repository", repository_name)

    def get_software_config(self, software_name):
        return self.object_config("software", software_name)

    def get_part_type_config(self, part_type_name):
        return self.object_config("partType", part_type_name)

    def get_sketch_type_config(self, sketch_type_name):
        return self.object_config("sketchType", sketch_type_name)

    def get_object_config(self, object_name, configs: dict[str, dict[str, typing.Any]]):
        if object_name not in configs:
            return None
        return configs[object_name]

    def init_providers(self):
        return self.init_objects(
            "provider",
            self.provider_configs,
            plugin_config.PluginConfiguration,
            None,
            self.get_provider_config,
        )

    def init_repositories(self):
        return self.init_objects(
            "repository",
            self.repository_configs,
            plugin_config.PluginConfiguration,
            None,
            self.get_repository_config,
        )

    def init_software(self):
        return self.init_objects(
            "software",
            self.software_configs,
            software_config.SoftwareConfiguration,
            None,
            self.get_software_config,
        )

    def record_broken_object(self, kind: str, name: str, reason) -> None:
        """Remember that an object was declared but could not be created.

        Reported once, here, rather than by each caller: the same failure is
        reachable both while enumerating a package and while resolving a single
        object by name, and it should read the same either way.

        A 'NeedsUpdateException' is re-raised rather than recorded: it says the
        *package* requires a newer PartCAD, which is not a per-object condition
        and which the caller turns into its own "update PartCAD" prompt. Filing
        it against one object would swallow that prompt.

        A type PartCAD itself retired ('factory.RetiredTypeException') is
        reported at WARNING instead of ERROR. The object is still recorded as
        broken and still skipped, but nothing the user of that package can do
        would make it work - PartCAD dropped the feature - so it must not fail
        the command. The public index, a separate repository, still declares the
        generative-AI part types retired in 0.7.153. Every other reason stays an
        error: an unknown type is a mistake somebody can fix.
        """
        if isinstance(reason, NeedsUpdateException):
            raise reason

        retired = isinstance(reason, factory.RetiredTypeException)

        reason = str(reason) or type(reason).__name__
        # One line, and short: some of these configurations embed multi-page
        # descriptions, and logging the whole thing buries every other message.
        reason = " ".join(reason.split())
        if len(reason) > 200:
            reason = reason[:197] + "..."

        self.broken_objects.setdefault(kind, {})[name] = reason
        if retired:
            self.retired_objects.setdefault(kind, set()).add(name)
            pc_logging.warning("Skipping the %s '%s:%s': %s" % (kind, self.name, name, reason))
        else:
            pc_logging.error("Failed to create the %s '%s:%s': %s" % (kind, self.name, name, reason))

    def get_broken_object_reason(self, kind: str, name: str):
        """Why an object could not be created, or None if it was not one of them."""
        return self.broken_objects.get(kind, {}).get(name)

    def is_retired_object(self, kind: str, name: str) -> bool:
        """Whether that object is absent because PartCAD retired its type.

        The one reason for an object to be missing that is nobody's to fix, and
        therefore the one a command walking the package has to pass over rather
        than fail on.
        """
        return name in self.retired_objects.get(kind, set())

    def objects(self, kind: str) -> dict:
        """The objects of one kind created so far, as {name: object}.

        The counterpart of 'object_configs()', which answers the same question
        about what the package *declares*. Only the kinds that are instantiated
        at all: a 'partType' is a way of constructing parts, not an object.

        "So far", and deliberately not "all of them": this is the dictionary
        itself, and reading it creates nothing. That is what a caller putting an
        object *into* the package needs ('register_object' below, which holds
        the package lock while it does), and what a caller asking for one object
        by name needs ('get_object', which creates that one if it is absent).
        The public 'parts'/'sketches'/'assemblies'/'scenes' are the other
        question - every object of that kind, created if need be - and they fill
        this first.
        """
        name = OBJECT_KIND_SECTIONS.get(kind, "")
        objects = getattr(self, "_" + name, None) if kind in LAZY_OBJECT_KINDS else getattr(self, name, None)
        if objects is None:
            raise ValueError("'%s' is not a kind of object a package instantiates" % kind)
        return objects

    def alias_declared_by(self, kind: str, name: str) -> typing.Optional[str]:
        """The object whose 'aliases:' claims 'name', if any object does.

        An alias declared that way has no declaration of its own: it comes into
        being because the object that names it was created (see
        'init_object_by_config'). While a package created every object of a
        kind as it loaded, looking one up needed to know nothing about that;
        now that a name is created when it is asked for, the lookup has to know
        which declaration to create in order to get this one.

        Indexed once per kind, on the first lookup that misses. The index is
        built out of the declarations and creates nothing, so the miss that
        builds it - including a name nothing declares at all - costs a pass
        over a dictionary rather than a package full of factories.
        """
        return self._aliases_declared(kind).get(name)

    def _aliases_declared(self, kind: str) -> dict:
        """Every implicitly declared alias of a kind, mapped to what declares it."""
        index = self._alias_index.get(kind)
        if index is None:
            index = {}
            # Listed first: listing a kind a plugin serves is what refuses its
            # names, and the refusals read before it would miss those.
            configs = self.object_configs(kind)
            refused = self._refused_names.get(kind, {})
            for owner, config in configs.items():
                if not isinstance(config, dict):
                    continue
                for alias in config.get("aliases") or []:
                    if not isinstance(alias, str):
                        continue
                    if ";" in owner:
                        # The parameters of a parametrized declaration travel
                        # to the aliases it asks for, exactly as they do where
                        # those aliases are created.
                        alias += owner[owner.index(";") :]
                    if alias in refused:
                        # Another kind of object has the name; see
                        # '_refuse_duplicate_names'.
                        continue
                    index.setdefault(alias, owner)
            self._alias_index[kind] = index
        return index

    def object_lock(self, kind: str, name: str):
        """The lock that guards creating one object of a kind, or None."""
        lock_class = self.OBJECT_KIND_LOCKS.get(kind)
        return lock_class(self, name) if lock_class is not None else contextlib.nullcontext()

    def _lazy_objects(self, kind: str) -> None:
        """Create every declared object of 'kind', once, on first demand.

        The four lazy kinds only; everything else was created when the package
        loaded. See 'LAZY_OBJECT_KINDS' for why, and the lock in '__init__' for
        how the re-entrancy and the races are kept apart.
        """
        if kind in self._instantiated_kinds:
            return
        with self._instantiate_lock:
            # Asked again under the lock: the thread that was waiting for it was
            # waiting for exactly this to be done.
            if kind in self._instantiated_kinds or kind in self._instantiating_kinds:
                return
            self._instantiating_kinds.add(kind)
            try:
                self._instantiate_kind(kind)
                self._instantiated_kinds.add(kind)
            finally:
                self._instantiating_kinds.discard(kind)

    # What each lazy kind is created from: the configuration class that
    # normalizes a declaration, and the factory that makes the aliases it asks
    # for. The same four arguments 'get_object' is handed for one object.
    _CREATE_BY_KIND: typing.ClassVar[dict] = {}

    # What normalizes a declaration of each kind - the classes above, plus the
    # kinds that are still created as the package loads. Every kind in here is
    # normalized by the accessor that reads it ('_normalized'), so nothing
    # downstream has to normalize it again.
    OBJECT_KIND_CONFIG_CLASSES: typing.ClassVar[dict] = {}

    def _instantiate_kind(self, kind: str) -> None:
        """Create every declared object of one lazy kind.

        What it declares comes from 'object_names()', which is also where a
        plugin-backed package's round trip to the repository lives - so that
        package needs nothing of its own here.

        Each object is created under its own lock, which is the lock a lookup
        by name takes ('get_object'), and skipped if it is already there. That
        is what makes the two safe to run at once: without it, a thread
        arriving here while another is part-way through 'get_part("cube")'
        makes a second cube under a name that is now taken, 'register_object'
        refuses it, and the refusal is recorded against a declaration that is
        perfectly good.

        Created from the declaration rather than by calling the getter per
        name, because the getter re-reads and re-parses what this already has
        in hand, and a catalog package has thousands of these.
        """
        config_class, alias_class, get_config = self._CREATE_BY_KIND[kind]
        self.init_objects(kind, self.object_configs(kind), config_class, alias_class, getattr(self, get_config))

    # Every object of a lazy kind, created if it has not been yet. The reading
    # is what asks for it: 'pc list parts' and a bulk render want all of them,
    # while 'get_part' wants one and goes through 'objects()' instead.
    @property
    def sketches(self) -> dict:
        self._lazy_objects("sketch")
        return self._sketches

    @sketches.setter
    def sketches(self, value) -> None:
        self._sketches = value

    @property
    def parts(self) -> dict:
        self._lazy_objects("part")
        return self._parts

    @parts.setter
    def parts(self, value) -> None:
        self._parts = value

    @property
    def assemblies(self) -> dict:
        self._lazy_objects("assembly")
        return self._assemblies

    @assemblies.setter
    def assemblies(self, value) -> None:
        self._assemblies = value

    @property
    def scenes(self) -> dict:
        self._lazy_objects("scene")
        return self._scenes

    @scenes.setter
    def scenes(self, value) -> None:
        self._scenes = value

    def register_object(self, kind: str, name: str, obj) -> None:
        """Put a newly created object into this package under 'name'.

        The one place an object enters a package, so that the name is tested
        for being taken before the entry is written, rather than the newcomer
        silently displacing whatever was there. What used to happen instead is
        the defect this exists to stop: an 'enrich' registered the instance it
        builds in the package its source comes from *under the enriching
        object's name* - and that name defaults to the source object's own - so
        enriching an object replaced it, and the enriched parameters then
        rendered in the source package's own outputs.

        The object already registered under the name is the one that stays; the
        newcomer raises 'ObjectNameTakenError', which the caller records
        against that one object ('record_broken_object'). Re-registering the
        very same object is not a clash: a factory that produced the object
        already there has not displaced anything.

        Asking for an object rather than creating one is 'get_object()', which
        hands back what the package already holds under that name - including
        the parameterized instance an 'enrich' asks for, which is why two
        enriches with the same parameters share one instance instead of
        colliding here.
        """
        if printers.spec_of(getattr(obj, "config", None)) is not None:
            # An object already here, as somebody's printer prints it: kept by
            # that object, and in the package under no name ('printers.printed_on').
            return
        with self.lock:
            objects = self.objects(kind)
            existing = objects.get(name)
            if existing is not None and existing is not obj:
                raise ObjectNameTakenError(kind, self.name, name)
            objects[name] = obj

    def init_objects(
        self,
        factory_name: str,
        configs: dict[str, dict[str, typing.Any]],
        config_class,
        alias_class,
        get_config: typing.Callable[..., typing.Any],
    ):
        if configs is None:
            return

        objects = self.objects(factory_name)
        for name in list(configs):
            # Per object, so that one unusable declaration costs the user that
            # object and not the rest of the package. A package published years
            # ago can name a feature this PartCAD no longer has (the 'ai-*' part
            # types, say); without this, the first such entry aborted the loop
            # and every object declared after it silently disappeared too.
            try:
                with self.object_lock(factory_name, name):
                    if name in objects and name not in self._implicit_aliases.get(factory_name, ()):
                        # Already made from this declaration: somebody asked for
                        # it by name while this pass was running, and
                        # 'get_object' made it. Making it again would land on a
                        # name that is now taken, and 'register_object' refusing
                        # that would be recorded as a broken declaration. Under
                        # the lock, so the test and the creation are the same
                        # answer the getter gets.
                        #
                        # A name that exists because another declaration's
                        # 'aliases' claimed it is the other case, and a real
                        # clash between two declarations: that one goes on to be
                        # refused and recorded, exactly as it was before any of
                        # this was created on demand.
                        continue
                    # Normalized by the accessor, which is where a declaration
                    # of a kind gains its 'name' whether or not anything is ever
                    # made out of it (see '_normalized').
                    config = get_config(name)
                    if config is None and name in self._refused_names.get(factory_name, ()):
                        # Refused as it was normalized -- its shared parameter
                        # disagrees with the package's -- and recorded with the
                        # reason then, which making it would overwrite.
                        continue
                    if self._enriches_a_package_not_loaded(factory_name, config):
                        continue
                    self.init_object_by_config(factory_name, config_class, alias_class, config)
            except Exception as e:
                self.record_broken_object(factory_name, name, e)

    def _enriches_a_package_not_loaded(self, factory_name: str, config) -> bool:
        """Whether 'config' is an enrich of a plugin in a package that is not loaded yet.

        A plugin enrich is made from its source's declaration, so it needs the
        source's package - and a package's own plugins are made while it loads,
        before any package it imports: an enrich of a plugin of a dependency
        ('//pub/universe/makerworld:makerworld_repo', with 'with:' values of
        the user's own) could never be made then. It is left to be made when it
        is first asked for, by 'get_object', when that package can be loaded.
        Not every enrich, so that one whose source is at hand is still there to
        be listed ('pc list providers') from the start.
        """
        if factory_name not in ("repository", "provider") or not isinstance(config, dict):
            return False
        if config.get("type") != "enrich":
            return False
        package = config.get("project") or config.get("package")
        if not package:
            source = config.get("source") or ""
            if ":" not in source:
                return False
            try:
                package, _ = self.resolve(source)
            except Exception:
                return False
        if package in ("this", "", self.name):
            return False
        return package not in self.ctx.projects

    def init_sketch_by_config(self, config, source_project: Optional[Project] = None):
        self.init_object_by_config(
            "sketch", sketch_config.SketchConfiguration, sfa.SketchFactoryAlias, config, source_project
        )

    def init_part_by_config(self, config, source_project: Optional[Project] = None):
        self.init_object_by_config("part", part_config.PartConfiguration, pfa.PartFactoryAlias, config, source_project)

    def init_provider_by_config(self, config, source_project: Optional[Project] = None):
        self.init_object_by_config("provider", plugin_config.PluginConfiguration, None, config, source_project)

    def init_repository_by_config(self, config, source_project: Optional[Project] = None):
        self.init_object_by_config("repository", plugin_config.PluginConfiguration, None, config, source_project)

    def init_software_by_config(self, config, source_project: Optional[Project] = None):
        self.init_object_by_config("software", software_config.SoftwareConfiguration, None, config, source_project)

    def materialize_part_by_config(self, config, solid_required: bool = False) -> Optional[Part]:
        """The part an assembly materializes, created on first use.

        A STEP assembly's components and a URDF's links are parts of this
        package that nothing declares: the assembly's own source file is what
        says they exist, so they are registered as it is built (see the
        'part_for()' of those two factories).

        An assembly is built more than once - asking for one of these parts by
        name builds the assembly that produces it ('_materialize_derived_part'),
        and so does rendering it - and the later pass finds the parts the first
        one registered. That is the same part being materialized again rather
        than two declarations claiming one name, so it is handed back rather
        than refused ('register_object').

        The two passes also overlap: 'Assembly.do_instantiate' decides whether
        to assemble by reading 'children' without a lock, so a thread rendering
        the assembly and a thread resolving one of its parts by name can both
        be walking the same links. Whichever gets here second then creates a
        part under a name the first has just taken, and 'register_object'
        refuses it - so that refusal is caught and the part already registered
        is handed back. The loser's own part is inert: 'register_object' is what
        raised, and '_create()' does nothing else with it afterwards.

        Caught rather than prevented with the part's own lock, which is what
        this used to do. 'get_object' holds the package lock while it takes the
        part lock, and 'register_object' below takes the package lock while
        this holds the part lock - opposite orders on the same two locks, which
        is a deadlock as soon as two threads resolve parts of one package at
        once. There is only one lock in this now, and it is 'register_object's,
        whose test-and-set under it is what makes this safe at all.

        'solid_required' holds the part to being a solid ('requireSolid', which
        an 'import:' reader declares for every part it registers). Said here and
        not of the part handed back, which others can have by then: it is part
        of what the part is keyed on ('PartFactory.register_built').
        """
        name = config["name"]
        parts = self.objects("part")
        existing = parts.get(name)
        if existing is not None:
            return existing
        if solid_required:
            config[SOLID_REQUIRED] = True
        try:
            self.init_part_by_config(config)
        except ObjectNameTakenError:
            pass
        return parts.get(name)

    def init_object_by_config(
        self, factory_name: str, config_class, alias_class, config, source_project: Optional[Project] = None
    ):
        if source_project is None:
            source_project = self
        # An alias is the object it names under another name, and nothing more:
        # names of its own for what that object has are an enrich's to give.
        # Refused here, for every kind of object, so that each caller reports it
        # as the object it is ('record_broken_object').
        config = unless_skipped(factory_name, config)
        refuse_a_mapped_alias(config)
        factory.instantiate(factory_name, config["type"], self.ctx, source_project, self, config)

        # Initialize aliases if they are declared implicitly
        if alias_class and config.get("aliases"):
            object_name = config["name"]
            refused = self._refused_names.get(factory_name, {})
            for alias in config["aliases"]:
                declared = alias
                if ";" in object_name:
                    # Copy parameters
                    alias += object_name[object_name.index(";") :]
                if alias in refused or declared in refused:
                    # Another kind of object of this package has the name, and
                    # was given it; the refusal was reported as the package
                    # loaded (see '_refuse_duplicate_names'). Asked with the
                    # parameters as well as without: a parametrized
                    # declaration's aliases are refused under the name they are
                    # created under, which carries them.
                    continue
                alias_object_config = {
                    "type": "alias",
                    "name": alias,
                    "source": ":" + object_name,
                }
                # Another name for the same declaration, and as private as it
                # is: an object a package keeps to itself does not become
                # public by having two names (see 'partcad.privacy').
                if privacy.is_private(config):
                    alias_object_config[privacy.PRIVATE_KEY] = True
                # User configuration may override the parameters of the alias
                # itself, so the alias (with the parameters copied above, if
                # any) is what the fully qualified name is built from - not the
                # object the alias points at.
                full_alias_name = f"{self.name}:{alias}"
                alias_object_config = config_class.normalize(
                    alias, alias_object_config, full_alias_name, self.ctx.user_config
                )
                # Per alias, and against the alias rather than the object it
                # points at: an alias that cannot be created - most often
                # because the package already declares something under that
                # name ('register_object') - is a defect in that one name, and
                # failing here would take down the perfectly good object whose
                # 'aliases' mentioned it.
                try:
                    alias_class(self.ctx, source_project, self, alias_object_config)
                    # Remembered so that the bulk pass can tell this name apart
                    # from one of its own declarations that somebody has just
                    # created by asking for it. See 'init_objects'.
                    self._implicit_aliases.setdefault(factory_name, set()).add(alias)
                except Exception as e:
                    self.record_broken_object(factory_name, alias, e)

    def visible_to(self, kind: str, obj, referrer: Optional[str], name: str):
        """'obj', unless it is private to this package and 'referrer' is another one (see 'partcad.privacy').

        Reported where it is refused, whatever 'quiet' the lookup was asked
        with: a caller that said it would report a *missing* object would
        otherwise say "not found" about an object that is there, and send its
        reader looking for a typo rather than at the package that keeps it.
        """
        if obj is None or not privacy.is_private(obj):
            return obj
        reason = privacy.refusal(kind, self.name, getattr(obj, "name", None) or name, referrer)
        if reason is None:
            return obj
        pc_logging.error(reason)
        return None

    def get_sketch(self, sketch_name, func_params=None, quiet=False, referrer=None) -> Optional[sketch.Sketch]:
        """The declared sketch, or None.

        'quiet' suppresses the "not found" reporting for a caller that asks
        after a sketch which may legitimately not be there and says so itself -
        the sheet metal check resolves its 'instructions' reference twice, once
        to key its verdict and once to reach the annotations, and a reference
        that resolves to nothing should be reported once, by the check, and not
        three times by the resolver underneath it. It is the same flag, for the
        same reason, that 'get_part' already takes.

        'referrer' is the package the name was written in, as 'get_interface'
        takes it.
        """
        return self.visible_to("sketch", self._sketch_object(sketch_name, func_params, quiet), referrer, sketch_name)

    def _sketch_object(self, sketch_name, func_params=None, quiet=False) -> Optional[sketch.Sketch]:
        """'get_sketch', short of whether the one asking may see it."""
        return self.get_object(
            "sketch",
            Project.SketchLock,
            self.objects("sketch"),
            self.get_sketch_config,
            sketch_config.SketchConfiguration,
            sfa.SketchFactoryAlias,
            sketch_name,
            func_params,
            quiet=quiet,
        )

    def _part_object(self, part_name, func_params=None, quiet=False) -> Optional[Part]:
        """The declared part, once anything that had to be built for it has been."""
        return self.get_object(
            "part",
            Project.PartLock,
            self.objects("part"),
            self.get_part_config,
            part_config.PartConfiguration,
            pfa.PartFactoryAlias,
            part_name,
            func_params,
            quiet=quiet,
        )

    def get_part(self, part_name, func_params=None, quiet=False, referrer=None) -> Optional[Part]:
        """The synchronous accessor, for callers that own no event loop.

        A coroutine must use 'get_part_async()'. Materializing a derived part
        means instantiating an assembly, which is asynchronous, and the only way
        a synchronous caller can drive that is 'asyncio.run()' -- which raises on
        a thread that already has a running loop. Reaching that state used to be
        answered by building on a thread of its own; see
        '_materialize_derived_part_async()' for why that was worse than the
        error.
        """
        # A part an assembly materializes (a STEP component or a URDF link) is
        # not declared in 'partcad.yaml' - the assembly's own source file is
        # what declares it - so it only exists once that assembly has been
        # built. Build it now, rather than report a part that the package can
        # perfectly well produce as missing.
        self._materialize_derived_part(part_name)
        return self.visible_to("part", self._part_object(part_name, func_params, quiet=quiet), referrer, part_name)

    async def get_part_async(self, part_name, func_params=None, quiet=False, referrer=None) -> Optional[Part]:
        """'get_part()' for callers that are already running on a loop.

        The pair exists the way 'test()'/'test_async()' and
        'render_assembly_readme()'/'render_assembly_readme_async()' do: the
        coroutine is the implementation and the synchronous one wraps it. What is
        specific here is that the wrapping is around the *materialization* and
        the declaration - looking a declared part up is otherwise synchronous.
        The declaration is awaited first because in a package a plugin serves,
        reading it is a fetch, and the synchronous lookup would wait for that
        fetch with this loop stopped (see 'Context._warm_project_async'). So
        is an instance's, where the package resolves instances itself.
        """
        await self._materialize_derived_part_async(part_name)
        await self._warm_object_async("part", self.get_part_config, part_name, func_params)
        return self.visible_to("part", self._part_object(part_name, func_params, quiet=quiet), referrer, part_name)

    async def _warm_object_config_async(self, kind: str, name: str) -> None:
        """Have the declaration 'object_config(kind, name)' reads at hand, on the caller's loop.

        A package that read its declarations from a file has them already.
        """
        return None

    async def _warm_object_instance_config_async(self, kind: str, name: str) -> None:
        """Have the declaration '_fetch_object_instance_config(kind, name)' reads at hand, on the caller's loop.

        Only a package that resolves instances itself reads one (see
        'resolves_instances'), and only one a plugin serves has to fetch it.
        """
        return None

    async def _warm_object_async(
        self, kind: str, get_config: typing.Callable[..., typing.Any], object_name: str, func_params=None
    ) -> None:
        """Fetch, on the caller's loop, every declaration that looking 'object_name' up will read.

        The object's own, which 'get_object' reads to name an instance as well
        as to make one; and, for an instance, the instance's, where the package
        resolves instances itself. Each is then found memoized by the
        synchronous lookup, which would otherwise wait for the fetch with this
        loop stopped (see 'Context._warm_project_async').
        """
        base_name, _ = parse_parameterized_name(object_name)
        await self._warm_object_config_async(kind, base_name)
        _base, _params, instance_name = self._instance_of(kind, get_config, object_name, func_params)
        if instance_name is not None:
            await self._warm_object_instance_config_async(kind, instance_name)

    def _derived_part_owner(self, part_name: str) -> Optional[tuple]:
        """The object whose parts are named '<that object>/<something>'.

        Returns '(kind, name)' - a Gazebo world declares its parts as a scene
        does, a STEP or URDF assembly as an assembly does - or None. Only types
        that materialize parts qualify, and only when the package really
        declares one under that name, so an ordinary part called 'brackets/left'
        is not mistaken for one.

        Read from the configs already known rather than through
        'get_assembly_config()': this runs on every part lookup, and that
        accessor would ask a plugin-backed package to go and fetch the name over
        the network before it could say it does not have it.
        """
        prefix = part_name.split(";")[0]
        while "/" in prefix:
            prefix = prefix.rsplit("/", 1)[0]
            # Both sections are searched: a format read as either ('mjcf') is
            # declared in whichever the package meant, and the name is the one
            # object of the package it is whichever that was.
            for kind in ("assembly", "scene"):
                config = (self._object_configs.get(kind) or {}).get(prefix)
                # Read before normalization, and so possibly still in a short
                # form: 'robot: //other:robot' is a bare string until the kind
                # is normalized, and asking a string for its 'type' raises.
                # Nothing is lost by stopping here - a short form is an alias,
                # and an alias produces no parts of its own.
                if isinstance(config, dict) and produces_own_parts(kind, config.get("type")):
                    return kind, prefix
        return None

    def _derived_part_to_build(self, part_name: str):
        """The object to build so that 'part_name' exists, or None.

        Cheap and synchronous: dictionary lookups and one set. Both accessors
        take this before deciding whether they need a loop at all, so the common
        path -- a part that is declared, or a name no assembly produces -- never
        pays for one.

        Returns (owner, object), or None when there is nothing to build.
        'owner' is the '(kind, name)' pair '_derived_part_owner()' hands back,
        because 'assemblies:' and 'scenes:' are separate sections and both
        hold types that produce parts. Claims nothing: '_claim_derived_part()'
        does that, and only once the caller is known to be allowed to build at
        all.

        Whoever ends up not building has to wait for whoever does, rather than
        go and look the part up. 'children' is filled as the factory works, so a
        lookup made in the middle of a build finds a part that is not registered
        yet and reports it missing; 'AssemblyFactoryAssy.handle_node()' raises
        on that.

        This is not hypothetical. 'handle_node_list()' dispatches its links with
        'asyncio.create_task', so two derived parts of one assembly really are
        resolved at the same time. It could not bite while materialization ran
        on a thread the caller then joined -- that blocked the caller's loop, so
        no second task of it could run at all -- which is precisely the blocking
        this change removes.
        """
        if part_name in self.objects("part"):
            return None
        if part_name.split(";")[0] in (self._object_configs.get("part") or {}):
            # Declared by the package: its own declaration makes it, and the
            # object that would otherwise make it places this one (see
            # 'AssemblyFactory.declared_part').
            return None
        owner = self._derived_part_owner(part_name)
        if owner is None:
            return None
        kind, name = owner
        owning_assembly = self.get_scene(name) if kind == "scene" else self.get_assembly(name)
        if owning_assembly is None or owning_assembly.children:
            return None
        return owner, owning_assembly

    def _claim_derived_part(self, owner: tuple):
        """Claim the right to build 'owner', or find out who already has it.

        Returns (done, claimed): the event to set when the build is over and
        whether this caller is the one that must build, or None when the owner
        has been attempted already and nothing is running.

        Kept apart from '_derived_part_to_build()' because a caller has to be
        *allowed* to build before it claims anything. A synchronous accessor
        reached from a coroutine is not, and a claim it could not honour would
        leave an event nobody ever sets and every later caller polling on it.
        """
        with self._derived_parts_lock:
            building = self._derived_parts_building.get(owner)
            if building is not None:
                # Someone else's build. Wait for theirs; do not start another.
                return building, False
            if owner in self._derived_parts_attempted:
                return None
            self._derived_parts_attempted.add(owner)
            done = threading.Event()
            self._derived_parts_building[owner] = done
            return done, True

    def _finish_derived_part(self, owner: tuple, done) -> None:
        """Release whoever is waiting on this owner's build, however it went."""
        with self._derived_parts_lock:
            self._derived_parts_building.pop(owner, None)
        done.set()

    def _materialize_derived_part(self, part_name: str) -> None:
        """Build the assembly that would produce 'part_name', if one would.

        The synchronous half of the pair. It drives the coroutine below with
        'asyncio.run()' **on the calling thread**, which is what a synchronous
        caller is entitled to do and what keeps the instantiation on the thread
        that asked for it.
        """
        target = self._derived_part_to_build(part_name)
        if target is None:
            return
        owner, owning_assembly = target
        # Asked before anything is claimed and before anything is waited on,
        # because a coroutine may do neither. Waiting would block the very loop
        # the builder runs on, and claiming would leave an event nobody sets
        # once the raise below unwinds -- both of which are worse than the
        # blocking this change set out to remove.
        #
        # Asked before the coroutine is even created, so that a caller on a loop
        # is told rather than left with an un-awaited coroutine object.
        #
        # A coroutine reaching this accessor is a caller that has not been
        # converted to 'get_part_async()' yet, and saying so is the point. What
        # used to happen instead was a 'threading.Thread(...).start(); .join()'
        # to borrow a clean loop, and that was wrong three times over: 'join()'
        # blocked the caller's event loop for the length of the build; the
        # thread was invisible to 'threads_max' and to the traced executors of
        # 'ThreadPoolManager', which is where every other thread in the core
        # comes from; and moving the work off this thread threw away the
        # ownership of 'Assembly.lock' that a nested resolution depends on --
        # an 'RLock' is re-entrant for the thread holding it, so a nested call
        # used to pass straight through, and from a borrowed thread it blocked
        # on a lock the waiting thread was holding.
        if _has_running_loop():
            raise RuntimeError(
                "%s: cannot materialize the derived part %s from a coroutine; "
                "await get_part_async() instead of calling get_part()" % (self.name, part_name)
            )

        claim = self._claim_derived_part(owner)
        if claim is None:
            return
        done, claimed = claim
        if not claimed:
            # Another caller is building this owner. A synchronous caller owns
            # no event loop, so blocking here blocks nothing but itself.
            done.wait()
            return

        pc_logging.debug("Building %s:%s to resolve the part %s", self.name, owner[1], part_name)
        try:
            asyncio.run(owning_assembly.do_instantiate())
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.error(
                "Failed to build %s:%s while resolving the part %s: %s" % (self.name, owner[1], part_name, e)
            )
        finally:
            self._finish_derived_part(owner, done)

    async def _materialize_derived_part_async(self, part_name: str) -> None:
        """'_materialize_derived_part()' for a caller already on a loop.

        Awaited on the caller's own loop and so on the caller's own thread,
        which is the whole point: 'Assembly.do_instantiate()' guards itself with
        a thread-owned 'RLock' chosen to be re-entrant precisely so that a
        nested resolution -- an assembly whose instantiation resolves one of the
        parts it itself produces -- passes through instead of blocking.
        """
        target = self._derived_part_to_build(part_name)
        if target is None:
            return
        owner, owning_assembly = target
        claim = self._claim_derived_part(owner)
        if claim is None:
            return
        done, claimed = claim
        if not claimed:
            # Another caller is building this owner. Waited for by polling
            # rather than by handing the wait to a thread: a thread would be one
            # more of exactly what this change is removing, and would be blocked
            # for the length of a CAD build. The wait is between two tasks of
            # one command, and the thing waited on takes seconds.
            while not done.is_set():
                await asyncio.sleep(_DERIVED_PART_POLL_SECONDS)
            return
        pc_logging.debug("Building %s:%s to resolve the part %s", self.name, owner[1], part_name)
        try:
            await owning_assembly.do_instantiate()
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.error(
                "Failed to build %s:%s while resolving the part %s: %s" % (self.name, owner[1], part_name, e)
            )
        finally:
            self._finish_derived_part(owner, done)

    def get_assembly(self, assembly_name, func_params=None, quiet=False, referrer=None) -> Optional[assembly.Assembly]:
        """The declared assembly, or None; 'referrer' as 'get_interface' takes it."""
        return self.visible_to(
            "assembly", self._assembly_object(assembly_name, func_params, quiet), referrer, assembly_name
        )

    def _assembly_object(self, assembly_name, func_params=None, quiet=False) -> Optional[assembly.Assembly]:
        """'get_assembly', short of whether the one asking may see it."""
        return self.get_object(
            "assembly",
            Project.AssemblyLock,
            self.objects("assembly"),
            self.get_assembly_config,
            assembly_config.AssemblyConfiguration,
            afa.AssemblyFactoryAlias,
            assembly_name,
            func_params,
            quiet=quiet,
        )

    async def get_assembly_async(
        self, assembly_name, func_params=None, quiet=False, referrer=None
    ) -> Optional[assembly.Assembly]:
        """'get_assembly()' for callers that are already running on a loop.

        The declarations it reads - the assembly's, and an instance's where the
        package resolves instances itself - are awaited first, for the reason
        'get_part_async' gives.
        """
        await self._warm_object_async("assembly", self.get_assembly_config, assembly_name, func_params)
        return self.get_assembly(assembly_name, func_params, quiet=quiet, referrer=referrer)

    def get_scene(self, scene_name, func_params=None, quiet=False, referrer=None) -> Optional[scene.Scene]:
        """The declared scene, or None; 'referrer' as 'get_interface' takes it."""
        return self.visible_to("scene", self._scene_object(scene_name, func_params, quiet), referrer, scene_name)

    def _scene_object(self, scene_name, func_params=None, quiet=False) -> Optional[scene.Scene]:
        """'get_scene', short of whether the one asking may see it."""
        return self.get_object(
            "scene",
            Project.SceneLock,
            self.objects("scene"),
            self.get_scene_config,
            scene_config.SceneConfiguration,
            scnf.SceneFactoryAlias,
            scene_name,
            func_params,
            quiet=quiet,
        )

    def get_provider(self, provider_name, func_params=None) -> Optional[plugin_provider.Provider]:
        return self.get_object(
            "provider",
            Project.ProviderLock,
            self.providers,
            self.get_provider_config,
            plugin_config.PluginConfiguration,
            None,
            provider_name,
            func_params,
        )

    def get_repository(self, repository_name, func_params=None) -> Optional[plugin_repository.Repository]:
        return self.get_object(
            "repository",
            Project.RepositoryLock,
            self.repositories,
            self.get_repository_config,
            plugin_config.PluginConfiguration,
            None,
            repository_name,
            func_params,
        )

    def get_software(
        self, software_name, func_params=None, quiet=False, referrer=None
    ) -> Optional[pc_software.Software]:
        """The declared software, or None; 'referrer' as 'get_interface' takes it."""
        return self.visible_to(
            "software", self._software_object(software_name, func_params, quiet), referrer, software_name
        )

    def _software_object(self, software_name, func_params=None, quiet=False) -> Optional[pc_software.Software]:
        """'get_software', short of whether the one asking may see it."""
        return self.get_object(
            "software",
            Project.SoftwareLock,
            self.software,
            self.get_software_config,
            software_config.SoftwareConfiguration,
            None,
            software_name,
            func_params,
            quiet=quiet,
        )

    def _normalized_array_values(
        self, factory_name: str, get_config: typing.Callable[..., typing.Any], base_object_name: str, params: dict
    ):
        """'params' with its array values read into lists, by what the object declares.

        Read off the declaration before anything is looked up under the name,
        because the name is what is looked up: the declared parameters, short
        forms and all, and the ones the object's type contributes (a DXF
        sketch's 'include' and 'exclude'). See 'config.normalized_array_values'.
        """
        config = get_config(base_object_name)
        if not isinstance(config, dict):
            return params
        declarations = dict(factory.accepted_object_type_parameters(factory_name, config.get("type")))
        declared = config.get("parameters")
        if isinstance(declared, dict):
            declarations.update(declared)
        return pc_config.normalized_array_values(declarations, params, f"{self.name}:{base_object_name}")

    def _instance_of(
        self, factory_name: str, get_config: typing.Callable[..., typing.Any], object_name: str, func_params=None
    ):
        """(base name, parameter values, instance name) that asking for 'object_name' means.

        The instance name is None when no value is given, in the name or in
        'func_params': that is the declared object itself. Otherwise it is the
        name the instance is registered under, and the key a package that
        resolves instances itself is asked for (see 'resolves_instances'): the
        values the name gives with 'func_params' on top, every array value read
        into the list it is first, so that one set of values is one instance
        however it was handed over.

        One derivation for 'get_object' and for the warm-up that fetches what it
        will read ('_warm_object_async'), so that the two cannot come to ask a
        repository for different keys.
        """
        base_object_name, params = parse_parameterized_name(object_name)
        if func_params:
            params = {**params, **func_params}
        if not params:
            return base_object_name, params, None
        params = self._normalized_array_values(factory_name, get_config, base_object_name, params)
        return base_object_name, params, format_parameterized_name(base_object_name, params)

    def _instantiate_resolved_instance(
        self, factory_name: str, objects, config_class, base_object_name: str, result_name: str, instance: dict
    ):
        """Create the instance 'result_name' from the declaration the package resolved it to.

        Called with the object's lock held (see 'get_object'). The declaration
        is the instance's own: its parameters, if it declares any, already
        carry the values the name asks for, so nothing is applied to it here.
        It is normalized the way any declaration is, and is not added to the
        package's enumeration - an instance is reached by its name, and a
        listing of the package is not made longer by having asked for one.
        """
        if self._skipped_by(factory_name, result_name, instance) is not None:
            return None
        pc_logging.debug("Initializing an instance the package resolved itself: %s" % result_name)
        try:
            config = config_class.normalize(
                result_name, copy.deepcopy(instance), f"{self.name}:{result_name}", self.ctx.user_config
            )
            self.bind_shared_parameters(base_object_name, config)
            config["orig_name"] = base_object_name
            if factory_name in LAZY_OBJECT_KINDS and "manufacturable" not in config:
                config["manufacturable"] = self.is_manufacturable
            config = unless_skipped(factory_name, config)
            refuse_a_mapped_alias(config)
            factory.instantiate(factory_name, config["type"], self.ctx, self, self, config)
        except Exception as e:
            self.record_broken_object(factory_name, result_name, e)
            return None
        if result_name not in objects:
            self.record_broken_object(factory_name, result_name, "the factory produced no object")
            return None
        return objects[result_name]

    def get_object(
        self,
        factory_name: str,
        lock_class,
        objects,
        get_config: typing.Callable[..., typing.Any],
        config_class,
        alias_class,
        object_name: str,
        func_params=None,
        quiet=False,
    ):
        base_object_name, params, instance_name = self._instance_of(factory_name, get_config, object_name, func_params)
        has_name_params = instance_name is not None
        result_name = object_name if instance_name is None else instance_name

        # The package lock is released before the object's own lock is taken,
        # never held across it. Creating an object registers it, and
        # 'register_object' takes the package lock while this holds the
        # object's - so a thread waiting for the object lock with the package
        # lock still in hand would be holding the very thing the creating
        # thread needs to finish, and the two would wait on each other. Two
        # threads asking one package for the same instance is enough, which is
        # two enriches with the same 'with:' resolving at once.
        #
        # Releasing it costs nothing: what it guards here is a lookup, and the
        # look below - under the object lock, where creation happens - is the
        # one that decides.
        with self.lock:
            existing = objects.get(result_name)
        if existing is not None:
            return existing

        with lock_class(self, result_name):
            # Look again now that the object lock is held: another thread may
            # have created this object between the check above and this lock,
            # and creating a second one would land on a name that is now taken
            # ('register_object'), turning a race into a failure for whichever
            # thread got here second.
            if objects.get(result_name) is not None:
                return objects[result_name]

            if not has_name_params:
                # This is just a regular object name, no params (object_name == result_name).
                # Resolve through 'get_config' rather than a membership test on
                # the enumerated set, so a plugin-backed package can serve an
                # object it did not enumerate (a targeted single fetch).
                config = get_config(object_name)
                if config is None:
                    # Nothing declares this name - but something may declare it
                    # as one of its 'aliases', and such an alias is made by
                    # making that something. Under that object's own lock, the
                    # one its own creation takes.
                    owner = self.alias_declared_by(factory_name, object_name)
                    if owner is not None:
                        with self.object_lock(factory_name, owner):
                            if objects.get(owner) is None:
                                try:
                                    self.init_object_by_config(
                                        factory_name, config_class, alias_class, get_config(owner)
                                    )
                                except Exception as e:
                                    self.record_broken_object(factory_name, owner, e)
                        if objects.get(object_name) is not None:
                            return objects[object_name]
                    # Refused for a name another kind of object has. Said as
                    # that rather than as "not found": the package does declare
                    # it, and the reason is what the user has to act on.
                    reason = self._refused_names.get(factory_name, {}).get(object_name)
                    if reason is not None:
                        if not quiet:
                            pc_logging.error(
                                "The %s '%s:%s' is refused: %s", factory_name, self.name, object_name, reason
                            )
                        return None
                    # We don't know anything about such an object - unless it
                    # is one this context excluded, which is not an error and
                    # must not read like one: the package declares it, PartCAD
                    # left it out on purpose, and saying which tag did that is
                    # the difference between a user fixing a typo they do not
                    # have and a user reading the one line that explains it.
                    clause = self.get_skipped_object_clause(factory_name, object_name)
                    if clause is not None:
                        if not quiet:
                            pc_logging.info(
                                "The %s '%s:%s' is excluded by 'unless' (%s)",
                                factory_name,
                                self.name,
                                object_name,
                                clause,
                            )
                        return None
                    if not quiet:
                        pc_logging.error(
                            "Object '%s' not found in '%s'",
                            object_name,
                            self.name,
                        )
                    return None
                # This is not yet created (invalidated?)
                try:
                    self.init_object_by_config(factory_name, config_class, alias_class, config)
                except Exception as e:
                    self.record_broken_object(factory_name, object_name, e)
                    return None

                if object_name not in objects or objects[object_name] is None:
                    # Returning None, not 'objects[object_name]': the object is
                    # known to be absent here - that is what this branch tests
                    # for - so indexing it raised a bare KeyError out of the very
                    # path that had just reported the failure.
                    reason = self.get_broken_object_reason(factory_name, object_name)
                    if reason is None:
                        self.record_broken_object(factory_name, object_name, "the factory produced no object")
                    return None
                return objects[object_name]

            # This object has params (part_name != result_name). Only the base
            # object's *declaration* is needed to derive the parametrized
            # variant, so it is asked for rather than looked up in the
            # instantiated 'objects' dict - a plugin-backed package creates
            # lazily and may not have made the base yet.
            #
            # Through 'get_config' rather than the enumerated mapping, for the
            # two reasons that accessor exists: it can fetch this one
            # declaration without enumerating the package (which is the whole
            # of what a lookup by name should cost), and it hands back a
            # normalized one, so the copy below carries what a declaration
            # carries. Taking the mapping instead meant every named lookup
            # materialized it, and a plugin-backed package answered 'get_part'
            # with a round trip for its entire catalog.
            #
            # Unless the package resolves the instance itself. A repository
            # plugin may say so (see 'ProjectExternalRepository'), and then
            # what it hands back for the whole name is the object: another
            # file, in another format, is as much a property of the instance
            # as a parameter's value is, and nothing derived from the base
            # declaration could say which.
            #
            # Such a package resolves every instance of the kind, and one it
            # has no answer for does not exist. Falling back to the base would
            # be worse than failing: 'model;file=<a typo>' would build the
            # model's default file under a name that says it is another one.
            if not self.skipped and self.resolves_instances(factory_name):
                instance = self._fetch_object_instance_config(factory_name, result_name)
                if instance is None:
                    if not quiet:
                        pc_logging.error("Object '%s' not found in '%s'", result_name, self.name)
                    return None
                return self._instantiate_resolved_instance(
                    factory_name, objects, config_class, base_object_name, result_name, instance
                )
            config = get_config(base_object_name)
            if config is None:
                reason = self._refused_names.get(factory_name, {}).get(base_object_name)
                if reason is not None:
                    if not quiet:
                        pc_logging.error(
                            "The %s '%s:%s' is refused: %s", factory_name, self.name, base_object_name, reason
                        )
                    return None
                # The same distinction the unparametrized branch above makes:
                # a base this context excluded is not a base that is missing,
                # and 'gone;width=5' has to read the same way as 'gone'.
                clause = self.get_skipped_object_clause(factory_name, base_object_name)
                if clause is not None:
                    if not quiet:
                        pc_logging.info(
                            "The %s '%s:%s' is excluded by 'unless' (%s)",
                            factory_name,
                            self.name,
                            base_object_name,
                            clause,
                        )
                    return None
                # Guarded like the 'unless' report just above it, and for the
                # same reason: a caller that passed 'quiet' has said it will
                # report a missing object itself. Without this, 'quiet' held
                # only for an unparameterized name - so 'gone' was silent and
                # 'gone;width=5' was not, which is the opposite of the rule
                # this branch exists to keep ("'gone;width=5' has to read the
                # same way as 'gone'").
                if not quiet:
                    pc_logging.error(
                        "Base object '%s' not found in '%s'",
                        base_object_name,
                        self.name,
                    )
                return None
            pc_logging.debug("Found the base object: %s" % base_object_name)

            # Now we have the original assembly name and the complete set of parameters
            config = copy.deepcopy(config)
            # As the package declares it, not as making the object without
            # these parameters left it (see '_remember_declared_properties').
            self._restore_declared_properties(factory_name, base_object_name, config)
            # A reference declares no parameters to apply the values to: it hands
            # them on in 'with' (below), and the object at the end of the chain
            # declares the object-type ones it is given when it is parametrized
            # in turn. Declared here instead, a 'material' an enrich of a part is
            # asked for became a 'parameters:' of the enrich, which it ignores
            # ('enrich.ENRICH_IGNORED_PROPERTIES'), and never reached the part
            # that records what it is made of.
            if config.get("type") not in PARAMETER_PASSING_TYPES:
                declare_object_type_parameters(factory_name, config, params)
            if ("parameters" not in config or config["parameters"] is None) and (
                config["type"] not in PARAMETER_PASSING_TYPES
            ):
                pc_logging.error(
                    "Attempt to parametrize '%s' of '%s' which has no parameters: %s",
                    base_object_name,
                    self.name,
                    str(config),
                )
                return None

            # Expand the config object so that the parameter values can be set
            full_object_name = f"{self.name}:{result_name}"
            config = config_class.normalize(result_name, config, full_object_name, self.ctx.user_config)
            config["orig_name"] = base_object_name

            # Fill in the parameter values: a reference's into its 'with', whatever
            # else it declares, and an object's own into its 'parameters'.
            if (
                config["type"] not in PARAMETER_PASSING_TYPES
                and "parameters" in config
                and config["parameters"] is not None
            ):
                # Filling "parameters"
                try:
                    pc_config.apply_parameter_values(config["parameters"], params, result_name, package_name=self.name)
                except pc_config.ParameterValueError as e:
                    # A value its parameter does not allow - outside its range,
                    # or not one of its 'enum' - costs the caller this
                    # instance, said with what it broke.
                    self.record_broken_object(factory_name, result_name, e)
                    return None
            else:
                # Filling "with"
                if "with" not in config:
                    config["with"] = {}
                for param_name, param_value in params.items():
                    config["with"][param_name] = param_value

            # Now initialize the object
            pc_logging.debug("Initializing a parametrized object: %s" % result_name)
            # pc_logging.debug(
            #     "Initializing a parametrized object using the following config: %s"
            #     % pformat(config)
            # )
            try:
                config = unless_skipped(factory_name, config)
                refuse_a_mapped_alias(config)
                factory.instantiate(factory_name, config["type"], self.ctx, self, self, config)
            except Exception as e:
                # Same reasoning as the non-parametrized branch above: a
                # declaration this PartCAD cannot use costs the caller this one
                # object, not an exception out of a package listing.
                self.record_broken_object(factory_name, result_name, e)
                return None

            # See if it worked
            if result_name not in objects:
                self.record_broken_object(factory_name, result_name, "the factory produced no object")
                return None

            return objects[result_name]

    def get_suppliers(self):
        """The providers to consider for this package's objects, by absolute path.

        A supplier is written from the point of view of the package that lists
        it, so it is resolved against that package the way every other reference
        this package makes is: a bare name is one of its own providers,
        '../sibling:name' is one next door, and an absolute path is itself.
        """
        return {self.normalize(supplier_name): supplier for supplier_name, supplier in self.suppliers.items()}

    async def get_suppliers_async(self):
        """'get_suppliers()', for a caller on a loop.

        A package that read its configuration from a file has its suppliers
        already; one a plugin serves may have to fetch them first (see
        'ProjectExternalRepository.get_suppliers_async').
        """
        return self.get_suppliers()

    def init_suppliers(self):
        cfg = self.config_obj.get("suppliers", {})
        if isinstance(cfg, str):
            cfg = {cfg: {}}
        elif isinstance(cfg, list):
            cfg = {c: {} for c in cfg}
        elif not isinstance(cfg, dict):
            pc_logging.error(
                "Invalid suppliers configuration in '%s': %s",
                self.name,
                str(cfg),
            )
            return

        self.suppliers = cfg

    def add_import(self, alias, location, track=None, rel_path=None, replace: bool = False) -> bool:
        """Declare a dependency in this package's 'partcad.yaml'.

        What 'location' is -- a path, a git URL, a tarball URL -- is
        'dependency_location.classify's to say. A path has to be a package
        already, relative to this package's directory: declaring one that is
        not would leave every later command in the package failing on it.
        'rel_path' is the 'relPath:' of a git or tarball dependency, the
        directory within the repository or archive the package is in.

        A git dependency is added pinned: it tracks a branch ('track', or the
        one the remote calls its default) and its 'revision' is the commit that
        branch is at now -- what 'pc update' would write, so the dependency is
        reproducible from the moment it exists, and 'pc update' is how it moves
        from then on. Finding that commit means asking the remote; when that
        fails nothing is added, because a declaration without the pin is the
        unpinned one this exists to avoid (the same rule 'pc add part <url>'
        follows for a file's 'fileHash').

        A dependency of that name already declared is refused, unless 'replace'
        (see 'dependency_conflict'): asked first, before the remote is, and
        again under the edit lock, before anything is written.
        """
        why = self.not_written_to()
        if why is not None:
            pc_logging.error("Not adding the dependency '%s' to '%s': %s" % (alias, self.name, why))
            return False
        # Of the file as it is now: a dependency taken out since the package was
        # loaded is not in the way of declaring it again.
        conflict = self.dependency_conflict(alias)
        if conflict is not None and (not replace or not conflict.endswith(REPLACE_HINT)):
            pc_logging.error("Not adding the dependency '%s' to '%s': %s" % (alias, self.name, conflict))
            return False
        try:
            location_type, location_param = dependency_location.classify(location)
        except dependency_location.UnsupportedLocation as e:
            pc_logging.error("Not adding %s: %s" % (alias, e))
            return False
        if location_type == dependency_location.LOCAL:
            problem = dependency_location.local_package_problem(self.config_dir, location)
            if problem is not None:
                pc_logging.error("Not adding %s: %s" % (alias, problem))
                return False
            if rel_path:
                pc_logging.error(
                    "Not adding %s: a relPath is a directory within a git repository or a tarball; for a local "
                    "dependency, name that directory in its path" % alias
                )
                return False
            # The local import reads '/' on every OS ('ProjectFactoryLocal'),
            # and a '\\' written on Windows is a path nobody else can read.
            if os.path.sep != "/" and not os.path.isabs(location):
                location = location.replace(os.path.sep, "/")
        elif rel_path:
            problem = dependency_location.rel_path_problem(rel_path)
            if problem is not None:
                pc_logging.error("Not adding %s: %s" % (alias, problem))
                return False

        entry = {
            location_param: location,
            "type": location_type,
        }
        if rel_path:
            # Quoted where a plain value would not read back as itself, as
            # 'track' and 'revision' are below: a directory named 'on', say.
            rel_path = dependency_location.normal_rel_path(rel_path)
            entry["relPath"] = rel_path if plain_reads_back(rel_path) else SingleQuotedScalarString(rel_path)
        if location_type == "git":
            # Not at the top: 'project_factory_git' imports this module.
            from . import project_factory_git as rfg

            if self.ctx.user_config.offline:
                pc_logging.error(
                    "Not adding %s: a git dependency is added pinned to a commit, and finding it needs the "
                    "remote while PartCAD is configured to work offline" % alias
                )
                return False
            try:
                branch, commit = rfg.tracked_commit(self.ctx.user_config, location, track)
            except rfg.GIT_ERRORS as e:
                pc_logging.error("Not adding %s: failed to find the commit to pin it to: %s" % (alias, e))
                return False
            # Quoted where a plain value would not be read back as itself, as
            # 'pc update' writes it ('dependency_pin.yaml_scalar'). ruamel would
            # quote an id of digits alone by itself, but it decides by YAML 1.2,
            # and 'partcad.yaml' is read as YAML 1.1, where more than that is
            # not text: a branch named 'on' or 'yes', say.
            for key, value in (("track", branch), ("revision", commit)):
                entry[key] = value if plain_reads_back(value) else SingleQuotedScalarString(value)
            pc_logging.info("Pinned %s to %s, the tip of '%s'" % (alias, commit, branch))
        elif track:
            pc_logging.error("Not adding %s: only a git dependency tracks a branch" % alias)
            return False

        # Only now, with the remote asked: the lock is for the read, the change
        # and the write, and a remote can take minutes to answer.
        with self._editing():
            yaml = round_trip_yaml.editor()
            with open(self.config_path, encoding="utf-8") as fp:
                config = yaml.load(fp)
                fp.close()

            if config is None:
                # An empty 'partcad.yaml': a package that declares nothing yet.
                config = ruamel.yaml.comments.CommentedMap()
            # Not 'import:', which used to be the name of this section and now
            # declares the object types a package reads ('project_config' reports
            # a legacy one instead of migrating it).
            if config.get("dependencies") is None:
                config["dependencies"] = {}
            # Asked of the file as loading renders it, where a key a template
            # spells is the name it renders to, and of the document written back.
            try:
                rendered = self.config_on_disk(strict=True)
            except ValueError as e:
                pc_logging.error("Not adding the dependency '%s' to '%s': %s" % (alias, self.name, e))
                return False
            conflict = self.dependency_conflict(alias, rendered, config)
            if conflict is not None and (not replace or not conflict.endswith(REPLACE_HINT)):
                pc_logging.error("Not adding the dependency '%s' to '%s': %s" % (alias, self.name, conflict))
                return False
            config["dependencies"][alias] = entry
            with open(self.config_path, "w", encoding="utf-8") as fp:
                yaml.dump(config, fp)
                fp.close()
        return True

    def dependency_conflict(self, alias, config_obj=None, written=None) -> typing.Optional[str]:
        """Why declaring the dependency 'alias' would replace one, said as a refusal; None if it would not.

        'config_obj' is 'partcad.yaml' as loading renders it -- the file as it
        is now by default -- and 'written' the document an edit is made to. A
        dependency whose key only a template spells is not one an edit by name
        replaces, and the refusal says so rather than offering '--replace'.
        """
        if config_obj is None:
            config_obj = self.config_on_disk()
            if written is None:
                written = self.written_on_disk()
        declared = config_obj.get("dependencies")
        if not isinstance(declared, dict) or alias not in declared:
            return None
        if written is not None and not _written_key(written, "dependencies", alias):
            return (
                "'%s' declares the dependency '%s' through a template or a YAML merge, which only an edit of "
                "'partcad.yaml' can replace" % (self.name, alias)
            )
        existing = declared[alias]
        where = ""
        if isinstance(existing, dict):
            location = existing.get("url") or existing.get("path")
            if location:
                where = " (%s)" % redacted_url(str(location))
        return "'%s' already declares the dependency '%s'%s: %s" % (self.name, alias, where, REPLACE_HINT)

    def remove_import(self, alias) -> bool:
        """Take the dependency 'alias' out of this package's 'partcad.yaml'; False, said why, where it cannot be."""
        why = self.not_written_to()
        if why is not None:
            pc_logging.error("Not removing the dependency '%s' from '%s': %s" % (alias, self.name, why))
            return False
        with self._editing():
            # A template is refused before anything is read as YAML, and the
            # file is replaced only once the new one is written in full.
            try:
                config, yaml = self._load_to_edit("the removal of the dependency '%s'" % alias)
            except ValueError as e:
                pc_logging.error("Not removing the dependency '%s' from '%s': %s" % (alias, self.name, e))
                return False
            dependencies = config.get("dependencies")
            if not dependencies or alias not in dependencies:
                pc_logging.error("%s declares no dependency '%s'" % (self.name, alias))
                return False
            del dependencies[alias]
            if not dependencies:
                del config["dependencies"]
            self._write_edited(config, yaml)
        return True

    def rel_path(self, path) -> str:
        """Render a filesystem path for display, relative to this package.

        Paths that belong to a package are reported relative to that package's
        directory, so the output does not depend on the caller's working
        directory. That matters because the caller is not always the process
        doing the work: the JSON-RPC daemon runs detached with ``cwd=/``, and
        receives absolute paths from its clients. A path outside the package is
        reported in full, since it has no package-relative form.
        """
        if not path:
            return path
        abs_path = os.path.abspath(str(path))
        root = os.path.abspath(self.config_dir)
        if abs_path == root or abs_path.startswith(root + os.sep):
            return os.path.relpath(abs_path, root).replace("\\", "/")
        return abs_path

    def _validate_path(self, path, extension, quiet: bool = False) -> tuple[bool, str, str]:
        if not os.path.isabs(path):
            path = os.path.abspath(path)
        root = self.config_dir
        if not os.path.isabs(root):
            root = os.path.abspath(root)

        # A path boundary, not a string prefix: '/work/pkg-other/fw.bin' starts
        # with '/work/pkg' and is not in it, and 'relpath' would then hand back
        # '../pkg-other/fw.bin' to be written down as the object's path. This is
        # the test 'rel_path()' above already makes.
        if not (path == root or path.startswith(root + os.sep)):
            if not quiet:
                pc_logging.error("Can't add files outside of the package")
            # The path and the name are read only where it is valid.
            return False, None, None  # pyright: ignore[reportReturnType]

        path = os.path.relpath(path, root).replace("\\", "/")
        name = path
        # 'extension' is None for a caller that wants the path back untouched
        # (software, whose file has no extension PartCAD can predict).
        if extension and name.lower().endswith((".%s" % extension).lower()):
            name = name[: -len(extension) - 1]

        return True, path, name

    # The extensions '_add_component' is handed per section: a scene's is never
    # one of 'SECTION_EXTENSIONS'.
    def _ext_by_kind(self, section: str) -> dict:
        return {} if section == "scenes" else SECTION_EXTENSIONS.get(section, {})

    def object_name_for(self, section: str, kind: str, path: str) -> typing.Optional[str]:
        """The name adding 'path' as an object of 'section' of type 'kind' declares it under; None for no such file.

        What 'pc add' says it added: the path relative to the package without
        the type's extension ('cad/Bracket_v2' for 'cad/Bracket_v2.STL'), not the
        file's stem. Software has no extension to strip and is named by its stem.
        """
        if section == "software":
            valid, rel_path, _ = self._validate_path(path, None, quiet=True)
            return os.path.splitext(os.path.basename(rel_path))[0] if valid else None
        component = self._component_name(kind, path, section, self._ext_by_kind(section), quiet=True)
        return component[1] if component is not None else None

    def _component_name(self, kind: str, path: str, section: str, ext_by_kind: dict, quiet: bool = False):
        """'(path, name, ext)' an object of 'section' of type 'kind' at 'path' is declared with; None outside the package."""
        if kind in ext_by_kind:
            ext = ext_by_kind[kind]
        else:
            ext = self._part_type_extension(section, kind) or kind

        if ext:
            # This is a file type.
            # Remove the extension from the name.
            valid, path, name = self._validate_path(path, ext, quiet=quiet)
            if not valid:
                return None
            if name == path:
                # Not in the extension the type is named by, but perhaps in
                # another spelling of it ('plate.igs' for 'iges', 'body.sab' for
                # 'sat'): such an object is named after the file without its
                # extension, as one in the type's own would be, and the path
                # below says which file it is.
                stem, own = os.path.splitext(path)
                if own[1:].lower() in self.other_extensions(section, kind):
                    name = stem
        else:
            # This is not a file type.
            # The user provided value is not a path. It's just the name itself.
            name = path
            # No file, so no path.
            path = None  # pyright: ignore[reportAssignmentType]
        return path, name, ext

    def _add_component(
        self,
        kind: str,
        path: str,
        section: str,
        ext_by_kind: dict[str, str],
        component_config,
        replace: bool = False,
    ) -> bool:
        component = self._component_name(kind, path, section, ext_by_kind)
        if component is None:
            return False
        path, name, ext = component

        obj = {"type": kind, **component_config}
        # The path is left out only where it is the one the object would be
        # found at without it, '<name>.<extension>' exactly: the extension is
        # matched without regard to case above, and a file system that tells
        # case apart finds no 'part.STEP' where it looks for 'part.step'.
        if name == path or (path is not None and path != "%s.%s" % (name, ext)):
            obj["path"] = path

        return self.add_object_config(section, name, obj, replace=replace)

    def _part_type_extension(self, section: str, kind: str):
        """The extension a built-in 'partType' declares, for a part of one; None for anything else.

        'fcstd' parts are stored in '.FCStd' files, not '.fcstd' ones: the type
        is a declaration in '//builtin/import' rather than a factory, and the
        declaration says what its files are called.
        """
        if section != "parts":
            return None
        from .output import builtin_part_type_extension

        return builtin_part_type_extension(self.ctx, kind)

    def extension_for(self, section: str, kind: str):
        """The file extension objects of this kind are written to.

        'None' where the kind is not file-backed; the kind's own name where
        nothing says otherwise, which is the common case ('step' -> '.step').
        A built-in 'partType' says otherwise in its declaration ('fcstd' ->
        '.FCStd').
        """
        by_kind = SECTION_EXTENSIONS.get(section, {})
        if kind in by_kind:
            return by_kind[kind]
        return self._part_type_extension(section, kind) or kind

    def other_extensions(self, section: str, kind: str) -> tuple:
        """The other spellings of the extension objects of this kind are stored in, lowercased.

        'igs' for an 'iges' part, 'sab', 'smb' and 'smt' for a 'sat' one: what
        a file of the type is called by whatever wrote it, beside the one
        'extension_for' names (see 'shape.PART_EXTENSION_ALIASES'). For an
        assembly or a scene of an 'import:' type, the extensions its declaration
        lists after its first ('glb' for a 'gltf' assembly). Empty for every
        other section and kind.
        """
        if section in ("assemblies", "scenes"):
            from . import output

            implementation = output.import_declaration(self.ctx, self, kind)
            declared = implementation.config.get("extension") if implementation is not None else None
            if not isinstance(declared, list) or not declared:
                return ()
            own = str(declared[0]).lstrip(".").lower()
            return tuple(sorted({str(each).lstrip(".").lower() for each in declared} - {own}))
        if section != "parts":
            return ()
        from .shape import PART_EXTENSION_ALIASES

        own = (self.extension_for(section, kind) or "").lower()
        return tuple(
            sorted(alias for alias, aliased in PART_EXTENSION_ALIASES.items() if aliased == kind and alias != own)
        )

    @_one_edit_at_a_time
    def add_object_config(self, section: str, name: str, obj: dict, replace: bool = False) -> bool:
        """Write one object declaration into this package's 'partcad.yaml'.

        The one place a declaration is added, so that a locally added file and
        one fetched from a URL land in the file the same way, and so that
        'ruamel' keeps the rest of the document as the author wrote it.

        Refused, with the reason logged and False returned, for a name the
        package already declares, of this kind or another (see
        'declared_conflict'), in the file as it is read here, under the edit
        lock: a declaration written since the package was loaded is not replaced
        by one that never saw it. With 'replace', what has the name is replaced:
        a declaration of this section is written over, and every one of another
        kind is taken out, since a name is one object of a package whatever its
        kind. A name another declaration's 'aliases:' asks for is refused all the
        same: replacing it would change that other object. So is one whose key
        only a template spells (see 'replacing'), and anything at all where the
        file cannot be rendered as loading renders it.
        """
        why = self.not_written_to()
        if why is not None:
            pc_logging.error("Not adding '%s' to '%s': %s" % (name, self.name, why))
            return False
        # Wide enough that nothing here is ever folded onto a second line. The
        # default wraps at about 80 columns, which is narrower than a URL and
        # narrower than a sha256 'fileHash' - and a URL split across two lines is
        # both hard to read and easy to break while editing it by hand.
        yaml = round_trip_yaml.editor(width=4096)
        with open(self.config_path, encoding="utf-8") as fp:
            config = yaml.load(fp)
            fp.close()

        # A 'partcad.yaml' holding nothing at all parses as None.
        if config is None:
            config = {}

        kind = next((kind for kind, named in OBJECT_KIND_SECTIONS.items() if named == section), None)
        # What has the name is asked of the file as loading renders it, where
        # a key a template spells is the name it renders to; what is taken out
        # is taken out of the document written back (see 'replacing').
        try:
            rendered = self.config_on_disk(strict=True)
        except ValueError as e:
            pc_logging.error("Not adding the %s '%s' to '%s': %s" % (kind or section, name, self.name, e))
            return False
        conflict = self.declared_conflict(kind or section, name, rendered)
        if conflict is not None and (not replace or not conflict.endswith(REPLACE_HINT)):
            # Without 'replace', anything with the name; with it, a name an
            # alias asks for, which no replacing frees.
            pc_logging.error("Not adding the %s '%s' to '%s': %s" % (kind or section, name, self.name, conflict))
            return False
        if conflict is not None and kind is not None:
            taken_out, why = self.replacing(kind, name, rendered, config)
            if why is not None:
                pc_logging.error("Not adding the %s '%s' to '%s': %s" % (kind, name, self.name, why))
                return False
            for other, other_section in taken_out:
                del config[other_section][name]
                if not config[other_section]:
                    del config[other_section]
                pc_logging.info("Replacing %s '%s' of '%s'" % (object_names.describe(other), name, self.name))

        config_section = config.get(section)
        if config_section is None:
            config_section = {}
        if name in config_section:
            pc_logging.info("Replacing the %s '%s' of '%s'" % (kind or section, name, self.name))
        # A declaration added again is changed into the new one rather than
        # written over: what it says already stays as it is written, comments
        # and all (see 'partcad.yaml_edit').
        from . import yaml_edit

        yaml_edit.replace_entry(config_section, name, obj)
        config[section] = config_section

        with open(self.config_path, "w", encoding="utf-8") as fp:
            yaml.dump(config, fp)
            fp.close()

        return True

    def not_written_to(self) -> typing.Optional[str]:
        """Why nothing may be written into this package's 'partcad.yaml', or None when it may.

        A package loaded at a revision ('//pkg@<sha>', or a package inside one)
        is a commit written out into '~/.partcad/git': a change made there would
        change what that commit is taken to hold for everyone who reads it next.
        Every writer asks this first, so that no path into the file forgets to.
        """
        if self.revision_sha or package_versions.is_versioned(self.name):
            return "it is a revision of its package, which is never written to"
        return None

    def _refuse_if_not_written_to(self, what: str) -> None:
        """Raise ValueError, before anything is changed, where 'not_written_to' has a reason."""
        why = self.not_written_to()
        if why is not None:
            raise ValueError("%s: %s cannot be written: %s" % (self.name, what, why))

    def _load_to_edit(self, what: str):
        """This package's 'partcad.yaml', read to be written back as its author wrote it, and how to write it.

        'ruamel' round-trips the document: the order, the comments and the
        quoting of everything not edited are kept. Refused, with ValueError, for
        a Jinja2 template: what PartCAD reads is the rendered document, and what
        would be edited is the source -- read as YAML, 'width: {{ w }}' is a
        mapping in a mapping, and would be written back as one. 'what' is what
        was going to be written, for that message.
        """
        self._refuse_if_not_written_to(what)
        # Wide enough that nothing is folded onto a second line: see 'add_object_config'.
        yaml = round_trip_yaml.editor(width=4096)
        with open(self.config_path, encoding="utf-8") as fp:
            text = fp.read()
        if any(opening in text for opening in ("{{", "{%", "{#")):
            raise ValueError(
                "'%s' is a Jinja2 template, so %s cannot be written into it without changing what it renders to:"
                " write it by hand" % (self.config_path, what)
            )
        config = yaml.load(text)
        return (config if config is not None else ruamel.yaml.comments.CommentedMap()), yaml

    def _editing(self):
        """One read-edit-write of this package's 'partcad.yaml' at a time: see 'edit_lock'.

        Every method that reads the file to write it back takes it (see
        '_one_edit_at_a_time'): a lock some writers skip is one whose edits
        those writers still drop.
        """
        return edit_lock.editing(self.config_path, self.ctx.user_config.internal_state_dir)

    def _write_edited(
        self, config, yaml, text: typing.Optional[str] = None, only_over: typing.Optional[str] = None
    ) -> bool:
        """Replace this package's 'partcad.yaml' with 'config', once the new one is written in full beside it.

        Opening the file for writing would empty the package's declaration
        before the dump, and a dump that fails then leaves nothing. 'text' is
        'config' dumped already, when the caller has read it back first.

        With 'only_over', the file is replaced only if it still reads as that
        once the new one is written beside it, and False is returned when it
        does not: what a file is put back with after a failure is written over
        the failure's own last write and nothing else (see 'restored_on_failure').
        """
        target = os.path.realpath(self.config_path)
        temporary = "%s.%d.%d.tmp" % (target, os.getpid(), threading.get_ident())
        noting = [guard for guard in getattr(self, "_restoring", ()) if guard.thread == threading.get_ident()]
        if text is None and noting:
            dumped = io.StringIO()
            yaml.dump(config, dumped)
            text = dumped.getvalue()
        if noting:
            # What this write replaces, which a guard has to have known: what
            # the read-modify-write read was the file as it is, and a change
            # saved since the guard last knew it is in what is written now.
            try:
                with open(target, encoding="utf-8") as fp:
                    replaced = fp.read()
            except OSError:
                replaced = None
            for guard in noting:
                guard.replacing(replaced)
        try:
            with open(temporary, "w", encoding="utf-8") as fp:
                if text is None:
                    yaml.dump(config, fp)
                else:
                    fp.write(text)
            with contextlib.suppress(OSError):
                shutil.copymode(target, temporary)
            if only_over is not None:
                try:
                    with open(target, encoding="utf-8") as fp:
                        unchanged = fp.read() == only_over
                except OSError:
                    unchanged = False
                if not unchanged:
                    os.remove(temporary)
                    return False
            os.replace(temporary, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.remove(temporary)
            raise
        for guard in noting:
            guard.written.append(text)
        return True

    @_one_edit_at_a_time
    def edit_package_declaration(self, edit, what: str = "the change", keys=None, read_back=None):
        """Change this package's own declaration -- the top of its 'partcad.yaml' -- as 'edit_object_declaration' changes an object's.

        What a package's own 'requirements:' are written with: 'edit' is handed
        the document's mapping and changes it in place, and 'read_back' is handed
        it as it was, as edited, and as PartCAD reads it out of the text about to
        be written. Refused, with ValueError, for a template, and for a key the
        edit changes that is shared through a YAML anchor.
        """
        config, yaml = self._load_to_edit(what)
        shared = _shared_by_alias(config, config, keys or ())
        if shared is not None:
            raise ValueError(
                "The package '%s' shares %s with another declaration through a YAML anchor or a merge key, so %s"
                " would change both: write it by hand" % (self.name, shared, what)
            )
        before = copy.deepcopy(config) if read_back is not None else None
        result = edit(config)
        text = None
        if read_back is not None:
            from partcad_utils import config_yaml

            written = io.StringIO()
            yaml.dump(config, written)
            text = written.getvalue()
            read_back(before, config, config_yaml.load(text))
        self._write_edited(config, yaml, text)
        return result

    @_one_edit_at_a_time
    def edit_object_declaration(
        self, kind: str, object_name: str, edit, what: str = "the change", keys=None, read_back=None
    ):
        """Change one object's declaration in this package's 'partcad.yaml': 'edit(declaration)', then write it.

        'edit' is handed the object's own mapping, as 'ruamel' read it, and
        changes it in place; whatever it returns is returned. Nothing is
        written when it raises. Refused, with ValueError, for an object this
        file does not declare -- one a plugin supplies, or one another file
        holds -- since there is nowhere here to write it, and for a template
        (see '_load_to_edit').

        And refused for a declaration that shares what the edit changes with
        another one: 'keys' are the keys of the declaration it changes, and a
        mapping or a list under one of them -- or the declaration itself -- that
        the document reaches from more than one place (a YAML anchor and its
        alias, a '<<:' merge) is the other declaration's as well. 'ruamel'
        keeps it one object, so the edit would change both, and write the
        anchor back with the change in it.

        'read_back(before, declaration, read)' is handed the declaration as it
        was, as edited, and as PartCAD reads it out of the text about to be
        written ('config_yaml.load', which is not the YAML 'ruamel' writes), and
        raises to keep the file as it was: what is written is checked as it will
        be read, before it replaces anything.
        """
        section = OBJECT_KIND_SECTIONS.get(kind)
        if section is None:
            raise ValueError("A %s has no declaration of its own to change" % kind)
        config, yaml = self._load_to_edit(what)
        declarations = config.get(section) if isinstance(config, dict) else None
        declaration = declarations.get(object_name) if isinstance(declarations, dict) else None
        if not isinstance(declaration, dict):
            raise ValueError(
                "The %s '%s' is not declared in '%s', so there is nowhere to write %s"
                % (kind, object_name, self.config_path, what)
            )
        shared = _shared_by_alias(config, declaration, keys or ())
        if shared is not None:
            raise ValueError(
                "The %s '%s' shares %s with another declaration through a YAML anchor or a merge key, so %s would"
                " change both: write it by hand" % (kind, object_name, shared, what)
            )
        before = copy.deepcopy(declaration) if read_back is not None else None
        result = edit(declaration)
        text = None
        if read_back is not None:
            from partcad_utils import config_yaml

            written = io.StringIO()
            yaml.dump(config, written)
            text = written.getvalue()
            reread = config_yaml.load(text)
            reread_declarations = reread.get(section) if isinstance(reread, dict) else None
            read_back(
                before,
                declaration,
                reread_declarations.get(object_name) if isinstance(reread_declarations, dict) else None,
            )
        self._write_edited(config, yaml, text)
        return result

    def add_qual_config(
        self, kind: str, object_name: str, subtype: str, name: str, entry: dict, replace: bool = False
    ) -> bool:
        """Write one entry of an object's 'qual:' section into this package's 'partcad.yaml'.

        '<object>.qual.<subtype>.<name>' becomes 'entry': a plugin's check (with
        'path:') or the parameters of a built-in check, which is
        what 'pc qual add' writes (see 'partcad.qual.config'). A 'subtype' of
        'multibody', or of 'sim', is the object's section of that name, beside
        'qual:' rather than in it: '<object>.multibody.<name>'. An entry of that
        name is replaced only when 'replace' says so: a test quietly redefined is
        a different qualification. Refused, with the reason logged and False
        returned, for an entry that is there already, for an object the file
        does not declare -- one a plugin supplies, or one another file holds --
        since there is nowhere here to write it, and for a Jinja2 template.
        """
        from .qual import config as qual_config

        multibody = subtype in (qual_config.MULTIBODY, qual_config.SIM)
        if multibody:
            subtype = qual_config.MULTIBODY
        if subtype not in qual_config.SUBTYPES and not multibody:
            pc_logging.error("'%s' is not a subtype of qualification (%s)" % (subtype, ", ".join(qual_config.SUBTYPES)))
            return False
        if OBJECT_KIND_SECTIONS.get(kind) is None:
            pc_logging.error("A %s does not declare 'qual:'" % kind)
            return False

        def strings(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    yield key
                    yield from strings(item)
            elif isinstance(value, (list, tuple)):
                for item in value:
                    yield from strings(item)
            else:
                yield value

        from .requirements_edit import EditError, quoted, refuse_template_text

        try:
            for text in strings({name: entry}):
                refuse_template_text(text)
            entry = quoted(entry)
        except EditError as e:
            pc_logging.error(str(e))
            return False

        def add(declaration):
            if multibody:
                qual = declaration
                # One stated in an older spelling is moved, not stated twice.
                section = declaration.get(qual_config.SECTION)
                for holder, key in ((section, qual_config.SIM), (declaration, qual_config.SIMULATE)):
                    older = holder.get(key) if isinstance(holder, dict) else None
                    if not isinstance(older, dict) or name not in older:
                        continue
                    if not replace:
                        raise ValueError("'%s' is declared already: say '--replace' to replace it" % name)
                    del older[name]
                    if not older:
                        del holder[key]
                if isinstance(section, dict) and not section:
                    del declaration[qual_config.SECTION]
            else:
                qual = declaration.get(qual_config.SECTION)
            if not isinstance(qual, dict):
                qual = ruamel.yaml.comments.CommentedMap()
                declaration[qual_config.SECTION] = qual
            entries = qual.get(subtype)
            if not isinstance(entries, dict):
                entries = ruamel.yaml.comments.CommentedMap()
                qual[subtype] = entries
            if name in entries and not replace:
                raise ValueError(
                    "'%s%s: %s' is declared already: say '--replace' to replace it"
                    % ("" if multibody else "%s: " % qual_config.SECTION, subtype, name)
                )
            # Replaced in place, so that what is said the same way keeps its comments.
            from . import yaml_edit

            yaml_edit.replace_entry(entries, name, entry)

        try:
            keys = (
                (qual_config.SECTION, qual_config.MULTIBODY, qual_config.SIMULATE)
                if multibody
                else (qual_config.SECTION,)
            )
            self.edit_object_declaration(kind, object_name, add, "its qualification", keys=keys)
        except ValueError as e:
            pc_logging.error(str(e))
            return False
        return True

    @_one_edit_at_a_time
    def set_machine_settings(self, part_name: str, machine: str, values: dict) -> None:
        """Write settings of one machine into a part's 'manufacturing:' section of this package's 'partcad.yaml'.

        '<part>.manufacturing.<machine>.<key>' becomes each value of 'values', and
        one that is None is taken out - what the Digital Thread's CAM tab saves
        (see 'partcad.cam_view'). The section and the machine's subsection are
        made where the part has none; everything else in the file - the other
        settings, the order, the comments - is kept as its author wrote it, which
        is what 'ruamel' round-trips. An axis written or taken out under one of its
        two spellings ('toolAxis:', 'along:') takes the other out.

        The file is replaced only once the new one is written in full, beside it:
        opening it for writing would empty the package's declaration before the
        dump, and a dump that fails then leaves nothing.

        Raises:
            ValueError: the part is not declared in this file - one a plugin
                supplies, or one another file holds - so there is nowhere here to
                write it; or the file is a Jinja2 template, which is not the
                document PartCAD reads until it is rendered.
        """
        config, yaml = self._load_to_edit(
            "the settings of '%s' (under the part's 'manufacturing: %s:')" % (part_name, machine)
        )
        parts = config.get("parts") if isinstance(config, dict) else None
        declaration = parts.get(part_name) if isinstance(parts, dict) else None
        if not isinstance(declaration, dict):
            raise ValueError(
                "The part '%s' is not declared in '%s', so there is nowhere to write its settings"
                % (part_name, self.config_path)
            )
        section = declaration.get("manufacturing")
        if not isinstance(section, dict):
            section = ruamel.yaml.comments.CommentedMap()
            declaration["manufacturing"] = section
        settings = section.get(machine)
        created = not isinstance(settings, dict)
        if created:
            settings = ruamel.yaml.comments.CommentedMap()
            section[machine] = settings
        for key, value in values.items():
            if key in ("toolAxis", "along"):
                # One axis, two spellings: written or taken out, the other goes.
                settings.pop("along" if key == "toolAxis" else "toolAxis", None)
            if value is None:
                settings.pop(key, None)
                continue
            settings[key] = value
        if created and not settings:
            # Nothing to say: a machine named with no settings is a machine the
            # part now says it is made on, which saving defaults did not ask for.
            del section[machine]
            if not section:
                del declaration["manufacturing"]
        self._write_edited(config, yaml)

    @_one_edit_at_a_time
    def add_comment(
        self, kind: Optional[str], object_name: Optional[str], entry: dict, thread=None, answering=None
    ) -> int:
        """Write one comment into this package's 'partcad.yaml': a new thread, or a reply to thread 'thread'.

        'kind' and 'object_name' name the declaration the comment is about, and
        both None the package itself: its top-level 'comments:'. 'entry' is the
        comment as 'partcad_utils.comments.entry' makes it, and 'thread' the
        index of the thread it answers in that declaration's list, or None to
        start a thread of its own at the end of it. Answers the index of the
        thread the comment is now in. A reply that says nothing of what it is
        about is about what its thread is, and is written so: 'entry' gains the
        thread's 'ref'.

        'answering' is the first comment of the thread the reply was written
        to, as it was read ('name', 'date' and 'text'): a thread is named by its
        position, and a thread removed before it since moves every one after it
        up, so a reply is written only where its thread still starts with that.

        A declaration written in its short form ('bolt: //pub/std:bolt', 'red:
        "#C91A09"') is written out as the mapping it stands for first, since a
        string has nowhere to keep a comment (see 'SHORT_FORMS'); an empty one
        ('bracket:') becomes a mapping as well. Everything else in the file is
        kept as its author wrote it, which is what 'ruamel' round-trips, and a
        comment of more than one line is written as a literal block ('|-'), the
        way somebody writing Markdown by hand would.

        Raises:
            ValueError: the object is not declared in this file -- one a plugin
                supplies, or one another file holds -- so there is nowhere here
                to write it; the file is a Jinja2 template, which is not the
                document PartCAD reads until it is rendered; or there is no
                thread 'thread' to answer, or it is no longer the thread
                'answering' says; the comment holds text the file would render
                as a template ('{{'); or the declaration, or its 'comments:', is
                shared with another through a YAML anchor or a merge key.
        """
        from ruamel.yaml.comments import CommentedMap, CommentedSeq

        from partcad_utils import comments as pc_comments
        from partcad_utils import config_yaml

        from .requirements_edit import refuse_template_text

        what = "the package '%s'" % self.name if kind is None else "%s '%s'" % (kind, object_name)
        # A comment is written into a file that is read as a Jinja2 template:
        # '{{' in one would be rendered rather than read, and the file it is in
        # one no edit writes into again.
        for value in entry.values():
            for text in value if isinstance(value, list) else [value]:
                refuse_template_text(text)
        # Refused for a Jinja2 template, as every edit is: what would be edited
        # is the template, and what PartCAD reads is what it renders to.
        config, yaml = self._load_to_edit("a comment on %s" % what)
        if not isinstance(config, dict):
            raise ValueError("'%s' is not a mapping, so there is nowhere in it to write a comment" % self.config_path)

        if kind is None:
            declaration = config
        else:
            section = OBJECT_KIND_SECTIONS.get(kind)
            if section is None:
                raise ValueError("A %s is not declared in a package, so it carries no comments" % kind)
            declarations = config.get(section)
            if not isinstance(declarations, dict) or object_name not in declarations:
                raise ValueError(
                    "The %s '%s' is not declared in '%s', so there is nowhere to write a comment on it"
                    % (kind, object_name, self.config_path)
                )
            declaration = declarations[object_name]
            if not isinstance(declaration, dict):
                declaration = self._expanded_short_form(kind, declaration)
                declarations[object_name] = declaration
        # 'ruamel' keeps what an anchor and its alias name as one object, so a
        # comment written into it would be written on every declaration that
        # names it, and into the anchor as well.
        shared = _shared_by_alias(config, declaration, (pc_comments.KEY,))
        if shared is not None:
            raise ValueError(
                "%s shares %s with another declaration through a YAML anchor or a merge key, so a comment written"
                " on it would be written on both: write it by hand" % (what[0].upper() + what[1:], shared)
            )

        threads = declaration.get(pc_comments.KEY)
        if threads is None:
            threads = CommentedSeq()
            declaration[pc_comments.KEY] = threads
        elif not isinstance(threads, list):
            raise ValueError(
                "The 'comments:' of %s in '%s' is not a list of threads, so a comment cannot be added to it"
                % (what, self.config_path)
            )

        written = CommentedMap()
        for key, value in entry.items():
            if key == "attachments":
                value = CommentedSeq(_as_read(item) for item in value)
            else:
                value = _as_read(value)
            written[key] = value

        if thread is None:
            threads.append(CommentedSeq([written]))
            index = len(threads) - 1
        else:
            if isinstance(thread, bool) or not isinstance(thread, int) or not 0 <= thread < len(threads):
                raise ValueError(
                    "%s has %d thread(s) of comments, so there is no thread %r to answer"
                    % (what[0].upper() + what[1:], len(threads), thread)
                )
            replies = threads[thread]
            if not isinstance(replies, list):
                raise ValueError("Thread %d of the comments on %s is not a list of comments" % (thread, what))
            if answering is not None:
                first = (pc_comments.normalized_entry(replies[0]) if replies else None) or {}
                if any(first.get(key) != answering.get(key) for key in ("name", "date", "text")):
                    raise ValueError(
                        "Thread %d of the comments on %s is no longer the thread that was answered -- the comments"
                        " were changed since they were read: read them again, and answer the thread there"
                        % (thread, what)
                    )
            about = pc_comments.thread_ref(replies)
            if about is not None and "ref" not in written:
                # A reply is about what its thread is about, and says so, as the
                # 3D view's replies do: 'pc comment add --reply' need not repeat it.
                written.insert(0, "ref", about)
                entry["ref"] = about
            replies.append(written)
            index = thread

        # Read back as PartCAD reads it before it replaces anything: 'ruamel'
        # writes YAML 1.2 and PartCAD reads YAML 1.1, and a comment that came
        # back as something else than what was written is not written at all.
        dumped = io.StringIO()
        yaml.dump(config, dumped)
        text = dumped.getvalue()
        reread = config_yaml.load(text)
        if kind is not None:
            reread = (reread.get(OBJECT_KIND_SECTIONS[kind]) or {}).get(object_name)
        threads_read = pc_comments.threads(reread)
        comment_read = threads_read[index][-1] if index < len(threads_read) and threads_read[index] else None
        if comment_read != pc_comments.normalized_entry(dict(written)):
            raise ValueError(
                "The comment on %s would not read back as it was written, so nothing was written: %r"
                % (what, comment_read)
            )
        self._write_edited(config, yaml, text)
        return index

    # What a declaration written as a string stands for, by kind, so that it can
    # be written out as the mapping it is before a key is added to it: the same
    # expansion each kind's configuration makes as it is read ('PartConfiguration',
    # 'InterfaceConfiguration', 'cmf.normalize', 'MaterialConfiguration',
    # 'SoftwareConfiguration').
    SHORT_FORMS = {
        "part": lambda value: {"type": "alias", "source": value},
        "assembly": lambda value: {"type": "alias", "source": value},
        "scene": lambda value: {"type": "alias", "source": value},
        "sketch": lambda value: {"type": "alias", "source": value},
        "interface": lambda value: {"alias": value},
        "software": lambda value: {"path": value},
        "color": lambda value: {"display": value},
        "material": lambda value: {"full": value},
        "finish": lambda value: {"desc": value},
    }

    def _expanded_short_form(self, kind: str, declaration):
        """A declaration as the mapping it stands for: see 'SHORT_FORMS'."""
        from ruamel.yaml.comments import CommentedMap

        expanded = CommentedMap()
        if declaration is None:
            return expanded
        expand = self.SHORT_FORMS.get(kind)
        if expand is None:
            raise ValueError("A %s is declared as a mapping, and this one is %r" % (kind, declaration))
        expanded.update(expand(declaration))
        return expanded

    def add_sketch(self, kind: str, path: str, config={}, replace: bool = False) -> bool:
        pc_logging.info("Adding the sketch %s of type %s" % (self.rel_path(path), kind))
        return self._add_component(
            kind,
            path,
            "sketches",
            SECTION_EXTENSIONS["sketches"],
            config,
            replace=replace,
        )

    def add_part(self, kind: str, path: str, config={}, replace: bool = False) -> bool:
        pc_logging.info("Adding the part %s of type %s" % (self.rel_path(path), kind))
        return self._add_component(
            kind,
            path,
            "parts",
            SECTION_EXTENSIONS["parts"],
            config,
            replace=replace,
        )

    def add_software(self, path: str, config={}, replace: bool = False) -> bool:
        """Declare a file of this package as software of it.

        No 'kind' argument: 'raw' is the only type there is, and the types that
        will join it name a flashing procedure rather than a file format. No
        extension either - a firmware image is as likely to be a '.img' or
        nothing at all as a '.bin' - so the path is recorded whole and the name
        is its stem.
        """
        pc_logging.info("Adding the software %s" % self.rel_path(path))
        valid, rel_path, _ = self._validate_path(path, None)
        if not valid:
            return False
        # '_validate_path' answers where the path is, not what it is, and a
        # directory is inside the package like any file. Software is always a
        # file, so one written here would be refused by 'SoftwareFactoryFile' on
        # the next load -- a declaration that never had a chance, reported far
        # from the command that wrote it.
        if not os.path.isfile(os.path.join(self.config_dir, rel_path)):
            pc_logging.error("Software must be a file: %s" % self.rel_path(path))
            return False
        name = os.path.splitext(os.path.basename(rel_path))[0]
        return self.add_object_config("software", name, {**config, "path": rel_path}, replace=replace)

    def add_assembly(self, kind: str, path: str, config={}, replace: bool = False) -> bool:
        pc_logging.info("Adding the assembly %s of type %s" % (self.rel_path(path), kind))
        return self._add_component(
            kind,
            path,
            "assemblies",
            SECTION_EXTENSIONS["assemblies"],
            config,
            replace=replace,
        )

    def add_scene(self, kind: str, path: str, config={}, replace: bool = False) -> bool:
        pc_logging.info("Adding the scene %s of type %s" % (self.rel_path(path), kind))
        ext_by_kind = {}
        return self._add_component(
            kind,
            path,
            "scenes",
            ext_by_kind,
            config,
            replace=replace,
        )

    @contextlib.contextmanager
    def restored_on_failure(self):
        """Put this package's 'partcad.yaml' back as it was when what is done inside raises.

        What a conversion is done in: it writes the object's declaration more
        than once on the way (an alias is first made a copy of what it points
        at), and one that fails half way should not leave the object as neither.
        The files it wrote beside it are left; nothing reads them.

        Only what it wrote is taken back. One that fails before writing has
        nothing to take back, and a file changed by anything else while it ran
        -- saved from an editor while it rendered -- is left as it is, with a
        warning saying so: putting the file back as it was would lose that
        change. That is a change saved since its last write, and also one saved
        before any of its writes, which read the file as it was then and wrote
        the change back with its own.

        The file is read once more just before it is put back, after what puts
        it back is written beside it, so a change saved while that is written is
        left too. One saved between that read and the replace is still lost: no
        file system PartCAD runs on replaces a file only if it reads as expected,
        so that window is narrowed, not closed.
        """
        try:
            with open(self.config_path, encoding="utf-8") as fp:
                before = fp.read()
        except OSError:
            before = None
        guard = _Restoring(before)
        self._restoring.append(guard)
        try:
            yield
        except BaseException:
            self._restoring.remove(guard)
            written = guard.written
            if before is not None and written:
                with self._editing():
                    try:
                        with open(self.config_path, encoding="utf-8") as fp:
                            now = fp.read()
                    except OSError:
                        now = None
                    restored = (
                        now == written[-1] and not guard.overtaken and self._write_edited(None, None, before, now)
                    )
                    if not restored and now != before:
                        pc_logging.warning(
                            "'%s' changed while a conversion that failed was writing it, so it is left as it is"
                            " rather than put back as it was before the conversion: check what the conversion left"
                            " in it" % self.config_path
                        )
            raise
        else:
            self._restoring.remove(guard)

    def set_part_config(self, part_name, part_config):
        """Write 'part_config' as the part's declaration: see 'replace_object_declaration'."""
        self.replace_object_declaration("part", part_name, part_config)

    @_one_edit_at_a_time
    def update_part_config(self, part_name, part_config_update: dict[str, typing.Any]):
        """Set the keys of 'part_config_update' in the part's declaration, and delete those it sets to None.

        Every other key, and every comment, stays as it is written (see
        'partcad.yaml_edit').
        """
        from . import yaml_edit

        pc_logging.debug("Updating part config: %s: %s" % (part_name, part_config_update))
        config, yaml = self._load_to_edit("the part '%s'" % part_name)
        parts = config.get("parts") if isinstance(config, dict) else None
        declaration = parts.get(part_name) if isinstance(parts, dict) else None
        if not isinstance(declaration, dict):
            return
        self._refuse_shared(config, "part", part_name, declaration, part_config_update)
        for key, value in part_config_update.items():
            if value is not None:
                yaml_edit.set_value(declaration, key, value)
            elif key in declaration:
                yaml_edit.delete(declaration, key)
        self._write_edited(config, yaml)

    def _refuse_shared(self, config, kind: str, object_name: str, declaration, keys) -> None:
        """Refuse, with ValueError, to change what 'declaration' shares with another one through a YAML anchor."""
        shared = _shared_by_alias(config, declaration, keys or ())
        if shared is not None:
            raise ValueError(
                "The %s '%s' shares %s with another declaration through a YAML anchor or a merge key, so writing"
                " it would change both: write it by hand" % (kind, object_name, shared)
            )

    def declared_default(self, kind: str, key: str):
        """What a declaration of a 'kind' in this package is read as saying of 'key' when it says nothing.

        Only the keys normalizing a declaration adds to it are answered; None
        for any other. 'manufacturable' is what the package says of what it
        produces, and a scene is no product unless it says so.
        """
        if key == "manufacturable":
            return False if kind == "scene" else bool(self.is_manufacturable)
        return None

    def _as_declared(self, kind: str, written, declaration: dict) -> dict:
        """'declaration', as normalized, in the terms of the declaration 'written' that it replaces.

        What PartCAD derives is left out (the name, the reference an alias
        resolved to), and so is a value normalizing filled in -- 'manufacturable'
        as the package says it -- unless 'written' states it. A parameter that
        means what it was written as is that very value, so it is left as
        written; any other is written in the shortest form that reads back as
        it ('serialize.compact_parameter').
        """
        from partcad_utils.parameters import normalize_parameters

        from . import serialize, yaml_edit

        written = written if isinstance(written, dict) else {}
        result = {key: value for key, value in declaration.items() if key not in serialize.DERIVED_KEYS}
        for key in ("manufacturable",):
            if key in result and key not in written and yaml_edit.equal(result[key], self.declared_default(kind, key)):
                del result[key]
        parameters = result.get("parameters")
        if isinstance(parameters, dict) and kind != "interface":
            # What it is declared with, not what this process built it with: an
            # override from the user's configuration is theirs, not the package's.
            parameters = pc_parameters.as_declared(parameters)
            written_parameters = written.get("parameters")
            old = written_parameters if isinstance(written_parameters, dict) else {}
            compacted = {}
            for name, value in parameters.items():
                if name in old:
                    probe_old, probe_new = {"p": copy.deepcopy(old[name])}, {"p": copy.deepcopy(value)}
                    normalize_parameters(probe_old)
                    normalize_parameters(probe_new)
                    if yaml_edit.equal(probe_old, probe_new):
                        compacted[name] = old[name]
                        continue
                compacted[name] = serialize.compact_parameter(value)
            result["parameters"] = compacted
        if isinstance(result.get("offset"), list):
            offset = ruamel.yaml.comments.CommentedSeq(result["offset"])
            offset.fa.set_flow_style()
            result["offset"] = offset
        return result

    @_one_edit_at_a_time
    def replace_object_declaration(self, kind: str, object_name: str, declaration: dict, what=None) -> None:
        """Make the declaration of the 'kind' 'object_name' in this package's 'partcad.yaml' say 'declaration'.

        What a conversion writes an object's new declaration with. 'declaration'
        may be a normalized one: what normalizing added is not written
        ('_as_declared'). The declaration already in the file is changed into it
        in place rather than written over (see 'partcad.yaml_edit'): a key that
        says the same is left as written, comments and quoting included, and so
        is everything else in the file. Refused, with ValueError, for a package
        that is not written to, a template (see '_load_to_edit'), and a
        declaration that shares what would change with another one through a
        YAML anchor.
        """
        from . import yaml_edit

        section = OBJECT_KIND_SECTIONS.get(kind)
        if section is None:
            raise ValueError("A %s has no declaration of its own to write" % kind)
        config, yaml = self._load_to_edit(what or "the %s '%s'" % (kind, object_name))
        declarations = config.get(section)
        if not isinstance(declarations, dict):
            declarations = ruamel.yaml.comments.CommentedMap()
            config[section] = declarations
        written = declarations.get(object_name)
        if isinstance(written, dict):
            self._refuse_shared(config, kind, object_name, written, set(written) | set(declaration))
        yaml_edit.replace_entry(declarations, object_name, self._as_declared(kind, written, declaration))
        self._write_edited(config, yaml)

    async def _run_test_async(
        self,
        ctx: Context,
        tests: typing.Optional[list],
        use_wrapper: bool = False,
        fast_only: bool = False,
        subtypes=None,
        prefix=None,
        test_ctx=None,
        recorder=None,
    ) -> bool:
        """Qualify every object of this package: the built-in checks 'tests', and what each object declares.

        'subtypes' are the subtypes of qualification asked for (all of them for
        none), which is also which of the checks plugins supply that an object
        declares are asked of it ('partcad.qual.registry.for_shape'), and
        'prefix' the start of the name of the ones asked for ('-f'), and
        'test_ctx' what every check of a shape is handed beside it (see
        'Qualification.IMPL_PARAMS').

        'recorder' is the 'partcad.qual.receipt.Recorder' of a run that leaves a
        receipt: every verdict reached here is noted on it, with what could not
        be made and what was wrong with the package as a whole.

        A run that asks the 'requirements' check holds the package to its own
        'requirements:' as well -- the yes-or-no ones it says of every part it
        declares -- and records that as the package's own check.

        A package that did not load as it is declared does not qualify, whatever
        was asked: a declaration it refused or could not make, which nothing was
        asked of, and a mating its own 'mates:' section asked for and could not
        have (see '_unmade_objects'). Each is said here as a qualification failure,
        and again on every run: it was said as the package loaded, and a warm
        daemon loaded it for an earlier command.
        """
        from .qual import receipt as qual_receipt
        from .qual import registry as qual_registry
        from .qual.basic import requirements as requirements_check
        from .qual.qualification import Qualification

        if tests is None:
            tests = qual_registry.select(ctx.get_all_tests(), subtypes, prefix)

        tasks = []
        # Not of a package excluded by 'unless', which serves nothing to hold to them.
        if qual_registry.asks(tests, requirements_check.NAME) and not self.skipped:
            tasks.append(asyncio.create_task(self._test_requirements_async(ctx, recorder)))
        test_method = "test_log_wrapper" if use_wrapper else "test_cached"
        # Declared, and not made when asked for: (kind, name) -> why.
        unmade = {}

        def get_objects(kind, config_dict, getter):
            # Over a copy of the names: asking for an object normalizes its
            # declaration, and one refused there (a default outside its own
            # bounds) is dropped from 'config_dict' as it is asked for.
            for name in list(config_dict):
                obj = getter(name)
                if obj is None:
                    # Nothing can be asked of what was not made. A type PartCAD
                    # retired is nobody's to fix, and is passed over with the
                    # warning every command gives it.
                    if not self.is_retired_object(kind, name):
                        unmade[(kind, name)] = self.get_broken_object_reason(kind, name) or "it could not be made"
                    continue
                # Skip testing objects that are not finalized, and say so (an
                # interface has no such attribute, and is always tested).
                if not _leaves_out_unfinalized(obj):
                    if fast_only and fast_only_mod.leaves_out(obj):
                        continue
                    yield obj

        # An interface has no geometry for a check to look at: qualifying it is
        # building it ('Interface.test'), which is what the 'cad' check asks of
        # a shape, and is asked when that check is (see 'asks_interfaces').
        # Under the same log wrapper as a shape. Looked up either way, so that
        # one that could not be made is found.
        interfaces = list(get_objects("interface", self.interface_configs, self.get_interface))
        if qual_registry.asks_interfaces(tests):
            interface_method = "test_log_wrapper_async" if use_wrapper else "test_async"
            tasks.extend(
                asyncio.create_task(
                    qual_receipt.recorded_interface_async(recorder, obj, getattr(obj, interface_method)(ctx, tests))
                )
                for obj in interfaces
            )

        for kind, config_dict, getter in [
            ("sketch", self.sketch_configs, self.get_sketch),
            ("part", self.part_configs, self.get_part),
            ("assembly", self.assembly_configs, self.get_assembly),
            ("scene", self.scene_configs, self.get_scene),
        ]:
            # Each check is handed the built-in list as what "the suite" is,
            # and is asked of the object beside the checks it declares itself.
            tasks.extend(
                asyncio.create_task(
                    qual_receipt.recorded_async(recorder, t, obj, getattr(t, test_method)(tests, ctx, obj, shared))
                )
                for obj in get_objects(kind, config_dict, getter)
                for shared in [Qualification.of_one_object({**(test_ctx or {}), Qualification.FAST_ONLY: fast_only})]
                for t in qual_registry.for_shape(tests, obj, subtypes, prefix)
            )

        unmade_objects = self._unmade_objects(unmade)
        problems = [
            "%s:%s: the %s was not made, so nothing was asked of it: %s" % (self.name, name, kind, reason)
            for (kind, name), reason in unmade_objects
        ] + ["%s: mates: %s" % (self.name, problem) for problem in self.mate_problems]
        for problem in problems:
            pc_logging.error("Qualification failed: %s" % problem)
        if recorder is not None and not self.skipped:
            # A declaration refused for a name another object of the package
            # has is not that object: the receipt's entry under the name is the
            # one the package serves, and the refusal is the package's problem.
            served = {
                "interface": self.interface_configs,
                "sketch": self.sketch_configs,
                "part": self.part_configs,
                "assembly": self.assembly_configs,
                "scene": self.scene_configs,
            }
            refused = []
            for (kind, name), _reason in unmade_objects:
                # Declared under the name, or claimed by another's 'aliases:'.
                if any(
                    name in (configs or {}) or self.alias_declared_by(other, name) is not None
                    for other, configs in served.items()
                    if other != kind
                ):
                    refused.append("%s: declared again, as a %s, and refused" % (name, kind))
                else:
                    recorder.unmade(self, kind, name)
            # What was wrong with the package as a whole, in words that are the
            # same wherever it is qualified: a reason an object was not made can
            # name a file by where it is on this machine, and is not written.
            recorder.walked(self, refused + ["mates: %s" % problem for problem in self.mate_problems])

        return all(await asyncio.gather(*tasks)) and not problems

    async def _test_requirements_async(self, ctx: Context, recorder=None) -> bool:
        """The package's own 'requirements:' (see 'qual.basic.requirements.package_report_async'): whether it meets them."""
        from .qual.basic import requirements as requirements_check

        report = await requirements_check.package_report_async(ctx, self)
        if report is None:
            return True
        if recorder is not None:
            recorder.record_package(self, requirements_check.NAME, requirements_check.verdict_of(report))
        return not report.failed

    def _unmade_objects(self, unmade: dict) -> list:
        """What this package declares and does not serve, as ((kind, name), reason), by name.

        A declaration refused as the package loaded -- a name another kind of
        object of the package has, parameters that do not hold their own
        bounds, a shared parameter the package's declarations disagree about --
        is dropped from what the package serves, so nothing asks for it again,
        and nothing said so after the load. 'unmade' is what a run asked for and
        could not have made, as {(kind, name): reason}.
        """
        found = dict(unmade)
        for kind, refused in self._refused_names.items():
            for name, reason in refused.items():
                found.setdefault((kind, name), reason)
        return sorted(found.items(), key=lambda item: (item[0][1], item[0][0]))

    async def test_async(self, ctx: Context, tests=None, fast_only: bool = False, subtypes=None, prefix=None) -> bool:
        return await self._run_test_async(
            ctx, tests, use_wrapper=False, fast_only=fast_only, subtypes=subtypes, prefix=prefix
        )

    def test(self, ctx: Context, tests=None, fast_only: bool = False, subtypes=None, prefix=None) -> bool:
        return asyncio.run(self.test_async(ctx, tests, fast_only=fast_only, subtypes=subtypes, prefix=prefix))

    async def test_log_wrapper_async(
        self,
        ctx: Context,
        tests=None,
        fast_only: bool = False,
        subtypes=None,
        prefix=None,
        test_ctx=None,
        recorder=None,
    ) -> bool:
        return await self._run_test_async(
            ctx,
            tests,
            use_wrapper=True,
            fast_only=fast_only,
            subtypes=subtypes,
            prefix=prefix,
            test_ctx=test_ctx,
            recorder=recorder,
        )

    def test_log_wrapper(self, ctx: Context, tests=None, fast_only: bool = False, subtypes=None, prefix=None) -> bool:
        return asyncio.run(
            self.test_log_wrapper_async(ctx, tests, fast_only=fast_only, subtypes=subtypes, prefix=prefix)
        )

    def _output_cfg(self, shape: Shape, options_project=None, verb=None) -> dict:
        """Which output file types are configured for a shape, and how.

        Used to decide what a package produces, not how: it is the union of the
        'export:' and 'render:' sections of the package (and of the package the
        options were asked to come from), overlaid with the shape's own. The
        options each type ends up with are resolved per type and per format in
        'Shape.output_getopts()'.

        'render:' is read before 'export:', the same order the option resolution
        uses, so that a package which configured an export format under the old
        section and then moved it gets the newer answer. The merge itself is
        'render_cfg_merge', not 'output.merge': what this is read for is
        'exclude', and a shape's exclusions have always added to its package's
        rather than replacing them.

        Under a verb, a type that is both ('output.BOTH') is configured by that
        verb's section alone, 'exclude' included: 'render: dxf: {exclude:
        [parts]}' says nothing about which objects 'pc design export -t dxf'
        writes. With no verb both sections are read, as they always were.
        """
        cfg = {}
        for config_obj in [p.config_obj for p in (options_project, self) if p is not None] + [shape.config]:
            for section in output.config_sections(output.EXPORT):
                section_obj = config_obj.get(section)
                if isinstance(section_obj, dict):
                    if verb is not None and section != verb:
                        section_obj = {name: value for name, value in section_obj.items() if name not in output.BOTH}
                    cfg = render_cfg_merge(cfg, copy.deepcopy(section_obj))
        return cfg

    async def render_async(
        self,
        sketches: Optional[List] = None,
        interfaces: Optional[List] = None,
        parts: Optional[List] = None,
        assemblies: Optional[List] = None,
        format: Optional[str] = None,
        output_dir: typing.Union[str, Path, None] = None,
        options_package: Optional[str] = None,
        ignore_manufacturability: bool = False,
        scenes: Optional[List] = None,
        overlay=None,
        render_opts: Optional[dict] = None,
        fast_only: bool = False,
        link_filter=None,
        compound: bool = False,
        verb: Optional[str] = None,
        section=None,
        tally: Optional[output.VerbTally] = None,
        as_export: bool = False,
        readmes: bool = True,
    ):
        """Write out the files this package's objects are configured to produce.

        'link_filter' is a 'partcad_utils.assy_filter.Filter': the links of an
        assembly or a scene to keep, so that what is written is a subset of one
        object rather than the whole of it (``pc render --filter``). One run's
        answer, overriding the ``filter:`` a file type declares -- which is the
        other way to ask for the same thing, per file type and permanently (see
        'output.Implementation.link_filter'). Either way it reaches the
        documents generated from an assembly as well as the files the shapes
        themselves are written to, so that a filtered bill of materials lists
        what the filtered object is made of.

        'compound' writes every assembly and scene as its compound - one part,
        rather than the tree of what it places (``pc export --compound``; see
        'partcad.assembly_compound'). It reaches the files the shapes are
        written to and not the documents: a bill of materials or an instruction
        book is an account of what an assembly is made of, which its compound
        no longer says.

        'verb' is which of the two commands asked, 'export' or 'render'
        ('pc design export', 'pc design render'), and decides what a run that
        names no file type writes: the declared file types of that verb
        ('output.type_section'), and for 'render' the documents too - a
        README, an instruction book. None is both, which is what 'pc render'
        and 'pc export' have always written, and still do. A run that names a
        file type writes it for every object it is a file type of that verb
        for, which is each object's own layers' to say: a package may declare
        the 'foo' another package's object writes as an export a render of its
        own, and only the objects whose 'foo' is of that verb are written.

        'tally', a 'output.VerbTally', is told what was written, with what each
        file type's script reads, and what was passed over as the other verb's,
        object by object: whether to refuse a run nothing of was the verb's, and
        what to say of the rest, is the caller's, who has seen every package.

        'section' cuts every shape by a box before it is written (``pc design
        render --section``; see 'partcad.shape_section'), as the IDE's 2D tab
        asks of one. It reaches the files the shapes are written to and not the
        documents, for the reason 'compound' does not.

        'as_export' is what 'pc export' asks (decided by the owner on
        2026-12-15): with no verb, so the same objects and file types as
        'pc render', but each written as the object's data and none with the
        credit line (see 'Shape.render_async').

        Naming objects asks for those objects, and every one of them that ends
        up with no file at all is reported, with the reason: asked for by name,
        nothing is passed over in silence. Naming none asks for whatever the
        package produces, which leaves out what is not finalized (see
        '_unfinalized_reason') -- and says so, the way '--fast-only' does.
        """
        # Read before the enumeration below turns "nothing named" into "all of them".
        asked = _named_objects(sketches, interfaces, parts, assemblies, scenes)
        with pc_logging.Action("RenderPkg", self.name):
            # A skipped package has nothing to render, and must not be asked to:
            # its declarations are still in 'config_obj' (nothing rewrites the
            # file), so enumerating them would resolve every one of them to None
            # and fail the whole render with an 'EmptyShapesError'.
            if self.skipped:
                # Said here as well as when the package was loaded: a warm
                # daemon loaded it for some earlier request, so that line is
                # not in the log of the one that named the object. Not an error,
                # for the reason the exclusion never is (see 'get_skipped_object_clause').
                for kind, name in asked:
                    pc_logging.info(
                        "Nothing is written for the %s '%s:%s': its package is excluded by 'unless' (%s)"
                        % (kind, self.name, name, self.skipped_by)
                    )
                return

            # Nor does a package whose 'partcad.yaml' could not be read - above
            # all one where there is none: 'pc design render' run in a directory that is
            # no package wrote a README of nothing there, over whatever README
            # the directory had. Nothing at all is written for it.
            if self.broken:
                pc_logging.error("Nothing is written for '%s': its 'partcad.yaml' could not be read" % self.name)
                return

            options_project = self.ctx.get_project(options_package) if options_package else None
            if options_package and options_project is None:
                pc_logging.error("The options package is not found: %s" % options_package)
                return

            # The package's own 'render:' section, which is what the documents
            # below (README, assembly readme, instruction book) are configured
            # by. The per-shape output configuration is resolved separately, by
            # '_output_cfg()', because it also has to take 'export:' and the
            # options package into account.
            render = self.config_obj.get("render") or {}
            shapes: List[Shape] = await self._enumerate_shapes_async(sketches, interfaces, parts, assemblies, scenes)

            if None in shapes:
                raise EmptyShapesError

            if fast_only:
                # Before anything is produced, so that an assembly left out
                # gets neither its files nor its documents: an instruction book
                # is illustrated with the assembly, which is building it.
                shapes = fast_only_mod.without_slow(shapes)

            if not asked:
                # The same place and the same reason as '--fast-only' above.
                # Only a run over the whole package: an object that is named is
                # asked for, and written whatever this would say of it. The
                # KiCad board 'pc render -t png Arduino_Nano' names used to be
                # left out of its own request without a word, the command
                # ending well with no file written.
                shapes = [shape for shape in shapes if not _leaves_out_unfinalized(shape, "name it to have it written")]

            # The objects that were named and are written as no file type at
            # all, with the configuration that decided it: each is reported
            # once the documents below have had their turn, since a document
            # may be what was asked for ('pc render -t readme -a widget').
            unwritten = []
            # The objects a document was written of, as (kind, name).
            documented = set()

            # The merged output configuration of each shape, kept for the
            # document pass below: that is where a 'filter:' declared on a
            # 'readme'/'pdf'/'html' file type is read from, and resolving the
            # layering twice would be two answers to one question.
            configured = {}

            tasks = []
            # Every file type that has a built-in implementation, plus any the
            # packages involved implement themselves.
            output_formats = output.all_formats(self.ctx)

            # Only the objects the package declares. Building the assemblies
            # below may materialize more parts - a URDF's links become the parts
            # '<assembly>/<link>' - but the package declares no such part: it
            # exists once that assembly has been built, so enumerating them
            # would mean building every assembly here before anything is
            # rendered. They stay reachable and exportable by name, and one
            # named that way lands in a sub-directory of its own (see
            # 'output.name_to_path()'); they are simply not part of a bulk
            # render.
            # A file type named by its full path is not one of the types this
            # package could have enumerated: it lives in another package, which
            # is the whole reason for spelling it that way. So it is rendered as
            # asked rather than looked for in the list below - there is nothing
            # to look for, and filtering it out is how 'pc export -t
            # sim-gazebo:world' came to succeed while writing nothing.
            named_elsewhere = format is not None and output.split_format(self.name, format)[1] is not None
            options_layer = [(options_project, options_project.config_obj)] if options_project else []

            for shape in shapes:
                shape_cfg = self._output_cfg(shape, options_project, verb)
                configured[(shape.kind, shape.name)] = shape_cfg
                formats = output_formats + [
                    name
                    for name in output.format_names(shape_cfg)
                    if name not in output_formats and not output.is_document_format(name, shape_cfg)
                ]
                if named_elsewhere and format is not None:
                    formats = [format]

                # Every file type of one shape in one call, which writes them
                # together: the shape is decoded, and the CAD stack imported, once
                # for all of them rather than once per file (see
                # 'Shape.render_async'). Each is still logged, cached and reported
                # as a file of its own.
                selected = [
                    format_name
                    for format_name in formats
                    if (named_elsewhere or self._should_render_format(format_name, shape_cfg, format, shape.kind))
                    and not self._excludes(shape, format_name, options_project, verb)
                ]
                if verb is not None:
                    # Only the file types of the verb that asked, by this
                    # object's own layers ('output.type_section'): 'pc design
                    # export' writes the STEP a package declares and not its
                    # PNG, and with '-t' it writes the type for the objects it
                    # is an export of and passes over the rest.
                    layers = options_layer + [(self, self.config_obj), (self, shape.config)]
                    configs = [config for _, config in reversed(layers)]
                    kept = []
                    for name in selected:
                        bare, package_path = output.split_format(self.name, name)
                        impl_project = self.ctx.get_project(package_path) if package_path else None
                        if format is None and bare in output.BOTH and not output.declares(configs, bare, verb):
                            # A type of both verbs is this verb's declared type
                            # only where it is declared under this verb: an
                            # object's 'render: svg:' is no export of it.
                            continue
                        if output.type_section(self.ctx, bare, configs, impl_project, verb) != verb:
                            if format is not None and tally is not None:
                                tally.pass_over(self.name, shape.kind, shape.name, name)
                            continue
                        kept.append(name)
                        if tally is not None:
                            # What its script reads matters only to a run
                            # that asked for an option, and is read only then.
                            reads = None
                            if tally.asked:
                                reads = output.declared_reads(
                                    self.ctx, bare, layers, impl_project, tally.unknown_reads.add, verb
                                )
                            tally.write(self.name, shape.kind, shape.name, name, reads)
                    if format is not None and selected and not kept:
                        # Passed over, which the caller says once for the
                        # package rather than as an object nothing is written for.
                        continue
                    # The type named, as the package it names implements it:
                    # '//builtin/draft:svg' is the draft's 'svg', a render, and
                    # not a type nobody declares (review P4: a sketch the
                    # package's 'svg' excludes was refused under 'pc design
                    # render' as "an export type", naming that same command).
                    named_bare, named_package = output.split_format(self.name, format) if format else (None, None)
                    named_impl = self.ctx.get_project(named_package) if named_package else None
                    if (
                        format is not None
                        and not selected
                        and asked
                        and output.type_section(self.ctx, typing.cast(str, named_bare), configs, named_impl, verb)
                        != verb
                    ):
                        # Named, and no file of it as this verb's type - an
                        # assembly whose 'render: pdf:' is the instruction
                        # book, under 'pc design export -t pdf' of a package
                        # whose 'pdf' is a drawing: passed over too, so that
                        # the command named is the one that writes it.
                        if tally is not None:
                            tally.pass_over(self.name, shape.kind, shape.name, format)
                        continue
                    selected = kept
                if selected:
                    tasks.append(
                        shape.render_async(
                            ctx=self.ctx,
                            format_name=selected,
                            project=self,
                            output_dir=output_dir,
                            options_package=options_package,
                            overlay=overlay,
                            # One run's '--filter', if there was one.
                            # Left to each file type's own 'filter:'
                            # otherwise, which is why this goes down to
                            # the file rather than being applied to the
                            # shape here: one object may be rendered to
                            # a filtered PNG and a whole STEP.
                            link_filter=link_filter,
                            # One run's '--compound', if there was one;
                            # left to each file type's own 'compound:'
                            # otherwise, for the reason the filter is.
                            compound=compound,
                            # One run's '--section', if there was one.
                            section=section,
                            # Which of the two a type that is both is written
                            # as ('output.BOTH'): the command's.
                            verb=verb,
                            # 'pc export' and the legacy export methods: each
                            # type as the object's data, with no credit line
                            # (see 'Shape.render_async').
                            **({"as_export": True} if as_export else {}),
                            # One run's worth of export parameters (the
                            # viewport of 'pc render --view'), on top of
                            # everything the configuration resolved to.
                            # Handed to every file type: whether one
                            # means anything to a projection of a shape
                            # is the implementation's to decide, and a
                            # package may well implement one of its own
                            # that reads it.
                            **(render_opts or {}),
                        )
                    )
                elif asked:
                    unwritten.append((shape, shape_cfg))

            await asyncio.gather(*tasks)

            # An export writes data for the next tool, and a document is for a
            # person: the README and the instruction book are 'pc design
            # render's, and a run of 'pc design export' writes none of them. One
            # naming a document is refused before it gets here, unless a package
            # writes that type with a script of its own, which the loop above
            # has written as it writes any other ('output.fixed_section').
            documents = verb != output.EXPORT

            # The package document lists what the package declares; an assembly
            # document lists what that assembly is made of, and the assembly
            # instruction book how to put it together. An assembly gets one of
            # its own when it is the object the document was asked for, or when
            # it asks for one in its own configuration.
            for document_format in (
                ((("readme",) if readmes else ()) + assembly_guide.GUIDE_FORMATS) if documents else ()
            ):
                for assembly_name in self._assembly_documents_to_render(
                    shapes, assemblies, format, document_format, render
                ):
                    documented.add(("assembly", assembly_name))
                    if tally is not None:
                        tally.documents += 1
                        tally.documented(self.name, "assembly", assembly_name)
                    view = await self._document_view_async(
                        shapes, configured, "assembly", assembly_name, document_format, link_filter
                    )
                    if document_format == "readme":
                        await self.render_assembly_readme_async(assembly_name, render, output_dir, shape=view)
                    else:
                        await self.render_assembly_guide_async(
                            assembly_name,
                            document_format,
                            render,
                            output_dir,
                            ignore_manufacturability,
                            shape=view,
                        )

            # A scene lists what it holds exactly as an assembly does, so it
            # gets the same document. It never gets an instruction book: an
            # assembly guide is an account of putting something together, and
            # nothing in a scene was put together (see 'partcad.scene').
            scene_documents = self._assembly_documents_to_render(shapes, scenes, format, "readme", render, "scene")
            for scene_name in scene_documents if documents and readmes else ():
                documented.add(("scene", scene_name))
                if tally is not None:
                    tally.documents += 1
                    tally.documented(self.name, "scene", scene_name)
                await self.render_assembly_readme_async(
                    scene_name,
                    render,
                    output_dir,
                    kind="scene",
                    shape=await self._document_view_async(
                        shapes, configured, "scene", scene_name, "readme", link_filter
                    ),
                )

            # The package document is skipped when specific assemblies or scenes
            # were asked for: their own documents are what was requested.
            if (documents and readmes) and (
                (format == "readme" and not assemblies and not scenes) or (format is None and "readme" in render)
            ):
                passed_over = None
                if format == "readme":
                    # Asked for on its own, so nothing has rendered the pictures
                    # it lists its objects under: rendered on demand, where 'pc
                    # render' writes them. A run of every file type has just
                    # rendered them, and does not render twice what it could not.
                    passed_over = await self._render_readme_pictures_async(
                        render,
                        output_dir,
                        output_dir,
                        fast_only=fast_only,
                        render_opts=render_opts,
                        options_package=options_package,
                    )
                self.render_readme_async(render, output_dir, passed_over)
                if tally is not None:
                    tally.documents += 1
                if format == "readme":
                    # The document asked for, and the one a part, a sketch or
                    # an interface has: it is what lists them. Only when it was
                    # asked for: a run naming no file type writes it because the
                    # package says to, and it lists an object only under a
                    # picture of it -- which an object written as no file type
                    # has not got -- so there it stands in for nothing.
                    documented.update((shape.kind, shape.name) for shape, _ in unwritten)
                    documented.update(("interface", name) for name in interfaces or [])

            for shape, shape_cfg in unwritten:
                if (shape.kind, shape.name) not in documented:
                    pc_logging.error(
                        "Nothing is written for the %s '%s:%s': %s"
                        % (
                            shape.kind,
                            self.name,
                            shape.name,
                            self._why_unwritten(shape, shape_cfg, format, verb, options_project),
                        )
                    )
            # Not enumerated above at all (see '_enumerate_shapes_async'), so
            # a request for one used to write nothing and say nothing -- unless
            # what was asked for is the package document, which was written.
            for name in interfaces or []:
                if ("interface", name) in documented:
                    continue
                pc_logging.error(
                    "Nothing is written for the interface '%s:%s': an interface is a set of ports, "
                    "with no geometry of its own to write" % (self.name, name)
                )

    def _why_unwritten(self, shape: Shape, shape_cfg, format, verb=None, options_project=None) -> str:
        """Why a shape that was asked for by name is written as no file type, in words.

        The two ways '_should_render_format' answers no for every file type:
        nothing configured, when no file type was named; and a named one that is
        not a file of this kind of object, either because its configuration
        excludes the kind or because it is a document PartCAD writes of
        something else (an instruction book is an assembly's). With a 'verb',
        nothing configured is nothing configured *for that verb*, and the other
        command is named: what it declares may well be the other kind.
        """
        if format is None and verb in output.SECTIONS:
            other = output.RENDER if verb == output.EXPORT else output.EXPORT
            return (
                "no file type of '%s:' is declared for it, and 'pc design %s' writes those of '%s:'. "
                "Name one with '-t'" % (verb, other, other)
            )
        if format is None:
            return (
                "no file type it can be written as is declared for it under 'render:' or 'export:'. "
                "Name one with '-t'"
            )
        plural = OBJECT_KIND_SECTIONS.get(shape.kind, shape.kind)
        if self._excludes(shape, format, options_project, verb):
            return "the file type '%s' is configured to exclude %s" % (format, plural)
        if output.is_document_format(format, shape_cfg):
            return "'%s' is a document PartCAD writes of a package or an assembly, not a file of %s %s" % (
                format,
                "an" if shape.kind[:1] in "aeiou" else "a",
                shape.kind,
            )
        return "it is not written as '%s'" % format

    async def _document_view_async(self, shapes, configured, kind, name, document_format, link_filter):
        """The object a generated document is of, or ``None`` for the object itself.

        A document is a file type like any other, so it is filtered like one:
        this run's ``--filter`` if there was one, and otherwise the ``filter:``
        the document's own file type declares. What differs is that it is not
        written by 'Shape._render_one_async' -- a markdown bill of materials and
        an instruction book are built from the assembly's *tree* rather than
        from its geometry -- so the view is made here and handed over.
        """
        mask = link_filter
        if mask is None:
            declared = output.normalize((configured.get((kind, name)) or {}).get(document_format))
            try:
                mask = assy_filter.of(declared.get("filter"))
            except assy_filter.FilterError as e:
                pc_logging.error("%s:%s: %s: %s" % (self.name, name, document_format, e))
                return None
        if mask is None or mask.keeps_all:
            return None
        for shape in shapes:
            if shape.kind == kind and shape.name == name:
                return await shape.filtered_view_async(mask)
        return None

    def _assembly_documents_to_render(
        self, shapes, assemblies, format, document_format, render_cfg=None, kind="assembly"
    ):
        """Which assemblies get a document of the given kind out of this run.

        'kind' selects which shapes are considered - "assembly" or "scene" -
        because the two are declared in sections of their own and a document is
        written per object of one kind, never per object of both.
        """
        if format is not None and format != document_format:
            return []
        names = []
        for shape in shapes:
            if shape.kind != kind:
                continue
            # A 'pdf' or 'html' somebody implements is a file of that assembly's
            # own, produced above like any other file type, and asking for it
            # here as well would overwrite it with the instruction book.
            cfg = render_cfg_merge(copy.deepcopy(render_cfg or {}), shape.config.get("render") or {})
            if not output.is_document_format(document_format, cfg):
                continue
            if (format == document_format and assemblies) or document_format in (shape.config.get("render") or {}):
                names.append(shape.name)
        return names

    async def routable_shapes_async(self, sketches=None, parts=None) -> list:
        """The objects of this package that declare a route, in a fixed order.

        Only sketches and parts. An assembly is put together rather than cut,
        and a scene is an arrangement of things that were each cut on their own,
        so neither has an outline a machine could follow -- and offering to
        route one would answer a question the object cannot be asked.

        Naming objects asks about those and nothing else, which is what
        `pc cam <object>` resolves to; naming none asks about the whole package.
        An object that declares no `cam:` section is left out silently: most
        objects are never cut, and a package where three of forty are is the
        ordinary case rather than thirty-seven warnings.

        Sorted by name, because what a package produces should not depend on the
        order a mapping happened to be read in.
        """
        from . import cam as pc_cam

        if self.skipped:
            # A skipped package's declarations are still in 'config_obj' --
            # nothing rewrites the file -- so enumerating them would resolve
            # every one to None. The same guard 'render_async()' opens with.
            return []

        named = bool(sketches or parts)
        if not named:
            sketches = [
                name
                for name in (self.config_obj.get("sketches") or {})
                if self.get_skipped_object_clause("sketch", name) is None
            ]
            parts = [
                name
                for name in (self.config_obj.get("parts") or {})
                if self.get_skipped_object_clause("part", name) is None
            ]

        # A name that resolves to nothing is dropped and not reported here: the
        # getters already say "Object 'x' not found in '//package'", naming the
        # package as well, and a second line saying the same thing less
        # precisely is two errors for one typo.
        shapes = []
        for name in sorted(sketches or []):
            shape = self.get_sketch(name)
            if shape is not None:
                shapes.append(shape)
        for name in sorted(parts or []):
            # Awaited rather than 'get_part()': a part a URDF or STEP assembly
            # materializes does not exist until that assembly has been built.
            # See 'get_part_async()', and the same note in the test operation.
            shape = await self.get_part_async(name)
            if shape is not None:
                shapes.append(shape)

        if named:
            # Asked about by name, so it is routed whatever it declares: the
            # refusal an object that says nothing about being cut earns belongs
            # to 'Shape.route_async()', which says which object and why.
            return shapes
        return [shape for shape in shapes if pc_cam.declares_job(shape)]

    def _enumerate_shapes(self, sketches, interfaces, parts, assemblies, scenes=None):
        """'_enumerate_shapes_async()' for a caller that owns no event loop."""
        return asyncio.run(self._enumerate_shapes_async(sketches, interfaces, parts, assemblies, scenes))

    async def _enumerate_shapes_async(self, sketches, interfaces, parts, assemblies, scenes=None):
        def get_keys(section, kind):
            # A section that is present but empty (e.g. `sketches:` with no
            # entries, as `pc init` writes it) parses as None; treat it as {}.
            if section not in self.config_obj:
                return []
            names = list((self.config_obj.get(section) or {}).keys())
            # Read from 'config_obj' rather than through 'object_configs()' so
            # that a plugin-backed package - which declares none of this on disk
            # - keeps rendering nothing, as it always has. But an object this
            # context excluded is not one to render: it was never instantiated,
            # so it would come back None and fail the whole package's render
            # with an 'EmptyShapesError'.
            return [name for name in names if self.get_skipped_object_clause(kind, name) is None]

        # Naming nothing at all means the whole package. Naming one object means
        # that object: each kind used to fall back to "all of them" on its own,
        # so asking for one part rendered every sketch, every assembly and every
        # scene beside it - which is a lot of work nobody asked for, and, with
        # "--with-ports", a lot of pictures nobody asked for either.
        if not (sketches or interfaces or parts or assemblies or scenes):
            sketches = get_keys("sketches", "sketch")
            # interfaces = get_keys("interfaces", "interface")
            parts = get_keys("parts", "part")
            assemblies = get_keys("assemblies", "assembly")
            scenes = get_keys("scenes", "scene")

        shapes = []
        for kind, names, get in (
            ("sketch", sketches, self.get_sketch),
            ("part", parts, self.get_part_async),
            ("assembly", assemblies, self.get_assembly),
            ("scene", scenes, self.get_scene),
        ):
            for name in names or []:
                shape = get(name)
                # 'get_part_async()' is a coroutine and the other three getters
                # are not: a part a URDF or STEP assembly materializes does not
                # exist until that assembly has been built, and building one is
                # asynchronous (see 'get_part()', which refuses from a
                # coroutine, and 'routable_shapes_async()', which awaits for the
                # same reason). Naming such a part - 'pc export //pkg:robot/base_link'
                # - is how it is asked for, and it is the one kind of object
                # here that is not simply looked up.
                if inspect.isawaitable(shape):
                    shape = await shape
                # An object whose type PartCAD retired is not one that failed to
                # build. 'RetiredTypeException' is softened precisely so that a
                # command which merely walks such a package does not exit
                # non-zero -- "nothing the user of that package can do would
                # make it work". It still comes back None, and a None here used
                # to fail the entire package's render with an
                # 'EmptyShapesError': the whole render of the public index
                # ended, in a quarter of a second, on six generative-AI parts
                # retired in 0.7.153 that a reader of the message ("No shapes
                # found to render") would never connect to it.
                #
                # Every other None still raises. A part that would not build is
                # a failure worth having, and telling the two apart is the only
                # thing this loop does that the four it replaced did not.
                if shape is None and self.is_retired_object(kind, name):
                    continue
                shapes.append(shape)
        # TODO(clairbee): interfaces are not yet renderable.
        # for name in interfaces: shapes.append(self.get_interface(name))

        return shapes

    def _should_render_format(
        self, format_name: str, shape_cfg: dict, current_format: typing.Optional[str], shape_kind: str
    ) -> bool:
        """Whether a run asks for 'format_name': the type it named, or one configured when it named none.

        Which objects a type leaves out is '_excludes', asked separately: it
        depends on which implementation the type has, which this configuration
        - every layer added together - cannot say.
        """
        return (current_format is None and format_name in shape_cfg) or (
            current_format is not None and current_format == format_name
        )

    def _excludes(self, shape: Shape, format_name: str, options_project=None, verb=None) -> bool:
        """Whether 'format_name' is configured to leave out objects of the shape's kind ('Shape.output_exclusions')."""
        plural = OBJECT_KIND_SECTIONS.get(shape.kind, shape.kind)
        try:
            return plural in shape.output_exclusions(self.ctx, format_name, self, options_project, verb)
        except Exception as e:  # pylint: disable=broad-except
            # A type whose implementation cannot be worked out is reported
            # where it is written, as what it is; it excludes nothing here.
            pc_logging.debug("Which objects '%s' leaves out is not known: %s" % (format_name, e))
            return False

    def render(
        self,
        sketches: Optional[list] = None,
        interfaces: Optional[list] = None,
        parts: Optional[list] = None,
        assemblies: Optional[list] = None,
        format: Optional[str] = None,
        output_dir: typing.Union[str, Path, None] = None,
        options_package: Optional[str] = None,
        ignore_manufacturability: bool = False,
        scenes: Optional[list] = None,
        overlay=None,
        render_opts: Optional[dict] = None,
        fast_only: bool = False,
        link_filter=None,
        compound: bool = False,
    ):
        asyncio.run(
            self.render_async(
                sketches,
                interfaces,
                parts,
                assemblies,
                format,
                output_dir,
                options_package,
                ignore_manufacturability,
                scenes,
                overlay,
                render_opts,
                fast_only,
                link_filter,
                compound,
            )
        )

    def readme_image_path(self, name, render_cfg, return_path, config=None):
        """Where the projection of the shape called 'name' is.

        Returns a '(src, test_path)' pair: 'src' is the path to write into a
        document that links to the image, relative to the document being
        generated, and 'test_path' is where the image file is expected relative
        to the output directory, so that the caller can check whether it has been
        rendered at all. Both are 'None' when the package renders none of the
        image formats below.
        """
        # The first image format the package renders wins, in this order. Each
        # entry is the render config key and the extension the rendered file
        # carries, which is not always the key: "jpeg" writes ".jpg".
        image_formats = [("svg", ".svg"), ("png", ".png"), ("jpeg", ".jpg")]

        if config is not None and config.get("type") == "svg":
            image_cfg, extension = render_cfg.get("svg", {}), ".svg"
        else:
            for image_format, image_extension in image_formats:
                if image_format in render_cfg:
                    image_cfg, extension = render_cfg[image_format], image_extension
                    break
            else:
                return None, None

        if isinstance(image_cfg, str):
            image_cfg = {"prefix": image_cfg}
        if image_cfg is None:
            image_cfg = {}
        prefix = image_cfg.get("prefix", ".")

        # The link the document carries keeps the name's '/' as a '/': it is a
        # URL a reader of the document follows rather than a path on the machine
        # that generated it, so it is '/'-separated on Windows too -- see
        # 'output.path_to_link()'. The file it points at is that same link
        # spelled for this filesystem, which for a name with a '/' in it is a
        # file in a sub-directory -- see 'output.name_to_path()'. Both from the
        # one list of segments, so that an instance's link names the file its
        # render wrote.
        image_path = output.path_to_link(return_path, prefix, "/".join(output.name_to_segments(name, extension)))
        test_image_path = os.path.join(prefix, output.name_to_path(name, extension))
        return image_path, test_image_path

    def _assembly_document_target(
        self, format, extension, assembly_name, render_cfg=None, output_dir=None, kind="assembly", shape=None
    ):
        """Where a document of one assembly or scene goes, and what it is about.

        Returns '(assembly, path, dir_path, return_path, render_cfg, output_dir)',
        or 'None' if this package has no such object of that kind.

        'shape' is the object to document when it is not the declared one: a
        filtered view of it (see 'render_async'), which carries the same name
        and the same configuration and so goes to the same place.
        """
        assembly = self.get_scene(assembly_name) if kind == "scene" else self.get_assembly(assembly_name)
        if assembly is None:
            return None
        if shape is not None:
            assembly = shape

        if render_cfg is None:
            render_cfg = self.config_obj.get("render", {}) or {}
        if output_dir is None:
            output_dir = self.config_dir

        # Only the assembly's own configuration is consulted for the path here:
        # the package-level setting points at the package document, and reusing
        # it would have the assembly overwrite it.
        cfg = (assembly.config.get("render") or {}).get(format, {})
        if isinstance(cfg, str):
            cfg = {"path": cfg}
        if cfg is None:
            cfg = {}

        # 'assembly.name' rather than the requested name: a parameterized
        # assembly is known by the name its parameter values resolve to, which is
        # also the name its images are rendered under. A '/' in it is a
        # sub-directory, the same way it is for the files the shapes themselves
        # are written to (see 'output.name_to_path()').
        path = os.path.join(output_dir, cfg.get("path", output.name_to_path(assembly.name, extension)))
        dir_path = os.path.dirname(path)
        return_path = os.path.relpath(output_dir, dir_path)
        return assembly, path, dir_path, return_path, render_cfg, output_dir

    async def render_assembly_readme_async(
        self, assembly_name, render_cfg=None, output_dir=None, kind="assembly", shape=None
    ):
        """Generate the markdown document of a single assembly or scene.

        Where the package document lists what the package declares, this one lists
        what the assembly is made of: every part and every sub-assembly it uses,
        recursively, grouped by the package they come from and counted. A scene
        ('kind="scene"') is documented the same way, and lists what it holds.

        Returns the path of the generated document, or 'None' if there is no such
        object in this package.
        """
        target = self._assembly_document_target("readme", ".md", assembly_name, render_cfg, output_dir, kind, shape)
        if target is None:
            return None
        assembly, path, dir_path, return_path, render_cfg, output_dir = target

        images = assembly_guide.PackageImages(self, render_cfg, output_dir, return_path)
        document = await assembly_guide.build_readme_document_async(self, assembly, images, dir_path)

        lines = pc_document.render_markdown(document)
        self.ctx.ensure_dirs_for_file(path)
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(map(lambda s: s + "\n", lines))
        return path

    def render_assembly_readme(self, assembly_name, render_cfg=None, output_dir=None, kind="assembly"):
        return asyncio.run(self.render_assembly_readme_async(assembly_name, render_cfg, output_dir, kind))

    async def render_assembly_guide_async(
        self,
        assembly_name,
        format="pdf",
        render_cfg=None,
        output_dir=None,
        ignore_manufacturability=False,
        shape=None,
        recursive=True,
        build_parts=True,
        choices=None,
    ):
        """Generate the assembly instruction book of a single assembly.

        'format' is "pdf" or "html": the same document either way, laid out on
        paper or as pages to flip through in a browser.

        'recursive', 'build_parts' and 'choices' are those of
        'assembly_guide.build_guide_async'. Both flags default to on here: a
        book written into the package, which is what 'pc render' asks for, is
        the whole of it. 'pc instructions' asks for less by default.

        Returns the path of the generated document, or 'None' if there is no such
        assembly in this package. Raises 'AssemblyDocumentError' if the assembly
        is not one an instruction book can be written for (see
        'assembly_guide.check_source').
        """
        if format not in assembly_guide.GUIDE_FORMATS:
            raise ValueError("Unsupported assembly document format: %s" % format)

        target = self._assembly_document_target(
            format, "." + format, assembly_name, render_cfg, output_dir, shape=shape
        )
        if target is None:
            return None
        assembly, path, dir_path, _return_path, render_cfg, output_dir = target

        # One answer for the whole book, because it is two things and both of
        # them drift: the file reportlab writes, and the projections its pages
        # are drawn from. Settling only the first left the PDF differing
        # between machines by a few tens of bytes -- the clock was gone and the
        # pictures were still whoever rendered them.
        reproducible = self._document_reproducible(assembly, format, render_cfg)

        async with assembly_guide.guide_document_async(
            self.ctx,
            self,
            assembly,
            format.upper(),
            dir_path,
            ignore_manufacturability,
            reproducible=reproducible,
            recursive=recursive,
            build_parts=build_parts,
            choices=choices,
        ) as document:
            self.ctx.ensure_dirs_for_file(path)
            await self._write_document_async(
                document, format, path, reproducible=reproducible, cacheable=assembly.get_cacheable()
            )

        return path

    def _document_reproducible(self, shape: Shape, format, render_cfg=None) -> bool:
        """Whether a generated document of 'shape' has to be the same bytes every time.

        'reproducible:' on the file type, read the way the file types that *do*
        go through an implementation read it: the package's setting, with the
        object's own overriding it. A document is assembled by PartCAD rather
        than by a wrapper (see 'output.NON_WRAPPER_FORMATS'), so it never
        reaches 'Shape._output_getopts' and the full layering that does; this
        is the one field of it a document has any use for.

        It matters for a book that is checked in. 'pc render -r' over
        'examples/' has to leave the tree as it is, which a file carrying the
        time it was written cannot do -- so the instruction book stayed out of
        the sweep until the PDF could promise that (see 'render:' in
        'examples/feature_import/partcad.yaml' and 'document_pdf').

        'render_cfg' is the one the book is being laid out by, when a caller
        handed one over; without it, the package's own 'render:' is, which is
        what '_assembly_document_target' defaults it to as well.
        """
        if render_cfg is None:
            render_cfg = (self.config_obj or {}).get("render")
        found = None
        for section in (render_cfg, (getattr(shape, "config", None) or {}).get("render")):
            if not isinstance(section, dict):
                continue
            cfg = output.normalize(section.get(format))
            if output.REPRODUCIBLE_KEY in cfg:
                found = cfg[output.REPRODUCIBLE_KEY]
        return output.as_flag(found)

    async def _write_document_async(self, document, format, path, reproducible=False, cacheable=True):
        """Write a generated document down in one of 'assembly_guide.GUIDE_FORMATS'.

        'cacheable' is whether the object the document is about may be cached,
        which a PDF is (see 'document_pdf.render_pdf_async').
        """
        if format == "html":
            # Already the same bytes every time: nothing in the HTML is read
            # off a clock, so there is no 'reproducible' to honour.
            with open(path, "w", encoding="utf-8") as f:
                f.write(pc_document.render_html(document))
        else:
            await render_pdf_async(self.ctx, document, path, reproducible=reproducible, cacheable=cacheable)

    async def assembly_guide_data_async(
        self,
        assembly_name,
        ignore_manufacturability=False,
        recursive=True,
        build_parts=True,
        choices=None,
        format=None,
        document=True,
        image_bytes=False,
    ):
        """The assembly instruction book as plain data, pictures included.

        The same document 'render_assembly_guide_async()' writes to a file, for a
        reader that has no file system in reach: the IDE's viewer is a webview on
        the other side of a JSON-RPC connection, so every illustration is carried
        inline -- as a data URI, or with 'image_bytes' as its bytes (see
        'document.to_data()').

        For the same reason the document is built with no 'dir_path': the links a
        generated document makes to the files of the package tree are relative to
        where it was written, and this one is not written anywhere. What is left
        is the links that are useful to a reader over a wire - the urls the
        packages declare.

        Returns '{"document", "plan", "pages", "manufacturable"}' - the build plan the book follows
        and the page of it each plan item is on, which is what the IDE's Build
        tab pairs up - whether the assembly is meant to be made at all, which a
        caller passing 'ignore_manufacturability' learns only from this - and,
        when a 'format' is given, '"file"': the very same
        document written down in it, as '{"filename", "extension", "content"}'
        with the content its bytes, for a client to save on its own side.

        Without 'document' the model is left out, which is for a client that
        wants only the file - 'pc instructions' - and would otherwise be sent
        every illustration twice, once in the model and once inside the file.
        """
        assembly = self.get_assembly(assembly_name)
        if assembly is None:
            return None
        if format is not None and format not in assembly_guide.GUIDE_FORMATS:
            raise ValueError("Unsupported assembly document format: %s" % format)

        async with assembly_guide.guide_async(
            self.ctx,
            self,
            assembly,
            "Data",
            ignore_manufacturability=ignore_manufacturability,
            recursive=recursive,
            build_parts=build_parts,
            choices=choices,
        ) as guide:
            # A guide carries the plan it was written from.
            assert guide.plan is not None
            result = {
                "plan": guide.plan.to_data(),
                "pages": guide.pages,
                # Whether the assembly is meant to be made, judged exactly as
                # 'check_source' judges it: a client that asked with
                # 'ignore_manufacturability' still has to be able to say so.
                "manufacturable": bool(assembly_guide.resolve_alias(self.ctx, assembly).is_manufacturable),
            }
            if document:
                result["document"] = pc_document.to_data(guide.document, embed_images=True, image_bytes=image_bytes)
            if format is not None:
                result["file"] = await self._document_file_async(
                    guide.document, format, assembly_name, cacheable=assembly.get_cacheable()
                )
            return result

    async def _document_file_async(self, document, format, name, cacheable=True):
        """A document written down in a format, as bytes a client can save."""
        with records.staging("partcad-guide-") as directory:
            # Named the way 'pc render' names this object's files, and then made
            # safe as a whole: a download has no directory to put the declared
            # half of a name in, and 'name_to_segments' leaves that half alone.
            stem = output.name_to_segments(name)[-1]
            filename = "%s.%s" % (re.sub(r"[^A-Za-z0-9_.-]+", "_", stem) or "assembly", format)
            path = os.path.join(directory, filename)
            await self._write_document_async(document, format, path, cacheable=cacheable)
            # Read back through the directory held ('records.staging').
            content = records.read_written(path)
            if content is None:
                raise RuntimeError("%s was not written as a regular file" % filename)
        return {"filename": filename, "extension": format, "content": content}

    async def part_plan_data_async(self, part_name, choices=None, image_bytes=False):
        """What making a part takes, as the IDE's Build tab shows it for a part.

        The plan of a part - the chain of stock it is made from, deepest first -
        and a page for each item, in the same shape 'assembly_guide_data_async'
        returns them in.
        """
        part = await self.get_part_async(part_name)
        if part is None:
            return None
        async with assembly_guide.part_plan_async(self.ctx, self, part, choices) as guide:
            # A guide carries the plan it was written from.
            assert guide.plan is not None
            return {
                "document": pc_document.to_data(guide.document, embed_images=True, image_bytes=image_bytes),
                "plan": guide.plan.to_data(),
                "pages": guide.pages,
            }

    def assembly_guide_data(self, assembly_name, ignore_manufacturability=False, **options):
        return asyncio.run(self.assembly_guide_data_async(assembly_name, ignore_manufacturability, **options))

    def render_assembly_guide(
        self,
        assembly_name,
        format="pdf",
        render_cfg=None,
        output_dir=None,
        ignore_manufacturability=False,
        **options,
    ):
        return asyncio.run(
            self.render_assembly_guide_async(
                assembly_name, format, render_cfg, output_dir, ignore_manufacturability, **options
            )
        )

    def readme_path(self, render_cfg, output_dir=None) -> str:
        """Where the package document is written: 'readme: path:', relative to 'output_dir', or its README.md."""
        if output_dir is None:
            output_dir = self.config_dir
        return os.path.join(output_dir, _readme_cfg(render_cfg).get("path", "README.md"))

    def render_readme_async(self, render_cfg, output_dir, passed_over=None):
        """Write the package document - what 'pc design render -t readme' writes - where 'render:' says."""
        path = self.readme_path(render_cfg, output_dir)
        lines = self.readme_lines(render_cfg, output_dir, passed_over=passed_over)

        lines = map(lambda s: s + "\n", lines)

        f = open(path, "w", encoding="utf-8")
        f.writelines(lines)
        f.close()

    # The file types the package document pictures an object with, by the
    # extension of the file each writes ('readme_image_path').
    _README_IMAGE_FORMATS = {".svg": "svg", ".png": "png", ".jpg": "jpeg"}

    async def readme_page_async(self, scratch_dir, render_missing=True, checkpoint=None) -> dict:
        """The package document as 'pc design render' leaves it, for a reader with no file system in reach.

        What the IDE's Contents tab of a package shows: the document
        'render_readme_async' writes, as the package's own 'render:' section
        configures it - which objects it lists ('readme: exclude:') and which
        file type pictures them - but without the "Generated by PartCAD" line,
        and written nowhere. Returned as::

            {"path": where the document would be written,
             "lines": its lines of markdown,
             "images": {each picture's link in it: the file it is},
             "packages": {each local sub-package's link in it: that package}}

        The pictures are those of the objects listed and those the document's
        own text links to - a 'docs: intro:' picture, an object's input
        'images:' - found relative to the document, as a browser finds them. An
        object's picture is where 'pc design render' writes it, in the package. One
        that is not there yet - the package has not been rendered since the
        object was added, or ever - is rendered with 'scratch_dir' as the output
        directory, with the file type the document asks for, exactly as 'pc
        render' would render it (its 'prefix' included), so that the page is the
        one rendering the package leaves rather than one with whatever happens
        to be on disk; asked again, it comes from the cache. Only what a run over the whole
        package renders is rendered here: an object that file type excludes, an
        object that is not finalized ('_unfinalized_reason') and one that says
        it is slow ('timeout:', which '--fast-only' passes over) are listed
        where their picture is already there and passed over otherwise, as the
        document itself passes over an object with no picture. 'render_missing'
        false renders nothing. 'checkpoint' is called before each file type is
        rendered: where the daemon stops a request that is no longer wanted.
        """
        render_cfg = self.config_obj.get("render") or {}
        output_dir = self.config_dir
        if not self.skipped:
            # Made and prepared, as the render 'pc design render' writes the document
            # after has prepared them: what an enrich is made with - its source's
            # parameters, with the values its 'with:' gives them - is in its
            # configuration once it is, and the document lists those values.
            # Nothing is built (see 'Shape.prepare_async').
            shapes = await self._enumerate_shapes_async(None, None, None, None, None)
            outcomes = await asyncio.gather(
                *(shape.prepare_async() for shape in shapes if shape is not None), return_exceptions=True
            )
            for outcome in outcomes:
                if isinstance(outcome, Exception):
                    # Listed as far as it can be: what preparing it would have
                    # added is what is missing, and rendering it says why.
                    pc_logging.debug("Could not prepare an object for the package document: %s" % outcome)
        passed_over = None
        rendered = {}
        if render_missing:
            passed_over = await self._render_readme_pictures_async(
                render_cfg, output_dir, scratch_dir, checkpoint=checkpoint, files=rendered
            )

        # The pictures of the page that is returned, and no others.
        images = {}

        def located(kind, name, src, test_path) -> bool:
            for file in (os.path.join(output_dir, test_path), rendered.get((kind, name))):
                if file is not None and os.path.isfile(file):
                    images[src] = file
                    return True
            return False

        packages = {}
        lines = self.readme_lines(
            render_cfg,
            output_dir,
            footer=False,
            image_found=located,
            packages=packages,
            passed_over=passed_over,
        )
        # And the pictures the document links to itself, which no render makes:
        # one a 'desc:' or 'docs: intro:' shows, and an object's input 'images:'.
        path = self.readme_path(render_cfg)
        for link in _readme_picture_links(lines):
            if link not in images:
                file = _readme_local_picture(link, os.path.dirname(path))
                if file is not None:
                    images[link] = file
        return {"path": path, "lines": lines, "images": images, "packages": packages}

    async def _render_readme_pictures_async(
        self,
        render_cfg,
        output_dir,
        render_dir,
        checkpoint=None,
        fast_only=True,
        render_opts=None,
        options_package=None,
        files=None,
    ) -> set:
        """Render the pictures the package document needs and does not have yet, into 'render_dir'.

        The document lists an object only under a picture of it, which is where
        'pc design render' writes it ('readme_image_path', relative to 'output_dir', or
        to the package when that is None). One that is not in 'output_dir' or
        'render_dir' is rendered into 'render_dir' with the file type the
        document asks for (SVG where the package declares none, see
        '_readme_picture_cfg'), exactly as 'pc design render' would render it - what 'pc
        render -t readme' does before it writes the document, so that it lists
        every object rather than only those rendered by an earlier run, and the
        Contents tab before it shows the document, into a scratch directory.

        Only what a run over the whole package renders is rendered here: an
        object that file type excludes, one that is not finalized
        ('_unfinalized_reason') and, with 'fast_only', one that says it is slow
        ('timeout:', which '--fast-only' passes over) stay without a picture, and
        so unlisted. 'fast_only' is the command's '--fast-only'; the Contents
        tab, which asks for no command, keeps it, so that opening a tab never
        starts a render its package says is slow. 'render_opts' are the
        command's, the viewport of 'pc design render --view' for one, handed to each
        picture as 'render_async' hands them to every file it writes; and
        'options_package' is its '-e', which decides, as it does there, which
        objects a file type is written for and how.
        'checkpoint' is called before each file type is rendered: where the
        daemon stops a request that is no longer wanted.

        'files', a mapping, is for a reader that wants the pictures and not the
        command's output: each is rendered to a file inside 'render_dir' whatever
        its 'prefix' says, and the mapping is filled with that file, by
        '(kind, name)'.

        Returns the objects with no picture that none was to be made of, each as
        '(kind, name)', so that the document passes over them without a warning.
        """
        # What is not there yet, by the file type that writes it and the kind of
        # object, with where it is expected: { format: { kind: { name: path } } }.
        missing = {}
        directories = [output_dir or self.config_dir] + ([render_dir] if render_dir else [])

        def found_or_missing(kind, name, src, test_path) -> bool:
            if not any(os.path.isfile(os.path.join(directory, test_path)) for directory in directories):
                fmt = self._README_IMAGE_FORMATS.get(os.path.splitext(test_path)[1].lower())
                if fmt is not None:
                    missing.setdefault(fmt, {}).setdefault(kind, {})[name] = test_path
            return True

        # The lines are not used: this pass only finds out what is missing.
        self.readme_lines(render_cfg, output_dir, footer=False, image_found=found_or_missing)
        passed_over = set()
        for fmt, by_kind in missing.items():
            options_project = self.ctx.get_project(options_package) if options_package else None
            shapes, left_out = await self._readme_shapes_to_render_async(fmt, by_kind, fast_only, options_project)
            passed_over |= left_out
            if not shapes:
                continue
            if checkpoint is not None:
                checkpoint()
            places = [{} for _ in shapes]
            if files is not None:
                for place, (kind, name, _shape) in zip(places, shapes):
                    place["filepath"] = files[(kind, name)] = _readme_scratch_file(
                        render_dir, by_kind[kind][name], len(files)
                    )
            # Each the way 'render_async' writes one, and not through it: this
            # runs inside it for 'pc design render -t readme', whose package it is.
            await asyncio.gather(
                *(
                    shape.render_async(
                        ctx=self.ctx,
                        format_name=[fmt],
                        project=self,
                        output_dir=render_dir,
                        options_package=options_package,
                        **place,
                        **(render_opts or {}),
                    )
                    for place, (_kind, _name, shape) in zip(places, shapes)
                )
            )
        return passed_over

    async def _readme_shapes_to_render_async(self, fmt, by_kind, fast_only=True, options_project=None) -> tuple:
        """Of the objects whose picture as 'fmt' is missing, which are rendered, and which are left out.

        What a run of 'pc design render -t <fmt>' over the package renders, each as
        '(kind, name, shape)', and the '(kind, name)' of each object it passes over.
        """
        # A part on this loop: one an assembly materializes is built by its
        # asynchronous accessor (see 'get_part').
        getters = {"sketch": self.get_sketch, "assembly": self.get_assembly, "scene": self.get_scene}
        shapes = []
        left_out = set()
        for kind, names in by_kind.items():
            # An interface is a set of ports, which no file type is written of:
            # its picture is there or it is not listed.
            if kind != "part" and kind not in getters:
                left_out.update((kind, name) for name in names)
                continue
            for name in names:
                shape = await self.get_part_async(name) if kind == "part" else getters[kind](name)
                if shape is None:
                    continue
                # Not asked whether the package declares 'fmt': the document
                # asks for it, declared or not (see '_readme_picture_cfg').
                if (
                    self._excludes(shape, fmt, options_project)
                    or _unfinalized_reason(shape) is not None
                    or (fast_only and fast_only_mod.leaves_out(shape))
                ):
                    left_out.add((kind, name))
                    continue
                shapes.append((kind, name, shape))
        return shapes, left_out

    def readme_lines(
        self, render_cfg, output_dir, footer=True, image_found=None, packages=None, passed_over=None
    ) -> list:
        """The package document, as the lines of markdown 'render_readme_async' writes.

        Written of what the package declares, each object listed with the
        picture of it the package renders ('readme_image_path') - and only where
        that picture is there to be shown: an object with none is passed over,
        with a warning. 'image_found' is how that is asked, as
        ``image_found(kind, name, src, test_path)``: the object's kind and name,
        the link the document carries and where the file is expected relative to
        'output_dir'. Left out, the file is looked for there.

        'footer' is the "Generated by PartCAD" line at the bottom, which a
        reader shown the document as part of PartCAD has no use for (the IDE's
        Contents tab of a package, see 'readme_page_async'). 'packages', a
        mapping, is filled with the link each local sub-package is listed under
        and the package it names, for the same reader: a link to a README.md
        is how a document on disk reaches another package, and not how
        anything else does. 'passed_over' is what no picture was to be made of,
        as '_render_readme_pictures_async' returns it: one of those with no
        picture is passed over without the warning.
        """
        if output_dir is None:
            output_dir = self.config_dir

        if render_cfg is None:
            render_cfg = {}
        cfg = _readme_cfg(render_cfg)

        path = self.readme_path(render_cfg, output_dir)
        dir_path = os.path.dirname(path)
        return_path = os.path.relpath(output_dir, dir_path)

        def from_document(link):
            """A link to a file of the package, relative to the package, written from where the document is.

            The same link where the document is written in the package's own
            directory, which is where it usually is. From a directory inside the
            package ('readme: path: docs/README.md') the way back up is put in
            front of it, so that the link reaches the file wherever the document
            is read - on a forge, or in the IDE's Contents tab. A document
            written outside the package ('pc design render -O') links as it always has.
            """
            document = os.path.normcase(os.path.normpath(dir_path))
            package = os.path.normcase(os.path.normpath(self.config_dir))
            if document == package:
                return link
            try:
                inside = os.path.commonpath([document, package]) == package
            except ValueError:
                # Another drive.
                inside = False
            if not inside:
                return link
            return os.path.relpath(os.path.join(self.config_dir, link), dir_path).replace(os.sep, "/")

        if image_found is None:

            def written_here(kind, name, src, test_path):
                return os.path.exists(os.path.join(output_dir, test_path))

            image_found = written_here

        exclude = cfg.get("exclude", [])
        if exclude is None:
            exclude = []

        name = self.name
        desc = self.desc
        docs = self.config_obj.get("docs", None)
        intro = None
        usage = None
        if docs:
            name = docs.get("name", name)
            intro = docs.get("intro", None)
            usage = docs.get("usage", None)

        lines = []
        lines += ["# %s" % name]
        lines += [""]
        if desc:
            lines += [desc]
            lines += [""]
        if intro:
            lines += [intro]
            lines += [""]

        if usage:
            lines += ["## Usage"]
            lines += [usage]
            lines += [""]

        if "packages" not in exclude:
            # Every package this one has as a child: what it declares under
            # 'dependencies:' and the sub-folders that are packages of their own,
            # whether or not it declares any. A root's 'onlyInRoot' ones are its
            # children too ('get_child_project_names' leaves them out of any
            # other package's). Each declaration is read from the accessor that
            # listed it: a plugin-backed package's children are its
            # repository's, and in no 'dependencies:' section on disk.
            dependencies = copy.copy(self.dependencies())
            # Once each: a sub-folder declared under 'dependencies:' as well is
            # listed by both.
            display_dependencies = list(dict.fromkeys(self.get_child_project_names(absolute=False) or []))

            if display_dependencies:
                from .context import _dependency_package_name

                lines += ["## Sub-Packages"]
                lines += [""]
                for alias in display_dependencies:
                    import_config = dependencies.get(alias, {})
                    columns = []
                    # The package the entry is, by the name the context loads it
                    # under: what a reader that can open packages (the IDE's
                    # Contents tab) opens for it, whatever the link is to.
                    package = _dependency_package_name(self.name, alias, import_config)

                    if "type" not in import_config or import_config["type"] == "local":
                        # A link, '/'-separated on every platform, like the
                        # images below: see 'output.path_to_link()'.
                        link = output.path_to_link(return_path, import_config.get("path", alias), "README.md")
                        lines += ["### [%s](%s)" % (alias, link)]
                    elif packages is not None:
                        # On the page, by its name: unique, where a repository's
                        # address need not be (two dependencies can be two
                        # folders of one repository), and what is opened.
                        link = package
                        lines += ["### [%s](%s)" % (import_config.get("name", alias), link)]
                    elif import_config["type"] == "git":
                        # 'name' is optional in a dependency and most of them
                        # omit it -- the alias is the name a package gave the
                        # thing it imported. Reading it unguarded made a plain
                        # git dependency crash 'pc render' with a bare KeyError,
                        # which is why the other two branches below already fall
                        # back to the alias.
                        link = import_config["url"]
                        lines += ["### [%s](%s)" % (import_config.get("name", alias), link)]
                    else:
                        link = None
                        lines += ["### %s" % import_config.get("name", alias)]
                    if packages is not None and link is not None:
                        packages[link] = package

                    if "desc" in import_config:
                        columns += [import_config["desc"]]
                    elif not columns:
                        # TODO(clairbee): is there an easy and reiable way to pull the descriptions from sub-packages?
                        # columns += ["***Not documented yet.***"]
                        pass

                    if len(columns) > 1:
                        lines += ["<table><tr>"]
                        lines += map(lambda c: "<td valign=top>" + c + "</td>", columns)
                        lines += ["</tr></table>"]
                    else:
                        lines += columns
                    lines += [""]

        def declared(objects: dict) -> list:
            """The names of the objects the package declares, in order.

            'self.parts' and the dictionaries beside it hold the parametrized
            *instances* too: asking for 'panel;include=OUTLINE' creates one and
            registers it, so a package that declares one sketch can hold three.
            An instance is not a declaration - it exists because something
            referred to the base with particular parameter values, and the base
            is in the README already, with its parameters listed - and nothing
            renders an image for one, so listing them produced a section with
            no image and a warning naming a file nobody was going to write.

            Told apart by 'orig_name', which is the name of the declaration an
            object came from and is its own name for everything the package
            wrote down (see 'Configuration.normalize' and
            'Project.get_object'). Asked of the object itself rather than of
            what it resolves to: an alias reports the source's configuration
            below, where its 'orig_name' is the source's name and not the
            alias's.

            An artifact is not a declaration either: a check registers it in
            the package so it can be asked for by name, and what is there
            depends on which checks ran in this process before the README was
            written ('Shape.artifact').

            An instance of an enrich says its own name as its 'orig_name', once
            it is made ('enrich.py'), so one is told by its name as well: it is
            named with its parameters, after an object that is here too.
            """

            def instance(name) -> bool:
                base, _ = parse_parameterized_name(name)
                return base != name and base in objects

            return sorted(
                name
                for name in objects
                if objects[name].config.get("orig_name", name) == name
                and not instance(name)
                and not getattr(objects[name], "artifact", False)
            )

        def add_section(kind, name, display_name, shape, render_cfg):
            config = shape.config

            if "type" in config and config["type"] == "alias" and "aliases" in exclude:
                return []

            # The same merge 'render_async()' performs when it decides what to
            # render: a shape's own 'render' section adds to, and overrides, the
            # package's. Without it a format enabled - or pointed at a different
            # prefix - on the shape alone renders a file that the README then
            # fails to find.
            #
            # A deep copy, like everywhere else 'render_cfg_merge()' is called:
            # the merge is in place, and the very same package configuration is
            # handed to every shape of the package below, so a shallow copy would
            # let one shape's settings leak into all the ones after it.
            render_cfg = render_cfg_merge(copy.deepcopy(render_cfg), config.get("render", None) or {})
            render_cfg = _readme_picture_cfg(render_cfg, self.config_obj.get("export"), config.get("export"))

            path = None
            if "path" in config:
                path = config["path"]
            else:
                path = name
                if "type" in config:
                    if config["type"] == "cadquery" or config["type"] == "build123d" or config["type"] == "sdf":
                        path += ".py"
                    elif config["type"] == "chili3d":
                        path += ".chili"
                    elif config["type"] == "openscad":
                        path += ".scad"
                    else:
                        path += "." + config["type"]
            # Linked only where there is a file to follow. An alias, an enrich
            # or a compound has no file of its own -- it points at another
            # object -- and a guessed '<name>.<type>' is a link to nothing.
            if not os.path.isfile(os.path.join(self.config_dir, path)):
                path = None

            columns = []
            src, test_image_path = self.readme_image_path(name, render_cfg, return_path, config)

            if src is None or not image_found(kind, name, src, test_image_path):
                # Nothing is wrong where no picture was to be made of it.
                say = pc_logging.debug if (kind, name) in (passed_over or ()) else pc_logging.warn
                say("Skipping rendering of %s: no image found at %s" % (name, test_image_path))
                return []
            img_text = _readme_image_markup(src, name)

            if path:
                img_text = '<a href="%s">%s</a>' % (from_document(path), img_text)
            columns += [img_text]

            if "desc" in config:
                columns += [config["desc"]]

            if "parameters" in config:
                # The values the picture beside them was made with: an enrich's
                # 'with:', and what an alias is named with ('cube;width=20'), are
                # what that object is, whatever the object it points at defaults to.
                parameters = "Parameters:<br/><ul>\n"
                for param_name, param in config["parameters"].items():
                    built_with = pc_parameters.parameter_value(param)
                    if "enum" in param:
                        value = "<ul>\n"
                        for enum_value in param["enum"]:
                            # As a value is held to its 'enum': a float's '8.8' is 8.8.
                            if pc_parameters.enum_lists(param, enum_value, built_with):
                                value += "<li><b>%s</b></li>\n" % enum_value
                            else:
                                value += "<li>%s</li>" % enum_value
                        value += "</ul>\n"
                    else:
                        value = built_with
                    parameters += "<li>%s: %s</li>\n" % (param_name, value)
                parameters += "</ul>\n"
                columns += [parameters]

            if "images" not in config and "desc" in config and "INSERT_IMAGE_HERE" in config["desc"]:
                config["images"] = list(
                    re.findall(
                        r"INSERT_IMAGE_HERE\(([^)]*)\)",
                        config["desc"],
                        re.MULTILINE,
                    ),
                )
            if "images" in config:
                images = "Input images:\n"
                for image in config["images"]:
                    # A file of the package, which it is relative to, or an address.
                    local = not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", str(image)) and not os.path.isabs(str(image))
                    images += (
                        '</br><img src="%s" alt="%s" style="width: auto; height: auto; max-width: 200px; max-height: 200px;" />\n'
                        % (
                            from_document(str(image)) if local else image,
                            image,
                        )
                    )
                columns += [images]

            if "aliases" in config:
                aliases = "Aliases:<br/><ul>"
                for alias in config["aliases"]:
                    aliases += "<li>%s</li>" % alias
                aliases += "</ul>"
                columns += [aliases]

            if hasattr(shape, "interfaces"):
                interfaces = "Interfaces:<br/>"
                for iface in shape.interfaces:
                    interfaces += "- %s<br/>" % iface.name
                columns += [interfaces]

            lines = ["### %s" % display_name]
            if len(columns) > 1:
                lines += ["<table><tr>"]
                lines += map(lambda c: "<td valign=top>" + c + "</td>", columns)
                lines += ["</tr></table>"]
            else:
                lines += columns
            lines += [""]
            return lines

        # Built first, like the sections below, and the heading only emitted if
        # anything came of it: an assembly that says it is slow may have no
        # picture, and a check registers the assemblies it leaves behind in the
        # package too (an artifact, see 'declared').
        if "assemblies" not in exclude:
            assembly_lines = []
            for name in declared(self.assemblies):
                shape = self.assemblies[name]
                if shape.config["type"] == "alias":
                    source_path = self.normalize(shape.config["source_resolved"])
                    shape = typing.cast(assembly.Assembly, self.ctx.get_assembly(source_path))
                    display_name = name + " (alias to " + shape.name + ")"
                else:
                    display_name = name
                assembly_lines += add_section("assembly", name, display_name, shape, render_cfg)
            if assembly_lines:
                lines += ["## Assemblies", ""]
                lines += assembly_lines

        if self.scenes and "scenes" not in exclude:
            # Listed as assemblies are, and only where something came of it, as
            # parts are: a scene is drawn like any assembly, and a package whose
            # stacks are arrangements rather than products (see
            # docs/design/simulation.md, section 7) should not lose them from
            # its README for being called what they are.
            scene_lines = []
            for name in declared(self.scenes):
                shape = self.scenes[name]
                if shape.config["type"] == "alias":
                    source_path = self.normalize(shape.config["source_resolved"])
                    shape = typing.cast(scene.Scene, self.ctx.get_scene(source_path))
                    display_name = name + " (alias to " + shape.name + ")"
                else:
                    display_name = name
                scene_lines += add_section("scene", name, display_name, shape, render_cfg)
            if scene_lines:
                lines += ["## Scenes", ""]
                lines += scene_lines

        if self.parts and "parts" not in exclude:
            # Built first, and the heading only emitted if anything came of it:
            # 'add_section' skips a part with no rendered image, and a package
            # where that is true of every part would otherwise get a "## Parts"
            # heading with nothing under it.
            part_lines = []
            shape_names = declared(self.parts)
            for name in shape_names:
                shape = self.parts[name]
                if shape.config["type"] == "alias":
                    source_path = self.normalize(shape.config["source_resolved"])
                    shape = typing.cast(Part, self.ctx.get_part(source_path))
                    display_name = name + " (alias to " + shape.name + ")"
                else:
                    display_name = name
                part_lines += add_section("part", name, display_name, shape, render_cfg)
            if part_lines:
                lines += ["## Parts", ""]
                lines += part_lines

        # Interfaces and sketches as parts are: the heading only over what came of
        # it. A package that pictures none of its sketches - it keeps them to
        # build its parts and scenes from - got a "## Sketches" heading with
        # nothing under it.
        for kind, section, heading, objects in (
            ("interface", "interfaces", "## Interfaces", self.interfaces),
            ("sketch", "sketches", "## Sketches", self.sketches),
        ):
            if not objects or section in exclude:
                continue
            kind_lines = []
            for name in declared(objects):
                kind_lines += add_section(kind, name, name, objects[name], render_cfg)
            if kind_lines:
                lines += [heading, ""]
                lines += kind_lines

        if self.software and "software" not in exclude:
            # A table rather than the per-object sections above: software has no
            # image to show and no parameters to enumerate, and what a reader
            # needs of it - which file, which version, is it pinned - is a few
            # short columns that are worth comparing side by side.
            lines += ["## Software"]
            lines += [""]
            lines += [
                "| Software | Version | File | Hash | Description |",
                "| --- | --- | --- | --- | --- |",
            ]
            for name in sorted(self.software.keys()):
                software = self.software[name]
                config = software.config
                file_text = ""
                if software.path:
                    # From the document, the way a part's source file is linked
                    # above.
                    file_path = from_document(os.path.relpath(software.path, self.config_dir))
                    file_name = os.path.basename(software.path)
                    if software.is_local_file():
                        # The package carries the file, so the README can link
                        # straight at it. What 'fileFrom' pulls in is not in the
                        # repository at all, and a link to where it is not is
                        # worse than the name of the file it will be saved as.
                        file_text = "[%s](%s)" % (_readme_cell(file_name), _readme_cell(file_path))
                    else:
                        file_text = "`%s`" % _readme_cell(file_name)
                        file_url = config.get("fileUrl")
                        if file_url:
                            file_text += " from [%s](%s)" % (
                                _readme_cell(config.get("fileFrom", "url")),
                                _readme_cell(file_url),
                            )
                declared_hash = software.declared_hash()
                lines += [
                    "| %s | %s | %s | %s | %s |"
                    % (
                        _readme_cell(name),
                        # A numeric "version: 0" is a version like any other, and
                        # the schema allows one; 'or ""' would render it blank.
                        _readme_cell("" if config.get("version") is None else config.get("version")),
                        file_text,
                        "`%s`" % _readme_cell(declared_hash) if declared_hash else "",
                        _readme_cell(software.desc or ""),
                    )
                ]
            lines += [""]

        if footer:
            lines += [
                "<br/><br/>",
                "",
                "*Generated by [PartCAD](https://partcad.org/)*",
            ]
        return lines


# Filled here rather than in the class body: the lock classes are nested in it,
# and the configuration classes are imported above it. One table per question,
# and both keyed by kind, so that adding a kind is one entry in each rather than
# a branch in three methods.
Project.OBJECT_KIND_LOCKS = {
    "sketch": Project.SketchLock,
    "part": Project.PartLock,
    "assembly": Project.AssemblyLock,
    "scene": Project.SceneLock,
}
Project._CREATE_BY_KIND = {
    "sketch": (sketch_config.SketchConfiguration, sfa.SketchFactoryAlias, "get_sketch_config"),
    "part": (part_config.PartConfiguration, pfa.PartFactoryAlias, "get_part_config"),
    "assembly": (assembly_config.AssemblyConfiguration, afa.AssemblyFactoryAlias, "get_assembly_config"),
    "scene": (scene_config.SceneConfiguration, scnf.SceneFactoryAlias, "get_scene_config"),
}
Project.OBJECT_KIND_CONFIG_CLASSES = {
    **{kind: how[0] for kind, how in Project._CREATE_BY_KIND.items()},
    "provider": plugin_config.PluginConfiguration,
    "repository": plugin_config.PluginConfiguration,
    "software": software_config.SoftwareConfiguration,
}
