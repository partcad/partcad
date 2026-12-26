#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a server writes for nobody in its workspace, brought here instead.

`pc design export`, `pc design render` and what they were called before write files
beside the package, wherever that is: on a PartCAD server, in the server's workspace.
Whoever may only look at one, and everybody in one that is read-only (section 13.1 of
`docs/design/server.md`), is refused that -- and may ask for the files themselves, which
is what the editor does. So the rule is one: where the server lets this user write, the
files are written there; where it does not, the same is asked again as bytes and written
on this machine, into `-O`. The server decides which, and the command says it.

A run of more than one file has to say `-O`: beside a package is a place for its files,
and the directory a command happens to be run in is not one for a hundred of them.
"""

import os
import posixpath
from typing import Tuple

import rich_click as click

from partcad_utils import framing


class Brought:
    """What `service.run` asks instead of a request that a server refuses for who asks it ('instead').

    ``method`` is the one to ask where the command's own has no 'inline', and that one
    brings a single file type of a single object.
    """

    def __init__(self, params: dict, method: str = ""):
        self._params = params
        self._method = method

    def request(self, method: str, params: dict, refusal: str) -> Tuple[str, dict]:
        """The method and the parameters to ask with, or the refusal, with what there is instead."""
        if not (self._params.get("format") and _one_object(self._params)):
            if self._method:
                raise click.ClickException(
                    "%s\nThis command brings one object in one file type here instead ('-t'). 'pc design export' and "
                    "'pc design render' bring all of them, into the directory '-O' names" % refusal
                )
            if not self._params.get("output_dir"):
                raise click.ClickException(
                    "%s\nThe files can be written on this machine instead: say where with '-O'" % refusal
                )
        asked = {key: value for key, value in params.items() if key not in ("output_dir", "label")}
        return self._method or method, asked if self._method else {**asked, "inline": True}

    def written_there(self, remote: str) -> None:
        """Say that the server wrote the files, which is not where this command was run."""
        click.echo("Written by '%s', into its own copy of the workspace" % remote, err=True)

    def take(self, answer):
        """Write what came back where the command would have had it written."""
        directory = os.path.abspath(self._params.get("output_dir") or os.getcwd())
        click.echo(
            "The workspace may not be written into there, so the files are written here: %s" % directory, err=True
        )
        _write(answer, directory)
        return answer


def _one_object(params: dict) -> bool:
    name, package = params.get("object"), params.get("package")
    several = params.get("recursive") or "..." in (name or "") or (package or "").endswith("...")
    return bool(name) and not several


def _name(name) -> str:
    """A file's name as the server gave it, held to one below the directory it is written into."""
    normal = posixpath.normpath(name.replace("\\", "/")) if isinstance(name, str) and name.strip() else ".."
    if normal in (".", "..") or normal.startswith(("../", "/")) or ":" in normal or "\0" in normal:
        raise click.ClickException("The server named a file %r, which is no name one is written under here" % (name,))
    return normal


def _write(answered, directory: str) -> None:
    answered = answered if isinstance(answered, dict) else {}
    files = answered.get("files")
    if not files and framing.as_bytes(answered.get("content")):
        files = [{"name": answered.get("filename"), "content": answered.get("content")}]
    if not files:
        raise click.ClickException("No file came back; the log says why")
    # Each named before any is written.
    planned = [(_name(entry.get("name")), framing.as_bytes(entry.get("content")) or b"") for entry in files]
    for name, content in planned:
        path = os.path.join(directory, *name.split("/"))
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(content)
        except OSError as e:
            raise click.ClickException("%s cannot be written: %s" % (path, e.strerror or e)) from e
        # To stderr, as every other file a command writes is said.
        click.echo("Wrote %s" % path, err=True)
