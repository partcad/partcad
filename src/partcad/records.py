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
import stat
import sys

from partcad_utils import exported_names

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
    an implementation from before records keeps nothing. A type whose name is
    no name is left out, and a declaration that is neither form keeps nothing;
    'keeps_problem' says what is wrong with either.
    """
    declared = (config or {}).get(output.KEEPS_KEY) if isinstance(config, dict) else None
    if isinstance(declared, (list, tuple)):
        return {kind: {} for kind in declared if exported_names.kind_problem(kind) is None}
    if isinstance(declared, dict):
        return {
            kind: dict(spec) if isinstance(spec, dict) else {}
            for kind, spec in declared.items()
            if exported_names.kind_problem(kind) is None
        }
    return {}


def keeps_problem(config):
    """What is wrong with the 'keeps:' of 'config' - what 'kept_declared' reads as less than it says - or None."""
    declared = (config or {}).get(output.KEEPS_KEY) if isinstance(config, dict) else None
    if declared is None:
        return None
    if isinstance(declared, (list, tuple)):
        kinds = list(declared)
    elif isinstance(declared, dict):
        kinds = list(declared)
        for kind, spec in declared.items():
            if spec is not None and not isinstance(spec, dict):
                return "says '%s' is %r, where it takes 'desc:' and 'directory:'" % (kind, spec)
            if isinstance(spec, dict) and not isinstance(spec.get("directory", False), bool):
                return "says '%s' has 'directory: %r', which is true or false" % (kind, spec.get("directory"))
    else:
        return "is %r: a list of types ('[inp, frd]'), or a mapping of each to what it is" % (declared,)
    for kind in kinds:
        reason = exported_names.kind_problem(kind)
        if reason is not None:
            return "names a type %r, which is no type's name: %s" % (kind, reason)
    return None


def declaration(project, format_name: str, section: str) -> dict:
    """The implementing package 'project''s own declaration of 'format_name' in 'section': '{}' where it has none."""
    config_obj = getattr(project, "config_obj", None)
    declarations = config_obj.get(section) if isinstance(config_obj, dict) else None
    declared = declarations.get(format_name) if isinstance(declarations, dict) else None
    return declared if isinstance(declared, dict) else {}


def kept_by(project, format_name: str, section: str) -> dict:
    """What the implementing package 'project' declares its file type 'format_name' of 'section' keeps.

    Read from that package's own declaration, as the script's requirements are
    ('output.Implementation._declared'): what a script keeps is the package's to
    say, beside the script, and no object using it changes that. An analysis's
    implementation and a simulation's plugin are read alike.
    """
    return kept_declared(declaration(project, format_name, section))


def kept_against_declared(directory, manifest, declared) -> list:
    """What a run kept that its 'keeps:' does not say: a type it does not declare, a directory declared a file or back.

    Said at WARNING once a run has written its record: an export can ask for
    only what is declared, and a 'directory:' that is wrong describes the type
    wrongly to whoever reads 'pc cae info'.
    """
    said = []
    for kind, names in (manifest or {}).get("kept", {}).items():
        if kind not in declared:
            said.append("it kept '%s', which its 'keeps:' does not declare, so no export can ask for it" % kind)
            continue
        expected = (declared.get(kind) or {}).get("directory")
        if expected is None:
            continue
        for name in names:
            status = _status(directory, name)
            if status is None:
                continue
            if stat.S_ISDIR(status.st_mode) != bool(expected):
                said.append(
                    "it kept '%s' as '%s', a %s, where its 'keeps:' says %s"
                    % (
                        name,
                        kind,
                        "directory" if stat.S_ISDIR(status.st_mode) else "file",
                        "a directory ('directory: true')" if expected else "files ('directory: false')",
                    )
                )
    return said


# How large a manifest may be: a list of names, which a record writer keeps to
# a few kilobytes. One that is larger was written by something else.
MANIFEST_LIMIT = 1 << 20


def read(directory) -> dict:
    """The manifest of the record in 'directory', read strictly: '{"kept": {type: [name, ...]}}'.

    Empty where none was written - a run that kept nothing, or an
    implementation from before records. One that cannot be read as a record
    writer writes it - not JSON, a value that is not a list of names, a name
    that would lead out of the record ('_manifest_problem') - keeps nothing
    either, and says why under 'problem': the caller says it once, naming the
    implementation, and the run's own answer stands. A manifest is read like
    everything else in a record after its implementation ran: through no link,
    and only if it is a regular file ('read_kept').
    """
    if not directory:
        return {"kept": {}}
    data = read_kept(directory, MANIFEST, limit=MANIFEST_LIMIT)
    if data is None:
        if _lexists(os.path.join(directory, MANIFEST)):
            return {
                "kept": {},
                "problem": "its '%s' is not a regular file of at most %d bytes" % (MANIFEST, MANIFEST_LIMIT),
            }
        return {"kept": {}}
    try:
        manifest = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        return {"kept": {}, "problem": "its '%s' is not JSON: %s" % (MANIFEST, e)}
    reason = _manifest_problem(manifest)
    if reason is not None:
        return {"kept": {}, "problem": "its '%s' %s" % (MANIFEST, reason)}
    return {**manifest, "kept": {kind: list(names) for kind, names in manifest.get("kept", {}).items()}}


# The manifest's layouts this PartCAD reads: the record writer's 'VERSION'.
MANIFEST_VERSIONS = (1,)


def _manifest_problem(manifest):
    """What makes 'manifest' no manifest a record writer wrote, or None."""
    if not isinstance(manifest, dict):
        return "is not a mapping"
    version = manifest.get("version", 1)
    if version not in MANIFEST_VERSIONS:
        return "is of layout %r, which this PartCAD does not read" % (version,)
    kept = manifest.get("kept", {})
    if not isinstance(kept, dict):
        return "says 'kept' is %s, not a mapping of a type to its names" % type(kept).__name__
    for kind, names in kept.items():
        reason = exported_names.kind_problem(kind)
        if reason is not None:
            return "keeps a type %r, which is no type's name: %s" % (kind, reason)
        if not isinstance(names, list):
            return "keeps '%s' as %s, not a list of names" % (kind, type(names).__name__)
        for name in names:
            reason = exported_names.problem(name)
            if reason is not None:
                return "keeps %r as '%s', which is no name in the record: %s" % (name, kind, reason)
    return None


# A kept file or directory as the record holds it: its name in the record
# ('/'-separated, checked), whether it is a directory kept whole - a solver's
# case - and, for one, the names of its files within it.
Kept = collections.namedtuple("Kept", ["name", "directory", "files"])

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_BINARY = getattr(os, "O_BINARY", 0)
# Whether a name can be opened one part at a time, each relative to the
# directory before it, refusing a link at every step: everywhere but Windows.
_BY_DIRECTORY = bool(_NOFOLLOW and _DIRECTORY and os.open in os.supports_dir_fd)
# FILE_ATTRIBUTE_REPARSE_POINT: a link or a junction, on Windows.
_REPARSE_POINT = 0x400


def _is_link(status) -> bool:
    return stat.S_ISLNK(status.st_mode) or bool(getattr(status, "st_file_attributes", 0) & _REPARSE_POINT)


def _lexists(path) -> bool:
    try:
        os.lstat(path)
    except OSError:
        return False
    return True


def _status(directory, name):
    """'name' under 'directory' as 'os.lstat' says it is, reached through no link; None where it cannot be."""
    path = directory
    parts = name.split(exported_names.SEPARATOR)
    for index, part in enumerate(parts):
        path = os.path.join(path, part)
        try:
            status = os.lstat(path)
        except OSError:
            return None
        if _is_link(status):
            return None
        if index < len(parts) - 1 and not stat.S_ISDIR(status.st_mode):
            return None
    return status


def open_kept(directory, name):
    """'name' under the record 'directory', opened to read, or None where it is not a regular file reached through no link.

    Everything PartCAD reads in a record once its implementation has run is
    read this way: what is there was put there by code PartCAD does not trust,
    and a link left in a record that a container had mounted points, on this
    machine, wherever it was made to - a link that dangles inside the
    container is a path out here. So no link is followed at any step, and only
    a regular file is opened: a named pipe opened to read would block the
    daemon for every client until something wrote to it.
    """
    if exported_names.problem(name) is not None:
        return None
    parts = name.split(exported_names.SEPARATOR)
    if not _BY_DIRECTORY:
        status = _status(directory, name)
        if status is None or not stat.S_ISREG(status.st_mode):
            return None
        return open(os.path.join(directory, *parts), "rb")
    try:
        at = os.open(directory, os.O_RDONLY | _DIRECTORY)
    except OSError:
        return None
    try:
        for part in parts[:-1]:
            below = os.open(part, os.O_RDONLY | _DIRECTORY | _NOFOLLOW, dir_fd=at)
            os.close(at)
            at = below
        handle = os.open(parts[-1], os.O_RDONLY | _NOFOLLOW | _NONBLOCK | _BINARY, dir_fd=at)
    except OSError:
        return None
    finally:
        os.close(at)
    if not stat.S_ISREG(os.fstat(handle).st_mode):
        os.close(handle)
        return None
    return os.fdopen(handle, "rb")


def read_kept(directory, name, limit=None):
    """The bytes of 'name' in the record 'directory', read as 'open_kept' opens it; None where it cannot be, or is over 'limit'."""
    handle = open_kept(directory, name)
    if handle is None:
        return None
    with handle:
        data = handle.read() if limit is None else handle.read(limit + 1)
    if limit is not None and len(data) > limit:
        return None
    return data


def is_kept_file(directory, name) -> bool:
    """Whether 'name' in the record 'directory' is a regular file reached through no link."""
    status = _status(directory, name) if exported_names.problem(name) is None else None
    return status is not None and stat.S_ISREG(status.st_mode)


def put(directory, name, source) -> None:
    """Copy the file 'source' into the record 'directory' as 'name' (one part), replacing what is there and following no link.

    The model goes into the record this way: an implementation may have left a
    link where it goes, and copying onto that link would write through it - onto
    a file of this machine's that a container saw as a dangling name. The link
    is removed, never followed, and the file is created anew.
    """
    if exported_names.problem(name, one_part=True) is not None:
        raise ValueError("%r is no name of a file in a record" % (name,))
    path = os.path.join(directory, name)
    try:
        status = os.lstat(path)
    except FileNotFoundError:
        status = None
    if status is not None:
        if stat.S_ISDIR(status.st_mode) and not _is_link(status):
            shutil.rmtree(path)
        else:
            os.unlink(path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY
    if _BY_DIRECTORY:
        at = os.open(directory, os.O_RDONLY | _DIRECTORY)
        try:
            handle = os.open(name, flags, 0o644, dir_fd=at)
        finally:
            os.close(at)
    else:
        handle = os.open(path, flags, 0o644)
    with os.fdopen(handle, "wb") as target, open(source, "rb") as origin:
        shutil.copyfileobj(origin, target)


def files_of(directory, manifest, kind):
    """What the record keeps as 'kind': '(kept, problems)', 'kept' a list of 'Kept', 'problems' what was passed over and why.

    In the order kept, a directory's files in sorted order. Each is held to the
    record without following a link at any step ('open_kept'); within a
    directory kept whole, a link, a named pipe or anything else that is not a
    regular file or a directory is passed over, and so is a file whose name
    could not be written on every system ('exported_names'). A name kept twice,
    or a file inside a directory kept as well, is handed out once.
    """
    kept, problems = [], []
    for name in (manifest or {}).get("kept", {}).get(kind) or ():
        reason = exported_names.problem(name)
        if reason is not None:
            problems.append("%r is no name in the record: %s" % (name, reason))
            continue
        status = _status(directory, name)
        if status is None:
            problems.append("'%s' is not in the record, or is reached through a link" % name)
        elif stat.S_ISREG(status.st_mode):
            kept.append(Kept(name, False, []))
        elif stat.S_ISDIR(status.st_mode):
            files = []
            _walk(os.path.join(directory, *name.split("/")), "", files, problems, name)
            kept.append(Kept(name, True, files))
        else:
            problems.append("'%s' is not a regular file or a directory" % name)
    return kept, problems


def _walk(path, prefix, files, problems, top):
    try:
        found = sorted(os.scandir(path), key=lambda entry: entry.name)
    except OSError as e:
        problems.append("'%s' cannot be read: %s" % (top, e.strerror or e))
        return
    for entry in found:
        name = prefix + entry.name
        try:
            status = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        reason = exported_names.part_problem(entry.name)
        if reason is not None:
            problems.append("%r in '%s' is no name a file is written under: %s" % (name, top, reason))
        elif _is_link(status):
            problems.append("'%s/%s' is a link" % (top, name))
        elif stat.S_ISDIR(status.st_mode):
            _walk(entry.path, name + exported_names.SEPARATOR, files, problems, top)
        elif stat.S_ISREG(status.st_mode):
            files.append(name)
        else:
            problems.append("'%s/%s' is not a regular file" % (top, name))


def exported(stem, kind, kept, model=None) -> dict:
    """What a client writes 'kept' (as 'files_of' gives it) as: '{"stem", "whole", "files": [(name, name in the record)]}'.

    One file kept is written beside the run's other files, as
    'exported_names.single' names it - '<stem>.<kind>', or with the file's own
    extension after it where that is another - and never as 'model', the
    model's own name. A directory kept whole is written as the export's own
    directory, '<stem>.<kind>/', with what the directory holds in it; several
    kept files or directories each under its own name in it. The client
    composes the names it writes out of these ('whole' says which form), and
    holds every one to that place.
    """
    if len(kept) == 1 and not kept[0].directory:
        answer = {"stem": stem, "whole": False, "files": [(kept[0].name.rsplit("/", 1)[-1], kept[0].name)]}
        if model:
            answer["model"] = model
        return answer
    files, seen = [], set()

    def add(name, held):
        if name not in seen:
            seen.add(name)
            files.append((name, held))

    if len(kept) == 1:
        for name in kept[0].files:
            add(name, "%s/%s" % (kept[0].name, name))
    else:
        for item in kept:
            if item.directory:
                for name in item.files:
                    add("%s/%s" % (item.name, name), "%s/%s" % (item.name, name))
            else:
                add(item.name, item.name)
    return {"stem": stem, "whole": True, "files": files}


def stem_of(object_name: str, suffix: str) -> str:
    """The stem of every file an export of 'object_name' writes: what its model is named by, but the extension.

    One function names an object's files ('output.name_to_segments'): an
    instance 'cube;width=33' is 'cube_width_33' in the model's name and in its
    export's alike, and an object 'a/b' is the file 'b' in a directory 'a'.
    """
    return exported_names.SEPARATOR.join(output.name_to_segments(object_name, suffix))


def not_kept(kind, kept, who, problem=None) -> str:
    """The refusal of a type 'who' keeps none of, naming the types it does keep (specification 8).

    'problem' is what is wrong with its 'keeps:' ('keeps_problem'), said rather
    than "it declares none" of a declaration that is there and is not one.
    """
    if problem:
        return "%s keeps no '%s': its 'keeps:' %s" % (who, kind, problem)
    if kept:
        return "%s keeps no '%s': it keeps %s" % (who, kind, ", ".join("'%s'" % name for name in sorted(kept)))
    return "%s keeps no '%s': it keeps no files of its own (it declares no 'keeps:')" % (who, kind)


def not_written(kind, written, who, problems=()) -> str:
    """What is said of a declared type this run has nothing of to hand out: an ordinary answer, not a failure of the run.

    'written' is what the run's manifest lists, by type, and 'problems' what
    'files_of' passed over: a type the run listed and none of whose files can be
    handed out is said as that, with why (at most a few of the reasons), not as
    one it did not write.
    """
    if kind in (written or {}):
        shown = list(problems)[:_SHOWN_PROBLEMS]
        more = len(problems) - len(shown)
        return "%s kept '%s', and none of it can be handed out: %s%s" % (
            who,
            kind,
            "; ".join(shown) or "it lists no file",
            " (and %d more)" % more if more > 0 else "",
        )
    if written:
        return "%s keeps '%s', and this run wrote none: it wrote %s" % (
            who,
            kind,
            ", ".join("'%s'" % name for name in sorted(written)),
        )
    return "%s keeps '%s', and this run wrote no kept file at all" % (who, kind)


# How many of the reasons a kept type could not be handed out are said.
_SHOWN_PROBLEMS = 3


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
    """Make 'directory' empty: what it holds is one run's record and nothing else's.

    A link in it is removed, never followed. What cannot be removed is an
    error, a directory's content as much as a file: what is left would be
    handed out as the next run's.
    """
    if not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)
        return

    def gone_already(_function, _path, error):
        # 'onerror' is handed '(type, value, traceback)' before 3.12 and the
        # exception from it ('onexc'); either way only a file that went away
        # meanwhile is no error.
        value = error[1] if isinstance(error, tuple) else error
        if not isinstance(value, FileNotFoundError):
            raise value

    for name in os.listdir(directory):
        path = os.path.join(directory, name)
        try:
            status = os.lstat(path)
        except FileNotFoundError:
            continue
        if stat.S_ISDIR(status.st_mode) and not _is_link(status):
            shutil.rmtree(
                path, **({"onexc": gone_already} if sys.version_info >= (3, 12) else {"onerror": gone_already})
            )
        else:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
