#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

from ...assembly import Assembly
from ...scene import Scene
from ..qualification import Qualification, TopologyQualification
from . import insertion_plan, interference_artifact
from .interference import DEFAULT_MIN_VOLUME

# Whether a manufacturable assembly that cannot be put together fails, or is
# told so and passes. A new check that fails what used to pass is a breaking
# change for the packages that did, so it is told until the index's packages are
# clean of it -- see 'Branches, releases and breaking changes' in
# docs/source/contributing.rst -- and then made to fail.
ENFORCED = False

# The folder under PartCAD's state directory what is left behind is written to,
# the level of the name it is registered under, and what the pieces of it are called.
FOLDER = "insertion"
SHARED = "shared"
TOOL = "tool"

# Within this of an axis, a direction is written as the axis.
AXIS_TOLERANCE = 1e-6

# Seconds the sandbox may spend on one assembly's steps when the assembly
# declares no 'timeout:' of its own. A sweep is a boolean per face per obstacle,
# and against imported parts of a thousand faces one boolean can take half a
# minute: one robot arm of the index took longer than a client waits. What it
# does not get to is said and not remembered, never called clear.
DEFAULT_BUDGET = 120.0
# How many of the steps it did not get to are named.
UNFINISHED_SHOWN = 5


def direction_text(direction) -> str:
    """'+X', '-Z' for a direction along an axis; the rounded vector for any other."""
    values = [float(c) for c in direction]
    for index, name in enumerate("XYZ"):
        others = [abs(values[k]) for k in range(3) if k != index]
        if max(others) < AXIS_TOLERANCE and abs(abs(values[index]) - 1.0) < AXIS_TOLERANCE:
            return ("+" if values[index] > 0 else "-") + name
    return "(%s)" % ", ".join(_number(value) for value in values)


def _number(value) -> str:
    rounded = round(float(value), 3)
    return "%g" % (0.0 if rounded == 0.0 else rounded)


def _mm(value) -> str:
    rounded = round(float(value), 1)
    return "%g" % (0.0 if rounded == 0.0 else rounded)


def _runs_into(item, finding) -> str:
    """'it runs into 'b'', or which piece of it does when the item is more than one part."""
    a, b = finding.get("a"), finding.get("b")
    if a and a != item:
        return "its '%s' runs into '%s'" % (a, b)
    return "it runs into '%s'" % b


class InsertionTest(TopologyQualification):
    """Fail an assembly whose parts cannot be put in, fastened and moved.

    'interference' asks whether the parts overlap where they end up. This asks
    whether each could get there: whether an item can travel into place along
    the direction its connection gives it, from outside everything placed before
    it, without passing through any of it; whether the tool that drives a
    fastener has a straight, open way to it at the moment it is driven; and
    whether what slides on a joint can travel its whole range. A port declared
    the wrong way round, a board fitted after the walls are up, a screw driven
    after the lid is on, a button that bottoms out before the end of its stroke
    -- each builds, renders and passes 'interference', and none could be made.

    All three are one question: what a solid sweeps as it moves along a straight
    line, and whether that shares space with anything. The steps are worked out
    from the declarations ('insertion_plan'): the order of a 'links:' list is the
    order it is built in, 'how.stage' says which links go in together, and each
    connection's push direction says which way. The geometry is the sandbox's
    ('wrappers/wrapper_insertion.py').

    What a joint says passes through is excused as 'interference' excuses it --
    'selfScrew', 'snapIn', 'interferes:' -- and a modelled thread is excused
    against what it screws into, on the way in: what it connects to, and what it
    meets only within the room it takes up at its seat, a tapped hole behind a
    clearance hole that no declaration names. A pair that overlaps where it is
    assembled is 'interference''s to report and is not reported again.

        assemblies:
          enclosure:
            qual:
              topology:
                insertion:
                  tools: false      # no tool check: fastened by hand
    """

    WRAPPERS = ("insertion.py",)

    def __init__(self) -> None:
        super().__init__("insertion")

    async def cache_key_suffix(self, ctx, shape) -> str:
        config = self.params(shape)
        return ",manufacturable=%s,minVolume=%s,tools=%s,travel=%s,enforced=%s" % (
            bool(getattr(shape, "is_manufacturable", True)),
            config.get("minVolume", DEFAULT_MIN_VOLUME),
            bool(config.get("tools", True)),
            bool(config.get("travel", True)),
            ENFORCED,
        )

    def inapplicable(self, shape):
        # A scene is a world, not a built object: nothing in it is put together.
        if not isinstance(shape, Assembly) or isinstance(shape, Scene):
            return "only an assembly is put together"
        return None

    async def restore_artifact_async(self, ctx, shape, artifact: dict) -> bool:
        return await interference_artifact.restore_async(ctx, artifact)

    async def test(self, tests_to_run: list[Qualification], ctx, shape, test_ctx: dict = {}) -> bool:
        reason = self.inapplicable(shape)
        if reason is not None:
            return self.not_applicable(shape, reason)

        config = self.params(shape)
        # An assembly that says it is not manufacturable is a record of
        # something rather than something being built: told, not failed (see
        # 'Qualification.warned'). So is every assembly until the check is
        # enforced (see 'ENFORCED').
        say = self.failed if getattr(shape, "is_manufacturable", True) and ENFORCED else self.warned

        steps, notes, excused, plan = await insertion_plan.plan_steps(ctx, shape, config)

        verdict = self.TEST_PASSED
        for problem in plan.problems:
            verdict = say(shape, problem) and verdict
        for note in notes:
            self.info(shape, note)

        # Every declared sub-assembly answers for how its own inside is put
        # together, with its own verdict, once however often it is placed. One
        # bought whole is not entered: how its vendor put it together is not
        # this assembly's to judge.
        for path, subassembly in insertion_plan.subassemblies_to_take(plan):
            if not await self.test_cached(tests_to_run, ctx, subassembly, test_ctx):
                verdict = say(shape, "'%s' does not pass on its own" % path) and verdict

        if not steps:
            return self.passed(shape) if verdict else verdict

        budget = self.budget(shape)
        try:
            result = await shape.get_insertion_async(
                ctx,
                steps,
                excused=excused,
                min_volume=float(config.get("minVolume", DEFAULT_MIN_VOLUME)),
                keep_common=True,
                budget=budget,
            )
        except Exception as e:
            # Not a pass: a check that broke has not looked (see the same
            # place in 'interference') -- said as loudly as a finding is.
            test_ctx[self.NOT_CACHEABLE] = True
            return say(shape, "the insertion check could not be run: %s" % e) and verdict

        if result is None:
            test_ctx[self.NOT_CACHEABLE] = True
            self.debug(shape, "The assembly produced no geometry to check")
            return verdict

        # Said out loud rather than left to be inferred from a pass, and not
        # remembered: a verdict reached while some of it could not be looked at
        # is not a verdict about the assembly.
        indeterminate = result.get("indeterminate") or []
        unchecked = result.get("unchecked") or []
        unfinished = [index for index in result.get("unfinished") or [] if 0 <= index < len(steps)]
        if indeterminate or unchecked or unfinished:
            test_ctx[self.NOT_CACHEABLE] = True
        if unfinished:
            self.info(shape, self.unfinished_message(budget, [steps[index] for index in unfinished], len(steps)))
        if unchecked:
            shown = ", ".join(unchecked[:5]) + ("..." if len(unchecked) > 5 else "")
            self.info(
                shape,
                "%d part(s) are not valid solids and were not checked: %s" % (len(unchecked), shown),
            )
        for entry in indeterminate:
            self.info(
                shape,
                "'%s' could not be checked: %s" % (entry.get("item"), entry.get("reason", "the sweep failed")),
            )

        blocked = result.get("blocked") or []
        if not blocked:
            return self.passed(shape) if verdict else verdict
        for finding in blocked:
            step = steps[finding["step"]] if 0 <= finding.get("step", -1) < len(steps) else {}
            said = say(shape, self.message(finding, step))
            verdict = verdict and said
            artifact = await self._artifact(ctx, shape, finding, step)
            if artifact is not None:
                self.artifact(shape, artifact)
        return verdict

    @staticmethod
    def budget(shape) -> float:
        """The seconds the sandbox may take over this assembly: as long as it declares building it may, or the default."""
        declared = getattr(shape, "timeout", None)
        return float(declared) if declared else DEFAULT_BUDGET

    @staticmethod
    def unfinished_message(budget: float, steps: list, total: int) -> str:
        """What is said of the steps the time ran out before."""
        names = []
        for step in steps[:UNFINISHED_SHOWN]:
            kind, item = step.get("kind"), step.get("item")
            if kind == "tool":
                names.append("the tool for '%s'" % item)
            elif kind == "travel":
                names.append("'%s' travelling" % item)
            else:
                names.append("'%s' going in" % item)
        shown = ", ".join(names) + (", ..." if len(steps) > UNFINISHED_SHOWN else "")
        return (
            "the check stopped after %g s with %d of its %d steps not checked: %s; "
            "an assembly that declares 'timeout:' is given that long" % (budget, len(steps), total, shown)
        )

    @staticmethod
    def message(finding: dict, step: dict) -> str:
        """What one blocked step is said as."""
        kind = finding.get("kind")
        item = finding.get("item") or step.get("item")
        if kind == "tool":
            return "the tool that drives '%s' (%s mm across, along %s) cannot reach it: '%s' is in the way" % (
                item,
                _mm(finding.get("diameter", 0.0)),
                direction_text(step.get("direction") or finding.get("direction")),
                finding.get("b"),
            )
        if kind == "travel":
            lower, upper = step.get("range") or (0.0, 0.0)
            return "'%s' cannot travel its full range of %s to %s mm: at %s mm %s" % (
                item,
                _mm(lower),
                _mm(upper),
                _mm(finding.get("at", 0.0)),
                _runs_into(item, finding),
            )
        return "'%s' cannot go in along %s, as its connection to '%s' says: %s %s mm before it is seated" % (
            item,
            direction_text(step.get("direction") or finding.get("direction")),
            step.get("target"),
            _runs_into(item, finding),
            _mm(finding.get("distance", 0.0)),
        )

    async def _artifact(self, ctx, shape, finding: dict, step: dict):
        """What is left behind for one blocked step: the two, where it first touches, and what the rest would share."""
        a, b = finding.get("a"), finding.get("b")
        kind = finding.get("kind")
        label = interference_artifact.label_of(a or "", b or "")
        extras, focus = [], label
        if kind == "tool":
            title = "The tool for '%s' and '%s'" % (finding.get("item"), b)
            desc = "Why the tool that drives '%s' cannot reach it: the tool, '%s' in its way, and what they share" % (
                finding.get("item"),
                b,
            )
            tool = finding.get("tool")
            if tool is not None:
                extras.append({"name": TOOL, "brep": tool.get("brep"), "desc": "The tool that drives it"})
                focus = TOOL
            name = interference_artifact.name_of(shape.name, "%s-%s" % (a, TOOL), b, FOLDER)
        elif kind == "travel":
            title = "'%s' and '%s', as it travels" % (a, b)
            desc = (
                "Where '%s' runs into '%s' as it travels: it there, the other, and what the rest of its travel "
                "would share with it" % (a, b)
            )
            name = interference_artifact.name_of(shape.name, "%s-travel" % a, b, FOLDER)
        else:
            title = "'%s' and '%s', on the way in" % (a, b)
            desc = (
                "Where '%s' first touches '%s' on its way in: it %s mm before its seat, the other, and what the rest "
                "of the way would share with it" % (a, b, _mm(finding.get("distance", 0.0)))
            )
            name = None
        return await interference_artifact.make_pair_async(
            ctx,
            shape,
            finding,
            folder=FOLDER,
            title=title,
            desc=desc,
            shared=SHARED,
            focus=focus,
            extras=extras,
            name=name,
        )
