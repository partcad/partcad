#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which requests a newer one of the same client makes stale: the same thing, cut by another section.

The Digital Thread asks for a cut every time a section slider is let go -- the
object shown again (``inspect.object`` with ``section``), or an analysis result
cut (``cae.analyze`` with ``section``) -- and a slider let go three times
quickly is three requests, of which the client wants the last. The daemon serves
one request about a context at a time, so the second and third used to wait
behind the first cut, and then the second was cut too, every one of them drawn in turn.

So a request carrying a section is in a *lane*: its method and everything it
asks except the section (and, for a show, how it is drawn -- the CAM tab's
settings and the 3D view's level of detail, which a slider redraw can change
too). When a client sends a request in a lane it already has a request in, the
older one is stale: queued, it is answered :data:`REQUEST_CANCELLED` at once
and never runs; running, it is cancelled, which kills the sandbox cutting it
(see ``core.cancellation``). Only the client's own requests: another client's
show of the same object is what *that* client is waiting for.

None of this decides that two cuts of one part do not run at once: the daemon
serves one request about a context at a time, and PartCAD takes a part's cuts in turn whoever
asks (``partcad.section_cuts``). This is what makes the newest the one that
runs.
"""

import json
from typing import Optional

# Why a request is answered without its result: a newer one replaced it.
SUPERSEDED = "Request cancelled: a newer request asked for the same thing, cut by another section"

# The methods that cut, and what of their parameters does not tell two
# requests apart -- the section, and what a redraw of the same object changes.
_LANES = {
    "inspect.object": ("section", "cam", "extra_details", "detail"),
    "cae.analyze": ("section",),
}


def lane_of(request) -> Optional[str]:
    """The lane 'request' is in, or None for one no newer request makes stale.

    A request owed an answer, to a method of ``_LANES``, that asks for a cut:
    ``inspect.object`` that says ``section`` at all -- None included, which is
    the client asking for the whole object back -- and ``cae.analyze`` with a
    section.
    """
    if not isinstance(request, dict) or "id" not in request:
        return None
    # A request the dispatcher will refuse supersedes nothing: the one before it
    # would be stopped for an answer that never comes.
    if request.get("jsonrpc") != "2.0":
        return None
    method = request.get("method")
    ignored = _LANES.get(method) if isinstance(method, str) else None
    params = request.get("params")
    if ignored is None or not isinstance(params, dict) or "section" not in params:
        return None
    if method != "inspect.object" and params.get("section") is None:
        return None
    if params.get("verbal"):
        return None
    try:
        rest = json.dumps({key: value for key, value in params.items() if key not in ignored}, sort_keys=True)
    except (TypeError, ValueError):
        return None
    return "%s %s" % (method, rest)
