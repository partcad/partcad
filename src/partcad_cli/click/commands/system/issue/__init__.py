#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import os
import typing

import rich_click as click

from partcad_utils import stdio_encoding

from .. import SystemCommands

if typing.TYPE_CHECKING:
    from ....cli_context import CliContext


class IssueCommands(SystemCommands):
    COMMANDS_FOLDER_PATH = os.path.join(SystemCommands.COMMANDS_FOLDER_PATH, "issue")
    COMMANDS_PACKAGE_NAME = SystemCommands.COMMANDS_PACKAGE_NAME + ".issue"


@click.command(cls=IssueCommands, help="PartCAD's own issues on GitHub, for an agent that hit a defect in PartCAD")
def cli() -> None:
    pass


def read(path):
    """The text of a file, or of standard input for '-'."""
    if path is None:
        return None
    if path == "-":
        # UTF-8 when it is a pipe, whatever the code page (partcad_utils.stdio_encoding).
        try:
            return click.get_text_stream("stdin").read()
        except UnicodeDecodeError as e:
            raise click.BadParameter(stdio_encoding.not_utf8(e)) from e
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def emit(data) -> None:
    import json

    click.echo(json.dumps(data, indent=2, default=str))


def workspace(cli_ctx: "CliContext") -> str:
    return getattr(cli_ctx, "path", None) or os.getcwd()
