#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import typing

from ...assembly import Assembly
from ..qualification import BasicQualification, Qualification

if typing.TYPE_CHECKING:
    from ...context import Context
    from ...shape import Shape


class ConnectivityTest(BasicQualification):
    """Fail an assembly whose parts are placed in ways that do not add up.

    Three things, all of which an assembly can do while building perfectly and
    rendering plausibly.

    **The same part twice in the same place.** A generator that runs a loop one
    time too many, or a hand-written ASSY with a copy-pasted node whose location
    was not changed, produces two items occupying one space. Nothing looks
    wrong: the second is exactly behind the first in every view.

    **Two items connected to one port.** A stud takes one brick and a bolt hole
    takes one bolt. Where the joint is one that is genuinely made more than once
    - a shaft carrying several parts along its length, a rail - the interface
    says so with 'multiConnect: true' and this passes it.

    **An item anchored to nothing.** Every item after the first has to be put
    somewhere relative to what is already there. One placed by 'location:' in an
    assembly that otherwise connects by interface is floating in the coordinate
    system rather than attached to the thing it belongs to: it will be in the
    right place only for as long as nothing it sits on moves. This is reported
    rather than assumed wrong - an assembly may legitimately place everything by
    coordinates - so it only applies once something in the assembly does connect.

    An assembly that says it is manufacturable is held to more than that: no
    item may be placed by 'location:' at all. Somebody has to physically make
    this one, and a coordinate does not tell them anything they can act on - it
    says where a part ends up, not what holds it there. Every item has to name
    what it is joined to, and the one item everything else hangs from is placed
    by being first rather than by saying where it is.

    Configured per assembly:

        assemblies:
          gearbox:
            qual:
              basic:
                connectivity:
                  allowDuplicates: false   # two items in one place
                  requireAnchored: true    # every item after the first connected
    """

    # 2: the same part in two groups is in two places when the groups are.
    VERSION = 2

    def __init__(self) -> None:
        super().__init__("connectivity")

    async def cache_key_suffix(self, ctx: "Context", shape: "Shape") -> str:
        return "boughtWhole=%s" % await self._bought_whole_key(shape)

    async def _bought_whole_key(self, shape: "Shape") -> str:
        """Which of the assemblies the verdict turns on are bought whole.

        The assembly itself, which is then not held to being anchored, and every
        assembly it places, which is then not looked inside. Bought whole is its
        'vendor' and 'sku', and neither is in shape.hash: without this a verdict
        reached before either was declared is read back after.
        """
        own = "1" if _bought_whole(shape) else "0"
        instantiate = getattr(shape, "do_instantiate", None)
        if instantiate is None:
            return own
        try:
            await instantiate()
        except Exception:  # pylint: disable=broad-except
            # 'test()' meets the same failure, says so, and keeps no verdict.
            return own
        placed = [
            "%d.%d" % (group, index)
            for group, children in enumerate(self._containers(shape))
            for index, child in enumerate(children)
            if isinstance(child.item, Assembly) and _bought_whole(child.item)
        ]
        return own + ("" if not placed else ":" + "|".join(placed))

    def inapplicable(self, shape: "Shape"):
        if not isinstance(shape, Assembly):
            return "only an assembly or a scene places items to be connected"
        return None

    async def test(self, tests_to_run: list[Qualification], ctx: "Context", shape, test_ctx: dict = {}) -> bool:
        reason = self.inapplicable(shape)
        if reason is not None:
            return self.not_applicable(shape, reason)

        config = self.params(shape)

        try:
            await shape.do_instantiate()
        except Exception as e:
            # Not a pass: reaching here means this check broke, and a check
            # that reports success because it fell over is worse than none.
            # An assembly that genuinely will not instantiate is failed by
            # 'cad', which runs whether this one does or not.
            test_ctx[self.NOT_CACHEABLE] = True
            return self.failed(shape, "the connectivity check could not be run: %s" % e)

        children = list(shape.connected_children())
        problems = []
        problems.extend(self._duplicates(shape, children, config))
        crowded, consulted_interfaces = await self._crowded_ports(ctx, children)
        problems.extend(crowded)
        problems.extend(self._unanchored(shape, config))

        if consulted_interfaces:
            # This verdict turned on an interface's 'multiConnect', which lives
            # in the interface's own configuration - not in shape.hash and not
            # among this shape's cache dependencies. Remembering the verdict
            # would survive that setting being changed, so it is not kept.
            test_ctx[self.NOT_CACHEABLE] = True

        if not problems:
            return self.passed(shape)
        for problem in problems:
            self.failed(shape, problem)
        return self.TEST_FAILED

    def _duplicates(self, shape, children, config):
        if config.get("allowDuplicates", False):
            return []
        seen = {}
        groups = _groups(shape)
        for child in children:
            item = getattr(child.item, "name", None)
            project = getattr(child.item, "project_name", None)
            location = child.location
            if item is None or location is None:
                continue
            if id(child) in groups:
                # Where it is said to be is within its group, and the group is somewhere too: two halves of one thing,
                # each a group turned its own way, are written alike and are in two places.
                location = groups[id(child)] * location
            key = (project, item, _packed(location))
            if key in seen:
                yield "'%s' and '%s' are the same part in the same place" % (seen[key], child.name)
                continue
            seen[key] = child.name

    async def _crowded_ports(self, ctx: "Context", children):
        """Two items connected to one port, unless the interface allows it.

        Returns '(problems, consulted)': a list rather than a generator because
        asking an interface whether it takes more than one item is awaited, and
        'consulted' because an answer that came from an interface depends on
        configuration this shape's cache key does not cover.
        """
        problems = []
        consulted = False
        taken = {}
        for child in children:
            connection = child.connection
            if not connection:
                continue
            target = connection.get("target")
            port = connection.get("to_port")
            interface = connection.get("to_interface")
            if target is None or (port is None and interface is None):
                continue
            # Where on the port: a connection's parameters can move what it
            # places along the port - a screw 1 in. and one 3-1/2 in. in from
            # the same edge - and two things in two places do not crowd it.
            key = (target, port, interface, _place(connection.get("contact")))
            if key not in taken:
                taken[key] = child.name
                continue
            consulted = True
            if await _allows_many(ctx, interface):
                continue
            where = port if port is not None else interface
            problems.append(
                "'%s' and '%s' are both connected to '%s' of '%s'" % (taken[key], child.name, where, target)
            )
        return problems, consulted

    def _containers(self, assembly: "Shape"):
        """Each group of items that were written as one 'links:' list.

        An ASSY file's top level 'links:' becomes a child assembly of the object
        the file defines, and so does every nested one, so the groups are the
        assembly's own children and then those of every assembly among them.

        A sub-assembly that is bought whole is not descended into: how its
        vendor put it together is not this assembly's to say, and it is placed
        and connected as one item (docs/design/cmf.md, section 8).
        """
        children = list(getattr(assembly, "children", []) or [])
        yield children
        for child in children:
            item = child.item
            if isinstance(item, Assembly) and not _bought_whole(item):
                yield from self._containers(item)

    def _unanchored(self, shape, config):
        """Items placed by coordinates where something has to hold them.

        Per group rather than per assembly, because the exemption is for the
        item the others hang from and every 'links:' list has one. Flattening
        the tree first would exempt the wrapper assembly that the file's top
        level becomes, and then report the item it wraps - which is the one
        thing that is allowed to be placed by coordinates.

        For an assembly that is to be manufactured, 'location:' is reported
        wherever it appears: see the class docstring. Otherwise it is only
        meaningful once something in the group does connect, since a group
        written entirely as coordinates is a legitimate way to write one.
        """
        if not config.get("requireAnchored", True):
            return
        # An assembly that is bought whole is made by its vendor, however its
        # file places what it holds: the coordinates there draw it, and nothing
        # here holds anything anywhere - so neither rule below is its to meet.
        if _bought_whole(shape):
            return
        if getattr(shape, "is_manufacturable", False):
            for children in self._containers(shape):
                for index, child in enumerate(children):
                    if getattr(child, "located", False):
                        yield (
                            "'%s' is placed by coordinates, which says where it ends up but not "
                            "what holds it there - an assembly that is to be made has to connect it" % child.name
                        )
                    elif index > 0 and not child.connection:
                        # Neither 'location:' nor 'connect:' at all, which the
                        # factory gives an identity placement and no connection.
                        # Saying nothing puts the item at the origin, which is a
                        # coordinate like any other - and the only one nobody
                        # chose.
                        yield (
                            "'%s' says neither where it goes nor what holds it - an assembly "
                            "that is to be made has to connect it" % child.name
                        )
            return
        for children in self._containers(shape):
            if len(children) < 2:
                continue
            if not any(child.connection for child in children):
                continue
            for child in children[1:]:
                if not child.connection:
                    yield (
                        "'%s' is placed by coordinates among items that connect, "
                        "so nothing holds it where it is" % child.name
                    )


def _bought_whole(assembly: "Shape") -> bool:
    """Whether 'assembly' is bought as it is (its own 'vendor' and 'sku'; see 'Assembly.is_declared_purchasable')."""
    declared = getattr(assembly, "is_declared_purchasable", None)
    return bool(declared()) if callable(declared) else False


def _groups(assembly, at=None):
    """Where the group each item was written in is, within the whole: by the 'id()' of the child, for those in a group.

    A group is a nested 'links:', which is an assembly of no package ('child' in its configuration). What another
    assembly places is that assembly's to check.
    """
    found = {}
    for child in getattr(assembly, "children", None) or []:
        if at is not None:
            found[id(child)] = at
        item = child.item
        if isinstance(item, Assembly) and item.config.get("child", False):
            here = at
            if child.location is not None:
                here = child.location if at is None else at * child.location
            found.update(_groups(item, here))
    return found


def _packed(location):
    """A location as a hashable key, rounded so that arithmetic noise in two
    placements that were meant to be the same does not hide that they are."""
    try:
        translation, axis, angle = location.as_packed()
        return (
            tuple(round(float(v), 6) for v in translation),
            tuple(round(float(v), 6) for v in axis),
            round(float(angle), 6),
        )
    except Exception:
        return repr(location)


async def _allows_many(ctx: typing.Optional["Context"], interface_spec):
    """Whether this interface says one instance of it may take several items."""
    if ctx is None or not interface_spec:
        return False
    try:
        interface = ctx.get_interface(interface_spec)
    except Exception:
        return False
    if interface is None:
        return False
    try:
        return bool(interface.get_multi_connect())
    except Exception:
        return False


def _place(point):
    """A point as a key, to a micrometre: None for a connection that recorded none."""
    if point is None:
        return None
    return tuple(round(float(value), 3) + 0.0 for value in point)
