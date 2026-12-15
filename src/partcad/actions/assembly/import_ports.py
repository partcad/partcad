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

**A connection puts a part exactly where the file does.** PartCAD meets two
ports face to face (see 'joint.FACING'): the part being connected is turned so
that its port's Z axis points against the other port's, and its port's X axis
along the other one's Y. A file states the point and the direction of each port,
but nothing makes the two ports' turn about that direction agree, and a part
connected by them would be turned about the pipe it is on - which for an elbow
is the difference between going up and going sideways. So the port a part is
connected *by* is declared as the frame that meets its partner as the file
places the two: at the point the file puts it - to within 'GAP' - facing the
other port, and turned about that direction as the file turns the part. Every
other port is declared as the file states it. A port takes part in one
connection, so no port is asked to be two frames.

A connection whose two ports are further apart than 'GAP' is not one a
connection can make: the part is placed where the file places it, by
'location:', and the warning says by how much the ports missed.

Plain data in, plain data out, and no file: 'import_assy' writes what this
decides.
"""

import dataclasses
import math
import typing

from ...geom import Location
from ...joint import FACING

# How far apart two ports the file connects may be, in millimetres, and still
# be connected: what a file writes in metres to six decimals rounds a point to
# a micrometre, and an exporter's own arithmetic adds a little to that.
GAP = 0.1

# What a further joint is checked against (see
# 'AssemblyFactoryAssy.ALSO_DISTANCE' and 'ALSO_FACING'): one stated that does
# not meet is a problem of the assembly's, so it is stated only where it meets.
ALSO_DISTANCE = 0.01
ALSO_FACING = 1e-6

# How many digits a declared port is written with: a micrometre, as the reader
# writes the rest.
PRECISION = 6


@dataclasses.dataclass
class Plan:
    """What the assembly is written as: the order of its links, how each is placed, and the ports each part declares."""

    # The links, in the order the '.assy' lists them: every connected part
    # after the part it is connected to.
    order: typing.List[str] = dataclasses.field(default_factory=list)
    # link -> {"location": packed} or {"connectPorts": {"with", "name", "to"}}
    placements: typing.Dict[str, dict] = dataclasses.field(default_factory=dict)
    # link -> its 'alsoConnectPorts' entries
    also: typing.Dict[str, typing.List[dict]] = dataclasses.field(default_factory=dict)
    # link -> {port: packed}: what the part the link places declares
    ports: typing.Dict[str, dict] = dataclasses.field(default_factory=dict)
    warnings: typing.List[str] = dataclasses.field(default_factory=list)

    def connected(self) -> int:
        """How many links are placed by a connection."""
        return sum(1 for placement in self.placements.values() if "connectPorts" in placement)


def _tidy(packed):
    def number(value):
        value = round(float(value), PRECISION)
        return 0.0 if value == 0.0 else value

    return [[number(value) for value in packed[0]], [number(value) for value in packed[1]], number(packed[2])]


def _distance(a, b) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def _z(location: Location):
    return location.rotate_vector((0.0, 0.0, 1.0))


def plan(links, connections, gap: float = GAP) -> Plan:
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
    # Connections already said not to meet: not said again as a further joint.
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
                # The frame the source's port has to be for the connection to
                # put the source where the file does: placement = target *
                # target port * FACING * source port^-1, solved for the port.
                needed = world[source].inverse() * world[target] * frames[target][target_port] * FACING
                stated = frames[source][source_port]
                apart = _distance(needed.translation, stated.translation)
                if apart > gap:
                    result.warnings.append(
                        "'%s' of '%s' is %.3f mm from '%s' of '%s', which the file connects it to: it is placed "
                        "where the file places it rather than connected"
                        % (source_port, source, apart, target_port, target)
                    )
                    missed.add(index)
                    continue
                if sum(a * b for a, b in zip(_z(needed), _z(stated))) < 0.0:
                    result.warnings.append(
                        "'%s' of '%s' and '%s' of '%s', which the file connects, point the same way rather than at "
                        "each other: '%s' is declared turned round, to meet the other face to face"
                        % (source_port, source, target_port, target, source_port)
                    )
                packed = _tidy(needed.as_packed())
                result.ports[source][source_port] = packed
                frames[source][source_port] = Location(packed)
                result.placements[source] = {
                    "connectPorts": {"with": source_port, "name": target, "to": target_port},
                }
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
        if apart > ALSO_DISTANCE or facing > ALSO_FACING:
            result.warnings.append(
                "the file connects '%s' of '%s' to '%s' of '%s' as well, and they do not meet face to face where "
                "the parts are (%.3f mm apart): the joint is not stated" % (a_port, a, b_port, b, apart)
            )
            continue
        result.also.setdefault(a, []).append({"with": a_port, "name": b, "to": b_port})
    return result
