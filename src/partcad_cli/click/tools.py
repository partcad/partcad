#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the `pc manuf tools` commands share: which tool of a garage is meant, and what its object says it is."""

import rich_click as click

from partcad_utils import garage
from partcad_utils.utils import canonical_instance_name

from .service import run


def described(cli_ctx, package, object, params) -> dict:
    """What the daemon says of an object as a tool: its full 'object' name, its 'type' and the rest of its 'tool:'.

    It is what knows the packages. An object that is not there, that is no tool,
    or that does not say enough to be used as one, ends the command with the
    sentence that says so.
    """
    result = run(cli_ctx, "tool.info", {"package": package, "object": object, **params}, needs_context=True)
    if result is None:
        raise click.ClickException("No object was found")
    if result.get("problem"):
        # A printer nothing can be printed on by what it says of itself.
        raise click.ClickException("%s: %s" % (result["object"], result["problem"]))
    return result


def find(tools: list, asked: str, garage_name: str) -> str:
    """The tool 'asked' names among 'tools': its full name, or the name alone where only one tool has it."""
    by_name = {canonical_instance_name(tool["object"]): tool["object"] for tool in tools}
    name = by_name.get(canonical_instance_name(asked))
    if name is not None:
        return name
    candidates = []
    if not asked.startswith("/"):
        short = canonical_instance_name(asked.lstrip(":"))
        candidates = [name for full, name in by_name.items() if full.partition(":")[2] == short]
        if len(candidates) == 1:
            return candidates[0]
    if candidates:
        raise click.ClickException("'%s' is ambiguous: name one of %s" % (asked, ", ".join(candidates)))
    raise click.ClickException(
        "'%s' is not a tool in the garage '%s'%s"
        % (asked, garage_name, ", which has %s" % ", ".join(tool["object"] for tool in tools) if tools else "")
    )


def said_of(tools: list, name: str) -> str:
    """'the default 3d-printer', or '3d-printer', for the tool 'name'."""
    tool = next(tool for tool in tools if tool["object"] == name)
    return "%s%s" % ("the default " if garage.default_tool(tools, tool["type"]) == name else "", tool["type"])
