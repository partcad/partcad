#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'analysis:', the one section of a package that says who runs an analysis, and the two it was before.

An implementation of an analysis was declared under 'cae:', and an engine of a
multibody simulation under 'simulation:', a section of its own. Both are
declared under 'analysis:' now (the owner's answer to O3 of
docs/design/analysis-framework.md)::

    analysis:
      fea: {path: solve.py, extension: glb}
      mujoco: {kind: multibody, path: simulate.py, format: mjcf}
      render: {png: {legend: false}}                 # the results of solvers
      multibody: {render: {webm: {quality: 80}}}     # the runs of engines

An entry is an engine where it says 'kind: multibody', or is called
'multibody'. That one is also where the file types of a run are nested, as
'fea: render:' says how the FEA of the parts of a package is drawn.

'cae:' is read as the same section and nothing is said of it. 'simulation:' is
retired: it is read as it always was, and the package the user stands in is told
to move it. A package that has to work with a PartCAD from before 'analysis:'
may state both, alike.

What reads a package goes on finding 'cae:' and 'simulation:': 'normalize()'
puts everything there as a configuration is loaded, so that a package that
changes how it spells this changes no key of anything that is cached.
"""

import typing

from . import logging as pc_logging
from . import output

SECTION = "analysis"

# What an entry says it runs, and the one thing it can say: a solver is asked
# whichever analysis names it, and says what it reads of one ('reads:').
KIND = "kind"
MULTIBODY = "multibody"

# The kinds of object that may re-tune an implementation, or say how what its runs leave is drawn.
OBJECTS = ("parts", "assemblies", "scenes")


def is_engine(name: str, entry) -> bool:
    """Whether an entry of the section is an engine of multibody simulations, and not a solver."""
    return name == MULTIBODY or (isinstance(entry, dict) and entry.get(KIND) == MULTIBODY)


def _together(found: dict, name: str, value, where: str, say) -> None:
    """Add 'name' to a section, over what an older spelling already put there: said where the two differ."""
    if name in output.NESTED_KEYS and isinstance(found.get(name), dict) and isinstance(value, dict):
        found[name] = output.merge(found[name], value)
        return
    if name in found and found[name] != value:
        say("%s: '%s:' states '%s:' as well, and not alike. Keep it under '%s:'" % (where, SECTION, name, SECTION))
    found[name] = value


def normalize(config: dict, where: str, say: typing.Callable = pc_logging.error) -> typing.List[str]:
    """Put what 'analysis:' and 'cae:' of a configuration - a package's, or an object's - say under 'cae:' and 'simulation:'.

    In place, and in new mappings: a section may be shared by an anchor of the
    file. Returns the names 'simulation:' states and 'analysis:' does not, which
    are what is left to move.
    """
    solvers: dict = {}
    engines = dict(config[output.SIMULATE]) if isinstance(config.get(output.SIMULATE), dict) else {}
    written = set(engines)
    moved = set()
    seen = False
    for spelling in (output.CAE, SECTION):
        section = config.get(spelling)
        if not isinstance(section, dict):
            if section is not None:
                say("%s: '%s:' is not a mapping of names to what implements each" % (where, spelling))
            continue
        seen = seen or spelling == SECTION
        for name, entry in section.items():
            # Under 'cae:' any other 'kind' is a parameter of the solver's own, as it always was.
            if spelling == SECTION and isinstance(entry, dict) and KIND in entry and entry[KIND] != MULTIBODY:
                say(
                    "%s: '%s: %s: %s:' is %r: the one there is to say is '%s', of an engine"
                    % (where, spelling, name, KIND, entry[KIND], MULTIBODY)
                )
                entry = {key: value for key, value in entry.items() if key != KIND}
            if name in output.NESTED_KEYS or not is_engine(name, entry):
                _together(solvers, name, entry, where, say)
                continue
            seen = True
            entry = {key: value for key, value in (output.normalize(entry) or {}).items() if key != KIND}
            if name == MULTIBODY:
                # How the runs are drawn and written, whichever engine made them.
                for nested in output.NESTED_KEYS & set(entry):
                    moved.add(nested)
                    _together(engines, nested, entry.pop(nested), where, say)
                if not entry:
                    continue
            moved.add(name)
            _together(engines, name, entry, where, say)
    if seen:
        config.pop(SECTION, None)
        if solvers:
            config[output.CAE] = solvers
        else:
            config.pop(output.CAE, None)
        if engines:
            config[output.SIMULATE] = engines
    return sorted(written - moved)


def normalize_package(config: dict, name: str, own: bool) -> None:
    """'normalize()' of a package's configuration and of every object in it.

    'own': whether it is the package the user stands in, who can change it. A
    package from somewhere else says 'simulation:' until its author moves it, and
    whoever uses it can do nothing about that.
    """
    left = normalize(config, name)
    if left and own:
        pc_logging.warning(
            "%s: '%s:' is retired: declare what it has (%s) under '%s:', %s. It is still read, "
            "and will not be in a later release"
            % (
                name,
                output.SIMULATE,
                ", ".join("'%s'" % each for each in left),
                SECTION,
                "an engine with '%s: %s' and 'render:' and 'export:' under '%s:'" % (KIND, MULTIBODY, MULTIBODY),
            )
        )
    for kind in OBJECTS:
        objects = config.get(kind)
        if not isinstance(objects, dict):
            continue
        for object_name, declaration in objects.items():
            if isinstance(declaration, dict):
                normalize(declaration, "%s:%s" % (name, object_name))
