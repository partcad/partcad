#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a process drawing an analysis's result may hold and write, enforced in that process (review K1).

A result is read, coloured, cut at the colour scale's stops and written - as a
model, a picture, a video or a VTU - only by a process that draws and ends when
it is done: never by the daemon, which reads nothing of a result but what its
drawing process answers. That process works under three bounds, each a setting
of whoever asked, handed to it in its request ('draw_limits'):

  - what it may hold, in bytes ('drawMaxMemory', PC_DRAW_MAX_MEMORY): the
    process's own resident size, read from the kernel where it says it
    ('/proc/self/statm'), checked before every array it reads and every so
    many triangles it makes - and, where the platform has one, a limit on its
    address space: what it has mapped when the limit is set, plus this bound,
    plus 'ADDRESS_HEADROOM', which every program it starts inherits (review W4
    of stage 9: "a little above" it, said of a limit 1.4 GB above a bound of
    1 MB), so that whatever is not checked fails as a MemoryError rather than
    taking the machine;
  - how many triangles a drawing may make ('drawMaxTriangles',
    PC_DRAW_MAX_TRIANGLES): a field crafted to cross every stop of the scale
    on every edge cuts a triangle into eighteen;
  - how many bytes it may write ('drawMaxSize', PC_DRAW_MAX_SIZE): the model,
    the VTU;
  - how many layers of triangles a picture may draw over its pixels on
    average ('drawMaxOverdraw', PC_DRAW_MAX_OVERDRAW): the samples drawn,
    counted as they are drawn, against that many times the picture's pixels,
    and given up as soon as they are past it (review R7 of the N re-check: an
    average over the picture, not a count kept for each pixel) (review N5: a box
    around a thin triangle is no measure of what it draws): a surface is two
    or three deep wherever it is looked at, and four points under a million
    triangles that each cover half the picture kept a renderer at it for ten
    minutes.

Going over any of them is one sentence naming the bound and the setting
('Over'), said as soon as it is known - never a silence while the process
swaps, never a bare MemoryError. Standard library only: it runs in the drawing
sandbox, beside 'cae_result' and 'cae_support'.
"""

import os
import sys
from typing import Callable

try:
    import resource
except ImportError:  # Windows
    resource = None

# Each bound: its setting, its variable and its default. They agree (review N2):
# whatever is inside the triangle bound is drawn inside the memory bound. As
# measured on a result of two million points whose field crosses a stop of the
# scale on every edge - cut into 19.96 million triangles, as close to the bound
# as such a result comes - its model is made in 2.3 GB and its picture drawn in
# 2.4 GB; an honest million-point result's in 0.5 GB and 0.8 GB; and one step
# of a result of ten steps in what one step of a result of one takes. A solver
# of a part writes nothing near any of them.
SETTINGS = {
    "memory": ("drawMaxMemory", "PC_DRAW_MAX_MEMORY", 4 << 30),
    "triangles": ("drawMaxTriangles", "PC_DRAW_MAX_TRIANGLES", 20_000_000),
    "bytes": ("drawMaxSize", "PC_DRAW_MAX_SIZE", 1 << 30),
    "overdraw": ("drawMaxOverdraw", "PC_DRAW_MAX_OVERDRAW", 64),
    "work": ("drawMaxWork", "PC_DRAW_MAX_WORK", 2_000_000_000),
}

# What a triangle costs to colour - cut at the scale's stops and coloured - in
# triangles drawn: a frame whose surface is coloured afresh costs this many
# times its triangles more than one drawn from a surface already coloured.
COLOUR_COST = 3
DEFAULTS = {name: default for name, (_setting, _variable, default) in SETTINGS.items()}

# The most a bound may be ('user_config.MOST_SETTING'): past what a machine can
# hold or address, a number is no bound at all.
MOST = 1 << 50

# What the address-space limit leaves above the memory bound: the interpreter's
# own mappings, which are address space and not memory held.
ADDRESS_HEADROOM = 1 << 30

# How often a long loop asks how much is held: every this many items.
EVERY = 1 << 16

limits = dict(DEFAULTS)

# What this process held when it was given its bounds ('configure'): the
# interpreter, NumPy and - forked from a sandbox's zygote - what the zygote
# held, about 270 MB of it straight after the fork. The memory bound is over
# that (review R4 of the N re-check), as the address-space limit is over what
# the process had mapped: a bound below it refused a result of four points,
# as "reading this result would hold more than 190.7 MB".
baseline = 0

# Why this process's address space is not bounded, where 'configure' could not
# bound it: a sentence its answer carries, which the daemon says once (review
# N12) - or None where it is bounded, or was not asked to be.
unbounded = None


class Over(ValueError):
    """A drawing that would go past one of its bounds: the sentence says which, and the setting that sets it."""


def configure(said=None, address_limit=False):
    """Take the bounds 'said' in a request ('{"memory", "triangles", "bytes"}', whole numbers above nought).

    What is not said, or is no such number, keeps its default. With
    'address_limit', also limit the process's address space - to what it has
    mapped now, plus the memory bound, plus 'ADDRESS_HEADROOM' - where the
    platform can - Linux; macOS takes such a
    limit and does not enforce it, and Windows has none - and where it cannot,
    say why in 'unbounded', for the answer to carry (review N12).
    """
    global baseline  # pylint: disable=global-statement
    baseline = held()
    limits.clear()
    limits.update(DEFAULTS)
    for name, value in (said or {}).items() if isinstance(said, dict) else ():
        if name in limits and isinstance(value, int) and not isinstance(value, bool) and value > 0:
            # Past what a machine can hold or address, a number is no bound
            # (review N6): what the client's settings cap, capped here too.
            limits[name] = min(value, MOST)
    global unbounded  # pylint: disable=global-statement
    unbounded = None
    if not address_limit:
        return
    if resource is None or not hasattr(resource, "RLIMIT_AS") or sys.platform == "darwin":
        # macOS takes an address-space limit and does not enforce it; Windows
        # has none a process can set on itself.
        unbounded = _unbounded("macOS does not enforce one" if sys.platform == "darwin" else "Windows has none")
        return
    # Over what the process has mapped already - the interpreter, NumPy and
    # the stacks and arenas its threads reserved, which grow with the number
    # of cores and are address space rather than memory held (review N2).
    wanted = (address_space() or 0) + limits["memory"] + ADDRESS_HEADROOM
    try:
        _soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        if hard != resource.RLIM_INFINITY and wanted > hard:
            unbounded = _unbounded("its limit is lower than the bound, and is left as it is")
            return
        resource.setrlimit(resource.RLIMIT_AS, (wanted, hard))
    except (ValueError, OSError, OverflowError) as e:
        unbounded = _unbounded("setting its limit failed: %s" % (str(e) or type(e).__name__))


def _unbounded(why):
    """The sentence a drawing whose address space is not bounded says, once per daemon: why, and what holds instead."""
    return (
        "A drawing of a result cannot bound the address space it takes on this machine (%s): what it holds is "
        "checked as it draws, against %s" % (why, said("memory"))
    )


def said(name):
    """How a bound is named in a sentence: "the 'drawMaxMemory' setting (PC_DRAW_MAX_MEMORY)"."""
    setting, variable, _default = SETTINGS[name]
    return "the '%s' setting (%s)" % (setting, variable)


def size(value):
    """'value' bytes as a sentence says them, in the unit that keeps them short and true: '100 bytes', '7.6 MB'."""
    value = int(value)
    if value < 1 << 10:
        return "%d bytes" % value
    for shift, unit in ((30, "GB"), (20, "MB"), (10, "KB")):
        if value >= 1 << shift:
            return "%.1f %s" % (value / (1 << shift), unit)


def sizes(larger, limit):
    """A size and the limit it is past, as a sentence says them, never in the same words: 'partcad.records.sizes_said'.

    Its twin in the sandbox, which cannot import PartCAD; a test holds the two
    to one answer (review N9: a limit of 1 KB was said as '0 MB').
    """
    said = size(larger), size(limit)
    digits = 1
    while said[0] == said[1] and digits < 6:
        digits += 1
        said = tuple(_size_in(value, max(larger, limit), digits) for value in (larger, limit))
    if said[0] == said[1]:
        said = "%d bytes" % larger, "%d bytes" % limit
    return said


def _size_in(value, scale, digits):
    """'value' in the unit 'size' says 'scale' in, to 'digits' places."""
    if scale < 1 << 10:
        return "%d bytes" % value
    for shift, unit in ((30, "GB"), (20, "MB"), (10, "KB")):
        if scale >= 1 << shift:
            return "%.*f %s" % (digits, value / (1 << shift), unit)


def address_space():
    """The bytes of address space this process has mapped now, where the kernel says it; else None."""
    try:
        with open("/proc/self/statm", "rb") as f:
            return int(f.read().split()[0]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError, AttributeError):
        return None


def held():
    """The bytes this process holds now: its resident size where the kernel says it, its working set on Windows,
    else its peak (macOS), else 0."""
    try:
        with open("/proc/self/statm", "rb") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError, AttributeError):
        pass
    if sys.platform == "win32":
        return _working_set()
    if resource is not None:
        try:
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        except (ValueError, OSError):
            return 0
        # Kilobytes on Linux, bytes on macOS.
        return peak if sys.platform == "darwin" else peak * 1024
    return 0


def _working_set():
    """The working set of this process on Windows ('GetProcessMemoryInfo'), or 0 where it cannot be asked."""
    try:
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # pyright: ignore[reportAttributeAccessIssue]
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        if kernel32.K32GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return int(counters.WorkingSetSize)
    except (ImportError, AttributeError, OSError, ValueError):
        pass
    return 0


def memory(extra=0, what="drawing this result"):
    """Raise Over if holding 'extra' bytes more than now would go past the memory bound.

    The bound is over what the process held when it was given its bounds
    ('baseline'), not over all it holds: the interpreter and NumPy are not
    the drawing.
    """
    now = held()
    if now - baseline + extra > limits["memory"]:
        raise Over(
            "%s would hold more than %s over what its process held as it started, the most a drawing of a result "
            "may - %s says how much" % (what, size(limits["memory"]), said("memory"))
        )


def triangles(count, what="drawing this result"):
    """Raise Over if 'count' triangles is more than a drawing may make, or what is held now is past the memory bound.

    Asked every EVERY triangles or so by whatever makes them ('cae_support.split_at_levels').
    """
    if count > limits["triangles"]:
        raise Over(
            "%s makes more than %d triangles, the most a drawing of a result makes - %s says how many"
            % (what, limits["triangles"], said("triangles"))
        )
    memory(what=what)


def work_of_video(frames, triangles, width, height, colourings):
    """Raise Over if a video of 'frames' frames of 'triangles' triangles at 'width'x'height' is more than a drawing does.

    What a video costs is said before any frame is drawn (review N4): every
    frame draws its triangles and fills its pixels, and every surface coloured
    afresh - one for a turn, one a step for a transient, one a frame for a
    mode's swing ('colourings') - costs 'COLOUR_COST' times its triangles
    more. Answers the work, which is what the window it is drawn in is sized by.
    """
    work = frames * (triangles + width * height) + colourings * triangles * COLOUR_COST
    if work > limits["work"]:
        raise Over(
            "a video of this result would draw %d frames of %d triangles at %dx%d - %s triangles and pixels, more "
            "than the %s a drawing of a result draws - %s says how many: ask for fewer frames (--fps, --duration) "
            "or a smaller picture (--size)"
            % (frames, triangles, width, height, _many(work), _many(limits["work"]), said("work"))
        )
    return work


def work_of_plan(steps, points):
    """Raise Over if planning a video - reading every one of 'steps' steps of 'points' points - is more than a drawing does."""
    work = steps * points
    if work > limits["work"]:
        raise Over(
            "a video of this result would read its %d steps of %d points each - %s numbers, more than the %s a "
            "drawing of a result reads - %s says how many: ask for one step (--step)"
            % (steps, points, _many(work), _many(limits["work"]), said("work"))
        )
    return work


# What a drawing past 'drawMaxWork' asks for, by what it draws (review W4 of
# stage 9: a still was told to ask for '--from', '--to' or '--fps', which it
# does not take): a run's video or glTF fewer frames; a picture none - it
# reads the frames it shows and no others; a result's frames fewer of them.
MESH_WORK_ASKS = {
    "run": "ask for a shorter stretch (--from, --to) or fewer frames (--fps)",
    "picture": "a picture reads no fewer, so it is drawn only with that setting raised",
    "result": "ask for fewer frames (--fps, --duration) or one step (--step)",
}


def mesh_work_said(look, frames, points, work, limit, setting, many: Callable[..., str] = str):
    """The sentence a drawing of mesh frames past 'drawMaxWork' says, for a 'look' of 'MESH_WORK_ASKS'.

    The daemon says it too, of the frames' headers, before any is copied
    (`partcad.run_render.mesh_bounds_said'), which a test holds to this one.
    """
    what = {"run": "a drawing of this run", "picture": "a picture of this run", "result": "a drawing of this result"}
    return (
        "%s would read %d frame%s of %d points%s - %s points, more than the %s a drawing reads - %s says how many: %s"
        % (
            what[look],
            frames,
            "" if frames == 1 else "s",
            points,
            "" if frames == 1 else " each",
            many(work),
            many(limit),
            setting,
            MESH_WORK_ASKS[look],
        )
    )


def work_of_mesh(frames, points, look="run"):
    """Raise Over if reading 'frames' frames of a mesh feed of 'points' points each is more than a drawing does.

    A mesh run's frames are its geometry, read here and nowhere before: its
    work is its frames times its points, said before the first is read - and
    what to ask for instead, by what is drawn ('look', of 'MESH_WORK_ASKS').
    """
    work = frames * points
    if work > limits["work"]:
        raise Over(mesh_work_said(look, frames, points, work, limits["work"], said("work"), many=_many))
    return work


def _many(number):
    """A large count as a sentence says it: '410 million', '12 billion'."""
    for size, word in ((10**9, "billion"), (10**6, "million")):
        if number >= size:
            return "%.3g %s" % (number / size, word)
    return "%d" % number


def written(count, what="the drawing"):
    """Raise Over if writing 'count' bytes is more than a drawing may write."""
    if count > limits["bytes"]:
        raise Over(
            "%s would be more than %s, the most a drawing of a result writes - %s says how much"
            % (what, size(limits["bytes"]), said("bytes"))
        )


def overdrawn(layers=None, what="the picture of this result"):
    """The sentence a picture drawing more than its bound of layers over its pixels, on average, is said as.

    Given up as soon as the samples drawn - counted, not estimated - are past
    the bound times the picture's pixels, so what it says is what was drawn:
    more than the bound, as an average over the picture (review R7).
    """
    return Over(
        "%s would draw its triangles over its pixels more than %d times on average, the most a drawing of a result "
        "draws - %s says how many" % (what, limits["overdraw"], said("overdraw"))
    )


def from_memory_error(what="drawing this result"):
    """The sentence a MemoryError is said as: the address space ran out under the memory bound."""
    return Over(
        "%s ran out of memory under the %s it may hold - %s says how much"
        % (what, size(limits["memory"]), said("memory"))
    )
