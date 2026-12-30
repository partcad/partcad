#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The `multibody` check `pc qual test` runs: an object does what its `multibody:` says.

It was called `sim`, which goes on selecting it (`pc qual test -f sim`), and is
the one check of the `sim` subtype of qualification, which is shown as Multibody.

`multibody:` is where a part, an assembly or a scene states what it is supposed
to do -- or not do -- once it is placed in a world and the world is switched on:
not fall over, not slide off. `pc qual test --simulation` runs those claims on request. This runs them as a
check, so that the claim is held to every time the package is tested rather
than whenever somebody remembers to ask -- which is what lets the claim be
written *first*: declare what the part must do, watch `pc qual test` fail, and design
until it passes.

There is one way to pass, and it is the same one `pc qual test --simulation` reports as `PASSED`:
every simulation the object declares ran, and every `validation:` it states
held. Everything else fails, and says which object, which simulation and why:

* a declaration whose engine or scene cannot be found -- a package that is not a dependency or did not load, a scene that is
  not there or cannot hold a subject. Wrong wherever the package is opened, so
  no machine excuses it;
* a plugin that resolved and did not deliver -- a sandbox that will not build, a
  simulator that will not install on this platform, a crash, a run that did not
  finish within its budget. **Not running is not a reason to skip**, for the
  reason the `fea`/`cfd` checks give: the object asked a question, and calling
  no answer a skip reports it as checked when nothing checked it. The one
  excuse is theirs too -- a plugin that names a `container:` or a
  `dockerImage`, on a machine with no container runtime -- and so is the code
  deciding it, `ImplementationTest._verdict()`;

**A timeout is a failure**, for the same reason and with the same one excuse: a
run that hangs is a defect -- of the plugin, of the model it was handed, or of
how long the package says the run takes -- and a check that skipped it would
pass a package whose claim nobody can ever check. It is reported like any other
run that did not deliver, naming the plugin, the budget, what set the budget and
how to raise it (`simulation.SimulationTimeout`), and so is a plugin that died
or answered with something that is not an answer (`simulation.SimulationCrash`),
with the end of what it wrote to standard error. Neither is remembered: only a
verdict on a run that came back is;
* a run whose `validation:` does not hold, or will not evaluate.

A declaration with **no `validation:`** states no condition, so there is nothing
to check a run of it against, and it is not run. What that costs depends on who
asked. Walking a package or a tree of them, it is **skipped**, out loud: the
package may hold a claim somebody is still writing, and the rest of the package
deserves its verdict. Asked about by name -- `pc qual test <object>`, which is
`Qualification.NAMED` -- it **fails**: somebody asked whether this object does what it
says, and it says nothing.

Only a **part, an assembly or a scene that declares the section** is checked. A
`pc qual test -r` over a package tree would otherwise start a simulator for every
bolt in it, and a bolt with no `multibody:` has nothing to be placed in a world
for; declaring one is how a user says "check this one", which is why the check
needs no flag of its own. The same gate the analyses and the route have.

What this does not do is decide how a simulation runs. That is
`partcad.simulation.run_async()`, the code `pc qual test --simulation` runs, so the command and the
check run a simulation the same way -- relative plugin and scene names resolved
from the package the object is in, and a run nothing about has changed read back
from the artifact cache rather than simulated again (see `cache_artifacts`).

**The verdict is remembered too**, in `pc qual test`'s own cache, the way every
check's is. What it depends on is the shape, the declarations -- including the
`validation:` expressions, which the artifact cache deliberately leaves out --
and, per declaration, the key of the run it was judged on
(`simulation.question_key_async()`), which covers the scene, the plugin, its
options, its environment and the content of every script involved. So editing a
validation re-judges the run, from the cached run; editing anything that would
change the run runs it again; and nothing else changes the answer. Only a
verdict reached on keyed runs that all came back is remembered: a skip (which
has to be said every time it happens), a plugin that did not deliver (which may
be the machine), a declaration that does not resolve, and one with no
`validation:` (whose verdict depends on who asked) are worked out again on
every run.
"""

import hashlib
import json
import typing
from typing import Optional, cast

from partcad_utils import cae_kinds
from partcad_utils import impl_params as pc_impl_params

from .. import cae as pc_cae
from .. import cae_from
from .. import logging as pc_logging
from .. import printers
from .. import runtime as pc_runtime
from .. import simulation as pc_simulation
from .. import subject_facts as pc_subject_facts
from .basic.implementation import ImplementationTest
from .qualification import SIM, NoTestHash, Qualification, _quiet

if typing.TYPE_CHECKING:
    from ..context import Context
    from ..shape import Shape

# What 'force_manufacturing' is spelt as on a 'test_ctx': set by the
# manufacturability checks when they test what another object is made from.
FORCE_MANUFACTURING = "force_manufacturing"


async def _described_async(ctx: "Context", shape: "Shape", kind: str, declaration) -> dict:
    """One simulation as it is declared and, where it claims anything, the key of the run it is judged on."""
    # The declaration as written, but for the run's budget, which is in no key
    # (see 'simulation.without_budget').
    config = dict(declaration.config)
    if isinstance(config.get("params"), dict):
        config["params"] = pc_simulation.without_budget(config["params"])
    entry = {"name": declaration.name, "config": config}
    if declaration.validation:
        # Said beside the declaration only where it says more: a '%...%' as it
        # comes out over the object's parameters, and what is read of the object.
        judged_by = await pc_subject_facts.key_async(ctx, shape, declaration.validation)
        if judged_by != declaration.validation:
            entry["criteria"] = judged_by
        entry["run"] = await pc_simulation.question_key_async(ctx, shape, kind, declaration)
        if entry["run"] is None:
            raise NoTestHash("the simulation '%s' has no key" % declaration.name)
    return entry


async def identity_async(ctx: "Context", shape: "Shape", declaration) -> dict:
    """What one simulation of 'shape' is, as 'Qualification.identity_async' says it of a check: its plugin, and its hash.

    'plugin' is the hash of the simulator and 'hash' that of everything the
    verdict turns on but the shape: the plugin, the scene and its world, the
    parameters and the 'validation:'.
    """
    kind = pc_simulation.subject_kind(shape)
    said = {"plugin": None}
    try:
        # As it is printed, where the run says on what: that is what was simulated ('Qualification.AS_MADE').
        shape = await printers.as_made_async(ctx, shape)
        printed = printers.printed_said(shape)
        said = {"plugin": pc_simulation.plugin_key(ctx, shape, declaration)}
        # A shape that declares simulations is a subject, so it has a kind.
        described = {
            "simulation": await _described_async(ctx, shape, cast(str, kind), declaration),
            "plugin": said["plugin"],
        }
        if printed is not None:
            said["printer"] = printed["printer"]
            described["printed"] = printed
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s: the simulation '%s' has no hash: %s" % (shape.name, declaration.name, e))
        return {**said, "hash": None}
    text = json.dumps(described, sort_keys=True, default=str)
    return {**said, "hash": hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]}


class SimTest(ImplementationTest):
    # What it produces is runs, which the Multibody tab plays: it is the
    # built-in check of the 'sim' subtype, and the only one.
    SUBTYPE = SIM

    def __init__(self) -> None:
        """Named after the analysis, as each analysis's check is; `-f sim`, what it was called, selects it too."""
        super().__init__(pc_cae.MULTIBODY)

    def inapplicable(self, shape: "Shape"):
        if pc_simulation.subject_kind(shape) is None:
            return cae_kinds.not_asked_of(pc_cae.MULTIBODY, getattr(shape, "kind", None))
        if not pc_simulation.of_shape(shape):
            return "it declares no '%s' section" % pc_simulation.SECTION
        return None

    def _impl_params(self, test_ctx: dict) -> dict:
        """The '--impl-param' values said to be for this one ('multibody.duration=20').

        Only those: a bare name is for whichever solver takes it, and an engine
        that has no 'mesh_size' would refuse a run over it.
        """
        scope = self.name + "."
        given = pc_impl_params.parameters.assignments((test_ctx or {}).get(self.IMPL_PARAMS))
        return {name[len(scope) :]: value for name, value in given.items() if name.startswith(scope)}

    def cache_key_context(self, test_ctx: dict) -> str:
        """Another duration is another question; nothing is added without one."""
        values = self._impl_params(test_ctx)
        if not values:
            return ""
        return ".impl_params=" + hashlib.md5(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()

    def _declarations(self, shape: "Shape") -> list:
        """The simulations this object declares, or nothing when the check does not apply."""
        if pc_simulation.subject_kind(shape) is None:
            return []
        return pc_simulation.of_shape(shape)

    async def cache_key_suffix(self, ctx: "Context", shape: "Shape") -> str:
        """What the verdict depends on beyond the shape.

        Nothing, for an object that declares no simulation: its "not applicable"
        is a property of the declaration, which this covers the moment there is
        one.

        Otherwise, every declaration as written -- `validation:` included, which
        is the one thing a verdict depends on that the run it is judged on does
        not -- and, for each one with a validation, the key of that run. Without
        the second half the verdict would be keyed on the shape and the words of
        the declaration alone, and would outlive an edit to the plugin's script,
        to the scene, or to anything else `run_async` would have run again for:
        `multibody:` is outside the shape's hash, and so is everything about the
        world it is placed in.

        A run with no key -- a declaration that does not resolve, a subject that
        says `cache: false` -- leaves the check without a hash: nothing tells one
        run from the next. Such a verdict is never stored (see `test()`).
        """
        declarations = self._declarations(shape)
        if not declarations:
            return ""
        kind = pc_simulation.subject_kind(shape)
        assert kind is not None  # it has declarations, so it is a subject
        entries = [await _described_async(ctx, shape, kind, declaration) for declaration in declarations]
        return hashlib.sha256(json.dumps(entries, sort_keys=True, default=str).encode()).hexdigest()[:32]

    async def test_cached(
        self, tests_to_run: list[Qualification], ctx: "Context", shape: "Shape", test_ctx: dict = {}
    ) -> bool:
        """The cached verdict -- except for an object reached through what it is made into.

        A manufacturability check testing an assembly's parts, or a part's
        stock, runs every check over that object with `force_manufacturing` set
        (see `ManufacturabilityTest`). This check has nothing to say in that
        walk (see `test()`), and the cache must not be asked: the key does not
        carry the flag, so the walk would be handed the object's own verdict --
        making an assembly unmanufacturable because a part does not stand up --
        or would leave its "nothing to say" behind as the object's own pass.
        """
        if test_ctx.get(FORCE_MANUFACTURING):
            return await self.test(tests_to_run, ctx, shape, dict(test_ctx))
        return await super().test_cached(tests_to_run, ctx, shape, test_ctx)

    async def test(
        self, tests_to_run: list[Qualification], ctx: "Context", shape: "Shape", test_ctx: Optional[dict] = None
    ) -> bool:
        """Run every simulation the object declares, and pass it only if all of them held.

        Each of the object's simulations is judged, whatever became of the one
        before it, and each failure is reported on its own: a package author
        fixing one claim wants to know about the other three now rather than one
        test run at a time. One after another rather than together, for the
        reason `pc qual test --simulation` runs them that way: a simulator is what fills the
        machine, not the event loop.
        """
        # Not `= {}` in the signature: this check writes to `test_ctx`, and a
        # mutable default is one dict shared by every call that omits one. The
        # same note `CaeTest.test` carries.
        if test_ctx is None:
            test_ctx = {}

        declarations = self._declarations(shape)
        if not declarations:
            return self.not_applicable(shape, self.inapplicable(shape))

        if test_ctx.get(FORCE_MANUFACTURING):
            # Reached through another object -- an assembly's manufacturability
            # check testing what it is procured from, or a part's testing its
            # stock -- rather than because this object was asked about. Whether
            # it can be *had* does not turn on whether it behaves as it claims
            # to in a world, and the object's own claims are checked where it is
            # tested in its own right. Running them here as well would run each
            # one once per assembly using the object.
            test_ctx[self.NOT_CACHEABLE] = True
            self.debug(
                shape, "Simulated where it is tested, not as something %s is made from", test_ctx.get("action_prefix")
            )
            return self.TEST_PASSED

        declarations = self._asked_now(shape, declarations, test_ctx)
        if not declarations:
            return self.skipped(shape, "every scenario of it says that it is slow, and '--fast-only' was given")

        verdicts = []
        for declaration in declarations:
            verdicts.append(await self._scenario(ctx, shape, declaration, test_ctx))
            self._keep(ctx, shape, declaration, verdicts[-1], test_ctx)

        if all(verdicts):
            return self.passed(shape)
        return self.TEST_FAILED

    async def _scenario(self, ctx: "Context", shape: "Shape", scenario, test_ctx: dict) -> bool:
        """The verdict on one simulation, said."""
        if not scenario.validation and not test_ctx.get(self.JUDGED_ELSEWHERE):
            return self._unvalidated(shape, scenario, test_ctx)
        result = await self._result_async(ctx, shape, scenario, test_ctx)
        if result.uncached:
            raise pc_cae.NotRun("the simulation '%s' has not been run" % scenario.name)
        if result.state_problem and not _quiet.get():
            # Said, and no part of the verdict: it is about the engine, and
            # what a criterion could not read for it fails that criterion.
            pc_logging.warning(result.state_problem)
        if scenario.aero is not None or not self._judged_on_a_keyed_run(result):
            # Of one that another scenario's answer pushes, that answer is in no key of a verdict.
            test_ctx[self.NOT_CACHEABLE] = True
        return self._judge(ctx, shape, result)

    async def _result_async(self, ctx: "Context", shape: "Shape", scenario, test_ctx: dict):
        """One run of 'scenario', which every check of the object that needs it is answered with."""
        given = self._impl_params(test_ctx)
        kind = pc_simulation.subject_kind(shape)
        assert kind is not None  # it has scenarios, so it is a subject
        asked: dict = {"impl_params": given} if given else {}
        if test_ctx.get(self.STORED):
            asked["cached_only"] = True

        async def run():
            # Unreported: the verdict lines are this check's to write. See
            # `run_async`'s `report`.
            return await pc_simulation.run_async(
                ctx,
                shape,
                kind,
                scenario,
                report=False,
                **asked,
            )

        return await self._runs(test_ctx).once(self._run_key(shape, scenario, test_ctx), run)

    def _ran(self, result) -> bool:
        return result is not None and result.error is None and not result.uncached

    def _as_answered(self, result) -> dict:
        """What the engine returned: the state another criterion is judged by, which is not small, and is not kept."""
        return result.result if isinstance(result.result, dict) else {}

    def _implementation_of(self, ctx: "Context", shape, scenario):
        return pc_simulation.plugin_of(ctx, shape, scenario)

    @staticmethod
    def _judged_on_a_keyed_run(result) -> bool:
        """Whether this run's verdict may be remembered: the run came back, and had a key.

        A validation that held or did not is a fact about the run, and the run
        is in the key. Anything else -- a declaration that did not resolve, a
        plugin that did not deliver (which may be the machine, and starting a
        runtime or installing a simulator changes no key), a run nothing could
        key -- is worked out again next time.
        """
        return result.error is None and result.passed is not None and result.artifact_key is not None

    def _unvalidated(self, shape: "Shape", declaration, test_ctx: dict) -> bool:
        """A declaration that states no `validation:`: a skip in a walk, a failure when asked about.

        It is not run either way. There is nothing to judge a run of it by, so
        running it would start a simulator to say nothing; and whether it was
        asked about is all its verdict turns on, so nothing is remembered.
        """
        # The verdict depends on who asked, which the cache key does not carry;
        # and a skip has to be said every time it happens, which a remembered
        # pass does not do.
        test_ctx[self.NOT_CACHEABLE] = True
        if test_ctx.get(self.NAMED):
            return self.failed(
                shape,
                "the simulation '%s' states no 'validation', so there is nothing to check it against. Add a"
                " condition over 'before' and 'after' that is true when it went as it should; 'pc qual test --simulation --json'"
                " prints what the plugin reports to write it against",
                declaration.name,
            )
        return self.skipped(
            shape,
            "the simulation '%s' states no 'validation', so there is nothing to check it against, and it was"
            " not run. Testing this object by name fails it until it states one",
            declaration.name,
        )

    def _judge(self, ctx: "Context", shape: "Shape", result) -> bool:
        """One simulation's verdict, said once, in the check's own name."""
        if result.error is not None:
            if result.misconfigured or result.plugin is None:
                # Nothing ran, and nothing on this machine is why: the
                # declaration names a plugin or a scene that is not there.
                return self.failed(shape, "the simulation '%s' could not be run: %s", result.name, result.error)

            if isinstance(result.exception, cae_from.ProducerFailed):
                # Not this plugin: what the run is made of was not answered, and it is that one's excuse or none.
                return self._not_answered(ctx, shape, result.exception)

            # The plugin resolved and did not deliver. What it said is relayed as
            # it stands, with which plugin and which machine; whether that is a
            # failure or the one excuse is the rule the analyses follow.
            remedy = pc_cae.NO_RUNTIME_REMEDY if isinstance(result.exception, pc_runtime.SandboxUnavailable) else None
            report = pc_simulation.dysfunction_report(
                result.object_name,
                result.name,
                result.plugin_name,
                result.exception if result.exception is not None else result.error,
                remedy=remedy,
            )
            return self._verdict(ctx, shape, result.plugin, report)

        if result.passed is False:
            return self.failed(shape, "%s", pc_simulation.validation_report(result))

        self.debug(shape, "the simulation '%s' validated", result.name)
        return self.TEST_PASSED
