#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Is this sheet metal part one a brake could actually produce?

A sheet metal part is not described the way the other manufactured parts are. It
is not made from stock: it is made from a *flat piece*, which somebody else made
and which already carries the outline and the holes, and the whole of what the
sheet metal process contributes is the bends. So the declaration names two
things - the part that goes in ('source') and the sketch that says where the
bends are ('instructions') - and they are what this checks.

Two questions, and each of them is about one of those:

* The blank has to be flat, top and bottom. What goes into a brake is a piece of
  sheet, so the horizontal plane through its highest point and the one through
  its lowest each meet it in an area rather than touching it at a point. A part
  that fails this is not a blank - most often it is the bent part itself, named
  by mistake.
* Every bend has to say what it is. Two identical lines on a drawing are a bend
  up through 90 degrees and a bend down through 30, and nothing about the lines
  says which; so each of them carries an angle, an inner radius and a direction,
  and a line that carries none of that is a bend nobody can make.

A blank is used only to build, so a part that is bought may name neither (see
`manufacturability_bought`). One bought by its SKU passes: nothing of it is
bent here. One bought made to order is cut from the manufacturer's own sheet and
bent on its own brake, from the part's CAD model, and may when the manufacturer
would make it - the `manufacturability` check's verdict, which this one asks for
then; what such a part does name is still held to the questions above.

What this does not check is the geometry of the part itself against those
instructions. Whether the bends produce the shape the part declares is a
question for the day PartCAD bends the blank itself; until then the part is what
its own type built, and these are the manufacturing inputs beside it.
"""

import math
import typing

from ...part import Part
from ...part_config import PartConfiguration
from ...part_config_manufacturing import METHOD_SHEET_METAL
from ..qualification import BasicQualification, Qualification
from .manufacturability_bought import stock_left_out
from .manufacturability_reference import resolve_reference

if typing.TYPE_CHECKING:
    from ...context import Context
    from ...shape import Shape

# The annotation keys a bend line has to carry, and what each has to be.
#
# Read case-insensitively and off the sketch rather than off a file: a DXF
# states them as XDATA and that is where they come from today, but what this
# reads is 'Sketch.get_annotations()', so a sketch type that learns to state the
# same thing needs no change here.
KEY_ANGLE = "angle"
KEY_RADIUS = "radius"
KEY_DIRECTION = "direction"

# What a part that is built here and names no blank or no bends is told to do.
SHEET_METAL_ADVICE = (
    "Name the blank it is bent from and the bends, or have it bought: by its SKU, or made to order from a "
    "manufacturer that makes it from its own"
)

# Which way the metal goes, as the drawing may spell it. Case-insensitive
# because a layer called 'BEND_UP' and an annotation of 'up' are the same word
# written by two different people.
DIRECTIONS = ("up", "down")

# The DXF entity types a bend is drawn as. A bend line is a line: an arc or a
# circle on a bend layer is something else - a hole, a relief, a note - and is
# not held to the three keys above.
BEND_TYPES = ("LINE",)


def _number(value):
    """A metadata value read as a number, or None if it is not one.

    XDATA states a value either as a real or as the text of one, so both arrive
    here. A boolean is refused before 'float()' sees it, for the reason
    'shape_config.is_a_length' gives: by then it is an ordinary 1.0 and nothing
    can tell it from a number somebody wrote.
    """
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _absent_or_not_a_number(metadata: dict, key: str) -> str:
    """Why a numeric annotation could not be read: it is missing, or it is text."""
    if key not in metadata:
        return "no '%s'" % key
    return "a non-numeric '%s' (%r)" % (key, metadata[key])


def bend_failure(annotation: dict) -> str | None:
    """Why this bend cannot be made, or None if it can.

    The three keys, and the one thing each of them has to be:

    * 'angle' - how far the metal is turned, in degrees, and a bend turns it
      somewhere: zero is not a bend, and a negative angle is a direction written
      twice (there is a key for that).
    * 'radius' - the *inner* radius of the bend, in millimetres. Zero is a fold,
      which no brake produces and no metal survives, so it has to be stated and
      it has to be more than nothing.
    * 'direction' - 'up' or 'down', in either case.
    """
    metadata = annotation.get("metadata") or {}
    if not metadata:
        return "it carries no metadata"

    failures = []

    angle = _number(metadata.get(KEY_ANGLE))
    if angle is None:
        failures.append(_absent_or_not_a_number(metadata, KEY_ANGLE))
    elif angle <= 0.0:
        failures.append("an '%s' of %g, which is not a bend" % (KEY_ANGLE, angle))
    elif angle >= 360.0:
        # Not a bound on what a brake can do - that is the metal's business and
        # nothing here knows the metal - but on what the number can be saying:
        # a whole turn and more is not an angle anything was turned through, and
        # is how a value in some other unit reads when it is taken for degrees.
        failures.append("an '%s' of %g degrees, which is a whole turn or more" % (KEY_ANGLE, angle))

    radius = _number(metadata.get(KEY_RADIUS))
    if radius is None:
        failures.append(_absent_or_not_a_number(metadata, KEY_RADIUS))
    elif radius <= 0.0:
        failures.append("a '%s' of %g, which is a fold rather than a bend" % (KEY_RADIUS, radius))

    direction = metadata.get(KEY_DIRECTION)
    if direction is None:
        failures.append("no '%s'" % KEY_DIRECTION)
    elif not isinstance(direction, str) or direction.strip().lower() not in DIRECTIONS:
        failures.append("a '%s' of %r, which is neither 'up' nor 'down'" % (KEY_DIRECTION, direction))

    if not failures:
        return None
    return "it has " + ", ".join(failures)


def _describe(annotation: dict) -> str:
    """How to name one element of the drawing when reporting it."""
    handle = annotation.get("handle")
    layer = annotation.get("layer")
    described = annotation.get("type") or "element"
    if layer:
        described += " on layer '%s'" % layer
    if handle:
        described += " (#%s)" % handle
    # What a block reference placed is named by its entity in the block
    # definition, which every placement shares; the references say which one.
    references = annotation.get("references")
    if references:
        described += " placed by %s" % " > ".join("#%s" % reference for reference in references)
    return described


class ManufacturabilitySheetMetalTest(BasicQualification):
    WRAPPERS = ("manufacturability.py",)
    # 3: a part that names neither a blank nor its bends may, when it is bought:
    #    by its SKU, or made to order (see 'manufacturability_bought').
    VERSION = 3
    READS = ("vendor", "sku")

    def __init__(self) -> None:
        super().__init__("manufacturability-sheet-metal")

    def inapplicable(self, shape: "Shape"):
        if not isinstance(shape, Part):
            return "only a part is made by a manufacturing method"
        if PartConfiguration.get_manufacturing_data(shape).method != METHOD_SHEET_METAL:
            return "it is not made by the 'sheet_metal' method ('manufacturing: method')"
        return None

    async def test(
        self, tests_to_run: list[Qualification], ctx: "Context", shape: "Shape", test_ctx: dict = {}
    ) -> bool:
        reason = self.inapplicable(shape)
        if reason is not None:
            return self.not_applicable(shape, reason)

        manufacturing_data = PartConfiguration.get_manufacturing_data(shape)

        missing = manufacturing_data.missing_fields()
        if missing:
            verdict = await stock_left_out(
                self, tests_to_run, ctx, shape, test_ctx, "sheet metal", missing, SHEET_METAL_ADVICE
            )
            if verdict is not None:
                return verdict

        failed = False
        # Both questions are asked, even when the first of them fails: a package
        # that got the blank and the bend lines wrong should learn both in one
        # run, which is the rule the rest of the manufacturability checks follow.
        # Of a part bought made to order, only what it names.
        if manufacturing_data.source and not await self.blank_is_flat(ctx, shape, manufacturing_data.source):
            failed = True
        if manufacturing_data.instructions and not await self.bends_are_stated(
            ctx, shape, manufacturing_data.instructions
        ):
            failed = True

        if failed:
            return self.TEST_FAILED
        return self.passed(shape)

    async def _resolve(self, ctx: "Context", shape: "Shape", reference: str, kind: str):
        """The object a 'manufacturing:' reference names, or None.

        The rule is shared with the other checks that read another object; see
        'manufacturability_reference.resolve_reference', which is where it
        lives and why.
        """
        return await resolve_reference(ctx, shape, reference, kind)

    async def blank_is_flat(self, ctx: "Context", shape: "Shape", reference: str) -> bool:
        """Whether what goes into the brake is a flat piece of sheet.

        Asked of the part named by 'source', not of the part under test: the one
        under test is the bent result, and a bent part is not flat - that is
        what bending it did.
        """
        source = await self._resolve(ctx, shape, reference, "part")
        if source is None:
            return self.failed(shape, "The sheet metal source part '%s' is not found", reference)

        envelope = await source.get_wrapped(ctx)
        if envelope is None:
            return self.failed(shape, "Failed to get the shape of the sheet metal source part '%s'", reference)

        from .manufacturability_analysis import flatness

        measured = await flatness(ctx, envelope)
        # Zero area means the plane through that extreme touches the shape
        # rather than meeting it, which is what "not flat on that side" is.
        not_flat = [side for side, key in (("bottom", "area_min"), ("top", "area_max")) if not measured.get(key)]
        if not_flat:
            return self.failed(
                shape,
                "The sheet metal source part '%s' is not flat on the %s",
                reference,
                " or the ".join(not_flat),
            )
        return self.TEST_PASSED

    async def bends_are_stated(self, ctx: "Context", shape: "Shape", reference: str) -> bool:
        """Whether every bend the instructions draw says what kind of bend it is.

        Every failure is reported rather than only the first, for the reason
        'ManufacturabilityTest.software_failure' gives: a drawing that left the angle off two
        lines should say so about both in one run.
        """
        instructions = await self._resolve(ctx, shape, reference, "sketch")
        if instructions is None:
            return self.failed(shape, "The sheet metal instructions sketch '%s' is not found", reference)

        annotations = await instructions.get_annotations(ctx)
        bends = [a for a in annotations if a.get("type") in BEND_TYPES]
        if not bends:
            # Either the sketch states nothing about its elements at all - which
            # is every sketch type but 'dxf' today - or the layers this
            # reference selected hold no lines. Both leave nothing to bend
            # along, and a part bent along nothing is not a part this can pass.
            return self.failed(
                shape,
                "The sheet metal instructions sketch '%s' draws no bend lines",
                reference,
            )

        failed = False
        for annotation in bends:
            failure = bend_failure(annotation)
            if failure:
                self.failed(
                    shape,
                    "The bend drawn by the %s of '%s' cannot be made: %s",
                    _describe(annotation),
                    reference,
                    failure,
                )
                failed = True
        if failed:
            return self.TEST_FAILED
        return self.TEST_PASSED
