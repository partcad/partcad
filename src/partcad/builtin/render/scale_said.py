#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a legend says of the colours of a result: the labels at the ends of its bar, the limit marked on it, and the
rows above it (docs/design/export-and-render.md, 5.1).

One wording for every place it is said: the picture and the video of a result
('render_result.py'), and the answer the drawing process gives of the model
it made ('result_prepare.py'), which the Analysis tabs draw their legend
beside the model from - so that a tab and a picture of the same result, field,
range and step cannot say two things. Plain Python and the result's own
figures ('cae_result.figures'): nothing here draws.
"""

import math
import os
import sys

sys.path.append(os.path.dirname(__file__))
import cae_result

# What a legend says of a scale that names no quantity or unit, and of colours the result says nothing of.
UNNAMED_SCALE = "Colour scale: low to high, over the range the result was coloured on; it names no quantity or unit"
NO_SCALE = "Colours: the solver's own; the result does not say what they stand for"


def _named(scale, request):
    """'(quantity, unit)' of a scale: what the model says, else what the request does; Nones where neither."""
    stated = request.get("scale") or {}
    quantity = (scale or {}).get("quantity") or stated.get("quantity")
    unit = (scale or {}).get("unit") or stated.get("unit")
    return (quantity, unit) if isinstance(quantity, str) and isinstance(unit, str) else (None, None)


def amount(value, unit):
    """'120 MPa': a number to three figures, with no exponent a person would not write ('cae_result.figures'), and its
    unit unless it is a ratio ('1')."""
    text = cae_result.figures(value)
    return text if unit in ("1", "") else "%s %s" % (text, unit)


def legend_scale(scale, request):
    """The labels at the colour bar's two ends, or None: only for a scale whose quantity and unit are said."""
    quantity, unit = _named(scale, request)
    if not scale or not quantity or unit is None:
        return None
    low, high = scale.get("low"), scale.get("high")
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (low, high)):
        return None
    return (amount(low, unit), amount(high, unit))


def limit_mark(scale, request):
    """'(mark, row)': where on the bar the limit of the field drawn is (nought to one), and the note saying so.

    The mark is None where the limit is off the bar - past either end - or in
    another unit, and the note then says that instead; both are None for a
    scale with no limit, or with no numbers to place one among.
    """
    limit = (scale or {}).get("limit")
    if not isinstance(limit, dict) or legend_scale(scale, request) is None:
        return None, None
    threshold = limit.get("threshold")
    if not isinstance(threshold, (int, float)) or not math.isfinite(threshold):
        return None, None
    _quantity, unit = _named(scale, request)
    name = str(limit.get("name") or "limit")
    said = limit.get("unit")
    if said and said != unit:
        return None, {"text": "Its %s is in %s, not in the bar's %s: not marked" % (name, said, unit), "role": "note"}
    low, high = float(scale["low"]), float(scale["high"])
    value = amount(float(threshold), unit)
    if high > low and low <= threshold <= high:
        return (threshold - low) / (high - low), {
            "text": "Marked on the bar: its %s, %s" % (name, value),
            "role": "note",
        }
    where = "above" if threshold > high else "below"
    return None, {"text": "Its %s, %s, is %s the bar" % (name, value, where), "role": "note"}


def scale_rows(scale, request, chosen_factor=False):
    """The rows the legend says of the scale above its bar: what is coloured, the step or mode, the deformation.

    'Colour: von Mises stress (MPa), from nought to its yield strength';
    'Mode 3, 412 Hz'; 'Deformed x50: displacements drawn 50 times their size'.
    'chosen_factor' says the factor was chosen to show a mode's shape, which
    the row says too.
    """
    rows = []
    if not scale:
        return rows
    quantity, unit = _named(scale, request)
    if quantity:
        how = scale.get("range")
        limit = scale.get("limit") if isinstance(scale.get("limit"), dict) else {}
        tail = ""
        if how == "allowable":
            tail = ", from nought to its %s" % (limit.get("name") or "limit")
        elif how == "given":
            tail = ", over the range asked"
        # As the result writes it: 'von Mises' keeps its small letter.
        shown = quantity
        rows.append(
            {
                "text": "Colour: %s%s%s" % (shown, "" if unit in ("1", "", None) else " (%s)" % unit, tail),
                "role": "line",
            }
        )
    step = scale.get("step")
    if isinstance(step, str) and step:
        rows.append({"text": step, "role": "line"})
    factor = scale.get("deformation")
    if isinstance(factor, (int, float)) and math.isfinite(factor):
        if chosen_factor:
            text = "Deformed x%s, chosen to show the mode's shape: its amplitude is arbitrary" % cae_result.figures(
                factor
            )
        else:
            text = "Deformed x%s: displacements drawn %s their size" % (
                cae_result.figures(factor),
                "at" if factor == 1 else "%s times" % cae_result.figures(factor),
            )
        rows.append({"text": text, "role": "line"})
    return rows


def said(scale, request=None):
    """What a legend says of 'scale' beside its bar: '{"ends", "mark", "rows"}', as a picture's legend says it.

    'ends' the labels at the bar's two ends, or None where the scale names no
    quantity or unit; 'mark' where on the bar its limit is, nought to one, or
    None; 'rows' what is said above the bar - what is coloured, the step, the
    deformation and the note on the limit, or that the scale names nothing.
    """
    request = request or {}
    ends = legend_scale(scale, request)
    mark, mark_row = limit_mark(scale, request)
    if ends is None:
        rows = [{"text": UNNAMED_SCALE, "role": "note"}]
    else:
        rows = scale_rows(scale, request) + ([mark_row] if mark_row else [])
    return {"ends": list(ends) if ends else None, "mark": mark, "rows": rows}
