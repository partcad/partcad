#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The steps the 'insertion' check asks the sandbox about, worked out from how an assembly is declared.

The sandbox knows paths, directions and distances, and nothing of stages, joints
or build order; this is where those become steps. Nothing here builds geometry:
it reads the assembly as it is instantiated, with the push distances the
connections derive from their items' sizes filled in.

Three kinds of step:

- **insert**: an item coming in along its connection's push direction, from
  outside everything placed before its stage began, to its seat. The item a
  list starts with is the fixture the rest hang from and is not swept; an item
  placed by coordinates has no direction to come in along, and is noted rather
  than checked. Stage-mates go in together, so they are not in each other's way.
- **tool**: the tool that drives a driven connection -- screwed, or a fastener
  cutting its own way in -- as a cylinder along the fastener's axis, from its
  back out past everything placed by the end of its stage but what it is driven
  into or onto.
- **travel**: what moves on a limited sliding joint -- the joint's child and what
  is connected to it -- swept from where it is assembled out to each end of its
  range, past everything else, so that where it is stopped is measured from
  where it is. A screw is swept for the distance it advances; a hinge is not
  checked yet.
"""

import math

from ...joint import PARAM_MOVE
from . import assembly_plan

# The joint kinds a travel step can be worked out for, as 'Joint.type' names them.
PRISMATIC = "prismatic"
SCREW = "screw"
REVOLUTE = "revolute"

# How far two rotations may differ, as the largest difference between where
# they turn the unit axes to, and still be the same rotation.
SAME_ROTATION = 1e-6


def unit(vector):
    if vector is None:
        return None
    vector = [float(c) for c in vector]
    length = math.sqrt(sum(c * c for c in vector))
    if length < 1e-12:
        return None
    return [c / length for c in vector]


def stage_runs(children):
    """[(first, last)] of each run of consecutive links put in at the same time.

    A run is a maximal sequence of one 'how.stage' label; a link with no label
    is a run of its own.
    """
    runs, index = [], 0
    while index < len(children):
        label = _stage(children[index])
        last = index
        if label is not None:
            while last + 1 < len(children) and _stage(children[last + 1]) == label:
                last += 1
        runs.append((index, last))
        index = last + 1
    return runs


def _stage(child):
    how = getattr(child, "how", None)
    return getattr(how, "stage", None) if how is not None else None


def driven(how) -> bool:
    """Whether a tool drives this connection: screwed in, turned in, or a fastener cutting its own way in."""
    if how is None:
        return False
    return (
        float(getattr(how, "thread_step", 0.0) or 0.0) > 0.0
        or float(getattr(how, "turn_torque_max", 0.0) or 0.0) > 0.0
        or bool(getattr(how, "self_screw", False))
    )


def threaded(how) -> bool:
    return how is not None and float(getattr(how, "thread_step", 0.0) or 0.0) > 0.0


def travel_direction(child):
    """The way 'child' goes in, in the frame of its own 'links:' list: its push direction, or its connection's."""
    how = getattr(child, "how", None)
    direction = getattr(how, "push_direction", None) if how is not None else None
    if direction is None:
        direction = (getattr(child, "connection", None) or {}).get("direction")
    return unit(direction)


class _Group:
    """One 'links:' list as the check reads it: its links, what each is called, and the path of each.

    'names' are what a connection names a link by; 'paths' address each link
    on its own, two links called the same told apart ('assembly_plan.unique_labels'),
    as the wrapper addresses the nodes of the tree it is handed.
    """

    def __init__(self, prefix, level, children):
        self.prefix = prefix
        self.children = children
        self.names = [assembly_plan.link_name(level, index, child) for index, child in enumerate(children)]
        self.paths = [assembly_plan.join(prefix, label) for label in assembly_plan.unique_labels(self.names)]

    def target(self, index):
        """The index of the link the one at 'index' is connected to, or None.

        The first link of the name, as the ASSY file resolves a 'connect:' to a
        name two links have (see 'AssemblyFactoryAssy.link_names').
        """
        connection = getattr(self.children[index], "connection", None) or {}
        name = connection.get("target")
        return next((position for position, other in enumerate(self.names) if other == name), None)


def _groups(assembly, prefix=""):
    """Each 'links:' list of 'assembly', as 'assembly_plan.groups' walks them, addressed link by link."""
    group = _Group(prefix, assembly, assembly_plan.children(assembly))
    yield group
    for index, child in enumerate(group.children):
        if assembly_plan.is_container(getattr(child, "item", None)):
            yield from _groups(child.item, group.paths[index])


def not_checked_by_coordinates(path):
    return "'%s' is placed by coordinates, so it has no direction to go in along: not checked" % path


async def plan_steps(ctx, assembly, config):
    """(steps, notes, excused, plan): what to ask the sandbox, what cannot be asked, and what is excused.

    'excused' is every pair a joint says shares space ('assembly_plan.plan'):
    never measured by any step. A step may carry pairs of its own besides
    ('excused' on the step): the thread a screw's insertion cuts through. A
    threaded insertion is marked so ('threaded'), because a screw driven
    through a clearance hole of what it connects to screws into whatever is
    behind it, which no declaration names (see 'wrapper_insertion').
    """
    await assembly.do_instantiate()
    resolve = getattr(assembly, "resolve_connect_metadata", None)
    if resolve is not None and ctx is not None:
        # Every derived 'pushDistance', which needs each item's size.
        await resolve(ctx)
    plan = await assembly_plan.plan(ctx, assembly)
    tools = bool(config.get("tools", True))
    steps, notes = [], []

    for group in _groups(assembly):
        prefix, children, paths = group.prefix, group.children, group.paths
        for first, last in stage_runs(children):
            before = paths[:first]
            by_end = paths[: last + 1]
            for index in range(max(first, 1), last + 1):
                child, path = children[index], paths[index]
                connection = getattr(child, "connection", None)
                if getattr(child, "located", False) or not connection:
                    notes.append(not_checked_by_coordinates(path))
                    continue
                direction = travel_direction(child)
                if direction is None:
                    notes.append("'%s' has no direction its connection says it goes in along: not checked" % path)
                    continue
                target_index = group.target(index)
                target = paths[target_index] if target_index is not None else connection.get("target")
                how = getattr(child, "how", None)
                step = {
                    "kind": "insert",
                    "item": path,
                    "frame": prefix,
                    "direction": direction,
                    "min_length": float(getattr(how, "push_distance", None) or 0.0),
                    "obstacles": list(before),
                    "target": target,
                }
                # The part that provides the port the item is driven into or
                # onto, and the one of the item's that meets it.
                pair = None
                if target_index is not None and (threaded(how) or driven(how)):
                    pair = [
                        await assembly_plan.port_owner(child.item, path, connection.get("with_port")),
                        await assembly_plan.port_owner(children[target_index].item, target, connection.get("to_port")),
                    ]
                if threaded(how):
                    step["threaded"] = True
                    if pair is not None:
                        step["excused"] = [pair]
                steps.append(step)
                if tools and driven(how):
                    # Where the item's own port is: a screw in a slot is
                    # wherever the connection's parameters put it along the
                    # slot, which the target port alone does not say.
                    point = connection.get("contact") or connection.get("point")
                    if point is None:
                        notes.append("where '%s' is driven is not known, so its tool was not checked" % path)
                        continue
                    tool = {
                        "kind": "tool",
                        "item": path,
                        "frame": prefix,
                        "point": [float(c) for c in point],
                        "direction": direction,
                        "obstacles": [other for other in by_end if other != path],
                    }
                    # What it is driven into or onto is not in its tool's way:
                    # a nut's socket goes over the bolt standing up through it,
                    # and a screw's driver stays above what it screws into.
                    if pair is not None:
                        tool["excused"] = [[path, pair[1]]]
                    steps.append(tool)

    if config.get("travel", True):
        steps += travel_steps(assembly, notes)

    excused = sorted([list(pair) for pair in plan.expected])
    return steps, notes, excused, plan


def subassemblies_to_take(plan):
    """The declared sub-assemblies whose own verdict the assembly takes: each object once, none bought whole.

    How a vendor put together what is bought whole is not this assembly's to
    judge; it is swept as one piece and not entered.
    """
    taken, found = set(), []
    for path, subassembly in plan.subassemblies:
        if id(subassembly) in taken or bought_whole(subassembly):
            continue
        taken.add(id(subassembly))
        found.append((path, subassembly))
    return found


def bought_whole(assembly) -> bool:
    """Whether 'assembly' is bought as it is: its own 'vendor' and 'sku' (see 'Assembly.is_declared_purchasable')."""
    declared = getattr(assembly, "is_declared_purchasable", None)
    return bool(declared()) if callable(declared) else False


def travel_steps(assembly, notes):
    """The travel steps of each joint whose motion is a limited straight slide; a note for every other."""
    steps = []
    for group in _groups(assembly):
        for index, child in enumerate(group.children):
            joint = getattr(child, "joint", None)
            composition = getattr(child, "composition", None)
            if joint is None or composition is None:
                continue
            path = group.paths[index]
            steps += travel_step(joint, composition, path, group.prefix, moving_set(group, index), notes)
    return steps


def moving_set(group, index):
    """The paths that move with the joint's child: it, and every later link connected to what moves."""
    moving = {index}
    for later in range(index + 1, len(group.children)):
        if group.target(later) in moving:
            moving.add(later)
    return [group.paths[position] for position in sorted(moving)]


def _same_rotation(one, other) -> bool:
    for axis in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
        a, b = one.rotate_vector(axis), other.rotate_vector(axis)
        if max(abs(a[k] - b[k]) for k in range(3)) > SAME_ROTATION:
            return False
    return True


def _poses(composition, index, coupled=True):
    """P(v): the child's placement in its list's frame with free step 'index' at v.

    With 'coupled', every free step that follows it is set too, as its coupling
    says ('ratio * v + offset'); without, they stay at their own values.
    """
    steps = composition.steps

    def at(value):
        values = {index: value}
        if coupled:
            for other_index, other in enumerate(steps):
                if getattr(other, "free", False) and other.follows is steps[index] and other.ratio is not None:
                    values[other_index] = other.ratio * value + (other.offset or 0.0)
        return composition.location(values)

    return at


def _declared_sign(slide) -> float:
    """-1 where the 'limits:' were written about an axis that runs the other way to the parameter, else 1.

    A target's parameters are read in the contact frame, whose Z is the target
    port's own Z reversed, so a press 'axis: [0, 0, -1]' with 'limits: {lower: 0,
    upper: 3}' is 'moveZ' from -3 to 0 (see 'joint._reversed'). What moves is
    said in the terms it was declared in.
    """
    sources = getattr(slide, "source", None) or []
    return -1.0 if sources and all(entry.get("reversed") for entry in sources) else 1.0


def travel_step(joint, composition, path, frame, moving, notes):
    """The travel steps for one joint -- from where it is assembled to each end of its range -- or a note."""
    try:
        kind = joint.type
    except Exception as e:  # pylint: disable=broad-except
        notes.append("'%s' moves on a joint that could not be classified, which is not checked: %s" % (path, e))
        return []
    steps = composition.steps
    free = [step for step in steps if getattr(step, "free", False)]
    slides = [step for step in free if step.kind == PARAM_MOVE]
    if kind == REVOLUTE:
        notes.append("'%s' turns on a hinge, which is not checked yet" % path)
        return []
    if kind not in (PRISMATIC, SCREW) or len(slides) != 1:
        notes.append("'%s' moves on a %s joint, which is not checked: only a straight slide is" % (path, kind))
        return []
    slide = slides[0]
    index = steps.index(slide)
    lower, upper = slide.lower, slide.upper
    if kind == SCREW and (lower is None or upper is None):
        turn = slide.follows
        if turn is not None and slide.ratio and turn.lower is not None and turn.upper is not None:
            ends = sorted(slide.ratio * value + (slide.offset or 0.0) for value in (turn.lower, turn.upper))
            lower, upper = ends
    if lower is None or upper is None:
        notes.append("'%s' slides without limits, so its travel is not checked" % path)
        return []
    if upper <= lower:
        return []

    # A screw's turn is left where it is: only its advance is swept, which
    # assumes what turns is round about its axis.
    at = _poses(composition, index, coupled=kind != SCREW)
    if not _same_rotation(at(lower), at(upper)):
        notes.append("'%s' does not move in a straight line between the ends of its range: not checked" % path)
        return []

    # Swept from where it is assembled -- or the nearer end, if that is outside
    # its range -- out to each end in turn, so that where it first runs into
    # something is measured from where it is.
    value = float(slide.value or 0.0)
    begin = min(max(value, lower), upper)
    assembled, start = composition.location(), at(begin)
    delta = (start * assembled.inverse()).as_packed()
    sign = _declared_sign(slide)
    declared = sorted([sign * lower, sign * upper])
    found = []
    for end in (upper, lower):
        vector = [at(end).translation[k] - start.translation[k] for k in range(3)]
        if math.sqrt(sum(c * c for c in vector)) < 1e-9:
            continue
        found.append(
            {
                "kind": "travel",
                "item": path,
                "frame": frame,
                "moving": list(moving),
                "start": delta,
                "vector": vector,
                "range": declared,
                # The joint's value where the sweep begins and where it ends,
                # in the declared terms: where it is stopped is read off these.
                "values": [sign * begin, sign * end],
                "obstacles": None,
                "joint": joint.name,
            }
        )
    return found
