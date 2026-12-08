#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Making a declaration in a 'partcad.yaml' say something new, and leaving everything else it says as it was written.

PartCAD rewrites a declaration wholesale in several places -- 'pc convert'
writes a part, a sketch or an assembly anew as the format it was converted
into, an import or a conversion writes the parts and interfaces it generates
-- and writing the new mapping over the old one loses everything 'ruamel'
kept of how the author wrote it: the comments inside it, the order of the
keys, the quoting and the flow style of the values. So this changes the
mapping 'ruamel' read *into* the new one instead ('update'):

* a key the new declaration does not have is deleted;
* a key whose value means what it meant ('same') is left exactly as written --
  its comment, its quoting, a parameter in the short form it was written in;
* a mapping in both is changed the same way, key by key, so a comment deep
  inside one survives an edit beside it;
* anything else is replaced, and a new key added after the ones already there.

A comment on its own line is kept by 'ruamel' with the item *before* it -- the
comment introducing the next key, or the next declaration, is stored on the
last value of the one above it -- so deleting or replacing that item would take
it along. Those lines are moved onto whatever is before them after the edit
('_take_following', '_give_following'), and so stay where they were.

What a caller has not written yet is compared by meaning: 'equal' tells a
boolean from a number ('true' is not '1'), and 'Project.replace_object_declaration'
hands in what normalizing a declaration adds, so that a default PartCAD filled
in is not written out as if its author had said it.
"""

import typing

from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import CommentMark
from ruamel.yaml.tokens import CommentToken

_COLLECTIONS = (CommentedMap, CommentedSeq)


def equal(a, b) -> bool:
    """Whether two values read from YAML say the same thing: nested, and a boolean never equal to a number."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(equal(a[key], b[key]) for key in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (dict, list, tuple)) or isinstance(b, (dict, list, tuple)):
        return False
    return a == b


def _last_key(container):
    return next(reversed(container)) if isinstance(container, CommentedMap) else len(container) - 1


def _slot(container) -> int:
    """Where in 'ca.items[key]' 'ruamel' keeps what follows an item: the comment after a key's value, or a list item's."""
    return 2 if isinstance(container, CommentedMap) else 0


def _last_leaf(container, key):
    """'(container, key)' of the item the text after 'container[key]' is kept with: its last scalar, however deep."""
    value = container[key]
    while isinstance(value, _COLLECTIONS) and len(value):
        container, key = value, _last_key(value)
        value = container[key]
    return container, key


def _take_following(container, key) -> str:
    """Take the lines after 'container[key]' -- the comments before whatever comes next -- off it, and return them.

    The comment on the item's own line stays with it.
    """
    if not isinstance(container, _COLLECTIONS):
        return ""
    leaf, leaf_key = _last_leaf(container, key)
    entry = leaf.ca.items.get(leaf_key)
    if not entry:
        return ""
    token = entry[_slot(leaf)]
    if token is None or not isinstance(token.value, str):
        return ""
    own, newline, rest = token.value.partition("\n")
    if not newline or not rest:
        return ""
    token.value = own + newline
    return rest


def _give_following(container, key, text: str) -> None:
    """Put 'text', lines taken off an item ('_take_following'), after 'container[key]'."""
    if not text or not isinstance(container, _COLLECTIONS):
        return
    # An empty mapping or list is its own last leaf: written '{}' or '[]' on its
    # key's line, it keeps what follows it where a scalar does.
    leaf, leaf_key = _last_leaf(container, key)
    slot = _slot(leaf)
    entry = leaf.ca.items.setdefault(leaf_key, [None, None, None, None])
    token = entry[slot]
    if token is None or not isinstance(token.value, str):
        entry[slot] = CommentToken("\n" + text, CommentMark(0), None)
    else:
        token.value = (token.value if token.value.endswith("\n") else token.value + "\n") + text


def _column(container, key) -> typing.Optional[int]:
    """The column 'container[key]' was read at, or None for one this edit added."""
    try:
        return container.lc.key(key)[1] if isinstance(container, CommentedMap) else container.lc.item(key)[1]
    except (AttributeError, KeyError, TypeError, IndexError):
        return None


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _split(text: str, column: typing.Optional[int]):
    """'(inside, after)': the lines of 'text' that follow an item at 'column', split where they leave it.

    What follows the last item of a value is first the comments inside it,
    indented deeper than the item's key, and then the ones before whatever comes
    next, at its column or out from it; a blank line just before those goes with
    them.
    """
    if not text or column is None:
        return text, ""
    lines = text.split("\n")
    out = next((i for i, line in enumerate(lines) if line.strip() and _indent(line) <= column), None)
    if out is None:
        return text, ""
    while out > 0 and not lines[out - 1].strip():
        out -= 1
    return "\n".join(lines[:out]) + ("\n" if out else ""), "\n".join(lines[out:])


def _without_lead(text: str, column: typing.Optional[int]) -> str:
    """'text' without the comment lines at its end at 'column': the comment introducing the item after it."""
    if not text or column is None:
        return text
    lines = text.split("\n")
    end = len(lines) - 1 if lines and lines[-1] == "" else len(lines)
    start = end
    while start > 0 and lines[start - 1].strip().startswith("#") and _indent(lines[start - 1]) == column:
        start -= 1
    if start == end:
        return text
    kept = lines[:start]
    return "\n".join(kept) + "\n" if kept else ""


def _before_first(container, text: str) -> None:
    """Put 'text', comment lines, before the first key of the mapping 'container', at the indentation they had."""
    if not len(container) or not isinstance(container, CommentedMap):
        return
    lines = [line for line in text.rstrip("\n").split("\n") if line.strip()]
    if not lines:
        return
    indent = min(_indent(line) for line in lines)
    comments = [line.strip() for line in lines]
    container.yaml_set_comment_before_after_key(
        next(iter(container)),
        before="\n".join(comment[1:].lstrip() if comment.startswith("#") else comment for comment in comments),
        indent=indent,
    )


def delete(container, key) -> None:
    """Delete 'container[key]' and the comments that are its own, keeping the ones before whatever follows it.

    Its own are the comment lines just before it at its column, and the ones
    inside its value.
    """
    keys = list(container)
    at = keys.index(key)
    column = _column(container, key)
    _, after = _split(_take_following(container, key), column)
    previous = keys[at - 1] if at > 0 else None
    before = _without_lead(_take_following(container, previous), column) if previous is not None else ""
    del container[key]
    if previous is not None:
        _give_following(container, previous, before + after)
    else:
        _before_first(container, after)


def _inherited(mapping) -> set:
    """The keys the mapping 'mapping' has through a '<<:' merge, and not of its own."""
    own = {key for key, _ in mapping.non_merged_items()}
    return {key for key in mapping if key not in own}


def _changes_in_place(old, new) -> bool:
    """Whether the mapping 'old' is made to say the mapping 'new' in place ('update'), rather than written anew.

    Not one with a YAML anchor: an alias of it is that very mapping, and would
    say 'new' as well. Nor one with a key through a '<<:' merge that 'new' has
    not: deleting it takes nothing away, as the merge goes on bringing it in.
    Written anew, either says 'new' and nothing else, and every alias of it
    goes on saying what it did -- as a declaration written over always has.
    """
    if not isinstance(old, CommentedMap) or not isinstance(new, dict):
        return False
    if old.anchor.value is not None:
        return False
    return all(key in new for key in _inherited(old))


def set_value(container, key, value, same: typing.Callable = equal) -> None:
    """Make 'container[key]' say 'value': left as written if it already does, changed in place where both are mappings."""
    if key not in container:
        container[key] = value
        return
    old = container[key]
    if same(old, value):
        return
    if _changes_in_place(old, value):
        _update_at(container, key, value, same)
        return
    # The comments inside the old value go with it.
    _, after = _split(_take_following(container, key), _column(container, key))
    container[key] = value
    _give_following(container, key, after)


def update(existing, new: typing.Mapping, same: typing.Callable = equal) -> str:
    """Make the mapping 'existing' say what 'new' says, in place, leaving what it already says as it was written.

    'same(old, new)' says whether a value written as 'old' already says 'new';
    'equal' by default.

    Returns the comments that follow the mapping when it is left empty, with no
    key to keep them after, for the caller to put after the key holding it
    ('_update_at'); '' otherwise.
    """
    if not isinstance(existing, CommentedMap):
        raise TypeError("Only a mapping 'ruamel' read can be updated in place")
    gone = sorted(str(key) for key in _inherited(existing) if key not in new)
    if gone:
        raise ValueError("'%s' come from a '<<:' merge, which no edit in place takes away" % "', '".join(gone))
    # The comments after the last item that are not inside it are the ones
    # before whatever follows the mapping, and go after whatever is last once
    # it has changed.
    tail = ""
    if len(existing):
        last = _last_key(existing)
        inside, tail = _split(_take_following(existing, last), _column(existing, last))
        _give_following(existing, last, inside)
    for key in [key for key in existing if key not in new]:
        delete(existing, key)
    for key, value in new.items():
        set_value(existing, key, value, same)
    if len(existing):
        _give_following(existing, _last_key(existing), tail)
        return ""
    # The comments before its first key were inside it, and went with its keys.
    lead = existing.ca.comment[1] if existing.ca.comment and len(existing.ca.comment) > 1 else None
    if lead:
        # One list with the parent's, which is the one written out.
        del lead[:]
    return tail


def _update_at(container, key, new: typing.Mapping, same: typing.Callable = equal) -> None:
    """'update(container[key], new)', keeping what follows the mapping after it should it be left empty."""
    tail = update(container[key], new, same)
    if len(container[key]):
        return
    # Written '{}' on its key's line now, which only a flow mapping is: a block
    # one is written with what follows its key between the key and the '{}'.
    # What was on the lines after the key was inside it; what followed it
    # follows the key.
    container[key].fa.set_flow_style()
    _, after = _split(_take_following(container, key), _column(container, key))
    _give_following(container, key, after + tail)


def replace_entry(section, name, entry, same: typing.Callable = equal) -> None:
    """'section[name] = entry', changing the declaration in place where it is a mapping already ('update').

    What a section of 'partcad.yaml' gets a declaration written into with,
    wherever one is written anew: a declaration in the short form, or one that
    is not there yet, is simply set, and so is one that an alias shares or that
    a merge gives a key 'entry' has not ('_changes_in_place'), at whatever
    depth.
    """
    existing = section.get(name) if isinstance(section, dict) else None
    if _changes_in_place(existing, entry):
        _update_at(section, name, entry, same)
    elif isinstance(section, CommentedMap):
        set_value(section, name, entry, same)
    else:
        section[name] = entry
