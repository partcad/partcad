#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The "subset" options: which part of an assembly or a scene a command writes.

`--filter` keeps some of its links (`link_filter.py`, which `pc filter` shares)
and `--compound` writes it as one part - every item it places in it - rather
than as the tree of what it places: a STEP product per item, a glTF node per
item, a URDF link per body. PartCAD does both to the shape itself, before any
file type is handed it, so both mean the same to every file type there is, and
both commands of the vocabulary take them (`docs/design/export-and-render.md`,
7.2).
"""

import rich_click as click

from .link_filter import filter_option, filter_params

PANEL = "Subset"

COMPOUND_HELP = (
    "Write every assembly or scene as its compound: one part with every item it places in it, "
    "rather than the tree of what it places (a STEP product per item, a glTF node per item, a URDF link per body)"
)


def compound_option(command):
    """Add '--compound' to a command."""
    return click.option("--compound", help=COMPOUND_HELP, is_flag=True, show_envvar=True)(command)


def compound_params(compound) -> dict:
    """'--compound' as JSON-RPC params: sent only when it is asked for, so a request without it is what it always was."""
    return {"compound": True} if compound else {}


def subset_options(command):
    """Add '--filter' and '--compound' to a command."""
    command = click.option_panel(PANEL, options=["--filter", "--compound"])(command)
    command = compound_option(command)
    return filter_option(command)


def subset_params(kwargs: dict) -> dict:
    """The group as JSON-RPC params, taken out of a command's keyword arguments."""
    return {**filter_params(kwargs.pop("link_filter")), **compound_params(kwargs.pop("compound"))}
