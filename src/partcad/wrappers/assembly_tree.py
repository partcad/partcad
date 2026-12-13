#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The placed tree an assembly is handed to a sandbox as, decoded leaf by leaf with its names kept.

What every wrapper that looks at an assembly item by item reads it as -- 'wrapper_interference', which asks
whether two parts share space where they are, and 'wrapper_insertion', which asks whether each can get there.
A node is named by the path of link names that reaches it, exactly as 'partcad.qual.topology.assembly_plan'
names it on the other side, so a pair a joint excuses there is the same pair here.
"""

# A change to what this answers is a change to the CACHE_VERSION of
# 'wrapper_interference' and 'wrapper_insertion', which are the numbers the
# cache reads (see 'partcad.code_version').

import os
import re
import sys

from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.Bnd import Bnd_Box
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer

sys.path.append(os.path.dirname(__file__))
import ocp_serialize
import wrapper_common


def box(shape):
    found = Bnd_Box()
    # 'useTriangulation': a shape carrying a mesh but no exact geometry - an
    # imported STL, an SDF part - has an empty box otherwise.
    BRepBndLib.Add_s(shape, found, True)
    return None if found.IsVoid() else found


def volume(shape):
    """What 'shape' encloses: the volume of each of its solids, added up; 0.0 if it holds none.

    Solid by solid, because OCCT asked for the volume of a whole compound can
    answer with something its solids do not add up to. The common of a goBILDA
    hub and the gear bolted to it was two closed solids, of 0.000255 and
    0.000003 mm^3: measured as one compound it came to 0.9125 mm^3 -- eighteen
    times the floor under which an overlap is arithmetic -- and two parts that
    only touch were reported as sharing it. Neither moving the compound nor a
    finer integration changed that number, and OCCT's own "closed shells only"
    measure agrees with the solids. 'shape_measure' measures a volume solid by solid too, so
    what is called an overlap here is what PartCAD reports of the same solids
    anywhere else.

    A common with no solid in it -- faces that only touch, come back as shells
    -- bounds no space, and is 0.0 rather than whatever its faces integrate to.
    """
    total = 0.0
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(explorer.Current(), props)
        total += props.Mass()
        explorer.Next()
    return total


def solids(shape):
    """The solids of what two parts share: each is one volume to look at.

    The whole result where it holds no solid at all -- a common is a compound,
    and an odd one can come back as shells -- so that what was measured is still
    what is handed back.
    """
    found = []
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        found.append(explorer.Current())
        explorer.Next()
    return found or [shape]


def pieces(shapes):
    """Where each solid of what two parts share is, and how big: what the IDE pins a callout to.

    The centre of its volume, in the frame the parts were sent in - the
    assembly's, which the artifact places them in too - and that volume.
    """
    found = []
    for solid in shapes:
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(solid, props)
        centre = props.CentreOfMass()
        found.append({"at": [centre.X(), centre.Y(), centre.Z()], "volume": props.Mass()})
    return found


def is_solid_enough_to_intersect(shape):
    """Whether a boolean against this shape would mean anything.

    It does when the shape is made of closed, valid solids of positive volume,
    and not otherwise - 'wrapper_common.solid_problems', which is the same test
    every part is held to as it is built, whatever built it.

    This used to ask only for a positive volume, on the grounds that open
    meshes - LDraw bricks, whose studs stand on faces nothing cuts - fail
    OCCT's validity check and still intersect correctly. They do not. Measured
    on the LEGO F1 car, an open shell's volume integral is positive as often as
    not, and a boolean against it answers with whatever it likes: an axle
    "sharing" 12.457 mm^3 with a cross block whose hole is wider than it at
    every corner, overlaps of negative volume, and single pairs taking over a
    minute to say so. A part that is not a solid is reported as not checked,
    which is the truth, rather than checked wrongly.
    """
    try:
        return not wrapper_common.solid_problems(shape)
    except Exception:
        return False


def within(path, root):
    """Whether 'path' is the node 'root' or a node anywhere under it.

    The rule 'partcad.qual.topology.assembly_plan' names pairs by, repeated here: a
    wrapper runs in a sandbox that cannot import PartCAD, so the two copies are
    held to each other by a test rather than by an import. Paths are exact -
    built from the tree's root down - so a pattern is a subtree, never a tail:
    'battery' covers 'battery/pin-1' and not 'spare-battery'.
    """
    return path == root or path.startswith(root + "/")


def is_expected(path_a, path_b, expected):
    """Whether a joint already says these two subtrees share space."""
    for a, b in expected:
        if within(path_a, a) and within(path_b, b):
            return True
        if within(path_a, b) and within(path_b, a):
            return True
    return False


class Node:
    """One node of the placed tree: a part, or an assembly and what is under it.

    'box' is the box around everything under the node, so a node whose box
    misses another's has nothing under it that could touch anything under the
    other - which is what lets whole subtrees be dismissed at once instead of
    every part of one being boxed against every part of the other.
    """

    __slots__ = ("path", "shape", "children", "box")

    def __init__(self, path, shape=None, children=None):
        self.path = path
        self.shape = shape
        self.children = children if children is not None else []
        self.box = None


# What tells apart the links of one list that are called the same, where each
# has to be addressed on its own: 'screw~2' is the second link of its list
# called 'screw'. Asked for ('unique'), by 'wrapper_insertion', and repeated in
# 'partcad.qual.topology.assembly_plan', held equal to it by a test.
REPEATED = "%s~%d"
_REPEATED_SUFFIX = re.compile(r"~[0-9]+$")


def unique_labels(labels):
    """Each label of one list, the ones that repeat told apart by which of them it is."""
    counts = {}
    for label in labels:
        counts[label] = counts.get(label, 0) + 1
    seen, found = {}, []
    for label in labels:
        if counts[label] > 1:
            seen[label] = seen.get(label, 0) + 1
            found.append(REPEATED % (label, seen[label]))
        else:
            found.append(label)
    return found


def plain(path):
    """'path' with what tells repeated links apart taken off every step of it: the names a joint writes."""
    return "/".join(_REPEATED_SUFFIX.sub("", step) for step in path.split("/"))


def _labels(objs, unique):
    labels = [obj.get("label") or obj.get("name") or "" for obj in objs]
    return unique_labels(labels) if unique else labels


def node(obj, prefix, label=None, unique=False):
    """'obj' as a node of the tree, placed in its parent's frame.

    Named by the label first, deliberately. Assembly._place() puts the object's
    identity in "name" - '//pkg:3010' - and what this placement of it is called
    in "label" - 'buttS8'. An assembly is mostly repeats of a few parts, so
    naming by identity would say "3010 overlaps 3010", and the pairs the joints
    declare, which are written as link names, would never match.

    A node's placement applies to everything under it; a part's is composed
    onto the geometry it carries, an assembly's onto every part beneath it.
    """
    name = label if label is not None else (obj.get("label") or obj.get("name") or "")
    path = "%s/%s" % (prefix, name) if prefix else name
    location = obj.get(ocp_serialize.KEY_LOCATION)
    toploc = ocp_serialize.toploc_from_packed(location) if location is not None else None
    if ocp_serialize.is_assembly_object(obj):
        children = obj[ocp_serialize.KEY_ASSEMBLY]
        labels = _labels(children, unique)
        here = Node(path, children=[node(child, path, labels[i], unique) for i, child in enumerate(children)])
        if toploc is not None:
            move(here, toploc)
        return here
    if ocp_serialize.is_shape_object(obj):
        shape = ocp_serialize._shape_from_b64(obj[ocp_serialize.KEY_BREP])
        return Node(path, shape.Moved(toploc) if toploc is not None else shape)
    return Node(path, children=[])


def move(node, toploc):
    if node.shape is not None:
        node.shape = node.shape.Moved(toploc)
    for child in node.children:
        move(child, toploc)


def parts(node):
    if node.shape is not None:
        yield node
    for child in node.children:
        yield from parts(child)


def box_up(node):
    """Give every assembly node the box around the parts under it that can be checked."""
    if node.shape is not None:
        return node.box
    around = None
    for child in node.children:
        child_box = box_up(child)
        if child_box is None:
            continue
        if around is None:
            around = Bnd_Box()
        around.Add(child_box)
    node.box = around
    return around


def decode(obj, unique=False):
    """The root of the tree 'obj' is, its placement applied to everything under it.

    The root's own name is on every part below it and says nothing, so the
    paths are built from its children down: 'gearbox/shaft', not
    'assembly/gearbox/shaft'. With 'unique', links of one list that are called
    the same are told apart ('unique_labels').
    """
    if ocp_serialize.is_assembly_object(obj):
        children = obj[ocp_serialize.KEY_ASSEMBLY]
        labels = _labels(children, unique)
        root = Node("", children=[node(child, "", labels[i], unique) for i, child in enumerate(children)])
        root_location = obj.get(ocp_serialize.KEY_LOCATION)
        if root_location is not None:
            move(root, ocp_serialize.toploc_from_packed(root_location))
        return root
    return Node("", children=[node(obj, "")])


def frames(obj, unique=False):
    """{path: TopLoc_Location} of every assembly node of 'obj', the root's ('') included.

    Where each node puts what it holds: the placements from the root down to it,
    composed the way 'decode' composes them onto the parts, so that a direction
    or a placement written in the frame of one 'links:' list is carried into the
    frame the decoded parts are in by its node's entry here.
    """
    from OCP.TopLoc import TopLoc_Location

    def location(node_obj):
        packed = node_obj.get(ocp_serialize.KEY_LOCATION)
        return ocp_serialize.toploc_from_packed(packed) if packed is not None else TopLoc_Location()

    found = {"": location(obj)}

    def walk(node_obj, prefix, outer, name):
        path = "%s/%s" % (prefix, name) if prefix else name
        if not ocp_serialize.is_assembly_object(node_obj):
            return
        here = outer.Multiplied(location(node_obj))
        found.setdefault(path, here)
        children = node_obj[ocp_serialize.KEY_ASSEMBLY]
        for child, label in zip(children, _labels(children, unique)):
            walk(child, path, here, label)

    if ocp_serialize.is_assembly_object(obj):
        children = obj[ocp_serialize.KEY_ASSEMBLY]
        for child, label in zip(children, _labels(children, unique)):
            walk(child, "", found[""], label)
    return found
