#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a run leaves for the next tool: the record of an analysis or a simulation, as PartCAD reads it.

An analysis or a simulation leaves a **record** - a directory and a manifest,
cached whole under the run's key and nothing else
(docs/design/export-and-render.md, 3.2). A simulation's run directory has been
one all along; an analysis's is made beside the model it writes, under PartCAD's
own state directory ('analysis_directory'). What a record holds that an export
hands out are its **kept files**: what the solver or the simulator wrote in its
own formats, by type, handed out byte for byte.

The implementation keeps them, from inside its sandbox, through the record
writer ('wrappers/record.py', also 'cae_support.Record'), which writes the
manifest (MANIFEST). The types a run keeps are declared on its file type
('keeps:', see 'output.KEEPS_KEY'), so that which an export can ask for is known
without running anything ('kept_declared'):

- a type that is **not declared** is refused by name, with the ones that are
  ('not_kept'): CalculiX keeps a deck and its results and writes no mesh, and
  asking it for one is an answer, not a run;
- a type that is declared and that **this run did not write** is said, as an
  ordinary answer, after the run ('not_written');
- an implementation from **before records** keeps nothing: its record is the
  one model it writes, which is a render of the result rather than a kept file.

A type is kept as one file, several, or a directory - a solver's case - and
handed out as all of them ('files_of').
"""

import collections
import hashlib
import json
import os
import shutil

from . import output

# The request's key naming the record's directory, and the manifest's file in
# it. Twins of 'wrappers/record.py' (KEY, MANIFEST).
KEY = "record"
MANIFEST = "record.json"

# The model an analysis writes beside its package, as its record holds it too:
# '<this><extension>' in the record's directory, so that the record is the whole
# answer - an implementation from before records leaves a record of this one
# file - and a run read back from the cache puts the model where it is asked for.
MODEL_STEM = "partcad-model"


def model_in(directory, extension) -> str:
    """Where a record in 'directory' holds the model of 'extension' ('.glb', with its dot)."""
    return os.path.join(directory, MODEL_STEM + (extension or ""))


# The state an export of a simulation writes, and when: what '--before' and
# '--after' of 'pc qual test --simulation' have always written (see
# 'partcad_utils.simulation_state').
STATE_TYPES = ("yaml", "json")
MOMENTS = ("before", "after")


def kept_declared(config) -> dict:
    """The types a run of an implementation keeps, as its 'keeps:' declares them: '{type: {"desc", "directory"}}'.

    'keeps: [inp, frd]' and 'keeps: {case: {directory: true}}' say the same kind
    of thing, the second with more of it. Nothing declared is an empty mapping:
    an implementation from before records keeps nothing.
    """
    declared = (config or {}).get(output.KEEPS_KEY) if isinstance(config, dict) else None
    if isinstance(declared, (list, tuple)):
        return {str(kind): {} for kind in declared if kind}
    if isinstance(declared, dict):
        return {str(kind): dict(spec) if isinstance(spec, dict) else {} for kind, spec in declared.items() if kind}
    return {}


def kept_by(project, format_name: str, section: str) -> dict:
    """What the implementing package 'project' declares its file type 'format_name' of 'section' keeps.

    Read from that package's own declaration, as the script's requirements are
    ('output.Implementation._declared'): what a script keeps is the package's to
    say, beside the script, and no object using it changes that.
    """
    config_obj = getattr(project, "config_obj", None)
    declarations = config_obj.get(section) if isinstance(config_obj, dict) else None
    declaration = declarations.get(format_name) if isinstance(declarations, dict) else None
    return kept_declared(declaration if isinstance(declaration, dict) else {})


def read(directory) -> dict:
    """The manifest of the record in 'directory': '{"kept": {type: [relative path, ...]}}', empty where none was written."""
    if not directory:
        return {"kept": {}}
    try:
        with open(os.path.join(directory, MANIFEST), encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return {"kept": {}}
    if not isinstance(manifest, dict):
        return {"kept": {}}
    kept = manifest.get("kept")
    manifest["kept"] = (
        {str(kind): [str(name) for name in names if isinstance(name, str)] for kind, names in kept.items()}
        if isinstance(kept, dict)
        else {}
    )
    return manifest


def _inside(directory, relative):
    """'relative' under 'directory', or None for a name that would lead out of it."""
    if not relative or os.path.isabs(relative) or relative.startswith(("/", "\\")):
        return None
    root = os.path.realpath(directory)
    path = os.path.realpath(os.path.join(directory, relative))
    return path if os.path.commonpath([root, path]) == root else None


# One file a record keeps: the name it is handed out under, where it is, and
# whether it is a file of a directory kept whole - a case - rather than a file
# kept on its own.
KeptFile = collections.namedtuple("KeptFile", ["name", "path", "in_directory"])


def files_of(directory, manifest, kind) -> list:
    """Every file the record keeps as 'kind', as 'KeptFile's: a directory's files each under its own name.

    'name' is '/'-separated: a file's kept name, and for a directory kept whole
    - a solver's case - the path within that directory, which is the layout
    the case is read back in. In the order kept, a directory's in sorted
    order. A name that would lead out of the record is no file of it.
    """
    found = []
    for relative in manifest.get("kept", {}).get(kind) or ():
        path = _inside(directory, relative)
        if path is None or not os.path.exists(path):
            continue
        if os.path.isdir(path):
            for root, dirs, names in os.walk(path):
                dirs.sort()
                for name in sorted(names):
                    full = os.path.join(root, name)
                    if os.path.islink(full):
                        continue
                    found.append(KeptFile(os.path.relpath(full, path).replace(os.sep, "/"), full, True))
        else:
            found.append(KeptFile(relative.replace(os.sep, "/"), path, False))
    return found


def exported_names(stem, kind, files) -> list:
    """What each of 'files' (as 'files_of' gives them) is handed out as: '[(name, path)]'.

    One file is '<stem>.<its extension>' - the type's name where it has none -
    so that 'pc cae export --fea -f loaded -t inp :bracket' writes
    'bracket.fea.loaded.inp'. Several, or a directory, go under '<stem>.<type>/'
    as the record keeps them, since the names they have are what they refer to
    each other by: a case is 'bracket.cfd.duct.case/system/controlDict'.
    """
    if len(files) == 1 and not files[0].in_directory and "/" not in files[0].name:
        extension = os.path.splitext(files[0].name)[1].lstrip(".") or kind
        return [("%s.%s" % (stem, extension), files[0].path)]
    return [("%s.%s/%s" % (stem, kind, kept.name), kept.path) for kept in files]


def not_kept(kind, kept, who) -> str:
    """The refusal of a type 'who' keeps none of, naming the types it does keep (specification 8)."""
    if kept:
        return "%s keeps no '%s': it keeps %s" % (who, kind, ", ".join("'%s'" % name for name in sorted(kept)))
    return "%s keeps no '%s': it keeps no files of its own (it declares no 'keeps:')" % (who, kind)


def not_written(kind, written, who) -> str:
    """What is said of a declared type this run did not write: an ordinary answer, not a failure of the run."""
    if written:
        return "%s keeps '%s', and this run wrote none: it wrote %s" % (
            who,
            kind,
            ", ".join("'%s'" % name for name in sorted(written)),
        )
    return "%s keeps '%s', and this run wrote no kept file at all" % (who, kind)


def analysis_directory(ctx, object_name: str, analysis: str, scenario, implementation: str, where: str = "") -> str:
    """Where one analysis run's record goes: stable per object, analysis, scenario and implementation.

    And per where the object's package is ('where', its directory): two
    checkouts of one package are two packages, whose runs are two runs.

    Under PartCAD's own state directory, as a simulation's run directory is
    ('simulation.run_directory'): a record is derived data, and running an
    analysis must not drop files into the user's source tree beyond the model it
    has always written beside the package.
    """
    key = "\0".join(str(part) for part in (where or "", object_name, analysis, scenario or "", implementation or ""))
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    directory = os.path.join(ctx.user_config.internal_state_dir, "analyze", digest)
    os.makedirs(directory, exist_ok=True)
    return directory


def empty(directory) -> None:
    """Make 'directory' empty: what it holds is one run's record and nothing else's."""
    if not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)
        return
    for name in os.listdir(directory):
        path = os.path.join(directory, name)
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
