#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What PartCAD knows about the object a scenario is about, for its criteria to read.

A criterion reads what its implementation measured, or what its engine
reported - and, beside those, the object's own numbers: what it weighs, where
its centre of mass is, how big it is. They are the ones 'pc info' reports, in
full rather than rounded, and they are what makes 'does it tip' an expression
over one solve rather than a second one:

    validation:
      - reaction >= 0.99 * weight

A number PartCAD cannot find out - a mass with no density - is not there, and a
criterion that reads it does not hold and says why it is not known. A name an
implementation measures itself is the implementation's: these never replace one.

Worked out only when a criterion names one ('partcad.validation.names'): what an
object weighs takes building it.
"""

from __future__ import annotations

import json
import math
import typing

from . import cae as pc_cae
from . import logging as pc_logging
from . import validation as pc_validation

if typing.TYPE_CHECKING:
    from .context import Context
    from .shape import Shape

# name -> (unit, what it is), as 'cae.MEASUREMENTS' says a measurement.
FACTS = {
    "mass": ("kg", "what the object weighs"),
    "weight": ("N", "its mass under the gravity the scenario is run in, or under 9.8 m/s^2 where it states none"),
    "center_of_mass": ("mm", "where its centre of mass is, in the frame the scenario is run in: [x, y, z]"),
    "inertia": ("kg*m^2", "its tensor of inertia about its centre of mass, in its own frame: 'ixx', 'iyy', ..."),
    "volume": ("mm^3", "how much of it there is"),
    "bounds": ("mm", "its bounding box in its own frame: [x_min, y_min, z_min, x_max, y_max, z_max]"),
}

_PHYSICS = ("mass", "weight", "center_of_mass", "inertia")


async def facts_async(
    ctx: Context,
    shape: Shape,
    names,
    gravity: typing.Optional[typing.Sequence[float]] = None,
    placed: typing.Optional[typing.Callable] = None,
) -> typing.Tuple[dict, dict]:
    """Those of 'FACTS' that 'names' has, as '(facts, unknown)': the value of each, or why there is none.

    'gravity' is the acceleration the scenario is run in, m/s^2, or None for
    'cae.GRAVITY' - what a 'load:' written as a mass is weighed at, so that the
    two compare. 'placed' takes a point of the object to the frame the scenario
    is run in, where that is not the object's own; it raises 'ValueError',
    saying why, where the object's place in it is not known.

    Raises nothing: an object that cannot be built is one nothing is known of.
    """
    wanted = [name for name in FACTS if name in names]
    facts: dict = {}
    unknown: dict = {}
    if not wanted:
        return facts, unknown
    try:
        if any(name in _PHYSICS for name in wanted):
            await _physics_async(ctx, shape, wanted, gravity, placed, facts, unknown)
        if "volume" in wanted:
            await _volume_async(ctx, shape, facts, unknown)
        if "bounds" in wanted:
            box = await shape.get_bounding_box_async(ctx)
            if box is None:
                unknown["bounds"] = "it has no geometry to measure"
            else:
                facts["bounds"] = [float(value) for value in box]
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s: what its criteria read of it was not worked out: %s" % (shape.name, e))
        for name in wanted:
            if name not in facts:
                unknown.setdefault(name, str(e) or type(e).__name__)
    return facts, unknown


async def _physics_async(ctx: Context, shape: Shape, wanted, gravity, placed, facts, unknown) -> None:
    from . import physics as pc_physics

    resolved = await pc_physics.resolved_async(ctx, shape)
    if resolved is None:
        for name in wanted:
            if name in _PHYSICS:
                unknown[name] = "PartCAD weighs a part or an assembly, and this is a %s" % getattr(
                    shape, "kind", "shape"
                )
        return
    physics, _sources, why = resolved
    # Of an assembly part of which weighs nothing known, what the rest comes to
    # is not what it weighs, nor is any of what follows from that.
    why = why.removeprefix("not known: ") if why else None

    def said(name, value):
        if name not in wanted:
            return
        if value is None or why:
            unknown[name] = why or "nothing states or derives it"
        else:
            facts[name] = value

    mass = physics.get("mass")
    mass = float(mass) if mass is not None else None
    said("mass", mass)
    pull = pc_cae.GRAVITY if gravity is None else math.sqrt(sum(float(each) ** 2 for each in gravity))
    said("weight", None if mass is None else mass * pull)
    said("inertia", physics.get("inertia"))
    centre = physics.get("centerOfMass")
    if "center_of_mass" in wanted and centre is not None and not why and placed is not None:
        try:
            centre = placed([float(each) for each in centre])
        except ValueError as e:
            unknown["center_of_mass"] = str(e)
            return
    said("center_of_mass", None if centre is None else [float(each) for each in centre])


async def _volume_async(ctx: Context, shape, facts, unknown) -> None:
    from . import physics as pc_physics

    amounts = await pc_physics.amounts_async(ctx, shape)
    if amounts and amounts.get("volume"):
        facts["volume"] = float(amounts["volume"])
    else:
        unknown["volume"] = "it has no solid to measure"


async def read_async(
    ctx: Context,
    shape: Shape,
    validation,
    gravity: typing.Optional[typing.Sequence[float]] = None,
    placed: typing.Optional[typing.Callable] = None,
    but: typing.Container = (),
    also: typing.Optional[dict] = None,
):
    """What the criteria of 'validation' read of the object, as '(facts, not_known)'.

    'but' is what they read from whoever made the result, which these never
    replace. 'not_known(label, name)' is the sentence for a criterion that reads
    a fact PartCAD does not know, and None for a name that is no fact. 'also' is
    why each of what else PartCAD works out was not, by its name.
    """
    names = [name for name in pc_validation.names(validation) if name not in but] if validation else []
    facts, unknown = await facts_async(ctx, shape, names, gravity=gravity, placed=placed)

    def not_known(whose: str, name: str) -> typing.Optional[str]:
        if also and name in also:
            return "%s reads '%s', which is not known: %s" % (whose, name, also[name])
        if name not in unknown:
            return None
        unit = FACTS[name][0]
        return "%s reads '%s' (%s), which is not known: %s" % (whose, name, unit, unknown[name])

    return facts, not_known


async def key_async(ctx: Context, shape: Shape, validation, gravity=None) -> str:
    """What a verdict on 'validation' turns on beyond the run: the criteria as they come out, and what they read of the object.

    What an object weighs may be stated outside everything its shape is hashed
    by ('properties:'), so the numbers themselves are the key, and only of a
    declaration that reads any.
    """
    said = pc_validation.keyed(validation, resolver(shape))
    facts, unknown = await facts_async(ctx, shape, pc_validation.names(validation), gravity=gravity)
    if not facts and not unknown:
        return said
    return "%s\nfacts:%s" % (said, json.dumps([facts, unknown], sort_keys=True, default=str))


def resolver(shape: Shape) -> typing.Callable:
    """What works out a '%...%' of a criterion: over the parameters 'shape' is built with, as a requirement's is."""
    from partcad_utils import expr

    from .requirements import expression_values

    values: dict = {}

    def resolve(expression: str):
        if not values:
            values.update(expression_values(shape))
        return expr.evaluate(expression, values)

    return resolve
