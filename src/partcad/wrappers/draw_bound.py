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
    address space a little above it, so that whatever is not checked fails as
    a MemoryError rather than taking the machine;
  - how many triangles a drawing may make ('drawMaxTriangles',
    PC_DRAW_MAX_TRIANGLES): a field crafted to cross every stop of the scale
    on every edge cuts a triangle into eighteen;
  - how many bytes it may write ('drawMaxSize', PC_DRAW_MAX_SIZE): the model,
    the VTU;
  - how many layers of triangles a picture may draw over each of its pixels
    ('drawMaxOverdraw', PC_DRAW_MAX_OVERDRAW), asked of the triangles' boxes
    before any is drawn: a surface is two or three deep wherever it is looked
    at, and four points under a million triangles that each cover half the
    picture kept a renderer at it for ten minutes.

Going over any of them is one sentence naming the bound and the setting
('Over'), said as soon as it is known - never a silence while the process
swaps, never a bare MemoryError. Standard library only: it runs in the drawing
sandbox, beside 'cae_result' and 'cae_support'.
"""

import os
import sys

try:
    import resource
except ImportError:  # Windows
    resource = None

# Each bound: its setting, its variable and its default. What a million-point,
# ten-step result takes to draw one picture of fits under the first; a solver
# of a part writes nothing near any of them.
SETTINGS = {
    "memory": ("drawMaxMemory", "PC_DRAW_MAX_MEMORY", 4 << 30),
    "triangles": ("drawMaxTriangles", "PC_DRAW_MAX_TRIANGLES", 20_000_000),
    "bytes": ("drawMaxSize", "PC_DRAW_MAX_SIZE", 1 << 30),
    "overdraw": ("drawMaxOverdraw", "PC_DRAW_MAX_OVERDRAW", 64),
}
DEFAULTS = {name: default for name, (_setting, _variable, default) in SETTINGS.items()}

# What the address-space limit leaves above the memory bound: the interpreter's
# own mappings, which are address space and not memory held.
ADDRESS_HEADROOM = 1 << 30

# How often a long loop asks how much is held: every this many items.
EVERY = 1 << 16

limits = dict(DEFAULTS)


class Over(ValueError):
    """A drawing that would go past one of its bounds: the sentence says which, and the setting that sets it."""


def configure(said=None, address_limit=False):
    """Take the bounds 'said' in a request ('{"memory", "triangles", "bytes"}', whole numbers above nought).

    What is not said, or is no such number, keeps its default. With
    'address_limit', also limit the process's address space a little above
    the memory bound, where the platform can - for the process that reads a
    result and nothing else ('result_prepare.py').
    """
    limits.clear()
    limits.update(DEFAULTS)
    for name, value in (said or {}).items() if isinstance(said, dict) else ():
        if name in limits and isinstance(value, int) and not isinstance(value, bool) and value > 0:
            limits[name] = value
    if address_limit and resource is not None and hasattr(resource, "RLIMIT_AS"):
        wanted = limits["memory"] + ADDRESS_HEADROOM
        try:
            _soft, hard = resource.getrlimit(resource.RLIMIT_AS)
            if hard == resource.RLIM_INFINITY or wanted <= hard:
                resource.setrlimit(resource.RLIMIT_AS, (wanted, hard))
        except (ValueError, OSError):
            pass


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


def held():
    """The bytes this process holds now: its resident size where the kernel says it, else its peak, else 0."""
    try:
        with open("/proc/self/statm", "rb") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError, AttributeError):
        pass
    if resource is not None:
        try:
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        except (ValueError, OSError):
            return 0
        # Kilobytes on Linux, bytes on macOS.
        return peak if sys.platform == "darwin" else peak * 1024
    return 0


def memory(extra=0, what="drawing this result"):
    """Raise Over if holding 'extra' bytes more than now would go past the memory bound."""
    now = held()
    if now + extra > limits["memory"]:
        raise Over(
            "%s would hold more than %s, the most a drawing of a result may - %s says how much"
            % (what, size(limits["memory"]), said("memory"))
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


def written(count, what="the drawing"):
    """Raise Over if writing 'count' bytes is more than a drawing may write."""
    if count > limits["bytes"]:
        raise Over(
            "%s would be more than %s, the most a drawing of a result writes - %s says how much"
            % (what, size(limits["bytes"]), said("bytes"))
        )


def overdrawn(layers, what="the picture of this result"):
    """The sentence a picture drawing more than its bound of layers over each pixel is said as."""
    return Over(
        "%s would draw %d layers of its triangles over each of its pixels, more than the %d a drawing of a result "
        "draws - %s says how many" % (what, layers, limits["overdraw"], said("overdraw"))
    )


def from_memory_error(what="drawing this result"):
    """The sentence a MemoryError is said as: the address space ran out under the memory bound."""
    return Over(
        "%s ran out of memory under the %s it may hold - %s says how much"
        % (what, size(limits["memory"]), said("memory"))
    )
