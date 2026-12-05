#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The mechanism a STEP assembly states, as PartCAD's joints: the half of 'pc import assembly' that makes them.

AP242 says how an assembly moves in ISO 10303-105's terms (see
wrappers/step_kinematics.py, which reads them): the parts are grouped into
**links**, each one rigid body, and **pairs** join two links each, a pair
being a frame on either link and a kind of motion between the two frames. The
import says the same in PartCAD's:

  * every link is an **assembly** of its own, ``<file>/links/<link>.assy``,
    holding its parts where the file draws them -- in the file's coordinates,
    so that a link placed at the origin is the link as drawn;
  * every pair is a **connection** between two of those, in the top-level
    ``.assy``: the link nearer the ground implements the socket of a pair of
    interfaces at the pair's frame on it, the other one implements the plug,
    and the connection carries the pair's kind, axis and range as its own
    ``motion:`` -- in the contact frame, which is that pair frame (the socket's
    port is the half turn that makes two ports face, as in a URDF conversion,
    see 'convert.FACING');
  * the **ground** -- the link the file names as its base -- is placed at the
    origin, and so welded to the assembly; whatever no link holds is placed
    where the file draws it, and welded to it too.

A connection places each link once, against one already placed, so the joints
form a tree from the ground. A pair that closes a loop is reported and left out,
and so is one PartCAD has no joint for (see 'step_kinematics').

Every link is placed where the file draws it. The plug is not read off the
pair's frame on the moving link but worked out from the frame on the other one
and the value the pair has as drawn, so that a file whose two frames disagree
with their own pair still comes in looking as it did, with a warning. That
value is where the joint starts ('toParams'), and the range is the file's, so a
joint the file draws away from its zero starts there and keeps its range.
"""

import math
import re
from dataclasses import dataclass, field

from ...geom import Location
from .convert import FACING

# How far two frames may disagree and still be one: lengths in mm, angles in degrees.
TOLERANCE_MM = 1e-4
TOLERANCE_DEG = 1e-4

# The kinds of joint whose freedoms are a turn about, or a move along, the one
# axis: their value as drawn can be read off the two frames, and so the joint
# can start there.
AXIAL = ("revolute", "prismatic", "cylindrical", "screw")

# A universal joint turns about Z and then about X. Joined the other way round,
# from the second link to the first, it turns about X and then about Z, and that
# is the same joint in a contact frame whose Z and X are the pair frame's X and
# Z: this half turn.
SWAP_Z_AND_X = Location([[0.0, 0.0, 0.0], [1.0, 0.0, 1.0], 180.0])

IDENTITY = [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]


@dataclass
class Plan:
    """What the import writes for a mechanism.

    'unclaimed' is the tree of what no link holds, None when every part is in a
    link; 'links' the link assemblies, each ``(object name, tree)``, the trees in
    the reader's form -- none when there is nothing to make, which the
    warnings say why; 'nodes' the links of the top-level ``.assy`` that place
    them; 'interfaces', 'implements' and 'descriptions' the declarations that
    go into ``partcad.yaml``.
    """

    unclaimed: dict = None
    links: list = field(default_factory=list)
    nodes: list = field(default_factory=list)
    interfaces: dict = field(default_factory=dict)
    implements: dict = field(default_factory=dict)
    descriptions: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)


def object_name(assembly_name, link_name):
    """The name of the assembly a link becomes: '<file>/links/<link>', with only a file's characters in it."""
    return "%s/links/%s" % (assembly_name, re.sub(r"[^A-Za-z0-9_.-]+", "_", link_name).strip("_") or "link")


def interface_names(assembly_name):
    return "%s/pair-socket" % assembly_name, "%s/pair-plug" % assembly_name


def interfaces(assembly_name, mechanism_name):
    """The socket and the plug every pair of the mechanism is a connection of."""
    socket, plug = interface_names(assembly_name)
    return {
        socket: {
            "desc": (
                "A kinematic pair of '%s', on the link nearer the ground: the pair's frame on that link, as the "
                "STEP file states it. The connection says how the pair moves" % (mechanism_name or assembly_name)
            ),
            # The half turn that makes two ports face each other, undone by the
            # connection: the contact frame is the pair frame.
            "ports": {"frame": FACING},
        },
        plug: {
            "desc": "A kinematic pair of '%s', on the link it moves" % (mechanism_name or assembly_name),
            "ports": {"frame": None},
            "mates": socket,
        },
    }


def plan(root, mechanism, assembly_name, precision=5):
    """The link assemblies, the connections and the declarations a mechanism is imported as.

    'root' is the tree the reader returned, its nodes stating the occurrence that
    placed them; 'mechanism' what the reader made of the file's kinematics
    (see 'wrapper_import_assy.place_mechanism'). Returns a 'Plan'.
    """
    result = Plan(warnings=list(mechanism.get("warnings") or []))
    links = {link["name"]: link for link in mechanism.get("links") or []}
    if not links or not mechanism.get("pairs"):
        return result

    owner = {}
    for link in links.values():
        for occurrence in link["occurrences"]:
            owner[occurrence] = link["name"]
    whole = next((link["name"] for link in links.values() if link.get("root")), None)

    assigned = {}

    def assign(node, current):
        current = owner.get(node.get("occurrence"), current)
        if node["type"] == "part":
            assigned[id(node)] = current
        for child in node.get("links", []):
            assign(child, current)

    assign(root, whole)

    def prune(node, link):
        if node["type"] == "part":
            return node if assigned.get(id(node)) == link else None
        kept = [c for c in (prune(child, link) for child in node.get("links", [])) if c is not None]
        if not kept:
            return None
        return dict(node, links=kept)

    trees = {}
    for name in links:
        tree = prune(root, name)
        if tree is None:
            result.warnings.append("The link '%s' holds no part of the assembly, and is left out" % name)
            continue
        trees[name] = tree
    if not trees:
        return Plan(warnings=result.warnings)
    result.unclaimed = prune(root, None)

    # The joints, as a tree from the ground: each link placed once, against one
    # already placed.
    pairs = [pair for pair in mechanism["pairs"] if _joins(pair, trees, result.warnings)]
    base = mechanism.get("base")
    if base not in trees:
        base = whole if whole in trees else (pairs[0]["link1"] if pairs else next(iter(trees)))
    order = []
    placed = set()
    used = set()
    roots = [base] + [name for name in trees if name != base]
    for start in roots:
        if start in placed:
            continue
        if start != base:
            result.warnings.append(
                "The link '%s' is joined to nothing that leads to the ground '%s': it is held where the file draws it"
                % (start, base)
            )
        placed.add(start)
        order.append((start, None))
        queue = [start]
        while queue:
            current = queue.pop(0)
            for index, pair in enumerate(pairs):
                if index in used or current not in (pair["link1"], pair["link2"]):
                    continue
                other = pair["link2"] if pair["link1"] == current else pair["link1"]
                if other in placed:
                    continue
                used.add(index)
                placed.add(other)
                order.append((other, pair))
                queue.append(other)
    for index, pair in enumerate(pairs):
        if index not in used:
            result.warnings.append(
                "The pair '%s' closes a loop: PartCAD places each link once, against one already placed, so it is "
                "left out" % pair["name"]
            )

    socket, plug = interface_names(assembly_name)
    result.interfaces = interfaces(assembly_name, mechanism.get("name"))
    taken = _top_level_names(result.unclaimed)
    node_names = {}
    for name, _ in order:
        node_name, suffix = name, 2
        while node_name in taken:
            node_name, suffix = "%s_%d" % (name, suffix), suffix + 1
        taken.add(node_name)
        node_names[name] = node_name

    for name, pair in order:
        obj = object_name(assembly_name, name)
        result.links.append((obj, trees[name]))
        result.descriptions[obj] = "The link '%s' of %s" % (
            name,
            "the mechanism '%s'" % mechanism["name"] if mechanism.get("name") else "the mechanism",
        )
        node = {"assembly": obj, "name": node_names[name]}
        if pair is None:
            node["location"] = IDENTITY
            result.nodes.append(node)
            continue

        parent = pair["link1"] if pair["link2"] == name else pair["link2"]
        joint = _joint(pair, parent, links, precision, result.warnings)
        result.implements.setdefault(object_name(assembly_name, parent), {}).setdefault(socket, {})[pair["name"]] = (
            _packed(joint["contact"], precision)
        )
        result.implements.setdefault(obj, {}).setdefault(plug, {})[pair["name"]] = _packed(joint["plug"], precision)

        connect = {
            "name": node_names[parent],
            "to": socket,
            "toInstance": pair["name"],
            "with": plug,
            "withInstance": pair["name"],
        }
        if joint["motion"] is not None:
            connect["joint"] = pair["name"]
            connect["motion"] = joint["motion"]
        if joint["params"]:
            connect["toParams"] = joint["params"]
        if joint["thread"] is not None:
            connect["how"] = {"threadStep": joint["thread"]}
        node["connect"] = connect
        result.nodes.append(node)
    return result


def _joins(pair, trees, warnings):
    for note in pair.get("notes") or []:
        warnings.append("The pair '%s' %s" % (pair["name"], note))
    missing = [name for name in (pair["link1"], pair["link2"]) if name not in trees]
    if missing:
        warnings.append(
            "The pair '%s' joins '%s', which holds no part, and is left out" % (pair["name"], "', '".join(missing))
        )
        return False
    if pair["link1"] == pair["link2"]:
        warnings.append("The pair '%s' joins a link to itself, and is left out" % pair["name"])
        return False
    return True


def _top_level_names(tree):
    if tree is None:
        return set()
    if tree["type"] == "part":
        return {tree["name"]}
    return {child["name"] for child in tree.get("links", [])}


def _joint(pair, parent, links, precision, warnings):
    """Where a pair's socket and plug go, in the file's coordinates, and the connection's motion.

    ``{"contact", "plug", "motion", "params", "thread"}``: the two frames as
    Locations, the 'motion:' (None for a pair that keeps nothing free), where
    the joint starts, and the thread a screw advances along.
    """
    reverse = pair["link2"] == parent
    frame1 = Location(links[pair["link1"]]["frame"]) * Location(pair["frame1"])
    frame2 = Location(links[pair["link2"]]["frame"]) * Location(pair["frame2"])
    contact, drawn = (frame2, frame1) if reverse else (frame1, frame2)
    kind = pair["kind"]
    axis = tuple(pair["axis"]) if pair.get("axis") else (0.0, 0.0, 1.0)

    result = {"contact": contact, "plug": contact, "motion": None, "params": {}, "thread": None}
    if kind in (None, "fixed"):
        _check(pair, contact.inverse() * drawn, Location(), warnings)
        return result

    motion = {"type": kind}
    if kind in ("revolute", "prismatic", "cylindrical", "planar") and axis != (0.0, 0.0, 1.0):
        motion["axis"] = [float(a) for a in axis]
    if kind == "universal" and reverse:
        contact = contact * SWAP_Z_AND_X
        result["contact"] = result["plug"] = contact
    result["motion"] = motion

    if kind not in AXIAL:
        # Its zero is where the file draws it: no range is carried for these
        # (see 'step_kinematics'), so nothing is measured from another zero.
        return result

    turn, move = _along(contact.inverse() * drawn, axis)
    if kind == "revolute":
        move = 0.0
    elif kind == "prismatic":
        turn = 0.0
    elif kind == "screw":
        move = pair["pitch"] * turn / 360.0
        result["thread"] = _round(pair["pitch"], precision)
    moved = Location([[a * move for a in axis], list(axis), turn])
    _check(pair, contact.inverse() * drawn, moved, warnings)
    result["plug"] = contact * moved

    sign = -1.0 if reverse else 1.0
    # A pair's axis is one of its frame's (see 'step_kinematics._classify').
    name = "XYZ"[[abs(a) for a in axis].index(max(abs(a) for a in axis))]
    limits = pair.get("limits")
    if limits is not None:
        lower, upper = limits
        if reverse:
            lower, upper = (None if upper is None else -upper), (None if lower is None else -lower)
        bounds = {}
        if lower is not None:
            bounds["lower"] = _round(lower, precision)
        if upper is not None:
            bounds["upper"] = _round(upper, precision)
        if bounds:
            motion["limits"] = bounds
        value = turn if kind in ("revolute", "screw") else move
        if (lower is not None and value < lower - TOLERANCE_DEG) or (
            upper is not None and value > upper + TOLERANCE_DEG
        ):
            warnings.append(
                "The file draws the pair '%s' at %g, outside its own range [%s, %s]"
                % (
                    pair["name"],
                    value,
                    "-inf" if lower is None else "%g" % lower,
                    "inf" if upper is None else "%g" % upper,
                )
            )

    stated = pair.get("value") or {}
    for freedom, value in (("turn" + name, turn), ("move" + name, move)):
        if freedom in stated and abs(sign * stated[freedom] - value) > max(TOLERANCE_MM, TOLERANCE_DEG):
            warnings.append(
                "The file's state puts the pair '%s' at %s = %g, and draws it at %g; it is placed as drawn"
                % (pair["name"], freedom, sign * stated[freedom], value)
            )

    # A screw's move is stated too, although it follows the turn: PartCAD
    # places a coupled step at the value the connection gives it, and keeps the
    # coupling from there (see 'joint.Resolution.apply_couplings').
    if kind in ("revolute", "cylindrical", "screw") and abs(turn) > TOLERANCE_DEG:
        result["params"]["turn" + name] = _round(turn, precision)
    if kind in ("prismatic", "cylindrical", "screw") and abs(move) > TOLERANCE_MM:
        result["params"]["move" + name] = _round(move, precision)
    return result


def _along(delta, axis):
    """(degrees about 'axis', mm along it) of the turn and the move 'delta' makes, as far as it makes them."""
    _, about, angle = delta.as_packed()
    turn = _signed(angle) * sum(a * b for a, b in zip(about, axis))
    move = sum(t * a for t, a in zip(delta.translation, axis))
    return turn, move


def _signed(angle):
    """An angle in degrees, between -180 and 180."""
    angle = math.fmod(angle, 360.0)
    if angle > 180.0:
        angle -= 360.0
    elif angle < -180.0:
        angle += 360.0
    return angle


def _check(pair, delta, expected, warnings):
    """Say so when the two frames of a pair are not where its motion can put them."""
    apart = expected.inverse() * delta
    distance = math.sqrt(sum(t * t for t in apart.translation))
    angle = abs(_signed(apart.as_packed()[2]))
    if distance > TOLERANCE_MM or angle > TOLERANCE_DEG:
        warnings.append(
            "The file draws the two frames of the pair '%s' %.6g mm and %.6g degrees from where a %s pair can put "
            "them: the link is placed as drawn, and moves from there" % (pair["name"], distance, angle, pair["kind"])
        )


def _round(value, precision):
    return round(float(value), precision) + 0.0


def _packed(location, precision):
    translation, axis, angle = location.as_packed()
    if abs(angle) < 10.0**-precision:
        axis, angle = [0.0, 0.0, 1.0], 0.0
    return [
        [_round(v, precision) for v in translation],
        [_round(v, precision) for v in axis],
        _round(angle, precision),
    ]
