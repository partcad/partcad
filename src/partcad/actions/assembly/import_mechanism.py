#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The mechanism a STEP assembly states, as PartCAD's joints: the half of 'pc import assembly' that writes them.

'partcad.step_mechanism' lays the mechanism out -- which parts each link holds,
the joints as a tree from the ground, the frame and the freedoms of each -- and
the 'step' assembly type builds the same layout into a tree every time it is
used. This writes it into the package instead:

  * every link is an **assembly** of its own, ``<file>/links/<link>.assy``,
    holding its parts where the file draws them -- in the file's coordinates,
    so that a link placed at the origin is the link as drawn;
  * every joint is a **connection** between two of those, in the top-level
    ``.assy``: the parent link implements the socket of a pair of interfaces at
    the contact frame, the child the plug where the file draws that frame on
    it, and the connection carries the joint's kind, axis and range as its own
    ``motion:``, and where it starts as ``toParams`` -- in the contact frame,
    which is the pair frame (the socket's port is the half turn that makes two
    ports face, as in a URDF conversion, see 'convert.FACING');
  * a joint whose freedoms the file bounds one by one has a plug of its own,
    ``<file>/pairs/<pair>``, declaring each freedom as a parameter with its
    range, and its connection names them in ``dof:`` where their order is not
    the one its kind implies;
  * the **ground** is placed at the origin, and so welded to the assembly, and
    whatever no link holds is placed where the file draws it, welded to it too;
    a link no pair places is welded to the link it is found in, by a connection
    that keeps nothing free.
"""

import re
from dataclasses import dataclass, field

from ...step_mechanism import LIMITED, Joint, Weld, layout
from .convert import FACING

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

    unclaimed: dict | None = None
    links: list = field(default_factory=list)
    nodes: list = field(default_factory=list)
    interfaces: dict = field(default_factory=dict)
    implements: dict = field(default_factory=dict)
    descriptions: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)


def _file_name(name, fallback):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_") or fallback


def object_name(assembly_name, link_name):
    """The name of the assembly a link becomes: '<file>/links/<link>', with only a file's characters in it."""
    return "%s/links/%s" % (assembly_name, _file_name(link_name, "link"))


def interface_names(assembly_name, taken=()):
    """The socket and the plug every pair is a connection of, '<file>/pair-socket' and '<file>/pair-plug'.

    Made unique against 'taken', the names the import gives other objects of
    the package: a component of the file can be called 'pair-socket' too.
    """
    socket = _unique({"socket": "%s/pair-socket" % assembly_name}, taken)["socket"]
    plug = _unique({"plug": "%s/pair-plug" % assembly_name}, set(taken) | {socket})["plug"]
    return socket, plug


def plug_name(assembly_name, pair_name):
    """The plug of a pair the file bounds freedom by freedom: '<file>/pairs/<pair>'."""
    return "%s/pairs/%s" % (assembly_name, _file_name(pair_name, "pair"))


def interfaces(socket, plug, assembly_name, mechanism_name):
    """The declarations of the socket and the plug every pair of the mechanism is a connection of."""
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


def plan(root, mechanism, assembly_name, precision=5, reserved=()):
    """The link assemblies, the connections and the declarations a mechanism is imported as.

    'root' is the tree the reader returned, its nodes stating the occurrence that
    placed them; 'mechanism' what the reader made of the file's kinematics
    (see 'wrapper_import_assy.place_mechanism'). 'reserved' are the names the
    same import gives the package's other objects -- its parts, and the
    assembly of the whole file -- which none of these is given. Returns a
    'Plan'.
    """
    laid = layout(root, mechanism)
    result = Plan(warnings=laid.warnings)
    if not laid.trees:
        return result
    result.unclaimed = laid.unclaimed

    given = set(reserved)
    socket, plug = interface_names(assembly_name, given)
    result.interfaces = interfaces(socket, plug, assembly_name, mechanism.get("name"))
    given |= {socket, plug}
    # Names in which only a file's characters are left can be the same for two
    # links, 'Left arm' and 'Left_arm', or for two pairs.
    objects = _unique({name: object_name(assembly_name, name) for name, _ in laid.order}, given)
    given |= set(objects.values())
    plugs = _unique({joint.name: plug_name(assembly_name, joint.name) for joint in laid.joints}, given)
    taken = _top_level_names(laid.unclaimed)
    node_names = {}
    for name, _ in laid.order:
        node_name, suffix = name, 2
        while node_name in taken:
            node_name, suffix = "%s_%d" % (name, suffix), suffix + 1
        taken.add(node_name)
        node_names[name] = node_name
    instances = {}

    def instance(parent, wanted):
        """A name for an instance of the socket on 'parent' that no pair's is."""
        used = instances.setdefault(parent, {joint.name for joint in laid.joints})
        name, suffix = wanted, 2
        while name in used:
            name, suffix = "%s_%d" % (wanted, suffix), suffix + 1
        used.add(name)
        return name

    for name, how in laid.order:
        obj = objects[name]
        result.links.append((obj, laid.trees[name]))
        result.descriptions[obj] = "The link '%s' of %s" % (
            name,
            "the mechanism '%s'" % mechanism["name"] if mechanism.get("name") else "the mechanism",
        )
        node = {"assembly": obj, "name": node_names[name]}
        if how is None:
            node["location"] = IDENTITY
            result.nodes.append(node)
            continue

        parent = objects[how.parent]
        if isinstance(how, Weld):
            # Held by the link it is in, rigidly: a connection that keeps
            # nothing free, at the frame the file states the link's in.
            weld = instance(how.parent, "weld-%s" % node_names[name])
            frame = _packed(how.frame, precision)
            result.implements.setdefault(parent, {}).setdefault(socket, {})[weld] = frame
            result.implements.setdefault(obj, {}).setdefault(plug, {})[weld] = frame
            node["connect"] = {
                "name": node_names[how.parent],
                "to": socket,
                "toInstance": weld,
                "with": plug,
                "withInstance": weld,
            }
            result.nodes.append(node)
            continue

        node["connect"] = _connection(
            how, node_names[how.parent], obj, plugs[how.name], socket, plug, precision, result
        )
        result.implements.setdefault(parent, {}).setdefault(socket, {})[how.name] = _packed(how.contact, precision)
        result.nodes.append(node)

    # Only what a link implements: a pair the layout left out -- its moving
    # link holds no part -- leaves nothing to be a connection of, and an
    # interface declared for nothing is one no later import can tell is its own.
    implemented = {name for interfaces in result.implements.values() for name in interfaces}
    result.interfaces = {name: entry for name, entry in result.interfaces.items() if name in implemented}
    return result


# How many decimals a range or a value is written with, at least. A file
# states its angles in its own unit, radians as often as not, and a range of
# 1.5 rad is 85.943669... degrees: at a placement's five decimals it comes back
# from a URDF or an MJCF as 1.50000001.
JOINT_DECIMALS = 10


def _connection(joint: Joint, parent_node, obj, pair_plug, socket, plug, precision, result):
    """The 'connect:' of the link a joint places, 'obj', and the plug it is placed by.

    'pair_plug' is the name of the plug of the pair's own, if it needs one.
    """
    placement_precision, precision = precision, max(precision, JOINT_DECIMALS)
    connect = {"name": parent_node, "to": socket, "toInstance": joint.name}
    if joint.kind == "fixed":
        connect.update({"with": plug, "withInstance": joint.name})
        result.implements.setdefault(obj, {}).setdefault(plug, {})[joint.name] = _packed(
            joint.plug, placement_precision
        )
        return connect

    motion = {}
    limited = LIMITED.get(joint.kind)
    # Bounded beyond what 'limits' states: every freedom is a parameter of a
    # plug of the pair's own, with its range.
    per_freedom = any(freedom.bounded for freedom in joint.freedoms) and (
        limited is None or any(freedom.bounded for freedom in joint.freedoms[1:])
    )
    if joint.kind != "ball" or not per_freedom:
        motion["type"] = joint.kind
    if joint.kind in ("revolute", "prismatic", "cylindrical", "planar") and joint.axis != "Z":
        motion["axis"] = _axis(joint.axis)
    if per_freedom and (not joint.implied or joint.kind == "ball"):
        motion["dof"] = [freedom.name for freedom in joint.freedoms]
    if not per_freedom and limited is not None and joint.freedoms[0].bounded:
        bounds = {}
        if joint.freedoms[0].lower is not None:
            bounds["lower"] = _round(joint.freedoms[0].lower, precision)
        if joint.freedoms[0].upper is not None:
            bounds["upper"] = _round(joint.freedoms[0].upper, precision)
        motion["limits"] = bounds

    values = {
        freedom.name: _round(freedom.value, precision)
        for freedom in joint.freedoms
        if abs(freedom.value) > 10.0**-precision
    }
    if per_freedom:
        with_plug = pair_plug
        result.interfaces[with_plug] = {
            "desc": (
                "The kinematic pair '%s', on the link it moves: each of its freedoms, with the range the STEP file "
                "states for it" % joint.name
            ),
            "ports": {"frame": None},
            "mates": socket,
            "parameters": {
                freedom.name: {
                    "min": float("-inf") if freedom.lower is None else _round(freedom.lower, precision),
                    "max": float("inf") if freedom.upper is None else _round(freedom.upper, precision),
                    "default": _round(freedom.value, precision),
                }
                for freedom in joint.freedoms
            },
        }
        connect.update({"with": with_plug, "withInstance": joint.name})
        result.implements.setdefault(obj, {}).setdefault(with_plug, {})[joint.name] = _packed(
            joint.plug, placement_precision
        )
    else:
        connect.update({"with": plug, "withInstance": joint.name})
        result.implements.setdefault(obj, {}).setdefault(plug, {})[joint.name] = _packed(
            joint.plug, placement_precision
        )
    connect["joint"] = joint.name
    connect["motion"] = motion
    if values:
        # A screw's move is stated too, although it follows the turn: PartCAD
        # places a coupled step at the value the connection gives it, and keeps
        # the coupling from there (see 'joint.Resolution.apply_couplings').
        connect["withParams" if per_freedom else "toParams"] = values
    if joint.thread is not None:
        connect["how"] = {"threadStep": _round(joint.thread, precision)}
    return connect


def _unique(wanted, taken=()):
    """{key: name} with every name made unique, in order: the second of two is '<name>_2', and so on.

    None is any of 'taken' either.
    """
    used, result = set(taken), {}
    for key, name in wanted.items():
        candidate, suffix = name, 2
        while candidate in used:
            candidate, suffix = "%s_%d" % (name, suffix), suffix + 1
        used.add(candidate)
        result[key] = candidate
    return result


def _axis(name):
    return [1.0 if name == axis else 0.0 for axis in "XYZ"]


def _top_level_names(tree):
    if tree is None:
        return set()
    if tree["type"] == "part":
        return {tree["name"]}
    return {child["name"] for child in tree.get("links", [])}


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
