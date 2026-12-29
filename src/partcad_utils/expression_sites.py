#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where a declaration's '%...%' expressions are worked out, and over which values.

An expression is not worked out wherever a '%' is written: '%' is an ordinary
character in a URL and in prose, and a part's description that mentions a
percentage is no expression. Each kind of object has the fields its expressions
are worked out in, and the values they are worked out over -- its own
parameters, nearly always, and only when it declares some:

    a colour, a material, a finish
                every field but 'parameters', over its parameters, when it
                declares any ('partcad.cmf.with_parameters'). Made as the
                package loads: a parametric declaration named without values
                is its defaults.
    an interface
                'INTERFACE_SECTIONS', over its construction parameters, when it
                declares any ('Interface._resolve_expressions'); of its
                'parameters:', the freedom-of-movement half only.
    a part, an assembly, a sketch, a scene
                'SHAPE_SECTIONS', over its parameters, when it declares any (the
                same method, on 'WithPorts'); an alias's or an enrich's over the
                values of its 'with'. 'TRANSFORM_KEYS' whether it declares any
                or not ('shape_config.transform_of').
    a 'basic' part or sketch
                its dimensions ('BASIC_PART_KEYS', 'BASIC_SKETCH_KEYS'), when it
                declares parameters ('PartFactoryBasic', 'SketchFactoryBasic').
    a 'wall' part, a 'walls' scene
                'WALL_FIELDS', 'WALLS_SCENE_FIELDS', whether it declares
                parameters or not ('PartFactoryWall', 'SceneFactoryWalls').
    a part's 'visual:'
                the reference, over the part's parameters ('partcad.visual').
    a part's, an assembly's, a sketch's or a scene's 'requirements:'
                the required values ('REQUIREMENT_PARAMETER_FIELDS' of each
                parameter, and every value under 'REQUIREMENT_SECTIONS'), over
                its parameters whether it declares any or not, as its
                requirements are checked ('partcad.requirements'): a required
                value with an expression in it is a constraint on them.
    a scenario's 'validation:'
                every criterion of it ('VALIDATION_SECTIONS'), over the
                parameters of the object the scenario is of whether it declares
                any or not, as its result is judged ('partcad.validation'). What
                an expression comes to is a literal in a Python expression, so
                what the criterion then is says nothing to the schema.

    a scenario's conditions
                those that are a quantity ('CONDITION_KEYS'), over the same
                parameters, before anything reads them ('partcad.cae.of_shape',
                'partcad.simulation.of_shape'): what is handed to a solver, and
                what an answer is remembered by, is what they came to.

PartCAD reads this to know where to work an expression out, and so does 'pc
lint' ('assy_lint.check_expressions'), which works each one out with the
declaration's default values and reports what fails on the line and column it
is written at -- before anything loads the package, where PartCAD would say so
in a log and carry on with the text as it was written. A rule with a copy per
reader is a rule whose copies disagree about which '%' is an expression, and a
disagreement here is a finding on a description PartCAD never evaluates, or no
finding on a density PartCAD refuses.

What this cannot see is left out rather than guessed at: the names an inherited
interface is resolved with a second time ('Interface.instantiate' adds the
freedom of movement's defaults), what an alias or an enrich places and draws as
(its source's declaration, in another package), and anything a plugin's type
works out for itself.
"""

import copy
import typing

from . import cae_kinds, expr
from .parameters import has_value, is_movement_parameter, normalize_parameters, parameter_value, value_as_written

# The sections of an interface's declaration that '%...%' expressions are
# resolved in ('Interface.EXPRESSION_SECTIONS' is this).
#
# A list rather than "everything", because '%' is an ordinary character
# elsewhere: a percent-encoded URL and a description that mentions a
# percentage both contain pairs of them, and neither is an expression. What
# is here is what describes the connection - where its ports are, what it is
# built out of, what it mates with - which is what a parameter of an
# interface has anything to say about.
#
# 'parameters' is here so that the freedom of movement may be stated in
# terms of the values: an M4 screw 12mm long may be driven '%length - 2%'
# in. The construction half is exempted inside '_resolve_expressions',
# because that half is what the expressions are evaluated over.
#
# 'physics' is deliberately not here. It is a table of simulation constants
# rather than a description of the connection's shape, and every one of its
# two dozen numbers would have to accept an expression in the schema for
# 'pc lint' to agree with what is accepted here.
INTERFACE_SECTIONS = (
    "desc",
    "ports",
    "inherits",
    "implements",
    "mates",
    "parameters",
    "alias",
    "leadPort",
    "threadStep",
    "selfScrew",
    "multiConnect",
    "motion",
)

# The sections of a shape's declaration that '%...%' expressions are resolved
# in ('WithPorts.EXPRESSION_SECTIONS' is this).
#
# A shape's declaration is not an interface's: 'desc' is prose, 'fileUrl' is a
# URL that may be percent-encoded, and neither has parameters substituted into
# it. What a shape does declare about connections is where its ports are, which
# interfaces it implements, and - for an assembly - which of the ones inside it
# are its own ('map'); all three are worth writing in terms of the shape's own
# parameters, since an assembly parametrized by how many of something it holds
# names its nodes after them.
SHAPE_SECTIONS = ("ports", "implements", "map")

# Where a shape is moved and scaled to: worked out whether it declares
# parameters or not (see 'partcad.shape_config.TRANSFORM_KEYS').
TRANSFORM_KEYS = ("offset", "scale")

# A part's reference to the part it is drawn as ('partcad.visual.VISUAL_KEY').
VISUAL_KEY = "visual"

# The fields of a part's 'manufacturing:' worked out over its parameters: the
# part it is made from, and whether it is made at all
# ('partcad.part_config_manufacturing.resolved_source' and 'skip_of').
MANUFACTURING_KEY = "manufacturing"
MANUFACTURING_FIELDS = ("source", "skip")

# The dimensions of a 'basic' part and a 'basic' sketch
# ('partcad.basic_shapes.PART_KEYS' and 'SKETCH_KEYS').
BASIC_PART_KEYS = ("cuboid", "cylinder")
BASIC_SKETCH_KEYS = ("circle", "square", "rectangle", "slot", "inner")

# What a 'wall' part is built from ('partcad.part_factory_wall', its required
# and optional fields), and what a 'walls' scene stands its walls on
# ('partcad.scene_factory_walls').
WALL_FIELDS = ("length", "height", "radius", "openings", "thickness", "extendStart", "extendEnd")
WALLS_SCENE_FIELDS = ("sketch", "height", "thickness", "wall", "interiorWall")

# A shape's requirements ('partcad.requirements.SECTION'), and where in them a
# required value may be a constraint on its parameters: what each required
# parameter's declaration and value have to be, and every value of the
# sections below -- a physical property (its dimensions among them), where a
# port or an interface instance is, a price. Not a feature's sentence, which is prose, nor a
# parameter's 'type' or 'enum', which are names; nor the names of what is
# required (a port, an interface, an instance), which are matched as written.
REQUIREMENTS_KEY = "requirements"
REQUIREMENT_PARAMETER_FIELDS = ("min", "max", "default", "value")
REQUIREMENT_SECTIONS = ("physics", "ports", "interfaces", "price")
# And of a feature that says when it has to hold: every value of its conditions,
# and the criteria of what to expect then, which are Python as a 'validation:' is.
FEATURE_CONDITIONS = "conditions"
FEATURE_EXPECT = "expect"

# The sections of a shape holding named scenarios, each of which may state a
# 'validation:' -- an expression, a list of them or a map of names to them
# ('partcad.validation') -- by the path to the section. A scenario section may
# also be the one unnamed scenario itself ('partcad.cae.LEGACY_SCENARIO').
VALIDATION_KEY = "validation"
# Every kind of analysis but 'warpage', which is judged by the design's tolerance.
VALIDATION_SECTIONS = tuple((kind,) for kind in cae_kinds.NAMES if kind != "warpage") + (("qual", "sim"), ("simulate",))

# The conditions of a scenario that are a quantity, by the kind of analysis: what
# may be said over the object's parameters. Not the names among them - of what is
# held ('fix'), of a scene, of where the fluid is - nor what another scenario says
# ('CONDITION_FROM'), whose 'take:' is a criterion's expression.
CONDITION_KEYS = {
    "fea": ("load", "gravity"),
    "cfd": ("load", "disk", "flow", "speed", "offset", "stream", "reference"),
    "thermal": ("temperature", "heat", "convection"),
    "multibody": ("offset",),
}
# The sections holding the scenarios of each of those kinds, by the path to each.
CONDITION_SECTIONS = tuple((kind, (kind,)) for kind in CONDITION_KEYS) + (
    ("multibody", ("qual", "sim")),
    ("multibody", ("simulate",)),
)
CONDITION_FROM = "from"
CONDITION_TAKE = "take"

# The CMF sections, and the kind each declares.
CMF_SECTIONS = {"colors": "color", "materials": "material", "finishes": "finish"}

# The shape sections, and the kind each declares.
SHAPE_KINDS = {"parts": "part", "assemblies": "assembly", "sketches": "sketch", "scenes": "scene"}

# The types that are another declaration under a name of their own.
REFERENCE_TYPES = ("alias", "enrich")


class Site(typing.NamedTuple):
    """One string of a declaration that PartCAD works the expressions out of.

    ``path`` leads to it from the top of the document. ``key`` says it is the
    name of the last step rather than the value there: an inherited interface
    may be named by an expression ('m;size=%size%'). ``text`` is the string as
    PartCAD works it out -- for a colour, a material or a finish with its
    reserved escapes hidden (see 'expr.hide_escapes'). ``values`` are what its
    expressions are worked out over, with every parameter at its default.
    ``literal`` says each is put back as a literal of the Python expression that
    ``text`` is, so that ``text`` stays a text whatever one of them comes to.
    """

    kind: str
    name: str
    path: tuple
    key: bool
    text: str
    values: dict
    literal: bool = False


def sites(document) -> typing.Iterator[Site]:
    """Every string of a parsed 'partcad.yaml' whose '%...%' expressions PartCAD works out."""
    if not isinstance(document, dict):
        return
    for section, kind in CMF_SECTIONS.items():
        for name, config in _declarations(document, section):
            yield from _cmf(kind, section, name, config)
    for name, config in _declarations(document, "interfaces"):
        yield from _interface(name, config)
    for section, kind in SHAPE_KINDS.items():
        for name, config in _declarations(document, section):
            yield from _shape(kind, section, name, config)


def _declarations(document: dict, section: str):
    declarations = document.get(section)
    if not isinstance(declarations, dict):
        return
    for name, config in declarations.items():
        if isinstance(config, dict):
            # The name as YAML gave it, which is what the path to it steps
            # through: a declaration named '2020' is under the key 2020.
            yield name, config


def _defaults(parameters) -> dict:
    """A parameter section, normalized as PartCAD normalizes it, on a copy."""
    if not isinstance(parameters, dict):
        return {}
    return normalize_parameters(copy.deepcopy(parameters))


def _values(parameters) -> dict:
    """What every parameter with a value is built with: 'partcad.config.parameter_values'."""
    return {name: parameter_value(declared) for name, declared in _defaults(parameters).items() if has_value(declared)}


def _cmf(kind: str, section: str, name: str, config: dict):
    declared = _defaults(config.get("parameters"))
    if not declared:
        return
    # Every declaration in the section, a value or none ('cmf.with_parameters').
    values = {param: parameter_value(each) for param, each in declared.items() if isinstance(each, dict)}
    for key, value in config.items():
        if key != "parameters":
            yield from _strings(kind, name, (section, name, key), value, values, hide=True)


def _interface(name: str, config: dict):
    parameters = config.get("parameters")
    parameters = parameters if isinstance(parameters, dict) else {}
    construction = {param: each for param, each in parameters.items() if not is_movement_parameter(param, each)}
    values = _values(construction)
    if not values:
        return
    for key in INTERFACE_SECTIONS:
        if key not in config:
            continue
        if key == "parameters":
            # The construction half is what the expressions are worked out over.
            for param, each in parameters.items():
                if param not in construction:
                    yield from _strings("interface", name, ("interfaces", name, key, param), each, values)
            continue
        yield from _strings("interface", name, ("interfaces", name, key), config[key], values)


def _as_written(value):
    """A value from a reference's 'with', as the number it spells if it is one ('partcad.port._as_written')."""
    if not isinstance(value, str):
        return value
    for parse in (int, float):
        try:
            return parse(value)
        except ValueError:
            pass
    return value


def _shape(kind: str, section: str, name: str, config: dict):
    def fields(keys, values):
        for key in keys:
            if key in config:
                yield from _strings(kind, name, (section, name, key), config[key], values)

    object_type = config.get("type")
    if object_type in REFERENCE_TYPES:
        # What an alias and an enrich place their own ports with: the values of
        # their 'with' ('WithPorts.declared_construction_params').
        given = config.get("with")
        values = {param: _as_written(value) for param, value in given.items()} if isinstance(given, dict) else {}
        if values:
            yield from fields(SHAPE_SECTIONS, values)
        # Its manufacturing over what it declares and then what its 'with'
        # hands on, read as 'part_config_manufacturing.instance_values' reads
        # it: a quoted "false" is false there, where a port takes it as text.
        written = {param: value_as_written(value) for param, value in given.items()} if isinstance(given, dict) else {}
        yield from _manufacturing(kind, section, name, config, {**_values(config.get("parameters")), **written})
        return

    values = _values(config.get("parameters"))
    if values:
        yield from fields(SHAPE_SECTIONS, values)
    yield from fields(TRANSFORM_KEYS, values)
    yield from _requirements(kind, section, name, config, values)
    yield from _validations(kind, section, name, config, values)
    yield from _conditions(kind, section, name, config, values)
    yield from _manufacturing(kind, section, name, config, values)
    if kind == "part":
        yield from fields((VISUAL_KEY,), values)
        if object_type == "basic" and values:
            yield from fields(BASIC_PART_KEYS, values)
        elif object_type == "wall":
            yield from fields(WALL_FIELDS, values)
    elif kind == "sketch" and object_type == "basic" and values:
        yield from fields(BASIC_SKETCH_KEYS, values)
    elif kind == "scene" and object_type == "walls":
        yield from fields(WALLS_SCENE_FIELDS, values)


def _manufacturing(kind: str, section: str, name: str, config: dict, values: dict):
    """A part's 'manufacturing:' 'source' and 'skip', where either says '%...%' (see 'MANUFACTURING_FIELDS').

    A reference's escapes are not expressions, as they are not where PartCAD
    works the source out.
    """
    manufacturing = config.get(MANUFACTURING_KEY)
    if kind != "part" or not isinstance(manufacturing, dict):
        return
    for key in MANUFACTURING_FIELDS:
        if key in manufacturing:
            yield from _strings(
                kind, name, (section, name, MANUFACTURING_KEY, key), manufacturing[key], values, hide=key == "source"
            )


def _requirements(kind: str, section: str, name: str, config: dict, values: dict):
    """Every required value of a shape's 'requirements:' with an expression in it (see 'REQUIREMENT_SECTIONS')."""
    required = config.get(REQUIREMENTS_KEY)
    if not isinstance(required, dict):
        return
    path = (section, name, REQUIREMENTS_KEY)
    parameters = required.get("parameters")
    if isinstance(parameters, dict):
        for param, fields in parameters.items():
            if not isinstance(fields, dict):
                continue
            for field in REQUIREMENT_PARAMETER_FIELDS:
                if field in fields:
                    yield from _values_of(kind, name, path + ("parameters", param, field), fields[field], values)
    features = required.get("features")
    for feature, said in features.items() if isinstance(features, dict) else ():
        if not isinstance(said, dict):
            continue
        where = path + ("features", feature)
        conditions, expect = said.get(FEATURE_CONDITIONS), said.get(FEATURE_EXPECT)
        yield from _values_of(kind, name, where + (FEATURE_CONDITIONS,), conditions, values)
        yield from _criteria_of(kind, name, where + (FEATURE_EXPECT,), expect, values)
    for key in REQUIREMENT_SECTIONS:
        entries = required.get(key)
        if not isinstance(entries, dict):
            continue
        for entry, value in entries.items():
            if key == "interfaces" and (
                isinstance(value, str) or (isinstance(value, list) and all(isinstance(item, str) for item in value))
            ):
                # Instance names, matched as written.
                continue
            yield from _values_of(kind, name, path + (key, entry), value, values)


def _validations(kind: str, section: str, name: str, config: dict, values: dict):
    """Every criterion of a shape's scenarios with an expression in it (see 'VALIDATION_SECTIONS')."""
    for steps in VALIDATION_SECTIONS:
        scenarios = config
        for step in steps:
            scenarios = scenarios.get(step) if isinstance(scenarios, dict) else None
        if not isinstance(scenarios, dict):
            continue
        path = (section, name) + steps
        # The unnamed form states it beside its conditions.
        stated = [(path + (VALIDATION_KEY,), scenarios.get(VALIDATION_KEY))]
        stated += [
            (path + (scenario, VALIDATION_KEY), entry.get(VALIDATION_KEY))
            for scenario, entry in scenarios.items()
            if isinstance(entry, dict) and scenario != VALIDATION_KEY
        ]
        for where, validation in stated:
            yield from _criteria_of(kind, name, where, validation, values)


def _conditions(kind: str, section: str, name: str, config: dict, values: dict):
    """Every condition of a shape's scenarios with an expression in it (see 'CONDITION_KEYS')."""
    for analysis, steps in CONDITION_SECTIONS:
        scenarios = config
        for step in steps:
            scenarios = scenarios.get(step) if isinstance(scenarios, dict) else None
        if not isinstance(scenarios, dict):
            continue
        path = (section, name) + steps
        keys = CONDITION_KEYS[analysis]
        # The unnamed form states them where the others state their scenarios.
        unnamed = any(key in scenarios for key in keys)
        for where, scenario in [(path, scenarios)] if unnamed else [(path + (n,), s) for n, s in scenarios.items()]:
            for key in keys if isinstance(scenario, dict) else ():
                yield from _condition_of(kind, name, where + (key,), scenario.get(key), values)


def _condition_of(kind: str, name: str, path: tuple, value, values: dict):
    if isinstance(value, dict) and CONDITION_FROM in value:
        yield from _criteria_of(kind, name, path + (CONDITION_TAKE,), value.get(CONDITION_TAKE), values)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _condition_of(kind, name, path + (key,), item, values)
    else:
        yield from _values_of(kind, name, path, value, values)


def _criteria_of(kind: str, name: str, path: tuple, stated, values: dict):
    """Every criterion at or under 'path' with a '%...%' in it, where '%%' is the remainder of a division."""
    for site in _values_of(kind, name, path, stated, values):
        if expr.in_criterion(site.text):
            yield site._replace(literal=True)


def _values_of(kind: str, name: str, path: tuple, value, values: dict):
    """Every string at or under 'path' with an expression in it, and none of the keys: a requirement's values."""
    if isinstance(value, str):
        if expr.PATTERN.search(value) is not None:
            yield Site(kind, str(name), path, False, value, values)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _values_of(kind, name, path + (key,), item, values)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _values_of(kind, name, path + (index,), item, values)


def _strings(kind: str, name: str, path: tuple, value, values: dict, hide: bool = False):
    """Every string at or under 'path' with an expression in it, mapping keys included ('expr.resolve').

    'hide' hides the reserved escapes of each string first, as a colour's, a
    material's and a finish's fields are hidden ('expr.hide_escapes'); the path
    goes on naming the keys as they are written.
    """
    if isinstance(value, str):
        text = expr.hide_escapes(value) if hide else value
        if expr.PATTERN.search(text) is not None:
            yield Site(kind, str(name), path, False, text, values)
    elif isinstance(value, dict):
        for key, item in value.items():
            text = expr.hide_escapes(key) if hide else key
            if isinstance(text, str) and expr.PATTERN.search(text) is not None:
                yield Site(kind, str(name), path + (key,), True, text, values)
            yield from _strings(kind, name, path + (key,), item, values, hide)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(kind, name, path + (index,), item, values, hide)
