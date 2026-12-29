#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A printer's program, as the actions Dawn follows it by.

Dawn reads G-code, but not a printer's: to it `M106` and `M101` say that material
is being laid and `M107` and `M103` that it is not, where a printer reads the
first pair as its fan and says that it lays by turning the extruder (`E`). So the
program is read here the way a printer reads it (`moves`), and written out again
as what Dawn's control module takes (`actions`): one command per record, the
extruder said out loud, and the time step each is solved in.

Everything is in millimetres and seconds, and in a frame of Dawn's: the print is
centred on the bed, whose top is at zero (`Frame`).
"""

import json
import math
import re

_WORD = re.compile(r"([A-Z])\s*([-+]?(?:[0-9]+\.?[0-9]*|\.[0-9]+))")
_COMMENT = re.compile(r"\([^)]*\)|;.*")

# How a slicer says what the lines after it are: PrusaSlicer's and Cura's
# ';TYPE:', OrcaSlicer's '; FEATURE:'.
_ROLE = re.compile(r";\s*(?:TYPE|FEATURE)\s*:\s*(.+)", re.IGNORECASE)

# What is laid beside the print rather than in it. It holds nothing up that the
# bed does not, so it is followed as time that passes and lays nothing.
_BESIDE = re.compile(r"skirt|brim|wipe|prime|purge|custom|tower|raft", re.IGNORECASE)
_SUPPORT = re.compile(r"support", re.IGNORECASE)

PRINT = "print"
SUPPORT = "support"

_INCH = 25.4

# As fast as the head is ever said to go, in mm/s: for a move the program gives no time to.
_FASTEST = 500.0

# Moves shorter than this go nowhere.
_NOWHERE = 1e-6


class ProgramError(Exception):
    """The program cannot be followed, and why."""


class Move:
    """One straight move: where from and to, how long it takes, and what it lays (None, PRINT or SUPPORT)."""

    __slots__ = ("start", "end", "seconds", "lays")

    def __init__(self, start, end, seconds, lays):
        self.start = start
        self.end = end
        self.seconds = seconds
        self.lays = lays

    @property
    def length(self):
        return math.dist(self.start, self.end)


def _arc(start, end, words, clockwise, chord):
    """The points of an arc in the bed's plane, the last being 'end': 'G2'/'G3' with 'I J' or 'R'."""
    (x0, y0, z0), (x1, y1, z1) = start, end
    if "I" in words or "J" in words:
        cx, cy = x0 + words.get("I", 0.0), y0 + words.get("J", 0.0)
    elif "R" in words:
        dx, dy = x1 - x0, y1 - y0
        reach = math.hypot(dx, dy)
        radius = words["R"]
        if reach <= _NOWHERE or reach > 2.0 * abs(radius) + 1e-3:
            raise ProgramError("an arc of radius %g cannot join its ends, %g mm apart" % (radius, reach))
        height = math.sqrt(max(radius * radius - reach * reach / 4.0, 0.0))
        # A positive radius is the shorter way round.
        side = (-1.0 if clockwise else 1.0) * (1.0 if radius > 0 else -1.0)
        cx = (x0 + x1) / 2.0 - side * height * dy / reach
        cy = (y0 + y1) / 2.0 + side * height * dx / reach
    else:
        raise ProgramError("an arc says neither its centre ('I', 'J') nor its radius ('R')")
    radius = math.hypot(x0 - cx, y0 - cy)
    begin, finish = math.atan2(y0 - cy, x0 - cx), math.atan2(y1 - cy, x1 - cx)
    turn = finish - begin
    if clockwise and turn >= -1e-9:
        turn -= 2.0 * math.pi
    elif not clockwise and turn <= 1e-9:
        turn += 2.0 * math.pi
    count = max(1, math.ceil(abs(turn) * radius / chord))
    points = []
    for k in range(1, count):
        angle = begin + turn * k / count
        points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle), z0 + (z1 - z0) * k / count))
    return points + [end]


def moves(text, feed, travel, chord):
    """The program as straight moves, in order: a list of 'Move'.

    'feed' and 'travel' (mm/min) are the speeds of a move made before the program
    names one: what the part's printer states. 'chord' (mm) is how finely an arc
    is followed.

    What comes after the last line is there until the program turns the bed down:
    a print left to stand on a hot bed is still on it. From there on it cools,
    which 'actions' follows for as long as it takes and not for as long as the
    head takes to park.
    """
    result = []
    at = [0.0, 0.0, 0.0]
    known = [False, False, False]
    extruded = 0.0
    scale, absolute, relative_e = 1.0, True, False
    speed, role = None, ""
    bed, cooling = None, None
    for line in text.splitlines():
        said = _ROLE.search(line)
        if said:
            role = said.group(1).strip()
        words = {letter: float(number) for letter, number in _WORD.findall(_COMMENT.sub(" ", line).upper())}
        g, m = words.get("G"), words.get("M")
        if m == 82:
            relative_e = False
        elif m == 83:
            relative_e = True
        elif g == 20:
            scale = _INCH
        elif g == 21:
            scale = 1.0
        elif g in (90, 91):
            # As Marlin and every firmware after it: it says how 'E' is read too,
            # until 'M82' or 'M83' says otherwise.
            absolute, relative_e = g == 90, g == 91
        elif g == 92:
            if any(axis in words for axis in "XYZ"):
                raise ProgramError(
                    "the program renames where the head is ('G92' with X, Y or Z), which is not followed"
                )
            if "E" in words:
                extruded = words["E"] * scale
        elif m in (140, 190):
            to = words.get("S", words.get("R"))
            if to is not None:
                if cooling is None and bed is not None and to < bed:
                    cooling = len(result)
                bed = to
        elif g == 4:
            seconds = words["S"] if "S" in words else words.get("P", 0.0) / 1000.0
            if seconds > 0:
                result.append(Move(tuple(at), tuple(at), seconds, None))
        elif g in (0, 1, 2, 3):
            if "F" in words:
                speed = words["F"] * scale
            target = list(at)
            for k, axis in enumerate("XYZ"):
                if axis in words:
                    target[k] = words[axis] * scale + (0.0 if absolute else at[k])
            fed = 0.0
            if "E" in words:
                fed = words["E"] * scale - (0.0 if relative_e else extruded)
                extruded += fed
            across = math.hypot(target[0] - at[0], target[1] - at[1])
            lays = None
            if fed > 0 and (across > _NOWHERE or g in (2, 3)) and not _BESIDE.search(role):
                lays = SUPPORT if _SUPPORT.search(role) else PRINT
            points = [tuple(target)]
            if g in (2, 3):
                offsets = {key: value * scale for key, value in words.items()}
                points = _arc(tuple(at), tuple(target), offsets, g == 2, chord)
            pace = speed or (feed if lays else travel)
            for point in points:
                length = math.dist(at, point)
                # Where the head is before the program first says is not known, so getting to where it does
                # is not counted.
                seconds = length / (pace / 60.0) if lays or all(known) else 0.0
                if length > _NOWHERE:
                    result.append(Move(tuple(at), tuple(point), seconds, lays))
                    if lays:
                        cooling = None
                at = list(point)
            for k, axis in enumerate("XYZ"):
                known[k] = known[k] or axis in words
    if not any(move.lays == PRINT for move in result):
        raise ProgramError("the program lays nothing")
    return result[:cooling]


class Frame:
    """Dawn's frame: the print centred on the bed, the bed's top at zero. And how big what is laid is, in mm."""

    def __init__(self, laid, line_width, layer_height):
        points = [point for move in laid for point in (move.start, move.end)]
        half = line_width / 2.0
        low = [min(point[k] for point in points) for k in range(3)]
        high = [max(point[k] for point in points) for k in range(3)]
        # The head sits on top of the line it lays.
        self.low = (low[0] - half, low[1] - half, low[2] - layer_height)
        self.high = (high[0] + half, high[1] + half, high[2])
        self.origin = ((low[0] + high[0]) / 2.0, (low[1] + high[1]) / 2.0, self.low[2])

    @property
    def size(self):
        return tuple(self.high[k] - self.low[k] for k in range(3))

    def to_dawn(self, point):
        return tuple(point[k] - self.origin[k] for k in range(3))


def _record(command, seconds=None, steps=1, **more):
    record = {"type": "gcode", "commands": [command]}
    if seconds is not None:
        # The ceiling with the step, so that the step stays what it is: Dawn
        # executes one timed command per step, and a step longer than what is
        # left of a command idles through the rest.
        record["deltat"] = record["maxDeltat"] = round(seconds / steps, 9)
    record.update(more)
    return record


def _wait(seconds, steps=1, **more):
    # In milliseconds: Dawn 2026.12 documents 'S' as seconds and reads it as milliseconds.
    return _record("G4 P%.3f" % (1000.0 * seconds), seconds, steps, **more)


def actions(program, frame, advance, heat, setting, settle):
    """(the records Dawn's control module follows, how many steps they take, how long they last in seconds).

    Args:
        program: The moves.
        frame: Dawn's frame.
        advance: How far the head may go in one step while it lays, in mm.
        heat: 'nozzle' and 'bed', in degrees Celsius.
        setting: The seconds a line takes to go stiff.
        settle: The seconds the print takes to give its heat to the air once it is off the bed: one time constant.
    """
    records = [
        _record("G21"),
        _record("G90"),
        _record("M149 C"),
        _record("M104 S%g" % heat["nozzle"]),
        _record("M140 S%g" % heat["bed"]),
        _record("M103"),
    ]
    steps, seconds = 0, 0.0
    laying, idle = False, 0.0
    # Where Dawn starts.
    at = (0.0, 0.0, 0.0)

    def go(end, taking):
        """Get to where the next line begins, in as long as the program took to: up first, then across."""
        nonlocal steps, seconds, at
        x, y, z = frame.to_dawn(end)
        lift = abs(z - at[2])
        across = math.hypot(x - at[0], y - at[1])
        whole = lift + across
        # Never no time at all: a move without a duration is one with no feed to write.
        taking = max(taking, whole / _FASTEST, 1e-3)
        if whole <= _NOWHERE:
            records.append(_wait(taking))
            steps += 1
        else:
            for length, command in ((lift, "G1 Z%.4f" % z), (across, "G1 X%.4f Y%.4f" % (x, y))):
                if length > _NOWHERE:
                    share = taking * length / whole
                    records.append(_record("%s F%.3f" % (command, 60.0 * length / share), share))
                    steps += 1
        seconds += taking
        at = (x, y, z)

    for move in program:
        if move.lays is None:
            idle += move.seconds
            continue
        away = math.dist(at, frame.to_dawn(move.start)) > 1e-3
        if away or idle > 0.0:
            if laying:
                records.append(_record("M103"))
                laying = False
            go(move.start, idle)
            idle = 0.0
        if not laying:
            records.append(_record("M101"))
            laying = True
        x, y, z = frame.to_dawn(move.end)
        count = max(1, math.ceil(move.length / advance - 1e-9))
        command = "G1 X%.4f Y%.4f%s F%.3f" % (
            x,
            y,
            " Z%.4f" % z if abs(z - at[2]) > _NOWHERE else "",
            60.0 * move.length / move.seconds,
        )
        records.append(_record(command, move.seconds, count))
        steps += count
        seconds += move.seconds
        at = (x, y, z)
    records.append(_record("M103"))
    if idle > 0.0:
        # Left to stand on the hot bed.
        records.append(_wait(idle))
        steps += 1
        seconds += idle

    # The last lines set while the bed still holds them; then the print comes off it, and cools.
    held = [setting * share for share in HELD]
    free = [settle * share for share in FREE]
    records += [_wait(step) for step in held]
    records.append(_wait(free[0], baseplate="release"))
    records += [_wait(step) for step in free[1:]]
    records.append({"terminate": True})
    steps += len(held) + len(free)
    seconds += sum(held) + sum(free)
    return records, steps, seconds


# The steps the end is solved in: on the bed, as shares of the time a line takes to
# set, and off it, as shares of the time the print takes to give up its heat. Few,
# and the free ones each twice the last: solved this way a long step goes to where
# the cooling ends, which these five do to a few hundredths of a degree. No more
# than that: a print that has stopped changing is one Dawn gives up on, because it
# measures how well a step is solved by how much the step changed. It takes some of
# them twice, so the end is where the program says 'terminate' and not a time.
HELD = (0.125,) * 8 + (1.0,)
FREE = (0.5, 1.0, 2.0, 4.0, 8.0)


def as_ndjson(records):
    return "".join(json.dumps(record) + "\n" for record in records)


def as_gcode(records):
    """The same commands as one file, which Dawn may size its bed by."""
    return "".join(command + "\n" for record in records for command in record.get("commands", ()))
