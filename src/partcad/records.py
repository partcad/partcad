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
import contextlib
import contextvars
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import threading
import time
import typing

from partcad_utils import exported_names, interruption, no_follow

from . import output

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project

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


def declaration(project: "Project", format_name: str, section: str) -> dict:
    """The implementing package 'project''s own declaration of 'format_name' in 'section': '{}' where it has none."""
    if format_name in output.NESTED_KEYS:
        # The file types of what its runs leave, nested under the section: never
        # an implementation (see 'partcad.record_render').
        return {}
    config_obj = getattr(project, "config_obj", None)
    declarations = config_obj.get(section) if isinstance(config_obj, dict) else None
    declared = declarations.get(format_name) if isinstance(declarations, dict) else None
    return declared if isinstance(declared, dict) else {}


def kept_by(project: "Project", format_name: str, section: str) -> dict:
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
        if _status(directory, MANIFEST, link=True) is not None:
            return {
                "kept": {},
                "problem": "its '%s' is not a regular file of at most %d bytes" % (MANIFEST, MANIFEST_LIMIT),
            }
        return {"kept": {}}
    try:
        manifest = json.loads(data.decode("utf-8"))
        reason = _manifest_problem(manifest)
    except Exception as e:  # pylint: disable=broad-except
        # Whatever reading it raises - not UTF-8, not JSON, nested deeper than
        # the parser recurses (a RecursionError on '[[[...') - it keeps nothing,
        # and the run's own answer stands.
        return {
            "kept": {},
            "problem": "its '%s' cannot be read as a manifest: %s" % (MANIFEST, str(e) or type(e).__name__),
        }
    if reason is not None:
        return {"kept": {}, "problem": "its '%s' %s" % (MANIFEST, reason)}
    return {**manifest, "kept": {kind: list(names) for kind, names in manifest.get("kept", {}).items()}}


# The manifest's layouts this PartCAD reads: the record writer's 'VERSION'.
MANIFEST_VERSIONS = (1,)

# What an analysis's result is kept as in its record ('wrappers/record.py', RESULT),
# and the manifest's key naming it: the values the solver worked out, which PartCAD
# colours when it draws them (docs/design/export-and-render.md, 3.2).
RESULT = "result.glb"
RESULT_KEY = "result"

# How large a result may be, unless whoever asked says another ('resultMaxSize', PC_RESULT_MAX_SIZE): what
# PartCAD's reader reads by default ('cae_result.MAX_BYTES', which a test holds this to). Nothing of it is read
# here: a result is copied, a piece at a time, to the process that draws it ('result_copy', review K1).
RESULT_LIMIT = 1 << 30

# The pieces a kept file is copied in: never the whole of it in this process's memory.
COPY_PIECE = 1 << 20

# Where a run's request says how large its result may be written ('record.MAX_BYTES_KEY'), and what a manifest says of
# a result not written for its size ('record.OMITTED_KEY'): '{"bytes", "limit"}' (review K2).
RESULT_MAX_KEY = "result_max_size"
OMITTED_KEY = "result_omitted"


def _manifest_problem(manifest):
    """What makes 'manifest' no manifest a record writer wrote, or None."""
    if not isinstance(manifest, dict):
        return "is not a mapping"
    version = manifest.get("version", 1)
    if version not in MANIFEST_VERSIONS:
        return "is of layout %r, which this PartCAD does not read" % (version,)
    if manifest.get(RESULT_KEY, RESULT) != RESULT:
        return "names its result %r; a result is '%s'" % (manifest.get(RESULT_KEY), RESULT)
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

_NOFOLLOW = no_follow.NOFOLLOW
_DIRECTORY = no_follow.DIRECTORY
_NONBLOCK = no_follow.NONBLOCK
_BINARY = no_follow.BINARY
# Whether a name can be opened one part at a time, each relative to the
# directory before it, refusing a link at every step: everywhere but Windows.
_BY_DIRECTORY = no_follow.BY_DIRECTORY
_is_link = no_follow.is_link
_remove_tree_at = no_follow.remove_tree_at


# How far above a record the directory PartCAD trusts is: the state directory,
# '<state>/analyze/<record>' ('analysis_directory') or '<state>/simulate/<run>'
# ('simulation.run_directory'). The two parts below it are reached one at a
# time through no link: an implementation run in a container that has the state
# directory mounted can replace its record - or the directory of records - with
# a link to anywhere on this machine, and PartCAD would then empty, read and
# cache whatever that link points at.
_RECORD_DEPTH = 2


class NotARecord(OSError):
    """The record's directory, or the one above it, is not a directory reached through no link."""


def _identity(status) -> tuple:
    """Which file or directory 'status' is: its volume and its number on it.

    The volume in the low 32 bits of 'st_dev': Windows says a volume's serial
    number in 32 bits in one of the records Python fills 'st_dev' from and in
    64 in another, and 'lstat' and 'fstat' need not read the same one
    ('partcad_utils.feed._identity').
    """
    return (status.st_dev & 0xFFFFFFFF, status.st_ino)


class Opened(str):
    """A record's directory, opened once through no link, held for as long as the run's request lasts.

    It is the record's path - a string, so that whatever names a record goes on
    naming it, in a log or in an answer - and the directory itself: every
    function here handed one works through the descriptor it holds, never by
    the path again. An implementation that leaves a process behind can swap the
    path for a link at any moment; what was opened is the directory the run
    emptied, and what is emptied, put back from the cache, written, stored and
    read is that one, wherever the path points by then. 'still_there' says
    whether the path still names it - a run whose record was swapped is
    neither cached nor handed out.

    Where there is no 'dir_fd' (Windows) it holds no descriptor and is its path,
    checked by 'lstat': a known limit, there alone. Closed, it is refused rather
    than opened by its path.
    """

    fd: typing.Optional[int]
    replaced: bool
    closed: bool
    identity: typing.Optional[tuple]

    def __new__(cls, path, fd, replaced=False):
        self = super().__new__(cls, path)
        self.fd = fd
        self.replaced = replaced
        self.closed = False
        if fd is not None:
            self.identity = _identity(os.fstat(fd))
        else:
            try:
                self.identity = _identity(os.lstat(path))
            except OSError:
                self.identity = None
        return self

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        self.closed = True

    def still_there(self) -> bool:
        """Whether the record's path still names, through no link, the directory this opened."""
        if self.closed:
            return False
        if _BY_DIRECTORY:
            try:
                at = _open_record(str(self))
            except OSError:
                return False
            try:
                return _identity(os.fstat(at)) == self.identity
            finally:
                os.close(at)
        if not _record_is_real(str(self)):
            return False
        try:
            return _identity(os.lstat(str(self))) == self.identity
        except OSError:
            return False


def open_record(directory) -> Opened:
    """The record 'directory', made where it is missing and opened once through no link (see 'Opened').

    What is in the place of the record, or of the directory of records - a
    link, a file - is removed, never entered, and a directory made there;
    'replaced' on the answer says so, for the caller to say.
    """
    if _BY_DIRECTORY:
        at, replaced = _open_record(directory, make=True)
        return Opened(directory, at, replaced)
    return Opened(directory, None, make_record(directory))


# The records this task holds open ('opened'), by their absolute paths: what a
# run hands a sandbox by its path and writes back into is the record as it was
# opened ('held').
_open_here: contextvars.ContextVar[typing.Optional[dict]] = contextvars.ContextVar(
    "partcad_records_open_here", default=None
)


def held(path):
    """The record this task holds open at 'path' ('opened'), or None: what comes back of a run there goes through it."""
    return (_open_here.get() or {}).get(os.path.abspath(str(path)))


@contextlib.contextmanager
def opened(directory):
    """'open_record' for as long as this lasts, or until 'holding' ends where one is open: what reads the record later reads this."""
    record = open_record(directory)
    token = _open_here.set({**(_open_here.get() or {}), os.path.abspath(str(record)): record})
    try:
        yield record
    finally:
        try:
            _open_here.reset(token)
        except ValueError:
            # Closed from another context than it was opened in: forgotten there.
            _open_here.set({key: value for key, value in (_open_here.get() or {}).items() if value is not record})
        scope = _scope.get()
        if scope is not None:
            scope.append(record.close)
        else:
            record.close()


class DirectoryReplaced(OSError):
    """A directory held while code PartCAD ran wrote into it ('held_output') was something else by the time it was read."""


class HeldOutput(Opened):
    """A directory somebody named for a file to be written into - the user's output directory among them - held open.

    Opened once, through no link at its last step, before code PartCAD runs is
    handed its path, for as long as what is written into it is written and read
    back ('held_output'): what PartCAD reads of it - into its cache, among
    others - is read through what was opened, wherever the path points by then,
    and 'still_there' says whether the path still names it. It is the caller's:
    nothing here empties it, removes it, or makes anything in its place. A link
    the caller's own path goes through is theirs, and is followed once, when it
    is opened ('real').
    """

    real: str

    def __new__(cls, path, fd, real):
        self = super().__new__(cls, path, fd)
        self.real = real
        if fd is None:
            # Where there is no descriptor, of the directory the path leads to,
            # as 'still_there' asks it - not of a link of the caller's on the way.
            try:
                self.identity = _identity(os.lstat(real))
            except OSError:
                self.identity = None
        return self

    def still_there(self) -> bool:
        if self.closed:
            return False
        try:
            if _BY_DIRECTORY:
                at = os.open(self.real, os.O_RDONLY | _DIRECTORY | _NOFOLLOW)
                try:
                    return _identity(os.fstat(at)) == self.identity
                finally:
                    os.close(at)
            status = os.lstat(self.real)
        except OSError:
            return False
        return stat.S_ISDIR(status.st_mode) and _identity(status) == self.identity


@contextlib.contextmanager
def held_output(directory):
    """The directory 'directory', held while this lasts ('HeldOutput'); the one held already where one holds it.

    Made where it is missing, as a file's directory is made for it. Anything
    that holds it already - a record held open, a directory PartCAD made - is
    what is yielded, and is held no more than it was.
    """
    directory = os.path.abspath(str(directory))
    owner, _relative = holder(directory)
    if owner is not None:
        yield owner
        return
    os.makedirs(directory, exist_ok=True)
    real = os.path.realpath(directory)
    fd = os.open(real, os.O_RDONLY | _DIRECTORY | _NOFOLLOW) if _BY_DIRECTORY else None
    held_ = HeldOutput(directory, fd, real)
    token = _open_here.set({**(_open_here.get() or {}), directory: held_})
    try:
        yield held_
    finally:
        try:
            _open_here.reset(token)
        except ValueError:
            _open_here.set({key: value for key, value in (_open_here.get() or {}).items() if value is not held_})
        held_.close()


def replaced(held_, what) -> DirectoryReplaced:
    """What is raised of 'what' written into the directory 'held_' that something else took the place of."""
    # No errno: the sentence is the whole of it, as a refusal is said.
    return DirectoryReplaced(
        "'%s' was replaced while %s was written into it: nothing of it is used, and nothing of it is cached"
        % (held_, what)
    )


class Staged(Opened):
    """A directory PartCAD made for code it runs to write into, held through its descriptor from the moment it was made.

    What 'staging' answers. Like a record ('Opened') it is its path - what the
    code is handed - and the directory itself: what PartCAD reads back of it,
    copies into a record or removes, it reaches through the descriptor, never
    by the path again. Code that leaves a process behind, or one bound into a
    container with the directory's parent, can rename the directory away and
    put a link to anywhere in its place between two steps; what was written
    through that link is then simply not in the directory held, and nothing of
    where it points is read. 'still_there' says whether the path still names it.
    """

    def still_there(self) -> bool:
        """Whether the path still names, itself and no link, the directory this made and holds."""
        if self.closed:
            return False
        try:
            status = os.lstat(str(self))
        except OSError:
            return False
        return not _is_link(status) and stat.S_ISDIR(status.st_mode) and _identity(status) == self.identity


# The directories made with 'staging' that are open now, by their absolute
# paths: process-wide, because they are named apart and a write-back or a
# cache entry may be read on another thread than the one that made them.
_staged = {}
_staged_guard = threading.Lock()


def _hold_made(path) -> Staged:
    """The directory 'tempfile.mkdtemp' just made at 'path', opened through no link and held; NotARecord where it is no longer that.

    Made private and empty by this process; whatever is there by the time it is
    opened - a link, a directory of somebody else's, one with anything in it -
    is not it.
    """
    if not _BY_DIRECTORY:
        status = os.lstat(path)
        if _is_link(status) or not stat.S_ISDIR(status.st_mode) or os.listdir(path):
            raise NotARecord(errno.EEXIST, "%s, made a moment ago, was replaced before it was used" % path)
        return Staged(path, None)
    try:
        fd = os.open(path, os.O_RDONLY | _DIRECTORY | _NOFOLLOW)
    except OSError as e:
        raise NotARecord(e.errno, "%s, made a moment ago, was replaced before it was used" % path)
    status = os.fstat(fd)
    owner = getattr(os, "geteuid", lambda: status.st_uid)()
    if status.st_uid != owner or stat.S_IMODE(status.st_mode) & 0o077 or os.listdir(fd):
        os.close(fd)
        raise NotARecord(errno.EEXIST, "%s, made a moment ago, was replaced before it was used" % path)
    return Staged(path, fd)


def _empty_held(held) -> None:
    """Remove everything in the held directory 'held' through its descriptor, following no link; never by its path."""
    if held.fd is None:
        return
    at = os.dup(held.fd)
    try:
        for entry in os.listdir(at):
            try:
                no_follow.remove_at(at, entry)
            except OSError:
                pass
    finally:
        os.close(at)


def make_staging(prefix: str = "partcad-", directory=None) -> Staged:
    """A new private directory for code PartCAD runs to write into, held through its descriptor ('Staged'); 'remove_staging' ends it.

    The one way PartCAD makes a directory that a sandbox, a container or a tool
    writes into and PartCAD then reads back: read it with 'open_written' and
    'read_written', put files into it with 'create_in', copy it into a record
    with 'put_tree', and the descriptor is what is used, whatever the path
    names by then. A write-back from a sandbox that is sent files, and a cache
    entry put back, go through it too ('holder'). 'staging' is the same as a
    context.
    """
    import tempfile

    held = _hold_made(tempfile.mkdtemp(prefix=prefix, dir=directory))
    with _staged_guard:
        _staged[os.path.abspath(str(held))] = held
    return held


def move_out(held, directory, last=None) -> None:
    """Move what is in the directory held 'held' into 'directory' - a directory of PartCAD's own - through both descriptors.

    Each entry under its name, whatever is in its place removed and never
    followed; a link in 'held' is not moved. 'last', if it is there, goes
    last: the file that, once it is in place, finds the others beside it.
    Never by 'held''s path: what is moved is what is in the directory made,
    wherever its path names by then.
    """
    if not (_BY_DIRECTORY and isinstance(held, Opened) and held.fd is not None):
        if isinstance(held, Opened) and not held.still_there():
            raise NotARecord(errno.ENOENT, "%s is no longer the directory PartCAD made" % held)
        names = sorted(os.listdir(str(held)), key=lambda name: name == last)
        for name in names:
            source = os.path.join(str(held), name)
            if _is_link(os.lstat(source)):
                continue
            target = os.path.join(directory, name)
            if os.path.isdir(target) and not os.path.islink(target):
                shutil.rmtree(target, ignore_errors=True)
            os.replace(source, target)
        return
    source = os.dup(held.fd)
    target = os.open(str(directory), os.O_RDONLY | _DIRECTORY)
    try:
        for name in sorted(os.listdir(source), key=lambda name: name == last):
            try:
                status = os.stat(name, dir_fd=source, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if not (stat.S_ISREG(status.st_mode) or stat.S_ISDIR(status.st_mode)):
                continue
            try:
                there = os.stat(name, dir_fd=target, follow_symlinks=False)
            except FileNotFoundError:
                there = None
            if there is not None and (stat.S_ISDIR(there.st_mode) or _is_link(there)):
                no_follow.remove_at(target, name)
            os.replace(name, name, src_dir_fd=source, dst_dir_fd=target)
    finally:
        os.close(source)
        os.close(target)


def register(held) -> None:
    """Make 'holder' find 'held' - a directory PartCAD made and holds ('Opened') - until 'unregister': a feed's spool."""
    with _staged_guard:
        _staged[os.path.abspath(str(held))] = held


def unregister(held) -> None:
    key = os.path.abspath(str(held))
    with _staged_guard:
        if _staged.get(key) is held:
            del _staged[key]


def remove_staging(held) -> None:
    """End a directory 'make_staging' made: emptied through its descriptor, and removed while its path still names it.

    A directory swapped into its place, or a link, is left where it was found:
    what it holds is somebody else's.
    """
    if not isinstance(held, Opened):
        shutil.rmtree(str(held), ignore_errors=True)
        return
    key = os.path.abspath(str(held))
    with _staged_guard:
        if _staged.get(key) is held:
            del _staged[key]
    try:
        if held.fd is not None:
            _empty_held(held)
            if held.still_there():
                try:
                    os.rmdir(str(held))
                except OSError:
                    pass
        elif held.still_there():
            shutil.rmtree(str(held), ignore_errors=True)
    finally:
        held.close()


@contextlib.contextmanager
def staging(prefix: str = "partcad-", directory=None):
    """'make_staging' for as long as this lasts, then 'remove_staging'."""
    held = make_staging(prefix, directory=directory)
    try:
        yield held
    finally:
        remove_staging(held)


def holder(path):
    """The directory held now that 'path' is in, and its name below it: '(held, "a/b")', or '(None, None)'.

    A record held open ('opened') or a directory made with 'staging', the
    nearest one: what reads or writes back a file code PartCAD ran wrote goes
    through it rather than by the path ('open_written').
    """
    path = os.path.abspath(str(path))
    with _staged_guard:
        candidates = dict(_staged)
    candidates.update(_open_here.get() or {})
    for directory in sorted(candidates, key=len, reverse=True):
        if path == directory:
            return candidates[directory], ""
        if path.startswith(directory.rstrip(os.sep) + os.sep):
            relative = os.path.relpath(path, directory).replace(os.sep, exported_names.SEPARATOR)
            return candidates[directory], relative
    return None, None


class HeldFile(str):
    """The path of a file in a directory held now ('holder'), carrying that directory and its name below it.

    What a sandbox that is sent files is told to send back, so that what comes
    back is written through the directory held ('container_files.write_back'),
    never by the path.
    """

    held: Opened
    relative: str

    def __new__(cls, path, held, relative):
        self = super().__new__(cls, path)
        self.held = held
        self.relative = relative
        return self


def held_file(path):
    """'path' as a 'HeldFile' where it is in a directory held now, and as it is anywhere else."""
    owner, relative = holder(path)
    if owner is None or not relative or getattr(owner, "fd", None) is None:
        return path
    return HeldFile(path, owner, relative)


def create_in(directory, name):
    """A new file 'name' (one part) in the directory held 'directory', opened to write through its descriptor.

    What PartCAD itself puts into a directory it made for code it runs - a
    model to draw, a picture to finish - written into the directory made,
    never by its path: whatever is in the place of the file, a link included,
    is removed and never written through. Where nothing is held ('_BY_DIRECTORY'
    false, or a plain path), by the path, through no link at its last step.
    """
    if exported_names.problem(name, one_part=True) is not None:
        raise ValueError("%r is no name of a file" % (name,))
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY
    if _BY_DIRECTORY and isinstance(directory, Opened):
        at = _open_record(directory)
        try:
            no_follow.remove_at(at, name)
            return os.fdopen(os.open(name, flags, 0o644, dir_fd=at), "wb")
        finally:
            os.close(at)
    path = os.path.join(str(directory), name)
    try:
        status = os.lstat(path)
    except FileNotFoundError:
        status = None
    if status is not None:
        if stat.S_ISDIR(status.st_mode) and not _is_link(status):
            shutil.rmtree(path)
        else:
            os.unlink(path)
    return os.fdopen(os.open(path, flags, 0o644), "wb")


def open_written(path):
    """The file 'path' - one code PartCAD ran was to write - opened to read; None where it is not a regular file reached through no link.

    Through the directory held that it is in ('holder'), each step through no
    link: what is read is what was written into the directory PartCAD made,
    wherever its path names by then. Anywhere else, by its path with no link at
    its last step - which keeps a link left where the file should be from being
    read, and not a directory above it swapped for one: what 'staging' is for.
    """
    held, relative = holder(path)
    if held is not None:
        if not relative:
            return None
        return open_file(held, relative)
    if not _NOFOLLOW:
        # Opening a link opens what it names here (Windows): what is at the
        # name is asked first, and the file opened held to be that one.
        try:
            before = os.lstat(str(path))
        except OSError:
            return None
        if _is_link(before) or not stat.S_ISREG(before.st_mode):
            return None
        return _open_by_path(str(path), before)
    flags = os.O_RDONLY | _NOFOLLOW | _NONBLOCK | _BINARY
    try:
        handle = os.open(str(path), flags)
    except OSError:
        return None
    if not stat.S_ISREG(os.fstat(handle).st_mode):
        os.close(handle)
        return None
    return os.fdopen(handle, "rb")


def read_written(path, limit=None):
    """The bytes of 'path', read as 'open_written' opens it; None where it cannot be, or is over 'limit' (asked before reading)."""
    handle = open_written(path)
    if handle is None:
        return None
    with handle:
        if limit is not None and size_of(handle) > limit:
            return None
        data = handle.read() if limit is None else handle.read(limit + 1)
    if limit is not None and len(data) > limit:
        return None
    return data


def open_back(path):
    """The file 'path' opened to read: through the directory held that it is in ('open_written'), or as it is anywhere else.

    The 'open' of a reader handed both what code PartCAD ran wrote into a
    directory PartCAD made and a file of the user's as they keep it ('read_back'):
    an importer asking what a file is before it copies it, among them. A file in
    a directory held that is not a regular file reached through no link raises
    FileNotFoundError, as a file that is not there does. Anywhere else a link is
    followed - the user's to make - and what it reaches has to be a regular file
    too (review N14): a named pipe at the name was waited on for good, here and
    by whatever asked, where the directory held refused it at once.
    """
    if holder(path)[0] is not None:
        handle = open_written(path)
        if handle is None:
            raise FileNotFoundError(errno.ENOENT, "%s is not a regular file reached through no link" % path)
        return handle
    return _open_regular(path)


def _open_regular(path):
    """'path' opened to read in binary, following a link, refused with FileNotFoundError unless it is a regular file.

    Opened without waiting - a named pipe opened to read waits for a writer,
    forever if none comes - and asked what it is before anything is read.
    """
    nonblock = getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, os.O_RDONLY | nonblock | getattr(os, "O_BINARY", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise FileNotFoundError(errno.ENOENT, "%s is not a regular file" % path)
        if nonblock:
            # Read as any file is from here on. Only where it was opened without
            # waiting: Windows has no O_NONBLOCK, and its 'os.set_blocking' -
            # there since Python 3.12, for pipes only - raises on a file, which
            # made every file read here "not there" (CI, Windows, Python 3.15).
            os.set_blocking(fd, True)
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def read_back(path):
    """The bytes of 'path': through the directory held that it is in ('read_written'), or as it is anywhere else; None where it is not there.

    For a reader handed both what code PartCAD ran drew into a directory
    PartCAD made, and a package's own file as the user keeps it - which may be
    a link, and is theirs to make one.
    """
    if holder(path)[0] is not None:
        return read_written(path)
    try:
        with _open_regular(path) as f:
            return f.read()
    except OSError:
        return None


def is_written_file(path) -> bool:
    """Whether 'path' is a regular file reached as 'open_written' reaches it."""
    handle = open_written(path)
    if handle is None:
        return False
    handle.close()
    return True


def copy_back(path, target, elsewhere=None) -> None:
    """Copy 'path' to 'target': through the directory held that it is in ('copy_written'), or with 'elsewhere' anywhere else.

    'elsewhere' is how the caller copies a file of the user's as it is -
    'shutil.copyfile' unless it says otherwise.
    """
    if holder(path)[0] is not None:
        if not copy_written(path, target):
            raise FileNotFoundError("%s is not a regular file reached through no link" % path)
        return
    (elsewhere or shutil.copyfile)(path, target)


def copy_written(path, target) -> bool:
    """Copy the file 'path', read as 'open_written' reads it, to 'target' (a path PartCAD chose); False where there is none."""
    handle = open_written(path)
    if handle is None:
        return False
    with handle, open(target, "wb") as out:
        shutil.copyfileobj(handle, out)
    return True


def _record_parts(directory):
    """'(trusted directory, [the parts below it])' for the record 'directory'."""
    parts = []
    above = os.path.abspath(directory)
    for _ in range(_RECORD_DEPTH):
        above, part = os.path.split(above)
        parts.insert(0, part)
    return above, parts


@typing.overload
def _open_record(directory, make: typing.Literal[False] = False) -> int: ...


@typing.overload
def _open_record(directory, make: typing.Literal[True]) -> typing.Tuple[int, bool]: ...


def _open_record(directory, make=False):
    """The record 'directory' opened as a directory, each part below the trusted one reached through no link.

    'make' makes what is missing and replaces what is no directory - a link is
    removed, never entered - and answers '(descriptor, replaced)'; without it a
    part that is missing or no directory raises NotARecord. POSIX only
    ('_BY_DIRECTORY').
    """
    if isinstance(directory, Opened):
        # The directory the record was opened as, never its path again.
        if directory.closed or directory.fd is None:
            raise NotARecord(errno.EBADF, "%s is no longer held open" % directory)
        at = os.dup(directory.fd)
        return (at, False) if make else at
    above, parts = _record_parts(directory)
    if make:
        # The state directory, which is this machine's and trusted.
        os.makedirs(above, exist_ok=True)
    at = os.open(above, os.O_RDONLY | _DIRECTORY)
    replaced = False
    try:
        for part in parts:
            if make:
                try:
                    status = os.stat(part, dir_fd=at, follow_symlinks=False)
                except FileNotFoundError:
                    status = None
                if status is not None and not stat.S_ISDIR(status.st_mode):
                    os.unlink(part, dir_fd=at)
                    replaced, status = True, None
                if status is None:
                    try:
                        os.mkdir(part, 0o755, dir_fd=at)
                    except FileExistsError:
                        pass
            try:
                below = os.open(part, os.O_RDONLY | _DIRECTORY | _NOFOLLOW, dir_fd=at)
            except OSError as e:
                raise NotARecord(e.errno, "%s is not a directory reached through no link" % os.path.join(above, part))
            os.close(at)
            at = below
            above = os.path.join(above, part)
    except BaseException:
        os.close(at)
        raise
    return (at, replaced) if make else at


def _record_is_real(directory) -> bool:
    """Whether the record 'directory' and the one above it are directories, by 'lstat' (where there is no 'dir_fd')."""
    above, parts = _record_parts(directory)
    for part in parts:
        above = os.path.join(above, part)
        try:
            status = os.lstat(above)
        except OSError:
            return False
        if _is_link(status) or not stat.S_ISDIR(status.st_mode):
            return False
    return True


def make_record(directory) -> bool:
    """Make 'directory' a record's directory, empty or not; True where a link or a file was in its place and is gone.

    What is in the place of the record, or of the directory of records - a
    link, a file - is removed, never entered, and a directory made there. Said
    by the caller: the implementation replaced its record, and what it kept is
    gone with it.
    """
    if _BY_DIRECTORY:
        at, replaced = _open_record(directory, make=True)
        os.close(at)
        return replaced
    # Where there is no 'dir_fd' (Windows): by 'lstat' then by path, which a
    # process racing this one can get between - a known limit, there alone.
    replaced = False
    above, parts = _record_parts(directory)
    for part in parts:
        above = os.path.join(above, part)
        try:
            status = os.lstat(above)
        except FileNotFoundError:
            status = None
        if status is not None and (_is_link(status) or not stat.S_ISDIR(status.st_mode)):
            if stat.S_ISDIR(status.st_mode):
                os.rmdir(above)
            else:
                os.unlink(above)
            replaced, status = True, None
        if status is None:
            os.makedirs(above, exist_ok=True)
    return replaced


def _status(directory, name, link=False):
    """'name' under 'directory' as 'os.lstat' says it is, reached through no link; None where it cannot be.

    A link is no file of the record: None, unless 'link' asks for the status of
    a link at the very end - whether anything is there at all.
    """
    parts = name.split(exported_names.SEPARATOR)
    if _BY_DIRECTORY:
        try:
            at = _open_record(directory)
        except OSError:
            return None
        try:
            for index, part in enumerate(parts):
                status = os.stat(part, dir_fd=at, follow_symlinks=False)
                if _is_link(status) and not (link and index == len(parts) - 1):
                    return None
                if index < len(parts) - 1:
                    if not stat.S_ISDIR(status.st_mode):
                        return None
                    below = os.open(part, os.O_RDONLY | _DIRECTORY | _NOFOLLOW, dir_fd=at)
                    os.close(at)
                    at = below
            return status
        except OSError:
            return None
        finally:
            os.close(at)
    if not _record_is_real(directory):
        return None
    path = directory
    for index, part in enumerate(parts):
        path = os.path.join(path, part)
        try:
            status = os.lstat(path)
        except OSError:
            return None
        if _is_link(status) and not (link and index == len(parts) - 1):
            return None
        if index < len(parts) - 1 and not stat.S_ISDIR(status.st_mode):
            return None
    return status


# How long a file found at its name may go on refusing to be opened, where a
# file that another handle holds open can refuse to be (Windows), before it is
# taken for one that cannot be opened at all - and, inside 'one_wait', how long
# every file opened there may wait in all.
BUSY_SECONDS = 2.0

# What is left of the wait the files opened in this context share ('one_wait').
_shared_wait: contextvars.ContextVar[typing.Optional[list]] = contextvars.ContextVar(
    "partcad_records_shared_wait", default=None
)


@contextlib.contextmanager
def one_wait(seconds=None):
    """Every file opened by its path in here shares one wait for a file another handle holds: 'BUSY_SECONDS' in all.

    Around what opens many files in one go - a drain of a spool, a record
    stored or handed out whole. A file that will never open - read denied to
    this user, or held by a process a plugin left behind - costs the wait once,
    and each one after it is tried once: 90,000 frames ('simulation.maxFrames')
    would otherwise each have waited 'BUSY_SECONDS', and the request with them.
    Nested, the outer wait is the one shared.
    """
    if _shared_wait.get() is not None:
        yield
        return
    reset = _shared_wait.set([BUSY_SECONDS if seconds is None else seconds])
    try:
        yield
    finally:
        _shared_wait.reset(reset)


def _open_by_path(path, before):
    """The file at 'path' opened to read, held to be the one 'before' is; None where it cannot be - as through a descriptor.

    Windows refuses to open a file that another handle holds open in a mode
    that does not share it, and the rename that has just put a file at its
    name is such a handle until it is closed: a spool's frame, renamed into
    place by the producer while the drain was taking the one before it
    (CI's Windows 3.15, frame 1014 of 20001, 'Permission denied'). Windows
    says that as it says a file this user may not read, so a refusal is
    asked again while what is left of the wait lasts ('BUSY_SECONDS', or what
    'one_wait' shares) and the request it is for is not cancelled. Anything
    else that stops the open - the file gone since its name was looked at
    among them - is None, as it is where the file is opened through a
    descriptor.

    Opening a link there opens what it names, so the file opened is held to be
    the one 'lstat' found at the name ('before'), by what its own handle says
    it is ('_identity'): a link put at the name in between, and the file put
    back after, is no way past it.
    """
    shared = _shared_wait.get()
    left = shared if shared is not None else [BUSY_SECONDS]
    scope = interruption.current()
    pause = 0.001
    while True:
        try:
            handle = open(path, "rb")
            break
        except PermissionError:
            if left[0] <= 0 or (scope is not None and scope.interrupted):
                return None
            started = time.monotonic()
            time.sleep(min(pause, left[0]))
            left[0] -= time.monotonic() - started
            pause = min(pause * 2, 0.05)
        except OSError:
            return None
    try:
        opened = os.fstat(handle.fileno())
        same = stat.S_ISREG(opened.st_mode) and _identity(opened) == _identity(before)
    except BaseException:
        handle.close()
        raise
    if not same:
        handle.close()
        return None
    return handle


def _open_below(directory, parts):
    """The regular file 'parts' below the record 'directory', opened through no link at any step; None where it cannot be."""
    if any(part in ("", ".", "..") or "/" in part or "\\" in part for part in parts):
        return None
    if not _BY_DIRECTORY:
        # Where there is no 'dir_fd' (Windows): each directory on the way by
        # 'lstat' and then by path - the known limit, there alone: a process
        # racing this one can get between the two - and the file itself held
        # to the one 'lstat' found ('_open_by_path').
        status = _status(directory, exported_names.SEPARATOR.join(parts))
        if status is None or not stat.S_ISREG(status.st_mode):
            return None
        return _open_by_path(os.path.join(directory, *parts), status)
    try:
        at = _open_record(directory)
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


def open_kept(directory, name):
    """'name' under the record 'directory', opened to read, or None where it is not a regular file reached through no link.

    Everything PartCAD reads in a record once its implementation has run is
    read this way: what is there was put there by code PartCAD does not trust,
    and a link left in a record that a container had mounted points, on this
    machine, wherever it was made to - a link that dangles inside the
    container is a path out here. So no link is followed at any step - the
    record's own directory and the one above it included ('_open_record') -
    and only a regular file is opened: a named pipe opened to read would block
    the daemon for every client until something wrote to it.
    """
    if exported_names.problem(name) is not None:
        return None
    return _open_below(directory, name.split(exported_names.SEPARATOR))


def open_file(directory, relative):
    """A regular file of the record 'directory' by its '/'-separated name, through no link; None where it is not one.

    Of any name a file of it has - 'open_kept' is for the names a manifest
    gives, held to the export's rule - for what stores the record whole
    ('cache_artifacts').
    """
    return _open_below(directory, relative.split(exported_names.SEPARATOR))


def size_of(handle) -> int:
    """How many bytes the file 'handle' holds, as the file system says - before any of it is read."""
    return os.fstat(handle.fileno()).st_size


def read_kept(directory, name, limit=None):
    """The bytes of 'name' in the record 'directory', read as 'open_kept' opens it; None where it cannot be, or is over 'limit'.

    The size is asked of the file system before anything is read: a file over
    'limit' is not read at all.
    """
    handle = open_kept(directory, name)
    if handle is None:
        return None
    with handle:
        if limit is not None and size_of(handle) > limit:
            return None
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
    link where it goes - or in the place of the record itself - and copying
    through it would write onto a file of this machine's that a container saw
    as a dangling name. A link is removed, never followed, and the file is
    created anew.
    """
    if exported_names.problem(name, one_part=True) is not None:
        raise ValueError("%r is no name of a file in a record" % (name,))
    if _BY_DIRECTORY:
        at = _open_record(directory)
        try:
            _put_file_at(at, name, source)
        finally:
            os.close(at)
        return
    if not _record_is_real(directory):
        raise NotARecord("%s is not a directory reached through no link" % directory)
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
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY, 0o644)
    with os.fdopen(handle, "wb") as target, open(source, "rb") as origin:
        shutil.copyfileobj(origin, target)


def _put_file_at(at, name, source) -> None:
    """Copy the file 'source' as 'name' (one part) below the directory descriptor 'at', whatever is there removed, never followed."""
    no_follow.remove_at(at, name)
    handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY, 0o644, dir_fd=at)
    with os.fdopen(handle, "wb") as target, open(source, "rb") as origin:
        shutil.copyfileobj(origin, target)


def put_tree(directory, source) -> None:
    """Copy every directory and regular file below 'source' into the record 'directory', through no link at any step.

    What PartCAD itself writes into a record before an implementation runs -
    the scene a simulation is handed - written the way 'put' writes the model:
    into the directory the record was opened as ('Opened'), wherever its path
    names by then, with a link or a file in the way removed and never followed.
    'source' is a directory PartCAD made for itself to write into, outside every
    record (an exporter's own cache restores by path, and a path into a record
    is a path a process left behind can swap); a link in it is passed over.
    Made with 'staging', it is read through what that holds, never by its path:
    what was written through its path after it was swapped is not copied.
    """
    if _BY_DIRECTORY:
        at = _open_record(directory)
        try:
            if isinstance(source, Opened):
                _put_held_tree_at(at, _open_record(source))
            else:
                _put_tree_at(at, source)
        finally:
            os.close(at)
        return
    if isinstance(source, Opened) and not source.still_there():
        raise NotARecord(errno.ENOENT, "%s is no longer the directory PartCAD made" % source)
    # Where there is no 'dir_fd' (Windows): by 'lstat' then by path - the known limit.
    if not _record_is_real(directory):
        raise NotARecord("%s is not a directory reached through no link" % directory)
    for root, dirs, names in os.walk(source):
        dirs[:] = [d for d in dirs if not _is_link(os.lstat(os.path.join(root, d)))]
        target = os.path.join(directory, os.path.relpath(root, source))
        os.makedirs(target, exist_ok=True)
        for name in names:
            origin = os.path.join(root, name)
            if stat.S_ISREG(os.lstat(origin).st_mode):
                shutil.copyfile(origin, os.path.join(target, name), follow_symlinks=False)


def _put_tree_at(at, source) -> None:
    """'put_tree' below the directory descriptor 'at' (not closed here)."""
    for entry in sorted(os.listdir(source)):
        origin = os.path.join(source, entry)
        status = os.lstat(origin)
        if stat.S_ISDIR(status.st_mode):
            try:
                existing = os.stat(entry, dir_fd=at, follow_symlinks=False)
            except FileNotFoundError:
                existing = None
            if existing is not None and not stat.S_ISDIR(existing.st_mode):
                no_follow.remove_at(at, entry)
                existing = None
            if existing is None:
                os.mkdir(entry, 0o755, dir_fd=at)
            below = no_follow.open_directory_at(at, entry)
            try:
                _put_tree_at(below, origin)
            finally:
                os.close(below)
        elif stat.S_ISREG(status.st_mode):
            _put_file_at(at, entry, origin)


def _put_held_tree_at(at, source) -> None:
    """'put_tree' below the directory descriptor 'at' (not closed here) from the directory descriptor 'source' (closed here)."""
    try:
        for entry in sorted(os.listdir(source)):
            try:
                status = os.stat(entry, dir_fd=source, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISDIR(status.st_mode):
                try:
                    below_source = no_follow.open_directory_at(source, entry)
                except OSError:
                    continue
                try:
                    existing = os.stat(entry, dir_fd=at, follow_symlinks=False)
                except FileNotFoundError:
                    existing = None
                if existing is not None and not stat.S_ISDIR(existing.st_mode):
                    no_follow.remove_at(at, entry)
                    existing = None
                if existing is None:
                    os.mkdir(entry, 0o755, dir_fd=at)
                below = no_follow.open_directory_at(at, entry)
                try:
                    _put_held_tree_at(below, below_source)
                finally:
                    os.close(below)
            elif stat.S_ISREG(status.st_mode):
                try:
                    handle = os.open(entry, os.O_RDONLY | _NOFOLLOW | _NONBLOCK | _BINARY, dir_fd=source)
                except OSError:
                    continue
                if not stat.S_ISREG(os.fstat(handle).st_mode):
                    os.close(handle)
                    continue
                with os.fdopen(handle, "rb") as origin:
                    no_follow.remove_at(at, entry)
                    target = os.open(
                        entry, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY, 0o644, dir_fd=at
                    )
                    with os.fdopen(target, "wb") as out:
                        shutil.copyfileobj(origin, out)
    finally:
        os.close(source)


def regular_files(directory) -> list:
    """Every regular file of the record 'directory', '/'-separated and sorted, reached through no link: what storing it whole stores."""
    found = []
    if _BY_DIRECTORY:
        try:
            at = _open_record(directory)
        except OSError:
            return found
        _files_at(at, "", found)
        return sorted(found)
    if not _record_is_real(directory):
        return found
    for root, dirs, names in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(root, d)))
        for name in sorted(names):
            path = os.path.join(root, name)
            if os.path.isfile(path) and not os.path.islink(path):
                found.append(os.path.relpath(path, directory).replace(os.sep, "/"))
    return sorted(found)


def holds_any(directory, relative, needles) -> bool:
    """Whether the regular file 'relative' of the record 'directory' holds any of 'needles' (bytes).

    Read a piece at a time through no link ('open_file'), each piece searched
    with the end of the one before, so that one split across two is found: never
    the whole of a file in this process's memory, which is the daemon's.
    """
    needles = [needle for needle in needles if needle]
    if not needles:
        return False
    handle = open_file(directory, relative)
    if handle is None:
        return False
    overlap = max(len(needle) for needle in needles) - 1
    tail = b""
    with handle:
        for piece in iter(lambda: handle.read(COPY_PIECE), b""):
            window = tail + piece
            if any(needle in window for needle in needles):
                return True
            tail = window[-overlap:] if overlap else b""
    return False


def withhold(directory, secrets) -> list:
    """Take out of the record 'directory' every file that holds one of 'secrets', and answer what was taken out.

    A credential an implementation is handed is kept out of what is logged and
    remembered (see 'partcad.implementation_parameters'), and a record is
    remembered - cached whole, and handed out by an export. So before it is,
    each of its files is searched for each credential's bytes (as UTF-8): a
    kept file or directory that holds one is removed with its name from the
    manifest, whole, since what it was is no longer what the solver wrote; any
    other file that does - the model, the result - is removed itself, and its
    name is the caller's to say. A manifest that holds one is removed, and the
    record then keeps nothing. Answered as the names taken out, in the
    record's order, each once.
    """
    needles = sorted({str(secret).encode("utf-8") for secret in secrets if secret not in (None, "")}, key=len)
    if not needles:
        return []
    holding = [relative for relative in regular_files(directory) if holds_any(directory, relative, needles)]
    if not holding:
        return []
    manifest = read(directory)
    named = [name for names in manifest.get("kept", {}).values() for name in names]
    taken = []
    for relative in holding:
        entry = next((name for name in named if relative == name or relative.startswith(name + "/")), relative)
        if entry not in taken:
            taken.append(entry)
    for name in taken:
        _remove_from_record(directory, name)
    if MANIFEST in taken or manifest.get("problem") or _status(directory, MANIFEST) is None:
        return taken
    kept = {}
    for kind, names in manifest.get("kept", {}).items():
        left = [name for name in names if name not in taken]
        if left:
            kept[kind] = left
    rewritten = {**manifest, "kept": kept}
    if RESULT in taken:
        rewritten.pop(RESULT_KEY, None)
    with create_in(directory, MANIFEST) as out:
        out.write(json.dumps(rewritten, indent=2, sort_keys=True).encode("utf-8"))
    return taken


def _remove_from_record(directory, name) -> None:
    """Remove 'name' ('/'-separated) - a file or a directory, whole - from the record 'directory', through no link."""
    parts = name.split(exported_names.SEPARATOR)
    if _BY_DIRECTORY:
        at = _open_record(directory)
        try:
            for part in parts[:-1]:
                below = os.open(part, os.O_RDONLY | _DIRECTORY | _NOFOLLOW, dir_fd=at)
                os.close(at)
                at = below
            no_follow.remove_at(at, parts[-1])
        finally:
            os.close(at)
        return
    if not _record_is_real(directory):
        raise NotARecord("%s is not a directory reached through no link" % directory)
    path = str(directory)
    for part in parts[:-1]:
        path = os.path.join(path, part)
        status = os.lstat(path)
        if _is_link(status) or not stat.S_ISDIR(status.st_mode):
            raise NotARecord("%s is not a directory reached through no link" % path)
    path = os.path.join(path, parts[-1])
    try:
        status = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(status.st_mode) and not _is_link(status):
        shutil.rmtree(path)
    else:
        os.unlink(path)


def _files_at(at, prefix, found):
    """Into 'found': the regular files below the directory descriptor 'at' (which this closes), through no link."""
    try:
        for entry in os.listdir(at):
            try:
                status = os.stat(entry, dir_fd=at, follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(status.st_mode):
                try:
                    below = os.open(entry, os.O_RDONLY | _DIRECTORY | _NOFOLLOW, dir_fd=at)
                except OSError:
                    continue
                _files_at(below, prefix + entry + "/", found)
            elif stat.S_ISREG(status.st_mode):
                found.append(prefix + entry)
    finally:
        os.close(at)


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
            _walk_kept(directory, name, files, problems)
            kept.append(Kept(name, True, files))
        else:
            problems.append("'%s' is not a regular file or a directory" % name)
    return kept, problems


def _walk_kept(directory, name, files, problems):
    """Into 'files': what the directory 'name' kept in the record 'directory' holds, reached through no link at any step."""
    if not _BY_DIRECTORY:
        _walk(os.path.join(directory, *name.split("/")), "", files, problems, name)
        return
    try:
        at = _open_record(directory)
        for part in name.split(exported_names.SEPARATOR):
            below = os.open(part, os.O_RDONLY | _DIRECTORY | _NOFOLLOW, dir_fd=at)
            os.close(at)
            at = below
    except OSError as e:
        problems.append("'%s' cannot be read: %s" % (name, e.strerror or e))
        return
    _walk(at, "", files, problems, name)


def _walk(where, prefix, files, problems, top):
    """Into 'files': the regular files below 'where' - a path, or a directory descriptor this closes - through no link."""
    try:
        found = sorted(os.scandir(where), key=lambda entry: entry.name)
    except OSError as e:
        problems.append("'%s' cannot be read: %s" % (top, e.strerror or e))
        if isinstance(where, int):
            os.close(where)
        return
    try:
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
                if isinstance(where, int):
                    try:
                        below = os.open(entry.name, os.O_RDONLY | _DIRECTORY | _NOFOLLOW, dir_fd=where)
                    except OSError:
                        problems.append("'%s/%s' cannot be read" % (top, name))
                        continue
                    _walk(below, name + exported_names.SEPARATOR, files, problems, top)
                else:
                    _walk(entry.path, name + exported_names.SEPARATOR, files, problems, top)
            elif stat.S_ISREG(status.st_mode):
                files.append(name)
            else:
                problems.append("'%s/%s' is not a regular file" % (top, name))
    finally:
        if isinstance(where, int):
            os.close(where)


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
    """What is said of a declared type this run has nothing of to hand out, which fails the export of it.

    Not a failure of the run, whose verdict is its own, but of the command: it
    wrote nothing of what it was asked for, so the run is named under 'failed'
    and the command exits non-zero after writing what the other runs kept.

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


def analysis_directory(
    ctx: "Context", object_name: str, analysis: str, scenario, implementation: str, where: str = ""
) -> str:
    """Where one analysis run's record goes: stable per object, analysis, scenario and implementation.

    A run takes it with 'own', which gives it another while a run before it is
    still being read. What the run was asked with is not in the name: that would
    not tell two runs of one question apart, and would leave a record behind for
    every value ever tried.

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
    os.makedirs(os.path.dirname(os.path.dirname(directory)), exist_ok=True)
    # Not the record itself: the caller empties it through no link, and says
    # so where a link or a file was in its place ('empty').
    return directory


def empty(directory) -> bool:
    """Make 'directory' an empty record: what it holds is one run's record and nothing else's.

    True where something other than a directory - a link, which is removed and
    never entered - was in the place of the record or of the directory of
    records ('make_record'): the caller says so. A link in it is removed, never
    followed. What cannot be removed is an error, a directory's content as much
    as a file: what is left would be handed out as the next run's.
    """
    if _BY_DIRECTORY:
        at, replaced = _open_record(directory, make=True)
        try:
            for name in os.listdir(at):
                try:
                    status = os.stat(name, dir_fd=at, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if stat.S_ISDIR(status.st_mode):
                    _remove_tree_at(at, name)
                else:
                    try:
                        os.unlink(name, dir_fd=at)
                    except FileNotFoundError:
                        pass
        finally:
            os.close(at)
        return replaced
    replaced = make_record(directory)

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
            if sys.version_info >= (3, 12):
                shutil.rmtree(path, onexc=gone_already)
            else:
                shutil.rmtree(path, onerror=gone_already)
        else:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
    return replaced


# --- A record in use -----------------------------------------------------------------
#
# 'pc system prune' removes records, and a run is using one from the moment it
# empties it until whoever asked for it has read it - an export reads its files
# after the run returns. So a run holds its record ('hold'): a lock on a file
# beside it, '<record>.lock' in the directory of records, shared by every run
# that holds it, which prune asks for exclusively and without waiting
# ('removed_unless_in_use') - a record held is left, and said. One process holds
# a record once however many of its runs do, so that the lock is the process's
# whichever platform it is on: Windows locks a file exclusively or not at all.
#
# A hold keeps a record from being removed, and not from another run of the same
# scenario emptying it for itself. A run whose record is its own takes one that
# nobody holds instead ('own'), and locks it exclusively.

LOCK_SUFFIX = ".lock"
_held = {}
_held_guard = threading.Lock()
# The holds that outlive the 'with' that took them, until 'holding' ends: a run
# returns, and its record is read afterwards. A context variable of the request
# that sets it, so that one request's holds are not another's.
_scope: contextvars.ContextVar[typing.Optional["_Scope"]] = contextvars.ContextVar(
    "partcad_records_holding", default=None
)
# How long a run waits on Windows for another process's hold before going on
# without one, which locks only exclusively.
_WINDOWS_WAIT = 30.0
# How many new places a run tries to lock before it takes it that nothing can be
# locked here ('_acquire_own').
_NEW_PLACES = 5
# What such a place is called after the record it is beside: a hyphen and this.
_BESIDE = re.compile(r"[0-9a-f]{16}")


class _Scope(list):
    """What is to be done once 'holding' ends, in order, and whether its caller says where the records are ('told')."""

    told = False


def lock_name(directory) -> str:
    """The name, in the directory of records, of the file whose lock says 'directory' is in use."""
    return os.path.basename(os.path.abspath(directory)) + LOCK_SUFFIX


def _open_parent(directory, make) -> int:
    """The directory of records above 'directory', opened through no link; made, and a link in its place removed, where 'make' says."""
    above, parts = _record_parts(directory)
    if make:
        os.makedirs(above, exist_ok=True)
    at = os.open(above, os.O_RDONLY | _DIRECTORY)
    try:
        for attempt in range(3):
            if make:
                try:
                    status = os.stat(parts[0], dir_fd=at, follow_symlinks=False)
                except FileNotFoundError:
                    status = None
                if status is not None and not stat.S_ISDIR(status.st_mode):
                    os.unlink(parts[0], dir_fd=at)
                    status = None
                if status is None:
                    try:
                        os.mkdir(parts[0], 0o755, dir_fd=at)
                    except FileExistsError:
                        pass
            try:
                return no_follow.open_directory_at(at, parts[0])
            except FileNotFoundError:
                # A prune removed it, empty, between making and opening it.
                if not make or attempt == 2:
                    raise
        raise AssertionError("unreachable: the last attempt returns or raises")
    finally:
        os.close(at)


def _try_lock(handle, exclusive, wait) -> bool:
    """Lock the open file 'handle': True where it is locked, False where another process holds it."""
    if os.name == "nt":
        import msvcrt

        deadline = time.monotonic() + (_WINDOWS_WAIT if wait else 0)
        while True:
            try:
                os.lseek(handle, 0, os.SEEK_SET)
                msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                if time.monotonic() >= deadline:
                    return False
                time.sleep(0.1)
    import fcntl

    try:
        fcntl.flock(handle, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | (0 if wait else fcntl.LOCK_NB))
        return True
    except BlockingIOError:
        return False


def _unlock(handle) -> None:
    if os.name == "nt":
        import msvcrt

        try:
            os.lseek(handle, 0, os.SEEK_SET)
            msvcrt.locking(handle, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return
    import fcntl

    fcntl.flock(handle, fcntl.LOCK_UN)


def _open_lock(directory, make):
    """'(directory of records, lock file)', both opened through no link; the lock file made where 'make' says."""
    name = lock_name(directory)
    flags = os.O_RDWR | _NOFOLLOW | _BINARY | (os.O_CREAT if make else 0)
    if _BY_DIRECTORY:
        parent = _open_parent(directory, make)
        try:
            # PartCAD's own directory: whatever is at the lock's name and is not
            # a regular file - a link, a directory, a pipe - is removed and the
            # lock made anew, never followed. Left there, it failed every later
            # run of the record and every prune of it.
            try:
                status = os.stat(name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                status = None
            if status is not None and not stat.S_ISREG(status.st_mode):
                if stat.S_ISDIR(status.st_mode):
                    _remove_tree_at(parent, name)
                else:
                    os.unlink(name, dir_fd=parent)
            return parent, os.open(name, flags, 0o644, dir_fd=parent)
        except BaseException:
            os.close(parent)
            raise
    # By 'lstat' then by path where there is no 'dir_fd' (Windows): a known limit.
    path = os.path.join(os.path.dirname(os.path.abspath(directory)), name)
    if make:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        status = os.lstat(path)
    except FileNotFoundError:
        status = None
    if status is not None and not stat.S_ISREG(status.st_mode):
        if stat.S_ISDIR(status.st_mode) and not _is_link(status):
            shutil.rmtree(path)
        else:
            os.unlink(path)
    return None, os.open(path, flags, 0o644)


def _same_file(parent, directory, handle) -> bool:
    """Whether the lock file 'handle' is still the one its name names: prune removes a lock file it holds."""
    if parent is None:
        return True
    try:
        named = os.stat(lock_name(directory), dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return False
    held = os.fstat(handle)
    return (named.st_dev, named.st_ino) == (held.st_dev, held.st_ino)


def _acquire(directory) -> None:
    key = os.path.abspath(directory)
    with _held_guard:
        if key in _held:
            _held[key][1] += 1
            return
        while True:
            parent, handle = _open_lock(directory, make=True)
            try:
                # Waits only while a prune removes this record, which is quick.
                locked = _try_lock(handle, exclusive=False, wait=True)
                # A lock file prune removed while this waited is no lock on
                # anything: asked again, of the file now named so.
                if locked and not _same_file(parent, directory, handle):
                    _unlock(handle)
                    os.close(handle)
                    continue
            finally:
                if parent is not None:
                    os.close(parent)
            break
        _held[key] = [handle if locked else None, 1]
        if not locked:
            os.close(handle)


def _acquire_alone(directory) -> bool:
    """Hold 'directory' where nobody does, in this process or another, and keep others from it: whether it is held so.

    Never waited for: whoever holds it may go on reading it for long, or be this
    request itself.
    """
    key = os.path.abspath(directory)
    with _held_guard:
        while key not in _held:
            parent, handle = _open_lock(directory, make=True)
            locked = named = False
            try:
                locked = _try_lock(handle, exclusive=True, wait=False)
                # A lock file a prune removed meanwhile is asked for again, as in '_acquire'.
                named = locked and _same_file(parent, directory, handle)
            finally:
                if parent is not None:
                    os.close(parent)
                if not named:
                    if locked:
                        _unlock(handle)
                    os.close(handle)
            if named:
                _held[key] = [handle, 1]
                return True
            if not locked:
                return False
    return False


def _acquire_own(directory) -> str:
    """Hold 'directory' alone, or where somebody has it a place beside it with a name nobody else has: which one."""
    if _acquire_alone(directory):
        return directory
    tried = []
    for _ in range(_NEW_PLACES):
        # A prune locks each place it lists, to see whether a run holds it, and
        # can have a new one for that moment. It lists them once: not the next.
        beside = "%s-%s" % (directory, os.urandom(8).hex())
        if _acquire_alone(beside):
            return beside
        tried.append(beside)
    # Not one of several nobody has asked for before: there are no locks to be
    # had here (Windows, on a share without them). The run shares the record, as
    # every run did, rather than not run at all.
    for beside in tried:
        try:
            os.unlink(os.path.join(os.path.dirname(os.path.abspath(beside)), lock_name(beside)))
        except OSError:
            pass
    _acquire(directory)
    return directory


def _remove_read_beside(directory) -> None:
    """Remove the places beside 'directory' that nobody holds: what a run was given there and its caller told of, or a dead run left."""
    path = os.path.abspath(directory)
    above, name = os.path.split(path)
    try:
        entries = os.listdir(above)
    except OSError:
        return
    for entry in sorted({e[: -len(LOCK_SUFFIX)] if e.endswith(LOCK_SUFFIX) else e for e in entries}):
        if not entry.startswith(name + "-") or not _BESIDE.fullmatch(entry[len(name) + 1 :]):
            continue
        beside = os.path.join(above, entry)
        if beside in _held:
            continue
        try:
            removed_unless_in_use(beside)
        except OSError:
            # Left for the next run, or for 'pc system prune'.
            pass


def _release(directory) -> None:
    key = os.path.abspath(directory)
    with _held_guard:
        held = _held.get(key)
        if held is None:
            return
        held[1] -= 1
        if held[1] > 0:
            return
        del _held[key]
        if held[0] is not None:
            _unlock(held[0])
            os.close(held[0])


def _once_read(end) -> None:
    """Do 'end' once whoever asked for the run has read its record: when 'holding' ends, or now where none is open."""
    scope = _scope.get()
    if scope is not None:
        scope.append(end)
    else:
        end()


@contextlib.contextmanager
def hold(directory):
    """Hold the record 'directory' in use - prune leaves it - while this lasts, or until 'holding' ends where one is open.

    Others may hold it too, and nothing keeps one of them from emptying it: a
    run that empties its record takes one of its own ('own').
    """
    _acquire(directory)
    try:
        yield directory
    finally:
        _once_read(lambda: _release(directory))


@contextlib.contextmanager
def own(directory):
    """Hold a record nobody else holds, for as long as 'hold' would, and yield which: 'directory', or one beside it.

    'directory' is where the record goes, so that a run replaces the one before
    it. But while another run of the same scenario has it - in another process,
    or earlier in this request, on other parameters or on the same - emptying it
    would take that run's files from whoever is reading them, and hand out this
    one's in their place. So this run has another, which is removed once it has
    been read: no later run would look for it there. Where its caller says where
    it is ('holding', 'told'), it is removed by the next run instead, as what is
    in 'directory' is.
    """
    _remove_read_beside(directory)
    place = _acquire_own(directory)
    scope = _scope.get()
    told = scope is not None and scope.told

    def end():
        _release(place)
        if place != directory and not told:
            try:
                removed_unless_in_use(place)
            except OSError:
                # Left for 'pc system prune', or for the next run that needs it.
                pass

    try:
        yield place
    finally:
        _once_read(end)


@contextlib.contextmanager
def holding(told: bool = False):
    """Keep every record held within this held until it ends: a run's, while whoever asked for it reads it.

    'told' is for a caller that says where the records are, to somebody who looks
    there after it has ended: each is left there until the next run of the same
    scenario, wherever the run was given its place ('own').
    """
    scope = _Scope()
    scope.told = told
    token = _scope.set(scope)
    try:
        yield
    finally:
        _scope.reset(token)
        # What each run left to end with it: its hold, and its opened record.
        for end in scope:
            end()


def removed_unless_in_use(directory) -> bool:
    """Remove the record 'directory' and its lock file unless a run holds it: whether it was removed.

    The lock is asked for exclusively and without waiting, and held while the
    record goes, so that a run starting meanwhile waits for it to be gone and
    then makes it anew. A record nobody made a lock file for - one from before
    there were any - is nobody's.
    """
    parent, handle = _open_lock(directory, make=True)
    removed = False
    try:
        if not _try_lock(handle, exclusive=True, wait=False):
            return False
        try:
            name = os.path.basename(os.path.abspath(directory))
            if parent is not None:
                no_follow.remove_at(parent, name)
                # Removed while held: a run that opened it meanwhile finds it is
                # no longer the file of that name, and asks again ('_acquire').
                os.unlink(lock_name(directory), dir_fd=parent)
            else:
                path = os.path.abspath(directory)
                status = os.lstat(path) if os.path.lexists(path) else None
                if status is not None and stat.S_ISDIR(status.st_mode) and not _is_link(status):
                    shutil.rmtree(path)
                elif status is not None:
                    os.unlink(path)
            removed = True
        finally:
            _unlock(handle)
        return True
    finally:
        os.close(handle)
        if parent is not None:
            os.close(parent)
        elif removed:
            # Where there is no 'dir_fd' (Windows) the lock file can only go
            # once it is closed. A run that has opened it since keeps it:
            # Windows refuses to delete a file another process has open. Left
            # behind, it kept the directory of records from ever being empty:
            # 'pc system prune' said it removed the record and left 'analyze/'
            # behind (CI's Windows 3.15).
            try:
                os.unlink(os.path.join(os.path.dirname(os.path.abspath(directory)), lock_name(directory)))
            except OSError:
                pass


def remove_empty_records_directory(path) -> None:
    """Remove the directory of records 'path' where nothing is left in it: a run making a record meanwhile wins."""
    try:
        os.rmdir(path)
    except OSError:
        pass


def size_said(size) -> str:
    """'size' bytes as a sentence says them, in the unit that keeps them short and true: '512 bytes', '7.6 KB', '60.0 MB'.

    The one way PartCAD says a size (review N9: a limit of 512 KB was said as '0 MB').
    """
    size = int(size)
    if size < 1024:
        return "%d bytes" % size
    for shift, unit in ((30, "GB"), (20, "MB"), (10, "KB")):
        if size >= 1 << shift:
            return "%.1f %s" % (size / (1 << shift), unit)
    raise AssertionError("unreachable: %d bytes is at least a KB" % size)


def sizes_said(larger, limit) -> tuple:
    """A size and the limit it is past, as a sentence says them: never the same words for two different sizes.

    Each in the unit that keeps it short ('size_said'), with as many more
    digits as tell them apart - '1.04 MB, more than the 1.00 MB', not '1.0 MB,
    more than the 1.0 MB' - and in bytes where nothing shorter does. A size
    that is not a number is 'larger', a limit that is not one 'most'.
    """
    whole = isinstance(larger, int) and not isinstance(larger, bool)
    bounded = isinstance(limit, int) and not isinstance(limit, bool)
    if not (whole and bounded):
        return (size_said(larger) if whole else "larger"), (size_said(limit) if bounded else "most")
    said = size_said(larger), size_said(limit)
    digits = 1
    while said[0] == said[1] and digits < 6:
        digits += 1
        said = tuple(_size_in(value, max(larger, limit), digits) for value in (larger, limit))
    if said[0] == said[1]:
        said = "%d bytes" % larger, "%d bytes" % limit
    return said


def _size_in(size, scale, digits) -> str:
    """'size' in the unit 'size_said' says 'scale' in, to 'digits' places."""
    if scale < 1024:
        return "%d bytes" % size
    for shift, unit in ((30, "GB"), (20, "MB"), (10, "KB")):
        if scale >= 1 << shift:
            return "%.*f %s" % (digits, size / (1 << shift), unit)
    raise AssertionError("unreachable: a scale of %d bytes is at least a KB" % scale)


def result_copy(record, directory, manifest=None, limit=None):
    """Copy the result a record holds ('RESULT') into the directory held 'directory': '(path, None)', or '(None, why)'.

    What a result is drawn from: it is read only by the process that draws it
    (review K1), so here it is copied, a piece at a time, and never read into
    this process's memory - the daemon's. '(None, None)' for a record whose
    manifest names no result - a solver that wrote a coloured model only, one
    from before results. A reason, for the caller to say once, for one whose
    manifest is no manifest (a result named '../../etc/passwd' among what it
    says), and for a result that is not a regular file reached through no link
    - a link, a named pipe, a directory left at its name - or is larger than
    'limit' (RESULT_LIMIT unless said), which is not copied.
    """
    limit = limit or RESULT_LIMIT
    manifest = read(record) if manifest is None else manifest
    if manifest.get("problem"):
        return None, "its record's %s" % manifest["problem"].removeprefix("its ")
    omitted = manifest.get(OMITTED_KEY)
    if manifest.get(RESULT_KEY) != RESULT and isinstance(omitted, dict):
        # Not written for its size (review K2): nothing to read, and why.
        size, most = omitted.get("bytes"), omitted.get("limit")
        size_text, most_text = sizes_said(size, most)
        return None, (
            "its result was %s, more than the %s a result may be - the 'resultMaxSize' setting "
            "(PC_RESULT_MAX_SIZE) says how much - so it was not kept" % (size_text, most_text)
        )
    if manifest.get(RESULT_KEY) != RESULT:
        return None, None
    handle = open_kept(record, RESULT)
    if handle is None:
        return None, "its '%s' is not a regular file reached through no link: nothing there is read" % RESULT
    with handle:
        size = size_of(handle)
        if size > limit:
            return None, (
                "its '%s' is %s, more than the %s a result may be - the 'resultMaxSize' setting "
                "(PC_RESULT_MAX_SIZE) says how much: it is not read" % ((RESULT,) + sizes_said(size, limit))
            )
        copied = 0
        with create_in(directory, RESULT) as out:
            for block in iter(lambda: handle.read(COPY_PIECE), b""):
                copied += len(block)
                if copied > limit:
                    break
                out.write(block)
    if copied > limit:
        return None, "its '%s' grew past the %s a result may be as it was read" % (RESULT, size_said(limit))
    return os.path.join(directory, RESULT), None
