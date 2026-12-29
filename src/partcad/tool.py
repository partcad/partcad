#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a part or an assembly says it is as a tool: its 'tool:' section.

A tool is an object that others are made or put together with. The section says
which kind it is (`partcad_utils.tool_kinds` has them) and which of the object's
own interfaces are what that kind works with and is held by::

    tool:
      type: driver
      interfaces:
        tip: ph2                       # an instance, by its name
        grip: //pub/std/hand:finger    # an interface: every instance of it

A filament printer says as well how it prints ('PRINTER_KEYS'), which is what a
program for it is written from: its settings, as a part's own 'manufacturing:
fff:' gives them; its build volume; what it prints each material at; what it
cannot do; how its fan cools; and what its program starts and ends with. With
that, a printed part can be routed for the printer it will be printed on rather
than for a printer PartCAD made up, and everything asked of the print is asked
of that one (see 'partcad.printers').

It reads a section and builds nothing. 'Tool' is a section read;
'interfaces_of' is what its interfaces come to on the object, which takes the
object, and so its interfaces, loaded.
"""

import json
import typing

from partcad_utils import tool_kinds
from partcad_utils.utils import resolve_resource_path

from . import cam as pc_cam
from . import privacy

# Where an object says it is a tool.
SECTION = "tool"

_KEYS = ("type", "desc", "interfaces")

# What a '3d-printer' says besides.
#
#   fff             its settings, by the keys of a part's 'manufacturing: fff:'
#   params          what its 'fff: implementation:' is handed besides: a slicer's
#                   own profile, by the name the slicer has for it
#   volume          the space it prints in, along X, Y and Z
#   origin          where on the bed its X0 Y0 is
#   materials       what of 'fff' is different for a material
#   limits          what it cannot go beyond
#   cooling         what its part cooling fan gives, stopped and at full speed
#   gcode           what its program starts and ends with, and how it is written
FFF = "fff"
PRINTER_KEYS = (FFF, "params", "volume", "origin", "materials", "limits", "cooling", "gcode")

# What a printer has to state of its settings: what a print's shape, its time and
# its filament are worked out from. PartCAD has a usual value for each, which is
# for a print nobody has said anything about; a printer that exists has its own.
REQUIRED_SETTINGS = (
    "nozzle",
    "filament",
    "layerHeight",
    "lineWidth",
    "feed",
    "travel",
    "acceleration",
    "jerk",
)

# The two a program cannot do without, in 'fff:' or for every one of its materials.
REQUIRED_TEMPERATURES = ("nozzleTemperature", "bedTemperature")

# Not the printer's: which way up a part is printed is the part's.
_PART_KEYS = ("toolAxis", "along")
# What a request says of the machine a route is for ('MachineConfig.to_data'), which a printer's 'params:' do not change.
_ROUTE_KEYS = ("machine", "tool_axis", "tool_axis_vector", "printer")

ORIGIN_CORNER = "corner"
ORIGIN_CENTER = "center"
ORIGINS = (ORIGIN_CORNER, ORIGIN_CENTER)

LIMIT_KEYS = ("layerHeight", "nozzleTemperature", "bedTemperature", "chamberTemperature")
COOLING_KEYS = ("stopped", "full")
GCODE_KEYS = ("start", "end", "extension", "retraction")
RETRACTION_KEYS = ("length", "speed", "lift")

# What a 'gcode: start:' or 'end:' may name between braces, each written as a
# number: the settings the part is printed at, and where it lies on the bed.
PLACEHOLDERS = (
    "nozzleTemperature",
    "bedTemperature",
    "chamberTemperature",
    "fan",
    "nozzle",
    "filament",
    "layerHeight",
    "lineWidth",
    "minX",
    "minY",
    "maxX",
    "maxY",
    "maxZ",
    "volumeX",
    "volumeY",
    "volumeZ",
)


class ToolError(ValueError):
    """A 'tool:' section that cannot be read, or that names what its object does not have."""


def _mapping(value, what: str) -> dict:
    if not isinstance(value, dict):
        raise ToolError("%s is not a section: %r" % (what, value))
    return value


def _only(section: dict, keys, what: str) -> None:
    unknown = sorted(str(key) for key in section if key not in keys)
    if unknown:
        raise ToolError(
            "%s does not take %s; it takes %s"
            % (what, ", ".join("'%s:'" % key for key in unknown), ", ".join("'%s:'" % key for key in keys))
        )


def _read(reader, value, what: str):
    """'value' read by one of PartCAD's own readers of a quantity, its complaint as this section's."""
    try:
        return reader(value, what)
    except ToolError:
        raise
    except ValueError as e:
        raise ToolError(str(e)) from e


def _temperature(value, what: str) -> float:
    from . import cae

    return cae.parse_temperature(value, what)


def _coefficient(value, what: str) -> float:
    from . import cae

    return cae.parse_film_coefficient(value, what)


def pieces(template: str, names, what: str) -> list:
    """'template' as the text in it and the values it names: a list of '["text", ...]' and '["value", name]'.

    A value is named between braces, '{nozzleTemperature}', and '{{' and '}}' are
    a brace. Read here, once, so that whoever writes the program -- in a sandbox,
    where only the values are known -- has nothing to read. Raises 'ToolError'
    on a name that is none of 'names'.
    """
    out: list = []

    def text(character: str) -> None:
        if out and out[-1][0] == "text":
            out[-1][1] += character
        else:
            out.append(["text", character])

    position = 0
    while position < len(template):
        character = template[position]
        if character in "{}" and template[position : position + 2] == character * 2:
            text(character)
            position += 2
            continue
        if character == "}":
            raise ToolError("%s has a '}' that closes nothing; write '}}' for a brace" % what)
        if character != "{":
            text(character)
            position += 1
            continue
        end = template.find("}", position)
        name = template[position + 1 : end] if end != -1 else ""
        if end == -1 or "\n" in name:
            raise ToolError("%s has a '{' that nothing closes; write '{{' for a brace" % what)
        if name not in names:
            raise ToolError(
                "%s names '{%s}', which is none of %s; write '{{' and '}}' for a brace"
                % (what, name, ", ".join("'{%s}'" % one for one in names))
            )
        out.append(["value", name])
        position = end + 1
    return out


class Role(typing.NamedTuple):
    """One interface a tool names: which of its kind's roles it is, and what is written there."""

    name: str
    interface: typing.Optional[str]  # as written, or None where only an instance is named
    instance: typing.Optional[str]  # as written, or None where the interface is named alone


class Tool:
    """One 'tool:' section, read. Raises 'ToolError' saying what is wrong with it."""

    def __init__(self, name: str, section, package: str = "") -> None:
        """'name' is the object's full name and 'package' the package its references are resolved against."""
        self.name = name
        self.package = package or name.partition(":")[0]
        what = "'%s:'" % SECTION
        section = _mapping(section, what)
        kind = section.get("type")
        if kind is None:
            raise ToolError("%s does not say what 'type:' of tool it is: %s" % (what, ", ".join(tool_kinds.NAMES)))
        if not isinstance(kind, str) or kind not in tool_kinds.BY_NAME:
            raise ToolError("%s: %s" % (what, tool_kinds.not_a_kind(kind)))
        self.kind: tool_kinds.Kind = tool_kinds.BY_NAME[kind]
        self.desc = section.get("desc")
        if self.kind.name == tool_kinds.PRINTER:
            _only(section, _KEYS + PRINTER_KEYS, what)
        else:
            _only(section, _KEYS, "%s of type '%s'" % (what, self.kind.name))
        self.roles: typing.List[Role] = self._read_roles(section.get("interfaces"))
        self.printer: typing.Optional[Printer] = (
            Printer(name, section, self.package) if self.kind.name == tool_kinds.PRINTER else None
        )

    def _read_roles(self, section) -> list:
        what = "'%s: interfaces:'" % SECTION
        named = {} if section is None else _mapping(section, what)
        known = {role.name: role for role in self.kind.roles}
        unknown = sorted(str(name) for name in named if name not in known)
        if unknown:
            raise ToolError(
                "%s: a %s has no %s; it has %s"
                % (
                    what,
                    self.kind.name,
                    ", ".join("'%s:'" % name for name in unknown),
                    ", ".join("'%s:' (%s)" % (role.name, role.desc) for role in self.kind.roles),
                )
            )
        missing = [role for role in self.kind.roles if role.required and not named.get(role.name)]
        if missing:
            raise ToolError(
                "%s: a %s has to name its %s"
                % (what, self.kind.name, ", ".join("'%s:' (%s)" % (role.name, role.desc) for role in missing))
            )
        roles = []
        for name, written in named.items():
            for one in written if isinstance(written, list) else [written]:
                roles.append(self._read_role(name, one, "'%s: interfaces: %s:'" % (SECTION, name)))
        return roles

    @staticmethod
    def _read_role(name: str, written, what: str) -> Role:
        if isinstance(written, str) and written.strip():
            written = written.strip()
            # Which it is depends on what the object implements: 'interfaces_of'
            # says. A reference to an interface of another package can be nothing else.
            if ":" in written:
                return Role(name, written, None)
            return Role(name, None, written)
        if isinstance(written, dict):
            _only(written, ("interface", "instance"), what)
            interface, instance = written.get("interface"), written.get("instance")
            if isinstance(interface, str) and interface.strip() and isinstance(instance, (str, type(None))):
                return Role(name, interface.strip(), instance)
        raise ToolError(
            "%s is neither an interface of the object, nor an instance of one, nor both as "
            "'{interface: ..., instance: ...}': %r" % (what, written)
        )

    def to_data(self) -> dict:
        """What the section says, as plain data."""
        return {
            "object": self.name,
            "type": self.kind.name,
            "does": self.kind.does,
            **({"desc": self.desc} if self.desc else {}),
            **({"printer": self.printer.to_data()} if self.printer is not None else {}),
        }


def interfaces_of(tool: Tool, obj) -> dict:
    """What a tool's interfaces are on its object, by role: a list of '{interface, instance, ports}' for each.

    An interface named alone is every instance of it, which is how the two
    points a hand holds a screwdriver by are one name. Raises 'ToolError' for a
    name that is neither an interface the object implements nor an instance of
    one, and for an instance name two interfaces have.
    """
    implemented = obj.with_ports.get_interfaces()
    found: dict = {}
    for role in tool.roles:
        what = "'%s: interfaces: %s:'" % (SECTION, role.name)
        instances = []
        if role.interface is not None:
            interface = _implemented_name(tool, obj, role.interface)
            if interface is None:
                raise ToolError(
                    "%s names the interface '%s', which %s does not implement%s"
                    % (what, role.interface, tool.name, _has(implemented))
                )
            if role.instance is None:
                instances = [(interface, name) for name in implemented[interface]]
            elif role.instance in implemented[interface]:
                instances = [(interface, role.instance)]
            else:
                raise ToolError(
                    "%s names the instance '%s' of '%s', which %s does not have; it has %s"
                    % (
                        what,
                        role.instance,
                        interface,
                        tool.name,
                        ", ".join("'%s'" % name for name in implemented[interface]) or "none",
                    )
                )
        else:
            instances = [(name, role.instance) for name, held in implemented.items() if role.instance in held]
            if not instances:
                # Not an instance: an interface of the object's own package.
                interface = _implemented_name(tool, obj, str(role.instance))
                instances = [(interface, name) for name in implemented[interface]] if interface else []
            elif len(instances) > 1:
                raise ToolError(
                    "%s names '%s', which is an instance of %s: say which, as '{interface: ..., instance: %s}'"
                    % (what, role.instance, " and of ".join("'%s'" % name for name, _ in instances), role.instance)
                )
            if not instances:
                raise ToolError(
                    "%s names '%s', which is neither an interface %s implements nor an instance of one%s"
                    % (what, role.instance, tool.name, _has(implemented))
                )
        found.setdefault(role.name, []).extend(
            {"interface": interface, "instance": instance, "ports": dict(implemented[interface][instance])}
            for interface, instance in instances
        )
    return found


def _implemented_name(tool: Tool, obj, written: str) -> typing.Optional[str]:
    """The name the object implements 'written' under, which is a reference from the tool's own package."""
    name = obj.with_ports.implemented_name(written)
    if name is None:
        name = obj.with_ports.implemented_name("%s:%s" % resolve_resource_path(tool.package, written))
    return name


def _has(implemented: dict) -> str:
    listed = [
        "'%s'%s" % (name, " (%s)" % ", ".join("'%s'" % one for one in held if one) if any(held) else "")
        for name, held in implemented.items()
    ]
    return ". It implements %s" % ", ".join(listed) if listed else ". It implements none"


class Printer:
    """What a '3d-printer' says of how it prints. Raises 'ToolError' on what cannot be read or is not said."""

    def __init__(self, name: str, section: dict, package: str = "") -> None:
        from .part_config_manufacturing import MACHINE_FFF

        self.name = name
        self.package = package or name.partition(":")[0]
        self.settings = self._read_settings(section.get(FFF), "'%s: %s:'" % (SECTION, FFF))
        implementation = self.settings.get("implementation")
        if isinstance(implementation, str):
            # From where the printer is declared, not from the package of a part printed on it.
            self.settings["implementation"] = self._absolute(implementation)
        missing = [key for key in REQUIRED_SETTINGS if self.settings.get(key) is None]
        if missing:
            raise ToolError(
                "'%s: %s:' does not state %s: what is printed on a printer is worked out from what that printer is"
                % (SECTION, MACHINE_FFF, ", ".join("'%s:'" % key for key in missing))
            )
        self.params = self._read_params(section.get("params"))
        self.volume = self._read_volume(section.get("volume"))
        self.origin = section.get("origin", ORIGIN_CORNER)
        if self.origin not in ORIGINS:
            raise ToolError(
                "'%s: origin:' is %r; it is one of %s"
                % (SECTION, self.origin, ", ".join("'%s'" % one for one in ORIGINS))
            )
        self.materials = self._read_materials(section.get("materials"))
        for key in REQUIRED_TEMPERATURES:
            if self.settings.get(key) is None and (
                not self.materials or any(said.get(key) is None for said in self.materials.values())
            ):
                raise ToolError(
                    "'%s:' does not state '%s:', either under '%s:' or for every one of its 'materials:'"
                    % (SECTION, key, FFF)
                )
        self.limits = self._read_limits(section.get("limits"))
        self.cooling = self._read_cooling(section.get("cooling"))
        self.gcode = self._read_gcode(section.get("gcode"))

    def _absolute(self, reference: str) -> str:
        package, separator, name = reference.strip().rpartition(":")
        if not separator:
            package, name = reference.strip(), ""
        if not package.startswith("/"):
            package = resolve_resource_path(self.package, "%s:x" % package)[0] if package else self.package
        return "%s:%s" % (package, name) if separator else package

    @staticmethod
    def _read_settings(section, what: str) -> dict:
        """A printer's settings as they are written, each of them known to be readable."""
        from .part_config_manufacturing import MACHINE_FFF, MachineConfig, machine_keys

        if section is None:
            return {}
        section = _mapping(section, what)
        stray = [key for key in _PART_KEYS if key in section]
        if stray:
            raise ToolError("%s does not take '%s:': which way up a part is printed is the part's" % (what, stray[0]))
        _only(section, machine_keys(MACHINE_FFF), what)
        try:
            MachineConfig(MACHINE_FFF, section)
        except ValueError as e:
            raise ToolError("%s: %s" % (what, e)) from e
        return {key: value for key, value in section.items() if value is not None and key != "desc"}

    def _read_params(self, section) -> dict:
        what = "'%s: params:'" % SECTION
        if section is None:
            return {}
        section = _mapping(section, what)
        if "implementation" not in self.settings:
            raise ToolError("%s is what the printer's own '%s: implementation:' is told; it names none" % (what, FFF))
        from .part_config_manufacturing import machine_keys

        taken = sorted(str(key) for key in section if key in pc_cam.KEYS or key in machine_keys(FFF))
        if taken:
            raise ToolError("%s: %s is a setting of the printer: write it under '%s:'" % (what, taken[0], FFF))
        for key in _ROUTE_KEYS:
            if key in section:
                raise ToolError(
                    "%s: '%s' is what PartCAD tells a slicer of the part and its printer itself" % (what, key)
                )
        return dict(section)

    @staticmethod
    def _read_volume(value) -> list:
        what = "'%s: volume:'" % SECTION
        if value is None:
            raise ToolError("'%s:' does not state 'volume:', the space it prints in, as '[X, Y, Z]'" % SECTION)
        if not isinstance(value, (list, tuple)) or len(value) != 3:
            raise ToolError("%s is not three lengths, '[X, Y, Z]': %r" % (what, value))
        return [_read(pc_cam.parse_length, one, "%s along %s" % (what, axis)) for one, axis in zip(value, "XYZ")]

    def _read_materials(self, section) -> dict:
        """What is different of the settings for a material, by the material's full name."""
        what = "'%s: materials:'" % SECTION
        if section is None:
            return {}
        materials = {}
        for reference, settings in _mapping(section, what).items():
            name = "%s:%s" % resolve_resource_path(self.package, str(reference))
            where = "%s '%s'" % (what, reference)
            said = self._read_settings(settings, where)
            for key in ("nozzle", "filament", "implementation"):
                if key in said:
                    raise ToolError("%s does not take '%s:', which is the printer's whatever it prints" % (where, key))
            materials[name] = said
        return materials

    @staticmethod
    def _read_limits(section) -> dict:
        what = "'%s: limits:'" % SECTION
        if section is None:
            return {}
        section = _mapping(section, what)
        _only(section, LIMIT_KEYS, what)
        limits: dict = {}
        for key, value in section.items():
            where = "'%s: limits: %s:'" % (SECTION, key)
            if key == "layerHeight":
                if not isinstance(value, (list, tuple)) or len(value) != 2:
                    raise ToolError("%s is not the thinnest and the thickest layer, '[0.08 mm, 0.28 mm]'" % where)
                limits[key] = [_read(pc_cam.parse_length, one, where) for one in value]
                if limits[key][0] > limits[key][1]:
                    raise ToolError("%s has its thickest layer first: %r" % (where, value))
            else:
                limits[key] = _read(_temperature, value, where)
        return limits

    @staticmethod
    def _read_cooling(section) -> dict:
        what = "'%s: cooling:'" % SECTION
        if section is None:
            return {}
        section = _mapping(section, what)
        _only(section, COOLING_KEYS, what)
        missing = [key for key in COOLING_KEYS if section.get(key) is None]
        if missing:
            raise ToolError("%s says what the fan gives stopped and at full speed; it lacks '%s:'" % (what, missing[0]))
        return {key: _read(_coefficient, section[key], "'%s: cooling: %s:'" % (SECTION, key)) for key in COOLING_KEYS}

    @staticmethod
    def _read_gcode(section) -> dict:
        what = "'%s: gcode:'" % SECTION
        if section is None:
            return {}
        section = _mapping(section, what)
        _only(section, GCODE_KEYS, what)
        gcode: dict = {}
        for key in ("start", "end"):
            template = section.get(key)
            if template is None:
                continue
            where = "'%s: gcode: %s:'" % (SECTION, key)
            if not isinstance(template, str):
                raise ToolError("%s is not a text: %r" % (where, template))
            pieces(template, PLACEHOLDERS, where)
            gcode[key] = template
        extension = section.get("extension")
        if extension is not None:
            if not isinstance(extension, str) or not extension.strip(". ") or "/" in extension or "\\" in extension:
                raise ToolError("'%s: gcode: extension:' is not a file name's extension: %r" % (SECTION, extension))
            gcode["extension"] = extension.strip(" ").lstrip(".")
        retraction = section.get("retraction")
        if retraction is not None:
            where = "'%s: gcode: retraction:'" % SECTION
            retraction = _mapping(retraction, where)
            _only(retraction, RETRACTION_KEYS, where)
            if retraction.get("length") is None or retraction.get("speed") is None:
                raise ToolError(
                    "%s says how far ('length:') and how fast ('speed:') the filament is drawn back" % where
                )
            gcode["retraction"] = {
                key: _read(
                    pc_cam.parse_feed if key == "speed" else pc_cam.parse_length,
                    value,
                    "'%s: gcode: retraction: %s:'" % (SECTION, key),
                )
                for key, value in retraction.items()
                if value is not None
            }
        return gcode

    def no_program(self) -> typing.Optional[str]:
        """Why a program written for this printer would not run on it as it is, or None.

        Its own slicer has a profile that says how a program starts. Without
        one it is the printer that has to: homing, heating, the first line of
        filament -- none of which PartCAD can guess.
        """
        implementation = str(self.settings.get("implementation") or pc_cam.PROGRAM_READER)
        # PartCAD's own, named or not, starts a program as the printer says and no other way.
        if implementation.partition(":")[0] != pc_cam.PROGRAM_READER.partition(":")[0]:
            return None
        missing = [key for key in ("start", "end") if key not in self.gcode]
        if missing:
            return (
                "'%s: gcode:' does not state %s, and '%s: implementation:' names no slicer that would know: a program "
                "for it would neither home nor heat it" % (SECTION, " and ".join("'%s:'" % key for key in missing), FFF)
            )
        return None

    def settings_for(self, material: typing.Optional[str]) -> tuple:
        """'(settings, own)': what it prints 'material' at, and which of the keys it states for that material."""
        from .part_config_manufacturing import COOLING_KEYS

        said = self.materials.get(material or "") or {}
        settings = dict(self.settings)
        if any(key in said for key in COOLING_KEYS):
            # One thing said in two ways: what is said of the material is said instead.
            for key in COOLING_KEYS:
                settings.pop(key, None)
        return {**settings, **said}, sorted(said)

    def takes(self, material: typing.Optional[str]) -> bool:
        """Whether it says how it prints 'material': it does, or it says so of none."""
        return not self.materials or material in self.materials

    def to_data(self) -> dict:
        """Everything it says, as plain data that means the same thing when it is read back."""
        return {
            "settings": dict(self.settings),
            "params": dict(self.params),
            "volume": list(self.volume),
            "origin": self.origin,
            "materials": {name: dict(said) for name, said in self.materials.items()},
            "limits": dict(self.limits),
            "cooling": dict(self.cooling),
            "gcode": dict(self.gcode),
        }

    def __str__(self) -> str:
        return "Printer(%s, %s)" % (self.name, json.dumps(self.settings, sort_keys=True, default=str))


def of_config(name: str, config, package: str = "") -> typing.Optional[Tool]:
    """The tool an object's declaration says it is, or None where it says nothing. Raises 'ToolError'."""
    section = config.get(SECTION) if isinstance(config, dict) else None
    return None if section is None else Tool(name, section, package)


def of_shape(obj) -> typing.Optional[Tool]:
    """The tool 'obj' says it is, or None. Raises 'ToolError' where what it says cannot be read.

    An alias is the tool its source is, and an enrich the tool its source is
    unless it says so itself.
    """
    from .shape_config import final_config

    name = "%s:%s" % (obj.project_name, obj.name)
    config = getattr(obj, "config", None) or {}
    if SECTION in config:
        return of_config(name, config, obj.project_name)
    config = final_config(obj)
    if SECTION not in config:
        return None
    source = config.get("source_resolved") or getattr(obj, "source", None) or ""
    return of_config(name, config, str(source).partition(":")[0] or obj.project_name)


class Wanted(typing.NamedTuple):
    """What a connection is to be made with, as its 'how: tool:' names it (see 'ConnectHow.tools')."""

    said: str  # a type of tool, or the full name of an object
    kind: typing.Optional[tool_kinds.Kind]  # None where what is named is no tool
    # The object it is: the one named, or the default one of that type in the
    # shop of whoever asks; None where they keep none.
    obj: typing.Any
    problem: typing.Optional[str] = None  # why it cannot be what the objects are put together with

    @property
    def name(self) -> typing.Optional[str]:
        """The full name of the object, or None where only a type is known."""
        return None if self.obj is None else "%s:%s" % (self.obj.project_name, self.obj.name)

    def words(self) -> str:
        """What it is, for a sentence to go on with: 'a No. 2 Phillips screwdriver', or 'a driver'."""
        if self.obj is None:
            return "a %s" % self.said if self.kind is not None else self.said
        return self.obj.name.partition(";")[0].replace("-", " ").replace("_", " ")


async def wanted_async(ctx, said: str, referrer: typing.Optional[str] = None) -> Wanted:
    """The tool that 'said' names, a type or an object's full name, loaded if it is an object.

    'referrer' is the package whose connection names it, which another package's
    private object is refused to. The user's own tool of a type is named by
    them, in their shop, and by no package.

    What is wrong with it is said and not raised: what a joint is made with is
    advice to whoever makes it, and an assembly is put together without it.

    Awaited, because a tool may be a part that only exists once the assembly it
    is in has been read, which is not done from under a running loop.
    """
    from . import workshop

    kind = tool_kinds.BY_NAME.get(said)
    if kind is not None:
        name = workshop.default_tool(said)
        found = None if name is None else await wanted_async(ctx, name)
        # A shop's own tool that is not there, or is another kind by now, is not the assembly's problem.
        return Wanted(said, kind, None if found is None or found.kind is not kind else found.obj)
    what = ctx.get_object_kind(said, ("part", "assembly"))
    getters = {"part": ctx.get_part_async, "assembly": ctx.get_assembly_async}
    obj = await getters[what](said) if what is not None else None
    if what is None or obj is None:
        return Wanted(said, None, None, "'how.tool' is '%s', and there is no such part or assembly" % said)
    # Asked here and not of the lookup, which logs a refusal, and that fails the
    # command: this one is said as any other problem of a tool is.
    refusal = privacy.refusal(what, obj.project_name, obj.name, referrer) if privacy.is_private(obj) else None
    if refusal is not None:
        return Wanted(said, None, None, "'how.tool' is '%s'. %s" % (said, refusal))
    try:
        tool = of_shape(obj)
    except ToolError as e:
        return Wanted(said, None, obj, "'how.tool' is '%s', which cannot be read as a tool: %s" % (said, e))
    if tool is None:
        return Wanted(
            said, None, obj, "'how.tool' is '%s', which is no tool: it has no '%s:' section" % (said, SECTION)
        )
    if tool.kind.name not in tool_kinds.ASSEMBLES:
        return Wanted(
            said,
            tool.kind,
            obj,
            "'how.tool' is '%s', a '%s', which puts nothing together; what does is one of: %s"
            % (said, tool.kind.name, ", ".join(tool_kinds.ASSEMBLES)),
        )
    return Wanted(said, tool.kind, obj)


async def problem_async(ctx, said: str, referrer: typing.Optional[str] = None) -> typing.Optional[str]:
    """Why what 'said' names cannot be what a joint is made with, or None: 'wanted_async', and the interfaces it names.

    A tip the object does not have is not one that goes into a screw. Looked at
    here and not each time the tool is asked for, since what an alias implements
    is known only once its source is. A type is never wrong: what is wrong with
    the user's own tool of it is not wrong with the assembly.
    """
    found = await wanted_async(ctx, said, referrer)
    if found.problem is not None or found.obj is None or said in tool_kinds.BY_NAME:
        return found.problem
    tool = of_shape(found.obj)
    assert tool is not None
    try:
        interfaces_of(tool, found.obj)
        return None
    except ToolError:
        # An alias has its source's, and this is what finds out which those are.
        await found.obj.prepare_async(wait=True)
    try:
        interfaces_of(tool, found.obj)
        return None
    except ToolError as e:
        return "'how.tool' is '%s', which does not have what it says it works with: %s" % (said, e)


def declared(ctx) -> list:
    """The tools there are to choose from: '[{"object", "kind", "type", "desc"}]', by package and name.

    What the packages at hand declare: the workspace's own, whatever else has
    been loaded into 'ctx' by now, and PartCAD's '//builtin/tools'. Nothing is
    fetched to answer -- a workspace that depends on the whole public index would
    otherwise be downloading it -- and nothing is built: the declarations say it
    all. A tool of any other package is asked for by its name.

    An object that takes its 'tool:' from another ('of_shape') is not listed,
    since the other one is. Neither is a section that cannot be read: checking
    the package is what says why.
    """
    from . import output, usage

    usage.load_workspace(ctx)
    projects = usage._loaded_projects(ctx) + [ctx.get_project(output.BUILTIN_TOOLS_PACKAGE)]
    found = []
    for project in projects:
        if project is None:
            continue
        for kind in ("part", "assembly"):
            # Known rather than declared: a package served by a plugin is not asked for its catalogue.
            for name, config in project.known_object_configs(kind):
                try:
                    tool = of_config("%s:%s" % (project.name, name), config, project.name)
                except ToolError:
                    continue
                if tool is not None:
                    desc = tool.desc or config.get("desc") or ""
                    found.append({"object": tool.name, "kind": kind, "type": tool.kind.name, "desc": str(desc).strip()})
    return sorted(found, key=lambda one: one["object"])
