#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How an assembly is put together, as the topology checks read it: its 'links:' lists, the paths their items
are named by, the sub-assemblies that answer for themselves, and the pairs its joints say share space.

The rules here are shared by every check that looks at an assembly item by item -- 'interference', which asks
whether two items overlap where they end up, and 'insertion', which asks whether each can get there -- because a
rule with a copy per check is a rule whose copies come to disagree about which two items a joint excuses. The
paths built here name the nodes of the tree the sandbox is handed exactly as the wrappers name them
('assembly_tree' on that side), and 'within' is repeated there; a test holds the two copies to each other.
"""

from partcad_utils import assy_filter

from ...assembly import Assembly


class Plan:
    """What an assembly's joints say about the overlaps inside it, and what it leaves to others.

    'expected' holds pairs of subtrees - a part, or a whole sub-assembly - by
    their path from the assembly being checked, exactly as the interference
    wrapper names the nodes of the tree it is handed. A pair is kept as the
    joint declared it rather than expanded into every pair of parts under the
    two: it is cheaper to carry, and it is what says which joint excused an
    overlap.

    'opaque' holds the declared sub-assemblies under it, by path. Each is an
    object with a verdict of its own - its own 'interference' test, cached
    against its own hash - which the assembly takes rather than repeats, so
    only what crosses the boundary of one is looked at here. 'subassemblies'
    is the same, with the objects, for taking those verdicts.

    'problems' are declarations that cannot be honoured: an 'interferes:'
    naming something that is not a named link where it is written.

    'misdeclared' are declarations that are honoured and should not be
    written: an 'interferes:' naming the very link its connection is to,
    which says of the joint's own two ends what 'interferes' says of the
    links beyond them. Warned about, not failed, until the packages that
    write it have moved off it.
    """

    def __init__(self):
        self.expected = set()
        self.opaque = []
        self.subassemblies = []
        self.problems = []
        self.misdeclared = []


def children(assembly):
    return list(getattr(assembly, "children", None) or [])


def is_assembly(item):
    return isinstance(item, Assembly)


def is_container(item):
    """A 'links:' list written inside an ASSY file: part of the assembly that holds it."""
    return is_assembly(item) and bool((getattr(item, "config", None) or {}).get("child", False))


def link_name(node, index, child):
    """What 'node' addresses its child at 'index' by.

    'Assembly.link_name' where there is one, which is the one definition of it
    and is what the geometry is labelled with ('Assembly._child_name_label') -
    so a path built here names the same nodes as the tree the overlaps are
    reported against. A tree handed to this check that is not an 'Assembly'
    answers the same question the same way, by the same rule.
    """
    own = getattr(node, "link_name", None)
    if own is not None:
        return own(index)
    return child.name if child.name is not None else assy_filter.synthetic_link_name(index)


def join(prefix, label):
    return "%s/%s" % (prefix, label) if prefix else label


# What tells apart the links of one list that are called the same -- the same
# part placed four times with no 'name:' -- where each has to be addressed on
# its own: 'screw~2' is the second link of its list called 'screw'.
REPEATED = "%s~%d"


def unique_labels(labels):
    """Each label of one list, the ones that repeat told apart by which of them it is.

    A label that occurs once is left as it is. Repeated in
    'wrappers/assembly_tree.py', which names the nodes of the tree the sandbox
    is handed the same way when asked to, and held equal to it by a test.
    """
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


def groups(assembly, prefix=""):
    """Each 'links:' list of 'assembly' as '(prefix, level, children)', in the order they are written.

    The assembly's own children first, then every nested 'links:' list among
    them, each with the path of the container that holds it ('' at the top).
    A declared sub-assembly is not entered: it is one item of the list that
    places it, and what is inside it is its own to answer for. The same walk
    'plan' makes, for a check that reads the lists in order -- the order a list
    is written in is the order it is built in.
    """
    links = children(assembly)
    yield prefix, assembly, links
    for index, child in enumerate(links):
        item = getattr(child, "item", None)
        if is_container(item):
            yield from groups(item, join(prefix, link_name(assembly, index, child)))


def named_links(assembly, prefix, address="", found=None):
    """{address: path} of every link an 'interferes:' written in 'assembly' can name.

    Addressed exactly as 'map:' addresses nodes (see 'assembly_ports.node_index'):
    by the path of link names that reaches it, 'container/name' for one inside a
    container. Every link has a name (see 'Assembly.link_name'), so every one of
    them can be named -- including a 'links:' container that gave itself none,
    which is 'link#2' and is a level of the path like any other.

    A declared sub-assembly is the one thing addressable as a whole and never
    reached into: to excuse an overlap with something inside one, name the
    sub-assembly. The address and the path differ only by 'prefix', which is
    what the connection is written relative to.
    """
    found = {} if found is None else found
    for index, child in enumerate(children(assembly)):
        label = link_name(assembly, index, child)
        path = join(prefix, label)
        child_address = join(address, label)
        found.setdefault(child_address, path)
        if is_container(getattr(child, "item", None)):
            named_links(child.item, path, child_address, found)
    return found


def _addressed(assembly, address):
    """The child item at 'address' in 'assembly' and its path under it, or None."""
    for found_address, path in named_links(assembly, "").items():
        if found_address == address:
            item = _item_at(assembly, path)
            return (item, path) if item is not None else None
    return None


def _item_at(assembly, path):
    """The item the child at 'path' (built from labels) holds."""
    node = assembly
    item = None
    remaining = path
    while remaining:
        for index, child in enumerate(children(node)):
            label = link_name(node, index, child)
            if remaining == label or remaining.startswith(label + "/"):
                item = getattr(child, "item", None)
                remaining = remaining[len(label) + 1 :]
                node = item
                break
        else:
            return None
    return item


async def port_owner(item, path, port):
    """The part that provides 'port' of the item at 'path', as a path under the assembly being checked.

    A part provides its own ports. An assembly provides the ones its 'map:'
    externalizes, and each of those names a node of it and a port or interface
    instance of that node - which is followed, level by level, to the part at
    the end of the chain. A mapped instance's ports are named after the map
    entry ('<entry>-<port of the interface>'), so the entry and the inner port
    are both read off the name.

    Where the chain cannot be followed - a port the assembly declares itself
    rather than maps - the assembly as a whole is the answer: correct, if less
    precise.
    """
    if not is_assembly(item) or not port:
        return path
    best = None
    for key, spec in ((item.config or {}).get("map") or {}).items():
        if not isinstance(spec, (list, tuple)) or not spec:
            continue
        if len(spec) == 2 and port == key:
            best = (key, spec[0], spec[1])
            break
        if len(spec) == 3 and port.startswith(key + "-") and (best is None or len(key) > len(best[0])):
            best = (key, spec[0], spec[2] + port[len(key) :])
    if best is None:
        return path
    instantiate = getattr(item, "do_instantiate", None)
    if instantiate is not None:
        await instantiate()
    found = _addressed(item, best[1])
    if found is None:
        return path
    node_item, node_path = found
    return await port_owner(node_item, join(path, node_path), best[2])


async def joint_overlaps(ctx, child, connection):
    """Whether the joint itself says its two items share space where they meet.

    'how' is the connection's resolved one: what its own 'how' says, and what
    the mating, the interfaces and the two ports that meet said where it does
    not ('ConnectHow.resolve'). The ports are the only ones of those a
    connection naming ports alone knows, so a port's 'selfScrew' reaches here
    through it and nowhere else.
    """
    how = getattr(child, "how", None)
    if how is not None and (getattr(how, "self_screw", False) or getattr(how, "snap_in", False)):
        return True
    if how is not None and (getattr(how, "push_force_min", None) or 0) > 0 and pressed_into(connection) > PRESSED:
        return True
    for key in ("with_interface", "to_interface"):
        if await _cuts_its_own_thread(ctx, connection.get(key)):
            return True
    return False


async def plan(ctx, shape):
    """What 'shape''s joints expect to overlap, and which sub-assemblies answer for themselves.

    Read at every level the assembly's own ASSY file writes - the file's links
    and every 'links:' list nested in it, named or not - because that is where
    the joints are, and each is resolved where it is written: its two ends are
    siblings there. A declared sub-assembly is not descended into; it is where
    its own joints are read, by its own check.

    Four ways a joint says its items overlap, none a property of the assembly:
    an interface or a port that cuts its own way in wherever it is used, a
    connection that says this joint cuts a thread or snaps past a feature
    ('how', which also carries what the mating and the ports said), and a
    connection that names the further links the same act of joining drives
    through ('interferes:'). The first three are about the two ends, and are
    resolved through any 'map:' to the parts that provide the joined ports.
    The last names links - parts or assemblies, by name - and is kept as the
    pair of subtrees it names.
    """
    found = Plan()
    instantiate = getattr(shape, "do_instantiate", None)
    if instantiate is not None:
        # The children, and the connections on them, exist only once the
        # assembly has been instantiated.
        await instantiate()
    for prefix, level, links in groups(shape):
        await _plan_level(ctx, level, prefix, links, found)
    return found


async def _plan_level(ctx, level, prefix, links, found):
    paths = {}
    for index, child in enumerate(links):
        path = join(prefix, link_name(level, index, child))
        paths[id(child)] = path
        item = getattr(child, "item", None)
        if is_assembly(item) and not is_container(item):
            found.opaque.append(path)
            found.subassemblies.append((path, item))

    siblings = {link_name(level, index, child): child for index, child in enumerate(links)}
    named = None
    for child in links:
        connection = getattr(child, "connection", None)
        if not connection:
            continue
        here = paths[id(child)]
        target = siblings.get(connection.get("target"))
        if target is not None and await joint_overlaps(ctx, child, connection):
            found.expected.add(
                (
                    await port_owner(getattr(child, "item", None), here, connection.get("with_port")),
                    await port_owner(getattr(target, "item", None), paths[id(target)], connection.get("to_port")),
                )
            )
        for name in connection.get("interferes") or []:
            if named is None:
                named = named_links(level, prefix)
            other = named.get(name)
            if other is None:
                found.problems.append(
                    "'%s' names '%s' in 'interferes:', which is not a link%s"
                    % (here, name, " of '%s'" % prefix if prefix else "")
                )
                continue
            if target is not None and other == paths[id(target)]:
                # The link this one is connected to: the two ends of the joint
                # itself. 'interferes' is for the third parties the joining
                # drives into, and an overlap of the joint's own ends is the
                # joint's to say - a 'selfScrew' or 'snapIn' of the
                # interfaces, their mating, the ports or this 'how', or a
                # 'pushForceMin' in this 'how' with a negative 'moveZ' - or a
                # sign the two are drawn wrong. Honoured still, as packages in
                # the index write it, and said, so that they can move off it
                # before it stops being honoured.
                found.misdeclared.append(
                    "'%s' names '%s' in 'interferes:', the link it is connected to: 'interferes' names the"
                    " further links the joining drives into, and an overlap of the joint's own two ends is the"
                    " joint's to say ('selfScrew' or 'snapIn' on an interface, the mating, a port or 'how', or a"
                    " 'pushForceMin' in 'how' with a negative 'moveZ') -- or the two are drawn overlapping where"
                    " they should not; this will fail in a later release" % (here, name)
                )
            found.expected.add((here, other))


# How far past where their ports meet, in mm, a pressed joint has to put its two
# ends into each other to say they share space: anything less is the arithmetic
# of placing one on the other.
PRESSED = 1e-6


def pressed_into(connection) -> float:
    """How far, in mm, the connection put the item into its target past where their two ports meet.

    Read off where the item's port ended up ('contact', once 'toParams' and
    'withParams' moved it) against the target's port ('point'), along the
    target port's +Z ('direction'), which points into the target. Every port
    faces into its part, so a negative 'moveZ' - an overlap - comes out
    positive here, and a positive one - a gap - negative, whether an
    interface's parameter or 'connectPorts' moved it. Nought where the
    connection recorded no such place.
    """
    point, direction, contact = (connection.get(key) for key in ("point", "direction", "contact"))
    if not (point and direction and contact):
        return 0.0
    return sum((c - p) * d for c, p, d in zip(contact, point, direction))


async def _cuts_its_own_thread(ctx, interface_spec):
    if not interface_spec:
        return False
    try:
        interface = ctx.get_interface(interface_spec)
    except Exception:
        return False
    if interface is None:
        return False
    try:
        return bool(interface.get_self_screw())
    except Exception:
        return False


def is_expected(overlap, expected):
    """Whether this overlap lies between two subtrees a joint says share space."""
    a, b = overlap["a"], overlap["b"]
    for x, y in expected:
        if (within(a, x) and within(b, y)) or (within(a, y) and within(b, x)):
            return True
    return False


def within(path, root):
    """Whether 'path' is 'root' or anything under it - the one rule pairs are named by.

    Repeated in 'wrappers/assembly_tree.py', which runs where PartCAD cannot be
    imported; a test holds the two to each other. Paths are exact, from the
    assembly being checked down, so 'battery' covers 'battery/pin-1' and never
    'spare-battery' or 'tub/battery'.
    """
    return path == root or path.startswith(root + "/")
