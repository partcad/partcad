#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a printed part is held to, and what its print is timed at: figures its printer and its material state.

The two print checks (`printability`, `print-time`) judge a print against
limits, and PartCAD has none of its own to offer. How thin a wall prints is the
line the printer lays. How steep an overhang and how long a bridge hold up is
what the material does on a printer. How long a print takes is how fast that
printer moves. A figure built into PartCAD would be right for one printer and
one material and wrong, silently, for every other, so each is read from the
part's declaration:

* its printer, the part's `manufacturing: fff:` subsection: the line it lays
  (`lineWidth`) and the layer (`layerHeight`), the speed it prints at (`feed`),
  and how it moves (`travel`, `acceleration`, `jerk`);
* its material, the part's `properties: material:`, under the material's own
  `fff:`: the steepest overhang it holds up (`maxOverhangAngle`) and the
  longest bridge (`maxBridge`);
* its router, the package whose script writes the part's route (`pc design cam`'s
  implementation, '//builtin/cam:gcode' unless the part or its package names
  another): how much overhang it supports (`maxOverhangArea`, in its own
  declaration of the file type; `.inf` for a slicer that lays support wherever
  a print needs it). '//builtin/cam:gcode' states 0,
  because it lays no support -- a fact about that router, not a guess about a
  printer -- and a package re-tuning it does not change it ('router_inputs');
* the part itself, where it says better: `qual: topology: printability:`
  states `maxOverhangAngle`, `maxBridge`, `minWall` or `maxOverhangArea` for
  this part alone.

A figure that nothing states is **missing**, and said to be: the check fails
naming where to state it, rather than assuming one. That is the rule for what is
to be made. What is not -- a part or an assembly that says
`manufacturable: false`, or that is bought (`vendor:` and `sku:`) -- is not
printed by whoever made the package, and neither check applies to it
('not_made'). A part that says it is not manufacturable is still held to being
made when it is part of an assembly that is (`force_manufacturing`, which
'manufacturability' sets as it tests what an assembly is made of).
"""

import json
import typing

from .part_config_manufacturing import MACHINE_FFF, PRINT_MOTION_KEYS

if typing.TYPE_CHECKING:
    from .context import Context
    from .shape import Shape

# What the printability check reads from the printer, and what the print-time
# check reads: the line and the layer decide what is printed at all, and the
# rest how long it takes.
GEOMETRY = ("lineWidth", "layerHeight")
MOTION = ("feed", "travel", "acceleration", "jerk")
assert set(MOTION) - {"feed"} == set(PRINT_MOTION_KEYS)

# What the printability check reads from the material, under its 'fff:'. The
# part's own 'qual: topology: printability:' may state either instead.
MATERIAL = ("maxOverhangAngle", "maxBridge")

# Where a part states its own limits.
PART_SECTION = "qual: topology: printability"

# What each figure says, as the end of "<whose> does not say ...": the
# printer's said of the printer, the material's of the material.
_WORDS = {
    "lineWidth": "how wide a line it lays",
    "layerHeight": "how thick a layer it lays",
    "feed": "how fast it prints",
    "travel": "how fast it travels between lines",
    "acceleration": "how fast it gets up to speed",
    "jerk": "what change of speed it makes at once",
    "nozzleTemperature": "how hot it lays the filament",
    "bedTemperature": "how hot its bed is",
    "chamberTemperature": "how warm the air around the print is",
    "releaseTemperature": "how cool the bed is when the print comes off it",
    "maxOverhangAngle": "how steep an overhang it holds up",
    "maxBridge": "how long a bridge it holds up",
}

# Where a route implementation states how much overhang it prints without
# support ('output.MAX_OVERHANG_AREA_KEY'): in its own declaration of the file
# type, beside 'path'.
ROUTER_KEY = "maxOverhangArea"


class Figure(typing.NamedTuple):
    """One limit, and where it was read.

    'phrase' is what a message says after the figure itself: "the 10 mm" and
    then "TPLA holds up ('fff: maxBridge')", "this part allows ('qual: topology:
    printability: maxBridge')" or "line its printer lays ('fff: lineWidth')".
    'none' is what a message says of a figure that is 0, after "which": "its
    router ('//builtin/cam:gcode') does not lay".
    """

    value: float
    phrase: str
    none: str = ""


class Inputs:
    """The figures a check reads, by key, and a sentence for each it needs that nothing states."""

    def __init__(self) -> None:
        self.figures: dict = {}
        self.missing: list = []

    def get(self, key: str):
        figure = self.figures.get(key)
        return None if figure is None else figure.value

    def phrase(self, key: str) -> str:
        figure = self.figures.get(key)
        return "" if figure is None else figure.phrase

    def key(self) -> str:
        """Every figure, where it came from and what is missing: what a verdict on them is keyed by."""
        return json.dumps(
            {"figures": {key: list(figure) for key, figure in self.figures.items()}, "missing": self.missing},
            sort_keys=True,
            default=str,
        )


def _part_phrase(key: str) -> str:
    return "this part allows ('%s: %s')" % (PART_SECTION, key)


def _part_none(key: str) -> str:
    return "this part allows none of ('%s: %s')" % (PART_SECTION, key)


def printer(shape: "Shape"):
    """The printer 'shape' is printed on (a 'MachineConfig'), or None for a part that is not printed."""
    from .part_config import PartConfiguration

    try:
        data = PartConfiguration.get_manufacturing_data(shape)
    except Exception:  # pylint: disable=broad-except
        return None
    if data is None:
        return None
    return data.machine_named(MACHINE_FFF)


def printer_inputs(shape: "Shape", keys, inputs: typing.Optional[Inputs] = None) -> Inputs:
    """What the part's printer states of 'keys', and a sentence for what it does not.

    Only what the part wrote in its 'fff:' subsection: PartCAD's own defaults,
    which the route is drawn with where a part says nothing, are not a figure
    anything is judged against.
    """
    inputs = inputs if inputs is not None else Inputs()
    chosen = printer(shape)
    stated = dict(chosen.options) if chosen is not None and chosen.declared else {}
    need = []
    for key in keys:
        value = stated.get(key)
        if value is None:
            need.append(key)
        else:
            inputs.figures[key] = Figure(float(value), "its printer states ('fff: %s')" % key)
    if not need:
        return inputs
    if not stated and (chosen is None or not chosen.declared):
        inputs.missing.append(
            "it names no printer ('manufacturing: fff:') to say %s: state %s there"
            % (_joined([_WORDS[key] for key in need]), _joined(["'%s:'" % key for key in need], "and"))
        )
        return inputs
    for key in need:
        inputs.missing.append("its printer does not say %s ('fff: %s:')" % (_WORDS[key], key))
    return inputs


def material_inputs(ctx: "Context", shape: "Shape", stated: dict, inputs: typing.Optional[Inputs] = None) -> Inputs:
    """What the part states of 'MATERIAL', or its material does, and a sentence for what neither does.

    'stated' is the part's own 'qual: topology: printability:', as written:
    a figure there is this part's, and outranks its material's.
    """
    inputs = inputs if inputs is not None else Inputs()
    need = []
    for key in MATERIAL:
        value = stated.get(key)
        if value is None:
            need.append(key)
        else:
            inputs.figures[key] = Figure(float(value), _part_phrase(key))
    if not need:
        return inputs
    own = "or state %s on the part ('%s:')" % (_joined(["'%s:'" % key for key in need], "and"), PART_SECTION)
    reference = shape.material_reference()
    if reference is None:
        inputs.missing.append(
            "it names no material ('properties: material:') to say %s: name one whose 'fff:' states %s, %s"
            % (_joined([_WORDS[key] for key in need]), _joined(["'%s:'" % key for key in need], "and"), own)
        )
        return inputs
    material = shape.get_material(ctx)
    if material is None:
        inputs.missing.append(
            "its material '%s' is not found, so nothing says %s: name one that is, %s"
            % (reference, _joined([_WORDS[key] for key in need]), own)
        )
        return inputs
    printing = material.printing()
    label = material.formal or material.reference()
    for key in need:
        if key in printing:
            inputs.figures[key] = Figure(printing[key], "%s holds up ('fff: %s')" % (label, key))
        else:
            inputs.missing.append(
                "its material '%s' does not say %s: state 'fff: %s:' there, or '%s: %s:' on the part"
                % (material.reference(), _WORDS[key], key, PART_SECTION, key)
            )
    return inputs


def printability_inputs(ctx: "Context", shape: "Shape", stated: dict) -> Inputs:
    """Everything 'printability' holds a print to, from its printer, its material and its own 'stated' figures.

    'minWall' is the part's own where it states one, and otherwise the line its
    printer lays: a region narrower than that is one no line fits in, and the
    route leaves it empty. 'maxOverhangArea' is the part's own, or its router's
    ('router_inputs').
    """
    inputs = printer_inputs(shape, GEOMETRY)
    material_inputs(ctx, shape, stated, inputs)
    if stated.get("minWall") is not None:
        inputs.figures["minWall"] = Figure(float(stated["minWall"]), _part_phrase("minWall"))
    elif "lineWidth" in inputs.figures:
        inputs.figures["minWall"] = Figure(
            inputs.figures["lineWidth"].value, "line its printer lays ('fff: lineWidth')"
        )
    if stated.get("maxOverhangArea") is not None:
        inputs.figures["maxOverhangArea"] = Figure(
            float(stated["maxOverhangArea"]), _part_phrase("maxOverhangArea"), _part_none("maxOverhangArea")
        )
    else:
        router_inputs(ctx, shape, inputs)
    return inputs


def router_inputs(ctx: "Context", shape: "Shape", inputs: Inputs) -> None:
    """How much overhang the part's router supports, into 'inputs': what that router states.

    Read from the package whose script writes the part's route, in its own
    declaration of the file type ('Shape.print_router'), and never from a
    package that re-tunes it: what a route implementation lays is not a
    setting. One that states nothing leaves the figure missing, as a printer
    that does not state its line does.
    """
    try:
        name, implementation = shape.print_router(ctx)
        allowed = implementation.max_overhang_area
    except Exception as e:  # pylint: disable=broad-except
        inputs.missing.append("its router cannot be asked how much overhang it supports (%s): %s" % (ROUTER_KEY, e))
        return
    if allowed is None:
        package, _, format_name = name.rpartition(":")
        inputs.missing.append(
            "its router ('%s') does not say how much overhang it supports: state '%s:' in "
            "'cam: %s:' of '%s', or '%s: %s:' on the part"
            % (name, ROUTER_KEY, format_name, package, PART_SECTION, ROUTER_KEY)
        )
        return
    inputs.figures["maxOverhangArea"] = Figure(
        allowed,
        "its router ('%s') supports ('%s')" % (name, ROUTER_KEY),
        "its router ('%s') does not lay" % name,
    )


def print_time_inputs(shape: "Shape") -> Inputs:
    """Everything a print is timed at: the line, the layer and the motion its printer states."""
    return printer_inputs(shape, GEOMETRY + MOTION)


def time_limits(shape: "Shape"):
    """The 'print_time.Limits' the printer of 'shape' states, or None where it does not state them all."""
    from . import print_time

    chosen = printer(shape)
    if chosen is None or not chosen.declared:
        return None
    values = [chosen.options.get(key) for key in ("travel", "acceleration", "jerk")]
    if any(value is None for value in values):
        return None
    return print_time.Limits.from_printer(*values)


def not_made(shape: "Shape", test_ctx: typing.Optional[dict] = None) -> typing.Optional[str]:
    """Why the print checks do not apply to 'shape': it is not to be made, or it is bought. None where they do."""
    from .qual.qualification import Qualification

    forced = Qualification.FORCE_MANUFACTURING in (test_ctx or {})
    if not getattr(shape, "is_manufacturable", True) and not forced:
        return "it says it is not manufacturable ('manufacturable: false'), so nobody prints it"
    if is_bought(shape):
        return "it is bought ('vendor:' and 'sku:'), not printed"
    return None


def is_bought(shape: "Shape") -> bool:
    """Whether 'shape' is bought as it is: a vendor and a SKU (see 'StoreData.is_purchasable')."""
    try:
        return bool(shape.get_store_data().is_purchasable)
    except Exception:  # pylint: disable=broad-except
        return False


def _joined(items, conjunction: str = "or") -> str:
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return "%s %s %s" % (", ".join(items[:-1]), conjunction, items[-1])
