#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Run geometry transformations (offset, scale, compound, flatten) inside a sandbox.

The core process carries shapes as BREP bytes and does not manipulate live OCP
objects. The OCCT/build123d work that 'offset', 'scale' and 'compound' need
therefore happens in wrapper_transform.py inside a managed Python runtime, not
in-process. This module is the core-side entry point: it takes the operand
shape(s) as BREP envelopes, runs the wrapper, and returns the result as a BREP
envelope. Serialization goes through the pure 'shape_envelope' codec, so this
module never touches OCP.

It is the fallback, for geometry that is already a BREP when it is moved. A
part's own 'offset' and 'scale', and the compound of the several shapes a
partType or SDF script makes, are done by the wrapper that builds the part,
while the shape is still live there ('Shape.finish_request',
'wrapper_common.finished'): each call here is a whole interpreter importing OCP
and parsing the BREP back. What still comes here is a reference to another part
that moves it (an alias, an enrich), whose geometry was never live in a wrapper
of its own; a sketch; and a part whose wrapper could not do it.
"""

import typing

from . import logging as pc_logging
from . import sandbox_versions, shape_envelope, wrapper
from .process_crash import describe_exit_code

if typing.TYPE_CHECKING:
    from .context import Context

# 'offset'/'scale' mirror the build123d relocate()/scale() the core used to run
# in-process, so their runtime needs build123d; 'compound' only needs OCP to
# combine shapes.
_DEPENDENCIES = {
    "offset": (sandbox_versions.BUILD123D, sandbox_versions.OCP),
    "scale": (sandbox_versions.BUILD123D, sandbox_versions.OCP),
    "compound": (sandbox_versions.OCP,),
    "flatten": (sandbox_versions.OCP,),
}


async def _run(ctx: typing.Optional["Context"], request):
    if ctx is None:
        raise ValueError("A context is required to run the '%s' transform" % request.get("operation"))

    operation = request["operation"]
    runtime = ctx.get_python_runtime(version=sandbox_versions.DEFAULT_PYTHON_VERSION)
    # Installed one at a time, not concurrently: the order matters because
    # build123d overwrites the OCP native module cadquery-ocp installs.
    for dep in _DEPENDENCIES[operation]:
        await runtime.ensure_async(dep)

    wrapper_path = wrapper.get("transform.py")
    request_serialized = shape_envelope.serialize(request)
    command = [wrapper_path, operation]
    exitcode, response_serialized, errors = await runtime.run_async(command, request_serialized)
    if exitcode != 0 and not errors:
        errors = "transform '%s' failed: %s" % (operation, describe_exit_code(exitcode))
    if errors:
        pc_logging.error(errors)
        raise Exception(errors)

    result = shape_envelope.deserialize(response_serialized)
    if not result.get("success", False):
        raise Exception(result.get("exception") or ("transform '%s' failed" % operation))
    return result["shape"]


async def offset(ctx: typing.Optional["Context"], shape, offset):
    """Relocate 'shape' by the packed [translation, axis, angle] offset."""
    return await _run(ctx, {"operation": "offset", "shape": shape, "offset": offset})


async def scale(ctx: typing.Optional["Context"], shape, factor):
    """Scale 'shape' by 'factor'."""
    return await _run(ctx, {"operation": "scale", "shape": shape, "scale": factor})


async def compound(ctx: "Context", shapes):
    """Combine 'shapes' into a single compound."""
    return await _run(ctx, {"operation": "compound", "shapes": list(shapes)})


async def flatten(ctx: "Context", tree, name=None, label=None, finish=None):
    """'tree', an assembly or a scene, as one shape: the compound of everything it places.

    Every leaf is placed where the tree puts it, and the colours and materials
    each states go onto its faces in the compound (see 'wrapper_transform.flatten').
    'name' and 'label' are what the shape that comes back is called, and
    'finish' what the part it becomes asks to have done to it on the way out
    ('Shape.finish_request()'), done while the compound is live.
    """
    request = {"operation": "flatten", "shape": tree, "name": name, "label": label}
    if finish is not None:
        request[shape_envelope.KEY_FINISH] = finish
    return await _run(ctx, request)
