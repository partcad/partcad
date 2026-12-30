#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How far a print comes out from its design: the 'warpage' analysis.

A print is laid hot and cools as it is laid, and what cools shrinks. The bed
holds it flat while it does; taken off the bed, it is free to pull itself out of
shape. This analysis works out how far, before anything is printed: it follows
the program `pc cam` writes for the part, line by line, with a solver that knows
what the material does as it cools, and compares what comes off the bed with the
design, face by face and edge by edge, against the design's tolerance.

It is one of the analyses of `partcad.cae` -- `pc cae warpage`, a tab of the
IDE's **Analysis**, a check of `pc qual test` -- and it is run like them: an
implementation named `<package>:<file type>`, in a sandbox, cached by what it was
asked. It differs in what it is asked of and what it is judged by:

**It is asked of a part printed on a filament printer, and of no other.** Such a
part says so by its `manufacturing: fff:` section, and that is all it has to say:
there is nothing to add for `pc cae warpage` to run ('locked'). A `warpage:`
section says it is to be checked by `pc qual test` as well -- a run can take
hours -- and may name who runs it and what that solver is tuned with. A part of
any other kind that has one is refused.

**What it is asked under is how the part is made.** The nozzle's temperature, the
bed's, the air's, how it is cooled and when it comes off are the printer's, and
are under `manufacturing: fff:`, where a printer's settings are. What it does as
it cools is the material's. None of it can be said under `warpage:`, handed over
for one run or defaulted: a number that was not what the part is printed at would
be about some other print. One that is missing is reported by name, with where it
goes ('inputs').

**The program is what is analysed.** `pc cam` writes those temperatures into it,
and it is read back from there before anything is solved ('check_program'): a
slicer that prints at temperatures of its own is caught, rather than analysed at
the ones it does not print at.

**It is judged by the tolerance of the design** -- the `tolerance:` of the part
`manufacturing: source:` names, which is what the print is a print of. How far a
face is out is how far it is from the design's face, across it; an edge, from the
design's edge. The comparison is PartCAD's and not the solver's
(`wrappers/wrapper_warpage.py`), so it is the same comparison whoever solves. A
design with no tolerance is not judged, and what is not judged does not pass.

**What a run leaves is a record**, as any other analysis's is ('records'): the
comparison as values, written by PartCAD and not by the solver -- the design's
faces and edges, how far off each point is, which way it went, and the tolerance.
It is what `pc cae render --warpage` draws, deformed or not, what `pc cae export
--warpage -t vtu` writes, and what the tab's legend and controls read.

What this does not know about is everything else that makes a print differ from
its design: the steps a slope is printed in, a corner the nozzle rounds, a layer
that shifts. It is warping and shrinking, and no more.

**What an implementation is handed**, beside its own parameters:

* `route` -- the program, as text, in the frame it was written in;
* `process` -- what the part is printed at ('PROCESS'), temperatures in degrees
  Celsius, lengths in mm, speeds in mm/min and the cooling in W/(m^2*K);
* `material` -- what it is printed in ('MATERIAL'), in SI, its glass transition in
  degrees Celsius;
* `wrapped` -- the design, in its own frame, as every implementation is handed the
  shape; and `tool_axis_vector`, the axis the printer comes down along.

**What it answers with** is a *field*, written to the path it is given: a NumPy
`.npz` holding `points` (N, 3), where what was laid was laid, and `displacement`
(N, 3), how far each had moved once the print was off the bed and cold, both in
mm and in the program's frame; and, where it has it, `stress` (N,), the von Mises
stress left there, in MPa. Nothing but the print: no bed, no brim. Its `findings`
are for what makes the field not to be trusted, and fail the part.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import tempfile
import typing

from partcad_utils import timeouts

from . import cache_artifacts
from . import cae as pc_cae
from . import cam as pc_cam
from . import implementation_parameters
from . import logging as pc_logging
from . import output, print_limits, records, sandbox_versions, shape_envelope, wrapper
from .part_config_manufacturing import MACHINE_FFF, METHOD_ADDITIVE, PRINT_TEMPERATURE_KEYS

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project
    from .shape import Shape

# What the comparison writes, whatever the implementation's field is.
MODEL_EXTENSION = "glb"

# What the wrapper that compares needs beyond what every sandbox has: build123d
# brings SciPy, whose tree finds the field's points nearest a face.
_DEPENDENCIES = (sandbox_versions.BUILD123D, sandbox_versions.OCP)

# What has to be known about the printer. The line, the layer and the speeds are
# what the program was written with and what the heat arrives by; the rest is what
# it is laid at, on and in.
GEOMETRY = ("lineWidth", "layerHeight", "feed", "travel")
PROCESS = GEOMETRY + PRINT_TEMPERATURE_KEYS + ("coolingCoefficient",)

# What has to be known about the material: the key a 'materials:' entry states it
# under, the attribute of 'material.Material' it is read from, and what it is.
MATERIAL = (
    ("youngsModulus", "youngs_modulus", "how stiff it is"),
    ("poissonsRatio", "poissons_ratio", "how it narrows as it is pulled"),
    ("density", "density", "how heavy it is"),
    ("thermalConductivity", "thermal_conductivity", "how well it conducts heat"),
    ("specificHeat", "specific_heat", "how much heat it takes to warm it"),
    ("thermalExpansion", "thermal_expansion", "how much it shrinks as it cools"),
    ("glassTransition", "glass_transition", "what temperature it sets at"),
)

# Two temperatures are one within this: a program is written to a whole degree.
SAME_TEMPERATURE = 0.5


# There is no answer to show yet: what 'stored' raises where the question has not been asked.
NotRun = pc_cae.NotRun


# --------------------------------------------------------------------------- #
# Which parts have it                                                         #
# --------------------------------------------------------------------------- #


def locked(shape: Shape) -> typing.Optional[str]:
    """Why this analysis does not apply to 'shape', as the end of a sentence about it, or None when it does.

    What the IDE says of the tab it does not open, and what `pc cae warpage` says
    of the part it does not run.
    """
    if getattr(shape, "kind", None) != "part":
        return "only a part is printed"
    from .part_config import PartConfiguration

    try:
        data = PartConfiguration.get_manufacturing_data(shape)
    except Exception as e:  # pylint: disable=broad-except
        return "how it is made cannot be read: %s" % e
    if data is None or data.method != METHOD_ADDITIVE:
        return "it is not printed on a filament printer ('manufacturing: fff:')"
    if data.machine_error:
        return "its printer cannot be read: %s" % data.machine_error
    chosen = data.machine_named(MACHINE_FFF)
    if chosen is None or not chosen.declared:
        return "it does not say what it is printed on ('manufacturing: fff:')"
    return print_limits.not_made(shape)


def nothing_to_run(shape, what: str) -> str:
    """The sentence a request to run it on a part that does not have it is answered with."""
    return "%s cannot be analysed for warpage: %s" % (what, locked(shape) or "there is nothing to run")


def of_shape(shape: Shape, config) -> list:
    """The one entry of a part printed on a filament printer, whether or not it has a `warpage:` section; else none.

    Raises:
        CaeConfigError: a part that is not printed on one has the section.
    """
    stated = isinstance(config, dict) and pc_cae.WARPAGE in config
    reason = locked(shape)
    if reason is not None:
        if not stated:
            return []
        raise pc_cae.CaeConfigError("'%s:' does not apply to this part: %s" % (pc_cae.WARPAGE, reason))
    if stated:
        return pc_cae.declared(pc_cae.WARPAGE, config[pc_cae.WARPAGE])
    return [pc_cae.Scenario(pc_cae.WARPAGE, pc_cae.LEGACY_SCENARIO, {}, legacy=True, implied=True)]


# --------------------------------------------------------------------------- #
# What it is printed at, and in                                               #
# --------------------------------------------------------------------------- #


def cooling_coefficient(stated: dict, printer: typing.Optional[dict] = None) -> typing.Optional[float]:
    """How readily the print gives its heat to the air, in W/(m^2*K), or None where its printer says nothing of it.

    'printer' is the printer the part is printed on, where it is one that exists
    ('printers.Spec'): what its fan gives is its own to state ('tool: cooling:').

    Raises:
        CaeConfigError: the part states how fast the fan runs, and nothing says
            what that fan gives: that takes the fan, its duct and how far it
            stands from the bead, which are a printer's. A figure made up
            instead would decide the answer.
    """
    if stated.get("coolingCoefficient") is not None:
        return float(stated["coolingCoefficient"])
    if stated.get("fan") is None:
        return None
    from . import printers

    fan = float(stated["fan"])
    given = printers.cooling_of(printer, fan)
    if given is not None:
        return given
    if printer is not None:
        raise pc_cae.CaeConfigError(
            "%s runs its fan at %g%%, and does not say how well that cools a print: state 'tool: cooling: {stopped: ..., "
            "full: ...}' there, in W/(m^2*K)" % (printer["printer"], fan * 100.0)
        )
    raise pc_cae.CaeConfigError(
        "its printer states its fan ('fff: fan:', %g%%), and how well that cools a print cannot be worked out: it "
        "takes the printer it is printed on, which says what its fan gives ('tool: cooling:'). Put that printer in "
        "the shop ('pc manuf tools add'), or state 'fff: coolingCoefficient:', in W/(m^2*K), instead of 'fan:'"
        % (fan * 100.0)
    )


class Inputs:
    """What a print is analysed under: 'process', 'material', and a sentence for each figure that nothing states."""

    def __init__(self) -> None:
        self.process: dict = {}
        self.material: dict = {}
        self.missing: list = []


def inputs(ctx: Context, shape: Shape) -> Inputs:
    """What the part's printer and its material say about its print, and what they do not."""
    result = Inputs()
    printer = print_limits.printer_inputs(shape, GEOMETRY + PRINT_TEMPERATURE_KEYS)
    result.process = {key: figure.value for key, figure in printer.figures.items()}
    result.missing += printer.missing

    chosen = print_limits.printer(shape)
    stated = dict(chosen.options) if chosen is not None and chosen.declared else {}
    try:
        cooling = cooling_coefficient(stated, chosen.printer if chosen is not None else None)
    except pc_cae.CaeConfigError as e:
        result.missing.append(str(e))
    else:
        if cooling is None:
            result.missing.append("its printer does not say how well the print is cooled ('fff: coolingCoefficient:')")
        else:
            result.process["coolingCoefficient"] = cooling

    reference = shape.material_reference()
    words = "how it behaves as it cools"
    if reference is None:
        result.missing.append("it names no material ('properties: material:') to say %s" % words)
        return result
    material = shape.get_material(ctx)
    if material is None:
        result.missing.append("its material '%s' is not found, so nothing says %s" % (reference, words))
        return result
    for key, attribute, what in MATERIAL:
        value = getattr(material, attribute, None)
        if value is None:
            result.missing.append(
                "its material '%s' does not say %s: state '%s:' there" % (material.reference(), what, key)
            )
        else:
            result.material[key] = float(value)
    return result


# What the IDE's line about the process says, in order: the key and its label.
_ROWS = (
    ("nozzleTemperature", "Nozzle", "C"),
    ("bedTemperature", "Bed", "C"),
    ("chamberTemperature", "Chamber", "C"),
    ("releaseTemperature", "Released at", "C"),
)


def process_rows(ctx: Context, shape: Shape) -> list:
    """How the part is printed, as a client shows it: a label and a value each, None for what is not stated.

    'name' is the key it is stated under, and 'material' the first.
    """
    chosen = print_limits.printer(shape)
    stated = dict(chosen.options) if chosen is not None and chosen.declared else {}
    reference = shape.material_reference()
    material = None if reference is None else shape.get_material(ctx)
    rows = [
        {
            "name": "material",
            "label": "Material",
            "value": (getattr(material, "formal", None) or reference) if reference is not None else None,
        }
    ]
    for key, label, unit in _ROWS:
        value = stated.get(key)
        rows.append({"name": key, "label": label, "value": None if value is None else "%g %s" % (value, unit)})
    if stated.get("fan") is not None:
        rows.append({"name": "fan", "label": "Fan", "value": "%g%%" % (float(stated["fan"]) * 100.0)})
    else:
        value = stated.get("coolingCoefficient")
        rows.append(
            {
                "name": "coolingCoefficient",
                "label": "Cooling",
                "value": None if value is None else "%g W/(m^2*K)" % value,
            }
        )
    return rows


# --------------------------------------------------------------------------- #
# The program                                                                 #
# --------------------------------------------------------------------------- #

_WORD = re.compile(r"([A-Z])\s*([-+]?(?:[0-9]+\.?[0-9]*|\.[0-9]+))")
_COMMENT = re.compile(r"\([^)]*\)|;.*")

# The commands that say how hot: to be it, or to be it and wait.
# Looked up by the number a G-code word was read as, which is a float.
_HEATS: dict[float, str] = {
    104: "nozzleTemperature",
    109: "nozzleTemperature",
    140: "bedTemperature",
    190: "bedTemperature",
    141: "chamberTemperature",
    191: "chamberTemperature",
}


def laid_at(text: str) -> dict:
    """The temperatures a program lays its material at: key -> every one in effect at a move that extrudes.

    None among them is a move made before the program said how hot. What it is
    heated to on the way -- a nozzle warmed to 160 while the bed heats -- is not
    what anything is laid at, and is left out.
    """
    current: dict[str, typing.Optional[float]] = {
        "nozzleTemperature": None,
        "bedTemperature": None,
        "chamberTemperature": None,
    }
    found = {key: set() for key in current}
    relative, at = False, 0.0
    for line in text.splitlines():
        line = _COMMENT.sub(" ", line).strip().upper()
        if not line:
            continue
        words = dict((letter, float(number)) for letter, number in _WORD.findall(line))
        m, g = words.get("M"), words.get("G")
        if m in _HEATS:
            # 'R' is the same as 'S', and waits for a hot one to cool.
            value = words.get("S", words.get("R"))
            if value is not None:
                current[_HEATS[m]] = value
        elif m == 82 or g == 90:
            relative = False
        elif m == 83 or g == 91:
            relative = True
        elif g == 92 and "E" in words:
            at = words["E"]
        elif g in (0, 1, 2, 3) and "E" in words:
            by = words["E"] if relative else words["E"] - at
            at = at + by
            if by > 0 and ("X" in words or "Y" in words):
                for key, value in current.items():
                    found[key].add(value)
    return found


def check_program(text: str, process: dict, router: str) -> None:
    """Refuse a program that does not print at what the part says it is printed at.

    The nozzle and the bed have to be said. The air around the print is compared
    where the program heats it: most printers cannot, and one that is not asked
    to is at whatever the part says the air is at.

    Raises:
        CaeConfigError: it lays the material at another temperature, or does not
            say at what.
    """
    words = {"nozzleTemperature": "nozzle", "bedTemperature": "bed", "chamberTemperature": "chamber"}
    laid = laid_at(text)
    if not any(laid.values()):
        raise pc_cae.CaeConfigError("the program '%s' writes lays nothing" % router)
    for key, values in laid.items():
        wanted = process[key]
        if key == "chamberTemperature":
            # Zero is a heater that is off, and not air at zero.
            values = {value for value in values if value}
        if all(value is not None and abs(value - wanted) <= SAME_TEMPERATURE for value in values):
            continue
        found = sorted(value for value in values if value is not None)
        raise pc_cae.CaeConfigError(
            "the program '%s' writes %s, and the part is printed with it at %g C ('fff: %s:'): what would be "
            "analysed is not what would be printed"
            % (
                router,
                (
                    "lays the material with the %s at %s C" % (words[key], ", ".join("%g" % value for value in found))
                    if found
                    else "does not say how hot the %s is" % words[key]
                ),
                wanted,
                key,
            )
        )


async def _program_async(shape: Shape, ctx: Context, scratch: str) -> tuple:
    """The part's program and who wrote it: what `pc cam -m fff` writes, into a directory thrown away after."""
    try:
        route = await shape.route_async(
            ctx, output_dir=scratch, purpose="warpage", machine=MACHINE_FFF, own_directory=True
        )
    except pc_cam.CamConfigError as e:
        raise pc_cae.CaeConfigError(str(e)) from e
    with open(route["filepath"], "r", encoding="utf-8", errors="replace") as f:
        return f.read(), route["implementation"]


# --------------------------------------------------------------------------- #
# The verdict                                                                 #
# --------------------------------------------------------------------------- #


async def design_async(ctx: Context, shape: Shape):
    """What the part is a print of: the part its `manufacturing: source:` names, or itself where it names none."""
    from .part_config import PartConfiguration
    from .qual.basic.manufacturability_reference import resolve_reference

    data = PartConfiguration.get_manufacturing_data(shape)
    if not data.design:
        return shape
    design = await resolve_reference(ctx, shape, data.design, "part")
    if design is None:
        raise pc_cae.CaeConfigError("it is printed from '%s', which is not found" % data.design)
    return design


def tolerance_of(design) -> typing.Optional[float]:
    """The general tolerance the design states, in mm, or None: how far any face or edge of it may be off."""
    from .qual.topology.tolerance import general_tolerance

    return general_tolerance(design)


def not_judged(design) -> str:
    """What is said of a print whose design has no tolerance to hold it to."""
    return (
        "not judged: its design, '%s:%s', states no general tolerance ('tolerance:'), so nothing says how far a "
        "face or an edge of it may be off" % (design.project_name, design.name)
    )


def feature_label(record: dict) -> str:
    """'Edge 7'."""
    return "%s %d" % (str(record["kind"]).capitalize(), record["index"])


def _millimetres(value: float, limit: typing.Optional[float] = None) -> str:
    """'0.26', with as many digits as it takes to tell it from the limit it is past."""
    text = "%.2f" % value
    for digits in range(3, 7):
        if limit is None or value <= limit or text != "%.*f" % (digits - 1, limit):
            break
        text = "%.*f" % (digits, value)
    return text


def judge_features(records: list, tolerance: typing.Optional[float], design) -> tuple:
    """(the records, worst first, each with its tolerance and whether it is within it; the findings they come to).

    A record is within it, not within it, or -- None -- not judged: there is no
    tolerance, or the field says nothing about the feature.
    """
    judged = []
    for record in records:
        deviation = record.get("deviation")
        within = None if tolerance is None or deviation is None else deviation <= tolerance
        judged.append({**record, "label": feature_label(record), "tolerance": tolerance, "within": within})
    # By what is shown of each, so that what is as far out as its neighbour is
    # listed the same way twice: faces first, and by number.
    judged.sort(
        key=lambda record: (
            -round(record["deviation"], 4) if record["deviation"] is not None else 1.0,
            record["kind"] != "face",
            record["index"],
        )
    )

    findings = [
        {
            "severity": "error",
            "message": "%s: %s mm, tolerance %s mm"
            % (
                record["label"],
                _millimetres(record["deviation"], tolerance),
                _millimetres(tolerance),  # pyright: ignore[reportArgumentType] -- judged, so there is one
            ),
            "where": record["feature"],
            # What the record's limit is about too ('cae.FINDING_CATEGORIES').
            "kind": "deviation",
        }
        for record in judged
        if record["within"] is False
    ]
    if tolerance is None:
        findings.append({"severity": "error", "message": not_judged(design)})
    unknown = [record["label"] for record in judged if record["deviation"] is None]
    if unknown:
        findings.append(
            {
                "severity": "error",
                "message": "not judged: nothing is printed where %s %s"
                % (_some(unknown), "is" if len(unknown) == 1 else "are"),
            }
        )
    return judged, findings


def _some(labels: list) -> str:
    """The first few of 'labels', and how many more there are."""
    shown = labels[:5]
    if len(labels) > len(shown):
        return "%s and %d more" % (", ".join(shown), len(labels) - len(shown))
    return shown[0] if len(shown) == 1 else "%s and %s" % (", ".join(shown[:-1]), shown[-1])


def summary(features: list) -> str:
    """'2 of 38 faces and edges are out of tolerance'."""
    out = sum(1 for record in features if record["within"] is False)
    unknown = sum(1 for record in features if record["within"] is None)
    total = len(features)
    text = "%s of %d faces and edges %s out of tolerance" % (out or "none", total, "is" if out == 1 else "are")
    if unknown == total:
        return "none of %d faces and edges is judged" % total
    return text + (", and %d %s not judged" % (unknown, "is" if unknown == 1 else "are") if unknown else "")


# How many of the features that are within their tolerance a report lists: the
# furthest out of them, which is how close the print is to not passing.
_REPORTED = 5


def report(name: str, entry: dict) -> str:
    """What `pc cae warpage` prints of a run: what is out, how close the rest is, and what was measured."""
    lines = ["%s: %s:" % (name, pc_cae.titled(pc_cae.WARPAGE, None))]
    shown = 0
    for feature in entry.get("features") or []:
        if feature["within"] is not False:
            shown += 1
            if shown > _REPORTED:
                continue
        lines.append("\t%s" % _reported(feature))
    if shown > _REPORTED:
        lines.append("\t... and %d more, none of them further out" % (shown - _REPORTED))
    of_features = {feature["feature"] for feature in entry.get("features") or []}
    for finding in entry.get("findings") or []:
        if finding.get("where") not in of_features:
            lines.append("\t%s: %s" % (str(finding.get("severity") or "warning").upper(), finding.get("message", "")))
    lines.append(entry.get("summary") or "")
    for row in entry.get("results") or []:
        lines.append("%s: %s %s" % (row["label"], "%.3g" % row["value"], row.get("unit") or ""))
    return "\n".join(line for line in lines if line)


def _reported(feature: dict) -> str:
    """'Edge 7: 0.26 mm, tolerance 0.20 mm: FAILED'."""
    deviation, tolerance = feature["deviation"], feature["tolerance"]
    if deviation is None:
        return "%s: nothing is printed there: not judged" % feature["label"]
    if tolerance is None:
        return "%s: %s mm: not judged" % (feature["label"], _millimetres(deviation))
    return "%s: %s mm, tolerance %s mm: %s" % (
        feature["label"],
        _millimetres(deviation, tolerance),
        _millimetres(tolerance),
        "ok" if feature["within"] else "FAILED",
    )


# What draws the comparison is part of its answer, and what it answered with
# under each of these is the legend's and the controls' beside the model.
_DRAWN = ("scale", "choices", "bar")


async def compare_async(
    ctx: Context, shape: Shape, design, field: bytes, process: dict, axis, tolerance, directory: str
) -> dict:
    """How far each face and edge of the design is out, with the model that shows it and its record in 'directory'.

    In the sandbox ('wrappers/wrapper_warpage.py'), and remembered: it is
    seconds and not hours, but it is what every opening of the tab asks again.
    'directory' is empty, and holds the run's record after: the comparison as
    values, and the model under the name a record has it by.
    """
    question = {
        "lineWidth": process["lineWidth"],
        "toolAxis": list(axis),
        "tolerance": tolerance,
        records.RESULT_MAX_KEY: pc_cae.result_max_size(ctx),
    }
    # Of the print as much as of its design: 'cache: false' on either keeps nothing made of it.
    key = await design.get_artifact_key_async() if shape.artifacts_cacheable() else None
    hashed = cache_artifacts.wrapper_hash(
        "%s:%s#warpage" % (shape.project_name, shape.name),
        "warpage.py",
        cache_artifacts.content_key(key, field) if key is not None else None,
        requirements=_DEPENDENCIES,
        question={**question, "drawing": pc_cae.drawing_key(ctx)},
    )
    cache = getattr(ctx, "cache_artifacts", None)
    model_path = records.model_in(directory, "." + MODEL_EXTENSION)
    answer = await cache_artifacts.restore_async(cache, hashed, directory=directory)
    if answer is not None and os.path.exists(model_path):
        return answer

    envelope = await design.get_wrapped(ctx)
    if envelope is None:
        raise pc_cae.CaeConfigError("its design, '%s:%s', is empty" % (design.project_name, design.name))
    runtime = ctx.get_python_runtime(version=sandbox_versions.DEFAULT_PYTHON_VERSION)
    for dependency in _DEPENDENCIES:
        await runtime.ensure_async(dependency)
    exitcode, response, errors = await runtime.run_async(
        [wrapper.get("warpage.py"), "warpage"],
        shape_envelope.serialize({"shape": envelope, "field": field, **question}),
    )
    if exitcode != 0 and not errors:
        from .process_crash import describe_exit_code

        errors = "the print could not be compared with its design: %s" % describe_exit_code(exitcode)
    if errors:
        raise Exception(errors)
    answer = shape_envelope.deserialize(response)
    if not answer.pop("success", False):
        raise Exception(
            "the print could not be compared with its design: %s" % (answer.get("exception") or "no answer")
        )
    answer.pop("exception", None)
    left = answer.pop("record")
    for path, content in [(model_path, answer.pop("model"))] + [
        (os.path.join(directory, name), left[name]) for name in (records.RESULT, records.MANIFEST) if name in left
    ]:
        with open(path, "wb") as f:
            f.write(content)
    try:
        answer.update(await _drawn_async(ctx, shape, directory))
    except Exception as e:  # pylint: disable=broad-except
        # The verdict and the model are the answer all the same. Not remembered,
        # so that it is drawn when it is next asked for.
        pc_logging.warning("%s:%s: the comparison cannot be drawn: %s" % (shape.project_name, shape.name, e))
        return answer
    await cache_artifacts.store_async(cache, hashed, answer, directory=directory)
    return answer


async def _drawn_async(ctx: Context, shape: Shape, directory: str) -> dict:
    """What the record in 'directory' is coloured by and what else there is to draw of it: '_DRAWN', each or None.

    Said by what draws it, as of any other analysis's result
    ('cae.prepare_result_async'). One that is too large to keep, or to draw, is
    said, and has none of them.
    """
    what = "%s:%s: the comparison" % (shape.project_name, shape.name)
    nothing = {name: None for name in _DRAWN}
    with records.staging("partcad-result-") as staging:
        result_path, unread = records.result_copy(directory, staging, limit=pc_cae.result_max_size(ctx))
        if result_path is None:
            if unread is not None:
                pc_logging.warning("%s cannot be drawn: %s" % (what, unread))
            return nothing
        prepared = await pc_cae.prepare_result_async(
            ctx, shape, "default", result_path, os.path.join(staging, "model.glb"), allowable=False
        )
    refused = prepared["unread"] or prepared["error"]
    if refused is not None:
        pc_logging.warning("%s cannot be drawn: %s" % (what, refused))
        return nothing
    scale = {key: value for key, value in (prepared["scale"] or {}).items() if key != "problems"}
    return {"scale": scale or None, "choices": prepared["choices"], "bar": prepared["bar"]}


# --------------------------------------------------------------------------- #
# The run                                                                     #
# --------------------------------------------------------------------------- #


async def run_async(
    shape: Shape,
    ctx: Context,
    scenario,
    project: typing.Optional[Project],
    options_project,
    format_name: str,
    filepath,
    output_dir,
    kwargs: dict,
    stored: bool,
) -> dict:
    """'Shape.analyze_async''s run of this analysis, once it knows who runs it.

    Not under the shape's lock, as the others are: a run can be hours, and
    everything the solver reads and writes is in a directory of its own. Two runs
    of one part take turns all the same, so that the second is a read.

    'stored' asks for what was last answered to this very question, and never
    solves: 'NotRun' when there is none.
    """
    from .shape import _scratch_turn

    analysis = pc_cae.WARPAGE
    name = "%s:%s" % (options_project.name, format_name)
    # Not the purpose the route is written under, which takes a turn of its own
    # inside this one; and no turn at all to read what is there already, which
    # must not wait for a run that has hours to go.
    turn, action = contextlib.nullcontext(), contextlib.nullcontext()
    if not stored:
        turn = _scratch_turn(shape, "warpage analysis")
        # Only with a turn: two of one name are never open at once.
        action = pc_logging.Action(analysis.upper(), shape.project_name, shape.name)
    async with turn:
        # The record is held in use, and open, until this returns or until whoever
        # asked for it has read it ('records.holding').
        with action, contextlib.ExitStack() as holds:
            impl, field_path = shape.analysis_getopts(
                ctx, analysis, format_name, project, filepath, options_project, output_dir, scenario
            )
            implementation_parameters.refuse_written_credentials({**impl.parameters, **scenario.params}, name)
            # The model is PartCAD's, whatever the field is written as.
            root = field_path if filepath is None or os.path.isdir(filepath) else filepath
            model_path = os.path.abspath(os.path.splitext(root)[0] + "." + MODEL_EXTENSION)

            asked = inputs(ctx, shape)
            if asked.missing:
                raise pc_cae.CaeConfigError(
                    "%s:%s cannot be analysed for warpage:\n\t%s"
                    % (shape.project_name, shape.name, "\n\t".join(asked.missing))
                )
            design = await design_async(ctx, shape)
            tolerance = tolerance_of(design)

            scratch = tempfile.mkdtemp(prefix="partcad-warpage-")
            try:
                program, router = await _program_async(shape, ctx, scratch)
                # On a thread of its own, as a print is timed: a program can be millions of lines.
                await asyncio.to_thread(check_program, program, asked.process, router)
                # 'of_shape' has an entry only for a part with a printer.
                axis = print_limits.printer(shape).vector  # pyright: ignore[reportOptionalMemberAccess]
                field, result = await _field_async(
                    shape, ctx, design, impl, name, program, asked, axis, kwargs, scratch, stored
                )
                output.report_messages(result, "%s:%s" % (shape.project_name, shape.name))
                compared_in = os.path.join(scratch, "record")
                os.mkdir(compared_in)
                compared = await compare_async(ctx, shape, design, field, asked.process, axis, tolerance, compared_in)
                where = records.analysis_directory(
                    ctx,
                    "%s:%s" % (shape.project_name, shape.name),
                    analysis,
                    scenario.name,
                    name,
                    where=getattr(project, "config_dir", ""),
                )
                async with shape.locked():
                    ctx.ensure_dirs_for_file(model_path)
                    shutil.copyfile(records.model_in(compared_in, "." + MODEL_EXTENSION), model_path)
                    # The usual directory, or another while a run somebody reads has it.
                    where = holds.enter_context(records.own(where))
                    record = holds.enter_context(records.opened(where))
                    records.empty(record)
                    for kept in sorted(os.listdir(compared_in)):
                        records.put(record, kept, os.path.join(compared_in, kept))
            finally:
                shutil.rmtree(scratch, ignore_errors=True)

    features, findings = judge_features(compared["features"], tolerance, design)
    measured = {
        key: compared[key] for key in ("peak_deviation", "peak_residual_stress") if compared.get(key) is not None
    }
    return {
        "object": "%s:%s" % (shape.project_name, shape.name),
        "analysis": analysis,
        "implementation": name,
        "filepath": model_path,
        "extension": MODEL_EXTENSION,
        "findings": findings + pc_cae.normalize_findings(result.get("findings")),
        "remesh": None,
        # The comparison's, over anything the implementation measured under the same name.
        pc_cae.MEASUREMENTS_KEY: {
            **pc_cae.normalize_measurements(result.get(pc_cae.MEASUREMENTS_KEY)),
            **measured,
        },
        pc_cae.UNITS_KEY: pc_cae.normalize_units(result.get(pc_cae.UNITS_KEY)),
        "notes": output.messages(result, output.NOTES_KEY),
        "boundary": [],
        # Every face and edge, worst first: what the others have no counterpart of.
        "features": features,
        "tolerance": tolerance,
        "summary": summary(features),
        "process": process_rows(ctx, shape),
        # What the model is coloured by, what else there is to draw of the
        # comparison, and where it is: as every other analysis answers.
        **{key: compared.get(key) for key in _DRAWN},
        records.KEY: record if record.still_there() else None,
    }


async def _field_async(
    shape: Shape, ctx: Context, design, impl, name, program, asked, axis, kwargs, scratch, stored
) -> tuple:
    """(the field, what the implementation said beside it): solved, or read back where the question was asked before."""
    script = await shape._materialize_output_script(ctx, impl)
    obj = await design.get_wrapped(ctx)
    if obj is None:
        raise pc_cae.CaeConfigError("its design, '%s:%s', is empty" % (design.project_name, design.name))
    request = await shape._output_request(ctx, obj, impl, kwargs)
    # Over every parameter, whatever it is called: what the part is printed at
    # and in is not the implementation's to be told otherwise.
    request.update(
        {
            "analysis": pc_cae.WARPAGE,
            "route": program,
            "process": dict(asked.process),
            "material": dict(asked.material),
            "tool_axis_vector": list(axis),
            "boundary": [],
        }
    )

    cache = getattr(ctx, "cache_artifacts", None)
    design_key = await design.get_artifact_key_async()
    artifact = None
    if design_key is not None:
        artifact = await shape._artifact_hash(
            output.CAE,
            pc_cae.WARPAGE,
            impl,
            script,
            implementation_parameters.keyed(request),
            name,
            extra={"meshed": design_key},
            ctx=ctx,
        )
    field_path = os.path.join(scratch, "field." + impl.extension(None))
    result = await cache_artifacts.restore_async(cache, artifact, files={"field": field_path})
    cached = result is not None
    if not cached:
        if stored:
            raise NotRun("%s:%s has not been analysed for warpage yet" % (shape.project_name, shape.name))
        window = timeouts.seconds({**(impl.parameters or {}), **kwargs}.get(timeouts.KEY))
        with pc_logging.Timeout(window, shape.project_name, shape.name):
            # Not under the shape's lock: the file is nobody else's (see 'run_async').
            result = await shape._run_implementation_locked(ctx, impl, script, request, field_path)
    if result is None:
        raise Exception("The '%s' implementation reported nothing: %s" % (name, script))
    if not result.get("success", False):
        from .shape import sandbox_note

        raise Exception(
            "WARPAGE failed for %s:%s: %s%s"
            % (shape.project_name, shape.name, result.get("exception", "Unknown error"), sandbox_note(ctx, impl))
        )
    if not os.path.exists(field_path):
        raise Exception("the '%s' implementation wrote no field: %s was not written" % (name, field_path))
    result = pc_logging.scrub(result)
    if not cached:
        await cache_artifacts.store_async(cache, artifact, result, files={"field": field_path})
    with open(field_path, "rb") as f:
        return f.read(), result
