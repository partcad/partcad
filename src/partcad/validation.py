#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a ``validation:`` is: a Python expression a package writes to judge a result by.

Two declarations carry one. A ``qual: sim:`` entry judges a simulation run by
what its plugin reported (``before``, ``after``, ``result``; see
'partcad.simulation'), and a scenario of an engineering analysis judges a solve
by what its implementation measured (``peak_von_mises``, ``peak_displacement``,
...; see 'partcad.cae'). What each expression is handed differs, and is its
caller's to say; how it is evaluated is here, once, so that the two cannot
come to disagree about what an expression may call or what an expression that
raises means.

Standard library only, and no import from 'partcad': 'partcad.cae' imports
this, and that module is tested without a sandbox.
"""

from __future__ import annotations

import builtins
import typing

# What a 'validation:' expression may call. Everything else - '__import__',
# 'open', 'eval' - is absent, and so is every module: the expression is a
# question about a few numbers and dictionaries, and the answer never needs the
# filesystem.
#
# This is not a security boundary and is not meant to be one. A package that
# can declare a 'validation:' can also declare a CadQuery part, which is
# arbitrary code by design; what this is for is that a validation expression
# stays a validation expression, so that a reader of it can see what it asserts
# without having to wonder what else it does.
BUILTINS = {
    name: getattr(builtins, name)
    for name in (
        "abs",
        "all",
        "any",
        "bool",
        "dict",
        "divmod",
        "enumerate",
        "filter",
        "float",
        "int",
        "len",
        "list",
        "map",
        "max",
        "min",
        "pow",
        "range",
        "round",
        "set",
        "sorted",
        "str",
        "sum",
        "tuple",
        "zip",
    )
}


class Outcome(typing.NamedTuple):
    """What evaluating an expression came to.

    'holds' is the verdict, False whenever the expression could not reach one.
    'problem' is None, or why no verdict was reached -- the expression is not
    Python, or raised -- in a sentence led by whatever 'label' the caller gave.
    'unknown' is the name an expression read that its scope did not hold, when
    that is why it raised: the one failure a caller may know more about than
    the expression does (an implementation that measures nothing of that name).
    A builtin left out of 'BUILTINS' is not one: it was refused, not missing.
    """

    holds: bool
    problem: typing.Optional[str] = None
    unknown: typing.Optional[str] = None


def compiled(expression, label: str, source: str = "<validation>"):
    """'expression' compiled, and None; or None, and the sentence saying why it is not an expression.

    An expression may be written over several lines, as a YAML block keeps it.

    Asked on its own by a caller that can refuse a declaration before running
    anything for it -- a solve can take minutes, and an expression that does not
    compile is known wrong before the first of them.
    """
    if not isinstance(expression, str) or not expression.strip():
        return None, "%s is not a Python expression: %r" % (label, expression)
    try:
        return compile(expression.strip(), source, "eval"), None
    except SyntaxError as e:
        error = e
    try:
        # Written over several lines -- a YAML block, 'validation: |', keeps
        # them -- which Python joins only inside brackets. Bracketed on lines of
        # their own, so that a comment on the last line does not swallow the
        # closing one. Tried second, so that an expression that is wrong either
        # way is reported against the line numbers it was written with.
        return compile("(\n%s\n)" % expression.strip(), source, "eval"), None
    except SyntaxError:
        return None, "%s is not a Python expression: %s" % (label, error)


def evaluate(expression, scope: dict, label: str, source: str = "<validation>") -> Outcome:
    """Evaluate 'expression' with the names in 'scope', and say whether it holds.

    'label' is what a sentence calls the expression's owner -- "//p:block: the
    'validation' of the simulation 'stands'" -- and leads every problem.
    'source' is the file name a syntax error is reported against.

    The names go in the globals rather than in a separate locals mapping, and
    that is not a detail: a generator expression compiles to a function of its
    own, and a function body sees the enclosing globals but never a caller's
    locals. The natural way to write one of these expressions is
    "max(f(after[k]) for k in before)", and with the values in locals that fails
    with "name 'after' is not defined" -- only the outermost iterable is
    evaluated in the enclosing scope.

    An expression that raises is a failure of the validation and not of what it
    judges: the run happened, and what did not work is the claim made about it.
    Reported with the exception, because "TypeError" on its own tells whoever
    wrote it nothing.
    """
    code, problem = compiled(expression, label, source)
    if problem:
        return Outcome(False, problem)
    assert code is not None  # 'compiled' gives one or the other
    globals_ = dict(scope)
    globals_["__builtins__"] = BUILTINS
    try:
        verdict = eval(code, globals_)  # pylint: disable=eval-used
    except NameError as e:
        name = getattr(e, "name", None)
        return Outcome(
            False,
            "%s could not be evaluated: %s: %s" % (label, type(e).__name__, e),
            # A name nothing here defines -- not one of the builtins left out
            # on purpose, which is a refusal rather than an absence.
            name if isinstance(name, str) and not hasattr(builtins, name) else None,
        )
    except Exception as e:  # pylint: disable=broad-except
        return Outcome(False, "%s could not be evaluated: %s: %s" % (label, type(e).__name__, e))
    try:
        return Outcome(bool(verdict))
    except Exception as e:  # pylint: disable=broad-except
        # A value with no truth to it -- a numpy array of several, say.
        return Outcome(False, "%s could not be evaluated: %s: %s" % (label, type(e).__name__, e))


def quoted(expression) -> str:
    """The expression as a report quotes it: indented under the line that names it."""
    return str(expression or "").strip().replace("\n", "\n\t\t")
