#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The mechanism a STEP file states: AP242's kinematics (ISO 10303-105), read as text.

A STEP assembly places its parts. AP242 can also say how they move: which parts
are one rigid **link**, and which **pairs** of links are joined by what joint --
a revolute pair turning about an axis between two angles, a prismatic pair
sliding along one, and so on. PartCAD says the same with joints (see
docs/source/config_interfaces.rst, "Joints"), so 'pc import assembly' carries
what a file states of it across.

Read here, in the wrapper, and as text, for the reason 'step_metadata' reads
properties as text: OpenCASCADE parses every Part 105 entity -- its
'StepKinematics' package is complete -- and gives none of it to XCAF, and OCP
binds neither that package nor the transfer map that would say which XCAF label
an entity became. So this reads the records, and 'tag_text()' is how a record is
found again in the document OpenCASCADE builds.

What is read, and how it is related:

  * the links -- 'KINEMATIC_LINK', each with its 'RIGID_LINK_REPRESENTATION',
    which holds the pair frames on that link in the coordinates of its context;
  * what each link is made of: a 'KINEMATIC_LINK_REPRESENTATION_ASSOCIATION'
    from the link representation to a shape representation, and, when one is
    stated, the 'CONTEXT_DEPENDENT_KINEMATIC_LINK_REPRESENTATION' that ties it
    to the very occurrence -- the 'NEXT_ASSEMBLY_USAGE_OCCURRENCE' a
    'PRODUCT_DEFINITION_RELATIONSHIP_KINEMATICS' points at. Without one, the
    association is with the product the shape representation is of, wherever it
    is used;
  * the pairs -- every 'low_order_kinematic_pair' (revolute, prismatic,
    cylindrical, spherical, planar, universal, unconstrained, fully constrained,
    and the general one) and the screw pair, simple or complex instances, with
    their ranges; the 'KINEMATIC_JOINT' each constrains says which two links;
  * every 'MECHANISM_REPRESENTATION': an assembly states its own, and a
    sub-assembly it uses may state one of its own -- a bracket whose bolts
    slide, on an arm that turns. Their pairs are one set;
  * the ground: the link a 'KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION' names
    as the base of the product's mechanism, which is also the one the
    mechanism is named after;
  * the 'pair values' of each 'MECHANISM_STATE_REPRESENTATION': a named pose
    each. A file that states one says where it draws its pairs.

A pair's freedoms are read off the six flags a 'low_order_kinematic_pair'
states ('t_x' ... 'r_z', TRUE for a freedom), and its kind is what those
freedoms are. That is deliberate: Part 105 contradicts itself about the
prismatic pair, whose EXPRESS leaves 't_x' free while its text has the two
frames slide along their common Z axis, as a cylindrical pair's do. Every
writer states the flags, so a file says which it meant. Only where they are
left to the schema ('*') does a kind's own freedoms apply, and a prismatic
pair's are then the text's, along Z.

Lengths come out in millimetres and angles in degrees, converted from the units
of the context each value is stated in. A frame comes out as PartCAD's packed
location, '[[x, y, z], [ax, ay, az], angle]'.

A '_WITH_RANGE' pair's range is read freedom by freedom, in the
parameterisation Part 105 states it against (a spherical pair's yaw, pitch and
roll), so that a joint of several freedoms keeps each one's range: see
'partcad.step_mechanism', which lays the mechanism out as PartCAD's joints.

Gear, rack-and-pinion, cam and other higher pairs are reported and left out:
PartCAD's joints are lower pairs.

Runs inside the sandbox, so it uses nothing but the standard library and the
text reader beside it.
"""

import contextlib
import math
import os
import re
import tempfile

import step_metadata

# The six flags of a 'low_order_kinematic_pair', in the order it states them,
# and the freedom each one leaves when TRUE: PartCAD's name for it.
FLAGS = ("moveX", "moveY", "moveZ", "turnX", "turnY", "turnZ")
AXES = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0)}

# Every pair this reads: (the kind it belongs to, whether it states the six
# flags, how many attributes the kind adds after them, and the ranges a
# '_WITH_RANGE' subtype adds, as the freedom each lower/upper pair bounds).
# 'turn' and 'move' are the pair's one turn and one move, whichever axis its
# flags say; a name with an axis is that freedom.
_PAIRS = {
    "REVOLUTE_PAIR": ("REVOLUTE_PAIR", True, 0, ()),
    "REVOLUTE_PAIR_WITH_RANGE": ("REVOLUTE_PAIR", True, 0, ("turn",)),
    "PRISMATIC_PAIR": ("PRISMATIC_PAIR", True, 0, ()),
    "PRISMATIC_PAIR_WITH_RANGE": ("PRISMATIC_PAIR", True, 0, ("move",)),
    "CYLINDRICAL_PAIR": ("CYLINDRICAL_PAIR", True, 0, ()),
    "CYLINDRICAL_PAIR_WITH_RANGE": ("CYLINDRICAL_PAIR", True, 0, ("move", "turn")),
    "SPHERICAL_PAIR": ("SPHERICAL_PAIR", True, 0, ()),
    # Yaw about Z, then pitch and roll: Part 105's 'ypr_enumeration'.
    "SPHERICAL_PAIR_WITH_RANGE": ("SPHERICAL_PAIR", True, 0, ("turnZ", "turnY", "turnX")),
    "SPHERICAL_PAIR_WITH_PIN": ("SPHERICAL_PAIR_WITH_PIN", True, 0, ()),
    "SPHERICAL_PAIR_WITH_PIN_AND_RANGE": ("SPHERICAL_PAIR_WITH_PIN", True, 0, ("turnZ", "turnX")),
    "PLANAR_PAIR": ("PLANAR_PAIR", True, 0, ()),
    "PLANAR_PAIR_WITH_RANGE": ("PLANAR_PAIR", True, 0, ("turnZ", "moveX", "moveY")),
    # The input skew angle follows the flags.
    "UNIVERSAL_PAIR": ("UNIVERSAL_PAIR", True, 1, ()),
    "UNIVERSAL_PAIR_WITH_RANGE": ("UNIVERSAL_PAIR", True, 1, ("turnZ", "turnX")),
    "HOMOKINETIC_PAIR": ("UNIVERSAL_PAIR", True, 1, ()),
    "UNCONSTRAINED_PAIR": ("UNCONSTRAINED_PAIR", True, 0, ()),
    "FULLY_CONSTRAINED_PAIR": ("FULLY_CONSTRAINED_PAIR", True, 0, ()),
    "LOW_ORDER_KINEMATIC_PAIR": ("LOW_ORDER_KINEMATIC_PAIR", True, 0, ()),
    "LOW_ORDER_KINEMATIC_PAIR_WITH_RANGE": (
        "LOW_ORDER_KINEMATIC_PAIR",
        True,
        0,
        ("turnX", "turnY", "turnZ", "moveX", "moveY", "moveZ"),
    ),
    # No flags: a screw is a pair with motion coupling. Its pitch follows.
    "SCREW_PAIR": ("SCREW_PAIR", False, 1, ()),
    "SCREW_PAIR_WITH_RANGE": ("SCREW_PAIR", False, 1, ("turnZ",)),
}

# What a kind leaves free when its flags are left to the schema.
_DEFAULT_FREEDOMS = {
    "REVOLUTE_PAIR": ("turnZ",),
    "PRISMATIC_PAIR": ("moveZ",),
    "CYLINDRICAL_PAIR": ("moveZ", "turnZ"),
    "SPHERICAL_PAIR": ("turnX", "turnY", "turnZ"),
    "PLANAR_PAIR": ("moveX", "moveY", "turnZ"),
    "UNIVERSAL_PAIR": ("turnX", "turnZ"),
    "UNCONSTRAINED_PAIR": FLAGS,
    "FULLY_CONSTRAINED_PAIR": (),
}

# The pairs Part 105 has that PartCAD's joints are not: a higher pair keeps a
# point or a line of contact on a curve or a surface, and the rest couple two
# motions by a ratio PartCAD's joints have no place for.
_HIGHER_PAIRS = (
    "GEAR_PAIR",
    "RACK_AND_PINION_PAIR",
    "LINEAR_FLEXIBLE_AND_PINION_PAIR",
    "LINEAR_FLEXIBLE_AND_PLANAR_CURVE_PAIR",
    "POINT_ON_PLANAR_CURVE_PAIR",
    "POINT_ON_SURFACE_PAIR",
    "PLANAR_CURVE_PAIR",
    "ROLLING_CURVE_PAIR",
    "ROLLING_SURFACE_PAIR",
    "SLIDING_CURVE_PAIR",
    "SLIDING_SURFACE_PAIR",
    "SURFACE_PAIR",
)

# What each pair value states, in order after the pair it applies to.
_VALUES = {
    "REVOLUTE_PAIR_VALUE": ("turn",),
    "PRISMATIC_PAIR_VALUE": ("move",),
    "CYLINDRICAL_PAIR_VALUE": ("move", "turn"),
    "SCREW_PAIR_VALUE": ("turnZ",),
    "LOW_ORDER_KINEMATIC_PAIR_VALUE": ("moveX", "moveY", "moveZ", "turnX", "turnY", "turnZ"),
}

# SI prefixes, as a factor.
_PREFIXES = {
    "EXA": 1e18,
    "PETA": 1e15,
    "TERA": 1e12,
    "GIGA": 1e9,
    "MEGA": 1e6,
    "KILO": 1e3,
    "HECTO": 1e2,
    "DECA": 1e1,
    "DECI": 1e-1,
    "CENTI": 1e-2,
    "MILLI": 1e-3,
    "MICRO": 1e-6,
    "NANO": 1e-9,
    "PICO": 1e-12,
    "FEMTO": 1e-15,
    "ATTO": 1e-18,
}

# What an occurrence's description is set to in the copy OpenCASCADE reads, ahead of
# the name it would have had: see 'tag_text()'.
TAG = "PCOCC%d:"
_UNTAG = re.compile(r"^PCOCC(\d+):(.*)$", re.S)

_REFERENCE = re.compile(r"#(\d+)")
_NAUO = r"#(\d+)\s*=\s*NEXT_ASSEMBLY_USAGE_OCCURRENCE\s*\("


def read(text: str):
    """The mechanism the Part 21 'text' states, or None when it states none.

    ``{"name", "links", "base", "pairs", "states", "occurrences", "warnings"}``, in the
    file's own terms -- records by their numbers -- for 'resolve()' to tie to
    the occurrences an import found. 'links' maps a link's record to
    ``{"name", "members", "frame"}``: what it is made of, each an
    ``("occurrence", <NAUO>)`` or a ``("definition", <PRODUCT_DEFINITION>)``,
    and which of them its coordinates are those of. 'pairs' is a list of
    ``{"name", "entity", "link1", "link2", "frame1", "frame2", "kind", "axis",
    "limits", "ranges", "freedoms", "pitch", "value", "notes"}``: 'kind' is
    PartCAD's name for the joint ('fixed' for one it has none for), 'axis' its
    axis in the pair frame, 'limits' the range of a joint of one freedom,
    'ranges' every bounded freedom's, 'value' where the file draws it when it
    states one pose, and 'notes' what of it could not be carried. 'states' are
    the poses, ``{"name", "values": {<pair>: {<freedom>: <value>}}}``.
    """
    if "KINEMATIC_LINK" not in text:
        return None
    text = step_metadata._without_comments(text)
    cut = step_metadata._outside_strings(text, "DATA;")
    body = text if cut < 0 else text[cut + len("DATA;") :]
    file = _File(body)
    return _Reader(file).mechanism()


class _File:
    """The records of one DATA section, their arguments read when they are asked for."""

    def __init__(self, body: str):
        self.records = {}
        self.by_kind = {}
        for id, entity, inside in step_metadata._scan(body):
            if entity:
                kinds = (entity,)
                self.records[id] = (entity, inside, None)
            else:
                parts = {name: arguments for name, arguments in step_metadata._parts(inside)}
                kinds = tuple(parts)
                self.records[id] = ("", inside, parts)
            for kind in kinds:
                self.by_kind.setdefault(kind, []).append(id)
        self._arguments = {}

    def ids(self, *kinds):
        """The records that are (or, complex, have a part that is) any of 'kinds', in file order."""
        found = set()
        for kind in kinds:
            found.update(self.by_kind.get(kind, ()))
        return sorted(found)

    def kinds(self, id):
        record = self.records.get(id)
        if record is None:
            return ()
        return (record[0],) if record[0] else tuple(record[2])

    def arguments(self, id, chain=None):
        """A record's attributes, flattened.

        A simple instance states them in one list. A complex one states each
        entity's own in a part of its own, and 'chain' says which parts, in
        what order, and how many each has: ``(("REPRESENTATION", 3), ...)``.
        A part a complex instance leaves out is that many attributes of None.
        """
        record = self.records.get(id)
        if record is None:
            return None
        entity, inside, parts = record
        if entity:
            key = (id, None)
            if key not in self._arguments:
                self._arguments[key] = step_metadata._arguments(inside)
            return self._arguments[key]
        if chain is None:
            return None
        flat = []
        for name, count in chain:
            arguments = step_metadata._arguments(parts[name]) if name in parts else []
            flat.extend((arguments + [None] * count)[:count])
        return flat


def _text(argument):
    """A string argument, its Part 21 escapes decoded; None for '$' or a non-string."""
    return step_metadata.decoded(argument)


def _number(argument):
    """A number, bare or wrapped in a measure, or None ('$', '*', anything else)."""
    if argument is None:
        return None
    value = step_metadata._value(argument)
    if isinstance(value, bool):
        return None
    return value if isinstance(value, float) else None


def _flag(argument):
    """A BOOLEAN or LOGICAL: True, False, or None where it is left to the schema."""
    return {".T.": True, ".F.": False}.get((argument or "").strip().upper())


def _references(argument):
    return [int(ref) for ref in _REFERENCE.findall(argument or "")]


class _Reader:
    """The mechanism, joined up from the records of one file."""

    # Inheritance chains, for complex instances (see '_File.arguments').
    LINK_REPRESENTATION = (("REPRESENTATION", 3), ("KINEMATIC_LINK_REPRESENTATION", 1))
    PAIR_RELATIONSHIP = (
        ("REPRESENTATION_ITEM", 1),
        ("REPRESENTATION_RELATIONSHIP", 4),
        ("REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION", 1),
    )

    def __init__(self, file: _File):
        self.file = file
        self.warnings = []
        self._units = {}

    def warn(self, message):
        if message not in self.warnings:
            self.warnings.append(message)

    # -- what is read -------------------------------------------------------

    def mechanism(self):
        links = self._links()
        if not links:
            return None
        representations = self._link_representations(links)
        occurrences = self._occurrences()
        self._members(links, representations)

        # Every mechanism the file states: an assembly states its own, and a
        # sub-assembly it uses may state one of its own as well -- a bracket
        # whose bolts slide, on an arm that turns. Their pairs are one set, and
        # the mechanism is named after the one the file says is the product's
        # (see '_main_mechanism').
        mechanism_ids = self.file.ids("MECHANISM_REPRESENTATION")
        properties = self._properties()
        name = None
        allowed = None
        # The property the mechanism is read from is the one its ground is read
        # from too: a nested mechanism's ground is not the assembly's.
        chosen = properties[0] if properties else None
        if mechanism_ids:
            main, chosen = self._main_mechanism(mechanism_ids, properties)
            allowed = set()
            for mechanism_id in mechanism_ids:
                arguments = self.file.arguments(mechanism_id, (("REPRESENTATION", 3),)) or []
                if mechanism_id == main:
                    name = _text(arguments[0]) if arguments else None
                for relationship in _references(arguments[1] if len(arguments) > 1 else ""):
                    relationship_arguments = self.file.arguments(relationship, self.PAIR_RELATIONSHIP) or []
                    if len(relationship_arguments) >= 6:
                        allowed.update(_references(relationship_arguments[5]))

        pairs = []
        for id in self.file.ids(*_PAIRS):
            if allowed and id not in allowed:
                continue
            pair = self._pair(id, links, representations)
            if pair is not None:
                pairs.append(pair)
        for entity in _HIGHER_PAIRS:
            for id in self.file.ids(entity, entity + "_WITH_RANGE", entity + "_RANGE"):
                if allowed and id not in allowed:
                    continue
                self.warn(
                    "The pair #%d is a %s, which no PartCAD joint is: the links it joins are held as the file "
                    "draws them" % (id, entity.lower())
                )
        _unique(pairs)
        states = self._values(pairs)

        base = self._base(links, representations, chosen)
        return {
            "name": name,
            "links": links,
            "base": None if base is None else links[base]["name"],
            "pairs": pairs,
            "states": states,
            "occurrences": occurrences,
            "warnings": self.warnings,
        }

    def _properties(self):
        """Every 'KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION''s arguments, the assembly's own first.

        A sub-assembly can state a mechanism of its own, and say it is its
        product's just as the assembly does; the one of a product definition no
        occurrence uses -- the assembly itself -- is the mechanism the file is,
        and its base the ground, whatever order the records are in.
        """
        used = {occurrence["related"] for occurrence in self._occurrences().values()}
        found = []
        for id in self.file.ids("KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION"):
            arguments = self.file.arguments(id) or []
            if len(arguments) < 2:
                continue
            definition = (_references(arguments[0]) or [None])[0]
            definition_arguments = self.file.arguments(definition) or []
            product = (_references(definition_arguments[2]) or [None])[0] if len(definition_arguments) >= 3 else None
            found.append((product is None or product in used, id, arguments))
        return [arguments for _, _, arguments in sorted(found, key=lambda entry: entry[:2])]

    def _main_mechanism(self, mechanism_ids, properties):
        """The mechanism a 'KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION' says is the assembly's, and that property.

        The first mechanism, and no property, if none names one.
        """
        for arguments in properties:
            mechanism = (_references(arguments[1]) or [None])[0]
            if mechanism in mechanism_ids:
                return mechanism, arguments
        return mechanism_ids[0], None

    def _links(self):
        links = {}
        for id in self.file.ids("KINEMATIC_LINK"):
            arguments = self.file.arguments(id, (("REPRESENTATION_ITEM", 1),)) or [None]
            links[id] = {"name": _text(arguments[0]) or "link%d" % id, "members": [], "frame": None}
        _unique(list(links.values()))
        return links

    def _link_representations(self, links):
        """Every link representation: its record, the link, its context, and its items."""
        representations = {}
        for id in self.file.ids("RIGID_LINK_REPRESENTATION", "LINEAR_FLEXIBLE_LINK_REPRESENTATION"):
            arguments = self.file.arguments(id, self.LINK_REPRESENTATION) or []
            if len(arguments) < 4:
                continue
            link = (_references(arguments[3]) or [None])[0]
            if link not in links:
                continue
            if "LINEAR_FLEXIBLE_LINK_REPRESENTATION" in self.file.kinds(id):
                self.warn(
                    "The link '%s' is flexible, which no PartCAD part is: it is read as rigid" % links[link]["name"]
                )
            representations[id] = {
                "link": link,
                "context": (_references(arguments[2]) or [None])[0],
                "items": set(_references(arguments[1])),
            }
        return representations

    def _occurrences(self):
        """Every NAUO: what it relates, and the text OpenCASCADE names its label after."""
        occurrences = {}
        for id in self.file.ids("NEXT_ASSEMBLY_USAGE_OCCURRENCE"):
            arguments = self.file.arguments(id) or []
            if len(arguments) < 5:
                continue
            occurrences[id] = {
                "relating": (_references(arguments[3]) or [None])[0],
                "related": (_references(arguments[4]) or [None])[0],
            }
        return occurrences

    def _definitions_of_representations(self):
        """Which product definition each shape representation is the shape of."""
        definitions = {}
        shapes = {}
        for id in self.file.ids("PRODUCT_DEFINITION_SHAPE"):
            arguments = self.file.arguments(id) or []
            if len(arguments) >= 3:
                shapes[id] = (_references(arguments[2]) or [None])[0]
        for id in self.file.ids("SHAPE_DEFINITION_REPRESENTATION"):
            arguments = self.file.arguments(id) or []
            if len(arguments) >= 2:
                shape = (_references(arguments[0]) or [None])[0]
                representation = (_references(arguments[1]) or [None])[0]
                if shapes.get(shape) is not None and representation is not None:
                    definitions[representation] = shapes[shape]
        # A shape representation related to one that is a definition's shape --
        # the solid of a product, beside the placements of its own -- is that
        # definition's too.
        related = []
        for id in self.file.ids("SHAPE_REPRESENTATION_RELATIONSHIP"):
            arguments = self.file.arguments(id) or []
            if len(arguments) >= 4 and "REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION" not in self.file.kinds(id):
                related.append(((_references(arguments[2]) or [None])[0], (_references(arguments[3]) or [None])[0]))
        changed = True
        while changed:
            changed = False
            for one, other in related:
                for a, b in ((one, other), (other, one)):
                    if a in definitions and b is not None and b not in definitions:
                        definitions[b] = definitions[a]
                        changed = True
        return definitions

    def _members(self, links, representations):
        """What each link is made of, and whose coordinates its frames are in."""
        definitions = self._definitions_of_representations()
        contexts = {}
        for id in self.file.ids(
            "SHAPE_REPRESENTATION", "ADVANCED_BREP_SHAPE_REPRESENTATION", "MANIFOLD_SURFACE_SHAPE_REPRESENTATION"
        ):
            arguments = self.file.arguments(id, (("REPRESENTATION", 3),)) or []
            if len(arguments) >= 3:
                contexts[id] = (_references(arguments[2]) or [None])[0]

        # The occurrences each association is said in the context of: one shape
        # can be placed by several, each its own record.
        in_context = {}
        for id in self.file.ids("CONTEXT_DEPENDENT_KINEMATIC_LINK_REPRESENTATION"):
            arguments = self.file.arguments(id) or []
            if len(arguments) < 2:
                continue
            association = (_references(arguments[0]) or [None])[0]
            relationship = (_references(arguments[1]) or [None])[0]
            relationship_arguments = self.file.arguments(relationship) or []
            if len(relationship_arguments) >= 3:
                in_context.setdefault(association, []).append((_references(relationship_arguments[2]) or [None])[0])

        for id in self.file.ids("KINEMATIC_LINK_REPRESENTATION_ASSOCIATION"):
            arguments = self.file.arguments(id) or []
            if len(arguments) < 4:
                continue
            one, other = (_references(arguments[2]) or [None])[0], (_references(arguments[3]) or [None])[0]
            link_representation, shape = (one, other) if one in representations else (other, one)
            if link_representation not in representations:
                continue
            link = links[representations[link_representation]["link"]]
            members = []
            for occurrence in in_context.get(id, []):
                if occurrence is None or "NEXT_ASSEMBLY_USAGE_OCCURRENCE" not in self.file.kinds(occurrence):
                    self.warn(
                        "The link '%s' is associated with #%s, which is not an occurrence this reads (only a "
                        "NEXT_ASSEMBLY_USAGE_OCCURRENCE is)" % (link["name"], occurrence)
                    )
                    continue
                members.append(("occurrence", occurrence))
            if id not in in_context:
                if shape in definitions:
                    members.append(("definition", definitions[shape]))
                else:
                    self.warn(
                        "The link '%s' is associated with #%s, which is the shape of no product the file defines"
                        % (link["name"], shape)
                    )
            for member in members:
                if member not in link["members"]:
                    link["members"].append(member)
                # The frames of a link are in its representation's context: the
                # member whose shape is in that same context is the one whose
                # coordinates they are.
                if link["frame"] is None and contexts.get(shape) == representations[link_representation]["context"]:
                    link["frame"] = member

        for link in links.values():
            if link["frame"] is None and link["members"]:
                link["frame"] = link["members"][0]
                self.warn(
                    "The link '%s' shares no context with anything it is made of; its frames are read in the "
                    "coordinates of the first of them" % link["name"]
                )

    def _base(self, links, representations, arguments):
        """The link the property 'arguments' says is the ground; None if it names none this reads.

        Only that property's: a ground the assembly's own property does not
        resolve is no ground, and the layout chooses one (see
        'step_mechanism.layout'), rather than another mechanism's being taken
        for it.
        """
        if arguments is None or len(arguments) < 3:
            return None
        base = (_references(arguments[2]) or [None])[0]
        if base in representations:
            return representations[base]["link"]
        if base in links:
            return base
        return None

    def _pair(self, id, links, representations):
        # The most specific kind the record is: a complex instance names its
        # supertypes beside it.
        entity = max((n for n in self.file.kinds(id) if n in _PAIRS), key=lambda n: (n.endswith("RANGE"), len(n)))
        family, flagged, own, ranges = _PAIRS[entity]

        chain = [("REPRESENTATION_ITEM", 1), ("ITEM_DEFINED_TRANSFORMATION", 4), ("KINEMATIC_PAIR", 1)]
        if flagged:
            chain.append(("LOW_ORDER_KINEMATIC_PAIR", 6))
        chain.append((family, own))
        if entity != family:
            chain.append((entity, 2 * len(ranges)))
        arguments = self.file.arguments(id, chain) or []
        arguments = arguments + [None] * (6 + (6 if flagged else 0) + own + 2 * len(ranges) - len(arguments))

        name = _text(arguments[0]) or _text(arguments[1]) or "pair%d" % id
        frames = (_references(arguments[3]) or [None])[0], (_references(arguments[4]) or [None])[0]
        joint = (_references(arguments[5]) or [None])[0]
        notes = []

        ends = self._ends(id, joint, representations)
        if ends is not None and not all(end in links for end in ends):
            ends = None
        if ends is None:
            self.warn("The pair '%s' joins no two links this reads, and is left out" % name)
            return None
        link1, link2 = ends

        # The context the pair's numbers are in: the first link's.
        context = self._context_of(frames[0], link1, representations)
        frame1 = self._frame(frames[0], self._context_of(frames[0], link1, representations), name)
        frame2 = self._frame(frames[1], self._context_of(frames[1], link2, representations), name)
        if frame1 is None or frame2 is None:
            self.warn("The pair '%s' states no frame on one of its links, and is left out" % name)
            return None

        if flagged:
            flags = [_flag(a) for a in arguments[6:12]]
            if any(flag is None for flag in flags):
                freedoms = _DEFAULT_FREEDOMS.get(family)
                if freedoms is None:
                    self.warn("The pair '%s' leaves its freedoms to the schema, which states none for it" % name)
                    return None
            else:
                freedoms = tuple(f for f, flag in zip(FLAGS, flags) if flag)
            start = 12
        else:
            freedoms = ("turnZ", "moveZ")
            start = 6
        own_arguments = arguments[start : start + own]
        range_arguments = arguments[start + own : start + own + 2 * len(ranges)]

        lengths, angles = self._units_of(context)
        pitch = None
        if family == "SCREW_PAIR":
            kind, axis = "screw", AXES["Z"]
            pitch = _number(own_arguments[0]) if own_arguments else None
            if pitch is None or pitch == 0:
                notes.append("states no pitch, so its move does not follow its turn: it is read as a cylindrical pair")
                kind, pitch = "cylindrical", None
            else:
                pitch *= lengths
                if pitch < 0:
                    notes.append(
                        "is a left-handed screw, which PartCAD's 'threadStep' cannot state: it is read as a "
                        "cylindrical pair"
                    )
                    kind, pitch = "cylindrical", None
        else:
            kind, axis = _classify(freedoms)
            if kind is None:
                notes.append(
                    "leaves %s free, which is no kind of joint PartCAD has: the links it joins are held as the "
                    "file draws them" % ", ".join(freedoms)
                )
                kind, axis = "fixed", None
        if family == "UNIVERSAL_PAIR" and own_arguments:
            skew = _number(own_arguments[0])
            if skew:
                notes.append(
                    "has its axes %g degrees off square, and PartCAD's universal joint keeps them square"
                    % (skew * angles)
                )

        # The ranges, by the freedom each bounds.
        bounds = {}
        for index, slot in enumerate(ranges):
            freedom = _slot(slot, freedoms)
            scale = angles if freedom.startswith("turn") else lengths
            lower, upper = (_number(a) for a in range_arguments[2 * index : 2 * index + 2])
            if lower is not None or upper is not None:
                bounds[freedom] = (
                    None if lower is None else lower * scale,
                    None if upper is None else upper * scale,
                )
        # The one range of a joint of one freedom, as 'motion.limits' states it;
        # every range, by freedom, for whatever states them one by one.
        limits = None
        bounded = {
            "revolute": "turn",
            "prismatic": "move",
            "screw": "turn",
        }.get(kind)
        if bounded is not None:
            limits = bounds.get(bounded + _axis_name(axis))
        if kind == "fixed" and bounds:
            notes.append("bounds %s, which a pair held as drawn does not move through" % ", ".join(sorted(bounds)))
            bounds = {}

        return {
            "id": id,
            "name": name,
            "entity": entity,
            "link1": links[link1]["name"],
            "link2": links[link2]["name"],
            "frame1": frame1,
            "frame2": frame2,
            "kind": kind,
            "axis": None if axis is None else list(axis),
            "limits": None if limits is None else list(limits),
            "ranges": {freedom: list(bound) for freedom, bound in bounds.items()},
            "freedoms": list(freedoms) if kind not in ("screw", "fixed") else [],
            "pitch": pitch,
            "value": None,
            "context": context,
            "notes": notes,
        }

    def _ends(self, pair, joint, representations):
        """The two links a pair joins, first and second: its joint's, or its relationship's."""
        arguments = self.file.arguments(joint, (("REPRESENTATION_ITEM", 1), ("EDGE", 2))) if joint else None
        if arguments and len(arguments) >= 3:
            start, end = (_references(arguments[1]) or [None])[0], (_references(arguments[2]) or [None])[0]
            # An oriented joint states its edge element rather than its ends.
            if start is None and len(arguments) >= 4:
                return self._ends(pair, (_references(arguments[3]) or [None])[0], representations)
            if start is not None and end is not None:
                return start, end
        for id in self.file.ids("PAIR_REPRESENTATION_RELATIONSHIP"):
            relationship = self.file.arguments(id, self.PAIR_RELATIONSHIP) or []
            if len(relationship) >= 6 and pair in _references(relationship[5]):
                one, other = (_references(relationship[3]) or [None])[0], (_references(relationship[4]) or [None])[0]
                if one in representations and other in representations:
                    return representations[one]["link"], representations[other]["link"]
        return None

    def _context_of(self, item, link, representations):
        """The context a pair's frame on 'link' is in: of the representation of that link that lists it.

        Two links' representations can share a placement record, each in its own
        context and so in its own units; the link the frame is on says which.
        """
        for representation in representations.values():
            if representation["link"] == link and item in representation["items"]:
                return representation["context"]
        for representation in representations.values():
            if representation["link"] == link:
                return representation["context"]
        for representation in representations.values():
            if item in representation["items"]:
                return representation["context"]
        return None

    def _frame(self, item, context, pair):
        """An 'AXIS2_PLACEMENT_3D' as a packed location, in millimetres."""
        arguments = self.file.arguments(item)
        if not arguments or len(arguments) < 2 or "AXIS2_PLACEMENT_3D" not in self.file.kinds(item):
            return None
        lengths, _ = self._units_of(context)
        origin = self._coordinates(_references(arguments[1])[0] if _references(arguments[1]) else None)
        z = self._coordinates((_references(arguments[2]) or [None])[0]) if len(arguments) > 2 else None
        x = self._coordinates((_references(arguments[3]) or [None])[0]) if len(arguments) > 3 else None
        if origin is None:
            return None
        try:
            return packed([c * lengths for c in origin], z or (0.0, 0.0, 1.0), x or (1.0, 0.0, 0.0))
        except ValueError as e:
            self.warn("The pair '%s' has a frame that is no frame (%s)" % (pair, e))
            return None

    def _coordinates(self, id):
        arguments = self.file.arguments(id) if id is not None else None
        if not arguments or len(arguments) < 2:
            return None
        values = [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", arguments[1])]
        return tuple((values + [0.0, 0.0, 0.0])[:3])

    # -- units --------------------------------------------------------------

    def _units_of(self, context):
        """(millimetres per length unit, degrees per angle unit) of a representation context."""
        if context in self._units:
            return self._units[context]
        lengths, angles = None, None
        record = self.file.records.get(context)
        if record is not None and record[2] is not None and "GLOBAL_UNIT_ASSIGNED_CONTEXT" in record[2]:
            for unit in _references(record[2]["GLOBAL_UNIT_ASSIGNED_CONTEXT"]):
                kind, factor = self._unit(unit, 0)
                if kind == "length" and lengths is None:
                    lengths = factor
                elif kind == "angle" and angles is None:
                    angles = factor
        if lengths is None:
            lengths = 1.0
            self.warn("A kinematic context states no length unit; its lengths are read as millimetres")
        if angles is None:
            angles = math.degrees(1.0)
            self.warn("A kinematic context states no angle unit; its angles are read as radians")
        self._units[context] = (lengths, angles)
        return lengths, angles

    def _unit(self, id, depth):
        """('length' or 'angle' or None, how many millimetres or degrees one of it is)."""
        kinds = self.file.kinds(id)
        record = self.file.records.get(id)
        if record is None or depth > 4:
            return None, None
        parts = record[2] if record[2] is not None else {record[0]: record[1]}
        kind = "length" if "LENGTH_UNIT" in kinds else "angle" if "PLANE_ANGLE_UNIT" in kinds else None
        if "SI_UNIT" in parts:
            arguments = step_metadata._arguments(parts["SI_UNIT"])
            prefix = (arguments[0] if arguments else "").strip(".").upper()
            name = (arguments[1] if len(arguments) > 1 else "").strip(".").upper()
            scale = _PREFIXES.get(prefix, 1.0)
            if name == "METRE":
                return "length", scale * 1000.0
            if name == "RADIAN":
                return "angle", scale * math.degrees(1.0)
            return kind, None
        if "CONVERSION_BASED_UNIT" in parts:
            arguments = step_metadata._arguments(parts["CONVERSION_BASED_UNIT"])
            measure = (_references(arguments[1]) if len(arguments) > 1 else []) or [None]
            measure_record = self.file.records.get(measure[0])
            if measure_record is None:
                return kind, None
            measure_parts = (
                measure_record[2] if measure_record[2] is not None else {measure_record[0]: measure_record[1]}
            )
            for part, inside in measure_parts.items():
                if not part.endswith("MEASURE_WITH_UNIT"):
                    continue
                measure_arguments = step_metadata._arguments(inside)
                if len(measure_arguments) < 2:
                    continue
                value = _number(measure_arguments[0])
                base_kind, base = self._unit((_references(measure_arguments[1]) or [None])[0], depth + 1)
                if value is not None and base is not None:
                    return kind or base_kind, value * base
        return kind, None

    # -- the state ----------------------------------------------------------

    def _values(self, pairs):
        """The poses the file states, and the one each pair is drawn in where it states only one.

        Each 'MECHANISM_STATE_REPRESENTATION' is a named pose: ``{"name",
        "values": {<pair>: {<freedom>: <value>}}}``, in millimetres and degrees,
        in the file's order. A pair's own 'value' is its value in the pose when
        the file states exactly one, which is then the pose the file draws; of
        several, nothing says which that is.
        """
        by_id = {pair["id"]: pair for pair in pairs}
        values_of = {}
        for entity, slots in _VALUES.items():
            for id in self.file.ids(entity):
                arguments = self.file.arguments(id) or []
                if len(arguments) < 2 + len(slots):
                    continue
                pair = by_id.get((_references(arguments[1]) or [None])[0])
                if pair is None:
                    continue
                lengths, angles = self._units_of(pair["context"])
                freedoms = [f for f in FLAGS if pair["axis"] is not None and f.endswith(_axis_name(pair["axis"]))]
                value = {}
                for slot, argument in zip(slots, arguments[2:]):
                    number = _number(argument)
                    if number is None:
                        continue
                    freedom = _slot(slot, freedoms)
                    value[freedom] = number * (angles if freedom.startswith("turn") else lengths)
                values_of[id] = (pair, value)

        states = []
        for id in self.file.ids("MECHANISM_STATE_REPRESENTATION"):
            arguments = self.file.arguments(id, (("REPRESENTATION", 3),)) or []
            state = {"name": (_text(arguments[0]) if arguments else None) or "state%d" % id, "values": {}}
            for item in _references(arguments[1] if len(arguments) > 1 else ""):
                if item in values_of:
                    pair, value = values_of[item]
                    state["values"][pair["name"]] = dict(value)
            if state["values"]:
                states.append(state)
        _unique(states)

        if len(states) == 1:
            for pair in pairs:
                if pair["name"] in states[0]["values"]:
                    pair["value"] = dict(states[0]["values"][pair["name"]])
        elif not states:
            # Values no state holds: a file that states the pose without the
            # representation around it.
            for pair, value in values_of.values():
                pair["value"] = value
        for pair in pairs:
            pair.pop("id", None)
            pair.pop("context", None)
        return states


def _slot(slot, freedoms):
    """The freedom a range or a value names: itself, or the pair's one turn or one move."""
    if slot not in ("turn", "move"):
        return slot
    matching = [f for f in freedoms if f.startswith(slot)]
    return matching[0] if len(matching) == 1 else slot + "Z"


def _axis_name(axis):
    for name, vector in AXES.items():
        if tuple(axis) == vector:
            return name
    return "Z"


def _classify(freedoms):
    """(PartCAD's kind of joint, its axis in the pair frame) for what a pair leaves free.

    (None, None) for a set no kind of joint is. The axis is the one 'motion:'
    states, about the contact frame's Z unless it says otherwise.
    """
    freedoms = set(freedoms)
    turns = {f[-1] for f in freedoms if f.startswith("turn")}
    moves = {f[-1] for f in freedoms if f.startswith("move")}
    if not freedoms:
        return "fixed", None
    if len(freedoms) == 6:
        return "floating", None
    if not moves and turns == {"X", "Y", "Z"}:
        return "ball", None
    if len(freedoms) == 1:
        (axis,) = turns or moves
        return ("revolute" if turns else "prismatic"), AXES[axis]
    if len(turns) == 1 and moves == turns:
        return "cylindrical", AXES[next(iter(turns))]
    if len(turns) == 1 and len(moves) == 2 and not (turns & moves):
        return "planar", AXES[next(iter(turns))]
    # Part 105's universal pair turns about Z and then about X, which is
    # PartCAD's universal joint about Z.
    if not moves and turns == {"X", "Z"}:
        return "universal", AXES["Z"]
    return None, None


def _unique(entries):
    """Give every entry a name no other has: the second 'joint' is 'joint_2'."""
    seen = set()
    for entry in entries:
        name = entry["name"]
        candidate, suffix = name, 2
        while candidate in seen:
            candidate, suffix = "%s_%d" % (name, suffix), suffix + 1
        entry["name"] = candidate
        seen.add(candidate)


def packed(origin, z, x):
    """The packed location of a frame at 'origin' whose Z and X point along 'z' and (across it) 'x'.

    Raises ValueError for a direction of no length, or an X along Z.
    """
    z = _unit(z)
    # The X a placement states need not be square to its Z: what counts is the
    # part of it across Z, as AXIS2_PLACEMENT_3D says.
    along = sum(a * b for a, b in zip(x, z))
    x = _unit([a - along * b for a, b in zip(x, z)])
    y = (z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0])
    # The rotation whose columns are x, y and z, as a quaternion.
    m = ((x[0], y[0], z[0]), (x[1], y[1], z[1]), (x[2], y[2], z[2]))
    trace = m[0][0] + m[1][1] + m[2][2]
    if trace > 0:
        s = math.sqrt(trace + 1.0) * 2
        w, qx, qy, qz = 0.25 * s, (m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2
        w, qx, qy, qz = (m[2][1] - m[1][2]) / s, 0.25 * s, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s
    elif m[1][1] > m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2
        w, qx, qy, qz = (m[0][2] - m[2][0]) / s, (m[0][1] + m[1][0]) / s, 0.25 * s, (m[1][2] + m[2][1]) / s
    else:
        s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2
        w, qx, qy, qz = (m[1][0] - m[0][1]) / s, (m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, 0.25 * s
    if w < 0:
        w, qx, qy, qz = -w, -qx, -qy, -qz
    half = math.sqrt(qx * qx + qy * qy + qz * qz)
    if half < 1e-12:
        return [list(origin), [0.0, 0.0, 1.0], 0.0]
    angle = math.degrees(2.0 * math.atan2(half, w))
    return [list(origin), [qx / half, qy / half, qz / half], angle]


def _unit(vector):
    length = math.sqrt(sum(float(v) * float(v) for v in vector))
    if length < 1e-12:
        raise ValueError("a direction of no length")
    return tuple(float(v) / length for v in vector)


# -- finding the records again ----------------------------------------------


def label_source(arguments):
    """The text OpenCASCADE names an occurrence's label after: its description, name, or id.

    The first of the three that holds something, as 'STEPCAFControl_Reader'
    reads a NEXT_ASSEMBLY_USAGE_OCCURRENCE; still quoted and escaped.
    """
    for index in (2, 1, 0):
        argument = arguments[index] if len(arguments) > index else None
        value = step_metadata._text(argument)
        if value is not None and value.rstrip():
            assert argument is not None
            return argument[1:-1]
    return ""


def tag_text(text):
    """'text' -- Part 21, comments taken out -- with every occurrence tagged, and how many were.

    OpenCASCADE names a component's label after the occurrence that places it,
    and says nothing else of which one that was. So the copy it reads states,
    as each occurrence's description, 'PCOCC<record>:' and then the very text it
    would have named the label after; 'untag()' reads the record back off the
    label and leaves the name the label would have had.
    """
    pieces = []
    last = 0
    tagged = 0
    position = 0
    while True:
        match = step_metadata._match_outside(text, _NAUO, position)
        if match is None:
            break
        opening = match.end() - 1
        inside = step_metadata._list_at(text, opening)
        if inside is None:
            break
        position = opening + len(inside) + 2
        arguments = step_metadata._arguments(inside)
        if len(arguments) < 5:
            continue
        arguments[2] = "'%s%s'" % (TAG % int(match.group(1)), label_source(arguments))
        pieces.append(text[last : opening + 1])
        pieces.append(",".join(arguments))
        last = opening + 1 + len(inside)
        tagged += 1
    pieces.append(text[last:])
    return "".join(pieces), tagged


@contextlib.contextmanager
def tagged(path, text=None):
    """A copy of the STEP file at 'path' with its occurrences tagged (see 'tag_text'), for the 'with' block.

    'text' is the file as it was read already, when it was: the copy is then of
    the very text whose records the caller has read, even if the file was
    replaced since.
    """
    if text is None:
        with open(path, "rb") as f:
            # Part 21 is 7-bit text with escapes for anything else, so latin-1
            # is a lossless way to get at it as a string and back.
            text = f.read().decode("latin-1")
    text, _ = tag_text(step_metadata._without_comments(text))
    handle, copy = tempfile.mkstemp(prefix="partcad-occurrences-", suffix=os.path.splitext(path)[1] or ".step")
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(text.encode("latin-1"))
        yield copy
    finally:
        try:
            os.remove(copy)
        except OSError:
            pass


def untag(name):
    """(the occurrence record a tagged label name states, the name it would have had); (None, name) if untagged."""
    match = _UNTAG.match(name or "")
    if match is None:
        return None, name
    return int(match.group(1)), match.group(2)


# -- tying it to what an import found ---------------------------------------


def resolve(mechanism, found):
    """Which occurrences each link claims, given how many times each was found.

    'found' maps an occurrence record to the number of nodes an import found
    for it. Returns ``(claims, warnings)``: ``claims`` maps a link's name to
    ``{"occurrences": [...], "root": bool, "frame": <occurrence> | "root"}``,
    or is None when the mechanism cannot be put on what was found at all -- an
    occurrence nothing was found for, or found more than once, or claimed by
    two links -- with the reason among the warnings.

    A link made of a *definition* is made of the occurrence that uses it, when
    exactly one does, and of the whole assembly when it is the root's.
    """
    warnings = []
    occurrences = mechanism["occurrences"]
    used = {}
    for occurrence, relation in occurrences.items():
        used.setdefault(relation["related"], []).append(occurrence)
    relating = {relation["relating"] for relation in occurrences.values()}
    related = set(used)

    def member_occurrence(member):
        kind, record = member
        if kind == "occurrence":
            return record
        if record in relating and record not in related:
            return "root"
        users = used.get(record, [])
        if len(users) == 1:
            return users[0]
        warnings.append(
            "#%d is used %d times in the assembly, so a link made of it is not one rigid body: the mechanism is "
            "left out" % (record, len(users))
        )
        return None

    claims = {}
    claimed_by = {}
    for link in mechanism["links"].values():
        if not link["members"]:
            continue
        claim = {"occurrences": [], "root": False, "frame": None}
        for member in link["members"]:
            occurrence = member_occurrence(member)
            if occurrence is None:
                return None, warnings
            if occurrence == "root":
                claim["root"] = True
            else:
                count = found.get(occurrence, 0)
                if count != 1:
                    warnings.append(
                        "The link '%s' is made of the occurrence #%d, which the import found %d times: the "
                        "mechanism is left out" % (link["name"], occurrence, count)
                    )
                    return None, warnings
                if claimed_by.get(occurrence, link["name"]) != link["name"]:
                    warnings.append(
                        "The occurrence #%d is in both '%s' and '%s': the mechanism is left out"
                        % (occurrence, claimed_by[occurrence], link["name"])
                    )
                    return None, warnings
                # A link can name one occurrence twice -- itself, and the
                # definition only it uses -- and is made of it once.
                if occurrence not in claimed_by:
                    claimed_by[occurrence] = link["name"]
                    claim["occurrences"].append(occurrence)
            if member == link["frame"]:
                claim["frame"] = occurrence
        claims[link["name"]] = claim
    if sum(1 for claim in claims.values() if claim["root"]) > 1:
        warnings.append("More than one link is the whole assembly: the mechanism is left out")
        return None, warnings
    return claims, warnings
