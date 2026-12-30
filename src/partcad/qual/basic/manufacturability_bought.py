#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a part that is bought may leave out: what it would be made from, were it made here.

A subtractive part names its stock and a sheet metal part its blank and its
bends ('source', 'instructions'), because that is what the method means for a
part *built* here: it is what is left of a piece that existed first. A stock is
used only to build. A part that is bought is not built here, and a part that
names a piece of sheet it will never be cut from says something untrue about
itself, so it may leave those out:

* **Bought by its SKU**, from a supplier that carries it. Nothing of it is cut
  here, so the method's check has nothing to ask of it.
* **Bought made to order**, by its CAD model: the manufacturer cuts it from its
  own sheet and bends it on its own brake. It may because the manufacturer
  would make it, which is the 'manufacturability' check's verdict and nobody
  else's (see 'ManufacturabilityTest.test_made_to_order'). So the method's check
  depends on that one: it runs it for the part, whether or not the run asked
  for it ('-f manufacturability-subtractive' asks for one check and gets the
  other as well), and its own verdict is that one's. What the part does name is
  still checked, and the subtractive check still holds it to being a solid,
  as it does every part, since the manufacturer makes that. The sheet metal
  check asks nothing of a part's own geometry, for any part.

A part **built** here - marked "build" in Build vs Buy, or with nobody to buy it
from - is made from what it names, and fails for naming nothing. How a part is
had is one rule, the 'manufacturability' check's (see
'ManufacturabilityTest.procured_as').
"""

import typing

from ..qualification import Qualification

if typing.TYPE_CHECKING:
    from ...context import Context
    from .manufacturability import ManufacturabilityTest

MANUFACTURABILITY = "manufacturability"


async def stock_left_out(
    check: Qualification,
    tests_to_run: list,
    ctx: "Context",
    part,
    test_ctx: dict,
    declaration: str,
    missing: list,
    advice: str,
) -> typing.Optional[bool]:
    """'check''s verdict on 'part', which states none of 'missing', or None to go on checking what it does state.

    A failure when it is built here, saying why it is and ending in 'advice'.
    A pass when it is bought by its SKU. When it is bought made to order, the
    'manufacturability' check's verdict: a failure with what it found, or None
    - checked on, as made by the manufacturer from what the part does name.

    How a part is had turns on which suppliers and manufacturers are loaded, on
    what the user chose and on what a manufacturer answers, none of which is in
    a cache key, so the verdict is not kept.
    """
    manufacturability = typing.cast("ManufacturabilityTest", check.dependency(MANUFACTURABILITY, tests_to_run))
    how, detail = await manufacturability.procured_as(ctx, part, test_ctx)
    test_ctx[check.NOT_CACHEABLE] = True
    fields = " and no ".join("'%s'" % field for field in missing)

    if how == manufacturability.BUILT:
        return check.failed(
            part, "The %s declaration states no %s, and it is built here: %s. %s", declaration, fields, detail, advice
        )
    if how == manufacturability.BOUGHT:
        check.info(
            part,
            "The %s declaration states no %s: it is bought by its SKU, and a stock is used only to build",
            declaration,
            fields,
        )
        return check.passed(part)

    verdict, notes = await check.verdict_of(manufacturability, tests_to_run, ctx, part, test_ctx)
    # Asked of the part, not of what the check said: a pass it remembers from
    # an earlier run says nothing more ('Qualification.test_cached').
    not_manufacturable = Qualification.FORCE_MANUFACTURING not in test_ctx and manufacturability.inapplicable(part)
    if not_manufacturable or any(level == "not-applicable" for level, _ in notes):
        # It says it is not manufacturable: nobody makes it, so nobody
        # supplies its stock either.
        return check.failed(
            part,
            "The %s declaration states no %s, and nobody makes it to order: it says it is not manufacturable. %s",
            declaration,
            fields,
            advice,
        )
    names = ", ".join(provider.name for provider in detail)
    # What the manufacturers warned of, said once, in this check's words: the
    # check it came from ran quietly, and was not asked for. Said on a failure
    # too, where it is likeliest to be how the part could be made instead.
    for level, text in notes:
        if level == "warning" and text:
            check.warned(part, "The 'manufacturability' check, asked for this one, says: %s", text)
    if verdict == Qualification.TEST_PASSED:
        check.info(
            part,
            "The %s declaration states no %s: it is bought made to order from %s, which makes it from its own. "
            "That it would make it is the 'manufacturability' check's verdict, asked for this one",
            declaration,
            fields,
            names,
        )
        return None
    errors = [str(text) for level, text in notes if level == "error" and text]
    return check.failed(
        part,
        "The %s declaration states no %s, which a part bought made to order may leave to its manufacturer - "
        "but the 'manufacturability' check, asked for this one, finds it is not made: %s",
        declaration,
        fields,
        "; ".join(errors) or "it failed",
    )
