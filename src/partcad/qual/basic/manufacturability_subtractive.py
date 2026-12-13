#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-01-03
#
# Licensed under Apache License, Version 2.0.
#
"""Is this part one that could be cut out of the stock it names?

`subtractive` is the method that takes material away: a router, a laser, a saw,
a drill. What it says about a part is not a property of the part's own shape --
almost any solid can be machined out of a big enough block -- but a relation
between the part and what it is made *from*. So the part may name that stock,
and this is where the relation is checked.

Two questions:

* The part is a solid, the way every manufactured part has to be. That is the
  check as it has always been.
* The stock it names strictly contains it: nothing of the part outside the
  stock, and the stock bigger than the part somewhere. Cutting can only ever
  remove material, so a part that is not a subset of its stock cannot be made
  from it however good the machine is.

`source:` is **required** of a part made here, the way `sheet_metal`'s two
fields are, and for the same reason: subtraction is defined by what it starts
from. A shape somebody arrived at is not a subtractive part -- what makes it one
is that it is what is left of a piece that existed first -- so a declaration
naming no stock has not said what the method means. A part genuinely made from
no stock is a part made some other way: bought, `additive`, or `forming`.

A stock is used only to build, so a part that is bought may leave it out (see
`manufacturability_bought`). One bought by its SKU passes: nothing of it is cut
here. One bought made to order is cut by the manufacturer from its own stock,
and may when the manufacturer would make it - the `manufacturability` check's
verdict, which this one asks for then; the part is still held to being a solid,
and there is no stock to fit it in.
"""

import hashlib

from ...part import Part
from ...part_config import PartConfiguration
from ...part_config_manufacturing import METHOD_SUBTRACTIVE
from ..qualification import BasicQualification, Qualification
from .manufacturability_bought import stock_left_out
from .manufacturability_reference import reference_key, resolve_reference

# How much of the part may lie outside its stock and still count as inside it,
# as a fraction of the part's own volume.
#
# Not zero, because the question is asked of two independently built solids and
# answered by a boolean: a part modelled to exactly the stock's outline meets it
# face to face, and what comes back from the cut is a sliver of the order of the
# modelling tolerance rather than an empty shape. A part that genuinely does not
# fit misses by a feature -- a boss, a flange, a hole in the wrong place -- and
# that is many orders of magnitude larger than this.
OUTSIDE_FRACTION = 1e-6

# What a part that is built here and names no stock is told to do.
SUBTRACTIVE_ADVICE = (
    "Name what it is cut from, or have it bought: by its SKU, or made to order from a manufacturer that cuts it "
    "from its own"
)


class ManufacturabilitySubtractiveTest(BasicQualification):
    WRAPPERS = ("manufacturability.py",)

    def __init__(self) -> None:
        super().__init__("manufacturability-subtractive")

    async def cache_key_suffix(self, ctx, shape) -> str:
        """What this test reads beyond the part itself, folded into the cache key.

        The stock, which is another object entirely: its own hash is what says
        whether the answer still holds, and the part's hash does not move when
        the stock is made smaller. `manufacturing:` is one of the keys a shape's
        hash deliberately leaves out, so without this a part would keep the
        verdict it earned against a blank that has since changed.

        The machine as well. It decides which of the sibling checks apply, and
        a declaration that was rejected for naming two machines has to stop
        being rejected the moment one of them is deleted.
        """
        if not isinstance(shape, Part):
            return ""
        manufacturing_data = PartConfiguration.get_manufacturing_data(shape)
        if manufacturing_data.method != METHOD_SUBTRACTIVE:
            return ""

        declared = [
            # The rule for a part that names no stock: it may when it is bought,
            # by its SKU or made to order from a manufacturer that would make
            # it. A verdict reached under a rule before is not read back.
            "stock-rule:3",
            await reference_key(ctx, shape, manufacturing_data.source, "part"),
            # Every alternative, because every one of them is a claim this check
            # and its siblings answer for: deleting one of two machines has to
            # re-run rather than keep the verdict the pair earned.
            "machines:"
            + ";".join(
                "%s@%s" % (kind, manufacturing_data.machines[kind].tool_axis)
                for kind in manufacturing_data.machine_choices()
            ),
            "error:%s" % (manufacturing_data.machine_error or ""),
            # The word the part is declared with, which a failure is reported
            # in: 'subtractive' and 'engraving' can be read as one section.
            "method:%s" % manufacturing_data.method_name,
        ]
        return ".subtractive=" + hashlib.sha256(";".join(declared).encode()).hexdigest()[:16]

    def inapplicable(self, shape):
        if not isinstance(shape, Part):
            return "only a part is made by a manufacturing method"
        if PartConfiguration.get_manufacturing_data(shape).method != METHOD_SUBTRACTIVE:
            return "it is not made by the 'subtractive' method ('manufacturing: method')"
        return None

    async def test(self, tests_to_run: list[Qualification], ctx, shape, test_ctx: dict = {}) -> bool:
        """The three questions, in the order that makes the report readable.

        What the declaration said that cannot be read, then what it failed to
        say, then what the geometry shows -- so a declaration that contradicts
        itself is told so however the part is had (bought by its SKU too: the
        section is wrong whoever follows it), a part naming no stock is told
        that rather than being handed a verdict about a shape, and nothing is
        built for a declaration that was never going to be measured.
        """
        reason = self.inapplicable(shape)
        if reason is not None:
            return self.not_applicable(shape, reason)

        manufacturing_data = PartConfiguration.get_manufacturing_data(shape)

        if manufacturing_data.machine_error:
            # Reported here rather than raised while the package loads: a part
            # whose machine subsection is wrong is still a part, and everything
            # that is not about making it goes on working. Named in the part's
            # own words ('method_name'): an etching that says how deep is told
            # so as an etching.
            return self.failed(
                shape, "The %s declaration says %s", manufacturing_data.method_name, manufacturing_data.machine_error
            )

        missing = manufacturing_data.missing_fields()
        bought = False
        if missing:
            verdict = await stock_left_out(
                self,
                tests_to_run,
                ctx,
                shape,
                test_ctx,
                manufacturing_data.method_name,
                missing,
                SUBTRACTIVE_ADVICE,
            )
            if verdict is not None:
                return verdict
            bought = True

        # The manufacturability analysis runs in a sandbox (see
        # manufacturability_analysis), so this module needs no CAD library.
        from .manufacturability_analysis import free_bounds_count

        envelope = await shape.get_wrapped(ctx)
        if envelope is None:
            return self.failed(shape, "Failed to get the shape")
        if await free_bounds_count(ctx, envelope) != 0:
            return self.failed(shape, "The shape is not solid")
        if bought:
            # Made to order: cut from the manufacturer's own stock, which
            # nothing here names.
            return self.TEST_PASSED

        return await self.fits_the_stock(ctx, shape, envelope, manufacturing_data.source)

    async def fits_the_stock(self, ctx, shape, envelope, reference: str) -> bool:
        """Whether the part is what is left of the stock it names.

        Both halves of "strictly bigger" are asked, because each catches a
        different mistake and neither implies the other. A part that pokes out
        of its stock cannot be cut from it at all; a part that fills its stock
        exactly is one whose `source:` names itself, or a copy of itself, which
        is the mistake a reader of the YAML cannot see.
        """
        source = await resolve_reference(ctx, shape, reference, "part")
        if source is None:
            return self.failed(shape, "The subtractive source part '%s' is not found", reference)

        source_envelope = await source.get_wrapped(ctx)
        if source_envelope is None:
            return self.failed(shape, "Failed to get the shape of the subtractive source part '%s'", reference)

        from .manufacturability_analysis import enclosure

        measured = await enclosure(ctx, envelope, source_envelope)
        part_volume = measured.get("part_volume") or 0.0
        outside = measured.get("outside_volume") or 0.0
        removed = measured.get("removed_volume") or 0.0

        if outside > max(part_volume, 1.0) * OUTSIDE_FRACTION:
            return self.failed(
                shape,
                "It does not fit the stock '%s': %.3f mm3 of it is outside, which cutting cannot produce",
                reference,
                outside,
            )
        if removed <= 0.0:
            return self.failed(
                shape,
                "The stock '%s' is the same solid as the part, so nothing is cut from it",
                reference,
            )
        return self.passed(shape)
