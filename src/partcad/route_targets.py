#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a route end names: a link of its list, or one further down the tree (issue #975, D3).

An ordinary connection names a link of its own 'links:' list, and reaches into a
sub-assembly only through the ports that sub-assembly maps. A route end may name
a path instead - 'reactor/core' - so that a cable can run between ports of two
sub-assemblies without either of them mapping anything.

The first segment is matched against the list's children, with the rule a
'connect:' uses: the first link of that name. Each further segment is matched
against the children of the assembly placed there, which is instantiated (its
tree, not its geometry) to have them. The placements multiply down the path,
with each sub-assembly's own location on the way, the way its ports and its
children are drawn (see 'shape_ports.own_placement'). So the leaf gives the item
an end connects to and where it is in the list's frame: exactly what a sibling
link gives a 'connect:', which is what lets a route end share the connection
code (D8).

A single segment is a sibling link, an assembly's 'map:' ports included, since
those are its ports. Nothing here builds anything, so none of it needs a sandbox.
"""

from typing import Optional

from .assembly_ports import NODE_SEPARATOR, is_reference
from .geom import Location
from .interface import port_location
from .shape_ports import child_placement, own_placement
from .shape_ports import prepare_async as prepare_ports_async


class RouteTargetError(ValueError):
    """A route end names something that is not there; the message says what is."""


class RouteTarget:
    """The item a route end connects to, and where it is in the frame of the route's list.

    'child' is the 'AssemblyChild' that placed it, at whatever level of the tree.
    """

    def __init__(self, path: str, item, location: Location, child=None):
        self.path = path
        self.item = item
        self.location = location
        self.child = child

    def __repr__(self):
        return f"RouteTarget({self.path!r})"


def _available(names) -> str:
    return ", ".join(sorted(set(names))) or "none"


def _places_no_links(path: str) -> str:
    return f"'{path}' places no links; name one of its ports instead"


async def resolve_target_async(ctx, assembly, path: str) -> RouteTarget:
    """The item 'path' names, starting from the children of 'assembly', and where it is.

    'assembly' is the one being built, its list placed. Raises 'RouteTargetError'
    with the names available at the level that failed.
    """
    from .assembly import Assembly

    segments = path.split(NODE_SEPARATOR) if isinstance(path, str) else []
    if not segments or any(not segment for segment in segments):
        raise RouteTargetError(f"'{path}' is not a link or a path of links separated by '{NODE_SEPARATOR}'")

    level, placement, reached = assembly, None, []
    for depth, segment in enumerate(segments):
        names = [level.link_name(index) for index in range(len(level.children))]
        index = next((index for index, name in enumerate(names) if name == segment), None)
        if index is None:
            where = "this 'links:' list" if not reached else f"'{NODE_SEPARATOR.join(reached)}'"
            raise RouteTargetError(f"{where} has no link called '{segment}' (it has: {_available(names)})")
        child = level.children[index]
        reached.append(segment)
        placement = child_placement(placement, child)
        if depth == len(segments) - 1:
            return RouteTarget(path, child.item, Location() if placement is None else placement, child)

        item = child.item
        here = NODE_SEPARATOR.join(reached)
        if not isinstance(item, Assembly) or is_reference(item):
            raise RouteTargetError(_places_no_links(here))
        await item.do_instantiate()
        if not item.children:
            raise RouteTargetError(_places_no_links(here))
        placement = own_placement(item, placement)
        level = item
    raise AssertionError("unreachable")  # pragma: no cover


async def port_frame_async(ctx, target: RouteTarget, port_name: str | None) -> Location:
    """Where the port 'port_name' of 'target' is, in the frame of the route's list.

    The pose 'alsoConnectPorts' compares for a sibling's port, carried down the
    path. Raises 'RouteTargetError' with the ports the item has.
    """
    await prepare_ports_async(target.item, ctx)
    with_ports = getattr(target.item, "with_ports", None)
    ports = with_ports.get_ports() if with_ports is not None else {}
    port = ports.get(port_name) if port_name is not None else None
    if port is None:
        raise RouteTargetError(f"'{target.path}' has no port '{port_name}' (it has: {_available(ports)})")
    return target.location * port_location(port)
