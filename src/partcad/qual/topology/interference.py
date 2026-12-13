#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

from ...assembly import Assembly
from ..qualification import Qualification, TopologyQualification
from . import assembly_plan, interference_artifact

# The floor that separates a boolean's arithmetic noise from a real overlap.
# Two touching surfaces should answer zero and answer a sliver instead; this is
# above that and far below anything anyone would call an interference.
DEFAULT_MIN_VOLUME = 0.05


class InterferenceTest(TopologyQualification):
    """Fail an assembly whose parts share space.

    The 'cad' test passes an assembly whose parts are all in the wrong place -
    it only asks whether the geometry instantiates. This asks where the parts
    ended up, which is the question an assembly is actually judged on, and the
    one nothing has been able to answer without a person looking at a render.

    The answer comes from a boolean common and the volume of what it produces.
    Bounding boxes are not enough: two boxes meeting says very little about two
    solids - a bracket around a shaft, an L around a corner, anything rotated -
    so they are used only to choose the pairs worth intersecting.

    The threshold exists to absorb arithmetic, and nothing else. Two surfaces
    that merely touch bound no volume between them, but a boolean over
    tessellated or imperfectly coincident faces answers with a sliver of a few
    thousandths of a cubic millimetre rather than with zero. The default floor
    is 0.05 mm^3: orders of magnitude below any overlap a person would call
    one, and above the noise.

    It is deliberately not a place to put anything else. An overlap that is
    meant to be there is a property of the joint between those two parts, and is
    read from that joint.

    Every one of them is read from the joint, and none is declared against the
    pair. Two parts have exactly one relationship - the 'connect' that joins
    them - so that is the only place a statement about the two of them can live
    and still be true when one of them moves, is renamed, or is used elsewhere.

    - an interface that declares 'selfScrew' cuts its own thread wherever it is
      used, so the two solids occupy the same space where that thread is formed;
    - a port that declares it says the same of every joint made through that
      port - a nail's point makes its own hole - which is what a connection
      naming ports alone ('withPort:', 'connectPorts:') has to go by, since it
      looks up neither interface nor their mating;
    - a mating that declares 'selfScrew' says it of the pairing, which is the
      only place it can be said when neither end knows on its own: the same
      screw cuts its own thread in a pilot hole and cuts nothing in a clearance
      one;
    - a mating that declares 'snapIn' says the pairing is made by pushing one
      past the other rather than screwing it in - a bore onto a thread it is
      not cut to match, a LEGO stud into an anti-stud. Getting past means
      passing through, and a model that holds no springs holds them
      overlapping;
    - a connection whose 'how' declares either of those says it of this joint
      alone: an ordinary screw driven into soft material cuts a thread there
      too, which is a fact about the joint and not about the screw;
    - a connection whose 'how' states a 'pushForceMin', and whose 'moveZ' is
      negative, taking the item into the other past where their ports meet,
      says the two are pressed that far into each other and held there - a
      press fit, or two parts squeezed together by what holds them - and so
      deformed from the shape they are designed as, which the overlap of their
      designed shapes stands for;
    - a connection's 'interferes' names the further items the same act of
      joining drives through, which nothing about the connection can imply: a
      bolt is connected to one part and passes through the three behind it.
      Never the part it is connected to: the joint's own two ends are what
      the five above speak for, and naming one there is warned about (see
      'assembly_plan.Plan.misdeclared').

    An overlap between two parts joined in any of those ways is expected, and
    is not reported. Every other overlap between them still is: a screw may
    bite the bracket it is driven into without also being inside the housing.

        assemblies:
          gearbox:
            qual:
              topology:
                interference:
                  minVolume: 0.01     # a tighter floor, for geometry that is exact
    """

    WRAPPERS = ("interference.py",)

    def __init__(self) -> None:
        super().__init__("interference")

    def inapplicable(self, shape):
        if not isinstance(shape, Assembly):
            return "only an assembly or a scene has parts to overlap"
        return None

    async def restore_artifact_async(self, ctx, shape, artifact: dict) -> bool:
        return await interference_artifact.restore_async(ctx, artifact)

    async def test(self, tests_to_run: list[Qualification], ctx, shape, test_ctx: dict = {}) -> bool:
        reason = self.inapplicable(shape)
        if reason is not None:
            return self.not_applicable(shape, reason)

        config = self.params(shape)

        # Worked out before the geometry is, so that the pairs the joints
        # account for are never measured. They are still filtered out of the
        # answer below: that is what decides the verdict, and it does not
        # depend on the wrapper having skipped them.
        plan = await assembly_plan.plan(ctx, shape)
        expected = plan.expected

        verdict = self.TEST_PASSED
        for problem in plan.problems:
            verdict = self.failed(shape, problem)
        for misdeclared in plan.misdeclared:
            self.warned(shape, "%s", misdeclared)

        # Every declared sub-assembly answers for its own inside, with its own
        # verdict - cached against its own hash, so asked of a sub-assembly
        # already checked it costs a lookup. Taken once per object, however
        # many times the object is placed: two sidepods are one sidepod.
        taken = set()
        for path, subassembly in plan.subassemblies:
            if id(subassembly) in taken:
                continue
            taken.add(id(subassembly))
            if not await self.test_cached(tests_to_run, ctx, subassembly, test_ctx):
                verdict = self.failed(shape, "'%s' does not pass on its own" % path)

        try:
            result = await shape.get_interference_async(
                ctx,
                min_volume=float(config.get("minVolume", DEFAULT_MIN_VOLUME)),
                min_fraction=float(config.get("minFraction", 0.0)),
                expected=sorted(expected),
                opaque=sorted(set(plan.opaque)),
                # What each pair shares, to leave behind for whoever has to
                # see where it is (see 'interference_artifact').
                keep_common=True,
            )
        except Exception as e:
            # Not a pass. An assembly that will not realize returns None below
            # and is the 'cad' test's business; reaching here instead means the
            # check itself broke, and reporting that as "no interference found"
            # is how a check comes to certify what it never looked at.
            #
            # It did: json.dumps() cannot encode the BREP bytes the envelope
            # carries, the TypeError landed here, and every assembly passed
            # without being examined. The message was at debug level, so
            # nothing said so.
            test_ctx[self.NOT_CACHEABLE] = True
            return self.failed(shape, "the interference check could not be run: %s" % e)

        if result is None:
            test_ctx[self.NOT_CACHEABLE] = True
            self.debug(shape, "The assembly produced no geometry to check")
            return verdict

        # Said out loud rather than left to be inferred from a pass. A shape
        # that is not a valid solid cannot be intersected meaningfully - an
        # inside-out one "shares" volume with parts it is nowhere near - so it
        # is left out, and an assembly built entirely from such parts is not
        # being checked at all. Whoever reads a pass should know which it was.
        # A verdict reached while some of it could not be looked at is not a
        # verdict about the assembly, and remembering it would hand back a pass
        # that was never earned - without even repeating what went unexamined,
        # since a cached result is returned before the test runs.
        indeterminate = result.get("indeterminate") or []
        unchecked = result.get("unchecked") or []
        if indeterminate or unchecked:
            test_ctx[self.NOT_CACHEABLE] = True

        if unchecked:
            shown = ", ".join(unchecked[:5]) + ("..." if len(unchecked) > 5 else "")
            self.info(
                shape,
                "%d part(s) are not valid solids and were not checked: %s" % (len(unchecked), shown),
            )

        # An assembly that says it is not manufacturable is a record of
        # something rather than something being built - an import kept as it
        # arrived, a model of what somebody else makes. It is still told what
        # it contains; it is not failed for it. See 'Qualification.warned'.
        say = self.failed if getattr(shape, "is_manufacturable", True) else self.warned

        # A pair whose boolean did not come back is not a pair that does not
        # overlap, and it fails as one that does. Passed, it made the verdict
        # depend on the machine: the same OpenCASCADE, built for another
        # platform, completes a boolean this one gives up on, so goBILDA's worm
        # failed on Windows over 10 mm^3 that Linux passed for not having
        # looked. Whatever cannot be decided is said, and fails, everywhere.
        for pair in indeterminate:
            said = say(
                shape,
                "could not decide whether '%s' and '%s' overlap: %s"
                % (pair["a"], pair["b"], pair.get("reason", "the boolean failed")),
            )
            verdict = verdict and said

        overlaps = result.get("overlaps") or []
        reported = [o for o in overlaps if not assembly_plan.is_expected(o, expected)]
        if not reported:
            return self.passed(shape) if verdict else verdict
        for overlap in reported:
            said = say(
                shape,
                "'%s' and '%s' share %.3f mm^3" % (overlap["a"], overlap["b"], overlap["volume"]),
            )
            verdict = verdict and said
            # The two parts and what they share, as an assembly to turn in the
            # Digital Thread: where the overlap is, which a volume does not say.
            artifact = await interference_artifact.make_async(ctx, shape, overlap)
            if artifact is not None:
                self.artifact(shape, artifact)
        return verdict
