#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How long a G-code program takes on a printer: a trapezoid planner with Marlin's classic jerk, over every move.

It reads the **program** rather than the route PartCAD built it from, so that one
estimator times PartCAD's own route and, later, a slicer's (docs/design/additive.md,
section 9.3). The model is the one Marlin firmware plans with and PrusaSlicer's
estimate uses:

* **Each move** is a trapezoid at its feed (`F`, or the rapid speed for `G0`),
  each axis held to its own top speed, and to its own acceleration within the
  move's (extruding, travel or retract).
* **Junctions**: the speed a move may enter at is limited by Marlin's classic
  jerk rule, axis by axis.
* **Look-ahead**: a backward pass from rest at the end, then a forward pass from
  rest at the start. A dwell (`G4`) or homing (`G28`) empties the planner, so
  it is a stop.
* **The figure** is the sum of the trapezoids' times, and the dwells.

Checked against PrusaSlicer 2.7.2's own estimate of its own G-code at the same
machine limits: within 0.4% on four parts, and held to 1% of the file in
`tests/partcad/unit/data/` by `tests/partcad/unit/test_print_time.py`. Heating,
homing and anything a program does not move is not counted.

Standard library only, so it lives in the core and times any implementation's
route file. Units: mm and seconds; `F` in the file is per minute. CPU work: a
caller on an event loop runs it with `asyncio.to_thread`.
"""

import math
import re

# Raise with any change that changes what 'estimate' answers: a route's stats
# carry the version they were timed by, and a remembered route timed by another
# is timed again ('Shape._time_print_async').
VERSION = 2

AXES = "XYZE"
WORD = re.compile(r"([A-Z])([-+]?[0-9]*\.?[0-9]+)")
# RS-274's own comment, which PartCAD's route writes its header in. Taken out
# before the words are read: "(object: g1x5)" is a name, not a move.
COMMENT = re.compile(r"\([^)]*\)")

# How long a straight piece of an arc is, at most, in mm: what Marlin cuts a
# 'G2'/'G3' into (MM_PER_ARC_SEGMENT).
ARC_SEGMENT = 1.0


class Limits:
    """What the printer can do: its travel speed, its accelerations, its jerk and any top speed per axis.

    Nothing here has a default, because there is no common printer to assume:
    a bed-slinger travels at 150 mm/s and accelerates at 1000 mm/s², a CoreXY
    machine at 500 mm/s and 20000 mm/s², and the same program takes three
    times as long on one as on the other. The printer says them
    ('Limits.from_printer', from its 'fff:' subsection), or the program is not
    timed.

    'jerk' is Marlin's classic jerk, one figure for every axis or one per axis
    (X, Y, Z, E). A top speed or acceleration per axis is what a slicer's
    machine limits state and a part's printer does not: None leaves the axis
    unlimited, so that only the head's own speed and acceleration bind.
    """

    def __init__(
        self,
        rapid,
        accel_extruding,
        jerk,
        accel_travel=None,
        accel_retracting=None,
        max_feed=None,
        max_accel=None,
        min_feed=0.0,
        min_travel_feed=0.0,
    ):
        self.accel_extruding = float(accel_extruding)
        self.accel_travel = float(self.accel_extruding if accel_travel is None else accel_travel)
        self.accel_retracting = float(self.accel_extruding if accel_retracting is None else accel_retracting)
        self.max_feed = _per_axis(max_feed)
        self.max_accel = _per_axis(max_accel)
        self.jerk = _per_axis(jerk)
        self.rapid = float(rapid)
        self.min_feed = float(min_feed)
        self.min_travel_feed = float(min_travel_feed)
        for name, value in (("rapid", self.rapid), ("acceleration", self.accel_extruding)):
            if not value > 0:
                raise ValueError("a printer's %s has to be above 0, not %r" % (name, value))

    @classmethod
    def from_printer(cls, travel, acceleration, jerk) -> "Limits":
        """The limits a part's printer states: 'travel' and 'jerk' in mm/min, as every feed is read, 'acceleration' in mm/s²."""
        return cls(rapid=float(travel) / 60.0, accel_extruding=float(acceleration), jerk=float(jerk) / 60.0)

    def to_data(self) -> dict:
        """These limits as plain data, with the estimator's version: what a timed route says it was timed by."""
        return {
            "version": VERSION,
            "rapid": self.rapid,
            "accelExtruding": self.accel_extruding,
            "accelTravel": self.accel_travel,
            "accelRetracting": self.accel_retracting,
            "maxFeed": [_finite(value) for value in self.max_feed],
            "maxAccel": [_finite(value) for value in self.max_accel],
            "jerk": [_finite(value) for value in self.jerk],
        }


def _per_axis(value) -> tuple:
    """One figure for each of X, Y, Z and E: four as given, one repeated, or None for no limit."""
    if value is None:
        return (math.inf,) * len(AXES)
    if isinstance(value, (int, float)):
        return (float(value),) * len(AXES)
    values = tuple(math.inf if each is None else float(each) for each in value)
    if len(values) != len(AXES):
        raise ValueError("one figure per axis is %d of them (%s), not %d" % (len(AXES), AXES, len(values)))
    return values


def _finite(value: float):
    """A figure as JSON carries it: None for no limit."""
    return None if math.isinf(value) else value


class _Block:
    __slots__ = ("length", "nominal", "accel", "axis_speed", "max_entry", "entry", "safe")


# What '_moves' yields for a dwell in place of a move: (None, seconds, None).
_DWELL = None


def _arc(start, words, scale, absolute, clockwise):
    """The end points of the straight pieces an arc is cut into, in the XY plane ('G17'), with Z and E shared out."""
    end = list(start)
    for i, axis in enumerate(AXES[:3]):
        if axis in words:
            value = words[axis] * scale
            end[i] = value if absolute else start[i] + value
    cx = start[0] + words.get("I", 0.0) * scale
    cy = start[1] + words.get("J", 0.0) * scale
    if "R" in words and "I" not in words and "J" not in words:
        # The centre from the radius: on the bisector of the chord, the shorter
        # arc for a positive R.
        r = words["R"] * scale
        dx, dy = end[0] - start[0], end[1] - start[1]
        chord = math.hypot(dx, dy)
        if chord <= 1e-9 or abs(r) < chord / 2.0:
            return [end]
        h = math.sqrt(max(r * r - chord * chord / 4.0, 0.0))
        side = (-1.0 if clockwise else 1.0) * (1.0 if r > 0 else -1.0)
        cx = start[0] + dx / 2.0 - side * h * dy / chord
        cy = start[1] + dy / 2.0 + side * h * dx / chord
    radius = math.hypot(start[0] - cx, start[1] - cy)
    a0 = math.atan2(start[1] - cy, start[0] - cx)
    a1 = math.atan2(end[1] - cy, end[0] - cx)
    sweep = a1 - a0
    if clockwise and sweep >= -1e-12:
        sweep -= 2.0 * math.pi
    elif not clockwise and sweep <= 1e-12:
        sweep += 2.0 * math.pi
    count = max(1, int(math.ceil(abs(sweep) * radius / ARC_SEGMENT)))
    points = []
    for k in range(1, count + 1):
        t = k / count
        angle = a0 + sweep * t
        points.append(
            [cx + radius * math.cos(angle), cy + radius * math.sin(angle), start[2] + (end[2] - start[2]) * t, None]
        )
    points[-1][0], points[-1][1] = end[0], end[1]
    return points


def _moves(text):
    """Every move as (delta of X, Y, Z, E, feed in mm/s or None for a rapid, whether it is a rapid); a dwell as (None, seconds, None)."""
    pos = [0.0, 0.0, 0.0, 0.0]
    absolute, absolute_e, scale = True, True, 1.0
    feed = None
    for raw in text.splitlines():
        line = COMMENT.sub(" ", raw.split(";", 1)[0]).strip().upper()
        if not line:
            continue
        words = dict((k, float(v)) for k, v in WORD.findall(line))
        g = words.get("G")
        m = words.get("M")
        if m == 82:
            absolute_e = True
        elif m == 83:
            absolute_e = False
        if g is None:
            continue
        if g == 20:
            scale = 25.4
        elif g == 21:
            scale = 1.0
        elif g == 90:
            absolute, absolute_e = True, True
        elif g == 91:
            absolute, absolute_e = False, False
        elif g == 92:
            for i, a in enumerate(AXES):
                if a in words:
                    pos[i] = words[a] * scale
        elif g == 28:
            # Homing is not counted; where it leaves the head is, and that it
            # stopped: nothing before it runs on into what comes after.
            named = [a for a in AXES[:3] if a in words] or list(AXES[:3])
            for a in named:
                pos[AXES.index(a)] = 0.0
            yield _DWELL, 0.0, None
        elif g == 4:
            # A stop whatever it waits for: 'G4 P0' is how a program says
            # "finish the moves".
            yield _DWELL, max(0.0, words.get("S", 0.0) + words.get("P", 0.0) / 1000.0), None
        elif g in (0, 1, 2, 3):
            if "F" in words:
                feed = words["F"] * scale / 60.0
            if g in (2, 3):
                e_end = pos[3]
                if "E" in words:
                    e_end = pos[3] + words["E"] * scale if not absolute_e else words["E"] * scale
                points = _arc(pos, words, scale, absolute, g == 2)
                total_e = e_end - pos[3]
                e_start = pos[3]
                for k, point in enumerate(points, start=1):
                    point[3] = e_start + total_e * k / len(points)
                    delta = [t - p for t, p in zip(point, pos)]
                    pos = point
                    if any(abs(d) > 1e-9 for d in delta):
                        yield delta, feed, False
                continue
            target = list(pos)
            for i, a in enumerate(AXES):
                if a in words:
                    value = words[a] * scale
                    rel = (not absolute_e) if a == "E" else (not absolute)
                    target[i] = pos[i] + value if rel else value
            delta = [t - p for t, p in zip(target, pos)]
            pos = target
            if any(abs(d) > 1e-9 for d in delta):
                yield delta, (None if g == 0 else feed), g == 0


def _block(delta, feed, rapid, limits, prev):
    """One move as the planner holds it: its length, its top speed and acceleration, and the speeds it may join at."""
    xyz = math.sqrt(delta[0] ** 2 + delta[1] ** 2 + delta[2] ** 2)
    length = xyz if xyz > 1e-9 else abs(delta[3])
    nominal = limits.rapid if (rapid or feed is None) else feed
    travel = abs(delta[3]) <= 1e-9
    nominal = max(nominal, limits.min_travel_feed if travel else limits.min_feed)
    # Each axis within its own top speed.
    for i in range(4):
        if delta[i] != 0.0:
            axis = abs(delta[i]) / length * nominal
            if axis > limits.max_feed[i]:
                nominal *= limits.max_feed[i] / axis
    if xyz <= 1e-9:
        accel = limits.accel_retracting
    elif travel:
        accel = limits.accel_travel
    else:
        accel = limits.accel_extruding
    for i in range(4):
        if delta[i] != 0.0:
            axis_accel = abs(delta[i]) / length * accel
            if axis_accel > limits.max_accel[i]:
                accel *= limits.max_accel[i] / axis_accel
    b = _Block()
    b.length, b.nominal, b.accel = length, nominal, accel
    b.axis_speed = [d / length * nominal for d in delta]
    # Marlin's classic jerk: the speed it can start from, or stop to, at once...
    safe = nominal
    limited = False
    for i in range(4):
        jerk = abs(b.axis_speed[i])
        if jerk > limits.jerk[i]:
            if limited:
                mjerk = limits.jerk[i] * nominal
                if jerk * safe > mjerk:
                    safe = mjerk / jerk
            else:
                safe *= limits.jerk[i] / jerk
                limited = True
    b.safe = safe
    # ...and through the junction with the move before it.
    if prev is not None and prev.nominal > 1e-9:
        vmax = min(nominal, prev.nominal)
        smaller = vmax / prev.nominal
        factor, limited = 1.0, False
        for i in range(4):
            v_exit = prev.axis_speed[i] * smaller
            v_entry = b.axis_speed[i]
            if limited:
                v_exit *= factor
                v_entry *= factor
            if v_exit > v_entry:
                jerk = (v_exit - v_entry) if (v_entry > 0 or v_exit < 0) else max(v_exit, -v_entry)
            else:
                jerk = (v_entry - v_exit) if (v_entry < 0 or v_exit > 0) else max(-v_exit, v_entry)
            if jerk > limits.jerk[i]:
                factor *= limits.jerk[i] / jerk
                limited = True
        if limited:
            vmax *= factor
        if prev.safe > vmax * 0.99 and safe > vmax * 0.99:
            vmax = safe
        b.max_entry = vmax
    else:
        b.max_entry = safe
    return b


def _plan(blocks) -> float:
    """Seconds a run of moves takes from rest to rest: backward, then forward, then each trapezoid."""
    n = len(blocks)
    exit_speed = 0.0
    for k in range(n - 1, -1, -1):
        b = blocks[k]
        b.entry = min(b.max_entry, math.sqrt(exit_speed**2 + 2.0 * b.accel * b.length))
        exit_speed = b.entry
    entry = 0.0
    total = 0.0
    for k in range(n):
        b = blocks[k]
        v0 = min(b.entry, entry) if k else 0.0
        nxt = blocks[k + 1].entry if k + 1 < n else 0.0
        v1 = min(nxt, math.sqrt(v0**2 + 2.0 * b.accel * b.length))
        if k + 1 < n:
            blocks[k + 1].entry = v1
        a, vc, length = b.accel, b.nominal, b.length
        d_acc = (vc * vc - v0 * v0) / (2 * a)
        d_dec = (vc * vc - v1 * v1) / (2 * a)
        if d_acc + d_dec > length:
            d_acc = max(0.0, min(length, (2 * a * length + v1 * v1 - v0 * v0) / (4 * a)))
            vp = math.sqrt(max(v0 * v0 + 2 * a * d_acc, 0.0))
            total += (vp - v0) / a + (vp - v1) / a
        else:
            total += (vc - v0) / a + (vc - v1) / a + (length - d_acc - d_dec) / vc
        entry = v1
    return total


def _estimate(text, limits):
    """(seconds, seconds at constant feed, extruded length by feed in mm/s)."""
    blocks = []
    flat = 0.0
    total = 0.0
    feeds = {}
    prev = None
    for delta, feed, rapid in _moves(text):
        if delta is None:
            # The planner empties before a dwell: a stop, then the wait.
            assert feed is not None
            total += _plan(blocks) + feed
            flat += feed
            blocks, prev = [], None
            continue
        b = _block(delta, feed, rapid, limits, prev)
        flat += b.length / b.nominal
        if delta[3] > 1e-9 and (delta[0] or delta[1] or delta[2]):
            key = round(b.nominal, 3)
            feeds[key] = feeds.get(key, 0.0) + b.length
        blocks.append(b)
        prev = b
    total += _plan(blocks)
    return total, flat, feeds


def estimate(text, limits):
    """Seconds the program takes, and the same at constant feed (no acceleration), for comparison."""
    total, flat, _feeds = _estimate(text, limits)
    return total, flat


def summary(text, limits) -> dict:
    """What a route's stats say about its time: the estimate, the constant-feed figure and what it was timed by.

    'model' is the limits, with the extrusion feed most of the print is laid at
    ('feed', mm/s), which is what a reader needs to make sense of the figure.
    """
    total, flat, feeds = _estimate(text, limits)
    model = limits.to_data()
    model["feed"] = max(feeds.items(), key=lambda item: (item[1], item[0]))[0] if feeds else None
    return {"seconds": total, "constant_feed_seconds": flat, "model": model}


def describe(seconds) -> str:
    """A duration as a person says it: '45 s', '21 min', '1 h 09 min'."""
    s = int(round(float(seconds)))
    if s < 60:
        return "%d s" % s
    minutes = int(round(s / 60.0))
    if minutes < 60:
        return "%d min" % minutes
    return "%d h %02d min" % (minutes // 60, minutes % 60)


def hms(seconds) -> str:
    """A duration to the second: '1h 09m 04s'."""
    s = int(round(seconds))
    return "%dh %02dm %02ds" % (s // 3600, (s % 3600) // 60, s % 60)
