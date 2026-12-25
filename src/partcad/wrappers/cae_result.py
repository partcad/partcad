#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""An analysis's result, read from its record and coloured when it is drawn (docs/design/export-and-render.md, 3.2, 5.1).

A solver writes what it worked out as values - the surface, its fields per
point or per face for every step or mode, and the limits it judged them
against - into the record's 'result.glb' ('record.Result'). Nothing in it is a
colour. This reads it, holds it to what a result may be, and colours one field
of one step over the range asked for, as a binary glTF PartCAD's picture of a
result is drawn from ('render_result.py') and the Analysis tabs read:

    loaded = cae_result.load(data)               # refused, with a sentence, if it is not one
    model, scale = cae_result.coloured(loaded, field="von_mises", range="allowable", deformation=50)

'scale' is what the colour bar says: the quantity and its unit, the values at
its two ends, the limit marked on it, the step or mode and the deformation's
factor. The colours are PartCAD's ramp ('cae_support._RAMP'), and the triangles
are cut at its stops ('cae_support.split_at_levels'), so that a pixel inside a
face is the ramp's colour of the value there (specification 16).

Standard library only: it is read by the daemon, which writes the model an
analysis has always handed back from it, and by the render scripts in their
sandbox. Both read it from the wrappers' directory.
"""

import math
import os
import re
import struct
from array import array
from collections.abc import Mapping
from typing import Any, Optional, TypeGuard

import cae_section
import cae_support
import draw_bound
import record

# The result's file in a record, and where in it what it holds is said: twins of 'record.RESULT' and the rest.
RESULT = "result.glb"
EXTRAS_KEY = "partcad"
RESULT_KEY = "result"

# The layouts of what is said this reads.
VERSIONS = (1,)

KINDS = {"scalar": 1, "vector": 3, "tensor": 6}
LOCATIONS = ("point", "face")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}\Z")
# A step's number as a field's arrays are keyed by it: ASCII digits, and no more of them than a result has steps.
STEP = re.compile(r"[0-9]{1,6}\Z")
MAX_POINTS = 20_000_000
MAX_FIELDS = 64
MAX_STEPS = 10_000
MAX_LIMITS = 64
MAX_TEXT = 80

# How large a result's file may be read at, unless whoever asks says another ('resultMaxSize', handed to the
# drawing process): a million points with ten steps of three fields is some 400 MB, as CalculiX writes one.
MAX_BYTES = 1 << 30

# Where a result is read, and what it costs (review K1). Only a process that draws reads one - never the daemon,
# which is answered what the legend needs - and it works under the bounds 'draw_bound' enforces in it: what it may
# hold, how many triangles it may make, how many bytes it may write. Every array is read from the file's own bytes
# and checked to lie inside it before anything is allocated ('cae_section.read_accessor'), and read once however
# many steps name it, when it is first asked for: so reading a result holds at most LOAD times its file - its bytes,
# and its arrays, of which a narrow type read as a wider one is the most (a byte read as a float, four) - and every
# step of a field is not held at once. Drawing one costs more, as many times its surface as the triangles are cut
# at the colour scale's stops - a field crafted to cross every stop on every edge cuts one into eighteen - which is
# what the triangle bound is for. What the tests hold it to: 'test_cae_result_reader.py'.
MEMORY = {"LOAD": 5}

# The most sentences of what was left out a result is said with: the rest are counted ('_Said').
MAX_SAID = 32

# A length unit a displacement may be in, in metres: what a deformation is drawn by.
LENGTHS = {"m": 1.0, "cm": 1e-2, "mm": 1e-3, "um": 1e-6, "µm": 1e-6, "in": 0.0254}

# What '--range' may say besides two numbers.
RANGES = ("auto", "allowable")

# What a limit with no field is a limit of ('record.RUN').
RUN = "run"
# What a limit bounds ('record.BOUNDS').
BOUNDS = ("upper", "lower")


class ResultError(ValueError):
    """A result that is not one PartCAD reads, or a picture of it that cannot be made as asked: the sentence says which."""


class _Said(list):
    """Sentences of what was left out, at most MAX_SAID of them: the rest are counted, and said as one sentence."""

    def __init__(self):
        super().__init__()
        self.unsaid = 0

    def append(self, sentence):
        if len(self) < MAX_SAID:
            super().append(sentence)
        else:
            self.unsaid += 1

    def said(self):
        """Every sentence kept, and one for the rest."""
        return list(self) + (["and %d more like these" % self.unsaid] if self.unsaid else [])


class _Arrays:
    """A result's arrays, each read from its file once, when it is first asked for - and kept while they fit.

    However many steps name one accessor, it is read once (review K1: five
    thousand steps naming one were read five thousand times, at five hundred
    times the file). Before an array is read, the memory it will take is asked
    of the drawing process's bound ('draw_bound.memory'); what is kept is at
    most a quarter of that bound, the oldest let go first, so that drawing
    every step of a transient holds one step at a time and not all of them.
    """

    def __init__(self, document, binary, chunk=None):
        """'binary' is the file's binary chunk in memory; or 'chunk' is '(file, start, length)', where it is in a file.

        From a file, each array is read from its buffer view when it is asked
        for, and nothing else of the chunk is: a step of a result of many is
        read without the others (review N2).
        """
        self.document = document
        self.binary = binary
        self.chunk = chunk
        self.kept = {}
        self.kept_bytes = 0

    def read(self, index, code, what, limit, indices=False, keep=True) -> array:
        """The array 'index' as numbers of 'code', read once; kept for the next ask unless 'keep' says not to.

        What is only checked - every step's field as the result is read - is
        not kept ('keep' False): drawing one step of a result holds that step,
        however many it has (review N2).
        """
        key = (index, code)
        if key in self.kept:
            return self.kept[key]
        if not _index(index):
            raise ResultError("its %s are not an array it holds: %r is no index of one" % (what, index))
        try:
            accessor = self.document["accessors"][index]
            count = int(accessor["count"]) * cae_section._WIDTHS[accessor["type"]]  # pylint: disable=protected-access
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise ResultError("its %s are not an array it holds: %s" % (what, e)) from None
        if count > limit:
            raise ResultError("its %s are %d numbers, more than a result holds (%d)" % (what, count, limit))
        draw_bound.memory(count * array(code).itemsize, "reading this result")
        try:
            if self.chunk is None:
                values, _width = cae_section.read_accessor(self.document, [self.binary], index, indices=indices)
            else:
                values = self._read_from_file(index, indices)
        except cae_section.CutError as e:
            raise ResultError("its %s cannot be read: %s" % (what, e)) from None
        # Already an array of the file's bytes; turned into another only where
        # the file wrote a narrower type than the one it is read as.
        if not (values.itemsize == array(code).itemsize and values.typecode in (code, "L")):
            values = array(code, values)
        size = len(values) * values.itemsize
        cap = draw_bound.limits["memory"] // 4
        while self.kept and self.kept_bytes + size > cap:
            oldest = next(iter(self.kept))
            gone = self.kept.pop(oldest)
            self.kept_bytes -= len(gone) * gone.itemsize
        if keep and size <= cap:
            self.kept[key] = values
            self.kept_bytes += size
        return values

    def _read_from_file(self, index, indices):
        """The array 'index', read from its buffer view in the file and nowhere else, as 'read_accessor' reads it."""
        assert self.chunk is not None
        f, start, length = self.chunk
        accessor = self.document["accessors"][index]
        if accessor.get("bufferView") is None:
            # Said as 'read_accessor' says it.
            return cae_section.read_accessor(self.document, [b""], index, indices=indices)[0]
        try:
            which = cae_section._whole(accessor["bufferView"])  # pylint: disable=protected-access
            view = self.document["bufferViews"][which]
            offset = cae_section._whole(view.get("byteOffset", 0))  # pylint: disable=protected-access
            size = cae_section._whole(view["byteLength"])  # pylint: disable=protected-access
            buffer = cae_section._whole(view.get("buffer", 0))  # pylint: disable=protected-access
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise cae_section.CutError(
                "This result's glTF does not say where its array %s is: %s" % (index, e)
            ) from None
        if buffer != 0 or offset + size > length:
            raise cae_section.CutError("This result's glTF says its array %s is in more bytes than it holds" % (index,))
        f.seek(start + offset)
        data = f.read(size)
        if len(data) != size:
            raise cae_section.CutError("This result's glTF is shorter than its array %s says it is" % (index,))
        views = list(self.document["bufferViews"])
        views[which] = dict(view, byteOffset=0, buffer=0)
        mini = {"accessors": self.document["accessors"], "bufferViews": views}
        return cae_section.read_accessor(mini, [data], index, indices=indices)[0]


class _Steps(Mapping):
    """A field's steps, '{step: values}', each step's values read when it is asked for ('_Arrays').

    What is in it was read once as the result was loaded and is a step's
    worth of finite numbers; a step that was not is not in it.
    """

    def __init__(self, arrays, name, accessors):
        self._arrays = arrays
        self._name = name
        self._accessors = accessors

    def __getitem__(self, step):
        return self._arrays.read(self._accessors[step], "f", "field '%s'" % self._name, 1 << 62)

    def __iter__(self):
        return iter(self._accessors)

    def __len__(self):
        return len(self._accessors)

    def __contains__(self, step):
        return step in self._accessors


class Loaded:
    """A result as read: its surface in the glTF's frame (metres, Y up), its fields, steps and limits, and what was refused.

    'problems' is what of it was left out - a field that is not one, a limit
    that is not - each a sentence, for the caller to say once: at most
    MAX_SAID of them, and how many more ('_Said').
    """

    def __init__(self):
        self.points = array("f")
        self.triangles = array("I")
        self.cells: Optional[array] = None
        self.corners: Optional[int] = None
        self.fields = {}
        self.steps = []
        self.limits = []
        self.default: Optional[dict] = None
        self.problems = _Said()
        # The limits the record holds that are not read, each a sentence - a legend says them ('scale_of').
        self.unread_limits = _Said()

    @property
    def count(self):
        return len(self.points) // 3

    def field(self, name):
        if name not in self.fields:
            raise ResultError(
                "this result holds no field '%s'; it holds %s" % (name, ", ".join(sorted(self.fields)) or "none")
            )
        return self.fields[name]

    def step_numbers(self, name=None):
        if name is not None:
            return sorted(self.field(name)["steps"])
        return sorted({step for field in self.fields.values() for step in field["steps"]})


def is_result(data) -> bool:
    """Whether 'data' is a result record's glTF (rather than a coloured model): never raises."""
    try:
        return isinstance(_said(cae_section.split(data)[0]), dict)
    except Exception:
        return False


def _said(document):
    primitive = cae_section._primitive(document)  # pylint: disable=protected-access
    extras = (primitive or {}).get("extras")
    partcad = extras.get(EXTRAS_KEY) if isinstance(extras, dict) else None
    return partcad.get(RESULT_KEY) if isinstance(partcad, dict) else None


def load(data, name=None, max_bytes=None, drawn=False) -> Loaded:
    """A result record's glTF, read and held to what one may be: a 'Loaded', or ResultError saying why not.

    Every key is checked for its type where it is read; and this is the one
    boundary out of the reader - whatever else a file written by somebody else
    makes it raise (a list where a number goes, JSON nested past the
    interpreter's depth) is a ResultError too, a sentence naming 'name' (the
    record, where the caller knows it), never a bare Python exception: a
    result that cannot be read is that one scenario failing, said.

    'drawn' is for a reader that is about to colour it - cut at the scale's
    stops, a triangle at least for every one it has: the triangles its header
    says it has are held to what a drawing may make before any array is read
    (review N13).
    """
    try:
        return _load(data, max_bytes, drawn)
    except ResultError as e:
        if name:
            raise ResultError("%s: %s" % (name, e)) from None
        raise
    except draw_bound.Over:
        # Read as far as the drawing process may hold, and no further: a
        # sentence naming the bound, which is no fault of the file's.
        raise
    except MemoryError:
        raise draw_bound.from_memory_error("reading this result") from None
    except (TypeError, KeyError, IndexError, ValueError, AttributeError, OverflowError, RecursionError) as e:
        said = "%s cannot be read: %s" % (name or "this result", type(e).__name__)
        detail = str(e)[:MAX_TEXT]
        raise ResultError(said + (" (%s)" % detail if detail else "")) from None


def _declared(document, index):
    """How many items the accessor 'index' says it holds, from the header alone: 0 where it says nothing sound."""
    accessors = document.get("accessors") if isinstance(document, dict) else None
    if not _index(index) or not isinstance(accessors, list) or index >= len(accessors):
        return 0
    count = accessors[index].get("count") if isinstance(accessors[index], dict) else None
    return count if _index(count) else 0


def load_file(path, name=None, max_bytes=None, drawn=False) -> Loaded:
    """'load' of the result in the file 'path', its arrays read from the file as they are asked for.

    Its document is read and checked as 'load' checks it, and its arrays as
    'load' does - each once, as it is first asked for - but nothing of the
    file is held but what is asked for: drawing one step of a result of many
    reads that step (review N2). The file stays open for as long as what is
    read from it is drawn: the drawing process, which ends when it has.
    """
    f = open(path, "rb")  # pylint: disable=consider-using-with
    try:
        size = os.fstat(f.fileno()).st_size
        return load(_InFile(f, size), name=name, max_bytes=max_bytes, drawn=drawn)
    except BaseException:
        f.close()
        raise


class _InFile:
    """A '.glb' in an open file, for 'load': its size, and the file to read it from."""

    def __init__(self, f, size):
        self.f = f
        self.size = size

    def __len__(self):
        return self.size


def _load(data, max_bytes=None, drawn=False) -> Loaded:
    most = max_bytes or MAX_BYTES
    if len(data) > most:
        raise ResultError("a result is at most %d bytes, and this one is %d" % (most, len(data)))
    try:
        if isinstance(data, _InFile):
            document, start, length = cae_section.split_file(data.f, data.size)
            binary, chunk = None, (data.f, start, length)
        else:
            document, binary = cae_section.split(data)
            chunk = None
    except cae_section.CutError as e:
        raise ResultError(str(e)) from None
    said = _said(document)
    if not isinstance(said, dict):
        raise ResultError("this glTF is no result record: it says nothing under 'extras.partcad.result'")
    if said.get("version") not in VERSIONS:
        raise ResultError("this result is of layout %r, which this PartCAD does not read" % (said.get("version"),))
    primitive = cae_section._primitive(document)  # pylint: disable=protected-access
    loaded = Loaded()
    arrays = _Arrays(document, binary, chunk)

    def numbers(index, code, what, limit, indices=False, keep=True):
        return arrays.read(index, code, what, limit, indices=indices, keep=keep)

    attributes = (primitive or {}).get("attributes") or {}
    if (
        primitive is None
        or not isinstance(attributes, dict)
        or "POSITION" not in attributes
        or primitive.get("indices") is None
    ):
        raise ResultError("it has no surface: no points, or no triangles")
    if drawn:
        # What its header says, before an array of it is read (review N13): a
        # drawing makes a triangle at least for each of its own.
        draw_bound.triangles(_declared(document, primitive["indices"]) // 3)
    loaded.points = numbers(attributes["POSITION"], "f", "points", 3 * MAX_POINTS)
    if not loaded.points or len(loaded.points) % 3 or not _all_finite(loaded.points):
        raise ResultError("its points are not three finite numbers each")
    loaded.triangles = numbers(primitive["indices"], "I", "triangles", 3 * 4 * MAX_POINTS, indices=True)
    if not loaded.triangles or len(loaded.triangles) % 3 or _largest(loaded.triangles) >= loaded.count:
        raise ResultError("its triangles are not three indices of its points each")
    if not record.drawable(loaded.points, loaded.triangles):
        # Read clean and refused only when drawn, before (review K3).
        raise ResultError("its surface has no triangle with an area to draw")
    if said.get("cells") is not None:
        corners = said.get("corners")
        try:
            cells = numbers(said["cells"], "I", "cells", 8 * 6 * MAX_POINTS, indices=True)
        except ResultError as e:
            loaded.problems.append("its volume is left out (%s): it is drawn as its surface" % e)
            cells = None
        if cells is not None:
            if (
                not _index(corners)
                or corners not in cae_support.CELL_TETRAHEDRA
                or len(cells) % corners
                or (cells and max(cells) >= loaded.count)
            ):
                loaded.problems.append("its volume names points it does not have: it is drawn as its surface")
            else:
                loaded.cells, loaded.corners = cells, corners
    fields = said.get("fields") or []
    if not isinstance(fields, list):
        raise ResultError("its 'fields' are not a list")
    for found in fields[:MAX_FIELDS]:
        problem = _field_problem(found)
        if problem is not None:
            loaded.problems.append(problem)
            continue
        name = found["name"]
        width = KINDS[found["kind"]]
        per = loaded.count if found["location"] == "point" else len(loaded.triangles) // 3
        steps = {}
        if len(found["steps"]) > MAX_STEPS:
            # Said, not silent (review of stage 6, L7): a result is at most that many steps.
            loaded.problems.append(
                "field '%s' has %d steps; a result holds at most %d, and the first %d are read"
                % (name, len(found["steps"]), MAX_STEPS, MAX_STEPS)
            )
        # Each array is read and held to what a step is once, however many
        # steps name it, and let go again: what is drawn is read when it is.
        verdicts = {}
        for step, index in list(found["steps"].items())[:MAX_STEPS]:
            key = index if _index(index) else repr(index)
            if key not in verdicts:
                try:
                    values = numbers(index, "f", "field '%s'" % name, per * width, keep=False)
                except ResultError as e:
                    verdicts[key] = str(e)
                else:
                    if len(values) != per * width:
                        verdicts[key] = "has %d numbers, not the %d a %s per %s is: left out" % (
                            len(values),
                            per * width,
                            found["kind"],
                            found["location"],
                        )
                    elif not _all_finite(values):
                        verdicts[key] = "holds a value that is not a finite number: left out"
                    else:
                        verdicts[key] = None
                    del values
            verdict = verdicts[key]
            if verdict is None:
                steps[int(step)] = index
            elif verdict.startswith("its "):
                loaded.problems.append(verdict)
            else:
                loaded.problems.append("field '%s' at step %s %s" % (name, step, verdict))
        if not steps:
            continue
        loaded.fields[name] = {
            "name": name,
            "quantity": found.get("quantity") or name.replace("_", " "),
            "unit": found.get("unit") or "",
            "kind": found["kind"],
            "location": found["location"],
            "components": width,
            "steps": _Steps(arrays, name, steps),
        }
    if len(fields) > MAX_FIELDS:
        loaded.problems.append("it holds %d fields; the first %d are read" % (len(fields), MAX_FIELDS))
    steps_said = said.get("steps") or []
    if not isinstance(steps_said, list):
        loaded.problems.append("its 'steps' are not a list: what each step is, is not said")
        steps_said = []
    if len(steps_said) > MAX_STEPS:
        loaded.problems.append(
            "it says what %d steps are; a result holds at most %d, and the first %d are read"
            % (len(steps_said), MAX_STEPS, MAX_STEPS)
        )
    for step in steps_said[:MAX_STEPS]:
        number = step.get("step") if isinstance(step, dict) else None
        if isinstance(number, int) and not isinstance(number, bool) and 0 <= number < 10**6:
            kept = {"step": step["step"]}
            for key in ("time", "frequency"):
                if _finite(step.get(key)):
                    kept[key] = float(step[key])
            if isinstance(step.get("mode"), int) and not isinstance(step["mode"], bool) and 0 <= step["mode"] < 10**6:
                kept["mode"] = step["mode"]
            loaded.steps.append(kept)
    limits_said = said.get("limits") or []
    if not isinstance(limits_said, list):
        loaded.problems.append("its 'limits' are not a list: no limit is read")
        loaded.unread_limits.append("its 'limits' are not a list: no limit is read")
        limits_said = []
    if len(limits_said) > MAX_LIMITS:
        unread = "it says %d limits; a result holds at most %d, and the first %d are read" % (
            len(limits_said),
            MAX_LIMITS,
            MAX_LIMITS,
        )
        loaded.problems.append(unread)
        loaded.unread_limits.append(unread)
    for limit in limits_said[:MAX_LIMITS]:
        problem = _limit_problem(limit, loaded.fields)
        if problem is not None:
            loaded.problems.append(problem)
            loaded.unread_limits.append(problem)
            continue
        kept = {key: limit[key] for key in ("field", "of", "quantity", "unit") if key in limit}
        kept["threshold"], kept["peak"] = float(limit["threshold"]), float(limit["peak"])
        kept["bound"] = limit.get("bound", "upper")
        # Whether it held is worked out, never believed: what the record says has to agree ('record.contradiction').
        said_held = {"held": limit["held"]} if "held" in limit else {}
        contradicts = record.contradiction(dict(kept, **said_held), loaded.fields.get(kept.get("field")))
        if contradicts is not None:
            unread = "the record's limit on '%s' contradicts itself: %s - it is not drawn" % (
                kept.get("field") or kept.get("quantity"),
                contradicts,
            )
            loaded.problems.append(unread)
            loaded.unread_limits.append(unread)
            continue
        kept["held"] = record.limit_held(kept["peak"], kept["threshold"], kept["bound"])
        if _text(limit.get("name")):
            kept["name"] = limit["name"]
        if _text(limit.get("where")):
            kept["where"] = limit["where"]
        at = limit.get("at")
        if isinstance(at, list) and len(at) == 3 and all(_finite(c) for c in at):
            kept["at"] = [float(c) for c in at]
        loaded.limits.append(kept)
    default = said.get("default")
    if isinstance(default, dict) and isinstance(default.get("field"), str) and default["field"] in loaded.fields:
        chosen = _range_of(default.get("range", "auto"))
        loaded.default = {"field": default["field"], "range": chosen if chosen is not None else "auto"}
    if not loaded.fields:
        raise ResultError(
            "it holds no field that can be drawn%s" % (": " + "; ".join(loaded.problems[:3]) if loaded.problems else "")
        )
    return loaded


def _index(value) -> TypeGuard[int]:
    """Whether 'value' is what a glTF index is: a whole number, not a bool, not negative."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _as_numpy(values):
    """An 'array' of numbers as a NumPy view of the same bytes, where NumPy is; else None."""
    np = cae_support._numpy()  # pylint: disable=protected-access
    if np is None or not isinstance(values, array):
        return None
    return np.frombuffer(values, dtype=np.dtype(values.typecode))


def _all_finite(values):
    """Whether every one of 'values' is a finite number: over their bytes where NumPy is, one at a time where not."""
    view = _as_numpy(values)
    if view is not None:
        return bool(
            view.size == 0 or cae_support._numpy().isfinite(view).all()  # pyright: ignore[reportOptionalMemberAccess]
        )  # pylint: disable=protected-access
    return all(math.isfinite(v) for v in values)


def _largest(values):
    """The largest of 'values' (not empty)."""
    view = _as_numpy(values)
    return int(view.max()) if view is not None else max(values)


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _text(value, empty=False):
    return isinstance(value, str) and (empty or value) and len(value) <= MAX_TEXT and value.isprintable()


def _field_problem(found):
    if not isinstance(found, dict):
        return "a field is not a mapping: left out"
    name = found.get("name")
    if not isinstance(name, str) or not NAME.match(name):
        return "a field's name %r is no name a field is drawn by: left out" % (str(name)[:MAX_TEXT],)
    if (
        not isinstance(found.get("kind"), str)
        or not isinstance(found.get("location"), str)
        or found["kind"] not in KINDS
        or found["location"] not in LOCATIONS
    ):
        return "field '%s' is of no kind or place a result has: left out" % name
    if not _text(found.get("unit", ""), empty=True) or not _text(found.get("quantity", name), empty=True):
        return "field '%s' says its unit or its quantity in more than a short line: left out" % name
    if not isinstance(found.get("steps"), dict) or not found["steps"]:
        return "field '%s' has no values: left out" % name
    if not all(isinstance(step, str) and STEP.match(step) for step in found["steps"]):
        return "field '%s' names a step that is not a number: left out" % name
    return None


def _limit_problem(limit, fields=None):
    if not isinstance(limit, dict):
        return "a limit is not a mapping: left out"
    if limit.get("of") == RUN and isinstance(limit.get("of"), str):
        # Of the run as a whole: no field, and what it is a limit of is its quantity.
        if "field" in limit or not _text(limit.get("quantity")):
            return "a limit of the run says what it is a limit of, and names no field: left out"
        named = limit["quantity"]
    else:
        if not _text(limit.get("field")):
            return "a limit names no field, and is not one of the run: left out"
        named = limit["field"]
        if fields is not None and named not in fields:
            return "the limit on '%s' names no field this result holds: left out" % named
    if not _text(limit.get("unit", ""), empty=True):
        return "the limit on '%s' says its unit in more than a short line: left out" % named
    if not _finite(limit.get("threshold")) or not _finite(limit.get("peak")):
        return "the limit on '%s' is not two finite numbers: left out" % named
    if not _text(limit.get("quantity", named), empty=True):
        return "the limit on '%s' says its quantity in more than a short line: left out" % named
    if "where" in limit and not _text(limit.get("where")):
        return "the limit on '%s' says where its peak is in more than a short line: left out" % named
    if "bound" in limit and (not isinstance(limit["bound"], str) or limit["bound"] not in BOUNDS):
        return "the limit on '%s' bounds neither from above nor from below: left out" % named
    return None


def _range_of(value):
    """'auto', 'allowable' or (low, high) from what a request or a result says; None for what is none of them."""
    if value in RANGES:
        return value
    if isinstance(value, str):
        parts = value.split(":")
        if len(parts) != 2:
            return None
        try:
            value = [float(parts[0]), float(parts[1])]
        except ValueError:
            return None
    if isinstance(value, (list, tuple)) and len(value) == 2 and all(_finite(v) for v in value):
        low, high = float(value[0]), float(value[1])
        return (low, high) if low < high else None
    return None


def parse_range(value):
    """What '--range' says: 'auto', 'allowable' or '(low, high)', or ResultError naming what it takes."""
    chosen = _range_of(value)
    if chosen is None:
        raise ResultError("a range is 'auto', 'allowable' or '<low>:<high>' with low below high, not %r" % (value,))
    return chosen


# How a number is written for a person: the one way, a legend's and a finding's ('cae_support.figures', review K10).
figures = cae_support.figures


def describe_step(loaded, step):
    """How a step is said: 'Mode 3, 412 Hz', 't = 0.5 s', or 'Step 2'; None for a result of one step that says nothing."""
    said = next((s for s in loaded.steps if s["step"] == step), {"step": step})
    if "mode" in said or "frequency" in said:
        text = "Mode %d" % said.get("mode", step)
        if "frequency" in said:
            text += ", %s Hz" % figures(said["frequency"], 4)
        return text
    if "time" in said:
        return "t = %s s" % figures(said["time"], 4)
    if len(loaded.step_numbers()) > 1:
        return "Step %d" % step
    return None


def steps_taken(loaded, steps):
    """The steps 'steps' as '--step' takes them, each with what it is: "1 (t = 0.5 s), 2 (t = 1 s)" (review K9).

    A mode is asked for by its number, and a step by its own; what it is -
    its time, its mode and frequency - beside it, where the result says.
    """
    said = {s["step"]: s for s in loaded.steps}
    texts = []
    for step in sorted(steps):
        number = said.get(step, {}).get("mode", step)
        described = describe_step(loaded, step)
        texts.append("%d (%s)" % (number, described) if described and described != "Step %d" % step else str(number))
    return ", ".join(texts)


def scalars(loaded, name, step):
    """One number per element of field 'name' at 'step': itself, a vector's magnitude, a tensor's von Mises equivalent.

    An array where NumPy is - the same numbers, worked out over the field's
    bytes rather than a number at a time - and a list where it is not.
    """
    found = loaded.field(name)
    if step not in found["steps"]:
        raise ResultError("field '%s' has no step %d; it has %s" % (name, step, steps_taken(loaded, found["steps"])))
    flat, width = found["steps"][step], found["components"]
    np = cae_support._numpy()  # pylint: disable=protected-access
    if np is None or not isinstance(flat, array):
        return record.drawn_values(flat, width)
    values = np.frombuffer(flat, dtype=np.dtype(flat.typecode)).astype(np.float64)
    if width == 1:
        return values
    each = values.reshape(-1, width)
    if width == 3:
        return np.sqrt(each[:, 0] ** 2 + each[:, 1] ** 2 + each[:, 2] ** 2)
    xx, yy, zz, xy, yz, zx = (each[:, k] for k in range(6))
    return np.sqrt(0.5 * ((xx - yy) ** 2 + (yy - zz) ** 2 + (zz - xx) ** 2) + 3.0 * (xy * xy + yz * yz + zx * zx))


def _extremes(values):
    """'(lowest, highest)' of 'values', '(0.0, 0.0)' of none: over an array where it is one."""
    if hasattr(values, "dtype"):
        return (float(values.min()), float(values.max())) if len(values) else (0.0, 0.0)
    return min(values, default=0.0), max(values, default=0.0)


def _on_surface(loaded):
    """Which points the surface's triangles name, worked out once per result: a mask over its points."""
    mask = getattr(loaded, "_surface", None)
    if mask is None:
        np = cae_support._numpy()  # pylint: disable=protected-access
        if np is not None and isinstance(loaded.triangles, array):
            mask = np.zeros(loaded.count, dtype=bool)
            mask[np.frombuffer(loaded.triangles, dtype=np.dtype(loaded.triangles.typecode))] = True
        else:
            mask = bytearray(loaded.count)
            for k in loaded.triangles:
                mask[k] = 1
        loaded._surface = mask  # pylint: disable=protected-access
    return mask


# The most steps 'choices' lists of one field: a reader picks among a few hundred,
# and a transient of thousands is played rather than picked through.
MAX_CHOSEN_STEPS = 500


def choices(loaded):
    """What a reader can choose to draw of the result: its fields, and the steps or modes of each.

    What the Analysis tabs offer beside the model (docs/design/export-and-render.md,
    10.2): '{"fields": [...], "deformable": ...}', a field as '{"field", "quantity",
    "unit", "kind", "steps"}' in the order the result holds them, each step as
    '--step' takes it ('number': a mode by its number) and as a legend says it
    ('said', 'describe_step'; None for a result of one step that says nothing) -
    the first MAX_CHOSEN_STEPS of a field's, and 'more' how many after them;
    'deformable', whether a displacement in a length unit is there to draw the
    shape moved by ('displacement_of').
    """
    said = {each["step"]: each for each in loaded.steps}
    fields = []
    for name, found in loaded.fields.items():
        numbers = sorted(found["steps"])
        fields.append(
            {
                "field": name,
                "quantity": quantity_of(found),
                "unit": found["unit"],
                "kind": found["kind"],
                "steps": [
                    {"number": said.get(step, {}).get("mode", step), "said": describe_step(loaded, step)}
                    for step in numbers[:MAX_CHOSEN_STEPS]
                ],
                "more": max(0, len(numbers) - MAX_CHOSEN_STEPS),
            }
        )
    every = loaded.step_numbers()
    return {"fields": fields, "deformable": any(displacement_of(loaded, step) is not None for step in every[:1])}


def quantity_of(found):
    """What a field's numbers are of, as a legend says it: a vector's magnitude and a tensor's equivalent named so."""
    if found["kind"] == "vector":
        return "%s (magnitude)" % found["quantity"]
    if found["kind"] == "tensor":
        return "%s (von Mises equivalent)" % found["quantity"]
    return found["quantity"]


def limit_on(loaded, name):
    """The limit 'name' was judged against, or None."""
    return next((limit for limit in loaded.limits if limit.get("field") == name), None)


def displacement_of(loaded, step):
    """The field a result is deformed by at 'step', and its unit's length in metres: '(field, metres)', or None."""
    vectors = [
        f for f in loaded.fields.values() if f["kind"] == "vector" and f["location"] == "point" and step in f["steps"]
    ]
    named = [f for f in vectors if f["name"] == "displacement" or "displacement" in f["quantity"].lower()]
    for found in named + vectors:
        metres = LENGTHS.get(found["unit"].strip())
        if metres is not None:
            return found, metres
    return None


def choose(loaded, field=None, step=None, span=None):
    """The field, step and range a picture shows: what was asked, else what the result says, else the first of each."""
    if field is None:
        # What the result says to show; else what it was judged by; else its first field.
        field = (loaded.default or {}).get("field") or next(
            (limit["field"] for limit in loaded.limits if limit.get("field") in loaded.fields),
            next(iter(loaded.fields)),
        )
    found = loaded.field(field)
    steps = sorted(found["steps"])
    if step is None:
        step = steps[0]
    step = int(step)
    if step not in found["steps"]:
        # A mode is asked for by its number, whatever step the solver wrote it as.
        moded = [said["step"] for said in loaded.steps if said.get("mode") == step and said["step"] in found["steps"]]
        if not moded and len(steps) == 1 and describe_step(loaded, steps[0]) is None:
            # Not "it has 0": a step the solver never named is no step a reader asks for.
            raise ResultError(
                "field '%s' is one static answer, not a series of steps or modes: there is no step or mode %d of it "
                "to draw - leave out '--step'" % (field, step)
            )
        if not moded:
            raise ResultError(
                "field '%s' has no step or mode %d; it has %s" % (field, step, steps_taken(loaded, steps))
            )
        step = moded[0]
    if span is None:
        span = (loaded.default or {}).get("range", "auto") if field == (loaded.default or {}).get("field") else "auto"
    return field, step, parse_range(span) if not isinstance(span, tuple) else span


def scale_of(loaded, field=None, step=None, span=None, deformation=None, phase=None):
    """What the colour bar of one field of one step says, coloured over 'span' ('--range'): the scale (see the module).

    The one place a picture's scale is worked out: 'coloured' draws by it, a
    video is planned by it ('video_plan'), and the legend PartCAD composes is
    of it - so that a picture and a video of the same result, field, range and
    step say the same. 'problems' in it is what was asked that could not be
    done, each a sentence; 'unread_limits' the limits the record holds that
    are not read, which the legend says.
    """
    return _scaled(loaded, field, step, span, deformation, phase)[0]


def _scaled(loaded, field, step, span, deformation, phase):
    """'(scale, drawn)': the scale ('scale_of'), and what drawing by it needs - the field, step, values and movement."""
    field, step, chosen = choose(loaded, field, step, span)
    found = loaded.field(field)
    values: Any = scalars(loaded, field, step)
    swing = 1.0 if phase is None else math.sin(phase)
    if phase is not None:
        values = abs(swing) * values if hasattr(values, "dtype") else [abs(swing) * v for v in values]
    problems = []
    limit = limit_on(loaded, field)
    if chosen == "allowable":
        if limit is not None and limit.get("bound") == "lower":
            problems.append(
                "'%s' is held above a floor, not under a ceiling, so it is drawn over its own range, not up to an "
                "allowable one" % field
            )
            chosen = "auto"
        elif limit is None or limit["threshold"] <= 0:
            problems.append(
                "'%s' was judged against no limit, so it is drawn over its own range, not up to an allowable one"
                % field
            )
            chosen = "auto"
        else:
            low, high, how = 0.0, limit["threshold"], "allowable"
    if chosen == "auto":
        if phase is not None:
            # A swing is drawn on the scale of its widest, or every frame would be all of it.
            low, high = _extremes(scalars(loaded, field, step))
        else:
            low, high = _extremes(values)
        how = "auto"
    elif chosen != "allowable":
        (low, high), how = chosen, "given"
    # The extremes of what is drawn: a value per face is drawn on every face,
    # one per node only at the nodes of the surface - an interior node's is in
    # the range and in no colour. A limit's peak beyond them is not on the
    # picture, which the legend says ('shown').
    if found["location"] == "face":
        shown = list(_extremes(values))
    else:
        # The surface's nodes, marked once per result ('_on_surface').
        on = _on_surface(loaded)
        if hasattr(values, "dtype") and hasattr(on, "dtype"):
            shown = list(_extremes(values[on]))
        else:
            shown = list(_extremes([values[k] for k in range(loaded.count) if on[k]]))
        del on
    factor = moved = None
    if deformation:
        moved = displacement_of(loaded, step)
        if moved is None:
            problems.append(
                "this result holds no displacement in a length unit at this step, so it is drawn undeformed"
            )
        else:
            factor = float(deformation)
    said: dict[str, Any] = {
        "field": field,
        "quantity": quantity_of(found),
        "unit": found["unit"],
        "range": how,
    }
    if limit is not None:
        said["limit"] = {
            key: limit[key] for key in ("threshold", "peak", "held", "name", "unit", "bound", "where") if key in limit
        }
    step_said = describe_step(loaded, step)
    if step_said:
        said["step"] = step_said
    if factor is not None:
        said["deformation"] = factor
    scale = dict(
        said,
        low=low,
        high=high,
        shown=shown,
        problems=problems,
        limits=[dict(limit) for limit in loaded.limits],
        unread_limits=loaded.unread_limits.said(),
    )
    drawn = {"said": said, "found": found, "step": step, "values": values, "swing": swing, "moved": moved}
    return scale, drawn


def motion_of(loaded, field, step, asked_step):
    """How a video of 'field' moves (4.1): 'oscillate' a mode, play a transient's 'steps', or 'turn' one step."""
    said = next((each for each in loaded.steps if each["step"] == step), {})
    if "mode" in said or "frequency" in said:
        return "oscillate"
    if asked_step is None and len(loaded.step_numbers(field)) > 1:
        return "steps"
    return "turn"


def video_plan(loaded, field=None, step=None, span=None, deformation=None):
    """What a video of a result shows, worked out once for the renderer drawing it and the legend composed for it.

    '{"field", "step", "span", "motion", "scale"}': the field and the step as
    'choose' picks them, how it moves ('motion_of'), the range every frame is
    coloured over - of a mode's whole swing, of every step of a transient
    under 'auto', or what was asked - and the scale ('scale_of') of what the
    whole video shows: a transient's 'shown' is the extremes over every step it
    plays. The daemon composes the legend's rows from that scale, as it does a
    picture's from the scale of the picture, and the renderer colours by it.
    """
    asked_step = step
    field, step, span = choose(loaded, field, step, span)
    motion = motion_of(loaded, field, step, asked_step)
    steps = loaded.step_numbers(field) if motion == "steps" else [step]
    relabel = False
    if motion == "steps":
        # Every step is read, for the scale of the whole video: held to what a
        # drawing may do before any is (review N4 - ten thousand steps).
        draw_bound.work_of_plan(len(steps), loaded.count)
    if motion == "steps" and span == "auto":
        # One scale for every step, or each frame would be all of it.
        low = high = None
        for each in steps:
            values = scalars(loaded, field, each)
            if len(values):
                least, most = _extremes(values)
                low = least if low is None else min(low, least)
                high = most if high is None else max(high, most)
        low, high = (low or 0.0), (high or 0.0)
        span, relabel = (low, high if high > low else low + 1.0), True
    scale = scale_of(loaded, field, step, span, deformation)
    if relabel:
        scale["range"] = "auto"
    if motion == "steps":
        every = [scale_of(loaded, field, each, span)["shown"] for each in steps]
        scale["shown"] = [min(s[0] for s in every), max(s[1] for s in every)]
    return {"field": field, "step": step, "span": span, "motion": motion, "scale": scale}


# How large a mode's swing is drawn when no deformation is asked: its largest
# displacement this share of the part's size ('mode_factor').
MODE_SHARE = 0.1
# How many times a second a mode swings in a video or a sequence of frames of it.
SWINGS_PER_SECOND = 1.0


def mode_factor(loaded, step):
    """The factor a mode's displacement is drawn at for its largest to be 'MODE_SHARE' of the part's size; None without one."""
    np = cae_support._numpy()  # pylint: disable=protected-access
    moved = displacement_of(loaded, step)
    if moved is None or np is None:
        return None
    vectors, metres = moved
    shift = np.asarray(vectors["steps"][step], dtype=np.float64).reshape(-1, 3) * metres
    largest = float(np.max(np.linalg.norm(shift, axis=1))) if len(shift) else 0.0
    points = np.asarray(loaded.points, dtype=np.float64).reshape(-1, 3)
    size = float(np.linalg.norm(points.max(axis=0) - points.min(axis=0))) if len(points) else 0.0
    if not (largest > 0 and size > 0 and math.isfinite(largest)):
        return None
    factor = MODE_SHARE * size / largest
    # Said in the legend: two figures are what a reader takes in.
    figures = 10 ** (math.floor(math.log10(factor)) - 1)
    return round(factor / figures) * figures


def mesh_frames(loaded, field=None, step=None, span=None, deformation=None, fps=25.0, duration=4.0):
    """A result as a sequence of mesh frames (4.1, 4.2): '(plan, frames)', each frame '(time, points, triangles, values)'.

    What a render type that takes mesh frames is handed of an analysis
    ('partcad_utils.feed.MESH'), read the way a picture and a video of it are -
    the plan of the video ('video_plan'), and each frame's surface and values
    as 'coloured' works them out ('_scaled', '_surface_arrays') - and nothing
    read twice: a transient's steps one frame each, in order, 'fps' a second; a
    mode swinging for 'duration' seconds at 'fps', its shape moved by the
    deformation (or 'mode_factor') times a sine, its values that sine's size;
    one step, one frame. Points in millimetres, in the part's frame, Z up; the
    triangles with the first frame only (a result's surface is one surface);
    the values one a point. 'deformation', asked, moves every frame by the
    displacement times it. Needs NumPy, which every drawing process has.
    """
    np = cae_support._numpy()  # pylint: disable=protected-access
    if np is None:
        raise ResultError("a result is made mesh frames of with NumPy, which this process does not have")
    plan = video_plan(loaded, field, step, span, deformation)
    field, step, span, motion = plan["field"], plan["step"], plan["span"], plan["motion"]
    fps = float(fps)
    if motion == "oscillate":
        if deformation is None:
            deformation = mode_factor(loaded, step)
        count = max(1, int(round(fps * float(duration))))
        moments = [(step, 2.0 * math.pi * SWINGS_PER_SECOND * k / fps) for k in range(count)]
    elif motion == "steps":
        moments = [(each, None) for each in loaded.step_numbers(field)]
    else:
        moments = [(step, None)]
    draw_bound.work_of_mesh(len(moments), loaded.count, look="result")

    def frames():
        for k, (each, phase) in enumerate(moments):
            _scale, drawn = _scaled(loaded, field, each, span, deformation, phase)
            part, triangles, values = _surface_arrays(np, loaded, drawn, deformation, drawn["found"], drawn["values"])
            yield k / fps, part * 1000.0, (triangles if k == 0 else None), values

    return dict(plan, frames=len(moments), deformation=deformation), frames()


def coloured(loaded, field=None, step=None, span=None, deformation=None, phase=None, section=None, surface=False):
    """One field of one step coloured over 'span' ('--range'), as the bytes of a binary glTF: '(bytes, scale)'.

    'deformation' draws the surface moved by the displacement times that
    factor; 'phase', in radians, draws it a sine of that through a mode's
    swing - the values scaled with it - which is a frame of a mode oscillating.
    'scale' is what the colour bar says ('scale_of'). With 'surface' the first
    of the two is the coloured surface instead of a file of it: '(points,
    triangles, colours)', in metres and the part's frame, Z up, cut at the
    ramp's stops ('cae_support.coloured_surface') - a video's frame.
    """
    scale, drawn = _scaled(loaded, field, step, span, deformation, phase)
    found, values, said = drawn["found"], drawn["values"], drawn["said"]
    low, high = scale["low"], scale["high"]
    cells, corners = loaded.cells, loaded.corners
    np = cae_support._numpy()  # pylint: disable=protected-access
    if np is not None:
        part, triangles, values = _surface_arrays(np, loaded, drawn, deformation, found, values)
        if found["location"] == "face":
            cells = corners = None
    else:
        flat = loaded.points
        if drawn["moved"] is not None:
            vectors, metres = drawn["moved"]
            assert deformation is not None
            scaled = float(deformation) * metres * drawn["swing"]
            shift = vectors["steps"][drawn["step"]]
            flat = [flat[k] + scaled * shift[k] for k in range(len(flat))]
        # Back to the part's frame, which 'glb_bytes' turns into the glTF's again:
        # one list of points, made once.
        part = [(flat[k], -flat[k + 2], flat[k + 1]) for k in range(0, len(flat), 3)]
        del flat
        corners_of = loaded.triangles
        triangles = (tuple(corners_of[k : k + 3]) for k in range(0, len(corners_of), 3))
        if surface or found["location"] == "face":
            # Read more than once below, or handed back.
            triangles = list(triangles)
        if found["location"] == "face":
            assert isinstance(triangles, list)
            # A value per face is that face's colour: each face gets points of its own.
            part = [part[k] for triangle in triangles for k in triangle]
            values = [v for v in values for _ in range(3)]
            triangles = [(3 * k, 3 * k + 1, 3 * k + 2) for k in range(len(triangles))]
            cells = corners = None
    try:
        if surface:
            points, triangles, _values, colours, _low, _high = cae_support.coloured_surface(
                part, triangles, values, low, high
            )
            return (points, triangles, colours), scale
        data = cae_support.glb_bytes(
            part, triangles, values, low=low, high=high, cells=cells, corners=corners, section=section, field=said
        )
    except cae_support.ToolFailed as e:
        # What the drawing could not do is this result's to say, as a sentence (review K3).
        raise ResultError(str(e)) from None
    return data, scale


def _surface_arrays(np, loaded, drawn, deformation, found, values):
    """'coloured' over arrays: the surface's points in the part's frame, moved as asked, its triangles and its values.

    The same numbers as the lists 'coloured' makes without NumPy - a point
    moved by the displacement in double precision, then turned back into the
    part's frame - read from the result's own bytes, without a Python object
    per number.
    """
    flat = np.frombuffer(loaded.points, dtype=np.dtype(loaded.points.typecode)).astype(np.float64)
    if drawn["moved"] is not None:
        vectors, metres = drawn["moved"]
        scaled = float(deformation) * metres * drawn["swing"]
        shift = vectors["steps"][drawn["step"]]
        flat = flat + scaled * np.asarray(shift, dtype=np.float64)
    xyz = flat.reshape(-1, 3)
    part = np.stack([xyz[:, 0], -xyz[:, 2], xyz[:, 1]], axis=1)
    del flat, xyz
    triangles = np.frombuffer(loaded.triangles, dtype=np.dtype(loaded.triangles.typecode)).astype(np.int64)
    triangles = triangles.reshape(-1, 3)
    values = np.asarray(values, dtype=np.float64)
    if found["location"] == "face":
        # A value per face is that face's colour: each face gets points of its own.
        part = part[triangles.reshape(-1)]
        values = np.repeat(values, 3)
        triangles = np.arange(len(part), dtype=np.int64).reshape(-1, 3)
    return part, triangles, values


def default_model(loaded, allowable=False):
    """The model an analysis hands back, coloured as the result says by default: what 'pc cae fea' and the tabs read."""
    return coloured(loaded, span="allowable" if allowable else None)


def vtu_bytes(loaded) -> bytes:
    """The result as a VTK unstructured grid ('.vtu', ASCII), as bytes: what 'write_vtu' writes."""
    import io

    out = io.BytesIO()
    write_vtu(loaded, out)
    return out.getvalue()


def write_vtu(loaded, out) -> int:
    """Write the result to 'out' as a VTK unstructured grid ('.vtu', ASCII): its volume or surface, every field at
    every step. Returns how many bytes it wrote.

    Points in millimetres in the part's frame (Z up) - the unit a displacement
    is in, so that ParaView's Warp By Vector moves the part by what it moved
    rather than a thousandth of it (review of stage 6, L4: they were in metres
    beside a displacement in mm). A vector and a tensor are turned back with
    them; a tensor is written as six components, XX YY ZZ XY YZ XZ, which
    ParaView reads as a symmetric one. A field per face is cell data of the
    surface, so where there is one the grid is the surface.

    What the numbers are is in the grid's FieldData ('_vtu_field_data'): the
    points' length unit, each field's quantity and unit, and for every step its
    number and - where the result says them - its time, its mode and its
    frequency, in the order of the '<field>_step<N>' arrays.

    Written as it goes, a step at a time, each read when it is written (review
    K1): never the whole file, nor every step, in memory at once - and never
    more bytes than the drawing process may write ('draw_bound.written').
    """
    # The fewest bytes it can be - a digit and a space a number - asked before
    # any of it is written: one past what a drawing may write is refused at once.
    numbers_count = len(loaded.points) + len(loaded.cells if loaded.cells is not None else loaded.triangles) * 2
    for found in loaded.fields.values():
        per = loaded.count if found["location"] == "point" else len(loaded.triangles) // 3
        numbers_count += len(found["steps"]) * per * found["components"]
    if numbers_count * 2 > draw_bound.limits["bytes"]:
        raise draw_bound.Over(
            "a VTU of this result would be at least %s, more than the %s a drawing of a result writes - %s says "
            "how much"
            % (
                draw_bound.size(numbers_count * 2),
                draw_bound.size(draw_bound.limits["bytes"]),
                draw_bound.said("bytes"),
            )
        )
    count = [0]

    def put(text):
        data = text.encode("ascii")
        count[0] += len(data)
        draw_bound.written(count[0], "a VTU of this result")
        out.write(data)

    def numbers(texts, per_line=8192):
        """A long run of numbers, space separated, written a few thousand at a time."""
        line = []
        first = True
        for text in texts:
            line.append(text)
            if len(line) == per_line:
                put(("" if first else " ") + " ".join(line))
                first, line = False, []
        if line:
            put(("" if first else " ") + " ".join(line))
        put("\n")

    per_face = any(f["location"] == "face" for f in loaded.fields.values())
    mm = 1.0 / LENGTHS["mm"]
    flat = loaded.points
    count_points = len(flat) // 3
    if loaded.cells is not None and not per_face:
        corners = loaded.corners
        connectivity = loaded.cells
        kind = {4: 10, 5: 14, 6: 13, 8: 12}[corners]
    else:
        corners = 3
        connectivity = loaded.triangles
        kind = 5
    cells = len(connectivity) // corners
    head = [
        '<?xml version="1.0"?>',
        '<VTKFile type="UnstructuredGrid" version="1.0" byte_order="LittleEndian">',
        "<UnstructuredGrid>",
    ]
    head += _vtu_field_data(loaded)
    head += [
        '<Piece NumberOfPoints="%d" NumberOfCells="%d">' % (count_points, cells),
        "<Points>",
        '<DataArray type="Float64" NumberOfComponents="3" format="ascii">',
    ]
    put("\n".join(head) + "\n")
    numbers("%.9g %.9g %.9g" % (flat[k] * mm, -flat[k + 2] * mm, flat[k + 1] * mm) for k in range(0, len(flat), 3))
    put("</DataArray>\n</Points>\n<Cells>\n")
    put('<DataArray type="Int64" Name="connectivity" format="ascii">\n')
    numbers(str(k) for k in connectivity)
    put("</DataArray>\n")
    put('<DataArray type="Int64" Name="offsets" format="ascii">\n')
    numbers(str(corners * (k + 1)) for k in range(cells))
    put("</DataArray>\n")
    put('<DataArray type="UInt8" Name="types" format="ascii">\n')
    numbers(str(kind) for _ in range(cells))
    put("</DataArray>\n</Cells>\n")
    several = len(loaded.step_numbers()) > 1
    for location, tag in (("point", "PointData"), ("face", "CellData")):
        names = [name for name in sorted(loaded.fields) if loaded.fields[name]["location"] == location]
        if not names:
            continue
        put("<%s>\n" % tag)
        for name in names:
            found = loaded.fields[name]
            for step in sorted(found["steps"]):
                label = "%s_step%d" % (name, step) if several else name
                put(
                    '<DataArray type="Float64" Name="%s" NumberOfComponents="%d" format="ascii">\n'
                    % (label, found["components"])
                )
                numbers("%.9g" % v for v in _part_frame(found["steps"][step], found["kind"]))
                put("</DataArray>\n")
        put("</%s>\n" % tag)
    put("</Piece>\n</UnstructuredGrid>\n</VTKFile>\n")
    return count[0]


def _vtu_strings(name, texts):
    """A FieldData array of text, as VTK writes one: each text's UTF-8 bytes as numbers, each ended by a nought."""
    codes = " ".join(" ".join(str(b) for b in text.encode("utf-8")) + " 0" if text else "0" for text in texts)
    return [
        '<Array type="String" Name="%s" NumberOfTuples="%d" format="ascii">' % (name, len(texts)),
        codes,
        "</Array>",
    ]


def _vtu_numbers(name, kind, values):
    return [
        '<DataArray type="%s" Name="%s" NumberOfTuples="%d" format="ascii">' % (kind, name, len(values)),
        " ".join(("%d" % v) if kind == "Int32" else ("%.9g" % v) for v in values),
        "</DataArray>",
    ]


def _vtu_field_data(loaded):
    """What a VTU's numbers are: its 'FieldData' (see 'vtu_bytes')."""
    names = sorted(loaded.fields)
    out = ["<FieldData>"]
    out += _vtu_strings("length_unit", ["mm"])
    out += _vtu_strings("fields", names)
    # What each array holds as written - a vector's three components, a
    # tensor's six - and not what a picture draws of it (review K9: it said
    # "(magnitude)" of an array of vectors).
    out += _vtu_strings("quantities", [loaded.fields[n]["quantity"] for n in names])
    out += _vtu_strings("units", [loaded.fields[n]["unit"] for n in names])
    steps = loaded.step_numbers()
    said = {s["step"]: s for s in loaded.steps}
    out += _vtu_numbers("step", "Int32", steps)
    if any("time" in said.get(k, {}) for k in steps):
        out += _vtu_numbers("time_s", "Float64", [said.get(k, {}).get("time", math.nan) for k in steps])
    if any("mode" in said.get(k, {}) for k in steps):
        # A step that is no mode is -1: a mode is numbered from nought.
        out += _vtu_numbers("mode", "Int32", [said.get(k, {}).get("mode", -1) for k in steps])
    if any("frequency" in said.get(k, {}) for k in steps):
        out += _vtu_numbers("frequency_Hz", "Float64", [said.get(k, {}).get("frequency", math.nan) for k in steps])
    return out + ["</FieldData>"]


def _part_frame(values, kind):
    """A field's numbers turned back from the glTF's frame into the part's: (X, Y, Z) -> (X, -Z, Y)."""
    if kind == "scalar":
        return list(values)
    out = []
    if kind == "vector":
        for k in range(0, len(values), 3):
            x, y, z = values[k : k + 3]
            out += [x, -z, y]
        return out
    for k in range(0, len(values), 6):
        # Stored as XX YY ZZ XY YZ ZX of the glTF's frame; the part's xx = XX, yy = ZZ, zz = YY,
        # xy = -ZX, yz = -YZ, zx = XY. Written as XX YY ZZ XY YZ XZ.
        XX, YY, ZZ, XY, YZ, ZX = values[k : k + 6]
        out += [XX, ZZ, YY, -ZX, -YZ, XY]
    return out


def unpack_floats(data):
    """Little-endian float32s as numbers: what a test reads an array back with."""
    return list(struct.unpack("<%df" % (len(data) // 4), data))
