#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a Build vs Buy choice comes to on the lines of an object.

A line is a node of the tree 'partcad.build_plan.tree_async' makes and the
'manufacturing.tree' request answers with: it says whether it can be bought,
built, both or neither. What was chosen is kept by 'partcad_utils.garage'.

It is here because both ends decide with it. The daemon works out what is
procured and what the instructions say ('partcad.build_plan' takes
'is_missing' and 'effective_choice' from here), and `pc manuf bvb` says what each
line is and refuses a choice that would not be followed. The editor extension
has the same rules in TypeScript ('ide/vscode/src/webview/bvb.ts'), because it
recounts on every toggle without a round trip: change 'is_missing',
'effective_choice' and 'lock_reason' in both. Its table lists less, and stops
where 'lines' does not: at a line that can be neither bought nor built, and at
the object itself while it is bought.
"""

from dataclasses import dataclass
from typing import Optional

from .garage import BUILD, BUY, CHOICES

# How many of a line's problems a reason lists: an assembly can have one per step.
LISTED_PROBLEMS = 3


def is_missing(node: dict) -> bool:
    """Whether a line item can be had at all: neither bought nor built.

    Missing is one of three things: it declares no vendor and SKU and cannot be
    built (no instructions, or instructions that do not hold up - see
    'problems'); it is a stock reference that resolves to nothing; or it is not
    meant to be made, 'manufacturable: false', where nothing manufacturable it
    is used in overrides that. An embedded assembly is never missing: it is
    part of its parent's file.
    """
    if node.get("embedded"):
        return False
    if node.get("missing") or node.get("manufacturable") is False:
        return True
    return not node.get("buy") and not node.get("build")


def is_choosable(node: dict) -> bool:
    """Whether a line can be either, which is when a choice about it is followed."""
    return not node.get("embedded") and not is_missing(node) and bool(node.get("buy")) and bool(node.get("build"))


def effective_choice(node: dict, choices: Optional[dict] = None) -> str:
    """Whether one line item is built or bought.

    Forced where only one of the two is possible, and the user's choice where
    both are, "buy" until they make one. Something missing (see 'is_missing')
    is neither, and reads as bought: nothing is built out of it, so nothing
    under it is needed.
    """
    if node.get("embedded"):
        return BUILD
    if is_missing(node):
        return BUY
    if is_choosable(node):
        chosen = (choices or {}).get(node["name"])
        return chosen if chosen in CHOICES else BUY
    return BUILD if node.get("build") else BUY


def is_bought(node: dict, choices: Optional[dict] = None) -> bool:
    """Whether a line is had by buying it, so that nothing it is made of is needed.

    Not the opposite of being built. One that is neither (see 'is_missing')
    and that nobody sells is not bought: 'pc bom' and the cart list what it is
    made of in its place (see 'Assembly.get_supply_bom' and
    'partcad.procurement.procured_as'), and follow what was chosen for that.
    """
    return bool(node.get("buy")) and effective_choice(node, choices) == BUY


def lock_reason(node: dict) -> Optional[str]:
    """Why nothing can be chosen for a line, or None when it can be either."""
    if is_choosable(node):
        return None
    instructions = "assembly instructions" if node.get("kind") == "assembly" else "manufacturing instructions"
    listed = node.get("problems") or []
    problems = "; ".join(listed[:LISTED_PROBLEMS])
    if len(listed) > LISTED_PROBLEMS:
        problems += "; and %d more" % (len(listed) - LISTED_PROBLEMS)
    if is_missing(node):
        if node.get("missing"):
            return problems or "it is not found"
        if node.get("manufacturable") is False:
            return "it is declared 'manufacturable: false', on itself or on its package"
        return problems or "it declares neither a vendor and an SKU nor %s" % instructions
    if node.get("buy"):
        if problems:
            return "it can only be bought: its %s do not hold up: %s" % (instructions, problems)
        return "it can only be bought: it has no %s" % instructions
    return "it can only be built: nobody is named to buy it from"


@dataclass
class Line:
    """One object of the tree, however many places it is used in."""

    name: str
    node: dict
    # How many are needed, given what is chosen: none under a line that is bought.
    count: int = 0


def lines(tree: dict, choices: Optional[dict] = None) -> dict:
    """Every line of a tree by name, in the order they are met: a node, its stock, its contents.

    What a line is made of is needed unless that line is bought. An embedded
    assembly is no line: nobody orders it, and its contents belong to the
    assembly whose file it is in. The assembly asked about is always looked
    into, as its bill of materials is, though it may be sold assembled.
    """
    found: dict = {}

    def visit(node, needed):
        inner = needed
        if not node.get("embedded"):
            line = found.setdefault(node["name"], Line(node["name"], node))
            if needed:
                # It is what it is where it is needed, not inside something
                # bought that it was met in first. Needed both where it is
                # overridden into being made and where it is not, it is the
                # former that counts.
                overridden = line.node.get("manufacturable") is False and node.get("manufacturable") is not False
                if not line.count or overridden:
                    line.node = node
                line.count += 1
            looked_into = node is tree and node.get("kind") == "assembly"
            inner = needed and (looked_into or not is_bought(node, choices))
        if node.get("stock") is not None:
            visit(node["stock"], inner)
        for child in node.get("children") or []:
            visit(child, inner)

    visit(tree, True)
    return found


def no_longer_needed(tree: dict, before: dict, after: dict) -> list:
    """The lines with a choice in 'after' that were needed with the choices 'before', and are not with 'after'.

    What a line that is now bought was made of. Their choices are to be
    forgotten: each would come back the moment that line is built again, unseen
    until then. A choice that is not followed for any other reason is not here.
    What stops it may well pass - a manufacturer that did not answer, a step
    being rewritten - and the choice is the user's to take back.
    """
    was, now = lines(tree, before), lines(tree, after)
    return [name for name in after if name in now and was[name].count and not now[name].count]
