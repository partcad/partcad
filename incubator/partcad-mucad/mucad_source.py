#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A µcad source, as far as this package has to read one: its top-level values and the files it loads.

µcad has no command line switch for a model's inputs, and no way to set a value
from outside the file: the language's own idiom is to write them as the first
statements of the file's *start code* --

    size = 50mm;          // an assignment
    const WALL = 2mm;     // or a constant
    CsgCube(size);

-- and to change them by editing those lines. So that is what a parameter of a
part does: the part's 'parameters:' set the top-level assignments and constants
of the same names, in a copy of the file compiled in its place (see
'mucad_part.py'). It is OpenSCAD's '-D name=value', done to the text. Two
assignments of one name are an error in µcad ("Property `size` is already
defined"), which is why a value is replaced rather than appended.

Only the main file's top level is read. A value inside a workbench ('part',
'sketch', 'op', 'fn'), inside an inline module, or in another file is not one a
part can set: a parameter naming one fails the part, saying which values the
file has.

How a parameter's value is spelled in µcad depends on what it replaces, because
µcad's types are strict (an 'Integer' is no 'Scalar', and a 'Length' is no
number):

* a number takes the unit of the literal it replaces: 'size: 60' over
  'size = 50mm;' is '60mm', over 'a = 90°;' is '60°';
* a number replacing an integer literal is written as one when it is whole, and
  one replacing a decimal literal keeps its decimal point;
* text replacing a string literal is a µcad string, quoted and escaped; any
  other text is µcad source, written as it is: 'size: "6cm"' is '6cm', and
  'columns: "[1..4]"' a range;
* a boolean is 'true' or 'false', and a list is a list of its items, each
  spelled by these rules against the items of the list it replaces.

What is read is the source as µcad 0.7's lexer reads it
('crates/lang-parse/src/lex/logos.rs'): its identifiers, its numbers with their
units, its strings -- format strings with '{}' in them, and the '"' after a
number that is an inch rather than a string -- its comments and its brackets.
Nothing here evaluates anything.

Standard library only: this runs in a PartCAD sandbox, and its tests run with
nothing installed.
"""

import decimal
import math
import os
import re

# µcad's identifiers and the units that may follow a number at once ('10mm',
# '90°', '50%', '10mm/s', '2"' and "3'": inches and feet).
_IDENTIFIER = re.compile(r"[_a-zA-Z][_a-zA-Z0-9']*")
_UNIT = re.compile(r"µ?[_a-zA-Z][_a-zA-Z0-9'²³]*(?:/[a-z]+[²³23]?)?|°|%|'|\"")
# A number: '42', '1.5', '1.', '.5', '1e3'. Never the '1.' of a range '1..4'.
_NUMBER = re.compile(r"(?:\d+(?:\.(?!\.)\d*)?|\.\d+)(?:[eE][-+]?\d+)?")
_PUNCTUATION = ("::", "..", "->", ">=", "<=", "==", "!=")

# The words µcad reserves, which are never the name of a value.
KEYWORDS = frozenset(
    "as const else fn if init mod op part prop pub return sketch super use assembly asset attr enum for "
    "layer lib match material __plugin self struct type unit true false and or xor".split()
)

# The parameters PartCAD gives every part whatever its type -- what it is made
# of, its colour and finish, and how those are worked out (PartCAD's
# 'partcad.cmf'). PartCAD hands them to a part type's script with the part's
# own; they are PartCAD's to act on, not values of the model.
PARTCAD_PARAMETERS = frozenset({"color", "material", "finish", "sourceCmf", "cmfConvention"})

# The extensions µcad reads a file module from, in the order it tries them
# ('MUCAD_EXTENSIONS' in 'crates/lang-base').
EXTENSIONS = ("mu", "µcad", "mcad", "ucad")


class Token:
    """One token of a source: its kind, its text and where it is."""

    __slots__ = ("kind", "text", "start", "end", "unit")

    def __init__(self, kind, text, start, end, unit=""):
        self.kind = kind  # "space", "comment", "name", "number", "string" or "symbol"
        self.text = text
        self.start = start
        self.end = end
        self.unit = unit  # a number's unit, '' for none

    def __repr__(self):
        return "Token(%s, %r)" % (self.kind, self.text)


def _string_end(text, start):
    """Where the string literal starting at 'start' (its '"') ends: the index after its closing '"'."""
    i = start + 1
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
        elif c == '"':
            return i + 1
        elif c == "{" and text.startswith("{{", i):
            i += 2
        elif c == "{":
            # An expression of a format string: it holds no braces, but may
            # hold a string of its own.
            i += 1
            while i < n and text[i] != "}":
                i = _string_end(text, i) if text[i] == '"' else i + 1
            i += 1
        else:
            i += 1
    return n


def tokenize(text):
    """The tokens of 'text', every character in one of them."""
    tokens = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            j = i + 1
            while j < n and text[j].isspace():
                j += 1
            tokens.append(Token("space", text[i:j], i, j))
        elif text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            tokens.append(Token("comment", text[i:j], i, j))
        elif text.startswith("/*", i):
            # Not nested: µcad's block comment ends at the first '*/'.
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            tokens.append(Token("comment", text[i:j], i, j))
        elif c == '"' and i > 0 and text[i - 1] in "].":
            # Inches after a list or a number ending in '.' ('[1, 2]"'), as
            # µcad's lexer reads it; after a digit it is read with the number.
            tokens.append(Token("symbol", c, i, i + 1))
        elif c == '"':
            j = _string_end(text, i)
            tokens.append(Token("string", text[i:j], i, j))
        elif c.isdigit() or (c == "." and i + 1 < n and text[i + 1].isdigit() and not text.startswith("..", i)):
            number = _NUMBER.match(text, i)
            j = number.end()
            unit = _UNIT.match(text, j)
            unit_text = unit.group(0) if unit else ""
            tokens.append(Token("number", text[i : j + len(unit_text)], i, j + len(unit_text), unit_text))
        elif _IDENTIFIER.match(text, i):
            j = _IDENTIFIER.match(text, i).end()
            tokens.append(Token("name", text[i:j], i, j))
        else:
            for symbol in _PUNCTUATION:
                if text.startswith(symbol, i):
                    j = i + len(symbol)
                    break
            else:
                j = i + 1
            tokens.append(Token("symbol", text[i:j], i, j))
        i = tokens[-1].end
    return tokens


def significant(tokens):
    """'tokens' without the white space and the comments."""
    return [token for token in tokens if token.kind not in ("space", "comment")]


class Value:
    """A value the start code of a file sets: 'name = <text>;' or 'const NAME = <text>;'."""

    __slots__ = ("name", "const", "start", "end", "tokens")

    def __init__(self, name, const, start, end, tokens):
        self.name = name
        self.const = const
        self.start = start  # where the expression starts in the source
        self.end = end  # and where it ends, before the ';'
        self.tokens = tokens  # its significant tokens

    def __repr__(self):
        return "Value(%s%s)" % ("const " if self.const else "", self.name)


_OPENING = "([{"
_CLOSING = ")]}"


def _skip_attribute(tokens, i):
    """The index after the attribute '#[...]' (or '#![...]') starting at 'i', or None if there is none."""
    j = i + 1
    if j < len(tokens) and tokens[j].text == "!":
        j += 1
    if j >= len(tokens) or tokens[j].text != "[":
        return None
    depth = 0
    while j < len(tokens):
        if tokens[j].text in _OPENING:
            depth += 1
        elif tokens[j].text in _CLOSING:
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return None


def _statement_end(tokens, i):
    """The index of the ';' ending the expression that starts at 'i', at its own depth, or None."""
    depth = 0
    while i < len(tokens):
        text = tokens[i].text
        if tokens[i].kind == "symbol":
            if text in _OPENING:
                depth += 1
            elif text in _CLOSING:
                depth -= 1
                if depth < 0:
                    return None
            elif text == ";" and depth == 0:
                return i
        i += 1
    return None


def _value_at(tokens, i):
    """The value that a statement starting at 'i' sets, and the index of its ';'; (None, None) if it sets none."""
    j = i
    const = False
    if tokens[j].text == "pub":
        j += 1
        if j >= len(tokens) or tokens[j].text != "const":
            return None, None
    if j < len(tokens) and tokens[j].text == "const":
        const = True
        j += 1
    if j >= len(tokens) or tokens[j].kind != "name" or tokens[j].text in KEYWORDS:
        return None, None
    name = tokens[j].text
    j += 1
    if j < len(tokens) and tokens[j].text == ":":
        # A type, 'size: Length = ...': everything up to the '=' at this depth.
        depth = 0
        j += 1
        while j < len(tokens):
            text = tokens[j].text
            if text in _OPENING:
                depth += 1
            elif text in _CLOSING:
                depth -= 1
            elif depth == 0 and text in ("=", ";"):
                break
            j += 1
    if j >= len(tokens) or tokens[j].text != "=":
        return None, None
    end = _statement_end(tokens, j + 1)
    if end is None or end == j + 1:
        return None, None
    value_tokens = tokens[j + 1 : end]
    return Value(name, const, value_tokens[0].start, value_tokens[-1].end, value_tokens), end


def top_level_values(text):
    """The values the top level of a source sets, by name, in the order it sets them.

    A statement starts a file, or follows a ';' or a block's '}' at the top
    level; attributes ('#[color = "red"]') and comments before it are part of
    it. Only a statement that is an assignment or a constant sets a value.
    """
    tokens = significant(tokenize(text))
    values = {}
    depth = 0
    at_start = True
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if depth == 0 and at_start:
            if token.text == "#":
                after = _skip_attribute(tokens, i)
                if after is not None:
                    i = after
                    continue
            value, end = _value_at(tokens, i)
            if value is not None:
                values.setdefault(value.name, value)
                i = end + 1
                continue
        if token.kind == "symbol" and token.text in _OPENING:
            depth += 1
            at_start = False
        elif token.kind == "symbol" and token.text in _CLOSING:
            depth = max(0, depth - 1)
            at_start = depth == 0 and token.text == "}"
        else:
            at_start = depth == 0 and token.text == ";"
        i += 1
    return values


# --------------------------------------------------------------------------- #
# A parameter's value, written in µcad                                         #
# --------------------------------------------------------------------------- #


class Literal:
    """What a value's expression is, as far as spelling a replacement goes."""

    __slots__ = ("kind", "unit", "integer", "item")

    def __init__(self, kind, unit="", integer=False, item=None):
        self.kind = kind  # "number", "string", "bool", "list" or "other"
        self.unit = unit  # a number's unit
        self.integer = integer  # a number written without a decimal point, an exponent or a unit
        self.item = item  # a list's items, when they are all one kind of literal


OTHER = Literal("other")


def literal_of(tokens):
    """What the expression 'tokens' is: a literal of some kind, or another expression."""
    if len(tokens) == 2 and tokens[0].text == "-" and tokens[1].kind == "number":
        tokens = tokens[1:]
    if len(tokens) == 1:
        token = tokens[0]
        if token.kind == "number":
            digits = token.text[: len(token.text) - len(token.unit)]
            integer = not token.unit and not any(c in digits for c in ".eE")
            return Literal("number", token.unit, integer)
        if token.kind == "string":
            return Literal("string")
        if token.text in ("true", "false"):
            return Literal("bool")
        return OTHER
    if len(tokens) >= 2 and tokens[0].text == "[" and tokens[-1].text == "]":
        items, current, depth = [], [], 0
        for token in tokens[1:-1]:
            if token.text in _OPENING:
                depth += 1
            elif token.text in _CLOSING:
                depth -= 1
            if token.text == "," and depth == 0:
                items.append(current)
                current = []
            else:
                current.append(token)
        if current:
            items.append(current)
        kinds = [literal_of(item) for item in items]
        same = (
            kinds
            and all(k.kind == kinds[0].kind and k.unit == kinds[0].unit for k in kinds)
            and kinds[0].kind != "other"
        )
        return Literal("list", item=kinds[0] if same else None)
    return OTHER


def _decimal(value):
    """'value' in decimal notation, never with an exponent: µcad reads '1e-05' as no number of its own."""
    if not math.isfinite(value):
        raise ValueError("%r is not a number µcad can read" % (value,))
    text = format(decimal.Decimal(repr(float(value))), "f")
    return text if "." in text else text + ".0"


def _number(value, literal):
    """A number, spelled as the literal it replaces is spelled."""
    whole = float(value).is_integer()
    if literal is not None and literal.kind == "number":
        if literal.unit:
            text = str(int(value)) if whole else _decimal(value)
            return text + literal.unit
        if literal.integer:
            return str(int(value)) if whole else _decimal(value)
        return _decimal(value)
    if isinstance(value, int):
        return str(value)
    return _decimal(value)


def string_literal(text):
    """'text' as a µcad string literal: quoted, with '"', '\\', a new line and the braces of a format escaped."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("{", "{{").replace("}", "}}")
    return '"%s"' % escaped


def spell(value, literal=None):
    """'value', a parameter's value, as µcad source replacing an expression that is 'literal'."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _number(value, literal)
    if isinstance(value, str):
        if literal is not None and literal.kind == "string":
            return string_literal(value)
        if not value.strip():
            raise ValueError("an empty text is no µcad expression")
        return value.strip()
    if isinstance(value, (list, tuple)):
        item = literal.item if literal is not None and literal.kind == "list" else None
        return "[%s]" % ", ".join(spell(each, item) for each in value)
    raise ValueError("%r has no µcad spelling" % (value,))


def with_values(text, values, label="the model"):
    """'text' with each top-level value named in 'values' set to it; raises ValueError for a name it does not set.

    'values' maps a name to a parameter's value; None leaves the source's own.
    """
    found = top_level_values(text)
    wanted = {name: value for name, value in values.items() if value is not None}
    unknown = sorted(set(wanted) - set(found))
    if unknown:
        raise ValueError(
            "%s sets no top-level value %s for a parameter to set; it sets %s"
            % (
                label,
                ", ".join("'%s'" % name for name in unknown),
                ", ".join("'%s'" % name for name in found) or "none",
            )
        )
    replaced = text
    for name in sorted(wanted, key=lambda name: found[name].start, reverse=True):
        value = found[name]
        try:
            spelled = spell(wanted[name], literal_of(value.tokens))
        except ValueError as e:
            raise ValueError("The parameter '%s': %s" % (name, e)) from None
        replaced = replaced[: value.start] + spelled + replaced[value.end :]
    return replaced


# --------------------------------------------------------------------------- #
# The files a source loads                                                     #
# --------------------------------------------------------------------------- #


def file_modules(text):
    """The names of the file modules the top level of a source declares: 'mod name;'."""
    tokens = significant(tokenize(text))
    names = []
    depth = 0
    for i, token in enumerate(tokens):
        if token.text in _OPENING:
            depth += 1
        elif token.text in _CLOSING:
            depth = max(0, depth - 1)
        elif (
            depth == 0
            and token.text == "mod"
            and i + 2 < len(tokens)
            and tokens[i + 1].kind == "name"
            and tokens[i + 2].text == ";"
        ):
            names.append(tokens[i + 1].text)
    return names


def module_directory(path):
    """The directory the file modules of the file at 'path' are in, as µcad 0.7 looks for them.

    'shapes.mu' finds 'mod gears;' in 'shapes/gears.mu' (or 'shapes/gears/mod.mu');
    a 'lib.mu' finds it beside itself ('file_module_path' in µcad's
    'crates/lang-resolve/src/locate.rs').
    """
    stem = os.path.splitext(path)[0]
    return os.path.dirname(stem) if os.path.basename(stem) == "lib" else stem


def module_candidates(path, name):
    """Where µcad looks for the module 'name' that the file at 'path' declares, in its order."""
    base = os.path.join(module_directory(path), name)
    return ["%s.%s" % (base, extension) for extension in EXTENSIONS] + [
        os.path.join(base, "mod.%s" % extension) for extension in EXTENSIONS
    ]


def read(path):
    """The text of a source file, its bytes kept whatever they are (see 'write')."""
    with open(path, "r", encoding="utf-8", errors="surrogateescape", newline="") as f:
        return f.read()


def write(path, text):
    """Write 'text' as 'read' read it: a byte UTF-8 cannot decode is written back as it was."""
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(text)


def dependencies(path):
    """The files a model's main file at 'path' loads, recursively, and the ones it looked for and did not find.

    A module that is found is listed as its file; one that is not, as the first
    place µcad looks for it, so that its appearing builds the part again.
    """
    found = []
    seen = {os.path.abspath(path)}
    pending = [path]
    while pending:
        current = pending.pop(0)
        try:
            text = read(current)
        except OSError:
            continue
        for name in file_modules(text):
            candidates = module_candidates(current, name)
            hit = next((c for c in candidates if os.path.isfile(c)), None)
            listed = hit or candidates[0]
            if os.path.abspath(listed) in seen:
                continue
            seen.add(os.path.abspath(listed))
            found.append(listed)
            if hit:
                pending.append(hit)
    return found
