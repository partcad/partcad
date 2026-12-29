#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Opening an object in a third-party application, on the machine the client runs on.

This is a client's job by construction, and it is why the code sits here rather
than behind an RPC method. A daemon can be remote: "open this in FreeCAD" sent to
one would start a window on somebody else's desk, on a machine that may have no
display at all -- and the file named on the command line is the client's own,
found by a path that means nothing on the other side of the wire. So the opening
is done here, and the VS Code extension reaches this code by running `pc ide open`
rather than by reimplementing it in TypeScript.

**An application is an `open:` plugin.** Each entry of an `open:` section -- the
ones PartCAD ships in `//builtin/open`, and any a package declares -- says where
the application is installed on each operating system, what to run it as, an
optional ``container:`` to run it in where it is not installed (the same shape a
plugin's implementation declares), and an ordered list of the ``formats:`` it
opens. Nothing in it is code; what is code is here, once, for every application.

**The formats decide what the application is handed.** An object whose own
format is on the list is opened as it is. One that is not is converted to the
first format on the list PartCAD can write -- a CadQuery script into STEP for
FreeCAD, a STEP into STL for Blender -- and the application is handed that.
Conversion is CAD work, so it is not done here: the caller passes a
``transcode`` callback, and `pc ide open` implements it as the daemon's
`adhoc.convert`. The copy is written under the workspace's own state directory,
never beside the source.

**And `pc ide open` waits.** It returns when the application does, so that what
somebody did in it can be brought back: an object opened as it is was edited
where it lives; one that was converted is converted back into its own format and
written over its source -- when its source is a file PartCAD can write. A script,
an alias, an extrude has no file a STEP could be written back into, so the edited
copy is kept and its path reported instead. Nothing is written when nothing
changed.

Two ways to run an application, tried in this order:

* **Natively**, when the machine has it installed. Nothing is containerised, and
  the application sees the file at the path the user typed.
* **In a container**, when it is not, Docker is available, and the caller passed
  ``use_docker``. Started by `partcad_utils.containers`, like every container
  PartCAD starts -- named after the application, its image and how it is set
  up, labelled for `pc system prune`, and replaced rather than reused when it no
  longer matches. Its home directory is a volume of its own, so the preferences
  and add-ons somebody gave it survive the container being replaced. Files reach
  it by mount -- the workspace at the path it has here -- or, with
  ``useDockerRemote``, by upload: the file goes with the command and comes back
  when the application exits.

A containerised GUI needs an X server on the host, which is the one place where
this cannot paper over the difference between platforms. On Linux the display is
usually a socket that can simply be shared, cookie and all; on macOS and Windows
-- and on Linux over a forwarded display -- it is a TCP connection to an X server
the user has to install and allow. When it is missing they are told which one to
install and what to run, rather than given a container that silently never shows
a window.
"""

import contextlib
import functools
import glob
import hashlib
import json
import os
import platform
import posixpath
import re
import shlex
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, overload

from partcad_utils import containers, exporter_identity
from partcad_utils.container_image import expand
from partcad_utils.workspace import (
    EndpointError,
    determine_root_path,
    prepare_user_dir,
    resolved_state_dir,
    socket_path,
)

from . import __version__, object_types

__all__ = [
    "ExternalToolError",
    "OpenResult",
    "Tool",
    "TOOLS",
    "builtin_tools",
    "copy_format",
    "describe_tools",
    "merge_tools",
    "file_or_object",
    "object_copy_dir",
    "object_copy_path",
    "open_file",
    "opens_in_place",
    "own_file",
    "write_object_copy",
    "tool_from_declaration",
    "tool_names",
    "tools_from_section",
    "transcode_path",
    "use_tools",
]

# How long to wait for a question to the container runtime. Generous enough for
# a busy daemon, short enough that a wedged one is reported rather than hanging
# an editor.
DOCKER_TIMEOUT = 60.0

# An application that returns sooner than this, having changed nothing, most
# likely handed the file to a copy of itself that was already running and
# exited -- which leaves nothing here to wait for. Said, rather than reported as
# "no changes", because the edits will happen and will not be brought back.
HANDOFF_SECONDS = 3.0

# Where an application's home directory is inside its container: a volume per
# application, so that what somebody configured outlives the container.
CONTAINER_HOME = "/partcad-home"


class ExternalToolError(Exception):
    """No way to open the file, with a message saying what would fix that."""


def _extension_of(path: str) -> str:
    """The extension of ``path``, lowercased and with its dot kept.

    With the dot, because that is how every extension a tool declares is written
    -- `ownFormats`, `imports` and `sceneExtensions` alike -- so a comparison
    needs no stripping at either end.
    """
    return os.path.splitext(path)[1].lower()


def _export_target(scene_type: str) -> str:
    """How ``scene_type`` has to be spelled for `pc design export -t` to resolve it.

    A format PartCAD implements is asked for by name. One an engine's plugin
    implements is not PartCAD's to resolve, so the package that declares it has
    to be named -- and which of the two this is is exactly whether PartCAD has an
    extension for it.
    """
    if scene_type in object_types.SCENE_TYPE_EXTENSION:
        return scene_type
    return "<package>:" + scene_type


@overload
def _bare_type(object_type: str) -> str: ...


@overload
def _bare_type(object_type: None) -> None: ...


def _bare_type(object_type: Optional[str]) -> Optional[str]:
    """An object type without the package that declares it.

    'sim-mujoco:mjcf' and 'mjcf' are one format asked for in two places: the
    first is how an object in some other package declares it, the second is what
    the package implementing it calls it in its own `open:` entry. Comparing the
    part after the last ':' is what makes those the same answer.

    None stays None, so that two tools declaring no scene type at all do not
    come out equal.
    """
    if object_type is None:
        return None
    return object_type.rsplit(":", 1)[-1].lower()


def _format_name(value: str) -> str:
    """A format as a declaration spells it -- 'STEP', '.stl', 'kicad_pro' -- as one comparable name."""
    return str(value).strip().lower().lstrip(".")


@dataclass(frozen=True)
class Tool:
    """A third-party application PartCAD knows how to launch: one `open:` entry.

    Everything platform-specific about finding one is data, so that adding the
    second tool is a table entry rather than another copy of the logic below.
    """

    name: str
    display_name: str
    # The image the application's container is created from when the machine
    # has no local copy -- `container: {image: ...}` in a declaration, or the
    # older `image:`. Empty for an application whose declaration names none: a
    # package may know where a tool is installed without there being a
    # container to fall back to.
    image: str = ""
    # The interpreter PartCAD's service runs on inside that container. An image
    # whose `python3` is not on PATH says where its is.
    container_python: str = "python3"
    # What the application opens, most preferred first: PartCAD types ('step',
    # 'stl', 'mjcf') and the extensions of the application's own formats
    # ('blend', 'kicad_pro'). An object whose format is on the list is opened as
    # it is; one that is not is converted to the first entry PartCAD can write.
    # Empty means the application is handed whatever it is asked to open.
    formats: Tuple[str, ...] = ()
    # Executable names to look for, both on this machine's PATH and inside the
    # container. Ordered: the first one found wins.
    binaries: Tuple[str, ...] = ()
    # macOS application bundles, looked for under /Applications and ~/Applications.
    macos_apps: Tuple[str, ...] = ()
    # The executable inside the macOS bundle, relative to it, for an application
    # that is handed arguments rather than a document.
    macos_executable: Optional[str] = None
    # Windows install locations, as globs relative to the directories in
    # `windows_roots`, so a versioned directory name still matches.
    windows_globs: Tuple[str, ...] = ()
    flatpak_id: Optional[str] = None
    # Extra arguments the application needs before the file name, if any.
    args: Tuple[str, ...] = field(default_factory=tuple)
    # The same, for one executable in particular. Gazebo's world file is
    # `gz sim <world>` through the current command and a bare `gazebo <world>`
    # through the old one, and which of the two is on the machine decides.
    binary_args: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    # Arguments after those, that a release of the application may not accept:
    # FreeCAD's `--disable-addon Start`, which keeps its Start page from covering
    # the file it was handed, is FreeCAD 1.1's, and 1.0 refuses to start on an
    # option it does not know. An application that exits with an error at once,
    # having changed nothing, is run again without them (see `_try_without`).
    optional_args: Tuple[str, ...] = ()
    # Extensions this application actually opens, when the file it is handed is
    # not one of them and one of these sits beside it. A PartCAD `kicad` part
    # *is* the STEP file KiCad's CLI writes out of the board; the board itself --
    # what somebody opening KiCad means -- is the project file next to it.
    companions: Tuple[str, ...] = ()
    # How the file reaches the application, when being the last argument is not
    # it, as templates: `{path}` is the file name. Blender imports anything but
    # its own `.blend` through a line of Python, and reads the name from after
    # `--` on its command line -- so the name is still an argument of its own,
    # which is what lets it be sent to a container on another machine.
    # `{path_repr}`, the name quoted inside another argument, still works where
    # the file is shared, and cannot be sent.
    file_args: Tuple[str, ...] = ()
    # The PartCAD *scene* type this application reads, and the extensions a file
    # of it is stored in -- from the older `sceneType`/`sceneExtensions`, which
    # are also how a format two engines store under one extension (MJCF and
    # SDFormat both in `.xml`) is told apart by its declared type.
    scene_type: Optional[str] = None
    scene_extensions: Tuple[str, ...] = ()
    # Which of the older format fields the declaration used. They still work --
    # a package published against an older PartCAD must not stop opening -- and
    # `pc ide open` says once that `formats:` is how to say it now.
    deprecated: Tuple[str, ...] = ()

    @property
    def role(self) -> str:
        """What its container is for, in the container's name: ``open-<tool>``."""
        return "open-" + self.name

    @property
    def format_set(self) -> frozenset:
        return frozenset(_format_name(f) for f in self.formats)

    def launch_args(self, executable: str) -> Tuple[str, ...]:
        """The arguments that go before the file name for this executable.

        Keyed on the name of the program itself, so it answers for a binary
        found on the PATH, in a container, or under a Windows install alike. A
        launcher that is not the program -- macOS's `open -a`, `flatpak run` --
        has no entry and gets `args`, which is right: each of those bundles one
        front end and knows which of its own arguments to supply.
        """
        stem = os.path.splitext(os.path.basename(executable))[0]
        return self.binary_args.get(stem, self.args)

    def command_line(self, launcher: List[str], path: str, optional: bool = True) -> List[str]:
        """The whole command that opens ``path`` in this application through ``launcher``.

        ``launcher`` is what runs it -- its executable, `flatpak run <id>`, or
        macOS's `open -W -n -a <bundle>` -- followed by `launch_args`, then the
        `optional_args` unless ``optional`` is false, then the file. Every one
        of them an argument of its own, never a line for a shell to split: a
        file name with spaces in it is one argument from here to the
        application.

        `open -a` is the exception to the order. It opens what it is given as
        documents and hands the application only what follows `--args`, so the
        file goes before that and every other argument after it -- before them
        all, an argument meant for the application went to `open` instead, which
        refused it.
        """
        arguments = list(self.launch_args(launcher[-1])) + (list(self.optional_args) if optional else [])
        files = list(self.file_arguments(path))
        if launcher[:1] == ["open"] and "-a" in launcher:
            documents = files if files == [path] else []
            arguments += [] if documents else files
            return list(launcher) + documents + (["--args"] + arguments if arguments else [])
        return list(launcher) + arguments + files

    def file_arguments(self, path: str) -> Tuple[str, ...]:
        """The arguments that name ``path`` to this application.

        The path itself for every application that takes a file name; see
        `file_args` for the one that does not. An application's own file is
        named that way too even when it declares templates: what those are for
        is the *import* of something that is not one, and a `.blend` is opened
        rather than imported.
        """
        if not self.file_args:
            return (path,)
        if _extension_of(path).lstrip(".") in self._own_extensions():
            return (path,)
        return tuple(template.replace("{path_repr}", repr(path)).replace("{path}", path) for template in self.file_args)

    def embeds_path(self) -> bool:
        """Whether the file name is quoted *inside* an argument, where only a shared file can be named."""
        return any("{path_repr}" in template for template in self.file_args)

    def _own_extensions(self) -> frozenset:
        """The formats on the list that are not PartCAD's: the application's own, opened rather than imported."""
        known = set(object_types.PART_TYPE_IS_MESH) | set(object_types.SCENE_TYPE_EXTENSION)
        own = {f for f in self.format_set if f not in known and f not in object_types.EXTENSION_ALIASES}
        # The mesh extensions an importer reads are not the application's own,
        # whatever PartCAD calls them: 'ply', 'fbx', 'glb' are imported.
        return frozenset(f for f in own if f not in _IMPORTED_EXTENSIONS)

    def formats_of(self, path: str, object_type: Optional[str] = None) -> List[str]:
        """Every name the format of ``path`` goes by, as this application's list would spell it.

        A declared type that names a *scene format* decides it alone and the
        extension is not consulted: two scene formats can share one -- a Gazebo
        world and a MuJoCo model are both '.xml' -- and the declaration is the
        only thing that tells them apart. Any other declared type, or none,
        defers to the file: its extension, the PartCAD type that extension (or
        the declaration) makes it, and this application's scene type where the
        extension is one it stores that in.
        """
        if object_type:
            bare = _bare_type(object_type)
            if ":" in object_type or bare in object_types.SCENE_TYPE_EXTENSION:
                return [bare]
        found = []
        extension = _extension_of(path).lstrip(".")
        if extension:
            found.append(extension)
            alias = object_types.EXTENSION_ALIASES.get(extension)
            if alias:
                found.append(alias)
        part = object_types.readable_type(path, object_type)
        if part:
            found.append(part)
        scene = object_types.readable_scene_type(path, object_type)
        if scene:
            found.append(scene)
        if self.scene_type and extension and "." + extension in self.scene_extensions:
            found.append(_bare_type(self.scene_type))
        return list(dict.fromkeys(_format_name(f) for f in found))

    def opens(self, path: str, object_type: Optional[str] = None) -> bool:
        """Whether ``path`` can be handed to this application as it is."""
        if not self.formats:
            return True
        return any(name in self.format_set for name in self.formats_of(path, object_type))

    def reads_scenes(self) -> bool:
        """Whether this application reads a description of an arrangement rather than geometry.

        Said by its `sceneType`, not guessed from its formats: KiCad's are all
        its own and it reads no scene.
        """
        return bool(self.scene_type)

    def conversion_target(self) -> Optional[str]:
        """The first format on the list PartCAD can write a part into, or None."""
        for name in self.formats:
            if _format_name(name) in object_types.WRITABLE_PART_TYPES:
                return _format_name(name)
        return None

    def sketch_conversion_target(self) -> Optional[str]:
        """The first format on the list PartCAD can write a sketch into, or None.

        A drawing application's: CADCraft lists DXF, and a sketch held in SVG or
        written as a script reaches it as one.
        """
        for name in self.formats:
            if _format_name(name) in object_types.WRITABLE_SKETCH_TYPES:
                return _format_name(name)
        return None

    def file_for(self, path: str) -> str:
        """The file this application is really given, from the one it was handed.

        Unchanged unless the tool declares `companions` and the path is not one
        of them: then the first companion that exists beside it wins.
        """
        if not self.companions:
            return path
        stem, extension = os.path.splitext(path)
        if extension.lower() in self.companions:
            return path
        for companion in self.companions:
            candidate = stem + companion
            if os.path.isfile(candidate):
                return candidate
        return path


# Mesh extensions applications import that PartCAD does not write: they count as
# formats the application reads, never as its own project files.
_IMPORTED_EXTENSIONS = frozenset({"ply", "fbx", "x3d", "glb", "dae", "abc", "usd", "usdz"})


# Where the built-in declarations live inside the wheel. Found without importing
# `partcad`: this module is a client's and has to stay cheap to import, and the
# file is data -- the same reason `object_types` holds a copy of PartCAD's tables
# rather than reaching for them.
BUILTIN_OPEN_PACKAGE = ("partcad", "builtin", "open", "partcad.yaml")

# What a declaration calls each field of `Tool`. Spelled camelCase in YAML, like
# every other declaration PartCAD reads, and snake_case here.
DECLARATION_FIELDS = {
    "displayName": "display_name",
    "formats": "formats",
    "binaries": "binaries",
    "args": "args",
    "binaryArgs": "binary_args",
    "optionalArgs": "optional_args",
    "macosApps": "macos_apps",
    "macosExecutable": "macos_executable",
    "windowsGlobs": "windows_globs",
    "flatpakId": "flatpak_id",
    "companions": "companions",
    "fileArgs": "file_args",
    "sceneType": "scene_type",
    "sceneExtensions": "scene_extensions",
}

# The fields that are a sequence, so a declaration's list becomes the tuple the
# frozen dataclass wants.
_TUPLE_FIELDS = frozenset(
    {
        "formats",
        "binaries",
        "args",
        "optional_args",
        "macos_apps",
        "windows_globs",
        "companions",
        "file_args",
        "scene_extensions",
    }
)

# The fields a declaration used to say what an application opens with, before
# `formats:`. Read into `formats` when a declaration names no `formats` of its
# own, in an order that keeps what each meant: an application's own files first,
# then the format a solid was converted to, then the mesh formats it imports,
# then the scene type it reads. `sceneType` is not deprecated -- it is still what
# says an application reads scenes -- the other three are.
LEGACY_FORMAT_FIELDS = ("ownFormats", "meshVia", "imports", "sceneType")
DEPRECATED_FIELDS = ("ownFormats", "meshVia", "imports")


def _image_of(value: str) -> str:
    """An image reference as a declaration wrote it, pinned to this release where it says so.

    `{version}` pins an image PartCAD publishes to this release without the
    number being written down twice. Through `image_tag()`, not the bare
    version: a CI run that rebuilt the images has to reach *those*. And through
    `image_name()` for the owner, which is the same redirection one segment to
    the left; it only ever rewrites images in PartCAD's own namespace, so a
    tool a user declared keeps the image it named.
    """
    return expand(value, release=__version__)


def tool_from_declaration(name: str, config: dict) -> Tool:
    """One `open:` entry as a `Tool`.

    Unknown keys are ignored rather than refused. A declaration is read by
    whatever PartCAD the user has installed, and a tool declared by a package
    that knows about a field this release does not should still launch.
    """
    values: Dict[str, Any] = {"name": name, "display_name": name}
    for declared, field_name in DECLARATION_FIELDS.items():
        if declared not in config or config[declared] is None:
            continue
        value = config[declared]
        if field_name in _TUPLE_FIELDS:
            value = tuple(value) if isinstance(value, (list, tuple)) else (value,)
        elif field_name == "binary_args":
            value = {key: tuple(args) for key, args in (value or {}).items()}
        values[field_name] = value

    # The container, the way a plugin's implementation declares one: a mapping
    # with an image, or the image alone. `image:` at the top is how an entry
    # said it before there was a `container:`.
    container = config.get("container")
    if isinstance(container, str):
        container = {"image": container}
    if isinstance(container, dict) and container.get("image"):
        values["image"] = _image_of(container["image"])
        if container.get("python"):
            values["container_python"] = str(container["python"])
    elif config.get("image"):
        values["image"] = _image_of(config["image"])

    if "formats" not in values:
        legacy = []
        used = []
        for key in LEGACY_FORMAT_FIELDS:
            value = config.get(key)
            if not value:
                continue
            used.append(key)
            legacy += list(value) if isinstance(value, (list, tuple)) else [value]
        if legacy:
            values["formats"] = tuple(dict.fromkeys(_format_name(v) for v in legacy))
            values["deprecated"] = tuple(key for key in used if key in DEPRECATED_FIELDS)
    return Tool(**values)


def tools_from_section(section: dict) -> Dict[str, Tool]:
    """Every entry of one `open:` section, as tools."""
    if not isinstance(section, dict):
        return {}
    return {name: tool_from_declaration(name, config) for name, config in section.items() if isinstance(config, dict)}


def _builtin_declarations() -> dict:
    """The `open:` section of the package that ships inside `partcad`.

    Read off disk rather than through a context, because `pc ide open` has none and
    is not going to acquire one: it is handed a path, the file is already there,
    and needing the package graph to answer "where is FreeCAD" would make the
    command depend on a workspace it has nothing to do with. A tool a *package*
    declares is the case that does need the graph, and that one is answered by
    the daemon -- see `merge_tools()`.
    """
    import importlib.util

    spec = importlib.util.find_spec("partcad")
    if spec is None or not spec.submodule_search_locations:
        return {}
    root = os.path.dirname(list(spec.submodule_search_locations)[0])
    path = os.path.join(root, *BUILTIN_OPEN_PACKAGE)
    if not os.path.isfile(path):
        return {}
    import yaml

    with open(path, encoding="utf-8") as f:
        return (yaml.safe_load(f) or {}).get("open") or {}


@functools.lru_cache(maxsize=1)
def builtin_tools() -> Dict[str, Tool]:
    """The applications PartCAD itself declares.

    Cached: the file is inside the installation and cannot change under a
    running process, and `pc ide open` asks for it on a path where an editor's
    context menu is waiting.
    """
    return tools_from_section(_builtin_declarations())


def merge_tools(declared: Optional[dict] = None) -> Dict[str, Tool]:
    """The built-in applications, plus whatever a workspace's packages declare.

    `declared` is an `open:` section the caller obtained from somewhere that has
    the package graph -- in practice the daemon, which is the only side that
    does. A package's entry wins over a built-in of the same name, which is what
    lets the plugin for an engine own the tool for it once it is published.
    """
    tools = dict(builtin_tools())
    tools.update(tools_from_section(declared or {}))
    return tools


# What `pc ide open` opens a file in when the user names no application. A string
# rather than a reference to one of the entries, because the entries are data
# now and this is the one of them PartCAD treats as special.
DEFAULT_TOOL = "freecad"

# The tools `pc ide open --with` accepts. Each is a declaration, not a branch
# anywhere below. Replaced wholesale by `use_tools()` when a caller has asked
# the daemon what the workspace's packages declare.
TOOLS: Dict[str, Tool] = merge_tools()

# Which package declared each of `TOOLS` that a package declared, as the daemon
# said: the one PartCAD asks for a scene in that application's format
# ('<package>:mjcf'), and what `--list-supported` says an application is from.
# A built-in is in none, and neither is an application of a daemon from before
# the daemon said.
TOOL_PACKAGES: Dict[str, str] = {}

# Where PartCAD's own applications are declared.
BUILTIN_PACKAGE = "//builtin/open"


def use_tools(declared: Optional[dict], packages: Optional[dict] = None) -> None:
    """Add the applications a workspace's packages declare to this process.

    Called by `pc ide open` once, before it looks a tool up, with whatever the
    daemon reported -- ``packages`` being which package declared each. A no-op
    when nothing was declared or the daemon could not be reached, which is what
    keeps the command working with no daemon at all -- for every tool PartCAD
    itself ships, which is the common case.
    """
    if not declared:
        return
    TOOLS.clear()
    TOOLS.update(merge_tools(declared))
    TOOL_PACKAGES.clear()
    TOOL_PACKAGES.update(
        {name: package for name, package in (packages or {}).items() if name in declared and isinstance(package, str)}
    )


def describe_tools() -> List[dict]:
    """Every application that can be named here, as `--list-supported` reports it.

    For each, what it opens and how it would be run on this machine right now:
    installed here (``installed``, the command), or not, and then whether there
    is an image to run it from (``image``). Looking for an installation costs a
    `flatpak info` at most; nothing is started and no container runtime is asked.
    """
    described = []
    for name, spec in TOOLS.items():
        installed = native_command(spec)
        described.append(
            {
                "name": name,
                "displayName": spec.display_name,
                "formats": list(spec.formats),
                "sceneType": spec.scene_type,
                "package": TOOL_PACKAGES.get(name, BUILTIN_PACKAGE if name in builtin_tools() else None),
                "installed": None if installed is None else " ".join(installed),
                "image": spec.image or None,
            }
        )
    return described


def tool_names() -> List[str]:
    """The tools that can be named, in the order they are offered."""
    return list(TOOLS)


@dataclass
class OpenResult:
    """What was opened, how, and what became of what was done in it."""

    tool: str
    # "native" or "docker": which of the two routes below actually ran.
    method: str
    path: str
    command: List[str]
    detail: str
    # The file the caller named, when the application was given another one --
    # the board beside a KiCad part's STEP, the copy converted out of a solid.
    source: Optional[str] = None
    # Whether the file the application was given is different now.
    changed: bool = False
    # Where the edit went, when it went where the object lives: the source
    # itself, edited in place or converted back into its own format.
    written_back: Optional[str] = None
    # Where the edit is, when it could not go there: a converted copy of an
    # object whose source is a script, an alias, an extrude -- nothing a STEP
    # could be written back into.
    edited: Optional[str] = None
    # What the application exited with, where that is known.
    exit_code: Optional[int] = None
    # The object the file is a copy of, when it is one -- `pc ide open
    # <object>` of an object with no file of its own it could hand over.
    object: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "ok": True,
            "tool": self.tool,
            "method": self.method,
            "path": self.path,
            "source": self.source,
            "object": self.object,
            "command": list(self.command),
            "detail": self.detail,
            "changed": self.changed,
            "writtenBack": self.written_back,
            "edited": self.edited,
            "exitCode": self.exit_code,
        }


@dataclass
class OpenAttempt:
    """What `open_file` has tried so far, so that a caller can say so when it fails.

    Filled in as it goes, so it is there whatever stops it -- a refusal, a
    conversion the daemon could not do, an application or a container that would
    not start, or a bug -- and `pc ide open --json` reports it beside the error.
    A failure used to say *why* and never *what*: whether PartCAD had run the
    application installed on this machine or tried a container, which is the
    first thing anybody has to know to put it right.
    """

    # The application's name, as a person reads it.
    application: Optional[str] = None
    # "native" or "docker", once one of the two routes has been chosen.
    method: Optional[str] = None
    # What runs it: the local command for "native", the image for "docker".
    runner: Optional[str] = None
    # The application's command line, once there is one: here, or in its container.
    command: Optional[List[str]] = None
    # The container it runs in, once there is one.
    container: Optional[str] = None
    # What the application exited with, once it has.
    exit_code: Optional[int] = None
    # Every progress line, in order: what `pc ide open` prints without --json.
    steps: List[str] = field(default_factory=list)

    def summary(self) -> Optional[str]:
        """One sentence saying which route was tried; None before one was chosen."""
        if self.method == "native":
            return "PartCAD tried to run %s installed on this machine (%s)." % (self.application, self.runner)
        if self.method == "docker":
            where = "the '%s' container" % self.container if self.container else "a container"
            image = " from the image %s" % self.runner if self.runner else ""
            return "%s is not installed on this machine, so PartCAD tried to run it in %s%s." % (
                self.application,
                where,
                image,
            )
        return None

    def to_dict(self) -> dict:
        return {
            "method": self.method,
            "attempted": self.summary(),
            "command": None if self.command is None else list(self.command),
            "container": self.container,
            "exitCode": self.exit_code,
            "steps": list(self.steps),
        }


def _digest(path: str) -> Optional[str]:
    """What a file holds, as a digest -- None when it is not there."""
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def _tree_digest(directory: str) -> Optional[str]:
    """What a directory holds, as one digest: names and contents, nothing about times."""
    if not os.path.isdir(directory):
        return None
    digest = hashlib.sha256()
    for top, dirs, files in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if d not in (".git", "__pycache__"))
        for name in sorted(files):
            path = os.path.join(top, name)
            digest.update(os.path.relpath(path, directory).encode("utf-8"))
            digest.update((_digest(path) or "").encode("utf-8"))
    return digest.hexdigest()


def open_file(
    path: str,
    tool: str = DEFAULT_TOOL,
    use_docker: bool = False,
    image: Optional[str] = None,
    log: Optional[Callable[[str], None]] = None,
    object_type: Optional[str] = None,
    transcode: Optional[Callable[..., None]] = None,
    mode: Optional[str] = None,
    object_kind: Optional[str] = None,
    attempt: Optional[OpenAttempt] = None,
    download: Optional[Callable[[containers.PullProgress], None]] = None,
    copy_of: Optional[str] = None,
    workspace: Optional[str] = None,
) -> OpenResult:
    """Open ``path`` in ``tool``, wait for it to close, and bring back what was done in it.

    ``use_docker`` is the caller's permission to fall back to a container, not a
    demand for one: a machine with the application installed uses it either way.

    ``object_type`` is the PartCAD type the object was declared with, when the
    caller knows it -- the VS Code tree does, and a file name does not always
    say (a '.py' is three different script types).

    ``transcode`` is how a file this application cannot open becomes one it can,
    and how an edit to that copy goes back into the object's own format. Called
    as ``transcode(source, source_type, target, target_type, kind)`` -- ``kind``
    is "part", "sketch" or "scene" -- and expected to leave ``target`` on disk. It is CAD
    work, so it belongs to the daemon; a caller that passes none can still open
    anything the application reads as it is.

    ``mode`` is the transfer mode for a container (see
    `partcad_utils.containers`); the configuration's when it is None.

    ``object_kind`` is "sketch" for a file that holds a sketch, which is
    converted between sketch formats -- into a drawing, for an application that
    opens drawings -- rather than between part formats. Needed because the type
    does not say: a 'cadquery' file is a part or a sketch depending on which
    section declared it. Anything else, or None, is a part; whether the file is
    a scene is the application's to say.

    ``attempt`` is filled in with what was tried, as it is tried -- which route,
    which command, which container, every progress line -- so that a caller
    holding one can say what PartCAD did when this raises (see `OpenAttempt`).

    ``download`` is told how far the download of a container's image has got,
    while it runs: the first open of a containerised application fetches an
    image that can take minutes (see `_fetch_image`).

    ``copy_of`` names the object ``path`` is a copy of, made for this open
    (`write_object_copy`): a change to any file of it -- the copy's directory
    is what is compared -- has nowhere to go back to, so the directory is kept,
    moved aside under a name of its own (`_keep_edited`), and the file is said
    to be there (``edited``), never reported as written back into the object.

    ``workspace`` is the workspace the file belongs to, when the caller knows
    and the file cannot say: a copy made for this open is under the
    workspace's state directory, which is in no workspace of its own.
    """
    record = attempt if attempt is not None else OpenAttempt()

    def say(message: str) -> None:
        record.steps.append(message)
        if log is not None:
            log(message)

    spec = TOOLS.get(tool)
    if spec is None:
        raise ExternalToolError(
            "Unknown application '%s'. PartCAD can open files in: %s." % (tool, ", ".join(tool_names()))
        )
    record.application = spec.display_name

    named = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(named):
        raise ExternalToolError("No such file: %s" % named)
    resolved = spec.file_for(named)

    # The workspace is worked out from the file the caller named, before any
    # conversion: a converted copy lives under that workspace's own state
    # directory, and asking which workspace *it* is in would answer with the
    # state directory itself.
    root = workspace or _workspace_for(resolved)
    if spec.reads_scenes():
        kind = "scene"
    else:
        kind = "sketch" if object_kind == "sketch" else "part"
    target_type = None
    opened = resolved
    if not spec.opens(resolved, object_type):
        if kind == "scene":
            opened, target_type = _transcode_scene(spec, resolved, root, object_type, transcode, say)
        elif kind == "sketch":
            opened, target_type = _transcode_sketch(spec, resolved, root, object_type, transcode, say)
        else:
            opened, target_type = _transcode(spec, resolved, root, object_type, transcode, say)

    # The whole directory where the application opens a project rather than a
    # file: KiCad saves the board beside the project it was handed. And the
    # whole directory of a copy of an object, which is every file the copy is
    # made of -- a model and its meshes, any of which can be what was edited.
    copy_dir = None
    if copy_of is not None and _is_within(opened, object_copy_dir(root, copy_of)):
        copy_dir = object_copy_dir(root, copy_of)
    watched = copy_dir or (os.path.dirname(opened) if spec.companions else None)

    def state() -> Optional[str]:
        return _tree_digest(watched) if watched else _digest(opened)

    before = state()

    native = native_command(spec)
    if native is not None:
        command = spec.command_line(native, opened)
        record.method, record.runner, record.command = "native", " ".join(native), command
        say(
            "Opening %s in %s, installed on this machine (%s). Close %s to continue."
            % (opened, spec.display_name, record.runner, spec.display_name)
        )
        started = time.monotonic()
        record.exit_code = _launch(command)
        elapsed = time.monotonic() - started
        if _refused_optional(spec, record.exit_code, elapsed, lambda: state() == before, say):
            command = spec.command_line(native, opened, optional=False)
            record.command = command
            started = time.monotonic()
            record.exit_code = _launch(command)
            elapsed = time.monotonic() - started
        method, detail = "native", "%s is installed on this machine (%s)." % (spec.display_name, record.runner)
    else:
        if not use_docker:
            raise ExternalToolError(
                "%s was not found on this machine.\n"
                "Install it, or let PartCAD run it in a container: pass --use-docker to `pc ide open` "
                "(the 'partcad.open.useDocker' setting in the VS Code extension)." % spec.display_name
            )
        record.method, record.runner = "docker", image or spec.image
        say("%s is not installed on this machine, so PartCAD runs it in a container." % spec.display_name)
        started = time.monotonic()
        command, detail = _open_in_container(
            spec, opened, root, image, say, mode, record, download, unchanged=lambda: state() == before
        )
        elapsed = time.monotonic() - started
        method = "docker"

    after = state()
    result = OpenResult(
        tool=spec.name,
        method=method,
        path=opened,
        source=None if opened == named else named,
        command=command,
        detail=detail,
        changed=after != before,
        exit_code=record.exit_code,
        object=copy_of,
    )
    if method == "native":
        _explain_exit(result, spec, elapsed)
    if not result.changed:
        return result

    if copy_of is not None and target_type is None:
        # A copy made for this open, edited as it is: there is no file of the
        # object's own to bring the edit back into. Kept under a name of its
        # own, since the next open of the object writes a fresh copy where this
        # one is -- which would be over the edit.
        result.edited = _keep_edited(copy_dir, opened, say) if copy_dir else (watched or opened)
        return result
    if target_type is None:
        # Opened as it is: the edit is already where the object lives.
        result.written_back = watched or opened
        return result
    _bring_back(spec, result, resolved, opened, target_type, object_type, kind, transcode, say)
    return result


def shell_command(args: List[str]) -> str:
    """``args`` as one line a person can paste into this machine's shell: quoted where a path has a space."""
    if os.name == "nt":  # pragma: no cover - exercised only on Windows
        return subprocess.list2cmdline(args)
    return shlex.join(args)


def _refused_optional(
    spec: Tool,
    exit_code: Optional[int],
    elapsed: float,
    unchanged: Callable[[], bool],
    say: Callable[[str], None],
) -> bool:
    """Whether the application most likely refused its `optional_args`, said when it did.

    What that looks like: an error exit within `HANDOFF_SECONDS`, having
    changed nothing. FreeCAD 1.0 prints "unrecognised option '--disable-addon'"
    and exits 1 before it opens a window, which is that exactly -- and every
    release since takes the option, so the second launch is only ever made for
    a release that never showed anything the first time. The caller launches it
    again without them.
    """
    if not spec.optional_args or not exit_code or elapsed >= HANDOFF_SECONDS or not unchanged():
        return False
    say(
        "%s exited with status %s after %.1f seconds, having changed nothing: this release of it most likely "
        "does not accept %s, so PartCAD opens it again without."
        % (spec.display_name, exit_code, elapsed, " ".join(spec.optional_args))
    )
    return True


def _explain_exit(result: OpenResult, spec: Tool, elapsed: float) -> None:
    """Add to ``result.detail`` what the way a local application exited says.

    Its output goes nowhere -- it runs in a session of its own and has to
    outlive this process -- so its exit status and how long it ran are what
    there is to go on when it never showed a window.
    """
    if not result.changed and elapsed < HANDOFF_SECONDS:
        if result.exit_code:
            # Not a hand-off: a copy handing the file to another one exits
            # cleanly. One failing as it starts is far likelier.
            result.detail += (
                "\n%s exited with status %s after %.1f seconds, having changed nothing: it most likely failed "
                "to start. Run it in a terminal to see what it says: %s"
                % (spec.display_name, result.exit_code, elapsed, shell_command(result.command))
            )
        else:
            result.detail += (
                "\n%s returned at once. If it handed the file to a copy of itself that was already "
                "running, close that copy too -- PartCAD cannot see edits made there." % spec.display_name
            )
    elif result.exit_code:
        result.detail += "\n%s exited with status %s." % (spec.display_name, result.exit_code)


def _bring_back(spec, result, source, edited, edited_type, object_type, kind, transcode, say) -> None:
    """Convert an edited copy back into the object's own format, over its source -- where there is one."""
    if kind == "part":
        original_type = object_types.readable_type(source, object_type)
        writable = original_type in object_types.WRITABLE_PART_TYPES
    elif kind == "sketch":
        # An SVG sketch edited as a DXF goes back into the SVG; a sketch that is
        # a script does not.
        original_type = object_types.readable_sketch_type(source, object_type)
        writable = original_type in object_types.WRITABLE_SKETCH_TYPES
    else:
        original_type, writable = None, False
    if not writable or transcode is None:
        # A script, an alias, an extrude: nothing a converted file can be
        # written back into. The edit is kept where it was made and said so.
        result.edited = edited
        return
    say("Writing your changes back into %s..." % source)
    try:
        transcode(edited, edited_type, source, original_type, kind)
    except Exception as e:
        result.edited = edited
        result.detail += "\nYour changes are in %s; writing them back into %s failed: %s" % (edited, source, e)
        return
    result.written_back = source


# ---------------------------------------------------------------------------
# Making something the application can read out of what it cannot
# ---------------------------------------------------------------------------


def transcode_path(root: str, source: str, output_type: str) -> str:
    """Where the converted copy of ``source`` goes.

    Under the workspace's own directory on this machine -- the one that holds
    its daemon socket -- rather than beside the file, so nothing PartCAD
    generates turns up in `git status`, and so that it is inside what a
    container is given.

    The name carries a digest of the source path, so two parts called `cube` in
    different packages do not overwrite each other's copy, and is otherwise
    stable, so opening the same part twice reuses the same file.
    """
    digest = hashlib.sha256(os.path.realpath(source).encode("utf-8")).hexdigest()[:16]
    stem = os.path.splitext(os.path.basename(source))[0]
    return os.path.join(_state_dir(root), "open", "%s-%s.%s" % (stem, digest, output_type))


# What `file_or_object` answers: what `pc ide open` was handed is a file that is
# there, the name of an object, or spelled like either and to be found out.
FILE, OBJECT, EITHER = "file", "object", "either"

# A Windows drive at the front of a path, `C:\` or `C:/`. Matched as it is
# written rather than with `os.path.splitdrive`, which on Windows also reads
# '//pub/std' as the drive of '//pub/std/metric/m:bolt' -- a package taken for a
# network share.
_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")


def file_or_object(target: str) -> str:
    """What `pc ide open` was handed: `FILE`, `OBJECT`, or `EITHER`.

    `pc ide open` used to take a file, and an editor older than `pc adhoc ide
    open` still hands it one, so a file is still opened as one: a file that is
    there is `FILE`. A name that says which package it is in (`:` after it, as
    in `//pub/std/metric/m:bolt` or `:cube`) is `OBJECT`, and so is a bare name.

    What is left is spelled like a file -- a path (a separator, `~`, `.`, a
    drive), or a name ending in an extension an application opens -- and may be
    an object all the same: an object's name may have a `/` in it
    (`structure/u_channel_2`), or a dot. That is `EITHER`, which the package
    graph decides where there is one and a missing file is otherwise.

    Spelled the same on every operating system: a package is never a drive.
    """
    if os.path.isfile(os.path.expanduser(target)):
        return FILE
    drive = _DRIVE.match(target) is not None
    rest = target[2:] if drive else target
    if ":" in rest:
        return OBJECT
    if drive or rest.startswith(("~", ".")) or "/" in rest or "\\" in rest:
        return EITHER
    extension = _extension_of(rest).lstrip(".")
    if not extension:
        return OBJECT
    known = set(object_types.EXTENSION_TYPES) | set(object_types.EXTENSION_ALIASES)
    for spec in TOOLS.values():
        known |= spec.format_set
        known |= {c.lstrip(".").lower() for c in spec.companions + spec.scene_extensions}
    return EITHER if extension in known else OBJECT


def own_file(path: str, root: str) -> bool:
    """Whether ``path`` is a file of the workspace at ``root``, here: one an edit is worth writing back into.

    On this machine -- a daemon on another one answers with its own paths --
    inside the workspace, and not in PartCAD's state directory, where the files
    of the packages it imports are kept, and refetched over whatever was done to
    them.
    """
    return os.path.isfile(path) and _is_within(path, root) and not _is_within(path, resolved_state_dir())


def _keep_edited(copy_dir: str, opened: str, say: Callable[[str], None]) -> str:
    """Move the directory of an edited copy of an object aside, and return where the file opened is now.

    The whole directory, as ``<directory>-edited-<UTC time>``: the edit may be
    to any file of the copy -- a mesh rather than the model that names it --
    and a model kept apart from its meshes would no longer find them. The name
    says which object it is a copy of and which open it was edited in, and
    nothing a later open writes is ever called that. Left where it is, and said,
    should it not move: an edit is never lost to tidiness.
    """
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    kept = "%s-edited-%s" % (copy_dir, stamp)
    count = 1
    while os.path.exists(kept):
        count += 1
        kept = "%s-edited-%s-%d" % (copy_dir, stamp, count)
    try:
        os.replace(copy_dir, kept)
    except OSError as e:
        say("Your changes stay in %s, which the next open of this object writes over: %s" % (copy_dir, e))
        return opened
    return os.path.join(kept, os.path.relpath(opened, copy_dir))


def _object_stem(object_name: str) -> str:
    """The part of an object's name after its package and before its values, as a file name may hold it."""
    stem = object_name.rsplit(":", 1)[-1].split(";", 1)[0]
    return "".join(c if c.isalnum() or c in " ._-" else "_" for c in stem).strip(" .") or "object"


def object_copy_dir(root: str, object_name: str) -> str:
    """The directory the copy of an object made for `pc ide open <object>` is written into.

    Beside the converted copies of files (`transcode_path`), under the
    workspace's own state directory, for the same reasons: nothing PartCAD
    writes turns up in `git status`, and it is inside what a container is given.
    Named after the object and a digest of its whole name, values and all, so
    that two packages' `cube` do not share one -- and a directory per object,
    so that what an application saves beside one copy, or is handed with it (a
    model's meshes), is never taken for a change to another.
    """
    digest = hashlib.sha256(object_name.encode("utf-8")).hexdigest()[:16]
    return os.path.join(_state_dir(root), "open", "%s-%s" % (_object_stem(object_name), digest))


def object_copy_path(root: str, object_name: str, extension: str) -> str:
    """The file in `object_copy_dir` a copy of the object in one file is written to: ``<object>.<extension>``."""
    return os.path.join(
        object_copy_dir(root, object_name), "%s.%s" % (_object_stem(object_name), extension.lstrip("."))
    )


def _relative_name(name) -> Optional[str]:
    """``name`` as a path below a directory, '/'-separated; None for one that would leave it."""
    if not isinstance(name, str) or not name.strip():
        return None
    normal = posixpath.normpath(name.replace("\\", "/"))
    if normal in (".", "..") or normal.startswith(("../", "/")) or _DRIVE.match(normal) or ":" in normal:
        return None
    return normal


def write_object_copy(root: str, object_name: str, produced: dict, extension: str) -> str:
    """Write what `render.inline` sent for an object into its directory, and return the file to open.

    One file, as ``<object>.<extension>`` (`object_copy_path`). Several --
    ``files``, from a file type whose file refers to others beside it, an MJCF
    model and the meshes it names -- each at the name it was written under, so
    that the file opened finds the rest where it says they are; the one opened
    is the one in the format asked for, by its extension, or else the one
    `render.inline` names -- and when several are in it and neither says, the
    ambiguity is refused rather than guessed at. An edited copy of an earlier
    open was moved aside (`_keep_edited`), so nothing here writes over it.
    """
    from partcad_utils import framing

    directory = object_copy_dir(root, object_name)
    os.makedirs(directory, exist_ok=True)
    files = produced.get("files")
    if not files:
        path = object_copy_path(root, object_name, produced.get("extension") or extension)
        with open(path, "wb") as f:
            f.write(framing.as_bytes(produced.get("content")) or b"")
        return path

    written = []
    for entry in files:
        name = _relative_name((entry or {}).get("name"))
        content = framing.as_bytes((entry or {}).get("content"))
        if name is None or content is None:
            continue
        path = os.path.join(directory, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(content)
        written.append((name, path, content))
    if not written:
        raise ExternalToolError("None of the files written for %s could be kept here." % object_name)

    def named(candidates):
        """The one of ``candidates`` `render.inline` named, or None when it names none of them, or several.

        It names a file by its base name, which two in different directories
        can share; the bytes it sent with the name tell those apart.
        """
        by_name = [c for c in candidates if posixpath.basename(c[0]) == produced.get("filename")]
        if len(by_name) > 1:
            chosen = framing.as_bytes(produced.get("content"))
            by_name = [c for c in by_name if c[2] == chosen]
        return by_name[0][1] if len(by_name) == 1 else None

    wanted = "." + extension.lstrip(".").lower()
    matching = [c for c in written if _extension_of(c[0]) == wanted]
    if len(matching) == 1:
        return matching[0][1]
    if matching:
        # Several files in the format asked for -- a model and one it
        # includes. Only one of them is opened, and never a file of another
        # format: the one `render.inline` names, or the one at the top named
        # after the object, or none.
        chosen = named(matching)
        if chosen is not None:
            return chosen
        stem = _object_stem(object_name)
        top = [path for name, path, _ in matching if "/" not in name and posixpath.splitext(name)[0] == stem]
        if len(top) == 1:
            return top[0]
        raise ExternalToolError(
            "The copy of %s is %d %s files (%s), and PartCAD cannot tell which of them to open. Export it with "
            "'pc design export -O <directory>' and open the one that is the model with 'pc adhoc ide open'."
            % (object_name, len(matching), extension.upper(), ", ".join(c[0] for c in matching))
        )
    # None in the format asked for, by its extension: the file type writes
    # another, and the one `render.inline` names is the one it meant.
    chosen = named(written)
    return chosen if chosen is not None else written[0][1]


def opens_in_place(spec: Tool, path: str, object_type: Optional[str], kind: str) -> bool:
    """Whether ``open_file`` can take an object's own file and bring an edit back into it.

    The application opens it as it is -- which a scene declared from a file
    already in its engine's format is, so an MJCF scene of the workspace is
    MuJoCo's to edit where it lives, as a STEP part is FreeCAD's -- or it is a
    file PartCAD converts into something the application opens and back again:
    a STEP part for Blender, an SVG sketch for an application that opens
    drawings. Nothing else: a script, an alias, an assembly, or a scene in any
    other format has no file a converted copy could be written back into, and is
    better made by the package it belongs to (see `copy_format`).
    """
    if spec.opens(path, object_type):
        return True
    if kind == "part":
        return object_types.readable_type(path, object_type) in object_types.WRITABLE_PART_TYPES
    if kind == "sketch":
        return object_types.readable_sketch_type(path, object_type) in object_types.WRITABLE_SKETCH_TYPES
    return False


def copy_format(spec: Tool, kind: str) -> Tuple[Optional[str], str]:
    """The file type to ask for a copy of an object of ``kind`` in, for ``spec``: (type, its extension).

    The first format on the application's list PartCAD writes such an object
    into. A scene is written in the scene format the application reads, which
    belongs to the engine's package -- the package that declares the
    application -- so it is asked for by that package's name. None when the
    application opens nothing PartCAD can write such an object into.
    """
    if kind == "scene":
        if not spec.scene_type:
            return None, ""
        scene = _bare_type(spec.scene_type)
        extension = object_types.SCENE_TYPE_EXTENSION.get(scene) or (
            spec.scene_extensions[0].lstrip(".") if spec.scene_extensions else scene
        )
        if scene in object_types.SCENE_TYPE_EXTENSION or ":" in spec.scene_type:
            return spec.scene_type, extension
        package = TOOL_PACKAGES.get(spec.name)
        return ("%s:%s" % (package, scene) if package else scene), extension
    if kind == "sketch":
        target = spec.sketch_conversion_target()
        return target, object_types.SKETCH_TYPE_EXTENSION.get(target, target) if target else ""
    if not spec.formats:
        # An application that is handed whatever it is asked to open: STEP is
        # what a solid is exchanged as.
        return "step", object_types.PART_TYPE_EXTENSION.get("step", "step")
    target = spec.conversion_target()
    return target, object_types.PART_TYPE_EXTENSION.get(target, target) if target else ""


def _formats_named(spec: Tool) -> str:
    return ", ".join(f.upper() for f in spec.formats)


def _transcode(
    spec: Tool,
    source: str,
    root: str,
    object_type: Optional[str],
    transcode: Optional[Callable[..., None]],
    say: Callable[[str], None],
) -> Tuple[str, str]:
    """Convert ``source`` to the first format ``spec`` opens that PartCAD writes: (file, its type)."""
    source_type = object_types.readable_type(source, object_type)
    reason = object_types.PACKAGE_ONLY_TYPES.get((source_type or "").lower())
    if reason is not None:
        raise ExternalToolError(
            "%s cannot open %s: %s, so it only means anything inside a package and there is "
            "nothing here to convert.\n"
            "Export the object to a format %s opens first, and open that: pc design export -t %s -O <file> <object>"
            % (spec.display_name, source, reason, spec.display_name, spec.conversion_target() or "<type>")
        )
    target = spec.conversion_target()
    if target is None:
        raise ExternalToolError(
            "%s opens %s, and %s is none of them -- nor anything PartCAD can convert into one of them."
            % (spec.display_name, _formats_named(spec), source)
        )
    if source_type is None:
        candidates = object_types.types_of_extension(os.path.splitext(source)[1])
        raise ExternalToolError(
            "%s opens %s, and PartCAD cannot tell from its name what %s holds%s.\n"
            "Say so with --type ('pc ide open --type ...'); the VS Code extension passes the "
            "declared type of the object you clicked."
            % (
                spec.display_name,
                _formats_named(spec),
                source,
                (" (it could be: %s)" % ", ".join(candidates)) if candidates else "",
            )
        )
    if transcode is None:
        raise ExternalToolError(
            "%s opens %s, and %s is not one. Converting it needs the PartCAD daemon; "
            "run `pc ide open` rather than calling this directly." % (spec.display_name, _formats_named(spec), source)
        )
    extension = object_types.PART_TYPE_EXTENSION.get(target, target)
    return _produce(spec, source, source_type, root, target, extension, "part", transcode, say), target


def _transcode_sketch(
    spec: Tool,
    source: str,
    root: str,
    object_type: Optional[str],
    transcode: Optional[Callable[..., None]],
    say: Callable[[str], None],
) -> Tuple[str, str]:
    """Convert the sketch in ``source`` to the first format ``spec`` opens that PartCAD writes a sketch into.

    The drawing counterpart of `_transcode`: a sketch PartCAD reads (SVG, DXF,
    a CadQuery or build123d script) becomes a DXF for an application that opens
    drawings, through the same `adhoc.convert` a `pc adhoc convert sketch` sends.
    """
    target = spec.sketch_conversion_target()
    if target is None:
        raise ExternalToolError(
            "%s opens %s, and PartCAD writes a sketch into none of them (it writes: %s)."
            % (spec.display_name, _formats_named(spec), ", ".join(sorted(object_types.WRITABLE_SKETCH_TYPES)))
        )
    source_type = object_types.readable_sketch_type(source, object_type)
    if source_type is None:
        raise ExternalToolError(
            "%s opens %s, and PartCAD cannot tell what sketch %s holds -- it reads %s.\n"
            "Say so with --type ('pc ide open --kind sketch --type ...'); the VS Code extension passes the "
            "declared type of the sketch you clicked."
            % (
                spec.display_name,
                _formats_named(spec),
                source,
                ", ".join(sorted(object_types.SKETCH_TYPE_EXTENSION)),
            )
        )
    if transcode is None:
        raise ExternalToolError(
            "%s opens %s, and %s is not one. Converting it needs the PartCAD daemon; "
            "run `pc ide open` rather than calling this directly." % (spec.display_name, _formats_named(spec), source)
        )
    extension = object_types.SKETCH_TYPE_EXTENSION.get(target, target)
    return _produce(spec, source, source_type, root, target, extension, "sketch", transcode, say), target


def _transcode_scene(
    spec: Tool,
    source: str,
    root: str,
    object_type: Optional[str],
    transcode: Optional[Callable[..., None]],
    say: Callable[[str], None],
) -> Tuple[str, str]:
    """Convert ``source`` into the scene description ``spec`` reads: (file, its type).

    The counterpart of `_transcode` for an application that reads an arrangement
    rather than geometry, and it refuses far more often, for a reason that is
    structural rather than incidental: the format such an application reads
    belongs to that application's engine, and PartCAD does not implement it.
    `mjcf` is `partcad/partcad-sim-mujoco`'s and `world` is
    `partcad/partcad-sim-gazebo`'s -- the same packages the `open:` entries for
    MuJoCo and Gazebo come from -- so writing one means running that package's
    exporter, which means a package that imports it. A file handed to `pc ide open`
    has no package around it at all.

    So this converts only between formats PartCAD itself has, refuses the rest
    with the export command that does work, and is in practice a refusal. What
    it must never do is hand the application a file it cannot read and let it
    say something of its own.
    """
    assert spec.scene_type is not None  # what 'reads_scenes' asks before this is called
    source_type = object_types.readable_scene_type(source, object_type)
    reason = object_types.PACKAGE_ONLY_TYPES.get(source_type or "")
    if reason is not None:
        raise ExternalToolError(
            "%s cannot open %s: %s, so it only means anything inside a package and there is "
            "nothing here to convert.\n"
            "Export the scene from its package instead, and open that: pc design export -S -t %s -O <dir> <scene>"
            % (spec.display_name, source, reason, _export_target(spec.scene_type))
        )
    # The tool's own format, as PartCAD knows it. Absent for every engine format,
    # which is the ordinary case and the reason for the message below.
    extension = object_types.SCENE_TYPE_EXTENSION.get(spec.scene_type)
    if extension is None:
        raise ExternalToolError(
            "%s reads %s, and %s is not one.\n"
            "PartCAD cannot write %s here: the package that declares %s is what implements it, and a "
            "file opened on its own has no package to reach that from.\n"
            "Export the scene from a package that imports it, and open the result:\n"
            "  pc design export -S -t %s -O <dir> <scene>\n"
            "If %s already is %s, say so with --type ('pc ide open --type <package>:%s ...'); the VS Code "
            "extension passes the declared type of the object you clicked."
            % (
                spec.display_name,
                spec.scene_type.upper(),
                source,
                spec.scene_type.upper(),
                spec.scene_type,
                _export_target(spec.scene_type),
                source,
                spec.scene_type.upper(),
                spec.scene_type,
            )
        )
    if source_type is None:
        raise ExternalToolError(
            "%s reads %s, and PartCAD cannot tell what %s holds -- it is not a scene file it knows "
            "(it reads: %s).\n"
            "If it is one, say so with --type ('pc ide open --type ...'); the VS Code extension passes the "
            "declared type of the object you clicked."
            % (
                spec.display_name,
                spec.scene_type.upper(),
                source,
                ", ".join(sorted(object_types.SCENE_TYPE_EXTENSION)),
            )
        )
    if transcode is None:
        raise ExternalToolError(
            "%s reads %s, and %s is not one. Converting it needs the PartCAD daemon; "
            "run `pc ide open` rather than calling this directly."
            % (spec.display_name, spec.scene_type.upper(), source)
        )

    return (
        _produce(spec, source, source_type, root, spec.scene_type, extension, "scene", transcode, say),
        spec.scene_type,
    )


def _produce(
    spec: Tool,
    source: str,
    source_type: str,
    root: str,
    target_type: str,
    extension: str,
    kind: str,
    transcode: Callable[..., None],
    say: Callable[[str], None],
) -> str:
    """Run one conversion and return the file it left behind.

    Shared by the two above: what differs between them is what is converted and
    what makes it necessary, and none of that is here.
    """
    target = transcode_path(root, source, extension)
    made = _made_by(source, source_type, target_type, kind, transcode)
    if os.path.isfile(target) and os.path.getmtime(target) >= os.path.getmtime(source) and _stamp(target) == made:
        # The conversion is the slow part of opening a part, and this very
        # conversion of this very source made the copy that is there: the
        # source's bytes, the types and options, and the exporter that wrote it
        # (see '_made_by'). A copy an older exporter made is made again - it is
        # what the application shows, and an edit to it is converted back over
        # the source - and so is one that says nothing of what made it, and one
        # of a source that changed, whatever the times say. A `touch` of the
        # source is still enough to ask for it again, and so is deleting it.
        say("Reusing %s..." % target)
        return target

    with contextlib.suppress(OSError):
        os.makedirs(os.path.dirname(target), exist_ok=True)
    with contextlib.suppress(OSError):
        os.remove(_stamp_path(target))
    say("Converting %s to %s for %s..." % (source, target_type.upper(), spec.display_name))
    transcode(source, source_type, target, target_type, kind)
    if not os.path.isfile(target):
        raise ExternalToolError(
            "Failed to convert %s to %s for %s; the conversion wrote nothing to %s."
            % (source, target_type.upper(), spec.display_name, target)
        )
    with contextlib.suppress(OSError):
        with open(_stamp_path(target), "w", encoding="utf-8") as f:
            json.dump(made, f, sort_keys=True)
    return target


def _stamp_path(target: str) -> str:
    """Where a converted copy says what made it: beside it."""
    return target + ".made-by.json"


def _stamp(target: str) -> Optional[dict]:
    """What made the converted copy at 'target', as '_made_by' said it - None for a copy that says nothing."""
    try:
        with open(_stamp_path(target), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _made_by(source: str, source_type: str, target_type: str, kind: str, transcode) -> dict:
    """What a converted copy is a copy of, and by what: compared whole before one is reused.

    The source's bytes rather than its time, which a checkout or a copy resets;
    the conversion, with any option the caller converts with ('transcode.options',
    such as a sketch's 'origin'); and the exporter - whoever converts, which is
    the daemon: 'transcode.exporter', a function asked only when a conversion is
    considered (the daemon says what it is, see
    'partcad_utils.exporter_identity'), and this installation, '_exporter()',
    where it says nothing.
    """
    asked = getattr(transcode, "exporter", None)
    exporter = asked() if callable(asked) else asked
    return {
        "source": _digest(source),
        "conversion": [kind, source_type, target_type, getattr(transcode, "options", None)],
        "exporter": exporter or _exporter(),
    }


@functools.lru_cache(maxsize=1)
def _exporter() -> str:
    """This installation as an exporter ('partcad_utils.exporter_identity'): for a daemon that does not say what it is.

    Found, not imported: a client stays cheap to start.
    """
    return exporter_identity.identity(__version__)


# ---------------------------------------------------------------------------
# A local installation
# ---------------------------------------------------------------------------


def native_command(spec: Tool) -> Optional[List[str]]:
    """The command that runs a locally installed ``spec``, or None if there is none.

    Every platform's usual answers, in the order a user would expect them: what
    is on the PATH first, because that is what they chose to put there, then the
    places an installer puts things.
    """
    for binary in spec.binaries:
        found = shutil.which(binary)
        if found:
            return [found]

    system = platform.system()
    if system == "Darwin":
        for app in spec.macos_apps:
            for directory in ("/Applications", os.path.expanduser("~/Applications")):
                bundle = os.path.join(directory, app)
                if not os.path.isdir(bundle):
                    continue
                if spec.macos_executable is not None:
                    # The executable inside the bundle, because this application
                    # is handed arguments and `open -a` drops them on a copy
                    # that is already running -- which would open nothing at
                    # all, silently, from the second `pc ide open` onwards.
                    executable = os.path.join(bundle, spec.macos_executable)
                    if os.path.isfile(executable):
                        return [executable]
                    if spec.file_args:
                        # The file reaches it through its arguments -- Blender's
                        # import expression -- and an `open -a` that dropped them
                        # would open it empty. Finding nothing is honest.
                        continue
                    # Handed a document, which `open -a` does hand over: a
                    # bundle laid out otherwise is still the application, and
                    # its other arguments go after `--args` (`command_line`).
                # Through `open`, not the executable inside the bundle: it is
                # how macOS launches an application. '-W' waits until it quits,
                # which is what lets an edit be brought back, and '-n' makes it
                # a copy of its own -- waiting on one that was already running
                # would wait for that, not for this file.
                return ["open", "-W", "-n", "-a", bundle]
    elif system == "Windows":  # pragma: no cover - exercised only on Windows
        for root in _windows_roots():
            for pattern in spec.windows_globs:
                matches = sorted(glob.glob(os.path.join(root, pattern.replace("/", os.sep))))
                if matches:
                    # Newest-looking last, so a machine with two versions gets
                    # the later one.
                    return [matches[-1]]
    elif spec.flatpak_id is not None and shutil.which("flatpak"):
        # Asked only once nothing else has matched: it costs a process, and a
        # flatpak is rarely the only copy on a machine that has one.
        if _run(["flatpak", "info", spec.flatpak_id]).returncode == 0:
            return ["flatpak", "run", spec.flatpak_id]

    return None


def _windows_roots() -> List[str]:  # pragma: no cover - exercised only on Windows
    """The directories Windows installers put applications in."""
    roots = []
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        value = os.environ.get(variable)
        if value:
            roots.append(value)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(os.path.join(local, "Programs"))
    return roots


# ---------------------------------------------------------------------------
# A container
# ---------------------------------------------------------------------------


def _docker_available() -> bool:
    """True when a container runtime answers -- and runs Linux containers, which every image here is."""
    try:
        import docker

        client = docker.from_env(timeout=DOCKER_TIMEOUT)  # pyright: ignore[reportArgumentType]  # a float works
        client.ping()
        return str(client.info().get("OSType", "")).lower() in ("", "linux")
    except Exception:
        return False


def _host_user() -> Optional[str]:
    """This user, for a container on Linux: what it saves into the workspace stays this user's to edit."""
    if platform.system() == "Linux" and hasattr(os, "getuid"):
        return "%d:%d" % (os.getuid(), os.getgid())
    return None


def _home_volume(spec: Tool) -> str:
    """The volume an application's home directory is kept in, so its settings outlive its container."""
    return "partcad-open-%s-home" % "".join(c if c.isalnum() or c in "_.-" else "-" for c in spec.name)


def _shared_directories(root: str, path: str) -> List[str]:
    """What a container in 'mount' mode is given: the workspace, its state directory, and wherever the file is."""
    wanted = [root, _state_dir(root)]
    directory = os.path.dirname(path)
    if not any(_is_within(directory, d) for d in wanted):
        wanted.append(directory)
    kept = []
    for directory in sorted(dict.fromkeys(wanted), key=len):
        if not any(_is_within(directory, outer) for outer in kept):
            kept.append(directory)
    return kept


def _open_in_container(
    spec: Tool,
    path: str,
    root: str,
    image: Optional[str],
    say: Callable[[str], None],
    mode: Optional[str] = None,
    attempt: Optional[OpenAttempt] = None,
    download: Optional[Callable[[containers.PullProgress], None]] = None,
    unchanged: Optional[Callable[[], bool]] = None,
) -> Tuple[List[str], str]:
    """Run ``spec`` on ``path`` in its container, until it is closed: (command, what to tell the user).

    ``root`` is the workspace to mount, worked out by the caller from the file
    it was asked about rather than from ``path``: the two differ when ``path``
    is a copy PartCAD converted, which lives under that workspace's state
    directory and is not in a workspace of its own.

    ``attempt`` is told the container and the command as soon as each is known,
    and what the application exited with (see `OpenAttempt`); ``download``, how
    far the image's download has got (see `_fetch_image`).

    ``unchanged`` says whether what the application was given is as it was,
    which is what tells an application that refused its `optional_args` from
    one that was closed (see `_refused_optional`).
    """
    record = attempt if attempt is not None else OpenAttempt()
    if not _docker_available():
        raise ExternalToolError(
            "%s is not installed on this machine and Docker is not available to run it in a container.\n"
            "Install %s, or install Docker and make sure `docker info` succeeds."
            % (spec.display_name, spec.display_name)
        )

    # Worked out before anything is started: a container that cannot show a
    # window is not worth starting, and the message is the point of the check.
    env, local_binds, extra_hosts, advice = _x11_forwarding(spec)
    display = env["DISPLAY"]

    reference = image or spec.image
    if not reference:
        raise ExternalToolError(
            "%s is not installed here and declares no container image, so there is nothing to run it in.\n"
            "Install it, or name an image with --docker-image." % spec.display_name
        )

    mode = mode or containers.transfer_mode()
    if mode == containers.UPLOAD and spec.embeds_path():
        raise ExternalToolError(
            "%s's declaration names the file inside another argument ('{path_repr}'), and with "
            "'useDockerRemote' the file is sent to the container rather than shared with it -- so that "
            "name would be one the container does not have. Its 'fileArgs' have to name the file as an "
            "argument of its own ('{path}')." % spec.display_name
        )
    # Before anything is started from it -- the mount probe below runs it too.
    _fetch_image(spec, reference, say, download)
    mounts = {}
    user = None
    if mode == containers.MOUNT:
        # The workspace's state directory, made now if it is not there yet: it
        # holds the daemon's socket, so that a PartCAD inside the container talks
        # to this workspace's daemon -- and the mounts are fixed when the
        # container is created, which may be long before that daemon starts.
        with contextlib.suppress(OSError, EndpointError):
            prepare_user_dir(resolved_state_dir())
            os.makedirs(_state_dir(root), mode=0o700, exist_ok=True)
        # The state directory is there for the daemon's socket, which a PartCAD
        # inside the application could use and nothing needs -- unless the file
        # opened is a converted copy, which lives in it.
        state = _state_dir(root)
        optional = () if _is_within(path, state) else (state,)
        mounts, local_binds = _binds(spec, reference, _shared_directories(root, path), local_binds, optional)
        user = _host_user()

    endpoint_spec = containers.ContainerSpec(
        role=spec.role,
        image=reference,
        mode=mode,
        mounts=mounts,
        volumes={_home_volume(spec): {"bind": CONTAINER_HOME, "mode": "rw"}},
        environment={"HOME": CONTAINER_HOME},
        allowed_commands={binary: None for binary in spec.binaries},
        user=user,
        service_python=spec.container_python,
        local_binds=local_binds,
        extra_hosts=extra_hosts,
    )
    say("Starting the container for %s (%s)..." % (spec.display_name, reference))
    try:
        endpoint = containers.acquire(endpoint_spec)
    except containers.ContainerUnavailable as e:
        raise ExternalToolError(str(e))

    record.container = endpoint.name
    binary = _container_binary(spec, endpoint, reference)
    command = spec.command_line([binary], path)
    record.command = command
    transfers: Dict[str, Any] = {}
    if mode == containers.UPLOAD:
        # The file goes with the command and comes back when the application
        # closes. A project application saves beside what it opened, so its
        # whole directory travels both ways.
        if spec.companions:
            directory = os.path.dirname(path)
            transfers = {"input_dirs": [directory], "output_dirs": [directory]}
        else:
            transfers = {"input_files": [path], "output_files": [path]}

    say(
        "Opening %s in %s (container '%s', DISPLAY=%s). Close %s to continue."
        % (path, spec.display_name, endpoint.name, display, spec.display_name)
    )
    # The display travels with the command rather than being fixed when the
    # container was made: the container outlives the session, and the display
    # the user is on now is the one the window has to come out on.
    started = time.monotonic()
    code, _stdout, stderr = endpoint.run(command, cwd=os.path.dirname(path), env=env, timeout=None, **transfers)
    refused = "refused the command" in stderr or "returned no response" in stderr
    if (
        code != 0
        and not refused
        and _refused_optional(spec, code, time.monotonic() - started, unchanged or (lambda: True), say)
    ):
        command = spec.command_line([binary], path, optional=False)
        record.command = command
        code, _stdout, stderr = endpoint.run(command, cwd=os.path.dirname(path), env=env, timeout=None, **transfers)
        refused = "refused the command" in stderr or "returned no response" in stderr
    if code != 0 and refused:
        raise ExternalToolError(
            "Failed to run %s in the '%s' container: %s" % (spec.display_name, endpoint.name, stderr)
        )
    record.exit_code = code

    detail = "%s ran in the '%s' container, displaying on %s." % (spec.display_name, endpoint.name, display)
    if code:
        # What it said on its way out is the only account there is of a window
        # that never appeared -- an X server that refused it, a library missing
        # from the image -- and nobody else has kept it.
        detail += "\n%s exited with status %s." % (spec.display_name, code)
        said = _tail(stderr)
        if said:
            detail += " The last of what it printed:\n" + said
    if advice:
        detail += "\n" + advice
    return command, detail


def _fetch_image(
    spec: Tool,
    reference: str,
    say: Callable[[str], None],
    download: Optional[Callable[[containers.PullProgress], None]] = None,
) -> None:
    """Have the application's image on the daemon before anything is started from it, saying so while it downloads.

    The first open of a containerised application downloads its image, which
    can take minutes. It used to happen inside whatever first needed the image
    -- the mount probe or `containers.acquire` -- under "Starting the
    container", with nothing to tell it from a container that would not start.
    Now it is a step of its own, said when it starts and when it ends, and
    ``download`` is told how far it has got as it goes. An image already here
    says nothing at all.
    """
    began = []
    size = [0]
    announced = []

    def report(status: containers.PullProgress) -> None:
        size[0] = status.total
        if not began:
            began.append(time.monotonic())
        if status.image not in announced:
            # Each name tried: when the first one's download fails part of the
            # way, the next is a download of its own.
            announced.append(status.image)
            say("Downloading the image %s for %s; the first time takes a while..." % (status.image, spec.display_name))
        if download is not None:
            download(status)

    try:
        fetched = containers.ensure_image(reference, progress=report)
    except containers.ContainerUnavailable as e:
        raise ExternalToolError(str(e))
    if began:
        seconds = max(1, round(time.monotonic() - began[0]))
        megabytes = " (%d MB)" % round(size[0] / (1024 * 1024)) if size[0] else ""
        say("Downloaded the image %s%s in %d second%s." % (fetched, megabytes, seconds, "" if seconds == 1 else "s"))


def _mount_sources(reference: str, python: str):
    """Where the Docker daemon has this machine's directories: None, (here, there) pairs, or False.

    See `partcad_utils.daemon_mounts.mount_sources`, which this asks with the
    application's own image -- the one image certain to be here, since it is
    about to be run. Kept to one function so that what it answers is what a
    test replaces.
    """
    import docker

    from partcad_utils import daemon_mounts

    client = docker.from_env()
    try:
        resolved, _ = containers.resolve_image(client, reference)
    except containers.ContainerUnavailable as e:
        raise ExternalToolError(str(e))
    try:
        return daemon_mounts.mount_sources(client, resolved, python)
    except daemon_mounts.ImageDoesNotRun as e:
        # The image, and not the daemon: most often one with no build for this
        # machine's platform. Not the "cannot see this machine's files" below,
        # whose remedy - sending the file instead - would start the same image.
        raise ExternalToolError("The application's image %s does not run on this machine: %s" % (resolved, e.reason))


def _binds(spec: Tool, reference: str, wanted: List[str], local_binds: dict, optional=()) -> Tuple[dict, dict]:
    """The binds for ``wanted`` and for the display, as the daemon can make them: (mounts, local binds).

    On an ordinary host every path is bound as it is. In a dev container holding
    the host's Docker socket -- this repository's own -- the daemon resolves a
    bind against the *host's* filesystem, where this container's workspace and
    temporary directory are somewhere else entirely; binding them as they are
    gave the application an empty directory of the same name, owned by root,
    and the file it was told to open was not there. So each is bound from where
    the daemon keeps it, at the path it has here -- the sandbox's rule, from the
    same code (`partcad_utils.daemon_mounts`). The display's socket and cookie
    are translated the same way when this container has them from the host, and
    left as they are when it does not, since then they are the host's own.

    A directory in ``optional`` that the daemon does not have is left out
    rather than refused.
    """
    from partcad_utils import daemon_mounts, docker_mount

    sources = _mount_sources(reference, spec.container_python or "python3")
    if sources is None:
        return {d: {"bind": d, "mode": "rw"} for d in wanted}, local_binds
    if sources is False:
        raise ExternalToolError(
            "The Docker daemon cannot see this machine's files, so %s's container cannot be given %s by "
            "mounting it -- which is what a Docker daemon on another machine, or behind DOCKER_HOST, looks "
            "like. Set 'useDockerRemote: true' (PC_USE_DOCKER_REMOTE=true) so that PartCAD sends the file "
            "to the container and brings it back instead." % (spec.display_name, ", ".join(wanted))
        )
    missing = daemon_mounts.unbacked(wanted, sources)
    wanted = [d for d in wanted if d not in missing or not any(_is_within(d, o) for o in optional)]
    missing = [d for d in missing if d in wanted]
    if missing:
        raise ExternalToolError(
            "The Docker daemon here does not share this filesystem, and binds from where it keeps this "
            "container's mounts -- but %s %s on none of them. Mount %s into this container, name where the "
            "daemon has %s in PC_DOCKER_MOUNT_SOURCES (here=there;...), or set 'useDockerRemote: true' so "
            "that PartCAD sends the file instead."
            % (
                ", ".join(missing),
                "is" if len(missing) == 1 else "are",
                "it" if len(missing) == 1 else "them",
                "it" if len(missing) == 1 else "them",
            )
        )
    translated = {docker_mount.backed_by(source, sources) or source: bind for source, bind in local_binds.items()}
    return docker_mount.mounts(wanted, sources=sources), translated


def _container_binary(spec: Tool, endpoint, image: str) -> str:
    """Which of the application's names its container has, or an error naming why not.

    Asked of the service in the container rather than with `docker exec`: on a
    daemon somewhere else there is nothing to exec through but the service.
    """
    found = endpoint.which(spec.binaries)
    for binary in spec.binaries:
        if found.get(binary):
            return binary
    raise ExternalToolError(
        "The container for %s, from %s, has no %s executable on its PATH (looked for: %s).\n"
        "Name an image that has one with --docker-image."
        % (spec.display_name, image, spec.display_name, ", ".join(spec.binaries))
    )


def _state_dir(root: str) -> str:
    """The workspace's own directory on this machine, holding its daemon socket.

    Derived from `socket_path` rather than named again, because this is the
    directory `_open_in_container` mounts: a converted mesh is written into it
    (see `transcode_path`) precisely so that it arrives inside the container,
    and two ways of spelling one directory is how that would quietly stop being
    true.
    """
    return os.path.dirname(socket_path(root, resolved_state_dir()))


def _workspace_for(path: str) -> str:
    """The workspace to mount into the container so that ``path`` is inside it.

    The one this command runs in, when it holds the file: that is the workspace
    whose daemon socket is worth mounting beside it, and the one the caller
    means -- an editor runs `pc ide open` in the window's workspace folder. A file
    somewhere else gets its own workspace mounted instead, which still contains
    it; there is simply no daemon of this workspace's to offer it.
    """
    root = determine_root_path()
    # Only where there is a workspace: with no 'partcad.yaml' the root found is
    # just where the command was run, and run from '/' or '~' that bound the
    # whole filesystem, or the whole home directory, into the application's
    # container to open one file.
    if _is_within(path, root) and os.path.isfile(os.path.join(root, "partcad.yaml")):
        return root
    return determine_root_path(os.path.dirname(path))


# ---------------------------------------------------------------------------
# Getting the window onto the user's screen
# ---------------------------------------------------------------------------

# Where an X server on this machine keeps its sockets, display N's being "X<N>"
# -- the same path in every container, which is why it is bound at that path --
# and the TCP port of display 0, display N's being this plus N.
X11_SOCKET_DIR = "/tmp/.X11-unix"
X11_TCP_PORT = 6000

# How long an X server has to accept a connection before PartCAD says that
# nothing answers on its display: enough for one on another machine.
X11_PROBE_TIMEOUT = 3.0

# The names a display on this machine's loopback goes by, which a container
# has to reach as the host instead.
_LOOPBACK_HOSTS = ("localhost", "127.0.0.1")

_IN_A_CONTAINER = (
    "In a container, the display is the host's: bind the host's /tmp/.X11-unix into it and pass the host's "
    "DISPLAY on -- or, with an X server on macOS or Windows, set DISPLAY=host.docker.internal:0."
)

_LINUX_NO_DISPLAY = (
    "There is no X display to show {name} on (DISPLAY is not set).\n"
    "Run `pc ide open` from a graphical session, or set DISPLAY to the X server to use.\n"
    "Under Wayland, install XWayland so that X applications have a display.\n" + _IN_A_CONTAINER
)

_LINUX_DEAD_DISPLAY = (
    "DISPLAY is '{display}', but {problem}, so {name} would have nowhere to open its window.\n"
    "Set DISPLAY to the display of an X server that is running.\n" + _IN_A_CONTAINER
)

_MACOS_NO_DISPLAY = (
    "Running {name} in a container needs an X server on macOS, and none was found.\n"
    "Install XQuartz (https://www.xquartz.org/ or `brew install --cask xquartz`), then:\n"
    "  1. start XQuartz and turn on Preferences > Security > 'Allow connections from network clients';\n"
    "  2. log out and back in, so XQuartz restarts with that setting;\n"
    "  3. run `xhost + 127.0.0.1` to let the container connect.\n"
    "Install {name} on this machine instead if you would rather not run an X server."
)

_WINDOWS_NO_DISPLAY = (
    "Running {name} in a container needs an X server on Windows, and none was found.\n"
    "Install one -- VcXsrv (https://sourceforge.net/projects/vcxsrv/), X410 or Xming -- start it with\n"
    "access control disabled ('Disable access control' in the VcXsrv wizard), then set DISPLAY, e.g.\n"
    "  set DISPLAY=host.docker.internal:0\n"
    "Install {name} on this machine instead if you would rather not run an X server."
)

_MACOS_ADVICE = "If no window appears, run `xhost + 127.0.0.1` in a terminal and check that XQuartz is running."
_WINDOWS_ADVICE = "If no window appears, check that the X server is running with access control disabled."
_LINUX_ADVICE = "If the application reports 'Authorization required', run `xhost +local:` to let the container connect."
_LINUX_TCP_ADVICE = (
    "The container reaches the display over TCP, as {display}. If no window appears: an X server listening on "
    "the loopback only -- as the one `ssh -X` forwards does -- cannot be reached from a container, and one that "
    "refuses the container lets it in after `xhost +` on the machine it runs on."
)


def _x11_forwarding(spec: Tool) -> Tuple[Dict[str, str], Dict[str, Dict[str, str]], Dict[str, str], str]:
    """How the container reaches the user's screen: (environment, binds, extra hosts, advice).

    The binds are the X server's socket and cookie: this machine's plumbing
    rather than its files, so they are given in either transfer mode -- and
    dropped by `containers.acquire` when the daemon is another machine.

    Raises with instructions when there is nothing to reach -- on Linux, that
    includes a DISPLAY nothing answers on (see `_display_problem`). That message
    is the reason this runs before the container is created: an unusable
    container that starts and shows nothing is worse than a command that says
    what to install.
    """
    system = platform.system()
    display = os.environ.get("DISPLAY", "").strip()

    if system == "Darwin":
        if not (display or _xquartz_installed()):
            raise ExternalToolError(_MACOS_NO_DISPLAY.format(name=spec.display_name))
        # Always over TCP: the container has no access to the launchd socket
        # macOS puts in DISPLAY, and host.docker.internal is how Docker Desktop
        # exposes the host to it.
        return {"DISPLAY": _host_display(display)}, {}, {}, _MACOS_ADVICE

    if system == "Windows":  # pragma: no cover - exercised only on Windows
        if not display:
            raise ExternalToolError(_WINDOWS_NO_DISPLAY.format(name=spec.display_name))
        return {"DISPLAY": _host_display(display)}, {}, {}, _WINDOWS_ADVICE

    if not display:
        raise ExternalToolError(_LINUX_NO_DISPLAY.format(name=spec.display_name))
    problem = _display_problem(display)
    if problem:
        raise ExternalToolError(_LINUX_DEAD_DISPLAY.format(display=display, problem=problem, name=spec.display_name))

    host = display.rsplit(":", 1)[0] if ":" in display else ""
    if host not in ("", "unix"):
        # A display reached over TCP -- an SSH-forwarded one, or an X server on
        # another machine. There is no socket to share, so the container is
        # given the address instead; `host-gateway` is what makes "the host"
        # resolvable from inside a container on Linux. That includes the path
        # of XQuartz's launchd socket, which is what DISPLAY holds in a Linux
        # container on a macOS host that passes the host's DISPLAY on: it names
        # nothing in here, and the X server is XQuartz, over TCP on the host.
        container_display = _host_display(display)
        return (
            {"DISPLAY": container_display},
            {},
            {"host.docker.internal": "host-gateway"},
            _LINUX_TCP_ADVICE.format(display=container_display),
        )

    env = {"DISPLAY": display}
    binds = {}
    if os.path.isdir(X11_SOCKET_DIR):
        # The display is a socket on this machine, so it can simply be shared --
        # no TCP, no listening X server, nothing for the user to configure.
        binds[X11_SOCKET_DIR] = {"bind": X11_SOCKET_DIR, "mode": "rw"}
    xauthority = os.environ.get("XAUTHORITY")
    if xauthority and os.path.isfile(xauthority):
        # Both the file and the variable naming it: an X client that cannot find
        # the cookie is refused by the server, and the container's idea of a home
        # directory is not the user's.
        binds[xauthority] = {"bind": xauthority, "mode": "ro"}
        env["XAUTHORITY"] = xauthority
    return env, binds, {}, _LINUX_ADVICE


def _xquartz_installed() -> bool:
    """True when macOS has an X server installed, even if it is not running."""
    return any(
        os.path.exists(candidate)
        for candidate in ("/Applications/Utilities/XQuartz.app", "/opt/X11/bin/Xquartz", "/opt/X11/bin/xquartz")
    )


def _host_display(display: str) -> str:
    """The host's display, addressed the way a container has to address it.

    A local display is on the host, which a container on macOS or Windows
    reaches as `host.docker.internal`. Local covers more than ":0": macOS puts
    the path of XQuartz's launchd socket in DISPLAY, which names nothing at all
    outside this machine. Anything that does name a machine is passed through
    untouched.
    """
    screen = display.rsplit(":", 1)[-1] if ":" in display else "0"
    host = display.rsplit(":", 1)[0] if ":" in display else ""
    if host in ("", "unix", *_LOOPBACK_HOSTS) or host.startswith("/"):
        return "host.docker.internal:" + screen
    return display


def _display_problem(display: str) -> Optional[str]:
    """Why nothing here answers on ``display``, as the end of a sentence; ``None`` when something does.

    Asked before the container is made, from where `pc` runs. The image of
    PartCAD's own dev container used to say DISPLAY=127.0.0.1:0 with no X
    server behind it, and every application opened from there failed inside
    its container, with only the application's own "Can't open display" to say
    why -- after the image had been fetched and the container started.

    Checked from here, since the container does not exist yet, so this proves a
    display dead and never alive: an X server that answers here can still
    refuse a container, or listen on a loopback the container does not share.
    A display on this machine's loopback is asked as the host as well, which is
    where the container is sent: in a container on Docker Desktop, 127.0.0.1 is
    the container's own and the X server is on the host. The container is given
    that name (`extra_hosts`, as "host-gateway"), so that it does not resolve
    here proves nothing, and the X client is left to say; PartCAD's own dev
    container resolves it as the application's container will. So is a DISPLAY
    of a form this does not know, one naming its transport ("tcp/host:1") among
    them.
    """
    host, _, number = display.rpartition(":")
    number = number.split(".", 1)[0]
    if not number.isdigit():
        return None
    if "/" in host and not host.startswith("/"):
        return None
    if host in ("", "unix"):
        path = os.path.join(X11_SOCKET_DIR, "X" + number)
        if not os.path.exists(path):
            return "there is no X server socket at %s on this machine" % path
        error = _probe(path)
        return "nothing answers on %s (%s)" % (path, _reason(error)) if error else None

    port = X11_TCP_PORT + int(number)
    if host in _LOOPBACK_HOSTS:
        candidates = [host, "host.docker.internal"]
    elif host.startswith("/"):
        candidates = ["host.docker.internal"]
    else:
        candidates = [host]
    failures = []
    for candidate in candidates:
        error = _probe((candidate, port))
        if not error:
            return None
        if candidate == "host.docker.internal" and isinstance(error, socket.gaierror):
            return None
        failures.append("%s:%d (%s)" % (candidate, port, _reason(error)))
    return "nothing answers on " + " or ".join(failures)


def _probe(address) -> Optional[OSError]:
    """``None`` when something accepts a connection at ``address`` -- a socket's path, or (host, port) -- else the error.

    Connects and hangs up without saying anything: an X server takes that as a
    client that went away, and nothing more.
    """
    try:
        if isinstance(address, str):
            if not hasattr(socket, "AF_UNIX"):  # pragma: no cover - only Linux asks about a socket
                return None
            with contextlib.closing(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)) as connection:
                connection.settimeout(X11_PROBE_TIMEOUT)
                connection.connect(address)
        else:
            socket.create_connection(address, timeout=X11_PROBE_TIMEOUT).close()
    except OSError as e:
        return e
    return None


def _reason(error: OSError) -> str:
    """What ``error`` says went wrong, as a user reads it: "Connection refused", "timed out"."""
    return error.strerror or str(error) or type(error).__name__


# ---------------------------------------------------------------------------
# Running things
# ---------------------------------------------------------------------------


def _is_within(path: str, directory: str) -> bool:
    """True when ``path`` is ``directory`` or below it."""
    try:
        relative = os.path.relpath(os.path.realpath(path), os.path.realpath(directory))
    except ValueError:  # pragma: no cover - different drives on Windows
        return False
    if relative == os.curdir:
        return True
    return relative != os.pardir and not relative.startswith(os.pardir + os.sep)


# How much of what an application printed is kept for a report: its end, where
# the reason it stopped is.
TAIL_LINES = 20


def _tail(text: Optional[str], lines: int = TAIL_LINES) -> str:
    """The last ``lines`` non-empty lines of ``text``."""
    kept = [line for line in (text or "").splitlines() if line.strip()]
    return "\n".join(kept[-lines:])


def _message(result: subprocess.CompletedProcess) -> str:
    """The most useful line Docker printed, for a message a user has to act on."""
    for stream in (result.stderr, result.stdout):
        text = (stream or "").strip()
        if text:
            return text.splitlines()[-1]
    return ""


def _run(args: List[str], timeout: Optional[float] = DOCKER_TIMEOUT) -> subprocess.CompletedProcess:
    """Run a command and capture what it said; a timeout is a failed command."""
    try:
        return subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            # Docker and flatpak print UTF-8; text mode alone would decode it in
            # the locale's encoding, and fail on a byte that has no character there.
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 1, "", "timed out after %s seconds" % timeout)
    except OSError as e:
        return subprocess.CompletedProcess(args, 1, "", str(e))


def _launch(args: List[str]) -> int:
    """Run a GUI application here and wait for it to close; its exit code.

    In a session of its own, so that it is not this process's to take down:
    stopping `pc ide open` -- Ctrl-C at a terminal, Cancel in an editor -- stops the
    waiting, and must never close somebody's application on unsaved work.
    """
    kwargs: Dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":  # pragma: no cover - exercised only on Windows
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    try:
        process = subprocess.Popen(args, **kwargs)
    except OSError as e:
        raise ExternalToolError("Failed to run %s: %s" % (" ".join(args), e))
    try:
        return process.wait()
    except KeyboardInterrupt:
        raise ExternalToolError(
            "Stopped waiting. The application is still open; what is done in it from now on will not be "
            "brought back into the package."
        )
