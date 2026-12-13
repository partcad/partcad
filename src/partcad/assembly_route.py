#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The second pass of an ASSY list: links placed by 'route:' (issue #975, D2).

A routed link is shaped by where its ends are, so it is built once every other
link of its list is placed, in list order, before 'alsoConnectPorts' is checked.
For each one:

1. The part is fetched as declared, without a route, which is what its ends are
   resolved against: its ports and interfaces cannot depend on the route (D5).
2. Each end and 'through' entry is resolved with the code that places a
   connected part ('AssemblyFactoryAssy.resolve_connection', D8), against a link
   of the list or one further down the tree ('route_targets', D3). Its frame is
   the placement that connection alone would give the whole part (D1); the joint
   it would make is discarded. A free end is its 'location:' (D10).
3. The frames and 'via' points become the route's stops, in the order the path
   passes them (D12, D14), and are checked before anything is swept (D9).
4. The route's canonical JSON is registered with the context and the part is
   fetched again, given the route by its digest (D5). Its geometry is in the
   list's frame, so the child is placed at the origin.

A route that cannot be resolved or built is refused and left out of the
assembly, with the reason in the log.
"""

import math

from . import logging as pc_logging
from .assembly import AssemblyChild
from .assembly_connect import ConnectHow
from .assembly_ports import NODE_SEPARATOR
from .geom import Location
from .interface import InterfacePort
from .route_path import EndFrame, canonical_json, check_route
from .route_targets import RouteTargetError, port_frame_async, resolve_target_async

# The parameter a route reaches its part in (D5).
ROUTE_PARAMETER = "route"
# What the port an end that names none connects by is called: the end face, at
# the origin of the end frame, unturned (D1a).
END_FACE_PORT = "end face"


class RouteRefused(Exception):
    """A route that cannot be placed; 'problems' say why, one each."""

    def __init__(self, *problems: str):
        super().__init__("; ".join(problems))
        self.problems = list(problems)


def connected_to_route(name: str) -> str:
    """Why a connection to a routed link is refused, wherever it is made."""
    return (
        f"it is connected to '{name}', which is a routed link: nothing connects to a route. Connect it to one of "
        "the parts the route runs between"
    )


def _routable(item) -> bool:
    """Whether a part takes a route: a routed part, or a script part that declares the parameter."""
    config = getattr(item, "config", None) or {}
    if config.get("type") == "routed":
        return True
    return ROUTE_PARAMETER in (config.get("parameters") or {})


def _gives_with(spec) -> bool:
    """Whether a 'connect'/'connectPorts' section names anything on the routed part's side."""
    return any(
        value is not None
        for value in (
            spec.with_iface,
            spec.with_port,
            spec.with_port_pattern,
            spec.with_instance,
            spec.with_instance_pattern,
            spec.with_params,
        )
    )


def _points(value, label: str) -> list:
    """A 'via' list, as points."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(
        isinstance(point, (list, tuple))
        and len(point) == 3
        and all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in point)
        for point in value
    ):
        raise RouteRefused(f"the 'via' of {label} is not a list of [x, y, z] points")
    return [tuple(float(c) for c in point) for point in value]


def _check_waypoints(ends, through, route_via) -> None:
    """The three places a 'via' cannot be (D12): the schema's rules, for a file that was not linted."""
    if ends[0].get("via") is not None:
        raise RouteRefused(
            "the first end gives no 'via': nothing comes before it. List the points on the entry the path goes to "
            "next: the first 'through' entry, or the second end"
        )
    if route_via is not None and through:
        raise RouteRefused(
            "with 'through', give 'via' on the entries instead: each 'through' entry and the second end lists the "
            "points the path passes on its way to it"
        )
    if route_via is not None and ends[1].get("via") is not None:
        raise RouteRefused(
            "'via' is given on the route or on the second end, not both: on the route it means the same as on the "
            "second end"
        )


async def place_async(factory, assembly, node, link_name, routed_names) -> AssemblyChild:
    """The child a 'route:' link places, or None after saying why it is left out.

    'routed_names' are the names of this list's routed links, which nothing may
    connect to: those placed later in this pass are not children yet, so they
    cannot be told apart from a misspelling any other way.
    """
    name = link_name if link_name is not None else node.get("name") or node.get("part")
    try:
        return await _place_async(factory, assembly, node, name, routed_names)
    except RouteRefused as refused:
        refuse(factory, assembly, name, refused.problems)
        return None


def refuse(factory, assembly, name, problems) -> None:
    """Report a route that is left out: in the log, and on the assembly for 'get_connect_problems'."""
    for problem in problems:
        pc_logging.error(f"{factory.name}: {name}: {problem}; the route is left out")
        assembly.left_out.append((name, f"{problem}; the route is left out"))


async def _place_async(factory, assembly, node, name, routed_names) -> AssemblyChild:
    route = node["route"]
    if "part" not in node:
        raise RouteRefused("'route:' places a part, and this link names none")
    if not isinstance(route, dict):
        raise RouteRefused("'route:' is a section of 'ends', 'through', 'via' and 'comment'")
    ends = route.get("ends")
    through = route.get("through") or []
    route_via = route.get("via")
    if not isinstance(ends, list) or len(ends) != 2 or not all(isinstance(end, dict) for end in ends):
        raise RouteRefused(
            "a route has exactly two 'ends'; list the ports it passes on the way between them in 'through'"
        )
    if not isinstance(through, list) or not all(isinstance(entry, dict) for entry in through):
        raise RouteRefused("'through' is a list of 'connectPorts' or 'connect' entries")
    _check_waypoints(ends, through, route_via)
    if all("location" in end for end in ends):
        raise RouteRefused(
            "at least one end of a route has to be a connection: a shape whose whole path is fixed is a 'sweep'"
        )

    params = factory.node_params(node)
    object_name = factory.node_object_name(node, "part")
    plain = await factory.linked_item_async("part", object_name, params)
    if plain is None:
        raise RouteRefused(f"part '{node['part']}' not found")
    if not _routable(plain):
        kind = (plain.config or {}).get("type")
        raise RouteRefused(
            f"'{node['part']}' is a part of type '{kind}', whose shape a route cannot set: route a 'routed' part, "
            f"or a script part that declares a '{ROUTE_PARAMETER}' parameter"
        )

    problems = []
    resolve = _EndResolver(factory, assembly, plain, name, routed_names, problems)
    first, first_record = await resolve.frame_async(ends[0], "end 1")
    stops = [first]
    through_records = []
    for number, entry in enumerate(through, start=1):
        label = f"through {number}"
        stops.extend(_points(entry.get("via"), label))
        frame, record = await resolve.frame_async(entry, label, passed_through=True)
        stops.append(frame)
        through_records.append(record)
    second_via = ends[1].get("via") if ends[1].get("via") is not None else route_via
    stops.extend(_points(second_via, "end 2"))
    last, last_record = await resolve.frame_async(ends[1], "end 2")
    stops.append(last)

    outer_radius = await _outer_radius_async(plain)
    try:
        path, refusals = check_route(stops, outer_radius)
    except ValueError as error:
        raise RouteRefused(str(error)) from None
    if refusals or path is None:
        raise RouteRefused(*[refusal.message for refusal in refusals] or ["its path cannot be built"])

    digest = factory.ctx.register_route(canonical_json(stops, path=path))
    item = await factory.linked_item_async("part", object_name, {**params, ROUTE_PARAMETER: digest})
    if item is None:
        raise RouteRefused("'{}' could not be fetched with its route".format(node["part"]))

    closest = path.closest_approach(2.0 * outer_radius)[0] if outer_radius > 0 else math.inf
    record = {
        "ends": [first_record, last_record],
        "through": through_records,
        "length": path.length,
        "minRadius": path.min_radius,
        "closestApproach": closest,
        "digest": digest,
    }
    return AssemblyChild(
        item,
        name,
        Location(),
        comment=route.get("comment"),
        description=factory.node_description(node),
        joint_problems=problems,
        cmf_parameters=factory.node_cmf_parameters(node),
        route=record,
    )


async def _outer_radius_async(part) -> float:
    """How far the profile reaches from the path, for the checks that need it (D9).

    A script part's profile is whatever its script builds, so it has none before
    it is built: 0, which leaves out the bend and self-crossing checks.
    """
    measure = getattr(part, "route_outer_radius_async", None)
    if measure is None:
        return 0.0
    radius = await measure()
    if radius is None:
        raise RouteRefused("the profile's size could not be measured")
    return float(radius)


class _EndResolver:
    """Resolves the ends and 'through' entries of one route to end frames."""

    def __init__(self, factory, assembly, item, name, routed_names, problems):
        self.factory = factory
        self.assembly = assembly
        self.item = item
        self.name = name
        self.routed_names = routed_names
        self.problems = problems

    async def frame_async(self, entry, label: str, passed_through: bool = False):
        """('EndFrame', what the record says of it) for one end or 'through' entry."""
        lead = entry.get("lead", 0) or 0
        if not isinstance(lead, (int, float)) or isinstance(lead, bool) or lead < 0:
            raise RouteRefused(f"the 'lead' of {label} is not a length of 0 or more")

        sections = [section for section in ("connectPorts", "connect", "location") if section in entry]
        if len(sections) != 1:
            allowed = "'connectPorts' or 'connect'" if passed_through else "'connectPorts', 'connect' or 'location'"
            raise RouteRefused(f"{label} is one of {allowed}")

        if sections[0] == "location":
            if passed_through:
                raise RouteRefused(
                    f"{label} cannot be free: it is a port the cable passes through, so it is a 'connectPorts' or a "
                    "'connect'"
                )
            try:
                location = Location(entry["location"])
            except (TypeError, ValueError, IndexError):
                raise RouteRefused(f"the 'location' of {label} is not an OCCT location") from None
            frame = EndFrame.from_location(location, lead)
            return frame, {"free": True, **frame.as_dict()}

        spec = self.factory.connect_spec(entry)
        if passed_through and _gives_with(spec):
            raise RouteRefused(
                f"{label} gives 'with', and the cable has no end there: a 'through' entry names only the port it passes "
                "through"
            )
        target_name = spec.to_name
        if not isinstance(target_name, str) or not target_name:
            raise RouteRefused(f"{label} names no link to connect to ('name')")
        if NODE_SEPARATOR not in target_name and target_name in self.routed_names:
            raise RouteRefused(f"{label}: {connected_to_route(target_name)}")
        try:
            target = await resolve_target_async(self.factory.ctx, self.assembly, target_name)
        except RouteTargetError as error:
            raise RouteRefused(f"{label}: {error}") from None
        if target.child is not None and getattr(target.child, "route", None) is not None:
            raise RouteRefused(f"{label}: {connected_to_route(target_name)}")
        if spec.to_port is not None:
            try:
                await port_frame_async(self.factory.ctx, target, spec.to_port)
            except RouteTargetError as error:
                raise RouteRefused(f"{label}: {error}") from None

        source_port = None
        if not _gives_with(spec):
            # Connected as if by a port at the origin of the end frame (D1a).
            source_port = InterfacePort(END_FACE_PORT, None, {})
        elif spec.with_port is not None:
            ports = self.item.with_ports.get_ports() if self.item.with_ports is not None else {}
            if spec.with_port not in ports:
                raise RouteRefused(
                    "{} connects by the port '{}', which '{}' does not declare (it has: {})".format(
                        label, spec.with_port, self.item.name, ", ".join(sorted(ports)) or "none"
                    )
                )

        resolved = await self.factory.resolve_connection(
            self.item, self.name, spec, target.item, target.location, source_port=source_port
        )
        self.problems.extend(f"{label}: {problem}" for problem in resolved.joint_problems)
        frame = EndFrame.from_location(resolved.location, lead)
        how = ConnectHow(spec.section.get("how"), where=f"{self.factory.name}: route {self.name}, {label}")
        how.resolve(
            self.item,
            target.item,
            source_interface=resolved.source_iface_obj,
            target_interface=resolved.target_iface_obj,
            source_port=resolved.source_port,
            target_port=resolved.target_port,
        )
        self.problems.extend(f"{label}: {problem}" for problem in how.problems)
        record = {
            "name": target_name,
            "with": None if resolved.source_port is None or source_port is not None else resolved.source_port.name,
            "to": None if resolved.target_port is None else resolved.target_port.name,
            # Whether the joint says the cable shares space with the part it is
            # joined to there - pushed over a barb, gripped by a grommet - and
            # how deep: what the interference check allows for at this joint (D13).
            "overlaps": bool(how.snap_in or how.self_screw),
            "pushDistance": how.push_distance if how.push_distance_specified else None,
            **frame.as_dict(),
        }
        return frame, record
