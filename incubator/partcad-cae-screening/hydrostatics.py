#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where an object floats, and whether it comes back when it is pushed over: its weight, and what it displaces.

What is under a surface is lifted by the weight of the medium in whose place it is,
through the middle of that place. Afloat, the object sinks until that is its own
weight, and turns until the two are over each other. No flow is in it, and no
approximation but the triangles its surface is drawn with.

**What it displaces** is the volume under the surface of the object's outer skin, its
members made into one first, so that a ballast inside a hull is not counted twice
and a hollow in it is air. It is a sum over the triangles, each cut at the surface,
of the pyramid it makes with a point of that surface: what the cut leaves open lies
in the surface, and makes none.

**Afloat**, the potential energy of the two weights is least: how far the centre of
mass is over the middle of what is displaced. It is turned from how it is drawn,
downhill, until nothing turns it, and so to the attitude it would settle in and not
to one it is only balanced in.

Wholly under, with no surface in the scene, it neither rises nor turns by itself:
what is answered is how much it is lifted by, less its weight, and what turns it.
"""

import math
import os
import sys

# `runpy.run_path()` leaves the script's directory off `sys.path`.
sys.path.append(os.path.dirname(__file__))

from floating import (  # noqa: E402
    UNSETTLED,
    Hull,
    attitude_of,
    closed,
    floods_at,
    length_of,
    level_of,
    over_the_rim,
    rotation,
    skin_of,
    under,
)

# How far it is heeled to tell how its righting arm begins, in degrees.
A_LITTLE = 0.5


def process(path, request):
    import cae_support

    try:
        return _answer(path, request)
    except (cae_support.ToolFailed, ValueError) as e:
        return cae_support.failed(e)


def _angles(request):
    stated = request.get("heel_angles")
    stated = stated if isinstance(stated, (list, tuple)) and len(stated) else range(0, 100, 10)
    angles = [float(each) for each in stated]
    if any(not 0.0 <= each <= 180.0 for each in angles):
        raise ValueError("'heel_angles' are from 0 to 180 degrees; got %s" % list(stated))
    return angles


def _draw(request, triangles, depth, pressure):
    """The object as it ends up, in the pressure of what it is in: `depth` of a height in mm, under the surface."""
    import numpy as np
    from cae_support import Record

    kept = Record(request)
    points = triangles.reshape(-1, 3)
    result = kept.result((points * 1e-3).tolist(), np.arange(len(points)).reshape(-1, 3).tolist())
    felt = np.maximum(depth, 0.0) * 1e-3 * pressure
    result.field("pressure", felt.tolist(), unit="Pa", location="point", quantity="pressure of the medium")
    result.default("pressure")
    kept.write()


def _answer(path, request):
    import flow_shape
    import numpy as np

    world = request["world"]
    density, surface = float(world["medium"]["density"]), world.get("surface")
    if float(request["stream"]["speed"]) > 0.0:
        raise ValueError("what floats is asked of a fluid that stands still: 'stream: {speed: 0}'")
    if "mass" not in request:
        raise ValueError("no mass was handed over: whoever declares this type has to say 'reads: [mass]'")
    mass, center = request["mass"], request.get("center_of_mass")
    if not mass or center is None:
        raise ValueError(
            "the object's mass, or where it is centred, is not known: state what it is made of, or its 'physics:'"
        )
    level, strong = level_of(world)
    if surface is None:
        skin, ways, rim = skin_of(request["wrapped"], level), None, None
    else:
        skin, ways, rim = closed(request["wrapped"], level, mass / density * 1e9)
    drawn = flow_shape.triangles_of(request["wrapped"]) @ level.T
    center = level @ np.asarray(center, dtype=float)
    top = float(skin[:, :, 2].max())
    whole, middle = under(skin, top + 1.0)
    holds = density * whole * 1e-9
    said = {"mass": float(mass), "strong": strong, "density": density}
    if surface is None:
        return _submerged(request, drawn, center, whole, middle, said, level)
    height = float(surface["height"])
    if holds <= mass:
        return {
            "success": True,
            "measurements": {"displacement": holds, "net_buoyancy": (holds - mass) * strong},
            "findings": [
                {
                    "severity": "error",
                    "message": "It sinks: it weighs %.4g kg, and all of it is in the place of %.4g kg of the medium"
                    % (mass, holds),
                }
            ],
            "quality": {"method": "hydrostatics"},
            "notes": [],
        }

    along = length_of(skin, request.get("forward"))
    hull = Hull(skin, center, mass / density * 1e9)
    # As it is drawn, brought into balance: what its height and its arms are of.
    balanced, left = hull.settle()
    begins = (hull.righting(balanced, along, A_LITTLE) + hull.righting(balanced, along, -A_LITTLE)) / 2.0
    stands = begins / math.sin(math.radians(A_LITTLE))
    angles, stated = _angles(request), bool(request.get("heel_angles"))
    # Of a boat that is open, up to where water comes in over its side: past that it is another boat.
    floods = floods_at(hull, balanced, along, ways) if ways is not None else None
    past = [each for each in angles if floods is not None and each >= floods]
    angles = [each for each in angles if each not in past]
    arms = [hull.righting(balanced, along, each) for each in angles]
    # And where it ends up, pushed a little to either side: elsewhere, where it was only balanced.
    settled = balanced
    if stands < 0:
        hull.triangles, hull.center = (
            skin @ (rotation(along, 5.0) @ balanced).T,
            rotation(along, 5.0) @ balanced @ center,
        )
        ends, further = hull.settle()
        settled, left = ends @ rotation(along, 5.0) @ balanced, max(left, further)
        hull.triangles, hull.center = skin, center
    water, _lifted, weighed = hull.afloat(settled)
    turned = drawn @ settled.T
    heel, trim = attitude_of(settled, along)
    deck = request.get("deck")
    deck = (top if rim is None else rim) if deck in (None, "") else float(deck)
    edge = drawn.reshape(-1, 3)
    edge = edge[np.abs(edge[:, 2] - deck) < 1e-3 * hull.size]
    measured = {
        "displacement": float(mass),
        "draught": water - float(turned[:, :, 2].min()),
        "heel": heel,
        "trim": trim,
        "metacentric_height": stands,
        "heel_angles": angles,
        "gz": arms,
        "righting_range": min(_range(hull, balanced, along), 180.0 if floods is None else floods),
    }
    findings = unsettled(left)
    if floods is not None:
        measured["downflooding_angle"] = floods
    if ways is not None:
        trims = floods_at(hull, balanced, np.cross([0.0, 0.0, 1.0], along), ways)
        if trims is not None:
            measured["downflooding_trim"] = trims
        dry = over_the_rim(ways, settled, water)
        if dry <= 0.0:
            findings.append(
                {
                    "severity": "error",
                    "message": "It fills: where it floats, the lowest way in over its rim is %.3g mm under the surface, and "
                    "everything here is of it dry inside" % -dry,
                }
            )
    if stated and past:
        findings.append(
            {
                "severity": "error",
                "message": "Water comes in over its rim at %.3g degrees of heel, so what it does at %s is not known: 'gz' ends "
                "before that" % (floods, ", ".join("%g" % each for each in past)),
            }
        )
    if ways is not None and deck == rim:
        measured["freeboard"] = over_the_rim(ways, settled, water)
    elif len(edge):
        measured["freeboard"] = float((edge @ settled.T)[:, 2].min()) - water
    # Drawn afloat: at the scene's own surface, over where it is drawn.
    moved = np.asarray([center[0] - weighed[0], center[1] - weighed[1], height - water])
    placed = turned + moved
    _draw(request, placed @ level, height - placed.reshape(-1, 3)[:, 2], density * strong)
    notes = [
        "Afloat with %.4g mm of it under the surface, %.3g degrees over and %.3g degrees out of level; by its weight and what "
        "it displaces, with no flow" % (measured["draught"], heel, trim),
        "It is heeled about its length, [%.3g, %.3g, 0] in the scene, with its trim held as it settled: a hull that trims as it "
        "heels rights itself a little less or more than 'gz' says" % tuple(along[:2]),
    ]
    if ways is not None:
        notes.append(
            "It is open at the top, and taken as closed at the lowest place of its rim, %.4g mm up as it is drawn%s"
            % (
                rim,
                (
                    "; water comes in over it at %.3g degrees of heel, where 'gz' and 'righting_range' end" % floods
                    if floods is not None
                    else "; no heel puts that under"
                ),
            )
        )
    if stands < 0:
        notes.append("As it is drawn it is only balanced: the least push turns it over to where it is shown")
    return {
        "success": True,
        "findings": findings,
        "measurements": measured,
        "quality": {"method": "hydrostatics"},
        "notes": notes,
    }


def unsettled(left):
    """The finding of an object that was left short of where it floats, if it was."""
    if left <= UNSETTLED:
        return []
    return [
        {
            "severity": "error",
            "message": "Where it settles was not found: it was left about %.2g degrees from there, and everything here is of "
            "where it was left" % left,
        }
    ]


def _range(hull, turn, along):
    """How far it can be heeled, in degrees, and still right itself, to the side it comes back from less."""
    least = 180.0
    for way in (1.0, -1.0):
        before = None
        for degrees in range(1, 181):
            arm = hull.righting(turn, along, way * degrees)
            if arm <= 0.0:
                # Between this degree and the one before it, where the arm is nought.
                least = min(least, 0.0 if before is None else degrees - 1 + before / (before - arm))
                break
            before = arm
    return least


def _submerged(request, drawn, center, whole, middle, said, level):
    import numpy as np

    holds = said["density"] * whole * 1e-9
    arm = middle - center
    lifted = holds * said["strong"]
    measured = {
        "displacement": holds,
        "net_buoyancy": lifted - said["mass"] * said["strong"],
        # What turns it, about its centre of mass: the lift, through the middle of what it displaces.
        "trim_moment": lifted * float(np.hypot(arm[0], arm[1])) * 1e-3,
        "metacentric_height": float(arm[2]),
    }
    deepest = drawn.reshape(-1, 3)[:, 2]
    _draw(request, drawn @ level, deepest.max() - deepest, said["density"] * said["strong"])
    return {
        "success": True,
        "findings": [],
        "measurements": measured,
        "quality": {"method": "hydrostatics"},
        "notes": [
            "Wholly under: %.4g kg of the medium lift it and it weighs %.4g kg; what lifts it acts %.3g mm over what it weighs "
            "and %.3g mm beside it. The pressure is over that at its top"
            % (holds, said["mass"], arm[2], np.hypot(arm[0], arm[1]))
        ],
    }
