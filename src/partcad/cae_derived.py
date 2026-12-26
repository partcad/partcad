#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What PartCAD works out of the flow around an object, from the force on it and what it knows of the object itself.

An implementation answers a ``cfd:`` scenario with ``domain: around`` with a
force and a moment. What most of those who ask want is what comes of them: does
the chair tip over, does it slide, at which wind does it. That takes the
object's weight, where it stands and what it is made of, which PartCAD has and
no solver does, so it is worked out here: every implementation gets it, and none
can get it differently (docs/design/analysis-framework.md, section 8.3).

Everything is of one point of a scenario - one speed, one direction - but
'over_pitch', which is of a sweep. The scene's frame, SI, but for places, which
are millimetres as every place in PartCAD is.

**The axes** of a flow are the stream's: *drag* is along it; *lift* is across it
in the upright plane it lies in, which is the world's up for a level stream, and
is what an aerodynamicist calls lift for one that is not; *side* completes the
two, right-handed: a stream along +X with Z up has its side along +Y. A positive
pitching moment turns the end that meets the stream up.

**A margin** is what holds the object over what moves it: over 1 it stays. Where
nothing moves it at all - a flow that presses it down does not lift it - the
margin has no end, and is said as 'UNBOUNDED', as its speed is, so that ``min(liftoff_margin) >=
2`` over a sweep reads as it is meant. That number is for a criterion: whoever
shows it says 'without_end()' instead. The speed at which a margin comes to 1
takes the coefficients to be the same at every speed, which is a good reading of
a bluff body and a poor one of anything near its critical Reynolds number.
"""

from __future__ import annotations

import math
import typing

# What a margin is where nothing works against what holds the object.
UNBOUNDED = 1000.0

# How a margin, and the speed it comes to 1 at, are said where they are that: the
# number is no measurement, and read as one it would be a wrong one.
WITHOUT_END = {
    "tipping_margin": "nothing tips it",
    "tipping_speed": "none, at any speed",
    "sliding_margin": "nothing slides it",
    "sliding_speed": "none, at any speed",
    "liftoff_margin": "nothing lifts it",
    "liftoff_speed": "none, at any speed",
}

# A bluff body sheds vortices at about this many body widths of the stream.
STROUHAL = 0.2

# What is worked out here whoever ran the solver, and so what a criterion may
# read of any of them.
NAMES = (
    "drag",
    "lift",
    "side",
    "force",
    "cd",
    "cl",
    "cs",
    "cm",
    "drag_area",
    "frontal_area",
    "dynamic_pressure",
    "reynolds",
    "center_of_pressure",
    "overturning_moment",
    "restoring_moment",
    "tipping_margin",
    "tipping_speed",
    "sliding_margin",
    "sliding_speed",
    "liftoff_margin",
    "liftoff_speed",
    "strouhal_frequency",
    "neutral_point",
    "static_margin",
    "lift_slope",
)

Vector = typing.Sequence[float]


def _dot(a: Vector, b: Vector) -> float:
    return sum(x * y for x, y in zip(a, b))


def _cross(a: Vector, b: Vector) -> list:
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _scaled(a: Vector, by: float) -> list:
    return [x * by for x in a]


def _plus(a: Vector, b: Vector) -> list:
    return [x + y for x, y in zip(a, b)]


def _minus(a: Vector, b: Vector) -> list:
    return [x - y for x, y in zip(a, b)]


def _size(a: Vector) -> float:
    return math.sqrt(_dot(a, a))


def unit(a: Vector) -> list:
    """'a' at the length of one; raises ValueError for one with no direction."""
    size = _size(a)
    if size <= 0.0:
        raise ValueError("a vector of no length has no direction")
    return _scaled(a, 1.0 / size)


def up_of(world: typing.Optional[dict]) -> list:
    """The world's up: the opposite of its gravity, and Z where it states none, or none at all."""
    gravity = (world or {}).get("gravity")
    return unit(_scaled(gravity, -1.0)) if gravity and any(gravity) else [0.0, 0.0, 1.0]


def axes_of(direction: Vector, up: Vector) -> tuple:
    """The stream's (drag, side, lift) axes, each of length one, for a stream along 'direction'.

    Raises:
        ValueError: the stream goes straight up or down, so there is no telling its side from its lift.
    """
    drag = unit(direction)
    side = _cross(up, drag)
    if _size(side) < 1e-6:
        raise ValueError("a stream straight along the world's up has no lift and no side")
    side = unit(side)
    return drag, side, _cross(drag, side)


def turned(direction: Vector, up: Vector, yaw: float = 0.0, pitch: float = 0.0) -> list:
    """A stream's direction turned by 'yaw' degrees about 'up' and tilted by 'pitch' (positive: it goes up as well)."""
    along = unit(direction)
    angle = math.radians(yaw)
    # Rodrigues: about the world's up.
    along = _plus(
        _plus(_scaled(along, math.cos(angle)), _scaled(_cross(up, along), math.sin(angle))),
        _scaled(up, _dot(up, along) * (1.0 - math.cos(angle))),
    )
    if not pitch:
        return along
    _drag, _side, lift = axes_of(along, up)
    angle = math.radians(pitch)
    return _plus(_scaled(along, math.cos(angle)), _scaled(lift, math.sin(angle)))


class Reference(typing.NamedTuple):
    """What the coefficients are made with: an area in m^2, a length in m, and the point, in mm, the moments are about."""

    area: float
    length: float
    point: Vector


class Stream(typing.NamedTuple):
    """The flow asked about: how fast, in m/s, which way, in what density, in kg/m^3, and which way is up."""

    speed: float
    direction: Vector
    density: float
    up: Vector

    @property
    def pressure(self) -> float:
        """The dynamic pressure, in Pa."""
        return 0.5 * self.density * self.speed**2


class Standing(typing.NamedTuple):
    """The object where it stands: its mass in kg, where that is centred (mm), and what it stands on.

    'support' is the corners of what touches the ground, in mm, counter-clockwise
    from above, or empty; 'friction' what it grips the ground with, or None;
    'gravity' how hard it is pulled down, in m/s^2.
    """

    mass: typing.Optional[float]
    center: typing.Optional[Vector]
    gravity: float
    support: typing.Sequence[Vector] = ()
    friction: typing.Optional[float] = None


def completed(measured: dict, stream: Stream, reference: Reference) -> dict:
    """What an implementation measured, with what follows from it and it did not say; what it said is never changed.

    From a ``force`` its parts along the stream's axes and the coefficients, and
    the force from its parts where it answered with those; where the force acts;
    and what the coefficients were made with.

    One that answers with a ``drag`` and no lift - a wind code's force
    coefficient has none - measured no lift, which is not a lift of nought: there
    is no 'force', no 'lift' and nothing that turns on either.
    """
    found = dict(measured)
    axes = axes_of(stream.direction, stream.up)
    named = dict(zip(("drag", "side", "lift"), axes))
    if found.get("force") is None and all(found.get(name) is not None for name in named):
        found["force"] = [0.0, 0.0, 0.0]
        for name, axis in named.items():
            found["force"] = _plus(found["force"], _scaled(axis, found[name]))
    force, moment = found.get("force"), found.get("moment")
    if force is not None:
        for name, axis in named.items():
            found.setdefault(name, _dot(force, axis))
    if stream.speed > 0.0:
        found.setdefault("dynamic_pressure", stream.pressure)
    pressing = stream.pressure * reference.area
    if pressing > 0.0:
        for name, coefficient in (("drag", "cd"), ("lift", "cl"), ("side", "cs")):
            if found.get(name) is not None:
                found.setdefault(coefficient, found[name] / pressing)
        if moment is not None and reference.length > 0.0:
            found.setdefault("cm", _dot(moment, axes[1]) / (pressing * reference.length))
    if stream.pressure > 0.0 and found.get("drag") is not None:
        found.setdefault("drag_area", found["drag"] / stream.pressure)
    pushing = pushed(found, stream)
    if pushing is not None and moment is not None and _size(pushing) > 0.0:
        # The point of the force's line nearest to the one its moment is about.
        arm = _scaled(_cross(pushing, moment), 1000.0 / _dot(pushing, pushing))
        found.setdefault("center_of_pressure", _plus(reference.point, arm))
    return found


def pushed(measured: dict, stream: Stream) -> typing.Optional[list]:
    """The force on the object as far as it is known: all of it, or, of an answer without a lift, its drag and its side."""
    force, drag = measured.get("force"), measured.get("drag")
    if force is not None:
        return list(force)
    if drag is None:
        return None
    along, across, _lift = axes_of(stream.direction, stream.up)
    return _plus(_scaled(along, drag), _scaled(across, measured.get("side") or 0.0))


def without_end(name: str, value) -> typing.Optional[str]:
    """What is said of the measurement 'name' in place of 'value' where that is 'UNBOUNDED', and None where it is a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < UNBOUNDED:
        return None
    return WITHOUT_END.get(name)


def _over(holding: float, moving: float) -> float:
    """What holds over what moves, no more than 'UNBOUNDED', and nought where nothing holds."""
    if holding <= 0.0:
        return 0.0
    return min(holding / moving, UNBOUNDED) if moving > 0.0 else UNBOUNDED


def _speed(stream: Stream, margin: float) -> float:
    """The speed at which a margin comes to 1, everything that moves the object going with its square.

    'UNBOUNDED' as the margin is, where no speed of this stream moves it: a
    square root of that would read as a speed somebody had worked out. Not asked of
    a fluid that stands still, whose forces are a rotor's and go with no speed.
    """
    return UNBOUNDED if margin >= UNBOUNDED else stream.speed * math.sqrt(margin)


def standing(measured: dict, stream: Stream, reference: Reference, object_: Standing) -> dict:
    """Whether the flow tips the object over, slides it or lifts it off, as far as what is known of it goes.

    Tipping is about the edge of the support polygon it goes over first: the
    downwind one of a symmetrical object square to the stream, and not always of
    another. Sliding is held to all of the force along the ground, the side of it
    as well as the drag. What lifts it off is said of a lift that was measured,
    and the other two are held to as much of the force as was.
    """
    found: dict = {}
    force, moment = pushed(measured, stream), measured.get("moment")
    if force is None or not object_.mass or object_.gravity <= 0.0:
        return found
    weight = object_.mass * object_.gravity
    up = stream.up
    lifting = _dot(force, up)
    along = _size(_minus(force, _scaled(up, lifting)))

    if measured.get("force") is not None:
        margin = _over(weight, lifting)
        found["liftoff_margin"] = margin
        if stream.speed > 0.0:
            found["liftoff_speed"] = _speed(stream, margin)
    if object_.friction is not None:
        margin = _over(object_.friction * (weight - lifting), along)
        found["sliding_margin"] = margin
        # Both what slides it and what it presses the ground with go with the speed squared.
        ratio = _over(object_.friction * weight, along + object_.friction * lifting)
        if stream.speed > 0.0:
            found["sliding_speed"] = _speed(stream, ratio)

    corners = list(object_.support)
    if moment is None or object_.center is None or len(corners) < 3:
        return found
    edges = []
    for start, end in zip(corners, corners[1:] + corners[:1]):
        if _size(_minus(end, start)) <= 0.0:
            continue
        # Outwards, the corners being counter-clockwise from above.
        outwards = _cross(unit(_minus(end, start)), up)
        about = _plus(moment, _scaled(_cross(_minus(reference.point, start), force), 1e-3))
        overturning = _dot(about, _cross(up, outwards))
        restoring = weight * _dot(_minus(start, object_.center), outwards) * 1e-3
        edges.append((_over(restoring, overturning), overturning, restoring))
    if edges:
        margin, overturning, restoring = min(edges, key=lambda edge: (edge[0], -edge[1]))
        found["overturning_moment"], found["restoring_moment"] = overturning, restoring
        found["tipping_margin"] = margin
        if stream.speed > 0.0:
            found["tipping_speed"] = _speed(stream, margin)
    return found


def shedding(stream: Stream, width: float) -> float:
    """About how often, in Hz, a bluff body 'width' metres across the stream sheds vortices in it."""
    return STROUHAL * stream.speed / width


def pitching(moment: Vector, stream: Stream) -> float:
    """How much of 'moment' turns the end that meets the stream up, in N·m."""
    return _dot(moment, axes_of(stream.direction, stream.up)[1])


def over_pitch(
    lift: typing.Sequence[typing.Optional[float]],
    turning: typing.Sequence[typing.Optional[float]],
    reference: Reference,
    nose_to_tail: Vector,
    center,
) -> dict:
    """Where a pitch sweep's change of lift acts, and how far ahead of it the mass is centred, in reference lengths.

    'lift', in N, and 'turning', the 'pitching' moment about the reference's
    point in N·m, are at each pitch, and all at one speed: the forces and not the
    coefficients, whose area is another at each pitch where it is the frontal
    one. 'nose_to_tail' is the stream's direction at no pitch. Nothing where the
    lift does not change.

    This is a reading for small angles. The lift is across the stream as it is
    tilted, and the arm it is given is along the level one, where what turns the
    object about a point on its axis is the force across the axis: the lift by the
    cosine of the pitch, with the drag by its sine. So where the lift acts, as a
    distance from the reference's point, is out by one less the cosine, 1.5 % at 10
    degrees, and by the drag over the lift's change in a radian: under 1 % for a
    wing, and much more for a bluff body, whose lift hardly answers to its pitch.
    Beyond 10 degrees either way, or past the stall, where the lift's change is no
    straight line, there is no one point to find.
    """
    count = len(lift)
    lift, turning = [value for value in lift if value is not None], [value for value in turning if value is not None]
    if count < 2 or not len(lift) == len(turning) == count:
        return {}
    mean_lift, mean_turning = sum(lift) / count, sum(turning) / count
    spread = sum((value - mean_lift) ** 2 for value in lift)
    if spread <= 1e-12 * max(1.0, max(abs(value) for value in lift) ** 2):
        return {}
    slope = sum((a - mean_lift) * (b - mean_turning) for a, b in zip(lift, turning)) / spread
    # Lift acting behind the point turns the nose down.
    behind = -slope * 1000.0
    along = unit(nose_to_tail)
    found: dict = {"neutral_point": _plus(reference.point, _scaled(along, behind))}
    if center is not None and reference.length > 0.0:
        ahead = behind - _dot(_minus(center, reference.point), along)
        found["static_margin"] = ahead / (reference.length * 1000.0)
    return found


def lift_slope(cl: typing.Sequence[typing.Optional[float]], pitches: typing.Sequence[float]) -> dict:
    """How much a lift coefficient rises in a radian of pitch: the straight line through a sweep's points.

    Nothing where some point has no lift. A wing's lift is a straight line up to
    near its stall, and a sweep that goes past it draws a line through a bend.
    """
    known = [value for value in cl if value is not None]
    if len(known) != len(pitches) or len(known) < 2:
        return {}
    angles = [math.radians(pitch) for pitch in pitches]
    mean_angle, mean = sum(angles) / len(angles), sum(known) / len(known)
    spread = sum((angle - mean_angle) ** 2 for angle in angles)
    return {"lift_slope": sum((angle - mean_angle) * (value - mean) for angle, value in zip(angles, known)) / spread}
