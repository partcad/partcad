#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

# This script is executed within the python sandbox environment (python runtime)
# to cut an analysis result to the section the Digital Thread's sliders ask for:
# 'cae_section.cut', run here rather than in the daemon.
#
# Here because a cut is geometry, and geometry is the sandbox's: a volume of half
# a million cells is a second of arithmetic and a few hundred megabytes of
# points, which in the daemon's process is a second every other request of the
# daemon waits on - and a result malformed enough to take a cut down takes this
# process down, not the daemon. The reading the daemon does of the same file -
# whether it can be cut at all, the whole model without its volume, a glTF made a
# '.glb' ('cae_section.inspect', 'strip', 'as_glb') - stays where it is: it is
# done for every answer, cut or not, and reads the document and none of the
# arrays it describes.
#
# The request carries the result itself, as bytes - what the daemon read, which
# is also what its cache of cuts is keyed on ('partcad.cae') - rather than the
# path to it: the cut is of exactly that, wherever this sandbox runs.
#
# The answer is the cut and whether it is solid, or the sentence that says why
# there is none ('error': nothing of the result inside the section, a model this
# does not read) - an answer, and the daemon's to pass on. A failure ('success'
# false) is a cut that went wrong, which the daemon logs.

import os
import sys

sys.path.append(os.path.dirname(__file__))
import cae_section
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that. Nothing it produces is kept on
# disk - the daemon keeps a part's last few cuts in memory ('partcad.cae') -
# but every wrapper PartCAD runs states one.
CACHE_VERSION = 1


def process(request):
    content = request.get("content")
    if not isinstance(content, (bytes, bytearray)):
        raise Exception("No result to cut")
    try:
        cut, solid = cae_section.cut(bytes(content), request.get("section"), request.get("extension") or "glb")
    except cae_section.CutError as e:
        return {"success": True, "exception": None, "content": None, "solid": False, "error": str(e)}
    return {"success": True, "exception": None, "content": cut, "solid": solid, "error": None}


def answer(request):
    """What this wrapper answers 'request' with: the cut, why there is none, or what went wrong."""
    try:
        return process(request)
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": str(e), "content": None, "solid": False, "error": None}


if __name__ == "__main__":
    # argv[1] is required by handle_input() and unused: the cut comes back over
    # the pipe, and the caller passes the operation name there.
    _, request = wrapper_common.handle_input(decode=False)
    wrapper_common.handle_output(answer(request))
