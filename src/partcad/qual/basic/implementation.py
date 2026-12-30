#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the checks that put a question to somebody else's program share.

The `fea` and `cfd` checks hand a part to a solver (`qual/basic/cae.py`), and the `sim`
check hands a part or an assembly to a simulator (`qual/sim.py`). In each, the
program is an implementation another package supplies -- PartCAD ships neither a
solver nor a simulator -- and in each the hard question is not what the program
said but what to make of it saying nothing at all.

The answer is one policy, and it lives here so that it is one: **not running is
a failure**, with one excuse -- an implementation that declares a container is
how what it needs arrives, on a machine with no container runtime to start one.
`_verdict()` is that policy, and its docstring is the argument for it. Answering
it once per check would be answering it differently sooner or later, and then a
part whose solver is missing would be failed by one check and excused by the one
beside it on the same machine.

Named after what the checks have in common rather than after either of them, and
emphatically *not* `implementation_test.py`: that matches pytest's default
`*_test.py` pattern, so any collection that reaches `src/` imports this module as
a test file -- see the note at the top of `qual/basic/cae.py`.
"""

import json
import typing

from partcad_utils import timeouts

from ... import cae as pc_cae
from ... import logging as pc_logging
from ... import runtime as pc_runtime
from ..qualification import (
    FAILED,
    PASSED,
    SKIPPED,
    WARNED,
    BasicQualification,
    Qualification,
    Runs,
    _quiet,
    _report,
    status_of,
)

if typing.TYPE_CHECKING:
    from ...context import Context
    from ...output import Implementation
    from ...shape import Shape

# How long the daemon and a client wait for one run where nothing says longer
# ('partcad_utils.timeouts'), and an engine's own budget ('simulation'): what a
# declared 'timeout' has to be over for a run to count as slow.
ORDINARY_SECONDS = 300.0


class Answer(typing.NamedTuple):
    """What one scenario came to, for a check that depends on it ('ImplementationTest.ask_async').

    'ran' is whether there was a run to judge: a failure without one is an
    implementation that did not deliver. 'result' is what it was judged by, where
    it was asked for. 'said' is what its kind's own check says of it, on one line.
    """

    status: str
    ran: bool
    said: str = ""
    result: typing.Optional[dict] = None

    @property
    def holds(self) -> bool:
        """Whether it ran and was what it had to be."""
        return self.ran and self.status in (PASSED, WARNED)

    @property
    def excused(self) -> bool:
        """Whether its check skips it: nothing here could have run it."""
        return not self.ran and self.status == SKIPPED


class ImplementationTest(BasicQualification):
    """A check whose answer comes from an implementation another package supplies.

    One scenario at a time: '_scenario' is the verdict on one, '_result_async'
    the run it is reached on, which the checks of one object share
    ('Qualification.RUNS'). What each came to is kept with the check's verdict,
    so that whoever depends on one of them ('ask_async') is answered by what the
    check found, and not by another run.
    """

    AS_MADE = ("part", "assembly", "scene")

    # A key 'ask_async' sets on 'test_ctx': only what is known, and never a run.
    STORED = "stored"

    # Another: asked for a check that has a criterion of its own, so a scenario
    # that states none is run all the same.
    JUDGED_ELSEWHERE = "judged_elsewhere"

    # What a kept verdict holds of each of its scenarios, under this key.
    SCENARIO = "scenario"

    def _run_key(self, shape: "Shape", scenario, test_ctx: dict):
        """What one run of 'scenario' is asked once under, among the checks of 'shape' ('Runs')."""
        given = json.dumps(self._impl_params(test_ctx), sort_keys=True, default=str)
        return (self.name, id(shape), scenario.name, given, bool(test_ctx.get(self.STORED)))

    def _runs(self, test_ctx: dict) -> Runs:
        return test_ctx.setdefault(self.RUNS, Runs())

    def _impl_params(self, test_ctx: dict) -> dict:
        """The '--impl-param' values that are for this check's implementation."""
        raise NotImplementedError

    def given(self, test_ctx: dict) -> dict:
        """What this run hands its implementation, for whoever has to say what a scenario is asked under in it."""
        return self._impl_params(test_ctx)

    async def _scenario(self, ctx: "Context", shape, scenario, test_ctx: dict) -> bool:
        """The verdict on one scenario, said."""
        raise NotImplementedError

    def _measured(self, result) -> dict:
        """What is kept of a run beside whether it held: what another criterion over it needs, where that is small."""
        return {}

    def _as_answered(self, result) -> dict:
        """A run as whoever asked for its result reads it ('Answer.result')."""
        return result

    def _keep(self, ctx: "Context", shape: "Shape", scenario, verdict: bool, test_ctx: dict) -> None:
        """Have what 'scenario' came to kept with the verdict being worked out, where it ran."""
        result = self._runs(test_ctx).answer(self._run_key(shape, scenario, test_ctx))
        if result is not None:
            self._leave(shape, {self.SCENARIO: scenario.name, "holds": bool(verdict), **self._measured(result)})

    async def _kept_scenarios_async(self, ctx: "Context", shape: "Shape", test_ctx: dict) -> dict:
        """What this check's kept verdict on 'shape' says of each scenario, by name; {} where none is kept."""

        async def read():
            kept = await self._kept_async(ctx, shape, await self._cache_key_async(ctx, shape, test_ctx))
            entries = self._entries(kept) if kept is not None else []
            return {each[self.SCENARIO]: each for each in entries if isinstance(each, dict) and self.SCENARIO in each}

        given = json.dumps(self._impl_params(test_ctx), sort_keys=True, default=str)
        return await self._runs(test_ctx).once(("kept", self.name, id(shape), given), read)

    async def ask_async(
        self, ctx: "Context", shape: "Shape", scenario, test_ctx: dict, measured: bool = False, run: bool = True
    ) -> typing.Optional[Answer]:
        """What 'scenario' comes to by this check, for one that depends on it: said quietly, and run only where it has to be.

        Read off this check's kept verdict where there is one, and otherwise
        judged as this check judges it, on a run the checks of the object share.
        'measured' asks for what it was judged by as well ('Answer.result').
        Without 'run' nothing is run, and the answer is None where it would take
        a run to know.
        """
        test_ctx = dict(test_ctx or {})
        test_ctx.pop(Qualification.NOT_CACHEABLE, None)
        test_ctx[self.JUDGED_ELSEWHERE] = measured
        self._runs(test_ctx)
        kept = (await self._kept_scenarios_async(ctx, shape, test_ctx)).get(scenario.name)
        if kept is not None and not (kept["holds"] and measured and pc_cae.MEASUREMENTS_KEY not in kept):
            return Answer(PASSED if kept["holds"] else FAILED, True, "", kept)
        if not run:
            test_ctx[self.STORED] = True
        notes: list = []
        tokens = _quiet.set(True), _report.set((self, shape, notes))
        try:
            verdict = await self._scenario(ctx, shape, scenario, test_ctx)
        except pc_cae.NotRun:
            return None
        finally:
            _report.reset(tokens[1])
            _quiet.reset(tokens[0])
        result = self._runs(test_ctx).answer(self._run_key(shape, scenario, test_ctx))
        said = " ".join(" ".join(text for level, text in notes if level in ("error", "skipped") and text).split())
        return Answer(
            status_of(verdict, notes), self._ran(result), said, None if result is None else self._as_answered(result)
        )

    def _asked_now(self, shape: "Shape", scenarios: list, test_ctx: dict) -> list:
        """The scenarios this run asks: all but the slow ones, where it is one of '--fast-only'.

        What is left out is said, and the verdict on the rest is not remembered as one on them all.
        """
        if not test_ctx.get(self.FAST_ONLY):
            return scenarios
        slow = [each for each in scenarios if each.timeout is not None]
        for each in slow:
            test_ctx[self.NOT_CACHEABLE] = True
            pc_logging.info(
                "Skipping %s of '%s:%s': it declares 'timeout: %g' and '--fast-only' was given"
                % (each.said, shape.project_name, shape.name, each.timeout)
            )
        return [each for each in scenarios if each not in slow]

    def _ran(self, result) -> bool:
        """Whether 'result' is that of a run that came back."""
        return result is not None

    def _implementation_of(self, ctx: "Context", shape, scenario):
        """Who runs 'scenario' ('output.Implementation'); raises where that cannot be told."""
        raise NotImplementedError

    def slow(self, ctx: "Context", shape: "Shape", scenario) -> bool:
        """Whether 'scenario' is said to take long: by a 'timeout' its implementation or its own 'params:' declare."""
        try:
            declared = (scenario.config.get("params") or {}).get(timeouts.KEY)
            if declared is None:
                declared = (self._implementation_of(ctx, shape, scenario).parameters or {}).get(timeouts.KEY)
        except Exception:  # pylint: disable=broad-except
            # What cannot be asked takes no time to say so.
            return False
        return (timeouts.seconds(declared) or 0.0) > ORDINARY_SECONDS

    def _a_container_was_available(self, ctx: "Context") -> bool:
        """Whether a container was available to run this implementation in.

        Two ways for that to be true, and only one of them is on this machine.
        A local daemon is the obvious one. The other is `pythonSandbox: remote`,
        which sends the command to a service that starts the container over
        there -- so the host needs no daemon of its own, and asking its daemon
        would report "no container runtime" on a machine whose every part is
        already being built in one.
        """
        if getattr(ctx.user_config, "python_sandbox", None) == "remote":
            return True
        return pc_runtime.docker_available()

    @staticmethod
    def _declared_image(impl: typing.Optional["Implementation"]) -> typing.Tuple[bool, typing.Optional[str]]:
        """Whether the implementation says a container is how it runs, and in which image.

        Either spelling says so: a `container:`, which runs it there and nowhere
        else, and a `dockerImage`, which names the image its sandbox is built
        from where there is a runtime to build one. A `container:` that names no
        image is a broken declaration rather than a statement about this
        machine, so it claims nothing here -- it fails with its own sentence,
        wherever it is read.
        """
        if impl is None:
            return False, None
        try:
            container = impl.container
        except Exception:
            container = None
        image = impl.docker_image or (container or {}).get("image")
        return bool(image), image

    @staticmethod
    def _needs_a_gpu(impl: typing.Optional["Implementation"]) -> bool:
        """Whether the implementation says it needs an NVIDIA GPU ('gpu: true', see 'output.Implementation.gpu')."""
        try:
            return bool(impl is not None and impl.gpu)
        except Exception:
            return False

    def _not_answered(self, ctx: "Context", shape: "Shape", failed) -> bool:
        """What a scenario costs whose conditions are another's answer, where that one did not answer ('cae_from.ProducerFailed').

        The other's implementation is the one that was asked, so its excuses are the ones that count.
        """
        if failed.implementation is None:
            return self.failed(shape, "%s", failed)
        return self._verdict(ctx, shape, failed.implementation, str(failed))

    def _verdict(self, ctx: "Context", shape: "Shape", impl: "Implementation", report: str) -> bool:
        """What an implementation that produced no answer costs: a failure, or a skip.

        A failure by default, and that default is the whole contract of these
        checks: an object asked a question, the implementation was asked it, and
        nothing came back. Whatever the reason -- no solver, no mesher, no
        simulator, a crash -- the object has no answer, and a check that passed
        anyway would make `fea:` or `qual: sim:` decoration.

        **There are two excuses**, and both are the case where the implementation
        was never given the environment it says it needs. The first is a GPU:
        an implementation that declares 'gpu: true' (a simulator that solves or
        renders on one, as Isaac Sim does) on a machine with no NVIDIA GPU at
        all was asked nowhere it could answer -- and only there: a machine with
        a GPU is a machine it was supposed to work on, so a driver too old, a
        GPU with too little memory or a container that could not be handed one
        is a failure somebody can fix. The second is a container. An implementation that
        names a `container:` or a `dockerImage` is stating that a container is
        how what pip cannot install arrives -- a solver, a mesher, the shared
        libraries under them. On a machine with no container runtime that
        statement has nowhere to land, nothing was ever really asked, and the
        honest verdict for a question nobody could ask is a skip.

        It is narrow in both directions, and both are the point:

        * **An implementation that names no image gets no excuse.** It said it
          runs in an ordinary sandbox, and a machine with a working sandbox is a
          machine it was supposed to work on. A simulator that is a wheel, a
          solver the package installs with pip: if those do not run here, that
          is the implementation or the platform, and somebody can fix it.
        * **A container runtime that answers removes the excuse entirely.** A
          registry that cannot be reached, an image that will not start, a
          solver missing from the image are all things somebody can fix, and
          calling them "unavailable" would hide exactly the failures a plugin's
          own CI exists to catch -- which is why continuous integration, which
          has a runtime, sees every one of these as a failure.

        "Answers" is not "answers *here*", though, and the `remote` sandbox is
        the case that makes the difference: it runs the implementation in a
        container on somebody else's machine and needs no daemon on this one. A
        host configured that way has a container runtime in every sense that
        matters to this question -- one carried the run -- so a failure there is
        a failure, and reading the local daemon would have excused it.

        This is the rule `docs/source/features.rst` ("Engineering analysis") and
        `runtime.SandboxUnavailable` state. Until the `sim` check arrived the
        code read only the machine and excused everything on one without a
        runtime, image or not; moving it here was when the two were made to
        agree, so `fea` and `cfd` are as strict as the documentation said they
        were.

        Either way the reader gets the same sentence, which is the point of the
        dysfunction reports (`partcad.cae.dysfunction_report()`,
        `partcad.simulation.dysfunction_report()`): what was asked, what it
        said, and which platform it did not work on. A skip that said less than
        a failure would be a way of not finding out.
        """
        if self._needs_a_gpu(impl):
            has_one, why = pc_runtime.gpu_available()
            if not has_one:
                return self.skipped(
                    shape,
                    "%s\n\t%s",
                    report,
                    "This implementation needs an NVIDIA GPU ('gpu: true'), and this machine has none: %s. Run it"
                    " on a machine that has one to have it answer here." % why,
                )

        declares_one, image = self._declared_image(impl)
        if not declares_one or self._a_container_was_available(ctx):
            return self.failed(shape, "%s", report)

        return self.skipped(
            shape,
            "%s\n\t%s",
            report,
            "There is no container runtime on this machine, and this implementation runs in '%s': that is how"
            " it brings what pip cannot install. Start one, or install what the message above names, to have"
            " this run here." % image,
        )
