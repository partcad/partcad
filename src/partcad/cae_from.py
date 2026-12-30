#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""One scenario's answer as another's condition: `load: {post-head: {from: cfd/storm, of: ":carport", ...}}`.

A value of a condition may be read out of what another scenario measured instead of
being stated::

    fea:
      in-the-storm:
        fix: [post-foot]
        load:
          post-head:
            from: cfd/storm          # <analysis>/<scenario>
            of: ":carport"           # the object it is of; this one if left out
            at: yaw=90               # which point of a sweep; not said, a sweep is refused
            take: '[f / 4 for f in bodies["roof"]["force"]]'   # over what it measured
            in: post-high-left       # the member of 'of' whose own frame a vector is wanted in

The other scenario is asked first, by this module, and what it comes to is put in the
place of the mapping before anything else reads it: a number in the condition's own
unit, or for a `load:` three, in newtons. So the implementation is handed numbers, as
ever, and what was solved with them is keyed on them: it is solved again exactly when
the other answer has changed, and not when it was only asked again.

`take` is a criterion's expression (`partcad.validation`), over the names a
`validation:` of that other scenario reads. A force with a direction is brought into the
frame of what it is a load on: a flow around an object answers in its scene's frame, and
the object, or the member `in:` names, is turned in that. A scenario that turns on
itself, by however many others, is refused.

Whatever can be told without solving anything is told first: that there is no such
scenario, that a sweep has to be told its point, that a flow is of another medium. The
other scenario is asked as it stands, by the implementation it names or the
configuration does: an `-I` of this run is not one of that.
"""

import contextlib
import contextvars
import copy
import hashlib
import json
import math
import os
import re
import tempfile
import typing

from . import cae as pc_cae
from . import logging as pc_logging
from . import runtime as pc_runtime
from . import validation as pc_validation

if typing.TYPE_CHECKING:
    from .context import Context
    from .scene import Scene
    from .shape import Shape

FROM, OF, AT, TAKE, IN, BODY = "from", "of", "at", "take", "in", "body"
KEYS = (FROM, OF, AT, TAKE, IN)
# What takes all of a scenario's answer: a force model, for a body of a simulation.
WHOLE_KEYS = (FROM, OF, BODY)

# The condition's own unit, which a number that was taken is in.
UNITS = {
    "load": " N",
    "disk": " N",
    "flow": " m^3/s",
    "speed": " m/s",
    "temperature": " C",
    "heat": " W",
    "convection": "",
}

# Which scenarios are being worked out in this request, outermost first.
_working: contextvars.ContextVar = contextvars.ContextVar("partcad_cae_from", default=())

# What was answered since 'once()', by what was asked; None where every question is asked anew.
_answered: contextvars.ContextVar = contextvars.ContextVar("partcad_cae_from_answered", default=None)

# Under what an answer says which others its conditions were read from.
MADE_OF = "made_of"

# What a scenario is named with, and no amount is: a word first. An instance or a port may be called 'from' too.
_NAMED = re.compile(r"\s*[^\W\d_]")

# In how much, of the most a flow does, may its members' shares fail to add up to the whole.
ADDS_UP = 0.01

# How much of a medium's density and viscosity may another's differ in, and a flow of the one still be one of the other.
ALIKE = 0.1


class From(dict):
    """A condition's value that is another scenario's to say, as it was written. Not a number until it is asked."""

    def __str__(self):
        of = " of %s" % self[OF] if self.get(OF) else ""
        return "what %s%s comes to" % (self[FROM], of)


class ProducerFailed(pc_cae.CaeFailed):
    """The scenario a condition is read from was asked and did not answer: its implementation's failure, not the asker's.

    'implementation' is who was asked ('output.Implementation'), or None where that is not known: a check that
    excuses one that has nothing to run in here excuses this by that one.
    """

    def __init__(self, message: str, implementation=None):
        super().__init__(message)
        self.implementation = implementation


def is_from(value) -> bool:
    """Whether a condition's value is one of these: a mapping whose `from:` is a name.

    An instance, or a port, may be called 'from' as well: what it has is an amount - a number, a text that begins with
    one, three of them, or one of these.
    """
    return isinstance(value, dict) and isinstance(value.get(FROM), str) and _NAMED.match(value[FROM]) is not None


def read(value, what: str, whole: bool = False) -> From:
    """One of these as it is written, checked as far as it can be without asking.

    'whole' is for what takes all of another answer rather than one value of it, and so no `take:`.

    Raises:
        cae.CaeConfigError: it names no scenario, or says what it does not take.
    """
    keys = WHOLE_KEYS if whole else KEYS
    unknown = [str(key) for key in value if key not in keys]
    if unknown:
        raise pc_cae.CaeConfigError(
            "%s does not take '%s' beside 'from:': it takes %s"
            % (what, "', '".join(unknown), ", ".join("'%s'" % key for key in keys[1:]))
        )
    named = value[FROM]
    analysis, _, scenario = str(named).partition("/") if isinstance(named, str) else ("", "", "")
    if analysis not in pc_cae.ANALYSES or not scenario:
        raise pc_cae.CaeConfigError(
            "%s 'from:' is a scenario, as '<analysis>/<scenario>', such as 'cfd/storm'; got %r" % (what, named)
        )
    for key in keys[1:]:
        if key in value and not (isinstance(value[key], str) and value[key].strip()):
            raise pc_cae.CaeConfigError("%s '%s:' is text; got %r" % (what, key, value[key]))
    if whole and analysis != pc_cae.CFD:
        raise pc_cae.CaeConfigError("%s is what a stream does, a 'cfd/<scenario>'; got '%s'" % (what, named))
    if not whole and TAKE not in value:
        raise pc_cae.CaeConfigError(
            "%s names '%s' and not what of it is wanted: say it as 'take:', such as 'take: force'" % (what, named)
        )
    return From(value)


def found(scenario) -> bool:
    """Whether any condition of a scenario is another's to say."""
    config = scenario.config if isinstance(scenario.config, dict) else {}
    return any(True for _place, _key, _value in _places(scenario.analysis, config))


def names_of(scenario) -> typing.List[str]:
    """The scenarios whose answers a scenario's conditions are, as they are written, each once."""
    config = scenario.config if isinstance(scenario.config, dict) else {}
    values = [value for _place, _key, value in _places(scenario.analysis, config)]
    if is_from(config.get("aero")):
        values.append(config["aero"])
    return list(dict.fromkeys(str(each[FROM]) + (" of '%s'" % each[OF] if each.get(OF) else "") for each in values))


def _places(analysis: str, config: dict):
    """Every value of 'config' that is one of these, as (the mapping it is in, its key, itself)."""
    for role in pc_cae.ROLES.get(analysis, ()):
        values = config.get(role.key)
        if role.is_set or not isinstance(values, dict):
            continue
        for interface, amount in values.items():
            if is_from(amount):
                yield (role.key, values, interface), role.key, amount
            elif isinstance(amount, dict):
                for instance, each in amount.items():
                    if is_from(each):
                        yield (role.key, amount, instance), role.key, each


async def resolved_async(ctx: "Context", shape: "Shape", scenario, stored: bool = False):
    """'scenario' with each of these asked and in its place, as a copy; itself where it has none.

    What each came to and from where is in the copy's 'made_of', as plain data for the answer.

    Raises:
        cae.CaeConfigError: what one names is not there, turns on this very
            scenario, or comes to no value its condition takes.
        cae.NotRun: 'stored', and one was not asked before.
        ProducerFailed: the other scenario was asked and did not answer.
    """
    if not found(scenario):
        return scenario
    chosen = copy.copy(scenario)
    chosen.config = copy.deepcopy(scenario.config)
    chosen.made_of = []
    me = (shape.project_name, shape.name, scenario.analysis, scenario.name)
    with working(me, scenario.label):
        wanted = []
        # Every one of them is looked at before any is solved.
        for (role, holder, key), _role, value in list(_places(chosen.analysis, chosen.config)):
            what = "'%s: %s: %s:'" % (scenario.label, role, key)
            asked = read(value, what)
            other, _producer = await _producer_async(ctx, shape, asked, what)
            wanted.append((what, role, holder, key, asked, other))
        for what, role, holder, key, asked, other in wanted:
            answer = await answered_async(ctx, other, asked, what, stored)
            value, unsettled = await _taken_async(ctx, shape, asked, answer, other, what)
            holder[key] = _written(value, role, what)
            chosen.made_of.append(
                {
                    "condition": "%s: %s" % (role, key),
                    **_whose(asked, other, answer),
                    **{each: asked[each] for each in (AT, TAKE, IN) if asked.get(each)},
                    "value": holder[key],
                    # What of it the other's solver left moving, where it did.
                    **({pc_cae.UNSETTLED_KEY: unsettled} if unsettled else {}),
                }
            )
    return chosen


def _whose(asked: From, other, answer: dict) -> dict:
    """Which answer something was read from, for whoever reads what was made of it."""
    said = json.dumps(answer.get(pc_cae.MEASUREMENTS_KEY) or answer.get("after"), sort_keys=True, default=str)
    return {
        FROM: asked[FROM],
        OF: "%s:%s" % (other.project_name, other.name),
        "implementation": answer.get("implementation"),
        # Of what it measured: another when it was solved again to another answer.
        "answer": hashlib.sha256(said.encode()).hexdigest()[:16],
    }


def said_of(made_of: list) -> typing.List[str]:
    """What an answer was made of, as the notes of a run say it."""

    def one(each: dict) -> str:
        of = "%s of %s%s, by %s" % (
            each[FROM],
            each[OF],
            " at %s" % each[AT] if each.get(AT) else "",
            each["implementation"],
        )
        if "value" not in each:
            return "'%s' is %s" % (each["condition"], of)
        value = each["value"]
        text = "[%s]" % ", ".join(str(part) for part in value) if isinstance(value, list) else str(value)
        return "'%s' is %s, from %s" % (each["condition"], text, of)

    return [one(each) for each in made_of]


def findings_of(made_of: list) -> typing.List[dict]:
    """What is wrong with an answer for what it was made of: a load it was handed that had not settled where it was read.

    With no `limit`: no `validation:` stands in for it. The other scenario only warned of it, since what is asked of
    that one may be the whole object's; this one was solved with that very number.
    """
    return [
        {
            "severity": "error",
            "message": "'%s' was read from %s of %s, where %s had not settled: what was worked out with it is no better."
            " Have that one solved for longer, or finer"
            % (each["condition"], each[FROM], each[OF], pc_cae.unsettled_said(each[pc_cae.UNSETTLED_KEY])),
        }
        for each in made_of
        if each.get(pc_cae.UNSETTLED_KEY)
    ]


@contextlib.contextmanager
def once():
    """Ask each of the others one time for as long as this lasts, whatever is made of it: it is one question."""
    token = _answered.set({})
    try:
        yield
    finally:
        _answered.reset(token)


@contextlib.contextmanager
def working(me: tuple, label: str):
    """Say that the scenario 'me' is being worked out, for as long as this lasts; refuse one that is already."""
    _refuse_turning_on_itself(me, label)
    token = _working.set((*_working.get(), me))
    try:
        yield
    finally:
        _working.reset(token)


def _refuse_turning_on_itself(asked: tuple, label: str):
    """Raise where the scenario 'asked' is one that is being worked out."""
    already = _working.get()
    if asked in already:
        raise pc_cae.CaeConfigError(
            "'%s:' of %s:%s is made of its own answer: %s"
            % (
                label,
                asked[0],
                asked[1],
                " needs ".join("%s/%s of %s" % (each[2], each[3], each[1]) for each in (*already, asked)),
            )
        )


def _object(ctx: "Context", shape: "Shape", named: typing.Optional[str], what: str):
    """The object an `of:` names: a part, an assembly or a scene, looked up from the package of 'shape'."""
    if named is None:
        return shape
    from . import scenario_conditions

    full = scenario_conditions.full_name(shape, named)
    package, _, name = full.rpartition(":")
    project = ctx.get_project(package)
    for get in ("get_part", "get_assembly", "get_scene"):
        config = getattr(project, "%s_config" % get, None) if project is not None else None
        if callable(config) and config(name.partition(";")[0]):
            other = getattr(ctx, get)(full)
            if other is not None:
                return other
    raise pc_cae.CaeConfigError("%s is of '%s', and there is no such object" % (what, named))


async def _producer_async(ctx: "Context", shape: "Shape", asked: From, what: str):
    """(the object one of these is of, the scenario of it), refused where what is asked of it cannot be had.

    Nothing is run here: whatever is wrong with the question is said before a solve that can take hours.
    """
    analysis, _, name = asked[FROM].partition("/")
    other = _object(ctx, shape, asked.get(OF), what)
    # Before it is read: what is being worked out is not opened a second time to be told so.
    _refuse_turning_on_itself((other.project_name, other.name, analysis, name), "%s: %s" % (analysis, name))
    whose = "%s:%s" % (other.project_name, other.name)
    producer = pc_cae.choose(pc_cae.of_shape(other, analysis), name, whose, analysis)
    config = producer.conditions()
    if TAKE in asked:
        points = config.points() if isinstance(config, pc_cae.AnalysisConfig) else [(None, {}, config)]
        named = [point for point, _values, _config in points if point is not None]
        if named and not asked.get(AT):
            raise pc_cae.CaeConfigError(
                "%s is of a sweep, which has an answer at each of its points: say which as 'at:', one of %s"
                % (what, ", ".join("'%s'" % each for each in named))
            )
        if asked.get(AT) and asked[AT] not in named:
            raise pc_cae.CaeConfigError(
                "%s: '%s' of %s has no point '%s'%s"
                % (
                    what,
                    asked[FROM],
                    whose,
                    asked[AT],
                    ": it has %s" % ", ".join("'%s'" % each for each in named) if named else ", and is no sweep",
                )
            )
    if asked.get(IN):
        if analysis == pc_cae.MULTIBODY:
            raise pc_cae.CaeConfigError("%s: %s" % (what, NO_FRAME))
        members = await _members_of_async(other)
        if asked[IN] not in members:
            raise pc_cae.CaeConfigError(
                "%s is wanted in the frame of '%s', which is no member of %s: it has %s"
                " (a member of one of those is not looked for)"
                % (what, asked[IN], other.name, ", ".join(sorted(members)) or "none")
            )
    return other, producer


NO_FRAME = (
    "a run moves its bodies, and what it says of a force has no one frame: take the number that is wanted of it, or work"
    " the directions out at an instant of it ('part_loads.py' of the skill 'cae-fea-from-sim') and state them"
)


async def _members_of_async(other) -> dict:
    """Where each member of an assembly is in it, by its name: the ones it is put together of, and none of theirs."""
    from .geom import Location

    if getattr(other, "kind", None) not in ("assembly", "scene"):
        return {}
    await other.do_instantiate()
    return {child.name or child.item.name: child.location or Location() for child in other.children}


async def answered_async(ctx: "Context", other, asked: From, what: str, stored: bool = False) -> dict:
    """What the scenario one of these names comes to, asked of the object it is of.

    Raises:
        cae.CaeConfigError: it cannot be asked.
        cae.NotRun: 'stored', and it was not asked before.
        ProducerFailed: it was asked, and there is no answer.
    """
    analysis, _, name = asked[FROM].partition("/")
    held, key = _answered.get(), (other.project_name, other.name, analysis, name, asked.get(AT))
    if held is not None and key in held:
        if isinstance(held[key], Exception):
            raise held[key]
        return held[key]
    pc_logging.debug("%s: asking %s of %s:%s" % (what, asked[FROM], other.project_name, other.name))
    try:
        # Its model is nobody's here: written where nothing is kept.
        with tempfile.TemporaryDirectory(prefix="partcad-from-") as directory:
            answer = await other.analyze_async(
                ctx,
                analysis,
                scenario=name,
                point=asked.get(AT),
                stored=stored,
                output_dir=os.path.join(directory, ""),
                draw_model=False,
            )
    except (pc_runtime.SandboxUnavailable, pc_cae.CaeFailed) as e:
        failed = _failed(ctx, other, asked, what, e)
        if held is not None:
            held[key] = failed
        raise failed from e
    if held is not None:
        held[key] = answer
    bad = [each for each in answer.get("findings") or [] if isinstance(each, dict) and each.get("severity") == "error"]
    if bad:
        pc_logging.warning(
            "%s: %s of %s:%s found something wrong, and what is made of it is no better: %s"
            % (what, asked[FROM], other.project_name, other.name, bad[0].get("message"))
        )
    return answer


def _failed(ctx: "Context", other, asked: From, what: str, error: Exception) -> ProducerFailed:
    """Say that the other scenario did not answer, as its own run says it, with who was asked."""
    from .qual import registry

    if isinstance(error, ProducerFailed):
        # What that one is made of did not answer: it is the first of them that is to be mended.
        return ProducerFailed("%s: %s" % (what, error), error.implementation)
    analysis, _, name = asked[FROM].partition("/")
    whose, impl = "%s:%s" % (other.project_name, other.name), None
    try:
        producer = pc_cae.choose(pc_cae.of_shape(other, analysis), name, whose, analysis)
        impl = registry.check_of(analysis)._implementation_of(ctx, other, producer)
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s: who runs %s of %s is not known: %s" % (what, asked[FROM], whose, e))
    said = str(error)
    if isinstance(error, pc_runtime.SandboxUnavailable):
        by = (
            "%s:%s" % (impl.project.name, impl.format_name)
            if impl is not None and impl.project
            else "its implementation"
        )
        said = pc_cae.dysfunction_report(whose, analysis, by, error, remedy=pc_cae.NO_RUNTIME_REMEDY, scenario=name)
    return ProducerFailed("%s is read from %s of %s, which did not answer: %s" % (what, asked[FROM], whose, said), impl)


async def _taken_async(ctx: "Context", shape: "Shape", asked: From, answer: dict, other, what: str) -> tuple:
    """The value `take:` comes to over an answer, and what of it had not settled ('cae.unsettled').

    A value of three is in the frame of what it is a load on.
    """
    from . import cae_around, subject_facts
    from .geom import Location

    measured = answer.get(pc_cae.MEASUREMENTS_KEY) or {}
    scope = {
        **pc_validation.scope_of(measured),
        pc_cae.MEASUREMENTS_KEY: measured,
        **{key: answer[key] for key in ("before", "after", "result") if answer.get(key) is not None},
    }
    analysis = asked[FROM].partition("/")[0]
    # And what of the object a criterion of it may read: what it weighs, how it is balanced.
    packed = answer.get(cae_around.PLACEMENT_KEY)
    stands = Location(packed) if packed is not None else Location()
    producer = pc_cae.choose(pc_cae.of_shape(other, analysis), asked[FROM].partition("/")[2], other.name, analysis)
    facts, not_known = await subject_facts.read_async(
        ctx,
        other,
        asked[TAKE],
        gravity=getattr(producer.conditions(), "gravity", None),
        but=scope,
        placed=lambda point: list(stands.transform_point(point)),
        also=answer.get(pc_cae.NOT_KNOWN_KEY),
    )
    scope.update(facts)
    label = "%s 'take:'" % what
    for name in sorted(pc_validation.names(asked[TAKE])):
        problem = not_known(label, name) if name not in scope else None
        if problem:
            raise pc_cae.CaeConfigError(problem)
    value, problem = pc_validation.value_of(asked[TAKE], scope, label)
    if problem:
        raise pc_cae.CaeConfigError(
            "%s. What %s measured: %s" % (problem, asked[FROM], ", ".join(sorted(key for key in scope)) or "nothing")
        )
    reads = pc_validation.reads_of(asked[TAKE], scope, label, {pc_cae.MEASUREMENTS_KEY: tuple(measured)})
    unsettled = pc_cae.unsettled(measured, reads)
    if not isinstance(value, (list, tuple)):
        return value, unsettled
    # A force with a direction, in the frame the other was asked in: its scene's where it stands in one.
    member = asked.get(IN)
    if analysis == pc_cae.MULTIBODY:
        raise pc_cae.CaeConfigError("%s: %s" % (what, NO_FRAME))
    members = await _members_of_async(other)
    if member is not None:
        stands = stands * members[member]
    elif members and (other.project_name, other.name) != (shape.project_name, shape.name):
        raise pc_cae.CaeConfigError(
            "%s is a force with a direction, of an assembly: say in the frame of which of its members it is wanted, as"
            " 'in:', one of %s" % (what, ", ".join("'%s'" % each for each in sorted(members)))
        )
    if len(value) != 3 or any(isinstance(each, bool) or not isinstance(each, (int, float)) for each in value):
        # Whoever writes it down says what is wrong with it.
        return value, unsettled
    return list(stands.inverse().rotate_vector([float(each) for each in value])), unsettled


def _written(value, role: str, what: str):
    """A value that was taken as its condition is written, in the condition's own unit."""

    def number(each):
        if isinstance(each, bool) or not isinstance(each, (int, float)):
            raise pc_cae.CaeConfigError("%s came to %r, which is no number" % (what, value))
        # As few figures as say it: the last ones of a solve are its arithmetic's.
        return "%.9g%s" % (each, UNITS[role]) if UNITS[role] else float("%.9g" % each)

    if isinstance(value, (list, tuple)):
        if role != "load" or len(value) != 3:
            raise pc_cae.CaeConfigError(
                "%s came to a list of %d, and takes a number%s"
                % (what, len(value), " or three" if role == "load" else "")
            )
        return [number(each) for each in value]
    return number(value)


async def _suits_async(ctx: "Context", other, producer, world: dict, what: str, named: str):
    """Refuse a flow whose forces are not those of a body that goes about in 'world', before it is solved.

    Raises:
        cae.CaeConfigError: it is no flow around an object, was swept over more than the side the stream is from, or
            is of something else than the object in the medium the run is in.
    """
    from . import cae_around, cae_flow, scene_world

    config, whose = producer.conditions(), "'%s'" % named
    if config.domain != pc_cae.DOMAIN_AROUND:
        raise pc_cae.CaeConfigError(
            "%s is what a stream does to an object, and %s is no flow around one ('domain: around')" % (what, whose)
        )
    speeds = (config.stream or {}).get(cae_flow.SPEED)
    if isinstance(speeds, list) and len(speeds) > 1:
        raise pc_cae.CaeConfigError(
            "%s takes what a stream does from each side, and %s sweeps its speed as well: which speed's a body is to be"
            " pushed with is not for the run to choose. Name a scenario that sweeps 'yaw:' and 'pitch:' at one speed"
            % (what, whose)
        )
    if config.conditions.get("disk"):
        raise pc_cae.CaeConfigError(
            "%s takes what a stream does to a body, and in the force of %s is the thrust of its 'disk:' as well, at one"
            " speed: name a scenario with none, and push with the rotors in the run" % (what, whose)
        )
    around = await cae_around.Around(other, config).world_async(ctx)
    theirs, ours = around.world[scene_world.MEDIUM_KEY], world[scene_world.MEDIUM_KEY]
    if theirs["material"] != ours["material"]:
        for key in ("density", "viscosity"):
            one, two = theirs.get(key), ours.get(key)
            if not one or not two or abs(one - two) > ALIKE * two:
                raise pc_cae.CaeConfigError(
                    "%s pushes a body in %s, and %s is of a flow of %s, whose %s is another (%s, and %s here)"
                    % (what, ours["material"], whose, theirs["material"], key, _said(one), _said(two))
                )
    if theirs.get("profile"):
        raise pc_cae.CaeConfigError(
            "%s takes what an even stream does, and %s is in one that is slower near the ground" % (what, whose)
        )
    if around.ground and not world.get("ground"):
        raise pc_cae.CaeConfigError(
            "%s: %s is of the object over a ground, and the scene of the run has none: state 'ground: none' in it"
            % (what, whose)
        )


def _said(value) -> str:
    return "not stated" if not value else "%g" % value


def _next_to_each_other(answers: list, rows: list) -> list:
    """Which of the sides of a sweep are next to each other, by their rows: two of one angle, four of two.

    Of a whole turn the last is next to the first; one that stops short of it was not swept in between, and no
    line is drawn across what nobody asked about.
    """
    from . import cae_flow

    at = [each.get("at") or {} for each in answers]
    row = {(each.get(cae_flow.YAW, 0.0), each.get(cae_flow.PITCH, 0.0)): k for each, k in zip(at, rows)}

    def steps(values, turns: bool):
        values = sorted(values)
        pairs = [(one, other) for one, other in zip(values, values[1:]) if other - one < 180.0]
        left = values[0] + 360.0 - values[-1]
        if turns and len(values) > 2 and 0.0 < left < 180.0:
            # The step that closes a turn is about as wide as the others are.
            if left <= 1.5 * max(other - one for one, other in zip(values, values[1:])):
                pairs.append((values[-1], values[0]))
        return pairs

    yaws, pitches = {yaw for yaw, _pitch in row}, {pitch for _yaw, pitch in row}
    if len(yaws) > 1 and len(pitches) > 1:
        return [
            [row[one, low], row[other, low], row[other, high], row[one, high]]
            for one, other in steps(yaws, True)
            for low, high in steps(pitches, False)
        ]
    if len(yaws) > 1:
        (pitch,) = pitches
        return [[row[one, pitch], row[other, pitch]] for one, other in steps(yaws, True)]
    (yaw,) = yaws
    return [[row[yaw, low], row[yaw, high]] for low, high in steps(pitches, False)]


def _mean(rows: list) -> list:
    return [sum(each) / len(rows) for each in zip(*rows)]


async def forces_async(
    ctx: "Context", shape: "Shape", scenario, value, scene: "Scene", world: dict, stored: bool = False
) -> tuple:
    """What a stream does to an object whichever way it meets it, for an engine to push a body with.

    'value' is the `aero:` of a simulation, `{from: cfd/polar}`: a scenario with
    `domain: around`, of this object or of the one `of:` names, whose sweep of `yaw` and
    `pitch` is the directions there are. 'scene' is the one it runs in, and 'world' what is in that. What comes back
    is the table, and which answer it is of ('_whose'). The table is plain data, handed to the engine as
    `request["aero"]` and in the key of its run::

        {"from": "cfd/polar of //p:chair", "body": the body it is of or None,
         "placement": [[x, y, z], [ax, ay, az], degrees],  # of the object in the scene as the run starts, mm
         "point": [x, y, z],              # mm, in the object's frame, what the moments are about
         "speed": 20.0,                   # m/s, what it was worked out at, in the medium below
         "medium": {"material": "//pub/std/world:air", "density": 1.225, "viscosity": 1.8e-05},
         "directions": [[x, y, z], ...],  # where the stream goes, of length one, in the object's frame
         "force": [[x, y, z], ...],       # over the stream's pressure: m^2
         "moment": [[x, y, z], ...],      # over the same: m^3
         "between": [[0, 1, 3, 2], ...],  # which of them are next to each other, 'aero_table.Table'
         "members": [{"name": ..., "at": [x, y, z], "force": [...], "moment": [...]}, ...]}

    The last is there where the flow says what each member of an assembly bears: the same two lists
    for each, about the same point, which add up to the whole, and in 'at', in mm, where on it that acts.
    An engine that takes each in the stream it meets there itself has what a body does by turning: a
    tail that swings down meets the air from under it.

    Raises:
        cae.CaeConfigError: what it names is not there, or is no flow around an object that suits the run.
        cae.NotRun: 'stored', and it was not asked before.
        ProducerFailed: it was asked and did not answer.
    """
    from . import cae_around, cae_derived, cae_flow, scene_world
    from .geom import Location

    what = "'%s: aero:'" % scenario.label
    asked = read(value, what, whole=True)
    me = (shape.project_name, shape.name, scenario.analysis, scenario.name)
    with working(me, scenario.label):
        other, producer = await _producer_async(ctx, shape, asked, what)
        await _suits_async(ctx, other, producer, world, what, asked[FROM])
        where = await _where_async(scene, other, what)
        answer = await answered_async(ctx, other, asked, what, stored)
    answers = answer.get(cae_around.POINTS_KEY) or [answer]
    back = Location(answer[cae_around.PLACEMENT_KEY]).inverse()
    medium = world[scene_world.MEDIUM_KEY]
    table: dict = {
        FROM: "%s of %s:%s" % (asked[FROM], other.project_name, other.name),
        BODY: asked.get(BODY),
        cae_around.PLACEMENT_KEY: where,
        "point": list(back.transform_point(answer[cae_flow.REFERENCE][cae_flow.POINT])),
        "speed": answers[0][cae_around.STREAM_KEY]["speed"],
        "medium": {key: medium[key] for key in ("material", "density", "viscosity") if medium.get(key)},
        "directions": [],
        "force": [],
        "moment": [],
    }
    for each in answers:
        measured, stream = each[pc_cae.MEASUREMENTS_KEY], each[cae_around.STREAM_KEY]
        whole = cae_derived.Stream(stream["speed"], stream["direction"], 0.0, stream["up"])
        # Of one that works out no lift, all that it has: the drag and the side.
        force, pressure = cae_derived.pushed(measured, whole), measured.get("dynamic_pressure")
        if force is None or measured.get("moment") is None or not pressure:
            raise pc_cae.CaeConfigError(
                "%s takes a force and a moment at every point of '%s', and %s has none"
                % (what, asked[FROM], "'%s'" % each["point"] if each.get("point") else "it")
            )
        table["directions"].append(_figures(back.rotate_vector(stream["direction"])))
        table["force"].append(_figures(back.rotate_vector(force), pressure))
        table["moment"].append(_figures(back.rotate_vector(measured["moment"]), pressure))
    if answers[0][pc_cae.MEASUREMENTS_KEY].get("force") is None:
        pc_logging.warning("%s: '%s' measured no lift, so the body is given none" % (what, asked[FROM]))
    table["point"] = _figures(table["point"])
    members = _members(answers, back, table["point"])
    if members and _adds_up(members, table["force"], table["moment"]):
        table["members"] = members
        _warn_unsettled(answers, what, asked[FROM])
    elif any(each[pc_cae.MEASUREMENTS_KEY].get("bodies") for each in answers):
        pc_logging.warning(
            "%s: what '%s' says each member bears is not all that the object does, so it is taken as a whole: nothing"
            " of it slows the body's turning" % (what, asked[FROM])
        )
    # A side that was asked twice - straight up from every yaw, a whole turn and none - is one row, their mean.
    rows, firsts = [], []
    for direction in table["directions"]:
        same = next(
            (k for k, first in enumerate(firsts) if math.dist(direction, table["directions"][first]) < 1e-4), None
        )
        rows.append(len(firsts) if same is None else same)
        if same is None:
            firsts.append(len(rows) - 1)
    for each in (table, *table.get("members", ())):
        for key in ("force", "moment"):
            each[key] = [
                _figures(_mean([v for v, k in zip(each[key], rows) if k == row])) for row in range(len(firsts))
            ]
    table["directions"] = [table["directions"][first] for first in firsts]
    table["between"] = _next_to_each_other(answers, rows)
    return table, {"condition": "aero", **_whose(asked, other, answer)}


def _warn_unsettled(answers: list, what: str, named: str) -> None:
    """Say where a member's load had not settled, of those a body is pushed with.

    No more than said: a run is of the whole body, and the whole's force and moment are held to standing still by
    whoever worked them out, as a member's is to within a tenth of them.
    """
    marked = [pc_cae.unsettled(each[pc_cae.MEASUREMENTS_KEY], ["bodies"]) for each in answers]
    found = [each for one in marked for each in one]
    if found:
        members = sorted({each["member"] for each in found})
        pc_logging.warning(
            "%s: at %d of the %d sides of '%s' what %d of its members bear%s had not settled, by up to %.2g %%: %s. The body"
            " is pushed with it as it is"
            % (
                what,
                sum(1 for each in marked if each),
                len(answers),
                named,
                len(members),
                "s" if len(members) == 1 else "",
                100 * max(each["off"] for each in found),
                ", ".join("'%s'" % each for each in members[:5]) + (", ..." if len(members) > 5 else ""),
            )
        )


def _members(answers: list, back, point: list) -> list:
    """What each member bears at every point of a sweep, in the object's frame; none where that is not said of all of it."""
    said = [each[pc_cae.MEASUREMENTS_KEY].get("bodies") for each in answers]
    if not all(isinstance(each, dict) and each for each in said):
        return []
    found = []
    for name in said[0]:
        rows = [each.get(name) for each in said]
        if any(not isinstance(row, dict) or not row.get("force") or not row.get("moment") for row in rows):
            return []
        pressures = [each[pc_cae.MEASUREMENTS_KEY]["dynamic_pressure"] for each in answers]
        force = [_figures(back.rotate_vector(row["force"]), over) for row, over in zip(rows, pressures)]
        moment = [_figures(back.rotate_vector(row["moment"]), over) for row, over in zip(rows, pressures)]
        if any(any(each) for each in force):
            found.append({"name": name, "at": _acts_at(force, moment, point), "force": force, "moment": moment})
    return found if len(found) > 1 else []


def _adds_up(members: list, forces: list, moments: list) -> bool:
    """Whether what the members bear is all of what the object does, to a hundredth, at every side: its force and its moment."""
    nought = (0.0, 0.0, 0.0)
    for key, whole in (("force", forces), ("moment", moments)):
        # Of a moment, the most that any member has about the point: the whole may well be in balance.
        rows = [*whole, *(row for each in members for row in each[key])]
        most = max(math.dist(row, nought) for row in rows)
        for index, of_all in enumerate(whole):
            total = [sum(each[key][index][k] for each in members) for k in range(3)]
            if math.dist(total, of_all) > ADDS_UP * most:
                return False
    return True


def _acts_at(forces: list, moments: list, point: list) -> list:
    """Where on a member what pushes it acts, in mm: the place that has the least of a moment left over, of all the sides."""
    # Of 'r x F = M' over every side, by least squares; what no force says stays at the point.
    matrix, right = [[0.0] * 3 for _ in range(3)], [0.0] * 3
    for (x, y, z), (l, m, n) in zip(forces, moments):
        square = x * x + y * y + z * z
        for i, a in enumerate((x, y, z)):
            for j, b in enumerate((x, y, z)):
                matrix[i][j] += (square if i == j else 0.0) - a * b
        for i, each in enumerate((y * n - z * m, z * l - x * n, x * m - y * l)):
            right[i] += each
    little = 1e-6 * sum(matrix[i][i] for i in range(3))
    rows = [
        [*(value + (little if i == j else 0.0) for j, value in enumerate(row)), right[i]]
        for i, row in enumerate(matrix)
    ]
    for i in range(3):
        # As it is square and over nought, nothing has to be put in another order.
        for k in range(3):
            if k != i:
                share = rows[k][i] / rows[i][i]
                rows[k] = [a - share * b for a, b in zip(rows[k], rows[i])]
    return _figures([point[i] + 1e3 * rows[i][3] / rows[i][i] for i in range(3)])


async def _where_async(scene: "Scene", wanted, what: str) -> list:
    """Where an object is in a scene, however deep in it."""
    from .geom import Location

    await scene.do_instantiate()

    async def walk(holder, at):
        for child in holder.children:
            place = at * Location(child.location) if child.location is not None else at
            if (getattr(child.item, "project_name", None), child.item.name) == (wanted.project_name, wanted.name):
                yield place
            elif hasattr(child.item, "do_instantiate"):
                await child.item.do_instantiate()
                async for each in walk(child.item, place):
                    yield each

    places = [each async for each in walk(scene, Location())]
    if len(places) != 1:
        raise pc_cae.CaeConfigError(
            "%s is what pushes '%s', and the scene holds %s: it takes exactly one"
            % (what, wanted.name, "%d of it" % len(places) if places else "none of it")
        )
    return places[0].as_packed()


def _figures(vector, over: float = 1.0) -> list:
    """Three numbers over another, with no more figures than there are in them: a key is not to turn on the last."""
    return [float("%.9g" % (float(each) / over)) for each in vector]
