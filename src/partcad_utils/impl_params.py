#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What '--impl-param' says: the parameters of the implementation an analysis runs under, for one run.

'-p'/'--param' sets a parameter of the *object* (see 'partcad_utils.parameters').
This is the other kind: a parameter the package implementing an analysis declares
on its file type -- 'mesh_size' of '//pub/feature/cae/calculix:fea' -- which a
package re-tunes in a 'cae:' section of its own and a scenario re-tunes in its
'params:'. A value given here outranks both, for this run only.

A value is written '<name>=<value>', as '-p' takes one, or
'<analysis>.<name>=<value>' to say which analysis it is for. The second form is
for a command that runs several -- 'pc qual test' runs the 'fea', 'dynamic',
'thermal', 'cfd' and 'warpage' checks of every part it reaches -- where a name one solver
declares would otherwise be refused by the others as unknown.

Read here, by the client before it sends and by the daemon as it runs, so that
'pc', the MCP server and the daemon read one '<analysis>.<name>=<value>' one way.
What a value *means* -- its type, its bounds, whether the implementation has the
parameter at all -- is the implementation's declaration, which only the daemon
can read (see 'partcad.implementation_parameters').
"""

from . import parameters
from .user_config import DEFAULT_CAE_IMPLEMENTATIONS

# The analyses a value can be scoped to: 'pc cae <analysis>'.
ANALYSES = tuple(DEFAULT_CAE_IMPLEMENTATIONS)

# What the values travel as in a request, beside '-p''s 'params'.
REQUEST_KEY = "impl_params"


def for_analysis(value, analysis: str, strict: bool = False) -> dict:
    """The values that apply to one analysis's implementation, by parameter name.

    ``value`` is what the request carries: a list of '<name>=<value>' strings,
    which is what 'pc' sends, or a mapping, which is what an agent sends (see
    'parameters.assignments'). A name scoped to this analysis wins over the
    same name unscoped; one scoped to another analysis is left out -- or, with
    ``strict``, refused, for a command that runs one analysis and so cannot have
    meant it ('pc cae thermal --impl-param fea.mesh_size=0.02').

    Raises:
        ValueError: an item is not '<name>=<value>', names no parameter after
            its scope, or (``strict``) is scoped to another analysis.
    """
    values = parameters.assignments(value)
    unscoped, scoped = {}, {}
    for name, text in values.items():
        scope, dot, rest = name.partition(".")
        if dot and scope in ANALYSES:
            if not rest:
                raise ValueError("'%s=%s' names no parameter after '%s.'" % (name, text, scope))
            if scope != analysis:
                if strict:
                    raise ValueError(
                        "'%s=%s' is for the '%s' analysis, and this runs '%s'" % (name, text, scope, analysis)
                    )
                continue
            scoped[rest] = text
        else:
            unscoped[name] = text
    return {**unscoped, **scoped}


def check(value) -> list:
    """The items of '--impl-param', each checked to be '<[analysis.]name>=<value>'; raises ``ValueError``."""
    items = list(value or ())
    for item in items:
        for analysis in ANALYSES:
            # Not strict: whether a scope fits the command is the command's to say.
            for_analysis([item], analysis)
    return items
