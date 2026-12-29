#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A scenario's `remesh:`: the part analysed as a remesh plugin remakes it.

An analysis meshes the part it is asked about (or, for a print, its design: see
'partcad.cae_material'). A scenario may ask for the part to be remade first, by
a *remesh plugin*, and analysed as that: a quad remesh whose faces follow the
part's feature lines, say, rather than the faces its CAD kernel happened to
make::

    fea:
      loaded:
        fix: [m3-screw]
        load: {hook: 30 N}
        remesh: //pub/feature/remesh/quadwild-bimdf:quadmesh;quadSize=2

    # or, the same thing:
        remesh:
          plugin: //pub/feature/remesh/quadwild-bimdf:quadmesh
          with:
            quadSize: 2

A remesh plugin is a **part type** that reads a file (`partTypes:` with an
`extension:`, see 'partcad.type_wrapper'): '<package>:<part type>', which is
its full name. The string form carries the plugin's parameters the way an
object's name carries its own ('<name>;<param>=<value>,...', read by
'partcad_utils.utils.parse_parameterized_name'); the mapping form names the
plugin under `plugin:` and its parameters under `with:`, as a map, or as a list
of one-entry maps or '<param>=<value>' strings. Both spell one thing, and
'Remesh.name' is its one spelling: the parameters sorted, each value as YAML
reads it, so that `quadSize=2` and `with: {quadSize: 2}` are the same remesh,
the same cached answer and the same row of the IDE.

How it is run: the subject is written out in the format the part type reads
(its `extension:`, through PartCAD's own export of that format, so that any
remesh plugin can be one), under PartCAD's internal state directory, and a part
of the plugin's type is made of that file, with the parameters as its own
keys, registered in the subject's package as an artifact -- found by name, and
left out of what lists the package's declarations, like what a check leaves
behind ('partcad.qual.highlight'). That part is what is meshed. The boundary
conditions still land on the analysed part's own ports, in its own frame,
which a remesh keeps; and the material is still the analysed part's.

Nothing here imports a CAD library: the subject is written by an export, and
remade by the plugin, each in a sandbox of its own.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import typing
from typing import Optional

import yaml

from partcad_utils.utils import (
    format_parameterized_name,
    parse_parameterized_name,
    resolve_resource_path,
    split_resource_path,
)

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project

# The scenario key. Beside 'implementation:', which names who runs the
# analysis, this names what it is run on.
REMESH = "remesh"
# The keys of the mapping form.
PLUGIN_KEY = "plugin"
WITH_KEY = "with"

# The remesh plugins registered at '//pub/feature/remesh', as their full names:
# what the IDE's "Remeshed with" offers, the first of them selected
# (`REMESH_PLUGINS` in ide/vscode/src/webview/messages.ts holds the same list,
# and a test holds the two together).
REMESH_PLUGINS = ("//pub/feature/remesh/quadwild-bimdf:quadmesh",)
DEFAULT_PLUGIN = REMESH_PLUGINS[0]

# What a remeshed part is registered in its package as, after the analysed
# part's name: '<part>/remeshed-<digest>'. The digest covers the subject's
# geometry and the remesh, so that an edited part or another remesh is another
# part rather than one built before, kept in memory under the same name.
NAME_SUFFIX = "remeshed"

# Where the subject is written for the plugin to read, under PartCAD's internal
# state directory: one directory per digest, holding the one file.
FOLDER = "remesh"

# The keys of a part's declaration that say what it is rather than what its
# type is told: a parameter by one of these names would make the remeshed part
# another object, so it is refused.
RESERVED = ("type", "name", "orig_name", "path", "fileFrom", "aliases")

# What a parameter's name may be: an identifier, as a part type's script reads
# it from its declaration.
_PARAMETER = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


class RemeshError(ValueError):
    """A `remesh:` that cannot be made sense of. 'partcad.cae' reports it as a 'CaeConfigError'."""


class Remesh:
    """One remesh: the plugin, as '<package>:<part type>', and the parameters it is handed."""

    __slots__ = ("plugin", "params")

    def __init__(self, plugin: str, params: Optional[dict] = None) -> None:
        self.plugin = plugin
        self.params = dict(params or {})

    @property
    def name(self) -> str:
        """Its one spelling: the plugin, with the parameters sorted after it ('format_parameterized_name')."""
        return format_parameterized_name(self.plugin, {key: _spelt(value) for key, value in self.params.items()})

    def to_data(self) -> dict:
        """What a listing and an answer say it is: its name, and the two halves of it."""
        return {"name": self.name, PLUGIN_KEY: self.plugin, WITH_KEY: dict(self.params)}

    def __eq__(self, other) -> bool:
        return isinstance(other, Remesh) and self.name == other.name

    def __hash__(self) -> int:
        return hash(self.name)

    def __repr__(self) -> str:
        return "<remesh %s>" % self.name


def _spelt(value) -> str | list:
    """A parameter value as a name spells it: YAML's spelling of a scalar ('true', not 'True').

    A string YAML would read as something else -- 'false', '2' -- is quoted as
    YAML quotes it ("'false'"), so that the string and the boolean or number it
    looks like are two names, and so two remeshes and two parts ('_read_value'
    reads it back as the string it is).
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return [_spelt(item) for item in value]
    if isinstance(value, str) and (_scalar(value) is not None or value[:1] in ("'", '"')):
        if any(not character.isprintable() for character in value):
            # A line break, or another character a single-quoted scalar
            # folds or cannot hold: YAML's double-quoted form, escaped.
            return yaml.safe_dump(value, default_style='"', width=float("inf")).rstrip("\n")
        return "'%s'" % value.replace("'", "''")
    return value


# What reading a value as YAML may raise: a scalar YAML resolves as a date it
# then cannot make ('2025-02-29') raises ValueError, not a YAMLError. Either way
# the value is text.
_UNREADABLE = (yaml.YAMLError, ValueError, OverflowError)


def _scalar(text: str):
    """What YAML reads 'text' as when that is a boolean or a number; None when it is anything else."""
    try:
        value = yaml.safe_load(text)
    except _UNREADABLE:
        return None
    return value if isinstance(value, (bool, int, float)) else None


def _read_value(text: str):
    """A value written in a name, as YAML reads it: '2' is 2, 'true' is True, "'2'" the string, anything else the text."""
    scalar = _scalar(text)
    if scalar is not None:
        return scalar
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        # A string quoted as YAML quotes it: what '_spelt' writes for a string
        # that would otherwise read as a boolean or a number.
        try:
            value = yaml.safe_load(text)
        except _UNREADABLE:
            return text
        if isinstance(value, str):
            return value
    return text


def _plugin(text: str, what: str) -> tuple:
    """'<package>:<part type>[;<params>]' as the plugin and the parameters its name carries."""
    base, params = parse_parameterized_name(text.strip())
    package, item = split_resource_path(base)
    # A package named relative to the analysed part's, ':<type>' or
    # 'sub/pkg:<type>', is resolved against it where the part is known
    # ('subject_async'), as an object's 'type:' is.
    if package is None or not item:
        raise RemeshError(
            "%s names '%s', and a remesh plugin is a part type, named as '<package>:<part type>' (%s, say)"
            % (what, base, DEFAULT_PLUGIN)
        )
    return base, {key: _read_value(value) for key, value in params.items()}


def _with(value, what: str) -> dict:
    """The parameters `with:` gives: a map, or a list of one-entry maps and '<param>=<value>' strings."""
    if value is None:
        return {}
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, list):
        params = {}
        for item in value:
            if isinstance(item, dict) and len(item) == 1:
                params.update(item)
            elif isinstance(item, str) and "=" in item:
                key, _, text = item.partition("=")
                params[key.strip()] = _read_value(text.strip())
            else:
                raise RemeshError(
                    "%s: '%s:' lists %r, and each of its items is one parameter: '{<param>: <value>}' or "
                    "'<param>=<value>'" % (what, WITH_KEY, item)
                )
        return params
    raise RemeshError(
        "%s: '%s:' is not the plugin's parameters, as a map of names to values or a list of them: %r"
        % (what, WITH_KEY, value)
    )


def parse(value, what: str = "'remesh:'") -> Optional[Remesh]:
    """The remesh a `remesh:` asks for, or None for none.

    None and `false` ask for none: the second is how a run says "not this
    time" to a scenario that remeshes ('pc cae fea --no-remesh').

    Raises:
        RemeshError: it is neither of the two forms, names something that is
            not '<package>:<part type>', or gives a parameter a name that is
            not one or that would make the remeshed part another object.
    """
    if value is None or value is False:
        return None
    if isinstance(value, str):
        if not value.strip():
            return None
        plugin, params = _plugin(value, what)
    elif isinstance(value, dict):
        unknown = [key for key in value if key not in (PLUGIN_KEY, WITH_KEY)]
        if unknown:
            raise RemeshError(
                "%s does not take %s: it takes '%s:', the plugin, and '%s:', its parameters"
                % (what, ", ".join("'%s:'" % key for key in unknown), PLUGIN_KEY, WITH_KEY)
            )
        named = value.get(PLUGIN_KEY)
        if not isinstance(named, str) or not named.strip():
            raise RemeshError(
                "%s names no plugin: '%s:' is the remesh plugin's full name, as '<package>:<part type>'"
                % (what, PLUGIN_KEY)
            )
        plugin, params = _plugin(named, "%s '%s:'" % (what, PLUGIN_KEY))
        # What 'with:' says over what the name carries, as a run's parameters
        # are over an object's: it is the more specific of the two.
        params.update(_with(value.get(WITH_KEY), what))
    else:
        raise RemeshError(
            "%s is not a remesh plugin: it is its full name, '<package>:<part type>[;<param>=<value>,...]', or "
            "'{%s: <full name>, %s: {<param>: <value>}}': %r" % (what, PLUGIN_KEY, WITH_KEY, value)
        )
    for key in params:
        if not isinstance(key, str) or not _PARAMETER.match(key):
            raise RemeshError("%s gives the plugin a parameter named %r, which is not a name" % (what, key))
        if key in RESERVED:
            raise RemeshError(
                "%s gives the plugin '%s', which says what the remeshed part is rather than what its type is told"
                % (what, key)
            )
    return Remesh(plugin, params)


def lenient(value) -> Optional[Remesh]:
    """'parse', for a listing: what it asks for when that can be read, and None when it cannot.

    A listing never raises ('partcad.cae.Scenario'); a `remesh:` that cannot be
    read is reported by the scenario's own run.
    """
    try:
        return parse(value)
    except RemeshError:
        return None


def _type_extension(ctx: Context, plugin: str) -> str:
    """The file format the plugin's part type reads, as its `extension:` declares it.

    Raises:
        Exception: its package is not found, declares no such part type, or
            declares one that reads no file -- which is not one that can remake
            a part, because there is nothing to hand it.
    """
    package, name = split_resource_path(plugin)
    project: Optional["Project"] = ctx.get_project(package)
    if project is None:
        raise Exception("the remesh plugin '%s' is not found: no package '%s'" % (plugin, package))
    declaration = project.get_part_type_config(name)
    if not isinstance(declaration, dict):
        raise Exception(
            "the remesh plugin '%s' is not found: '%s' declares no part type '%s'" % (plugin, package, name)
        )
    extension = str(declaration.get("extension") or "").lstrip(".")
    if not extension:
        raise Exception(
            "'%s' cannot remesh a part: it is a part type that reads no file, and a remesh is handed the part "
            "as one" % plugin
        )
    return extension


def _digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def part_name(analysed_name: str, digest: str) -> str:
    """What the remeshed part of 'analysed_name' is registered as: its name without parameters, and the digest."""
    base, _ = parse_parameterized_name(analysed_name)
    return "%s/%s-%s" % (base, NAME_SUFFIX, digest)


async def subject_async(ctx, analysed, subject, remesh: Optional[Remesh]):
    """What 'analysed' is meshed as once 'remesh' has remade 'subject': a 'cae_material.Subject'.

    'subject' is what it would have been meshed as without one (see
    'cae_material.subject_async'), handed back as it is when 'remesh' is None.
    The fraction a print deposits is kept: the remesh remakes the design's
    surface, and the print is still that fraction of it.
    """
    from . import records, shape_envelope
    from .cae_material import Subject
    from .part_config import PartConfiguration

    if remesh is None:
        return subject
    source = subject.shape
    # The plugin's package as the analysed part's own package resolves it: a
    # full name is itself, ':<type>' the part's package's own type.
    package, type_name = resolve_resource_path(analysed.project_name, remesh.plugin)
    plugin = "%s:%s" % (package, type_name)
    extension = _type_extension(ctx, plugin)

    envelope = await source.get_wrapped(ctx)
    if not isinstance(envelope, dict) or envelope.get(shape_envelope.KEY_BREP) is None:
        raise Exception("Cannot remesh '%s': it has no shape of its own to remesh" % source.name)
    # The remesh as it resolved: ':quads' named by two packages is two plugins,
    # and two parts, even when the part they remesh is one design.
    resolved = Remesh(plugin, remesh.params)
    digest = _digest(shape_envelope.payload_digest(envelope[shape_envelope.KEY_BREP]), resolved.name, extension)
    project = ctx.get_project(source.project_name)
    name = part_name(source.name, digest)

    directory = os.path.join(ctx.user_config.internal_state_dir, FOLDER, digest)
    path = os.path.join(directory, "%s.%s" % (re.sub(r"[^A-Za-z0-9_.-]", "_", name.split("/")[0]), extension))
    if not os.path.isfile(path):
        os.makedirs(directory, exist_ok=True)
        # Written into a directory of this attempt's own, under the name it
        # will have, and moved into place: a process reading the file while
        # another writes it finds either nothing or all of it, two exports at
        # once do not move each other's away, and what an exporter writes
        # beside the file -- an OBJ's '.mtl' and its images, named after it --
        # goes with it, or, when the export fails, goes with the directory.
        # Held through its descriptor ('records.staging'): what is moved into
        # place is what the exporter wrote into the directory made, never what
        # its path names by then.
        staging = records.make_staging("writing-", directory=directory)
        try:
            temporary = os.path.join(staging, os.path.basename(path))
            written = await source.render_async(ctx, extension, project=project, filepath=temporary)
            # An export that said it failed is not one, whatever it left
            # behind: 'render_async' logs that and does not raise.
            answer = written.get(extension) if isinstance(written, dict) else None
            if (
                not isinstance(answer, dict)
                or not answer.get("success", False)
                or not records.is_written_file(temporary)
            ):
                raise Exception(
                    "Cannot remesh '%s': it could not be written as %s%s"
                    % (
                        source.name,
                        extension.upper(),
                        ": %s" % answer["exception"] if isinstance(answer, dict) and answer.get("exception") else "",
                    )
                )
            # What it wrote beside the file first, so that the file, once it
            # is there, finds them there; the file last.
            records.move_out(staging, directory, last=os.path.basename(path))
        finally:
            records.remove_staging(staging)

    part = project.objects("part").get(name)
    if part is None:
        config = {
            "type": plugin,
            "name": name,
            "orig_name": name,
            "path": path,
            "desc": "%s, as %s remeshes it, to analyse" % (source.name, remesh.name),
            "manufacturable": False,
            **remesh.params,
        }
        config = PartConfiguration.normalize(name, config, "%s:%s" % (project.name, name), ctx.user_config)
        part = project.materialize_part_by_config(config)
        if part is None:
            raise Exception("Cannot remesh '%s': '%s' made no part of it" % (source.name, plugin))
        part.artifact = True
    note = "remeshed by %s" % remesh.name
    if subject.note:
        note = "%s, %s" % (subject.note, note)
    return Subject(part, subject.fraction, note)
