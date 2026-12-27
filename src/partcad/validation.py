#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a ``validation:`` is: the criteria a package judges a result by, each a Python expression.

Two declarations carry one. A simulation is judged by what its plugin reported
(``before``, ``after``, ``result``; see 'partcad.simulation'), and a scenario of
an engineering analysis by what its implementation measured
(``peak_von_mises``, ``peak_displacement``, ...; see 'partcad.cae'). What each
expression is handed differs, and is its caller's to say; what a criterion is
and how it is evaluated is here, once, so that the two cannot come to disagree
about what an expression may call or what an expression that raises means.

**Three forms, one meaning** ('parse'): one expression, a list of them, or a map
of names to them. A scenario holds when every criterion does. One expression is
split where it is a top-level ``and``, read with 'ast' and never by text, so
that a validation written before there were criteria is judged conjunct by
conjunct with no edit. A criterion with no name is called by its number.

**``%...%`` is worked out first** ('worked_out'), over the parameters of the
object being judged, and put back as a literal: ``peak_displacement <=
%thickness / 10%`` is a limit that follows the design. How one is worked out is
the caller's to hand over (``resolve``), which is
'partcad_utils.expr.evaluate' over those parameters. So a ``%`` is no longer
Python's remainder here: ``%%`` is - ``after["count"] %% 2 == 0`` - and a single
one written as an operator is refused, saying so. ``%%`` is read before the
expressions are looked for, so that ``a %% b + %x%`` is a remainder and a
parameter; inside a text it is two characters, as they are written.

**What a criterion read is recorded** ('judge'): its scope is handed over
wrapped in a dict and a list that note each path read out of them, so that a
client can say which numbers, and which bodies, decided. See 'Reads'.

Standard library only, and no import from 'partcad' or 'partcad_utils':
'partcad.cae' imports this, and that module is tested without a sandbox.
"""

from __future__ import annotations

import ast
import builtins
import json
import keyword
import math
import re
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
    tree, _text, problem = _parsed(expression, label, source)
    if problem:
        return None, problem
    return compile(tree, source, "eval"), None


def _parsed(
    expression, label: str, source: str = "<validation>"
) -> typing.Tuple[typing.Any, typing.Any, typing.Optional[str]]:
    """'expression' as '(tree, text, None)', 'text' being what the tree was read from; or '(None, None, problem)'."""
    if not isinstance(expression, str) or not expression.strip():
        return None, None, "%s is not a Python expression: %r" % (label, expression)
    text = _python(expression.strip())
    try:
        # Compiled as well as parsed: some of what is not an expression is the
        # compiler's to say (an 'await' outside of a function).
        tree = ast.parse(text, source, "eval")
        compile(tree, source, "eval")
        return tree, text, None
    except (SyntaxError, ValueError) as e:
        error = e
    # Written over several lines -- a YAML block, 'validation: |', keeps
    # them -- which Python joins only inside brackets. Bracketed on lines of
    # their own, so that a comment on the last line does not swallow the
    # closing one. Tried second, so that an expression that is wrong either
    # way is reported against the line numbers it was written with.
    text = "(\n%s\n)" % text
    try:
        tree = ast.parse(text, source, "eval")
        compile(tree, source, "eval")
        return tree, text, None
    except (SyntaxError, ValueError):
        return None, None, "%s is not a Python expression: %s" % (label, error)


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
    return _run(code, globals_, label)


def _run(code, globals_: dict, label: str) -> Outcome:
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


def value_of(expression, scope: dict, label: str, source: str = "<value>"):
    """What an expression comes to, and None; or None, and the sentence saying why it comes to nothing.

    Written and read as a criterion is ('%%' for a remainder), and evaluated with
    the same names and the same builtins: a value that is taken out of an answer
    rather than a claim about it ('cae_from').
    """
    _tree, _text, spans, problem = _read(expression, label, source)
    if problem:
        return None, problem
    if spans:
        return None, "%s has '%%...%%' in it, and is worked out over an answer and not over parameters" % label
    code, problem = compiled(_python(expression), label, source)
    if problem:
        return None, problem
    assert code is not None  # 'compiled' gives one or the other
    globals_ = {**scope, "__builtins__": BUILTINS}
    try:
        return eval(code, globals_), None  # pylint: disable=eval-used
    except Exception as e:  # pylint: disable=broad-except
        return None, "%s could not be evaluated: %s: %s" % (label, type(e).__name__, e)


def reads_of(expression, scope: dict, label: str, aliases: typing.Optional[dict] = None) -> list:
    """What an expression that comes to a value ('value_of') reads on the way to it, as a criterion's 'reads' say it."""
    return _evaluate_noting(expression, scope, label, "<value>", aliases)[1]


def quoted(expression) -> str:
    """The expression as a report quotes it: indented under the line that names it."""
    return str(expression or "").strip().replace("\n", "\n\t\t")


# ---------------------------------------------------------------------------
# Criteria
# ---------------------------------------------------------------------------

# An expression over the object's parameters, as it is written inside a
# criterion: 'partcad_utils.expr.PATTERN', which a test holds this one to.
PATTERN = re.compile(r"%([^%]+)%")

# What stands in for one while the criterion around it is read as Python.
_PLACEHOLDER = "__pc_expr_%d__"

# The remainder of a division, as a criterion writes it, and what holds its place
# while the '%...%' around it are looked for: as long as it, so that what is
# found is found where it is written. 'partcad_utils.expr' has the same two.
REMAINDER = "%%"
_HELD = "\x00\x00"

# A text of a criterion or a comment, in which a '%' is a character; or a '%' outside of one.
_TEXT_OR_PERCENT = re.compile(
    r"""(?P<text>'''(?:\\.|[^\\])*?'''|\"\"\"(?:\\.|[^\\])*?\"\"\"|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|\#[^\n]*)"""
    r"""|(?P<percent>%+)""",
    re.S,
)

# Said wherever a '%' was not what was meant.
REMAINDER_HINT = (
    "a '%' in a 'validation' starts or ends an expression over the object's parameters, such as "
    "'%thickness / 10%'; the remainder of a division is 'a %% b', or 'divmod(a, b)[1]'"
)


def _outside_texts(expression: str, change: typing.Callable[[str], str]) -> str:
    """'expression' with each run of '%' that is not inside one of its texts, nor a comment, as 'change' has it."""
    return _TEXT_OR_PERCENT.sub(lambda m: m.group("text") or change(m.group("percent")), expression)


def _python(expression: str) -> str:
    """'expression' as Python reads it: each '%%' of it the remainder of a division, and each in a text of it two characters."""
    return _outside_texts(expression, lambda run: run.replace(REMAINDER, "%"))


def _has_lone(expression: str) -> bool:
    """Whether 'expression', with its '%...%' masked, has a '%' that is neither one of those nor of a '%%'."""
    found = []
    _outside_texts(expression, lambda run: found.append(len(run) % 2) or run)
    return any(found)


class Criterion(typing.NamedTuple):
    """One thing a result has to be: a name, and the expression as the package wrote it.

    'named' is whether the package gave the name. One it did not is called by
    its number, from 1, in the order the criteria are written.
    """

    name: str
    expression: str
    named: bool = False


def _masked(expression: str):
    """'expression' with a name in the place of each '%...%', and what each stands for, by that name."""
    spans = {}

    def stand_in(match):
        name = _PLACEHOLDER % len(spans)
        spans[name] = match.group(0).replace(_HELD, REMAINDER)
        return name

    return PATTERN.sub(stand_in, expression.replace(REMAINDER, _HELD)).replace(_HELD, REMAINDER), spans


def _unmasked(text: str, spans: dict) -> str:
    """A piece of what a masked criterion was read as, as the package wrote it: '%%' and '%...%' again."""
    text = _outside_texts(text, lambda run: run.replace("%", REMAINDER))
    for name, written in spans.items():
        text = text.replace(name, written)
    return text


def _read(
    expression, label: str, source: str = "<validation>"
) -> typing.Tuple[typing.Any, typing.Any, dict, typing.Optional[str]]:
    """A criterion, with its '%...%' masked, as '(tree, text, spans, problem)'."""
    if not isinstance(expression, str):
        return None, None, {}, "%s is not a Python expression: %r" % (label, expression)
    masked, spans = _masked(expression)
    tree, text, problem = _parsed(masked, label, source)
    if problem:
        return None, None, spans, "%s (%s)" % (problem, REMAINDER_HINT) if "%" in expression else problem
    if _has_lone(masked):
        return None, None, spans, "%s uses '%%' as an operator, and %s" % (label, REMAINDER_HINT)
    return tree, text, spans, None


def _conjuncts(node) -> list:
    """The operands of an 'and' that is the whole of an expression, one nested in another opened up; else the node."""
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        return [each for value in node.values for each in _conjuncts(value)]
    return [node]


def parse(validation, label: str, source: str = "<validation>"):
    """The criteria a declaration states, as '(criteria, None)'; or '([], problem)' for one that is none of the forms.

    Every expression is read as Python here, with nothing worked out and
    nothing evaluated, so that a caller can refuse a declaration before a solve
    that would take minutes.
    """
    if isinstance(validation, str):
        tree, text, spans, problem = _read(validation, label, source)
        if problem:
            return [], problem
        parts = _conjuncts(tree.body)
        # A name one conjunct gives and the next reads is lost between two.
        if len(parts) < 2 or any(isinstance(node, ast.NamedExpr) for node in ast.walk(tree)):
            return [Criterion("1", validation.strip())], None
        return [
            Criterion(str(index), _unmasked(ast.get_source_segment(text, part) or "", spans))
            for index, part in enumerate(parts, 1)
        ], None

    if isinstance(validation, dict):
        entries = [(name, expression, True) for name, expression in validation.items()]
    elif isinstance(validation, (list, tuple)):
        entries = [(str(index), expression, False) for index, expression in enumerate(validation, 1)]
    else:
        return [], "%s is not a Python expression, a list of them or a map of names to them: %r" % (label, validation)
    if not entries:
        return [], "%s states no criterion" % label
    criteria = []
    for name, expression, named in entries:
        criterion = Criterion(str(name), expression.strip() if isinstance(expression, str) else expression, named)
        _tree, _text, _spans, problem = _read(criterion.expression, criterion_label(label, criterion), source)
        if problem:
            return [], problem
        criteria.append(criterion)
    return criteria, None


def criterion_label(label: str, criterion: Criterion) -> str:
    """What a sentence calls one criterion: 'label', then its name or its number."""
    return "%s (criterion %s)" % (label, "'%s'" % criterion.name if criterion.named else criterion.name)


def text_of(validation, folded: bool = False) -> typing.Optional[str]:
    """A declaration of any form as one text, for whoever shows it whole; None for none.

    An expression is itself. A list is a criterion a line, and a map a line of
    'name: expression' each. 'folded' puts each on one line, however many it is
    written over, so that a line is a criterion.
    """
    if not validation:
        return None

    def told(each) -> str:
        return " ".join(str(each).split()) if folded else str(each).strip()

    if isinstance(validation, dict):
        return "\n".join("%s: %s" % (name, told(each)) for name, each in validation.items())
    if isinstance(validation, (list, tuple)):
        return "\n".join(told(each) for each in validation)
    return told(validation) if folded else str(validation)


def names(validation) -> set:
    """Every name the criteria of a declaration read, or an empty set for one that cannot be read.

    What a caller asks before working out something it would hand over: what a
    subject weighs takes building it, and is worth it only to a criterion that
    reads it.
    """
    criteria, _problem = parse(validation, "") if validation else ([], None)
    found = set()
    for criterion in criteria:
        tree, _text, spans, _problem = _read(criterion.expression, "")
        if tree is not None:
            found.update(node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id not in spans)
    return found


def free_names(validation) -> set:
    """The names the criteria of a declaration read out of what they are handed: not a builtin, nor one they bind."""
    found = set()
    for criterion in (parse(validation, "") if validation else ([], None))[0]:
        tree, _text, spans, _problem = _read(criterion.expression, "")
        if tree is None:
            continue
        nodes = [node for node in ast.walk(tree) if isinstance(node, ast.Name)]
        found.update(
            node.id for node in nodes if isinstance(node.ctx, ast.Load) and node.id not in spans | BUILTINS.keys()
        )
        found.difference_update(_bound(tree))
    return found


def has_expressions(validation) -> bool:
    """Whether any criterion of a declaration has a '%...%' to work out."""
    if isinstance(validation, dict):
        return any(has_expressions(each) for each in validation.values())
    if isinstance(validation, (list, tuple)):
        return any(has_expressions(each) for each in validation)
    return isinstance(validation, str) and bool(_masked(validation)[1])


def _literal(value) -> str:
    """A value worked out, as the Python that says it.

    A float to twelve significant digits, as a requirement's is
    ('requirements._worked_out'): what a reader is shown is '0.3', not
    '0.30000000000000004'.
    """
    if isinstance(value, float):
        if not math.isfinite(value):
            return "float(%r)" % str(value)
        value = float("%.12g" % value)
    if isinstance(value, (list, tuple)):
        items = [_literal(each) for each in value]
        if isinstance(value, tuple):
            return "(%s%s)" % (", ".join(items), "," if len(items) == 1 else "")
        return "[%s]" % ", ".join(items)
    text = repr(value)
    # '-3 ** 2' is -9: a negative number put where a name stood stays one operand.
    return "(%s)" % text if text.startswith("-") else text


def _inside_text(value) -> str:
    """A value worked out, as it reads inside a text of the expression: 'after["bodies"]["leg-%count%"]'."""
    if isinstance(value, bool):
        said = "true" if value else "false"
    elif isinstance(value, float) and value.is_integer():
        said = str(int(value))
    else:
        said = str(value)
    return said.replace("\\", "\\\\").replace("'", "\\'").replace('"', '\\"').replace("\n", "\\n")


def worked_out(
    expression: str, resolve: typing.Optional[typing.Callable], label: str
) -> typing.Tuple[typing.Any, typing.Optional[str]]:
    """'expression' with each '%...%' worked out and put back as a literal: '(text, None)', or '(None, problem)'.

    'resolve' is handed what is between the two '%' and answers with its value,
    or raises saying why there is none. Without one an expression that has a
    '%...%' cannot be worked out at all. A '%%' is left as it is written.
    """
    tree, _text, spans, problem = _read(expression, label)
    if problem:
        return None, problem
    if not spans:
        return expression, None
    in_text = {
        name
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        for name in spans
        if name in node.value
    }
    masked, _spans = _masked(expression)
    for name, written in spans.items():
        if resolve is None:
            return None, "%s states '%s', and nothing says over what it is worked out" % (label, written)
        try:
            # Python's own there: what is between the two is an expression of the parameters.
            value = resolve(written[1:-1].replace(REMAINDER, "%"))
        except Exception as e:  # pylint: disable=broad-except
            cause = getattr(e, "cause", None) or e
            hint = " (%s)" % REMAINDER_HINT if written[1:2].isspace() or REMAINDER in written else ""
            return None, "%s cannot be worked out: '%s': %s%s" % (label, written, cause, hint)
        masked = masked.replace(name, _inside_text(value) if name in in_text else _literal(value))
    return masked, None


# ---------------------------------------------------------------------------
# What a criterion read
# ---------------------------------------------------------------------------


class Reads:
    """The paths a criterion read out of its scope, as they are read.

    A path is a tuple of keys and indexes, led by the name in the scope. It is
    recorded at the deepest subscript reached: 'after["bodies"]["b"]["pos"][2]'
    is one path, and none of the containers on the way to it. A container that
    is iterated, measured, compared or handed whole to a builtin is recorded
    as itself, and covers everything under it. So is one that was reached and
    then used in a way nothing here sees ('pending'), which is the safe
    answer: what decided is somewhere in it.
    """

    def __init__(self, aliases: typing.Optional[dict] = None):
        self.paths: dict = {}
        self.pending: dict = {}
        # {a name in the scope: the names it holds that are names of the scope
        # too}: 'measurements["reaction"]' and 'reaction' are one value, and
        # 'result["after"]' is 'after'. A path is said under the short one.
        self.aliases = aliases or {}

    def value(self, value, path: tuple):
        """'value' as a criterion is handed it at 'path': wrapped, or recorded."""
        if type(value) is dict:  # pylint: disable=unidiomatic-typecheck
            wrapped = TracedDict(value, self, path)
        elif type(value) is list:  # pylint: disable=unidiomatic-typecheck
            wrapped = TracedList(value, self, path)
        else:
            self.record(path)
            return value
        # Held as well as named: an id is only unique among what is alive.
        self.pending[id(wrapped)] = (wrapped, path)
        return wrapped

    def record(self, path: tuple) -> None:
        self.paths[path] = None

    def passed_through(self, wrapped) -> None:
        self.pending.pop(id(wrapped), None)

    def said(self) -> list:
        """The paths as text, in the order they were read, without any that another one covers."""
        for _wrapped, path in self.pending.values():
            self.record(path)
        self.pending.clear()
        named: dict = {}
        for path in self.paths:
            inner = self.aliases.get(path[0])
            if inner is None:
                named[path] = None
            elif len(path) == 1:
                named.update({(name,): None for name in inner} or {path: None})
            else:
                named[path[1:] if path[1] in inner else path] = None
        outermost = [path for path in named if not any(path[:length] in named for length in range(1, len(path)))]
        return [path_text(path) for path in outermost]


_PLAIN_KEY = re.compile(r"[A-Za-z0-9_-]+")


def path_text(path: tuple) -> str:
    """A path as a client reads it: 'after.bodies.block.pos[2]'.

    A key that is not letters, digits, '_' and '-' is quoted, as JSON:
    'after.bodies["base/leg.1"].pos[2]'.
    """
    text = ""
    for step in path:
        if isinstance(step, int) and not isinstance(step, bool):
            text += "[%d]" % step
        elif isinstance(step, str) and _PLAIN_KEY.fullmatch(step):
            text += "%s%s" % ("." if text else "", step)
        else:
            text += "[%s]" % json.dumps(str(step))
    return text


def touches(read: str, path: str) -> bool:
    """Whether what was read, one of a criterion's 'reads', has the value at 'path' in it, or is a part of that value."""
    return any(
        one == other or one.startswith((other + ".", other + "[")) for one, other in ((read, path), (path, read))
    )


class _Traced:
    """What 'TracedDict' and 'TracedList' share: a container that says what is read out of it."""

    _reads: Reads
    _path: tuple

    def _whole(self) -> None:
        self._reads.passed_through(self)
        self._reads.record(self._path)

    def _child(self, value, key):
        self._reads.passed_through(self)
        return self._reads.value(value, self._path + (key,))


class TracedDict(_Traced, dict):
    """A dict that records what is read out of it; every builtin takes it as the dict it is."""

    def __init__(self, value: dict, reads: Reads, path: tuple):
        super().__init__(value)
        self._reads, self._path = reads, path

    def __getitem__(self, key):
        try:
            value = dict.__getitem__(self, key)
        except KeyError:
            # The deepest that was reached is this.
            self._whole()
            raise
        return self._child(value, key)

    def get(self, key, default=None):
        if dict.__contains__(self, key):
            return self[key]
        self.__contains__(key)
        return default

    def __contains__(self, key):
        # A question about that one key, there or not.
        self._reads.passed_through(self)
        self._reads.record(self._path + (key,))
        return dict.__contains__(self, key)


class TracedList(_Traced, list):
    """A list that records what is read out of it; every builtin takes it as the list it is."""

    def __init__(self, value: list, reads: Reads, path: tuple):
        super().__init__(value)
        self._reads, self._path = reads, path

    def __getitem__(self, index):
        if isinstance(index, slice):
            self._reads.passed_through(self)
            for each in range(*index.indices(list.__len__(self))):
                self._reads.record(self._path + (each,))
            return list.__getitem__(self, index)
        try:
            value = list.__getitem__(self, index)
        except (IndexError, TypeError):
            self._whole()
            raise
        position = index.__index__()
        return self._child(value, position + list.__len__(self) if position < 0 else position)


def _reading_whole(base, name):
    method = getattr(base, name)

    def reading(self, *args, **kwargs):
        self._whole()  # pylint: disable=protected-access
        return method(self, *args, **kwargs)

    reading.__name__ = name
    return reading


# Everything else either can be asked is about the whole of it. What comes out
# is as it was handed in, not wrapped: the container is recorded, and covers it.
for _base, _traced in ((dict, TracedDict), (list, TracedList)):
    for _name in (
        "__iter__",
        "__len__",
        "__reversed__",
        "__eq__",
        "__ne__",
        "__lt__",
        "__le__",
        "__gt__",
        "__ge__",
        "__add__",
        "__mul__",
        "__rmul__",
        "__or__",
        "__ror__",
        "__repr__",
        "copy",
        "count",
        "index",
        "items",
        "keys",
        "values",
    ):
        if hasattr(_base, _name):
            setattr(_traced, _name, _reading_whole(_base, _name))
TracedList.__contains__ = _reading_whole(list, "__contains__")
# Defining '__eq__' would have done this in a class body: neither can be hashed.
TracedDict.__hash__ = None
TracedList.__hash__ = None


class _NotedNames(ast.NodeTransformer):
    """A name of the scope read through a call that records it, wherever nothing in the expression binds it."""

    CALL = "__pc_read__"

    def __init__(self, noted: set):
        self.noted = noted

    def visit_Name(self, node):  # pylint: disable=invalid-name
        if not isinstance(node.ctx, ast.Load) or node.id not in self.noted:
            return node
        call = ast.Call(ast.Name(self.CALL, ast.Load()), [ast.Constant(node.id)], [])
        return ast.fix_missing_locations(ast.copy_location(call, node))


def _bound(tree) -> set:
    """The names an expression binds itself: a generator's, a lambda's, a ':='s."""
    bound = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load)}
    return bound | {node.arg for node in ast.walk(tree) if isinstance(node, ast.arg)}


def _evaluate_noting(expression: str, scope: dict, label: str, source: str, aliases: typing.Optional[dict]):
    """'evaluate', and what the expression read: '(Outcome, [path, ...])'."""
    tree, _text, problem = _parsed(expression, label, source)
    if problem:
        return Outcome(False, problem), []
    reads = Reads(aliases)
    # A name a generator, a lambda or a ':=' binds is that name wherever it is
    # written: left alone, so that nothing is read out of the scope for it.
    noted = set(scope) - _bound(tree)
    code = compile(_NotedNames(noted).visit(tree), source, "eval")
    globals_ = dict(scope)
    globals_[_NotedNames.CALL] = lambda name: reads.value(scope[name], (name,))
    globals_["__builtins__"] = BUILTINS
    outcome = _run(code, globals_, label)
    return outcome, reads.said()


def judge(
    validation,
    scope: dict,
    label: str,
    source: str = "<validation>",
    resolve: typing.Optional[typing.Callable] = None,
    aliases: typing.Optional[dict] = None,
    unknown: typing.Optional[typing.Callable] = None,
    doubt: typing.Optional[typing.Callable] = None,
) -> typing.Optional[dict]:
    """What a declaration's criteria make of 'scope', as the plain data every client is handed; None for no declaration.

        {"expression": the declaration as one text ('text_of'),
         "holds": whether every criterion does, False wherever no verdict was reached,
         "problem": why none was reached, or None,
         "missing": a name an expression read that whoever made the result did not report, or None,
         "criteria": [{"name", "expression", "holds", "problem", "missing", "reads"}, ...]}

    A criterion's 'expression' is as it was evaluated, its '%...%' worked out
    ('resolve', see 'worked_out'); one that differs from what was written has
    that as 'written'. 'reads' is what it read, by path (see 'Reads',
    'aliases').

    A caller that hands over what is known of the object itself beside the
    result adds those numbers as 'facts': nothing the run reports says them.

    'unknown' is asked about a name an expression read that the scope does not
    hold, as 'unknown(label, name)', and answers with '(problem, missing)':
    the sentence that says so better than a NameError does, and whether it is
    the maker of the result that left it out.

    'doubt' is asked about what a criterion read, as 'doubt(label, reads)', and answers
    with the sentence why nothing can be told by it, or None: no verdict is reached on
    a number that whoever made it says is not to be relied on.

    Where one expression was split at its 'and's, a conjunct after one that
    does not hold may have relied on it ('"b" in after and after["b"] > 0'), as
    Python would not have come to it: what is wrong with such a one is on the
    criterion, and is not why the whole has no verdict.
    """
    if not validation:
        return None
    verdict = {"expression": text_of(validation), "holds": False, "problem": None, "missing": None, "criteria": []}
    criteria, problem = parse(validation, label, source)
    if problem:
        verdict["problem"] = problem
        return verdict
    split = isinstance(validation, str)
    guarded = False
    for criterion in criteria:
        named = criterion_label(label, criterion) if len(criteria) > 1 or criterion.named else label
        said = {
            "name": criterion.name,
            "expression": criterion.expression,
            "holds": False,
            "problem": None,
            "missing": None,
            "reads": [],
        }
        text, problem = worked_out(criterion.expression, resolve, named)
        if problem is None:
            if text != criterion.expression:
                said["written"], said["expression"] = criterion.expression, text
            outcome, said["reads"] = _evaluate_noting(text, scope, named, source, aliases)
            said["holds"], problem = outcome.holds, outcome.problem
            if outcome.unknown is not None and outcome.unknown not in scope and unknown is not None:
                better = unknown(named, outcome.unknown)
                if better is not None:
                    problem, said["missing"] = better
            if problem is None and doubt is not None:
                problem = doubt(named, said["reads"])
                said["holds"] = said["holds"] and problem is None
        said["problem"] = problem
        if not guarded:
            verdict["problem"] = verdict["problem"] or problem
            verdict["missing"] = verdict["missing"] or said["missing"]
        elif problem:
            # Python would not have come to it: nothing it read decided.
            said["reads"] = []
        guarded = guarded or (split and not said["holds"])
        verdict["criteria"].append(said)
    verdict["holds"] = all(each["holds"] for each in verdict["criteria"])
    return verdict


def unworkable(validation, label: str, resolve: typing.Optional[typing.Callable]) -> typing.Optional[str]:
    """Why a '%...%' of a declaration's criteria cannot be worked out, or None: what a caller asks before a solve."""
    criteria, problem = parse(validation, label) if validation else ([], None)
    for criterion in criteria:
        named = criterion_label(label, criterion) if len(criteria) > 1 or criterion.named else label
        problem = problem or worked_out(criterion.expression, resolve, named)[1]
    return problem


def keyed(validation, resolve: typing.Optional[typing.Callable]) -> str:
    """A declaration as a verdict on it is keyed: what it says, its '%...%' as they come out.

    One expression with no '%' in it is itself, which is what a verdict was
    keyed on before there were criteria. One that cannot be worked out is keyed
    on that it cannot, and why.
    """
    if isinstance(validation, str) and "%" not in validation:
        return validation
    criteria, problem = parse(validation, "")
    if problem:
        return problem
    return json.dumps(
        [[each.name, *worked_out(each.expression, resolve, "")] for each in criteria], sort_keys=True, default=str
    )


def one_line(validation) -> str:
    """A declaration of any form on one line, for a legend: the criteria of a list or a map with '; ' between them."""
    if isinstance(validation, dict):
        entries = ["%s: %s" % (name, each) for name, each in validation.items()]
    elif isinstance(validation, (list, tuple)):
        entries = [str(each) for each in validation]
    else:
        entries = [str(validation or "")]
    return "; ".join(" ".join(each.split()) for each in entries)


def scope_of(values: dict) -> dict:
    """The entries of 'values' an expression can name: the ones whose key is a Python name."""
    return {
        key: value
        for key, value in values.items()
        if isinstance(key, str) and key.isidentifier() and not keyword.iskeyword(key)
    }


def criteria_lines(verdict: typing.Optional[dict]) -> list:
    """A verdict's criteria as a report lists them: a line each, saying whether it holds.

    None for a verdict its expression says all of: one criterion, with no name
    and nothing worked out in it.
    """
    lines = []
    criteria = (verdict or {}).get("criteria") or []
    known = (verdict or {}).get("facts") or {}
    if len(criteria) == 1 and criteria[0]["name"].isdigit() and not criteria[0].get("written") and not known:
        return lines
    for each in criteria:
        text = " ".join(str(each.get("expression") or "").split())
        name = str(each.get("name") or "")
        named = "" if name.isdigit() else "%s: " % name
        lines.append("%s %s%s" % ("holds:        " if each.get("holds") else "does not hold:", named, text))
        if each.get("written"):
            lines.append("               written: %s" % " ".join(str(each["written"]).split()))
        if each.get("problem") and each["problem"] != (verdict or {}).get("problem"):
            # The verdict's own is what the report is headed by.
            lines.append("               %s" % each["problem"])
    # What was read of the object itself is in nothing the run reports.
    lines.extend("%s of the object: %s" % (name, _figures(value)) for name, value in known.items())
    return lines


def _figures(value) -> str:
    """A number, or a few, as a report says them: to four figures."""
    if isinstance(value, dict):
        return ", ".join("%s %s" % (name, _figures(each)) for name, each in value.items())
    if isinstance(value, (list, tuple)):
        return "[%s]" % ", ".join(_figures(each) for each in value)
    return "%.4g" % value if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)
