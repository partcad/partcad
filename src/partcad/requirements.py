#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What an object is required to be, and whether the CAD model is it.

``qual: sim:`` says what an object is supposed to *do*. ``requirements:`` says
what it is supposed to *be*, and it is written before the design is, in the
terms whoever asked for the design thinks in:

    features    a name for each thing the object has to have or do, with a
                sentence saying what. Free text, because most of what a product
                is asked for is not a number: "takes an M3 screw from either
                side", "survives a drop from a desk". A ``qual: sim:`` entry can
                name the feature it demonstrates (``feature:``), and so can a
                scenario of an engineering analysis (``fea: <name>:``, see
                'partcad.cae') -- "carries a full shelf" is demonstrated by the
                stress analysis under one, and such a scenario's ``validation:``
                is the number the feature is held to ("peak_von_mises <= 120").
                Everything else is for a reader -- a
                person, or an LLM running ``/pc:qual-test`` -- to judge against
                the renders, the bill of materials and the instructions.
                A feature that is about behaviour can say when it has to hold
                and what has to be measured then, and is then checked like
                everything below: ``conditions:``, in the vocabulary of the
                kind of scenario that can show it ('partcad.scenario_conditions'),
                and ``expect:``, criteria over what that scenario measures. One
                of the scenarios that name the feature has to **ensure** it: be
                asked under those conditions, run, pass its own ``validation:``
                and meet the expectation (see '_ensured_async').
    parameters  the parameters the object has to take, by name, and as much of
                their declaration as matters: the 'type', the range ('min' and
                'max'), the 'default' and the 'enum', each a required value --
                so 'min: 10' is a range that starts at 10 exactly, and
                'min: "<=10"' one that reaches down to 10, or further. A parameter required is
                one the design has to declare *and use*: one its script or its
                template reads, one an expression of its declaration is worked
                out from, or one PartCAD acts on itself (see
                'partcad.parameter_use'). And 'value', what the value the object
                is built with has to be -- its default, or what an instance was
                given -- which is where a constraint between parameters is
                said ('thickness: value: "<=%width / 4%"'). A 'desc' says what
                it is for, in the words of whoever asked, and is not checked.
    ports       the ports the object has to have, by name, and as much of where
                each one is as matters. Every part of that may be null, and most
                of it should be: "a port called 'top' that faces down" is a
                requirement, "a port at exactly these coordinates" is usually a
                design decision written down too early.
    interfaces  the interfaces the object has to implement, and as much of
                where each instance is as matters, in the same terms.
    physics     what the object's physical properties have to be: any of the
                fields of a 'physics:' section, in the same terms -- and its
                'dimensions', the size of its bounding box along its own X, Y
                and Z in millimetres, which no 'physics:' section states and
                PartCAD measures (see 'dimensions_async').
    match       how closely the object's volume, displacement and mass have
                to match another object's, in percent of that object's: "no
                more than 5% heavier or lighter than the bracket it replaces".
                Keyed by the other object's name, which is resolved from this
                object's package the way any reference is, and read by the rules
                'pc compare' reads two objects by (see 'partcad.compare');
                'weight' is accepted for 'mass'.
    price       what buying one of the object may cost, under the ISO 4217
                code of the currency it is in ('price: USD: "<=25"'): the total
                of its quote in that currency, each thing to order from the
                cheapest supplier quoting it in it (see 'price_async'). PartCAD
                has no exchange rate, so several currencies are alternatives,
                and the object is held to each it can be bought in. A sentence
                under 'price:' is the feature it was before the key had a
                meaning.
    has_color, has_material, has_finish, has_weight
                yes-or-no requirements on what the object is specified
                with, each true (it has to be) or false (it must not be):
                every face in a colour, every solid in a material, every face
                in a finish - each a CMF declaration that claims it can be
                had, not a picture (see 'partcad.cmf') - and a mass PartCAD
                knows, stated or worked out from a material's density. Of an
                assembly, true of every part in it. 'has_mass' is accepted for
                'has_weight'. They are what holds a part that is bought - which
                the 'cmf' check leaves alone, since its vendor decides what it
                is in - to having been specified all the same.
    has_dependencies, has_private_dependencies
                yes-or-no requirements on what the object is built from: whether
                it draws on any package but its own - and, for the second, on any
                package outside '//pub', the public index - through everything
                it is made of, all the way down (see 'partcad.object_dependencies'
                for what counts). 'has_private_dependencies: false' is how an
                object that is going to be published says that everything it
                needs is published too.

All but a feature in words alone is what ``pc qual test`` checks (the ``requirements`` test, see
'qual/basic/requirements.py'), and this module is the one place that says what they
mean -- the test, the daemon's ``requirements.check`` that the IDE's
Requirements tab is drawn from, and anything else that asks, all go through
'check_async()'.

**What a requirement value is.** Wherever a value can be required, it may be
null (no requirement), a constant (a number, a string or a boolean), or a
comparison: ``>0``, ``>=1``, ``<10``, ``<=1``, ``!0`` (not 0; ``!=0`` too) and
``=5``. Several are joined with commas, and the two kinds join differently:
constants are alternatives (``"1,2,4"`` is one of the three) and comparisons are
all required at once (``">0,<=1"`` is a value in (0, 1]). A value given both
has to be one of the constants *and* meet every comparison. Numbers are compared
with a tolerance of 'TOLERANCE', because a direction worked out from a rotation
is never exactly the one written down.

**What a constraint is.** A required value may be written in terms of the
object's parameters, with the '%...%' expressions every other part of a
declaration is written with (see 'partcad_utils.expr'): 'mass: "<=%width *
0.002%"', 'dimensions: ["%width%", null, "<=%height + 2%"]', 'price: USD:
"<=%count * 1.5%"'. Each expression is worked out over the values the object is
built with -- its defaults, or an instance's values -- and the value is then
read as it would have been written: '<=%width / 4%' with a width of 20 is
'<=5'. What a parameter requirement says of the declaration ('min', 'max',
'default') is worked out over what the declaration defaults to instead, since
it is the declaration it is held to. A parameter's 'type' and 'enum' are
names, never worked out. A value that cannot be worked out -- a parameter
nobody declares -- fails its requirement, saying why, and a report says what
each one came to beside what it was written as.

**What a location requirement is.** A port and an interface instance are
coordinate frames, and a requirement on one is three things, each of which may
be null: ``position`` (where its origin is, in millimetres, in the object's own
frame), ``direction`` (where its Z axis points -- the way the port faces) and
``angle`` (in degrees, how far it is turned about that axis). Written either as
a mapping with those three keys or, the way a port's own location is written,
as a list of three: ``[position, direction, angle]``.

The middle element of a *port's* location is the axis it is rotated about, and
of a requirement it is the direction the port faces. They are deliberately not
the same thing: "faces down" is what a requirement means, and a port facing
down is written ``[[0, 0, 0], [1, 0, 0], 180]`` -- rotated about X -- which
compared as written would say it faces along X. 'facing()' is the rule: the
direction is the frame's Z axis, and the angle is how far its X axis is turned
about that direction from where the shortest turn from +Z leaves it. For a port
written as a turn about Z, that is the angle it was written with; for one
written as a tilt about an axis across Z, it is 0.

What is deliberately not here: any judgement about a feature that is a sentence.
PartCAD checks what it can measure. Whether a part "survives a drop from a desk" is for a
simulation or an analysis that names the feature, or for whoever reads the
evidence.
"""

from __future__ import annotations

import math
import re
import typing

from partcad_utils import expr as pc_expr

from . import logging as pc_logging
from . import shape_envelope
from .geom import Location

if typing.TYPE_CHECKING:
    from .context import Context
    from .part import Part
    from .project import Project
    from .shape import Shape

# The section of a part's, an assembly's, a scene's or a sketch's declaration.
SECTION = "requirements"

FEATURES = "features"
PARAMETERS = "parameters"
PORTS = "ports"
INTERFACES = "interfaces"
PHYSICS = "physics"
MATCH = "match"
PRICE = "price"
# The physical property no shape states, which every one with geometry has: the
# size of its bounding box ('physics: dimensions: [x, y, z]', see 'dimensions_async').
DIMENSIONS = "dimensions"
# The yes-or-no requirements, listed under one heading: each is a key of the
# section itself ('has_material: true'), not of a mapping of its own.
HAS = "has"

# The sections 'pc qual test' verifies against the model, in the order a report
# lists them. 'features' is not one of them: a feature is a sentence, or is held
# to the scenarios that name it.
STRUCTURED = (PARAMETERS, PORTS, INTERFACES, PHYSICS, MATCH, PRICE, HAS)

# Every section a check is made of: the features that state conditions, and then
# what the model itself is held to.
CHECKED = (FEATURES,) + STRUCTURED

# What a parameter requirement may say of a parameter: the fields of a parameter
# declaration it holds the design's to (see 'partcad_utils.parameters'); 'value',
# what the value the object is built with has to be -- its default, or what an
# instance was given -- which is where a constraint between parameters is said
# ('value: "<=%width / 4%"'); and 'desc', what the parameter is for in the words
# of whoever asked -- prose, as a feature is, and not checked.
PARAMETER_FIELDS = ("type", "min", "max", "default", "enum", "value")
PARAMETER_KEYS = ("desc",) + PARAMETER_FIELDS

# Each yes-or-no requirement, by the key it is written with: the CMF component
# it is about and whether that is said of faces or of solids, or None for the
# mass. 'has_mass' is the same requirement as 'has_weight', as 'match:' takes
# 'weight' for 'mass'.
# 'has_dependencies' and 'has_private_dependencies' are about the packages it is
# built from, and name which of them count instead.
DEPENDENCIES = "dependencies"
PRIVATE_DEPENDENCIES = "private_dependencies"
HAS_KEYS = {
    "has_color": ("color", "face"),
    "has_material": ("material", "solid"),
    "has_finish": ("finish", "face"),
    "has_weight": None,
    "has_mass": None,
    "has_dependencies": DEPENDENCIES,
    "has_private_dependencies": PRIVATE_DEPENDENCIES,
}
_HAS_NAMES = {"has_mass": "has_weight"}
# How a report says each component.
_WORDS = {"color": "colour", "material": "material", "finish": "finish"}

# Where a feature reference that names nothing is reported: it is a mistake in
# a simulation (`qual: sim:`), not in the requirements. One an analysis scenario makes
# is reported under the analysis's own section ('fea', 'cfd', ...).
SIMULATE = "sim"

# How close two numbers have to be to be the same number: a millimetre of
# position, a component of a unit vector and a degree are all compared with it.
TOLERANCE = 1e-6

# The name a requirements section written as one paragraph of text is listed
# under, and what a list of paragraphs is numbered from. Both are the free-form
# shape 'requirements:' had before it had structure, and both are still read: a
# paragraph is a feature nobody has named yet.
LEGACY_FEATURE = "general"

# A comparison: the operator, then what is compared with.
_COMPARISON = re.compile(r"^\s*(>=|<=|!=|==|>|<|!|=)\s*(.*?)\s*$")

_AXES = ("x", "y", "z")


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _as_number(text: str):
    """'text' as the number it spells, or None."""
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _fmt(value) -> str:
    """A value the way a requirement shows it: numbers short, null as null."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if _is_number(value):
        number = float(value)
        if number == 0.0:
            # Not "-0": a direction worked out from a rotation is full of them.
            return "0"
        return "%g" % number
    if isinstance(value, (list, tuple)):
        return "[%s]" % ", ".join(_fmt(item) for item in value)
    return str(value)


def wrap_angle(degrees: float) -> float:
    """An angle in degrees, in (-180, 180]."""
    wrapped = math.fmod(float(degrees), 360.0)
    if wrapped <= -180.0:
        wrapped += 360.0
    elif wrapped > 180.0:
        wrapped -= 360.0
    return wrapped


def numbers_equal(a: float, b: float, angle: bool = False) -> bool:
    """Whether two numbers are the same, to 'TOLERANCE' -- and modulo a turn for an angle."""
    if angle:
        return abs(wrap_angle(float(a) - float(b))) <= TOLERANCE
    return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=TOLERANCE)


# ---------------------------------------------------------------------------
# One required value
# ---------------------------------------------------------------------------


class ValueSpec:
    """One required value: the constants it may be, and the comparisons it has to meet.

    Parsed once, from what the declaration says. A term that cannot be read is
    recorded in 'error' rather than raised: the requirement then fails, saying
    why, instead of taking the rest of the report down with it.

    A value with '%...%' expressions in it ('<=%width / 4%') is a constraint:
    what it requires depends on the object's parameters, so it is read as far
    as it can be without them -- each expression parses, and the value parses
    with a number standing for each -- and 'bind' works it out once the values
    are known. Until then it matches nothing.
    """

    def __init__(self, raw, literal: bool = False):
        """'literal' reads a string as it is, '%' and all: what an expression came to is not worked out again."""
        self.raw = raw
        self.constants: list = []
        # (operator, operand): '>', '>=', '<', '<=' with a number, '!' with
        # anything a constant can be.
        self.conditions: list = []
        self.error: typing.Optional[str] = None
        # Whether this is still to be worked out over parameter values ('bind').
        self.expressions = not literal and has_expressions(raw)
        # What a bound value was written as: '<=%width / 4%', of the '<=5' it came to.
        self.written = None
        # A bound value that came to nothing: no requirement, which anything meets.
        self.anything = False

        if self.expressions:
            self.error = _expressions_problem(raw)
            return
        if isinstance(raw, bool) or _is_number(raw):
            self.constants.append(raw if isinstance(raw, bool) else float(raw))
        elif isinstance(raw, str):
            self._parse(raw)
        else:
            self.error = "'%s' is not a value: a requirement is a number, a string, a boolean or a comparison" % (
                _fmt(raw),
            )

    def _parse(self, text: str) -> None:
        if text.strip() == "":
            # Nobody writes an empty requirement. What YAML hands over as one is
            # a comparison written without quotes: 'mass: >5' is the header of
            # an empty folded block, and reads as "". Said here as well as by
            # 'pc lint', because this is what a run reports.
            self.error = (
                "the value is empty. A comparison has to be quoted in YAML, as in \"mass: '>5'\": unquoted, '>5' is "
                "the header of an empty block of text"
            )
            return
        terms = [term.strip() for term in text.split(",")]
        if any(term == "" for term in terms):
            self.error = "'%s' has an empty term between its commas" % text
            return
        for term in terms:
            match = _COMPARISON.match(term)
            if match is None:
                number = _as_number(term)
                self.constants.append(term if number is None else number)
                continue
            operator, operand = match.group(1), match.group(2)
            if operand == "":
                self.error = "'%s' compares with nothing" % term
                return
            number = _as_number(operand)
            if operator in ("=", "=="):
                # Not a comparison at all: '=5' is the constant 5, spelled out.
                self.constants.append(operand if number is None else number)
            elif operator in ("!", "!="):
                self.conditions.append(("!", operand if number is None else number))
            elif number is None:
                self.error = "'%s' compares with '%s', which is not a number" % (term, operand)
                return
            else:
                self.conditions.append((operator, number))

    @property
    def numeric_constant(self) -> typing.Optional[float]:
        """The one number this requires exactly, or None when it requires anything else."""
        if len(self.constants) == 1 and not self.conditions and _is_number(self.constants[0]):
            return float(self.constants[0])
        return None

    def matches(self, actual, angle: bool = False, equal=None) -> bool:
        """Whether 'actual' is what this requires.

        'angle' compares modulo a turn: 270 is -90, and an ordering compares
        the value in (-180, 180]. 'equal' replaces equality for a value that
        has several spellings (a sketch's name).
        """
        if self.anything:
            # No requirement, which holds of anything -- even what is not known.
            return True
        if self.error is not None or actual is None or self.expressions:
            return False
        if equal is None:

            def default_equal(a, b):
                if isinstance(a, bool) or isinstance(b, bool):
                    return isinstance(a, bool) and isinstance(b, bool) and a == b
                if _is_number(a) and _is_number(b):
                    return numbers_equal(a, b, angle)
                return str(a) == str(b)

            equal = default_equal

        if self.constants and not any(equal(actual, constant) for constant in self.constants):
            return False
        for operator, operand in self.conditions:
            if operator == "!":
                if equal(actual, operand):
                    return False
                continue
            if not _is_number(actual):
                return False
            value = wrap_angle(actual) if angle else float(actual)
            same = numbers_equal(value, operand)
            if operator == ">" and not (value > operand and not same):
                return False
            if operator == ">=" and not (value > operand or same):
                return False
            if operator == "<" and not (value < operand and not same):
                return False
            if operator == "<=" and not (value < operand or same):
                return False
        return True

    def bind(self, values: dict) -> "ValueSpec":
        """This value with its expressions worked out over 'values' (the object's parameters); itself when it has none.

        What an expression comes to is read as a value written that way:
        '<=%width / 4%' with a width of 20 is '<=5', and '%width%' alone is the
        number 20. One that comes to nothing (None, or text that is empty) is
        no requirement, as an empty field is anywhere else an expression is
        worked out. Raises 'BindError' saying what cannot be worked out.
        """
        if not self.expressions:
            return self
        if self.error is not None:
            raise BindError(self.error)
        try:
            value = _worked_out(self.raw, values)
        except pc_expr.ExpressionError as e:
            raise BindError("'%s' cannot be worked out with its parameters: %s" % (self.raw, _cause(e))) from e
        if value is None or (isinstance(value, str) and not value.strip()):
            bound = ValueSpec(None, literal=True)
            bound.error, bound.anything = None, True
        elif isinstance(value, (list, tuple, dict)):
            raise BindError("'%s' comes to %s, which is not one value" % (self.raw, _fmt(value)))
        else:
            bound = ValueSpec(value, literal=True)
            if bound.error is not None:
                raise BindError("'%s' comes to '%s': %s" % (self.raw, _fmt(value), bound.error))
        bound.written = self.raw
        return bound

    def __str__(self) -> str:
        if self.anything:
            return "anything"
        if isinstance(self.raw, str):
            return self.raw
        return _fmt(self.raw)


class BindError(ValueError):
    """A requirement whose '%...%' expressions cannot be worked out with the object's parameters."""


def has_expressions(value) -> bool:
    """Whether a required value as written holds a '%...%' expression: a constraint over the parameters."""
    return isinstance(value, str) and pc_expr.PATTERN.search(value) is not None


def _cause(error) -> str:
    """Why an expression failed, without the "failed to evaluate" its message starts with."""
    cause = getattr(error, "cause", None)
    return str(cause) if cause is not None else str(error)


def _expression_syntax(expression: str) -> typing.Optional[str]:
    """What is wrong with the text of one expression, or None: whether it is one, not whether it works out.

    The historical '%name:expression%' form is an expression after its colon.
    """
    import ast

    try:
        ast.parse(expression.strip(), mode="eval")
        return None
    except SyntaxError as e:
        head, colon, tail = expression.partition(":")
        if colon and head.strip().isidentifier():
            try:
                ast.parse(tail.strip(), mode="eval")
                return None
            except SyntaxError:
                pass
        return e.msg


def _expressions_problem(raw: str) -> typing.Optional[str]:
    """What is wrong with a value holding expressions that no parameter value can put right, or None.

    Each expression has to be one, and the value has to read with a number in
    place of each: '>%width%' is a comparison whatever the width, and
    '>%width%,' has an empty term whatever it is.
    """
    for match in pc_expr.PATTERN.finditer(raw):
        problem = _expression_syntax(match.group(1))
        if problem is not None:
            return "'%s' is not an expression: %s" % (match.group(0), problem)
    probe = ValueSpec(pc_expr.PATTERN.sub("0", raw), literal=True)
    if probe.error is None:
        return None
    return "'%s' is no requirement whatever its expressions come to -- with 0 for each, %s" % (raw, probe.error)


def bound_text(spec) -> str:
    """A bound value as a report says it: what it came to, and what it was written as when that differs."""
    if spec is None:
        return "null"
    if spec.written is not None and str(spec) != spec.written:
        return "%s (%s)" % (spec, spec.written)
    return str(spec)


def parse_value(raw) -> typing.Optional[ValueSpec]:
    """A required value, or None for null - which requires nothing."""
    return None if raw is None else ValueSpec(raw)


def _worked_out(raw: str, values: dict):
    """'expr.substitute' of a required value, a number put back into its text as a person would write it.

    '<=%size * 0.79%' with a size of 0.027 is '<=0.02133', and not the
    '<=0.021330000000000002' of the float's every digit: the text is what a
    check says it required. Twelve significant digits are far finer than the
    tolerance a value is compared to ('TOLERANCE').
    """
    whole = pc_expr.PATTERN.fullmatch(raw)
    if whole is not None:
        return pc_expr.evaluate(whole.group(1), values)
    return pc_expr.PATTERN.sub(lambda match: _number_text(pc_expr.evaluate(match.group(1), values)), raw)


def _number_text(value) -> str:
    if isinstance(value, float) and math.isfinite(value):
        value = float("%.12g" % value)
    return pc_expr.format_value(value)


def bind_value(spec, values: dict):
    """'spec.bind(values)', and None -- no requirement -- for None and for a value that comes to nothing.

    What an expression that comes to nothing leaves is what null written there
    would have said: no requirement on a coordinate, no bound on a range, and
    of a physical property or a price, nothing to check at all
    ('nothing_required').
    """
    if spec is None:
        return None
    bound = spec.bind(values)
    return None if bound.anything else bound


def nothing_required(requirement) -> bool:
    """Whether a requirement worked out requires nothing: a physical property or a price whose value came to nothing.

    Of a vector, every component: one that still requires something of one
    coordinate is measured, the others then taking any value.
    """
    if isinstance(requirement, PhysicsRequirement):
        vector = requirement.vector
        return requirement.spec is None and (vector is None or all(spec is None for spec in vector))
    if isinstance(requirement, PriceRequirement):
        return requirement.spec is None
    return False


def bind_vector(specs, values: dict):
    """Three required values bound, or None for a vector that is null."""
    return None if specs is None else [bind_value(spec, values) for spec in specs]


def specs_have_expressions(specs) -> bool:
    """Whether any of 'specs' (values, or None) is still to be worked out."""
    return any(spec is not None and spec.expressions for spec in specs or [])


def parse_vector(raw, what: str):
    """Three required values, or None when the whole vector is null.

    Returns (specs, error): 'specs' is a list of three, each a 'ValueSpec' or
    None, and 'error' says what is wrong with a vector that is not three values.
    """
    if raw is None:
        return None, None
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        return None, "the %s '%s' is not three values" % (what, _fmt(raw))
    specs = [parse_value(item) for item in raw]
    for spec in specs:
        if spec is not None and spec.error is not None:
            return None, "the %s: %s" % (what, spec.error)
    return specs, None


def _vector_text(specs) -> str:
    return "[%s]" % ", ".join("null" if spec is None else str(spec) for spec in specs)


def _vector_matches(specs, actual, unit: bool = False):
    """Whether a vector is what 'specs' requires, and which component is not.

    'unit' normalizes a requirement whose three components are all plain
    numbers: 'down' is [0, 0, -1] whether or not it was written as one.
    """
    required = list(specs)
    if unit:
        constants = [spec.numeric_constant if spec is not None else None for spec in required]
        if all(constant is not None for constant in constants):
            numbers = typing.cast(list[float], constants)
            norm = math.sqrt(sum(constant * constant for constant in numbers))
            if norm > 0.0:
                required = [ValueSpec(constant / norm) for constant in numbers]
    for axis, spec, value in zip(_AXES, required, actual):
        if spec is not None and not spec.matches(value):
            return False, axis
    return True, None


# ---------------------------------------------------------------------------
# Where a frame is, as a requirement sees it
# ---------------------------------------------------------------------------


def _shortest_turn(direction) -> Location:
    """The smallest rotation that takes +Z to 'direction' (a unit vector).

    Opposite +Z every axis across it is as short as any other, and the turn
    about X is taken: it is how a port facing down is most often written.
    """
    dz = max(-1.0, min(1.0, direction[2]))
    if dz >= 1.0 - 1e-12:
        return Location()
    if dz <= -1.0 + 1e-12:
        return Location([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], 180.0])
    # +Z x direction, which is the axis of the turn.
    return Location([[0.0, 0.0, 0.0], [-direction[1], direction[0], 0.0], math.degrees(math.acos(dz))])


def facing(location: Location):
    """(position, direction, angle) of a frame: what a location requirement reads.

    'direction' is the frame's Z axis, the way a port faces. 'angle' is how far
    its X axis is turned about that direction, in degrees in (-180, 180], from
    where the shortest turn from +Z to the direction leaves it.
    """
    position = tuple(location.translation)
    direction = location.rotate_vector((0.0, 0.0, 1.0))
    x_axis = location.rotate_vector((1.0, 0.0, 0.0))
    reference = _shortest_turn(direction).rotate_vector((1.0, 0.0, 0.0))
    cross = (
        reference[1] * x_axis[2] - reference[2] * x_axis[1],
        reference[2] * x_axis[0] - reference[0] * x_axis[2],
        reference[0] * x_axis[1] - reference[1] * x_axis[0],
    )
    sine = sum(c * d for c, d in zip(cross, direction))
    cosine = sum(r * x for r, x in zip(reference, x_axis))
    angle = wrap_angle(math.degrees(math.atan2(sine, cosine)))
    return position, tuple(direction), angle


class LocationSpec:
    """What a frame's position, direction and angle are required to be; any of them None."""

    KEYS = ("position", "direction", "angle")

    def __init__(self, position=None, direction=None, angle=None):
        self.position = position
        self.direction = direction
        self.angle = angle

    @classmethod
    def parse(cls, raw, extra_keys=()):
        """(LocationSpec or None, the other keys of a mapping, error).

        A list of three is ``[position, direction, angle]``; a mapping says the
        same by key, and may carry the 'extra_keys' a port has beside them.
        """
        if raw is None:
            return None, {}, None
        extra = {}
        if isinstance(raw, (list, tuple)):
            if len(raw) != 3:
                return None, {}, "'%s' is not [position, direction, angle]" % _fmt(raw)
            position, direction, angle = raw
        elif isinstance(raw, dict):
            unknown = sorted(set(raw) - set(cls.KEYS) - set(extra_keys))
            if unknown:
                return (
                    None,
                    {},
                    "%s: not a part of a location requirement, which is %s"
                    % (", ".join("'%s'" % key for key in unknown), ", ".join(cls.KEYS + tuple(extra_keys))),
                )
            position, direction, angle = (raw.get(key) for key in cls.KEYS)
            extra = {key: raw[key] for key in extra_keys if key in raw}
        else:
            return None, {}, "'%s' is not a location requirement" % _fmt(raw)

        position, error = parse_vector(position, "position")
        if error is not None:
            return None, {}, error
        direction, error = parse_vector(direction, "direction")
        if error is not None:
            return None, {}, error
        if isinstance(angle, (list, tuple, dict)):
            return None, {}, "the angle '%s' is not one value" % _fmt(angle)
        angle = parse_value(angle)
        if angle is not None and angle.error is not None:
            return None, {}, "the angle: %s" % angle.error
        spec = cls(position, direction, angle)
        return (None if spec.empty else spec), extra, None

    @property
    def empty(self) -> bool:
        def none(vector):
            return vector is None or all(spec is None for spec in vector)

        return none(self.position) and none(self.direction) and self.angle is None

    @property
    def expressions(self) -> bool:
        """Whether any part of it is still to be worked out over the object's parameters."""
        return (
            specs_have_expressions(self.position)
            or specs_have_expressions(self.direction)
            or (self.angle is not None and self.angle.expressions)
        )

    def bind(self, values: dict) -> "LocationSpec":
        """This location with its expressions worked out ('ValueSpec.bind'); itself when it has none."""
        if not self.expressions:
            return self
        return LocationSpec(
            bind_vector(self.position, values), bind_vector(self.direction, values), bind_value(self.angle, values)
        )

    def describe(self) -> str:
        parts = []
        if self.position is not None and any(spec is not None for spec in self.position):
            parts.append("position %s" % _vector_text(self.position))
        if self.direction is not None and any(spec is not None for spec in self.direction):
            parts.append("direction %s" % _vector_text(self.direction))
        if self.angle is not None:
            parts.append("angle %s" % self.angle)
        return ", ".join(parts)

    def mismatch(self, location: Location) -> typing.Optional[str]:
        """What about 'location' this does not allow, or None when it allows all of it."""
        position, direction, angle = facing(location)
        if self.position is not None:
            ok, axis = _vector_matches(self.position, position)
            if not ok:
                return "the position is %s, and %s has to be %s" % (
                    _fmt(_rounded(position)),
                    axis,
                    self.position[_AXES.index(axis)],
                )
        if self.direction is not None:
            ok, axis = _vector_matches(self.direction, direction, unit=True)
            if not ok:
                return "it faces %s, and has to face %s" % (_fmt(_rounded(direction)), _vector_text(self.direction))
        if self.angle is not None and not self.angle.matches(angle, angle=True):
            return "it is turned %s degrees about its direction, and has to be %s" % (_fmt(round(angle, 6)), self.angle)
        return None


def _rounded(vector) -> list:
    """A measured vector for a message: six decimals say all there is to say."""
    return [round(value, 6) + 0.0 for value in vector]


# ---------------------------------------------------------------------------
# The declaration
# ---------------------------------------------------------------------------


class ParameterRequirement:
    """A parameter the object has to declare and use, and what is required of its declaration and its value.

    'specs' holds a 'ValueSpec' per field required of the declaration's 'type',
    'min', 'max' and a scalar 'default', and of the scalar 'value' the object is
    built with; 'default_items' and 'value_items' one per item of a list (an
    'array' parameter's); 'enum' the values the declaration's 'enum' has to be,
    in any order. None of them means no requirement on it.
    """

    def __init__(self, name: str, desc=None, specs=None, default_items=None, enum=None, value_items=None):
        self.name = name
        self.desc = desc
        self.specs: dict = specs or {}
        self.default_items: typing.Optional[list] = default_items
        self.value_items: typing.Optional[list] = value_items
        self.enum: typing.Optional[list] = enum

    def describe(self) -> str:
        parts = []
        if "type" in self.specs:
            parts.append(str(self.specs["type"]))
        for field in ("min", "max"):
            if field in self.specs:
                parts.append("%s %s" % (field, self.specs[field]))
        for field, items in (("default", self.default_items), ("value", self.value_items)):
            if items is not None:
                parts.append("%s %s" % (field, _vector_text(items)))
            elif field in self.specs:
                parts.append("%s %s" % (field, self.specs[field]))
        if self.enum is not None:
            parts.append("enum %s" % _fmt(self.enum))
        return ", ".join(parts) if parts else "declared and used"

    @property
    def expressions(self) -> bool:
        return (
            specs_have_expressions(self.specs.values())
            or specs_have_expressions(self.default_items)
            or specs_have_expressions(self.value_items)
        )

    def bind(self, values: dict, declared: typing.Optional[dict] = None) -> "ParameterRequirement":
        """This requirement with its expressions worked out.

        What is required of the declaration -- its range and its default -- is
        worked out over what the declaration's parameters default to
        ('declared'); what is required of the value, over the values the object
        is built with ('values'), which an instance has of its own.
        """
        if not self.expressions:
            return self
        declared = values if declared is None else declared
        specs = {}
        for field, spec in self.specs.items():
            # A field that comes to nothing is one not written: no bound, no default required.
            bound = bind_value(spec, values if field == "value" else declared)
            if bound is not None:
                specs[field] = bound
        return ParameterRequirement(
            self.name,
            desc=self.desc,
            specs=specs,
            default_items=None if self.default_items is None else bind_vector(self.default_items, declared),
            enum=self.enum,
            value_items=None if self.value_items is None else bind_vector(self.value_items, values),
        )


class PortRequirement:
    """A port the object has to have, and what is required of it."""

    def __init__(self, name: str, location: typing.Optional[LocationSpec], sketch: typing.Optional[ValueSpec]):
        self.name = name
        self.location = location
        self.sketch = sketch

    def describe(self) -> str:
        parts = []
        if self.location is not None:
            parts.append(self.location.describe())
        if self.sketch is not None:
            parts.append("sketch %s" % self.sketch)
        return ", ".join(parts) if parts else "present"

    @property
    def expressions(self) -> bool:
        return (self.location is not None and self.location.expressions) or (
            self.sketch is not None and self.sketch.expressions
        )

    def bind(self, values: dict) -> "PortRequirement":
        if not self.expressions:
            return self
        location = None if self.location is None else self.location.bind(values)
        return PortRequirement(self.name, location, bind_value(self.sketch, values))


class InterfaceRequirement:
    """An interface the object has to implement, and its instances.

    'instances' is None when any instance anywhere will do; otherwise each named
    instance has to exist, at a location its spec allows. 'anywhere' is a
    location some instance - any of them - has to be at.
    """

    def __init__(self, name: str, instances=None, anywhere: typing.Optional[LocationSpec] = None):
        self.name = name
        self.instances = instances
        self.anywhere = anywhere

    @property
    def expressions(self) -> bool:
        return self.anywhere is not None and self.anywhere.expressions

    def bind(self, values: dict) -> "InterfaceRequirement":
        """The location any instance has to be at, worked out; one instance's is bound where it is checked."""
        if not self.expressions:
            return self
        assert self.anywhere is not None
        return InterfaceRequirement(self.name, self.instances, self.anywhere.bind(values))


class PhysicsRequirement:
    """One physical property, by its path in a 'physics:' section ('mass', 'inertia.ixx', 'dimensions')."""

    def __init__(self, path: str, spec=None, vector=None):
        self.path = path
        self.spec = spec
        self.vector = vector

    def describe(self) -> str:
        return _vector_text(self.vector) if self.vector is not None else str(self.spec)

    @property
    def expressions(self) -> bool:
        return specs_have_expressions(self.vector) or (self.spec is not None and self.spec.expressions)

    def bind(self, values: dict) -> "PhysicsRequirement":
        if not self.expressions:
            return self
        return PhysicsRequirement(
            self.path, spec=bind_value(self.spec, values), vector=bind_vector(self.vector, values)
        )


class MatchRequirement:
    """How closely one amount of the object - its volume, displacement or mass - has to match another object's.

    'reference' is the other object's name as written; 'limit' is in percent of
    that object's amount.
    """

    def __init__(self, reference: str, amount: str, limit: float, written=None):
        """'written' is the key the amount was written with ('weight' for the mass), for a message to quote."""
        self.reference = reference
        self.amount = amount
        self.limit = limit
        self.written = amount if written is None else written

    @property
    def name(self) -> str:
        """What a report lists the requirement under: which amount, against what."""
        return "%s of %s" % (self.amount, self.reference)

    def describe(self) -> str:
        return "within %s%%" % _fmt(self.limit)


class PriceRequirement:
    """What buying one of the object may cost, in one currency: 'price: USD: "<=25"'.

    A price is a number in a currency, and PartCAD has no exchange rate: the
    requirement is said under the currency's code, and is held to what the
    object is quoted in that currency. Several currencies are alternatives --
    the object is held to the one it is quoted in.
    """

    def __init__(self, currency: str, spec: typing.Optional[ValueSpec]):
        self.currency = currency
        self.spec = spec

    @property
    def name(self) -> str:
        return self.currency

    def describe(self) -> str:
        return "%s %s" % (self.spec, self.currency)

    @property
    def expressions(self) -> bool:
        return self.spec is not None and self.spec.expressions

    def bind(self, values: dict) -> "PriceRequirement":
        """This price worked out; one that comes to nothing has a spec of None, and is no requirement.

        Held to what a price written that way is held to as it is read: a
        number of its currency, or comparisons with one ('_price_problem').
        '!%style%' with a style of 'oak' is no price, whatever reads it.
        """
        if not self.expressions:
            return self
        assert self.spec is not None
        bound = bind_value(self.spec, values)
        if bound is not None and _price_problem(bound, self.currency) is not None:
            raise BindError("'%s' comes to '%s', which is not a number of %s" % (self.spec.raw, bound, self.currency))
        return PriceRequirement(self.currency, bound)


# What a feature written as a mapping may say of itself.
DESC = "desc"
CONDITIONS = "conditions"
EXPECT = "expect"
FEATURE_KEYS = (DESC, CONDITIONS, EXPECT)


class FeatureRequirement:
    """A feature that states when it has to hold, or what has to be measured then: one a scenario has to ensure.

    'kind' is the kind of scenario that can show it, or None for any;
    'conditions' what the scenario has to be asked under, and 'expect' criteria
    over what it measures ('partcad.validation'), or None.
    """

    def __init__(self, name: str, kind=None, conditions=None, expect=None):
        self.name = name
        self.kind: typing.Optional[str] = kind
        self.conditions: list = conditions or []
        self.expect = expect

    # Its expressions are worked out as it is compared with a scenario, which
    # is what says over what ('scenario_conditions.unmet').
    expressions = False

    def describe(self) -> str:
        return "ensured by a scenario"

    def stated(self) -> list:
        """Its conditions as a listing says them: [{name, required}], the kind of scenario first."""
        kind = [{"name": "kind", "required": self.kind}] if self.kind else []
        return kind + [condition.to_dict() for condition in self.conditions]


class HasRequirement:
    """A yes-or-no requirement: 'has_material: true' - the object has to have every solid in a material."""

    def __init__(self, name: str, required: bool):
        self.name = name
        self.required = required

    def describe(self) -> str:
        return _fmt(self.required)


def address(kind: str, name: str, instance=None, amount=None) -> dict:
    """Which requirement something is about, as 'pc req add' and 'pc req remove' address it (see 'requirements_edit').

    'kind' is a kind of requirement as those commands name it -- 'feature',
    'param', 'port', 'interface', 'physics', 'match', 'price' or 'has' -- and 'name'
    its name within that kind; 'instance' is one instance of an interface, 'amount' one
    amount of a match. What the IDE's Requirements tab edits and removes a row by.
    """
    found = {"requirement": kind, "name": name}
    if instance is not None:
        found["instance"] = instance
    if amount is not None:
        found["amount"] = amount
    return found


class Problem:
    """A requirement that cannot be read, kept so that it fails rather than vanishes.

    'address' is the requirement it is in, where that is one entry (see
    'address()'): what can be removed to be rid of it.
    """

    def __init__(self, section: str, name: str, detail: str, address: typing.Optional[dict] = None):
        self.section = section
        self.name = name
        self.detail = detail
        self.address = address


class Declaration:
    """An object's requirements, normalized."""

    def __init__(self):
        self.features: dict = {}
        # Those of them that state conditions or an expectation, which are checked.
        self.ensured: list = []
        self.parameters: list = []
        self.ports: list = []
        self.interfaces: list = []
        self.physics: list = []
        self.match: list = []
        self.price: list = []
        self.has: list = []
        self.problems: list = []

    @property
    def structured(self) -> bool:
        """Whether anything here is for 'pc qual test' to check."""
        return bool(
            self.ensured
            or self.parameters
            or self.ports
            or self.interfaces
            or self.physics
            or self.match
            or self.price
            or self.has
            or self.problems
        )

    @property
    def empty(self) -> bool:
        return not self.features and not self.structured


def _physics_fields() -> dict:
    """{field: 'value' | 'vector' | [the fields of a mapping]} that a requirement may name.

    Read off PartCAD's own configuration schema rather than listed here again:
    'requirement-physics' is what may be required, and it is 'physics' less the
    properties of a connection, which a shape does not state (see
    'shape-physics'), and 'dimensions', which no shape states and PartCAD
    measures. A field added to the schema is a field that can be required
    without anyone remembering this module.
    """
    from partcad_utils.assy_lint import PARTCAD_SCHEMA, get_schema

    properties = get_schema(PARTCAD_SCHEMA)["definitions"]["requirement-physics"]["properties"]
    fields = {}
    for name, definition in properties.items():
        if definition.get("$ref", "").endswith("/requirement-vector"):
            fields[name] = "vector"
        elif "properties" in definition:
            fields[name] = list(definition["properties"].keys())
        else:
            fields[name] = "value"
    return fields


def _parse_physics(raw, declaration: Declaration) -> None:
    if not isinstance(raw, dict):
        declaration.problems.append(Problem(PHYSICS, PHYSICS, "'%s' is not a mapping of properties" % _fmt(raw)))
        return
    fields = _physics_fields()
    for name, value in raw.items():
        if value is None:
            continue
        kind = fields.get(name)
        if kind is None:
            declaration.problems.append(
                Problem(
                    PHYSICS,
                    name,
                    "'%s' is not a physical property an object states; it may be one of %s"
                    % (name, ", ".join(sorted(fields))),
                )
            )
        elif kind == "vector":
            specs, error = parse_vector(value, name)
            if error is not None:
                declaration.problems.append(Problem(PHYSICS, name, error, address("physics", name)))
            elif specs is not None and any(spec is not None for spec in specs):
                declaration.physics.append(PhysicsRequirement(name, vector=specs))
        elif isinstance(kind, list):
            if not isinstance(value, dict):
                declaration.problems.append(
                    Problem(
                        PHYSICS, name, "'%s' is a mapping of %s" % (name, ", ".join(kind)), address("physics", name)
                    )
                )
                continue
            for member, member_value in value.items():
                path = "%s.%s" % (name, member)
                if member not in kind:
                    declaration.problems.append(
                        Problem(
                            PHYSICS,
                            path,
                            "'%s' is not one of %s" % (member, ", ".join(kind)),
                            address("physics", path),
                        )
                    )
                    continue
                spec = parse_value(member_value)
                if spec is not None and spec.error is not None:
                    declaration.problems.append(Problem(PHYSICS, path, spec.error, address("physics", path)))
                elif spec is not None:
                    declaration.physics.append(PhysicsRequirement(path, spec=spec))
        elif isinstance(value, (list, dict)):
            declaration.problems.append(Problem(PHYSICS, name, "'%s' is one value" % name, address("physics", name)))
        else:
            spec = parse_value(value)
            assert spec is not None
            if spec.error is not None:
                declaration.problems.append(Problem(PHYSICS, name, spec.error, address("physics", name)))
            else:
                declaration.physics.append(PhysicsRequirement(name, spec=spec))


# What a 'match:' requirement may hold an object to, by the key it is written
# with: 'weight' is what most people asking for one say, and is the mass.
_MATCHED = {"volume": "volume", "displacement": "displacement", "mass": "mass", "weight": "mass"}


def _parse_match(raw, declaration: Declaration) -> None:
    """Read a 'match:' section: a requirement per object and amount, a problem per entry that cannot be read."""
    from . import compare as pc_compare

    if not isinstance(raw, dict):
        declaration.problems.append(Problem(MATCH, MATCH, "'%s' is not a mapping of the objects to match" % _fmt(raw)))
        return
    for reference, limits in raw.items():
        reference = str(reference)
        if limits is None:
            continue
        if not isinstance(limits, dict):
            declaration.problems.append(
                Problem(
                    MATCH,
                    reference,
                    "'%s' is not a mapping of 'volume', 'displacement' and 'mass' to how many percent they may differ by"
                    % _fmt(limits),
                    address("match", reference),
                )
            )
            continue
        written = {}
        for key, value in limits.items():
            amount = _MATCHED.get(str(key))
            if amount is None:
                declaration.problems.append(
                    Problem(
                        MATCH,
                        reference,
                        "'%s' is not matched: what is, is %s" % (key, ", ".join("'%s'" % k for k in _MATCHED)),
                        address("match", reference),
                    )
                )
                continue
            if value is None:
                # No requirement, and so no second one either.
                continue
            if amount in written:
                declaration.problems.append(
                    Problem(
                        MATCH,
                        reference,
                        "'%s' and '%s' are both the %s: say it once" % (written[amount], key, amount),
                        # The spelling written second: removing it leaves the first.
                        address("match", reference, amount=str(key)),
                    )
                )
                continue
            written[amount] = key
            limit = pc_compare.percent_limit(value)
            if limit is None:
                declaration.problems.append(
                    Problem(
                        MATCH,
                        "%s of %s" % (amount, reference),
                        "'%s' is not a percentage of 0 or more: write 5 or '5%%'" % _fmt(value),
                        address("match", reference, amount=amount),
                    )
                )
                continue
            declaration.match.append(MatchRequirement(reference, amount, limit, str(key)))


# A currency, as a price requirement is said under it: its ISO 4217 code, which
# is how every quote says what it is in (see 'plugin_provider.with_currency').
_CURRENCY = re.compile(r"^[A-Z]{3}$")


def _parse_price(raw, declaration: Declaration) -> None:
    """Read a 'price:' section: a requirement per currency, a problem per entry that cannot be read."""
    if not isinstance(raw, dict):
        declaration.problems.append(
            Problem(
                PRICE,
                PRICE,
                "'%s' is not a price: a price is in a currency, so it is said under the currency's code, as in "
                "\"price: USD: '<=25'\"" % _fmt(raw),
            )
        )
        return
    for currency, value in raw.items():
        currency = str(currency)
        if value is None:
            continue
        where = address("price", currency)
        if not _CURRENCY.match(currency):
            declaration.problems.append(
                Problem(
                    PRICE,
                    currency,
                    "'%s' is not a currency: a price is said under the three capital letters of its ISO 4217 code, "
                    "as in 'USD' or 'EUR'" % currency,
                    where,
                )
            )
            continue
        if isinstance(value, (list, tuple, dict)):
            declaration.problems.append(
                Problem(PRICE, currency, "the price in %s, '%s', is one value" % (currency, _fmt(value)), where)
            )
            continue
        spec = ValueSpec(value)
        problem = _price_problem(spec, currency)
        if problem is not None:
            declaration.problems.append(Problem(PRICE, currency, problem, where))
            continue
        declaration.price.append(PriceRequirement(currency, spec))


def _price_problem(spec: ValueSpec, currency: str) -> typing.Optional[str]:
    """Why 'spec' is not a price in 'currency' -- a number, or comparisons with one -- or None when it is.

    Of a value as it is read, and again of what a constraint comes to
    ('PriceRequirement.bind'): until then a constraint has no terms to say
    anything of.
    """
    if spec.error is not None:
        return spec.error
    if any(not _is_number(c) for c in spec.constants) or any(not _is_number(o) for _, o in spec.conditions):
        return "'%s' is not a number of %s" % (spec, currency)
    return None


def _scalar_spec(value, what: str):
    """(ValueSpec, error) for one field of a parameter requirement that is one value."""
    if isinstance(value, (list, tuple, dict)):
        return None, "the %s '%s' is one value" % (what, _fmt(value))
    spec = ValueSpec(value)
    if spec.error is not None:
        return None, "the %s: %s" % (what, spec.error)
    return spec, None


def _parameter_requirement(name: str, value):
    """(ParameterRequirement, error) of one entry of 'parameters:'."""
    from partcad_utils.parameters import NUMERIC_TYPES, VALUE_TYPES

    if value is None:
        return ParameterRequirement(name), None
    if not isinstance(value, dict):
        return None, "'%s' is not a parameter requirement: it is null, or a mapping of %s" % (
            _fmt(value),
            ", ".join(PARAMETER_KEYS),
        )
    unknown = sorted(str(key) for key in value if key not in PARAMETER_KEYS)
    if unknown:
        return None, "%s: not a part of a parameter requirement, which is %s" % (
            ", ".join("'%s'" % key for key in unknown),
            ", ".join(PARAMETER_KEYS),
        )
    desc = value.get("desc")
    specs = {}
    for field in ("type", "min", "max"):
        if value.get(field) is None:
            continue
        spec, error = _scalar_spec(value[field], field)
        if error is not None:
            return None, error
        specs[field] = spec
    if "type" in specs and specs["type"].expressions:
        return None, "the type '%s' is a type's name, not worked out: write one of %s" % (
            specs["type"],
            ", ".join(VALUE_TYPES),
        )
    if "type" in specs:
        unknown_types = [str(c) for c in specs["type"].constants if str(c) not in VALUE_TYPES]
        unknown_types += [str(o) for op, o in specs["type"].conditions if op == "!" and str(o) not in VALUE_TYPES]
        if unknown_types:
            return None, "'%s' is not a type of parameter: it is one of %s" % (
                unknown_types[0],
                ", ".join(VALUE_TYPES),
            )
        if any(op != "!" for op, _ in specs["type"].conditions):
            return None, "the type '%s' is not one: write one of %s, several with commas, or '!' one" % (
                specs["type"],
                ", ".join(VALUE_TYPES),
            )
    for field in ("min", "max"):
        spec = specs.get(field)
        if spec is not None and (
            any(not _is_number(c) for c in spec.constants) or any(not _is_number(o) for _, o in spec.conditions)
        ):
            return None, "the %s '%s' is not a number: only an %s parameter has a range" % (
                field,
                spec,
                " or ".join(NUMERIC_TYPES),
            )
    low, high = (specs[field].numeric_constant if field in specs else None for field in ("min", "max"))
    if low is not None and high is not None and low > high:
        return None, "the min %s is above the max %s: no value is both" % (_fmt(low), _fmt(high))

    items = {}
    for field in ("default", "value"):
        given = value.get(field)
        if isinstance(given, (list, tuple)):
            items[field] = []
            for item in given:
                spec, error = _scalar_spec(item, field)
                if error is not None:
                    return None, error
                items[field].append(spec)
        elif given is not None:
            spec, error = _scalar_spec(given, field)
            if error is not None:
                return None, error
            specs[field] = spec

    enum = value.get("enum")
    if enum is not None:
        if not isinstance(enum, (list, tuple)) or not enum:
            return None, "the enum '%s' is not a list of the values the parameter takes" % _fmt(enum)
        if any(isinstance(item, (list, tuple, dict)) or item is None for item in enum):
            return None, "the enum '%s' lists something that is not one value" % _fmt(enum)
        enum = list(enum)
    return (
        ParameterRequirement(
            name,
            desc=None if desc is None else str(desc).strip(),
            specs=specs,
            default_items=items.get("default"),
            enum=enum,
            value_items=items.get("value"),
        ),
        None,
    )


def _parse_parameters(raw, declaration: Declaration) -> None:
    if isinstance(raw, str):
        raw = {raw: None}
    elif isinstance(raw, list):
        raw = {name: None for name in raw if isinstance(name, str)}
    if not isinstance(raw, dict):
        declaration.problems.append(
            Problem(PARAMETERS, PARAMETERS, "'%s' is not a mapping of parameter names" % _fmt(raw))
        )
        return
    for name, value in raw.items():
        name = str(name)
        requirement, error = _parameter_requirement(name, value)
        if error is not None:
            declaration.problems.append(Problem(PARAMETERS, name, error, address("param", name)))
        else:
            declaration.parameters.append(requirement)


def _legacy_paragraph(value) -> bool:
    """Whether a 'parameters:' value is prose -- a heading of the free-form section -- rather than names."""
    from partcad_utils.parameters import is_prose

    return is_prose(value)


def _parse_ports(raw, declaration: Declaration) -> None:
    if isinstance(raw, str):
        raw = {raw: None}
    elif isinstance(raw, list):
        raw = {name: None for name in raw if isinstance(name, str)}
    if not isinstance(raw, dict):
        declaration.problems.append(Problem(PORTS, PORTS, "'%s' is not a mapping of port names" % _fmt(raw)))
        return
    for name, value in raw.items():
        location, extra, error = LocationSpec.parse(value, extra_keys=("sketch",))
        if error is not None:
            declaration.problems.append(Problem(PORTS, str(name), error, address("port", str(name))))
            continue
        sketch = parse_value(extra.get("sketch"))
        if sketch is not None and sketch.error is not None:
            declaration.problems.append(
                Problem(PORTS, str(name), "the sketch: %s" % sketch.error, address("port", str(name)))
            )
            continue
        declaration.ports.append(PortRequirement(str(name), location, sketch))


def _looks_like_location(value) -> bool:
    """Whether a list in an 'interfaces:' requirement is a location rather than instance names."""
    return isinstance(value, (list, tuple)) and len(value) == 3 and not all(isinstance(item, str) for item in value)


def _parse_interfaces(raw, declaration: Declaration) -> None:
    if isinstance(raw, str):
        raw = {raw: None}
    elif isinstance(raw, list):
        raw = {name: None for name in raw if isinstance(name, str)}
    if not isinstance(raw, dict):
        declaration.problems.append(
            Problem(INTERFACES, INTERFACES, "'%s' is not a mapping of interface names" % _fmt(raw))
        )
        return
    for name, value in raw.items():
        name = str(name)
        if value is None:
            declaration.interfaces.append(InterfaceRequirement(name))
        elif isinstance(value, str):
            declaration.interfaces.append(InterfaceRequirement(name, instances={value: None}))
        elif _looks_like_location(value):
            location, _, error = LocationSpec.parse(value)
            if error is not None:
                declaration.problems.append(Problem(INTERFACES, name, error, address("interface", name)))
            else:
                declaration.interfaces.append(InterfaceRequirement(name, anywhere=location))
        elif isinstance(value, list):
            declaration.interfaces.append(InterfaceRequirement(name, instances={item: None for item in value}))
        elif isinstance(value, dict):
            instances = {}
            for instance, instance_value in value.items():
                location, _, error = LocationSpec.parse(instance_value)
                if error is not None:
                    declaration.problems.append(
                        Problem(
                            INTERFACES,
                            _instance_label(name, instance),
                            error,
                            address("interface", name, instance="" if instance is None else str(instance)),
                        )
                    )
                    continue
                instances["" if instance is None else str(instance)] = location
            declaration.interfaces.append(InterfaceRequirement(name, instances=instances))
        else:
            declaration.problems.append(
                Problem(
                    INTERFACES, name, "'%s' is not an interface requirement" % _fmt(value), address("interface", name)
                )
            )


def _parse_features(raw, declaration: Declaration) -> None:
    if raw is None:
        return
    if not isinstance(raw, dict):
        declaration.problems.append(
            Problem(FEATURES, FEATURES, "'%s' is not a mapping of feature names to descriptions" % _fmt(raw))
        )
        return
    for name, desc in raw.items():
        name = str(name)
        if isinstance(desc, dict):
            _parse_feature(name, desc, declaration)
        else:
            declaration.features[name] = "" if desc is None else str(desc).strip()


def _parse_feature(name: str, raw: dict, declaration: Declaration) -> None:
    """A feature written as a mapping: what it is in words, the conditions it has to hold under, what to expect then."""
    from . import scenario_conditions, validation

    declaration.features[name] = "" if raw.get(DESC) is None else str(raw[DESC]).strip()
    unknown = [str(key) for key in raw if key not in FEATURE_KEYS]
    kind, conditions, problem = None, [], None
    if unknown:
        problem = "'%s' is not something a feature says: it says %s" % (
            "', '".join(unknown),
            ", ".join("'%s'" % key for key in FEATURE_KEYS),
        )
    elif raw.get(CONDITIONS) is not None:
        try:
            kind, conditions = scenario_conditions.parse(raw[CONDITIONS])
        except ValueError as e:
            problem = str(e)
    expect = raw.get(EXPECT)
    if problem is None and expect is not None:
        _criteria, problem = validation.parse(expect, "'%s'" % EXPECT)
    if problem is not None:
        declaration.problems.append(Problem(FEATURES, name, problem, address("feature", name)))
    elif raw.get(CONDITIONS) is not None or expect is not None:
        declaration.ensured.append(FeatureRequirement(name, kind, conditions, expect))


def _parse_has(raw: dict, declaration: Declaration) -> None:
    for key in HAS_KEYS:
        value = raw.get(key)
        if value is None:
            continue
        name = _HAS_NAMES.get(key, key)
        if not isinstance(value, bool):
            declaration.problems.append(
                Problem(HAS, key, "'%s' is true or false, not %s" % (key, _fmt(value)), address("has", key))
            )
        elif any(known.name == name for known in declaration.has):
            declaration.problems.append(
                Problem(HAS, key, "'%s' says what '%s' says already" % (key, name), address("has", key))
            )
        else:
            declaration.has.append(HasRequirement(name, value))


def parse(raw) -> typing.Optional[Declaration]:
    """The requirements a 'requirements:' section declares, or None when there is none.

    The free-form shapes the section had before it had structure are still
    read, as features: a paragraph is one feature ('LEGACY_FEATURE'), a list
    is one per item, and a key of the mapping that is not one of the
    sections is a feature named by it -- 'parameters:' too, where what it holds
    is a sentence rather than the names of parameters.
    """
    if raw is None:
        return None
    declaration = Declaration()
    if isinstance(raw, str):
        if raw.strip():
            declaration.features[LEGACY_FEATURE] = raw.strip()
        return declaration
    if isinstance(raw, list):
        for index, item in enumerate(raw, start=1):
            declaration.features[str(index)] = _fmt(item).strip()
        return declaration
    if not isinstance(raw, dict):
        declaration.problems.append(Problem(SECTION, SECTION, "'%s' is not a requirements section" % _fmt(raw)))
        return declaration

    _parse_features(raw.get(FEATURES), declaration)
    for key, value in raw.items():
        if (key == PARAMETERS and _legacy_paragraph(value)) or (key == PRICE and isinstance(value, str)):
            # 'parameters:' and 'price:' were headings like any other before
            # they had a meaning, and a sentence under one is still the
            # feature it was. A price is said under its currency, so nothing
            # written straight under 'price:' as text is one.
            declaration.features.setdefault(str(key), _fmt(value).strip())
            continue
        if key in (FEATURES,) + STRUCTURED or key in HAS_KEYS or value is None:
            continue
        if isinstance(value, dict) and (CONDITIONS in value or EXPECT in value):
            # Read as a sentence it would be one nobody wrote, checked by nothing.
            problem = "a feature that states '%s' or '%s' is written under '%s:', as '%s: {%s: ...}'" % (
                CONDITIONS,
                EXPECT,
                FEATURES,
                FEATURES,
                key,
            )
            declaration.problems.append(Problem(FEATURES, str(key), problem))
            continue
        # A free-form paragraph under a heading of its own: the mapping form of
        # the section before it had structure. A feature by another name, and
        # one the structured section has not already named.
        declaration.features.setdefault(str(key), _fmt(value).strip())
    if raw.get(PARAMETERS) is not None and not _legacy_paragraph(raw[PARAMETERS]):
        _parse_parameters(raw[PARAMETERS], declaration)
    if raw.get(PORTS) is not None:
        _parse_ports(raw[PORTS], declaration)
    if raw.get(INTERFACES) is not None:
        _parse_interfaces(raw[INTERFACES], declaration)
    if raw.get(PHYSICS) is not None:
        _parse_physics(raw[PHYSICS], declaration)
    if raw.get(MATCH) is not None:
        _parse_match(raw[MATCH], declaration)
    if raw.get(PRICE) is not None and not isinstance(raw[PRICE], str):
        _parse_price(raw[PRICE], declaration)
    _parse_has(raw, declaration)
    return declaration


def of_shape(shape: Shape) -> typing.Optional[Declaration]:
    """The requirements an object declares, through whatever it resolves to.

    'final_config()' rather than 'config', for the reason 'simulation.of_shape'
    reads it: an alias and an enrich answer for what they point at, and an
    enrich that states requirements of its own states them on top.
    """
    from .shape_config import final_config

    config = final_config(shape)
    return parse(config.get(SECTION) if isinstance(config, dict) else None)


def _instance_label(interface: str, instance) -> str:
    """How one instance of an interface is named in a report."""
    return "%s (%s)" % (interface, "unnamed" if instance in (None, "") else instance)


# ---------------------------------------------------------------------------
# What the model is
# ---------------------------------------------------------------------------


def _instance_full_name(state: str, instance: str) -> str:
    """An inherited instance's name, the way 'WithPorts.instantiate_interfaces' composes it."""
    if instance and state:
        return state + "-" + instance
    return instance or state


def implemented_interfaces(shape) -> dict:
    """{interface full name: {instance name: [Location]}} of everything 'shape' implements.

    Every level of the inheritance, abstract interfaces included, each instance
    placed where it is in the object's own frame: implementing 'm3-thru' is
    implementing 'm3' as well, which is what "has an M3 hole" means to
    'pc search --interface' too (see 'shape_ports.interface_closure').

    A list per instance, because one inherited interface can be reached under
    the same instance name by more than one path - two interfaces that both
    inherit it - and each path places it where its own instance is. Keeping only
    the first would fail a location the second meets.
    """
    from .shape_ports import port_carrier

    carrier = port_carrier(shape)
    found: dict = {}
    if carrier is None or not hasattr(carrier, "get_parents"):
        return found

    def walk(parents, state: str, placement: Location, seen: frozenset) -> None:
        for inherit in (parents or {}).values():
            interface = getattr(inherit, "interface", None)
            if interface is None:
                continue
            names = {inherit.name, getattr(interface, "full_name", inherit.name)}
            for instance, location in (inherit.instances or {}).items():
                full = _instance_full_name(state, instance)
                placed = placement * (location if location is not None else Location())
                for name in names:
                    found.setdefault(name, {}).setdefault(full, []).append(placed)
                key = (interface.full_name, full)
                if key not in seen:
                    walk(interface.get_parents(), full, placed, seen | {key})

    walk(carrier.get_parents(), "", Location(), frozenset())
    return found


def _sketch_spellings(port) -> set:
    """Every name a port's boundary sketch answers to: qualified or not, with its parameters or without."""
    spellings = set()
    for attribute in ("source_sketch_spec", "source_sketch_name"):
        value = getattr(port, attribute, None)
        if value:
            spellings.add(value)
    sketch = getattr(port, "sketch", None)
    if sketch is not None:
        spellings.add(sketch.name)
        spellings.add("%s:%s" % (sketch.project_name, sketch.name))
    spellings |= {spelling.split(";", 1)[0] for spelling in spellings}
    return spellings


def _stated_physics(shape) -> dict:
    """What an object's 'properties: physics:' states about itself."""
    from .shape_config import final_config

    config = final_config(shape) or {}
    properties = config.get("properties") if isinstance(config, dict) else None
    physics = properties.get("physics") if isinstance(properties, dict) else None
    return physics if isinstance(physics, dict) else {}


# What the solid a part or an assembly is made of works out when it does not
# state them (see 'partcad.physics'). For an assembly some of whose parts weigh
# nothing known, these are what the others add up to - not the assembly's.
_FROM_THE_SOLID = ("mass", "centerOfMass", "inertia")


async def resolve_physics_async(ctx: Context, shape: Shape, paths) -> dict:
    """{path: (value or None, source or reason)} for each property asked about.

    What 'pc info' says the object's physics is, by the code that says it
    ('physics.resolved_async()'): what it states, what its material lends - a
    density, a friction - and what its solid works out to - a mass, a centre of
    mass, an inertia, or for an assembly what its parts add up to. A scene and a
    sketch have what they state and nothing else. A value none of that gives is
    reported as unknown, which fails a requirement on it: PartCAD cannot say it
    is met.
    """
    from . import physics as pc_physics

    answers = {}
    if DIMENSIONS in paths:
        # Measured, not stated: no 'physics:' section has it to say.
        answers[DIMENSIONS] = await dimensions_async(ctx, shape)
        paths = [path for path in paths if path != DIMENSIONS]
        if not paths:
            return answers

    resolved = await pc_physics.resolved_async(ctx, shape)
    if resolved is None:
        stated = _stated_physics(shape)
        physics, sources, unknown = dict(stated), {key: pc_physics.STATED for key in stated}, None
    else:
        physics, sources, unknown = resolved
        # Said the way 'pc info' prints it, which starts with what the
        # report around it already says.
        unknown = unknown.removeprefix("not known: ") if unknown else unknown

    # An assembly's total over the parts that could be weighed is not what it
    # weighs; a part's centre of mass is its solid's whether or not anything
    # says what the solid is made of.
    partial = unknown is not None and getattr(shape, "kind", None) == "assembly"

    for path in paths:
        head, _, member = path.partition(".")
        value = physics.get(head)
        source = sources.get(head, pc_physics.STATED)
        if member:
            value = value.get(member) if isinstance(value, dict) else None
        from_the_solid = head in _FROM_THE_SOLID and unknown is not None
        if value is None:
            # A part's reason is why it has no mass, which is also why it has
            # no inertia; its centre of mass is its solid's, and has another.
            weighs = partial or head in ("mass", "inertia")
            reason = (
                unknown if from_the_solid and weighs else "it states no '%s', and nothing it is made of says" % path
            )
            answers[path] = (None, reason)
        elif partial and from_the_solid and source != pc_physics.STATED:
            answers[path] = (None, unknown)
        else:
            answers[path] = (value, source)
    return answers


# What 'dimensions_async' says its numbers are.
MEASURED = "its bounding box, measured"

# The kinds of object with geometry to measure.
_MEASURED_KINDS = ("part", "assembly", "scene", "sketch")


async def dimensions_async(ctx: Context, shape: Shape):
    """(the size of 'shape' along its own X, Y and Z in millimetres, or None; where that is from, or why it is None).

    The size of its axis-aligned bounding box, in its own frame -- what 'pc
    info' reports as its 'BoundingBox: size'. A part's and a sketch's is the box
    it recorded as it was built ('Shape.get_bounding_box_async'). An assembly's
    and a scene's is the box around the tree it is built as, measured by the
    same code in one sandbox trip ('measure.bbox'): the box an assembly composes
    from its children's for the exploded view is never smaller than what it
    holds, and larger where a child is turned, which a requirement on its size
    would read as a size it does not have.
    """
    from . import measure

    kind = getattr(shape, "kind", None)
    if kind not in _MEASURED_KINDS:
        return None, "a %s has no geometry to measure" % kind
    try:
        if kind in ("part", "sketch"):
            box = await shape.get_bounding_box_async(ctx)
        else:
            tree = await shape.get_wrapped(ctx)
            if tree is None:
                return None, "it did not build"
            cacheable: typing.Optional[typing.Callable[[], bool]] = getattr(shape, "artifacts_cacheable", None)
            box = await measure.bbox(ctx, tree, cacheable=cacheable() if callable(cacheable) else True)
    except Exception as e:  # pylint: disable=broad-except
        return None, "it could not be measured: %s" % e
    if box is None:
        return None, "it is empty, or did not build"
    return [box[axis + 3] - box[axis] for axis in range(3)], MEASURED


# ---------------------------------------------------------------------------
# The verdicts
# ---------------------------------------------------------------------------


# Whether a scenario ensures a feature that states conditions.
ENSURED = "ensured"
NOT_ENSURED = "not-ensured"
# Its scenario could not be run here, and its own check is skipped for it.
NOT_KNOWN = "not-known"
# Its scenario was not run, because the report was asked for without.
NOT_RUN = "not-run"


class Check:
    """One requirement and what the model made of it.

    'passed' is None until the model has been asked - a report that only lists
    the requirements, which is what the IDE shows while a check is running.
    """

    def __init__(self, section: str, name: str, requirement: str, passed=None, detail=None, address=None, desc=None):
        self.section = section
        self.name = name
        self.requirement = requirement
        self.passed: typing.Optional[bool] = passed
        self.detail: typing.Optional[str] = detail
        # The requirement checked, as 'address()' says it; None for a check of
        # no one requirement - a 'feature:' that names nothing.
        self.address: typing.Optional[dict] = address
        # What the requirement is for, in words, where it says: a parameter's
        # 'desc'. Prose, and never part of the verdict.
        self.desc: typing.Optional[str] = desc

    def to_dict(self) -> dict:
        found = {
            "section": self.section,
            "name": self.name,
            "requirement": self.requirement,
            "passed": self.passed,
            "detail": self.detail,
            "address": self.address,
        }
        if self.desc:
            found["desc"] = self.desc
        return found

    def __repr__(self) -> str:
        return "<requirement %s:%s %s: %s>" % (self.section, self.name, self.requirement, self.passed)


class Report:
    """Everything about one object's requirements: the features, and a check per requirement."""

    def __init__(self, object_name: str, kind: str, declaration: typing.Optional[Declaration]):
        self.object_name = object_name
        self.kind = kind
        self.declaration = declaration
        self.verified = False
        # Asked of some of the features and of nothing else ('check_async', 'only').
        self.partial = False
        # What was found wrong that is no requirement not met, as sentences.
        self.warnings: list = []
        self.checks: list = []
        # feature name -> the 'qual: sim:' entries that name it, in declaration order.
        self.simulations: dict = {}
        # feature name -> the analysis scenarios that name it, as
        # {"analysis": "fea", "name": "<scenario>"}, in the order 'cae.ANALYSES'
        # and then each section lists them.
        self.analyses: dict = {}
        # feature name -> the checks plugins supply that name it, as
        # {"subtype": "other", "name": "<check>"}.
        self.tests: dict = {}
        # feature name -> what a verified report found of one that states
        # conditions: {"by": {"analysis", "name"} or None, "verdict": 'ENSURED',
        # 'NOT_ENSURED', 'NOT_KNOWN' or 'NOT_RUN', "detail"}.
        self.ensured: dict = {}

    @property
    def feature_counts(self) -> dict:
        """How many features there are of each sort: ensured, not ensured, not known to be, stating no conditions."""
        declared = self.declaration
        stating = declared.ensured if declared is not None else []
        found = [self.ensured.get(feature.name, {}).get("verdict") for feature in stating]
        return {
            "ensured": sum(verdict == ENSURED for verdict in found),
            "not_ensured": sum(verdict == NOT_ENSURED for verdict in found),
            "not_known": sum(verdict in (NOT_KNOWN, NOT_RUN) for verdict in found),
            # TODO: whether one of these should ever fail a manufacturable object. Not now: nothing can be run for a
            # sentence about looks or noise, and every package in the index has some (D15 of
            # docs/design/analysis-framework.md).
            "no_conditions": (len(declared.features) if declared is not None else 0) - len(stating),
        }

    @property
    def defined(self) -> bool:
        return self.declaration is not None and not self.declaration.empty

    @property
    def failed(self) -> list:
        return [check for check in self.checks if check.passed is False]

    @property
    def unknown(self) -> list:
        """The features with no verdict once asked: a scenario of one is skipped here by its own check, or was not run."""
        return [check for check in self.checks if check.section == FEATURES and check.passed is None and self.verified]

    @property
    def complete(self) -> bool:
        """Whether every requirement was asked, and so whether a verdict on all of them can be made of it."""
        return (
            self.verified
            and not self.partial
            and not any(found["verdict"] == NOT_RUN for found in self.ensured.values())
        )

    def to_dict(self) -> dict:
        from . import validation

        features = []
        stated = {each.name: each for each in (self.declaration.ensured if self.declaration is not None else [])}
        for name, desc in (self.declaration.features if self.declaration is not None else {}).items():
            features.append(
                {
                    "name": name,
                    "desc": desc,
                    "simulations": list(self.simulations.get(name, [])),
                    "analyses": [dict(entry) for entry in self.analyses.get(name, [])],
                    "tests": [dict(entry) for entry in self.tests.get(name, [])],
                    # Null for a feature that is a sentence: nothing here is
                    # for PartCAD to say of it.
                    "conditions": stated[name].stated() if name in stated else None,
                    "expect": validation.text_of(stated[name].expect, folded=True) if name in stated else None,
                    "ensured": self.ensured.get(name),
                }
            )
        return {
            "object": self.object_name,
            "kind": self.kind,
            "defined": self.defined,
            "verified": self.verified,
            "complete": self.complete,
            "features": features,
            "feature_counts": self.feature_counts,
            "requirements": [check.to_dict() for check in self.checks],
            "warnings": list(self.warnings),
        }


def _feature_references(shape: Shape, declaration: typing.Optional[Declaration], report: Report) -> None:
    """Which 'qual: sim:' entries and analysis scenarios demonstrate which feature, and which name one nobody declared."""
    from . import cae, simulation, validation
    from .qual import config as qual_config

    features = declaration.features if declaration is not None else {}
    declared = (": they declare %s" % ", ".join(sorted(features))) if features else ""
    for entry in simulation.of_shape(shape):
        for feature in entry.features:
            if feature in features:
                report.simulations.setdefault(feature, []).append(entry.name)
            else:
                report.checks.append(
                    Check(
                        SIMULATE,
                        entry.name,
                        "feature %s" % feature,
                        passed=False,
                        detail="the simulation names the feature '%s', which the requirements do not declare%s"
                        % (feature, declared),
                    )
                )

    for subtype in qual_config.PLUGIN_SUBTYPES:
        for name, entry in qual_config.subtype_section(shape, subtype).items():
            if not isinstance(entry, dict) or qual_config.PATH not in entry:
                # A built-in check's parameters, which are not about a feature.
                continue
            for feature in cae.declared_features(entry.get(cae.FEATURE)):
                if feature in features:
                    report.tests.setdefault(feature, []).append({"subtype": subtype, "name": str(name)})
                    continue
                # Not a requirement not met, as it is of a simulation: the key was
                # accepted here and read by nothing, so a released package may
                # hold one (docs/design/analysis-framework.md, section 13).
                report.warnings.append(
                    "the '%s: %s: %s:' check names the feature '%s', which the requirements do not declare%s"
                    % (qual_config.SECTION, subtype, name, feature, declared)
                )

    for analysis in cae.ANALYSES:
        if analysis == cae.MULTIBODY:
            # The simulations above, whichever section they are stated in.
            continue
        try:
            scenarios = cae.of_shape(shape, analysis)
        except cae.CaeConfigError:
            # A section that cannot be read is its analysis's own check to
            # fail, with the sentence saying why; nothing in it names anything.
            continue
        for scenario in scenarios:
            for feature in scenario.features:
                if feature in features:
                    # With the limit it holds the part to, where it states one:
                    # what a reader of the feature wants beside it, and the one
                    # place the requirement and the number it is held to meet.
                    report.analyses.setdefault(feature, []).append(
                        {
                            "analysis": analysis,
                            "name": scenario.name,
                            "validation": validation.text_of(scenario.validation),
                            # Where the fluid of a flow is, which says what a
                            # client calls it ('cae_kinds.title') and opens it on.
                            "domain": scenario.domain,
                        }
                    )
                    continue
                report.checks.append(
                    Check(
                        analysis,
                        scenario.name,
                        "feature %s" % feature,
                        passed=False,
                        # 'warpage:' has no scenarios, and so none to name.
                        detail="the %s names the feature '%s', which the requirements do not declare%s"
                        % (
                            ("'warpage:' section" if analysis == cae.WARPAGE else scenario.said),
                            feature,
                            declared,
                        ),
                    )
                )


def _declared_checks(declaration: Declaration) -> dict:
    """{section: [(requirement, Check)]} with nothing verified yet."""
    checks = {section: [] for section in CHECKED}
    for feature in declaration.ensured:
        check = Check(FEATURES, feature.name, feature.describe(), address=address("feature", feature.name))
        checks[FEATURES].append((feature, check))
    for parameter in declaration.parameters:
        check = Check(
            PARAMETERS,
            parameter.name,
            parameter.describe(),
            address=address("param", parameter.name),
            desc=parameter.desc,
        )
        checks[PARAMETERS].append((parameter, check))
    for port in declaration.ports:
        checks[PORTS].append((port, Check(PORTS, port.name, port.describe(), address=address("port", port.name))))
    for interface in declaration.interfaces:
        if interface.instances is None:
            text = interface.anywhere.describe() if interface.anywhere is not None else "implemented"
            check = Check(INTERFACES, interface.name, text, address=address("interface", interface.name))
            checks[INTERFACES].append((interface, check))
            continue
        for instance, location in interface.instances.items():
            text = location.describe() if location is not None else "present"
            check = Check(
                INTERFACES,
                _instance_label(interface.name, instance),
                text,
                address=address("interface", interface.name, instance=instance),
            )
            checks[INTERFACES].append(((interface, instance, location), check))
    for physics in declaration.physics:
        check = Check(PHYSICS, physics.path, physics.describe(), address=address("physics", physics.path))
        checks[PHYSICS].append((physics, check))
    for matched in declaration.match:
        check = Check(
            MATCH,
            matched.name,
            matched.describe(),
            address=address("match", matched.reference, amount=matched.amount),
        )
        checks[MATCH].append((matched, check))
    for price in declaration.price:
        check = Check(PRICE, price.currency, price.describe(), address=address("price", price.currency))
        checks[PRICE].append((price, check))
    for has in declaration.has:
        checks[HAS].append((has, Check(HAS, has.name, has.describe(), address=address("has", has.name))))
    return checks


# How deep a chain of aliases and enriches is followed to the instance it is of.
_MAX_REFERENCES = 16


def declared_object(ctx: Context, shape: Shape):
    """The object 'shape' is an instance of -- itself, unless it is one with other parameter values.

    Requirements are of the declaration, which every instance shares: what an
    instance ('bracket;width=20') is required to declare is what 'bracket'
    declares, whose default is not the 20 the instance was asked for. An alias
    of an instance ('source: ":bracket;width=20"') is that instance under a name
    of its own, and so is every enrich (an alias to the instance its 'with'
    asks for): each is held to what 'bracket' declares too, as the instance is.
    An alias of 'bracket' itself is itself, which answers for 'bracket' anyway.
    """
    from partcad_utils.utils import parse_parameterized_name

    from .reference import REFERENCE_TYPES

    getters = {"part": "_get_part", "assembly": "_get_assembly", "sketch": "_get_sketch", "scene": "_get_scene"}
    getter = getattr(ctx, getters.get(getattr(shape, "kind", "part"), ""), None)
    if getter is None:
        return shape

    def look_up(name):
        try:
            return getter(name)
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("%s: it could not be looked up: %s" % (name, e))
            return None

    base, values = parse_parameterized_name(getattr(shape, "name", "") or "")
    if values:
        found = look_up("%s:%s" % (shape.project_name, base))
        return found if found is not None else shape

    current, seen = shape, set()
    for _ in range(_MAX_REFERENCES):
        config = current.config if isinstance(getattr(current, "config", None), dict) else {}
        source = config.get("source_resolved")
        if config.get("type") not in REFERENCE_TYPES or config.get("type") == "compound" or not source:
            return shape
        if source in seen:
            return shape
        seen.add(source)
        base, values = parse_parameterized_name(source)
        if values:
            found = look_up(base)
            return found if found is not None else shape
        current = look_up(source)
        if current is None:
            return shape
    return shape


def declared_parameters(shape: Shape) -> dict:
    """{name: declaration} of the parameters 'shape' declares, each expanded ('size: 3' is a float of 3)."""
    import copy

    from partcad_utils.parameters import normalize_parameters

    from .shape_config import final_config

    config = final_config(shape)
    raw = config.get("parameters") if isinstance(config, dict) else None
    if not isinstance(raw, dict):
        return {}
    expanded = normalize_parameters(copy.deepcopy(dict(raw)))
    return {str(name): value for name, value in expanded.items() if isinstance(value, dict)}


def _spelled(value) -> str:
    """A value as a parameter's name spells it: the integer 3 and the text '3' are one value of an 'enum'."""
    from partcad_utils.parameters import format_assignment

    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return format_assignment(value)


def _a(noun) -> str:
    """'a float', 'an int'."""
    noun = str(noun)
    return "%s %s" % ("an" if noun[:1] in "aeiou" else "a", noun)


def _declared_text(declaration: typing.Optional[dict], object_type=None, kind: str = "object") -> str:
    """What a parameter's declaration says, the way a requirement says it: 'float, min 10, max 100, default 50'."""
    if declaration is None:
        return "not declared: a parameter every '%s' %s takes" % (object_type, kind)
    parts = [str(declaration.get("type", "float"))]
    for field in ("min", "max"):
        if declaration.get(field) is not None:
            parts.append("%s %s" % (field, _fmt(declaration[field])))
    if "default" in declaration:
        parts.append("default %s" % _fmt(declaration["default"]))
    if declaration.get("enum") is not None:
        parts.append("enum %s" % _fmt(declaration["enum"]))
    return ", ".join(parts)


def _default_matches(spec: typing.Optional[ValueSpec], value) -> bool:
    """'spec.matches(value)', and a string the same text as a constant written: a string parameter's '10' is '10'.

    A required '10' is read as the number, which a string never equals; it is
    compared as it was written instead, so '010' is not '10'.

    No spec -- an item whose expression came to nothing -- requires nothing of
    its value, as a coordinate of a vector that does is not compared.
    """
    if spec is None:
        return True
    if spec.matches(value):
        return True
    if not isinstance(value, str) or spec.conditions:
        return False
    if isinstance(spec.raw, str):
        return value in (term.strip() for term in spec.raw.split(","))
    return _spelled(spec.raw) == value


def parameter_mismatches(requirement: ParameterRequirement, declaration: typing.Optional[dict]) -> list:
    """What about a parameter's declaration is not what 'requirement' requires of it, as sentences.

    An absent bound is no bound: a parameter with no 'min' takes any value below,
    which a requirement that the 'min' be at most 10 ('<=10') allows and one that
    it be 10 does not. An absent default and an absent 'enum' are nothing to
    compare, and fail anything required of them.
    """
    from partcad_utils.parameters import NUMERIC_TYPES

    declaration = declaration if isinstance(declaration, dict) else {}
    problems = []
    spec = requirement.specs.get("type")
    declared_type = declaration.get("type", "float") if declaration else None
    if spec is not None and not spec.matches(declared_type):
        if declared_type is None:
            problems.append("it states no type, and has to be %s" % spec)
        else:
            problems.append("it is %s, and has to be %s" % (_a(declared_type), spec))
    ranged = [field for field in ("min", "max") if field in requirement.specs]
    if ranged and declared_type is not None and declared_type not in NUMERIC_TYPES:
        # What 'min' and 'max' bound is a number: one of a string bounds nothing.
        problems.append(
            "it is %s, and only %s parameter has the %s required of it"
            % (_a(declared_type), " or ".join(_a(t) for t in NUMERIC_TYPES), " and ".join(ranged))
        )
        ranged = []
    for field, unbounded, side in (("min", -math.inf, "below"), ("max", math.inf, "above")):
        spec = requirement.specs.get(field)
        if spec is None or field not in ranged:
            continue
        bound = declaration.get(field)
        if not spec.matches(bound if _is_number(bound) else unbounded):
            if _is_number(bound):
                problems.append("its %s is %s, and has to be %s" % (field, _fmt(bound), spec))
            else:
                problems.append(
                    "it states no %s (it takes any value %s), and its %s has to be %s" % (field, side, field, spec)
                )
    has_default = "default" in declaration and declaration.get("default") is not None
    default = declaration.get("default")
    if requirement.default_items is not None:
        if not has_default:
            problems.append("it states no default, and has to default to %s" % _vector_text(requirement.default_items))
        elif (
            not isinstance(default, (list, tuple))
            or len(default) != len(requirement.default_items)
            or not all(_default_matches(item, value) for item, value in zip(requirement.default_items, default))
        ):
            problems.append(
                "it defaults to %s, and has to default to %s" % (_fmt(default), _vector_text(requirement.default_items))
            )
    elif "default" in requirement.specs:
        spec = requirement.specs["default"]
        if not has_default:
            problems.append("it states no default, and has to default to %s" % spec)
        elif not _default_matches(spec, default):
            problems.append("it defaults to %s, and has to default to %s" % (_fmt(default), spec))
    if requirement.enum is not None:
        allowed = declaration.get("enum")
        required = sorted({_spelled(item) for item in requirement.enum})
        if not isinstance(allowed, (list, tuple)) or not allowed:
            problems.append("it states no enum (it takes any value), and has to take only %s" % _fmt(requirement.enum))
        elif sorted({_spelled(item) for item in allowed}) != required:
            problems.append("its enum is %s, and has to be %s" % (_fmt(list(allowed)), _fmt(requirement.enum)))
    return problems


def value_mismatches(requirement: ParameterRequirement, value, known: bool = True) -> list:
    """What about the value a parameter is built with is not what 'requirement' requires of it, as sentences.

    'known' is False where the object has no value for it at all (an
    object-type parameter nothing set), which fails anything required of it.
    """
    problems = []
    if requirement.value_items is not None:
        required = _vector_text(requirement.value_items)
        if not known:
            problems.append("it has no value, and its value has to be %s" % required)
        elif (
            not isinstance(value, (list, tuple))
            or len(value) != len(requirement.value_items)
            or not all(_default_matches(item, each) for item, each in zip(requirement.value_items, value))
        ):
            problems.append("its value is %s, and has to be %s" % (_fmt(value), required))
    elif "value" in requirement.specs:
        spec = requirement.specs["value"]
        if not known:
            problems.append("it has no value, and its value has to be %s" % spec)
        elif not _default_matches(spec, value):
            problems.append("its value is %s, and has to be %s" % (_fmt(value), spec))
    return problems


def _requires_value(requirement: ParameterRequirement) -> bool:
    return requirement.value_items is not None or "value" in requirement.specs


def _built_value(shape: Shape, built: dict, accepted: dict, name: str, kind: str):
    """(value, known) of the parameter 'name' as 'shape' is built: declared, or one its type takes."""
    from partcad_utils.parameters import has_value, parameter_value

    from .shape_config import final_config, object_type_parameter

    declaration = built.get(name)
    if declaration is not None:
        return parameter_value(declaration), has_value(declaration)
    if name in accepted:
        value = object_type_parameter(final_config(shape), accepted, name, kind, getattr(shape, "name", ""))
        return value, value is not None
    return None, False


async def _verify_parameters(ctx: Context, shape: Shape, entries) -> None:
    """Hold the object's declared parameters to 'parameters:', and its design to using each one.

    Of the declaration rather than of an instance (see 'declared_object'). A
    parameter the object does not declare and its type takes anyway -- an
    object-type parameter, 'tolerance' of a homogeneous part, the CMF ones of
    every part -- is one it has; it states nothing about it, so whatever is
    required of its type, range, default or enum fails.
    """
    from . import factory, parameter_use
    from .shape_config import final_config

    declaring = declared_object(ctx, shape)
    declared = declared_parameters(declaring)
    config = final_config(declaring)
    object_type = config.get("type") if isinstance(config, dict) else None
    kind = getattr(declaring, "kind", "part")
    accepted = factory.accepted_object_type_parameters(kind, object_type) or {}

    present = [
        requirement.name for requirement, _ in entries if requirement.name in declared or requirement.name in accepted
    ]
    if present:
        # What its design is made by, fetched as a build would fetch it, so a
        # fresh checkout of a package whose file comes from a URL can be read.
        # Nothing is built. What cannot be fetched is said by 'uses': it cannot
        # be read, and so whether it is used is not known.
        made_by, _ = parameter_use.source_of(ctx, kind, declaring)
        prepare = getattr(made_by, "prepare_async", None)
        if prepare is not None:
            try:
                await prepare(wait=True)
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("%s could not be prepared to be read: %s" % (getattr(made_by, "name", made_by), e))
    uses = parameter_use.uses(ctx, declaring, present) if present else {}
    # What the object at hand is built with, which an instance has of its own:
    # what a requirement on the value is held to.
    built = declared_parameters(shape) if any(_requires_value(requirement) for requirement, _ in entries) else {}
    for requirement, check in entries:
        name = requirement.name
        if name not in declared and name not in accepted:
            check.passed = False
            check.detail = "it declares no parameter '%s'; %s" % (
                name,
                ("its parameters are %s" % ", ".join(sorted(declared))) if declared else "it declares no parameters",
            )
            continue
        declaration = declared.get(name)
        problems = parameter_mismatches(requirement, declaration)
        said = _declared_text(declaration, object_type, kind)
        if _requires_value(requirement):
            value, known = _built_value(shape, built, accepted, name, kind)
            problems.extend(value_mismatches(requirement, value, known))
            said = "%s; its value is %s" % (said, _fmt(value))
        use = uses.get(name) or parameter_use.Use(None, "it could not be looked at")
        if use.used is False:
            problems.append("it is not used: %s" % use.how)
        elif use.used is None:
            problems.append("not known whether it is used: %s" % use.how)
        check.passed = not problems
        check.detail = "; ".join(problems) if problems else "%s; %s" % (said, use.how)


async def _verify_ports(ctx: Context, shape: Shape, entries) -> None:
    from . import shape_ports

    await shape_ports.prepare_async(shape, ctx)
    ports = {record.name: record for record in shape_ports.own_ports(shape)}
    for requirement, check in entries:
        record = ports.get(requirement.name)
        if record is None:
            check.passed = False
            check.detail = "there is no port '%s'; %s" % (
                requirement.name,
                ("the ports are %s" % ", ".join(sorted(ports))) if ports else "it has no ports",
            )
            continue
        problem = requirement.location.mismatch(record.location) if requirement.location is not None else None
        if problem is None and requirement.sketch is not None:
            spellings = _sketch_spellings(record.port)
            if not requirement.sketch.matches(
                spellings, equal=lambda actual, required: _sketch_matches(shape, actual, required)
            ):
                drawn = sorted(spellings)
                problem = "its sketch is %s, and has to be %s" % (drawn[0] if drawn else "none", requirement.sketch)
        check.passed = problem is None
        check.detail = problem if problem is not None else _where(record.location)


def _sketch_matches(shape: Shape, spellings: set, required) -> bool:
    """Whether a required sketch name is one of the names a port's sketch answers to."""
    from partcad_utils.utils import resolve_resource_path

    if not spellings:
        return False
    required = str(required)
    candidates = {required, required.split(";", 1)[0]}
    try:
        package, name = resolve_resource_path(shape.project_name, required)
        candidates |= {"%s:%s" % (package, name), "%s:%s" % (package, name.split(";", 1)[0])}
    except Exception:  # pylint: disable=broad-except
        pass
    return bool(candidates & spellings)


def _where(location: Location) -> str:
    position, direction, angle = facing(location)
    return "at %s, facing %s, turned %s" % (
        _fmt(_rounded(position)),
        _fmt(_rounded(direction)),
        _fmt(round(angle, 6)),
    )


def _matching_interfaces(shape, name: str, implemented: dict) -> list:
    """The implemented interfaces a required name stands for.

    Resolved the way an 'implements:' key is, against the object's own package;
    a bare name nothing there declares is matched by its short name, the way
    'pc search --interface' matches one (see 'shape_ports.implementers').
    """
    from .shape_ports import qualified_interface_name, short_interface_name

    project = getattr(getattr(shape, "with_ports", None), "project", None)
    qualified = None
    if project is not None:
        try:
            qualified = qualified_interface_name(project, name)
        except Exception:  # pylint: disable=broad-except
            qualified = None
    if qualified is not None and qualified in implemented:
        return [qualified]
    if ":" in name:
        return []
    return [full for full in implemented if short_interface_name(full) == name]


async def _verify_interfaces(ctx: Context, shape, entries) -> None:
    from . import shape_ports

    await shape_ports.prepare_async(shape, ctx)
    implemented = implemented_interfaces(shape)
    for entry, check in entries:
        if isinstance(entry, tuple):
            requirement, instance, location = entry
        else:
            requirement, instance, location = entry, None, None
        names = _matching_interfaces(shape, requirement.name, implemented)
        instances = {}
        for name in names:
            for instance_name, placements in implemented[name].items():
                instances.setdefault(instance_name, []).extend(placements)
        if not instances:
            check.passed = False
            check.detail = "it does not implement '%s'" % requirement.name
            continue

        if not isinstance(entry, tuple):
            if requirement.anywhere is None:
                check.passed = True
                check.detail = "implemented: %s" % _instance_list(instances)
                continue
            fitting = [
                name
                for name, placements in instances.items()
                if any(requirement.anywhere.mismatch(placed) is None for placed in placements)
            ]
            check.passed = bool(fitting)
            if fitting:
                check.detail = "%s %s there" % (
                    ", ".join(_instance_name(name) for name in fitting),
                    "is" if len(fitting) == 1 else "are",
                )
            else:
                check.detail = "no instance is at %s: %s" % (
                    requirement.anywhere.describe(),
                    "; ".join(
                        "%s %s" % (_instance_name(name), _where_any(placements))
                        for name, placements in instances.items()
                    ),
                )
            continue

        placements = instances.get(instance)
        if not placements:
            check.passed = False
            check.detail = "there is no %s: %s" % (
                "instance '%s'" % instance if instance else "unnamed instance",
                _instance_list(instances),
            )
            continue
        if location is None:
            check.passed = True
            check.detail = _where(placements[0])
            continue
        problems = [location.mismatch(placed) for placed in placements]
        fitting = [placed for placed, problem in zip(placements, problems) if problem is None]
        check.passed = bool(fitting)
        check.detail = _where(fitting[0]) if fitting else "; ".join(dict.fromkeys(problems))


def _where_any(placements: list) -> str:
    """Where an instance is, by every path that places it: once, if they all agree."""
    return " and ".join(dict.fromkeys(_where(placed) for placed in placements))


def _instance_name(name: str) -> str:
    return "'%s'" % name if name else "the unnamed one"


def _instance_list(instances: dict) -> str:
    names = [_instance_name(name) for name in instances]
    return ("the instances are %s" % ", ".join(names)) if len(names) > 1 else "the instance is %s" % names[0]


# The unit each physical property is stated in, for a report to say beside the
# number: the units 'physics' states its fields in (see the schema). A property
# that is dimensionless, a count or a flag has none.
_PHYSICS_UNITS = {
    DIMENSIONS: "mm",
    "mass": "kg",
    "density": "kg/m^3",
    "centerOfMass": "mm",
    "inertiaOrientation": "degrees",
    "inertia": "kg*m^2",
    "contactStiffness": "N/m",
    "contactDamping": "N*s/m",
    "minContactDepth": "mm",
    "maxContactVelocity": "mm/s",
}


def _quantity(path: str, value) -> str:
    unit = _PHYSICS_UNITS.get(path.partition(".")[0])
    return "%s %s" % (_fmt(value), unit) if unit else _fmt(value)


async def _verify_physics(ctx: Context, shape: Shape, entries) -> None:
    resolved = await resolve_physics_async(ctx, shape, [requirement.path for requirement, _ in entries])
    for requirement, check in entries:
        value, source = resolved.get(requirement.path, (None, "unknown"))
        if value is None:
            check.passed = False
            check.detail = "not known: %s" % source
            continue
        if requirement.vector is not None:
            if not isinstance(value, (list, tuple)) or len(value) != 3:
                check.passed = False
                check.detail = "it is %s (%s), which is not three values" % (_fmt(value), source)
                continue
            ok, axis = _vector_matches(requirement.vector, value)
            check.passed = ok
            check.detail = "%s (%s)%s" % (
                _quantity(requirement.path, value),
                source,
                "" if ok else ", and %s does not match" % axis,
            )
            continue
        check.passed = requirement.spec.matches(value)
        check.detail = "%s (%s)" % (_quantity(requirement.path, value), source)


async def matched_object_async(ctx: Context, shape: Shape, reference: str):
    """(the part or assembly a 'match:' requirement of 'shape' names, or None; why it is None).

    Resolved from the object's own package, the way 'implements:' and every
    other name in a declaration is: ':bracket' is a sibling, and
    '//pub/std/...:bracket' is wherever it says.
    """
    from partcad_utils.utils import resolve_resource_path

    from . import compare as pc_compare

    try:
        package, name = resolve_resource_path(shape.project_name, reference)
    except Exception as e:  # pylint: disable=broad-except
        return None, "'%s' is not an object's name: %s" % (reference, e)
    project = await ctx.get_project_async(package)
    if project is None:
        return None, "there is no package %s" % package
    kind = await project.object_kind_async(name)
    path = "%s:%s" % (package, name)
    if kind is None:
        return None, "there is no object %s" % path
    if kind not in pc_compare.KINDS:
        return None, "%s is a %s, and only a part or an assembly has a volume and a mass" % (path, kind)
    get_async = ctx.get_part_async if kind == "part" else ctx.get_assembly_async
    other = await get_async(path)
    if other is None:
        return None, "%s could not be loaded" % path
    return other, None


async def _verify_match(ctx: Context, shape: Shape, entries) -> None:
    """Hold the amounts 'match:' names to each object it names, by the rules 'pc compare' reads two objects by.

    A displacement is measured in a sandbox, so it is measured only of the
    object and of the references some requirement holds it to.
    """
    from . import compare as pc_compare

    kind = getattr(shape, "kind", None)
    if kind not in pc_compare.KINDS:
        for _, check in entries:
            check.passed = False
            check.detail = "a %s has no volume and no mass to match" % kind
        return

    displaced = {
        requirement.reference for requirement, _check in entries if requirement.amount == pc_compare.DISPLACEMENT
    }
    own = await pc_compare.side_async(ctx, shape, displacement=bool(displaced))
    others = {}
    for requirement, check in entries:
        if requirement.reference not in others:
            # One object that cannot be looked up or weighed fails the
            # requirements on it, and only those: the next object named may
            # be perfectly well matched.
            try:
                other, why = await matched_object_async(ctx, shape, requirement.reference)
                side = (
                    await pc_compare.side_async(ctx, other, displacement=requirement.reference in displaced)
                    if other is not None
                    else None
                )
            except Exception as e:  # pylint: disable=broad-except
                side, why = None, "could not be checked: %s" % e
            others[requirement.reference] = (side, why)
        side, why = others[requirement.reference]
        if side is None:
            check.passed = False
            check.detail = why
            continue
        entry = pc_compare.amount_entry(side, own, requirement.amount)
        check.passed, check.detail = pc_compare.within(entry, requirement.limit)


# What can be bought, and so priced (as 'supply.prices' says).
_PRICED = ("part", "assembly", "scene")


async def price_async(ctx: Context, shape: Shape):
    """({currency: (what buying one of 'shape' costs in it, [whom from])}, or None; why it is None, or None).

    Its quote ('partcad.supply_quote'), as the IDE's Buy tab and 'pc supply
    quote' ask for it, with no Build vs Buy choices -- what the object costs
    bought as it is procured -- added up once for each currency it can be
    bought in whole: every line item from the cheapest supplier quoting it in
    that currency ('supply_quote.total_in'). Not across currencies, since
    which of two is cheaper takes an exchange rate. None where any line item
    has no price at all, or where no one currency buys all of it: a total that
    leaves something out is not what it costs.
    """
    from . import supply_quote

    kind = getattr(shape, "kind", None)
    if kind not in _PRICED:
        return None, "a %s is not bought" % kind
    path = "%s:%s" % (shape.project_name, shape.name)
    try:
        quote = await supply_quote.quote_async(ctx, path)
    except supply_quote.QuoteError as e:
        return None, str(e)
    items = quote.get("items") or []
    if not items:
        return None, "nothing of it is bought"
    missing = supply_quote.unpriced(items)
    if missing:
        return None, "nobody quoted %s" % _first_few(missing)
    prices = {}
    in_currencies = supply_quote.currencies(items)
    for currency in in_currencies:
        if len(in_currencies) > 1:
            # Who has how many left for a line depends on whom the others are bought from.
            items = (await supply_quote.quote_async(ctx, path, currency=currency)).get("items") or []
        total = supply_quote.total_in(items, currency)
        if total is not None:
            prices[currency] = total
    if not prices:
        mixed = ", ".join(_price_text(entry["price"], entry["currency"]) for entry in quote.get("totals") or [])
        return None, (
            "no one currency buys all of it: it is quoted as %s, which cannot be added up without an exchange rate"
            % mixed
        )
    return prices, None


def _price_text(price: float, currency) -> str:
    from .render_overlay import price_text

    return price_text(price, currency)


def _quoted_text(prices: dict) -> str:
    """Every total of 'price_async', as a report says them: '12.00 USD, 11.00 EUR'."""
    return ", ".join(_price_text(total, currency) for currency, (total, _whom) in sorted(prices.items()))


async def _verify_price(ctx: Context, shape: Shape, entries) -> None:
    """Hold what buying one of the object costs to 'price:', in each currency it can be bought in.

    The currencies a requirement names are alternatives: one the object can be
    bought in holds it to the price under it, and one it cannot be bought in
    says which of the others does. Bought in none of them -- or only in a
    currency its suppliers do not name -- the price is not known in any of them:
    PartCAD has no exchange rate.
    """
    prices, why = await price_async(ctx, shape)
    if prices is None:
        for _, check in entries:
            check.passed = False
            check.detail = "not known: %s" % why
        return
    named = {currency: total for currency, total in prices.items() if currency}
    if not named:
        # A store that declares no currency quotes a bare number (see
        # 'supply_quote.provider_currency'): a price, in nothing anyone can name.
        for _, check in entries:
            check.passed = False
            check.detail = "not known: it is quoted as %s, in a currency its suppliers do not name" % _quoted_text(
                prices
            )
        return
    held = sorted(requirement.currency for requirement, _ in entries if requirement.currency in named)
    for requirement, check in entries:
        if requirement.currency in named:
            total, whom = named[requirement.currency]
            check.passed = requirement.spec.matches(total)
            check.detail = "%s (quoted by %s)" % (_price_text(total, requirement.currency), ", ".join(whom))
        elif held:
            check.passed = True
            check.detail = "it is not quoted in %s, and it is in %s, which 'price: %s' holds it to" % (
                requirement.currency,
                held[0],
                held[0],
            )
        else:
            check.passed = False
            check.detail = "not known in %s: it is quoted as %s, and PartCAD has no exchange rate" % (
                requirement.currency,
                _quoted_text(named),
            )


def _sets_of(summary: dict, where: str) -> list:
    """The sets of a CMF summary that say something of faces ('face') or of solids ('solid')."""
    key = "faces" if where == "face" else "solids"
    return [entry for entry in (summary or {}).get("sets") or [] if entry.get(key) not in (0, None)]


def _part_lacks(ctx: Context, part: Part, summary, component: str, where: str) -> typing.Optional[str]:
    """Why not every face (or solid) of a built 'part' is in a 'component' that is a claim; None when it is.

    'summary' is the CMF summary recorded with the part's geometry. A face or
    a solid in nothing fails it, and so does one in a colour that is only a
    picture - a source's colour no declaration claims, an 'rgba' - or in
    a reference that resolves to nothing: the requirement is that what it is in
    was specified, and could be had as specified (see 'partcad.cmf').
    """
    from .qual.basic import cmf as cmf_check

    things = "%ss" % where
    if not summary:
        # A part that states no CMF records none: it is in nothing at all.
        return "no %s on any of its %s" % (_WORDS[component], things)
    sets = _sets_of(summary, where)
    if component == "finish":
        # A summary counts the faces with no colour and the solids with no
        # material, and not the faces with no finish: none is as produced.
        missing = 0
        for entry in sets:
            if not entry.get(component):
                missing = "all" if entry.get("faces") == "all" else missing + entry.get("faces", 0)
        if not sets:
            missing = "all"
    else:
        missing = (summary.get("unspecified") or {}).get(component)
    if missing:
        return "no %s on %s %s" % (_WORDS[component], "any of its" if missing == "all" else missing, things)
    # Every set that names one, whichever sub-shapes it is counted on: a
    # part's own material is counted on its faces where only they are
    # addressed one by one.
    problems = []
    named = {entry.get(component) for entry in summary.get("sets") or [] if entry.get(component)}
    for reference in sorted(named):
        problems.extend(cmf_check.claim_problems(ctx, component, reference, part.project_name))
    return "; ".join(problems) or None


async def _parts_async(ctx: Context, shape: Shape) -> list:
    """Every part 'shape' is - itself, for a part - or holds, each once, looking inside every sub-assembly."""
    from .assembly import Assembly
    from .assembly_guide import resolve_alias

    if not isinstance(shape, Assembly):
        return [shape]
    found = {}

    async def walk(assembly: Assembly):
        target = resolve_alias(ctx, assembly)
        assert target is not None
        await target.do_instantiate()
        for child in target.children:
            if isinstance(child.item, Assembly):
                await walk(child.item)
            else:
                found.setdefault("%s:%s" % (child.item.project_name, child.item.name), child.item)

    await walk(shape)
    return list(found.values())


def _first_few(reasons: list) -> str:
    """The first three of 'reasons', and how many more there are."""
    shown = reasons[:3] + (["and %d more" % (len(reasons) - 3)] if len(reasons) > 3 else [])
    return "; ".join(shown)


async def _verify_dependencies(ctx: Context, shape: Shape, entries) -> None:
    """Hold the object to 'has_dependencies' and 'has_private_dependencies' (see 'partcad.object_dependencies')."""
    from . import object_dependencies

    try:
        found = await object_dependencies.collect_async(ctx, shape)
    except Exception as e:  # pylint: disable=broad-except
        for _, check in entries:
            check.passed = False
            check.detail = "not known: what it is built from could not be worked out: %s" % e
        return
    for requirement, check in entries:
        private = HAS_KEYS[requirement.name] == PRIVATE_DEPENDENCIES
        packages = found.private if private else found.packages
        has = bool(packages)
        if not has and found.unknown:
            # Nothing found where not everything could be looked at is not
            # "none": a part that did not build may be in anything.
            check.passed = False
            check.detail = "not known: %s" % _first_few(found.unknown)
            continue
        what = "a package outside %s" % object_dependencies.PUBLIC if private else "another package"
        if has:
            detail = "it draws on %s" % object_dependencies.describe(packages)
            if not requirement.required:
                detail = "it is required not to draw on %s, and does: %s" % (
                    what,
                    object_dependencies.describe(packages),
                )
        else:
            detail = "it draws on no %s" % what[2:]
        check.passed = has == requirement.required
        check.detail = detail


async def _parts_lacking(
    ctx: Context, parts, component: str, where: str, shape: typing.Optional[Shape] = None
) -> tuple:
    """(what each of 'parts' lacks of 'component', which of them could not be asked), as sentences.

    A part that is 'shape' itself is not named in its sentence: a report on one
    part is about that part already.
    """
    lacking, unknown = [], []
    for part in parts:
        named = "%s:%s" % (part.project_name, part.name)
        try:
            built = await part.get_wrapped(ctx)
        except Exception as e:
            built, why = None, ": %s" % e
        else:
            why = ""
        if built is None:
            unknown.append("%s did not build%s" % (named, why))
            continue
        # Asked as 'pc info' asks it: an alias records no summary of its
        # own, and answers with the one of the part it stands for.
        metadata = await part.get_metadata_async(ctx) or {}
        summary = metadata.get(shape_envelope.METADATA_CMF)
        why = _part_lacks(ctx, part, summary, component, where)
        if why is not None:
            lacking.append(why if part is shape else "%s: %s" % (named, why))
    return lacking, unknown


async def _verify_has(ctx: Context, shape: Shape, entries) -> None:
    """Hold the object to each yes-or-no requirement: of an assembly, of every part in it."""
    kind = getattr(shape, "kind", None)
    built_from = [entry for entry in entries if HAS_KEYS[entry[0].name] in (DEPENDENCIES, PRIVATE_DEPENDENCIES)]
    entries = [entry for entry in entries if entry not in built_from]
    if built_from:
        if kind in ("part", "assembly", "scene", "sketch"):
            await _verify_dependencies(ctx, shape, built_from)
        else:
            for _, check in built_from:
                check.passed = False
                check.detail = "a %s is not built from anything" % kind
    if not entries:
        return
    if kind not in ("part", "assembly"):
        for _, check in entries:
            check.passed = False
            check.detail = "a %s is not made of anything, and has no mass" % kind
        return
    # The parts, walked once and only for a requirement on what they are in:
    # what an assembly weighs is asked of the assembly, and a walk that cannot
    # be made is no reason for that to fail.
    parts = None
    for requirement, check in entries:
        if HAS_KEYS[requirement.name] is None:
            value, source = (await resolve_physics_async(ctx, shape, ["mass"]))["mass"]
            has = value is not None
            detail = ("%s (%s)" % (_quantity("mass", value), source)) if has else "not known: %s" % source
        else:
            if parts is None:
                try:
                    parts = await _parts_async(ctx, shape)
                except Exception as e:
                    parts = e
            if isinstance(parts, Exception):
                check.passed = False
                check.detail = "not known: its parts could not be listed: %s" % parts
                continue
            component, where = HAS_KEYS[requirement.name]
            lacking, unknown = await _parts_lacking(ctx, parts, component, where, shape)
            if unknown:
                # Not known is not met, whichever way it is required: a part
                # that did not build is in nothing anybody can tell.
                check.passed = False
                check.detail = "not known: %s" % _first_few(unknown + lacking)
                continue
            has = not lacking
            if has:
                detail = "every %s is in a %s that is a claim" % (where, _WORDS[component])
            else:
                detail = _first_few(lacking)
        check.passed = has == requirement.required
        if has and not requirement.required:
            detail = "it has one, and is required not to: %s" % detail
        check.detail = detail


class Asking(typing.NamedTuple):
    """How the features held to a scenario are asked: with what the run was given, and whether anything may be run.

    'run' is True, False - only what is known already - or the names of the
    features scenarios may be run for.
    """

    test_ctx: dict
    run: typing.Union[bool, typing.Collection[str]] = True

    @property
    def fast_only(self) -> bool:
        """Whether a scenario that says it is slow is passed over ('--fast-only')."""
        from .qual.qualification import Qualification

        return bool(self.test_ctx.get(Qualification.FAST_ONLY))

    def runs(self, feature: str) -> bool:
        return self.run if isinstance(self.run, bool) else feature in self.run


async def _verify_features(ctx: Context, shape: Shape, entries, report: Report, asking: Asking) -> None:
    """Hold each feature that states conditions to one of the scenarios that name it, one after another.

    Not together, for the reason the analyses' own checks give: a solver is
    what fills the machine. One that is not known, or has not been run, has no
    verdict: neither met nor not.
    """
    from . import cae_from

    # What a scenario is made of is asked for once, whoever needs it.
    with cae_from.once():
        for feature, check in entries:
            found = await _ensured_async(ctx, shape, feature, asking)
            report.ensured[feature.name] = found
            check.passed = {ENSURED: True, NOT_ENSURED: False}.get(found["verdict"])
            check.detail = found["detail"]


def scenarios_naming(shape: Shape, feature: str) -> tuple:
    """The scenarios of 'shape' that name 'feature', of every kind, and what could not be read, as sentences."""
    from . import cae

    found, unread = [], []
    for analysis in cae.ANALYSES:
        try:
            scenarios = cae.of_shape(shape, analysis)
        except cae.CaeConfigError as e:
            unread.append(str(e))
            continue
        found.extend(scenario for scenario in scenarios if feature in scenario.features)
    return found, unread


async def _ensured_async(ctx: Context, shape: Shape, feature: FeatureRequirement, asking: Asking) -> dict:
    """Which scenario ensures a feature, or why none does: 'Report.ensured'.

    A scenario ensures it when it names it, is of the kind the feature says can
    show it, is asked under everything the feature states, runs, passes its own
    'validation:' and meets the feature's 'expect:'. What the declaration
    settles is settled first: only a scenario that could ensure it is asked for,
    and its kind's own check is who is asked ('ImplementationTest.ask_async').

    So what becomes of one that did not run is that check's rule too: where it
    is excused here the feature is not known, unless another scenario ensures
    it, and anywhere else it is one more that does not ensure it.
    """
    from . import cae
    from .qual import registry

    naming, unread = scenarios_naming(shape, feature.name)
    candidates, reasons, unknown, waiting = [], [], [], []
    for scenario in naming:
        try:
            why = await _asked_otherwise(ctx, shape, feature, scenario, asking)
        except BindError as e:
            # The requirement's own: no scenario mends it.
            return {"by": None, "verdict": NOT_ENSURED, "detail": str(e)}
        except Exception as e:  # pylint: disable=broad-except
            why = "%s names it, and it could not be read: %s" % (_scenario_said(scenario), e)
        if why is None:
            candidates.append(scenario)
        else:
            reasons.append(why)
    for scenario in candidates:
        said = _scenario_said(scenario)
        if scenario.analysis == cae.MULTIBODY and not scenario.validation and feature.expect is None:
            reasons.append("%s names it, and it states no 'validation:', so nothing says how to judge it" % said)
            continue
        check = registry.check_of(scenario.analysis)
        passed_over = scenario.timeout is not None and asking.fast_only
        answer = await check.ask_async(
            ctx,
            shape,
            scenario,
            asking.test_ctx,
            measured=feature.expect is not None,
            run=asking.runs(feature.name) and not passed_over,
        )
        if passed_over and answer is not None and not answer.ran:
            # Nobody asks it in this run, so that nobody could have answered it is not found out here.
            answer = None
        if answer is None:
            waiting.append((scenario, check.slow(ctx, shape, scenario)))
        elif answer.excused:
            unknown.append("%s names it, and could not be run here: %s" % (said, answer.said))
        elif not answer.ran:
            reasons.append("%s names it, and did not run: %s" % (said, answer.said))
        elif not answer.holds:
            reasons.append("%s names it, and it did not pass" % said)
        else:
            why = await _expected_otherwise(ctx, shape, feature, scenario, answer.result)
            if why is None:
                by = {"analysis": scenario.analysis, "name": scenario.name}
                return {"by": by, "verdict": ENSURED, "detail": "%s ensures it" % said}
            reasons.append("%s names it, and %s" % (said, why))
    if waiting:
        return {
            "by": None,
            "verdict": NOT_RUN,
            "detail": "; ".join(
                ["not run yet: %s" % ", ".join(_scenario_said(each) + _made_of(each) for each, _slow in waiting)]
                + unknown
                + reasons
            ),
            # Whether finding out takes a run its kind says is slow.
            "slow": any(slow for _scenario, slow in waiting),
        }
    if unknown:
        return {"by": None, "verdict": NOT_KNOWN, "detail": "not known: %s" % "; ".join(unknown + reasons)}
    if not naming:
        reasons.append("no scenario names it")
        reasons.extend(unread)
    return {"by": None, "verdict": NOT_ENSURED, "detail": "; ".join(reasons)}


def _scenario_said(scenario) -> str:
    """A scenario as a sentence about a feature calls it: the Static FEA scenario 'loaded'."""
    return "the " + scenario.said


def _made_of(scenario) -> str:
    """Whose answers a scenario's conditions are, where they are anybody's: it is not run before those are."""
    from . import cae_from

    names = cae_from.names_of(scenario)
    return ", which is made of %s" % " and ".join(names) if names else ""


async def _asked_otherwise(
    ctx: Context, shape: Shape, feature: FeatureRequirement, scenario, asking
) -> typing.Optional[str]:
    """Why 'scenario' cannot ensure 'feature' whatever it finds: it is another kind, or is asked under something else."""
    from partcad_utils import cae_kinds

    from . import cae_from, scenario_conditions
    from .qual import registry

    said = _scenario_said(scenario)
    if feature.kind is not None and scenario.analysis != feature.kind:
        return "%s names it, and what can show it is a scenario of '%s:' (%s)" % (
            said,
            feature.kind,
            cae_kinds.BY_NAME[feature.kind].label,
        )
    if not feature.conditions:
        return None
    given = registry.check_of(scenario.analysis).given(asking.test_ctx)
    stated = await scenario_conditions.conditions_of(ctx, shape, scenario, given)
    unmet = scenario_conditions.unmet(shape, feature.conditions, stated, lambda: expression_values(shape))
    if not unmet and scenario_conditions.open_of(shape, feature.conditions, stated):
        # What it is asked under is another scenario's answer, which is asked as this one would be.
        if not asking.runs(feature.name):
            return None
        try:
            stated = await scenario_conditions.conditions_of(ctx, shape, scenario, given, run=True)
        except cae_from.ProducerFailed:
            # So this one has no answer either: its own check says so, and what it costs.
            return None
        unmet = scenario_conditions.unmet(shape, feature.conditions, stated, lambda: expression_values(shape))
    return "%s names it, and %s" % (said, " and ".join(unmet)) if unmet else None


async def _expected_otherwise(
    ctx: Context, shape: Shape, feature: FeatureRequirement, scenario, found
) -> typing.Optional[str]:
    """How a scenario that passed falls short of what 'feature' expects of it; None where it does not.

    'found' is what its kind's check was answered with ('Answer.result').
    """
    from . import cae, simulation, subject_facts, validation

    if feature.expect is None:
        return None
    label = "the '%s' of the feature '%s'" % (EXPECT, feature.name)
    if scenario.analysis == cae.MULTIBODY:
        verdict = await simulation.judge_async(ctx, shape, scenario, found or {}, feature.expect, label)
    else:
        measurements = cae.normalize_measurements((found or {}).get(cae.MEASUREMENTS_KEY))
        facts, not_known = await subject_facts.read_async(
            ctx,
            shape,
            feature.expect,
            gravity=scenario.conditions().gravity,
            but=measurements,
            also=(found or {}).get(cae.NOT_KNOWN_KEY),
        )
        verdict = cae.validate(
            scenario.analysis,
            feature.expect,
            measurements,
            "%s:%s" % (shape.project_name, shape.name),
            str((found or {}).get("implementation") or "its implementation"),
            resolve=subject_facts.resolver(shape),
            facts=facts,
            not_known=not_known,
            label=label,
        )
    # None is what is said of no criteria, and there are some.
    assert verdict is not None
    if verdict["holds"]:
        return None
    failing = [
        each.get("problem") or validation.one_line(each["expression"])
        for each in verdict["criteria"]
        if not each["holds"]
    ]
    return "its expectation does not hold: %s" % "; ".join(failing or [verdict.get("problem") or "it says nothing"])


def _declared(shape: Shape):
    """The report on 'shape' with nothing verified, and its checks by section.

    Every check a verified report will hold is already in it - the
    declarations that cannot be read, a 'qual: sim:' entry or an analysis
    scenario naming a feature nobody declares, and a line per port, interface
    and physical property -
    so whether there is anything to check is known before anything is built.
    """
    object_name = "%s:%s" % (shape.project_name, shape.name)
    declaration = of_shape(shape)
    report = Report(object_name, getattr(shape, "kind", "part"), declaration)

    if declaration is not None:
        for problem in declaration.problems:
            report.checks.append(
                Check(
                    problem.section,
                    problem.name,
                    "unreadable",
                    passed=False,
                    detail=problem.detail,
                    address=problem.address,
                )
            )
    _feature_references(shape, declaration, report)
    if declaration is None:
        return report, None
    sections = _declared_checks(declaration)
    for section in CHECKED:
        report.checks.extend(check for _, check in sections[section])
    return report, sections


def anything_to_check(shape: Shape) -> bool:
    """Whether 'pc qual test' has anything to check 'shape' against: what its 'requirements' test applies to."""
    report = _declared(shape)[0]
    return bool(report.checks or report.warnings)


async def check_async(
    ctx: Context,
    shape: Shape,
    verify: bool = True,
    scenarios: bool = True,
    test_ctx: typing.Optional[dict] = None,
    run: typing.Union[bool, typing.Collection[str]] = True,
    only: typing.Optional[typing.Collection[str]] = None,
) -> Report:
    """The requirements of one object, and - when 'verify' - whether the model meets each.

    Without 'verify' nothing is asked of the model: the report lists what is
    required and leaves every verdict None. That costs a declaration read, which
    is what lets the IDE decide on every show whether there is a Requirements
    tab to offer at all.

    A section the model cannot be asked about - its ports would not resolve, it
    would not build - fails every requirement in it, saying why, rather than
    failing the report: the other sections still have something to say.

    A feature that states conditions is checked by the scenarios that name it, as
    each one's own check finds it, and what that check has not found is **run**.
    'test_ctx' is what the checks of the object are handed in this run, their
    '--impl-param' and the runs they share among it. 'run' False runs nothing -
    a feature it would take a run to judge is 'NOT_RUN' - and the names of
    features run those features' scenarios alone. 'scenarios' False leaves those
    features out of the report's checks: what an object that is tested for what
    another is made of is not asked again (see 'partcad.qual.sim').

    'only' is the features that state conditions to answer for, and nothing
    else: a report of a part of the requirements, which no verdict on all of
    them can be made of.
    """
    from .qual.qualification import Qualification

    report, sections = _declared(shape)
    if only is not None and sections is not None:
        sections = {
            section: [entry for entry in entries if section == FEATURES and entry[0].name in only]
            for section, entries in sections.items()
        }
        report.checks = [check for _, check in sections[FEATURES]]
        report.partial = True
    if not scenarios and sections is not None:
        left_out = {id(check) for _, check in sections[FEATURES]}
        report.checks = [check for check in report.checks if id(check) not in left_out]
        sections[FEATURES] = []
    object_name = report.object_name
    if report.declaration is None:
        report.verified = verify
        return report
    if not verify:
        return report
    assert sections is not None

    if test_ctx is None or not test_ctx.get(Qualification.RUNS):
        test_ctx = Qualification.of_one_object(test_ctx)
    asking = Asking(test_ctx, run)

    async def verify_features(ctx: Context, shape: Shape, entries):
        await _verify_features(ctx, shape, entries, report, asking)

    verifiers = {
        FEATURES: verify_features,
        PARAMETERS: _verify_parameters,
        PORTS: _verify_ports,
        INTERFACES: _verify_interfaces,
        PHYSICS: _verify_physics,
        MATCH: _verify_match,
        PRICE: _verify_price,
        HAS: _verify_has,
    }
    bound = _bind_sections(ctx, shape, sections)
    for section in CHECKED:
        entries = [(requirement, check) for requirement, check, _ in bound[section]]
        if not entries:
            continue
        try:
            await verifiers[section](ctx, shape, entries)
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("%s: the %s requirements could not be checked: %s" % (object_name, section, e))
            for _, check in entries:
                if check.passed is None:
                    check.passed = False
                    check.detail = "could not be checked: %s" % e
        for requirement, check, worked_out in bound[section]:
            if worked_out and check.detail is not None:
                # What the requirement came to, beside what it is written as:
                # the report's requirement is the text with its expressions.
                check.detail = "%s; with its parameters, it requires %s" % (check.detail, _described(requirement))
    report.verified = True
    return report


def expression_values(shape: Shape) -> dict:
    """{name: value} that a requirement's '%...%' expressions of 'shape' are worked out over.

    The values its parameters have as it is built: what each defaults to, or
    what an instance ('bracket;width=20') or an enrich's 'with' gave it --
    the values every other expression in its declaration is worked out over.
    """
    from partcad_utils.parameters import has_value, parameter_value

    return {
        name: parameter_value(declared) for name, declared in declared_parameters(shape).items() if has_value(declared)
    }


def _described(requirement) -> str:
    """What a requirement as 'check_async' holds it says it requires: an interface's instance is a tuple."""
    if isinstance(requirement, tuple):
        location = requirement[2]
        return location.describe() if location is not None else "present"
    if isinstance(requirement, InterfaceRequirement):
        return requirement.anywhere.describe() if requirement.anywhere is not None else "implemented"
    return requirement.describe()


def _bind_sections(ctx: Context, shape: Shape, sections: dict) -> dict:
    """{section: [(requirement, Check, worked out)]}: each requirement with its expressions worked out.

    Over the object's parameters (see 'expression_values'); what a parameter
    requirement says of the declaration, over what the object it is an instance
    of defaults to (see 'declared_object'). A requirement that cannot be worked
    out fails, saying why, and is not checked: there is nothing to check it
    against. One with no expressions is handed on as it is.
    """
    bound = {section: [] for section in sections}
    values = declared = None
    for section, entries in sections.items():
        for requirement, check in entries:
            location = requirement[2] if isinstance(requirement, tuple) else None
            has = location.expressions if location is not None else getattr(requirement, "expressions", False)
            if not has:
                bound[section].append((requirement, check, False))
                continue
            if values is None:
                values = expression_values(shape)
                declared = expression_values(declared_object(ctx, shape))
            try:
                if isinstance(requirement, tuple):
                    assert location is not None
                    worked_out = (requirement[0], requirement[1], location.bind(values))
                elif section == PARAMETERS:
                    worked_out = requirement.bind(values, declared)
                else:
                    worked_out = requirement.bind(values)
            except BindError as e:
                check.passed = False
                check.detail = str(e)
                continue
            if nothing_required(worked_out):
                # As if null had been written: nothing to hold the object to,
                # whether what it would have been held to is known or not.
                check.passed = True
                spec = getattr(requirement, "spec", None)
                written = spec if spec is not None else check.requirement
                check.detail = "no requirement: with its parameters, '%s' comes to nothing" % written
                continue
            bound[section].append((worked_out, check, True))
    return bound


# ---------------------------------------------------------------------------
# What each kind of object may require
# ---------------------------------------------------------------------------


class Requires(typing.NamedTuple):
    """What one kind of object may require: the one answer to "is this offered", for every reader.

    'sections' are the sections of 'CHECKED' its 'requirements:' may hold;
    'physics' the physical properties it may name, None for every one the
    schema has ('_physics_fields'); 'has' the yes-or-no requirements, as 'pc
    req add has' names them.
    """

    sections: tuple
    physics: typing.Optional[tuple]
    has: tuple


# The yes-or-no requirements about what an object is made of, and about the packages it is built from.
_HAS_MADE_OF = ("color", "material", "finish", "weight")
_HAS_BUILT_FROM = (DEPENDENCIES, PRIVATE_DEPENDENCIES)

# What each kind of object may require. The daemon answers 'requirements.check'
# from it ('kinds', 'physics_fields', 'has_names'), 'requirements_edit.add' --
# and so 'pc req add' and 'requirements.add' -- refuses by it, and the IDE's
# Requirements tab offers what it lists and nothing else.
#
# It says what is *offered*, and so what is written from now on. A section a
# kind cannot hold that a 'partcad.yaml' already has is still read, and still
# fails with its reason when it is checked ('_verify_match', 'price_async',
# '_verify_has'; 'parse_package' and 'parse_software' for the two kinds that
# are no shape): a requirement that vanished would be one nobody is held to.
#
# A scene has no volume and no mass to match, and is not made of anything; a
# sketch is not bought either, and its one physical property is its size, which
# PartCAD measures. Software is a file: a feature, in words, is all that is
# true of one.
REQUIRED_OF = {
    "part": Requires(CHECKED, None, _HAS_MADE_OF + _HAS_BUILT_FROM),
    "assembly": Requires(CHECKED, None, _HAS_MADE_OF + _HAS_BUILT_FROM),
    "scene": Requires((FEATURES, PARAMETERS, PORTS, INTERFACES, PHYSICS, PRICE, HAS), None, _HAS_BUILT_FROM),
    "sketch": Requires((FEATURES, PARAMETERS, PORTS, INTERFACES, PHYSICS, HAS), (DIMENSIONS,), _HAS_BUILT_FROM),
    "software": Requires((FEATURES,), (), ()),
    "package": Requires((FEATURES, HAS), (), _HAS_MADE_OF + _HAS_BUILT_FROM),
}

# The kinds of object that declare requirements at all.
REQUIRING_KINDS = tuple(REQUIRED_OF)


def required_of(kind) -> Requires:
    """What an object of 'kind' may require; a part's for a kind the table does not have."""
    return REQUIRED_OF.get(kind, REQUIRED_OF["part"])


def physics_fields_of(kind) -> dict:
    """'_physics_fields' as far as an object of 'kind' may require them."""
    allowed = required_of(kind).physics
    fields = _physics_fields()
    return fields if allowed is None else {name: fields[name] for name in allowed if name in fields}


def has_names_of(kind) -> list:
    """The yes-or-no requirements an object of 'kind' may state, as 'pc req add has' names them."""
    allowed = required_of(kind).has
    return [key[len("has_") :] for key in HAS_KEYS if key not in _HAS_NAMES and key[len("has_") :] in allowed]


def _of_a(kind) -> str:
    """'a sketch', 'software': the kind as a sentence starts with it."""
    return "software" if kind == "software" else _a(kind)


def not_required(kind, section: str, name=None) -> typing.Optional[str]:
    """Why an object of 'kind' may not require what 'section' holds, or None when it may.

    'name' narrows the two sections a kind may hold a part of: the physical
    property of 'PHYSICS' (its first segment, so 'inertia.ixx' is 'inertia')
    and the yes-or-no requirement of 'HAS' as 'has_names_of' spells it. The
    reasons are the ones the checks give for what is already written.
    """
    if kind not in REQUIRED_OF:
        return None
    requires = REQUIRED_OF[kind]
    subject = _of_a(kind)
    if kind == "software" and section != FEATURES:
        return "software is a file, and what is required of one is its features, in words"
    if section not in requires.sections:
        if kind == "package":
            if section in (PARAMETERS, PORTS, INTERFACES):
                return "a package has no %s of its own: require them of the objects that do" % section
            return "a package is not one object: require '%s' of the objects it declares" % section
        if section == MATCH:
            return "%s has no volume and no mass to match" % subject
        if section == PRICE:
            return "%s is not bought" % subject
        return "%s does not require '%s'" % (subject, section)
    if section == PHYSICS and name is not None and requires.physics is not None:
        field = str(name).partition(".")[0]
        if field not in requires.physics:
            return "%s has a size and no other physical property: require its '%s'" % (subject, DIMENSIONS)
    if section == HAS and name is not None and name not in requires.has:
        if name in _HAS_MADE_OF:
            return "%s is not made of anything, and has no mass" % subject
        return "%s is not built from anything" % subject
    return None


# ---------------------------------------------------------------------------
# What a package is required to be
# ---------------------------------------------------------------------------

# The sections a package's own 'requirements:' may have: the features it has to
# provide, in words, and the yes-or-no requirements, which of a package are
# said of every part it declares -- as of an assembly they are said of every
# part in it. Parameters, ports, interfaces, physical properties and a match are
# properties of one object's design, and a package has none: they are required
# of its objects, each in its own declaration.
PACKAGE_SECTIONS = REQUIRED_OF["package"].sections

# The sections software's 'requirements:' may have: the features it has to
# provide, in words. It is a file, so nothing else in the vocabulary is true of it.
SOFTWARE_SECTIONS = REQUIRED_OF["software"].sections


def parse_package(raw) -> typing.Optional[Declaration]:
    """The requirements a package's own 'requirements:' section declares, or None when it has none.

    Read by 'parse', so that a package's section is written the way an object's
    is; a section a package cannot have is kept as a requirement that cannot be
    read, so that it fails rather than vanishes.
    """
    declaration = parse(raw)
    if declaration is None:
        return None
    for section, entries in (
        (PARAMETERS, declaration.parameters),
        (PORTS, declaration.ports),
        (INTERFACES, declaration.interfaces),
    ):
        if entries:
            declaration.problems.append(
                Problem(
                    section, section, "a package has no %s of its own: require them of the objects that do" % section
                )
            )
    for feature in declaration.ensured:
        declaration.problems.append(
            Problem(
                FEATURES,
                feature.name,
                "a package is not analysed: require '%s' and '%s' of the objects it declares" % (CONDITIONS, EXPECT),
                address("feature", feature.name),
            )
        )
    declaration.ensured = []
    for section, entries in ((PHYSICS, declaration.physics), (MATCH, declaration.match), (PRICE, declaration.price)):
        if entries:
            declaration.problems.append(
                Problem(
                    section, section, "a package is not one object: require '%s' of the objects it declares" % section
                )
            )
    declaration.parameters, declaration.ports, declaration.interfaces = [], [], []
    declaration.physics, declaration.match, declaration.price = [], [], []
    return declaration


def parse_software(raw) -> typing.Optional[Declaration]:
    """The requirements a software object's 'requirements:' section declares, or None when it has none.

    Read by 'parse', as a package's is ('parse_package'), and for the same
    reason what software cannot have is kept as a requirement that cannot be
    read: so that it fails rather than vanishes.
    """
    declaration = parse(raw)
    if declaration is None:
        return None
    for feature in declaration.ensured:
        declaration.problems.append(
            Problem(
                FEATURES,
                feature.name,
                "software is not analysed: a feature of it is a sentence, with no '%s' and no '%s'"
                % (CONDITIONS, EXPECT),
                address("feature", feature.name),
            )
        )
    declaration.ensured = []
    for section, entries in (
        (PARAMETERS, declaration.parameters),
        (PORTS, declaration.ports),
        (INTERFACES, declaration.interfaces),
        (PHYSICS, declaration.physics),
        (MATCH, declaration.match),
        (PRICE, declaration.price),
        (HAS, declaration.has),
    ):
        if entries:
            declaration.problems.append(Problem(section, section, not_required("software", section) or ""))
    declaration.parameters, declaration.ports, declaration.interfaces = [], [], []
    declaration.physics, declaration.match, declaration.price, declaration.has = [], [], [], []
    return declaration


def check_software(project_name: str, software, verify: bool = True) -> Report:
    """The requirements of a software object (see 'check_async').

    Its features are sentences, which nothing here judges, so there is nothing
    to build and nothing to run: 'verify' only says that what could be checked
    was -- a section software cannot hold fails whether or not it is asked.
    """
    config = getattr(software, "config", None)
    raw = config.get(SECTION) if isinstance(config, dict) else None
    declaration = parse_software(raw)
    report = Report("%s:%s" % (project_name, software.name), "software", declaration)
    if declaration is not None:
        for problem in declaration.problems:
            report.checks.append(
                Check(
                    problem.section,
                    problem.name,
                    "unreadable",
                    passed=False,
                    detail=problem.detail,
                    address=problem.address,
                )
            )
    report.verified = verify
    return report


async def _verify_package_has(ctx: Context, project: Project, entries) -> None:
    """Hold every part 'project' declares to each yes-or-no requirement of the package."""
    parts, unknown = [], []
    for name in project.object_names("part"):
        try:
            part = await project.get_part_async(name, quiet=True)
        except Exception as e:  # pylint: disable=broad-except
            part, why = None, ": %s" % e
        else:
            why = ""
        if part is None:
            unknown.append("%s:%s could not be made%s" % (project.name, name, why))
        else:
            parts.append(part)
    built_from = [entry for entry in entries if HAS_KEYS[entry[0].name] in (DEPENDENCIES, PRIVATE_DEPENDENCIES)]
    entries = [entry for entry in entries if entry not in built_from]
    if built_from:
        if unknown:
            for _, check in built_from:
                check.passed = False
                check.detail = "not known: %s" % _first_few(unknown)
        else:
            await _verify_package_dependencies(ctx, project, parts, built_from)
    for requirement, check in entries:
        if unknown:
            check.passed = False
            check.detail = "not known: %s" % _first_few(unknown)
            continue
        if not parts:
            # Of no part, either way: there is nothing to have it or lack it.
            check.passed = True
            check.detail = "the package declares no parts"
            continue
        # Each part held to it on its own: 'has_material: false' is that no
        # part has one, which "not every part has one" is not.
        verdicts, not_built = [], []
        if HAS_KEYS[requirement.name] is None:
            what = "every part's mass is known"
            for part in parts:
                value, source = (await resolve_physics_async(ctx, part, ["mass"]))["mass"]
                named = "%s:%s" % (part.project_name, part.name)
                if value is None:
                    verdicts.append((False, "%s: not known: %s" % (named, source)))
                else:
                    verdicts.append((True, "%s: %s (%s)" % (named, _quantity("mass", value), source)))
        else:
            component, where = HAS_KEYS[requirement.name]
            what = "every %s of every part is in a %s that is a claim" % (where, _WORDS[component])
            for part in parts:
                lacking, unbuilt = await _parts_lacking(ctx, [part], component, where)
                if unbuilt:
                    not_built.extend(unbuilt)
                elif lacking:
                    verdicts.append((False, lacking[0]))
                else:
                    verdicts.append((True, "%s:%s" % (part.project_name, part.name)))
        if not_built:
            check.passed = False
            check.detail = "not known: %s" % _first_few(not_built)
            continue
        failing = [why for has, why in verdicts if has != requirement.required]
        check.passed = not failing
        if requirement.required:
            check.detail = what if not failing else _first_few(failing)
        else:
            check.detail = (
                "no part has one"
                if not failing
                else "it is required that no part has one, and these do: %s" % _first_few(failing)
            )


def _is_own(ctx: Context, project: Project, package: str) -> bool:
    """Whether 'package' is 'project' or one of its own: its files in the package's checkout, not fetched.

    By where its files are rather than by its name: every package is named
    under the root's, '//', and a dependency of a package is named under it --
    neither makes it the package's own. A sub-folder, or a dependency declared
    with a local path inside the package, is -- in a downloaded copy or a
    revision as much as in a working tree, since a package's sub-folders are
    downloaded (or written out) with it. What PartCAD downloads for a package
    that it did not download is never its own, wherever the cache happens to be:
    a workspace in the home directory has '~/.partcad/git' inside it.
    """
    if package == project.name:
        return True
    other = ctx.projects.get(ctx.project_aliases.get(package, package))
    if other is None or getattr(other, "revision_sha", None):
        return False
    if ctx.is_downloaded(other) and not ctx.is_downloaded(project):
        return False
    import os

    root = os.path.realpath(project.config_dir)
    return os.path.realpath(other.config_dir).startswith(root.rstrip(os.sep) + os.sep)


async def _verify_package_dependencies(ctx: Context, project: Project, parts, entries) -> None:
    """Hold a package to 'has_dependencies' and 'has_private_dependencies': what any part it declares draws on.

    Of a package, what its parts draw on, together - not what its 'dependencies:'
    import, which may be more than anything uses. A package of its own (see
    '_is_own') is no dependency of it.
    """
    from . import object_dependencies

    packages, unknown = {}, []
    for part in parts:
        try:
            found = await object_dependencies.collect_async(ctx, part)
        except Exception as e:  # pylint: disable=broad-except
            unknown.append("%s:%s: %s" % (part.project_name, part.name, e))
            continue
        unknown.extend(found.unknown)
        for package, uses in found.packages.items():
            if _is_own(ctx, project, package):
                continue
            packages.setdefault(package, []).extend(use for use in uses if use not in packages.get(package, []))
    for requirement, check in entries:
        private = HAS_KEYS[requirement.name] == PRIVATE_DEPENDENCIES
        drawn = (
            {package: uses for package, uses in packages.items() if not object_dependencies.is_public(package)}
            if private
            else packages
        )
        has = bool(drawn)
        if not has and unknown:
            check.passed = False
            check.detail = "not known: %s" % _first_few(unknown)
            continue
        what = "a package outside %s" % object_dependencies.PUBLIC if private else "another package"
        if has:
            detail = "its parts draw on %s" % object_dependencies.describe(drawn)
            if not requirement.required:
                detail = "it is required not to draw on %s, and its parts do: %s" % (
                    what,
                    object_dependencies.describe(drawn),
                )
        elif not parts:
            detail = "the package declares no parts"
        else:
            detail = "its parts draw on no %s" % what[2:]
        check.passed = has == requirement.required
        check.detail = detail


async def check_package_async(ctx: Context, project: Project, verify: bool = True) -> Report:
    """The requirements of a package and, with 'verify', whether it meets each (see 'check_async')."""
    raw = project.config_obj.get(SECTION) if isinstance(project.config_obj, dict) else None
    declaration = parse_package(raw)
    report = Report(project.name, "package", declaration)
    if declaration is None:
        report.verified = verify
        return report
    for problem in declaration.problems:
        report.checks.append(Check(problem.section, problem.name, "unreadable", passed=False, detail=problem.detail))
    sections = _declared_checks(declaration)
    report.checks.extend(check for _, check in sections[HAS])
    if not verify:
        return report
    if sections[HAS]:
        try:
            await _verify_package_has(ctx, project, sections[HAS])
        except Exception as e:  # pylint: disable=broad-except
            for _, check in sections[HAS]:
                if check.passed is None:
                    check.passed = False
                    check.detail = "could not be checked: %s" % e
    report.verified = True
    return report
