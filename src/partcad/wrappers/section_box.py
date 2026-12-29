#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The box a section keeps, and how a cut wrapper answers: one copy, for every cut PartCAD makes.

Two kinds of thing are cut by the Digital Thread's section sliders: an object's
geometry, a BREP node at a time ('wrapper_section.py', and 'wrapper_visible.py'
for a print), and an analysis result, a mesh ('cae_section', run by the drawing
process, '//builtin/render/result_prepare.py'). They are cut by different arithmetic - a boolean against a box,
triangles and cells clipped by planes - but by the same box, and they have to
agree on what the box is and on what it does to something before any of that
arithmetic is done. Two copies of that rule are two answers to "is this part in
the section", which is what this module is so that there is one of:

  * 'limits' reads a section - '{"x": [lo, hi], "z": [lo, hi]}', millimetres in
    the frame the object is shown in, Z up, what 'partcad.shape_section.normalize'
    lets through - as the slab each axis keeps;
  * 'classify' says what the box does to whatever occupies a given extent:
    leaves it whole ('inside'), takes all of it ('outside'), or passes through it
    ('cut'). Only a 'cut' goes on to any arithmetic at all;
  * 'cutter' is the box a boolean intersects such a thing with, reaching a little
    past it on every side the section leaves uncut ('_MARGIN_SHARE');
  * 'planes' is the same box as the half-spaces it is the intersection of, for a
    cut made by clipping.

And one protocol: a cut wrapper is handed '{"section": ..., <what to cut>}' and
answers '{"success", "exception", "cut", "errors"}' - 'cut' being what is left,
'errors' one sentence per thing that could not be cut (left whole) or, with
'cut' None, why nothing was. 'serve' runs a wrapper that way, so that the
daemon reads every cut's answer with one reader ('partcad.section_cuts').

Plain Python and nothing else: the daemon imports it too, through 'cae_section',
to read the results it is sent.
"""

# The axes a section names, in the order of a point's coordinates.
AXES = ("x", "y", "z")

# How far past a thing's own extent the box it is cut with reaches on the sides
# the section does not cut, as a fraction of its size and never less than a
# millimetre. A box face lying exactly on a face of the shape is a coincident
# face for a boolean, which is the case booleans are least sure of; a box a
# little bigger than the shape cuts nothing on that side, which is what an axis
# left uncut means.
_MARGIN_SHARE = 0.01
_MARGIN_MIN = 1.0

INSIDE = "inside"
OUTSIDE = "outside"
CUT = "cut"


def limits(section):
    """The slab each axis keeps, as a list of three (lo, hi) pairs or None.

    Read rather than validated: the core has refused a section that is not one
    before it got here (see 'partcad.shape_section.normalize'), so all this does
    is put it in the order a point's coordinates are in.
    """
    if not isinstance(section, dict):
        return [None, None, None]
    slabs = []
    for axis in AXES:
        value = section.get(axis)
        slabs.append(None if value is None else (float(value[0]), float(value[1])))
    return slabs


def cuts_anything(slabs) -> bool:
    """Whether a section keeps less than everything on at least one axis."""
    return any(slab is not None for slab in slabs)


def classify(low, high, slabs):
    """What the section does to something occupying [low, high]: INSIDE, OUTSIDE or CUT.

    Touching a plane from outside is OUTSIDE only once it is past it: a thing
    whose extent ends exactly on a plane still has its face there, which is
    what is left of it.
    """
    inside = True
    for axis, slab in enumerate(slabs):
        if slab is None:
            continue
        lo, hi = slab
        if high[axis] < lo or low[axis] > hi:
            return OUTSIDE
        if low[axis] < lo or high[axis] > hi:
            inside = False
    return INSIDE if inside else CUT


def cutter(low, high, slabs):
    """The box something occupying [low, high] is intersected with, as its two corners.

    The section's planes where it names an axis, and a little past the extent on
    every other side - see '_MARGIN_SHARE'.
    """
    size = max(high[axis] - low[axis] for axis in range(3))
    margin = max(_MARGIN_MIN, _MARGIN_SHARE * size)
    corner_low, corner_high = [], []
    for axis, slab in enumerate(slabs):
        start, end = low[axis] - margin, high[axis] + margin
        if slab is not None:
            start, end = max(start, slab[0]), min(end, slab[1])
        corner_low.append(start)
        corner_high.append(end)
    return corner_low, corner_high


def planes(section, scale=1.0):
    """The half-spaces a section keeps, each as (axis, bound, +1 to keep above it or -1 below).

    'scale' takes the section's millimetres to the units of what is cut: a
    result is in metres ('cae_section').
    """
    found = []
    for axis, slab in enumerate(limits(section)):
        if slab is None:
            continue
        found.append((axis, slab[0] * scale, 1.0))
        found.append((axis, slab[1] * scale, -1.0))
    return found


def answer(cut, request):
    """What a cut wrapper answers 'request' with: 'cut(request)' - a dict with 'cut' and 'errors' - or the failure.

    A failure is a cut that went wrong - 'success' False, with what happened,
    which the daemon raises and logs. A thing that could not be cut is not one:
    'cut' says so in 'errors', and the daemon passes that on to whoever asked.
    """
    try:
        made = dict(cut(request))
    except Exception as e:
        import wrapper_common

        wrapper_common.handle_exception(e)
        return {"success": False, "exception": str(e), "cut": None, "errors": []}
    made.setdefault("cut", None)
    made["errors"] = [str(error) for error in made.get("errors") or []]
    made.update({"success": True, "exception": None})
    return made


def serve(cut):
    """Run a cut wrapper: read its request, answer with 'answer(cut, request)'.

    The request arrives undecoded: what is cut is the answer, and decoding a
    tree would rebuild it as one compound with the names and the placements
    gone. argv[1] is required by 'handle_input()' and unused: the answer comes
    back over the pipe, and the caller passes the operation name there.
    """
    import wrapper_common

    _, request = wrapper_common.handle_input(decode=False)
    wrapper_common.handle_output(answer(cut, request))
