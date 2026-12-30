#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The shared body of the CAE checks `pc qual test` runs: FEA, dynamic FEA, heat transfer, CFD and warpage.

A part passes when every scenario it declares for the analysis ran and was
what it had to be. What it has to be is the part's to say, when it says it: a
scenario that states a `validation:` -- `peak_von_mises <= 120 and
peak_displacement <= 0.5`, over the numbers the implementation measured -- passes
when that holds, and the implementation's own findings are reported beside it
without deciding anything. A scenario that states none passes when the
implementation had **no findings**, which leaves what counts as too much stress
or too much drag to the solver, expressed by whether it says anything at all.
Neither is a threshold PartCAD holds an opinion about: the limit is the part's
or the solver's, and PartCAD's part of the bargain is to run the implementation
the user configured, to evaluate what the part wrote, and to report both. The
rule is `partcad.cae.judge()`, which `pc cae` reads too.

Two things bound how expensive this is, and both are the same gate:

* Only an object the analysis is asked of, which `partcad_utils.cae_kinds` says:
  a **part** for a structural or a thermal one, a part or an assembly for a flow,
  since a fluid meets an assembly as one body. An assembly is a set of parts that each carry
  their own boundary conditions, and a load on the whole of one says nothing
  about which member bears it.
* Only a part that **declares the section**. A `pc qual test -r` over a package tree
  would otherwise start a solver for every bolt in it, and a bolt with no
  `fea:` has nothing for a solver to be told. Declaring `fea:` is how a user
  says "check this one", which is why the check needs no flag of its own.

Every scenario of the section is run and judged, whatever became of the one
before it, and each failure says which scenario it is -- the `sim` check's rule
for a part's simulations, and for its reason: somebody fixing one scenario wants
to hear about the other three now rather than one test run at a time.

Everything else - which implementation, what the boundary conditions mean, what
units they are in - is `partcad.cae` and `Shape.analyze_async()`, shared with
`pc cae fea` so that the test and the command cannot disagree about a part.

Named after what it checks, like `manufacturability.py` and `connect.py` beside
it, and emphatically *not* `cae_test.py`: that matches pytest's default `*_test.py`
pattern, so any collection that reaches `src/` imports this module as a test
file -- under a package name that does not resolve -- and the run dies during
collection rather than running anything.
"""

import hashlib
import json
import tempfile
import typing
from typing import Optional

from partcad_utils import cae_kinds
from partcad_utils import impl_params as pc_impl_params

from ... import cae as pc_cae
from ... import cae_around, cae_from, implementation_parameters, object_hash, output
from ... import runtime as pc_runtime
from ... import subject_facts
from ..qualification import Qualification, implementation_key
from .implementation import ImplementationTest

if typing.TYPE_CHECKING:
    from ...context import Context
    from ...shape import Shape


class CaeTest(ImplementationTest):
    """The `fea`, `dynamic`, `thermal` and `cfd` checks, and what the `warpage` one is built on.

    What an analysis that produced no answer costs -- a failure, or on a machine
    with no container runtime a skip -- is `ImplementationTest._verdict()`,
    shared with the `sim` check so that a missing solver and a missing simulator
    are answered by one rule.
    """

    def __init__(self, analysis: str) -> None:
        """One check per analysis, named after it: `pc qual test -f fea` selects it."""
        super().__init__(analysis)
        self.analysis = analysis

    def inapplicable(self, shape: "Shape"):
        subject = getattr(shape, "kind", None)
        try:
            scenarios = self._scenarios(shape)
        except pc_cae.CaeConfigError:
            # It asked, and asked wrong: that is the check's to fail.
            return None
        if scenarios:
            return None
        if not cae_kinds.takes(self.analysis, subject):
            return cae_kinds.not_asked_of(self.analysis, subject)
        return "it declares no '%s:' section" % self.analysis

    def _scenarios(self, shape: "Shape") -> list:
        """The scenarios to run, or nothing when this test does not apply.

        A malformed section is *not* nothing: it is a failure, and it is raised
        rather than swallowed so that `test()` reports the sentence saying what
        is wrong with it. A malformed *scenario* is one of the list, and fails
        on its own when it is run. So is a section on an object this analysis is
        not asked of: `fea:` on an assembly.
        """
        return pc_cae.of_shape(shape, self.analysis)

    async def cache_key_suffix(self, ctx: "Context", shape: "Shape") -> str:
        """What this test reads beyond the shape, folded into the test's hash.

        What the shape is made of, which is what a solver works its answer out
        from and is in no shape's hash; and four things per scenario, none of
        which is either:

        * the boundary conditions and the parameters it hands the
          implementation, because a part whose load has just been doubled must
          not be answered with the verdict on the old one;
        * which implementation ran, because two solvers are two answers, and
          switching to one that is installed here is exactly what a user does
          after the first run;
        * the implementation's own configuration, because a package that
          re-tunes a solver's parameters has changed the question as surely as
          changing the load would;
        * and its code, because a solver package that is edited or upgraded is
          another solver.

        The third of those is the options as `analysis_getopts()` resolves them,
        which is the whole layering and not just the object's own `cae:`
        section: the implementing package's defaults are most of what a solver
        is told, and a package that re-tunes one of them would otherwise be
        answered with the verdict from before it did. They are read as the
        *declared* text and not as anything computed from running it -
        re-running the analysis to decide whether a cached answer may be used
        would cost precisely what the cache saves.
        """
        try:
            scenarios = self._scenarios(shape)
        except pc_cae.CaeConfigError as e:
            # A malformed section is its own cache key: correcting it has to
            # produce a fresh run rather than the failure of what it replaced.
            return ".malformed=" + hashlib.md5(str(e).encode()).hexdigest()
        if not scenarios:
            return ""

        parts = [json.dumps(object_hash.described_material(ctx, shape), sort_keys=True, default=str)]
        for scenario in scenarios:
            parts.append("scenario:%s" % scenario.name)
            try:
                config = scenario.conditions()
            except pc_cae.CaeConfigError as e:
                # The same for one scenario: correcting it runs it afresh.
                parts.append("malformed:%s" % e)
                continue
            parts.append(json.dumps(config.to_data(), sort_keys=True))
            parts.append(json.dumps(config.params, sort_keys=True, default=str))
            if config.domain == pc_cae.DOMAIN_AROUND:
                # What the scene and the medium it names come to, which are other declarations than this one.
                try:
                    around = await cae_around.Around(shape, config).world_async(ctx)
                    world = [
                        around.world,
                        around.ground,
                        # What else stands there, and where the object does.
                        None if around.scene is None else await around.scene.get_hash_async(),
                        # What it weighs and how it grips, which its margins are worked out of.
                        await object_hash.described_matter_async(ctx, shape),
                    ]
                except pc_cae.CaeConfigError as e:
                    world = str(e)
                parts.append("world:%s" % json.dumps(world, sort_keys=True, default=str))
            if config.validation is not None:
                # The one thing the verdict turns on that the question the
                # implementation is asked does not carry: tightening a limit
                # has to judge the part again. Only when there is one, so that a
                # scenario that states none keeps the key it always had. As it
                # comes out over the part's parameters, with what it reads of
                # the part itself: either may change with the geometry the same.
                parts.append(
                    "validation:%s"
                    % await subject_facts.key_async(ctx, shape, config.validation, gravity=config.gravity)
                )
            try:
                # The scenario's own 'implementation:' if it declared one,
                # exactly as 'test()' resolves it -- otherwise the key describes
                # the run the user configuration would have produced rather than
                # the run that happens, and re-pointing a scenario at another
                # solver would be answered from the cache of the first.
                options_project, format_name = shape._analysis_implementation(
                    ctx, self.analysis, declared=config.implementation
                )
                parts.append("%s:%s" % (options_project.name, format_name))
                opts, _output_dir = shape._output_getopts(
                    ctx, format_name, output.CAE, ctx.get_project(shape.project_name), options_project
                )
                parts.append(
                    json.dumps(output.keyed_options(output.CAE, format_name, opts), sort_keys=True, default=str)
                )
                parts.append(implementation_key(ctx, output.CAE, format_name, opts, options_project))
                # What this user's configuration hands it over all of that:
                # another setting is another question. Only when there is some,
                # and never a credential's value.
                given = implementation_parameters.user_values(ctx, options_project, format_name)
                if given:
                    given = implementation_parameters.keyed(given)
                    parts.append("user:%s" % json.dumps(given, sort_keys=True, default=str))
            except Exception as e:
                # The implementation could not be resolved -- not installed, not
                # a dependency, misspelt. That is its own question and its own
                # answer, so it gets its own key rather than borrowing the one
                # belonging to a run that did resolve.
                parts.append("unresolved:%s" % e)
        return "." + self.analysis + "=" + hashlib.md5("\n".join(parts).encode()).hexdigest()

    def _impl_params(self, test_ctx: dict) -> dict:
        """The '--impl-param' values that are for this analysis, as written (see 'partcad_utils.impl_params')."""
        return pc_impl_params.for_analysis((test_ctx or {}).get(self.IMPL_PARAMS), self.analysis)

    def cache_key_context(self, test_ctx: dict) -> str:
        """'--impl-param' changes the question, so it changes the key; nothing is added without it."""
        values = self._impl_params(test_ctx)
        if not values:
            return ""
        text = json.dumps(values, sort_keys=True, default=str)
        return ".impl_params=" + hashlib.md5(text.encode()).hexdigest()

    async def test(
        self, tests_to_run: list[Qualification], ctx: "Context", shape: "Shape", test_ctx: Optional[dict] = None
    ) -> bool:
        """Run every scenario of the analysis, and pass the shape only if each was what it had to be.

        **There is one way to pass: every scenario ran, and its `validation:`
        held -- or, for a scenario that states none, it reported no findings.**
        Everything else is a failure, and the report says which scenario and
        which of these it was. A part that declares `fea:` has asked a question,
        and any answer other than "yes" is something a user has to act on:

        * the part declared the section, or the scenario, wrongly -- a
          validation that is not a Python expression among it;
        * the implementation could not be resolved -- not a dependency, did not
          load, declares no such file type;
        * the implementation resolved and could not run: no mesher, no solver,
          an unprovisionable sandbox, a crash;
        * the analysis ran and its validation did not hold, could not be
          evaluated, or read a measurement the implementation does not make;
        * the analysis ran, the scenario states no validation, and the
          implementation reported findings.

        **Not running is not a reason to skip.** A skip says the question does
        not apply here; a plugin that was asked to do something and did not do it
        has failed, and calling that a skip reports a part as checked when
        nothing checked it. That was this check's earlier behaviour -- a missing
        `ccx` warned and passed -- and it hid two things worth failing over: a
        CFD implementation that never converges, and a plugin that cannot be
        installed on this platform at all.

        **There is one excuse**: an implementation that names a `container:` or
        a `dockerImage`, on a machine with no container runtime. It said a
        container is how what pip cannot install arrives, and here there is
        nothing to start one with, so nothing was really asked. An
        implementation that names no image gets no such excuse, and nor does one
        on a machine whose runtime answered. That rule is
        `ImplementationTest._verdict()`, which the `sim` check shares, and its
        docstring is the argument for it.

        What a sandbox that never started still earns is a sentence PartCAD has
        to write, since the implementation never ran to write one: both
        remedies, because either fixes it and only the reader knows which is
        easier where they are.

        The consequence is real and is the point: declaring `fea:` in a shared
        package makes `pc qual test` fail for everyone who has not installed what the
        implementation needs. That is what declaring it means. A package that
        does not want the whole world running a solver should not declare the
        section, which is the same gate that keeps `pc qual test -r` from starting a
        solver for every bolt in a tree.

        What the failure must carry is *why*, because the reasons need different
        actions: install a solver, use another machine, or fix the part. The
        implementation is what knows which, so whatever it said is reported
        verbatim -- see `partcad.cae.dysfunction_report()`.

        One scenario after another rather than together, for the reason the
        `sim` check gives: a solver is what fills the machine, not the event
        loop.
        """
        # Not `= {}` in the signature, the way the sibling checks have it: this
        # is the one that *writes* to `test_ctx` (`NOT_CACHEABLE`, below), and a
        # default argument is one dict shared by every call that omits one. A
        # direct call with no context would otherwise set the flag on the
        # default itself and leave it set for every later caller.
        if test_ctx is None:
            test_ctx = {}

        try:
            scenarios = self._scenarios(shape)
        except pc_cae.CaeConfigError as e:
            # The part asked for this analysis and got the request wrong. That
            # is a failure of the package rather than of the part, and saying so
            # here is the only place a user finds out without running `pc cae`.
            return self.failed(shape, "%s", e)

        if not scenarios:
            return self.not_applicable(shape, self.inapplicable(shape))

        scenarios = self._asked_now(shape, scenarios, test_ctx)
        if not scenarios:
            return self.skipped(shape, "every scenario of it says that it is slow, and '--fast-only' was given")

        verdicts = []
        for scenario in scenarios:
            verdicts.append(await self._scenario(ctx, shape, scenario, test_ctx))
            self._keep(ctx, shape, scenario, verdicts[-1], test_ctx)
        if all(verdicts):
            return self.passed(shape)
        return self.TEST_FAILED

    def _measured(self, result) -> dict:
        """The numbers, and whose they are: all that an 'expect:' of a requirement is judged by."""
        measured = pc_cae.normalize_measurements(result.get(pc_cae.MEASUREMENTS_KEY))
        return {pc_cae.MEASUREMENTS_KEY: measured, "implementation": result.get("implementation")}

    _as_answered = _measured

    def _implementation_of(self, ctx: "Context", shape: "Shape", scenario):
        options_project, format_name = shape._analysis_implementation(
            ctx, self.analysis, declared=scenario.conditions().implementation
        )
        return shape.analysis_getopts(
            ctx, self.analysis, format_name, ctx.get_project(shape.project_name), None, options_project, None, scenario
        )[0]

    async def _result_async(self, ctx: "Context", shape, scenario, test_ctx: dict) -> dict:
        """One run of 'scenario', which every check of the object that needs it is answered with."""
        given = self._impl_params(test_ctx)
        asked = {"impl_params": given} if given else {}

        async def run():
            if not test_ctx.get(self.STORED):
                return (await shape.analyze_async(ctx, self.analysis, scenario=scenario.name, **asked)) or {}
            # Nothing is run, and nothing is left where a run leaves its model.
            with tempfile.TemporaryDirectory(prefix="partcad-stored-") as directory:
                return (
                    await shape.analyze_async(
                        ctx, self.analysis, scenario=scenario.name, output_dir=directory, stored=True, **asked
                    )
                ) or {}

        return await self._runs(test_ctx).once(self._run_key(shape, scenario, test_ctx), run)

    async def _scenario(self, ctx: "Context", shape: "Shape", scenario, test_ctx: dict) -> bool:
        """One scenario's verdict, said once, naming the scenario where there is a name to say."""
        name = "%s:%s" % (shape.project_name, shape.name)
        # The name in the reports, which the unnamed form a section had before
        # scenarios does not have: its sentences read as they always did.
        named = None if scenario.legacy else scenario.name
        if cae_from.found(scenario):
            # What it is asked under is another scenario's answer, which no key of this verdict has. That
            # answer and this one are both cached, each under what it was solved with, so asking again is a read.
            test_ctx[self.NOT_CACHEABLE] = True
        try:
            config = scenario.conditions()
        except pc_cae.CaeConfigError as e:
            # The part asked for this analysis and got the request wrong: the
            # sentence names the scenario it is about.
            return self.failed(shape, "%s", e)

        try:
            # Resolved here, and separately, so that failing to resolve it
            # reads differently from failing to run it. Both are failures now,
            # but they ask for different things: a name that resolves to nothing
            # is a configuration to correct, and a plugin that will not run is a
            # machine to equip or a platform to leave.
            #
            # Both halves are asked, because both are the configuration's fault:
            # whether the package resolves at all, and whether it declares the
            # file type with the 'extension:' an analysis needs. Neither becomes
            # true or false depending on what is installed here.
            options_project, format_name = shape._analysis_implementation(
                ctx, self.analysis, declared=config.implementation
            )
            impl, _ = shape.analysis_getopts(
                ctx,
                self.analysis,
                format_name,
                ctx.get_project(shape.project_name),
                None,
                options_project,
                None,
                scenario,
            )
        except Exception as e:
            return self.failed(
                shape,
                "the '%s' implementation%s could not be resolved: %s",
                self.analysis,
                "" if named is None else " of the scenario '%s'" % named,
                e,
            )

        try:
            result = await self._result_async(ctx, shape, scenario, test_ctx)
        except pc_cae.NotRun:
            raise
        except pc_cae.CaeConfigError as e:
            return self.failed(shape, "%s", e)
        except cae_from.ProducerFailed as e:
            test_ctx[self.NOT_CACHEABLE] = True
            return self._not_answered(ctx, shape, e)
        except pc_runtime.SandboxUnavailable as e:
            # The one failure PartCAD writes rather than the implementation:
            # the implementation never started, so it has nothing to say. What
            # it earns is both remedies rather than one -- start a runtime, or
            # install what the implementation needs here -- because either fixes
            # it and only the reader knows which is easier where they are.
            #
            # Whether it is a failure at all is `_verdict`'s to decide, and the
            # answer is the same one it gives the branch below: no container
            # runtime is a skip for an implementation that names an image, and
            # everything else is a failure. Deciding it
            # in one place is what keeps "the sandbox would not start" and "the
            # solver was missing from it" from being answered differently, which
            # they were while this branch answered for itself.
            #
            # Uncacheable either way: starting a container runtime changes no
            # cache key, so a remembered verdict would outlive its reason.
            test_ctx[self.NOT_CACHEABLE] = True
            return self._verdict(
                ctx,
                shape,
                impl,
                pc_cae.dysfunction_report(
                    name,
                    self.analysis,
                    "%s:%s" % (options_project.name, format_name),
                    e,
                    remedy=pc_cae.NO_RUNTIME_REMEDY,
                    scenario=named,
                ),
            )
        except Exception as e:
            # The implementation was asked and did not deliver. That is a
            # failure whatever the reason -- no solver, no mesher, a sandbox
            # that cannot be built, a crash -- because the part asked a question
            # and got no answer.
            #
            # Reported as `analyze_async` wrote it, which is also what `pc cae`
            # prints: which implementation was asked, what it said, and which
            # machine it did not work on. `pc qual test` used to compose that here,
            # and then a user who ran the command instead was told less about
            # the same failure. Anything that arrives without a report already
            # on it -- something raised outside the part `analyze_async` wraps
            # -- gets one here, because the two things a bare sentence is
            # missing are exactly the two this check knows.
            #
            # Not remembered, though. This is the one verdict here that can be
            # about the machine rather than about the part, and the cache key
            # describes only the question: the boundary conditions, the
            # implementation, its options. Installing the solver changes none of
            # them, so a cached failure would outlive the reason for it and go
            # on failing a part that now analyses perfectly well.
            test_ctx[self.NOT_CACHEABLE] = True
            report = (
                str(e)
                if isinstance(e, pc_cae.CaeFailed)
                else pc_cae.dysfunction_report(
                    name,
                    self.analysis,
                    "%s:%s" % (options_project.name, format_name),
                    e,
                    scenario=named,
                )
            )
            return self._verdict(ctx, shape, impl, report)

        findings = (result or {}).get("findings") or []
        validation = (result or {}).get(pc_cae.VALIDATION)
        if validation:
            return self._validated(shape, name, named, result, validation, findings, test_ctx)
        if findings:
            return self.failed(shape, "%s", pc_cae.findings_report(name, self.analysis, findings, scenario=named))
        unreported = len((result or {}).get("unreported") or ())
        if unreported:
            # Passed on its findings, which are none; its record says more, and
            # that was said as a warning (review G8).
            self.debug(
                shape,
                "the scenario '%s' reported no finding - %d warning(s) from its record",
                named or self.analysis,
                unreported,
            )
        elif named is not None:
            self.debug(shape, "the scenario '%s' found nothing to report", named)
        return self.TEST_PASSED

    def _validated(
        self, shape: "Shape", name: str, named, result: dict, validation: dict, findings: list, test_ctx: dict
    ):
        """A scenario that states what it has to be: judged by its validation, and by what says the run is not to be trusted.

        A finding of one of the implementation's own thresholds -- one that
        names it, as `limit` -- is the implementation's opinion, and the part
        has replaced that with one of its own, so it does not fail the part. It
        is still said, as a warning, every time. Every other finding fails the
        scenario as it always has, beside the validation, because it says the
        numbers the validation was judged on are not to be trusted: a condition
        that landed on nothing, a solver that did not settle (see
        `partcad.cae.judge`).

        A validation that read a measurement the implementation does not make is
        the one verdict here about the implementation rather than about the
        part, so it is not remembered: upgrading the implementation to one that
        measures it changes no key, and a remembered failure would outlive its
        reason -- the rule a solver that is not installed follows.
        """
        if validation.get("missing"):
            test_ctx[self.NOT_CACHEABLE] = True
        implementation = result.get("implementation") or "the implementation"
        report = pc_cae.validation_report(
            name,
            self.analysis,
            validation,
            result.get(pc_cae.MEASUREMENTS_KEY) or {},
            implementation,
            scenario=named,
        )
        failing = pc_cae.deciding(findings, validated=True)
        limits = [finding for finding in findings if finding not in failing]
        if limits:
            self.warned(
                shape,
                "%s\n\tThese do not decide: they are %s's own limits, and the scenario states a 'validation' instead",
                pc_cae.findings_report(name, self.analysis, limits, scenario=named, validated=True),
                implementation,
            )
        if failing:
            report = "%s\n%s" % (pc_cae.findings_report(name, self.analysis, failing, scenario=named), report)
        if not pc_cae.judge(result):
            return self.failed(shape, "%s", report)
        self.debug(shape, "%s", report)
        return self.TEST_PASSED
