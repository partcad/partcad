#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`--replace`: what a command that writes a declaration into `partcad.yaml` needs to write over one.

`pc add part|assembly|sketch|scene|software`, `pc import part|assembly|scene`
and `pc ops deps add` each used to replace a declaration of the same name
without a word -- a part declared by hand, an assembly the part was named like,
a dependency pinned somewhere else. Each now refuses, naming what is there, and
`--replace` is what says to replace it: the spelling `pc qual add` and
`pc req add` already had, so there is one across every command that adds. The
daemon refuses as well (`replace` in its requests), because the editor
extension and an MCP agent reach it without this CLI.
"""

from typing import Optional

import rich_click as click


def replace_option(what: str, help_text: Optional[str] = None):
    """The '--replace' option of a command that declares 'what' ('the part', 'the assembly', ...)."""

    def decorate(command):
        return click.option(
            "--replace",
            is_flag=True,
            default=False,
            help=help_text
            or (
                "Replace what the package declares under the name %s gets, whatever kind of object it is; without "
                "this, a name that is taken is refused" % what
            ),
        )(command)

    return decorate
