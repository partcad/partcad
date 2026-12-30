#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a scenario is asked under, said flat, and whether it is what a requirement asks for.

A feature of an object's ``requirements:`` may state the conditions it has to
hold under ('docs/design/analysis-framework.md', section 6)::

    features:
      holds-the-shelf:
        desc: Carries a full shelf
        conditions:
          kind: fea
          fix: wall
          load: {shelf: ">=200 N"}
        expect: peak_displacement <= 1

They are written in the vocabulary of the kind's own scenarios: the same keys,
under the same names, with a required value -- a constant, a comparison, a
``%...%`` over the object's parameters -- where a scenario has the value itself.
'KEYS' is that vocabulary, by kind, and how each key is compared:

    set         ``fix: wall`` - the scenario holds that interface, or that instance
    values      ``load: {shelf: ">=200 N"}`` - what lands on each interface, in the
                units the scenario may be written in: a bare number means what it
                means there
    vector      ``gravity: [0, 0, "<=-9"]``, or one value, which its size is held to.
                A scenario may state one number for it as well, which is a size
                and no direction
    word        ``domain: around``
    reference   ``scene: :floor`` - an object, by name, resolved from the package.
                A ``medium:`` may be a mapping, as a scene's is: of that name,
                and of the vector its ``velocity:`` is
    number      ``duration: ">=5"``
    stream      ``stream: {speed: ">=20 m/s", yaw: [0, 90]}`` - each of what a stream
                states, as a number is

What a scenario is asked under may be a sweep, several values of one condition
('Sweep'). A required value is then held to every point of it, constants joined
with commas being alternatives there as everywhere: ``"5,10"`` is met by a point
that is either. A **list** of required values is the points themselves:
``[5, 10]`` is met when each of the two is among the scenario's, whatever else it
is asked at, and so never by one value alone. A list where three values are a
vector is that vector.

'conditions_of' says what one scenario is asked under in the same words, resolved:
what a comparison is made with, what 'pc cae info' prints and what the IDE shows,
so that the three cannot disagree about what a scenario was run under.
"""

from __future__ import annotations

import re
import typing

from partcad_utils import cae_kinds
from partcad_utils import expr as pc_expr
from partcad_utils.utils import resolve_resource_path

from . import cae as pc_cae
from . import cae_around, cae_flow, cae_from, scene_world

if typing.TYPE_CHECKING:
    from .context import Context
    from .shape import Shape

# The key of 'conditions:' that names the kind of scenario; every other key is one of the kind's.
KIND = "kind"

SET = "set"
VALUES = "values"
VECTOR = "vector"
WORD = "word"
REFERENCE = "reference"
NUMBER = "number"
STREAM = "stream"


class Key(typing.NamedTuple):
    """One condition of a kind: how it is compared, what reads a value written with a unit, and the unit it is kept in."""

    how: str
    parse: typing.Optional[typing.Callable] = None
    unit: str = ""


# The unit each value of a scenario is stored in ('partcad.cae').
_UNITS = {
    cae_flow.DISK: "N",
    cae_flow.FLOW: "m^3/s",
    cae_flow.SPEED: "m/s",
    "load": "N",
    "temperature": "C",
    "heat": "W",
    "convection": "W/(m^2*K)",
}


def _of_an_analysis(kind: str) -> dict:
    keys = {
        role.key: Key(SET) if role.is_set else Key(VALUES, role.parse, _UNITS.get(role.key, ""))
        for role in pc_cae.ROLES[kind]
    }
    if kind == pc_cae.FEA:
        keys["gravity"] = Key(VECTOR, None, "m/s^2")
    if kind == pc_cae.CFD:
        keys[pc_cae.DOMAIN] = Key(WORD)
        keys[pc_cae.SCENE] = Key(REFERENCE)
        keys[pc_cae.MEDIUM] = Key(REFERENCE)
        keys[cae_flow.STREAM] = Key(STREAM)
        keys[cae_flow.GROUND] = Key(WORD)
    return keys


# The conditions of each kind that has any. How a print comes out is asked under
# its printer's settings, which are the part's and no scenario's.
KEYS: typing.Dict[str, typing.Dict[str, Key]] = {
    kind: _of_an_analysis(kind) for kind in cae_kinds.NAMES if kind not in (pc_cae.WARPAGE, pc_cae.MULTIBODY)
}
KEYS[pc_cae.MULTIBODY] = {
    "scene": Key(REFERENCE),
    "gravity": Key(VECTOR, None, "m/s^2"),
    "medium": Key(REFERENCE),
    "duration": Key(NUMBER, None, "s"),
}


# How fast the medium goes, which is stated beside what it is: a condition of its own.
VELOCITY = "medium: velocity"
_VELOCITY = Key(VECTOR, None, "m/s")
# And how much slower that is near the ground, by whichever law its scene states ('scene_world.profile_of').
_PROFILE = {
    name: ("medium: profile: %s" % name, Key(NUMBER, None, unit))
    for name, unit in (
        (scene_world.HEIGHT, "mm"),
        (scene_world.ROUGHNESS, "mm"),
        (scene_world.EXPONENT, ""),
        (scene_world.MINIMUM, "mm"),
    )
}

# What a stream states that can be required of it, each a condition of its own.
_STREAM = {
    cae_flow.SPEED: Key(NUMBER, cae_flow.parse_speed, "m/s"),
    cae_flow.YAW: Key(NUMBER, None, "degrees"),
    cae_flow.PITCH: Key(NUMBER, None, "degrees"),
}


def fields() -> dict:
    """The conditions of each kind, as plain data for a form: {kind: {condition: {how, unit}}}.

    A stream is not a condition but a mapping of them, and says which in 'members'.
    """
    return {
        kind: {
            name: {
                "how": key.how,
                "unit": key.unit,
                **({"members": {part: how.unit for part, how in _STREAM.items()}} if key.how == STREAM else {}),
            }
            for name, key in keys.items()
        }
        for kind, keys in KEYS.items()
    }


class Sweep(tuple):
    """What a scenario states where it is asked at several values of one condition: a point each."""


# What a simulation's scene that states no 'medium:' is filled with.
VACUUM = "a vacuum"


class Stated(typing.NamedTuple):
    """One thing a scenario is asked under: where it is stated, what it comes to, and in which unit."""

    path: typing.Tuple[str, ...]
    value: typing.Any
    unit: str = ""

    @property
    def name(self) -> str:
        return ": ".join(self.path)

    def to_dict(self) -> dict:
        return {"name": self.name, "value": self.value, "unit": self.unit, "text": text(self.value, self.unit)}


def text(value, unit: str = "") -> str:
    """A condition's value as it is read: '20 m/s', '[0, 0, -9.81] m/s^2', 'every instance'."""
    from .requirements import _fmt

    if cae_from.is_from(value):
        return str(value)
    if value == [pc_cae.EVERY_INSTANCE]:
        return "every instance"
    said = _fmt(list(value) if isinstance(value, Sweep) else value)
    return "%s %s" % (said, unit) if unit else said


def _at(key: str, interface: str, instance: str) -> tuple:
    return (key, interface) if instance == pc_cae.EVERY_INSTANCE else (key, interface, instance)


def full_name(shape: Shape, reference: str) -> str:
    """An object or a material named from the package of 'shape', in full."""
    package, name = resolve_resource_path(shape.project_name, reference)
    return "%s:%s" % (package, name)


async def conditions_of(
    ctx: Context, shape: Shape, scenario, impl_params: typing.Optional[dict] = None, run: bool = False
) -> typing.List[Stated]:
    """What 'scenario' of 'shape' is asked under, in the order 'KEYS' has.

    What it states, and for what it leaves out what that comes to, where PartCAD
    can know it; what is in neither list is not stated by anybody. 'impl_params'
    is what a run hands its engine over the scenario's own ('--impl-param').

    A value that another scenario works out ('cae_from') is what it came to, where
    that was asked before; one that was not is itself, a 'cae_from.From', which says
    whose it is. With 'run' it is asked.

    Raises:
        Whatever makes it impossible to say: 'cae.CaeConfigError' for a scenario
        that cannot be read, and for a simulation what its scene is refused with.
    """
    if scenario.analysis == pc_cae.MULTIBODY:
        return await _of_a_simulation(ctx, shape, scenario, impl_params or {})
    if cae_from.found(scenario):
        try:
            scenario = await cae_from.resolved_async(ctx, shape, scenario, stored=not run)
        except pc_cae.NotRun:
            pass
    config = scenario.conditions()
    around = None
    if config.domain == pc_cae.DOMAIN_AROUND:
        around = await cae_around.Around(shape, config).world_async(ctx)
    found = []
    for key, how in KEYS.get(scenario.analysis, {}).items():
        if how.how == SET:
            for interface, instances in config.conditions[key].items():
                found.append(Stated((key, interface), list(instances)))
        elif how.how == VALUES:
            for interface, values in config.conditions[key].items():
                for instance, value in values.items():
                    found.append(Stated(_at(key, interface, instance), value, how.unit))
        elif key == pc_cae.DOMAIN:
            found.append(Stated((key,), config.domain))
        elif key == pc_cae.MEDIUM:
            # How fast it goes is the stream's to say.
            found.extend(
                [each for each in _medium(around.world) if each.path != (VELOCITY,)] if around is not None else []
            )
        elif key == cae_flow.STREAM:
            for name, said in _STREAM.items():
                if around is None:
                    break
                value = around.stream[name]
                stated = Sweep(value) if isinstance(value, list) else value
                found.append(Stated(("%s: %s" % (key, name),), stated, said.unit))
        elif key == cae_flow.GROUND:
            if around is not None:
                found.append(Stated((key,), around.ground or cae_flow.NONE))
        elif key == pc_cae.SCENE and config.settings.get(key) is not None:
            found.append(Stated((key,), full_name(shape, config.settings[key])))
        elif config.settings.get(key) is not None:
            found.append(Stated((key,), config.settings[key], how.unit))
    return found


def _medium(world: typing.Optional[dict]) -> typing.List[Stated]:
    """What a world is filled with, and how fast that goes: a vacuum has no speed, and a medium that states none is at rest."""
    if world is None:
        return []
    medium = world.get("medium")
    if not medium:
        return [Stated(("medium",), VACUUM)]
    return [
        Stated(("medium",), medium["material"]),
        Stated((VELOCITY,), medium.get("velocity") or [0.0, 0.0, 0.0], _VELOCITY.unit),
        *(
            Stated((_PROFILE[name][0],), value, _PROFILE[name][1].unit)
            for name, value in (medium.get(scene_world.PROFILE) or {}).items()
        ),
    ]


async def _of_a_simulation(ctx: Context, shape: Shape, scenario, impl_params: dict) -> typing.List[Stated]:
    """The conditions of a simulation: the run's, the declaration's, the scene's, and then what its engine declares.

    An engine that declares no default for one says nothing of it to PartCAD,
    and neither is it said here: a gravity its scene does not state is Earth's
    in every engine there is, and which number that is is each engine's own
    ('scene_world'). A scene with no medium is a vacuum in all of them.
    """
    from . import simulation

    scenario.conditions()
    world = await simulation.world_of_async(ctx, shape, scenario) or {}
    params = {**(scenario.params or {}), **simulation.params_given(ctx, shape, scenario, impl_params)}

    def comes_to(name: str):
        """A parameter of the run: as stated, by the scene, or as the engine takes it where nobody does."""
        for value in (params.get(name), world.get(name)):
            if value is not None:
                return value
        return simulation.default_of(ctx, shape, scenario, name)

    found = [Stated(("scene",), full_name(shape, scenario.scene))]
    gravity = comes_to("gravity")
    if gravity is not None:
        found.append(Stated(("gravity",), gravity, "m/s^2"))
    found.extend(_medium(world))
    duration = comes_to("duration")
    if duration is not None:
        found.append(Stated(("duration",), duration, "s"))
    return found


# ---------------------------------------------------------------------------
# What a requirement asks
# ---------------------------------------------------------------------------


_OPERATOR = re.compile(r"^\s*(>=|<=|!=|==|>|<|!|=)?\s*(.*?)\s*$")


class Quantity:
    """One required value of a condition, which may be written with a unit: '>=200 N', '>=%load% kg'.

    A 'requirements.ValueSpec' in the unit the condition is stored in. Read as
    far as it can be without the object's parameters, and worked out by 'bind'.
    """

    def __init__(self, raw, parse: typing.Optional[typing.Callable] = None):
        from .requirements import has_expressions

        self.raw = raw
        self.parse = parse
        self.error: typing.Optional[str] = None
        if has_expressions(raw):
            # Any number would do: whether what is round the expressions reads.
            try:
                self._read(pc_expr.PATTERN.sub("1", raw))
            except ValueError as e:
                self.error = "'%s': %s" % (raw, e)
        else:
            try:
                self._read(raw)
            except ValueError as e:
                self.error = str(e)

    def _read(self, raw):
        """'raw' as a 'ValueSpec' of what the condition is stored as; raises ValueError saying why not."""
        from .requirements import ValueSpec

        if self.parse is not None and isinstance(raw, (int, float)) and not isinstance(raw, bool):
            raw = self.parse(raw, "a required value")
        elif self.parse is not None and isinstance(raw, str) and raw.strip():
            terms = []
            for term in raw.split(","):
                # Matches anything: no operator is one too.
                operator, operand = typing.cast(re.Match, _OPERATOR.match(term)).groups()
                if operand:
                    # Far finer than what a value is compared to, and '120' rather than '120.0'.
                    operand = "%.12g" % self.parse(operand, "'%s'" % term.strip())
                terms.append("%s%s" % (operator or "", operand))
            raw = ",".join(terms)
        spec = ValueSpec(raw, literal=True)
        if spec.error is not None:
            raise ValueError(spec.error)
        return spec

    def bind(self, values: typing.Callable):
        """The 'ValueSpec' it comes to, or None for one that comes to nothing; raises 'BindError'."""
        from .requirements import BindError, _cause, _worked_out, has_expressions

        raw = self.raw
        if has_expressions(raw):
            try:
                raw = _worked_out(raw, values())
            except pc_expr.ExpressionError as e:
                raise BindError("'%s' cannot be worked out with its parameters: %s" % (self.raw, _cause(e))) from e
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                return None
        try:
            return self._read(raw)
        except ValueError as e:
            raise BindError(str(e)) from e

    def __str__(self) -> str:
        from .requirements import _fmt

        return self.raw if isinstance(self.raw, str) else _fmt(self.raw)


class Required(typing.NamedTuple):
    """One condition a feature has to hold under: where a scenario states it, and what it has to say there.

    'value' is a 'Quantity', three of them or None each for a vector, 'Points',
    or the instances of a set.
    """

    path: typing.Tuple[str, ...]
    key: Key
    value: typing.Any

    @property
    def name(self) -> str:
        return ": ".join(self.path)

    @property
    def text(self) -> str:
        if self.key.how == SET:
            return text(self.value)
        if isinstance(self.value, list):
            return "[%s]" % ", ".join("null" if each is None else str(each) for each in self.value)
        return str(self.value)

    def to_dict(self) -> dict:
        return {"name": self.name, "required": self.text}


def _known(kind: typing.Optional[str]) -> typing.Dict[str, Key]:
    """The conditions of a kind; of every kind, for a requirement that names none."""
    if kind is not None:
        return KEYS[kind]
    known: dict = {}
    for keys in KEYS.values():
        for key, how in keys.items():
            known.setdefault(key, how)
    return known


def _vector(raw, what: str, parse) -> list:
    if len(raw) != 3:
        raise ValueError("%s is a list of %d: a vector is three values, any of them null" % (what, len(raw)))
    return [None if each is None else _quantity(each, what, parse) for each in raw]


class Points(list):
    """Several required values, each of which has to be among the points a scenario is asked at."""


def _points(raw, what: str, parse) -> Points:
    if not raw:
        raise ValueError("%s is an empty list, which requires nothing" % what)
    return Points(_quantity(each, what, parse) for each in raw)


def _quantity(raw, what: str, parse=None) -> Quantity:
    if isinstance(raw, (dict, list)) or raw is None:
        raise ValueError("%s is not a value, nor a comparison with one: %r" % (what, raw))
    quantity = Quantity(raw, parse)
    if quantity.error is not None:
        raise ValueError("%s: %s" % (what, quantity.error))
    return quantity


def parse(raw) -> typing.Tuple[typing.Optional[str], typing.List[Required]]:
    """A feature's 'conditions:', as (the kind it names or None, what it requires).

    Raises:
        ValueError: the sentence saying what is wrong with it.
    """
    if not isinstance(raw, dict):
        raise ValueError("'conditions' is not a mapping of a scenario's conditions to what each has to be: %r" % (raw,))
    kind = raw.get(KIND)
    if kind is not None and kind not in KEYS:
        raise ValueError("'conditions: kind' is one of %s, not %r" % (", ".join(KEYS), kind))
    known = _known(kind)
    required = []
    for name, value in raw.items():
        if name == KIND or value is None:
            continue
        key = known.get(name)
        if key is None:
            raise ValueError(
                "'conditions: %s' is no condition of %s: %s"
                % (name, "a '%s' scenario" % kind if kind else "any kind of scenario", ", ".join(known))
            )
        required.extend(_required(str(name), key, value, "'conditions: %s'" % name))
    return kind, required


def _required(name: str, key: Key, value, what: str) -> typing.List[Required]:
    if name == pc_cae.MEDIUM and isinstance(value, dict):
        # As a scene states it: what it is, how fast it goes, and how that is slower near the ground.
        unknown = [str(each) for each in value if each not in ("material", "velocity", scene_world.PROFILE)]
        if unknown:
            raise ValueError(
                "%s does not take '%s': it is a 'material', its 'velocity' and its 'profile'"
                % (what, "', '".join(unknown))
            )
        found = []
        if value.get("material") is not None:
            found.extend(_required(name, key, value["material"], what))
        if value.get("velocity") is not None:
            found.extend(_required(VELOCITY, _VELOCITY, value["velocity"], "'conditions: %s'" % VELOCITY))
        profile = value.get(scene_world.PROFILE)
        if profile is not None:
            if not isinstance(profile, dict) or any(each not in _PROFILE for each in profile):
                raise ValueError(
                    "%s: profile is a mapping of %s to what each has to be: %r" % (what, ", ".join(_PROFILE), profile)
                )
            for each, wanted in profile.items():
                said, how = _PROFILE[each]
                found.extend(_required(said, how, wanted, "'conditions: %s'" % said))
        return found
    if key.how == STREAM:
        if not isinstance(value, dict) or any(each not in _STREAM for each in value):
            raise ValueError("%s is a mapping of %s to what each has to be: %r" % (what, ", ".join(_STREAM), value))
        return [
            each
            for part, wanted in value.items()
            if wanted is not None
            for each in _required("%s: %s" % (name, part), _STREAM[part], wanted, "'conditions: %s: %s'" % (name, part))
        ]
    if key.how == SET:
        if isinstance(value, str):
            value = {value: None}
        elif isinstance(value, list) and all(isinstance(each, str) for each in value):
            value = {each: None for each in value}
        elif not isinstance(value, dict):
            raise ValueError("%s is neither a list of interfaces nor a map of them: %r" % (what, value))
        found = []
        for interface, instances in value.items():
            if isinstance(instances, str):
                instances = [instances]
            elif instances is None:
                instances = [pc_cae.EVERY_INSTANCE]
            elif not (isinstance(instances, list) and instances and all(isinstance(each, str) for each in instances)):
                raise ValueError("%s: '%s' names no instances: %r" % (what, interface, instances))
            found.append(Required((name, str(interface)), key, list(instances)))
        return found
    if key.how == VALUES:
        if not isinstance(value, dict):
            raise ValueError("%s is not a map of interfaces to what lands on each: %r" % (what, value))
        found = []
        for interface, amounts in value.items():
            if amounts is None:
                continue
            for instance, amount in (
                amounts.items() if isinstance(amounts, dict) else [(pc_cae.EVERY_INSTANCE, amounts)]
            ):
                where = _at(name, str(interface), str(instance))
                said = "'conditions: %s'" % ": ".join(where)
                if isinstance(amount, list) and name != "load":
                    found.append(Required(where, key, _points(amount, said, key.parse)))
                elif isinstance(amount, list):
                    found.append(Required(where, key, _vector(amount, said, pc_cae.parse_force)))
                else:
                    found.append(Required(where, key, _quantity(amount, said, key.parse)))
        return found
    if key.how == VECTOR and isinstance(value, list):
        return [Required((name,), key, _vector(value, what, key.parse))]
    if key.how == NUMBER and isinstance(value, list):
        return [Required((name,), key, _points(value, what, key.parse))]
    return [Required((name,), key, _quantity(value, what, key.parse))]


def _size(value, how: str) -> typing.Any:
    """What one comparison is held to: a vector's size, and anything else itself.

    One number stated for a vector is its size and which way along an axis the
    engine takes it, so its sign is no part of the size.
    """
    if isinstance(value, (list, tuple)):
        return sum(float(each) ** 2 for each in value) ** 0.5
    if how == VECTOR and isinstance(value, (int, float)) and not isinstance(value, bool):
        return abs(value)
    return value


def _where_said(required: Required, stated: typing.List[Stated], shape: Shape) -> typing.List[Stated]:
    """What of 'stated' a required condition is about: the instance named, or else everything of the interface."""

    def same(ours, theirs) -> bool:
        return ours == theirs or full_name(shape, ours) == full_name(shape, theirs)

    of_key = [each for each in stated if each.path[0] == required.path[0]]
    if len(required.path) == 1:
        return of_key
    of_interface = [each for each in of_key if same(required.path[1], each.path[1])]
    if len(required.path) == 2:
        return of_interface
    named = [each for each in of_interface if len(each.path) == 3 and each.path[2] == required.path[2]]
    # What is said of every instance is said of this one.
    return named or [each for each in of_interface if len(each.path) == 2]


def unmet(shape: Shape, required: typing.List[Required], stated: typing.List[Stated], values: typing.Callable) -> list:
    """What of 'required' a scenario asked under 'stated' is not asked under, as sentences without a subject.

    'values' gives the parameters its expressions are worked out over. Raises
    'requirements.BindError' for one that cannot be. One that another scenario has yet
    to work out is not among them: see 'open_of'.
    """
    problems = []
    for each in required:
        found = _where_said(each, stated, shape)
        if not found:
            problems.append("it states no '%s', where %s is required" % (each.name, each.text))
            continue
        if each.key.how == SET:
            held = [instance for one in found for instance in one.value]
            if pc_cae.EVERY_INSTANCE not in held and any(instance not in held for instance in each.value):
                problems.append("its '%s' is %s, where %s is required" % (each.name, ", ".join(held), text(each.value)))
            continue
        for one in found:
            problem = None if cae_from.is_from(one.value) else _differs(shape, each, one, values)
            if problem is not None:
                problems.append(problem)
    return problems


def open_of(shape: Shape, required: typing.List[Required], stated: typing.List[Stated]) -> list:
    """What of 'required' turns on another scenario's answer that is not known yet, each as whose it is."""
    found = [one for each in required for one in _where_said(each, stated, shape) if cae_from.is_from(one.value)]
    return ["its '%s' is %s" % (one.name, one.value) for one in found]


def _differs(shape: Shape, required: Required, stated: Stated, values: typing.Callable) -> typing.Optional[str]:
    said = "its '%s' is %s, where " % (stated.name, text(stated.value, stated.unit))
    unit = " " + required.key.unit if required.key.unit else ""
    # The points it is asked at: one, but for a sweep.
    points = list(stated.value) if isinstance(stated.value, Sweep) else [stated.value]
    if required.key.how in (VECTOR, VALUES):
        short = [each for each in points if isinstance(each, (list, tuple)) and len(each) != 3]
        if short:
            return "its '%s' is %s, which is not a vector of three" % (stated.name, text(stated.value, stated.unit))
    if isinstance(required.value, Points):
        specs = [spec for spec in (each.bind(values) for each in required.value) if spec is not None]
        missed = [str(spec) for spec in specs if not any(spec.matches(point) for point in points)]
        return "%seach of %s%s is required" % (said, ", ".join(str(spec) for spec in specs), unit) if missed else None
    if isinstance(required.value, list):
        specs = [None if each is None else each.bind(values) for each in required.value]
        if all(spec is None for spec in specs):
            return None
        wanted = "[%s]%s" % (", ".join("null" if spec is None else str(spec) for spec in specs), unit)
        if not all(isinstance(point, (list, tuple)) for point in points):
            return "%s%s is required, and it states no direction" % (said, wanted)
        met = all(spec is None or spec.matches(value) for point in points for spec, value in zip(specs, point))
        return None if met else "%s%s is required" % (said, wanted)
    spec = required.value.bind(values)
    if spec is None:
        return None

    def same_object(ours, theirs) -> bool:
        return VACUUM not in (ours, theirs) and full_name(shape, str(ours)) == full_name(shape, str(theirs))

    equal = same_object if required.key.how == REFERENCE else None
    if all(spec.matches(_size(point, required.key.how), equal=equal) for point in points):
        return None
    return "%s%s%s is required" % (said, spec, unit)
