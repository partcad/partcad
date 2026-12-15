#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The names the Design commands had before `pc design`, kept so that what types them goes on working.

`pc render`, `pc export` and `pc cam` are `pc design render`, `pc design
export` and `pc design cam` now (`docs/design/export-and-render.md`, 7.3). Each
is kept: hidden from the help, since the command to learn is the new one, and
**silent** - it says nothing the old command did not say. That is the
difference from `pc open` and the other renamed `pc ide` commands
(`commands.ide.deprecated_alias`), which print a notice on every run, and it is
deliberate: these three are in CI logs, in the `launch.json` of every package
`pc init` created, and in the READMEs of the index, and a line on every run of
every one of those would be a line nobody asked for and many would have to
read past.

`pc cam` is the same command under another name, so it is an alias
(`silent_alias`). `pc render` and `pc export` are not aliases of their
successors: each keeps the options it had and the request it sent - no verb,
so either writes any file type of either section, as it always did, but that
`pc export` asks for exports and no credit line (`as_export`) - and is a
module of its own, made of the same option groups (see
`partcad_cli.click.design`).
"""

import rich_click as click

HIDDEN_HELP = "'%s', under the name it had before: hidden, and run as it always was"


def silent_alias(command: click.Command, replacement: str) -> click.Command:
    """``command`` under its old name: hidden from help, and saying nothing about it."""
    return type(command)(
        name=command.name,
        params=command.params,
        callback=command.callback,
        help=HIDDEN_HELP % replacement,
        hidden=True,
        deprecated=False,
    )
