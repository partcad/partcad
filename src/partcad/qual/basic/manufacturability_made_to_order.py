#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a part bought made to order may leave out: what the manufacturer starts from.

A subtractive part names its stock and a sheet metal part its blank and its
bends ('source', 'instructions'), because that is what the method means when
the part is made here: it is what is left of a piece that existed first. A part
bought made to order is not made here. The manufacturer cuts it from its own
sheet and bends it on its own brake, from the part's CAD model, and a part that
names a piece of sheet it will never be cut from is a part that says something
untrue about itself. So such a part may leave those out.

It may because the manufacturer would make it, which is the 'manufacturability'
check's verdict and nobody else's (see 'ManufacturabilityTest.test_made_to_order').
So the method's check depends on that one: it runs it for the part, whether
or not the run asked for it ('-f manufacturability-subtractive' asks for one
check and gets the other as well), and its own verdict is that one's. A part
that is not bought made to order - one with an SKU, one marked "build" in Build
vs Buy, one no manufacturer is routed to - is made from what it names, and
fails for naming nothing, as before.
"""

import typing

from ..qualification import Qualification

MANUFACTURABILITY = "manufacturability"


async def left_to_the_manufacturer(
    check: Qualification, tests_to_run: list, ctx, part, test_ctx: dict, declaration: str, missing: list
) -> typing.Optional[bool]:
    """Whether 'part', which states none of 'missing', is bought made to order from a manufacturer that would make it.

    None when it is not bought made to order, or the 'manufacturability' check
    has nothing to ask of it: the caller fails it for what it does not state.
    Otherwise 'check''s verdict, said in its name: a pass with a note of who
    supplies what is missing, or a failure with what the 'manufacturability'
    check found.

    The verdict turns on which manufacturers are loaded, on what the user chose
    and on what a manufacturer answers, none of which is in a cache key, so it
    is not kept (see 'ManufacturabilityTest.made_to_order_from').
    """
    manufacturability = check.dependency(MANUFACTURABILITY, tests_to_run)
    manufacturers = await manufacturability.made_to_order_from(ctx, part, test_ctx)
    if not manufacturers:
        return None
    test_ctx[check.NOT_CACHEABLE] = True

    verdict, notes = await check.verdict_of(manufacturability, tests_to_run, ctx, part, test_ctx)
    if any(level == "not-applicable" for level, _ in notes):
        # It says it is not manufacturable: nobody makes it, so nobody
        # supplies its stock either.
        return None
    fields = " and no ".join("'%s'" % field for field in missing)
    names = ", ".join(provider.name for provider in manufacturers)
    if verdict == Qualification.TEST_PASSED:
        check.info(
            part,
            "The %s declaration states no %s: it is bought made to order from %s, which makes it from its own. "
            "That it would make it is the 'manufacturability' check's verdict, asked for this one",
            declaration,
            fields,
            names,
        )
        return check.passed(part)
    errors = [str(text) for level, text in notes if level == "error" and text]
    return check.failed(
        part,
        "The %s declaration states no %s, which a part bought made to order may leave to its manufacturer - "
        "but the 'manufacturability' check, asked for this one, finds it is not made: %s",
        declaration,
        fields,
        "; ".join(errors) or "it failed",
    )
