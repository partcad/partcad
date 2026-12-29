#
# OpenVMP, 2026
#
# Licensed under Apache License, Version 2.0.
#

"""The non-geometric half of a connection declared in an ASSY file.

The 'connect' and 'connectPorts' sections say *where* an object ends up. The
two sections handled here say *how* the assembler is expected to get it there
('how') and carry free-form context that nothing in the toolchain acts upon
('comment').

'comment' is supplementary context for a human or an LLM reading the assembly.
It is never parsed and never required to assemble anything: every instruction
that the assembler needs must be codified in the other ASSY fields.
"""

import math
import typing

from partcad_utils import tool_kinds
from partcad_utils.utils import normalize_resource_path, parse_parameterized_name, split_resource_path

from . import logging as pc_logging

if typing.TYPE_CHECKING:
    from .context import Context
    from .shape import Shape

# 'how' defaults. See 'docs/source/assy.rst' for the units and the semantics.
# The units are SI, except for lengths, which are in millimetres like everywhere
# else in PartCAD. A push is a linear force (N); a turn is a torque (N*m).
DEFAULT_PUSH_FORCE_MAX = 5.0  # N
DEFAULT_TURN_DIRECTION = "cw"  # clockwise
DEFAULT_TURN_TORQUE_MAX = 0.0  # N*m
DEFAULT_THREAD_STEP = 0.0  # mm

# 'pushDistance' has no fixed default: it is derived from the object that is
# being connected, as this multiple of its own length along the Z axis of the
# interface that it is connected by.
PUSH_DISTANCE_FACTOR = 1.5

DEFAULT_HOLD_FORCE_MIN = 3.0  # N
DEFAULT_HOLD_FORCE_MAX = 7.0  # N

TURN_DIRECTION_CW = "cw"
TURN_DIRECTION_CCW = "ccw"
TURN_DIRECTIONS = (TURN_DIRECTION_CW, TURN_DIRECTION_CCW)

# The fields of 'how' that are recognized. Anything else is a typo worth reporting.
HOW_FIELDS = (
    "stage",
    "pushForceMin",
    "pushForceMax",
    "pushDistance",
    "turnDirection",
    "turnTorqueMax",
    "threadStep",
    "selfScrew",
    "snapIn",
    "tool",
    "holdWith",
    "holdWithInstance",
    "holdWithForce",
    "holdWithForceMin",
    "holdWithForceMax",
    "holdTo",
    "holdToInstance",
    "holdToForce",
    "holdToForceMin",
    "holdToForceMax",
)

# The fields of 'how' that say how the object is brought into place - pushed,
# turned, screwed, snapped - as opposed to when ('stage'), with what ('tool') or
# by what it is held ('hold*'). A step somebody has to perform has to have one of these said about
# it, here or by the mating or the interfaces it is connected by: see
# 'ConnectHow.motion_declared()'.
HOW_MOTION_FIELDS = (
    "pushForceMin",
    "pushForceMax",
    "pushDistance",
    "turnDirection",
    "turnTorqueMax",
    "threadStep",
    "selfScrew",
    "snapIn",
)

# Fields that were renamed, and the field that replaces each of them. They are
# still accepted, so that the ASSY files written against the earlier spelling
# keep working, but they are reported so that they can be fixed.
HOW_FIELDS_DEPRECATED = {
    # A push is a force, not a torque: the value is in newtons either way, but
    # the name said otherwise.
    "pushTorqueMax": "pushForceMax",
}

# The 'connect:' subsection of a part or an assembly in 'partcad.yaml': what
# that object contributes to every connection it takes part in, and what the
# 'holdWith*'/'holdTo*' fields inherit when the ASSY file does not give one.
CONFIG_CONNECT = "connect"
CONFIG_HOLD = "hold"
CONFIG_HOLD_INSTANCE = "holdInstance"
CONFIG_HOLD_FORCE = "holdForce"
CONFIG_HOLD_FORCE_MIN = "holdForceMin"
CONFIG_HOLD_FORCE_MAX = "holdForceMax"

# The fields that subsection may carry. Anything else is a typo worth reporting.
CONNECT_FIELDS = (
    CONFIG_HOLD,
    CONFIG_HOLD_INSTANCE,
    CONFIG_HOLD_FORCE,
    CONFIG_HOLD_FORCE_MIN,
    CONFIG_HOLD_FORCE_MAX,
)


def connect_config(item: typing.Optional["Shape"], where: typing.Optional[str] = None):
    """The 'connect:' subsection of a part or assembly definition, or an empty one."""
    config = getattr(item, "config", None) or {}
    if not isinstance(config, dict):
        return {}
    section = config.get(CONFIG_CONNECT, None)
    if section is None:
        return {}
    if not isinstance(section, dict):
        pc_logging.error("%s: 'connect' must be a section, ignoring: %s" % (where or "connect", section))
        return {}
    for field in section.keys():
        if field not in CONNECT_FIELDS:
            pc_logging.error("%s: unknown 'connect' field, ignoring: %s" % (where or "connect", field))
    return section


def _as_number(value, field, where):
    """The value as a non-negative float, or None with the problem reported."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        pc_logging.error("%s: '%s' must be a number, using the default: %s" % (where, field, value))
        return None
    if value < 0.0:
        pc_logging.error("%s: '%s' must not be negative, using the default: %s" % (where, field, value))
        return None
    return float(value)


def _push_direction(mated_frame):
    """The direction an object travels while it is pushed into place.

    'mated_frame' is the interface the object is connected by, once the object
    is in place, in the assembly's coordinates. The connection puts that frame
    face to face with the target's - 'assembly_factory_assy' turns the object
    around to mate the two - so the object arrives travelling along the frame's
    **negative** Z axis, which is the target interface's positive Z.

    That the positive Z of an interface points into the object it belongs to is
    what the examples encode: 'examples/feature_interface' places both faces of
    the same 3mm bracket as instances of one interface, the 'outer' one at z=0
    unrotated and the 'inner' one at z=3 turned around, so the two axes point at
    each other through the material. A screw connected to either face therefore
    travels along that face's positive Z to get in.
    """
    if mated_frame is None:
        return None
    axis = mated_frame.rotate_vector((0.0, 0.0, -1.0))
    length = math.sqrt(sum(value * value for value in axis))
    if length == 0.0:
        return None
    # Rounded because the quaternion math leaves 1e-17 dust on the components
    # that are meant to be zero, and this ends up in the assembly's documents.
    unit = [round(value / length, 12) for value in axis]
    return tuple(0.0 if value == 0.0 else value for value in unit)


def _as_list(value):
    """Normalize a scalar-or-list configuration value into a list."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [item for item in value if item is not None]
    return [value]


class ConnectHold:
    """One interface (and the instance of it) to hold an object by while connecting."""

    def __init__(self, interface: str, instance=None):
        self.interface = interface
        self.instance = instance

    def info(self):
        return {"interface": self.interface, "instance": self.instance}

    def __eq__(self, other):
        if not isinstance(other, ConnectHold):
            return NotImplemented
        return self.interface == other.interface and self.instance == other.instance

    def __repr__(self):
        if self.instance:
            return "%s[%s]" % (self.interface, self.instance)
        return str(self.interface)


def _mating_between(source_interface, target_interface):
    """The mating that governs this pair of interfaces, or None.

    Declared between the two themselves or between anything either is a drop-in
    for, which is how it is found when a part implements 'm4-thru-3' and the
    mating was declared on 'm4-opening'. Everything is read through 'getattr'
    because this runs against whatever the caller hands it, including the
    stand-ins a test uses.
    """
    project = getattr(source_interface, "project", None)
    ctx = getattr(project, "ctx", None)
    if ctx is None or not hasattr(ctx, "get_mate"):
        return None

    def ends(interface):
        names = set()
        full_name = getattr(interface, "full_name", None)
        if full_name is not None:
            names.add(full_name)
        try:
            names |= set(interface.compatible_with)
        except Exception:
            pass
        return names

    for source_name in ends(source_interface):
        for target_name in ends(target_interface):
            mating = ctx.get_mate(source_name, target_name)
            if mating is not None:
                return mating
    return None


def _read_tools(value, package):
    """What 'how: tool:' names, as '(names, problems)'.

    One tool or a list of them, each either a type of tool ('driver'), which is
    whichever of that type the user keeps in their shop, or an object, by its
    path as any other is named: one of 'package' where it says no package. The
    objects come back under their full names. Whether each is the tool it is
    taken for is not looked at here ('tool.wanted_async'): that takes the package it
    is in, which nothing else about putting the assembly together needs.
    """
    tools = []
    problems = []
    for one in _as_list(value):
        if not isinstance(one, str) or not one.strip():
            problems.append("'how.tool' is a type of tool or the path of one, not %r" % (one,))
            continue
        name = one.strip()
        if name in tool_kinds.BY_NAME:
            if name not in tool_kinds.ASSEMBLES:
                problems.append(
                    "'how.tool' is what the objects are put together with, and a '%s' puts nothing together; "
                    "the types that do are: %s" % (name, ", ".join(tool_kinds.ASSEMBLES))
                )
                continue
        else:
            name = normalize_resource_path(package or "", name if ":" in name else ":" + name)
        if name not in tools:
            tools.append(name)
    return tools, problems


class ConnectHow:
    """The 'how' section of a 'connect' or 'connectPorts' node.

    Everything here is optional in the ASSY file: an omitted field, and an
    omitted 'how' section altogether, mean the documented default.

    Units: 'pushForceMax' is a linear force in newtons (N), 'turnTorqueMax' is a
    torque in newton-metres (N*m), and 'threadStep' is a length in millimetres
    (mm), matching the length unit used everywhere else in PartCAD.
    """

    def __init__(self, config=None, where: str = "connect", package: typing.Optional[str] = None):
        """'package' is the one the file is in, which a 'tool' that names no package of its own is one of."""
        self.where = where
        self.specified = config is not None

        if config is None:
            config = {}
        elif not isinstance(config, dict):
            pc_logging.error("%s: 'how' must be a section, ignoring: %s" % (where, config))
            config = {}

        config = dict(config)
        for old_field, new_field in HOW_FIELDS_DEPRECATED.items():
            if old_field not in config:
                continue
            pc_logging.warning("%s: 'how.%s' is deprecated, use 'how.%s'" % (where, old_field, new_field))
            # The new spelling wins if the file happens to carry both.
            config.setdefault(new_field, config.pop(old_field))

        for field in config.keys():
            if field not in HOW_FIELDS:
                pc_logging.error("%s: unknown 'how' field, ignoring: %s" % (where, field))

        # What the ASSY file said, field by field: a mating's 'how' fills in
        # every motion field this does not state (see 'resolve()').
        self._stated = set(config.keys())

        # Whether this connection's own 'how' says how the object moves into
        # place. What else says it is found as the connection is resolved
        # ('motion_sources').
        self._motion_in_how = any(field in config for field in HOW_MOTION_FIELDS)
        self.motion_sources = ["how"] if self._motion_in_how else []

        self.stage = self._stage(config)
        self.push_force_max = self._number(config, "pushForceMax", DEFAULT_PUSH_FORCE_MAX)
        # option: "pushForceMin"
        # description: the least force, in newtons, the object is pressed against
        #              the one it is connected to with, for as long as the two
        #              are joined: what keeps a pressed joint pressed. With a
        #              negative 'moveZ' in 'toParams' or 'withParams', which takes
        #              the object into the other past where their ports meet
        #              (a positive one is a gap), it says that the force presses
        #              them that far into each other: they overlap there, which
        #              stands for one or both deformed from the shape they are
        #              designed as, and the interference check expects it of
        #              this joint (see 'interference._pressed_into').
        # values: number, at most 'pushForceMax'
        # default: none
        self.push_force_min = self._number(config, "pushForceMin", None)
        self.turn_direction = self._turn_direction(config)
        self.turn_torque_max = self._number(config, "turnTorqueMax", DEFAULT_TURN_TORQUE_MAX)
        # option: "snapIn"
        # description: whether this joint is made by pushing one part past a
        #              feature on the other that springs back behind it - a
        #              clip, a barb, a detent. Getting past it means the two
        #              solids pass through each other on the way, and in a
        #              model that holds no springs they stay that way.
        # values: boolean
        # default: taken from the mating of the two interfaces; see 'resolve()'
        self.snap_in, self.snap_in_specified = self._flag(config, "snapIn")

        # option: "selfScrew"
        # description: whether this joint is made by one part cutting its own
        #              thread in the other. An interface can say this of itself
        #              - a self-tapping screw is one wherever it is used - but
        #              a plain screw driven into soft material cuts a thread
        #              there too, and that is a fact about this joint rather
        #              than about the screw.
        # values: boolean
        # default: taken from the interfaces being connected; see 'resolve()'
        self.self_screw, self.self_screw_specified = self._flag(config, "selfScrew")

        # option: "tool"
        # description: what the objects are put together with: the screwdriver
        #              that drives this screw, the vise that holds the bracket
        #              meanwhile. Either a type of tool, which is the one of
        #              that type in the shop of whoever builds it, or the part or
        #              the assembly that is the tool, by its path.
        # values: string or list of strings
        # default: none
        self.tools, self._tool_problems = _read_tools(config.get("tool", None), package)
        # Who names them: a tool may be its own package's alone (see 'partcad.privacy').
        self.package = package

        # 'threadStep' is inherited from the interfaces being connected when the
        # ASSY file does not give one: see 'resolve()'.
        declared_thread_step = self._number(config, "threadStep", None)
        self.thread_step_specified = declared_thread_step is not None
        self.thread_step = DEFAULT_THREAD_STEP if declared_thread_step is None else declared_thread_step

        # 'pushDistance' is derived from the object's own geometry when the ASSY
        # file does not give it. That needs a CAD runtime, which instantiating an
        # assembly otherwise does not, so it is left for 'resolve_push_distance()'
        # to fill in on demand rather than computed here.
        self.push_distance = self._number(config, "pushDistance", None)
        self.push_distance_specified = self.push_distance is not None
        self._push_item = None
        self._push_frame = None

        # The direction the object travels while it is pushed into place, in the
        # assembly's coordinates. Deduced from the connection: see 'resolve()'.
        self.push_direction = None

        # The requested holds, before they are matched against the objects being
        # connected. 'resolve()' turns these into 'ConnectHold' lists.
        self._hold_with_spec = _as_list(config.get("holdWith", None))
        self._hold_with_instance_spec = _as_list(config.get("holdWithInstance", None))
        self._hold_to_spec = _as_list(config.get("holdTo", None))
        self._hold_to_instance_spec = _as_list(config.get("holdToInstance", None))

        self.hold_with: list[ConnectHold] = []
        self.hold_to: list[ConnectHold] = []

        # The holding forces, before the object-level defaults are folded in.
        self._hold_force_spec = {
            "holdWith": (
                config.get("holdWithForceMin", None),
                config.get("holdWithForceMax", None),
                config.get("holdWithForce", None),
            ),
            "holdTo": (
                config.get("holdToForceMin", None),
                config.get("holdToForceMax", None),
                config.get("holdToForce", None),
            ),
        }
        self.hold_with_force_min = DEFAULT_HOLD_FORCE_MIN
        self.hold_with_force_max = DEFAULT_HOLD_FORCE_MAX
        self.hold_to_force_min = DEFAULT_HOLD_FORCE_MIN
        self.hold_to_force_max = DEFAULT_HOLD_FORCE_MAX
        self.hold_force_specified = False

        # What makes these instructions invalid, for 'pc qual test' to report. Every
        # one of them is also repaired in place, so that an assembly still
        # builds; the list is what says the repair happened.
        self.problems: list[str] = []
        self._report_tools()

    def _report_tools(self):
        for problem in self._tool_problems:
            self._problem(problem)

    def _flag(self, config, field):
        """One of the boolean options, as '(value, was it stated)'.

        Only a real boolean counts as stating it. 'bool("false")' is True, so
        taking the value as given would make a quoted 'false' - or a 'no' that
        YAML 1.2 keeps as a string where YAML 1.1 would have made it a boolean -
        mean the opposite of what it reads like, and 'specified' would then stop
        the interfaces from being consulted at all. Anything else is reported
        and left unstated, so the mating and the interfaces decide as though the
        line were not there.
        """
        value = config.get(field, None) if config else None
        if value is None:
            return False, False
        if isinstance(value, bool):
            return value, True
        pc_logging.error("%s: 'how.%s' must be true or false, ignoring: %r" % (self.where, field, value))
        return False, False

    def _check_push_forces(self):
        """Record it as a problem when 'pushForceMin' is more than the most the object may be pushed with.

        Asked once the connection is resolved, so that it is held to the
        'pushForceMax' it ends up with, a mating's included. A negative one
        never gets this far: '_number' refuses it as it does any negative
        quantity of 'how'.
        """
        if self.push_force_min is None or self.push_force_max is None:
            return
        if self.push_force_min > self.push_force_max:
            self._problem(
                "'how.pushForceMin' (%g N) is more than 'how.pushForceMax' (%g N)"
                % (self.push_force_min, self.push_force_max)
            )

    def _number(self, config, field, default):
        value = config.get(field, None)
        if value is None:
            return default
        number = _as_number(value, "how." + field, self.where)
        return default if number is None else number

    def _stage(self, config):
        value = config.get("stage", None)
        if value is None:
            return None
        if isinstance(value, str) and value != "":
            return value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            # A stage is a label, not a quantity, but a bare number in YAML is a
            # natural thing to write and unambiguous to name.
            return str(value)
        pc_logging.error("%s: 'how.stage' must be a non-empty string, ignoring: %s" % (self.where, value))
        return None

    def _turn_direction(self, config):
        value = config.get("turnDirection", None)
        if value is None:
            return DEFAULT_TURN_DIRECTION
        if isinstance(value, str) and value.lower() in TURN_DIRECTIONS:
            return value.lower()
        pc_logging.error(
            "%s: 'how.turnDirection' must be one of %s, using the default: %s"
            % (self.where, str(list(TURN_DIRECTIONS)), value)
        )
        return DEFAULT_TURN_DIRECTION

    def resolve(
        self,
        source_item=None,
        target_item=None,
        source_frame=None,
        mated_frame=None,
        source_interface=None,
        target_interface=None,
        source_port=None,
        target_port=None,
    ):
        """Match the requested holds against the objects that are being connected.

        'source_item' is the object that is being added to the assembly (the
        'with' end), 'target_item' is the object it is connected to (the 'to'
        end). Either may be missing, in which case that end is resolved as far
        as the ASSY file alone allows.

        'source_frame' is the placement of the interface that the source object
        is connected by, in that object's own coordinates. It is what a derived
        'pushDistance' is measured along, and is remembered rather than used
        here: see 'resolve_push_distance()'.

        'mated_frame' is that same interface once the object is in place, in the
        assembly's coordinates. It is what the push direction is deduced from.

        'source_interface' and 'target_interface' are the two interface objects
        being mated. They are what an unspecified 'threadStep' is inherited from.

        'source_port' and 'target_port' are the two ports that meet. A port that
        cuts its own way in ('selfScrew' on the port) says so for this joint
        whether or not the interfaces are known - and for a connection that
        names ports alone, they are not.
        """
        self.problems = list(self._tool_problems)
        self.motion_sources = ["how"] if self._motion_in_how else []
        self._inherit_mating_how(_mating_between(source_interface, target_interface))
        # Once the mating has said what it says: a 'pushForceMax' it supplies is
        # the one a stated 'pushForceMin' is held to, not the default.
        self._check_push_forces()
        self._push_item = source_item
        self._push_frame = source_frame
        self.push_direction = _push_direction(mated_frame)
        self._resolve_thread_step(source_interface, target_interface, source_port, target_port)
        self._resolve_snap_in(source_interface, target_interface)

        self.hold_with = _resolve_holds(
            self._hold_with_spec,
            self._hold_with_instance_spec,
            source_item,
            self.where,
            "holdWith",
        )
        self.hold_to = _resolve_holds(
            self._hold_to_spec,
            self._hold_to_instance_spec,
            target_item,
            self.where,
            "holdTo",
        )

        specified = False
        for side, item in (("holdWith", source_item), ("holdTo", target_item)):
            minimum, maximum, was_specified = self._hold_force(side, item)
            specified = specified or was_specified
            if side == "holdWith":
                self.hold_with_force_min, self.hold_with_force_max = minimum, maximum
            else:
                self.hold_to_force_min, self.hold_to_force_max = minimum, maximum
        self.hold_force_specified = specified
        return self

    def _resolve_snap_in(self, source_interface, target_interface):
        """Whether this joint is made by pushing one part past the other.

        Said on the mating when it is true of the pairing wherever they meet -
        a bore pushed onto a thread rather than screwed along it, a stud into
        the hole that grips it - and on this connection's 'how' when it is true
        of this joint alone. The more specific one wins, so a 'how' that says
        either way is left as it is.
        """
        mating = _mating_between(source_interface, target_interface)
        if getattr(mating, "snap_in", False):
            self._motion_from("mating")
        if self.snap_in_specified:
            return
        self.snap_in = bool(getattr(mating, "snap_in", False))

    def _resolve_thread_step(self, source_interface, target_interface, source_port=None, target_port=None):
        """Inherit 'threadStep' from the interfaces, and check that they agree.

        Two interfaces that are screwed together have to share a thread, unless
        one of them cuts its own - a self-tapping screw, or the plain hole it
        goes into. When they disagree and neither does, the connection cannot be
        made as described, so it is reported and the thread is left unset.

        An end cuts its own when its interface says so or when the port it
        meets the other end by does. The port is the one of the two that a
        connection naming ports alone knows about.
        """
        ends = []
        cut_by_an_interface = False
        cut_by_a_port = False
        for side, interface, port in (
            ("with", source_interface, source_port),
            ("to", target_interface, target_port),
        ):
            if interface is None and port is None:
                continue
            step = (
                interface.get_thread_step() if interface is not None and hasattr(interface, "get_thread_step") else None
            )
            by_interface = (
                bool(interface.get_self_screw())
                if interface is not None and hasattr(interface, "get_self_screw")
                else False
            )
            by_port = bool(getattr(port, "self_screw", False))
            cut_by_an_interface = cut_by_an_interface or by_interface
            cut_by_a_port = cut_by_a_port or by_port
            ends.append((side, None if step is None else float(step), by_interface or by_port))

        declared = {side: step for side, step, _ in ends if step is not None}
        # Three levels say whether this joint cuts its own thread, and the more
        # specific one wins. An end knows when it is true wherever that end is
        # used - its interface does, and so does the port it meets the other
        # end by; the mating knows when it is true of this pairing - a screw in
        # a tapped hole cuts nothing and the same screw in a pilot hole cuts its
        # own thread, so only the pairing can tell them apart; and 'how' knows
        # when it is true of this joint alone.
        mating = _mating_between(source_interface, target_interface)
        cuts_its_own = any(self_screw for _, _, self_screw in ends) or bool(getattr(mating, "self_screw", False))
        if getattr(mating, "self_screw", False):
            self._motion_from("mating")
        if cut_by_a_port:
            self._motion_from("port")
        if declared or cut_by_an_interface:
            # A thread, or a thread cut, is how the object goes in: turned.
            self._motion_from("interface")
        if not self.self_screw_specified:
            self.self_screw = cuts_its_own
        # Against the resolved answer rather than the interfaces' own: a mating
        # or a 'how' that says this joint cuts its own thread is the more
        # specific statement, and a joint that cuts its own thread is under no
        # obligation to match one.
        if len(set(declared.values())) > 1 and not self.self_screw:
            self._problem(
                "the interfaces disagree about 'threadStep' (%s) and neither declares 'selfScrew'"
                % ", ".join("%s: %s" % (side, step) for side, step in sorted(declared.items()))
            )
            return

        if self.thread_step_specified:
            # What the ASSY file says about this one connection wins.
            return

        # The thread of the end that has to match one is the thread that gets
        # cut; failing that, the one the self-tapping end brings with it. The
        # object being added comes first, so a screw defines the thread of the
        # plain hole it goes into rather than the other way round.
        matched = [step for _, step, self_screw in ends if step is not None and not self_screw]
        brought = [step for _, step, _ in ends if step is not None]
        candidates = matched or brought
        if candidates:
            self.thread_step = candidates[0]

    def _inherit_mating_how(self, mating):
        """Take every motion field this connection does not state from the mating's 'how'.

        Field by field: an ASSY 'how' that gives only 'turnTorqueMax' still
        gets the mating's thread and push force. What the mating states counts
        as stated - it is more specific than what the interfaces imply, so a
        mating's 'threadStep' is not then replaced by theirs.
        """
        how = getattr(mating, "how", None) or {}
        inherited = {field: value for field, value in how.items() if field not in self._stated}
        if not inherited:
            return
        self._motion_from("mating")
        if "pushForceMax" in inherited:
            self.push_force_max = self._number(inherited, "pushForceMax", self.push_force_max)
        if "pushForceMin" in inherited:
            self.push_force_min = self._number(inherited, "pushForceMin", self.push_force_min)
        if "turnDirection" in inherited:
            self.turn_direction = self._turn_direction(inherited)
        if "turnTorqueMax" in inherited:
            self.turn_torque_max = self._number(inherited, "turnTorqueMax", self.turn_torque_max)
        if "pushDistance" in inherited:
            distance = self._number(inherited, "pushDistance", None)
            if distance is not None:
                self.push_distance = distance
                self.push_distance_specified = True
        if "threadStep" in inherited:
            step = self._number(inherited, "threadStep", None)
            if step is not None:
                self.thread_step = step
                self.thread_step_specified = True
        if "snapIn" in inherited:
            value, stated = self._flag(inherited, "snapIn")
            if stated:
                self.snap_in, self.snap_in_specified = value, True
        if "selfScrew" in inherited:
            value, stated = self._flag(inherited, "selfScrew")
            if stated:
                self.self_screw, self.self_screw_specified = value, True

    def _motion_from(self, source):
        if source not in self.motion_sources:
            self.motion_sources.append(source)

    def motion_declared(self) -> bool:
        """Whether anything says how the object is brought into place.

        This connection's own 'how' - any of 'HOW_MOTION_FIELDS' - or the
        mating of the two interfaces it connects ('snapIn', 'selfScrew'), or
        those interfaces themselves (a 'threadStep', a 'selfScrew'), or the
        ports that meet (a 'selfScrew'). Without
        any of them every field takes its default, which is a complete
        description for a machine to fill in and none at all for the person
        doing the step: whether it is pushed, snapped or screwed in is not said.
        """
        return bool(self.motion_sources)

    def _problem(self, message):
        """Record what makes these instructions invalid, and report it."""
        self.problems.append(message)
        pc_logging.error("%s: %s" % (self.where, message))

    def _hold_force(self, side, item: typing.Optional["Shape"]):
        """The force range to hold one end of the connection with, in newtons.

        The ASSY file wins over the object's own definition, and the bound
        specific field ('...Min'/'...Max') wins over the one that sets both at
        once. Failing all four, the documented defaults apply.
        """
        how_min, how_max, how_both = self._hold_force_spec[side]
        config = connect_config(item, self.where)
        object_both = (config.get(CONFIG_HOLD_FORCE, None), CONFIG_HOLD_FORCE)
        how_both = (how_both, "how.%sForce" % side)

        minimum, min_specified = self._first_number(
            [
                (how_min, "how.%sForceMin" % side),
                how_both,
                (config.get(CONFIG_HOLD_FORCE_MIN, None), CONFIG_HOLD_FORCE_MIN),
                object_both,
            ],
            DEFAULT_HOLD_FORCE_MIN,
        )
        maximum, max_specified = self._first_number(
            [
                (how_max, "how.%sForceMax" % side),
                how_both,
                (config.get(CONFIG_HOLD_FORCE_MAX, None), CONFIG_HOLD_FORCE_MAX),
                object_both,
            ],
            DEFAULT_HOLD_FORCE_MAX,
        )

        if minimum > maximum:
            self._problem(
                "'%sForceMin' is above '%sForceMax' (%s > %s), using the defaults" % (side, side, minimum, maximum)
            )
            return DEFAULT_HOLD_FORCE_MIN, DEFAULT_HOLD_FORCE_MAX, False
        return minimum, maximum, min_specified or max_specified

    def _first_number(self, candidates, default):
        """The first of '(value, field)' that is a usable number, and whether there was one."""
        for value, field in candidates:
            if value is None:
                continue
            number = _as_number(value, field, self.where)
            if number is not None:
                return number, True
        return default, False

    async def resolve_push_distance(self, ctx: typing.Optional["Context"]):
        """Fill in 'push_distance' from the object's geometry, if it was not given.

        The default is 'PUSH_DISTANCE_FACTOR' times the object's own length
        along the Z axis of the interface it is connected by. Measuring that
        needs the object's geometry, and therefore a CAD runtime, so this is
        never done while the assembly is merely being instantiated. Failure to
        measure leaves the distance unresolved rather than failing the assembly:
        'how' is guidance for the assembler, not geometry.
        """
        if self.push_distance is not None:
            return self.push_distance
        if ctx is None or self._push_item is None:
            return None

        try:
            shape = await self._push_item.get_wrapped(ctx)
            if shape is None:
                return None
            length = await _measure_extent_z(ctx, self._push_item, shape, self._push_frame)
            if length is None:
                return None
            self.push_distance = PUSH_DISTANCE_FACTOR * length
        except Exception as e:
            pc_logging.debug("%s: failed to derive 'how.pushDistance': %s" % (self.where, e))
            return None
        return self.push_distance

    def is_default(self):
        """Whether the ASSY file said nothing at all about how to connect."""
        return not self.specified and not self.hold_with and not self.hold_to and not self.hold_force_specified

    def info(self):
        info = {
            "pushForceMax": self.push_force_max,
            # None means "not derived yet": see 'resolve_push_distance()'.
            "pushDistance": self.push_distance,
            "pushDirection": None if self.push_direction is None else list(self.push_direction),
            "turnDirection": self.turn_direction,
            "turnTorqueMax": self.turn_torque_max,
            "threadStep": self.thread_step,
            "holdWithForceMin": self.hold_with_force_min,
            "holdWithForceMax": self.hold_with_force_max,
            "holdToForceMin": self.hold_to_force_min,
            "holdToForceMax": self.hold_to_force_max,
        }
        if self.push_force_min is not None:
            info["pushForceMin"] = self.push_force_min
        if self.stage is not None:
            info["stage"] = self.stage
        if self.tools:
            info["tool"] = list(self.tools)
        if self.hold_with:
            info["holdWith"] = [hold.info() for hold in self.hold_with]
        if self.hold_to:
            info["holdTo"] = [hold.info() for hold in self.hold_to]
        return info


def check_stage_sequence(node_list, where: str):
    """Report a 'how.stage' that is not one uninterrupted run of nodes.

    Consecutive nodes sharing a stage are the ones expected to be connected at
    the same time, so a stage that starts, is interrupted by another one, and
    then resumes does not mean what its author is likely to think it means.
    """
    seen = set()
    previous = None
    for node in node_list:
        if not isinstance(node, dict):
            continue
        connect = node.get("connect", None) or node.get("connectPorts", None)
        how = connect.get("how", None) if isinstance(connect, dict) else None
        stage = how.get("stage", None) if isinstance(how, dict) else None

        if stage != previous:
            if stage is not None and stage in seen:
                pc_logging.warning(
                    "%s: 'how.stage' is not contiguous, so its steps are not sequential: %s" % (where, stage)
                )
            if stage is not None:
                seen.add(stage)
            previous = stage


# Derived push distances, keyed by the object measured and the frame it was
# measured in. One assembly typically connects the very same part through the
# very same interface many times over (every screw in a bolt pattern), and each
# measurement is a round trip to a sandboxed CAD runtime.
_extent_cache = {}


def _measure_key(item: "Shape", shape, frame):
    shape_hash = getattr(item, "hash", None)
    identity = None
    if shape_hash is not None:
        try:
            identity = shape_hash.get()
        except Exception:
            identity = None
    if identity is None:
        identity = "%s:%s" % (getattr(item, "project_name", None), getattr(item, "name", None))
    return (identity, None if frame is None else tuple(map(tuple, frame.as_packed()[:2])) + (frame.as_packed()[2],))


def _cacheable(item: "Shape") -> bool:
    """Whether what the object measures may outlive this process (see 'measure').

    An object that is not a shape says nothing about it, and is measured on the
    envelope it handed over like anything else.
    """
    cacheable = getattr(item, "artifacts_cacheable", None)
    return bool(cacheable()) if callable(cacheable) else True


async def _measure_extent_z(ctx: "Context", item: "Shape", shape, frame):
    """The object's length along the Z axis of 'frame', measured at most once."""
    from . import measure

    key = _measure_key(item, shape, frame)
    if key in _extent_cache:
        return _extent_cache[key]
    length = await measure.extent_z(ctx, shape, frame, cacheable=_cacheable(item))
    _extent_cache[key] = length
    return length


def _resolve_holds(interfaces_spec, instances_spec, item: typing.Optional["Shape"], where, field):
    """Turn the requested (or defaulted) hold interfaces into 'ConnectHold' objects."""

    defaults = _HoldDefaults(item)

    explicit = len(interfaces_spec) > 0
    if not explicit:
        # The object's own 'hold' is the default for this connection.
        interfaces_spec = defaults.interfaces
    if not interfaces_spec:
        # Neither the ASSY file nor the object itself says how to hold it.
        return []

    if len(instances_spec) > len(interfaces_spec):
        pc_logging.error(
            "%s: 'how.%sInstance' lists more instances than there are interfaces to hold by" % (where, field)
        )

    available = _item_interfaces(item)

    holds = []
    for index, interface in enumerate(interfaces_spec):
        resolved = _match_interface(interface, available, item)
        if resolved is None:
            if available and explicit:
                pc_logging.error(
                    "%s: 'how.%s': the object does not implement the interface: %s" % (where, field, interface)
                )
            resolved = interface

        requested = instances_spec[index] if index < len(instances_spec) else None
        instance = _resolve_instance(resolved, requested, defaults, available, where, field)
        holds.append(ConnectHold(resolved, instance))

    return holds


class _HoldDefaults:
    """The 'hold' and 'holdInstance' fields of a part or assembly definition."""

    def __init__(self, item: typing.Optional["Shape"]):
        config = connect_config(item)

        self.interfaces = _as_list(config.get(CONFIG_HOLD, None))
        instances = _as_list(config.get(CONFIG_HOLD_INSTANCE, None))

        # 'holdInstance' is positional against 'hold'.
        self.by_interface = {}
        for index, interface in enumerate(self.interfaces):
            if index < len(instances):
                self.by_interface[interface] = instances[index]

        # 'holdInstance' without 'hold' applies to whichever interface is used.
        self.fallback = instances[0] if instances and not self.interfaces else None

    def instance_for(self, interface: str):
        for candidate, instance in self.by_interface.items():
            if _same_interface(candidate, interface):
                return instance
        return self.fallback


def _item_interfaces(item: typing.Optional["Shape"]):
    """The interfaces implemented by a part or an assembly, or an empty dict."""
    with_ports = getattr(item, "with_ports", None)
    if with_ports is None:
        return {}
    try:
        return with_ports.get_interfaces() or {}
    except Exception as e:
        # An object with no usable interface metadata is not a reason to fail
        # the assembly: 'how' is documentation for the assembler, not geometry.
        pc_logging.debug("Failed to enumerate the interfaces to hold by: %s" % e)
        return {}


def _short_name(interface: str):
    """The interface's name without the package it is in.

    The package ends at the first ':' before the parameters, and not at the
    last ':' anywhere: a value may hold one ('medium=//pub/std/materials:air').
    """
    if not isinstance(interface, str):
        return interface
    return split_resource_path(interface)[1]


def _spelled_one_way(interface: str):
    """The name with its parameter values spelled one way, to compare two names by.

    An interface built from parameters is implemented under the name it was
    built with, and a 'hold' naming it has to say the same values - not the
    same characters. 'nail-grip;d=4.1148' and 'nail-grip;d=4.11480' are one
    grip, and so are 'm-thru;size=4' and 'm-thru;size=4.0', or two orders of
    the same values. So the values are sorted, and each one that is a number
    is compared as the number. Nothing is looked up: what the parameters are
    declared as is the interface's business, and a value that is not a number
    is compared as the text it is.
    """
    if not isinstance(interface, str) or ";" not in interface:
        return interface
    base, values = parse_parameterized_name(interface)
    return base, tuple(sorted((name, _as_value(value)) for name, value in values.items()))


def _as_value(text: str):
    try:
        return float(text)
    except ValueError:
        return text


def _same_interface(one: str, other: str):
    if one == other:
        return True
    return _spelled_one_way(_short_name(one)) == _spelled_one_way(_short_name(other))


def _match_interface(interface, available, item: typing.Optional["Shape"] = None):
    """Find 'interface' among the ones the object implements, qualified or not.

    A parametrized one is found by its values, however they are spelled (see
    '_spelled_one_way').
    """
    if not available:
        return None
    if interface in available:
        return interface

    project_name = getattr(item, "project_name", None)
    if project_name is not None:
        qualified = project_name + ":" + str(interface)
        if qualified in available:
            return qualified

    matched = [candidate for candidate in available.keys() if _same_interface(candidate, interface)]
    if len(matched) == 1:
        return matched[0]
    if len(matched) > 1:
        pc_logging.debug("Multiple interfaces match the name '%s': %s" % (interface, matched))
    return None


def _resolve_instance(interface, requested, defaults, available, where, field):
    """Pick the instance of 'interface' to hold the object by."""
    instances = list((available.get(interface, None) or {}).keys())

    if requested is not None:
        if not instances or requested in instances:
            return requested
        pc_logging.error(
            "%s: 'how.%sInstance': the interface '%s' has no such instance: %s" % (where, field, interface, requested)
        )

    default = defaults.instance_for(interface)
    if default is not None and (not instances or default in instances):
        return default

    # Fall back to the first instance of the interface, if it is known.
    if instances:
        return instances[0]
    return None
