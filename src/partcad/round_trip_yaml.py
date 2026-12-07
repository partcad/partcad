#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The YAML every edit of a 'partcad.yaml' is read and written back with.

'ruamel' round-trips a document -- its order, its comments, the quoting of what
was not edited -- with one exception that matters here: a null. It keeps no note
of how a null was spelled, and writes every one inside a mapping as nothing at
all, so a 'max_displacement: null' the author wrote to switch a check off came
back from any edit (a CAM tab Save, a comment, a dependency added) as
'max_displacement:', which reads as a line left unfinished.

'editor()' is 'ruamel.yaml.YAML()' that remembers the text it read and, as it
writes the document back, spells each null that was there the way it was
spelled: 'null', 'Null', 'NULL' or '~' as it was, nothing where there was
nothing. A null that was not there before -- a new key, or a value an edit set to
None -- is written 'null', which is what PartCAD's documentation tells an author
to write.
"""

from __future__ import annotations

import re
import typing

import ruamel.yaml
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.representer import RoundTripRepresenter

# A null, as YAML 1.1 and 1.2 both read it, followed by what may end a plain scalar.
_NULL = re.compile(r"(null|Null|NULL|~)(?=$|[\s,\]}#])")
_NULL_TAG = "tag:yaml.org,2002:null"


class _Null(str):
    """A None about to be written, standing in for it with the spelling it is written in."""


class _Representer(RoundTripRepresenter):
    """'ruamel''s representer, writing a '_Null' as the null it stands for.

    A class of its own, so that the representer added does not change how any
    other 'ruamel.yaml.YAML()' in the process writes anything.
    """


_Representer.add_representer(_Null, lambda representer, data: representer.represent_scalar(_NULL_TAG, str(data)))


class _Editor(ruamel.yaml.YAML):
    """'ruamel.yaml.YAML()' that writes back each null as it was spelled in what it read (see the module)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.Representer = _Representer
        self._read: list[str] = []

    def load(self, stream):
        text = stream.read() if hasattr(stream, "read") else stream
        if isinstance(text, bytes):
            text = text.decode("utf-8")
        self._read = text.splitlines()
        return super().load(text)

    def dump(self, data, stream=None, **kwargs):
        spelled = _spell_nulls(data, self._read)
        try:
            return super().dump(data, stream, **kwargs)
        finally:
            for container, key in spelled:
                container[key] = None


def editor(width: typing.Optional[int] = None) -> ruamel.yaml.YAML:
    """The YAML to read a 'partcad.yaml' with and write it back with, quotes kept and nulls spelled as they were.

    'width' is where a line may be folded; None leaves 'ruamel''s own.
    """
    yaml = _Editor()
    yaml.preserve_quotes = True
    if width is not None:
        yaml.width = width
    return yaml


def _spelled_at(lines: list[str], line: int, column: int) -> typing.Optional[str]:
    """The null written at 'line', 'column' of what was read ('null', '~', ...), or None for anything else."""
    if line < 0 or line >= len(lines):
        return None
    match = _NULL.match(lines[line][column:])
    return match.group(1) if match else None


def _nothing_at(lines: list[str], line: int, column: int) -> bool:
    """Whether nothing but blanks or a comment is written at 'line', 'column': an empty value."""
    if line < 0 or line >= len(lines):
        return True
    rest = lines[line][column:].strip()
    return rest == "" or rest.startswith("#")


def _spelling(container, key, lines: list[str]) -> typing.Optional[str]:
    """How the None at 'container[key]' is written: a null word, or None for nothing at all."""
    positions = getattr(getattr(container, "lc", None), "data", None) or {}
    position = positions.get(key)
    if not position:
        # Not in what was read: an edit put it there.
        return "null"
    if isinstance(container, CommentedMap):
        key_line, _, line, column = position
        spelled = _spelled_at(lines, line, column)
        if spelled is not None:
            return spelled
        # An empty value is placed by 'ruamel' at whatever follows it, which is
        # on another line; a value on the key's own line that is not a null was
        # something else, and an edit has made it None.
        return None if line != key_line or _nothing_at(lines, line, column) else "null"
    line, column = position[0], position[1]
    spelled = _spelled_at(lines, line, column)
    if spelled is not None:
        return spelled
    return None if _nothing_at(lines, line, column) else "null"


def _spell_nulls(node, lines: list[str], spelled=None) -> list:
    """Put a '_Null' in place of every None under 'node' that is written as a word; '(container, key)' of each."""
    if spelled is None:
        spelled = []
    # A plain dict or list is one an edit made, so nothing in it was read.
    if isinstance(node, dict):
        items = list(node.items())
    elif isinstance(node, list):
        items = list(enumerate(node))
    else:
        return spelled
    for key, value in items:
        if value is None:
            word = _spelling(node, key, lines)
            if word is not None:
                node[key] = _Null(word)
                spelled.append((node, key))
        else:
            _spell_nulls(value, lines, spelled)
    return spelled
