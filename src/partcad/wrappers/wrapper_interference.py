#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

# This script is executed within a python runtime environment to find the pairs
# of parts in an assembly whose solids share space. The core has no CAD library,
# so the only place this can be answered is a runtime that has one.
#
# Bounding boxes are not enough to answer it. Two boxes overlapping says very
# little - a bracket around a shaft, an L around a corner, anything rotated -
# so boxes are used here only to pick the pairs worth asking about, and the
# answer itself comes from a boolean common and the volume of what it produces.

import os
import sys

# Pinned before the CAD imports below, which load OCP and with it VTK's
# bundled copy of expat: see the note in ocp_serialize.
import pyexpat  # noqa: F401

from OCP.BRepAlgoAPI import BRepAlgoAPI_Common

sys.path.append(os.path.dirname(__file__))
import assembly_tree
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again.
CACHE_VERSION = 4


def process(path, request):
    try:
        # Read undecoded (see the bottom of this file): an assembly decodes
        # into one compound, which is the one thing this cannot use. The names
        # have to survive - a report that two parts overlap has to say which
        # two - so the tree is decoded here, leaf by leaf.
        obj = request.get("tree")
        if obj is None:
            raise Exception("No assembly provided to check")

        # The floor under the arithmetic. Two surfaces that merely touch bound
        # no volume, and a boolean over tessellated faces answers with a sliver
        # instead of zero; this is above that noise and far below any overlap
        # worth the name.
        min_volume = float(request.get("min_volume", 0.05))
        min_fraction = float(request.get("min_fraction", 0.0))

        # The pairs whose joint says they share space - a pin snapped into its
        # hole, a screw cutting its own thread, whatever a connection names in
        # 'interferes'. The caller discards whatever is measured for them, so
        # measuring it is only cost, and it is the dominant cost: a pin seated
        # in its hole is the very case in which two tessellated surfaces lie a
        # hair apart along their whole length, which is where a boolean is at
        # its slowest. Skipping them changes no verdict.
        expected = [tuple(pair) for pair in (request.get("expected") or []) if len(pair) == 2]

        # Declared sub-assemblies whose own verdict the caller has already
        # taken: what happens inside one is that sub-assembly's business and
        # is not looked at again here. Only pairs that cross its boundary are.
        opaque = set(request.get("opaque") or [])

        # Whether to hand back what each reported pair shares, as solids: what
        # the interference test makes the parts of the assembly it leaves behind
        # to look at (see 'qual/topology/interference.py'). Off unless asked for, since
        # it is geometry a verdict alone does not need.
        keep_common = bool(request.get("keep_common"))

        root = assembly_tree.decode(obj)

        checked = 0
        unchecked = []
        for part in assembly_tree.parts(root):
            box = assembly_tree.box(part.shape)
            if box is None or not assembly_tree.is_solid_enough_to_intersect(part.shape):
                # An empty shape, or one that is not a solid, is not a part
                # that overlaps nothing; it is a part nothing could be asked
                # about. Dropping it silently would take it out of 'parts' and
                # 'unchecked' both, and a caller reading either would never
                # learn it existed.
                unchecked.append(part.path)
                continue
            part.box = box
            checked += 1
        assembly_tree.box_up(root)

        # Broadphase, down the tree. Two subtrees whose boxes miss are done
        # with in one test however many parts are under them; two the joints
        # say overlap are done with without a test at all; only where neither
        # holds does it go a level down, until it reaches two parts.
        candidates = []
        skipped = [0]

        def cross(a, b):
            if a.box is None or b.box is None or a.box.IsOut(b.box):
                return
            if assembly_tree.is_expected(a.path, b.path, expected):
                skipped[0] += 1
                return
            if a.shape is not None and b.shape is not None:
                candidates.append((a, b))
                return
            # Go down the side that has a level to go down, the larger first.
            if a.shape is None and (b.shape is not None or a.box.SquareExtent() >= b.box.SquareExtent()):
                for child in a.children:
                    cross(child, b)
            else:
                for child in b.children:
                    cross(a, child)

        def within(node):
            if node.shape is not None or node.path in opaque:
                return
            children = [child for child in node.children if child.box is not None]
            for i, first in enumerate(children):
                for second in children[i + 1 :]:
                    cross(first, second)
            for child in children:
                within(child)

        within(root)

        overlaps = []
        indeterminate = []
        for a, b in candidates:
            name_a, shape_a = a.path, a.shape
            name_b, shape_b = b.path, b.shape
            common = None
            try:
                common = BRepAlgoAPI_Common(shape_a, shape_b)
                done = common.IsDone()
                volume = assembly_tree.volume(common.Shape()) if done else None
            except Exception as e:
                done, volume = False, None
                reason = str(e)
            else:
                reason = "the boolean did not complete"
            if not done or volume is None:
                # Not "they do not overlap". The question was asked and did not
                # come back, and answering a pass on that is how a check comes
                # to certify what it never looked at.
                indeterminate.append({"a": name_a, "b": name_b, "reason": reason})
                continue
            if volume < min_volume:
                continue
            if min_fraction > 0.0:
                smaller = min(assembly_tree.volume(shape_a), assembly_tree.volume(shape_b))
                if smaller > 0.0 and volume / smaller < min_fraction:
                    continue
            overlap = {"a": name_a, "b": name_b, "volume": volume}
            if keep_common:
                # Encoded on the way out like every shape a wrapper returns
                # (see 'ocp_serialize.encode'), so each arrives as BREP bytes.
                overlap["solids"] = assembly_tree.solids(common.Shape())
                overlap["pieces"] = assembly_tree.pieces(overlap["solids"])
            overlaps.append(overlap)

        overlaps.sort(key=lambda o: -o["volume"])
        return {
            "success": True,
            "exception": None,
            "parts": checked,
            "candidates": len(candidates),
            "expected": skipped[0],
            "overlaps": overlaps,
            "unchecked": unchecked,
            "indeterminate": indeterminate,
        }
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {
            "success": False,
            "exception": str(e),
            "parts": 0,
            "candidates": 0,
            "expected": 0,
            "overlaps": [],
            "unchecked": [],
            "indeterminate": [],
        }


if __name__ == "__main__":
    # Undecoded, so that the tree arrives as the dicts it travelled in, names
    # and placements and all, rather than as one compound (see 'process').
    path, request = wrapper_common.handle_input(decode=False)
    response = process(path, request)
    wrapper_common.handle_output(response)
