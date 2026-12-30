#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import hashlib
import json
import typing

from ... import cmf as pc_cmf
from ... import logging as pc_logging
from ... import object_hash, requirements
from ..qualification import (
    FAILED,
    NOT_APPLICABLE,
    PASSED,
    SKIPPED,
    WARNED,
    BasicQualification,
    NoTestHash,
    Qualification,
)

if typing.TYPE_CHECKING:
    from ...context import Context
    from ...project import Project
    from ...shape import Shape

# The check's name; a package's own 'requirements:' are recorded under it too.
NAME = "requirements"


def verdict_of(report) -> str:
    """What the 'requirements' check comes to on what 'report' ('requirements.Report', verified) checked.

    Read as a run reads the check: nothing to check is "not applicable", any
    requirement not met fails it, and one with no verdict leaves it skipped. Which is how the IDE's Requirements tab, which
    asks for the report rather than the check, is recorded as the check would be.
    """
    if report.failed:
        return FAILED
    if report.unknown:
        return SKIPPED
    if report.warnings:
        return WARNED
    return PASSED if report.checks else NOT_APPLICABLE


def failure(check) -> str:
    """One requirement not met, as the check says it."""
    return "%s: %s: %s: %s" % (check.section, check.name, check.requirement, check.detail)


async def package_report_async(ctx: "Context", project: "Project") -> typing.Optional["requirements.Report"]:
    """A package's own 'requirements:', checked and each one not met said: None when it declares none.

    What a run over a whole package holds it to beside its objects: the
    yes-or-no requirements it says of every part it declares, as the IDE's
    Requirements tab of the package checks them.
    """
    report = await requirements.check_package_async(ctx, project)
    if report.declaration is None:
        return None
    for check in report.failed:
        pc_logging.error("Qualification failed: %s: %s: %s" % (project.name, NAME, failure(check)))
    return report


def _told(name: str, value: typing.Optional[str]) -> str:
    """'value', the hash of the object 'name'; raises NoTestHash for one that has none."""
    if value is None:
        raise NoTestHash("'%s' has no hash" % name)
    return value


class RequirementsTest(BasicQualification):
    """Check that the model is what the object's 'requirements:' say it has to be.

    The parameters it has to declare and use, the ports, the interfaces, the
    physical properties (its overall dimensions among them), how closely its
    volume and mass match another object's, what buying one costs, and the
    yes-or-no 'has_color', 'has_material', 'has_finish' and 'has_weight' - the
    part of the requirements PartCAD can measure, each worked out over the
    object's parameters where it is a constraint ('%...%') (see
    'partcad.requirements', which is the whole of what each requirement means). A requirement on something PartCAD
    cannot find out fails rather than passes: "not known" is not "met".

    A feature that states the conditions it has to hold under, or what to expect
    then, is held to the scenarios that name it, as each one's own check finds
    it: that check's kept verdict where there is one, and otherwise a run, which
    the checks of the object share, so that '-f requirements' alone gives every
    requirement a verdict and no scenario is run twice for it. Where that check
    skips a scenario - nothing here can run it - and nothing else ensures the
    feature, this one is skipped for it, and never passed. A feature that is a sentence is prose and
    is not checked here, beyond a scenario or a plugin's check naming a feature
    the requirements do not declare, which is a mistake in the declaration like
    any other.

    Never cached. What it reads is mostly not the geometry the cache key is
    made of - the requirements themselves, the ports and the interfaces, which
    can live in other packages, the material a mass is worked out from, and
    what the suppliers quote today - and asking again is a read of the
    declarations plus what the geometry's own cache entry already measured
    (and, for a 'price:', a supply quote).
    """

    def __init__(self) -> None:
        super().__init__(NAME)

    READS = ("count_per_sku", "properties", "requirements", "sku", "vendor")
    # The scenarios that ensure a feature are run on it as it is made (see 'implementation').
    AS_MADE = ("part", "assembly", "scene")

    async def cache_key_suffix(self, ctx: "Context", shape: "Shape") -> str:
        """What the requirements are held to that is not the object: what it implements, matches and is made of.

        Each object by its hash, and by what decides what it weighs, which is in
        no object's hash: the masses and the materials it states, and those of
        everything an assembly holds. What a supplier quotes for a 'price:' is
        nowhere to be read but from the supplier, and is in no hash: a verdict on
        one is a verdict on the day it was reached. And an object that has no hash
        cannot be told from what it was, so neither can a verdict on it be.
        """
        if self.inapplicable(shape) is not None:
            return ""
        project = ctx.get_project(shape.project_name)
        used = await object_hash.dependencies_async(ctx, project, shape.kind, shape.name, shape)
        for name, value in used.items():
            _told(name, value)
        held_to: list = [used]
        held_to.append([await object_hash.described_matter_async(ctx, shape), pc_cmf.key_of(ctx, shape)])
        # None for an object that declares no requirements and is held to them
        # all the same, because a simulation of it names a feature: it matches
        # nothing.
        declaration = requirements.of_shape(shape)
        matches = declaration.match if declaration is not None else []
        for reference in sorted({requirement.reference for requirement in matches}):
            other, _why = await requirements.matched_object_async(ctx, shape, reference)
            held_to.append(
                [_told(reference, await other.get_hash_async()), await object_hash.described_matter_async(ctx, other)]
                if other is not None
                else reference
            )
        if declaration is not None and declaration.ensured:
            held_to.append(await self._scenarios_async(ctx, shape, declaration))
        return hashlib.sha256(json.dumps(held_to, sort_keys=True, default=str).encode()).hexdigest()[:16]

    async def _scenarios_async(self, ctx: "Context", shape: "Shape", declaration) -> list:
        """What the features held to a scenario turn on: what each states, and what each kind's own check is hashed by."""
        from .. import registry

        values = requirements.expression_values(shape)
        said = [[each.name, each.stated(), each.expect] for each in declaration.ensured]
        kinds = sorted(
            {
                scenario.analysis
                for each in declaration.ensured
                for scenario in requirements.scenarios_naming(shape, each.name)[0]
            }
        )
        return [said, values, [[kind, await registry.check_of(kind).cache_key_suffix(ctx, shape)] for kind in kinds]]

    def cache_key_context(self, test_ctx: dict) -> str:
        """'--impl-param', which is handed to the scenarios this check asks for as it is to their own checks."""
        return self.impl_params_key(test_ctx)

    def inapplicable(self, shape: "Shape"):
        """Why this check does not apply to 'shape', or None when it does."""
        if not requirements.anything_to_check(shape):
            return (
                "it requires no parameter, port, interface, physical property, match with another object, price or "
                "'has_' fact ('requirements:'), no feature of it states conditions, and nothing names a feature it "
                "does not declare"
            )
        return None

    async def test(
        self, tests_to_run: list[Qualification], ctx: "Context", shape: "Shape", test_ctx: dict = {}
    ) -> bool:
        test_ctx[self.NOT_CACHEABLE] = True

        # Tested for what another object is made of, it is not simulated or
        # analysed: that is asked where it is tested itself (see 'SimTest.test').
        from ..sim import FORCE_MANUFACTURING

        report = await requirements.check_async(
            ctx, shape, scenarios=not test_ctx.get(FORCE_MANUFACTURING), test_ctx=test_ctx
        )
        if not report.checks and not report.warnings:
            return self.not_applicable(shape, self.inapplicable(shape))

        for warning in report.warnings:
            self.warned(shape, "%s", warning)
        if report.ensured:
            # For whoever records the verdict ('partcad.qual.receipt').
            self._note(shape, "features", dict(report.ensured))
        for check in report.checks:
            if check.passed is False:
                self.failed(shape, failure(check))
            elif check in report.unknown:
                self.skipped(shape, failure(check))
            else:
                self.debug(shape, "%s: %s: %s: %s" % (check.section, check.name, check.requirement, check.detail))

        if report.failed:
            return self.TEST_FAILED
        if report.unknown:
            return self.TEST_PASSED
        return self.passed(shape, "%d requirements met" % len(report.checks))
