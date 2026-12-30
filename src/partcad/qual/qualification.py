#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-01-03
#
# Licensed under Apache License, Version 2.0.
#
"""The top-level class of every qualification test, and its four subtypes.

A *qualification* is a question asked of an object to find out whether it is
what it claims to be: that it builds, that it can be made, that its parts do not
overlap, that every feature to be made has a tolerance, that it does what its
simulations say. 'Qualification' is the class every one of them is, built-in or
supplied by a plugin, and it owns everything they have in common -- the verdict
and its cache, the concurrency cap, and what a check says on the way to it.

What a qualification *produces* is what its subtype is, and the subtype decides
how its findings are presented (see 'partcad.qual'):

    basic       a verdict and what was said about it, in words
    topology    the same, and the geometry a failure is about -- the volumes two
                parts share, the faces and edges nobody toleranced -- left behind
                to be looked at in 3D ('artifact()' with a 'focus')
    sim         a simulation run: the state before and after, the pictures and
                the video ('partcad.simulation')
    other       a report of an external tool's own: a table of findings, in that
                tool's vocabulary ('report()')
"""

import asyncio
import contextvars
import copy
import hashlib
import json
import typing
from abc import ABC, abstractmethod

from .. import code_version
from .. import logging as pc_logging
from ..concurrency import ReentrantGate
from . import config as qual_config
from .config import BASIC, OTHER, SIM, TOPOLOGY

if typing.TYPE_CHECKING:
    from ..context import Context
    from ..shape import Shape

# Shared by every Qualification, because MAX_CONCURRENT_TESTS is a cap on tests as a
# whole rather than on any one of them.
#
# Re-entrant, and it has to be: 'ManufacturabilityTest.test' runs the whole suite over every
# object the assembly under test is procured from, from inside the call this
# gate has already admitted. Counting those nested runs as new arrivals is what
# used to wedge 'pc qual test -r' for good -- with every permit held by a caller
# waiting for a permit, no test ever finished and the daemon stopped answering.
_gate = ReentrantGate("partcad.qual.concurrency")


# What 'failed()' said while a verdict was being worked out, so that a failure
# read back from the cache can say it again. A context variable rather than an
# attribute: one Qualification instance checks every object concurrently, and each
# 'test_cached()' call is a task of its own, so the collector has to belong to
# the call. Holds (test, shape, messages); 'failed()' appends only for that test
# and that shape, because a check that tests other objects on the way -- an
# assembly's manufacturability testing its parts -- logs their failures too,
# and those are theirs to remember, under their own keys.
_reasons: contextvars.ContextVar = contextvars.ContextVar("partcad.qual.reasons", default=None)

# How much of what a failure said is kept with it. A reason is a sentence or a
# short report; this is a bound on a pathological one, not a budget.
_MAX_REASONS_BYTES = 64 * 1024

# The format of a verdict as the tests cache keeps it ('Qualification._record'),
# in every key one is kept under: a verdict kept in an older format is then
# never read back as though it said everything a newer one does.
#
#   2: a pass that found it had nothing to ask says so ('not-applicable'), where
#      it used to be kept as a pass and nothing else. Read back, it was a plain
#      pass, so the qualification receipt ('partcad.qual.receipt') recorded
#      such a check as 'not-applicable' on the run that worked it out and as
#      'passed' on every run after it -- a part to be made that states no
#      tolerance, for one. Without the version a pass kept under 1 would go on
#      being read as such.
RECORD_VERSION = 2

# What one object's report is collecting while a check works out its verdict for
# it: (test, shape, notes), where 'notes' is a list of (level, text) the check
# said -- 'error' for 'failed()', 'warning' for 'warned()', 'info', 'skipped',
# 'not-applicable', and 'passed' for what a pass said about itself -- and of
# ('artifact', dict) for what it left behind to be looked at. Set by
# 'partcad.qual.report', which is what the IDE's Qualification tabs are drawn from; a
# check run any other way is collected by nobody. Like '_reasons', it notes only
# what the check says about that shape, not about the objects it tests on the
# way.
_report: contextvars.ContextVar = contextvars.ContextVar("partcad.qual.report", default=None)

# The five verdicts what a check said on the way to its boolean one is read as:
# by 'partcad.qual.report' for the IDE's Qualification tabs, and by
# 'partcad.qual.receipt' for the file a run leaves -- here, beside the notes
# they are read from, so that the two cannot read one run two ways.
PASSED = "passed"
FAILED = "failed"
WARNED = "warned"
SKIPPED = "skipped"
NOT_APPLICABLE = "not-applicable"

# What a check says on the way that is something it leaves for whoever listens,
# and no word on its verdict: an object to look at, a tool's report, and what
# the 'requirements' check found of each feature ('partcad.qual.receipt').
LEFT_BEHIND = ("artifact", "report", "features")


def status_of_levels(verdict: bool, levels) -> str:
    """The verdict of a check from its boolean one and the levels of what it said on the way."""
    if not verdict:
        # Anything but a pass is a failure, as it is to `pc qual test`, which
        # takes 'all()' of the verdicts.
        return FAILED
    if "skipped" in levels:
        return SKIPPED
    if "warning" in levels:
        return WARNED
    if "not-applicable" in levels:
        return NOT_APPLICABLE
    return PASSED


def status_of(verdict: bool, notes: list) -> str:
    """The verdict of a check that gave 'verdict' and said 'notes' on the way, as (level, said) of '_report'."""
    return status_of_levels(verdict, {level for level, _said in notes if level not in LEFT_BEHIND})


# Whether what a check says is kept from the log: set while a check works out
# the verdict of another it depends on (see 'Qualification.verdict_of'). That
# check is not one this run reports, unless it asked for it as well and reports
# it there, so what it says reaches the reader once, in the words of the check
# that depended on it. Still noted for a report and kept with its verdict.
_quiet: contextvars.ContextVar = contextvars.ContextVar("partcad.qual.quiet", default=False)

# The checks being worked out for the ones that depend on them, as (name, shape),
# so that two checks depending on each other fail rather than wait for ever.
_depending: contextvars.ContextVar = contextvars.ContextVar("partcad.qual.depending", default=())


class NoTestHash(Exception):
    """What a check reads beyond the object cannot be told, so its verdict can be compared with no other.

    Raised by 'Qualification.cache_key_suffix': a simulation whose scene does
    not resolve, a plugin that is not there. The check has no hash then, and its
    verdict is not remembered (see 'Qualification.identity_async').
    """


class Runs:
    """What an object's checks have asked its solvers and engines, and were answered: each question asked once.

    Two of them may need one run of one scenario: its kind's own check, and
    'requirements' for each feature the scenario is to ensure. The second to ask
    waits for the first and is given its answer, or what it raised -- also where
    the answer has no key to be kept under in any cache. One for each object a
    run asks its checks of, handed to them all on 'test_ctx'
    ('Qualification.RUNS'), and gone with them.
    """

    def __init__(self):
        self._asked: dict = {}

    async def once(self, key, ask: typing.Callable[[], typing.Awaitable]):
        """What 'ask' answers, or raises, asked the first time and remembered for the rest."""
        entry = self._asked.setdefault(key, {"lock": asyncio.Lock()})
        async with entry["lock"]:
            if "answer" not in entry and "raised" not in entry:
                try:
                    entry["answer"] = await ask()
                except Exception as e:  # pylint: disable=broad-except
                    entry["raised"] = e
        if "raised" in entry:
            raise entry["raised"]
        return entry["answer"]

    def answer(self, key):
        """What 'key' was answered with; None where it was not asked, or raised."""
        return self._asked.get(key, {}).get("answer")


class DependencyCycle(RuntimeError):
    """Two checks that depend on each other: a defect in the checks, and in no object they are asked about.

    Every object would meet it, so it is not one object's check failing (see
    'Qualification.test_cached'), and it ends the run, as it always did. It
    reaches the top without a verdict, so none built on it is kept.
    """


def implementation_key(ctx: "Context", section: str, format_name: str, opts: dict, options_project) -> str:
    """The code that answers for 'opts' -- the plugin's a check runs -- and what it is given to run on, as text.

    'opts' and 'options_project' are what the shape's own lookup came to
    ('Shape._output_getopts'): the package whose script it is may be another
    than the one that was named, which only tunes it.
    """
    from .. import output

    writer = opts.get("package") or options_project.name
    project = options_project if writer == options_project.name else ctx.get_project(writer)
    implementation = output.Implementation(section, format_name, opts, project=project)
    return "%s;%s" % (implementation.source_cache_key(), implementation.environment_cache_key())


def semaphore_wrapper(f):
    async def wrapper(*args, **kwargs):
        return await _gate.run(Qualification.MAX_CONCURRENT_TESTS, f, *args, **kwargs)

    return wrapper


class Qualification(ABC):
    # TODO(clairbee): move the constants to the global scope
    # TODO(clairbee): add the concept of a "skipped" test (introduce the enum type TestResult or find existing python types)
    TEST_FAILED = False
    TEST_PASSED = True
    # How many checks run at once, where a test of them says; None is what the
    # process's configuration says ('concurrency.default_limit').
    MAX_CONCURRENT_TESTS: typing.Optional[int] = None

    # A key a test may set on its 'test_ctx' to say "this verdict is about the
    # machine, not about the shape -- do not remember it".
    #
    # The cache key is built from what the *question* is: the shape's hash, and
    # whatever 'cache_key_suffix()' adds. Nothing in it describes the machine the
    # answer was reached on, and it could not: a test cannot know what its
    # implementation needs installed. So a verdict that turned on something
    # external -- a solver that is not here -- would otherwise be cached under a
    # key that installing the solver does not change, and the pass would survive
    # the reason for it going away. See 'CaeTest.test()', which is the one test
    # that can reach that state.
    NOT_CACHEABLE = "not_cacheable"

    # A list a caller puts on 'test_ctx' to learn which of the verdicts it asked
    # for were not kept ('NOT_CACHEABLE'): an assembly's walk, whose verdict is
    # reached from them and so is not kept either. A list, because every check
    # works on a copy of 'test_ctx' of its own ('test_cached',
    # 'test_log_wrapper') and a copy shares it, where a flag set on the copy
    # never reaches whoever made it.
    NOT_KEPT = "not_kept"

    # A key the caller sets on 'test_ctx' to say the object was asked about on
    # its own, by name -- 'pc qual test <object>' -- rather than reached by walking a
    # package or a tree of them. Most checks give the same verdict either way;
    # one that does not reads this (see 'SimTest', where a claim with no
    # condition to check is a skip in a walk and a failure when asked about).
    # A verdict that turns on it must not be cached, since the cache key does
    # not carry it.
    NAMED = "named"

    # The object whose Build vs Buy choices apply, by its full name, where a
    # check reaches what that object is made of: 'test_ctx' says it, and the
    # object asked about is its own otherwise.
    BVB_ROOT = "bvb_root"

    # A key the caller sets on 'test_ctx' to carry '--fast-only': a scenario that
    # says its run is slow ('timeout:') is passed over, as an assembly that says so
    # of itself is by whoever walks the package ('partcad.fast_only').
    FAST_ONLY = "fast_only"

    # A key the caller sets on 'test_ctx' to carry '--impl-param': the
    # parameters of the analysis implementations for this run, by name as
    # written ('[<analysis>.]<name>' -> value). Read by the analysis checks
    # ('partcad.qual.basic.cae'), which fold it into their cache key.
    IMPL_PARAMS = "impl_params"

    # The key 'test_ctx' carries the run's answers under, for the checks of one
    # object to share ('Runs', 'of_one_object').
    RUNS = "runs"

    # A key 'ManufacturabilityTest' sets on 'test_ctx' as it tests what another
    # object is made of - an assembly's parts and the sub-assemblies it orders
    # assembled, a part's stock - to hold that object to being made whatever
    # its own 'manufacturable:' says. It is part of the verdict's key wherever
    # it can change the verdict (see 'test_cached()').
    FORCE_MANUFACTURING = "force_manufacturing"

    # The version of the check itself: what it asks and how it decides, in this
    # release's code. Raise it whenever an unchanged object may get another
    # verdict than it got before. It is in the test's hash ('identity_async'),
    # so every verdict of the version before is reached again rather than read
    # back, and a qualification receipt says it beside each verdict. What the
    # wrappers and the plugins do has versions of its own ('WRAPPERS' below, and
    # 'PluginQualification'), which are in the hash too.
    VERSION: int = 1

    # The keys of an object's declaration this check reads that are not what the
    # object is, and so not in its hash ('shape._NON_GEOMETRIC_CONFIG_KEYS'):
    # who sells it, what it is made of. They are in the test's hash as they are
    # written. 'qual:' is not named here: a check's own parameters always are.
    READS: tuple[str, ...] = ()

    # The wrappers this test runs in a sandbox to reach its verdict, by the name
    # 'wrapper.get()' takes. The version each reports is part of the verdict's
    # key, so raising it has every verdict it reached reached again (see
    # 'code_version'); 'tests/partcad/unit/test_code_version.py' holds every
    # test that runs one to naming it.
    WRAPPERS: tuple[str, ...] = ()

    # What this qualification produces, and so how it is presented: one of
    # 'partcad.qual.config.SUBTYPES'. Set by the four subclasses below; a check
    # is one of them, never this class directly.
    SUBTYPE: str = BASIC

    # The kinds of object this check is asked of as they are really made: a
    # printed part as the printer it is printed on makes it, where the run says
    # which that is ('partcad.printers'), and an assembly with the parts in it
    # so. A part, for most: what an assembly is checked for is how it is put
    # together, which the printer of its parts has no say in, and only an
    # analysis is worked out from what they come out as.
    AS_MADE: tuple[str, ...] = ("part",)

    # Whether what 'info()' says is kept with the verdict, and said again when it
    # is read back (see '_replay_async'). Off for a note about one run -- what a
    # check could not reach this time -- and on for a check whose answer is the
    # note: 'print-time', whose pass is how long the print takes, and which read
    # back from the cache as a bare pass would have said nothing at all.
    KEEP_INFO: bool = False

    def __init__(self, name: str) -> None:
        self.name = name

    @classmethod
    def of_one_object(cls, test_ctx: typing.Optional[dict] = None) -> dict:
        """'test_ctx' as it is handed to every check of one object: with a 'Runs' of their own for them to share."""
        return {**(test_ctx or {}), cls.RUNS: Runs()}

    @property
    def recorded_name(self) -> str:
        """What the check is in its own hash and in a receipt ('partcad.qual.config.recorded_name')."""
        return qual_config.recorded_name(self.name, self.SUBTYPE)

    def params(self, shape: "Shape") -> dict:
        """The parameters this check is given for 'shape': '<object>.qual.<subtype>.<name>'.

        Every key of that mapping is one parameter, as the object declares it.
        Empty when the object declares none, which is every check's ordinary
        case: a built-in check has a default for each of its parameters.
        """
        return qual_config.params(shape, self.SUBTYPE, self.name)

    def doc(self) -> typing.Optional[dict]:
        """What this check is, as the IDE draws it beside the verdict (see 'partcad.qual.catalog')."""
        from . import catalog

        return catalog.describe(self.name)

    async def cache_key_suffix(self, ctx: "Context", shape: "Shape") -> str:
        """What this test's result depends on beyond the shape's hash, as text.

        A shape's hash covers what the shape is - what it is built from, and how
        and from what it is manufactured - and a test may read more than that.
        Whatever it reads has to reach the test's hash ('identity_async'), or the
        answer to a question the user has just changed comes back from the run
        before the change.

        Empty for a test whose answer is a property of the shape alone, or reads
        nothing else but its own parameters and the keys it names in 'READS',
        which are in the hash already; see 'ManufacturabilityTest' for one that
        reads more. Raises 'NoTestHash' where what it reads cannot be told.

        Asynchronous because what a test reads is not always text in the
        declaration in front of it: a verdict about *another* object depends on
        that object's own hash, and a shape has none until the files it is built
        from are on disk (see 'Shape.get_hash_async').
        """
        return ""

    async def as_made_async(self, ctx, shape, test_ctx: typing.Optional[dict] = None):
        """'shape' as this check is asked of it: as it is really made, or as it is declared (see 'AS_MADE')."""
        if getattr(shape, "kind", None) not in self.AS_MADE:
            return shape
        from .. import printers

        return await printers.as_made_async(ctx, shape, (test_ctx or {}).get(self.BVB_ROOT))

    async def printed_async(self, ctx, shape, test_ctx: typing.Optional[dict] = None) -> typing.Optional[dict]:
        """What the verdict on 'shape', as it is made ('as_made_async'), is printed on: see 'printers.printed_said'.

        More than that of a check that takes in the checks of what the object is
        made of ('ManufacturabilityTest').
        """
        from .. import printers

        return printers.printed_said(shape)

    async def implementation_async(self, ctx: "Context", shape: "Shape") -> dict:
        """What decides the verdict, as a receipt says it: '{'version': N}' for a built-in check (see 'VERSION').

        A check a plugin supplies says the plugin's hash instead ('PluginQualification').
        """
        return {"version": self.VERSION}

    async def identity_async(self, ctx: "Context", shape: "Shape", test_ctx: typing.Optional[dict] = None) -> dict:
        """What this check is as it is asked of 'shape': 'implementation_async', and 'hash', the test's hash.

        The hash is of everything the verdict turns on but the shape itself,
        which has a hash of its own ('Shape.get_hash_async'): which check it is
        and its version, or its plugin; the versions of the wrappers it runs; the
        parameters the object declares for it; what else it reads of the
        declaration ('READS', 'cache_key_suffix'), whether the object is to be
        made among it; and what this run was given ('cache_key_context').

        The two hashes together are what a verdict is a verdict on. Neither
        moved, it stands: that is what the tests cache keeps it under, and what
        a qualification receipt records beside it. 'hash' is None where what the
        check reads cannot be told, and nothing can be compared then.
        """
        from ..shape_config import final_config

        test_ctx = test_ctx or {}
        said = {"version": self.VERSION}
        try:
            # What it is printed on is no more what the object is than who sells
            # it: the object's hash is of the part as it is declared, the same on
            # every machine, and this one says what it was looked at as.
            shape = await self.as_made_async(ctx, shape, test_ctx)
            printed = await self.printed_async(ctx, shape, test_ctx)
            said = await self.implementation_async(ctx, shape)
            config = final_config(shape)
            config = config if isinstance(config, dict) else {}
            manufacturable = bool(getattr(shape, "is_manufacturable", True))
            described = {
                "test": self.recorded_name,
                "implementation": said,
                "wrappers": code_version.wrappers_key(self.WRAPPERS),
                "params": self.params(shape),
                "declared": {key: config[key] for key in self.READS if config.get(key) is not None},
                # The manufacturability tests depend on it, and it is not part
                # of the shape's hash: flipping it has to ask again.
                "manufacturable": manufacturable,
                "inputs": await self.cache_key_suffix(ctx, shape),
                "given": self.cache_key_context(test_ctx),
            }
            if printed is not None:
                said = {**said, "printer": printed["printer"]}
                described["printed"] = printed
            if not manufacturable:
                # And, for an object that says it is not to be made, whether it
                # is being held to being made all the same. The same object
                # asked the same question answers differently then - "not
                # applicable" on its own, "cannot be purchased or manufactured"
                # as a part of a manufacturable assembly - and under one hash
                # the check that ran first answered for both: the assembly
                # passed on its part's own "not applicable", or the part failed
                # its own run with the assembly's failure, depending on which of
                # the two a package-wide 'pc qual test' reached first.
                #
                # Nothing is added for an object that is to be made, which
                # answers the same either way, so an assembly's walk still reads
                # the verdicts the package's own run left for its parts.
                # ('SimTest' says nothing in such a walk at all, and does not
                # ask the cache then.) Read as 'ManufacturabilityTest' reads it:
                # present.
                described["forced"] = self.FORCE_MANUFACTURING in test_ctx
        except Exception as e:  # pylint: disable=broad-except
            # Not this method's to report: the check meets the same failure as
            # it runs, and says so in its own words.
            pc_logging.debug("%s: '%s' has no hash: %s" % (getattr(shape, "name", None), self.name, e))
            return {**said, "hash": None}
        text = json.dumps(described, sort_keys=True, default=str)
        return {**said, "hash": hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]}

    def cache_key_loaded(self, ctx: "Context", shape: "Shape") -> str:
        """What else a remembered verdict is kept under: what this context happens to have loaded.

        '' by default. Not in the test's hash, which is the same wherever it is
        worked out: this is for a verdict that turns on which packages are
        loaded (see 'ManufacturabilityTest').
        """
        return ""

    @classmethod
    def impl_params_key(cls, test_ctx: dict) -> str:
        """'--impl-param' (see 'IMPL_PARAMS') as a cache-key suffix, or '' when the run gives none.

        For a check whose verdict takes in the analysis checks of something
        else -- what an assembly is made of -- and so turns on all of them.
        """
        values = (test_ctx or {}).get(cls.IMPL_PARAMS)
        if not values:
            return ""
        text = json.dumps(values, sort_keys=True, default=str)
        return ".impl_params=" + hashlib.sha256(text.encode()).hexdigest()[:16]

    def cache_key_context(self, test_ctx: dict) -> str:
        """What this test reads from 'test_ctx' that changes its verdict, folded into the test's hash.

        '' by default: most tests answer the same however they were reached. One
        whose verdict turns on what the caller hands down - the suppliers an
        assembly buys what it is made of from, say - says so here, or the
        verdict reached for one caller is read back for another (see
        'ManufacturabilityTest.cache_key_context()').
        """
        return ""

    async def _cache_key_async(self, ctx: "Context", shape: "Shape", test_ctx: dict) -> typing.Optional[str]:
        """What the verdict on 'shape' is kept under, beside the shape's own hash; None for one that is not kept."""
        is_cacheable = shape.get_cacheable()
        if is_cacheable:
            # Prepared before the key below is read, because what the shape is
            # keyed on is not all known until then: an assembly's key takes in
            # the keys of what it links to, a compound's the key of the assembly
            # it flattens, a part's the file a 'fileFrom' or a plugin fetches -
            # all of it added by 'prepare_async()', which used to run only once
            # 'test()' built the shape. By then the key had been read, so the
            # verdict was remembered under one that covered none of it: every
            # assembly a package-wide 'pc qual test' reached logged "Hash update after
            # being used", and a check answered without building the shape kept
            # its pass after a part the assembly links to had changed.
            #
            # Waiting, because every check of this shape asks at once, and only
            # the first of them prepares it; the rest would otherwise read the
            # key while that is still under way. And 'get_cacheable()' is asked
            # again once it is done: preparing can find that the shape cannot be
            # cached at all, because something it links to is not.
            try:
                await shape.prepare_async(wait=True)
            except Exception:  # pylint: disable=broad-except
                # Not this method's to report: 'test()' builds the shape, meets
                # the same failure and says so in the check's own words. What it
                # does mean is that there is no key to remember a verdict under.
                is_cacheable = False
            else:
                is_cacheable = shape.get_cacheable()
        if is_cacheable:
            # The verdict is kept under the shape's hash and the test's: the
            # two a receipt records it with (see 'identity_async').
            identity = await self.identity_async(ctx, shape, test_ctx)
            is_cacheable = identity["hash"] is not None
        if not is_cacheable:
            return None
        loaded = self.cache_key_loaded(ctx, shape)
        return f"test.{self.recorded_name}.record={RECORD_VERSION}.hash={identity['hash']}{loaded}"

    @staticmethod
    async def _kept_async(ctx: "Context", shape: "Shape", cache_key: typing.Optional[str]) -> typing.Optional[bytes]:
        """The verdict kept under 'cache_key', as '_record' wrote it; None where there is none."""
        if cache_key is None:
            return None
        found = (await ctx.cache_tests.read_data_async(shape.hash, [cache_key])).get(cache_key)
        return bytes(found) if found else None

    @semaphore_wrapper
    async def test_cached(
        self, tests_to_run: list["Qualification"], ctx: "Context", shape: "Shape", test_ctx: dict = {}
    ) -> bool:
        # Copied, because 'test()' may set 'NOT_CACHEABLE' on it below and the
        # default argument is a single dict shared by every call that omits one.
        test_ctx = dict(test_ctx)

        try:
            made = await self.as_made_async(ctx, shape, test_ctx)
        except Exception as e:  # pylint: disable=broad-except
            # Which printer it is printed on cannot be told, or that printer
            # cannot be read: a verdict on the part as somebody else would print
            # it is not an answer. Nor is one to keep, by whoever asked either.
            not_kept = test_ctx.get(self.NOT_KEPT)
            if isinstance(not_kept, list):
                not_kept.append(f"{shape.project_name}:{shape.name}")
            return self.failed(shape, "%s", e)
        if made is shape:
            return await self._test_cached(tests_to_run, ctx, shape, test_ctx)
        # What it says of the object as it is made is said of the object.
        listening = _report.get()
        if listening is None or listening[0] is not self or listening[1] is not shape:
            return await self._test_cached(tests_to_run, ctx, made, test_ctx)
        token = _report.set((self, made, listening[2]))
        try:
            return await self._test_cached(tests_to_run, ctx, made, test_ctx)
        finally:
            _report.reset(token)

    async def _test_cached(self, tests_to_run: list["Qualification"], ctx, shape, test_ctx: dict) -> bool:
        """'test_cached', of the object as this check is asked of it. 'test_ctx' is this call's own."""
        cache_key = await self._cache_key_async(ctx, shape, test_ctx)
        kept = await self._kept_async(ctx, shape, cache_key)
        if kept is not None:
            return await self._replay_async(ctx, shape, kept)

        token = _reasons.set((self, shape, []))
        try:
            try:
                result = await self.test(tests_to_run, ctx, shape, test_ctx)
            except DependencyCycle:
                raise
            except Exception as e:  # pylint: disable=broad-except
                # A check that raised is that check failing for that object,
                # and nothing more. Raised, it ends every check still running
                # beside it: a package-wide run gathers them all at once, so
                # one model site refusing one file used to fail 'pc qual test
                # -r' over every example. Not kept, because what raised may not
                # raise again. An interruption is a 'BaseException', and is not
                # caught here: a cancelled run still stops.
                test_ctx[self.NOT_CACHEABLE] = True
                result = self.failed(shape, "the check could not be run: %s" % e)
            reasons = _reasons.get()[2]
        finally:
            _reasons.reset(token)

        if cache_key is not None and not test_ctx.get(self.NOT_CACHEABLE):
            await ctx.cache_tests.write_data_async(shape.hash, {cache_key: self._record(result, reasons)})
        if test_ctx.get(self.NOT_CACHEABLE):
            # Said to whoever asked, through the copies (see 'NOT_KEPT').
            not_kept = test_ctx.get(self.NOT_KEPT)
            if isinstance(not_kept, list):
                not_kept.append(f"{shape.project_name}:{shape.name}")
        return result

    @classmethod
    def _record(cls, result: bool, reasons: list) -> bytes:
        """A verdict as it is stored: one byte, and for a failure the reasons after it.

        The first byte is the verdict and is all a pass is, which is every entry
        this cache held before reasons were kept -- so an old entry reads back
        exactly as it always did. A failure carries what 'failed()' said while
        it was reached, as JSON, so that reading it back can say *why* rather
        than only that it failed: a cached failure used to print "Failed test
        result loaded from cache", which is the one thing its reader already
        knew. Test entries are outside every tier's size window (see
        'cache_backend.SIZED_KEYS'), so the longer entry is stored like the
        short one.
        """
        if result == cls.TEST_PASSED:
            # A pass is one byte, unless it left something behind to be read --
            # a report of an 'other' check, which is what such a check is for
            # whatever its verdict, the pieces a finding points at, the finding
            # itself where it is said as a warning ('warned'), that there was
            # nothing to ask ('not_applicable'), or what each scenario of an
            # analysis came to ('ImplementationTest'). What a failure said in
            # words is a failure's alone.
            kept = [reason for reason in reasons if isinstance(reason, dict)]
            if not kept:
                return bytes([result])
            reasons = kept
        elif not reasons:
            return bytes([result])
        payload = json.dumps(reasons).encode("utf-8")
        if len(payload) > _MAX_REASONS_BYTES:
            # The artifacts are kept whole, and first: each is a few names, and
            # a verdict read back without them has lost what it pointed at.
            artifacts = [reason for reason in reasons if isinstance(reason, dict)][:16]
            said = [reason[:1024] for reason in reasons if isinstance(reason, str)][:16]
            payload = json.dumps(artifacts + said).encode("utf-8")
        return bytes([result]) + payload

    @staticmethod
    def _entries(cached: bytes) -> list:
        """What '_record' kept with a verdict: sentences, and what it left behind as mappings."""
        if len(cached) <= 1:
            return []
        try:
            return list(json.loads(cached[1:].decode("utf-8")))
        except Exception:  # pylint: disable=broad-except
            # Not ours to interpret: the verdict still stands, and whoever
            # reads it says less than it could rather than nothing.
            return []

    async def _replay_async(self, ctx: "Context", shape: "Shape", cached: bytes) -> bool:
        """A stored verdict, read back and said again, with what it left behind."""
        result = bool(cached[0])
        entries = self._entries(cached)
        if result == self.TEST_PASSED and len(cached) > 1 and not entries:
            return self.failed(shape, "Invalid cached data")
        reasons = [str(entry) for entry in entries if not isinstance(entry, dict)]
        if result != self.TEST_PASSED:
            if not reasons:
                # An entry written before reasons were kept, or a failure that
                # said nothing in the check's own name.
                self.failed(shape, "Failed test result loaded from cache")
            for reason in reasons:
                self.failed(
                    shape, "%s (remembered from an earlier run; 'pc --cache-bypass qual test' checks again)", reason
                )
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            warning = entry.get("warning")
            if isinstance(warning, str) and warning:
                self.warned(
                    shape, "%s (remembered from an earlier run; 'pc --cache-bypass qual test' checks again)", warning
                )
            note = entry.get("info")
            if isinstance(note, str) and note:
                self.info(shape, "%s", note)
            if "not-applicable" in entry:
                why = entry.get("not-applicable")
                self.not_applicable(shape, why if isinstance(why, str) and why else None)
            artifact = entry.get("artifact")
            if isinstance(artifact, dict) and await self.restore_artifact_async(ctx, shape, artifact):
                self.artifact(shape, artifact)
            report = entry.get("report")
            if isinstance(report, dict):
                self.report(shape, report)
        return result

    async def restore_artifact_async(self, ctx: "Context", shape, artifact: dict) -> bool:
        """Make an artifact a cached verdict names showable again, in this context.

        What a check leaves behind is usually an object it made rather than one
        a package declares (see 'artifact()'), so a verdict read back in a
        context that has never run the check names something that is not there
        yet. A check that leaves such things behind puts them back here, and
        says whether it could: an artifact that cannot be shown is not offered.
        """
        return True

    @abstractmethod
    async def test(self, tests_to_run: list["Qualification"], ctx: "Context", shape, test_ctx: dict = {}) -> bool:
        raise NotImplementedError("This method should be overridden")

    def dependency(self, name: str, tests_to_run: list["Qualification"]) -> "Qualification":
        """The check called 'name', which this one depends on: the one this run has, or the built-in one.

        A check depends on another when its verdict on an object turns on the
        other's verdict on the same object - a part that names no stock is cut
        from the manufacturer's own, and whether it is cut at all is what the
        'manufacturability' check finds (see 'manufacturability_bought').
        Asked whether or not the run asked for it: '-f' says which verdicts to
        report, not which questions it takes to reach them.
        """
        from .registry import builtin

        for test in list(tests_to_run or []) + builtin():
            if test.name == name:
                return test
        raise ValueError("%s depends on the check '%s', which there is not" % (self.name, name))

    async def verdict_of(
        self,
        dependency: "Qualification",
        tests_to_run: list["Qualification"],
        ctx: "Context",
        shape: "Shape",
        test_ctx: dict,
    ) -> tuple[bool, list]:
        """The verdict of 'dependency' on 'shape', worked out for this check, and what it said, as (level, text).

        Through its cache like any verdict, and quietly: it is reported by this
        check, in its own words, and by itself only where the run asked for it
        too. 'level' is what 'partcad.qual.report' collects: 'error', 'warning',
        'info', 'passed', 'skipped' or 'not-applicable'.
        """
        key = (dependency.name, id(shape))
        chain = _depending.get()
        if key in chain:
            raise DependencyCycle(
                "%s and %s depend on each other for %s:%s"
                % (self.name, dependency.name, shape.project_name, shape.name)
            )
        own_ctx = dict(test_ctx)
        # Its own to decide: whether this check's verdict can be kept is not
        # whether the one it depends on can.
        own_ctx.pop(self.NOT_CACHEABLE, None)
        own_ctx.pop("log_wrapper", None)
        notes = []
        tokens = (
            _quiet.set(True),
            _report.set((dependency, shape, notes)),
            _depending.set(chain + (key,)),
        )
        try:
            verdict = await dependency.test_cached(tests_to_run, ctx, shape, own_ctx)
        finally:
            _depending.reset(tokens[2])
            _report.reset(tokens[1])
            _quiet.reset(tokens[0])
        return verdict, notes

    async def test_log_wrapper(
        self, tests_to_run: list["Qualification"], ctx: "Context", shape: "Shape", test_ctx: dict = {}
    ) -> bool:
        test_ctx = copy.copy(test_ctx)
        test_ctx["log_wrapper"] = True
        action_name = (
            shape.project_name
            if "action_prefix" not in test_ctx
            else f"{test_ctx['action_prefix']}:{shape.project_name}"
        )
        with pc_logging.Action("Qual", action_name, shape.name, self.name):
            return await self.test_cached(tests_to_run, ctx, shape, test_ctx)

    def _log_message_prepare(self, *args) -> str:
        if args:
            message = args[0] % args[1:] if args[1:] else args[0]
            message = f": {message}"
        else:
            message = ""
        return message

    def debug(self, shape: "Shape", *args) -> None:
        """This methods works like logging.debug() but prepends the message with the test name and the shape name."""
        message = self._log_message_prepare(*args)
        pc_logging.debug(f"Qualification: {shape.project_name}:{shape.name}: {self.name}{message}")

    def info(self, shape: "Shape", *args) -> None:
        """Like logging.info(), prefixed with the test name and the shape name.

        For what a reader of the result has to know in order to read it: a
        check that could only be applied to part of what it was given says so
        here, so that a pass is not mistaken for a clean bill of health.
        """
        message = self._log_message_prepare(*args)
        if not _quiet.get():
            pc_logging.info(f"Qualification: {shape.project_name}:{shape.name}: {self.name}{message}")
        self._note(shape, "info", message)
        collecting = _reasons.get()
        if self.KEEP_INFO and collecting is not None and collecting[0] is self and collecting[1] is shape and message:
            collecting[2].append({"info": message[2:]})

    def warned(self, shape: "Shape", *args) -> bool:
        """What the check found, as a finding that does not fail the run.

        Two kinds of check say this. One that would fail an object to be made,
        on an object nobody is going to make: an object that says
        'manufacturable: false' is a record of something - an import kept as it
        arrived, a model of a part somebody else makes - and holding it to what
        a thing being built is held to would mean either editing it until the
        checks are happy, which destroys the record, or turning the checks off,
        which loses the finding. Said out loud and not fatal keeps both.

        And one whose findings are cautions rather than faults on any object -
        'defects', which shows the pieces of a part the kernel will not certify,
        on parts that are very often fine to use. Said the same way, for the
        same reason: a red build over them would say something untrue.
        """
        message = self._log_message_prepare(*args)
        if not _quiet.get():
            pc_logging.warning(f"Qualification: {shape.project_name}:{shape.name}: {self.name}{message}")
        self._note(shape, "warning", message)
        # Kept with the verdict, a pass as it is, and said again when it is read
        # back (see '_replay_async'): the finding is the point of such a check,
        # and a remembered pass that kept only the pieces it pointed at read as
        # a clean one.
        collecting = _reasons.get()
        if collecting is not None and collecting[0] is self and collecting[1] is shape and message:
            collecting[2].append({"warning": message[2:]})
        return self.TEST_PASSED

    def failed(self, shape: "Shape", *args) -> bool:
        """This methods works like logging.error() but prepends the message with the test name and the shape name.

        What it says is also kept with the verdict being worked out, when this
        check is working one out for this shape (see 'test_cached()'), so that
        a failure read back from the cache can say it again.
        """
        message = self._log_message_prepare(*args)
        if _quiet.get():
            pc_logging.debug(f"Qualification failed: {shape.project_name}:{shape.name}: {self.name}{message}")
        else:
            pc_logging.error(f"Qualification failed: {shape.project_name}:{shape.name}: {self.name}{message}")
        self._note(shape, "error", message)
        collecting = _reasons.get()
        if collecting is not None and collecting[0] is self and collecting[1] is shape and message:
            # Without the ": " '_log_message_prepare' puts in front of it.
            collecting[2].append(message[2:])
        return self.TEST_FAILED

    def passed(self, shape: "Shape", *args) -> bool:
        """This methods works like logging.error() but prepends the message with the test name and the shape name."""
        message = self._log_message_prepare(*args)
        pc_logging.debug(f"Qualification passed: {shape.project_name}:{shape.name}: {self.name}{message}")
        self._note(shape, "passed", message)
        return self.TEST_PASSED

    def skipped(self, shape: "Shape", *args) -> bool:
        """Not asked here, and saying so out loud.

        There is no third verdict to return -- see the TODO above -- so this is
        a pass, and the whole of what distinguishes it is the line it writes.
        That line is a `WARNING` rather than an `INFO` on purpose: a skip is a
        question nobody answered, and the run it happens in reports success. A
        reader scrolling past `INFO` would be told a package passed on a machine
        where a third of it never ran.

        It is not an `ERROR`, though, and the difference is whether anything
        could have been asked. A `WARNING` says the machine is not equipped;
        `failed()` says the implementation was equipped and did not deliver. Only
        the second is a bug in something, and only the second stops the command.

        The caller sets `NOT_CACHEABLE` alongside this for the same reason it
        does around a failure: what makes it a skip is a property of the machine,
        and nothing that changes it changes the cache key.
        """
        message = self._log_message_prepare(*args)
        if not _quiet.get():
            pc_logging.warning(f"Qualification skipped: {shape.project_name}:{shape.name}: {self.name}{message}")
        self._note(shape, "skipped", message)
        return self.TEST_PASSED

    def not_applicable(self, shape: "Shape", *args) -> bool:
        """Nothing to ask of this object: a pass that says why it is one.

        Logged at DEBUG, as it always was -- a check that does not apply is the
        usual case and says nothing a reader of the run needs -- and noted for a
        report (see 'partcad.qual.report'), which shows it as "not applicable"
        rather than as a pass the object did nothing to earn.
        """
        if args and args[0] is None:
            # 'inapplicable()' had no reason to give: say nothing rather than "None".
            args = ()
        message = self._log_message_prepare(*args)
        pc_logging.debug(f"Qualification: {shape.project_name}:{shape.name}: {self.name}: Not applicable{message}")
        self._note(shape, "not-applicable", message)
        # Kept with the verdict, and said again when it is read back (see
        # '_replay_async'), for the reason a warning is: a pass kept as one
        # byte is read back as a pass the object did something to earn.
        collecting = _reasons.get()
        if collecting is not None and collecting[0] is self and collecting[1] is shape:
            collecting[2].append({"not-applicable": message[2:] if message.startswith(": ") else message})
        return self.TEST_PASSED

    def inapplicable(self, shape: "Shape"):
        """Why this check has nothing to ask of 'shape', or None when it applies.

        Answered from what the object *is* and what it declares, without
        building or measuring anything and without the cache: what a report
        asks before deciding whether to run the check at all, so that a check
        that does not apply is shown as such even where an earlier run left a
        pass for it in the cache. A check whose 'test()' begins by asking the
        same question asks it here, so that the two cannot disagree.
        """
        return None

    def _leave(self, shape: "Shape", entry: dict) -> None:
        """Have 'entry' kept with the verdict being worked out, when this check is working one out for 'shape'."""
        collecting = _reasons.get()
        if collecting is not None and collecting[0] is self and collecting[1] is shape:
            collecting[2].append(entry)

    def artifact(self, shape: "Shape", artifact: dict) -> None:
        """Leave something behind for whoever reads the verdict to look at.

        An object PartCAD can show -- {'kind', 'package', 'name', 'title',
        'desc'} -- such as the assembly the interference check puts together of
        two parts that overlap and what they share (see 'qual/topology/interference.py').
        Noted for a report, and kept with a failure in the cache like what it
        said, so that a verdict read back from there still has it.
        """
        self._note(shape, "artifact", artifact)
        collecting = _reasons.get()
        if collecting is not None and collecting[0] is self and collecting[1] is shape:
            collecting[2].append({"artifact": artifact})

    def report(self, shape: "Shape", report: dict) -> None:
        """Leave a report of an external tool's own behind, for whoever reads the verdict.

        What an 'other' qualification produces beside its verdict: a table of
        what the tool found, in the tool's own words -- see 'OtherQualification'
        for its shape. Noted for a report and kept with the verdict in the cache,
        a pass included, since it is the point of asking such a tool at all.
        """
        self._note(shape, "report", report)
        collecting = _reasons.get()
        if collecting is not None and collecting[0] is self and collecting[1] is shape:
            collecting[2].append({"report": report})

    def _note(self, shape: "Shape", level: str, message) -> None:
        """Hand what was said to the report collecting for this check and this shape, if one is."""
        collecting = _report.get()
        if collecting is None or collecting[0] is not self or collecting[1] is not shape:
            return
        if isinstance(message, str):
            # Without the ": " '_log_message_prepare' puts in front of it.
            message = message[2:] if message.startswith(": ") else message
        collecting[2].append((level, message))


class BasicQualification(Qualification):
    """A check whose findings are words: a verdict, and what was said about it.

    Every check 'pc qual test' ran before qualifications had subtypes is one of
    these, but for the ones that point at geometry (see 'TopologyQualification').
    """

    SUBTYPE = BASIC


class TopologyQualification(Qualification):
    """A check whose failure is about where something is on the object.

    It says what it found like any check, and leaves behind the geometry the
    finding is about -- an object PartCAD can show, through 'artifact()' -- with
    a 'focus' naming the part of it that is the finding: the volumes two parts
    share, the faces and edges nobody toleranced. The IDE's Topology tab shows
    that object with everything but the focus faded, which is what makes "here"
    readable at a glance. See 'partcad.qual.highlight' for how such an object is
    made from geometry a sandbox measured.
    """

    SUBTYPE = TOPOLOGY


class SimQualification(Qualification):
    """A check that runs the simulations an object declares under 'qual: sim:'.

    Its findings are runs: the state before and after, the pictures and the
    video, which the IDE's Multibody tab plays (see 'partcad.simulation').
    """

    SUBTYPE = SIM


class OtherQualification(Qualification):
    """A check whose findings are a report of an external tool's own.

    Such a tool has a vocabulary PartCAD does not -- a power budget, a bus's
    bandwidth -- so what it found is handed on as it said it, in a table the IDE's
    Other tab draws, through 'report()':

        {
          "title": "...", "summary": "...", "verdict": "...",
          "columns": [{"key": "severity", "title": "Severity"}, ...],
          "rows": [{"severity": "violation", ...}, ...],
        }

    Every key but 'rows' is optional; a row is a mapping of a column's key to
    text, and a row's 'severity' -- 'error', 'warning' or 'info', or the tool's
    own word for one -- is what it is marked with.
    """

    SUBTYPE = OTHER
