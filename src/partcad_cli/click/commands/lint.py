#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc lint` -- run PartCAD's checks, over a package or over named files.

The two modes sit on opposite sides of the command boundary, and that is the
whole reason both exist.

Checking a **package** means walking the package graph -- which packages,
resolved how, with which files -- so it is daemon work like any other, and
`--recursive` reaches imported packages the client has never seen.

Checking a **file** is not. An ASSY file and a `partcad.yaml` are both Jinja2
templates rendered to YAML and matched against a schema: pure text work, no
package graph, no CAD runtime. The file is the client's own, sometimes not even
saved yet (`--stdin`), and the moment it most needs checking is when the package
will not load *because* of it -- which for a `partcad.yaml` is every time it is
wrong. So `--file` never leaves this process: it runs `partcad_client.lint`
here, which is the same checker the daemon runs over a package, and is what the
VS Code extension reaches by running this command.

One thing the daemon does know and this side has to work out: whether an ASSY
file is an assembly or a scene, because a scene is checked against the same
schema with `how` forbidden. `--schema` says which; `auto`, the default, reads
the `partcad.yaml` files around the file to find out (see
`partcad_client.lint.detect_flavor`). A `partcad.yaml` has no flavor -- nothing
points at a package configuration -- so nothing is worked out for one, and
`--schema` is ignored if it is named.
"""

import json
import sys

import rich_click as click

from ..exclude import exclude_option, exclude_params
from ..service import run


@click.command(help="Run linting checks on files within packages")
@click.option(
    "--package",
    "-P",
    type=str,
    default="",
    show_envvar=True,
    help="Package to retrieve the object from ('<package>...' for that package and every package below it)",
)
@click.option(
    "--recursive",
    "-r",
    is_flag=True,
    show_envvar=True,
    help="Recursively performs lint checks on all imported packages (older spelling of '<package>...')",
)
@click.option(
    "--filter",
    "-f",
    help="Only run lint checks that start with the given prefix",
    type=str,
    show_envvar=True,
    default=None,
)
@click.option(
    "--file",
    "file_paths",
    multiple=True,
    type=str,
    metavar="PATH",
    help="Check these files here, without a daemon, instead of a package. May be repeated.",
)
@click.option(
    "--stdin",
    is_flag=True,
    help="Read the content of the single --file from standard input (an editor's unsaved buffer).",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Print the findings of --file as JSON, with zero-based line/column numbers.",
)
@click.option(
    "--schema",
    "flavor",
    type=click.Choice(["auto", "assembly", "scene"]),
    default="auto",
    show_default=True,
    help=(
        "Which schema to check an ASSY --file against: the full one ('assembly'), "
        "the same one without 'how' ('scene'), or whichever the packages around the file "
        "say it is ('auto'). Ignored for a 'partcad.yaml', which has one schema."
    ),
)
@click.option(
    "--include-path",
    "include_paths",
    multiple=True,
    type=click.Path(file_okay=False),
    metavar="DIR",
    help=(
        "A directory an ASSY or 'partcad.yaml' --file may include or import from, besides its own "
        "and the 'includePaths' a package above it declares. May be repeated."
    ),
)
@exclude_option
@click.pass_context
def cli(
    click_ctx,
    package: str,
    recursive: bool,
    filter: str,
    file_paths,
    stdin: bool,
    as_json: bool,
    flavor: str,
    include_paths,
    exclude,
) -> None:
    if file_paths:
        if package or recursive or exclude:
            raise click.UsageError("--file checks the files named on the command line; --package/-r/-x check a package")
        _lint_files(click_ctx, list(file_paths), stdin, as_json, flavor, list(include_paths))
        return

    if stdin or as_json or include_paths:
        raise click.UsageError("--stdin, --json and --include-path only apply to --file")

    run(
        click_ctx.obj,
        "lint.run",
        {"package": package, "recursive": recursive, "filter": filter, **exclude_params(exclude)},
        needs_context=True,
    )


def _read_stdin() -> str:
    """The buffer on standard input, decoded as UTF-8.

    Decoded here rather than by ``sys.stdin``, which used to be in the locale
    encoding: UTF-8 on Linux and macOS, but the ANSI code page on Windows. What
    arrives is an editor's unsaved file -- the VS Code extension writes the
    buffer as UTF-8 and reads this command's JSON back the same way -- so on
    Windows a description with an umlaut in it came out as mojibake, and a byte
    the code page has no character for killed the decoder and took the findings
    with it. A pipe is UTF-8 now (``partcad_utils.stdio_encoding``), but
    ``PYTHONIOENCODING`` can still name another encoding for it, and an editor's
    buffer is UTF-8 whatever the user's shell is set to. The extension pins
    ``PYTHONIOENCODING`` for the same reason; this makes the command right on
    its own, whoever runs it.

    ``utf-8-sig`` because a file piped in on Windows may still carry a byte
    order mark, which is not part of the text and is not what column 1 of line 1
    is. A ``sys.stdin`` a caller has replaced (a test, an embedding) has no
    binary buffer, and its text is taken as it comes.
    """
    raw = getattr(sys.stdin, "buffer", None)
    if raw is None:
        return sys.stdin.read()
    return raw.read().decode("utf-8-sig")


def _lint_files(click_ctx, paths: list, stdin: bool, as_json: bool, flavor: str = "auto", include_paths=()) -> None:
    """Check the named files in this process and report what came back."""
    text = None
    if stdin:
        if len(paths) != 1:
            raise click.UsageError("--stdin supplies the content of one file; name exactly one --file")
        try:
            text = _read_stdin()
        except UnicodeDecodeError as e:
            # A clean message rather than a traceback: the caller is usually an
            # editor parsing this command's output, and a traceback is neither
            # the JSON it expects nor something it can show a user.
            raise click.UsageError("--stdin expects UTF-8 text: %s" % e)

    # Deferred: `pc --help` imports every command module to print its short help,
    # and this one pulls in jsonschema and jinja2.
    from partcad_client import lint as client_lint
    from partcad_utils.user_config import user_config

    try:
        reports = client_lint.check_files(
            paths,
            text,
            None if flavor == "auto" else flavor,
            include_paths=include_paths,
            # What '--extra-param' and '~/.partcad/config.yaml' override, which
            # PartCAD renders a declared file with and so does the check.
            parameter_overrides=user_config.parameter_config.to_dict(),
        )
    except (OSError, IOError, UnicodeDecodeError) as e:
        raise click.UsageError(str(e))

    if as_json:
        # Machine-readable and self-contained, so a caller needs neither the log
        # stream nor the exit code to know what was found. Printed even when
        # nothing was: an empty list is the answer "this file is clean".
        click.echo(json.dumps({"files": [report.to_dict() for report in reports]}))
        if any(report.failed for report in reports):
            click_ctx.exit(1)
        return

    _report(reports)


def _report(reports: list) -> None:
    """Print the findings the way the package-wide checks print theirs.

    Through the logging subsystem rather than `click.echo`, so a failure sets the
    same `had_errors` flag every other command uses and `pc lint --file` exits
    non-zero for exactly the same reason `pc lint` does.
    """
    from partcad_utils import assy_lint
    from partcad_utils import logging as pc_logging

    for report in reports:
        if not report.checked:
            pc_logging.info("%s: no PartCAD checks apply to this file type" % report.path)
            continue
        for diagnostic in report.diagnostics:
            message = diagnostic.format(report.path)
            if diagnostic.severity == assy_lint.SEVERITY_WARNING:
                pc_logging.warning(message)
            else:
                pc_logging.error(message)
