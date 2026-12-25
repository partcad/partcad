#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The mechanism a STEP file states, laid out as PartCAD's joints.

AP242 says how an assembly moves in the terms of ISO 10303-105 (see
'wrappers/step_kinematics.py', which reads them out of the file): the parts are
grouped into **links**, each one rigid body, and **pairs** join two links each,
a pair being a frame on either link and a kind of motion between the two
frames. PartCAD says the same with joints, and it says it in two places: in the
``.assy`` that 'pc import assembly' writes (see
'actions/assembly/import_mechanism.py'), and in the tree a ``type: step``
assembly is built into every time it is used (see 'assembly_factory_step.py').
This is what the two share -- everything but the writing:

  * which parts each link holds, and what no link holds (``Layout.trees``,
    ``Layout.unclaimed``);
  * the joints, as a tree from the ground: each link placed once, against one
    already placed (``Layout.order``). A pair that would close a loop is
    reported and left out. A link that no pair leads to from the ground is
    welded to the link holding the sub-assembly it is in -- a bracket's own
    mechanism, whose bolts slide, moves with the arm the bracket is on -- or,
    where nothing holds it, to the ground;
  * for every joint, its frame on each link and its freedoms (``Joint``): their
    order, the range of each, and the value each has as the file draws it.

The **values** are worked out from the two frames, not read off the file's
state: a file states one pose at most per state, may state several, and its
frames say where the pair is drawn whether or not it states any. Every link is
then placed where the file draws it, and a file whose state or frames disagree
with their own pair still comes in looking as it did, with a warning.

The **order** of a joint's freedoms is the one PartCAD's 'motion:' implies for
its kind (see 'partcad.motion'), unless the file bounds them one by one: Part
105 states a range against its own parameterisation of the pair -- a spherical
pair's yaw, pitch and roll -- and only that order keeps the range what it is.
Joined the other way round, from the second link to the first, a pair's
freedoms come in the reverse order, their values and ranges negated; a
universal joint keeps its order instead, about a contact frame whose Z and X
are swapped (``SWAP_Z_AND_X``).

Lengths are millimetres and angles degrees. Nothing here imports OCP.
"""

import math
from dataclasses import dataclass, field
from typing import Optional

from .geom import Location

# How far two frames may disagree and still be one: lengths in mm, angles in degrees.
TOLERANCE_MM = 1e-4
TOLERANCE_DEG = 1e-4

TURN = "turn"
MOVE = "move"

AXES = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0)}

# The two axes across each, in cyclic order: what a planar joint moves along.
ACROSS = {"X": ("Y", "Z"), "Y": ("Z", "X"), "Z": ("X", "Y")}

# A universal joint turns about Z and then about X. Joined the other way round,
# from the second link to the first, it turns about X and then about Z, and that
# is the same joint in a contact frame whose Z and X are the pair frame's X and
# Z: this half turn.
SWAP_Z_AND_X = Location([[0.0, 0.0, 0.0], [1.0, 0.0, 1.0], 180.0])

# The kinds whose freedoms commute: one turn and one move about one line. Their
# order says nothing, and neither does which way round they are joined.
COMMUTING = ("revolute", "prismatic", "cylindrical", "screw")

# The kinds a 'motion:' bounds with its own 'limits', and which freedom it bounds.
LIMITED = {"revolute": TURN, "prismatic": MOVE, "screw": TURN}


@dataclass
class Freedom:
    """One degree of freedom of a joint, in the joint's contact frame.

    'name' is the predefined parameter it is ('turnZ', 'moveX', ...): its kind
    and its axis. 'lower'/'upper' bound it (None where it is open), 'value' is
    where the file draws it, and 'follows'/'ratio' tie it to another freedom of
    the same joint, as a screw's move follows its turn: ``value = ratio *
    that``, millimetres per degree.
    """

    name: str
    lower: Optional[float] = None
    upper: Optional[float] = None
    value: float = 0.0
    follows: Optional[int] = None
    ratio: Optional[float] = None

    @property
    def kind(self):
        return TURN if self.name.startswith(TURN) else MOVE

    @property
    def axis(self):
        return AXES[self.name[-1]]

    @property
    def bounded(self):
        return self.lower is not None or self.upper is not None


@dataclass
class Joint:
    """A pair, as the joint that places its 'child' link against its 'parent'.

    'contact' is the frame the freedoms act in, and 'plug' the same frame on the
    child as the file draws it: 'contact' times the freedoms at their values.
    Both are in the file's coordinates, which are the coordinates of every link
    (a link holds its parts where the file draws them). 'kind' is PartCAD's
    kind of joint -- 'fixed' for a pair that keeps nothing free -- and 'axis'
    the axis it is about, in the contact frame; 'implied' says whether the
    freedoms are those 'motion: <kind>' implies, in its order. 'thread' is how
    far a screw advances per turn, in mm.
    """

    pair: dict
    parent: str
    child: str
    kind: str
    contact: Location
    plug: Location
    freedoms: list = field(default_factory=list)
    implied: bool = True
    axis: str = "Z"
    thread: Optional[float] = None
    reverse: bool = False

    @property
    def name(self):
        return self.pair["name"]


@dataclass
class Weld:
    """A link no pair places, held rigidly by another: 'frame' is where, in the file's coordinates."""

    parent: str
    child: str
    frame: Location


@dataclass
class Layout:
    """A mechanism, laid out on the tree of the assembly that states it.

    'trees' maps each link to its own tree -- the reader's nodes, pruned to the
    parts it holds -- and 'unclaimed' is the tree of what no link holds (None
    when every part is in a link). 'order' places every link once, parents
    before children: ``(link, how)``, 'how' being the 'Joint' that places it,
    a 'Weld' to another link, or None for one held where the file draws it --
    the ground, and whatever nothing leads to. 'states' are the poses the file
    names (see 'step_kinematics'), and 'warnings' what could not be carried.
    """

    name: Optional[str] = None
    trees: dict = field(default_factory=dict)
    unclaimed: Optional[dict] = None
    order: list = field(default_factory=list)
    states: list = field(default_factory=list)
    pose_warning: Optional[str] = None
    warnings: list = field(default_factory=list)

    @property
    def joints(self):
        return [how for _, how in self.order if isinstance(how, Joint)]


def layout(root, mechanism) -> Layout:
    """The links, the joints and the welds a mechanism is laid out as, on the tree read with it.

    'root' is the tree 'wrapper_import_assy' returned, its nodes stating the
    occurrence that placed them; 'mechanism' what it made of the file's
    kinematics ('wrapper_import_assy.place_mechanism'). A layout with no trees
    has nothing to make, and its warnings say why.
    """
    result = Layout(
        name=mechanism.get("name"),
        states=list(mechanism.get("states") or []),
        warnings=list(mechanism.get("warnings") or []),
    )
    links = {link["name"]: link for link in mechanism.get("links") or []}
    if not links or not mechanism.get("pairs"):
        return result

    owner = {}
    for link in links.values():
        for occurrence in link["occurrences"]:
            owner[occurrence] = link["name"]
    whole = next((link["name"] for link in links.values() if link.get("root")), None)

    # Which link each part is in, and which link holds the node each link is
    # found in: what a link no pair places is welded to.
    assigned = {}
    enclosing = {}

    def assign(node, current):
        claimed = owner.get(node.get("occurrence"))
        if claimed is not None and claimed != current:
            enclosing.setdefault(claimed, current)
            current = claimed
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

    for name in links:
        tree = prune(root, name)
        if tree is None:
            result.warnings.append("The link '%s' holds no part of the assembly, and is left out" % name)
            continue
        result.trees[name] = tree
    if not result.trees:
        return Layout(name=result.name, warnings=result.warnings)
    result.unclaimed = prune(root, None)
    trees = result.trees

    pairs = [pair for pair in mechanism["pairs"] if _joins(pair, trees, result.warnings)]
    base = mechanism.get("base")
    if base not in trees:
        base = whole if whole in trees else (pairs[0]["link1"] if pairs else next(iter(trees)))

    placed = set()
    used = set()

    def holder_of(name):
        """The nearest link around 'name' that is laid out: one holding no part is passed through."""
        holder, seen = enclosing.get(name), {name}
        while holder is not None and holder not in trees and holder not in seen:
            seen.add(holder)
            holder = enclosing.get(holder)
        return holder if holder in trees else None

    def place_from(start, how):
        """Place 'start', and then every link pairs lead to from it, breadth first."""
        placed.add(start)
        result.order.append((start, how))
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
                result.order.append((other, _joint(pair, current, links, result.warnings)))
                queue.append(other)

    place_from(base, None)
    # What no pair leads to from the ground: a mechanism of its own, as a
    # sub-assembly states one. Started from the first link of its first pair,
    # which Part 105 has as the one nearer its ground, and welded to the link
    # holding the node it is found in, once that one is placed.
    while len(placed) < len(trees):
        rest = [name for name in trees if name not in placed]
        starts = [pair["link1"] for pair in pairs if pair["link1"] in rest] + rest
        for start in starts:
            holder = holder_of(start)
            if holder in placed:
                break
        else:
            # Held where the file draws it: a component in no link, before one
            # whose link is still to be placed -- which may be what this one
            # places, and is welded to once it is.
            free = [name for name in starts if holder_of(name) is None]
            start, holder = (free or starts)[0], None
        if holder is None or holder not in placed:
            result.warnings.append(
                "The link '%s' is joined to nothing that leads to the ground '%s', and is in no link: it is held "
                "where the file draws it" % (start, base)
            )
            place_from(start, None)
        else:
            place_from(start, Weld(holder, start, Location(links[start]["frame"])))

    for index, pair in enumerate(pairs):
        if index not in used:
            result.warnings.append(
                "The pair '%s' closes a loop: PartCAD places each link once, against one already placed, so it is "
                "left out" % pair["name"]
            )
    if len(result.states) > 1:
        # Kept apart as well as said, for a reader that can do something with
        # the poses: a 'type: step' assembly is built in one when asked (see
        # 'pose'), and says so instead.
        result.pose_warning = (
            "The file names %d poses (%s): each joint starts where the file draws it, and the poses are not kept"
            % (len(result.states), ", ".join("'%s'" % state["name"] for state in result.states))
        )
        result.warnings.append(result.pose_warning)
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


# -- one joint -----------------------------------------------------------------


def implied(kind, axis="Z"):
    """The freedoms 'motion: <kind>' implies about 'axis', by name, in its order (see 'Motion.implied')."""
    turn, move = "turn" + axis, "move" + axis
    u, v = ACROSS[axis]
    return {
        "revolute": [turn],
        "prismatic": [move],
        "cylindrical": [turn, move],
        "screw": [turn, move],
        "universal": [turn, "turn" + ("Y" if axis == "X" else "X")],
        "ball": ["turnX", "turnY", "turnZ"],
        "planar": ["move" + u, "move" + v, turn],
        "floating": ["moveX", "moveY", "moveZ", "turnX", "turnY", "turnZ"],
    }.get(kind, [])


def stated(kind, axis="Z"):
    """The freedoms of a pair of 'kind', in the order Part 105 parameterises it.

    A spherical pair's range is its yaw, pitch and roll: a turn about Z, then
    about the Y that leaves, then about the X. Every other kind is parameterised
    in the order PartCAD implies it in.
    """
    if kind == "ball":
        return ["turnZ", "turnY", "turnX"]
    return implied(kind, axis)


def _joint(pair, parent, links, warnings) -> Joint:
    """The joint a pair is, placing the link it joins to 'parent'."""
    reverse = pair["link2"] == parent
    child = pair["link1"] if reverse else pair["link2"]
    frame1 = Location(links[pair["link1"]]["frame"]) * Location(pair["frame1"])
    frame2 = Location(links[pair["link2"]]["frame"]) * Location(pair["frame2"])
    contact, drawn = (frame2, frame1) if reverse else (frame1, frame2)
    kind = pair["kind"] or "fixed"
    axis = _axis_name(pair.get("axis"))

    joint = Joint(pair, parent, child, kind, contact, contact, axis=axis, reverse=reverse)
    if kind == "fixed":
        _check(pair, contact.inverse() * drawn, Location(), warnings)
        return joint

    # Each freedom's (lower, upper).
    ranges: dict[str, tuple[Optional[float], Optional[float]]] = {
        name: tuple(bound) for name, bound in (pair.get("ranges") or {}).items()
    }
    if kind in LIMITED:
        # The one range of a joint of one freedom -- a screw's is its turn's,
        # which its move follows.
        ranges = {LIMITED[kind] + axis: tuple(pair["limits"])} if pair.get("limits") else {}
    if reverse:
        ranges = {name: _negated(bound) for name, bound in ranges.items()}

    names = implied(kind, axis)
    if kind == "universal" and reverse:
        # The second link's turn about X is the first's about Z, in a contact
        # frame whose Z and X are swapped.
        contact = contact * SWAP_Z_AND_X
        drawn = drawn * SWAP_Z_AND_X
        ranges = {{"turnX": "turnZ", "turnZ": "turnX"}.get(name, name): bound for name, bound in ranges.items()}
    elif ranges and kind not in COMMUTING and kind != "universal":
        # Bounded one by one: in the order the file's ranges are stated against.
        names = stated(kind, axis)
        if reverse:
            names = list(reversed(names))
    joint.contact = contact
    joint.implied = names == implied(kind, axis)

    freedoms = [Freedom(name, *ranges.get(name, (None, None))) for name in names]
    if kind == "screw":
        freedoms[1].follows, freedoms[1].ratio = 0, pair["pitch"] / 360.0
        joint.thread = pair["pitch"]
    delta = contact.inverse() * drawn
    values = decompose(delta, freedoms)
    if values is None:
        warnings.append(
            "The file draws the pair '%s' where its freedoms cannot be worked out from its two frames: it starts "
            "at its zero" % pair["name"]
        )
        values = [0.0] * len(freedoms)
    values = _whole_turns(delta, freedoms, values)
    for freedom, value in zip(freedoms, values):
        freedom.value = value
    moved = motion(freedoms)
    _check(pair, delta, moved, warnings)
    joint.plug = contact * moved
    joint.freedoms = freedoms

    for freedom in freedoms:
        tolerance = TOLERANCE_DEG if freedom.kind == TURN else TOLERANCE_MM
        if (freedom.lower is not None and freedom.value < freedom.lower - tolerance) or (
            freedom.upper is not None and freedom.value > freedom.upper + tolerance
        ):
            warnings.append(
                "The file draws the pair '%s' at %s = %g, outside its own range [%s, %s]"
                % (pair["name"], freedom.name, freedom.value, _shown(freedom.lower, "-"), _shown(freedom.upper, ""))
            )
    # What the file's one state says, where it says it of the freedoms as the
    # joint has them: in the file's order, or that order reversed.
    order = stated(kind, axis) if any(f.bounded for f in freedoms) else names
    if kind in COMMUTING or names in (order, list(reversed(order))):
        sign = -1.0 if reverse else 1.0
        swap = {"turnX": "turnZ", "turnZ": "turnX"} if kind == "universal" and reverse else {}
        for name, value in (pair.get("value") or {}).items():
            name = swap.get(name, name)
            mine = next((f for f in freedoms if f.name == name), None)
            if mine is not None and abs(sign * value - mine.value) > max(TOLERANCE_MM, TOLERANCE_DEG):
                warnings.append(
                    "The file's state puts the pair '%s' at %s = %g, and draws it at %g; it is placed as drawn"
                    % (pair["name"], name, sign * value, mine.value)
                )
    return joint


def _whole_turns(delta, freedoms, values):
    """Of the values a whole turn apart that place 'delta' alike, the ones the joint is drawn at.

    A turn is solved for between -180 and 180 degrees, and adding a whole turn
    to it places nothing differently -- but for a turn a move follows, as a
    screw's does, it moves the follower a whole pitch: the move along its axis
    says how many turns the file draws. A turn nothing follows starts in its
    range, where a whole number of turns puts it there: a pair drawn at 270
    degrees, free from 240 to 300, is drawn there and not at -90.
    """
    values = list(values)
    followers = {freedom.follows: i for i, freedom in enumerate(freedoms) if freedom.follows is not None}
    for i, freedom in enumerate(freedoms):
        if freedom.kind != TURN or freedom.follows is not None:
            continue
        follower = followers.get(i)
        if follower is None:
            values[i] = _into_range(values[i], freedom.lower, freedom.upper)
            continue
        ratio = freedoms[follower].ratio or 0.0
        if freedoms[follower].kind != MOVE or abs(ratio) < 1e-12:
            continue
        along = motion(freedoms[:follower], values[:follower]).rotate_vector(freedoms[follower].axis)
        drawn = sum(t * a for t, a in zip(delta.translation, along))
        turns = round((drawn / ratio - values[i]) / 360.0)
        if turns:
            values[i] += 360.0 * turns
            values[follower] = ratio * values[i]
    return values


def _into_range(value, lower, upper):
    """'value', a whole number of turns away, in [lower, upper] where that can be; 'value' where it cannot."""
    if (lower is None and upper is None) or _within(value, lower, upper):
        return value
    if lower is not None:
        candidate = value + 360.0 * math.ceil((lower - TOLERANCE_DEG - value) / 360.0)
    else:
        candidate = value + 360.0 * math.floor((upper + TOLERANCE_DEG - value) / 360.0)
    return candidate if _within(candidate, lower, upper) else value


def _within(value, lower, upper):
    """Whether the angle 'value' is in [lower, upper], either of them None for no bound, to 'TOLERANCE_DEG'."""
    return (lower is None or value >= lower - TOLERANCE_DEG) and (upper is None or value <= upper + TOLERANCE_DEG)


def _axis_name(axis):
    if not axis:
        return "Z"
    for name, vector in AXES.items():
        if all(abs(a - b) < 1e-9 for a, b in zip(axis, vector)):
            return name
    return "Z"


def _negated(bound):
    lower, upper = bound
    return (None if upper is None else -upper), (None if lower is None else -lower)


def _shown(value, sign):
    return "%sinf" % sign if value is None else "%g" % value


# -- the values the file draws a joint at --------------------------------------


def step(freedom, value) -> Location:
    """One freedom at 'value', as a placement."""
    axis = freedom.axis
    if freedom.kind == TURN:
        return Location([[0.0, 0.0, 0.0], list(axis), value])
    return Location([[a * value for a in axis], [0.0, 0.0, 1.0], 0.0])


def motion(freedoms, values=None) -> Location:
    """The placement the freedoms make, one after another, at 'values' (theirs, if none are given)."""
    result = Location()
    for index, freedom in enumerate(freedoms):
        result = result * step(freedom, freedom.value if values is None else values[index])
    return result


def decompose(delta, freedoms):
    """The values at which the freedoms, one after another, come nearest to placing 'delta'; None if they cannot.

    The turns are solved for first -- a move turns nothing -- each about its
    axis in the frame the turns before it leave; then the moves, each along its
    axis as those turns leave it. A freedom that follows another follows it.
    Of the two sets of turns that make most rotations, the one whose turns are
    in their ranges is taken, and of two that both are, or neither, the one
    nearer nought; every angle between -180 and 180.
    """
    rotation = Location([[-t for t in delta.translation], [0.0, 0.0, 1.0], 0.0]) * delta
    turns = [i for i, f in enumerate(freedoms) if f.kind == TURN and f.follows is None]
    moves = [i for i, f in enumerate(freedoms) if f.kind == MOVE and f.follows is None]
    values = [0.0] * len(freedoms)

    axes = [freedoms[i].axis for i in turns]
    if len(axes) == 1:
        angles = [_one_turn(rotation, axes[0])]
    elif len(axes) == 2:
        angles = _two_turns(rotation, axes)
    elif len(axes) == 3:
        angles = _three_turns(rotation, axes, [(freedoms[i].lower, freedoms[i].upper) for i in turns])
    elif not axes:
        angles = []
    else:
        return None
    if angles is None:
        return None
    for i, angle in zip(turns, angles):
        values[i] = angle
    for i, freedom in enumerate(freedoms):
        if freedom.follows is not None and freedom.kind == MOVE:
            values[i] = (freedom.ratio or 0.0) * values[freedom.follows]

    # Where each move points, the turns before it applied; and what the moves
    # have to make up once the followers have moved.
    columns = []
    rest = list(delta.translation)
    before = Location()
    for i, freedom in enumerate(freedoms):
        if freedom.kind == TURN:
            before = before * step(freedom, values[i])
        elif i in moves:
            columns.append(before.rotate_vector(freedom.axis))
        else:
            along = before.rotate_vector(freedom.axis)
            rest = [r - values[i] * a for r, a in zip(rest, along)]
    if columns:
        solved = _least_squares(columns, rest)
        if solved is None:
            return None
        for i, value in zip(moves, solved):
            values[i] = value
    return values


def _one_turn(rotation, axis):
    probe = _probe(axis)
    return _about(axis, probe, rotation.rotate_vector(probe))


def _two_turns(rotation, axes):
    """'a, b' with 'rotation = R_1(a) . R_2(b)', for two square axes; None for two that are not."""
    n1, n2 = axes
    if abs(_dot(n1, n2)) > 1e-9:
        return None
    first = _about(n1, n2, rotation.rotate_vector(n2))
    rest = Location([[0.0, 0.0, 0.0], list(n1), -first]) * rotation
    return [first, _about(n2, n1, rest.rotate_vector(n1))]


def _three_turns(rotation, axes, bounds=None):
    """Three turns about 'axes', each in the frame the ones before it leave, that make 'rotation'.

    Davenport's generalisation of Euler angles, for axes each square to the
    next; None for any others. Of the two sets every rotation has, the one
    whose turns are each in its range of 'bounds' -- a (lower, upper) per
    turn -- a whole number of turns away where need be, and then the one
    nearer nought: a ball drawn at (170, 20, 170) is not at (-10, 160, -10)
    when its second turn is bounded to [0, 40]. At gimbal lock, where only the
    sum of the first and the third is decided, the third is nought.
    """
    n1, n2, n3 = axes
    if abs(_dot(n1, n2)) > 1e-9 or abs(_dot(n2, n3)) > 1e-9:
        return None
    phi = math.degrees(math.atan2(_dot(n1, _cross(n2, n3)), _dot(n1, n3)))
    spread = math.degrees(math.acos(max(-1.0, min(1.0, _dot(n1, rotation.rotate_vector(n3))))))
    w = rotation.rotate_vector(n3)
    y = rotation.inverse().rotate_vector(n1)
    candidates = []
    for second in (phi + spread, phi - spread):
        v = Location([[0.0, 0.0, 0.0], list(n2), second]).rotate_vector(n3)
        if _length(_cross(n1, v)) <= 1e-9:
            third = 0.0
            rest = rotation * Location([[0.0, 0.0, 0.0], list(n2), -second])
            probe = _probe(n1)
            first = _about(n1, probe, rest.rotate_vector(probe))
        else:
            first = _about(n1, v, w)
            u = Location([[0.0, 0.0, 0.0], list(n2), -second]).rotate_vector(n1)
            third = -_about(n3, u, y)
        candidates.append([_signed(first), _signed(second), _signed(third)])

    def outside(angles):
        return bounds is not None and not all(
            _within(_into_range(angle, lower, upper), lower, upper) for angle, (lower, upper) in zip(angles, bounds)
        )

    return min(candidates, key=lambda angles: (outside(angles), sum(abs(a) for a in angles)))


def _least_squares(columns, vector):
    """'x' with 'sum(x_i * columns[i])' nearest 'vector'; None where the columns are not independent."""
    n = len(columns)
    matrix = [[_dot(a, b) for b in columns] + [_dot(a, vector)] for a in columns]
    for k in range(n):
        pivot = max(range(k, n), key=lambda r: abs(matrix[r][k]))
        if abs(matrix[pivot][k]) < 1e-12:
            return None
        matrix[k], matrix[pivot] = matrix[pivot], matrix[k]
        for r in range(n):
            if r != k:
                factor = matrix[r][k] / matrix[k][k]
                matrix[r] = [a - factor * b for a, b in zip(matrix[r], matrix[k])]
    return [matrix[k][n] / matrix[k][k] for k in range(n)]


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


def _signed(angle):
    """An angle in degrees, between -180 and 180."""
    angle = math.fmod(angle, 360.0)
    if angle > 180.0:
        angle -= 360.0
    elif angle < -180.0:
        angle += 360.0
    return angle


def _about(axis, vector, onto):
    """The angle (degrees) a turn about the unit 'axis' takes 'vector' to 'onto' by."""
    across = _cross(vector, onto)
    along = _dot(vector, onto) - _dot(axis, vector) * _dot(axis, onto)
    return math.degrees(math.atan2(_dot(axis, across), along))


def _probe(axis):
    """A unit vector square to the unit 'axis'."""
    least = min(AXES.values(), key=lambda e: abs(_dot(axis, e)))
    across = _cross(axis, least)
    length = _length(across)
    return tuple(a / length for a in across)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _length(a):
    return math.sqrt(_dot(a, a))


# -- what a 'type: step' assembly builds -----------------------------------------


def envelope(joint: Joint, precision=12) -> dict:
    """A joint as the steps from its parent link's node to its child's, for 'Joint.from_envelope'.

    Both nodes sit where the file draws them -- at the origin, a link holding
    its parts in the file's coordinates -- so the steps are the contact frame,
    the freedoms at their values, and the plug frame undone, which multiply out
    to nothing at the values the file draws.
    """
    steps = [{"type": "fixed", "role": "contact", "location": _packed(joint.contact, precision)}]
    first = len(steps)
    entity = (joint.pair.get("entity") or "%s pair" % joint.kind).lower().replace("_", " ")
    by = "the STEP file's %s '%s'" % (entity, joint.name)
    for freedom in joint.freedoms:
        entry = {
            "type": "free",
            "kind": freedom.kind,
            "axis": list(freedom.axis),
            "lower": _rounded(freedom.lower, precision),
            "upper": _rounded(freedom.upper, precision),
            "value": _rounded(freedom.value, precision),
            "source": [{"parameter": freedom.name, "joint": joint.name, "by": by}],
            "coupling": None,
        }
        if freedom.follows is not None:
            entry["coupling"] = {"step": first + freedom.follows, "ratio": freedom.ratio, "offset": 0.0}
        steps.append(entry)
    steps.append({"type": "fixed", "role": "plug", "location": _packed(joint.plug.inverse(), precision)})
    return {"name": joint.name, "parent": joint.parent, "child": joint.child, "steps": steps}


def _rounded(value, precision):
    return None if value is None else round(float(value), precision) + 0.0


def _packed(location, precision):
    translation, axis, angle = location.as_packed()
    if abs(angle) < 10.0**-precision:
        axis, angle = [0.0, 0.0, 1.0], 0.0
    return [
        [_rounded(v, precision) for v in translation],
        [_rounded(v, precision) for v in axis],
        _rounded(angle, precision),
    ]


def pose_values(joint: Joint, state: dict):
    """The values the named pose 'state' gives the joint's freedoms, in their order, or None.

    None when the pose says nothing of the pair, or says it of freedoms in an
    order the joint does not have them in -- the same test, the same signs and
    the same swap the check of a file's one state against its frames makes in
    '_joint'. A freedom the pose leaves out keeps the value the file draws it
    at; one that follows another (a screw's move) follows it.
    """
    stated_values = (state.get("values") or {}).get(joint.name)
    freedoms = joint.freedoms
    if not stated_values or not freedoms:
        return None
    names = [freedom.name for freedom in freedoms]
    order = stated(joint.kind, joint.axis) if any(freedom.bounded for freedom in freedoms) else names
    if joint.kind not in COMMUTING and names not in (order, list(reversed(order))):
        return None
    sign = -1.0 if joint.reverse else 1.0
    swap = {"turnX": "turnZ", "turnZ": "turnX"} if joint.kind == "universal" and joint.reverse else {}
    values = [freedom.value for freedom in freedoms]
    for name, value in stated_values.items():
        name = swap.get(name, name)
        for index, freedom in enumerate(freedoms):
            if freedom.name == name:
                values[index] = sign * value
    for index, freedom in enumerate(freedoms):
        if freedom.follows is not None:
            values[index] = freedom.ratio * values[freedom.follows]
    return values


def posed(joint: Joint, values) -> Joint:
    """The joint with its freedoms at 'values': it starts there, its frames as the file draws them."""
    from dataclasses import replace

    return replace(joint, freedoms=[replace(freedom, value=value) for freedom, value in zip(joint.freedoms, values)])


def relative(joint: Joint) -> Location:
    """Where the joint puts its child link against its parent's, at its freedoms' values: nothing as drawn."""
    return joint.contact * motion(joint.freedoms) * joint.plug.inverse()


def pose(laid: Layout, name: str):
    """Each link's placement and joint in the named pose: '({link: Location}, {link: Joint}, warnings)'.

    Walked from the ground in the order 'laid.order' places the links, so a link
    moves with the one it is joined to. A link a weld holds stays where its
    holder puts it, and a pair the pose says nothing of stays as drawn. Raises
    'KeyError' for a pose the file does not name.
    """
    state = next((state for state in laid.states if state["name"] == name), None)
    if state is None:
        raise KeyError(name)
    placements, joints, warnings = {}, {}, []
    for link, how in laid.order:
        parent = getattr(how, "parent", None)
        at = placements.get(parent, Location()) if parent is not None else Location()
        if isinstance(how, Joint):
            values = pose_values(how, state)
            if values is not None:
                how = posed(how, values)
                for freedom in how.freedoms:
                    tolerance = TOLERANCE_DEG if freedom.kind == TURN else TOLERANCE_MM
                    if (freedom.lower is not None and freedom.value < freedom.lower - tolerance) or (
                        freedom.upper is not None and freedom.value > freedom.upper + tolerance
                    ):
                        warnings.append(
                            "The pose '%s' puts the pair '%s' at %s = %g, outside its own range"
                            % (name, how.name, freedom.name, freedom.value)
                        )
            joints[link] = how
            at = at * relative(how)
        placements[link] = at
    return placements, joints, warnings
