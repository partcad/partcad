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
* the part itself, where it says better: `qual: topology: printability:`
  states `maxOverhangAngle`, `maxBridge` or `minWall` for this part alone.

A figure that nothing states is **missing**, and said to be: the check fails
naming where to state it, rather than assuming one. That is the rule for what is
to be made. What is not -- a part or an assembly that says
`manufacturable: false`, or that is bought (`vendor:` and `sku:`) -- is not
printed by whoever made the package, and neither check applies to it
('not_made'). A part that says it is not manufacturable is still held to being
made when it is part of an assembly that is (`force_manufacturing`, which
'manufacturability' sets as it tests what an assembly is made of).

One figure stays PartCAD's, and it is not a judgment of the print: an overhang
of any area is one too many (`maxOverhangArea`, 0 unless the part says), because
PartCAD's route lays no support -- a fact about the method, not a guess about a
printer.
"""

import json
import typing

from .part_config_manufacturing import MACHINE_FFF, PRINT_MOTION_KEYS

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
    "maxOverhangAngle": "how steep an overhang it holds up",
    "maxBridge": "how long a bridge it holds up",
}


class Figure(typing.NamedTuple):
    """One limit, and where it was read.

    'phrase' is what a message says after the figure itself: "the 10 mm" and
    then "TPLA holds up ('fff: maxBridge')", "this part allows ('qual: topology:
    printability: maxBridge')" or "line its printer lays ('fff: lineWidth')".
    """

    value: float
    phrase: str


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


def printer(shape):
    """The printer 'shape' is printed on (a 'MachineConfig'), or None for a part that is not printed."""
    from .part_config import PartConfiguration

    try:
        data = PartConfiguration.get_manufacturing_data(shape)
    except Exception:  # pylint: disable=broad-except
        return None
    if data is None:
        return None
    return data.machine_named(MACHINE_FFF)


def printer_inputs(shape, keys, inputs: typing.Optional[Inputs] = None) -> Inputs:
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


def material_inputs(ctx, shape, stated: dict, inputs: typing.Optional[Inputs] = None) -> Inputs:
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


def printability_inputs(ctx, shape, stated: dict) -> Inputs:
    """Everything 'printability' holds a print to, from its printer, its material and its own 'stated' figures.

    'minWall' is the part's own where it states one, and otherwise the line its
    printer lays: a region narrower than that is one no line fits in, and the
    route leaves it empty. 'maxOverhangArea' is the part's own, or none at all
    (see the module's docstring).
    """
    inputs = printer_inputs(shape, GEOMETRY)
    material_inputs(ctx, shape, stated, inputs)
    if stated.get("minWall") is not None:
        inputs.figures["minWall"] = Figure(float(stated["minWall"]), _part_phrase("minWall"))
    elif "lineWidth" in inputs.figures:
        inputs.figures["minWall"] = Figure(inputs.get("lineWidth"), "line its printer lays ('fff: lineWidth')")
    if stated.get("maxOverhangArea") is not None:
        inputs.figures["maxOverhangArea"] = Figure(float(stated["maxOverhangArea"]), _part_phrase("maxOverhangArea"))
    else:
        inputs.figures["maxOverhangArea"] = Figure(0.0, "PartCAD's route allows, laying no support")
    return inputs


def print_time_inputs(shape) -> Inputs:
    """Everything a print is timed at: the line, the layer and the motion its printer states."""
    return printer_inputs(shape, GEOMETRY + MOTION)


def time_limits(shape):
    """The 'print_time.Limits' the printer of 'shape' states, or None where it does not state them all."""
    from . import print_time

    chosen = printer(shape)
    if chosen is None or not chosen.declared:
        return None
    values = [chosen.options.get(key) for key in ("travel", "acceleration", "jerk")]
    if any(value is None for value in values):
        return None
    return print_time.Limits.from_printer(*values)


def not_made(shape, test_ctx: typing.Optional[dict] = None) -> typing.Optional[str]:
    """Why the print checks do not apply to 'shape': it is not to be made, or it is bought. None where they do."""
    from .qual.qualification import Qualification

    forced = Qualification.FORCE_MANUFACTURING in (test_ctx or {})
    if not getattr(shape, "is_manufacturable", True) and not forced:
        return "it says it is not manufacturable ('manufacturable: false'), so nobody prints it"
    if is_bought(shape):
        return "it is bought ('vendor:' and 'sku:'), not printed"
    return None


def is_bought(shape) -> bool:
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
