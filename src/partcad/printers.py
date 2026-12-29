#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which printer a printed part is printed on, and that part as that printer makes it.

A printed part says what the print is to be: how thick its walls are, how full
it is, which way up it is laid. What lays it is a printer, with a nozzle, a bed,
a speed and a way to start of its own, and the two together are what comes off
the bed. So a print is routed for a printer, and whatever is asked of the print
-- how long it takes, where it hangs over air, how much it warps, whether it
holds -- is asked of the route that printer runs.

**Which one** ('choose_async') follows how the part is had, which is the user's
Build vs Buy choice (see 'partcad.build_plan'):

* **built** -- the default '3d-printer' of the user's garage, which the client
  sends with the request (see 'partcad_utils.garage');
* **bought** made to order -- the printer the service that would make it says it
  prints on: a 'virtual' one, a '3d-printer' tool its package declares and its
  provider names under 'tools:';
* **bought** by an SKU -- none: it is what it comes as.

Where there is no such printer, the part is taken as it is declared, as it was
before there were any.

**The part as it is printed** ('printed_on') is that part with the printer under
the hidden 'printedOn' key of its declaration, made by the factory that makes
the part, so that everything read of its printer is read of this one: 'what it
states' and what the printer does are merged where a printer's subsection is
read ('merged'). It is a part beside the declared one, never registered in its
package: the declared part keeps its hash, its file and its receipt, which have
to be the same on every machine whatever anybody's garage holds.

An **assembly** is analysed with the prints in it as they are printed
('as_made_async').
"""

import contextlib
import contextvars
import copy
import hashlib
import json
import os
import typing

from partcad_utils import tool_kinds
from partcad_utils.garage import BUILD
from partcad_utils.utils import resolve_resource_path

from . import logging as pc_logging
from . import tool as pc_tool

# Where a part's declaration carries the printer it is printed on. Written by
# 'printed_on' and never declared: what is not a 'Spec' is not read.
PRINTED_ON = "printedOn"

# What of a printer's subsection is the machine rather than the print. The
# printer's say, always: a part that states them says what it assumed.
MACHINE_FACTS = ("travel", "acceleration", "jerk")
# The two that decide what the print is as well, so a part that was designed for
# others is not one this printer makes.
FITTED = ("nozzle", "filament")


class Spec(dict):
    """A printer as one part is printed on it: plain data, the settings for the part's material among it.

    A class of its own so that nothing a package writes is taken for one.
    """

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self, sort_keys=True, default=str).encode()).hexdigest()[:16]


class Chosen(typing.NamedTuple):
    """The printer a part is printed on, or why it is taken as it is declared."""

    printer: typing.Optional[pc_tool.Printer]
    # 'build', 'buy', or None where neither is known to be the case.
    how: typing.Optional[str]
    # The sentence that says why this one, or why none.
    why: str
    # The provider that prints it, and what it does with what it is sent ('tool_kinds.TAKES').
    provider: typing.Optional[str] = None
    takes: typing.Optional[str] = None


class Workshop:
    """What a request says of how things are made: the garage's default tools, and what it has been told since."""

    def __init__(self, tools: typing.Optional[dict]) -> None:
        self.tools = {str(kind): str(name) for kind, name in (tools or {}).items() if name}
        # What was logged of this request already, and what was worked out in it.
        self.said: set = set()
        self.chosen: dict = {}
        # The assemblies looked at, as they are printed: one of each, for every check of it to share.
        self.views: dict = {}


_workshop: contextvars.ContextVar = contextvars.ContextVar("partcad_workshop", default=None)


@contextlib.contextmanager
def using_tools(tools: typing.Optional[dict]):
    """Work with these tools, '{type: object}', for what runs in here; None is a caller that said nothing of any.

    For one request, as the Build vs Buy choices are ('build_plan.use_choices'):
    a garage is the client's, and a daemon that kept one would answer the next
    client with it. A caller that says nothing is one that does not know of
    printers, and has every part as it is declared.
    """
    token = _workshop.set(None if tools is None else Workshop(tools))
    try:
        yield
    finally:
        _workshop.reset(token)


def workshop() -> typing.Optional[Workshop]:
    return _workshop.get()


#
# The part as a printer makes it
#


def spec_of(config) -> typing.Optional[Spec]:
    """The printer a declaration carries, or None for a part as it is declared."""
    spec = config.get(PRINTED_ON) if isinstance(config, dict) else None
    return spec if isinstance(spec, Spec) else None


def of_part(part) -> typing.Optional[Spec]:
    """The printer 'part' is taken as printed on, or None."""
    return spec_of(getattr(part, "config", None))


def spec_for(printer: pc_tool.Printer, material: typing.Optional[str]) -> Spec:
    """'printer' as it prints 'material', a full name or None."""
    settings, own = printer.settings_for(material)
    data = printer.to_data()
    data.pop("materials")
    return Spec(data, printer=printer.name, settings=settings, calibrated=own, material=material)


def merged(spec: Spec, stated: typing.Optional[dict]) -> dict:
    """What a part is printed at on a printer: what it states, over what the printer does. As they are written.

    From the least said to the most:

    * the printer's own settings;
    * what the part states: what is printed is the part's to say -- its layers,
      its walls, how full it is -- and so is what it is printed at, unless the
      printer has been calibrated for the material;
    * what the printer states for the part's material ('materials:'), of what it
      is printed *at*: a temperature that was tuned on this printer for this
      filament is worth more than one that was tuned on another;
    * the machine's own facts, its travel and its acceleration.

    Raises ValueError for a part designed for another nozzle or another filament.
    """
    from . import cam as pc_cam
    from .part_config_manufacturing import AXIS_KEYS, COOLING_KEYS, PRINT_PROCESS_KEYS

    settings = spec["settings"]
    stated = {key: value for key, value in (stated or {}).items() if value is not None}
    for key in FITTED:
        if key not in stated:
            continue
        asked = pc_cam.parse_length(stated[key], "'fff: %s:'" % key)
        has = pc_cam.parse_length(settings[key], "'fff: %s:'" % key)
        if abs(asked - has) > 1e-6:
            raise ValueError(
                "it is to be printed with a %s of %g mm ('fff: %s:'), and %s has one of %g mm"
                % (key, asked, key, spec["printer"], has)
            )
    calibrated = [key for key in spec.get("calibrated") or () if key in PRINT_PROCESS_KEYS]
    result = dict(settings)
    for key, value in stated.items():
        if key == "implementation" and "implementation" in settings:
            continue
        if key in MACHINE_FACTS + FITTED or key in calibrated:
            continue
        if key in COOLING_KEYS:
            if any(one in calibrated for one in COOLING_KEYS):
                continue
            # One thing said in two ways: what is said last is said instead.
            for one in COOLING_KEYS:
                result.pop(one, None)
        if key in AXIS_KEYS or key != "desc":
            result[key] = value
    return result


def beyond(spec: Spec, options: dict) -> typing.Optional[str]:
    """What a print asks of a printer that it cannot do, as a sentence, or None. 'options' are read already."""
    limits = spec.get("limits") or {}
    layers = limits.get("layerHeight")
    height = options.get("layerHeight")
    if layers and height is not None and not layers[0] - 1e-9 <= height <= layers[1] + 1e-9:
        return "it is to be printed in layers of %g mm, and %s lays them from %g to %g mm" % (
            height,
            spec["printer"],
            layers[0],
            layers[1],
        )
    for key, words in (
        ("nozzleTemperature", "its nozzle"),
        ("bedTemperature", "its bed"),
        ("chamberTemperature", "its chamber"),
    ):
        most, asked = limits.get(key), options.get(key)
        if most is not None and asked is not None and asked > most + 1e-9:
            return "it is to be printed with %s at %g C ('fff: %s:'), and %s heats it to %g C at most" % (
                words.replace("its", "the"),
                asked,
                key,
                spec["printer"],
                most,
            )
    return None


def cooling_of(spec: typing.Optional[dict], fan: float) -> typing.Optional[float]:
    """What a printer's fan gives at 'fan' of its speed, in W/(m^2*K), or None where it does not say.

    On the straight line between what it gives stopped and at full speed, which
    are the two a printer states ('tool: cooling:').
    """
    cooling = (spec or {}).get("cooling") or {}
    if not cooling:
        return None
    return cooling["stopped"] + (cooling["full"] - cooling["stopped"]) * min(max(fan, 0.0), 1.0)


def printed_said(shape) -> typing.Optional[dict]:
    """What a verdict on 'shape' says it was printed on: '{"printer", "digest"}', or None where nothing in it is on any.

    'printer' is by name, several of them by commas; 'digest' tells one way of
    printing it all from another.
    """
    spec = of_part(shape)
    if spec is not None:
        return {"printer": spec["printer"], "digest": spec.digest()}
    names = getattr(shape, "printed_with", None)
    if names:
        return {"printer": ", ".join(names), "digest": shape.artifact_identity}
    return None


def request_data(spec: dict) -> dict:
    """What a route implementation is told of the printer, beside its settings: 'request["printer"]'."""
    gcode = spec.get("gcode") or {}
    return {
        "name": spec["printer"],
        "volume": list(spec["volume"]),
        "origin": spec["origin"],
        **{
            key: pc_tool.pieces(gcode[key], pc_tool.PLACEHOLDERS, "'tool: gcode: %s:'" % key)
            for key in ("start", "end")
            if key in gcode
        },
        **({"retraction": dict(gcode["retraction"])} if "retraction" in gcode else {}),
    }


def is_printed(part) -> bool:
    """Whether 'part' is a part that says it is printed."""
    from .part import Part
    from .part_config import PartConfiguration
    from .part_config_manufacturing import METHOD_ADDITIVE

    if not isinstance(part, Part):
        return False
    try:
        return PartConfiguration.get_manufacturing_data(part).method == METHOD_ADDITIVE
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s:%s: how it is made cannot be read: %s" % (part.project_name, part.name, e))
        return False


def material_of(part) -> typing.Optional[str]:
    """The full name of what 'part' is made of, or None."""
    reference = part.material_reference()
    return "%s:%s" % resolve_resource_path(part.project_name, reference) if reference else None


def printed_on(ctx, part, printer: pc_tool.Printer):
    """'part' as 'printer' prints it: a part of its own beside it, one for each printer. 'part' itself if it is not printed."""
    if not is_printed(part):
        return part
    return _made_with(ctx, part, spec_for(printer, material_of(part)))


def carried(ctx, source, config):
    """The part a reference points at, as the reference is printed: 'source' unless 'config' carries a printer."""
    spec = spec_of(config)
    if spec is None or source is None or not is_printed(source):
        return source
    return _made_with(ctx, source, spec)


def _made_with(ctx, part, spec: Spec):
    from .part_config_manufacturing import IMPLIED_TYPE_KEY, MANUFACTURED_TYPE

    current = of_part(part)
    if current is not None:
        if current == spec:
            return part
        raise ValueError("%s:%s is printed on %s already" % (part.project_name, part.name, current["printer"]))
    digest = spec.digest()
    with part.printed_lock:
        made = part.printed.get(digest)
        if made is not None:
            return made
        from . import factory

        project = ctx.get_project(part.project_name)
        config = copy.deepcopy(part.config)
        # As the package declares it, not as making the part recorded into it.
        project._restore_declared_properties("part", config.get("orig_name") or part.name, config)
        config[PRINTED_ON] = spec
        if IMPLIED_TYPE_KEY in config:
            # Its geometry is what is printed, on this printer: not the file
            # that was written of what the declared one prints.
            config["type"] = MANUFACTURED_TYPE
            config.pop("path", None)
        made = factory.instantiate("part", config["type"], ctx, project, project, config).part
        part.printed[digest] = made
        return made


#
# Which printer
#


async def tool_async(ctx, name: str, referrer: typing.Optional[str] = None):
    """The object a full name is of, and the tool it says it is: '(object, Tool)'.

    Raises 'tool.ToolError' for one that is not there, that is no tool, or whose
    section cannot be read.
    """
    package, _, object_name = name.partition(":")
    project = ctx.get_project(package)
    if project is None:
        raise pc_tool.ToolError("'%s' is not found: there is no package '%s'" % (name, package))
    obj = await project.get_part_async(object_name, quiet=True, referrer=referrer)
    if obj is None:
        obj = project.get_assembly(object_name, quiet=True, referrer=referrer)
    if obj is None:
        raise pc_tool.ToolError("'%s' is neither a part nor an assembly of '%s'" % (object_name, package))
    try:
        found = pc_tool.of_shape(obj)
    except pc_tool.ToolError as e:
        raise pc_tool.ToolError("%s: %s" % (name, e)) from e
    if found is None:
        raise pc_tool.ToolError("%s is no tool: it has no '%s:' section" % (name, pc_tool.SECTION))
    return obj, found


async def _printer_async(ctx, name: str, referrer: typing.Optional[str] = None) -> pc_tool.Printer:
    _obj, found = await tool_async(ctx, name, referrer)
    if found.printer is None:
        raise pc_tool.ToolError(
            "%s is a tool of type '%s', and not a '%s'" % (name, found.kind.name, tool_kinds.PRINTER)
        )
    return found.printer


class Offered(typing.NamedTuple):
    """One printer a provider says it prints on."""

    name: str
    takes: str
    default: bool


def offered(provider) -> list:
    """The tools a provider's declaration lists ('tools:'), by full name. Raises 'tool.ToolError'.

    A list as a garage's is: each an object, by its name in the provider's
    package or a full one, one of them the 'default' -- the first where none
    says so. With each, what the provider does with what it is sent ('takes:').
    """
    config = getattr(provider, "config", None) or {}
    listed = config.get("tools")
    if listed is None:
        return []
    what = "'tools:' of the provider %s" % provider.name
    package = provider.name.partition(":")[0]
    if not isinstance(listed, list):
        raise pc_tool.ToolError("%s is not a list: %r" % (what, listed))
    found = []
    for entry in listed:
        entry = {"object": entry} if isinstance(entry, str) else entry
        name = entry.get("object") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise pc_tool.ToolError("%s has an entry that names no 'object:': %r" % (what, entry))
        takes = entry.get("takes", tool_kinds.TAKES_MODEL)
        if takes not in tool_kinds.TAKES:
            raise pc_tool.ToolError(
                "%s: 'takes:' is %r; it is one of %s"
                % (what, takes, ", ".join("'%s'" % one for one in tool_kinds.TAKES))
            )
        found.append(
            Offered("%s:%s" % resolve_resource_path(package, name.strip()), takes, entry.get("default") is True)
        )
    if found and not any(one.default for one in found):
        found[0] = found[0]._replace(default=True)
    return found


def absolute_tools(config, package: str):
    """A provider's declaration with the 'tools:' in it by full name, as 'package', which declares them, means them.

    What an enrich of a provider in another package is given of it: the names
    would be read from there otherwise.
    """
    listed = config.get("tools") if isinstance(config, dict) else None
    if not isinstance(listed, list):
        return config

    def absolute(entry):
        if isinstance(entry, str):
            return "%s:%s" % resolve_resource_path(package, entry.strip())
        if isinstance(entry, dict) and isinstance(entry.get("object"), str):
            return {**entry, "object": absolute(entry["object"])}
        return entry

    return {**config, "tools": [absolute(entry) for entry in listed]}


async def printer_of_provider_async(ctx, provider) -> typing.Optional[tuple]:
    """The printer 'provider' prints on, as '(Printer, takes)', or None for one that names none.

    The default of the '3d-printer's it lists. Raises 'tool.ToolError' where
    what it lists cannot be read.
    """
    listed = sorted(offered(provider), key=lambda one: not one.default)
    package = provider.name.partition(":")[0]
    for one in listed:
        _obj, found = await tool_async(ctx, one.name, package)
        if found.printer is not None:
            return found.printer, one.takes
    return None


async def for_provider_async(ctx, part, provider) -> typing.Optional[tuple]:
    """'part' as 'provider' prints it, as '(part, takes)'; None for a part that is not printed, or where it names no printer.

    Raises ValueError where the provider's printer cannot print it, or cannot be read.
    """
    if not is_printed(part):
        return None
    found = await printer_of_provider_async(ctx, provider)
    if found is None:
        return None
    from .part_config import PartConfiguration

    printer, takes = found
    if takes == tool_kinds.TAKES_PROGRAM and printer.no_program():
        raise pc_tool.ToolError("%s is sent programs: %s: %s" % (provider.name, printer.name, printer.no_program()))
    made = printed_on(ctx, part, printer)
    problem = PartConfiguration.get_manufacturing_data(made).machine_error
    if problem:
        raise ValueError("%s cannot print %s:%s: %s" % (provider.name, part.project_name, part.name, problem))
    return made, takes


async def program_async(ctx, part) -> tuple:
    """The program 'part' is printed by, as '(bytes, extension)': what `pc design cam` writes for it."""
    from . import records
    from .part_config_manufacturing import MACHINE_FFF

    with records.staging("partcad-program-") as directory:
        route = await part.route_async(
            ctx, output_dir=directory, purpose="supply", machine=MACHINE_FFF, own_directory=True
        )
        program = records.read_written(route["filepath"])
        if program is None:
            raise RuntimeError("the program of '%s:%s' was not written" % (part.project_name, part.name))
        return program, os.path.splitext(route["filepath"])[1].lstrip(".")


async def choose_async(ctx, part, root: typing.Optional[str] = None) -> Chosen:
    """The printer 'part' is printed on, as the user of this request has it: see the module's description.

    'root' is the full name of what is looked at, whose Build vs Buy choices
    apply: the part itself, or the assembly it is in.
    """
    from . import build_plan, procurement

    name = "%s:%s" % (part.project_name, part.name)
    root = root or name
    current = workshop()
    if current is None:
        return Chosen(None, None, "nothing was said of the tools it is made with")
    known = current.chosen.get((root, name))
    if known is None:
        known = current.chosen[(root, name)] = await _choose_async(
            ctx, part, name, root, current, build_plan, procurement
        )
    return known


async def _choose_async(ctx, part, name, root, current, build_plan, procurement) -> Chosen:
    chosen = build_plan.choice_for(root, name)
    if chosen != BUILD:
        if procurement.is_bought(part, ctx):
            return Chosen(None, "buy", "it is bought as it is, and printed by nobody here")
        # As the cart asks them: the suppliers of what it is bought for first.
        suppliers = {}
        buyer = ctx.get_project(root.partition(":")[0]) if root != name else None
        if buyer is not None:
            suppliers = await buyer.get_suppliers_async()
        manufacturers = await procurement.manufacturers_async(ctx, part, suppliers)
        if manufacturers:
            provider = manufacturers[0]
            found = await printer_of_provider_async(ctx, provider)
            if found is None:
                return Chosen(
                    None,
                    "buy",
                    "%s, which it is bought from, does not say what it prints on ('tools:')" % provider.name,
                    provider.name,
                    tool_kinds.TAKES_MODEL,
                )
            printer, takes = found
            return Chosen(printer, "buy", "what %s prints on" % provider.name, provider.name, takes)
    default = current.tools.get(tool_kinds.PRINTER)
    if not default:
        return Chosen(
            None,
            "build",
            "the garage has no default '%s': 'pc manuf tools add' puts one there" % tool_kinds.PRINTER,
        )
    try:
        printer = await _printer_async(ctx, default)
    except pc_tool.ToolError as e:
        # The garage serves every package of the user's, and its printer may be
        # in one that this one does not know of.
        raise pc_tool.ToolError(
            "it is printed on the default '%s' of the garage, and %s. Make the package it is in one of the "
            "'dependencies:' here, or make another printer the default ('pc manuf tools update --default')"
            % (tool_kinds.PRINTER, e)
        ) from e
    return Chosen(printer, "build", "the default '%s' of the garage" % tool_kinds.PRINTER)


# What a print by somebody else is, by what they take of its route.
_PREDICTED = {
    tool_kinds.TAKES_PROGRAM: "",
    tool_kinds.TAKES_PROJECT: "; it is sent the settings and lays the path itself, so this is close to its print and "
    "not the same",
    tool_kinds.TAKES_MODEL: "; it slices the model itself, so this is what to expect of its print and not the print",
}


def _say(name: str, chosen: Chosen) -> None:
    """Say once a request which printer a part is taken as printed on, and once of all the parts it is so of why none."""
    current = workshop()
    if current is None:
        return
    if chosen.printer is not None:
        said = (chosen.printer.name, name)
        text = "%s is printed on %s, %s%s" % (
            name,
            chosen.printer.name,
            chosen.why,
            _PREDICTED.get(chosen.takes or "", ""),
        )
    else:
        said = ("", chosen.why)
        text = "%s is taken as it is declared: %s" % (name, chosen.why)
    if said in current.said:
        return
    current.said.add(said)
    pc_logging.info(text)


async def as_made_async(ctx, shape, root: typing.Optional[str] = None):
    """'shape' as it is really made: its prints on the printers they are printed on. 'shape' itself where nothing changes.

    A printed part, or an assembly with printed parts anywhere in it. Raises
    'tool.ToolError' where the printer it would be printed on cannot be read: a
    print worked out for another printer in its place would be an answer to
    another question.
    """
    from .assembly import Assembly
    from .part import Part

    if workshop() is None:
        return shape
    if isinstance(shape, Part):
        if of_part(shape) is not None or not is_printed(shape):
            return shape
        chosen = await choose_async(ctx, shape, root)
        _say("%s:%s" % (shape.project_name, shape.name), chosen)
        return shape if chosen.printer is None else printed_on(ctx, shape, chosen.printer)
    if isinstance(shape, Assembly):
        return await _assembly_async(ctx, shape, root or "%s:%s" % (shape.project_name, shape.name))
    return shape


async def _assembly_async(ctx, assembly, root: str):
    """'assembly' with the prints in it as they are printed: a view of it, or itself where it holds none."""
    from . import assembly_filter

    if getattr(assembly, "printed_with", None):
        return assembly
    current = workshop()
    assert current is not None  # 'as_made_async' asks only where there is one
    known = current.views.get((root, id(assembly)))
    if known is not None:
        return known[1]
    try:
        await assembly.do_instantiate()
    except Exception as e:  # pylint: disable=broad-except
        # One that cannot be put together says so to whoever builds it next.
        pc_logging.debug("%s: what it is made of cannot be told: %s" % (root, e))
        return assembly
    children, printers, names = [], [], set()
    for index, child in enumerate(assembly.children):
        item = await as_made_async(ctx, child.item, root)
        if item is child.item:
            children.append(child)
            continue
        name = child.name if child.name is not None else assembly.link_name(index)
        children.append(assembly_filter._recast(child, item, name))
        said = printed_said(item) or {}
        printers.append([name, said.get("digest")])
        names.update(str(said.get("printer")).split(", "))
    if not printers:
        # Kept with the assembly itself, whose 'id' must stay its own meanwhile.
        return current.views.setdefault((root, id(assembly)), (assembly, assembly))[1]
    view = assembly_filter.derive(assembly, children)
    # Connected where the assembly is, which 'derive' leaves out for the views it is otherwise asked for.
    view.with_ports = assembly.with_ports
    view.artifact_identity = "printed:%s" % hashlib.sha256(json.dumps(printers).encode()).hexdigest()[:16]
    view.printed_with = sorted(names)
    return current.views.setdefault((root, id(assembly)), (assembly, view))[1]
