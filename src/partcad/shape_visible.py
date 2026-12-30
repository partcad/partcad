#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What of a print can be seen: its tree cut by a section, with the faces nothing can see taken out.

A part made by a printer is what the printer deposits along its route
('//builtin/cam''s 'cam_fff.deposit'): a compound of planar prisms, a layer's
wall ring, its skin, every line of its infill, never fused. That is what a
section through it has to show - the infill the cut exposes, and how full it is
- and drawn as it is, it is also tens of thousands of faces that nothing can
see: every layer lying on the next, the inside of every wall, the infill a skin
closes in. Sending, tessellating and drawing those is what makes such a part
slow to look at, for nothing.

So before such a tree is tessellated for the Digital Thread, it is cut and
stripped in one sandbox, by 'wrappers/wrapper_visible.py' (whose description
says exactly what "can be seen" is taken to mean, and where that is
approximate): a node whose geometry is a print's deposit is cut prism by prism
and keeps only the faces that face space with a way in from outside; every other
node is cut as 'shape_section' cuts it. It is run as every cut is
('section_cuts'): one at a time for an object, the answer remembered in memory,
and stopped when the request that asked for it is. A cut is never kept on disk,
and neither is the glTF of what it leaves, which is kept with it in memory
('shape_gltf.convert_async'); a whole print - no section - is, both its answer
and its glTF, because it is the same every time the part is drawn. So a print
shown again, or a section moved back to where it was, is a read.

Only for drawing. What is left is a compound of faces rather than of solids, and
nothing that measures, checks, analyses or exports the part ever sees it: it is
asked for by 'Shape.show_async' and by nothing else.
"""

import typing

from . import cache_artifacts
from . import logging as pc_logging
from . import sandbox_versions, section_cuts, shape_envelope, shape_section

if typing.TYPE_CHECKING:
    from .context import Context

# What it takes in the sandbox: OCP for the geometry, numpy and scipy for the
# grid the empty space is followed on - all three in every sandbox's own
# environment (see 'runtime_python.base_requirements'; build123d requires scipy).
_DEPENDENCIES = (sandbox_versions.BUILD123D, sandbox_versions.OCP)


def _check(cut):
    if not isinstance(cut.cut, dict):
        raise Exception("Working out what can be seen produced no shape tree")


async def cut_async(ctx: typing.Optional["Context"], tree, section=None, cacheable: bool = True, owner=None):
    """What 'visible_async' answers, as the 'section_cuts.Cut' every caller of it is handed; None for no tree.

    The cut is shared: 'visible_async' is what hands a caller a tree of its own.
    """
    section = shape_section.normalize(section)
    if tree is None:
        return None
    if ctx is None:
        raise ValueError("A context is required to look at a shape tree")
    if not shape_envelope.is_node(tree):
        raise ValueError("Not a shape tree: %r" % (list(tree) if isinstance(tree, dict) else type(tree),))

    request = {"section": section, "tree": tree}
    key = cache_artifacts.request_key(request) if cacheable else None
    # A whole print - no section - is not a cut: what can be seen of it is the
    # same answer every time the part is drawn, and slow to work out again, so
    # it is kept on disk, as everything PartCAD makes is. A cut is not.
    cache = getattr(ctx, "cache_artifacts", None) if section is None else None
    artifact = None
    if cache is not None and key is not None:
        artifact = cache_artifacts.wrapper_hash(
            "%s#visible" % (tree.get("name") or "tree"), "visible.py", key, _DEPENDENCIES
        )
        kept = await cache_artifacts.restore_response_async(cache, artifact)
        if kept is not None:
            cut = section_cuts.Cut(shape_envelope.deserialize(kept))
            if cut.answer.get("success") and isinstance(cut.cut, dict):
                return cut
    cut = await section_cuts.run_async(
        ctx,
        shape_section.owner_of(tree, owner),
        "visible.py",
        request,
        key=key,
        dependencies=_DEPENDENCIES,
        failed="Failed to work out what of the shape tree can be seen",
        check=_check,
    )
    if artifact is not None:
        await cache_artifacts.store_response_async(cache, artifact, shape_envelope.serialize(cut.answer))
    if cut.answer.get("dropped"):
        pc_logging.debug(
            "%s: %d face(s) of a print drawn, %d that nothing can see left out (%s)"
            % (
                tree.get("name") or "a shape tree",
                cut.answer.get("kept") or 0,
                cut.answer.get("dropped") or 0,
                shape_section.describe(section),
            )
        )
    return cut


async def visible_async(ctx: "Context", tree, section=None, cacheable: bool = True, owner=None):
    """'tree' - the BREP form - cut by 'section' (None: not cut), with every print in it stripped of what cannot be seen.

    A node with nothing left inside the box loses its geometry, as
    'shape_section.section_async(keep_empty=False)' leaves it, for a reader that
    draws the tree. A node that could not be looked at is cut as any shape is,
    and said so in the log; one that would not cut either is left whole.

    'cacheable' False - a subject with `cache: false` - does it every time; any
    other answer is remembered in memory for 'owner' ('section_cuts').

    Raises if the sandbox could not be run or answered a failure, and
    ``partcad_utils.interruption.Interrupted`` if the request it was made for
    was cancelled meanwhile.
    """
    cut = await cut_async(ctx, tree, section, cacheable=cacheable, owner=owner)
    if cut is None:
        return tree
    for reason in cut.errors:
        pc_logging.warning(
            "Drawn as cut, with nothing left out (%s): %s"
            % (shape_section.describe(shape_section.normalize(section)), reason)
        )
    return section_cuts.fresh(cut.cut)
