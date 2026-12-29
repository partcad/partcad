#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The "documents" option: how the documents a render writes beside its files are made.

A render that names no file type writes the package's README and every
assembly's instruction book it declares (`pc design render`), and `-t readme`,
`-t pdf` or `-t html` asks for one by name. None of them is a file type a script
writes - PartCAD assembles each out of what the package declares and the
pictures the other file types leave behind - so what they take is not a field
of a `render:` type but an option of the run: `--ignore-manufacturability`, an
instruction book of an assembly that is not meant to be built. A group of one,
beside the groups of `docs/design/export-and-render.md` 7.2, because it is
`pc design render`'s alone.
"""

import rich_click as click

PANEL = "Documents"


def documents_options(command):
    """Add '--ignore-manufacturability' to a command."""
    command = click.option_panel(PANEL, options=["--ignore-manufacturability"])(command)
    return click.option(
        "--ignore-manufacturability",
        help="Generate the assembly instruction book even if the assembly is not manufacturable",
        is_flag=True,
        show_envvar=True,
    )(command)


def documents_params(kwargs: dict) -> dict:
    """The option as JSON-RPC params, taken out of a command's keyword arguments."""
    return {"ignore_manufacturability": kwargs.pop("ignore_manufacturability")}
