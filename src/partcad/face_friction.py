#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which friction a part grips with, face by face, by the finish of each face.

Friction is a property of a surface, and what decides the surface is its finish
(see 'cmf.Finish.mu'): timber planed slides at 0.17 where the same timber sawn
grips at 0.23, and the part's material states one figure for both. A finish of
one substance states its 'mu', and every face given that finish grips with it.

Two ways that reaches a simulation, and which one is the simulation plugin's to
say (see 'partcad.simulation.plugin_caps_async'):

  * **One friction per part**, which every simulator can write and every export
    has always been handed ('partcad.physics'): what the part states, else its
    *own* finish's -- the one the part as a whole is given -- else its
    material's. A part whose faces are finished one by one is given that one
    figure for all of them, and a simulation says so in a warning
    ('disagreements').
  * **A friction per face** ('KEY'), for a plugin whose engine applies friction
    to one collision element at a time and whose exporter splits a part's
    collision by it: each face's own finish's, else the part's figure above. A
    part that *states* its friction is taken at its word on every face, as it
    is for every other value it states.

Read off what a part's geometry already carries: the CMF summary in its
metadata names every finish its faces are in, and the CMF section after its
BREP says which face is in which (see 'wrappers/cmf_section.py'). Neither needs
a CAD kernel, and the section is decoded only for a part one of whose finishes
states a friction -- so a tree with no such finish costs a dictionary lookup a
part.
"""

import typing

from . import cmf as pc_cmf
from . import logging as pc_logging
from . import shape_envelope

# The physics property a part's friction per face travels under: one figure
# per face, in 'TopExp::MapShapes' order -- the order the CMF section numbers
# them in, and the one an exporter's 'TopExp' finds them in -- or None for a
# face whose friction nothing states. Only on a part some of whose faces grip
# with something other than its own 'friction', and only for an export that
# asked (see 'output.FACE_FRICTION_KEY'). Its twin is 'FACE_FRICTION' in the
# exporters that read it; a sandbox cannot import this.
KEY = "faceFriction"


class Finishes:
    """Finish references resolved to the friction they state, once per walk."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.found = {}

    def mu(self, reference) -> typing.Optional[float]:
        """The 'mu' the finish 'reference' states, or None: a canonical reference, as a CMF section names it."""
        if not isinstance(reference, str) or not reference or self.ctx is None:
            return None
        if reference not in self.found:
            mu = None
            try:
                declaration = pc_cmf.lookup(self.ctx, "finish", reference, "", quiet=True)
                mu = getattr(declaration, "mu", None) if declaration is not None else None
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("The finish %s lends no friction: %s" % (reference, e))
            self.found[reference] = mu
        return self.found[reference]

    def name(self, reference) -> str:
        """What to call the finish 'reference' in a source or a warning: its name, without the package."""
        if not isinstance(reference, str):
            return "?"
        return reference.rsplit(":", 1)[-1]


def _summary_sets(node) -> list:
    """The sets the CMF summary of a part's node names, each '{color, material, finish, faces, solids}'."""
    metadata = shape_envelope.metadata_of(node) or {}
    summary = metadata.get(shape_envelope.METADATA_CMF) or {}
    return [entry for entry in (summary.get("sets") or []) if isinstance(entry, dict)]


def _stating(node, finishes) -> bool:
    """Whether a finish the part's faces are in states a friction: the one question asked before decoding."""
    return any(finishes.mu(entry.get("finish")) is not None for entry in _summary_sets(node))


def section_of(node):
    """The CMF section a part's node carries after its BREP ('cmf_section.Section'), or None."""
    try:
        return pc_cmf.payload_section(node)
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s: its CMF section could not be read: %s" % (node.get("name") or "?", e))
        return None


def own_finish(node, finishes) -> typing.Tuple[typing.Optional[str], typing.Optional[float]]:
    """(reference, mu) of the finish a part as a whole is given, where that finish states a friction; else (None, None).

    The part's own set of its CMF section: what it was declared in (its
    'finish' parameter) or what its script gave it whole. A part none of whose
    finishes states a friction is answered from its summary alone. One whose
    summary is a single set covering every face is too: that set is its own.
    """
    if not shape_envelope.is_shape_object(node) or not _stating(node, finishes):
        return None, None
    sets = _summary_sets(node)
    if len(sets) == 1 and sets[0].get("faces") == "all":
        reference = sets[0].get("finish")
        mu = finishes.mu(reference)
        return (reference, mu) if mu is not None else (None, None)
    section = section_of(node)
    own = section.own() if section is not None else None
    reference = getattr(own, "finish", None)
    mu = finishes.mu(reference)
    return (reference, mu) if mu is not None else (None, None)


def per_face(node, finishes, part_friction) -> typing.Optional[list]:
    """A friction per face of a part, or None where every face grips with 'part_friction'.

    Each face's finish's - its own, else the part's own (which is what the
    section's 'face_set' reads) - and 'part_friction' for a face whose finish
    states none. None as well for a part whose faces are not addressed one by
    one, and for one none of whose finishes states a friction: either way
    every face is the part.
    """
    if not shape_envelope.is_shape_object(node) or not _stating(node, finishes):
        return None
    section = section_of(node)
    if section is None or not section.faces:
        return None
    values = []
    for index in range(len(section.faces)):
        mu = finishes.mu(section.face_set(index).finish)
        values.append(float(mu) if mu is not None else part_friction)
    if all(value == part_friction for value in values):
        return None
    return values


def disagreements(node, finishes, part_friction) -> dict:
    """'{finish reference: mu}' of the finishes a part's faces are in whose friction is not 'part_friction'.

    Read off the summary, so nothing is decoded: what a warning names when the
    part is to be given one friction for all of them. Empty for a part all of
    whose faces agree with it.
    """
    if not shape_envelope.is_shape_object(node):
        return {}
    found = {}
    for entry in _summary_sets(node):
        reference = entry.get("finish")
        mu = finishes.mu(reference)
        if mu is not None and mu != part_friction:
            found[reference] = mu
    return found


def warning(plugin: str, parts: dict, finishes) -> typing.Optional[str]:
    """The warning for 'parts' given one friction each where their faces' finishes state others, or None.

    'parts' is '{part name: (its friction, its source, {finish: mu})}', the
    part's friction as 'partcad.physics' resolved it. Says which plugin wrote
    one per part and why it matters, and names up to five parts.
    """
    if not parts:
        return None
    shown = []
    for name in sorted(parts)[:5]:
        friction, source, found = parts[name]
        given = "%g (%s)" % (friction, source) if friction is not None else "the simulator's default"
        faces = ", ".join("%g %s" % (mu, finishes.name(reference)) for reference, mu in sorted(found.items()))
        shown.append("%s is given %s where faces of it are %s" % (name, given, faces))
    more = " and %d more" % (len(parts) - 5) if len(parts) > 5 else ""
    return (
        "The simulation plugin %s applies one friction per part, so %d %s finished face by face %s given one "
        "figure for all of %s faces: %s%s. A plugin whose capabilities list 'face' under 'friction' gives every "
        "face its finish's"
        % (
            plugin,
            len(parts),
            "part" if len(parts) == 1 else "parts",
            "is" if len(parts) == 1 else "are",
            "its" if len(parts) == 1 else "their",
            "; ".join(shown),
            more,
        )
    )
