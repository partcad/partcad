#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The 'material' a part is made of.

A part's ``material`` parameter is one of the MCFT parameters: it does not
describe the shape, it says what the shape is to be made out of. Until now it
was a plain string, matched against whatever a manufacturing provider happened
to call the same substance, and the packages that catalogued materials
(``//pub/std/manufacturing/material/...``) declared them in a section PartCAD
did not read. This module is the object that string now points at.

A 'Material' is deliberately **not** a 'Shape', for the same reason 'Software'
is not: there is nothing to tessellate, render, export or measure. PLA is not a
thing with geometry, it is a set of facts about a substance - what it is
formally called, how dense it is, how well it grips, what it is good and bad at
- that the things with geometry refer to. Density and friction are the two of
those facts PartCAD computes with (mass = volume x density; 'mu' is what decides
whether a stack of them stands up), and it is why both are carried in the units
the rest of PartCAD works in rather than the ones a datasheet prints.

Both reach a simulation. Whether two blocks stay stacked is not a property of
their geometry at all: squarely stacked 20 mm cubes stay put at mu = 0.2 and
scatter at mu = 0.0, and nothing about the arrangement changes in between. And
what they weigh, where they balance and how they turn are the solid plus the
density, and nothing else. A part that says what it is made of therefore says
whether it stands up and what it weighs, and 'PHYSICS_FROM_MATERIAL' below is
where that stops being a fact nobody reads. See docs/source/simulation.rst.

Materials are addressed like every other object, as '<package>:<name>', so a
part in one package names a material catalogued in another exactly as it names
an interface or a sketch. That is the whole point: 'lookup()' here is what turns
'//pub/std/manufacturing/material/plastic:pla' from a string nobody resolves
into the object a provider, a bill of materials or a mass calculation can ask
questions of.
"""

import typing

from . import cmf, telemetry

# What a material contributes to the physics of a shape made of it: the
# 'Material' attribute, and the PartCAD property it fills in where the shape
# states none.
#
# 'mu' decides whether a stack of these stands up. 'density' is what they weigh:
# a part's mass, centre of mass and inertia are its solid at this one number,
# so the three agree with each other and with what the part is made of (see
# 'partcad.physics'). Both are lent under the names and in the units a part
# would state them in itself - a density in kg/m^3, the one unit PartCAD has for
# one - so lending is a copy and not a conversion.
#
# A part that states a value of its own keeps it: a part weighed on the bench
# beats the substance it is made of.
PHYSICS_FROM_MATERIAL = {"mu": "friction", "density": "density"}

# What a material contributes to an analysis of a shape made of it: the
# 'Material' attribute, and the parameter of an analysis implementation it
# fills in where neither the package, nor the object, nor the run states one
# (see 'partcad.cae_material'). In SI, as every physical quantity here is: a
# stiffness and a strength in Pa, which is what '//pub/feature/cae/calculix'
# takes them in, a conductivity in W/(m*K) and a viscosity in Pa*s.
#
# The parameter is named as the implementations in the index already name it,
# which is not always the material's own name for it: every thermal analysis
# there ('//pub/feature/cae/code_aster:thermal', and Elmer's and MOOSE's) takes
# a 'conductivity', and a material says which conductivity it means.
#
# 'viscosity' is what only a fluid states, and a fluid only reaches an
# analysis of a fluid: see 'partcad.cae_material.FLUID_ANALYSES'.
ANALYSIS_FROM_MATERIAL = {
    "youngs_modulus": "youngs_modulus",
    "poissons_ratio": "poissons_ratio",
    "yield_strength": "yield_strength",
    "density": "density",
    "thermal_conductivity": "conductivity",
    "viscosity": "viscosity",
}


# The numbers a material states, by the key it states each under, and the range
# each has to lie in - the same keywords, with the same bounds, the schema
# gives the plain number ('partcad_utils/schema/partcad.json', where a test
# holds the two together). A material may compute any of them from its
# parameters ('density: "%1040 + 100 * butadiene%"', see 'partcad.cmf'), and
# what the expression comes to is held to the same range a number written out
# is: a parametric declaration whose 'max' a catalogue got wrong would
# otherwise hand an analysis a negative stiffness.
NUMBERS = {
    "density": {"exclusiveMinimum": 0},
    "viscosity": {"exclusiveMinimum": 0},
    "youngsModulus": {"exclusiveMinimum": 0},
    "poissonsRatio": {"minimum": 0, "exclusiveMaximum": 0.5},
    "yieldStrength": {"exclusiveMinimum": 0},
    "thermalConductivity": {"exclusiveMinimum": 0},
    "specificHeat": {"exclusiveMinimum": 0},
    "thermalExpansion": {"exclusiveMinimum": 0},
    "glassTransition": {"exclusiveMinimum": -273.15},
    "mu": {"minimum": 0},
    "ior": {"minimum": 1},
    "transmission": {"minimum": 0, "maximum": 1},
}

# The numbers that are a temperature, in degrees Celsius: the one quantity a
# material may write with its unit ('60 C', '333 K'), because it is the one PartCAD
# states in something other than SI.
TEMPERATURES = ("glassTransition",)

# What a material says about being printed on a filament printer, under its own
# 'fff:' mapping -- the subsection a part names its filament printer with, so
# that a material's printing facts and a printer's settings are found under the
# one name. Two figures, each a property of the substance laid down a bead at a
# time and nowhere stated by PartCAD for it (see 'partcad.print_limits'):
#
#   maxOverhangAngle  the steepest overhang, in degrees from vertical, a print
#                     in it holds up with nothing under it: 45 is the usual
#                     rule for PLA, a well-cooled one does more and an ABS less
#   maxBridge         the longest span, in mm, it bridges between two anchors
#                     without sagging
#
# What 'pc qual test''s 'printability' check holds a part made of the material
# to, unless the part states its own ('qual: topology: printability:'). Each has
# a range, as the numbers above do, and the schema gives the same one.
PRINT_NUMBERS = {
    "maxOverhangAngle": {"minimum": 0, "exclusiveMaximum": 90},
    "maxBridge": {"minimum": 0},
}

# The key a material's printing facts are under: a filament printer's.
PRINT_KEY = "fff"

_RANGE_WORDS = {
    "minimum": ("at least", lambda value, bound: value >= bound),
    "exclusiveMinimum": ("above", lambda value, bound: value > bound),
    "maximum": ("at most", lambda value, bound: value <= bound),
    "exclusiveMaximum": ("below", lambda value, bound: value < bound),
}


def _spells_a_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def read_numbers(config: dict) -> dict:
    """'config' with every number YAML handed over as text read as the number it spells.

    YAML 1.1 reads '69e9' - an exponent with no point or no sign - as text, and
    a material that wrote one was weighed and analysed at that number all the
    same, because every property here was read with 'float()'. It still is: a
    package that worked keeps working. 'pc lint' goes on reporting the text,
    since the schema asks for a number, and says how to write one. Only text
    that is nothing but a number is read so; an expression that could not be
    evaluated stays the text it was written as, and is refused below.
    """
    for key in NUMBERS:
        value = config.get(key)
        if isinstance(value, str) and "%" not in value and _spells_a_number(value.strip()):
            config[key] = float(value)
        elif isinstance(value, str) and "%" not in value and key in TEMPERATURES:
            from . import cae

            try:
                config[key] = cae.parse_temperature(value, key)
            except cae.CaeConfigError:
                pass  # Left as text, which 'number_problems' refuses.
    printing = config.get(PRINT_KEY)
    if isinstance(printing, dict):
        for key in PRINT_NUMBERS:
            value = printing.get(key)
            if isinstance(value, str) and "%" not in value and _spells_a_number(value.strip()):
                printing[key] = float(value)
    return config


def number_problems(config: dict) -> list:
    """What is wrong with the numbers a material's declaration states, once rendered, as clauses.

    Each has to be a number - an expression that could not be evaluated is
    still the text it was written as (see 'partcad.expr.resolve'), and a
    string where a density belongs is the fault, not something to read a
    number out of later - in the range 'NUMBERS' gives it.
    """
    problems = _range_problems(config, NUMBERS, "")
    printing = config.get(PRINT_KEY)
    if printing is not None and not isinstance(printing, dict):
        problems.append("its '%s' is %r, which is not a mapping of what it does on a printer" % (PRINT_KEY, printing))
    elif printing:
        unknown = sorted(str(key) for key in printing if key not in PRINT_NUMBERS)
        if unknown:
            problems.append(
                "its '%s' does not take %s; it takes %s"
                % (PRINT_KEY, ", ".join("'%s'" % key for key in unknown), ", ".join("'%s'" % k for k in PRINT_NUMBERS))
            )
        problems += _range_problems(printing, PRINT_NUMBERS, PRINT_KEY + ": ")
    problems += _friction_problems(config.get("friction"))
    return problems


def _friction_number(value) -> typing.Optional[float]:
    """A coefficient of friction as a number of at least nought, or None."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


def _friction_problems(table) -> list:
    """What is wrong with a material's 'friction:' table, once rendered, as clauses."""
    if table is None:
        return []
    if not isinstance(table, dict):
        return ["its 'friction' is %r, which is not a mapping of finishes to how it grips in each" % (table,)]
    problems = []
    for finish, entry in table.items():
        if not isinstance(entry, dict):
            problems.append("its 'friction' of '%s' is %r, which is not 'along' and 'across'" % (finish, entry))
            continue
        for key in ("along", "across"):
            if _friction_number(entry.get(key)) is None:
                problems.append(
                    "its 'friction' of '%s' says %r %s, which is not a coefficient of at least 0"
                    % (finish, entry.get(key), key)
                )
    return problems


def _range_problems(config: dict, numbers: dict, prefix: str) -> list:
    """What is wrong with the numbers 'config' states against 'numbers', as clauses naming '<prefix><key>'."""
    problems = []
    for key, bounds in numbers.items():
        value = config.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            problems.append("its '%s%s' is %r, which is text and not a number" % (prefix, key, value))
            continue
        for keyword, bound in bounds.items():
            words, holds = _RANGE_WORDS[keyword]
            if not holds(value, bound):
                problems.append(
                    "its '%s%s' is %s, and has to be %s %s" % (prefix, key, "%g" % value, words, "%g" % bound)
                )
    return problems


@telemetry.instrument()
class Material(cmf.Declaration):
    """One material of a package: a CMF declaration with the physical facts of a substance.

    'density' is in kg/m^3, the unit every density in PartCAD is in - a part's
    'physics', an export's 'density' parameter, and every simulation format a
    part is written into. One unit is what keeps a mass from being off by a
    factor nobody notices: a datasheet's 1.32 g/cm^3 is 1320 here, and there is
    no second spelling of it anywhere for that number to be mistaken for.
    """

    kind: str = "material"

    @property
    def color_claim(self) -> typing.Optional[str]:
        """The colour the material claims for its natural surface, as written, or None.

        A reference to a colour declaration: an unpainted aluminium part is
        whatever colour aluminium is, and a part made of it that states no colour
        of its own is that colour (see docs/design/cmf.md).
        """
        claim = self.config.get("color")
        return claim if isinstance(claim, str) and claim.strip() else None

    @property
    def formal(self) -> typing.Optional[str]:
        """The short formal name ('PLA'), or None.

        Falls back to nothing rather than to 'name': the object's own name is
        the address it is reached at, which a package is free to spell however
        it likes, and reporting it as though the package had stated a formal
        name would be inventing one.
        """
        return self.config.get("formal")

    @property
    def full(self) -> typing.Optional[str]:
        """The full name of the substance ('Polylactic Acid'), or None."""
        return self.config.get("full")

    @property
    def url(self) -> typing.Optional[str]:
        return self.config.get("url")

    @property
    def density(self) -> typing.Optional[float]:
        """Density in kg/m^3, or None if the package did not state one."""
        value = self.config.get("density")
        return None if value is None else float(value)

    @property
    def youngs_modulus(self) -> typing.Optional[float]:
        """Young's modulus in Pa, or None if the package did not state one.

        How stiff the substance is in tension: what an analysis of a part made
        of it deflects by. In Pa rather than the GPa a datasheet prints, for the
        reason a density is in kg/m^3: one unit, so that no number is off by a
        factor nobody notices (PLA is about 3.5e9, steel about 2.0e11).
        """
        value = self.config.get("youngsModulus")
        return None if value is None else float(value)

    @property
    def poissons_ratio(self) -> typing.Optional[float]:
        """Poisson's ratio, dimensionless, or None if the package did not state one."""
        value = self.config.get("poissonsRatio")
        return None if value is None else float(value)

    @property
    def yield_strength(self) -> typing.Optional[float]:
        """The stress in Pa past which the substance stops springing back, or None if none was stated.

        What an analysis holds a part made of it to: a part whose peak stress
        exceeds it is one that bends for good, or breaks.
        """
        value = self.config.get("yieldStrength")
        return None if value is None else float(value)

    @property
    def thermal_conductivity(self) -> typing.Optional[float]:
        """Thermal conductivity in W/(m*K), or None if the package did not state one.

        How readily heat crosses the substance: what a steady heat conduction
        analysis of a part made of it is solved with. Near room temperature, as
        a datasheet tabulates it; a conductivity that changes much with
        temperature is a different material at the other temperature, the way a
        fluid at another temperature is.
        """
        value = self.config.get("thermalConductivity")
        return None if value is None else float(value)

    @property
    def specific_heat(self) -> typing.Optional[float]:
        """Specific heat capacity in J/(kg*K), or None if the package did not state one."""
        value = self.config.get("specificHeat")
        return None if value is None else float(value)

    @property
    def thermal_expansion(self) -> typing.Optional[float]:
        """Coefficient of linear thermal expansion in 1/K, or None if the package did not state one.

        How much the substance shrinks as it cools, which is what pulls a print
        out of shape: PLA is about 6.8e-5.
        """
        value = self.config.get("thermalExpansion")
        return None if value is None else float(value)

    @property
    def glass_transition(self) -> typing.Optional[float]:
        """The glass transition temperature in degrees Celsius, or None if the package did not state one.

        Below it the substance is stiff, and shrinking puts a stress in it;
        above it it flows instead. PLA is about 60.
        """
        value = self.config.get("glassTransition")
        return None if value is None else float(value)

    @property
    def ior(self) -> typing.Optional[float]:
        """The refractive index, dimensionless, or None if the package did not state one.

        n_D, at the sodium line (589 nm), near room temperature: what a
        datasheet states (ISO 489, ASTM D542) - 1.586 for polycarbonate, 1.49
        for acrylic, 1.333 for water. It is the substance's, whatever pigment a
        part is made in, and it is what a part made of it is drawn with: how
        much light its surface reflects head on, ((n - 1) / (n + 1))^2 - the
        0.04 of 1.5, which is what a surface whose material states none
        reflects. A metal's index is a complex number, and its reflection the
        colour of its metal ('metallic' of a finish), so a metal states none.
        """
        value = self.config.get("ior")
        return None if value is None else float(value)

    @property
    def transmission(self) -> typing.Optional[float]:
        """How much of the light falling on the substance as it comes goes through it, 0 to 1, or None if not stated.

        The datasheet's luminous transmittance (ISO 13468-1, ASTM D1003) of its
        natural, unpigmented grade, as a fraction: 0.89 for a clear
        polycarbonate. Stated only for a substance that comes clear; one that
        states none is opaque. It is how a part made of it that states no
        colour of its own is drawn (see 'cmf.look_of'): a colour is a pigment,
        and a part in one is that colour's - opaque unless the colour says how
        clear it is.
        """
        value = self.config.get("transmission")
        return None if value is None else float(value)

    @property
    def is_fluid(self) -> bool:
        """Whether this is a fluid: a substance that states a viscosity.

        What a scene is filled with, and what a fluid-dynamics analysis meshes
        a part as -- never what a stress, a mode or a conduction analysis of a
        part made of it is solved with (see 'partcad.cae_material').
        """
        return self.viscosity is not None

    @property
    def viscosity(self) -> typing.Optional[float]:
        """Dynamic viscosity in Pa*s, or None if the package did not state one.

        What makes a substance a *fluid* worth filling a scene with (see
        'Scene.get_medium()'): how hard it resists being sheared, which is what
        a simulator's drag on a body moving through it is made of. Dynamic
        rather than kinematic viscosity, because that is what MuJoCo states and
        what a datasheet tabulates first; the kinematic one is this divided by
        'density', and stating both would be two numbers that can disagree.

        In SI, as every physical quantity PartCAD states is (only lengths and
        angles are millimetres and degrees), so that it goes into a simulation
        format as it was written: water at 15 degrees C is 0.001138 here, on its
        datasheet and in MuJoCo's '<option viscosity>' alike.
        """
        value = self.config.get("viscosity")
        return None if value is None else float(value)

    @property
    def mu(self) -> typing.Optional[float]:
        """The coefficient of sliding friction, or None if none was stated.

        Dimensionless, and the same number all three simulation formats state:
        SDFormat's ``<surface><friction><ode><mu>``, URDF's ``<gazebo><mu1>``
        and MJCF's first ``friction`` component. PartCAD calls it 'friction' as
        a shape property and 'mu' here, because that is what a datasheet and
        every one of those formats calls it.

        It is a property of a *pair* of surfaces in reality and of one surface
        in every simulator, which is the approximation all three formats make
        and this makes with them: what is stated is this material against a
        typical counterface, and the simulator combines the two sides its own
        way.
        """
        value = self.config.get("mu")
        return None if value is None else float(value)

    @property
    def friction(self) -> list:
        """How a surface of this material grips in each finish it can be given: '[(finish, along, across)]'.

        'finish' is the reference as the material wrote it, relative to its own
        package, and may name parameter values (':sanded;grit=120') for figures
        that hold for that instance alone; 'along' and 'across' are the
        coefficients of sliding friction along the surface's lay and at right
        angles to it (see 'partcad.face_friction', which matches a face's finish
        to these, and the finish's 'direction' parameter, which says where its
        lay runs).

        Friction is a property of a surface, and of what was done to it as much
        as of what it is: the same timber planed slides at 0.17 and sawn grips
        at 0.23. So the figures belong to the pair, and the package that
        introduces a material is the one that says them for every finish it can
        be given; 'mu' is what a surface of it grips with in any other. An entry
        that is not two numbers of at least nought says nothing, and 'pc lint'
        reports it (see 'number_problems').
        """
        table = self.config.get("friction")
        if not isinstance(table, dict):
            return []
        entries = []
        for finish, entry in table.items():
            if not isinstance(entry, dict):
                continue
            along, across = _friction_number(entry.get("along")), _friction_number(entry.get("across"))
            if along is None or across is None:
                continue
            entries.append((str(finish), along, across))
        return entries

    def printing(self) -> dict:
        """What the material says about being printed on a filament printer: its 'fff:' figures, as numbers.

        Only the figures it states ('PRINT_NUMBERS'): the steepest overhang it
        holds up, in degrees from vertical, and the longest bridge, in mm. Empty
        for a material that says nothing about printing, which is not a
        material that prints anything: it is one whose catalogue has not said.
        """
        printing = self.config.get(PRINT_KEY)
        if not isinstance(printing, dict):
            return {}
        return {key: float(printing[key]) for key in PRINT_NUMBERS if printing.get(key) is not None}

    @property
    def tags(self) -> list[str]:
        """What the material is good at, as the package chose to say it.

        Free-form on purpose. There is no controlled vocabulary of material
        properties that survives contact with real catalogues, and inventing one
        here would only mean packages could not say what they mean.
        """
        tags = self.config.get("tags")
        if not tags:
            return []
        if isinstance(tags, str):
            return [tags]
        return [str(tag) for tag in tags]

    def mass(self, volume: float) -> typing.Optional[float]:
        """The mass in kilograms of 'volume' mm^3 of this material.

        A volume is measured in mm^3 and a density is stated in kg/m^3, and
        'mass_properties.mass_of()' is the one place the two meet - the same
        function every part's derived mass goes through, so this answer and the
        one 'pc info' gives for a part cannot disagree.

        None when the material does not state a density: a made-up mass is
        worse than no mass, because nothing downstream can tell it apart from a
        measured one.
        """
        density = self.density
        if density is None:
            return None
        from .physics import mass_properties

        return mass_properties.mass_of(volume, density)

    def material_info(self) -> dict:
        """What this object is, as the '<label>: <value>' pairs 'pc info' prints.

        Named the way 'Software.software_info()' and 'Shape.shape_info()' are,
        and for the same reason: 'info' is the attribute a factory replaces, so
        the object's own half of the answer needs a name of its own.
        """
        info = self.cmf_info()
        info.pop("Errors", None)
        if self.color_claim:
            info["Color"] = self.color_claim
        if self.formal:
            info["Formal"] = self.formal
        if self.full:
            info["Full"] = self.full
        if self.desc:
            info["Desc"] = self.desc
        if self.density is not None:
            info["Density"] = "%g kg/m^3" % self.density
        if self.viscosity is not None:
            info["Viscosity"] = "%g Pa*s" % self.viscosity
        if self.youngs_modulus is not None:
            info["Youngs modulus"] = "%g Pa" % self.youngs_modulus
        if self.poissons_ratio is not None:
            info["Poissons ratio"] = "%g" % self.poissons_ratio
        if self.yield_strength is not None:
            info["Yield strength"] = "%g Pa" % self.yield_strength
        if self.thermal_conductivity is not None:
            info["Thermal conductivity"] = "%g W/(m*K)" % self.thermal_conductivity
        if self.specific_heat is not None:
            info["Specific heat"] = "%g J/(kg*K)" % self.specific_heat
        if self.thermal_expansion is not None:
            info["Thermal expansion"] = "%g 1/K" % self.thermal_expansion
        if self.glass_transition is not None:
            info["Glass transition"] = "%g C" % self.glass_transition
        if self.mu is not None:
            info["Mu"] = "%g" % self.mu
        if self.friction:
            info["Friction"] = [
                "%s: %g along, %g across" % (finish, along, across) for finish, along, across in self.friction
            ]
        if self.ior is not None:
            info["Ior"] = "%g" % self.ior
        if self.transmission is not None:
            info["Transmission"] = "%g" % self.transmission
        printing = self.printing()
        if "maxOverhangAngle" in printing:
            info["Printed overhang"] = "%g deg from vertical" % printing["maxOverhangAngle"]
        if "maxBridge" in printing:
            info["Printed bridge"] = "%g mm" % printing["maxBridge"]
        if self.tags:
            info["Tags"] = ", ".join(self.tags)
        if self.url:
            info["Url"] = self.url
        if self.errors:
            info["Errors"] = list(self.errors)
        return info

    def info(self) -> dict:
        return self.material_info()


def name_of(material) -> typing.Optional[str]:
    """What 'material' is called where a person reads it: a drawing's title block and a result's legend alike.

    Its full name ('Aluminium'), else its formal one ('Al'), else the name it
    is declared under - one rule for every place a material is named to a
    reader, so that a sheet and the legend of the same part cannot call it two
    things (review M8). None for no material.
    """
    if material is None:
        return None
    for said in (getattr(material, "full", None), getattr(material, "formal", None), getattr(material, "name", None)):
        if isinstance(said, str) and said.strip():
            return said.strip()
    return None


def lookup(ctx, ref: str, quiet: bool = False):
    """The (package, material) a fully qualified reference points at.

    Both are None when the reference resolves to nothing. Reported here, once,
    rather than by each caller: a mass calculation and a manufacturing quote ask
    the same question, and a reference that does not resolve is the same mistake
    either way.

    'quiet' is for the callers that are not the ones to report it - a provider
    deciding whether it can make something out of what was asked for, which asks
    the same question moments before the caller that *will* report it.

    Shaped exactly like 'software.lookup()', because a caller resolving a
    reference should not have to learn a second way of doing it per kind.
    """
    found = cmf.lookup(ctx, "material", ref, quiet=quiet)
    if found is None:
        # 'cmf.lookup' has already said why, unless it was asked not to. The
        # package is still answered where there is one.
        package_name, _name = cmf._split(ref, "")
        return (ctx.get_project(package_name) if ctx is not None else None), None
    return ctx.get_project(found.project_name), found


def analysis_of(material) -> dict:
    """What a material says about an analysis of anything made of it, under the implementation's names."""
    facts = {}
    for field, parameter in ANALYSIS_FROM_MATERIAL.items():
        value = getattr(material, field, None)
        if value is not None:
            facts[parameter] = value
    return facts


def physics_of(material) -> dict:
    """What a material says about the physics of anything made of it.

    Only the facts 'PHYSICS_FROM_MATERIAL' maps, under the PartCAD property
    names a shape would have stated them under itself - so that what arrives
    from a material and what a shape declares are the same vocabulary, and
    merging them is one dictionary update rather than a translation.
    """
    facts = {}
    for field, prop in PHYSICS_FROM_MATERIAL.items():
        value = getattr(material, field, None)
        if value is not None:
            facts[prop] = value
    return facts
