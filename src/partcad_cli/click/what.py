#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The "what" options: which objects a command writes.

The first group of the vocabulary `pc design export`, `pc design render` and
the commands after them share (`docs/design/export-and-render.md`, 7.2): the
object, the package it is looked for in, how far below that package a run
reaches, which of a subtree's packages it leaves out, the parameters the object
is built with, and - for a caller who knows - what kind of object it is.

Each piece was shared already (`exclude.py`, `fast_only.py`, `parameters.py`,
`object_kind.py`); what is here is the group, so that a command gains all of it
by one decorator and cannot spell any of it differently from the next. What the
options mean is the daemon's (`operations._request`, `_object_kind`, ...): they
go over the wire as the user typed them, under the names every command sends.
"""

import rich_click as click

from . import fast_only, object_kind
from .exclude import exclude_option, exclude_params
from .parameters import param_option, param_params

# The panel the group's options are listed under in '--help'.
PANEL = "What"

# The kind flags, by the request parameter each one sets.
KINDS = (
    ("-s", "--sketch", "sketch", "a sketch"),
    ("-i", "--interface", "interface", "an interface"),
    ("-a", "--assembly", "assembly", "an assembly"),
    ("-S", "--scene", "scene", "a scene"),
)


def what_options(recursive_help: str):
    """Add the group to a command: '-P', '-r', '--fast-only', the kind flags, '-x', '-p' and OBJECT.

    'recursive_help' says what '-r' does for this command, which is the one
    thing about the group that is not the same everywhere.
    """

    def decorate(command):
        decorators = [
            click.option(
                "-P",
                "--package",
                help="Package to retrieve the object from ('<package>...' for that package and every package below it)",
                type=str,
                show_envvar=True,
            ),
            click.option(
                "-r",
                "--recursive",
                help="%s (older spelling of '<package>...')" % recursive_help,
                is_flag=True,
                show_envvar=True,
            ),
            fast_only.option(),
            *(
                click.option(short, name, help=object_kind.flag_help(kind), is_flag=True, show_envvar=True)
                for short, name, _, kind in KINDS
            ),
            exclude_option,
            param_option,
            click.argument("object", type=str, required=False),
            click.option_panel(
                PANEL,
                options=[
                    "--package",
                    "--recursive",
                    "--fast-only",
                    *(name for _, name, _, _ in KINDS),
                    "--exclude",
                    "--param",
                ],
            ),
        ]
        for decorator in reversed(decorators):
            command = decorator(command)
        return command

    return decorate


def what_params(kwargs: dict) -> dict:
    """The group as JSON-RPC params, taken out of a command's keyword arguments."""
    return {
        "package": kwargs.pop("package"),
        "recursive": kwargs.pop("recursive"),
        "fast_only": kwargs.pop("fast_only"),
        **{parameter: kwargs.pop(parameter) for _, _, parameter, _ in KINDS},
        "object": kwargs.pop("object"),
        **param_params(kwargs.pop("params")),
        **exclude_params(kwargs.pop("exclude")),
    }
