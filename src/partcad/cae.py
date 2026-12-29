#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a part says about the analyses that can be run on it, and in what units.

Computer-aided *engineering* is the third thing PartCAD does with a shape, beside
writing it out (`export:`) and drawing it (`render:`). It has the same shape as
those two and is configured the same way -- a `cae:` section whose subsections are
file types, each naming the package and script that implements it -- and it is run
by `pc cae <analysis>`. What it adds is a second output beside the file: the
**findings**, a JSON array of what the analysis has to say about the part.

PartCAD runs six analyses, each its own question with its own command:

* `fea` -- does the part hold up under what it carries (`pc cae fea`);
* `dynamic` -- at what frequencies does it ring, held as it is (`pc cae dynamic`);
* `thermal` -- how hot does it get, heated and cooled as it is (`pc cae thermal`);
* `cfd` -- how does a fluid flow through it, or around it (`pc cae cfd`);
* `multibody` -- what does it do once it is placed in a world and the world is
  switched on (`pc cae multibody`);
* `warpage` -- how far does its print come out from its design (`pc cae
  warpage`).

The last two are each a module of their own. `multibody` is a scenario like the
others -- a name, a `feature:`, who runs it, `validation:` -- of an object in a
scene: everything about its world is `partcad.simulation`. `warpage` is a question about how a part is made rather than about how it is
used, and is unlike the others in everything that follows here: it is asked of
a part printed on a filament printer and of no other, what it is asked under is
the printer's settings and the material rather than conditions on ports, a part
has one of it rather than scenarios, and it is judged by the tolerance of the
design. `partcad.warpage` is where all of that is.

The boundary conditions are not part of that configuration. They belong to the
part, because they are a property of the part rather than of whoever analyses it:
a bracket is bolted down at the same holes and carries the same load whichever
solver is asked about it. So a part declares them in a section named after the
analysis -- and, since a part is asked more than one question of each kind (a
shelf bracket loaded, and the same bracket dropped on its side), the section is
a map of **scenarios**, each under a name of its own, exactly as `qual: sim:` is a
map of simulations::

    parts:
      bracket:
        type: build123d
        path: bracket.py
        fea:
          loaded:
            desc: A full shelf on it
            feature: carries-a-shelf # the requirement it demonstrates
            fix:
              - m3-screw           # every instance of this interface is held
            load:
              mount-point: 5 kg    # every instance carries this
              hook:
                left: 30 N         # one named instance carries this
                right: 30 N
            # What the part is held to, in N, mm and MPa: true when it holds up
            validation: peak_von_mises <= 120 and peak_displacement <= 0.5 and reaction >= 100
          on-its-side:
            fix:
              - m3-screw
            load:
              hook: [0 N, 30 N, 0 N]
        dynamic:
          bolted-down:
            fix:
              - m3-screw           # held where it is bolted down, and left to ring
        thermal:
          in-use:
            temperature:
              heatsink: 40 C       # held at a temperature
            heat:
              chip: 5 W            # heat put in through the port's surface
            convection:
              fins: 10             # cooled by the air around it, in W/(m^2*K)

The name is not ceremony, for the reason `qual: sim:` gives for its own: it is
what `pc cae fea -f` selects, what a report prints beside the findings, what
names the model file a run writes (`bracket.fea.loaded.glb`), and what the IDE
lists on the analysis's tab. Beside the conditions a scenario may say what it is
(`desc:`), which feature of the part's `requirements:` it demonstrates
(`feature:`, a name or a list, read by `partcad.requirements` and by nothing that
runs it), who runs it (`implementation:`), what the implementation is told
beyond its configuration (`params:`), what the part is remade as before it is
meshed (`remesh:`, a remesh plugin: see `partcad.cae_remesh`) and what the answer
has to be (`validation:`, below). A scenario cannot be named after any of
those keys, nor after a key any analysis reads, and the reason is the one form
there was before scenarios: a section holding the conditions themselves --
`fea: {fix: [...], load: {...}}` -- is still read, as one scenario named
`LEGACY_SCENARIO`, whose model keeps the name it always had
(`bracket.fea.glb`). It is deprecated, and says so once, so that the packages
written in it keep working while they move their conditions under a name.

Every key names interfaces the part implements, in one of two shapes. A *set*
(`fix:`, `outlet:`) is a list of interface types, or a map from an interface type
to the list of its instances. A *value* (`load:`, `temperature:`, `heat:`,
`convection:`) is a map from an interface type to one value for all of its
instances, or a nested map naming the instance. `ROLES` says which analysis reads
which key and how each is read; an analysis is refused a key it does not read,
because a key taken silently would read as a boundary condition and not be one.

`fea:` takes `fix:` and `load:`, and one key that names no interface:
`gravity:`, the acceleration of free fall the part is analysed in, in m/s^2 and
in the part's own frame. An implementation weighs the part under its own idea of
gravity otherwise (CalculiX: 9.81 m/s^2 along -Z, with `self_weight`), which is
right for a part standing the way it is drawn and wrong for one a simulation
found upside down, or accelerating -- where what it carries is its weight less
its mass times its acceleration, `g - a` (see `parse_gravity`). `cfd:` takes the
same two -- the walls the fluid
is held still against, and the force driving it in -- and `outlet:`, where it
leaves. `dynamic:` takes `fix:` alone: a natural frequency is a property of the
part and how it is held, not of what it carries. `thermal:` takes
`temperature:`, `heat:` and `convection:`.

The values are stored in one unit each, whatever unit they were written in:

* `load` values are **forces**, in newtons. A value may be a bare number or a
  string ending in a unit name (see `parse_force`), and a bare number is read as
  a *mass* in kilograms -- which is what a user writing "the shelf carries 5"
  means. A mass becomes a force by weighing it: `GRAVITY` newtons per kilogram.
  A force so stated is a magnitude, and an implementation applies it the way it
  always has (CalculiX along -Z, "where a weight goes"). A value may also be a
  **vector**, three of those, in the part's own frame -- `[0 N, -146 N, 12 N]`
  -- which is a force *with a direction*: what a simulation measured acting on
  the part, which is seldom straight down (see `parse_load`).
* `temperature` values are in **degrees Celsius**; a bare number is one, and
  "300 K" or "100 F" are converted (see `parse_temperature`).
* `heat` values are a **power**, in watts, put in through the whole of the
  port's surface (see `parse_power`).
* `convection` values are a **film coefficient**, in W/(m^2*K), against the
  ambient temperature the implementation is configured with (see
  `parse_film_coefficient`).

**What the answer has to be.** An implementation answers with **findings** --
what *it* thinks is wrong with the part, against thresholds of its own
(CalculiX's `safety_factor` and `max_displacement`) -- and, beside them, with
**measurements**: the numbers it worked out, by name (`MEASUREMENTS`). A
scenario that states `validation:` holds the part to a limit of its own instead:
a Python expression over those numbers, the one `qual: sim:` writes over a
simulation's (`partcad.validation` evaluates both), true when the part is what
it has to be. So the limit is the part's, beside the load it is for, and the
solver is neutral: it measures, and the part judges. A scenario with none
passes when there are no findings, as every scenario always has.

A scenario with a validation passes when the validation holds **and** the
implementation found nothing else (see `judge`). What it does not count against
the part is a finding made by one of the implementation's own thresholds, which
the validation replaces: such a finding names the parameter that decided it, as
`limit` (`{"message": "The part moves 0.6 mm ...", "limit":
"max_displacement"}`), and is reported as what the implementation had to say.
Every other finding still fails the scenario, because it says the numbers
cannot be trusted rather than that they are too high -- a port that reached no
material, a flow that did not settle -- and a limit held against numbers like
that holds nothing. An implementation that marks none of its findings is
judged by all of them.

The names a validation reads are PartCAD's, in PartCAD's units, so that an
expression written against one solver means the same against the next: `-i`
swaps the implementation and not the question (`MEASUREMENTS`). For `fea:`
those are `peak_von_mises` in MPa, `peak_displacement` in mm and `reaction` in N
-- N, mm and MPa being one consistent set, since a newton per square millimetre
is a megapascal; for `dynamic:`, `first_frequency` and `frequencies`, the
lowest few in ascending order, in Hz; for `thermal:`, `peak_temperature` and
`min_temperature` in degrees Celsius, the unit a part states a temperature in;
and for `cfd:`, `flow_rate`, `peak_speed`, `mean_speed`, `pressure_drop` and
`reynolds`, in the SI units every flow solver works in and every one of their
thresholds is written in. An implementation may measure more under names of its
own, which a validation reads the same way; and one that did not measure what an
expression reads fails that scenario saying so, rather than letting it pass
unjudged. A
validation is not part of the question the implementation is asked -- it is
never sent, and changes no cached answer -- so editing one judges the last solve
afresh without solving again.

**What a client shows of them.** The same numbers are the answer a reader came
for -- the peak stress, the natural frequencies, the temperature from coldest to
hottest -- so every client shows them as data, not as the sentence the
implementation logs about them (its `notes`, at INFO). `results` turns a run's
measurements into the rows they are shown in, a label and a value, a range or a
list of values, in a unit: `RESULT_RANGES` says which pairs read as one range,
`RESULT_COVERED_BY` which one another row already says, and `MEASUREMENT_LABELS`
what each of PartCAD's names is called. A measurement of the implementation's
own is shown too, under its name in words and in the unit it gives it in
`units` (`UNITS_KEY`). `Shape.analyze_async` answers with the rows, the IDE's
Analysis tabs draw them above the model, and `pc cae --json` prints them.

**Where the fluid is.** A `cfd:` scenario says so, as `domain:`: `self`, the
part itself -- a bore, a duct -- which is what a part's scenario that says
nothing means; `inside`, the cavity the solids enclose; or `around`, the world
around the object. An assembly is asked about a flow as a part is, since a fluid
meets it as one body, and has to say which of the last two: no assembly is the
fluid (`partcad_utils.cae_kinds` says what each analysis is asked of).

A direction, a gravity and a domain other than the part itself are things an
implementation has to *read*, and one that does not would apply the load straight
down, weigh the part under its own gravity or solve the flow through the solid,
and answer as if it had been asked. So an implementation says which of them it
reads, as `reads:` on its file type (`READS`), and an analysis that states one is
refused by one that does not say it reads it rather than answered wrongly (see
`unread_by`). It may also say what it measures, as `measures:`, and a criterion
that reads a name it does not is then refused before the solve rather than after
it (see `unmeasured_by`).

Beside its measurements an answer may say how good it is, as `quality`: how many
cells, how far the residual fell (`QUALITY`). A number of that kind decides
nothing by itself; a run whose numbers are not to be trusted says so in a
finding that names no `limit`.

Where a condition lands is a port, and a port is a coordinate frame -- and,
when its interface draws it with a sketch, a surface: the circle of a bore, the
outline of a mounting pad. The sketch travels with the port to the sandbox, where
it is imprinted on the part and turned into the faces the condition is applied
to (see `wrappers/cae_support.py`). A port with no sketch is applied to the face
it lies on, when it lies on one.

Nothing here imports a CAD library or touches a shape. It reads the
configuration, converts the units, and hands the result to an implementation that
runs in a sandbox like every other one. The one piece of geometry is the
answer's: a result drawn from a volume mesh keeps the volume, and is cut to a
section from it for the IDE's section sliders ('client_model_async') - by a
drawing process ('//builtin/render''s 'result_prepare.py'), without the solver,
and never in the daemon.
"""

from __future__ import annotations

import copy
import json
import math
import os
import platform
import re
import sys
import typing
import weakref
from typing import Any, Callable, Optional, Union, cast

from partcad_utils import cae_kinds, timeouts

from . import cae_derived, cae_flow, cae_remesh, process_crash
from . import validation as pc_validation

if typing.TYPE_CHECKING:
    from .context import Context
    from .output import Implementation
    from .scene import Scene
    from .shape import Shape

# The analyses. Each is a file type of the `cae:` section (so an implementation
# is declared exactly as an `export:` or `render:` one is), a section a part
# declares its boundary conditions in, and a `pc cae` subcommand.
FEA = "fea"
CFD = "cfd"
DYNAMIC = "dynamic"
THERMAL = "thermal"
MULTIBODY = "multibody"
WARPAGE = "warpage"
# In the order a reader meets them, which is the order the IDE lists them in.
# What there is, what each is asked of and who runs it by default is one table,
# which every end reads: 'partcad_utils.cae_kinds'.
ANALYSES = cae_kinds.NAMES

# What each analysis is called where there is room for words: in a report, a
# heading. The name above is what is typed; this is what is read -- and what
# the IDE calls it too (`analysisName` in ide/vscode/src/webview/messages.ts).
LABELS = {kind.name: kind.label for kind in cae_kinds.KINDS}

# Newtons per kilogram. The task this was written for names 9.8 rather than
# 9.80665; a fraction of a percent means nothing to a finding, and reproducing
# the number a user was told to expect means everything.
GRAVITY = 9.8

# The instance name that stands for "every instance of this interface". It
# cannot collide with a real one: PartCAD spells the unnamed instance of an
# interface as the empty string (see WithPorts.instantiate_interfaces), and every
# named one matches '^[a-zA-Z0-9_/.-]+$'.
EVERY_INSTANCE = "*"

# Unit names, lowercased and singular, longest match first when parsing. The
# task names 'nm' for force alongside the plain 'n'; both are newtons here.
_MASS_UNITS = {
    "mg": 1e-6,
    "g": 1e-3,
    "kg": 1.0,
    "ton": 1000.0,
    "tonne": 1000.0,
    "lb": 0.45359237,
    "pound": 0.45359237,
}
_FORCE_UNITS = {
    "n": 1.0,
    "nm": 1.0,
    "mn": 1e-3,
    "kn": 1e3,
    "newton": 1.0,
}

# Longest first, so that "5mg" is milligrams rather than 5 m of "g", and "5kn"
# is kilonewtons rather than an unparseable "5k" of newtons.
_UNIT_NAMES = sorted(set(_MASS_UNITS) | set(_FORCE_UNITS), key=len, reverse=True)

# What a number may look like in front of a unit: an ordinary decimal, with an
# optional sign and an optional exponent.
_NUMBER = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")


class CaeConfigError(ValueError):
    """A `fea:`/`cfd:` section, or one scenario of it, that cannot be made sense of.

    Carried rather than logged, because every caller has a different place to put
    it: `pc cae` prints it, `pc qual test` fails the part with it, and the IDE's FEA
    tab shows it where the results would have been. "It is malformed" is the
    answer the user asked for in each case, so it has to survive as a sentence.
    """


class NotRun(Exception):
    """There is no answer to show yet: a scenario was asked for what it last answered, and has not been run."""


class CaeFailed(Exception):
    """An analysis that was asked and produced no answer.

    Carries what `dysfunction_report()` writes, and is raised by
    `Shape.analyze_async()` around every way an implementation can fail to
    deliver -- no mesher, no solver, a sandbox that will not build, a crash. It
    exists so that the sentence is written once, where the implementation's name
    is known, rather than by each caller: `pc cae` prints it, `pc qual test` fails
    the part with it, and the IDE's tab shows it, and a user who saw one of
    those and then ran another must not be told two different things about the
    same machine.

    Not `CaeConfigError`, and the distinction is the action it asks for: that
    one means the part's own section is wrong and is fixed by editing it, this
    one means the part is fine and the machine or the plugin is not.
    """


def parse_force(value, what: str = "value") -> float:
    """One `load:` value, in newtons.

    Accepts a number or a string ending in a unit name. The unit is matched
    case-insensitively, with or without a space in front of it and with or
    without a plural "s": "5kg", "5 KG", "5 kgs" and "5 Kilograms"... well, not
    the last one -- the names are the ones in `_MASS_UNITS`/`_FORCE_UNITS`, plus
    a trailing "s".

    A value with no unit is a **mass in kilograms**, which is the documented
    default. Mass is converted to force by weighing it, so what comes back is
    always newtons, whichever way it was written.

    Raises:
        CaeConfigError: the value is neither a number nor a number and a unit.
    """
    if isinstance(value, bool):
        # bool is an int in Python, and "load: true" is not a load.
        raise CaeConfigError("%s is not a number: %r" % (what, value))
    if isinstance(value, (int, float)):
        # A bare number is a mass in kilograms.
        return float(value) * GRAVITY
    if not isinstance(value, str):
        raise CaeConfigError("%s is not a number: %r" % (what, value))

    text = value.strip()
    if not text:
        raise CaeConfigError("%s is empty" % what)

    lowered = text.lower()
    for unit in _UNIT_NAMES:
        for spelling in (unit + "s", unit):
            if not lowered.endswith(spelling):
                continue
            number = text[: len(text) - len(spelling)].strip()
            if not _NUMBER.match(number):
                # "moons" ends in "n" without being a number of newtons. Keep
                # looking: a shorter unit name may still make sense of it.
                continue
            amount = float(number)
            if unit in _FORCE_UNITS:
                return amount * _FORCE_UNITS[unit]
            return amount * _MASS_UNITS[unit] * GRAVITY

    if _NUMBER.match(text):
        return float(text) * GRAVITY

    raise CaeConfigError(
        "%s is not a force or a mass: %r. Write a number (kilograms), or a number and a unit (%s)"
        % (what, value, ", ".join(sorted(set(_MASS_UNITS) | set(_FORCE_UNITS))))
    )


def parse_load(value, what: str = "value"):
    """One `load:` value: a force in newtons, or a force vector in newtons.

    A number or a string is a magnitude (see `parse_force`) and comes back as a
    float. A list of three is a vector in the part's own frame -- each component
    a force or a mass exactly as a magnitude is, so `[0 N, 0 N, -49 N]` and
    `[0, 0, -5]` (five kilograms, weighed) are the same downward force -- and
    comes back as a list of three floats. A vector of nought pulls on nothing,
    and is refused, as a section naming a port it then does nothing to would be
    a condition doing nothing.

    Raises:
        CaeConfigError: neither a force nor three of them.
    """
    if not isinstance(value, (list, tuple)):
        return parse_force(value, what)
    if len(value) != 3:
        raise CaeConfigError(
            "%s is a list of %d, and a force with a direction is three: [x, y, z], in the part's own frame"
            % (what, len(value))
        )
    vector = [parse_force(component, "the %s of %s" % (axis, what)) for axis, component in zip("xyz", value)]
    if not any(vector):
        raise CaeConfigError("%s is a force of nought in every direction: %r" % (what, value))
    return vector


def magnitude(load) -> float:
    """The size of a `parse_load` value, in newtons: itself for a magnitude, the length of a vector.

    One that is another scenario's to say (`cae_from.From`) has none before that is asked, and is itself.
    """
    if isinstance(load, dict):
        return dict(load)  # pyright: ignore[reportReturnType]
    if isinstance(load, list):
        return sum(component * component for component in load) ** 0.5
    return float(load)


# The ways an acceleration's unit gets written. Accepted so that a value can say
# what it is; there is nothing to convert, since this is the only unit.
_ACCELERATION_UNITS = {
    "m/s2": 1.0,
    "m/s^2": 1.0,
    "m/s²": 1.0,
    "m/s/s": 1.0,
}


def parse_gravity(value, what: str = "'fea: gravity:'") -> list:
    """`gravity:` -- the acceleration of free fall the part is analysed in, m/s^2, in its own frame.

    Three numbers, each a number of m/s^2 or a string saying so ("9.81 m/s^2").
    What a simulation's reading gives as `g - a` at the part: the gravity of the
    scene, less the part's own acceleration, turned into the part's frame -- the
    weight a part held upside down hangs by, or a part swung round a corner is
    flung by. `[0, 0, 0]` is a part analysed weightless, which is a thing worth
    saying.

    Raises:
        CaeConfigError: not three accelerations.
    """
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise CaeConfigError(
            "%s is not an acceleration: %r. Write three numbers, m/s^2, in the part's own frame" % (what, value)
        )
    return [
        _number_and_unit(component, "the %s of %s" % (axis, what), _ACCELERATION_UNITS, None, "an acceleration")[0]
        for axis, component in zip("xyz", value)
    ]


# Where the fluid of a flow is ('cfd: <scenario>: domain:'): the solid itself, a
# bore or a duct; the cavity the solids enclose, closed at the ports the fluid
# passes; or the world around the object.
DOMAIN = "domain"
DOMAIN_SELF = "self"
DOMAIN_INSIDE = "inside"
DOMAIN_AROUND = "around"
DOMAINS = (DOMAIN_SELF, DOMAIN_INSIDE, DOMAIN_AROUND)


def parse_domain(value, what: str = "'cfd: domain:'") -> str:
    """`domain:` -- where the fluid is: one of `DOMAINS`.

    Raises:
        CaeConfigError: it is none of them.
    """
    if value not in DOMAINS:
        raise CaeConfigError("%s is not where a fluid can be: %r. It is %s" % (what, value, _listed(list(DOMAINS))))
    return value


# What the world around the object is: a scene, which is a world ('partcad.scene_world'),
# and a medium of the scenario's own over the scene's.
SCENE = "scene"
MEDIUM = "medium"


def parse_scene(value, what: str = "'cfd: scene:'") -> str:
    """`scene:` -- the world an object is asked in, by the name of a scene."""
    if not isinstance(value, str) or not value.strip():
        raise CaeConfigError("%s is the name of a scene, such as ':ground-air'; got %r" % (what, value))
    return value


def parse_medium(value, what: str = "'cfd: medium:'") -> dict:
    """`medium:` -- the fluid an object is in, stated as a scene states its own ('scene_world.medium_of')."""
    from . import scene_world

    try:
        # None is what it says of a declaration with no medium, and this one has it.
        return cast(dict, scene_world.medium_of({scene_world.MEDIUM_KEY: value}, what))
    except scene_world.WorldError as e:
        raise CaeConfigError(str(e)) from e


def _number_and_unit(value, what: str, units, default: Optional[str], kind: str):
    """A value as (number, unit), with `units` the spellings it may end in.

    The common half of every parser below. A bare number carries `default`; a
    string is a number followed by one of `units`, matched case-insensitively,
    longest first, with or without a space in front of it. What a string ends in
    that is not a unit is a sentence naming the field and what it takes, because
    that sentence is what `pc cae` prints and the IDE's tab shows.
    """
    if isinstance(value, bool):
        raise CaeConfigError("%s is not a number: %r" % (what, value))
    if isinstance(value, (int, float)):
        return float(value), default
    if not isinstance(value, str) or not value.strip():
        raise CaeConfigError("%s is not %s: %r" % (what, kind, value))

    text = value.strip()
    if _NUMBER.match(text):
        return float(text), default
    compact = text.lower().replace(" ", "")
    for unit in sorted(units, key=len, reverse=True):
        if compact.endswith(unit):
            number = compact[: len(compact) - len(unit)]
            if _NUMBER.match(number):
                return float(number), unit
    raise CaeConfigError(
        "%s is not %s: %r. Write a number, or a number and a unit (%s)" % (what, kind, value, ", ".join(sorted(units)))
    )


# Temperature units, as the offset and scale that make each one Celsius. Only
# these three: a Rankine or a Reaumur in a part file is far likelier to be a typo
# than a temperature.
_TEMPERATURE_UNITS = {
    "c": "c",
    "°c": "c",
    "degc": "c",
    "celsius": "c",
    "k": "k",
    "kelvin": "k",
    "f": "f",
    "°f": "f",
    "degf": "f",
    "fahrenheit": "f",
}

# The temperature below which nothing is: a held temperature under it is a typo
# (a kelvin written as Celsius), not a cryostat.
ABSOLUTE_ZERO = -273.15


def parse_temperature(value, what: str = "value") -> float:
    """One `temperature:` value, in degrees Celsius.

    A bare number is Celsius, because that is what a person writing "the
    heatsink is held at 40" means. "313 K" and "104 F" are converted. A value
    below absolute zero is refused rather than solved: it is always a kelvin
    figure written without its unit, or a sign that should not be there.
    """
    number, unit = _number_and_unit(value, what, _TEMPERATURE_UNITS, "c", "a temperature")
    kind = _TEMPERATURE_UNITS.get(unit, "c")
    if kind == "k":
        celsius = number + ABSOLUTE_ZERO
    elif kind == "f":
        celsius = (number - 32.0) * 5.0 / 9.0
    else:
        celsius = number
    if celsius < ABSOLUTE_ZERO:
        raise CaeConfigError("%s is below absolute zero: %r" % (what, value))
    return celsius


_POWER_UNITS = {
    "w": 1.0,
    "watt": 1.0,
    "watts": 1.0,
    "mw": 1e-3,
    "kw": 1e3,
}


def parse_power(value, what: str = "value") -> float:
    """One `heat:` value, in watts: the power put in through the port's surface.

    A power rather than a flux, for the reason `load:` is a force rather than a
    pressure: it is what a datasheet says about the thing at the port -- a chip
    dissipates 5 W, whatever the size of the pad it sits on. The implementation
    divides it by the area it lands on. A negative value is heat taken out,
    which is a thing a Peltier element does, so it is allowed.
    """
    number, unit = _number_and_unit(value, what, _POWER_UNITS, "w", "a power")
    return number * _POWER_UNITS.get(unit, 1.0)


# The ways a film coefficient's unit gets written. Accepted so that a value can
# say what it is; there is nothing to convert, since this is the only unit.
_FILM_UNITS = {
    "w/m2k": 1.0,
    "w/m^2k": 1.0,
    "w/m²k": 1.0,
    "w/(m2k)": 1.0,
    "w/(m2*k)": 1.0,
    "w/(m^2*k)": 1.0,
    "w/(m²·k)": 1.0,
    "w/m2/k": 1.0,
}


def parse_film_coefficient(value, what: str = "value") -> float:
    """One `convection:` value: a film coefficient, in W/(m^2*K).

    Roughly 5-25 for still air, 25-250 for moving air, hundreds to thousands
    for a liquid. A negative one would be a surface that heats up by being
    cooled, so it is refused.
    """
    number, _unit = _number_and_unit(value, what, _FILM_UNITS, None, "a film coefficient")
    if number < 0:
        raise CaeConfigError("%s is a negative film coefficient: %r" % (what, value))
    return number


def _instance_names(value, what: str) -> list[str]:
    """The instances a `fix:` entry names: a name, a list of them, or all."""
    if value is None:
        return [EVERY_INSTANCE]
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        for item in value:
            if not isinstance(item, str):
                raise CaeConfigError("%s names an instance that is not a name: %r" % (what, item))
        if not value:
            # Not the same as `None`. Writing nothing under an interface says
            # "all of it"; writing an empty list is naming the instances and
            # then naming none, which is what `load: {}` is already refused for.
            raise CaeConfigError("%s names no instance" % what)
        return list(value)
    raise CaeConfigError("%s is neither an interface instance nor a list of them: %r" % (what, value))


# The two shapes a boundary condition comes in. A *set* names where something is
# true -- held still, open to the outside -- and is a list or a map of instances.
# A *value* says how much of something lands there -- a force, a temperature --
# and is a map to a number or to a map of numbers per instance. Nothing else:
# every key any analysis takes is one of the two, which is what lets one parser,
# one matcher and one schema shape serve them all.
SET = None


class Role:
    """One key of an analysis section: its name, its shape, how it is read.

    Attributes:
        key: the key as a part writes it, `fix` or `temperature`.
        parse: None for a set; for a value, the function turning what was
            written into the stored unit (`parse_force`, `parse_temperature`).
        attribute: where `AnalysisConfig` keeps it, for the three keys that
            predate this table and are read by name -- `fixtures`, `loads`,
            `outlets`.
    """

    def __init__(self, key: str, parse: Optional[Callable] = SET, attribute: Optional[str] = None) -> None:
        """Describe one key; see the class docstring for the fields."""
        self.key = key
        self.parse = parse
        self.attribute = attribute or key

    @property
    def is_set(self) -> bool:
        """Whether the key names where (a set) rather than how much (a value)."""
        return self.parse is SET


_FIX = Role("fix", attribute="fixtures")
_LOAD = Role("load", parse_load, attribute="loads")
_OUTLET = Role("outlet", attribute="outlets")
# A rotor in a flow around the object, by the thrust it pushes the fluid with
# across the port's sketch, along its axis.
_DISK = Role(cae_flow.DISK, parse_force)
# How much comes in at an inlet, or how fast, where `load:` says what pushes it in.
_FLOW = Role(cae_flow.FLOW, cae_flow.parse_flow_rate)
_SPEED = Role(cae_flow.SPEED, cae_flow.parse_inlet_speed)

# Which keys each analysis reads, in the order a reader of an error meets them.
#
# `dynamic:` reads `fix:` and nothing else on purpose: a natural frequency is a
# property of the part and of how it is held. What it carries changes it too --
# a mass bolted on rings lower -- but `load:` is a force, and a force is not a
# mass to vibrate; a key for carried masses is a change of its own.
#
# `thermal:` shares no key with the others, because nothing in a heat problem is
# "held" or "pulled": a surface is held at a temperature, heated, or cooled.
#
# `warpage:` reads none: what a print goes through is its printer's settings
# ('manufacturing: fff:'), and nothing of it lands on a port.
ROLES = {
    FEA: (_FIX, _LOAD),
    CFD: (_FIX, _LOAD, _OUTLET, _DISK, _FLOW, _SPEED),
    DYNAMIC: (_FIX,),
    THERMAL: (
        Role("temperature", parse_temperature),
        Role("heat", parse_power),
        Role("convection", parse_film_coefficient),
    ),
    # What it is asked under is the scene it is placed in: 'partcad.simulation'.
    MULTIBODY: (),
    WARPAGE: (),
}


# The keys of an analysis section that name no interface, by analysis: what the
# whole part is analysed under rather than where something lands on it. Each is
# read by the function beside it. 'gravity:' is a stress analysis's: the weight
# a part carries of itself, which a natural frequency and a flow do not ask for
# and a temperature has nothing to do with. 'domain:' is a flow's: where the
# fluid is; and 'scene:' and 'medium:' are what the world around the object is,
# where that is where the fluid is; the rest are 'partcad.cae_flow''s.
SECTION_KEYS = {
    FEA: {"gravity": parse_gravity},
    CFD: {
        DOMAIN: parse_domain,
        SCENE: parse_scene,
        MEDIUM: parse_medium,
        cae_flow.OFFSET: cae_flow.parse_offset,
        cae_flow.STREAM: cae_flow.parse_stream,
        cae_flow.GROUND: cae_flow.parse_ground,
        cae_flow.REFERENCE: cae_flow.parse_reference,
    },
}

# What of a flow is about the world around the object alone, and in no request of another domain.
AROUND = (SCENE, cae_flow.OFFSET, MEDIUM, cae_flow.STREAM, cae_flow.GROUND, cae_flow.REFERENCE)

# Of those, the ones a section with one unnamed set of conditions never had:
# finding one among the keys of a section does not make it that older form, and
# a scenario may go on being called by it ('cfd: {low: ..., medium: ..., high: ...}').
_NAMED_ONLY = (*AROUND, cae_flow.DISK, cae_flow.FLOW, cae_flow.SPEED, timeouts.KEY)

# What an implementation may say it reads, as 'reads:' on its file type, beyond
# where each condition lands and how big it is -- which every implementation
# reads. Each is the request key it is handed under:
#
# * 'force' -- a load's direction: the boundary record of a port a vector
#   `load:` names carries the vector as 'force', in newtons and the part's frame,
#   beside the magnitude under 'load' an implementation has always read;
# * 'gravity' -- the request carries the section's `gravity:`;
# * 'domain.inside', 'domain.around' -- the request carries `domain`, and the
#   fluid is not the solid it is handed (see 'DOMAINS');
# * 'wind', 'profile', 'surface', 'ground' -- the request's 'world' may have a medium
#   that moves, one that is slower near the ground, a free surface and a floor (see
#   'scene_world.facts'), of an engine as of an analysis. A flow around an object is never refused for the first and the
#   last: a stream is what it is asked about, and a floor its scenario's to state;
# * 'sweep', 'ground.moving', 'disk' -- what a flow around an object may state
#   ('partcad.cae_flow'): several points, each asked on its own; a floor that goes
#   with the fluid, 'ground' in the request; and a rotor, 'disk' in the record of
#   its port;
# * 'flow' -- how much comes in at an inlet, or how fast: 'flow' in m^3/s and 'speed' in m/s in
#   the record of its port, both of whichever was stated;
# * 'surroundings' -- what else stands in the scene, as solids beside the object;
# * 'still' -- a stream whose speed is nought and that no rotor moves: a question
#   about what floats, and none about a flow;
# * 'mass' -- never what a scenario states: an implementation that lists it is
#   handed what the object weighs, 'mass' in kg, and where that is centred,
#   'center_of_mass' in mm in the scene, None where PartCAD does not know;
# * 'aero' -- a simulation with a force model
#   (docs/design/analysis-framework.md, section 7.4). Named here so that an
#   implementation can say it already; nothing states it yet.
#
# An implementation that does not list one is handed it all the same and would
# not know it was there, so an analysis that states it is refused by it rather
# than answered as if it had not (see 'unread_by').
READS = (
    "force",
    "gravity",
    "domain.inside",
    "domain.around",
    "sweep",
    "ground.moving",
    "disk",
    "flow",
    "surface",
    "wind",
    "profile",
    "ground",
    "surroundings",
    "still",
    "mass",
    "aero",
)


# The keys of a scenario that are about the scenario rather than where anything
# lands on the part: what it is, which requirement feature it demonstrates (see
# 'partcad.requirements'), who runs it, the parameters its implementation is
# handed beyond its configuration -- a finer mesh for this question alone, say --
# what the part is remade as before it is meshed (a remesh plugin, see
# 'partcad.cae_remesh') and what the answer has to be ('MEASUREMENTS'). None of
# them is sent to the implementation as a condition, and the last is not sent at
# all.
DESC = "desc"
FEATURE = "feature"
IMPLEMENTATION = "implementation"
PARAMS = "params"
# And how its result is drawn, for that scenario alone: '{<file type>: {...}}',
# a layer of 'pc cae render' (see 'partcad.record_render'). Read by nothing that
# runs the analysis, and in no key of it.
RENDER = "render"
REMESH = cae_remesh.REMESH
VALIDATION = "validation"
# How long its run may take, in seconds, where that is longer than anybody waits
# by default: what an assembly says of its building, and as there, whatever runs
# with '--fast-only' passes the scenario over. In no key of the run.
TIMEOUT = timeouts.KEY
SCENARIO_KEYS = (DESC, FEATURE, IMPLEMENTATION, PARAMS, RENDER, REMESH, TIMEOUT, VALIDATION)

# The ones 'warpage:' takes. What the answer has to be is the design's tolerance
# and is not said twice, and what is analysed is what the program lays, which
# there is nothing to remesh of.
WARPAGE_KEYS = (FEATURE, IMPLEMENTATION, PARAMS)

# What an implementation answers with beside 'findings': the numbers it worked
# out, by name.
MEASUREMENTS_KEY = "measurements"

# What a finding made by one of the implementation's own thresholds names: the
# parameter that decided it ('yield_strength', 'max_displacement',
# 'min_flow_rate'). A scenario that states a 'validation:' has replaced those
# thresholds with its own, so such a finding does not fail it (see 'judge').
LIMIT_KEY = "limit"

# The measurements PartCAD names, by analysis: name -> (unit, what it is). An
# implementation of the analysis reports each one it can, under this name and in
# this unit, so that a 'validation:' written against one solver reads the same
# number from the next. Each is one every implementation PartCAD's index lists
# for the analysis already works out, or can with a line of solver input: the
# set is what they have in common, not what any one of them could say.
#
# The units are the ones a reader of the analysis thinks in, and the ones its
# parameters are written in. A structural analysis is in the units PartCAD
# stores a part in -- a millimetre for a length, a newton for a force -- and a
# megapascal for a stress, which is a newton per square millimetre and so of
# the same set. A temperature is in degrees Celsius, as a part states one
# ('parse_temperature'). A flow is in SI, which every flow solver works in and
# every flow threshold ('max_velocity', 'min_flow_rate') is written in. An
# empty unit is a number without one. An implementation may report more under
# names of its own, which a validation reads the same way.
MEASUREMENTS = {
    FEA: {
        "peak_von_mises": ("MPa", "the highest von Mises stress anywhere in the part"),
        "peak_displacement": ("mm", "the furthest any point of the part moves"),
        "reaction": ("N", "the magnitude of the total force the fixtures hold the part with"),
    },
    DYNAMIC: {
        "first_frequency": ("Hz", "the lowest natural frequency of the part, held as it is"),
        "frequencies": ("Hz", "the natural frequencies it found, lowest first: as many as it was asked for"),
    },
    THERMAL: {
        "peak_temperature": ("C", "the highest temperature anywhere in the part"),
        "min_temperature": ("C", "the lowest temperature anywhere in the part"),
    },
    CFD: {
        "flow_rate": ("m^3/s", "the volume of fluid leaving through the outlets each second"),
        "peak_speed": ("m/s", "the highest speed of the fluid anywhere"),
        "mean_speed": ("m/s", "the flow rate over the outlets' area: the speed the fluid leaves at, on average"),
        "pressure_drop": ("Pa", "the static pressure the flow is driven across, from its inlets to its outlets"),
        "reynolds": ("", "the Reynolds number at the outlets: laminar below about 2300"),
    },
    # What a run reports is its states, 'before' and 'after', whose names are the
    # state's ('partcad.simulation.STATE') rather than one number each.
    MULTIBODY: {},
    WARPAGE: {
        "peak_deviation": ("mm", "the furthest any face or edge of the print ends up from the design's"),
        "peak_residual_stress": ("MPa", "the highest stress left in the print once it is off the bed; not judged"),
    },
}

# The same, of a flow around the object ('cfd: <scenario>: domain: around'): what is
# measured, and what PartCAD works out of it ('partcad.cae_derived'). Lists, in the
# order of its points, of a sweep.
MEASUREMENTS_AROUND = {
    "drag": ("N", "the force on it along the stream"),
    "lift": ("N", "the force on it across the stream, upright: the world's up for a level stream"),
    "side": ("N", "the force on it across the stream, level"),
    "force": ("N", "the force on it, in the scene's frame"),
    "moment": ("N*m", "the moment on it about its reference point, in the scene's frame"),
    "cd": ("", "its drag over the dynamic pressure and its reference area"),
    "cl": ("", "its lift over the same"),
    "cs": ("", "its side force over the same"),
    "cm": ("", "its pitching moment over the same and its reference length: more turns its nose up"),
    "drag_area": ("m^2", "its drag over the dynamic pressure: what a vehicle is compared by"),
    "frontal_area": ("m^2", "the area of its shadow along the stream"),
    "dynamic_pressure": (
        "Pa",
        "half the density times the square of the speed: what the coefficients are made with",
    ),
    "center_of_pressure": ("mm", "where the force acts, in the scene's frame"),
    "peak_pressure": ("Pa", "the highest pressure on it, over the stream's own"),
    "min_pressure": ("Pa", "the lowest pressure on it, over the stream's own"),
    "bodies": ("", "what each member of an assembly bears: its 'force' and its 'moment'"),
    "overturning_moment": ("N*m", "what the stream turns it over with, about the edge it goes over first"),
    "restoring_moment": ("N*m", "what its weight holds it down with, about the same edge"),
    "tipping_margin": ("", "the second over the first: it stands while this is over 1"),
    "tipping_speed": ("m/s", "the speed at which it tips over, its coefficients being the same at every speed"),
    "sliding_margin": ("", "what it grips the ground with over what pushes it along"),
    "sliding_speed": ("m/s", "the speed at which it slides"),
    "liftoff_margin": ("", "its weight over its lift"),
    "liftoff_speed": ("m/s", "the speed at which it lifts off"),
    "strouhal_frequency": ("Hz", "about how often it sheds vortices, as a bluff body does: a screening number"),
    "lift_slope": ("1/rad", "of a pitch sweep: how much its lift coefficient rises in a radian"),
    "cl_max": ("", "the most its lift coefficient comes to before it stalls"),
    "disk_loading": ("N/m^2", "the rotors' thrust over the area they sweep"),
    "induced_speed": ("m/s", "how much faster than the stream the fluid goes through the hardest pushing rotor"),
    "ideal_power": ("W", "what the rotors give the fluid: the least any blades could push it so hard with"),
    "rotor_power": ("W", "what the rotors take at their shafts, by the figure of merit that is stated"),
    "displacement": ("kg", "how much of the medium it is in the place of"),
    "draught": ("mm", "how deep its lowest point is under the surface, afloat"),
    "freeboard": ("mm", "how far the lowest of its deck's edge is over the surface, afloat"),
    "heel": ("degrees", "how far it leans about its length, afloat, from how it is drawn"),
    "trim": ("degrees", "how far its length is out of level, afloat, from how it is drawn"),
    "metacentric_height": ("mm", "how far over its centre of mass what it turns about is: it rights itself over 0"),
    "heel_angles": ("degrees", "the angles its righting arm is worked out at"),
    "gz": ("mm", "its righting arm at each of them: what its weight works at to turn it back"),
    "righting_range": ("degrees", "how far it can be heeled and still right itself"),
    "downflooding_angle": ("degrees", "how far it can be heeled before water comes in over its rim"),
    "downflooding_trim": ("degrees", "how far it can be trimmed before water comes in over its rim"),
    "net_buoyancy": ("N", "wholly under: what lifts it, less its weight"),
    "trim_moment": ("N*m", "wholly under: what turns it from how it is drawn"),
    "neutral_point": ("mm", "of a pitch sweep: where the lift's change acts, in the scene's frame"),
    "static_margin": ("", "of a pitch sweep: how far ahead of that its mass is centred, in reference lengths"),
    "peak_speed": ("m/s", "the highest speed of the fluid anywhere"),
    "reynolds": ("", "the Reynolds number over its reference length"),
}


def named_measurements(analysis: str, measurements=None) -> dict:
    """The measurements PartCAD names, as {name: (unit, what it is)}, of the question 'measurements' answer.

    A flow around an object is told from one through it by what it answers with:
    a force on the object, what its rotors do to the fluid, or how much of it is
    in the object's place.
    """
    if analysis == CFD and any(
        name in (measurements or {}) for name in ("force", "drag", "induced_speed", "displacement")
    ):
        return MEASUREMENTS_AROUND
    return MEASUREMENTS.get(analysis, {})


# What an implementation answers with beside 'measurements': the unit of each of
# its *own* measurements, by name ({"heat_input": "W"}). PartCAD's names are in
# PartCAD's units whatever this says -- that is the protocol, and what makes a
# 'validation:' read the same number from every solver -- so this is only ever
# read for a name 'MEASUREMENTS' does not give.
UNITS_KEY = "units"

# What an implementation answers with beside 'measurements' about how good they
# are: what says whether the numbers can be trusted, by PartCAD's names where
# there are any and by its own otherwise. Shown under the results, and decides
# nothing by itself.
QUALITY_KEY = "quality"
QUALITY = {
    "method": ("", "How it was worked out, in a word: 'screening' for a closed form"),
    "cells": ("", "How many cells the mesh has"),
    "cell_size": ("mm", "How big a cell may be at the object: thin parts of it have smaller ones"),
    "iterations": ("", "How many iterations the solver took"),
    "residual": ("", "What the largest residual came down to, as a fraction of where it began"),
    "blockage": ("%", "How much of the domain's cross-section everything standing in it takes up"),
    "force_drift": ("", "How far the force's mean still moved over the last iterations, as a fraction of it"),
    "force_swing": ("", "How far the force swung about that mean, as a fraction of it"),
    "y_plus": ("", "The distance of the first cell from the wall, in wall units"),
    "beyond_wall_function": ("%", "How much of its surface has a first cell too thick for the wall's own law"),
    "mesh_sensitivity": ("%", "How far the answer moved from the one a mesh twice as coarse gave"),
}

# The rows a run's 'quality' is shown as (see 'quality_rows').
QUALITY_ROWS_KEY = "quality_rows"

# Why PartCAD did not work out what it otherwise would, by the measurement's
# name: what a criterion that reads one is told, rather than that whoever ran it
# did not measure it (see 'cae_around').
NOT_KNOWN_KEY = "not_known"

# What a run's measurements are shown as, by every client: a list of rows, each a
# label and a value, a range or a list of values, in a unit (see 'results').
RESULTS_KEY = "results"

# What each measurement PartCAD names is called where it is shown: a few words a
# reader of the analysis says, where the name is what a validation writes.
MEASUREMENT_LABELS = {
    "peak_von_mises": "Peak von Mises stress",
    "peak_displacement": "Peak displacement",
    "reaction": "Reaction force",
    "first_frequency": "First natural frequency",
    "frequencies": "Natural frequencies",
    "peak_temperature": "Peak temperature",
    "min_temperature": "Lowest temperature",
    "flow_rate": "Flow rate",
    "peak_speed": "Peak speed",
    "mean_speed": "Mean speed",
    "pressure_drop": "Pressure drop",
    "reynolds": "Reynolds number",
    "cd": "Drag coefficient",
    "cl": "Lift coefficient",
    "cs": "Side force coefficient",
    "cm": "Pitching moment coefficient",
    "side": "Side force",
    "center_of_pressure": "Centre of pressure",
    "min_pressure": "Lowest pressure",
    "bodies": "Of each member",
    "strouhal_frequency": "Vortex shedding frequency",
    "liftoff_margin": "Lift-off margin",
    "liftoff_speed": "Lift-off speed",
    "drag": "Drag",
    "lift": "Lift",
    "force": "Force",
    "moment": "Moment",
    "drag_area": "Drag area",
    "frontal_area": "Frontal area",
    "dynamic_pressure": "Dynamic pressure",
    "peak_pressure": "Peak pressure",
    "overturning_moment": "Overturning moment",
    "restoring_moment": "Restoring moment",
    "tipping_margin": "Tipping margin",
    "tipping_speed": "Tipping speed",
    "sliding_margin": "Sliding margin",
    "sliding_speed": "Sliding speed",
    "lift_slope": "Lift slope",
    "cl_max": "Largest lift coefficient",
    "displacement": "Displacement",
    "draught": "Draught",
    "freeboard": "Freeboard",
    "heel": "Heel",
    "trim": "Trim",
    "metacentric_height": "Metacentric height",
    "heel_angles": "Heeled by",
    "gz": "Righting arm",
    "righting_range": "Rights itself from",
    "downflooding_angle": "Fills at a heel of",
    "downflooding_trim": "Fills at a trim of",
    "net_buoyancy": "Net buoyancy",
    "trim_moment": "Trim moment",
    "disk_loading": "Disk loading",
    "induced_speed": "Induced speed",
    "ideal_power": "Ideal power",
    "rotor_power": "Rotor power",
    "neutral_point": "Neutral point",
    "static_margin": "Static margin",
    "peak_deviation": "Peak deviation",
    "peak_residual_stress": "Peak residual stress",
}

# The pairs of measurements shown as one range, by analysis: (the row's name, its
# label, the low end, the high end, what it is). A part from 21 C to 85 C is one
# thing to read, not two numbers on two lines.
RESULT_RANGES = {
    THERMAL: (
        (
            "temperature",
            "Temperature",
            "min_temperature",
            "peak_temperature",
            "the lowest and the highest temperature anywhere in the part",
        ),
    ),
}

# The measurements that are several numbers of each member of an assembly, as
# {member: {column: [x, y, z]}}, and the columns: each named as the measurement of
# the whole object it is the member's part of, whose label and unit are its own.
MEMBER_COLUMNS = {"bodies": ("force", "moment")}

# A measurement left out of the rows when another is shown, because that one says
# it too: the first natural frequency is the first of the natural frequencies.
RESULT_COVERED_BY = {"first_frequency": "frequencies"}

# The name a section written the way it was before scenarios -- the conditions
# themselves, with no name over them -- is read under. What '-f' selects it by,
# and what a report calls it; its model keeps the file name it always had (see
# 'model_suffix').
LEGACY_SCENARIO = "default"

# What a scenario's name may be: the names 'qual: sim:' takes, which is what
# every other named section of 'partcad.yaml' takes too.
SCENARIO_NAME = re.compile(r"^[a-zA-Z0-9_/.-]+$")


def scenario_keys(analysis: str) -> tuple:
    """The keys of a scenario of 'analysis' that are about the scenario itself (see 'SCENARIO_KEYS')."""
    return WARPAGE_KEYS if analysis == WARPAGE else SCENARIO_KEYS


def section_keys(analysis: str) -> list:
    """Every key one scenario of 'analysis' takes, in the order an error lists them."""
    return [role.key for role in ROLES[analysis]] + list(SECTION_KEYS.get(analysis, {})) + list(scenario_keys(analysis))


def reserved_names() -> set:
    """What no scenario is called, because a section that has it is the older form, one unnamed set of conditions.

    Every key any analysis's scenario takes, not only one's own: 'outlet:' under
    'fea:' is a condition in the wrong analysis, which the unnamed form refuses
    as such, and not a scenario that happens to be called 'outlet'. But for the
    keys that form never had ('_NAMED_ONLY').
    """
    return {key for each in ANALYSES for key in section_keys(each)} - set(_NAMED_ONLY)


def declared_features(value) -> list:
    """The feature names a scenario's ``feature:`` gives, as a list.

    One name or several; anything else names none -- the reading
    'simulation.declared_features' gives a simulation's, for the same reason:
    whether each is a feature the part's requirements declare is
    'partcad.requirements' to say, since that is where the features are.
    """
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list):
        return [str(item) for item in value if isinstance(item, str) and item]
    return []


def _listed(items: list) -> str:
    """'a, b and c'."""
    return items[0] if len(items) == 1 else "%s and %s" % (", ".join(items[:-1]), items[-1])


class AnalysisConfig:
    """The boundary conditions one scenario of one analysis declares for a part.

    Every member is keyed by the interface type as the part spelled it -- short
    or fully qualified, exactly as `implements:` and `connect:` spell it -- and
    matched against a part's resolved interfaces by `assign_ports()`.

    Attributes:
        analysis: one of `ANALYSES`.
        name: the scenario's name, or None for a section read on its own (the
            form a section had before scenarios, and what a test hands this).
        label: what an error calls the section: `fea` alone, or `fea: loaded`
            for the scenario `loaded` of it, so that "'fea: loaded:' declares
            neither 'fix:' nor 'load:'" says which of a part's scenarios is
            wrong.
        conditions: key -> interface type -> the instances (a set) or
            instance -> value (a value), for every key `ROLES` gives this
            analysis, whether or not the part used it. The instance `"*"` is
            every instance of that interface.
        fixtures: `conditions["fix"]`: interface type -> the instances held
            still. Empty for an analysis that takes no `fix:`.
        loads: `conditions["load"]`: interface type -> instance -> newtons.
        outlets: `conditions["outlet"]`: the instances the fluid leaves through.
            `cfd:` only -- a stress analysis has nothing to let out.
        implementation: who runs this analysis, as `<package>:<file type>`, or
            None to leave it to the user configuration. A part that names one is
            saying "this is the solver I was written against", which is a
            property of the part rather than of the machine -- and it is what
            lets a package ship a working analysis without every user first
            pointing `caeFeaImplementation` at the right place.
        validation: what the answer has to be, as a Python expression over
            what the implementation measured -- or a list of them, or a map of
            names to them, each a criterion (see `partcad.validation`) -- or
            None to leave the verdict to its findings (see `judge`). Never part of `to_data()`: it is not
            sent to the implementation, so it is in no cached answer's key.
        remesh: what the part is remade as before it is meshed, a
            `cae_remesh.Remesh`, or None to mesh it as it is. Not part of
            `to_data()` either: what it changes is the shape the implementation
            is handed, which the cached answer is keyed on already.
    """

    def __init__(
        self, analysis: str, config: Optional[dict], name: Optional[str] = None, subject: str = cae_kinds.PART
    ) -> None:
        """Read one scenario, converting every value to its stored unit.

        `subject` is the kind of object it is of, which is what a `cfd:` that
        does not say where the fluid is turns on.

        Raises:
            CaeConfigError: the section is absent, is not a mapping, names a key
                this analysis does not read, declares none it does, or holds a
                value that is not what its key takes. Every one of those is a
                sentence rather than a code, because it is what `pc cae` prints
                and what the IDE's tab shows where the results would have been.
        """
        if analysis not in ROLES:
            raise CaeConfigError("Unknown analysis '%s'; PartCAD runs %s" % (analysis, ", ".join(ANALYSES)))
        self.analysis = analysis
        self.name = name
        self.label = analysis if name is None else "%s: %s" % (analysis, name)
        self.roles = ROLES[analysis]
        self.conditions: dict[str, dict] = {role.key: {} for role in self.roles}
        self.implementation: Optional[str] = None
        # The keys naming no interface this analysis takes, and what the part
        # said under each: 'gravity' -> [gx, gy, gz] for a stress analysis
        # that states one. Absent when it states none.
        self.section_keys = SECTION_KEYS.get(analysis, {})
        self.settings: dict = {}
        self.desc: Optional[str] = None
        self.features: list = []
        # Parameters handed to the implementation for this scenario, over what
        # its configuration says -- and under what a caller passes for one run.
        self.params: dict = {}
        self.validation: Union[str, list, dict, None] = None
        self.remesh: Optional[cae_remesh.Remesh] = None

        label = self.label
        if config is None and analysis == WARPAGE:
            # Nothing to say about it is an ordinary thing to say: the section
            # is there so that 'pc qual test' runs the check.
            config = {}
        if config is None:
            raise CaeConfigError("'%s:' is empty" % label)
        if not isinstance(config, dict):
            raise CaeConfigError("'%s:' is not a section: %r" % (label, config))

        # A key another analysis reads is refused here as firmly as a misspelt
        # one. `outlet:` on a stress analysis, or `fix:` on a heat one, would
        # read as a boundary condition and not be one.
        keys = section_keys(analysis)
        unknown = [key for key in config if key not in keys]
        if unknown and analysis == WARPAGE:
            raise CaeConfigError(
                "'%s:' does not take %s; it takes %s. What the part is printed at is its printer's, under "
                "'manufacturing: fff:'; what it is printed in is its material; and what it is held to is the "
                "tolerance of its design"
                % (
                    label,
                    ", ".join(sorted("'%s:'" % key for key in unknown)),
                    _listed(["'%s:'" % key for key in keys]),
                )
            )
        if unknown:
            raise CaeConfigError(
                "'%s:' does not take %s; it takes %s, and %s"
                % (
                    label,
                    ", ".join(sorted(str(key) for key in unknown)),
                    ", ".join("'%s:'" % key for key in [role.key for role in self.roles] + list(self.section_keys)),
                    ", ".join("'%s:'" % key for key in SCENARIO_KEYS),
                )
            )

        desc = config.get(DESC)
        self.desc = None if desc is None else str(desc)
        self.features = declared_features(config.get(FEATURE))
        params = config.get(PARAMS)
        if params is not None and not isinstance(params, dict):
            raise CaeConfigError("'%s: params:' is not a map of parameter names to values: %r" % (label, params))
        self.params = dict(params or {})
        self._parse_implementation(config.get("implementation"))
        self._parse_validation(config.get(VALIDATION))
        try:
            self.remesh = cae_remesh.parse(config.get(REMESH), "'%s: %s:'" % (label, REMESH))
        except cae_remesh.RemeshError as e:
            raise CaeConfigError(str(e)) from e
        for role in self.roles:
            if role.is_set:
                self._parse_set(role, config.get(role.key))
            else:
                self._parse_values(role, config.get(role.key))
        for key, parse in self.section_keys.items():
            if config.get(key) is not None:
                self.settings[key] = parse(config[key], "'%s: %s:'" % (label, key))

        if analysis == CFD:
            self._check_domain(subject)

        if self.roles and not any(self.conditions.values()) and self.domain != DOMAIN_AROUND:
            if analysis in (FEA, CFD):
                # The sentence these two always said, and that their tests and
                # the IDE's tab still look for.
                raise CaeConfigError("'%s:' declares neither 'fix:' nor 'load:'" % label)
            raise CaeConfigError(
                "'%s:' declares none of %s" % (label, ", ".join("'%s:'" % role.key for role in self.roles))
            )

    @property
    def gravity(self) -> Optional[list]:
        """The acceleration of free fall the part is analysed in, m/s^2 in its frame, or None for the implementation's."""
        return self.settings.get("gravity")

    @property
    def domain(self) -> Optional[str]:
        """Where the fluid of a flow is, one of 'DOMAINS'; None for an analysis of anything else."""
        return self.settings.get(DOMAIN, DOMAIN_SELF) if self.analysis == CFD else None

    def _check_domain(self, subject: str) -> None:
        """Refuse a flow whose fluid is not where the object could have it, and a condition of another domain's."""
        if subject != cae_kinds.PART and self.domain == DOMAIN_SELF:
            raise CaeConfigError(
                "'%s:' %s, and no assembly is the fluid itself: state 'domain: %s' for what flows through the cavity "
                "it encloses, or 'domain: %s' for the world around it"
                % (
                    self.label,
                    (
                        "states 'domain: %s'" % DOMAIN_SELF
                        if DOMAIN in self.settings
                        else "does not say where the fluid is"
                    ),
                    DOMAIN_INSIDE,
                    DOMAIN_AROUND,
                )
            )
        stated = [key for key, found in self.conditions.items() if found]
        through = [key for key in stated if key != cae_flow.DISK]
        if self.domain == DOMAIN_AROUND and through:
            raise CaeConfigError(
                "'%s:' does not take %s with 'domain: %s': nothing flows in or out through a port of the object"
                % (self.label, ", ".join("'%s:'" % key for key in through), DOMAIN_AROUND)
            )
        world = [key for key in (*AROUND, *stated) if key in self.settings or key == cae_flow.DISK]
        if world and self.domain != DOMAIN_AROUND:
            raise CaeConfigError(
                "'%s:' takes %s with 'domain: %s' alone: the fluid is %s, and no world around it is asked about"
                % (
                    self.label,
                    " and ".join("'%s:'" % key for key in world),
                    DOMAIN_AROUND,
                    "in the object" if self.domain == DOMAIN_INSIDE else "the object itself",
                )
            )
        self._check_inlets()
        if self.settings.get(DOMAIN) == DOMAIN_SELF:
            # What saying nothing means, and so the same question.
            del self.settings[DOMAIN]

    def _check_inlets(self) -> None:
        """Refuse an inlet that is driven twice: what pushes the fluid in and how much comes in are one another's answer."""
        driven: dict = {}
        for role in (_LOAD, _FLOW, _SPEED):
            for interface, instances in self.conditions[role.key].items():
                for instance in instances:
                    driven.setdefault((interface, instance), []).append("'%s:'" % role.key)
        for (interface, instance), by in list(driven.items()):
            if instance != EVERY_INSTANCE:
                # One that is said of every inlet of the interface is said of this one too.
                by = driven.get((interface, EVERY_INSTANCE), []) + by
            if len(by) > 1:
                raise CaeConfigError(
                    "'%s:' drives '%s'%s with %s: one of them is what it is asked with, and the other what comes of it"
                    % (
                        self.label,
                        interface,
                        "" if instance == EVERY_INSTANCE else ", '%s'," % instance,
                        " and ".join(by),
                    )
                )

    @property
    def stream(self) -> Optional[dict]:
        """The `stream:` of a flow around the object ('cae_flow.parse_stream'), or None where it states none."""
        return self.settings.get(cae_flow.STREAM)

    def points(self) -> list:
        """The points this is asked at, each as (its name, what it is, this at it): one with no name where nothing is swept."""
        found = cae_flow.points(self.stream)
        if found is None:
            return [(None, {}, self)]
        return [(cae_flow.point_name(point), point, self._at(point)) for point in found]

    def _at(self, point: dict) -> "AnalysisConfig":
        one = copy.copy(self)
        one.settings = {**self.settings, cae_flow.STREAM: cae_flow.at(self.stream or {}, point)}
        return one

    def world(self, ctx: Context, project_name: str, scene: Optional[Scene] = None) -> Optional[dict]:
        """The world a flow around an object is asked in, as 'scene_world.facts' says one; None where there is none to say.

        'scene' is the one this names, which its caller finds, and the
        scenario's own `medium:` - a reference of the object's package - is over
        the scene's. Handed as `request["world"]`, and so in the key of the run.

        Raises:
            CaeConfigError: there is nothing for the object to be in.
        """
        from . import scene_world

        if self.domain != DOMAIN_AROUND:
            return None
        try:
            world = dict(scene.world_facts(ctx) or {}) if scene is not None else {}
            stated = scene_world.medium_facts(ctx, project_name, self.settings, "'%s:'" % self.label)
        except scene_world.WorldError as e:
            raise CaeConfigError(str(e)) from e
        if stated is not None:
            world[scene_world.MEDIUM_KEY] = stated
        if scene_world.MEDIUM_KEY not in world:
            raise CaeConfigError(
                "'%s:' asks what flows around the object, and %s: name the fluid, as 'medium:', or a scene that is "
                "filled with one"
                % (
                    self.label,
                    (
                        "names no 'medium:' and no 'scene:'"
                        if scene is None
                        else "its scene '%s' is a vacuum" % self.settings[SCENE]
                    ),
                )
            )
        return world

    @property
    def directed(self) -> bool:
        """Whether any load is stated with a direction (a vector) rather than as a magnitude."""
        return any(isinstance(load, list) for values in self.loads.values() for load in values.values())

    def reads(self) -> set:
        """What of 'READS' an implementation has to read to answer this section as it was written."""
        needed = set()
        if self.directed:
            needed.add("force")
        if self.gravity is not None:
            needed.add("gravity")
        if self.domain not in (None, DOMAIN_SELF):
            needed.add("domain.%s" % self.domain)
        if cae_flow.swept(self.stream):
            needed.add("sweep")
        if self.settings.get(cae_flow.GROUND) == cae_flow.MOVING:
            needed.add("ground.moving")
        if self.conditions.get(cae_flow.DISK):
            needed.add("disk")
        elif cae_flow.still(self.stream):
            needed.add("still")
        if self.conditions.get(cae_flow.FLOW) or self.conditions.get(cae_flow.SPEED):
            needed.add("flow")
        return needed

    @property
    def fixtures(self) -> dict[str, list[str]]:
        """What is held still: interface type -> the instances held."""
        return self.conditions.get("fix", {})

    @property
    def loads(self) -> dict[str, dict[str, float]]:
        """What is pulled on: interface type -> instance -> newtons."""
        return self.conditions.get("load", {})

    @property
    def outlets(self) -> dict[str, list[str]]:
        """Where a fluid leaves: interface type -> the instances it leaves by."""
        return self.conditions.get("outlet", {})

    def _parse_implementation(self, implementation) -> None:
        """Read `implementation:`, which names who runs this analysis.

        Checked only for being a non-empty name here. Whether the package exists
        and declares that file type is `Shape._analysis_implementation()`'s
        question, asked where the packages are: this class deliberately imports
        nothing from `partcad`, which is what lets it be tested without a
        sandbox.
        """
        if implementation is None:
            return
        if not isinstance(implementation, str) or not implementation.strip():
            raise CaeConfigError(
                "'%s: implementation:' is not a '<package>:<file type>' name: %r" % (self.label, implementation)
            )
        self.implementation = implementation.strip()

    def _parse_validation(self, validation) -> None:
        """Read `validation:`, refusing one that is not a Python expression now rather than after the solve.

        One expression, a list of them or a map of names to them, each read as
        Python and not run: what it reads is known only once the implementation
        has measured it. A solve can take minutes, and an expression that does
        not compile is wrong whatever it measures. A `%...%` in one is worked
        out where the part's parameters are (`Shape.analyze_async`).
        """
        if validation is None:
            return
        _criteria, problem = pc_validation.parse(validation, "'%s: %s:'" % (self.label, VALIDATION))
        if problem:
            raise CaeConfigError(problem)
        self.validation = validation.strip() if isinstance(validation, str) else validation

    def _parse_set(self, role: Role, value) -> None:
        """Read a set -- `fix:`, `outlet:` -- which comes in three shapes that mean two things.

        A bare name and a list of them say "every instance of these interfaces";
        a mapping says which instances, and an entry with nothing under it means
        the whole of that interface again. All three normalize to the same
        `interface -> instances` mapping, so nothing downstream has to know
        which spelling the package used.

        `outlet:` is a set because an incompressible flow is posed by
        *differences* in pressure. `load:` says what drives the flow in; with
        nothing saying where it goes, the problem has no downstream reference
        and a solver answers it with a dead field or with a divergence -- which
        is what it did, and what that key was added for.
        """
        if value is None:
            return
        # What an error calls the key: 'fea: loaded: fix', the scenario's own.
        key = "%s: %s" % (self.label, role.key)
        found = self.conditions[role.key]
        if isinstance(value, str):
            # One interface type, held whole. The degenerate case of the list.
            found[value] = [EVERY_INSTANCE]
            return
        if isinstance(value, list):
            for entry in value:
                if not isinstance(entry, str):
                    raise CaeConfigError("'%s:' names an interface that is not a name: %r" % (key, entry))
                found[entry] = [EVERY_INSTANCE]
            return
        if isinstance(value, dict):
            for interface, instances in value.items():
                found[interface] = _instance_names(instances, "'%s: %s:'" % (key, interface))
            return
        raise CaeConfigError("'%s:' is neither a list of interfaces nor a map of them: %r" % (key, value))

    def _parse_values(self, role: Role, value) -> None:
        """Read a value -- `load:`, `temperature:` -- converting each to its stored unit.

        Flat (`hook: 5 kg`) applies to every instance of the interface; nested
        (`rail: {left: 30 N}`) names the instance. Unlike a set there is no list
        form -- a list of interfaces would say where without saying how much,
        which is not a boundary condition.
        """
        if value is None:
            return
        key = "%s: %s" % (self.label, role.key)
        if not isinstance(value, dict):
            raise CaeConfigError("'%s:' is not a map of interfaces to values: %r" % (key, value))
        found = self.conditions[role.key]
        from . import cae_from

        # Asked only of a value, which is what has a 'parse'.
        parse = role.parse
        assert parse is not None

        def read(each, what: str):
            """One value: a number in the role's unit, or another scenario's to say, which is asked as this one is run."""
            return cae_from.read(each, what) if cae_from.is_from(each) else parse(each, what)

        for interface, amount in value.items():
            if isinstance(amount, dict) and not cae_from.is_from(amount):
                # The nested form: one value per named instance.
                if not amount:
                    raise CaeConfigError("'%s: %s:' names no instance" % (key, interface))
                found[interface] = {
                    instance: read(each, "'%s: %s: %s:'" % (key, interface, instance))
                    for instance, each in amount.items()
                }
            else:
                found[interface] = {EVERY_INSTANCE: read(amount, "'%s: %s:'" % (key, interface))}

    @property
    def interfaces(self) -> list[str]:
        """Every interface type this analysis has something to say about."""
        names = []
        for role in self.roles:
            names.extend(name for name in self.conditions[role.key] if name not in names)
        return names

    def to_data(self) -> dict:
        """This configuration as the plain data an implementation is handed.

        `fix` and `load` are always there for the two analyses that have always
        sent them, empty or not, so an implementation written against them
        reads exactly what it always read. Every other key is there only when
        the part used it: an implementation that has never heard of outlets is
        handed the request it always was, and a part that names none is not told
        it has an empty one.
        """
        data: dict[str, Any] = {"analysis": self.analysis}
        for role in self.roles:
            found = self.conditions[role.key]
            if not found and not (self.analysis in (FEA, CFD) and role.key in ("fix", "load")):
                continue
            if role.is_set:
                data[role.key] = {name: list(instances) for name, instances in found.items()}
            elif role is _LOAD:
                # Magnitudes under 'load', which is what an implementation has
                # always read there; the directions, where the part states
                # them, under 'force' beside it ('READS').
                data[role.key] = {
                    name: {instance: magnitude(load) for instance, load in values.items()}
                    for name, values in found.items()
                }
                directed = {
                    name: {instance: list(load) for instance, load in values.items() if isinstance(load, list)}
                    for name, values in found.items()
                }
                directed = {name: values for name, values in directed.items() if values}
                if directed:
                    data["force"] = directed
            else:
                data[role.key] = {name: dict(values) for name, values in found.items()}
        for key, value in self.settings.items():
            data[key] = copy.deepcopy(value)
        if self.implementation is not None:
            # Carried so that `pc qual test`'s cache key changes when the part is
            # re-pointed at another solver: two solvers are two answers, and the
            # verdict on one must not be handed back for the other.
            data["implementation"] = self.implementation
        return data

    def __repr__(self) -> str:
        """The parsed conditions, with every value in the unit it became."""
        return "AnalysisConfig(%r, %s)" % (
            self.label,
            ", ".join("%s=%r" % (role.key, self.conditions[role.key]) for role in self.roles),
        )


class Scenario:
    """One named entry of a part's analysis section, before its conditions are read.

    What a listing needs -- the name, what it is, the requirement features it
    demonstrates, who it names to run it -- is read here and never raises, so
    that a part one of whose scenarios is malformed still lists all of them and
    the IDE can offer each. The conditions are read by `conditions()`, which
    does raise: a malformed scenario is a mistake its own run reports, and the
    others are run regardless (see `partcad.qual.basic.cae`).

    Attributes:
        analysis: one of `ANALYSES`.
        name: the scenario's name -- `LEGACY_SCENARIO` for a section written as
            one unnamed set of conditions.
        legacy: whether it is that unnamed set.
        config: what the part wrote under the name, as written.
        desc, features, implementation, params, remesh, validation: the keys
            of `SCENARIO_KEYS`, as far as they can be read without failing.
        implied: whether the part wrote no section at all, and this is what it
            is analysed as when it is asked for by name. `warpage:` only.
        subject: the kind of object it is of, a part unless it is said.
    """

    def __init__(
        self,
        analysis: str,
        name: str,
        config,
        legacy: bool = False,
        implied: bool = False,
        subject: str = cae_kinds.PART,
    ) -> None:
        """Hold one entry; see the class docstring for the fields."""
        self.implied = implied
        self.subject = subject
        self.analysis = analysis
        self.name = str(name)
        self.legacy = legacy
        self.config = config
        # Which answers of other scenarios its conditions are, once they were asked ('cae_from.resolved_async').
        self.made_of: list = []
        raw = config if isinstance(config, dict) else {}
        desc = raw.get(DESC)
        self.desc = None if desc is None else str(desc)
        self.features = declared_features(raw.get(FEATURE))
        implementation = raw.get(IMPLEMENTATION)
        self.implementation = (
            implementation.strip() if isinstance(implementation, str) and implementation.strip() else None
        )
        self.params = dict(cast(dict, raw.get(PARAMS))) if isinstance(raw.get(PARAMS), dict) else {}
        self.render = dict(cast(dict, raw.get(RENDER))) if isinstance(raw.get(RENDER), dict) else {}
        validation = raw.get(VALIDATION)
        # As declared: an expression, a list of them or a map of names to them.
        if isinstance(validation, str):
            validation = validation.strip()
        self.validation = validation if validation and isinstance(validation, (str, list, dict)) else None
        # None where it asks for none and where it cannot be read: the second
        # is the scenario's run to report ('conditions()').
        self.remesh = cae_remesh.lenient(raw.get(REMESH))
        # The one point of a sweep this stands for, by its name, or None for the scenario as it is ('at_points()').
        self.point: Optional[str] = None
        # Why its conditions could not be worked out over the object's parameters, for its own run to report.
        self.unworked: Optional[str] = None
        # How long its run is known to take, in seconds, or None: what '--fast-only' passes it over for.
        self.timeout = timeouts.seconds(raw.get(TIMEOUT))

    def at_points(self) -> "list[Scenario]":
        """This scenario once per point of its sweep, each standing for one ('point'); itself alone where it is none.

        What a picture or an export is made of: each point is a run of its own,
        with a record of its own (see `partcad.cae_around`). One whose
        conditions cannot be read is itself alone, for its own run to report.
        """
        try:
            names = [name for name, _point, _config in self.conditions().points() if name is not None]
        except CaeConfigError:
            names = []
        found = []
        for name in names:
            one = copy.copy(self)
            one.point = name
            found.append(one)
        return found or [self]

    def over_parameters(self, shape: Shape) -> None:
        """Work out the conditions said over the parameters of the object it is of (see `partcad.scenario_expressions`)."""
        from . import requirements, scenario_expressions

        self.config, self.unworked = scenario_expressions.worked_out(
            self.analysis, self.config, lambda: requirements.expression_values(shape)
        )

    @property
    def label(self) -> str:
        """What an error calls it: `fea: loaded`, or `fea` for the unnamed form."""
        return self.analysis if self.legacy else "%s: %s" % (self.analysis, self.name)

    @property
    def domain(self) -> Optional[str]:
        """Where the fluid of a flow is, as the scenario says it, valid or not; None for an analysis of anything else.

        What says which study it is of ('cae_kinds.study_of'), before anything is made of its conditions.
        """
        if self.analysis != CFD:
            return None
        said = self.config.get(DOMAIN) if isinstance(self.config, dict) else None
        return said if isinstance(said, str) else DOMAIN_SELF

    @property
    def said(self) -> str:
        """What a sentence calls it: `Static FEA scenario 'loaded'`, `External CFD scenario 'gale'`."""
        return "%s scenario '%s'" % (cae_kinds.title(self.analysis, self.domain), self.name)

    @property
    def title(self) -> str:
        """What a report heads it with: `FEA 'loaded'`, or `FEA` for the unnamed form; and the point of a sweep."""
        named = self.analysis.upper() if self.legacy else "%s '%s'" % (self.analysis.upper(), self.name)
        return "%s at %s" % (named, self.point) if self.point else named

    def conditions(self) -> AnalysisConfig:
        """The boundary conditions it declares, in their stored units.

        Raises:
            CaeConfigError: they cannot be made sense of; the sentence names the
                scenario.
        """
        if self.unworked:
            raise CaeConfigError("'%s:' %s" % (self.label, self.unworked))
        return AnalysisConfig(self.analysis, self.config, name=None if self.legacy else self.name, subject=self.subject)

    def to_dict(self) -> dict:
        """What a listing says about it: 'cae.list', which the IDE's analysis tabs are drawn from."""
        return {
            "name": self.name,
            "desc": self.desc,
            "implementation": self.implementation,
            "features": list(self.features),
            "legacy": self.legacy,
            "implied": self.implied,
            # One text whatever its form: what a client shows is a string.
            "validation": pc_validation.text_of(self.validation),
            # Its full name, parameters and all, which is what the IDE's
            # "Remeshed with" offers and what 'pc cae --remesh' takes.
            REMESH: self.remesh.name if self.remesh is not None else None,
            # Where the fluid is, which says which of the CFD tab's two it is listed on; None for the rest.
            DOMAIN: self.domain,
        }

    def __repr__(self) -> str:
        return "<%s scenario %s>" % (self.analysis, self.name)


def _refuse_subject(analysis: str, subject: str) -> None:
    """Raise 'CaeConfigError' where an object of the kind 'subject' is not asked 'analysis'."""
    if not cae_kinds.takes(analysis, subject):
        raise CaeConfigError(
            "'%s:' is declared by %s, not by %s: %s"
            % (
                analysis,
                cae_kinds.subjects_text(analysis),
                cae_kinds.noun(subject),
                cae_kinds.not_asked_of(analysis, subject),
            )
        )


def declared(analysis: str, section, subject: str = cae_kinds.PART) -> list:
    """The scenarios one analysis section declares, in the order it declares them; 'subject' is the kind of object it is of.

    A mapping of names to scenarios, which is what 'qual: sim:' is and what every
    other named section of 'partcad.yaml' is. A section whose keys are the
    conditions themselves -- 'fix:', 'load:', and the rest of 'section_keys' --
    is the form a section had before it had scenarios, and is read as one,
    named `LEGACY_SCENARIO`; telling the two apart is unambiguous because a
    scenario may not be named after a key a scenario of any analysis takes. That form is
    deprecated, and said to be once per object (see 'of_shape').

    Raises:
        CaeConfigError: an object of that kind is not asked this (see
            'partcad_utils.cae_kinds'); or the section is empty or is not a
            mapping, or mixes the two forms -- a condition beside a named scenario, which is a
            scenario's conditions written one level too high, or a name written
            one level too low -- or names two scenarios whose models would be
            one file ('arm/held' and 'arm_held'; 'Loaded' and 'loaded', where a
            filesystem ignores case).
    """
    if analysis not in ANALYSES:
        raise CaeConfigError("Unknown analysis '%s'; PartCAD runs %s" % (analysis, ", ".join(ANALYSES)))
    _refuse_subject(analysis, subject)
    if analysis == MULTIBODY:
        from . import simulation

        return simulation.declared({MULTIBODY: section}, subject)
    if analysis == WARPAGE:
        # One of it, whatever it says: a part is printed one way, and a part
        # printed another way is another part.
        return [Scenario(analysis, LEGACY_SCENARIO, {} if section is None else section, legacy=True)]
    if section is None:
        raise CaeConfigError("'%s:' is empty" % analysis)
    if not isinstance(section, dict):
        raise CaeConfigError(
            "'%s:' is not a map of scenario names to their boundary conditions: %r" % (analysis, section)
        )
    if not section:
        raise CaeConfigError("'%s:' declares no scenario" % analysis)

    keys = reserved_names()
    conditions = [key for key in section if key in keys]
    if conditions:
        names = [key for key in section if key not in keys]
        if names:
            raise CaeConfigError(
                "'%s:' mixes boundary conditions (%s) with scenarios (%s): every scenario goes under a name of "
                "its own, as '%s: {<name>: {%s: ...}}'"
                % (
                    analysis,
                    ", ".join("'%s:'" % key for key in conditions),
                    ", ".join(str(name) for name in names),
                    analysis,
                    conditions[0],
                )
            )
        return [Scenario(analysis, LEGACY_SCENARIO, section, legacy=True, subject=subject)]

    scenarios = []
    # Which scenario each model file belongs to, by its name as a filesystem
    # that ignores case sees it: two scenarios writing one file would each
    # overwrite the other's model, and be handed back each other's answer.
    models = {}
    for name, config in section.items():
        if not SCENARIO_NAME.match(str(name)):
            raise CaeConfigError(
                "'%s:' names a scenario '%s', and a scenario's name is letters, digits and '_', '.', '-', '/'"
                % (analysis, name)
            )
        scenario = Scenario(analysis, name, config, subject=subject)
        model = model_suffix(analysis, scenario).lower()
        if model in models:
            raise CaeConfigError(
                "'%s:' names the scenarios '%s' and '%s', whose models would be one file ('<part>%s.<extension>'): "
                "rename one" % (analysis, models[model], name, model_suffix(analysis, scenario))
            )
        models[model] = name
        scenarios.append(scenario)
    return scenarios


# The objects whose unnamed section has been said to be deprecated, by
# (object, analysis): once a process, rather than on every listing, test and
# run that reads it.
_warned_legacy: set = set()


def of_shape(shape: Shape, analysis: str) -> list:
    """The scenarios a shape declares for an analysis: none when it declares no section.

    No section is the ordinary case and not an error -- most parts are never
    analysed. A section that is there but cannot be read raises
    `CaeConfigError`, because that is a mistake the user wants to hear about.
    Read through 'get_final_config()' where the shape has one, so that an alias
    answers for what it restates.

    `warpage` is the exception to all of it: a part printed on a filament
    printer has one without saying so, and any other part that says so is
    refused (see `partcad.warpage.of_shape`). A section on an object its kind
    of analysis is not asked of - `fea:` on an assembly - raises too.
    """
    if analysis not in ANALYSES:
        raise CaeConfigError("Unknown analysis '%s'; PartCAD runs %s" % (analysis, ", ".join(ANALYSES)))
    get_final_config = getattr(shape, "get_final_config", None)
    config = get_final_config() if callable(get_final_config) else getattr(shape, "config", None)
    if analysis == WARPAGE:
        from . import warpage

        return warpage.of_shape(shape, config)
    if analysis == MULTIBODY:
        from . import simulation

        scenarios = simulation.of_shape(shape)
        if scenarios:
            _refuse_subject(analysis, getattr(shape, "kind", None) or cae_kinds.PART)
        return scenarios
    if not isinstance(config, dict) or analysis not in config:
        return []
    where = "%s:%s" % (getattr(shape, "project_name", ""), getattr(shape, "name", ""))
    # What says no kind is a part: only an object of another kind is refused.
    scenarios = declared(analysis, config[analysis], getattr(shape, "kind", None) or cae_kinds.PART)
    for scenario in scenarios:
        scenario.over_parameters(shape)
    if scenarios and scenarios[0].legacy and (where, analysis) not in _warned_legacy:
        _warned_legacy.add((where, analysis))
        from . import logging as pc_logging

        pc_logging.warning(
            "%s: '%s:' is one unnamed set of boundary conditions, which is deprecated: put it under a name of "
            "its own, as '%s: {<name>: {...}}'. Until then it is the scenario '%s'"
            % (where, analysis, analysis, LEGACY_SCENARIO)
        )
    return scenarios


def choose(scenarios: list, name: Optional[str], what: str, analysis: str) -> Scenario:
    """The one scenario to run: the one named, or the only one there is.

    Raises:
        CaeConfigError: 'name' names none of them, or none was named and there
            is more than one -- which one is meant is the caller's to say, and
            saying it is '-f'.
    """
    if name is not None:
        for scenario in scenarios:
            if scenario.name == name:
                return scenario
        raise CaeConfigError(
            "%s declares no %s scenario '%s'. It declares: %s"
            % (what, analysis.upper(), name, ", ".join(scenario.name for scenario in scenarios) or "none")
        )
    if len(scenarios) == 1:
        return scenarios[0]
    raise CaeConfigError(
        "%s declares %d %s scenarios (%s): name the one to run"
        % (what, len(scenarios), analysis.upper(), ", ".join(scenario.name for scenario in scenarios))
    )


def config_of(shape: Shape, analysis: str, scenario: Optional[str] = None) -> Optional[AnalysisConfig]:
    """The boundary conditions of one scenario a shape declares for an analysis, or None.

    None means the shape said nothing at all. The scenario is the one named, or
    the only one; see 'choose'. A shape that declared the section but got it
    wrong raises `CaeConfigError`.
    """
    scenarios = of_shape(shape, analysis)
    if not scenarios:
        return None
    what = "%s:%s" % (getattr(shape, "project_name", ""), getattr(shape, "name", ""))
    return choose(scenarios, scenario, what, analysis).conditions()


def model_suffix(analysis: str, scenario: Optional[Scenario]) -> str:
    """What goes between a part's name and its model's extension: `.fea.loaded`.

    The analysis, because a part has a result per analysis, and the scenario,
    because it has one per scenario too -- a model named after the analysis
    alone would be overwritten by every scenario run after it, and handed back
    as the answer to the wrong one. The unnamed form keeps the name it always
    had, `.fea`, which is what a package that has not moved its conditions under
    a name has in its '.gitignore'. A '/' in a name would put the file in a
    directory of its own, so it is spelt '_' here.
    """
    if scenario is None:
        return "." + analysis
    named = "" if scenario.legacy else "." + re.sub(r"[^A-Za-z0-9_.-]", "_", scenario.name)
    return ".%s%s%s" % (analysis, named, point_suffix(scenario.point))


def point_suffix(point: Optional[str]) -> str:
    """What a point of a sweep adds to the name of what is written of it: `.yaw_45`; nothing for no point."""
    return "." + re.sub(r"[^A-Za-z0-9_.-]+", "_", point) if point else ""


def _matches(record_interface: Optional[str], declared_name: str) -> bool:
    """Whether a port's interface is the one a boundary condition names.

    A part names an interface the way it names one everywhere else: short for one
    of its own package's, qualified for anyone else's. The resolved records carry
    the qualified name and the short one beside it, so both spellings are
    accepted -- and a qualified declaration is never satisfied by a same-named
    interface of another package.
    """
    if record_interface is None:
        return False
    if record_interface == declared_name:
        return True
    if ":" in declared_name:
        return False
    return record_interface.rsplit(":", 1)[-1] == declared_name


# Why a condition's interface matched no port: the object has none of it.
NOT_IMPLEMENTED = "this object does not implement it"


def assign_ports(config: AnalysisConfig, records: list) -> tuple[list, list[str]]:
    """Attach the boundary conditions to the ports they name.

    `records` is what `render_overlay.collect_async()` produces: one entry per
    port of the shape, carrying the interface it belongs to, the instance, where
    it is, and the sketch it is drawn with if it has one. Each record that a
    condition names comes back with that condition on it, under the condition's
    own key: `True` for a set (`fix`, `outlet`), the value in its stored unit
    for a value (`load` in newtons, `temperature` in Celsius, ...). The ones
    nothing names are left out, because an implementation is being told where
    to hold the part and where to pull it, not what the part's other ports are.

    A name under an interface is an instance of it, or one of its *ports*: the
    one a connection names with
    `withPort:`/`toPort:`. That is how one tooth of a gear is named, whose
    twenty-eight teeth are the ports of one instance of one interface, and one
    hole of a four-hole pattern. An instance's own value wins over the
    interface-wide one, and a port's over its instance's.

    A value written for every instance of an interface is applied to every
    instance of it -- **not** divided between them. "This interface carries 5 kg"
    reads as each of them carrying it, which is the conservative reading and the
    one a user checking a bracket wants; "this pad dissipates 2 W" likewise.

    Returns the assigned records and the declarations nothing matched, as
    `(name, reason)` pairs. The reason matters: an interface the part does not
    implement at all and an interface whose *named instance* does not exist are
    both silent no-ops, and reporting the first for the second hides a misspelt
    instance name behind a sentence saying the interface is missing. Either way
    it is a boundary condition doing nothing, which is worth a warning every
    time -- a solver told to hold nothing still answers with nonsense rather
    than with an error.
    """
    assigned = []
    # What actually landed somewhere, as (key, interface, the *instance the
    # declaration named*). Per instance and not merely per interface: a `fix:`
    # naming two bolts of which the object has one would otherwise count as
    # satisfied by the one, and the other would go unheld with nothing said --
    # which a solver answers with a plausible number rather than an error.
    matched: set[tuple[str, str, str]] = set()
    # Which declared interfaces exist on the object at all, whatever instance
    # they carry. What tells "not implemented" from "no such instance".
    interfaces_seen: set[str] = set()

    for record in records:
        interface = record.get("interface")
        instance = record.get("instance") or ""
        # A name under the interface may also be one of its ports.
        port = record.get("port")
        entry = None

        for name in config.interfaces:
            if _matches(interface, name):
                interfaces_seen.add(name)

        for role in config.roles:
            for name, declared in config.conditions[role.key].items():
                if not _matches(interface, name):
                    continue
                if role.is_set:
                    # Both spellings are recorded when both apply, because both
                    # are declarations a user could have got wrong on their own.
                    named = [one for one in (EVERY_INSTANCE, instance, port) if one is not None and one in declared]
                    if not named:
                        continue
                    matched.update((role.key, name, one) for one in named)
                    entry = entry or dict(record)
                    entry[role.key] = True
                else:
                    # The instance's own value wins over the interface-wide one,
                    # so it is the one that counts as used.
                    one = port if port is not None and port in declared else instance
                    one = one if one in declared else EVERY_INSTANCE
                    amount = declared.get(one)
                    if amount is None:
                        continue
                    matched.add((role.key, name, one))
                    entry = entry or dict(record)
                    if role is _LOAD and isinstance(amount, list):
                        # The magnitude where an implementation has always
                        # read it, and the direction beside it ('READS').
                        entry[role.key] = magnitude(amount)
                        entry["force"] = list(amount)
                    else:
                        entry[role.key] = amount

        if entry is not None:
            if config.analysis in (FEA, CFD):
                # What a record handed to a stress or a flow implementation has
                # always carried, so one written before the others existed reads
                # it exactly as it did.
                entry.setdefault("fix", False)
                entry.setdefault("load", 0.0)
                # Only where the part has outlets at all, so that a record
                # handed to an implementation that has never heard of them
                # looks exactly as it always did.
                if config.outlets:
                    entry.setdefault("outlet", False)
            else:
                # The newer analyses are told about every key they read, set or
                # not, so an implementation reads `record["heat"]` rather than
                # guessing whether an absent key means zero.
                for role in config.roles:
                    entry.setdefault(role.key, False if role.is_set else None)
            assigned.append(entry)

    unmatched = []
    for role in config.roles:
        for name, wanted in config.conditions[role.key].items():
            # A set holds a list of instance names and a value a map of them to
            # amounts; iterating either yields the names, which is all this
            # needs.
            missing = [one for one in wanted if (role.key, name, one) not in matched]
            if not missing:
                continue
            if name not in interfaces_seen:
                unmatched.append((name, NOT_IMPLEMENTED))
                continue
            named = ", ".join(sorted(str(one) for one in missing if one != EVERY_INSTANCE))
            unmatched.append((name, "no instance or port named %s" % named if named else "it names no instance of it"))
    return assigned, unmatched


def unread_by(config: AnalysisConfig, reads, implementation: str, also=()) -> Optional[str]:
    """Why 'implementation' cannot answer 'config' as written, or None when it can.

    'reads' is what the implementation's file type says it reads ('reads:',
    see 'READS'). A load stated with a direction, or a gravity, handed to one
    that does not read it is applied straight down, or under the
    implementation's own gravity, and answered as if nothing had been said --
    so it is refused, saying what to do about it, rather than answered.
    """
    missing = sorted((config.reads() | set(also)) - set(reads or ()))
    if not missing:
        return None
    # What each one is, what an implementation that does not read it does
    # instead, and what to write instead of it.
    said = {
        "force": ("a load with a direction", "every load pulled straight down", "the loads as magnitudes"),
        "gravity": ("'gravity:'", "the part stood as it is drawn", "no 'gravity:'"),
        "domain.inside": ("'domain: inside'", "the solid were the fluid", "the part that is the fluid instead"),
        "domain.around": ("'domain: around'", "the solid were the fluid", "a flow it reads"),
        "sweep": ("a sweep, a list in 'stream:'", "one value had been asked for", "one value of each"),
        "ground.moving": ("'ground: moving'", "the floor stood still", "'ground: fixed'"),
        "disk": ("'disk:'", "no rotor turned", "no 'disk:'"),
        "flow": ("how much comes in at an inlet", "nothing came in", "a 'load:' that drives it in"),
        "profile": (
            "a wind that is slower near the ground ('medium: profile')",
            "it blew at one speed at every height",
            "a medium with no 'profile'",
        ),
        "still": (
            "a fluid that stands still ('speed: 0') with no rotor in it",
            "there were a flow",
            "a 'speed:', or a 'disk:' that hovers in it",
        ),
        "surroundings": ("a scene with more in it than the object", "it stood alone", "a scene that holds it alone"),
    }
    return (
        "'%s:' states %s, and %s does not read %s (its 'reads:' lists %s): it would answer as if %s. "
        "Name an implementation that reads %s, or state %s"
        % (
            config.label,
            " and ".join(said[key][0] for key in missing),
            implementation,
            "it" if len(missing) == 1 else "them",
            ", ".join("'%s'" % key for key in sorted(reads or ())) or "nothing",
            " and ".join(said[key][1] for key in missing),
            " and ".join("'%s'" % key for key in missing),
            " and ".join(said[key][2] for key in missing),
        )
    )


def measures_of(declared_) -> Optional[dict]:
    """What an implementation says it measures (`measures:`), as {name: (unit, what it is)}; None where it says nothing.

    A list names them; a map may say each one's `unit:` and `desc:`, which a
    name PartCAD gives (`MEASUREMENTS`) has already.
    """
    if isinstance(declared_, str):
        declared_ = [declared_]
    if isinstance(declared_, (list, tuple)):
        return {str(name): ("", "") for name in declared_}
    if not isinstance(declared_, dict):
        return None
    found = {}
    for name, said in declared_.items():
        said = said if isinstance(said, dict) else {}
        found[str(name)] = (str(said.get("unit") or ""), str(said.get("desc") or ""))
    return found


def unmeasured_by(config: AnalysisConfig, measures: Optional[dict], known, implementation: str) -> Optional[str]:
    """Why 'implementation' cannot answer the criteria of 'config', or None when it can or does not say what it measures.

    'measures' is what it says it measures ('measures_of') and 'known' the names
    a criterion reads of the part itself ('partcad.subject_facts.FACTS'). Asked
    before the solve: a criterion over a name nothing will give fails after one
    too, minutes later. What is read out of `measurements` by a name is not
    known here, and is left to be found out.
    """
    if config.validation is None or not measures:
        return None
    names = {MEASUREMENTS_KEY, *known, *measures}
    missing = sorted(pc_validation.free_names(config.validation) - names)
    if not missing:
        return None
    return "'%s: %s:' reads %s, which %s does not measure: it measures %s. Name an implementation that does" % (
        config.label,
        VALIDATION,
        " and ".join("'%s'" % name for name in missing),
        implementation,
        ", ".join(sorted(measures)),
    )


def normalize_quality(quality) -> dict:
    """What an implementation said of how good its answer is: names to a number or a word, or nothing."""
    if not isinstance(quality, dict):
        return {}
    return {str(name): value for name, value in quality.items() if _number(value) or isinstance(value, str)}


def quality_rows(quality: Optional[dict]) -> list:
    """A run's 'quality' as the rows a client shows it in, as 'results' gives the measurements': PartCAD's names first."""
    quality = quality or {}
    names = [name for name in QUALITY if name in quality] + [name for name in quality if name not in QUALITY]
    rows = []
    for name in names:
        unit, desc = QUALITY.get(name, ("", ""))
        row = {"name": name, "label": _label(name), "unit": unit, "value": quality[name], "of": [name]}
        if desc:
            row["desc"] = desc
        rows.append(row)
    return rows


def normalize_findings(findings) -> list[dict]:
    """What an implementation reported, as the JSON array the protocol promises.

    An implementation may report a list of strings, a list of objects, or
    nothing. Everything becomes a list of objects carrying at least a `message`,
    because that is what `pc cae` prints, what `pc qual test` fails on and what the
    IDE lists under the model -- and a reader of any of the three should not have
    to know which shape the implementation happened to choose.
    """
    if not findings:
        return []
    if isinstance(findings, dict):
        findings = [findings]
    if not isinstance(findings, list):
        return [{"message": str(findings)}]

    normalized = []
    for finding in findings:
        if isinstance(finding, dict):
            entry = dict(finding)
            if "message" not in entry:
                # Whatever it called the text, so that a finding is never a row
                # of blanks with the detail hidden in a key nobody prints.
                for key in ("text", "description", "desc", "title", "summary"):
                    if key in entry:
                        entry["message"] = str(entry[key])
                        break
                else:
                    entry["message"] = str(finding)
            normalized.append(entry)
        else:
            normalized.append({"message": str(finding)})
    return normalized


def normalize_measurements(measurements) -> dict:
    """What an implementation measured, as the mapping of names to values the protocol promises.

    Anything but a mapping is nothing measured: an implementation written before
    there were measurements answers with none, and one answering with something
    else has said nothing a validation could read. Names are strings; values are
    as the implementation gave them -- a number, in its unit, for every name
    `MEASUREMENTS` gives, and whatever it likes for names of its own.
    """
    if not isinstance(measurements, dict):
        return {}
    return {str(name): value for name, value in measurements.items()}


def normalize_units(units) -> dict:
    """The units an implementation gave its own measurements, as names to unit names; anything else is none given."""
    if not isinstance(units, dict):
        return {}
    return {str(name): str(unit) for name, unit in units.items() if unit is not None}


def _label(name: str) -> str:
    """What a measurement of the implementation's own is called where it is shown: its name, in words."""
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ").replace("-", " ").split()
    if not words:
        return name
    text = " ".join(word if word.isupper() else word.lower() for word in words)
    return text[0].upper() + text[1:]


def _numbers(value) -> bool:
    """Whether a measured value is a list of numbers, and not an empty one."""
    return isinstance(value, (list, tuple)) and bool(value) and all(_number(each) for each in value)


def results(analysis: str, measurements: dict, units: Optional[dict] = None) -> list:
    """What a run measured, as the rows every client shows it in: the answer, read at a glance.

    One row per thing worth reading, in the order `MEASUREMENTS` names them and
    then the implementation's own: a dict carrying `name`, `label` (the words it
    is shown under), `unit` (PartCAD's for its names, the implementation's
    `units` for its own, '' for a number without one), `desc` where PartCAD says
    what it is, `of` (the measurements the row shows) and exactly one of
    `value` (a number, or whatever the implementation gave), `range` ([low,
    high], for a pair `RESULT_RANGES` names) or `values` (a list of numbers,
    such as the natural frequencies). A margin nothing works against, and its
    speed, have no number to show (`cae_derived.UNBOUNDED` is for a criterion):
    their `value` is words, with no unit, and `endless` says so. A measurement of each member
    (`MEMBER_COLUMNS`) is its mapping as `value`, and `columns` beside it: what is
    said of a member, each a `name`, a `label` and a `unit`. A measurement another row says already
    (`RESULT_COVERED_BY`) has none of its own.

    So the numbers are data all the way to the screen -- the IDE draws 'Key:
    value unit' from these, and `pc cae --json` prints them -- rather than a
    sentence an implementation wrote for the log, which a client could only
    show as it is.
    """
    measurements = measurements or {}
    units = units or {}
    named = named_measurements(analysis, measurements)
    ranges = {}
    for row in RESULT_RANGES.get(analysis, ()):
        _name, _label_text, low, high, _desc = row
        if _number(measurements.get(low)) and _number(measurements.get(high)):
            ranges[low] = ranges[high] = row

    rows = []
    shown = set()
    for name in _in_order(analysis, measurements):
        if name in shown:
            continue
        cover = RESULT_COVERED_BY.get(name)
        if cover is not None and cover in measurements:
            continue
        if name in ranges:
            row_name, label, low, high, desc = ranges[name]
            ends = sorted([measurements[low], measurements[high]])
            row = {"name": row_name, "label": label, "unit": named[low][0], "desc": desc, "of": [low, high]}
            if ends[0] == ends[1]:
                row["value"] = ends[0]
            else:
                row["range"] = ends
            rows.append(row)
            shown.update((low, high))
            continue
        value = measurements[name]
        if name in named:
            unit, desc = named[name]
            row = {"name": name, "label": MEASUREMENT_LABELS.get(name, _label(name)), "unit": unit, "desc": desc}
        else:
            row = {"name": name, "label": _label(name), "unit": units.get(name, "")}
        row["of"] = [name]
        endless = cae_derived.without_end(name, value)
        if endless is not None:
            row.update(value=endless, unit="", endless=True)
        elif _numbers(value):
            row["values"] = list(value)
        else:
            row["value"] = value
            if name in named and name in MEMBER_COLUMNS and isinstance(value, dict):
                row["columns"] = [
                    {"name": each, "label": MEASUREMENT_LABELS[each], "unit": named[each][0]}
                    for each in MEMBER_COLUMNS[name]
                ]
        rows.append(row)
        shown.add(name)
    return rows


def _quality_line(quality: Optional[dict]) -> str:
    """How good a run says its numbers are, on one line: 'cells 30692, force_drift 0.0031'."""
    return ", ".join(
        "%s %s" % (name, "%.4g" % value if isinstance(value, float) else value)
        for name, value in (quality or {}).items()
    )


def numbers_line(rows: Optional[list]) -> str:
    """The rows of a run's results that are one number each, on one line: 'drag 12.25 N, cd 1.2'."""
    said = [
        (
            "%s: %s" % (row["name"], row["value"])
            if row.get("endless")
            else ("%s %.4g %s" % (row["name"], row["value"], row["unit"])).rstrip()
        )
        for row in rows or []
        if row.get("endless") or _number(row.get("value"))
    ]
    return ", ".join(said) or "nothing was measured"


def points_report(analysis: str, scenario: Optional[str], points: list) -> str:
    """What a sweep measured, a line a point: every row of its results that is a number, by its name, and how good it is."""
    lines = ["%s, at each of its %d points:" % (titled(analysis, scenario), len(points))]
    for point in points:
        lines.append("\t%s: %s" % (point["point"], numbers_line(point.get(RESULTS_KEY))))
        if point.get(QUALITY_KEY):
            lines.append("\t\tits quality: %s" % _quality_line(point[QUALITY_KEY]))
    return "\n".join(lines)


def _named(analysis: str, measurements=None) -> str:
    """The measurements PartCAD names for an analysis, as a report lists them: 'peak_von_mises in MPa, ...'."""
    return ", ".join(
        "%s in %s" % (name, unit) if unit else name
        for name, (unit, _what) in named_measurements(analysis, measurements).items()
    )


# What a member's entry of 'bodies' says of a load of it that the solver left moving: {"force": 0.14}, how far off, over
# what it was held against. Any implementation may write it, and one whose numbers all stand still writes none.
UNSETTLED_KEY = "unsettled"


def unsettled(measurements: Optional[dict], reads) -> list:
    """The loads of members that something read ('partcad.validation.Reads') and whoever worked them out says had not settled.

    Each as {"member", "load", "off"}, once: the most it was off by, over the points of a sweep.
    """
    bodies = (measurements or {}).get("bodies")
    answers = [((k,), each) for k, each in enumerate(bodies)] if isinstance(bodies, (list, tuple)) else [((), bodies)]
    found: dict = {}
    for at, answer in answers:
        for member, said in answer.items() if isinstance(answer, dict) else ():
            marks = said.get(UNSETTLED_KEY) if isinstance(said, dict) else None
            for load, off in marks.items() if isinstance(marks, dict) else ():
                path = pc_validation.path_text(("bodies", *at, member, load))
                if _number(off) and any(pc_validation.touches(read, path) for read in reads):
                    found[member, load] = max(off, found.get((member, load), 0.0))
    return [{"member": member, "load": load, "off": off} for (member, load), off in found.items()]


def unsettled_said(found: list) -> str:
    """Loads that had not settled ('unsettled') as a sentence names them: "the force on 'post' (still 14 % off)"."""
    worst = sorted(found, key=lambda each: -each["off"])
    said = [
        "the %s on '%s' (still %.2g %% off)" % (each["load"], each["member"], 100 * each["off"]) for each in worst[:3]
    ]
    return ", ".join(said) + (" and %d more" % (len(worst) - 3) if len(worst) > 3 else "")


def validate(
    analysis: str,
    expression: Union[str, list, dict, None],
    measurements: dict,
    name: str,
    implementation: str,
    scenario: Optional[str] = None,
    resolve: Optional[Callable] = None,
    facts: Optional[dict] = None,
    not_known: Optional[Callable] = None,
    label: Optional[str] = None,
) -> Optional[dict]:
    """Judge what an implementation measured by a scenario's `validation:`, or None when it states none.

    Each criterion is handed every measurement whose name can be written as a
    Python name, under that name, and the whole mapping as `measurements` --
    which is how a name that is not a Python name is read, and what a name
    `measurements` itself would be shadowed by. Beside them are `facts`, what
    PartCAD knows of the part itself (`partcad.subject_facts`), a measurement
    of the same name winning; `not_known(label, name)` is the sentence for one
    it does not know, or None for a name that is no fact. `resolve` works out a
    `%...%` over the part's parameters. It is evaluated by
    `partcad.validation`, which is what evaluates a simulation's.

    The answer is plain data, for a client as much as for the check
    (`partcad.validation.judge`): `expression`; `holds`, the verdict, False
    whenever none was reached; `problem`, the sentence saying why none was
    reached, or None; `criteria`, each criterion with a verdict of its own and
    the measurements it read; and `missing`, the name of a measurement one read
    that the implementation did not report. That last one is about the implementation rather than about the
    part -- the solver measures no such thing, or this version of it does not
    yet -- and is told apart so that a verdict reached on it is not remembered
    past an upgrade of the implementation. `label` is what a sentence about a
    criterion starts with, where the criteria are not the scenario's own: a
    requirement's `expect:` is judged over the same measurements.

    A criterion that reads what a member bears where that had not settled (`unsettled`)
    is not known to hold or not to, whatever the number: it is a problem of its own.
    """
    if not expression:
        return None
    label = label or "%s: the 'validation' of %s" % (name, titled(analysis, scenario))
    scope = pc_validation.scope_of({**(facts or {}), **measurements})
    scope[MEASUREMENTS_KEY] = dict(measurements)

    def unknown(whose, missing):
        sentence = not_known(whose, missing) if not_known is not None else None
        if sentence is not None:
            return sentence, None
        unit = named_measurements(analysis, measurements).get(missing)
        if measurements:
            measured = "it measured %s" % ", ".join(sorted(measurements))
        else:
            named = _named(analysis, measurements)
            measured = (
                "it reported no measurements at all; an implementation reports them as '%s' beside its findings%s"
                % (
                    MEASUREMENTS_KEY,
                    " (for %s: %s)" % (analysis.upper(), named) if named else "",
                )
            )
        problem = "%s reads '%s'%s, which %s did not measure: %s" % (
            whose,
            missing,
            " (%s)" % unit[0] if unit and unit[0] else "",
            implementation,
            measured,
        )
        return problem, missing

    def doubt(whose, reads):
        found = unsettled(measurements, reads)
        if not found:
            return None
        return (
            "%s cannot be told: it reads %s, and %s says that had not settled. Have it solved for longer, or finer"
            % (
                whose,
                unsettled_said(found),
                implementation,
            )
        )

    verdict = pc_validation.judge(
        expression,
        scope,
        label,
        resolve=resolve,
        # A measurement read out of 'measurements' is the one its name reads.
        aliases={MEASUREMENTS_KEY: tuple(measurements)},
        unknown=unknown,
        doubt=doubt,
    )
    if verdict is not None and facts:
        verdict["facts"] = dict(facts)
    return verdict


def judge(result: dict) -> bool:
    """Whether one scenario's answer is a pass: the one rule `pc cae`, `pc qual test` and the IDE all read.

    A scenario that states a validation passes when it holds and nothing that
    `deciding` keeps was found: the part has said what it is held to, so a
    finding of one of the solver's own thresholds is the solver's opinion -- but
    a finding that says the run cannot be trusted still is not. A scenario that
    states none passes when the implementation found nothing, which is what
    every scenario was judged by before there were validations.
    """
    validation = (result or {}).get(VALIDATION)
    findings = (result or {}).get("findings") or []
    if validation:
        return bool(validation.get("holds")) and not deciding(findings, validated=True)
    return not findings


# What a finding is about, by its kind, in the words a result's limit is
# categorised in ('limit_category'): a finding of the yield says what a limit
# on the stress says.
# Asked of whatever 'kind' a finding says, which may be none.
FINDING_CATEGORIES: dict[Optional[str], str] = {
    "yield": "stress",
    "safety_factor": "stress",
    "displacement": "displacement",
    "temperature": "temperature",
    "frequency": "frequency",
    "velocity": "velocity",
    "pressure_drop": "pressure",
    "flow_rate": "flow",
    "deviation": "deviation",
}


def limit_category(limit) -> Optional[str]:
    """What a result's limit is about, in the words of FINDING_CATEGORIES, from its field and its quantity; None if nothing."""
    if not isinstance(limit, dict):
        return None
    text = ("%s %s" % (limit.get("field") or "", limit.get("quantity") or "")).lower()
    if "stress" in text or "mises" in text:
        return "stress"
    for category in ("deviation", "displacement", "temperature", "frequency", "velocity", "speed", "pressure", "flow"):
        if category in text:
            return "velocity" if category == "speed" else category
    return None


def findings_of_limit(limit, findings) -> list:
    """The findings that say what 'limit' says: those of its category ('limit_category'); none for a limit of no category."""
    category = limit_category(limit)
    if category is None:
        return []
    return [f for f in findings or () if isinstance(f, dict) and FINDING_CATEGORIES.get(f.get("kind")) == category]


def unreported_limits(limits, findings) -> list:
    """The limits a run's record says are not held and no finding of it says so (review D14).

    A run's verdict is its findings ('judge'), so such a limit is in none: the
    command passes a run with no finding whatever its record says. What the
    record says is not hidden - a legend says it as a warning of its own, never
    under a headline that says nothing was found - and PartCAD says, when a run
    writes a record that way, that its implementation reported nothing of it.
    """
    return [
        limit
        for limit in limits or ()
        if isinstance(limit, dict) and limit.get("held") is False and not findings_of_limit(limit, findings)
    ]


def quantity_text(value, unit) -> str:
    """A number of a finding or a limit as a reader reads it: a stress in MPa, anything else in its own unit.

    To three figures, with no exponent a person would not write - 2910 MPa, not
    2.91e+03 MPa - as the colour bar's labels are ('cae_result.figures').
    """
    try:
        value = float(value)
    except (TypeError, ValueError):
        return str(value)
    figures = result_module().figures
    if unit == "Pa":
        return "%s MPa" % figures(value / 1e6)
    return "%s %s" % (figures(value), unit) if unit else figures(value)


def unreported_sentence(prefix: str, limit: dict) -> str:
    """What PartCAD says of a limit 'unreported_limits' found: '<prefix> says <quantity> peaks at ..., past its ...'."""
    unit = limit.get("unit") or ""
    floor = limit.get("bound") == "lower"
    return (
        "%s says %s %s %s, %s its %s of %s, and the run reported no finding of it: it passes on its findings, and a "
        "picture of it says this as a warning"
        % (
            prefix,
            limit.get("quantity") or limit.get("field") or "a value",
            "is" if floor else "peaks at",
            quantity_text(limit.get("peak"), unit),
            "under" if floor else "past",
            limit.get("name") or "limit",
            quantity_text(limit.get("threshold"), unit),
        )
    )


def deciding(findings: list, validated: bool) -> list:
    """The findings a scenario is failed by: every one, or -- `validated` -- all but those of a threshold.

    A finding of a threshold is one that names it (`LIMIT_KEY`): the
    implementation's limit, which a scenario's own `validation:` replaces. The
    others say something a limit on the numbers cannot: that a condition landed
    on nothing, or that the solver did not settle on an answer.
    """
    if not validated:
        return list(findings or [])
    return [finding for finding in findings or [] if not (isinstance(finding, dict) and finding.get(LIMIT_KEY))]


def validation_finding(validation: Optional[dict]) -> Optional[dict]:
    """The finding a validation that does not hold is listed as beside the implementation's, or None.

    So that it is in the one list a reader acts on: what `pc cae --json`
    prints and what the IDE's tab shows under the model.
    """
    if not validation or validation.get("holds"):
        return None
    criteria = validation.get("criteria") or []
    failing = [each for each in criteria if not each.get("holds")]
    if len(criteria) > 1 and failing:
        # Only what does not hold, by its name: the rest is in 'criteria'.
        claim = "; ".join(
            "%s%s"
            % ("" if str(each["name"]).isdigit() else "%s: " % each["name"], " ".join(str(each["expression"]).split()))
            for each in failing
        )
    else:
        claim = " ".join(str(validation.get("expression") or "").split())
    finding = {
        "severity": "error",
        "message": validation.get("problem") or "The 'validation' does not hold: %s" % claim,
        "where": VALIDATION,
    }
    if len(criteria) > 1:
        # 'pc cae --json' is the findings alone, and this is the one that says
        # which of them hold and what each read.
        finding["criteria"] = [dict(each) for each in criteria]
    return finding


def _number(value) -> bool:
    """Whether a measured value is a number, which a bool is not, whatever Python thinks."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _measured(analysis: str, name: str, value) -> str:
    """One measurement as a report says it: the number -- or the numbers, of a list -- and its unit where PartCAD names one."""
    unit = (MEASUREMENTS.get(analysis, {}).get(name) or MEASUREMENTS_AROUND.get(name) or ("",))[0]
    suffix = " " + unit if unit else ""
    endless = cae_derived.without_end(name, value)
    if endless is not None:
        return endless
    if _number(value):
        return "%.4g%s" % (value, suffix)
    if isinstance(value, (list, tuple)) and value and all(_number(each) for each in value):
        text = ", ".join(cae_derived.without_end(name, each) or "%.4g" % each for each in value)
        return (text if len(text) <= 120 else text[:117] + "...") + suffix
    text = json.dumps(_rounded(value), default=str)
    return text if len(text) <= 120 else text[:117] + "..."


def _rounded(value):
    """A measurement that is no one number, its numbers to four figures: a force of three, or one each of a sweep's points."""
    if isinstance(value, dict):
        return {key: _rounded(each) for key, each in value.items()}
    if isinstance(value, (list, tuple)):
        # What is nothing beside the largest of a vector is the arithmetic's.
        largest = max([abs(each) for each in value if _number(each)] or [0.0])
        return [0.0 if _number(each) and abs(each) < 1e-9 * largest else _rounded(each) for each in value]
    return float("%.4g" % value) if isinstance(value, float) and math.isfinite(value) else value


def validation_report(
    name: str,
    analysis: str,
    validation: dict,
    measurements: dict,
    implementation: str,
    scenario: Optional[str] = None,
) -> str:
    """What a scenario's validation made of a run: the verdict, the claim, and the numbers it was judged on.

    The expression is quoted, because it is the claim and the reader has to see
    which -- a part can state several, and the package may have been edited since
    anybody last read it. The measurements are listed too, which a simulation's
    report leaves out: they are a few numbers in units PartCAD names, and they
    are what the reader needs to see by how much. They are listed in the order
    `MEASUREMENTS` names them, then any of the implementation's own, so that two
    implementations of one analysis read alike line for line.
    """
    if validation.get("problem"):
        head = validation["problem"]
    else:
        head = "%s: %s ran, and its 'validation' %s" % (
            name,
            titled(analysis, scenario),
            "holds" if validation.get("holds") else "does not hold",
        )
    criteria = pc_validation.criteria_lines(validation)
    if criteria:
        lines = [head, "\tvalidation:"] + ["\t\t%s" % line for line in criteria]
    else:
        lines = [head, "\tvalidation:", "\t\t%s" % pc_validation.quoted(validation.get("expression"))]
    if measurements:
        lines.append("\tmeasured by %s:" % implementation)
        lines.extend(
            "\t\t%s: %s" % (key, _measured(analysis, key, measurements[key]))
            for key in _in_order(analysis, measurements)
        )
    else:
        lines.append("\t%s measured nothing" % implementation)
    return "\n".join(lines)


def _in_order(analysis: str, measurements: dict) -> list:
    """The names of 'measurements' as a report lists them: those `MEASUREMENTS` names, in its order, then the rest."""
    named = [name for name in named_measurements(analysis, measurements) if name in measurements]
    return named + [name for name in measurements if name not in named]


def _cae_section():
    """'wrappers/cae_section.py', which reads and cuts a result: put on the path here, as 'partcad.cmf' does."""
    wrappers = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wrappers")
    if wrappers not in sys.path:
        sys.path.append(wrappers)
    import cae_section  # pyright: ignore[reportMissingImports]

    return cae_section


def result_module():
    """'wrappers/cae_result.py', which reads a result record and colours it: put on the path as '_cae_section' is."""
    _cae_section()
    import cae_result  # pyright: ignore[reportMissingImports]

    return cae_result


# Where a result is read (review K1): only in a process that draws, never in
# the daemon. 'prepare_result_async' runs '//builtin/render's
# 'result_prepare.py' in the sandbox a result's picture is drawn in, under the
# bounds of whoever asked ('draw_limits'), and hands back what it answered -
# the scale a legend is composed from and what of the result was left out, a
# few short sentences - having written the model, the plan or the VTU at
# 'path'. Nothing of the result's arrays reaches this process.
PREPARED_KEYS = (
    "scale",
    "limits",
    "bar",
    "choices",
    "problems",
    "unread",
    "error",
    "written",
    "sectionable",
    "solid",
    "section",
    "section_error",
)

# The most fields, and steps of each, the choices of a result may list ('held_choices').
_MAX_CHOSEN_FIELDS = 64
_MAX_CHOSEN_STEPS = 500

# The most the answer may say: sentences, and how many.
_MAX_SENTENCE = 400
_MAX_SENTENCES = 40

# A result larger than this is drawn inside a window the client is told of, as
# a sandbox install is: drawing one is honestly long, and says nothing while it
# lasts ('pc_logging.Timeout').
DRAW_WINDOW_FROM = 8 << 20
DRAW_WINDOW_SECONDS_PER_MB = 10.0
DRAW_WINDOW_MIN_SECONDS = 600.0

# A cut of at least this many triangles and cells together says what it cuts
# and waits for it in a window of its own (review R3 of the N re-check): seven
# million took 46 s in silence. A second for every 'CUT_ITEMS_PER_SECOND' of
# them, twice over and never under a minute - measured at 2.5 microseconds a
# triangle hollow and about one a cell solid, and 6.5 on the reviewer's machine.
CUT_SAID_FROM = 1_000_000
CUT_ITEMS_PER_SECOND = 100_000.0
CUT_WINDOW_MIN_SECONDS = 60.0
# What the file a drawing process says how far it has got in ends in, beside what it writes.
PROGRESS_SUFFIX = ".progress"


def draw_limits(ctx: Context) -> dict:
    """What a process drawing a result may hold, make and write, as whoever asked set them ('draw_bound')."""
    from partcad_utils import user_config as pc_user_config

    config = getattr(ctx, "user_config", None)
    return {
        "memory": int(getattr(config, "draw_max_memory", 0) or pc_user_config.DRAW_MAX_MEMORY),
        "triangles": int(getattr(config, "draw_max_triangles", 0) or pc_user_config.DRAW_MAX_TRIANGLES),
        "bytes": int(getattr(config, "draw_max_size", 0) or pc_user_config.DRAW_MAX_SIZE),
        "overdraw": int(getattr(config, "draw_max_overdraw", 0) or pc_user_config.DRAW_MAX_OVERDRAW),
        "work": int(getattr(config, "draw_max_work", 0) or pc_user_config.DRAW_MAX_WORK),
    }


def result_max_size(ctx: Context) -> int:
    """The largest a result may be, in bytes: 'resultMaxSize' (PC_RESULT_MAX_SIZE)."""
    from partcad_utils import user_config as pc_user_config

    config = getattr(ctx, "user_config", None)
    return int(getattr(config, "result_max_size", 0) or pc_user_config.RESULT_MAX_SIZE)


def _sentence(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = " ".join(value.split())
    return text if len(text) <= _MAX_SENTENCE else text[: _MAX_SENTENCE - 3] + "..."


def _records():
    """'partcad.records', imported where it is used: it imports this module."""
    from . import records

    return records


def said_unbounded(sentence) -> None:
    """Say, once per process, why a drawing of a result could not bound its address space on this machine (N12)."""
    sentence = _sentence(sentence)
    if sentence:
        from partcad_utils import logging as pc_logging

        pc_logging.info_once(("unbounded", sentence), sentence)


def held_choices(value):
    """What a result offers to draw ('cae_result.choices'), held to what it may say; None for anything else.

    '{"fields": [{"field", "quantity", "unit", "kind", "steps": [{"number",
    "said"}], "more"}], "deformable"}': strings that are sentences, numbers that
    are whole, and so many of each - what a client lists, from a process that
    read somebody else's file.
    """
    if not isinstance(value, dict) or not isinstance(value.get("fields"), list):
        return None
    fields = []
    for found in value["fields"][:_MAX_CHOSEN_FIELDS]:
        if not isinstance(found, dict) or _sentence(found.get("field")) is None:
            continue
        steps = []
        for step in cast(list, found.get("steps")) if isinstance(found.get("steps"), list) else ():
            number = step.get("number") if isinstance(step, dict) else None
            if isinstance(number, int) and not isinstance(number, bool):
                steps.append({"number": number, "said": _sentence(step.get("said"))})
            if len(steps) == _MAX_CHOSEN_STEPS:
                break
        more = found.get("more")
        fields.append(
            {
                "field": _sentence(found["field"]),
                "quantity": _sentence(found.get("quantity")) or _sentence(found["field"]),
                "unit": _sentence(found.get("unit")) or "",
                "kind": _sentence(found.get("kind")) or "scalar",
                "steps": steps,
                "more": more if isinstance(more, int) and not isinstance(more, bool) and more > 0 else 0,
            }
        )
    return {"fields": fields, "deformable": value.get("deformable") is True}


# The roles a legend's row may have ('legend.ROLES' draws them).
_ROW_ROLES = ("title", "subtitle", "passed", "failed", "line", "note")


def held_bar(value):
    """What a legend says beside a colour bar ('scale_said.said'), held to what it may say; None for anything else.

    '{"ends": [low, high] or None, "mark": nought to one or None, "rows": [{"text", "role"}]}'.
    """
    if not isinstance(value, dict):
        return None
    ends = value.get("ends")
    ends = [_sentence(end) for end in ends] if isinstance(ends, list) and len(ends) == 2 else None
    if ends is not None and None in ends:
        ends = None
    mark = value.get("mark")
    mark = (
        float(mark)
        if isinstance(mark, (int, float)) and not isinstance(mark, bool) and math.isfinite(mark) and 0 <= mark <= 1
        else None
    )
    rows = []
    for row in cast(list, value.get("rows")) if isinstance(value.get("rows"), list) else ():
        text = _sentence(row.get("text")) if isinstance(row, dict) else None
        if text is not None:
            rows.append({"text": text, "role": row.get("role") if row.get("role") in _ROW_ROLES else "line"})
        if len(rows) == _MAX_SENTENCES:
            break
    return {"ends": ends, "mark": mark, "rows": rows}


def held_prepared(answer) -> dict:
    """What a result's drawing process answered, held to what it may say: '{key: ...}' for PREPARED_KEYS.

    Anything else in it, or anything that is not what it should be, is not
    taken; an answer that is no answer is an 'error' that says so.
    """
    held: dict[str, Any] = {key: None for key in PREPARED_KEYS}
    held["problems"] = []
    if not isinstance(answer, dict):
        held["error"] = "the process drawing the result ended without an answer"
        return held
    if not answer.get("success", False):
        held["error"] = _sentence(answer.get("exception")) or "the process drawing the result failed"
        return held
    answer = answer.get("prepared")
    if not isinstance(answer, dict):
        held["error"] = "the process drawing the result answered nothing of it"
        return held
    said_unbounded(answer.get("unbounded"))
    held["unread"] = _sentence(answer.get("unread"))
    held["error"] = _sentence(answer.get("error"))
    problems = answer.get("problems")
    if isinstance(problems, list):
        held["problems"] = [s for s in (_sentence(p) for p in problems[:_MAX_SENTENCES]) if s]
    if isinstance(answer.get("scale"), dict):
        held["scale"] = answer["scale"]
    limits = answer.get("limits")
    if isinstance(limits, list):
        held["limits"] = [limit for limit in limits[:_MAX_SENTENCES] if isinstance(limit, dict)]
    held["choices"] = held_choices(answer.get("choices"))
    held["bar"] = held_bar(answer.get("bar"))
    written = answer.get("written")
    if isinstance(written, int) and not isinstance(written, bool) and written >= 0:
        held["written"] = written
    for key in ("sectionable", "solid", "section"):
        held[key] = answer.get(key) is True
    held["section_error"] = _sentence(answer.get("section_error"))
    return held


def _load_of(record) -> Optional[float]:
    """A boundary record's load as a magnitude, in newtons: None where it has none, or has a direction ('force')."""
    if not isinstance(record, dict) or isinstance(record.get("force"), (list, tuple)):
        return None
    load = record.get("load")
    if isinstance(load, bool) or not isinstance(load, (int, float)) or not math.isfinite(load) or load == 0:
        return None
    return float(load)


def pushes_inward(record, analysis) -> bool:
    """Whether a boundary record's condition pushes into the part: a flow's drive, given as a magnitude, on its inlet."""
    return analysis == "cfd" and _load_of(record) is not None


def with_direction(record: dict, analysis, inward=None) -> dict:
    """'record', with the way its load is drawn ('direction', a unit vector in the part's frame) where that is known.

    A load with a direction ('force') along it; a magnitude as every
    implementation applies one ('READS': "every load pulled straight down"),
    up for a negative one; and a flow's drive on its inlet - a magnitude
    pushing the fluid in - along 'inward', the inward normal of the part's
    surface at the port, worked out from the geometry (review D7), and out
    along it for a negative drive. None known for a flow's drive whose port is
    on no face, or on the edge between faces that face apart ('element_refs.inward'):
    no direction is said, and none is guessed.
    """
    force = record.get("force")
    direction = None
    if isinstance(force, (list, tuple)) and len(force) == 3:
        try:
            values = [float(value) for value in force]
        except (TypeError, ValueError):
            values = []
        length = math.sqrt(sum(value * value for value in values)) if values else 0.0
        if length > 0 and math.isfinite(length):
            direction = [value / length + 0.0 for value in values]
    elif pushes_inward(record, analysis):
        if isinstance(inward, (list, tuple)) and len(inward) == 3:
            # A negative drive draws the fluid out through the port, as a
            # negative static load is drawn up (review G7 of the D re-check).
            sign = 1.0 if cast(float, _load_of(record)) > 0 else -1.0
            direction = [sign * float(value) + 0.0 for value in inward]
    elif _load_of(record) is not None:
        direction = [0.0, 0.0, -1.0 if cast(float, _load_of(record)) > 0 else 1.0]
    return dict(record, direction=direction) if direction is not None else dict(record)


def drawing_key(ctx: Context) -> Optional[str]:
    """What draws a model PartCAD colours from a result, and what it says beside it: '//builtin/render's sources.

    As a key ('source_key.package_key'), or None where it cannot be worked out
    - which is then the key, and a model drawn under it is drawn again only
    when it can be. A stat of each file, and a read only of what moved.
    """
    from . import logging as pc_logging
    from . import record_render, source_key

    try:
        return source_key.package_key(record_render.builtin(ctx))
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("What draws a result could not be keyed: %s" % e)
        return None


async def prepare_result_async(
    ctx: Context, shape: Shape, operation: str, result_path: str, path: str, **asked
) -> dict:
    """Have a drawing process read the result at 'result_path' and do 'operation' with it: what it answered.

    'operation' is one of 'result_prepare.OPERATIONS' - 'model', 'default',
    'plan', 'vtu', 'check', and 'client', for which 'result_path' is a model
    rather than a result - and what it writes is written at 'path'. 'asked' is
    the field, step, range and deformation, or 'allowable', or a 'section' (and
    a model's 'extension'). The answer is 'held_prepared''s. Raises where the
    process could not be run, as any render does: a scenario whose drawing
    failed, which its caller says.
    """
    from . import logging as pc_logging_
    from . import output as pc_output
    from . import record_render

    impl = record_render.prepare_implementation(ctx)
    script = await pc_output.materialize_script(ctx, impl)
    request = {key: value for key, value in asked.items() if value is not None}
    request["prepare"] = operation
    source = "model" if operation == "client" else "result"
    request[source] = os.path.abspath(result_path)
    request[pc_output.INPUT_FILES_KEY] = [source]
    request["draw_limits"] = draw_limits(ctx)
    request["max_bytes"] = result_max_size(ctx)
    try:
        size = os.path.getsize(result_path)
    except OSError:
        size = 0
    seconds = None
    if size > DRAW_WINDOW_FROM:
        seconds = max(DRAW_WINDOW_MIN_SECONDS, DRAW_WINDOW_SECONDS_PER_MB * size / (1 << 20))
    window = pc_logging_.Timeout(
        seconds,
        shape.project_name,
        shape.name,
        reason="drawing a result of %s" % _records().size_said(size) if seconds else None,
    )
    progress = None
    if request.get("section") is not None:
        # A cut says what it cuts before it starts, beside what it writes,
        # for its line and its window (review R3 of the N re-check).
        progress = os.path.join(os.path.dirname(os.path.abspath(path)), "." + os.path.basename(path) + PROGRESS_SUFFIX)
        request["progress"] = progress
    # A draw that fails is said by whoever asked for it, each its own way - an
    # analysis as a run with no model to hand back, 'pc cae render' as its
    # error - and not here as well (review R1 and R8 of the N re-check).
    with window, process_crash.failure_said_by_caller():
        run = shape._run_implementation_async(  # pylint: disable=protected-access
            ctx, impl, script, request, os.path.abspath(path)
        )
        answer = await (_cut_watched(run, progress, shape) if progress else run)
    return held_prepared(answer)


async def _cut_watched(run, progress: str, shape: Shape):
    """Await 'run', a drawing process that cuts, reading what it says it cuts: a long cut's line and window.

    The process writes '{"cutting": {...}}' at 'progress' before it cuts
    ('result_prepare._cut_told'). A cut of 'CUT_SAID_FROM' triangles and cells
    or more is then said - so many triangles, and cells of its volume - and
    waited for in a window sized by them ('pc_logging.Timeout'), so that a
    client waits for it rather than its five minutes. A sandbox that shares no
    files with this machine says nothing until it is done, and the cut is made
    all the same.
    """
    import asyncio

    from . import logging as pc_logging
    from . import records

    where = "%s:%s" % (shape.project_name, shape.name)
    state = {"window": None, "said": False}

    def read():
        data = records.read_back(progress)
        try:
            said = json.loads(data) if data else None
        except ValueError:
            return None
        cutting = said.get("cutting") if isinstance(said, dict) else None
        return cutting if isinstance(cutting, dict) else None

    async def watch():
        while not state["said"]:
            await asyncio.sleep(0.5)
            cutting = read()
            if cutting is None:
                continue
            state["said"] = True
            triangles, cells = cutting.get("triangles"), cutting.get("cells")
            triangles = triangles if isinstance(triangles, int) and triangles > 0 else 0
            cells = cells if isinstance(cells, int) and cells > 0 else 0
            if triangles + cells < CUT_SAID_FROM:
                continue
            pc_logging.info(
                "%s: cutting a section of its result's %d triangles%s"
                % (where, triangles, " and %d cells" % cells if cells else "")
            )
            seconds = max(CUT_WINDOW_MIN_SECONDS, 2.0 * (triangles + cells) / CUT_ITEMS_PER_SECOND)
            state["window"] = pc_logging.Timeout(
                seconds, shape.project_name, shape.name, reason="cutting a section of %d triangles" % triangles
            )
            state["window"].__enter__()

    watcher = asyncio.ensure_future(watch())
    try:
        return await run
    finally:
        watcher.cancel()
        try:
            await watcher
        except (asyncio.CancelledError, Exception):  # pylint: disable=broad-except
            pass
        if state["window"] is not None:
            state["window"].__exit__(None, None, None)
        for leftover in (progress, progress + ".partial"):
            try:
                os.remove(leftover)
            except OSError:
                pass


async def client_model_async(
    ctx: Context,
    shape: Shape,
    model_path: str,
    extension: Optional[str],
    path: str,
    section: Optional[dict] = None,
) -> dict:
    """The model a client that draws it is sent, cut to 'section' or whole, written at 'path': and what it is.

    A result 'cae_support' drew from a volume mesh keeps the volume beside its
    surface, so that a section can be cut of it solid ('wrappers/cae_section.py'):
    the inside of the part, coloured by the field there, which the surface
    alone does not hold. That volume is the bulk of the file and no use to a
    client drawing the whole result, so the whole result is sent without it;
    the file on disk, which 'pc cae' names, keeps it. Any other glTF or STL is
    cut as the surface it is, hollow. A glTF, whole or cut, is sent as a '.glb'
    holding all it draws ('cae_section.as_glb'): the Digital Thread's webview
    may fetch nothing, not even a 'data:' URI.

    All of it is done by a drawing process ('prepare_result_async', operation
    'client'), under the bounds every draw is held to: nothing of the model is
    read in this process (review N1). 'model_path' is the whole model, a copy
    held for as long as its sections may be asked for; 'path', in a directory
    held, is where what a client is sent is written - to be handed out from
    its file, never read here.

    'section' is a normalized section ('partcad.shape_section.normalize'), in
    millimetres in the part's frame, which is the result's: what the Digital
    Thread's section sliders ask for. The cut is drawn from the result as the
    solver left it, so moving a slider never runs the solver again.

    Returns 'path' (None where nothing was written), 'sectionable', whether it
    can be cut at all; 'solid', whether a cut of it shows the inside of the
    part; when a section was asked for and cut, 'section' - what 'path' was cut
    to; and 'section_error', the sentence that says why the model written is
    whole, whether or not a section was asked for.
    """
    from . import records

    try:
        prepared = await prepare_result_async(
            ctx, shape, "client", model_path, path, section=section, extension=(extension or "glb").lower()
        )
    except Exception as e:
        # A cut, or the whole model made a '.glb', is a view of a result that is
        # there either way: what went wrong is said, and the findings stand.
        from . import logging as pc_logging

        if section is not None:
            pc_logging.error("Failed to cut the %s result to %s: %s" % (getattr(shape, "name", "analysis"), section, e))
        else:
            pc_logging.warning(
                "The %s result's model could not be made for the Digital Thread: %s"
                % (getattr(shape, "name", "analysis"), _last_line(str(e)))
            )
        return {"path": None, "sectionable": False, "solid": False, "section_error": _last_line(str(e))}
    handle = records.open_written(path) if prepared["error"] is None else None
    if handle is not None:
        handle.close()
    answer = {
        "path": path if handle is not None else None,
        "sectionable": prepared["sectionable"],
        "solid": prepared["solid"],
    }
    if prepared["error"] is not None:
        answer["section_error"] = prepared["error"]
    elif prepared["section_error"] is not None:
        answer["section_error"] = prepared["section_error"]
    if section is not None and prepared["section"]:
        answer["section"] = section
    return answer


def _last_line(text: str) -> str:
    """The last line of 'text' with anything on it: what a traceback says went wrong."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else text


# What to do about an analysis that could not run because this machine has no
# container runtime. Said by PartCAD rather than by the implementation, because
# the implementation never ran and so cannot say anything at all -- and said as
# two remedies rather than one, because either fixes it and only the reader
# knows which is easier where they are.
NO_RUNTIME_REMEDY = (
    "Either start a container runtime, or install what this implementation needs on this machine: "
    "an implementation that names a 'dockerImage' also declares the requirements to run without one."
)


def dysfunction_report(
    name: str,
    analysis: str,
    implementation: str,
    error: Union[BaseException, str],
    remedy: Optional[str] = None,
    scenario: Optional[str] = None,
) -> str:
    """Why an analysis produced no answer, as the failure a user has to act on.

    The reasons need different actions -- install a solver, use another machine,
    fix the package -- and only the implementation knows which one this is. So
    what it said is reported verbatim rather than classified here: PartCAD does
    not know what `ccx` is, and a rule here that recognised it would be wrong for
    the next implementation.

    What this adds is the two things the sentence usually omits and the reader
    always needs: which implementation was asked, and which machine it did not
    work on. "gmsh is not installed" is a puzzle; the same sentence under
    `//pub/feature/cae/calculix:fea on Linux-aarch64` is an answer.

    'scenario' is the name of the scenario that was asked, said beside the
    analysis when there is one: a part has several, and "FEA could not be run"
    does not say which of them did not.
    """
    lines = [
        "%s: %s could not be run by %s" % (name, titled(analysis, scenario), implementation),
        "\t%s" % str(error).replace("\n", "\n\t"),
        "\tplatform: %s-%s, Python %s" % (platform.system(), platform.machine(), platform.python_version()),
    ]
    if remedy:
        lines.append("\t%s" % remedy)
    return "\n".join(lines)


def titled(analysis: str, scenario: Optional[str]) -> str:
    """`FEA`, or `FEA 'loaded'` when a scenario is named."""
    return analysis.upper() if not scenario else "%s '%s'" % (analysis.upper(), scenario)


def findings_report(
    name: str,
    analysis: str,
    findings: list,
    scenario: Optional[str] = None,
    validated: bool = False,
    unreported: int = 0,
) -> str:
    """The findings as `pc cae` prints them: one line each, worst first, under the scenario they are of.

    A finding of one of the implementation's thresholds says which (`LIMIT_KEY`),
    and -- `validated`, when the scenario states a 'validation:' -- that the
    validation decides in its place. 'unreported' is how many limits the run's
    record says are not held with no finding saying so ('unreported_limits'),
    each said as a warning already: a run with none of its own findings is then
    not said to have found nothing, as its legend does not say it (review G8).
    """
    if not findings and unreported:
        return "%s: %s reported no finding - %d warning%s from its record" % (
            name,
            titled(analysis, scenario),
            unreported,
            "" if unreported == 1 else "s",
        )
    if not findings:
        return "%s: %s found nothing to report" % (name, titled(analysis, scenario))

    order = {"error": 0, "critical": 0, "warning": 1, "info": 2}
    ranked = sorted(findings, key=lambda f: order.get(str(f.get("severity", "")).lower(), 1))

    lines = ["%s: %s findings:" % (name, titled(analysis, scenario))]
    for finding in ranked:
        severity = str(finding.get("severity") or "warning").upper()
        where = finding.get("where") or finding.get("location") or ""
        line = "\t%s\t%s" % (severity, finding.get("message", ""))
        if where:
            line += "\t(%s)" % where
        if finding.get(LIMIT_KEY):
            line += "\t[limit: %s%s]" % (finding[LIMIT_KEY], ", which the 'validation' replaces" if validated else "")
        lines.append(line)
    lines.append("Total: %d finding(s)" % len(findings))
    return "\n".join(lines)


# What a solver's colour scale was once set by, and is no parameter of one any
# more: the range a result is drawn over is the picture's ('--range allowable').
SCALE_TO_ALLOWABLE = "scale_to_allowable"

# The packages already told that they still pass it: once in each request a
# daemon serves (review N10: a daemon told only its first request, ever), and
# once in a process serving none ('_TOLD_SCALE').
_TOLD_SCALE = set()
_TOLD_SCALE_BY_REQUEST = weakref.WeakKeyDictionary()

# Where a run's answer says the range the model PartCAD coloured from its result
# is drawn over: "allowable" where the run asked for it, None otherwise.
MODEL_RANGE_KEY = "model_range"


def writes_result(impl: Implementation) -> bool:
    """Whether an analysis's implementation says it hands back its result as values ('result: values').

    Its package's own word ('output.RESULT_DECLARED_KEY'): such an
    implementation writes the record PartCAD colours, and the range a picture of
    it is drawn over is the picture's, so 'scale_to_allowable' is taken out of
    its request ('take_scale_to_allowable'). One that does not say it draws its
    own model and is asked as it always was, the parameter and all - which is
    every package published before records held values.
    """
    from . import output

    return impl._declared(output.RESULT_DECLARED_KEY) == output.RESULT_VALUES  # pylint: disable=protected-access


def asks_scale_to_allowable(request: dict) -> bool:
    """Whether 'request' asks for its model up to the allowable: 'scale_to_allowable' true, as a flag or as text."""
    value = request.get(SCALE_TO_ALLOWABLE)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def take_scale_to_allowable(request: dict, package: str, implementation: str) -> bool:
    """Take 'scale_to_allowable' out of a solver's request, saying so once per package: whether it asked for it.

    Asked only for an implementation that hands back its result as values
    ('writes_result'): there it made the range of a picture part of a run's
    key - the same run asked again with the other scale ran again - and it is
    the picture's to say: 'pc cae render --range allowable', or 'range:
    allowable' on a render type. A package that still passes it is told once,
    and its default model is drawn up to the allowable, as it asked - by 'pc
    cae fea' and by 'pc cae render' alike ('model_range' in the run's answer),
    and in no key of the run: the same solve asked with the other scale is
    not solved again, its model drawn again from its result (review N10).
    """
    if SCALE_TO_ALLOWABLE not in request:
        return False
    asked = asks_scale_to_allowable(request)
    request.pop(SCALE_TO_ALLOWABLE)
    from partcad_utils import interruption

    scope = interruption.current()
    told = _TOLD_SCALE if scope is None else _TOLD_SCALE_BY_REQUEST.setdefault(scope, set())
    if package not in told:
        from . import logging as pc_logging

        told.add(package)
        pc_logging.warning(
            "%s:%s: 'scale_to_allowable' is no parameter of a solver any more - the range a result is drawn over "
            "is the picture's: 'pc cae render --range allowable', or 'range: allowable' on a 'cae: render:' type. "
            "It is not passed to the solver%s"
            % (
                package,
                implementation,
                ", and the model it hands back is drawn up to the allowable, as asked" if asked else "",
            )
        )
    return asked
