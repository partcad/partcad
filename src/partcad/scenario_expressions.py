#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A scenario's conditions, said over the parameters of the object it is of.

    parameters:
      thrust: 2.53
    cfd:
      hover:
        disk: {rotor: "%thrust% N"}

Which conditions may is 'partcad_utils.expression_sites.CONDITION_KEYS', which
'pc lint' reads too: the quantities, and none of the names. They are worked out as
an object's scenarios are read and before anything else looks at one - before a
sweep is taken apart, before another scenario's answer is put in the place of a
condition ('partcad.cae_from'), before a requirement's conditions are held to them
('partcad.scenario_conditions') - so that nothing after this knows that there was
an expression. What an answer is remembered by is what they came to.

A scenario with no expression in it is not touched: the very mapping that was
declared goes on, and with it every key that was ever made of it.
"""

import typing

from partcad_utils import expr as pc_expr
from partcad_utils import expression_sites


def worked_out(analysis: str, config, values: typing.Callable) -> tuple:
    """'(config, problem)': a scenario's declaration with its conditions worked out, as a copy.

    The declaration itself where none of them has an expression, 'values' - what
    says the object's parameters - then not being asked. 'problem' is why one could
    not be worked out, as a sentence, or None: the scenario's own run is what
    reports it, since the others are run regardless.
    """
    if not isinstance(config, dict):
        return config, None
    said = [key for key in expression_sites.CONDITION_KEYS.get(analysis, ()) if _has(config.get(key))]
    if not said:
        return config, None
    known, worked = values(), dict(config)
    for key in said:
        try:
            worked[key] = _of(config[key], known)
        except _Failed as e:
            return config, "'%s:' cannot be worked out with its parameters: %s" % (key, e)
    return worked, None


class _Failed(Exception):
    """An expression that has no value, as '<the text>: <why>'."""


def _another_s(value) -> bool:
    """Whether a condition is another scenario's to say, whose 'take:' is worked out where it is asked."""
    return isinstance(value, dict) and expression_sites.CONDITION_FROM in value


def _has(value) -> bool:
    if isinstance(value, str):
        return pc_expr.PATTERN.search(value) is not None
    if _another_s(value):
        return False
    each = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return any(_has(item) for item in each)


def _of(value, known: dict):
    from .requirements import _cause, _worked_out

    if isinstance(value, str) and _has(value):
        try:
            return _worked_out(value, known)
        except pc_expr.ExpressionError as e:
            raise _Failed("%s: %s" % (value, _cause(e))) from e
    if isinstance(value, dict) and not _another_s(value):
        return {key: _of(item, known) for key, item in value.items()}
    if isinstance(value, list):
        return [_of(item, known) for item in value]
    return value
