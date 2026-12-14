#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Writing what an export of a record answered with: `pc cae export` and `pc qual sim export`.

The daemon may be on another machine, so it sends a file's bytes and the name it
is to be written under, and no path of its own (specification 20 of
docs/design/export-and-render.md): this process writes them, under `-O` or the
current directory. A name is relative and stays inside that directory - one that
would lead out of it is refused rather than written somewhere nobody asked for.

An export judges nothing, so a finding is no failure of it; a run that could not
be made is, since what was asked for is then missing. The daemon names those
under `failed`, and the command writes what the other runs kept and exits 1.
"""

import os

import rich_click as click

from partcad_utils import framing


def write_files(result, output_dir=None) -> list:
    """Write every file 'result' carries under 'output_dir' (the current directory by default): the paths written."""
    files = (result or {}).get("files") or []
    root = os.path.abspath(output_dir or os.getcwd())
    written = []
    for entry in files:
        name = str(entry.get("name") or "")
        path = os.path.abspath(os.path.join(root, *name.split("/")))
        if not name or os.path.isabs(name) or os.path.commonpath([root, path]) != root:
            raise click.ClickException("The daemon named a file outside the directory written to: %r" % name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            # Its bytes, or base64 from a daemon that sends no attachments.
            f.write(framing.as_bytes(entry.get("content")))
        written.append(path)
        # To stderr, as every other file a command writes is said.
        click.echo("Wrote %s" % path, err=True)
    # A run that could not be made is no finding, which an export does not judge,
    # but an answer that is missing: the others are written, and the command fails.
    failed = (result or {}).get("failed") or []
    if failed:
        raise click.ClickException(
            "%d run(s) could not be exported; the log says why: %s" % (len(failed), "; ".join(failed))
        )
    return written
