#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The `print-time` check `pc qual test` runs: how long a printed part, or an assembly's printed parts, take to print.

The time is read off the route PartCAD writes for the part (see
'partcad.print_time'): a planner of the kind a printer's firmware runs, over the
moves of that program, at the speeds and accelerations the part's printer
states -- its `fff:` `feed`, `travel`, `acceleration` and `jerk`, and the
`lineWidth` and `layerHeight` the route is drawn with. PartCAD assumes none of
them (see 'partcad.print_limits'): a printer that does not state them is not
timed, and the check fails naming what to state.

Whose program it times is the part's router's: the program `pc design cam` would send
the printer. PartCAD's own route ('//builtin/cam:gcode', unless the part or its
package names another) is asked once for both checks of a part, and its time is
that program's -- no supports, no heating -- which the message says. A part
routed by a slicer package is routed by it, and the time is of the slicer's
program, supports and all, read by the same estimator; the message names the
router.

It applies to what is to be made: a part or an assembly that says
`manufacturable: false`, or that is bought, is not printed by anybody this
package speaks for. It is said on every printed part that is (`info()`), and
fails besides only where the part says how long it may take
(`qual: basic: print-time: maxMinutes:`). On an assembly it is the sum over the
printed parts it holds, each counted as often as it is placed, walking the tree
the bill of materials walks but not into a sub-assembly that is bought whole
(`is_declared_purchasable()`), nor counting a part that is bought: nobody prints
either. A part that says it is not manufacturable is printed all the same when
an assembly that is made holds it.

For a part PartCAD routes itself, the figure comes from the same cached question
'printability' asks ('Shape.printability_async'), with that check's limits where
they are all stated, so that the two checks of one part are answered by one
route run; a part a slicer routes is routed by it ('route_async'), cached as
every route is.
"""

import hashlib
import json
import typing
from typing import Optional

from ... import cam as pc_cam
from ... import print_limits
from ... import print_time as pc_print_time
from ... import records
from ... import runtime as pc_runtime
from ... import shape as pc_shape
from ...assembly import Assembly
from ...part import Part
from ..qualification import BasicQualification, Qualification
from ..topology import printability as pc_printability

if typing.TYPE_CHECKING:
    from ...context import Context
    from ...shape import Shape

NAME = "print-time"


def _max_minutes(params: dict):
    value = params.get("maxMinutes")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise pc_printability.ParameterError(
            "'qual: basic: %s: maxMinutes:' is a number of minutes above 0, not %r" % (NAME, value)
        )
    return float(value)


def _model(stats: dict, router: Optional[str] = None) -> str:
    """What the time is the time of, as the message says it: whose program, and the printer's figures it was timed at."""
    model = stats.get("print_time_model") or {}
    said = []
    if model.get("feed"):
        said.append("printing at %s mm/s" % pc_printability.number(model["feed"]))
    if model.get("rapid"):
        said.append("travelling at %s mm/s" % pc_printability.number(model["rapid"]))
    if model.get("accelExtruding"):
        said.append("%s mm/s²" % pc_printability.number(model["accelExtruding"]))
    jerk = [value for value in model.get("jerk") or [] if value is not None]
    if jerk:
        said.append("jerk %s mm/s" % pc_printability.number(jerk[0]))
    if router is None or router == Part.PRINTABILITY_IMPLEMENTATION:
        said += ["no supports", "no heating"]
        return "on PartCAD's own route, as its printer states it (%s)" % ", ".join(said)
    said.append("no heating")
    return "on its router's program ('%s'), as its printer states it (%s)" % (router, ", ".join(said))


def router_key(ctx: "Context", part: "Shape") -> str:
    """Who writes 'part''s program and how, for a verdict on its time: what moves it when nothing else does.

    PartCAD's own route is keyed by the declaration ('printability.declaration_key').
    Another router's program moves with its code, the options it is run with
    and the files of the package it reads ('packageFiles', by content), none of
    which is in the part's hash.
    """
    try:
        name, implementation = part.print_router(ctx)
    except Exception as e:  # pylint: disable=broad-except
        return "unresolved:%s" % e
    if name == Part.PRINTABILITY_IMPLEMENTATION:
        return name
    try:
        code = implementation.source_cache_key()
    except Exception as e:  # pylint: disable=broad-except
        code = "unkeyed:%s" % e
    # By content, as the route's own answer is keyed ('Shape._artifact_hash').
    files = pc_shape.package_files_read(implementation, implementation.config, pc_shape.package_dir_of(ctx, part))
    return json.dumps(
        {"router": name, "code": code, "options": implementation.config, "files": files}, sort_keys=True, default=str
    )


async def _walk(assembly, counts: dict, parts: dict) -> None:
    """Every printed part 'assembly' holds, by name, with how often it is placed; not into what is bought."""
    async with assembly.lock:
        async with assembly.get_async_lock():
            await assembly.do_instantiate()
    for child in assembly.children:
        item = child.item
        if isinstance(item, Assembly):
            if not item.is_declared_purchasable():
                await _walk(item, counts, parts)
        elif pc_printability.is_printed(item) and not print_limits.is_bought(item):
            name = "%s:%s" % (item.project_name, item.name)
            counts[name] = counts.get(name, 0) + 1
            parts.setdefault(name, item)


def _request(ctx: "Context", part: Part):
    """What 'printability' would ask of 'part', so that both checks share one route run; None for the route alone."""
    try:
        return pc_printability.request(pc_printability.inputs(ctx, part))
    except pc_printability.ParameterError:
        return None


class PrintTimeTest(BasicQualification):
    # An assembly is timed by the parts it holds, each on the printer it is printed on.
    AS_MADE = ("part", "assembly")
    # What 'printability' runs to decide whether there is a print to time.
    WRAPPERS = ("solidity.py",)

    # The time is the answer, said on a pass: kept with it, and said again
    # when it is read back.
    KEEP_INFO = True

    def __init__(self) -> None:
        """`pc qual test -f print` selects it with 'printability'."""
        super().__init__(NAME)

    def inapplicable(self, shape: "Shape"):
        if isinstance(shape, Assembly):
            # Whether it holds a printed part is a walk of it, which is 'test''s.
            return print_limits.not_made(shape)
        if not isinstance(shape, Part):
            return "only a part, or an assembly of them, is printed"
        if not pc_printability.is_printed(shape):
            return "it is not made by the 'additive' method ('manufacturing: method')"
        return print_limits.not_made(shape)

    async def cache_key_suffix(self, ctx: "Context", shape: "Shape") -> str:
        """'maxMinutes', and the print of every part it times (see 'printability.declaration_key').

        An assembly's own hash covers what it is built of, which parts and how
        often, and not what each of them is printed with beyond what it declares:
        so each of its printed parts contributes its own key.
        """
        params = repr(self.params(shape).get("maxMinutes")) + ".bought=%d" % int(print_limits.is_bought(shape))
        if isinstance(shape, Part):
            if not pc_printability.is_printed(shape):
                return ""
            declared = await pc_printability.declaration_key(ctx, shape)
            return (
                ".print-time="
                + hashlib.sha256((params + "\n" + declared + "\n" + router_key(ctx, shape)).encode()).hexdigest()[:16]
            )
        if not isinstance(shape, Assembly):
            return ""
        counts, parts = {}, {}
        try:
            await _walk(shape, counts, parts)
        except Exception as e:  # pylint: disable=broad-except
            return ".print-time=unwalked:%s" % hashlib.sha256(str(e).encode()).hexdigest()[:16]
        keys = [params] + [
            "%s*%d:%s:%s"
            % (
                name,
                counts[name],
                await pc_printability.declaration_key(ctx, parts[name]),
                router_key(ctx, parts[name]),
            )
            for name in sorted(parts)
        ]
        return ".print-time=" + hashlib.sha256("\n".join(keys).encode()).hexdigest()[:16]

    async def test(
        self, tests_to_run: list[Qualification], ctx: "Context", shape: "Shape", test_ctx: Optional[dict] = None
    ) -> bool:
        if test_ctx is None:
            test_ctx = {}
        if not isinstance(shape, Assembly) and (not isinstance(shape, Part) or not pc_printability.is_printed(shape)):
            return self.not_applicable(shape, self.inapplicable(shape))
        reason = print_limits.not_made(shape, test_ctx)
        if reason is not None:
            return self.not_applicable(shape, reason)
        try:
            limit = _max_minutes(self.params(shape))
        except pc_printability.ParameterError as e:
            return self.failed(shape, "%s", e)
        if isinstance(shape, Assembly):
            return await self._assembly(ctx, shape, limit, test_ctx)

        problem = await pc_printability.subject_problem(ctx, shape, test_ctx)
        if problem is not None:
            return self.not_applicable(shape, problem)
        missing = print_limits.print_time_inputs(shape).missing
        if missing:
            for sentence in missing:
                self.failed(shape, "not timed: %s", sentence)
            return self.TEST_FAILED
        timed = await self._time(ctx, shape, shape, test_ctx)
        if not isinstance(timed, tuple):
            return timed
        seconds, stats = timed
        self.info(shape, "prints in about %s %s", pc_print_time.describe(seconds), _model(stats, stats.get("router")))
        if limit is not None and seconds > limit * 60.0:
            return self.failed(
                shape,
                "prints in about %s, longer than the %s min it allows",
                pc_print_time.describe(seconds),
                pc_printability.number(limit),
            )
        return self.TEST_PASSED

    async def _time(self, ctx: "Context", shape: "Shape", part: Part, test_ctx):
        """(seconds, stats) for 'part', or the verdict on 'shape' that it could not be timed.

        'stats["router"]' says whose program it is.
        """
        name = part.name if part.project_name == shape.project_name else "%s:%s" % (part.project_name, part.name)
        whose = "" if part is shape else "'%s': " % name
        try:
            router, _ = part.print_router(ctx)
        except Exception as e:  # pylint: disable=broad-except
            return self.failed(shape, "%sits router cannot be resolved: %s", whose, e)
        try:
            if router == Part.PRINTABILITY_IMPLEMENTATION:
                answer = await part.printability_async(ctx, _request(ctx, part))
            else:
                answer = await self._routed(ctx, part)
        except pc_cam.CamConfigError as e:
            return self.failed(shape, "%s%s", whose, e)
        except pc_runtime.SandboxUnavailable as e:
            test_ctx[self.NOT_CACHEABLE] = True
            self.info(
                shape,
                "not timed: %s",
                pc_cam.dysfunction_report(
                    "%s:%s" % (part.project_name, part.name),
                    router,
                    e,
                    remedy=pc_cam.NO_RUNTIME_REMEDY,
                ),
            )
            return self.TEST_PASSED
        except Exception as e:  # pylint: disable=broad-except
            test_ctx[self.NOT_CACHEABLE] = True
            return self.failed(shape, "%s%s", whose, e)
        stats = dict(answer.get("stats") or {})
        stats["router"] = router
        seconds = stats.get("print_time")
        if seconds is None:
            test_ctx[self.NOT_CACHEABLE] = True
            return self.failed(shape, "%sits route could not be timed", whose)
        return float(seconds), stats

    @staticmethod
    async def _routed(ctx: "Context", part: Part) -> dict:
        """The part's program as its router writes it, into a scratch directory thrown away after: its route's answer.

        Timed as every printer's route is ('Shape._time_print_async'), and
        cached as every route is, under its request.
        """
        from ...part_config_manufacturing import MACHINE_FFF

        scratch = records.make_staging("partcad-print-time-")
        try:
            return await part.route_async(
                ctx, output_dir=scratch, machine=MACHINE_FFF, own_directory=True, purpose="print time"
            )
        finally:
            records.remove_staging(scratch)

    async def _assembly(self, ctx: "Context", shape: "Shape", limit, test_ctx) -> bool:
        counts, parts = {}, {}
        await _walk(shape, counts, parts)
        if not parts:
            return self.not_applicable(
                shape, "none of the parts it makes is printed ('manufacturing: method: additive')"
            )

        # Every part that cannot be timed, said at once: an assembly of a dozen
        # printed parts is not fixed one sentence per run.
        untimed = False
        for name in sorted(parts):
            part = parts[name]
            label = part.name if part.project_name == shape.project_name else name
            problem = await pc_printability.subject_problem(ctx, part, test_ctx)
            if problem is not None:
                self.failed(shape, "'%s' cannot be timed: %s", label, problem)
                untimed = True
                continue
            for sentence in print_limits.print_time_inputs(part).missing:
                self.failed(shape, "'%s' cannot be timed: %s", label, sentence)
                untimed = True
        if untimed:
            return self.TEST_FAILED

        # Every part that can be timed is, before any verdict: one part whose
        # sandbox is not there must not hide another that alone takes longer
        # than the assembly allows.
        times = {}
        failed = unknown = False
        for name in sorted(parts):
            timed = await self._time(ctx, shape, parts[name], test_ctx)
            if isinstance(timed, tuple):
                times[name] = timed[0]
            elif timed is self.TEST_FAILED:
                failed = True
            else:
                # Not timed for want of a sandbox: said, and not remembered.
                unknown = True
        total = sum(times[name] * counts[name] for name in times)
        if (failed or unknown) and limit is not None and total > limit * 60.0:
            return self.failed(
                shape,
                "its printed parts take at least about %s to print, longer than the %s min it allows",
                pc_print_time.describe(total),
                pc_printability.number(limit),
            )
        if failed:
            return self.TEST_FAILED
        if unknown:
            return self.TEST_PASSED

        placed = sum(counts.values())
        longest = max(sorted(times), key=lambda name: times[name])
        label = parts[longest].name if parts[longest].project_name == shape.project_name else longest
        if placed == 1:
            self.info(
                shape,
                "its one printed part, '%s', takes about %s to print",
                label,
                pc_print_time.describe(total),
            )
        else:
            self.info(
                shape,
                "its %d printed parts take about %s to print; the longest is '%s', %s",
                placed,
                pc_print_time.describe(total),
                label,
                pc_print_time.describe(times[longest]),
            )
        if limit is not None and total > limit * 60.0:
            return self.failed(
                shape,
                "its printed parts take about %s to print, longer than the %s min it allows",
                pc_print_time.describe(total),
                pc_printability.number(limit),
            )
        return self.TEST_PASSED
