#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What an analysis's result is drawn from, made where it is drawn and not in the daemon (review K1).

The daemon reads nothing of a result but what this answers. Run in the
sandbox a result's picture is drawn in, as a process of its own that ends when
it is done, under the bounds 'draw_bound' enforces in it - what it may hold,
how many triangles it may make, how many bytes it may write - it reads the
record's 'result.glb' and, as 'prepare' asks:

  - 'model': colours one field of one step over the range asked
    ('cae_result.coloured') and writes the model to 'path' - what a picture
    and a 'glb' are drawn from;
  - 'default': the model coloured as the result says by default, or up to the
    allowable ('cae_result.default_model') - what 'pc cae <analysis>' hands
    back and the Analysis tabs read;
  - 'plan': what a video of it shows ('cae_result.video_plan'), written to
    'path' as JSON - the renderer colours it frame by frame itself;
  - 'vtu': the result as a VTK grid ('cae_result.write_vtu'), written to 'path';
  - 'check': nothing but whether it can be read;
  - 'client': not a result but a model ('model', a glTF or an STL) as a client
    that draws it is sent it - cut to 'section', or whole without the volume a
    result keeps for cutting, a glTF made a '.glb' that holds all it draws
    ('cae_section.cut', 'strip', 'as_glb') - written to 'path' (review N1: the
    daemon reads neither a result nor a model made from it).

'model' takes a 'section' too, and writes the model cut to it: a section of a
result's model is cut where the model is made.

It answers with what the legend is composed from - the scale (the quantity,
its unit, its ends, the limits and the ones not read), what a legend says of
it beside its colour bar ('bar', 'scale_said') - with what else of it there
is to draw ('choices': its fields and the steps of each), and what of the
result was left out, each a short sentence and few of them, or with why it cannot:
'unread', the sentence why the result cannot be read (the model beside it, if
there is one, is drawn instead), or 'error', why it cannot be drawn as asked -
past a bound among them, said as one sentence naming the setting.
"""

import json
import math
import os
import sys
from typing import Any

sys.path.append(os.path.dirname(__file__))
import cae_result
import cae_section
import draw_bound
import scale_said
import wrapper_common

CACHE_VERSION = 2

OPERATIONS = ("model", "default", "plan", "vtu", "check", "client")

# The most characters a sentence of the answer is: what the daemon is handed is a few lines.
MAX_SAID = 400


def process(path, request):
    """Do what 'prepare' asks; answer '{"success": True, "prepared": {...}}' - a failure to draw is in what it says."""
    draw_bound.configure(request.get("draw_limits"), address_limit=True)
    try:
        prepared = _process(path, request)
    except draw_bound.Over as e:
        prepared = {"error": _short(e)}
    except MemoryError:
        prepared = {"error": _short(draw_bound.from_memory_error())}
    except Exception as e:
        wrapper_common.handle_exception(e)
        prepared = {"error": _short("the result cannot be drawn: %s" % wrapper_common.exception_to_str(e))}
    # 'wrapper_export' hands on what it knows by name, and this by one. What it
    # wrote is 'path' and nothing beside it ('files'), so that nothing of a
    # staging directory is taken for an output of its own.
    prepared = prepared or {"error": "the result's drawing said nothing"}
    if draw_bound.unbounded:
        # Said once by the daemon, not in every answer's problems (review N12).
        prepared["unbounded"] = draw_bound.unbounded
    return {"success": True, "files": [], "prepared": prepared}


def _short(sentence):
    text = " ".join(str(sentence).split())
    return text if len(text) <= MAX_SAID else text[: MAX_SAID - 3] + "..."


def _process(path, request):
    operation = request.get("prepare")
    if operation not in OPERATIONS:
        return {"error": "'prepare' is one of %s, not %r" % (", ".join(OPERATIONS), operation)}
    if operation == "client":
        return _client(path, request)
    source = request.get("result")
    if not source or not os.path.isfile(source):
        return {"unread": "the result is not there to read"}
    most = request.get("max_bytes")
    most = most if isinstance(most, int) and not isinstance(most, bool) and most > 0 else None
    size = os.path.getsize(source)
    if most is not None and size > most:
        return {
            "unread": "it is %d MB, more than the %d MB a result may be - the 'resultMaxSize' setting "
            "(PC_RESULT_MAX_SIZE) says how much" % (-(-size // (1 << 20)), most >> 20),
        }
    try:
        # Read from the file as its arrays are asked for: one step of a result
        # of many is read without the others (review N2).
        # A model is coloured from it: what its header says is held to what a
        # drawing makes before any array is read (review N13).
        loaded = cae_result.load_file(source, max_bytes=most, drawn=operation in ("model", "default"))
    except cae_result.ResultError as e:
        return {"unread": _short(e)}
    except cae_section.CutError as e:
        return {"unread": _short(e)}
    answer: dict[str, Any] = {"problems": [_short(p) for p in loaded.problems.said()]}
    try:
        if operation == "check":
            _write(path, b"{}")
            # Its limits, held or not as read: what PartCAD holds the run's
            # findings to (review D14, 'cae.unreported_limits').
            answer["limits"] = _scale({"limits": [dict(limit) for limit in loaded.limits]}).get("limits")
            return answer
        if operation == "vtu":
            with open(path, "wb") as f:
                answer["written"] = cae_result.write_vtu(loaded, f)
            return answer
        field, step, span, deformation = (
            request.get("field"),
            request.get("step"),
            request.get("range"),
            request.get("deformation"),
        )
        if operation == "plan":
            plan = cae_result.video_plan(loaded, field, step, span, deformation)
            answer["scale"] = _scale(plan["scale"])
            # The whole plan, its range over every step among it, for the
            # renderer to draw by rather than work out again (review N4).
            span = plan["span"]
            _write(
                path,
                json.dumps(
                    {
                        "field": plan["field"],
                        "step": plan["step"],
                        "motion": plan["motion"],
                        "span": list(span) if isinstance(span, tuple) else span,
                        "scale": plan["scale"],
                    }
                ).encode(),
            )
            return answer
        if operation == "default":
            model, scale = cae_result.default_model(loaded, allowable=bool(request.get("allowable")))
        else:
            model, scale = cae_result.coloured(loaded, field, step, span, deformation)
        answer["scale"] = _scale(scale)
        # What a legend says of those colours, as a picture's says it
        # ('scale_said'), and what else of the result there is to draw: what a
        # client that draws the model shows beside it.
        answer["bar"] = _scale(scale_said.said(scale))
        answer["choices"] = _choices(cae_result.choices(loaded))
        section = request.get("section")
        if operation == "model" and section is not None:
            # Cut here, where the model is, and never in the daemon (review N1).
            del loaded
            try:
                model, _solid = cae_section.cut(model, section, "glb", told=_cut_told(request))
            except cae_section.CutError as e:
                answer["section_error"] = _short(e)
                return answer
        _write(path, model)
        return answer
    except cae_result.ResultError as e:
        answer["error"] = _short(e)
        return answer


def _client(path, request):
    """A model as a client that draws it is sent it: cut to the 'section' asked, or whole, written to 'path'.

    Answers 'sectionable' (whether it can be cut at all), 'solid' (whether a cut
    of it shows the inside of the part - of the cut made, where one was asked)
    and 'section_error', the sentence that says why the model written is whole.
    """
    source = request.get("model")
    if not source or not os.path.isfile(source):
        return {"error": "the model is not there to read"}
    extension = str(request.get("extension") or "glb").lower()
    size = os.path.getsize(source)
    draw_bound.memory(size, "reading this model")
    with open(source, "rb") as f:
        data = f.read()
    sectionable, solid, reason = cae_section.inspect(data, extension)
    answer = {"sectionable": sectionable, "solid": solid, "section_error": _short(reason) if reason else None}
    section = request.get("section")
    if sectionable and section is not None:
        try:
            cut, cut_solid = cae_section.cut(data, section, extension, told=_cut_told(request))
        except cae_section.CutError as e:
            answer["section_error"] = _short(e)
        except (draw_bound.Over, MemoryError):
            raise
        except Exception as e:  # pylint: disable=broad-except
            # A cut that broke on a model it could read: the whole of it is
            # sent, with what went wrong.
            lines = [line.strip() for line in str(e).splitlines() if line.strip()]
            answer["section_error"] = _short("The result could not be cut: %s" % (lines[-1] if lines else e))
        else:
            answer["solid"] = bool(cut_solid)
            answer["section"] = True
            _write(path, cut)
            return answer
    whole = cae_section.strip(data) if solid else data
    if extension in ("glb", "gltf"):
        # Drawn by a viewer that may not fetch a 'data:' URI: sent as a '.glb'
        # holding all it draws - whether or not it can be cut.
        try:
            whole = cae_section.as_glb(whole, "glb" if solid else extension)
        except Exception:  # pylint: disable=broad-except
            # A document 'inspect' could not read either: sent as it is, and
            # the viewer says what it could not read.
            pass
    _write(path, whole)
    return answer


def _cut_told(request):
    """What a cut says of itself before it starts, written where the daemon looks while it waits - or None.

    '{"cutting": {"points", "triangles", "cells", ...}}' ('cae_section.cut_counts'),
    written whole and put in place at 'progress' (review R3 of the N re-check):
    the daemon says a long cut's line and opens its window from it, as it does
    for a video ('record_render._drawn_watched'). Nothing is written where the
    request names no such file, or where it cannot be: the cut is made all the same.
    """
    path = request.get("progress")
    if not isinstance(path, str) or not path:
        return None

    def told(counts):
        temporary = path + ".partial"
        try:
            with open(temporary, "w", encoding="utf-8") as f:
                json.dump({"cutting": {key: int(value) for key, value in counts.items()}}, f)
            os.replace(temporary, path)
        except (OSError, TypeError, ValueError):
            pass

    return told


def _write(path, data):
    draw_bound.written(len(data), "the model of this result")
    with open(path, "wb") as f:
        f.write(data)


def _choices(choices):
    """The choices ('cae_result.choices') as the daemon is handed them: so many fields and steps, each said shortly."""
    fields = []
    for found in list(choices.get("fields") or ())[: cae_result.MAX_FIELDS]:
        steps = [
            {"number": int(step["number"]), "said": None if step.get("said") is None else _short(step["said"])}
            for step in list(found.get("steps") or ())[: cae_result.MAX_CHOSEN_STEPS]
        ]
        fields.append(
            {
                "field": _short(found["field"]),
                "quantity": _short(found.get("quantity") or ""),
                "unit": _short(found.get("unit") or ""),
                "kind": _short(found.get("kind") or ""),
                "steps": steps,
                "more": int(found.get("more") or 0),
            }
        )
    return {"fields": fields, "deformable": bool(choices.get("deformable"))}


# scale -> 'limits' -> a limit -> its 'at': the deepest a scale says anything.
SCALE_DEPTH = 4


def _scale(scale):
    """The scale as the daemon is handed it: numbers that are numbers, and sentences that are short.

    As deep as a scale goes and no deeper: the scale, its 'limits', a limit,
    and where that limit's peak is ('at', three numbers) - which is what the
    Digital Thread pins a peak at, and was cut off one level short of it.
    """

    def plain(value, depth=0) -> Any:
        if isinstance(value, bool) or value is None:
            return value
        if isinstance(value, (int, float)):
            return value if math.isfinite(value) else None
        if isinstance(value, str):
            return _short(value)
        if isinstance(value, (list, tuple)) and depth < SCALE_DEPTH:
            return [plain(v, depth + 1) for v in list(value)[: cae_result.MAX_LIMITS + 1]]
        if isinstance(value, dict) and depth < SCALE_DEPTH:
            return {str(k): plain(v, depth + 1) for k, v in list(value.items())[:32]}
        return None

    return plain(scale)
