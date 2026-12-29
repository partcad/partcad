#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a run leaves for the next tool: its record, written from inside the sandbox.

An analysis or a simulation leaves a **record** - a directory and a manifest -
cached whole under the run's key (docs/design/export-and-render.md, 3.2). What
the record holds that an *export* hands out are the **kept files**: what the
solver or the simulator wrote in its own tool's formats, by type - CalculiX's
deck ('inp') and results ('frd'), Elmer's 'sif', OpenFOAM's case directory, the
scene a simulator was started with. A file is handed out as it is, byte for
byte, which is the whole point of keeping it.

PartCAD makes the directory and names it in the request (KEY); an
implementation keeps what it wrote by type, and says so in the manifest
(MANIFEST), which this writes:

    import record   # or: from cae_support import Record

    kept = record.Record(request)
    kept.keep("inp", os.path.join(work, "job.inp"))
    kept.keep("case", os.path.join(work, "case"))   # a directory is kept whole
    kept.write()

A type is kept as one file, several, or a directory, under the name it had. The
types a run keeps are declared on its file type (`keeps: [inp, frd]`), so that
which an export can ask for is known without running anything; what a run did
not write after all is said when it is asked for, not guessed at.

A record holds regular files and directories, and nothing else. A link is not
kept - not as what is kept, and not inside a directory kept whole - and neither
is a named pipe, a socket or a device: each is left out of the copy, and named
on standard error, which PartCAD logs. PartCAD reads a record through no link
either ('partcad.records.open_kept'), so a link that was copied would be handed
out as nothing.

Two files are not kept under one name: keeping 'b/job.inp' after 'a/job.inp'
would replace the first in the record, so it is refused, and the second is
kept under a name of its own ('keep(kind, source, name=...)').

**The result.** An analysis's record also holds what the solver worked out, as
values: the geometry it was solved on, and its **fields** - each with its name,
its unit and what it is (a scalar, a vector, a tensor), per point or per face of
the surface, for every **step** or **mode** the solver computed (a time, or a
mode's number and frequency) - and the **limits** it judged them against, each
with the peak it found and whether it held (docs/design/export-and-render.md,
3.2 and 5.1). Nothing in it is a colour: PartCAD colours a field when it draws
it, over the range it is asked for (`pc cae render --field --range --step`).

    result = kept.result(points, triangles, cells=tetrahedra, corners=4)
    result.field("von_mises", per_point, unit="MPa", quantity="von Mises stress")
    result.field("displacement", vectors, unit="mm", kind="vector")
    result.limit("von_mises", threshold=166.7, peak=412.0, unit="MPa", name="yield strength / safety factor")
    result.default("von_mises")
    kept.write()

It is written as a binary glTF, 'result.glb' (RESULT): the surface - the points,
in metres, turned Y up as glTF has it, and its triangles - with every field an
array of the file's own, and what each is under the primitive's
'extras.partcad.result' (RESULT_KEY); the manifest names it. A vector and a
tensor are turned with the points, so that a displacement added to the points
moves them where the solver said. A value that is not a finite number is not
written: 'field' refuses it, naming the field, rather than writing a result no
colour can be given to.

A record needs a PartCAD that makes one: this module is part of PartCAD, in
its wrappers, from the release that introduced records on - an implementation
that imports it says so with its package's 'partcad:' floor, and on an older
release the import fails. Handed no directory - run outside PartCAD - 'Record'
keeps nothing and writes nothing, and the implementation writes its model as
it would have.

Standard library only: it is imported in the CAE sandbox (through 'cae_support')
and in a simulation plugin's, which has no OCP.
"""

import json
import math
import os
import re
import shutil
import stat
import struct
import sys
from typing import Any

# The request's key naming the record's directory, as PartCAD spells it. Twin of
# 'partcad.records.KEY'.
KEY = "record"

# The manifest's file, in the record's directory. Twin of 'partcad.records.MANIFEST'.
MANIFEST = "record.json"

# What the manifest's own layout is, so that a reader can tell one it does not
# know from one it does. A result is an addition to it ('"result"'), which a
# reader that does not know it passes over.
VERSION = 1

# The result's file, in the record's directory, and the manifest's key naming it.
RESULT = "result.glb"
RESULT_MANIFEST_KEY = "result"

# Where in the result's glTF what it holds is said: the primitive's
# 'extras.partcad.result' (twin of 'cae_result.RESULT_KEY').
EXTRAS_KEY = "partcad"
RESULT_KEY = "result"

# The layout of what is said there.
RESULT_VERSION = 1

# What a field is, and how many numbers each of its elements is.
KINDS = {"scalar": 1, "vector": 3, "tensor": 6}
# Where a field's values are: one per point of the surface, or one per triangle.
LOCATIONS = ("point", "face")

# A field's name: what '--field' names it by.
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}\Z")

# The most of each a result holds: past these it was not written by a solver.
MAX_POINTS = 20_000_000
# How large a result's file may be unless the request says ('MAX_BYTES_KEY', whoever asked's 'resultMaxSize'): what
# PartCAD's reader reads by default ('cae_result.MAX_BYTES'). A result past it is not written, and the run is not
# lost for it (review K2): its record is written without it, saying how large it was ('OMITTED_KEY').
MAX_BYTES = 1 << 30
# Where the request says it, in bytes ('partcad.cae.result_max_size').
MAX_BYTES_KEY = "result_max_size"
# What a manifest says of a result that was not written for its size: '{"bytes": ..., "limit": ...}'.
OMITTED_KEY = "result_omitted"
MAX_FIELDS = 64
MAX_STEPS = 10_000
# The numbers a step or a mode may have: from nought, six figures at most.
STEP_NUMBERS = 10**6
MAX_LIMITS = 64
# What a limit bounds: a ceiling, or a floor.
BOUNDS = ("upper", "lower")
# What a limit with no field is a limit of ('Result.limit').
RUN = "run"
MAX_TEXT = 80
# How far a limit's peak may lie inside the values of the field it is on before the two contradict each other, as a
# share of the field's largest number: a field is written as 32-bit floats and a peak as a double, and a vector's
# magnitude or a tensor's von Mises equivalent is worked out again from the rounded components - which a thousand of
# float32's steps (2**-24 of a number) covers many times over.
PEAK_TOLERANCE = 2.0**-14


def limit_held(peak, threshold, bound="upper"):
    """Whether a peak keeps to its limit: at most its threshold under a ceiling ("upper"), at least it over a floor.

    The one rule a limit is judged by: the verdicts of 'cae_support' find a peak
    past its threshold with it, 'Result.limit' works a limit's 'held' out with
    it, and the reader ('cae_result') works it out again rather than believe
    what a record says. Written 'not peak > threshold', as every verdict has
    always compared, so that a NaN or an infinite ceiling judges nothing.
    """
    if bound == "lower":
        return not peak < threshold
    return not peak > threshold


def drawn_values(flat, width):
    """One number per element of a field's flat values: itself, a vector's magnitude, a tensor's von Mises equivalent.

    What a field is coloured by ('cae_result.scalars') and what a limit on it is
    judged against. A tensor is six numbers, XX YY ZZ XY YZ ZX.
    """
    if width == 1:
        return list(flat)
    if width == 3:
        return [math.sqrt(x**2 + y**2 + z**2) for x, y, z in zip(flat[0::3], flat[1::3], flat[2::3])]
    return [
        math.sqrt(0.5 * ((xx - yy) ** 2 + (yy - zz) ** 2 + (zz - xx) ** 2) + 3.0 * (xy * xy + yz * yz + zx * zx))
        for xx, yy, zz, xy, yz, zx in zip(*(flat[k::6] for k in range(6)))
    ]


def drawable(points, flat):
    """Whether the triangles 'flat' (three indices each) of 'points' have one with an area: what a picture is drawn of.

    'points' is a list of (x, y, z), or a flat sequence of x, y, z. The test of
    a writer and of a reader alike ('cae_result.load'), so that what is
    written can be drawn and what cannot is said where it is read.
    """
    flat_points = isinstance(points, (list, tuple)) and points and not isinstance(points[0], (list, tuple))
    flat_points = flat_points or not isinstance(points, (list, tuple))

    def at(k):
        if flat_points:
            return points[3 * k], points[3 * k + 1], points[3 * k + 2]
        return points[k]

    for n in range(0, len(flat) - 2, 3):
        a, b, c = flat[n], flat[n + 1], flat[n + 2]
        if a == b or b == c or a == c:
            continue
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = at(a), at(b), at(c)
        ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
        if (uy * vz - uz * vy) or (uz * vx - ux * vz) or (ux * vy - uy * vx):
            return True
    return False


def contradiction(limit, field=None):
    """Why a limit, as a record says it, contradicts itself - the words after "contradicts itself: " - or None.

    'limit' has its 'peak', 'threshold' and 'bound' ("upper" where unsaid) as
    numbers and words already. Its 'held', where it is said, is not believed:
    it is worked out ('limit_held') and has to be what is said, a bool. 'field'
    is the field it is on, '{"unit", "components", "steps": {step: flat}}':
    its unit is the limit's, and its values ('drawn_values', every step) bound
    the peak - under a ceiling the peak is the highest value found, so it is
    not under the field's own highest, and over a floor not over its lowest, by
    more than PEAK_TOLERANCE of the field's largest number. A peak past them is
    one where nothing drawn is, which a limit may be ('where': "inside the
    flow").
    """
    peak, threshold = limit["peak"], limit["threshold"]
    bound = limit.get("bound") or "upper"
    unit = limit.get("unit") or ""
    if "held" in limit:
        said = limit["held"]
        if not isinstance(said, bool):
            return "its 'held' is %s, which is neither true nor false" % repr(said)[:40]
        if said != limit_held(peak, threshold, bound):
            floor = bound == "lower"
            return "it says it %s, but its %s, %s, is %s its %s of %s" % (
                "held" if said else "failed",
                "lowest" if floor else "peak",
                _amount(peak, unit),
                ("under" if floor else "over") if said else ("not under" if floor else "not over"),
                "floor" if floor else "ceiling",
                _amount(threshold, unit),
            )
    if field is None:
        return None
    if unit and field.get("unit") and unit != field["unit"]:
        return "its unit, '%s', is not that of the field it is on, '%s'" % (unit, field["unit"])
    largest = low = high = None
    for flat in field["steps"].values():
        for value in flat:
            largest = abs(value) if largest is None else max(largest, abs(value))
        values = drawn_values(flat, field["components"])
        if values:
            low = min(values) if low is None else min(low, min(values))
            high = max(values) if high is None else max(high, max(values))
    if largest is None:
        return None
    tolerance = PEAK_TOLERANCE * largest
    unit = unit or field.get("unit") or ""
    if bound == "lower" and peak > low + tolerance:
        return "its lowest, %s, is over the lowest value of the field itself, %s" % (
            _amount(peak, unit),
            _amount(low, unit),
        )
    if bound != "lower" and peak < high - tolerance:
        return "its peak, %s, is under the highest value of the field itself, %s" % (
            _amount(peak, unit),
            _amount(high, unit),
        )
    return None


def _amount(value, unit):
    return ("%.6g %s" % (value, unit)).strip()


def _rooted(name) -> bool:
    """Whether 'name' names a place of its own rather than one inside a directory: absolute, on a drive, or from a root.

    'os.path.isabs' alone is not that on Windows, where from Python 3.13 a path
    with one leading slash ('/etc/x') is not absolute - it is on the current
    drive's root, which is still outside the record (CI's Windows 3.15 kept
    '/etc/x').
    """
    return os.path.isabs(name) or name.startswith(("/", "\\")) or bool(os.path.splitdrive(name)[0])


class Record:
    """The record of one run: the directory PartCAD made for it, and what is kept in it.

    'request' is what the implementation was handed; 'directory' overrides the
    one it names, for a caller that has it otherwise - a simulation plugin is
    handed the run's directory as 'path' too.
    """

    def __init__(self, request=None, directory=None):
        named = directory or (request or {}).get(KEY)
        self.directory = os.path.abspath(named) if named else None
        self.kept = {}
        # The source each name in the record was kept from.
        self.sources = {}
        # What the solver worked out, as values ('result'): written with the manifest.
        self.solved = None
        # The largest it may be written at: whoever asked says ('MAX_BYTES_KEY').
        asked = (request or {}).get(MAX_BYTES_KEY)
        self.max_bytes = asked if isinstance(asked, int) and not isinstance(asked, bool) and asked > 0 else MAX_BYTES
        # What the manifest says of a result not written for its size ('OMITTED_KEY').
        self.omitted = None

    def result(self, points, triangles, cells=None, corners=None):
        """The result of this run, to put its fields, steps and limits in ('Result'): written by 'write'.

        'points' are the solver's, in metres and Z up, and 'triangles' the
        surface it is drawn as, three indices into them each. 'cells' is the
        volume the surface is the outside of, the 'corners' first indices of
        each cell (or flat), which is what a section through the result is cut
        from; without it the result is the surface alone.
        """
        self.solved = Result(points, triangles, cells=cells, corners=corners)
        return self.solved

    def __bool__(self):
        return self.directory is not None

    def keep(self, kind, source, name=None):
        """Keep the file or the directory 'source' as one of type 'kind'; the name it is kept under, or None.

        Copied into the record under its own name (or 'name'), unless it is in
        the record already, where it stays. A type kept twice holds both; two
        sources are not kept under one name - the second is refused, to be kept
        under a 'name' of its own. A link is not kept, and inside a directory
        neither is anything that is not a regular file or a directory (see the
        module). With no record to keep it in, nothing is done.
        """
        if self.directory is None:
            return None
        if not kind or not isinstance(kind, str) or "/" in kind or "\\" in kind or kind in (".", ".."):
            raise ValueError("A kept file's type is a plain name, such as 'inp': %r" % (kind,))
        source = os.path.abspath(source)
        if os.path.islink(source):
            raise ValueError("A link is not kept: %s (keep the file it points to)" % source)
        if not os.path.exists(source):
            raise FileNotFoundError("Nothing to keep as '%s': %s does not exist" % (kind, source))
        if not (os.path.isfile(source) or os.path.isdir(source)):
            raise ValueError("Only a regular file or a directory is kept: %s is neither" % source)
        if _inside(source, self.directory):
            relative = os.path.relpath(source, self.directory)
        else:
            relative = name or os.path.basename(source.rstrip(os.sep))
            if (
                not relative
                or relative in (".", "..")
                or _rooted(relative)
                or ".." in relative.replace("\\", "/").split("/")
            ):
                raise ValueError("A kept file's name stays in the record: %r" % (relative,))
            held = self.sources.get(relative.replace(os.sep, "/"))
            if held is not None and held != source:
                raise ValueError(
                    "'%s' is kept already, from %s: keep %s under a name of its own (keep(kind, source, name=...))"
                    % (relative, held, source)
                )
            target = os.path.join(self.directory, relative)
            os.makedirs(os.path.dirname(target) or self.directory, exist_ok=True)
            if os.path.lexists(target) and not os.path.islink(target) and os.path.isdir(target):
                shutil.rmtree(target)
            elif os.path.lexists(target):
                os.unlink(target)
            if os.path.isdir(source):
                shutil.copytree(source, target, symlinks=True, ignore=_left_out)
            else:
                shutil.copyfile(source, target)
        relative = relative.replace(os.sep, "/")
        self.sources[relative] = source
        entries = self.kept.setdefault(kind, [])
        if relative not in entries:
            entries.append(relative)
        return relative

    def manifest(self) -> dict:
        """What 'write' writes: the layout's version and every kept type, with its files in the order kept."""
        written = {"version": VERSION, "kept": {kind: list(names) for kind, names in self.kept.items()}}
        if self.omitted is not None:
            written[OMITTED_KEY] = dict(self.omitted)
        elif self.solved is not None:
            written[RESULT_MANIFEST_KEY] = RESULT
        return written

    def write(self):
        """Write the result, if there is one, and the manifest into the record; the manifest, or None with no record."""
        if self.directory is None:
            return None
        os.makedirs(self.directory, exist_ok=True)
        data = None
        self.omitted = None
        if self.solved is not None:
            try:
                data = self.solved.glb(self.max_bytes)
            except TooLarge as e:
                # The run is not lost for the size of its result (review K2):
                # what else it kept, its findings and this, which says why
                # there is no result to draw, are written all the same.
                self.omitted = {"bytes": e.size, "limit": e.limit}
        written = self.manifest()
        if data is not None:
            with open(os.path.join(self.directory, RESULT), "wb") as f:
                f.write(data)
            del data
        with open(os.path.join(self.directory, MANIFEST), "w", encoding="utf-8") as f:
            json.dump(written, f, indent=2, sort_keys=True)
        return written


class TooLarge(ValueError):
    """A result larger than it may be written at: 'size' and 'limit', in bytes, and a sentence saying both."""

    def __init__(self, size, limit):
        try:
            import draw_bound

            this, most = draw_bound.sizes(size, limit)
        except ImportError:  # pragma: no cover - a copy of this module without its neighbours
            this, most = "%d bytes" % size, "%d bytes" % limit
        super().__init__(
            "A result is at most %s, and this one is %s - the 'resultMaxSize' setting (PC_RESULT_MAX_SIZE) "
            "says how much: mesh it coarser, keep fewer steps, or raise the setting" % (most, this)
        )
        self.size = size
        self.limit = limit


class Result:
    """What one analysis worked out, as values: the surface it is drawn on, its fields, its steps and its limits.

    See the module. Made by 'Record.result'; checked as each thing is put in,
    so that a mistake is said where it is made, naming the field.
    """

    def __init__(self, points, triangles, cells=None, corners=None):
        points = [tuple(float(c) for c in point) for point in points]
        if not points or len(points) > MAX_POINTS:
            raise ValueError("A result has between 1 and %d points, not %d" % (MAX_POINTS, len(points)))
        if any(len(point) != 3 or not all(math.isfinite(c) for c in point) for point in points):
            raise ValueError("A result's points are three finite numbers each")
        flat = [int(k) for triangle in triangles for k in triangle]
        if not flat or len(flat) % 3 or min(flat) < 0 or max(flat) >= len(points):
            raise ValueError("A result's triangles are three indices of its points each, and there is one at least")
        if not drawable(points, flat):
            # What cannot be drawn is not written (review K3): it was written,
            # read clean, and failed only when a picture of it was asked for.
            raise ValueError(
                "A result's surface has no triangle with an area to draw: every one of its triangles has two corners "
                "at one point, or all three on a line"
            )
        self.points = points
        self.triangles = flat
        self.cells = None
        self.corners = None
        if cells is not None:
            if corners not in (4, 5, 6, 8):
                raise ValueError("A result's cells have 4, 5, 6 or 8 corners, not %r" % (corners,))
            cells = list(cells)
            if cells and not isinstance(cells[0], int):
                cells = [int(cell[k]) for cell in cells for k in range(corners)]
            cells = [int(k) for k in cells]
            if not cells or len(cells) % corners or min(cells) < 0 or max(cells) >= len(points):
                raise ValueError("A result's cells name its points, %d corners each" % corners)
            self.cells = cells
            self.corners = corners
        self.fields = []
        self.steps = []
        self.limits = []
        self.chosen = None

    def step(self, step=0, time=None, mode=None, frequency=None):
        """Say what step 'step' is: a time (s), or a mode's number and its frequency (Hz). A result of one step need not."""
        step = int(step)
        if not 0 <= step < STEP_NUMBERS or len(self.steps) >= MAX_STEPS:
            raise ValueError(
                "A step is a number from 0 to %d, and a result has at most %d" % (STEP_NUMBERS - 1, MAX_STEPS)
            )
        said: dict[str, Any] = {"step": step}
        for key, value in (("time", time), ("frequency", frequency)):
            if value is not None:
                value = float(value)
                if not math.isfinite(value):
                    raise ValueError("Step %d's %s is not a finite number" % (step, key))
                said[key] = value
        if mode is not None:
            if not 0 <= int(mode) < STEP_NUMBERS:
                raise ValueError("A mode is numbered from 0 to %d, not %r" % (STEP_NUMBERS - 1, mode))
            said["mode"] = int(mode)
        self.steps = [s for s in self.steps if s["step"] != step] + [said]
        return self

    def field(self, name, values, unit, kind="scalar", location="point", step=0, quantity=None):
        """Put a field's values for one step: per point (or per face, 'location'), one number or several each ('kind')."""
        if not isinstance(name, str) or not NAME.match(name):
            raise ValueError("A field's name is a letter, then letters, digits or '_', at most 64: %r" % (name,))
        if kind not in KINDS:
            raise ValueError("Field '%s' is one of %s, not %r" % (name, ", ".join(KINDS), kind))
        if location not in LOCATIONS:
            raise ValueError("Field '%s' is per %s, not %r" % (name, " or per ".join(LOCATIONS), location))
        unit = _text(unit, "Field '%s''s unit" % name, empty=True)
        quantity = _text(quantity or name.replace("_", " "), "Field '%s''s quantity" % name)
        width = KINDS[kind]
        count = len(self.points) if location == "point" else len(self.triangles) // 3
        flat = []
        for value in values:
            if width == 1:
                flat.append(float(value))
            else:
                element = [float(c) for c in value]
                if len(element) != width:
                    raise ValueError("Field '%s' is a %s: %d numbers each, not %d" % (name, kind, width, len(element)))
                flat.extend(_turned(element, kind))
        if len(flat) != count * width:
            raise ValueError(
                "Field '%s' has %d values; a %s per %s of this result is %d"
                % (name, len(flat) // width, kind, location, count)
            )
        bad = next((k for k, v in enumerate(flat) if not math.isfinite(v)), None)
        if bad is not None:
            raise ValueError(
                "Field '%s' is not a finite number at %s %d: a result is written only of values it can be drawn by"
                % (name, location, bad // width)
            )
        step = int(step)
        if not 0 <= step < STEP_NUMBERS:
            raise ValueError("Field '%s''s step is a number from 0 to %d, not %d" % (name, STEP_NUMBERS - 1, step))
        found = next((f for f in self.fields if f["name"] == name), None)
        if found is None:
            if len(self.fields) >= MAX_FIELDS:
                raise ValueError("A result has at most %d fields" % MAX_FIELDS)
            found = {"name": name, "quantity": quantity, "unit": unit, "kind": kind, "location": location, "steps": {}}
            self.fields.append(found)
        elif (found["kind"], found["location"], found["unit"]) != (kind, location, unit):
            raise ValueError("Field '%s' is put again as another kind, place or unit" % name)
        found["steps"][step] = flat
        if not any(s["step"] == step for s in self.steps):
            self.step(step)
        return self

    def limit(self, field, threshold, peak, unit, held=None, quantity=None, at=None, name=None, bound=None, where=None):
        """Say what 'field' was judged against: the 'threshold', the 'peak' found, and whether it held.

        'field' None is a limit of the run as a whole rather than of a field it
        holds - its first natural frequency, its flow rate - which no colour
        shows: written '"of": "run"', with no field, and its 'quantity' is then
        what it is ("first natural frequency"). A field it names is one this
        result holds by the time it is written.

        'bound' is "upper" for a ceiling - held where the peak is at most the
        threshold, as a yield strength is - or "lower" for a floor, held where
        it is at least the threshold, as a lowest frequency allowed is; and the
        'peak' of a floor is the lowest value found. Unsaid, it is a ceiling.
        Whether it held is worked out from those three ('limit_held') and
        written; 'held', where a package says it too, is refused unless it is
        that bool - a limit that says it held past its ceiling contradicts
        itself, and the reader would leave it out ('contradiction'). 'at' is
        where the peak is, in millimetres in the part's frame; 'where' the same
        in words, where it is not on what is drawn ("inside the flow": a peak
        over every cell of a flow drawn on its boundary); 'name' what the
        threshold is ("yield strength", "yield strength over a safety factor of
        1.5").
        """
        if bound is not None and bound not in BOUNDS:
            raise ValueError("A limit's bound is one of %s, not %r" % (", ".join(BOUNDS), bound))
        if len(self.limits) >= MAX_LIMITS:
            raise ValueError("A result has at most %d limits" % MAX_LIMITS)
        if field is None:
            if quantity is None:
                raise ValueError("A limit of the run says what it is a limit of: its quantity")
            said: dict[str, Any] = {"of": RUN}
            field = quantity
        else:
            said = {"field": _text(field, "A limit's field")}
        said["unit"] = _text(unit, "A limit's unit", empty=True)
        for key, value in (("threshold", threshold), ("peak", peak)):
            value = float(value)
            if not math.isfinite(value):
                raise ValueError("The %s of the limit on '%s' is not a finite number" % (key, field))
            said[key] = value
        said["bound"] = bound or "upper"
        if held is not None:
            problem = contradiction(dict(said, held=held))
            if problem is not None:
                raise ValueError("The limit on '%s' contradicts itself: %s" % (field, problem))
        said["held"] = limit_held(said["peak"], said["threshold"], said["bound"])
        if quantity is None:
            # The quantity of the field it is on, where that is put already.
            quantity = next((f["quantity"] for f in self.fields if f["name"] == field), None)
        said["quantity"] = _text(quantity or field.replace("_", " "), "A limit's quantity")
        if name is not None:
            said["name"] = _text(name, "A limit's name")
        if where is not None:
            said["where"] = _text(where, "Where a limit's peak is")
        if at is not None:
            at = [float(c) for c in at]
            if len(at) != 3 or not all(math.isfinite(c) for c in at):
                raise ValueError("Where the peak of '%s' is, is three finite numbers" % field)
            said["at"] = at
        self.limits.append(said)
        return self

    def default(self, field, range="auto"):
        """What a picture of this result shows unless asked otherwise: a field, over 'auto', '[low, high]' or 'allowable'."""
        if range not in ("auto", "allowable"):
            low, high = (float(v) for v in range)
            if not (math.isfinite(low) and math.isfinite(high) and low < high):
                raise ValueError("A default range is 'auto', 'allowable' or two finite numbers, low first")
            range = [low, high]
        self.chosen = {"field": field, "range": range}
        return self

    def glb(self, max_bytes=None) -> bytes:
        """The result as the bytes of a binary glTF: the surface, and every field an array of its own (see the module).

        Raises TooLarge past 'max_bytes' (MAX_BYTES unless said): a ValueError
        that says its size, the limit and the setting.
        """
        if self.chosen is not None and not any(f["name"] == self.chosen["field"] for f in self.fields):
            raise ValueError("The default field '%s' is not one this result holds" % self.chosen["field"])
        held = {f["name"]: f for f in self.fields}
        for limit in self.limits:
            if "field" in limit and limit["field"] not in held:
                # A number of the run rather than of a field is a limit of the run.
                raise ValueError(
                    "The limit on '%s' names no field this result holds: a limit of the run as a whole has no field"
                    % limit["field"]
                )
            if "field" in limit:
                found = held[limit["field"]]
                problem = contradiction(limit, dict(found, components=KINDS[found["kind"]]))
                if problem is not None:
                    raise ValueError("The limit on '%s' contradicts itself: %s" % (limit["field"], problem))
        blobs = []
        accessors = []

        def add(blob, accessor, target=None):
            blobs.append((blob, target))
            accessor["bufferView"] = len(blobs) - 1
            accessors.append(accessor)
            return len(accessors) - 1

        turned = [(x, z, -y) for x, y, z in self.points]
        add(
            struct.pack("<%df" % (3 * len(turned)), *(c for p in turned for c in p)),
            {
                "componentType": 5126,
                "count": len(turned),
                "type": "VEC3",
                "min": [min(p[c] for p in turned) for c in range(3)],
                "max": [max(p[c] for p in turned) for c in range(3)],
            },
            34962,
        )
        add(
            struct.pack("<%dI" % len(self.triangles), *self.triangles),
            {"componentType": 5125, "count": len(self.triangles), "type": "SCALAR"},
            34963,
        )
        said_fields = []
        for found in self.fields:
            steps = {}
            for step, flat in sorted(found["steps"].items()):
                steps[str(step)] = add(
                    struct.pack("<%df" % len(flat), *flat),
                    {"componentType": 5126, "count": len(flat), "type": "SCALAR"},
                )
            said_fields.append(
                {
                    "name": found["name"],
                    "quantity": found["quantity"],
                    "unit": found["unit"],
                    "kind": found["kind"],
                    "location": found["location"],
                    "components": KINDS[found["kind"]],
                    "steps": steps,
                }
            )
        said = {
            "version": RESULT_VERSION,
            "fields": said_fields,
            "steps": sorted(self.steps, key=lambda s: s["step"]),
            "limits": list(self.limits),
        }
        if self.chosen is not None:
            said["default"] = dict(self.chosen)
        if self.cells is not None:
            said["cells"] = add(
                struct.pack("<%dI" % len(self.cells), *self.cells),
                {"componentType": 5125, "count": len(self.cells), "type": "SCALAR"},
            )
            said["corners"] = self.corners
        binary = b""
        views = []
        for blob, target in blobs:
            view = {"buffer": 0, "byteOffset": len(binary), "byteLength": len(blob)}
            if target is not None:
                view["target"] = target
            views.append(view)
            binary += blob + b"\0" * (-len(blob) % 4)
        document = {
            "asset": {"version": "2.0", "generator": "PartCAD result record"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "meshes": [
                {
                    "primitives": [
                        {
                            "attributes": {"POSITION": 0},
                            "indices": 1,
                            "mode": 4,
                            "extras": {EXTRAS_KEY: {RESULT_KEY: said}},
                        }
                    ]
                }
            ],
            "buffers": [{"byteLength": len(binary)}],
            "bufferViews": views,
            "accessors": accessors,
        }
        header = json.dumps(document, separators=(",", ":")).encode()
        header += b" " * (-len(header) % 4)
        total = 12 + 8 + len(header) + 8 + len(binary)
        limit = max_bytes or MAX_BYTES
        if total > limit:
            raise TooLarge(total, limit)
        return b"".join(
            (
                struct.pack("<4sII", b"glTF", 2, total),
                struct.pack("<I4s", len(header), b"JSON"),
                header,
                struct.pack("<I4s", len(binary), b"BIN\0"),
                binary,
            )
        )


def _turned(element, kind):
    """A vector or a tensor of the solver's frame (Z up) in the glTF's (Y up): (x, y, z) -> (x, z, -y)."""
    if kind == "vector":
        x, y, z = element
        return [x, z, -y]
    # xx, yy, zz, xy, yz, zx: X = x, Y = z, Z = -y.
    xx, yy, zz, xy, yz, zx = element
    return [xx, zz, yy, zx, -yz, -xy]


def _text(value, what, empty=False):
    """A short line of text a result says something with: printable, at most MAX_TEXT characters."""
    if value is None and empty:
        return ""
    if not isinstance(value, str) or (not value and not empty) or len(value) > MAX_TEXT or not value.isprintable():
        raise ValueError("%s is a line of at most %d printable characters: %r" % (what, MAX_TEXT, value))
    return value


def _inside(path, directory):
    """Whether 'path' is 'directory' or under it - False where the two are on different drives."""
    try:
        return os.path.commonpath([path, directory]) == directory
    except ValueError:
        return False


def _left_out(directory, names):
    """What 'shutil.copytree' leaves out of a directory kept whole: links, and anything not a file or a directory."""
    left_out = []
    for name in names:
        path = os.path.join(directory, name)
        try:
            mode = os.lstat(path).st_mode
        except OSError:
            continue
        if stat.S_ISLNK(mode):
            left_out.append(name)
            sys.stderr.write("record: not kept, a link: %s\n" % path)
        elif not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            left_out.append(name)
            sys.stderr.write("record: not kept, not a regular file: %s\n" % path)
    return left_out


def read(directory):
    """The manifest of the record in 'directory', or None where there is none (a run that kept nothing)."""
    try:
        with open(os.path.join(directory, MANIFEST), encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return None
    return manifest if isinstance(manifest, dict) else None
