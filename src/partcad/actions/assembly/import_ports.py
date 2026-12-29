#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How an assembly whose file connects its parts through ports is written: which link is placed, which is connected.

A file that connects its objects through named points - IFC's ports, an
'IfcRelConnectsPorts' between a pipe's outlet and a valve's inlet - says what
an ASSY file says with 'connectPorts:': this part goes where that port of that
part meets this port of mine. So 'pc import assembly' places one part of each
connected group where the file places it ('location:'), and every other part of
the group by the port it is connected to the parts placed before it by
('connectPorts:'). The file's other connections - the ones that close a loop,
whose two parts are placed by then - are stated as further joints the parts
make ('alsoConnectPorts:'), which place nothing and are checked.

**Every port is declared where the file states it, facing into its part as
every PartCAD port does (the reader turns an IFC port, which faces out of its
element), and a connection puts the part exactly where the file does.** PartCAD meets two ports face to face (see
'joint.FACING'): the part being connected is turned so that its port's Z axis
points against the other port's, and its port's X axis along the other one's Y.
A file states the point and the direction of each port, and two that it
connects need not agree beyond that:

  * nothing in IFC makes their turn about their common axis agree, and a part
    connected by them would be turned about the pipe it is on - which for an
    elbow is the difference between going up and going sideways. The turn the
    file has between them is the connection's 'turnZ';
  * the file may leave a gap between them along that axis - a gasket, a weld
    gap, a model drawn a millimetre short. That is the connection's 'moveZ':
    positive for a gap, as it is for any two ports that face into their parts
    (and negative for two drawn into each other).

Both are written in the connection's 'toParams', which a connection by ports
reads in the contact frame as a 'connect:' does (see 'joint.Side.by_ports').
What neither can say - two ports apart across their axis, or not facing each
other - is not a connection PartCAD can make as the file draws it: the part is
placed where the file places it, by 'location:', and the warning says why.

Plain data in, plain data out, and no file: 'import_assy' writes what this
decides.
"""

import dataclasses
import math
import typing

from ...geom import Location
from ...joint import FACING

# How far apart across their common axis two ports the file connects may be, in
# millimetres, and how far from facing each other (one minus the cosine of the
# angle between one's Z and the other's reversed), and still be connected: what
# a file writes in metres to six decimals rounds a point to a micrometre. The
# same as a further joint is checked against (see
# 'AssemblyFactoryAssy.ALSO_DISTANCE' and 'ALSO_FACING'), so that one stated is
# one that meets.
ACROSS = 0.01
FACING_TOLERANCE = 1e-6

# A turn or a gap smaller than this is none, and is not written.
NOTHING = 1e-6

# How many digits a declared port, a turn and a gap are written with: a
# micrometre and a micro-degree, as the reader writes the rest.
PRECISION = 6


@dataclasses.dataclass
class Plan:
    """What the assembly is written as: the order of its links, how each is placed, and the ports each part declares."""

    # The links, in the order the '.assy' lists them: every connected part
    # after the part it is connected to.
    order: typing.List[str] = dataclasses.field(default_factory=list)
    # link -> {"location": packed} or {"connectPorts": {"with", "name", "to"[, "toParams"]}}
    placements: typing.Dict[str, dict] = dataclasses.field(default_factory=dict)
    # link -> its 'alsoConnectPorts' entries
    also: typing.Dict[str, typing.List[dict]] = dataclasses.field(default_factory=dict)
    # link -> {port: packed}: what the part the link places declares, as the file states it
    ports: typing.Dict[str, dict] = dataclasses.field(default_factory=dict)
    # What could not be done as the file says, and was done otherwise.
    warnings: typing.List[str] = dataclasses.field(default_factory=list)
    # What was done as the file says, and is worth saying: a gap made a 'moveZ'.
    notes: typing.List[str] = dataclasses.field(default_factory=list)

    def connected(self) -> int:
        """How many links are placed by a connection."""
        return sum(1 for placement in self.placements.values() if "connectPorts" in placement)


def _number(value) -> float:
    value = round(float(value), PRECISION)
    return 0.0 if value == 0.0 else value


def _tidy(packed):
    return [[_number(value) for value in packed[0]], [_number(value) for value in packed[1]], _number(packed[2])]


def _distance(a, b) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def _z(location: Location):
    return location.rotate_vector((0.0, 0.0, 1.0))


def adjustment(target_world: Location, target_port: Location, source_world: Location, source_port: Location):
    """What a connection by ports has to add, in the contact frame, to put the source where 'source_world' is.

    The connection places the source at 'target * target port * FACING *
    adjustment * source port^-1' (see 'joint.compose'); this is that
    adjustment, solved for: the identity where the two ports meet face to face
    and agree about their turn.
    """
    return FACING.inverse() * target_port.inverse() * target_world.inverse() * source_world * source_port


def params_of(adjust: Location):
    """'(toParams, why not)': the 'turnZ' and 'moveZ' that are 'adjust', or None and what else it is.

    A turn about the contact frame's Z and a move along it are what two ports
    that face each other can still differ by; they commute, so either order is
    one placement. Anything else - a tilt, a move across the axis - is not one
    of those, and is said in millimetres or degrees.
    """
    z = _z(adjust)
    off_axis = 1.0 - z[2]
    if off_axis > FACING_TOLERANCE:
        degrees = math.degrees(math.acos(max(-1.0, min(1.0, z[2]))))
        return None, "do not face each other: one is %.3f degrees off the other's axis" % degrees
    x, y, gap = adjust.translation
    across = math.hypot(x, y)
    if across > ACROSS:
        return None, "are %.3f mm apart across their axis" % across
    rotated = adjust.rotate_vector((1.0, 0.0, 0.0))
    turn = math.degrees(math.atan2(rotated[1], rotated[0]))
    params = {}
    if abs(turn) > NOTHING:
        params["turnZ"] = _number(180.0 if turn <= -180.0 else turn)
    if abs(gap) > NOTHING:
        params["moveZ"] = _number(gap)
    return params, None


def plan(links, connections) -> Plan:
    """How to write 'links' (the reader's part nodes) connected by 'connections' (its port connections).

    Each link is '{"name", "location": packed, "ports": {port: packed}}', the
    location where the file places the part and each port in the part's own
    frame. Each connection is '{"from": {"link", "port"}, "to": {"link",
    "port"}}', in the order the file states them, which is the order they are
    tried in; the links are taken in the order given, the first of each
    connected group placed by its location.
    """
    result = Plan()
    world = {}
    frames = {}
    for link in links:
        name = link["name"]
        world[name] = Location(link["location"])
        declared = link.get("ports") or {}
        result.ports[name] = {port: _tidy(location) for port, location in declared.items()}
        # As declared, to the digit: what the '.assy' composes is what is written.
        frames[name] = {port: Location(location) for port, location in result.ports[name].items()}

    # link -> [(connection index, my port, other link, its port)]
    touching = {name: [] for name in world}
    usable = []
    for index, connection in enumerate(connections):
        try:
            one, other = connection["from"], connection["to"]
            ends = (one["link"], one["port"]), (other["link"], other["port"])
        except (KeyError, TypeError):
            continue
        (a, a_port), (b, b_port) = ends
        if a == b or a not in frames or b not in frames:
            continue
        if a_port not in frames[a] or b_port not in frames[b]:
            result.warnings.append(
                "the file connects '%s' of '%s' to '%s' of '%s', and one of the two is not a port of its part: "
                "the connection is left out" % (a_port, a, b_port, b)
            )
            continue
        usable.append((index, a, a_port, b, b_port))
        touching[a].append((index, a_port, b, b_port))
        touching[b].append((index, b_port, a, a_port))

    used = set()
    # Connections already said not to be makeable: not said again as a further joint.
    missed = set()
    placed = set()
    for link in links:
        root = link["name"]
        if root in placed:
            continue
        result.placements[root] = {"location": _tidy(world[root].as_packed())}
        placed.add(root)
        result.order.append(root)
        queue = [root]
        while queue:
            target = queue.pop(0)
            for index, target_port, source, source_port in touching[target]:
                if index in used or source in placed:
                    continue
                adjust = adjustment(
                    world[target], frames[target][target_port], world[source], frames[source][source_port]
                )
                params, why = params_of(adjust)
                if params is None:
                    result.warnings.append(
                        "'%s' of '%s' and '%s' of '%s', which the file connects, %s: '%s' is placed where the file "
                        "places it rather than connected" % (source_port, source, target_port, target, why, source)
                    )
                    missed.add(index)
                    continue
                connect = {"with": source_port, "name": target, "to": target_port}
                if params:
                    connect["toParams"] = params
                if "moveZ" in params:
                    result.notes.append(
                        "'%s' of '%s' is %.3f mm %s '%s' of '%s' along their axis, as the file has them: connected "
                        "with 'moveZ: %s'"
                        % (
                            source_port,
                            source,
                            abs(params["moveZ"]),
                            "away from" if params["moveZ"] > 0 else "into",
                            target_port,
                            target,
                            params["moveZ"],
                        )
                    )
                result.placements[source] = {"connectPorts": connect}
                used.add(index)
                placed.add(source)
                result.order.append(source)
                queue.append(source)

    # What is left closes a loop, or joins a part placed by its location to
    # another: a further joint, stated on the later of the two where they meet.
    position = {name: index for index, name in enumerate(result.order)}
    for index, a, a_port, b, b_port in usable:
        if index in used or index in missed:
            continue
        if position[a] < position[b]:
            a, a_port, b, b_port = b, b_port, a, a_port
        mine = world[a] * frames[a][a_port]
        theirs = world[b] * frames[b][b_port]
        apart = _distance(mine.translation, theirs.translation)
        facing = 1.0 + sum(x * y for x, y in zip(_z(mine), _z(theirs)))
        if apart > ACROSS or facing > FACING_TOLERANCE:
            result.warnings.append(
                "the file connects '%s' of '%s' to '%s' of '%s' as well, and they do not meet face to face where "
                "the parts are (%.3f mm apart): the joint is not stated" % (a_port, a, b_port, b, apart)
            )
            continue
        result.also.setdefault(a, []).append({"with": a_port, "name": b, "to": b_port})
    return result
