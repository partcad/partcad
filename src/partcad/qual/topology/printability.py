#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The `printability` check `pc qual test` runs: where a print hangs over air, spans too far, or is too thin to print.

A printed part is its design laid down a layer at a time, in the orientation its
printer's subsection names (`fff: toolAxis:` or `along:`). Three things go wrong
with that which no other check sees, because each is a property of the layers
rather than of the solid:

* **A thin wall.** Narrower than the line the printer lays, it is not printed
  at all: the route has nothing to put there, and the feature is missing from
  what comes off the bed. A failure.
* **An overhang.** Layer area with nothing under it, past the angle a print
  holds up on its own (`maxOverhangAngle`, 45 degrees from vertical) and with a
  free edge, needs support -- which a slicer adds and PartCAD's route does not.
  A warning, above `maxOverhangArea` (none by default).
* **A long bridge.** Area that spans air between two anchors prints, and sags.
  A warning, longer than `maxBridge` (10 mm by default).

All three are asked of the same layer sections the route is written from
(`Shape.printability_async`, `//builtin/cam`'s `cam_printability`), so the check
and `pc cam` cannot disagree about what is printed. The orientation is what
decides overhangs and bridges: a T printed stem down hangs its plate over air,
and printed plate down hangs nothing -- the message says to try another axis.

Each kind found is left behind to be looked at (see 'partcad.qual.highlight'):
the layers it occupies as thin prisms, in the colour of a finding. A finding
that is all of the part is said and not drawn.

What it does not do, and the catalog says so too: it does not look at what a
slicer would add (supports, brims, seams), it does not judge surface finish, it
does not know about a second material, and it reads a hole's roof as the
overhang it is rather than as the teardrop a designer might mean.
"""

import hashlib
import json

from ... import cam as pc_cam
from ... import runtime as pc_runtime
from ... import shape_envelope, source_key
from ...part import Part
from ...part_config import PartConfiguration
from ...part_config_manufacturing import MACHINE_FFF, METHOD_ADDITIVE
from .. import config as qual_config
from .. import highlight
from ..basic.manufacturability_reference import reference_key, resolve_reference
from ..qualification import Qualification, TopologyQualification

# Whether a wall too thin to print fails the part. A warning while it is not,
# which is how a check whose findings are new to the index is landed (the
# catalog says which it is). Off: printed parts in the index -- openvmp's motor
# mounts and enclosures, STEP files -- have walls 0.04 to 0.33 mm thick, and
# they are fixed in the index's 'devel' before this fails them.
ENFORCED = False

# The defaults a part that says nothing is held to (docs/design/additive.md,
# section 9.3): the usual support threshold, from vertical; no overhang at all;
# a bridge a printer holds up without sagging much. 'minWall' has none here: it
# is the printer's line width.
DEFAULT_MAX_OVERHANG_ANGLE = 45.0
DEFAULT_MAX_OVERHANG_AREA = 0.0
DEFAULT_MAX_BRIDGE = 10.0

# Where the check's verdicts and findings live: 'qual: topology: printability:'.
NAME = "printability"


class ParameterError(ValueError):
    """A parameter of 'qual: topology: printability:' that cannot be read as what it is."""


def _number(params: dict, key: str, default, low: float, high=None):
    value = params.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ParameterError("'qual: topology: %s: %s:' is a number, not %r" % (NAME, key, value))
    value = float(value)
    if value < low or (high is not None and value >= high):
        span = "from %g to under %g" % (low, high) if high is not None else "at least %g" % low
        raise ParameterError("'qual: topology: %s: %s:' is %s, not %g" % (NAME, key, span, value))
    return value


def parameters(shape) -> dict:
    """The check's four parameters as 'shape' states them, the defaults filling the rest.

    Read by both print checks, because both ask 'printability_async' the same
    question -- 'print-time' with this check's parameters, so that the two are
    answered by one route run.

    Raises:
        ParameterError: a value that is not the number it has to be.
    """
    params = qual_config.params(shape, qual_config.TOPOLOGY, NAME)
    return {
        "maxOverhangAngle": _number(params, "maxOverhangAngle", DEFAULT_MAX_OVERHANG_ANGLE, 0.0, 90.0),
        "maxOverhangArea": _number(params, "maxOverhangArea", DEFAULT_MAX_OVERHANG_AREA, 0.0),
        "maxBridge": _number(params, "maxBridge", DEFAULT_MAX_BRIDGE, 0.0),
        "minWall": _number(params, "minWall", None, 0.0),
    }


def is_printed(shape) -> bool:
    """Whether 'shape' is a part made by 'manufacturing: method: additive'."""
    if not isinstance(shape, Part):
        return False
    try:
        return PartConfiguration.get_manufacturing_data(shape).method == METHOD_ADDITIVE
    except Exception:  # pylint: disable=broad-except
        return False


async def declaration_key(ctx, shape) -> str:
    """What a print's answer depends on beyond the part's own hash, as a digest.

    The design it is printed from (another object, with its own key), the
    printer as declared -- its axis and its settings, PartCAD's defaults among
    them -- the job it is printed with (its feed, at every layer that can set
    one), the four parameters as written, the code that answers (the sections
    are `//builtin/cam`'s, which no wrapper version covers) and the estimator's
    version. `manufacturing:` and `qual:` are among the keys a part's hash leaves
    out, so none of these would move it.
    """
    data = PartConfiguration.get_manufacturing_data(shape)
    printer = data.machine_named(MACHINE_FFF)
    try:
        answer = parameters(shape)
    except ParameterError as e:
        answer = "malformed:%s" % e
    try:
        code = source_key.package_key(ctx.get_project(Part.PRINTABILITY_IMPLEMENTATION.split(":")[0]))
    except Exception as e:  # pylint: disable=broad-except
        code = "unresolved:%s" % e
    from ... import output, print_time

    # The job the route is written with: what the part says about the print
    # beside its settings ('fff: feed:'), and the layers below it -- the
    # package's 'cam:', '//builtin/cam''s own defaults -- as 'CamTest' keys them.
    try:
        job = json.dumps(pc_cam.declared_config(shape, MACHINE_FFF), sort_keys=True, default=str)
    except Exception as e:  # pylint: disable=broad-except
        job = "unread:%s" % e
    try:
        options_project, format_name = shape._route_implementation(ctx, Part.PRINTABILITY_IMPLEMENTATION)
        opts, _ = shape._output_getopts(
            ctx, format_name, output.CAM, ctx.get_project(shape.project_name), options_project
        )
        job += json.dumps(opts, sort_keys=True, default=str)
    except Exception as e:  # pylint: disable=broad-except
        job += "unresolved:%s" % e

    declared = [
        await reference_key(ctx, shape, data.design, "part") if data.design else "design@self",
        printer.key() if printer is not None else "",
        job,
        str(bool(printer is not None and printer.declared)),
        "error:%s" % (data.machine_error or ""),
        json.dumps(answer, sort_keys=True, default=str),
        code,
        "time:%d" % print_time.VERSION,
    ]
    return hashlib.sha256("\n".join(declared).encode()).hexdigest()[:16]


async def subject_problem(ctx, shape):
    """Why the print of 'shape' cannot be asked about, in 'manufacturability-additive''s words, or None.

    The design that is not found, does not build or is not a closed solid is
    that check's finding, and reported there; this one has nothing to say about
    the print of it.
    """
    data = PartConfiguration.get_manufacturing_data(shape)
    if data.machine_error:
        return "its additive declaration cannot be read: 'manufacturability-additive' reports it"
    subject = shape
    if data.design:
        subject = await resolve_reference(ctx, shape, data.design, "part")
        if subject is None:
            return "the design '%s' it is printed from is not found: 'manufacturability-additive' reports it" % (
                data.design
            )
    what = "the design '%s'" % data.design if data.design else "it"
    try:
        solidity = await subject.get_solidity_async(ctx)
    except Exception:  # pylint: disable=broad-except
        solidity = None
    if solidity is None:
        return "%s does not build: 'manufacturability-additive' reports it" % what
    volume = solidity.get("volume")
    if not solidity.get("solids") or volume is None or volume <= 0:
        return (
            "%s is not a closed solid, so nothing says what is inside it: 'manufacturability-additive' reports it"
            % (what)
        )
    return None


def number(value: float) -> str:
    """A figure as a sentence gives it: '16.7', '30', '1000'."""
    text = "%.1f" % float(value)
    return text[:-2] if text.endswith(".0") else text


def area(value: float) -> str:
    """An area in mm², to the square millimetre where that is a fair figure."""
    return "%.0f" % value if value >= 10 else "%.1f" % value


def where(axis: str, heights) -> str:
    """'at z 20.1 mm' or 'from z 2.0 to 12.0 mm', along the design's axis the part is built up."""
    low, high = (float(heights[0]), float(heights[-1])) if isinstance(heights, (list, tuple)) else (heights, heights)
    if abs(high - low) < 0.05:
        return "at %s %.1f mm" % (axis, low)
    return "from %s %.1f to %.1f mm" % (axis, low, high)


def _covers_all(found: dict, key: str) -> bool:
    """Whether the area of one kind found is all of the print's, which is said and not drawn.

    Both are sums of areas rounded in the sandbox, so a finding that is the
    whole of it can come out a hair under: a thousandth is allowed for.
    """
    return highlight.covers_all(float(found.get(key) or 0.0), float(found.get("total_area") or 0.0) * 0.999)


def _alike(found: list, said) -> list:
    """The findings that would be said in the same words, together: [(words, [finding, ...])], in order.

    A motor mount's four screw holes leave four walls of one thickness over one
    stretch of height, and a sentence apiece reads as one finding said four
    times. Each is still drawn where it is.
    """
    groups = {}
    for each in found:
        groups.setdefault(said(each), []).append(each)
    return list(groups.items())


class PrintabilityTest(TopologyQualification):
    # Whether the design is a solid at all ('subject_problem'); the route
    # itself is keyed by '//builtin/cam''s own sources ('declaration_key').
    WRAPPERS = ("solidity.py",)

    def __init__(self) -> None:
        """`pc qual test -f print` selects it with 'print-time'."""
        super().__init__(NAME)

    def inapplicable(self, shape):
        if not isinstance(shape, Part):
            return "only a part is printed; an assembly's parts are each checked in their own right"
        if not is_printed(shape):
            return "it is not made by the 'additive' method ('manufacturing: method')"
        return None

    async def cache_key_suffix(self, ctx, shape) -> str:
        """The design, the printer, the parameters and the code (see 'declaration_key'), and 'ENFORCED'.

        A verdict is keyed on the wrappers it ran and not on this module, so a
        release that turns 'ENFORCED' on would otherwise read back the passes it
        left with a thin wall warned of.
        """
        if not is_printed(shape):
            return ""
        return ".printability=%s.thin=%s" % (await declaration_key(ctx, shape), "fails" if ENFORCED else "warns")

    async def restore_artifact_async(self, ctx, shape, artifact: dict) -> bool:
        return await highlight.restore_async(ctx, artifact)

    async def test(self, tests_to_run: list[Qualification], ctx, shape, test_ctx: dict = None) -> bool:
        if test_ctx is None:
            test_ctx = {}
        reason = self.inapplicable(shape)
        if reason is not None:
            return self.not_applicable(shape, reason)
        try:
            params = parameters(shape)
        except ParameterError as e:
            return self.failed(shape, "%s", e)
        problem = await subject_problem(ctx, shape)
        if problem is not None:
            return self.not_applicable(shape, problem)

        try:
            answer = await shape.printability_async(ctx, params)
        except pc_cam.CamConfigError as e:
            return self.failed(shape, "%s", e)
        except pc_runtime.SandboxUnavailable as e:
            # Nothing was asked, so there is nothing to say about the part, and
            # provisioning a sandbox changes no cache key.
            test_ctx[self.NOT_CACHEABLE] = True
            self.info(
                shape,
                "not checked: %s",
                pc_cam.dysfunction_report(
                    "%s:%s" % (shape.project_name, shape.name),
                    Part.PRINTABILITY_IMPLEMENTATION,
                    e,
                    remedy=pc_cam.NO_RUNTIME_REMEDY,
                ),
            )
            return self.TEST_PASSED
        except Exception as e:  # pylint: disable=broad-except
            # Asked, and no answer: about this run as much as about the part, so
            # not remembered (the same reasoning as 'cam').
            test_ctx[self.NOT_CACHEABLE] = True
            return self.failed(shape, "%s", e)

        found = answer.get("printability") or {}
        # Each says what it found and whether it said anything; only thin walls fail.
        passes, thin = self._thin_walls(shape, found, answer.get("declared"))
        hangs = self._overhangs(shape, found, params)
        spans = self._bridges(shape, found, params)
        for kind, check, title, desc, labels in self._drawings(shape, found, params):
            await self._draw(ctx, shape, found, kind, check, title, desc, labels)
        if not passes:
            return self.TEST_FAILED
        if thin or hangs or spans:
            return self.TEST_PASSED
        return self.passed(shape, "%s", self._clean(found, params))

    def _thin_walls(self, shape, found: dict, declared) -> tuple:
        """Say every wall too thin to print: (whether the part passes, whether anything was said)."""
        walls = found.get("thin_walls") or []
        if not walls:
            return True, False
        axis = found.get("height_axis") or "z"
        line = float(found.get("line_width") or 0.0)
        least = float(found.get("min_wall") or line)
        printer = "this printer lays" if declared else "a printer lays with the default printer settings"
        say = self.failed if ENFORCED else self.warned
        suffix = "" if ENFORCED else " (a warning for now; a later release fails the part for it)"

        def sentence(thickness: float, at, count: int = 1) -> str:
            if abs(least - line) < 1e-9:
                limit = "thinner than the %.2f mm line %s" % (line, printer)
            else:
                limit = "thinner than the %.2f mm this part allows ('minWall')" % least
            if at is None:
                # All of it: said, with nothing drawn (see 'highlight.covers_all').
                tail = ": none of it is printed" if thickness < line else ""
                return "all of it is a wall %.2f mm thick, %s%s%s" % (thickness, limit, tail, suffix)
            tail = ": nothing is printed there" if thickness < line else ""
            walls = "a wall" if count == 1 else "%d walls" % count
            return "%s %.2f mm thick, %s, %s%s%s" % (walls, thickness, limit, at, tail, suffix)

        if _covers_all(found, "thin_area"):
            say(shape, "%s", sentence(min(float(wall.get("thickness") or 0.0) for wall in walls), None))
            return not ENFORCED, True
        alike = _alike(
            walls, lambda wall: ("%.2f" % float(wall.get("thickness") or 0.0), where(axis, wall.get("z") or [0.0]))
        )
        for (_, at), group in alike[: highlight.MAX_FEATURES]:
            say(shape, "%s", sentence(float(group[0].get("thickness") or 0.0), at, len(group)))
        rest = sum(len(group) for _, group in alike[highlight.MAX_FEATURES :])
        if rest:
            say(shape, "and %d more walls thinner than %.2f mm%s", rest, least, suffix)
        return not ENFORCED, True

    def _overhangs(self, shape, found: dict, params: dict) -> bool:
        """Warn of what hangs over air past what the part allows; whether there was any."""
        overhangs = found.get("overhangs") or []
        total = float(found.get("overhang_area") or 0.0)
        if not overhangs or total <= params["maxOverhangArea"]:
            return False
        axis = found.get("height_axis") or "z"
        largest = overhangs[0]
        if len(overhangs) == 1:
            places = where(axis, largest.get("z") or [0.0])
        else:
            places = "%d places, the largest %s mm² %s" % (
                len(overhangs),
                area(float(largest.get("area") or 0.0)),
                where(axis, largest.get("z") or [0.0]),
            )
        allowed = ""
        if params["maxOverhangArea"] > 0:
            allowed = ", more than the %s mm² this part allows" % number(params["maxOverhangArea"])
        self.warned(
            shape,
            "%s mm² hangs more than %s° past vertical with a free edge%s (%s): it needs support, which PartCAD's "
            "route does not lay - print it along another axis ('fff: along:') or let a slicer support it",
            area(total),
            number(float(found.get("max_angle") or params["maxOverhangAngle"])),
            allowed,
            places,
        )
        return True

    def _bridges(self, shape, found: dict, params: dict) -> bool:
        """Warn of every bridge longer than the part allows; whether there was any."""
        longest = params["maxBridge"]
        bridges = [bridge for bridge in found.get("bridges") or [] if float(bridge.get("span") or 0.0) > longest]
        if not bridges:
            return False
        axis = found.get("height_axis") or "z"
        alike = _alike(
            bridges,
            lambda bridge: ("%.1f" % float(bridge.get("span") or 0.0), where(axis, (bridge.get("z") or [0.0])[0])),
        )
        for (span, at), group in alike[: highlight.MAX_FEATURES]:
            self.warned(
                shape,
                "%s %s mm %s, longer than the %s mm this part allows",
                "a bridge spans" if len(group) == 1 else "%d bridges span" % len(group),
                span,
                at,
                number(longest),
            )
        rest = sum(len(group) for _, group in alike[highlight.MAX_FEATURES :])
        if rest:
            self.warned(shape, "and %d more bridges longer than %s mm", rest, number(longest))
        return True

    def _drawings(self, shape, found: dict, params: dict):
        """Each kind that was a finding, as what '_draw' needs: never one that is all of the part."""
        axis = found.get("height_axis") or "z"
        walls = found.get("thin_walls") or []
        if walls and not _covers_all(found, "thin_area"):
            yield (
                "thin_walls",
                "thin-walls",
                "%d wall%s too thin to print" % (len(walls), "" if len(walls) == 1 else "s"),
                "'%s', with the walls thinner than %.2f mm drawn in the colour of a finding"
                % (shape.name, float(found.get("min_wall") or 0.0)),
                [
                    (wall, "%s %.1f mm: a %.2f mm wall" % (axis, (wall.get("z") or [0.0])[0], wall.get("thickness")))
                    for wall in walls
                ],
            )
        overhangs = found.get("overhangs") or []
        overhang_area = float(found.get("overhang_area") or 0.0)
        if overhangs and overhang_area > params["maxOverhangArea"] and not _covers_all(found, "overhang_area"):
            yield (
                "overhangs",
                "overhangs",
                "%s mm² of overhang" % area(overhang_area),
                "'%s', with what hangs past %s° drawn in the colour of a finding"
                % (shape.name, number(float(found.get("max_angle") or 0.0))),
                [
                    (item, "%s %.1f mm: %s mm² overhang" % (axis, (item.get("z") or [0.0])[0], area(item["area"])))
                    for item in overhangs
                ],
            )
        bridges = [item for item in found.get("bridges") or [] if float(item.get("span") or 0.0) > params["maxBridge"]]
        if bridges:
            yield (
                "bridges",
                "long-bridges",
                "%d bridge%s longer than %s mm"
                % (len(bridges), "" if len(bridges) == 1 else "s", number(params["maxBridge"])),
                "'%s', with the bridges longer than %s mm drawn in the colour of a finding"
                % (shape.name, number(params["maxBridge"])),
                [
                    (item, "%s %.1f mm: a %.1f mm bridge" % (axis, (item.get("z") or [0.0])[0], item["span"]))
                    for item in bridges
                ],
            )

    async def _draw(self, ctx, shape, found: dict, kind: str, check: str, title: str, desc: str, labels) -> None:
        payload = (found.get("highlights") or {}).get(kind)
        if not isinstance(payload, dict) or not payload.get(shape_envelope.KEY_BREP):
            return
        artifact = await highlight.make_async(
            ctx,
            shape,
            "%s/%s" % (self.name, check),
            title,
            desc,
            [
                {
                    "name": check,
                    "kind": "volume",
                    "brep": shape_envelope.brep_plain(payload.get(shape_envelope.KEY_BREP)),
                    "desc": "The %s of '%s'" % (check.replace("-", " "), shape.name),
                }
            ],
            features=[{"at": item.get("point"), "label": label} for item, label in labels],
        )
        if artifact is not None:
            self.artifact(shape, artifact)

    @staticmethod
    def _clean(found: dict, params: dict) -> str:
        """What a part that passes was held to, in one sentence."""
        said = []
        overhang = float(found.get("overhang_area") or 0.0)
        angle = number(float(found.get("max_angle") or params["maxOverhangAngle"]))
        if overhang > 0:
            said.append(
                "%s mm² hangs past %s°, within the %s mm² it allows"
                % (area(overhang), angle, number(params["maxOverhangArea"]))
            )
        else:
            said.append("nothing hangs past %s°" % angle)
        bridges = found.get("bridges") or []
        if bridges:
            said.append("its longest bridge spans %.1f mm" % max(float(item.get("span") or 0.0) for item in bridges))
        else:
            said.append("nothing bridges")
        said.append("no wall is thinner than %.2f mm" % float(found.get("min_wall") or 0.0))
        return "%s, %s and %s" % tuple(said)
