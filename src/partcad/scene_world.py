#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a scene says about the world it is, beside where things are in it.

A scene states where things are (see 'partcad.scene'). A *simulation* scene has
to state two more things, because a simulation of the same arrangement comes
out differently without them: which way, and how hard, things fall -- and what
they fall *through*. A block dropped on the Moon and the same block dropped in a
tank of seawater are the same scene in every other respect.

    gravity     the acceleration of gravity, as a vector [x, y, z] in the
                scene's own frame, in **m/s^2**.
    medium      the fluid the scene is filled with, as a reference to a
                **material** -- '//pub/std/manufacturing/material/fluid:water',
                or ':brine' for one the scene's own package catalogues. What a
                simulator needs of it is the material's 'density' and
                'viscosity'; its name is only carried along to say what they are.
                Or a mapping of that 'material' and its 'velocity', [x, y, z] in
                the scene's frame, in **m/s**: a wind, or a current. And how
                that is slower near the ground, its 'profile': see below.

And two that say where the medium is, and where it ends:

    surface     a free surface: the medium is below 'height', and 'above' it is
                another one, or nothing. In **mm**, along the world's up, which
                is the opposite of its gravity: +Z where that is not stated.
    ground      a floor: its 'height', in mm along the same direction, and the
                'material' it is made of, which friction is taken against.

An implementation that says nothing of reading a velocity, a surface or a ground
would answer as if the scene had not stated it, so it is refused such a scene by
name ('needs', 'unread_by') rather than asked.

**A wind is slower near the ground**, and 'profile' says by which law: its 'height'
is where the medium goes at the speed that is stated, in mm over the ground, and
beside it is one of

    roughness   the logarithmic law, V(z) = V ln((z + z0) / z0) / ln((height + z0) / z0),
                over ground of the roughness length z0, in **mm**: Richards and Hoxey,
                "Appropriate boundary conditions for computational wind engineering
                models using the k-epsilon turbulence model" (1993). Which length is
                which ground is in EN 1991-1-4:2005, table 4.1: 3 mm for the sea, 10
                for a lake or flat ground with nothing on it, 50 for grass and
                scattered obstacles, 300 for a village or a forest, 1000 for a town.
    exponent    the power law, V(z) = V (z / height)^exponent: 1/6.5 over open
                ground and 1/4 over a built-up one, of an hour's mean, by ASCE 7.

Under a 'minimum' height, in mm, it goes no slower than there: what the two laws make of
a wind near the ground is less than a gust has, so a code holds a low structure to the
wind at that height. By EN 1991-1-4's table 4.1 it goes with the ground, 1 m over the sea
and flat ground, 2 over grass, 5 in a village and 10 in a town, and that is what a
'roughness' has where none is stated. An 'exponent' names no ground, so it has to be
said beside one; nought is a law all the way down.

There has to be a 'ground' for it to be over. It is a law of a mean wind over a
level country, and says nothing of what a house upwind does to it.

Each is optional, and each default is what every scene has meant until now,
so that no existing result changes:

  * **No gravity** leaves it to the engine, and every engine's default is
    Earth's along -Z -- MuJoCo writes 9.81, SDFormat 9.8. PartCAD does not
    restate a number of its own: a third value for "standard" would move every
    existing simulation by a fraction of a percent for nothing.
  * **No medium** is vacuum, which is what every engine assumes: nothing drags
    and nothing floats. One with no velocity is at rest, and one with no
    profile goes at one speed at every height.
  * **No surface** is the medium everywhere, and **no ground** is no floor: what
    else stands in the scene is all that is there.

**Why m/s^2.** Every physical quantity PartCAD states is SI except lengths and
angles, which are millimetres and degrees: a density is kg/m^3, a viscosity
Pa*s, a mass kg, an inertia kg*m^2, a force N (see the 'how:' section of an
ASSY file, which has always said so). An acceleration is not a length, so it is
m/s^2 -- and that is also the unit of the other place a gravity is stated, which
it has to be compared with. A 'qual: sim:' may pass its plugin a 'gravity' of
its own in 'params', and both simulation plugins have always taken that in
m/s^2, because both engines do; two numbers where one replaces the other must
not be a thousand apart for the same acceleration. It is the number everybody
knows, too: 9.81, 1.62 and 3.72 are Earth, the Moon and Mars to anybody who
reads the file, and 9806.65 is not recognisable as anything.

The mistake the choice invites -- writing -9806.65 in a file that means m/s^2
-- is the one that is easy to catch, because it is a thousand g: anything above
'IMPLAUSIBLE_GRAVITY' is reported. The mistake the other choice would have
invited -- -9.81 in a file that means mm/s^2 -- is a thousandth of a g, which
looks like a plausible slow simulation and is caught by nothing.

Unit-suffixed strings ("9.81 m/s^2") are deliberately not accepted. PartCAD has
no unit-aware scalar yet (section 2, "One unit per quantity", of
docs/design/simulation.md; scenes as worlds are its section 6), and a parser
for one field would be a third dialect beside the ones 'partcad.cam' and
'partcad.cae' already speak. A bare number in a documented unit is checked by
the schema; a string would be checked by nothing until it was read here.

The medium's two facts arrive as the material states them, in kg/m^3 and Pa*s,
which is what both engines state them in too: nothing converts them on the way.

This module is what 'Scene' asks and what 'Shape._output_request()' catches;
it is separate from 'partcad.scene' because that module is an 'Assembly' and
'partcad.shape' cannot import it.
"""

from __future__ import annotations

import math
import typing

from partcad_utils.utils import resolve_resource_path

from . import logging as pc_logging
from . import material as pc_material

if typing.TYPE_CHECKING:
    from .context import Context

# The keys of a scene's declaration that say what world it is.
GRAVITY_KEY = "gravity"
MEDIUM_KEY = "medium"
SURFACE_KEY = "surface"
GROUND_KEY = "ground"

# The keys of each that is a mapping.
MATERIAL = "material"
VELOCITY = "velocity"
PROFILE = "profile"
ROUGHNESS = "roughness"
EXPONENT = "exponent"
MINIMUM = "minimum"
HEIGHT = "height"
ABOVE = "above"

# What an implementation says it reads ('reads:', 'partcad.cae.READS') of a world
# that states more than which way things fall and what they fall through.
READS_WIND = "wind"
READS_PROFILE = "profile"
READS_SURFACE = "surface"
READS_GROUND = "ground"

# Above this many m/s^2 a gravity is almost certainly a vector in mm/s^2 written
# into a field that is in m/s^2. A hundred g: nothing a package would simulate a
# part standing in -- the surface of the Sun is 274 -- and well short of the
# thousand g the mistake actually produces.
IMPLAUSIBLE_GRAVITY = 1000.0


class WorldError(ValueError):
    """A scene whose world - its gravity, its medium, its surface, its ground - cannot be made sense of.

    A ValueError, because that is what it is: the declaration says something
    that is not a vector, or names a material nothing answers to. Raised rather
    than logged and defaulted, because the default is a different physics: a
    scene that said it was under water and is simulated in a vacuum answers a
    different question with the same confidence.
    """


def _number(value) -> bool:
    """Whether 'value' is a finite number. A boolean is not one, although YAML's 'true' converts to 1.0."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _vector(value, what: str, unit: str, example: str) -> list:
    """'value' as [x, y, z]; raises WorldError for what is not three finite numbers, saying what it is a vector of."""
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)) or len(value) != 3:
        raise WorldError("%s is a vector of three numbers in %s, such as %s; got %r" % (what, unit, example, value))
    for component in value:
        if not _number(component):
            raise WorldError("%s is a vector of three numbers in %s; %r is not one" % (what, unit, component))
    return [float(component) for component in value]


def gravity_of(config: dict, where: str) -> typing.Optional[list]:
    """The gravity a scene's declaration states, in m/s^2, or None.

    Raises:
        WorldError: what is there is not three finite numbers.
    """
    config = config or {}
    if GRAVITY_KEY not in config:
        return None
    value = config[GRAVITY_KEY]
    if value is None:
        # Present and empty is not absent: 'gravity:' with nothing after it, or
        # 'gravity: null', is a declaration that went wrong, and running it under
        # the engine's own gravity would answer a question nobody asked.
        raise WorldError("%s: 'gravity' is declared but empty; state [x, y, z] in m/s^2 or leave it out" % where)
    return _vector(value, "%s: 'gravity'" % where, "m/s^2", "[0, 0, -9.81]")


def _reference(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _mapping(config: dict, key: str, keys: tuple, where: str, what: str) -> dict:
    """The mapping a scene states under 'key', of 'keys' alone; raises WorldError saying what it is where it is none."""
    stated = config[key]
    if not isinstance(stated, dict):
        raise WorldError("%s: '%s' is %s; got %r" % (where, key, what, stated))
    unknown = [str(each) for each in stated if each not in keys]
    if unknown:
        raise WorldError("%s: '%s' does not take '%s': it is %s" % (where, key, "', '".join(unknown), what))
    return stated


# The minimum heights of EN 1991-1-4:2005, table 4.1, by the roughness length each goes with, both in mm. Ground
# between two of them is held to the rougher one's, which is the higher.
MINIMUMS = ((10.0, 1000.0), (50.0, 2000.0), (300.0, 5000.0), (math.inf, 10000.0))


def profile_of(value, what: str) -> typing.Optional[dict]:
    """How a wind is slower near the ground: {'height': mm, 'minimum': mm, and 'roughness': mm or 'exponent'}; None for a wind that is not.

    Raises:
        WorldError: it is neither of the two laws, or no such wind blows.
    """
    if value is None:
        return None
    laws = (
        "its 'height' in mm over the ground, and a 'roughness' length in mm or the 'exponent' of a power law with a "
        "'minimum' height"
    )
    stated = _mapping({PROFILE: value}, PROFILE, (HEIGHT, ROUGHNESS, EXPONENT, MINIMUM), what, laws)
    least = stated.get(MINIMUM)
    if least is not None and (not _number(least) or least < 0):
        raise WorldError("%s: 'profile: minimum' is a height in mm, or nought; got %r" % (what, least))
    for key in (each for each in stated if each != MINIMUM):
        if not _number(stated[key]) or not stated[key] > 0:
            raise WorldError("%s: 'profile: %s' is a number more than nought; got %r" % (what, key, stated[key]))
    if HEIGHT not in stated:
        raise WorldError("%s: 'profile' does not say at which 'height' the speed is the one stated, in mm" % what)
    if (ROUGHNESS in stated) == (EXPONENT in stated):
        raise WorldError("%s: 'profile' is one of two laws: it is %s" % (what, laws))
    if ROUGHNESS in stated and not stated[ROUGHNESS] < stated[HEIGHT]:
        raise WorldError(
            "%s: 'profile: roughness' is the roughness length of the ground, in mm, and is less than the 'height': "
            "%g is not less than %g" % (what, stated[ROUGHNESS], stated[HEIGHT])
        )
    if EXPONENT in stated and not stated[EXPONENT] < 1:
        raise WorldError("%s: 'profile: exponent' is less than 1; got %g" % (what, stated[EXPONENT]))
    if least is None and EXPONENT in stated:
        raise WorldError(
            "%s: 'profile: exponent' says of no ground how low its law holds: state the 'minimum' height, in mm, under "
            "which the wind is no slower, such as the 4572 (15 ft) of ASCE 7, or 0 for a law all the way down" % what
        )
    if least is None:
        # Of a wind stated lower than that, it is where it is stated.
        table = next(minimum for rough, minimum in MINIMUMS if stated[ROUGHNESS] <= rough)
        least = min(table, float(stated[HEIGHT]))
    if least > stated[HEIGHT]:
        raise WorldError(
            "%s: 'profile: minimum' is no higher than the 'height' the speed is stated at: %g is more than %g"
            % (what, least, stated[HEIGHT])
        )
    found = {key: float(stated[key]) for key in (HEIGHT, ROUGHNESS, EXPONENT) if key in stated}
    return {**found, MINIMUM: float(least)}


def part_of_speed(profile: typing.Optional[dict], height: float) -> float:
    """How much of the speed that is stated a medium goes at, 'height' mm over the ground: 1 for one with no profile."""
    if profile is None:
        return 1.0
    height = max(height, profile.get(MINIMUM, 0.0), 0.0)
    if EXPONENT in profile:
        return (height / profile[HEIGHT]) ** profile[EXPONENT]
    rough = profile[ROUGHNESS]
    return math.log((height + rough) / rough) / math.log((profile[HEIGHT] + rough) / rough)


def medium_of(config: dict, where: str = "the scene") -> typing.Optional[dict]:
    """The fluid a declaration says a scene is filled with: {'material': as written, 'velocity': m/s, 'profile': of it}.

    The last two are None where it states none.

    None only when the declaration says nothing about it. A 'medium' that is
    there and names no material -- empty, a number, a mapping without one -- is
    the declaration's mistake, and treating it as vacuum would simulate a
    different world from the one the scene meant.

    Raises:
        WorldError: 'medium' is present and is none.
    """
    config = config or {}
    if MEDIUM_KEY not in config:
        return None
    stated = config[MEDIUM_KEY]
    if _reference(stated):
        return {MATERIAL: stated, VELOCITY: None, PROFILE: None}
    what = "a material reference, such as ':water', or a mapping of that 'material', its 'velocity' and its 'profile'"
    stated = _mapping(config, MEDIUM_KEY, (MATERIAL, VELOCITY, PROFILE), where, what)
    if not _reference(stated.get(MATERIAL)):
        raise WorldError("%s: 'medium' names no 'material', such as ':water'; got %r" % (where, stated.get(MATERIAL)))
    velocity = stated.get(VELOCITY)
    if velocity is not None:
        velocity = _vector(velocity, "%s: 'medium: velocity'" % where, "m/s", "[5, 0, 0]")
    profile = profile_of(stated.get(PROFILE), "%s: 'medium'" % where)
    return {MATERIAL: stated[MATERIAL], VELOCITY: velocity, PROFILE: profile}


def medium_reference_of(config: dict, where: str = "the scene") -> typing.Optional[str]:
    """The material a scene's declaration says it is filled with, as written, or None (see 'medium_of')."""
    medium = medium_of(config, where)
    return None if medium is None else medium[MATERIAL]


def _level(config: dict, key: str, other: str, where: str, what: str) -> typing.Optional[dict]:
    """A plane across the world: {'height': mm, 'other': a material as written, or None}; None where none is stated."""
    config = config or {}
    if config.get(key) is None:
        if key in config:
            raise WorldError("%s: '%s' is declared but empty; state its 'height' in mm or leave it out" % (where, key))
        return None
    stated = _mapping(config, key, (HEIGHT, other), where, what)
    if not _number(stated.get(HEIGHT)):
        raise WorldError(
            "%s: '%s: height' is a number, in mm along the world's up; got %r" % (where, key, stated.get(HEIGHT))
        )
    material = stated.get(other)
    if material is not None and not _reference(material):
        raise WorldError("%s: '%s: %s' is a material reference; got %r" % (where, key, other, material))
    return {HEIGHT: float(stated[HEIGHT]), other: material}


def surface_of(config: dict, where: str = "the scene") -> typing.Optional[dict]:
    """The free surface a scene states: {'height': mm, 'above': the medium over it, as written, or None}.

    Raises:
        WorldError: it is none, or the scene names no medium for it to be the surface of.
    """
    what = "where the medium ends: a mapping of its 'height' in mm and, where it is no vacuum, what is 'above' it"
    surface = _level(config, SURFACE_KEY, ABOVE, where, what)
    if surface is not None and medium_of(config, where) is None:
        raise WorldError("%s: 'surface' is where the 'medium' ends, and the scene states no 'medium'" % where)
    return surface


def ground_of(config: dict, where: str = "the scene") -> typing.Optional[dict]:
    """The floor a scene states: {'height': mm, 'material': what it is made of, as written, or None}."""
    what = "the floor: a mapping of its 'height' in mm and the 'material' it is made of"
    return _level(config, GROUND_KEY, MATERIAL, where, what)


def resolve_medium(ctx: Context, project_name: str, reference: str, where: str, said: str = "the scene is filled with"):
    """The material 'reference' names, resolved against the scene's own package.

    The way 'Shape.get_material()' resolves what a part is made of: ':water'
    means "in the package that declared this scene", and a full path means
    exactly that package.

    Raises:
        WorldError: nothing answers to it. Reported here, with the scene that
            asked, rather than by 'material.lookup()', which would only know the
            reference.
    """
    if reference.count(":") > 1:
        raise WorldError("%s: %s '%s', which is not a material reference" % (where, said, reference))
    package, name = resolve_resource_path(project_name, reference)
    _project, found = pc_material.lookup(ctx, "%s:%s" % (package, name), quiet=True)
    if found is None:
        raise WorldError("%s: %s '%s:%s', and no material answers to that name" % (where, said, package, name))
    return found


def fluid_facts(material) -> dict:
    """What an implementation is handed of a fluid: its name, in full, and what its material states of it."""
    said = {MATERIAL: "%s:%s" % (material.project_name, material.name)}
    if material.density is not None:
        said["density"] = material.density
    if material.viscosity is not None:
        said["viscosity"] = material.viscosity
    return said


def medium_facts(ctx: Context, project_name: str, config: dict, where: str) -> typing.Optional[dict]:
    """The medium a declaration states, with its material's facts; None where it states none.

    A medium whose material states neither fact is still carried -- the name
    says what was meant -- and is reported, since an engine handed it can do
    nothing with it and the package probably meant something.
    """
    stated = medium_of(config, where)
    if stated is None:
        return None
    medium = fluid_facts(resolve_medium(ctx, project_name, stated[MATERIAL], where))
    if len(medium) == 1:
        pc_logging.warning(
            "%s: the medium '%s' states no 'density' and no 'viscosity', so a simulation has nothing to "
            "drag or buoy anything with" % (where, medium[MATERIAL])
        )
    if stated[VELOCITY] is not None and any(stated[VELOCITY]):
        # Nought is a medium at rest, which is what saying nothing means: one world, and one key of a run.
        medium[VELOCITY] = stated[VELOCITY]
    if stated[PROFILE] is not None:
        medium[PROFILE] = stated[PROFILE]
    return medium


def facts(ctx: Context, project_name: str, config: dict, where: str) -> typing.Optional[dict]:
    """What an implementation is handed about a scene's world, or None.

    None when the scene states nothing of it, which is what keeps every export of
    a scene that predates this exactly what it was. Otherwise a dictionary with
    whichever it states:

        {
          "gravity": [0.0, 0.0, -1.62],                  # m/s^2
          "medium": {
            "material": "//pub/std/manufacturing/material/fluid:seawater",
            "density": 1026.0,                           # kg/m^3, when stated
            "viscosity": 0.00122,                        # Pa*s, when stated
            "velocity": [0.5, 0.0, 0.0],                 # m/s, when it moves
            "profile": {"height": 10000.0, "roughness": 50.0, "minimum": 2000.0},   # mm, or an "exponent", when it is slower near the ground
          },
          "surface": {
            "height": 0.0,                               # mm, along the world's up
            "above": {"material": ..., "density": ..., "viscosity": ...},   # when it is no vacuum
          },
          "ground": {
            "height": -4000.0,                           # mm, along the world's up
            "material": "//harbour:seabed",              # when stated
            "friction": 0.6,                             # when that states its "mu"
          },
        }
    """
    world = {}

    gravity = gravity_of(config, where)
    if gravity is not None:
        magnitude = math.sqrt(sum(component * component for component in gravity))
        if magnitude > IMPLAUSIBLE_GRAVITY:
            pc_logging.warning(
                "%s: 'gravity' is %g m/s^2, which is %.0f g. It is stated in m/s^2: Earth is [0, 0, -9.81]"
                % (where, magnitude, magnitude / 9.80665)
            )
        world[GRAVITY_KEY] = gravity

    # Read before any material is looked for: what is written wrongly is said first.
    surface, ground = surface_of(config, where), ground_of(config, where)

    medium = medium_facts(ctx, project_name, config, where)
    if medium is not None:
        world[MEDIUM_KEY] = medium
        if PROFILE in medium and ground is None:
            raise WorldError("%s: %s" % (where, NO_GROUND))

    if surface is not None:
        world[SURFACE_KEY] = {HEIGHT: surface[HEIGHT]}
        if surface[ABOVE] is not None:
            above = resolve_medium(ctx, project_name, surface[ABOVE], where, "above its surface is")
            world[SURFACE_KEY][ABOVE] = fluid_facts(above)

    if ground is not None:
        world[GROUND_KEY] = {HEIGHT: ground[HEIGHT]}
        if ground[MATERIAL] is not None:
            made_of = resolve_medium(ctx, project_name, ground[MATERIAL], where, "its ground is made of")
            world[GROUND_KEY][MATERIAL] = "%s:%s" % (made_of.project_name, made_of.name)
            if made_of.mu is not None:
                world[GROUND_KEY]["friction"] = made_of.mu

    return world or None


# Said of a profile with nothing to be a height over.
NO_GROUND = "its 'medium: profile' says how fast it goes over the ground, and there is no 'ground'"

# What of a world an implementation has to say it reads: the name it says it by,
# what the scene states, and what an answer from one that does not would be of.
_NEEDS = {
    READS_WIND: ("a 'medium' that moves ('velocity')", "the medium were at rest"),
    READS_PROFILE: ("a 'medium' that is slower near the ground ('profile')", "it went at one speed at every height"),
    READS_SURFACE: ("a 'surface'", "it were everywhere"),
    # An engine may give every world a floor of its own, at nought and of its own making.
    READS_GROUND: ("a 'ground'", "the floor were whatever it has of its own"),
}


def _listed(items: list) -> str:
    """'a, b and c'."""
    return " and ".join([", ".join(items[:-1]), items[-1]] if len(items) > 1 else items)


def needs(world: typing.Optional[dict]) -> set:
    """What of 'reads:' an implementation has to say to be asked in 'world', as 'facts' says one."""
    world = world or {}
    medium = world.get(MEDIUM_KEY) or {}
    found = {READS_WIND} if medium.get(VELOCITY) else set()
    # Of one at rest a profile says nothing - but for a flow, whose stream is as much of a wind ('partcad.cae_around').
    found |= {READS_PROFILE} if medium.get(PROFILE) and medium.get(VELOCITY) else set()
    found |= {READS_SURFACE} if SURFACE_KEY in world else set()
    return found | ({READS_GROUND} if GROUND_KEY in world else set())


def unread_by(needed: typing.Collection[str], reads, where: str, implementation: str) -> typing.Optional[str]:
    """Why 'implementation' cannot answer in the world of 'where', which needs 'needed' read; None where it can.

    'reads' is what its file type says it reads. Refused rather than asked: it
    would answer, and nothing in the answer would say that part of the world was
    not there.
    """
    missing = [key for key in _NEEDS if key in needed and key not in set(reads or ())]
    if not missing:
        return None
    return "%s states %s, and %s does not read %s (its 'reads:' lists %s): it would answer as if %s. %s" % (
        where,
        _listed([_NEEDS[key][0] for key in missing]),
        implementation,
        "it" if len(missing) == 1 else "them",
        ", ".join("'%s'" % key for key in sorted(reads or ())) or "nothing",
        _listed([_NEEDS[key][1] for key in missing]),
        "Name an implementation that reads %s, or a scene without" % _listed(["'%s'" % key for key in missing]),
    )
