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
            take: [f / 4 for f in bodies["roof"]["force"]]   # over what it measured
            in: post-high-left       # the member of 'of' whose own frame a vector is wanted in

The other scenario is asked first, by this module, and what it comes to is put in the
place of the mapping before anything else reads it: a number in the condition's own
unit, or for a `load:` three, in newtons. So the implementation is handed numbers, as
ever, and what was solved with them is keyed on them: it is solved again exactly when
the other answer has changed, and not when it was only asked again.

`take` is a criterion's expression (`partcad.validation`), over the names a
`validation:` of that other scenario reads. A scenario that turns on itself, by
however many others, is refused.
"""

import contextlib
import contextvars
import copy
import math
import os
import tempfile
import typing

from . import cae as pc_cae
from . import logging as pc_logging
from . import validation as pc_validation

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


class From(dict):
    """A condition's value that is another scenario's to say, as it was written. Not a number until it is asked."""

    def __str__(self):
        of = " of %s" % self[OF] if self.get(OF) else ""
        return "what %s%s comes to" % (self[FROM], of)


def is_from(value) -> bool:
    """Whether a condition's value is one of these: a mapping that says `from:`, which no instance is called."""
    return isinstance(value, dict) and FROM in value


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


async def resolved_async(ctx, shape, scenario, stored: bool = False):
    """'scenario' with each of these asked and in its place, as a copy; itself where it has none.

    Raises:
        cae.CaeConfigError: what one names is not there, turns on this very
            scenario, or comes to no value its condition takes.
        cae.NotRun: 'stored', and one was not asked before.
        Whatever the other scenario's own run raises.
    """
    if not found(scenario):
        return scenario
    chosen = copy.copy(scenario)
    chosen.config = copy.deepcopy(scenario.config)
    me = (shape.project_name, shape.name, scenario.analysis, scenario.name)
    with working(me, scenario.label):
        for (role, holder, key), _role, value in list(_places(chosen.analysis, chosen.config)):
            what = "'%s: %s: %s:'" % (scenario.label, role, key)
            asked = read(value, what)
            answer, other = await answered_async(ctx, shape, asked, what, stored)
            holder[key] = _written(await _taken(ctx, asked, answer, other, what), role, what)
    return chosen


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


def _object(ctx, shape, named: typing.Optional[str], what: str):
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


async def answered_async(ctx, shape, asked: From, what: str, stored: bool = False):
    """What the scenario one of these names comes to: (its answer, the object it is of)."""
    analysis, _, name = asked[FROM].partition("/")
    other = _object(ctx, shape, asked.get(OF), what)
    # Before it is asked: what is being worked out is not opened a second time to be told so.
    _refuse_turning_on_itself((other.project_name, other.name, analysis, name), "%s: %s" % (analysis, name))
    pc_logging.debug("%s: asking %s of %s:%s" % (what, asked[FROM], other.project_name, other.name))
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
    bad = [each for each in answer.get("findings") or [] if isinstance(each, dict) and each.get("severity") == "error"]
    if bad:
        pc_logging.warning(
            "%s: %s of %s:%s found something wrong, and what is made of it is no better: %s"
            % (what, asked[FROM], other.project_name, other.name, bad[0].get("message"))
        )
    return answer, other


async def _taken(ctx, asked: From, answer: dict, other, what: str):
    """The value `take:` comes to over an answer, turned into the frame `in:` names."""
    measured = answer.get(pc_cae.MEASUREMENTS_KEY) or {}
    scope = {
        **pc_validation.scope_of(measured),
        pc_cae.MEASUREMENTS_KEY: measured,
        **{key: answer[key] for key in ("before", "after", "result") if answer.get(key) is not None},
    }
    if answer.get("points") and not asked.get(AT):
        raise pc_cae.CaeConfigError(
            "%s is of a sweep, which has an answer at each of its points: say which as 'at:', one of %s"
            % (what, ", ".join("'%s'" % each.get("point") for each in answer["points"]))
        )
    value, problem = pc_validation.value_of(asked[TAKE], scope, "%s 'take:'" % what)
    if problem:
        raise pc_cae.CaeConfigError(
            "%s. What %s measured: %s" % (problem, asked[FROM], ", ".join(sorted(key for key in scope)) or "nothing")
        )
    member = asked.get(IN)
    if member is None or not isinstance(value, (list, tuple)):
        return value
    from .geom import Location

    placed = (answer.get("parts") or {}).get(member)
    if placed is None:
        raise pc_cae.CaeConfigError(
            "%s is wanted in the frame of '%s', which is no member of %s: it has %s"
            % (what, member, other.name, ", ".join(sorted(answer.get("parts") or {})) or "none")
        )
    return list(Location(placed["placement"]).inverse().rotate_vector([float(each) for each in value]))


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


async def forces_async(ctx, shape, scenario, value, scene, stored: bool = False) -> dict:
    """What a stream does to an object whichever way it meets it, for an engine to push a body with.

    'value' is the `aero:` of a simulation, `{from: cfd/polar}`: a scenario with
    `domain: around`, of this object or of the one `of:` names, whose sweep of `yaw` and
    `pitch` is the directions there are. 'scene' is the one it runs in. What comes back is plain data, handed to the
    engine as `request["aero"]` and in the key of its run::

        {"from": "cfd/polar of //p:chair", "body": the body it is of or None,
         "placement": [[x, y, z], [ax, ay, az], degrees],  # of the object in the scene as the run starts, mm
         "point": [x, y, z],              # mm, in the object's frame, what the moments are about
         "speed": 20.0,                   # m/s, what it was worked out at
         "directions": [[x, y, z], ...],  # where the stream goes, of length one, in the object's frame
         "force": [[x, y, z], ...],       # over the stream's pressure: m^2
         "moment": [[x, y, z], ...],      # over the same: m^3
         "members": [{"name": ..., "at": [x, y, z], "force": [...], "moment": [...]}, ...]}

    The last is there where the flow says what each member of an assembly bears: the same two lists
    for each, about the same point, which add up to the whole, and in 'at', in mm, where on it that acts.
    An engine that takes each in the stream it meets there itself has what a body does by turning: a
    tail that swings down meets the air from under it.

    Raises:
        cae.CaeConfigError: what it names is not there, or is no flow around an object.
        Whatever the flow's own run raises.
    """
    from . import cae_around, cae_derived, cae_flow
    from .geom import Location

    what = "'%s: aero:'" % scenario.label
    asked = read(value, what, whole=True)
    me = (shape.project_name, shape.name, scenario.analysis, scenario.name)
    with working(me, scenario.label):
        answer, other = await answered_async(ctx, shape, asked, what, stored)
    answers = answer.get(cae_around.POINTS_KEY) or [answer]
    if cae_around.STREAM_KEY not in answers[0]:
        raise pc_cae.CaeConfigError(
            "%s is what a stream does to an object, and '%s' is no flow around one ('domain: around')"
            % (what, asked[FROM])
        )
    back = Location(answer[cae_around.PLACEMENT_KEY]).inverse()
    table: dict = {
        FROM: "%s of %s:%s" % (asked[FROM], other.project_name, other.name),
        BODY: asked.get(BODY),
        cae_around.PLACEMENT_KEY: await _where_async(scene, other, what),
        "point": list(back.transform_point(answer[cae_flow.REFERENCE][cae_flow.POINT])),
        "speed": answers[0][cae_around.STREAM_KEY]["speed"],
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
    if members and _adds_up(members, table["force"]):
        table["members"] = members
    return table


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


def _adds_up(members: list, whole: list) -> bool:
    """Whether what the members bear is all of what the object does, to a hundredth, at every side."""
    for index, force in enumerate(whole):
        total = [sum(each["force"][index][k] for each in members) for k in range(3)]
        most = max(math.dist(row, (0.0, 0.0, 0.0)) for row in whole)
        if math.dist(total, force) > 0.01 * most:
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


async def _where_async(scene, wanted, what: str) -> list:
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
