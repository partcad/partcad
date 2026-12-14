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

The fields, the steps and the limits an analysis's record holds are a later
stage's (6): the manifest has room for them, and nothing here writes them yet.

An implementation run by a PartCAD from before records is handed no directory:
'Record' then keeps nothing and writes nothing, and the implementation goes on
writing its model exactly as it did.

Standard library only: it is imported in the CAE sandbox (through 'cae_support')
and in a simulation plugin's, which has no OCP.
"""

import json
import os
import shutil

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

    def __bool__(self):
        return self.directory is not None

    def keep(self, kind, source, name=None):
        """Keep the file or the directory 'source' as one of type 'kind'; the name it is kept under, or None.

        Copied into the record under its own name (or 'name'), unless it is in
        the record already, where it stays. A type kept twice holds both. With no
        record to keep it in - a PartCAD from before records - nothing is done.
        """
        if self.directory is None:
            return None
        if not kind or not isinstance(kind, str) or "/" in kind or "\\" in kind:
            raise ValueError("A kept file's type is a plain name, such as 'inp': %r" % (kind,))
        source = os.path.abspath(source)
        if not os.path.exists(source):
            raise FileNotFoundError("Nothing to keep as '%s': %s does not exist" % (kind, source))
        inside = os.path.commonpath([source, self.directory]) == self.directory
        if inside:
            relative = os.path.relpath(source, self.directory)
        else:
            relative = name or os.path.basename(source.rstrip(os.sep))
            target = os.path.join(self.directory, relative)
            os.makedirs(os.path.dirname(target) or self.directory, exist_ok=True)
            if os.path.isdir(source):
                if os.path.exists(target):
                    shutil.rmtree(target)
                shutil.copytree(source, target)
            else:
                shutil.copyfile(source, target)
        relative = relative.replace(os.sep, "/")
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


def read(directory):
    """The manifest of the record in 'directory', or None where there is none (a run that kept nothing)."""
    try:
        with open(os.path.join(directory, MANIFEST), encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return None
    return manifest if isinstance(manifest, dict) else None
