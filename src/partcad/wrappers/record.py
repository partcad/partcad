#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a run leaves for the next tool: its record, written from inside the sandbox.

An analysis or a simulation leaves a **record** - a directory and a manifest -
cached whole under the run's key (docs/design/export-and-render.md, 3.2). What
the record holds that an *export* hands out are the **kept files**: what the
solver or the simulator wrote in its own tool's formats, by type - CalculiX's
deck ('inp') and results ('frd'), Elmer's 'sif', OpenFOAM's case directory, the
scene a simulator was started with. A file is handed out as it is, byte for
byte, which is the whole point of keeping it.

PartCAD makes the directory and names it in the request (KEY); an
implementation keeps what it wrote by type, and says so in the manifest
(MANIFEST), which this writes:

    import record   # or: from cae_support import Record

    kept = record.Record(request)
    kept.keep("inp", os.path.join(work, "job.inp"))
    kept.keep("case", os.path.join(work, "case"))   # a directory is kept whole
    kept.write()

A type is kept as one file, several, or a directory, under the name it had. The
types a run keeps are declared on its file type (`keeps: [inp, frd]`), so that
which an export can ask for is known without running anything; what a run did
not write after all is said when it is asked for, not guessed at.

A record holds regular files and directories, and nothing else. A link is not
kept - not as what is kept, and not inside a directory kept whole - and neither
is a named pipe, a socket or a device: each is left out of the copy, and named
on standard error, which PartCAD logs. PartCAD reads a record through no link
either ('partcad.records.open_kept'), so a link that was copied would be handed
out as nothing.

Two files are not kept under one name: keeping 'b/job.inp' after 'a/job.inp'
would replace the first in the record, so it is refused, and the second is
kept under a name of its own ('keep(kind, source, name=...)').

The fields, the steps and the limits an analysis's record holds are a later
stage's (6): the manifest has room for them, and nothing here writes them yet.

A record needs a PartCAD that makes one: this module is part of PartCAD, in
its wrappers, and is there for an implementation to import only from the
release that introduced records (a package that imports it says so with its
'partcad:' floor). Handed no directory - run by an older wrapper of this
release, or outside PartCAD - 'Record' keeps nothing and writes nothing, and
the implementation goes on writing its model exactly as it did.

Standard library only: it is imported in the CAE sandbox (through 'cae_support')
and in a simulation plugin's, which has no OCP.
"""

import json
import os
import shutil
import stat
import sys

# The request's key naming the record's directory, as PartCAD spells it. Twin of
# 'partcad.records.KEY'.
KEY = "record"

# The manifest's file, in the record's directory. Twin of 'partcad.records.MANIFEST'.
MANIFEST = "record.json"

# What the manifest's own layout is, so that a reader can tell one it does not
# know from one it does.
VERSION = 1


class Record:
    """The record of one run: the directory PartCAD made for it, and what is kept in it.

    'request' is what the implementation was handed; 'directory' overrides the
    one it names, for a caller that has it otherwise - a simulation plugin is
    handed the run's directory as 'path' too.
    """

    def __init__(self, request=None, directory=None):
        named = directory or (request or {}).get(KEY)
        self.directory = os.path.abspath(named) if named else None
        self.kept = {}
        # The source each name in the record was kept from.
        self.sources = {}

    def __bool__(self):
        return self.directory is not None

    def keep(self, kind, source, name=None):
        """Keep the file or the directory 'source' as one of type 'kind'; the name it is kept under, or None.

        Copied into the record under its own name (or 'name'), unless it is in
        the record already, where it stays. A type kept twice holds both; two
        sources are not kept under one name - the second is refused, to be kept
        under a 'name' of its own. A link is not kept, and inside a directory
        neither is anything that is not a regular file or a directory (see the
        module). With no record to keep it in, nothing is done.
        """
        if self.directory is None:
            return None
        if not kind or not isinstance(kind, str) or "/" in kind or "\\" in kind or kind in (".", ".."):
            raise ValueError("A kept file's type is a plain name, such as 'inp': %r" % (kind,))
        source = os.path.abspath(source)
        if os.path.islink(source):
            raise ValueError("A link is not kept: %s (keep the file it points to)" % source)
        if not os.path.exists(source):
            raise FileNotFoundError("Nothing to keep as '%s': %s does not exist" % (kind, source))
        if not (os.path.isfile(source) or os.path.isdir(source)):
            raise ValueError("Only a regular file or a directory is kept: %s is neither" % source)
        if _inside(source, self.directory):
            relative = os.path.relpath(source, self.directory)
        else:
            relative = name or os.path.basename(source.rstrip(os.sep))
            if (
                not relative
                or relative in (".", "..")
                or os.path.isabs(relative)
                or ".." in relative.replace("\\", "/").split("/")
            ):
                raise ValueError("A kept file's name stays in the record: %r" % (relative,))
            held = self.sources.get(relative.replace(os.sep, "/"))
            if held is not None and held != source:
                raise ValueError(
                    "'%s' is kept already, from %s: keep %s under a name of its own (keep(kind, source, name=...))"
                    % (relative, held, source)
                )
            target = os.path.join(self.directory, relative)
            os.makedirs(os.path.dirname(target) or self.directory, exist_ok=True)
            if os.path.lexists(target) and not os.path.islink(target) and os.path.isdir(target):
                shutil.rmtree(target)
            elif os.path.lexists(target):
                os.unlink(target)
            if os.path.isdir(source):
                shutil.copytree(source, target, symlinks=True, ignore=_left_out)
            else:
                shutil.copyfile(source, target)
        relative = relative.replace(os.sep, "/")
        self.sources[relative] = source
        entries = self.kept.setdefault(kind, [])
        if relative not in entries:
            entries.append(relative)
        return relative

    def manifest(self) -> dict:
        """What 'write' writes: the layout's version and every kept type, with its files in the order kept."""
        return {"version": VERSION, "kept": {kind: list(names) for kind, names in self.kept.items()}}

    def write(self):
        """Write the manifest into the record; the manifest, or None with no record to write it into."""
        if self.directory is None:
            return None
        written = self.manifest()
        os.makedirs(self.directory, exist_ok=True)
        with open(os.path.join(self.directory, MANIFEST), "w", encoding="utf-8") as f:
            json.dump(written, f, indent=2, sort_keys=True)
        return written


def _inside(path, directory):
    """Whether 'path' is 'directory' or under it - False where the two are on different drives."""
    try:
        return os.path.commonpath([path, directory]) == directory
    except ValueError:
        return False


def _left_out(directory, names):
    """What 'shutil.copytree' leaves out of a directory kept whole: links, and anything not a file or a directory."""
    left_out = []
    for name in names:
        path = os.path.join(directory, name)
        try:
            mode = os.lstat(path).st_mode
        except OSError:
            continue
        if stat.S_ISLNK(mode):
            left_out.append(name)
            sys.stderr.write("record: not kept, a link: %s\n" % path)
        elif not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            left_out.append(name)
            sys.stderr.write("record: not kept, not a regular file: %s\n" % path)
    return left_out


def read(directory):
    """The manifest of the record in 'directory', or None where there is none (a run that kept nothing)."""
    try:
        with open(os.path.join(directory, MANIFEST), encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return None
    return manifest if isinstance(manifest, dict) else None
