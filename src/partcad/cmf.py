#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""CMF: the colour, the material and the finish of what a product is made of.

Three kinds of one declaration (see docs/design/cmf.md). A package declares
them under 'colors:', 'materials:' and 'finishes:', addresses each as
'<package>:<name>', and every one of them says the same things about itself:

- 'display': how to draw it - a hint, never a claim. For a colour, any CSS
  colour ('#c91a09', 'oklch(52% 0.19 33)', 'firebrick') or the reference of
  another colour whose display it takes, and in its long form the light it
  gives off ('emission') and lets through ('transmission'); for a material, the
  look of the substance as it comes; for a finish, '{roughness, metallic,
  specular}' for a 3D view.
- 'manufacturable': whether the declaration is a claim that this can be
  sourced or made as declared. True unless it says otherwise: a colour that is
  only a picture - '//builtin/color:rgba' - says 'false'.
- 'ids': what other systems call it ({'ldraw': '71', 'bricklink': '86', ...}),
  which is how a converter maps another tool's names onto it.
- 'parameters': a declaration may be parametric, and its fields are rendered
  with the values a reference gives ('rgba;color=C91A09FF').
- 'aliases': other names of itself; and 'type: alias' with a 'source:' makes the
  declaration another name for one elsewhere.
- 'type: enrich' with a 'source:' (and the source's parameter values in
  'with:') makes it a declaration of its own, under its own name, made from the
  instance it names: every field of that one but what names it rather than the
  thing ('ENRICH_EXCLUDED'), and its own fields on top (see 'enriched').

A material adds its physical facts (see 'material.py') - its refractive index
('ior') and how much light it lets through as it comes ('transmission') among
them - and may claim a colour for its natural surface ('color:'), and how a
surface of it grips in each finish it can be given ('friction:', see
'Material.friction'); a finish adds nothing PartCAD computes with, beyond the
'direction' of its lay on a face, a parameter. A colour's display may also be
an image - a texture its surfaces are drawn with - which is
'partcad.cmf_texture''s to read.

A reference to a declaration is canonicalised before it becomes part of an
item's name ('canonical'): its aliases followed, a relative reference made
absolute against the package that wrote it, and its name escaped as
'partcad_utils.utils.RESERVED_IN_NAMES' says. That is what makes two packages
that alias one vendor colour differently name the same item.
"""

import copy
import os
import sys
import typing

from partcad_utils.parameters import parameter_value
from partcad_utils.utils import escape_name, format_parameterized_name, parse_parameterized_name, resolve_resource_path

from . import cmf_texture
from . import logging as pc_logging
from . import output

# The wrappers directory is on the path for anything that imports 'partcad'
# (see 'shape.py'); said again so that this module stands on its own.
_WRAPPERS = os.path.join(os.path.dirname(__file__), "wrappers")
if _WRAPPERS not in sys.path:
    sys.path.append(_WRAPPERS)
import css_color  # noqa: E402  # pyright: ignore[reportMissingImports]

if typing.TYPE_CHECKING:
    from .assembly import Assembly
    from .context import Context
    from .shape import Shape

# The three kinds, in the order CMF names them and every view lists them.
KINDS = ("color", "material", "finish")
SECTIONS = {"color": "colors", "material": "materials", "finish": "finishes"}

# The object-type parameters every part and every assembly type accepts (see
# docs/design/cmf.md, "Where CMF comes from"). The first three name a
# declaration of their own kind; 'sourceCmf' says what of the CMF the source
# states is kept ('keep', 'drop', or a list of the components to drop), and
# 'cmfConvention' which converter reads the source's CMF.
SOURCE_CMF = "sourceCmf"
CONVENTION = "cmfConvention"
TYPE_PARAMETERS = KINDS + (SOURCE_CMF, CONVENTION)
SOURCE_CMF_KEEP = "keep"
SOURCE_CMF_DROP = "drop"

# The display-only colour anybody can name to colour a picture without claiming
# anything: '//builtin/color:rgba;color=RRGGBBAA'. PartCAD's own, because PartCAD
# writes it - for a hex or CSS colour, and for a source's colour nothing claims -
# and a reference it writes has to resolve wherever it is read, with or without
# the public index at hand (see 'output.BUILTIN_COLOR_PACKAGE').
RGBA = output.BUILTIN_COLOR_PACKAGE + ":rgba"


class Declaration:
    """One colour, material or finish of a package."""

    kind: str = "cmf"

    def __init__(
        self,
        name: str,
        project_name: str,
        config: typing.Optional[dict] = None,
        base_name: typing.Optional[str] = None,
        parameter_values: typing.Optional[dict] = None,
        config_dir: typing.Optional[str] = None,
    ) -> None:
        config = config if config is not None else {}
        self.name = name
        self.project_name = project_name
        self.config = config
        # The directory of the package that declares it, which a file it names
        # - a colour's image (see 'partcad.cmf_texture') - is read from.
        self.config_dir = config_dir
        # What it was declared as, and with which values, when it is an
        # instance of a parametric declaration ('rgba;color=C91A09FF'). Given
        # by whoever declares it where it can be: a declaration's own name may
        # hold a character a reference reserves ('a;b'), and parsing the name
        # back would read that as values.
        if base_name is None:
            base_name, parameter_values = parse_parameterized_name(name)
        self.base_name, self.parameter_values = base_name, dict(parameter_values or {})
        desc = config.get("desc", "")
        self.desc = desc.strip() if isinstance(desc, str) else desc
        self.errors: list = []
        # The canonical reference of the instance an enrich is made from, set
        # by whoever made it (see 'Project.get_cmf'); None for any other.
        self.enriches: typing.Optional[str] = None

    def error(self, msg: str) -> None:
        # Said once: 'display()' is asked again on every read of a part that
        # uses this declaration, cached reads included, and one fault is one.
        if msg in self.errors:
            return
        self.errors.append(msg)
        pc_logging.error("%s: %s: %s" % (self.project_name, self.name, msg))

    @property
    def url(self) -> typing.Optional[str]:
        return self.config.get("url")

    @property
    def is_alias(self) -> bool:
        """Whether this is another name for a declaration elsewhere ('type: alias')."""
        return self.config.get("type") == "alias"

    @property
    def is_enrich(self) -> bool:
        """Whether this is a declaration of its own made from another ('type: enrich')."""
        return self.config.get("type") == "enrich"

    @property
    def source(self) -> typing.Optional[str]:
        """What an alias or an enrich names, as written - relative to this declaration's package."""
        source = self.config.get("source")
        return source if isinstance(source, str) and source else None

    @property
    def display_text(self) -> typing.Optional[str]:
        """The 'display' as written, or None."""
        display = self.config.get("display")
        return display if isinstance(display, str) and display.strip() else None

    def display_words(self) -> typing.Optional[str]:
        """The 'display' as 'pc info' and 'pc list' say it, or None."""
        return self.display_text

    @property
    def ids(self) -> dict:
        """What other systems call this, as '{system: identifier}', every identifier a string.

        A system with several identifiers for it - LEGO's white is both 1 and
        426 - has them as a list of strings.
        """
        ids = self.config.get("ids")
        if not isinstance(ids, dict):
            return {}
        result = {}
        for system, identifier in ids.items():
            if isinstance(identifier, (list, tuple)):
                listed = [str(each) for each in identifier if each is not None]
                if listed:
                    result[str(system)] = listed
            elif identifier is not None:
                result[str(system)] = str(identifier)
        return result

    @property
    def manufacturable(self) -> bool:
        """Whether this is a claim that it can be sourced or made as declared. True unless it says not."""
        value = self.config.get("manufacturable", True)
        return value if isinstance(value, bool) else True

    @property
    def aliases(self) -> list:
        aliases = self.config.get("aliases")
        if not aliases:
            return []
        if isinstance(aliases, str):
            return [aliases]
        return [str(alias) for alias in aliases]

    def reference(self) -> str:
        """This declaration's canonical reference: its package, its escaped name, its values."""
        # The values formatted on their own: 'format_parameterized_name' reads
        # the name it is handed, which would decode the escapes just made.
        values = format_parameterized_name("", self.parameter_values) if self.parameter_values else ""
        return "%s:%s%s" % (self.project_name, escape_name(self.base_name), values)

    def cmf_info(self) -> dict:
        """What every kind of declaration says about itself, as 'pc info' prints it."""
        info: dict[str, typing.Any] = {"Path": self.project_name, "Name": self.name, "Kind": self.kind}
        if self.is_alias:
            info["Alias of"] = self.source
        if self.enriches:
            info["Enriches"] = self.enriches
        if self.desc:
            info["Desc"] = self.desc
        if self.display_words() is not None:
            info["Display"] = self.display_words()
        info["Manufacturable"] = "yes" if self.manufacturable else "no (display only)"
        if self.ids:
            info["Ids"] = ", ".join(
                "%s: %s" % (system, " / ".join(ids) if isinstance(ids, list) else ids)
                for system, ids in sorted(self.ids.items())
            )
        if self.aliases:
            info["Aliases"] = ", ".join(self.aliases)
        if self.url:
            info["Url"] = self.url
        if self.errors:
            info["Errors"] = list(self.errors)
        return info

    def info(self) -> dict:
        return self.cmf_info()

    def matches(self, keyword: str) -> bool:
        if not keyword:
            return False
        keyword = keyword.lower()
        return keyword in self.name.lower() or keyword in str(self.config).lower()


def _fraction(value) -> typing.Optional[float]:
    """A number from 0 to 1 a declaration states, held to that range; None for anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return max(0.0, min(1.0, float(value)))


class Color(Declaration):
    """A colour a product can be made in.

    Its 'display' is a CSS colour, another colour's reference, or the long form,
    '{color, image, size, emission, transmission}': what it is drawn in (or with),
    the light a surface in it gives off - a strength, in its own colour, or a CSS
    colour it glows in - and how much of the light falling on it goes through,
    from 0 to 1. A colour that says no 'transmission' is opaque, as a pigment
    makes a part: a clear or a tinted colour says how clear it is.
    """

    kind = "color"

    @property
    def image_display(self) -> typing.Optional[dict]:
        """The 'display' that names an image to draw the colour with (see 'partcad.cmf_texture'), or None."""
        return cmf_texture.image_display(self.config)

    @property
    def display_form(self) -> dict:
        """The long form of the 'display', or {} where it is written short."""
        display = self.config.get("display")
        return display if isinstance(display, dict) else {}

    @property
    def display_text(self) -> typing.Optional[str]:
        """What the colour is drawn in, as written: the short form, or the long form's 'color' where no image is named."""
        display = self.config.get("display")
        if isinstance(display, dict) and self.image_display is None:
            display = display.get("color")
        return display if isinstance(display, str) and display.strip() else None

    @property
    def transmission(self) -> typing.Optional[float]:
        """How much of the light falling on it goes through, 0 (opaque) to 1 (clear); None if not said."""
        return _fraction(self.display_form.get("transmission"))

    @property
    def emission_said(self):
        """The 'emission' as written - a strength from 0, or a CSS colour - or None."""
        emission = self.display_form.get("emission")
        if isinstance(emission, bool):
            return None
        if isinstance(emission, (int, float)):
            return max(0.0, float(emission))
        return emission if isinstance(emission, str) and emission.strip() else None

    def display_words(self) -> typing.Optional[str]:
        words = cmf_texture.describe(self) or self.display_text
        extra = []
        emission = self.emission_said
        if emission is not None:
            extra.append("emission %s" % (("%g" % emission) if isinstance(emission, float) else emission))
        if self.transmission is not None:
            extra.append("transmission %g" % self.transmission)
        if extra:
            return ", ".join(([words] if words else []) + extra)
        return words


class Finish(Declaration):
    """A finish a surface can be given: a process, a gloss, a surface specification ('ids')."""

    kind = "finish"

    def _display_number(self, key: str) -> typing.Optional[float]:
        display = self.config.get("display")
        if not isinstance(display, dict):
            return None
        value = display.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return max(0.0, min(1.0, float(value)))

    @property
    def display_text(self) -> typing.Optional[str]:
        return None

    @property
    def roughness(self) -> typing.Optional[float]:
        """How rough the surface looks, 0 (mirror) to 1 (matte), for a 3D view; None if not said."""
        return self._display_number("roughness")

    @property
    def metallic(self) -> typing.Optional[float]:
        """How metallic it looks, 0 to 1, for a 3D view; None if not said."""
        return self._display_number("metallic")

    @property
    def specular(self) -> typing.Optional[float]:
        """How strong its specular reflection is, 0 (none) to 1 (what its material's index gives it); None if not said."""
        return self._display_number("specular")

    def cmf_info(self) -> dict:
        info = super().cmf_info()
        hints = []
        for hint in FINISH_HINTS:
            value = getattr(self, hint)
            if value is not None:
                hints.append("%s %g" % (hint, value))
        if hints:
            info["Display"] = ", ".join(hints)
        return info


# What a finish's display says of how its surface looks, in the order every view says it.
FINISH_HINTS = ("roughness", "metallic", "specular")
# And what a colour's or a material's says beyond its colour: what 'look_of' answers.
LOOK_HINTS = ("ior", "transmission", "emission")


def normalize(kind: str, config) -> dict:
    """A declaration as written - the short form included - as the mapping it stands for.

    The short form of a colour is its display ('red: "#C91A09"'), of a finish its
    description, and of a material its full name (see 'material_config').
    """
    if config is None:
        return {}
    if isinstance(config, str):
        if kind == "color":
            return {"display": config}
        if kind == "material":
            return {"full": config}
        return {"desc": config}
    return config


def instance_key(name: str, values: typing.Optional[dict]) -> str:
    """The key a declaration's instance is kept under in its package: 'name' itself, or with the values.

    The name escaped before the values are added, so that a name holding a
    character a reference reserves ('a;b') is not read back as values: the key
    is the reference's own spelling of the instance (see 'Declaration.reference').
    """
    if not values:
        return name
    return escape_name(name) + format_parameterized_name("", values)


def _masked(value, mask: bool):
    """'value' with every reserved escape in its strings hidden from the expression syntax, or shown again.

    See 'partcad_utils.expr.hide_escapes', which 'pc lint' hides them with too.
    """
    from . import expr

    return expr.hide_escapes(value) if mask else expr.show_escapes(value)


def with_parameters(config: dict, values: dict, object_name: str) -> dict:
    """The declaration of the instance 'values' name: its parameters set, its fields rendered.

    Every string field may name a parameter in PartCAD's own expression syntax
    ('%color%', see 'partcad.expr'), which is how '//builtin/color:rgba' turns
    'color=C91A09FF' into its display. Not Jinja2's: 'partcad.yaml' is rendered
    as a template before it is read, long before any reference gives a value.
    """
    from . import expr
    from .config import apply_parameter_values

    instance = copy.deepcopy(config)
    parameters = instance.get("parameters") or {}
    apply_parameter_values(parameters, values, object_name)
    context = {name: parameter_value(declared) for name, declared in parameters.items() if isinstance(declared, dict)}
    for key, value in list(instance.items()):
        if key != "parameters":
            instance[key] = _masked(expr.resolve(_masked(value, True), context, object_name), False)
    return instance


# What an enrich does not take from the instance it is made from: what makes
# that one a reference or a template rather than saying anything about the
# thing - 'type', 'source', 'with', 'parameters' - and what names the source
# rather than whatever is made from it. 'aliases' are the source's other names
# in its own package, and an enrich publishes its own if it has any. 'ids' are
# what another system calls the source, and an id names one declaration: a
# converter matching a STEP file's or LDraw's name against them would otherwise
# find two declarations under one id, and which it took would depend on the
# order it looked. An enrich states the ids it answers to itself, which is how
# a converter's package gives a catalogue's values its own system's numbers.
# 'name' and 'orig_name' are what normalizing a declaration writes into it.
ENRICH_EXCLUDED = frozenset({"type", "source", "with", "parameters", "aliases", "ids", "name", "orig_name"})


class EnrichCycleError(ValueError):
    """An enrich that is, through the declarations it is made from, made from itself."""

    def __init__(self, kind: str, chain: list):
        self.kind = kind
        self.chain = list(chain)
        super().__init__(
            "The %s '%s' is an enrich that leads back to itself: %s"
            % (NOUNS.get(kind, kind), self.chain[0], " -> ".join(self.chain))
        )


def is_enrich(config) -> typing.TypeGuard[dict]:
    """Whether a declaration, as written, is an enrich."""
    return isinstance(config, dict) and config.get("type") == "enrich"


def enrich_source_reference(source: str, values, relative_to: str) -> str:
    """The absolute reference of the instance an enrich names: its 'source', with the values of its 'with'.

    A value in 'with' wins over one the source names itself, as an outer
    reference's always does (see 'format_parameterized_name'). Each is spelled
    the way an expression writes a value into a name ('partcad.expr.format_value'),
    so that a computed 0.2 and a written '0.2' ask for one instance.
    """
    from . import expr

    package, item = _split(source, relative_to)
    base, named = parse_parameterized_name(item)
    for key, value in (values or {}).items():
        if isinstance(value, (list, tuple)):
            named[str(key)] = [expr.format_value(each) for each in value]
        else:
            named[str(key)] = expr.format_value(value)
    # The name escaped whether or not there are values to add: this is a
    # reference, read again by 'lookup', and 'instance_key' leaves a name with
    # no values as it is - a storage key, in which ':a%3Bb' would be 'a;b',
    # the declaration 'a' asked for with a value 'b'.
    given = format_parameterized_name("", named) if named else ""
    return "%s:%s%s" % (package, escape_name(base), given)


def _absolute(ref: str, relative_to: str) -> str:
    return "%s:%s" % _split(ref, relative_to)


def enriched(kind: str, own: dict, source) -> tuple:
    """'(configuration, display inherited)' of an enrich of 'source', a declaration's instance.

    Every field 'source' has but those 'ENRICH_EXCLUDED' names, with the
    references among them made absolute against the source's package - a
    material's 'color' claim, the finishes its 'friction' table names, and a
    'display' naming a colour - so that they go on naming what they named
    where the enrich is; then everything 'own' states, which wins. 'display inherited' says the display came from the
    source, so that an image it names is read where the source keeps it.
    """
    inherited = {key: copy.deepcopy(value) for key, value in source.config.items() if key not in ENRICH_EXCLUDED}
    package = source.project_name
    claim = inherited.get("color")
    if kind == "material" and isinstance(claim, str) and claim.strip():
        inherited["color"] = _absolute(claim.strip(), package)
    display = inherited.get("display")
    if kind != "finish" and isinstance(display, str) and display.strip() and css_color.parse(display) is None:
        inherited["display"] = _absolute(display.strip(), package)
    friction = inherited.get("friction")
    if kind == "material" and isinstance(friction, dict):
        inherited["friction"] = {
            _absolute(finish.strip(), package) if isinstance(finish, str) else finish: entry
            for finish, entry in friction.items()
        }
    configuration = dict(inherited)
    configuration.update(own)
    return configuration, "display" in inherited and "display" not in own


def in_full(ctx: typing.Optional["Context"], kind: str, value, relative_to: str):
    """'value', the 'kind' an object of package 'relative_to' states, as a reference that means the same in any package.

    What leaves the package has to: 'store:black' and ':red' are read against the
    package they are written in, and whoever makes the object is in another one.
    A bare name is a reference where the package declares it, and otherwise the
    word it is - 'none', or a colour from before colours were declarations.
    Nothing is loaded to say so, and an alias stays the alias it is.
    """
    if not isinstance(value, str) or not value.strip():
        return value
    value = value.strip()
    if ":" in value.partition(";")[0] or lookup(ctx, kind, value, relative_to, quiet=True, follow=False) is not None:
        return _absolute(value, relative_to)
    return value


def listed(ctx: typing.Optional["Context"], kind: str, value: str, names, relative_to: str) -> typing.Optional[str]:
    """Which of 'names', the ones package 'relative_to' lists of a 'kind', is 'value' ('in_full'); None if none of them.

    By name, and then by what the names stand for: an alias of a colour is that
    colour. Two colours that two packages declare are two colours, whatever they
    are called. What comes back is the name as it is listed, which is the one its
    package knows.

    A word is that word, and not what the other package declares by it. A
    colour's is also the display-only colour it is read as everywhere
    ('canonical'), which who has one like it may list.
    """
    names = [name for name in names if isinstance(name, str)]
    if value in names:
        return value
    if ":" not in value:
        if kind != "color" or css_color.parse(value) is None:
            return None
        meant = canonical(None, kind, value)
    else:
        meant = canonical(ctx, kind, value, relative_to)
    return next((name for name in names if canonical(ctx, kind, name, relative_to) == meant), None)


def _split(ref: str, relative_to: str) -> tuple:
    """'(package, name with its parameters)' of a reference written in 'relative_to'.

    A bare name and ':name' are both the writing package's own.
    """
    package, name = resolve_resource_path(relative_to or "", ref)
    return package, name


def lookup(
    ctx: typing.Optional["Context"],
    kind: str,
    ref: typing.Optional[str],
    relative_to: str = "",
    quiet: bool = False,
    follow: bool = True,
):
    """The declaration of 'kind' that 'ref' names, written in package 'relative_to', or None.

    Aliases are followed unless 'follow' is False, so what comes back is the
    declaration that says what the thing is. An alias that leads back to itself
    is reported and resolves to nothing.
    """
    if not isinstance(ref, str) or not ref:
        if not quiet:
            pc_logging.error("The %s reference %r names nothing" % (kind, ref))
        return None
    seen = set()
    current_ref, current_package = ref, relative_to
    while True:
        package_name, name = _split(current_ref, current_package)
        project = ctx.get_project(package_name) if ctx is not None else None
        if project is None:
            if not quiet:
                pc_logging.error("The %s '%s' is not found: no package '%s'" % (kind, ref, package_name))
            return None
        declaration = project.get_cmf(kind, name, quiet=quiet)
        if declaration is None or not follow or not declaration.is_alias:
            return declaration
        key = (declaration.project_name, declaration.name)
        if key in seen:
            if not quiet:
                pc_logging.error("The %s '%s' is an alias that leads back to itself" % (kind, ref))
            return None
        seen.add(key)
        if declaration.source is None:
            if not quiet:
                declaration.error("is an alias with no 'source'")
            return None
        current_ref, current_package = declaration.source, declaration.project_name


# What a log line calls each kind of declaration.
NOUNS = {"color": "colour", "material": "material", "finish": "finish"}


def why_unresolved(
    ctx: typing.Optional["Context"], kind: str, ref: typing.Optional[str], relative_to: str = ""
) -> typing.Optional[str]:
    """Why 'ref' names no declaration of 'kind', as a clause a message can end with, or None if it names one.

    'lookup' answers None however a reference comes to nothing - a package that
    is not there, a name it does not declare, an alias that leads to either -
    and a caller reporting it should say which, and where along a chain of
    aliases it happened. An alias of LEGO's Medium Stone Grey in a package whose
    index serves a LEGO package without that colour is drawn in no colour at
    all, and the reason is a package away from the part that names it:

        it is an alias of '//pub/universe/lego:Medium Stone Grey', and
        '//pub/universe/lego' declares no colour 'Medium Stone Grey'

    Walks the chain the way 'lookup' does, and logs nothing.
    """
    noun = NOUNS.get(kind, kind)
    if not isinstance(ref, str) or not ref:
        return "it names nothing"
    aliases = []
    seen = set()
    current_ref, current_package = ref, relative_to
    while True:
        package_name, name = _split(current_ref, current_package)
        project = ctx.get_project(package_name) if ctx is not None else None
        if project is None:
            reason = "there is no package '%s'" % package_name
            break
        declaration = project.get_cmf(kind, name, quiet=True)
        if declaration is None:
            failure = project.cmf_failure(kind, name) if hasattr(project, "cmf_failure") else None
            if failure is not None:
                reason = "'%s:%s' cannot be made: %s" % (package_name, name, failure)
            else:
                reason = "'%s' declares no %s '%s'" % (package_name, noun, name)
            break
        if not declaration.is_alias:
            return None
        key = (declaration.project_name, declaration.name)
        if key in seen:
            reason = "the aliases go round in a circle"
            break
        seen.add(key)
        if declaration.source is None:
            reason = "'%s:%s' is an alias with no 'source'" % key
            break
        current_ref, current_package = declaration.source, declaration.project_name
        aliases.append("%s:%s" % _split(current_ref, current_package))
    if not aliases:
        return reason
    return "it is an alias of %s, and %s" % (", an alias of ".join("'%s'" % alias for alias in aliases), reason)


def canonical(
    ctx: typing.Optional["Context"], kind: str, value, relative_to: str = "", quiet: bool = True
) -> typing.Optional[str]:
    """The canonical reference a CMF parameter's value stands for, or None for no value.

    A reference to a declaration becomes the reference of the declaration it
    resolves to (aliases followed). One that does not resolve is still made
    absolute, so that what is written in one package means the same thing in
    another. A colour that is no reference but a colour - '#C91A09', 'red' as
    CSS reads it, which is what a 'color' parameter could hold before colours
    were declarations - becomes the display-only '//builtin/color:rgba' of it,
    with a warning: it draws as it did, and claims nothing.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    value = value.strip()
    if not value:
        return None
    # A display-only colour states itself in full: it is its own canonical
    # reference, and its package need not be loaded to say so.
    if kind == "color":
        rgba = rgba_of_reference(value)
        if rgba is not None:
            return rgba_reference(rgba, rgba_name_of_reference(value))
    if ctx is not None:
        found = lookup(ctx, kind, value, relative_to, quiet=True)
        if found is not None:
            return found.reference()
    if kind == "color" and ":" not in value:
        rgba = css_color.parse(value)
        if rgba is not None:
            reference = rgba_reference(rgba)
            if not quiet:
                pc_logging.warning(
                    "The colour '%s' is no declaration, and is read as the display-only '%s': "
                    "name a colour declaration to say what it is" % (value, reference)
                )
            return reference
    package, name = _split(value, relative_to)
    return "%s:%s" % (package, name)


def rgba_reference(rgba, name: typing.Optional[str] = None) -> str:
    """The display-only colour '//builtin/color:rgba' of '(red, green, blue, alpha)'.

    'name' is what the source it came from called it - an OBJ's or a glTF's
    material that nothing in scope claims - kept so that it is not lost: it is
    still only a picture, and what it is drawn in is its value alone. Without
    one the reference is what it always was.
    """
    red, green, blue, alpha = rgba
    value = "%02X%02X%02X%02X" % (red, green, blue, round(alpha * 255))
    if not name:
        return "%s;color=%s" % (RGBA, value)
    return format_parameterized_name(RGBA, {"color": value, "name": name})


def rgba_name_of_reference(reference: str) -> typing.Optional[str]:
    """The source's name a '//builtin/color:rgba' reference keeps (see 'rgba_reference'), or None."""
    if not isinstance(reference, str) or not reference.startswith(RGBA + ";"):
        return None
    _base, values = parse_parameterized_name(reference.split(":", 1)[1])
    return values.get("name") or None


def rgba_of_reference(reference: typing.Optional[str]):
    """The colour a '//builtin/color:rgba' reference draws, read from the reference itself, or None.

    So that a picture can be drawn without loading its package:
    the reference states its colour in full.
    """
    if not isinstance(reference, str) or not reference.startswith(RGBA + ";"):
        return None
    _base, values = parse_parameterized_name(reference.split(":", 1)[1])
    return css_color.parse("#" + values.get("color", ""))


def display(ctx: typing.Optional["Context"], declaration, depth: int = 0):
    """'(red, green, blue, alpha)' a declaration is drawn in, or None if it states none.

    A colour's display may name another colour, whose display it takes; a
    material's is its own, else the colour it claims. A finish draws no colour.
    """
    if declaration is None or depth > 8:
        return None
    if getattr(declaration, "image_display", None) is not None:
        # Drawn with an image: as a colour, what the display says it is drawn as
        # where only a colour can be (see 'texture_of').
        loaded = cmf_texture.load(declaration)
        return loaded[1] if loaded is not None else None
    text = declaration.display_text
    if text is not None:
        parsed = css_color.parse(text)
        if parsed is not None:
            return parsed
        other = lookup(ctx, "color", text, declaration.project_name, quiet=True)
        if other is not None:
            return display(ctx, other, depth + 1)
        declaration.error("has a 'display' that is neither a CSS colour nor a colour declaration: %r" % text)
        return None
    claim = getattr(declaration, "color_claim", None)
    if claim:
        other = lookup(ctx, "color", claim, declaration.project_name, quiet=True)
        return display(ctx, other, depth + 1)
    return None


def texture_of(ctx: typing.Optional["Context"], declaration, depth: int = 0):
    """The 'cmf_section.Texture' a declaration's surfaces are drawn with, or None if it is drawn in a colour.

    The twin of 'display', and found the way it is: a colour whose display is an
    image is drawn with it, and one whose display names another colour - or a
    material whose display or colour claim does - is drawn as that one is. A
    texture always comes with the colour 'display' answers, which is what it is
    drawn as wherever an image cannot be (see 'partcad.cmf_texture').
    """
    if declaration is None or depth > 8:
        return None
    if getattr(declaration, "image_display", None) is not None:
        loaded = cmf_texture.load(declaration)
        return loaded[0] if loaded is not None else None
    text = declaration.display_text
    if text is not None:
        if css_color.parse(text) is not None:
            return None
        return texture_of(ctx, lookup(ctx, "color", text, declaration.project_name, quiet=True), depth + 1)
    claim = getattr(declaration, "color_claim", None)
    if claim:
        return texture_of(ctx, lookup(ctx, "color", claim, declaration.project_name, quiet=True), depth + 1)
    return None


def look_of(ctx: typing.Optional["Context"], declaration, depth: int = 0, said_none: bool = False) -> dict:
    """How a surface drawn in 'declaration' is lit beyond its colour: '{emission, transmission, ior}', each where said.

    The twin of 'display' and 'texture_of' for the rest of a look. A colour says
    the light it gives off ('emission', as '(red, green, blue, strength)') and
    the light it lets through ('transmission') in its display's long form, and
    takes what it leaves unsaid from the colour its display names. A material is
    drawn as it comes: in the look of the colour it claims (or its display
    names), letting through what it does itself where that colour says nothing
    of it, and with its refractive index ('ior'). A finish has none of these.

    With 'said_none', what it says there is none of - 'emission: 0' - is kept,
    as None: for whoever lays it over what a source said, which it overrides.
    """
    if declaration is None or depth > 8:
        return {}
    look = {}
    if declaration.kind == "color":
        said = declaration.emission_said
        if isinstance(said, float):
            # A strength, in the colour's own: none at 0, which says so rather
            # than leaving it to the colour its display names. One whose colour
            # cannot be had says nothing, and leaves it to whatever else does.
            if said <= 0:
                look["emission"] = None
            else:
                rgba = display(ctx, declaration)
                if rgba is not None:
                    look["emission"] = (rgba[0], rgba[1], rgba[2], said)
        elif said is not None:
            parsed = css_color.parse(said)
            if parsed is not None:
                look["emission"] = (parsed[0], parsed[1], parsed[2], 1.0)
            else:
                declaration.error("has a 'display: emission:' that is neither a strength nor a CSS colour: %r" % said)
        if declaration.transmission is not None:
            look["transmission"] = declaration.transmission
    # What it leaves unsaid: the colour its display names, then the colour it claims.
    others = []
    text = declaration.display_text
    if text is not None and css_color.parse(text) is None:
        others.append(text)
    claim = getattr(declaration, "color_claim", None)
    if claim:
        others.append(claim)
    for other in others:
        found = lookup(ctx, "color", other, declaration.project_name, quiet=True)
        for key, value in look_of(ctx, found, depth + 1, said_none).items():
            look.setdefault(key, value)
    if declaration.kind == "material":
        if getattr(declaration, "transmission", None) is not None:
            look.setdefault("transmission", declaration.transmission)
        if getattr(declaration, "ior", None) is not None:
            look["ior"] = declaration.ior
    return {key: value for key, value in look.items() if said_none or value is not None}


def look_words(look: dict) -> typing.List[str]:
    """'look_of' in words, the way 'pc list' and 'pc info' put it: 'ior 1.586', 'transmission 0.89', 'emission #30FF40 2'."""
    words = []
    if look.get("ior") is not None:
        words.append("ior %g" % look["ior"])
    if look.get("transmission") is not None:
        words.append("transmission %g" % look["transmission"])
    emission = look.get("emission")
    if emission is not None:
        words.append("emission %s %g" % (css_color.to_hex(tuple(emission[:3]) + (1.0,)), emission[3]))
    return words


def canonical_parameters(ctx: typing.Optional["Context"], parameters: dict, relative_to: str) -> dict:
    """'parameters' with every CMF parameter that names a declaration canonicalised.

    For whoever writes a reference into a name: an ASSY link's 'params:', an
    enrich's or an alias's 'with:', an assembly's parameters passed on to its
    links. Everything else is handed back as it was.
    """
    if not parameters:
        return parameters
    result = dict(parameters)
    for kind in KINDS:
        if kind in result and isinstance(result[kind], str):
            result[kind] = canonical(ctx, kind, result[kind], relative_to)
    return result


def source_cmf_drops(value) -> typing.Optional[tuple]:
    """The components 'sourceCmf' discards from what the source states, or None if it is not one.

    'keep' (and nothing at all) discards none, 'drop' all three, and a list
    those it names.
    """
    if value is None or value == SOURCE_CMF_KEEP:
        return ()
    if value == SOURCE_CMF_DROP:
        return KINDS
    if isinstance(value, str):
        value = [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, (list, tuple)) and all(item in KINDS for item in value):
        return tuple(kind for kind in KINDS if kind in value)
    return None


# --------------------------------------------------------------------------- #
# A part's own CMF, and what it does to its payload                           #
# --------------------------------------------------------------------------- #


def _parameter_value(config, name: str):
    """The value an object states for the parameter 'name', or None.

    Its declaration's value - which is where the values a reference names it
    with land - or, for an 'enrich' or an 'alias', the value the instance it
    resolves to is named with ('source_resolved'): what such an object fixes
    is in that name, and nowhere in a 'parameters:' of its own.
    """
    if not isinstance(config, dict):
        return None
    parameters = config.get("parameters")
    if isinstance(parameters, dict) and name in parameters:
        return parameter_value(parameters[name])
    resolved = config.get("source_resolved")
    if isinstance(resolved, str) and ";" in resolved:
        _, values = parse_parameterized_name(resolved)
        return values.get(name)
    return None


def payload_section(envelope):
    """The CMF section a shape node's payload carries, or None."""
    from . import shape_envelope

    if not shape_envelope.is_shape_object(envelope):
        return None
    import cmf_section  # pyright: ignore[reportMissingImports]

    _brep, section = cmf_section.split(shape_envelope.brep_plain(envelope[shape_envelope.KEY_BREP]))
    return section


def with_payload_section(envelope, section):
    """'envelope' with 'section' after its BREP again, unless its payload carries a section of its own.

    For a payload rebuilt by something that knows nothing of CMF - an 'offset'
    or a 'scale' moves the faces and keeps them, in their order - which would
    otherwise lose what the source stated about each of them.
    """
    from . import shape_envelope

    if section is None or not shape_envelope.is_shape_object(envelope):
        return envelope
    import cmf_section  # pyright: ignore[reportMissingImports]

    brep, own = cmf_section.split(shape_envelope.brep_plain(envelope[shape_envelope.KEY_BREP]))
    if own is not None:
        return envelope
    envelope = dict(envelope)
    envelope[shape_envelope.KEY_BREP] = shape_envelope.brep_compressed(cmf_section.join(brep, section))
    return envelope


def own_parameters(shape: "Shape", ctx=None) -> dict:
    """{kind: canonical reference} of the colour, material and finish an object states itself.

    Read off its declaration's parameters - which is also where the values a
    reference names it with land - and canonicalised against its own package,
    which is where a default written as ':red' was written. 'ctx' is what
    resolves an alias to the declaration it names; without one, a reference is
    only made absolute.
    """
    config = getattr(shape, "config", None)
    result = {}
    for kind in KINDS:
        value = _parameter_value(config, kind)
        if isinstance(value, str) and value.strip():
            result[kind] = canonical(ctx, kind, value, getattr(shape, "project_name", ""))
    return result


# Raised whenever what the core makes of an item's CMF changes, so that what
# was built with the earlier answer is not served as this one (see 'key_of').
# 2: an instance named with a colour or a material reports that one, and not
# what making the object without them recorded first (see
# 'Project._remember_declared_properties') - a room painted after its wall had
# been asked for was cached with grey walls under the key of the painted room.
KEY_VERSION = 2


def key_of(ctx, shape: "Shape") -> dict:
    """What an assembly is keyed on of one item's CMF: {} for an item that states none.

    A part's own key does not cover its CMF: that is applied as the part is
    read, from declarations the key does not cover (see 'Shape._with_cmf'). An
    assembly's cached tree holds its parts as they were read, CMF and all, so
    the assembly's key covers what that CMF came from: the references the item
    names, what each declaration draws it in and whether it is a claim, the
    declarations what its source states is converted by ('conversion_scope'),
    and the version of what the core does with them. An item that states no
    CMF, in packages that declare none, adds nothing, so the keys of assemblies
    with none are what they were.
    """
    references = own_parameters(shape, ctx)
    scope = conversion_scope(ctx, shape)
    if not references and not scope:
        return {}
    described: dict[str, typing.Any] = {"version": KEY_VERSION}
    if scope:
        described["scope"] = scope
    for kind, reference in sorted(references.items()):
        # A display-only colour is read off the reference itself, and is no claim.
        rgba = rgba_of_reference(reference) if kind == "color" else None
        declaration = None
        if rgba is None and ctx is not None:
            declaration = lookup(ctx, kind, reference, quiet=True)
            rgba = display(ctx, declaration) if declaration is not None else None
        if declaration is not None:
            manufacturable = declaration.manufacturable
        else:
            manufacturable = False if rgba is not None else None
        described[kind] = {
            "reference": reference,
            "display": list(rgba) if rgba is not None else None,
            "manufacturable": manufacturable,
        }
        texture = texture_of(ctx, declaration) if kind == "color" and declaration is not None else None
        if texture is not None:
            # The image itself, by its digest: a texture redrawn changes no
            # reference and no declaration, and is still another picture.
            described[kind]["texture"] = list(texture.key())
        if kind == "finish" and declaration is not None:
            # What a 3D view draws a finish as, which the payload carries too.
            described[kind]["roughness"] = declaration.roughness
            described[kind]["metallic"] = declaration.metallic
            if declaration.specular is not None:
                described[kind]["specular"] = declaration.specular
        if kind in ("color", "material") and declaration is not None:
            # And the rest of how it is lit, where it says any of it: said only
            # then, so that the key of an item saying none is what it was.
            for hint, value in sorted(look_of(ctx, declaration).items()):
                described[kind][hint] = list(value) if isinstance(value, tuple) else value
    return described


# What a source's own CMF is converted by, read off a package's declaration.
SCOPE_SECTIONS = ("colors", "materials", "finishes", "cmfConventions")


def conversion_scope(ctx: typing.Optional["Context"], shape: "Shape") -> dict:
    """{package: digest} of the CMF declarations what 'shape's source states may be converted by; {} for none.

    A source's colours and materials are converted as the part is read, by the
    'ids' of the declarations in scope (see 'partcad.cmf_conventions'): the
    part's own package's, those of the package a qualified 'cmfConvention' or
    its part type names, and the catalogs the conventions declared there name.
    None of that is in the part's key, and an assembly's cached tree holds its
    parts converted - so the assembly is keyed on it, a digest per package that
    declares any CMF. A LEGO package whose colour table changes changes no part
    file, and would otherwise leave every assembly of its bricks in the old
    colours.
    """
    if ctx is None:
        return {}
    own = getattr(shape, "project_name", None) or ""
    config = getattr(shape, "config", None) or {}
    named = {own}
    # The convention as 'apply_declared' reads it: a parameter, or what the
    # instance an enrich resolves to is named with.
    for value in (_parameter_value(config, CONVENTION), config.get("type")):
        if isinstance(value, str) and ":" in value:
            owner = value.rpartition(":")[0]
            named.add(owner or own)
    packages = set()
    for name in named:
        packages.add(name)
        for convention in (_project_section(ctx, name, "cmfConventions") or {}).values():
            if isinstance(convention, dict):
                packages.update(c for c in convention.get("catalogs") or () if isinstance(c, str))
    scope = {}
    for name in sorted(p for p in packages if p):
        digest = _declarations_digest(ctx, name)
        if digest:
            scope[name] = digest
    return scope


def _project_section(ctx: "Context", name: str, section: str):
    try:
        project = ctx.get_project(name)
    except Exception:
        return None
    return getattr(project, "config_obj", {}).get(section) if project is not None else None


def _declarations_digest(ctx, name: str) -> typing.Optional[str]:
    """A digest of the CMF a package declares, worked out once per package; None if it declares none."""
    try:
        project = ctx.get_project(name)
    except Exception:
        return None
    if project is None:
        return None
    if not hasattr(project, "_cmf_declarations_digest"):
        import hashlib
        import json

        from partcad_utils import comments as pc_comments

        kinds = {"colors": "color", "materials": "material", "finishes": "finish"}

        def said(key, section):
            # What a declaration is, without what anybody said about it: a
            # comment written on a colour is no reason to judge its users again.
            # Nor is the form it is written in, since writing the first comment
            # on 'red: "#C91A09"' writes it out as the mapping it stands for.
            if not isinstance(section, dict):
                return section
            kind = kinds.get(key)
            result = {}
            for name, declaration in section.items():
                if kind is not None and isinstance(declaration, str):
                    declaration = normalize(kind, declaration)
                if isinstance(declaration, dict):
                    declaration = {k: v for k, v in declaration.items() if k != pc_comments.KEY}
                result[name] = declaration
            return result

        declared = {
            key: said(key, project.config_obj.get(key)) for key in SCOPE_SECTIONS if project.config_obj.get(key)
        }
        project._cmf_declarations_digest = (
            hashlib.sha256(json.dumps(declared, sort_keys=True, default=str).encode()).hexdigest() if declared else None
        )
    return project._cmf_declarations_digest


def declared_set(ctx, shape: "Shape", quiet: bool = False):
    """'(set, drops)': the CMF an object states itself as one 'cmf_section.CmfSet', and what 'sourceCmf' drops.

    'set' is None when it states no colour, material or finish. The colour's
    display comes from its declaration, or from the reference itself for a
    display-only 'rgba'; a part that states a material and no colour takes the
    colour its material claims. 'drops' is a tuple of components.

    'quiet' is for a reader that only shows what the object states (see
    'own_info'): a 'sourceCmf' it cannot read is reported by whoever builds the
    part, once, rather than by every view that lists it.
    """
    import cmf_section  # pyright: ignore[reportMissingImports]

    references = own_parameters(shape, ctx)
    raw_drops = _parameter_value(getattr(shape, "config", None), SOURCE_CMF)
    drops = source_cmf_drops(raw_drops)
    if drops is None:
        if not quiet:
            pc_logging.error(
                "%s:%s: 'sourceCmf' is 'keep', 'drop' or a list of %s, not %r; keeping the source's CMF"
                % (shape.project_name, shape.name, ", ".join(KINDS), raw_drops)
            )
        drops = ()
    if not references:
        return None, drops
    package = shape.project_name
    color_ref = references.get("color")
    origin = "declared"
    material = (
        lookup(ctx, "material", references["material"], package, quiet=True) if references.get("material") else None
    )
    # How it is lit beyond its colour: a colour it states is drawn as that colour
    # is - opaque unless the colour says how clear it is - and a part that states
    # none is drawn as its material comes (see 'look_of').
    look = {}
    if color_ref is None and material is not None:
        claim = getattr(material, "color_claim", None)
        if claim:
            color_ref = canonical(ctx, "color", claim, material.project_name)
        look = look_of(ctx, material)
    rgba = rgba_of_reference(color_ref) if color_ref else None
    texture = None
    if color_ref and rgba is None:
        color = lookup(ctx, "color", color_ref, package, quiet=True)
        rgba = display(ctx, color)
        texture = texture_of(ctx, color)
        if references.get("color"):
            look = look_of(ctx, color)
    if material is not None and getattr(material, "ior", None) is not None:
        look["ior"] = material.ior
    roughness = metallic = specular = None
    if references.get("finish"):
        finish = lookup(ctx, "finish", references["finish"], package, quiet=True)
        roughness = getattr(finish, "roughness", None)
        metallic = getattr(finish, "metallic", None)
        specular = getattr(finish, "specular", None)
    return (
        cmf_section.CmfSet(
            color=color_ref,
            material=references.get("material"),
            finish=references.get("finish"),
            origin=origin,
            rgba=rgba,
            roughness=roughness,
            metallic=metallic,
            texture=texture,
            specular=specular,
            ior=look.get("ior"),
            transmission=look.get("transmission"),
            emission=look.get("emission"),
        ),
        drops,
    )


def apply_declared(ctx, shape: "Shape", envelope, recorded: typing.Optional[dict]):
    """'(envelope, recorded)' with the part's own CMF applied to its payloads' CMF sections.

    What the part's source stated is kept, completed by what the part declares,
    or - as 'sourceCmf' says - replaced (docs/design/cmf.md, "Where an item's CMF
    comes from"). Done here, in the core and without a CAD kernel: the section
    follows the BREP in the payload and is read and written as bytes, so every
    part type gets it the same way, whatever built it. Nothing changes for a part
    that states no CMF.

    A part's envelope is one node or a tree of them (a script's several
    components), and every payload in it is given the part's own set. A payload
    several nodes carry - the compound a script's components are pieces of (see
    'shape_envelope.KEY_CHILD') - is one payload, given one section and counted
    once: the part's own set holds for every face of it, whichever piece a face
    is in. The tree is copied on the way, never changed in place.

    'recorded' is the metadata the shape was built with, and takes the summary
    of what the sections come to (see 'cmf_section.merge_summaries'). The
    caller applies this to the geometry as it was built, on every read rather
    than once before caching it (see 'Shape._with_cmf').
    """
    from . import cmf_conventions, shape_envelope

    declared, drops = declared_set(ctx, shape)
    # What the source stated, in its own terms, is converted here too, before
    # the part's own CMF completes it (see 'partcad.cmf_conventions').
    converting = cmf_conventions.needs_converting((recorded or {}).get(shape_envelope.METADATA_CMF))
    if declared is None and not drops and not converting:
        return envelope, recorded
    if not shape_envelope.is_node(envelope):
        return envelope, recorded
    import cmf_section  # pyright: ignore[reportMissingImports]

    convention = _parameter_value(getattr(shape, "config", None), CONVENTION)

    done = {}
    summaries = []
    # Faces drawn otherwise than the finish they are in says, from every
    # payload, said once for the part ('cmf_conventions.inherited_disagreements').
    disagreements = []

    def applied(payload):
        key = shape_envelope.brep_bytes(payload)
        if key not in done:
            # Opened with the core's own bounded reader: the payload may come
            # out of a shared cache (see 'shape_envelope.brep_plain').
            brep, section = cmf_section.split(shape_envelope.brep_plain(key))
            if section is not None and any(cmf_conventions.is_raw(entry.origin) for entry in section.sets):
                section = cmf_conventions.convert(ctx, shape, section, convention, drops)
            section = (section or cmf_section.Section()).without(drops)
            for found in cmf_conventions.inherited_disagreements(ctx, section, declared, shape.project_name):
                if found not in disagreements:
                    disagreements.append(found)
            if declared is not None:
                section = section.completed(declared)
            done[key] = shape_envelope.brep_compressed(cmf_section.join(brep, section))
            summaries.append(section.summary())
        return done[key]

    def walk(node):
        if not isinstance(node, dict):
            return node
        node = dict(node)
        if shape_envelope.KEY_BREP in node:
            node[shape_envelope.KEY_BREP] = applied(node[shape_envelope.KEY_BREP])
        children = node.get(shape_envelope.KEY_ASSEMBLY)
        if isinstance(children, list):
            node[shape_envelope.KEY_ASSEMBLY] = [walk(child) for child in children]
        return node

    envelope = walk(envelope)
    cmf_conventions.say_disagreements(
        shape,
        disagreements,
        "make them agree - the finish's 'display:', or what the source states - or say 'sourceCmf: [finish]' to "
        "draw the part's finish over what its source states",
    )
    if not summaries:
        pc_logging.debug("%s:%s: no payload of its own to carry CMF in" % (shape.project_name, shape.name))
        return envelope, recorded
    recorded = dict(recorded or {})
    recorded[shape_envelope.METADATA_CMF] = cmf_section.merge_summaries(summaries)
    return envelope, recorded


def export_facts(ctx: "Context", envelope, relative_to: str = "") -> dict:
    """What the CMF declarations an envelope's shapes name say, for an export that writes it (see 'output.CMF_KEY').

    '{kind: {reference: facts}}' over every reference the CMF summaries in
    'envelope' name, as each payload's section names it: each declaration's
    'name' and 'description' - a material's 'full' name, else its 'formal'
    one, else its 'desc' - a material's 'density' in kg/m^3 where it states
    one, and the 'friction' a material states ('mu'). Read off the
    summaries recorded with the geometry, so nothing is decoded; a reference
    nothing declares is left out, and the export writes it by its reference
    alone. Plain data, for the sandbox.
    """
    from . import shape_envelope

    references = {kind: set() for kind in KINDS}

    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not shape_envelope.is_node(node):
            return
        summary = (shape_envelope.metadata_of(node) or {}).get(shape_envelope.METADATA_CMF)
        for entry in (summary or {}).get("sets") or []:
            if not isinstance(entry, dict):
                continue
            for kind in KINDS:
                if isinstance(entry.get(kind), str):
                    references[kind].add(entry[kind])
        walk(node.get(shape_envelope.KEY_ASSEMBLY) or [])

    walk(envelope)
    facts = {}
    for kind, found in references.items():
        for reference in sorted(found):
            if rgba_of_reference(reference) is not None:
                continue
            declaration = lookup(ctx, kind, reference, relative_to, quiet=True)
            if declaration is None:
                continue
            entry = {"name": declaration.name}
            description = getattr(declaration, "full", None) or getattr(declaration, "formal", None) or declaration.desc
            if description:
                entry["description"] = str(description)
            density = getattr(declaration, "density", None)
            if density is not None:
                entry["density"] = float(density)
            mu = getattr(declaration, "mu", None)
            if mu is not None:
                entry["friction"] = float(mu)
            facts.setdefault(SECTIONS[kind], {})[reference] = entry
    return facts


def info_of(ctx: typing.Optional["Context"], summary: dict, relative_to: str) -> dict:
    """A CMF summary as 'pc info' says it: each set's colour, material and finish, in that order.

    Each set says which of its components are display-only ('displayOnly'):
    an 'rgba' colour, or a declaration saying 'manufacturable: false'. What is
    unspecified is said only where something is.
    """
    sets = []
    for entry in summary.get("sets") or []:
        if not isinstance(entry, dict):
            continue
        row = {}
        display_only = []
        for kind in KINDS:
            reference = entry.get(kind)
            if reference is None:
                continue
            row[kind] = reference
            declaration = (
                None if rgba_of_reference(reference) else lookup(ctx, kind, reference, relative_to, quiet=True)
            )
            if rgba_of_reference(reference) is not None or (declaration is not None and not declaration.manufacturable):
                display_only.append(kind)
        if display_only:
            row["displayOnly"] = display_only
        for key in (
            "display",
            "texture",
            "roughness",
            "metallic",
            "specular",
            "ior",
            "transmission",
            "emission",
            "origin",
            "faces",
            "solids",
        ):
            if key in entry:
                row[key] = entry[key]
        sets.append(row)
    result: dict[str, typing.Any] = {"sets": sets}
    if summary.get("unspecified"):
        result["unspecified"] = dict(summary["unspecified"])
    return result


def summary_of(shape: "Shape"):
    """The CMF summary recorded with an object's geometry (see 'apply_declared'), or None."""
    from . import shape_envelope

    metadata = getattr(shape, "_metadata", None)
    return metadata.get(shape_envelope.METADATA_CMF) if isinstance(metadata, dict) else None


def assembly_cmf_setters(assembly, ctx: typing.Optional["Context"] = None) -> list:
    """How an assembly sets CMF itself, in words: [] when it does not.

    Its own CMF parameters, a link's CMF 'params:', and a 'properties: color:'
    on it - each a finer-grained way of drawing what it holds, which costs it its
    manufacturability unless it is bought whole (docs/design/cmf.md, section 8).
    """
    setters = ["its own '%s'" % kind for kind in own_parameters(assembly, ctx)]
    properties = assembly.config.get("properties") if isinstance(assembly.config, dict) else None
    if isinstance(properties, dict) and properties.get("color"):
        setters.append("its 'properties: color:'")
    children = assembly.connected_children() if hasattr(assembly, "connected_children") else assembly.children
    for child in children:
        for kind in getattr(child, "cmf_parameters", None) or ():
            setters.append("the link '%s' sets '%s'" % (child.name, kind))
    return setters


# --------------------------------------------------------------------------- #
# What the IDE shows                                                          #
# --------------------------------------------------------------------------- #

# What 'declaration_data' says in fields of its own, and so leaves out of the
# rest of what 'pc info' says of a declaration ('facts').
_SAID_APART = ("Path", "Name", "Kind", "Alias of", "Desc", "Display", "Manufacturable", "Ids", "Aliases", "Url")


def own_info(ctx, shape: "Shape") -> typing.Optional[dict]:
    """An object's own CMF as 'info_of' says it, building nothing; None where it states none.

    What a line of the bill of materials and of the Build vs Buy table shows in
    its Color, Material and Finish columns (docs/design/cmf.md, section 9). The
    summary recorded with the object's geometry where it has been built - in
    this process, or read back from the cache with its geometry - and otherwise
    the colour, material and finish it declares itself, which is what its
    parameters say before its source has been read; that answer carries
    'declared: true', because what a STEP file or a script states is not known
    until it is read. A column is not worth building a part for: the views that
    show one are asked on every show of an object, and the 3D view beside them
    is what builds it.
    """
    if ctx is None:
        ctx = getattr(getattr(shape, "project", None), "ctx", None)
    relative_to = getattr(shape, "project_name", "")
    summary = summary_of(shape)
    if isinstance(summary, dict):
        return info_of(ctx, summary, relative_to)
    declared, _drops = declared_set(ctx, shape, quiet=True)
    if declared is None:
        return None
    result = info_of(ctx, {"sets": [declared.as_dict()]}, relative_to)
    result["declared"] = True
    return result


def declaration_data(ctx: "Context", declaration) -> dict:
    """A colour, a material or a finish as the IDE's CMF tab shows it.

    What it is called and where ('reference', canonical: an alias is the
    declaration it names), what it is drawn in ('display', '#RRGGBB[AA]': a
    colour's display, a material's own look or the colour it claims; a finish's
    'roughness', 'metallic' and 'specular' instead), how else a surface in it
    is lit ('emission', 'transmission', a material's 'ior'), whether it is a claim that it can be
    had or only a picture ('manufacturable'), what other systems call it, and
    the rest of what 'pc info' says of it ('facts': a material's density, its
    full name). An alias is shown as itself - its name, what it names - with
    the facts of the declaration it resolves to, which are the ones it has.
    """
    shown = declaration
    if declaration.is_alias:
        shown = lookup(ctx, declaration.kind, declaration.reference(), declaration.project_name, quiet=True)
    data = {
        "name": declaration.name,
        "kind": declaration.kind,
        "package": declaration.project_name,
        "reference": (shown or declaration).reference(),
        "manufacturable": (shown or declaration).manufacturable,
    }
    if declaration.is_alias:
        data["aliasOf"] = declaration.source
        if shown is None:
            data["errors"] = ["it is an alias of %s, which resolves to nothing" % declaration.source]
            return data
    assert shown is not None
    desc = declaration.desc or shown.desc
    if desc:
        data["desc"] = desc
    if shown.url:
        data["url"] = shown.url
    if shown.ids:
        data["ids"] = dict(sorted(shown.ids.items()))
    if declaration.aliases or shown.aliases:
        data["aliases"] = list(dict.fromkeys(declaration.aliases + shown.aliases))
    if shown.config.get("parameters"):
        # Named without values, which is its defaults (see 'Project.get_cmf').
        data["parametric"] = sorted(shown.config["parameters"])
    rgba = display(ctx, shown)
    if rgba is not None:
        data["display"] = css_color.to_hex(rgba)
    if shown.display_text is not None:
        data["displayText"] = shown.display_text
    texture = texture_of(ctx, shown)
    if texture is not None:
        # What a swatch of it shows: the image, small, beside the colour it is
        # drawn as where only a colour can be.
        data["texture"] = texture.as_dict()
        thumbnail = cmf_texture.thumbnail(texture)
        if thumbnail is not None:
            data["texture"]["thumbnail"] = thumbnail
    claim = getattr(shown, "color_claim", None)
    if claim:
        data["colorClaim"] = canonical(ctx, "color", claim, shown.project_name)
    for hint in FINISH_HINTS:
        value = getattr(shown, hint, None)
        if value is not None:
            data[hint] = value
    for hint, value in look_of(ctx, shown).items():
        if hint == "emission":
            import cmf_section  # pyright: ignore[reportMissingImports]

            data[hint] = cmf_section.emission_dict(value)
        else:
            data[hint] = value
    info = shown.info()
    facts = {
        key: value for key, value in info.items() if key not in _SAID_APART + ("Color", "Ior", "Transmission", "Errors")
    }
    if facts:
        data["facts"] = facts
    errors = list(declaration.errors) + [error for error in shown.errors if error not in declaration.errors]
    if errors:
        data["errors"] = errors
    return data


def declaration_info(ctx: "Context", declaration) -> dict:
    """What 'pc info' says of a colour, a material or a finish asked about by name.

    The declaration's own 'info()' -- a material's density, stiffness and
    friction, a colour's display -- except for an alias, which is shown the way
    'declaration_data' shows one: as itself, its name and what it names, with
    the facts of the declaration it resolves to, which are the ones it has.
    'Resolves to' is the reference of that declaration: where a chain of
    aliases ends, and what a part made in the alias is made in. An alias that
    resolves to nothing says why, in the words 'why_unresolved' finds for it.
    """
    if not declaration.is_alias:
        return declaration.info()
    info = {
        "Path": declaration.project_name,
        "Name": declaration.name,
        "Kind": declaration.kind,
        "Alias of": declaration.source,
    }
    shown = lookup(ctx, declaration.kind, declaration.reference(), declaration.project_name, quiet=True)
    if shown is None:
        # None when every declaration along the way is there and one of them
        # could not be made: asking for that one by its own name says why.
        why = why_unresolved(ctx, declaration.kind, declaration.reference(), declaration.project_name)
        info["Errors"] = list(declaration.errors) + ["resolves to nothing: %s" % (why or "it cannot be read")]
        return info
    info["Resolves to"] = shown.reference()
    # The alias's own description where it gives one, as a listing has it, and
    # the other names of both.
    own = {
        "Desc": declaration.desc or shown.desc or None,
        "Aliases": ", ".join(dict.fromkeys(declaration.aliases + shown.aliases)) or None,
        "Errors": list(declaration.errors) + [error for error in shown.errors if error not in declaration.errors],
    }
    for key, value in shown.info().items():
        if key not in ("Path", "Name", "Kind", "Alias of"):
            info[key] = own.get(key, value)
    for key, value in own.items():
        if value and key not in info:
            info[key] = value
    return info


async def report_async(ctx: "Context", shape: "Shape") -> dict:
    """What the IDE's CMF tab shows of a part, an assembly or a scene (docs/design/cmf.md, section 9).

    'items' is a row per item: the part itself; or, for an assembly, every
    part it holds and every sub-assembly in it that is bought whole - the
    items the 'cmf' check judges, once each, with how many there are - each
    with its CMF as 'info_of' says it ('cmf') and what keeps it from being
    specified ('findings', in the check's own words). The incomplete ones come
    first, in the order they are met; the rest after them, in that order too.
    'own' is what an assembly sets itself, which draws what it holds rather
    than specifying it.

    Builds what it reports on, the way 'pc qual test' does: what a part's source
    states is only known once it has been read. The 3D view beside the tab has
    built all of it by the time anybody opens the tab, so it is read back from
    the cache.
    """
    import asyncio

    from .assembly import Assembly
    from .qual.basic import cmf as cmf_check

    if not isinstance(shape, Assembly):
        return {"items": [await _item_async(ctx, shape, 1)]}
    counted = {}
    await _collect_async(ctx, shape, counted)
    items = await asyncio.gather(*[_item_async(ctx, item, count) for item, count in counted.values()])
    await shape.do_instantiate()
    return {
        "own": {"cmf": own_info(ctx, shape), "findings": cmf_check.assembly_findings(ctx, shape)},
        # Stable: each half keeps the order its items were met in.
        "items": sorted(items, key=lambda row: 0 if row.get("error") or row["findings"] else 1),
    }


async def _collect_async(ctx: "Context", assembly: "Assembly", counted: dict) -> None:
    """Count into 'counted' ('{name: [item, count]}') every item 'assembly' holds that the 'cmf' check judges.

    A part is one; so is a sub-assembly bought whole, which the check judges by
    its own CMF without looking inside (docs/design/cmf.md, section 8). Every
    other sub-assembly - one nested in its parent's file included - is looked
    through.
    """
    from .assembly import Assembly
    from .assembly_guide import resolve_alias

    target = resolve_alias(ctx, assembly)
    await target.do_instantiate()
    for child in target.children:
        item = child.item
        if isinstance(item, Assembly) and not item.is_declared_purchasable():
            await _collect_async(ctx, item, counted)
            continue
        entry = counted.setdefault("%s:%s" % (item.project_name, item.name), [item, 0])
        entry[1] += 1


async def _item_async(ctx: "Context", shape: "Shape", count: int) -> dict:
    """One row of 'report_async': an item, how many of it, its CMF, and what the 'cmf' check finds of it."""
    from .assembly import Assembly
    from .qual.basic import cmf as cmf_check

    assembly = isinstance(shape, Assembly)
    row: dict[str, typing.Any] = {
        "name": "%s:%s" % (shape.project_name, shape.name),
        "kind": "assembly" if assembly else "part",
    }
    row["count"] = count
    if getattr(shape, "desc", None):
        row["desc"] = shape.desc
    try:
        if assembly:
            await shape.do_instantiate()
            findings = cmf_check.assembly_findings(ctx, shape)
        elif await shape.get_wrapped(ctx) is None:
            row.update({"cmf": None, "findings": [], "error": "it did not build"})
            return row
        else:
            findings = cmf_check.part_findings(ctx, shape)
        row["cmf"] = own_info(ctx, shape)
    except Exception as e:  # pylint: disable=broad-except
        # One item that cannot say costs its own row, not the tab.
        row.update({"cmf": None, "findings": [], "error": str(e) or type(e).__name__})
        return row
    exempt = cmf_check.CmfTest().inapplicable(shape, ctx=ctx)
    if exempt is not None:
        # Said rather than left out: a part that is bought still has a colour
        # somebody looks at, it is just not this check's to require one.
        row["exempt"] = exempt
        findings = []
    row["findings"] = findings
    return row
