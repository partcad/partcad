#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which friction a part grips with, face by face, by the material and the finish of each face.

Friction is a property of a surface: of what it is made of and of what was done
to it. The same timber planed slides at 0.17 and sawn grips at 0.23, and slides
more easily along its grain than across it. So the figures belong to the pair,
and the package that introduces a material says them for every finish it can be
given: two coefficients each, along the surface's lay and across it
('Material.friction'). The finish says where its lay runs on each face, as its
'direction' parameter, an angle by the convention of 'wrappers/lay.py'. A face
in a finish its material lists nothing for grips with what the part as a whole
does.

Three ways that reaches a simulation, and which is the simulation plugin's to
say (see 'partcad.simulation.plugin_caps_async'):

  * **One friction per part**, which every simulator can write and every export
    has always been handed ('partcad.physics'): what the part states; else the
    lower of what its material lists for the finish the part as a whole is
    given -- the lower, because a simulation is most often asked whether
    something holds, and the lower figure is the one that lets go first; else
    its material's 'mu'. A simulation whose plugin can do no better says which
    parts lose their faces' figures that way ('warning').
  * **A friction per face** ('KEY'), for a plugin whose engine applies friction
    to one collision element at a time: each face's lower figure, both ways.
  * **A friction per face, along and across its lay**, for a plugin whose
    engine also takes a direction to apply the first of two coefficients along:
    each face's two figures and the angle of its lay.

A part that *states* its friction is taken at its word on every face, as it is
for every other value it states.

Read off what a part's geometry already carries: the CMF summary in its
metadata names every material and finish its faces are in, and the CMF section
after its BREP says which face is in which (see 'wrappers/cmf_section.py').
Neither needs a CAD kernel, and the section is decoded only for a part one of
whose surfaces its material lists a friction for -- so a tree with none costs a
dictionary lookup a part.
"""

import typing

from partcad_utils.parameters import parameter_value

from . import cmf as pc_cmf
from . import logging as pc_logging
from . import material as pc_material
from . import shape_envelope

if typing.TYPE_CHECKING:
    from .context import Context

# The physics property a part's friction per face travels under: one entry per
# face, in 'TopExp::MapShapes' order -- the order the CMF section numbers them
# in, and the one an exporter's 'TopExp' finds them in -- each
# '[along, across, direction]': the two coefficients and the angle of the lay
# in degrees ('wrappers/lay.py'), or None for a face whose lay is not given or
# not to be applied, which then grips with its 'along' every way. Only on a part
# some of whose faces grip with something other than its own 'friction', and
# only for an export that asked (see 'output.FACE_FRICTION_KEY'). Its twin is
# 'FACE_FRICTION' in the exporters that read it; a sandbox cannot import this.
KEY = "faceFriction"

# The finish parameter that says where its lay runs on a face: an angle in
# degrees, by the convention 'wrappers/lay.py' states.
DIRECTION = "direction"


class Friction(typing.NamedTuple):
    """How one surface grips: a material in a finish, as the material says it."""

    along: float
    across: float
    # The angle of the lay on the face, in degrees; None for a finish that says
    # none, whose surface then has no lay to grip along or across.
    direction: typing.Optional[float]
    material: str
    finish: str

    @property
    def lower(self) -> float:
        return min(self.along, self.across)

    @property
    def directed(self) -> bool:
        """Whether it grips differently one way than the other, along a lay it says the direction of."""
        return self.direction is not None and self.along != self.across

    def entry(self, by_direction: bool) -> list:
        """What a face in this surface is handed: both figures and the lay, or the lower both ways."""
        if by_direction and self.directed:
            return [self.along, self.across, self.direction]
        return [self.lower, self.lower, None]

    def words(self) -> str:
        """The figures, and the finish they are of, as a warning says them."""
        name = _name(self.finish)
        if self.along == self.across:
            return "%g %s" % (self.along, name)
        return "%g along and %g across %s" % (self.along, self.across, name)


def _name(reference) -> str:
    """A reference's name, without its package or its values."""
    if not isinstance(reference, str):
        return "?"
    return reference.rsplit(":", 1)[-1].split(";", 1)[0]


def _same(written, value) -> bool:
    """Whether a parameter value written in a reference is 'value'."""
    if value is None:
        return False
    if str(written) == str(value):
        return True
    try:
        return float(written) == float(value)
    except (TypeError, ValueError):
        return False


def _number(value) -> typing.Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class Surfaces:
    """Materials and finishes resolved, and the friction of each pair, once per walk."""

    def __init__(self, ctx: "Context"):
        self.ctx = ctx
        self.materials = {}
        self.finishes = {}
        self.found = {}

    def material(self, reference):
        """The material a canonical reference names, or None."""
        if not isinstance(reference, str) or not reference or self.ctx is None:
            return None
        if reference not in self.materials:
            found = None
            try:
                _project, found = pc_material.lookup(self.ctx, reference, quiet=True)
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("The material %s says nothing of how it grips: %s" % (reference, e))
            self.materials[reference] = found
        return self.materials[reference]

    def finish(self, reference, relative_to: str = ""):
        """The finish a reference names, written in package 'relative_to', or None."""
        if not isinstance(reference, str) or not reference or self.ctx is None:
            return None
        key = (reference, relative_to)
        if key not in self.finishes:
            found = None
            try:
                found = pc_cmf.lookup(self.ctx, "finish", reference, relative_to, quiet=True)
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("The finish %s is not found: %s" % (reference, e))
            self.finishes[key] = found
        return self.finishes[key]

    def friction(self, material_reference, finish_reference) -> typing.Optional[Friction]:
        """How a surface of the material grips in the finish, as the material says; None where it says nothing.

        The material's entry for the finish that names the most of the finish's
        own values: one written for ':sanded;grit=120' is that instance's, one
        written for ':sanded' every instance's, and the first is taken for a
        face sanded at 120. A value the finish was not given is its default.
        """
        key = (material_reference, finish_reference)
        if key in self.found:
            return self.found[key]
        found = None
        material = self.material(material_reference)
        finish = self.finish(finish_reference)
        table = getattr(material, "friction", None) if material is not None else None
        if finish is not None and material is not None and table:
            values = _values(finish)
            best = None
            for written, along, across in table:
                declared = self.finish(written, material.project_name)
                if declared is None:
                    continue
                if (declared.project_name, declared.base_name) != (finish.project_name, finish.base_name):
                    continue
                given = declared.parameter_values
                if not all(_same(value, values.get(name)) for name, value in given.items()):
                    continue
                if best is None or len(given) > best[0]:
                    best = (len(given), along, across)
            if best is not None:
                found = Friction(
                    best[1],
                    best[2],
                    _number(values.get(DIRECTION)),
                    material.reference(),
                    finish.reference(),
                )
        self.found[key] = found
        return found


def _values(finish) -> dict:
    """Every parameter value of a finish's instance: what it was given, else its default."""
    values = {}
    parameters = finish.config.get("parameters") if isinstance(finish.config, dict) else None
    if isinstance(parameters, dict):
        for name, declared in parameters.items():
            values[name] = parameter_value(declared)
    for name, value in (finish.parameter_values or {}).items():
        if values.get(name) is None:
            values[name] = value
    return values


def _summary_sets(node) -> list:
    """The sets the CMF summary of a part's node names, each '{color, material, finish, faces, solids}'."""
    metadata = shape_envelope.metadata_of(node) or {}
    summary = metadata.get(shape_envelope.METADATA_CMF) or {}
    return [entry for entry in (summary.get("sets") or []) if isinstance(entry, dict)]


def _stating(node, surfaces, material) -> bool:
    """Whether the material lists a friction for a surface the part's faces are in: asked before decoding."""
    return any(
        surfaces.friction(entry.get("material") or material, entry.get("finish")) is not None
        for entry in _summary_sets(node)
    )


def section_of(node):
    """The CMF section a part's node carries after its BREP ('cmf_section.Section'), or None."""
    try:
        return pc_cmf.payload_section(node)
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s: its CMF section could not be read: %s" % (node.get("name") or "?", e))
        return None


def own_surface(node, surfaces, material) -> typing.Optional[Friction]:
    """How the part as a whole grips: its material in the finish it is given whole, where that pair is listed.

    'material' is the canonical reference of what the part is made of, for a
    part whose CMF names none. The part's own set of its CMF section: what it
    was declared in (its 'finish' parameter) or what its script gave it whole.
    A part none of whose surfaces is listed is answered from its summary alone,
    and so is one whose summary is a single set covering every face.
    """
    if not shape_envelope.is_shape_object(node) or not _stating(node, surfaces, material):
        return None
    sets = _summary_sets(node)
    if len(sets) == 1 and sets[0].get("faces") == "all":
        return surfaces.friction(sets[0].get("material") or material, sets[0].get("finish"))
    section = section_of(node)
    own = section.own() if section is not None else None
    if own is None:
        return None
    return surfaces.friction(getattr(own, "material", None) or material, getattr(own, "finish", None))


def per_face(node, surfaces, material, part_friction, by_direction: bool) -> typing.Optional[list]:
    """A friction per face of a part ('KEY'), or None where every face grips with 'part_friction'.

    Each face's material in its finish -- its own set's, else the part's own --
    as its material lists it: both figures and the lay with 'by_direction', the
    lower both ways without. A face whose surface is not listed grips with
    'part_friction'. None as well for a part whose faces are not addressed one
    by one, and for one none of whose surfaces is listed.
    """
    if not shape_envelope.is_shape_object(node) or not _stating(node, surfaces, material):
        return None
    section = section_of(node)
    if section is None or not section.faces:
        return None
    plain = [part_friction, part_friction, None]
    entries = []
    for index in range(len(section.faces)):
        face = section.face_set(index)
        found = surfaces.friction(getattr(face, "material", None) or material, getattr(face, "finish", None))
        entries.append(found.entry(by_direction) if found is not None else list(plain))
    if all(entry == plain for entry in entries):
        return None
    return entries


def disagreements(node, surfaces, material, part_friction, by_face: bool) -> dict:
    """'{finish reference: Friction}' of a part's surfaces that a plugin cannot give it, read off its summary.

    Without 'by_face', those whose figures are not the part's one friction, or
    that grip differently along their lay than across it; with it, those that
    grip differently one way than the other, since a plugin that applies
    friction face by face but in no direction gives them the lower both ways.
    """
    if not shape_envelope.is_shape_object(node):
        return {}
    found = {}
    for entry in _summary_sets(node):
        surface = surfaces.friction(entry.get("material") or material, entry.get("finish"))
        if surface is None:
            continue
        if surface.directed or (not by_face and surface.lower != part_friction):
            found[surface.finish] = surface
    return found


def warning(plugin: str, parts: dict, by_face: bool = False) -> typing.Optional[str]:
    """The warning for 'parts' given less than their faces' figures by 'plugin', or None.

    'parts' is '{part name: (its friction, its source, {finish: Friction})}',
    the part's friction as 'partcad.physics' resolved it. 'by_face' says the
    plugin applies friction face by face but in no direction. Names up to five
    parts.
    """
    if not parts:
        return None
    shown = []
    for name in sorted(parts)[:5]:
        friction, source, found = parts[name]
        faces = ", ".join(surface.words() for _finish, surface in sorted(found.items()))
        if by_face:
            shown.append("%s, whose faces are %s" % (name, faces))
        else:
            given = "%g (%s)" % (friction, source) if friction is not None else "the simulator's default"
            shown.append("%s is given %s where faces of it are %s" % (name, given, faces))
    more = " and %d more" % (len(parts) - 5) if len(parts) > 5 else ""
    count = "%d %s" % (len(parts), "part" if len(parts) == 1 else "parts")
    if by_face:
        return (
            "The simulation plugin %s applies friction face by face but in no direction, so %s that grip "
            "differently along their lay than across it %s given the lower figure both ways: %s%s. A plugin whose "
            "capabilities list 'direction' under 'friction' applies both"
            % (plugin, count, "is" if len(parts) == 1 else "are", "; ".join(shown), more)
        )
    return (
        "The simulation plugin %s applies one friction per part, so %s whose faces grip differently %s given "
        "one figure for all of %s faces: %s%s. A plugin whose capabilities list 'face' under 'friction' gives "
        "every face its own"
        % (
            plugin,
            count,
            "is" if len(parts) == 1 else "are",
            "its" if len(parts) == 1 else "their",
            "; ".join(shown),
            more,
        )
    )
