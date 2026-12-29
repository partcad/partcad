#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Whether a design reads a parameter it declares.

A ``requirements: parameters:`` entry holds an object to more than declaring a
parameter: the design has to *use* it, because a parameter nothing reads is a
knob that turns nothing -- the width a customer was promised they could set,
handed to a script that never looks at it. Declaring it is what the object's
``parameters:`` says; using it is what this module finds out, from what PartCAD
can read without building anything:

    an object-type parameter
                one the object's *type* contributes and PartCAD acts on itself
                -- 'color', 'material', 'finish', 'tolerance', an assembly's
                'exploded' (see 'factory.accepted_object_type_parameters') --
                is used whatever the source says.
    an expression
                a '%...%' expression anywhere in the declaration that names it
                ('offset: [[0, 0, "%length / 2%"], ...]', a wall's 'thickness')
                uses it: it is worked out from its value.
    a script    a CadQuery, build123d or SDF script (a part's or a sketch's) uses
                it where it reads it: a name loaded anywhere in the script, an
                attribute of that name ('params.width'), or the name as a string
                ('params["width"]'). Assigning it is not reading it: that is how
                CQGI hands the value over, and a script that only assigns it
                ignores the value it is handed. An OpenSCAD model the same way,
                as an identifier other than where it is assigned or defaulted
                ('width = 10'); a JavaScript one where it mentions it at all.
    a template  a file a template is rendered from -- an ASSY file, a URDF, a
                Gazebo world, an MJCF model -- uses it where it names
                'param_<name>', the name it is rendered with
                (see 'file_source.TemplateSourceFile').

An alias and an enrich are what they point at, and are asked about that.
Anything else -- a file read as it is (a STEP file, a mesh), a type a plugin
supplies, whose script PartCAD does not read -- is not known, and says why: the
requirement then fails, since "not known" is not "met" (see
'partcad.requirements').

It is static, and it is a floor: a script that reads a parameter and then does
nothing with what it read passes. What it catches is the common case -- the
parameter that was declared, and that the design never came to use.
"""

from __future__ import annotations

import ast
import os
import re
import typing

from . import logging as pc_logging

if typing.TYPE_CHECKING:
    from .context import Context
    from .shape import Shape

# The keys of a declaration that are not the design: what it says about itself,
# what it is required to be, and what is said about it. An expression in one of
# them does not make the object use a parameter.
_NOT_DESIGN = frozenset(
    {"parameters", "requirements", "comments", "desc", "url", "name", "orig_name", "qual", "source_resolved"}
)

# How deep a chain of aliases and enriches is followed.
_MAX_REFERENCES = 16

# The kinds of object, and the getter (on the context) of each by its full name.
_GETTERS = {"part": "_get_part", "assembly": "_get_assembly", "sketch": "_get_sketch", "scene": "_get_scene"}

# An identifier, as the scripting languages here spell one.
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class Use(typing.NamedTuple):
    """Whether a parameter is used: True, False, or None when PartCAD cannot tell -- and how, or why, in words."""

    used: typing.Optional[bool]
    how: str


def _named_in_expression(text: str) -> set:
    """The names an expression's text reads."""
    try:
        tree = ast.parse(text.strip(), mode="eval")
    except SyntaxError:
        return set(_IDENTIFIER.findall(text))
    return {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}


def _expressions(value, path: str = ""):
    """(where, expression) for every '%...%' expression in a declaration's value."""
    from . import expr

    if isinstance(value, str):
        for match in expr.PATTERN.finditer(value):
            yield path, match.group(1)
    elif isinstance(value, dict):
        for key, item in value.items():
            if not path and key in _NOT_DESIGN:
                continue
            yield from _expressions(item, "%s.%s" % (path, key) if path else str(key))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            yield from _expressions(item, "%s[%d]" % (path, index))


def _expression_reads(expression: str, name: str, declared) -> bool:
    """Whether one expression reads 'name', as 'expr.evaluate' looks it up among the parameters 'declared'.

    The whole expression first, then the head of the historical
    '%name:expression%', and only then the names in its syntax: a parameter
    may be called 'wall-height', which as Python would be 'wall' minus 'height'.
    """
    whole = expression.strip()
    if whole in declared:
        return whole == name
    if ":" in expression:
        head, _, tail = expression.partition(":")
        if head.strip() in declared:
            return head.strip() == name or name in _named_in_expression(tail)
    return name in _named_in_expression(expression)


def expression_use(config: dict, name: str) -> typing.Optional[str]:
    """Where an expression of the declaration reads 'name', in words, or None."""
    if not isinstance(config, dict):
        return None
    declared = config.get("parameters")
    declared = {str(key) for key in declared} if isinstance(declared, dict) else set()
    declared.add(name)
    for where, expression in _expressions(config):
        if _expression_reads(expression, name, declared):
            return "its '%s' is worked out from it ('%%%s%%')" % (where, expression.strip())
    return None


# --- the sources ------------------------------------------------------------------


def _is_name(node, name: str) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value == name


def python_reads(text: str, name: str) -> bool:
    """Whether a Python script reads 'name': loads it, reads an attribute by it, or looks it up by it.

    Looked up is 'params["width"]', 'params.get("width")' or 'getattr(o,
    "width")': a string spelling the name anywhere else -- 'label = "label"', a
    message -- reads nothing. Raises 'SyntaxError' for a script that does not
    parse.
    """
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == name and not isinstance(node.ctx, (ast.Store, ast.Del)):
            return True
        if isinstance(node, ast.Attribute) and node.attr == name and isinstance(node.ctx, ast.Load):
            return True
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and _is_name(node.slice, name):
            return True
        if isinstance(node, ast.Call) and node.args:
            called = node.func
            if isinstance(called, ast.Attribute) and called.attr == "get" and _is_name(node.args[0], name):
                return True
            if isinstance(called, ast.Name) and called.id in ("getattr", "hasattr") and len(node.args) > 1:
                if _is_name(node.args[1], name):
                    return True
    return False


# A string, with its escapes, or a C-like comment ('// ...' to the end of the
# line, or '/* ... */'), whichever starts first: a '//' inside a string
# ('"http://..."') starts no comment, and a quote inside a comment no string.
_C_STRING_OR_COMMENT = re.compile(
    r'(?P<string>"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\])*`)|(?P<comment>//[^\n]*|/\*.*?\*/)',
    re.DOTALL,
)


def _without_comments(text: str, strings: bool) -> str:
    """'text' with its comments blanked, and its strings too unless 'strings' says to keep them."""

    def blank(match):
        if match.group("string") is not None:
            return match.group("string") if strings else '""'
        return " "

    return _C_STRING_OR_COMMENT.sub(blank, text)


def _occurrences(text: str, name: str):
    """Each match of 'name' as a whole identifier in 'text'."""
    return re.finditer(r"(?<![A-Za-z0-9_$.])%s(?![A-Za-z0-9_$])" % re.escape(name), text)


def openscad_reads(text: str, name: str) -> bool:
    """Whether an OpenSCAD model reads 'name': names it anywhere but where it is assigned or defaulted.

    'width = 10;' at the top level is what '-D width=...' overrides, and
    'module box(width = 10)' is what a 'method:' call hands it to; neither reads
    it. Comments and strings are not the model.
    """
    code = _without_comments(text, strings=False)
    for match in _occurrences(code, name):
        if re.match(r"\s*=(?!=)", code[match.end() :]):
            continue
        return True
    return False


def javascript_reads(text: str, name: str) -> bool:
    """Whether a JavaScript model mentions 'name' at all, outside a comment: 'params.width', 'params["width"]'."""
    code = _without_comments(text, strings=True)
    return re.search(r"(?<![A-Za-z0-9_$])%s(?![A-Za-z0-9_$])" % re.escape(name), code) is not None


def template_reads(text: str, name: str) -> typing.Optional[bool]:
    """Whether a template reads 'param_<name>', the variable a parameter is rendered as.

    Parsed as Jinja2 parses it, so only what Jinja2 evaluates counts: '{{ param_gap }}', or
    '{% for i in range(param_count) %}'. The spelling anywhere else is text the template copies out
    -- a YAML comment, a value -- and a Jinja2 comment is nothing at all; neither reads it. None
    where it is not read here and the template brings in another ('include', 'import',
    'extends'), which may read it and is not looked at.
    """
    from jinja2 import TemplateSyntaxError, meta
    from jinja2.sandbox import SandboxedEnvironment

    try:
        tree = SandboxedEnvironment().parse(text)
    except TemplateSyntaxError as e:
        raise SyntaxError(e.message or str(e)) from e
    if "param_%s" % name in meta.find_undeclared_variables(tree):
        return True
    if any(True for _ in meta.find_referenced_templates(tree)):
        return None
    return False


def _factory_class(kind: str, object_type):
    from . import factory

    return factory.all.get(kind, {}).get(object_type) if isinstance(object_type, str) else None


def source_reader(kind: str, object_type):
    """(how a source of this type is read for a parameter, what it is called), or (None, None).

    By the factory that builds the type, so that a type built the way a
    CadQuery script is built is read the way one is.
    """
    cls = _factory_class(kind, object_type)
    if cls is None:
        return None, None
    from .file_source import TemplateSourceFile
    from .part_factory_javascript import PartFactoryJavaScript
    from .part_factory_python import PartFactoryPython
    from .part_factory_scad import PartFactoryScad
    from .sketch_factory_python import SketchFactoryPython

    if issubclass(cls, (PartFactoryPython, SketchFactoryPython)):
        return python_reads, "script"
    if issubclass(cls, PartFactoryScad):
        return openscad_reads, "OpenSCAD model"
    if issubclass(cls, PartFactoryJavaScript):
        return javascript_reads, "script"
    if issubclass(cls, TemplateSourceFile):
        return template_reads, "template"
    return None, None


def source_of(ctx: Context, kind: str, shape: Shape):
    """What 'shape' is made by: itself, or what the aliases and enriches it is follow to. (shape, None) or (None, why)."""
    from .reference import REFERENCE_TYPES

    seen = set()
    for _ in range(_MAX_REFERENCES):
        config = shape.config if isinstance(getattr(shape, "config", None), dict) else {}
        object_type = config.get("type")
        if object_type not in REFERENCE_TYPES or object_type == "compound":
            return shape, None
        source = config.get("source_resolved")
        getter = getattr(ctx, _GETTERS.get(kind, ""), None)
        if not source or getter is None:
            return None, "it is %s '%s' that names nothing PartCAD can look up" % (
                "an alias" if object_type == "alias" else "an enrich",
                config.get("source") or "",
            )
        if source in seen:
            return None, "it is a reference to itself"
        seen.add(source)
        resolved = getter(source)
        if resolved is None:
            return None, "what it refers to, %s, is not found" % source
        shape = resolved
    return None, "it is a chain of more than %d references" % _MAX_REFERENCES


def _use(name, config, made_by, shape: Shape, made_config, why, reader, noun, text, unread, path) -> Use:
    """Whether the design reads 'name': an expression of its declaration, or its source."""
    said = expression_use(config, name) or (expression_use(made_config, name) if made_by is not shape else None)
    if said is not None:
        return Use(True, said)
    if made_by is None:
        return Use(None, why)
    object_type = made_config.get("type")
    kind = getattr(made_by, "kind", "part")
    if reader is None:
        return Use(
            None,
            "a '%s' %s is not made by a script or a template PartCAD reads, and no expression in its "
            "declaration names it" % (object_type, kind),
        )
    if text is None:
        return Use(None, unread)
    where = os.path.basename(path)
    try:
        read = reader(text, name)
    except SyntaxError as e:
        pc_logging.debug("%s does not parse: %s" % (path, e))
        return Use(None, "its %s, %s, does not parse: %s" % (noun, where, e.msg))
    if read:
        return Use(True, "read by its %s, %s" % (noun, where))
    if read is None:
        return Use(None, "its %s, %s, does not read it, and brings in another, which is not looked at" % (noun, where))
    if reader is template_reads:
        return Use(False, "its %s, %s, never names 'param_%s'" % (noun, where, name))
    return Use(False, "its %s, %s, never reads it" % (noun, where))


def uses(ctx: Context, shape: Shape, names) -> dict:
    """{name: 'Use'} for each parameter name asked about, of the design 'shape' is.

    Nothing is built. A source file is read once, however many names are asked
    about it.
    """
    from . import factory
    from .shape_config import final_config

    kind = getattr(shape, "kind", "part")
    config = final_config(shape)
    config = config if isinstance(config, dict) else {}
    answers: dict = {}

    made_by, why = source_of(ctx, kind, shape)
    made_config = made_by.config if made_by is not None and isinstance(made_by.config, dict) else {}
    object_type = made_config.get("type") if made_by is not None else config.get("type")
    accepted = factory.accepted_object_type_parameters(kind, object_type) or {}
    reader, noun = source_reader(kind, object_type) if made_by is not None else (None, None)

    text, unread = None, None
    path = getattr(made_by, "path", None) if made_by is not None else None
    if reader is not None:
        if not path:
            unread = "its %s has no file" % noun
        else:
            try:
                with open(path, encoding="utf-8") as fp:
                    text = fp.read()
            except (OSError, UnicodeDecodeError) as e:
                unread = "its %s, %s, cannot be read: %s" % (noun, os.path.basename(path), e)

    for name in names:
        answers[name] = _use(name, config, made_by, shape, made_config, why, reader, noun, text, unread, path)
        if answers[name].used is not True and name in accepted:
            # Whatever the source makes of it, PartCAD makes something of it:
            # a part in another colour, an assembly drawn apart. Said only
            # where the design says nothing better about it.
            answers[name] = Use(
                True, "PartCAD acts on it itself: it is a parameter every '%s' %s has" % (object_type, kind)
            )
    return answers
