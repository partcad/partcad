#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a camera, a turn, a cut and a moment are, as a client reads them before it sends them.

`pc design render --viewport-origin 0,0,100 --turn 30 --section z=0:5` and an
agent's `design_render {viewport_origin: [0, 0, 100], turn: 30, section: {"z":
[0, 5]}}` are one request: the daemon is sent three numbers, three degrees and
a mapping of axis to bounds either way. Both clients read the option here - the
command line's click callbacks (`partcad_cli.click.viewport`, `.cut`) and the
MCP server's tools - so that what one takes the other takes, and what one
refuses the other refuses in the same words (review Q1 of stage 8 part A: the
tools typed each as a string "spelled as the option is", which the daemon
refuses, and refused the structured form, which it takes).

Each takes the text the command line is given or the structured form, and
raises ValueError with the sentence a user is shown. The daemon checks the
same things again: the editor extension does not come through here.
"""

import math
from typing import Optional, TypeGuard

# The axes a section names; the twin of 'AXES' in 'partcad.shape_section', which
# a client does not import.
AXES = ("x", "y", "z")

# The two moments of a run every simulation has.
MOMENTS = ("before", "after")


def _number(value) -> TypeGuard[float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _numbers(value):
    """The numbers 'value' holds - 'X,Y,Z' or 'X Y Z' as text, or a list of them - or None for neither."""
    if isinstance(value, str):
        try:
            return [float(component) for component in value.replace(",", " ").split()]
        except ValueError:
            return None
    if isinstance(value, (list, tuple)) and all(_number(component) for component in value):
        return [float(component) for component in value]
    if _number(value):
        return [float(value)]
    return None


def vector(value) -> list:
    """A direction: 'X,Y,Z' or three numbers, finite and not all nought ('--viewport-origin', '--viewport-up')."""
    shown = value if isinstance(value, str) else repr(value)
    parts = _numbers(value)
    if parts is None or isinstance(value, (int, float)):
        raise ValueError("expected three numbers as 'X,Y,Z': %s" % shown)
    if len(parts) != 3:
        raise ValueError("expected three numbers as 'X,Y,Z', got %d: %s" % (len(parts), shown))
    if not all(math.isfinite(part) for part in parts):
        raise ValueError("expected three finite numbers as 'X,Y,Z': %s" % shown)
    if not any(parts):
        raise ValueError("must not be the zero vector, it names a direction: %s" % shown)
    return parts


def turn(value) -> list:
    """Degrees about the object's own X, Y and Z: 'X,Y,Z', three numbers, or one number about Z ('--turn', '--speed')."""
    shown = value if isinstance(value, str) else repr(value)
    parts = _numbers(value)
    if parts is None or len(parts) not in (1, 3) or not all(math.isfinite(part) for part in parts):
        raise ValueError("expected 'X,Y,Z' or one number, got: %s" % shown)
    return [0.0, 0.0, parts[0]] if len(parts) == 1 else parts


def _bounds(axis, pair, shown):
    """'[from, to]' of one axis, checked: two finite numbers, the first below the second."""
    if axis not in AXES:
        raise ValueError("expected AXIS=FROM:TO, the axis one of x, y and z: %s" % shown)
    if not all(math.isfinite(bound) for bound in pair):
        raise ValueError("the bounds of a section are finite numbers: %s" % shown)
    if not pair[0] < pair[1]:
        raise ValueError("a section keeps what is between FROM and TO, so FROM is below TO: %s" % shown)
    return pair


def section(values) -> Optional[dict]:
    """A box to cut to: 'AXIS=FROM:TO' (several by commas, or repeated), or '{axis: [from, to]}'; None for none."""
    if values is None or values == () or values == [] or values == {} or values == "":
        return None
    found = {}
    if isinstance(values, dict):
        for axis, pair in values.items():
            shown = "%s=%r" % (axis, pair)
            name = str(axis).strip().lower()
            if not (isinstance(pair, (list, tuple)) and len(pair) == 2 and all(_number(bound) for bound in pair)):
                raise ValueError("expected AXIS: [FROM, TO], two numbers: %s" % shown)
            if name in found:
                raise ValueError("the axis %s is cut twice: %s" % (name, shown))
            found[name] = _bounds(name, [float(bound) for bound in pair], shown)
        return found or None
    for value in [values] if isinstance(values, str) else values:
        if not isinstance(value, str):
            raise ValueError("expected AXIS=FROM:TO: %r" % (value,))
        for item in value.split(","):
            item = item.strip()
            if not item:
                continue
            axis, equals, bounds = item.partition("=")
            axis = axis.strip().lower()
            if not equals or axis not in AXES:
                raise ValueError("expected AXIS=FROM:TO, the axis one of x, y and z: %s" % item)
            low, colon, high = bounds.partition(":")
            if not colon:
                raise ValueError("expected AXIS=FROM:TO, two numbers with a ':' between them: %s" % item)
            try:
                pair = [float(low), float(high)]
            except ValueError:
                raise ValueError("expected AXIS=FROM:TO, two numbers with a ':' between them: %s" % item) from None
            if axis in found:
                raise ValueError("the axis %s is cut twice: %s" % (axis, item))
            found[axis] = _bounds(axis, pair, item)
    return found or None


def moment(value):
    """A moment of a run: 'before', 'after', or a time of nought seconds or more, as a number ('--at')."""
    if _number(value):
        seconds = float(value)
    else:
        text = str(value).strip().lower()
        if text in MOMENTS:
            return text
        try:
            seconds = float(text)
        except ValueError:
            raise ValueError("is 'before', 'after' or a time in seconds, not %r" % (value,)) from None
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("is a time of nought seconds or more, not %r" % (value,))
    return seconds
