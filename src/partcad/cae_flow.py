#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a flow around an object is asked under: its stream, the ground, and what its coefficients are made with.

The keys of a ``cfd:`` scenario with ``domain: around``
(docs/design/analysis-framework.md, section 8.2), beside the world it names
('partcad.scene_world')::

    stream:
      speed: 20 m/s               # or a list of them
      direction: [1, 0, 0]        # in the scene's frame; +X by default
      yaw: [0, 45, 90]            # degrees about the world's up
      pitch: 0                    # degrees; positive has the stream go up as well
    ground: fixed                 # none, fixed or moving
    reference:
      area: frontal               # or an area, of a wing's planform
      length: 0.9 m               # the object's own along the stream by default
      point: [0, 0, 450]          # or a port's name; the centre of mass by default
    offset: [[0, 0, 0], [0, 0, 1], 90]
    disk: {prop-mount: 6 N}       # read with the ports, in 'partcad.cae'

**A sweep.** ``speed``, ``yaw`` and ``pitch`` may each be a list, and the scenario
is then asked at every combination of them, a run each ('points'). A point is
its own question: its own record, and its own key in the cache, so that another
angle added to the list solves one more and no more.

Nothing here touches a geometry or asks a solver anything.
"""

from __future__ import annotations

import itertools
import math
import typing

from . import cae_derived

STREAM = "stream"
GROUND = "ground"
REFERENCE = "reference"
OFFSET = "offset"
DISK = "disk"
# Of a flow through the object: how much comes in at an inlet.
FLOW = "flow"

SPEED = "speed"
DIRECTION = "direction"
YAW = "yaw"
PITCH = "pitch"
STREAM_KEYS = (SPEED, DIRECTION, YAW, PITCH)
# The ones a sweep is of, in the order its points go through them: the last the fastest.
SWEPT = (SPEED, PITCH, YAW)

NONE = "none"
FIXED = "fixed"
MOVING = "moving"
GROUNDS = (NONE, FIXED, MOVING)

AREA = "area"
LENGTH = "length"
POINT = "point"
FRONTAL = "frontal"

# More points than this is a mistake in a list, and hours of a solver.
MAX_POINTS = 64

SPEED_UNITS = {"m/s": 1.0, "km/h": 1 / 3.6, "kph": 1 / 3.6, "mph": 0.44704, "kn": 1852 / 3600, "ft/s": 0.3048}
# To metres and to square metres, which coefficients are made with.
LENGTH_UNITS = {"mm": 1e-3, "cm": 1e-2, "m": 1.0, "in": 0.0254, "ft": 0.3048}
_CUBIC_METRES = {"m^3": 1.0, "m³": 1.0, "m3": 1.0, "cm^3": 1e-6, "l": 1e-3, "ml": 1e-6}
# To m^3/s. A gallon a minute is the US one.
FLOW_UNITS = {
    **{
        "%s/%s" % (volume, time): size / seconds
        for volume, size in _CUBIC_METRES.items()
        for time, seconds in (("s", 1.0), ("min", 60.0), ("h", 3600.0))
    },
    "gpm": 231 * 0.0254**3 / 60.0,
    "cfm": 0.3048**3 / 60.0,
}
AREA_UNITS = {unit + power: size**2 for unit, size in LENGTH_UNITS.items() for power in ("^2", "²", "2")}


def _quantity(value, what: str, units: dict, default: str, kind: str, still: bool = False) -> float:
    from . import cae as pc_cae

    number, unit = pc_cae._number_and_unit(value, what, units, default, kind)
    if still and number == 0.0:
        return 0.0
    if not math.isfinite(number) or number <= 0.0:
        raise pc_cae.CaeConfigError("%s is not %s: %r is not more than nought" % (what, kind, value))
    return number * units[unit]


def parse_speed(value, what: str = "'cfd: stream: speed:'") -> float:
    """A speed in m/s, which a bare number is in. Nought is one: what floats, or a rotor's hover."""
    return _quantity(value, what, SPEED_UNITS, "m/s", "a speed", still=True)


def parse_flow_rate(value, what: str = "'cfd: flow:'") -> float:
    """How much comes in at an inlet, in m^3/s, which a bare number is in."""
    return _quantity(value, what, FLOW_UNITS, "m^3/s", "a flow rate")


def parse_inlet_speed(value, what: str = "'cfd: speed:'") -> float:
    """How fast it comes in, over the whole of an inlet, in m/s, which a bare number is in."""
    return _quantity(value, what, SPEED_UNITS, "m/s", "a speed")


def _angle(value, what: str) -> float:
    from . import cae as pc_cae

    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise pc_cae.CaeConfigError("%s is a number of degrees; got %r" % (what, value))
    return float(value)


def _vector(value, what: str) -> list:
    from . import cae as pc_cae

    numbers = isinstance(value, (list, tuple)) and all(
        isinstance(each, (int, float)) and not isinstance(each, bool) and math.isfinite(each) for each in value
    )
    if not numbers or len(value) != 3:
        raise pc_cae.CaeConfigError("%s is a list of three numbers; got %r" % (what, value))
    return [float(each) for each in value]


def _mapping(value, what: str, keys: tuple) -> dict:
    from . import cae as pc_cae

    if not isinstance(value, dict):
        raise pc_cae.CaeConfigError("%s is a mapping of %s; got %r" % (what, pc_cae._listed(list(keys)), value))
    unknown = [str(key) for key in value if key not in keys]
    if unknown:
        raise pc_cae.CaeConfigError(
            "%s does not take '%s': it takes %s" % (what, "', '".join(unknown), pc_cae._listed(list(keys)))
        )
    return value


def parse_stream(value, what: str = "'cfd: stream:'") -> dict:
    """``stream:`` -- how fast the fluid goes, and which way: each of 'SWEPT' a number, or a list of them for a sweep."""
    from . import cae as pc_cae

    value = _mapping(value, what, STREAM_KEYS)
    if value.get(SPEED) is None:
        raise pc_cae.CaeConfigError("%s says no 'speed', such as '20 m/s'" % what)

    def one_or_more(key, parse, default):
        stated = value.get(key)
        if stated is None:
            return default
        named = "%s %s:'" % (what[:-1], key)
        if not isinstance(stated, (list, tuple)):
            return parse(stated, named)
        if not stated:
            raise pc_cae.CaeConfigError("%s is an empty list, and so asks nothing" % named)
        found = [parse(each, named) for each in stated]
        if len(set(found)) != len(found):
            raise pc_cae.CaeConfigError("%s names one value twice: %r" % (named, stated))
        return found

    direction = [1.0, 0.0, 0.0]
    if value.get(DIRECTION) is not None:
        direction = _vector(value[DIRECTION], "%s direction:'" % what[:-1])
        if not any(direction):
            raise pc_cae.CaeConfigError("%s direction:' goes nowhere" % what[:-1])
    stream = {
        SPEED: one_or_more(SPEED, parse_speed, None),
        DIRECTION: direction,
        YAW: one_or_more(YAW, _angle, 0.0),
        PITCH: one_or_more(PITCH, _angle, 0.0),
    }
    pitches = stream[PITCH] if isinstance(stream[PITCH], list) else [stream[PITCH]]
    if any(abs(pitch) >= 90.0 for pitch in pitches):
        raise pc_cae.CaeConfigError("%s pitch:' is less than 90 degrees either way" % what[:-1])
    count = len(points(stream) or [None])
    if count > MAX_POINTS:
        raise pc_cae.CaeConfigError(
            "%s asks for %d points, a run of the solver each, and no more than %d are run" % (what, count, MAX_POINTS)
        )
    return stream


def parse_ground(value, what: str = "'cfd: ground:'") -> str:
    """``ground:`` -- whether there is a floor and whether it goes with the fluid: one of 'GROUNDS'."""
    from . import cae as pc_cae

    if value not in GROUNDS:
        raise pc_cae.CaeConfigError("%s is %s; got %r" % (what, " or ".join("'%s'" % each for each in GROUNDS), value))
    return value


def parse_reference(value, what: str = "'cfd: reference:'") -> dict:
    """``reference:`` -- what the coefficients are made with, each only where it is stated.

    ``area`` in m^2, or 'frontal'; ``length`` in m, a bare number being
    millimetres as every length of a package is; ``point`` a place of the
    object, in mm in its own frame, or the name of one of its ports.
    """
    from . import cae as pc_cae

    value = _mapping(value, what, (AREA, LENGTH, POINT))
    found: dict = {}
    if value.get(AREA) is not None:
        named = "%s area:'" % what[:-1]
        found[AREA] = FRONTAL if value[AREA] == FRONTAL else _quantity(value[AREA], named, AREA_UNITS, "m^2", "an area")
    if value.get(LENGTH) is not None:
        found[LENGTH] = _quantity(value[LENGTH], "%s length:'" % what[:-1], LENGTH_UNITS, "mm", "a length")
    point = value.get(POINT)
    if point is not None:
        if isinstance(point, str) and point.strip():
            found[POINT] = point
        elif isinstance(point, str):
            raise pc_cae.CaeConfigError("%s point:' names no port" % what[:-1])
        else:
            found[POINT] = _vector(point, "%s point:'" % what[:-1])
    return found


def parse_offset(value, what: str = "'cfd: offset:'") -> list:
    """``offset:`` -- where in its scene the object is, as a location is written: [[x, y, z], [axis], degrees]."""
    from . import cae as pc_cae
    from .geom import Location

    try:
        return Location(value).as_packed()
    except Exception as e:  # pylint: disable=broad-except
        raise pc_cae.CaeConfigError(
            "%s is a location, such as [[0, 0, 100], [0, 0, 1], 90]; got %r: %s" % (what, value, e)
        ) from e


def swept(stream: typing.Optional[dict]) -> list:
    """The keys of 'stream' that are a sweep, in the order its points go through them."""
    return [key for key in SWEPT if isinstance((stream or {}).get(key), list)]


def still(stream: typing.Optional[dict]) -> bool:
    """Whether the fluid stands still at a point of 'stream': a hover, where anything moves it at all."""
    speed = (stream or {}).get(SPEED)
    return 0.0 in speed if isinstance(speed, list) else speed == 0.0


def points(stream: typing.Optional[dict]) -> typing.Optional[list]:
    """The points a sweep is asked at, in order, each {key: value} of what is swept; None for no sweep."""
    keys = swept(stream)
    if stream is None or not keys:
        return None
    return [dict(zip(keys, values)) for values in itertools.product(*(stream[key] for key in keys))]


def point_name(point: dict) -> str:
    """What a point is called: 'yaw=45', 'speed=10, yaw=45'."""
    return ", ".join("%s=%g" % item for item in point.items())


def at(stream: dict, point: dict) -> dict:
    """'stream' at one point of its sweep."""
    return {**stream, **point}


def of_velocity(velocity: typing.Sequence[float]) -> dict:
    """The stream a medium that moves is: what a scenario that states none is asked in."""
    return {
        SPEED: math.sqrt(sum(float(each) ** 2 for each in velocity)),
        DIRECTION: [float(each) for each in velocity],
        YAW: 0.0,
        PITCH: 0.0,
    }


def resolved(stream: dict, up: typing.Sequence[float], density: float) -> cae_derived.Stream:
    """One point's stream as the numbers a flow is asked with: its direction turned and tilted, of length one."""
    direction = cae_derived.turned(stream[DIRECTION], up, stream[YAW], stream[PITCH])
    return cae_derived.Stream(stream[SPEED], direction, density, list(up))
