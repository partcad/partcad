#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The qualification receipt: what `pc qual test` found, written into the package it found it in.

Every qualification run leaves a receipt in each package of the workspace it
qualified something of -- `pc qual test` (the daemon's 'qual.run'), the IDE's
Qualification tabs ('qual.report' with 'verify'), `pc qual test --simulation`
and the Simulation tab ('qual.simulate'), and the Requirements tab
('requirements.check' with 'verify') -- named 'partcad-qual.yaml' unless the
package says otherwise:

    qual:
      receipt: qualification.yaml     # or 'false', to write none

It is a pretty-printed record of every object the run asked anything of, and
of what it asked:

    package: //examples/bracket
    hash: 4b9e...                     # the package's own declaration
    verdict: failed
    objects:
      bracket:
        kind: part
        hash: 9f2c...
        dependencies:
          //pub/std/metric/m3:nut: 41ab...
        verdict: failed
        tests:
          cad: passed
          manufacturability: failed
          tolerance-edges: not-applicable
        simulations:
          stands-up: passed

**What a hash is.** An object's hash is what the object *is*, and nothing about
where or when it was looked at: its declaration as 'pc copy' writes it
('partcad.serialize': rendered, normalized, defaults left out), less what people
say about it ('UNREAD_KEYS'); the files it is built from, each by the id git
gives its content, read through the repository's filters so that a checkout
with CRLF line ends is no change ('partcad.changes'), and a symbolic link by
its target and what that holds; and the hashes of what it
uses, as its 'dependencies' list them. So it is the same on every machine that
has the same files, a verdict written on one is read on another as the verdict
for the same thing, and an object changes its hash when anything it is made of
does -- the part an assembly places, the sketch a part is extruded from -- since
that dependency's hash is folded into it.

What an object *uses* is what its cache key took in as it was prepared
('Shape.made_from': an alias's source, an extrusion's sketch, the parts an
assembly links to, a compound's assembly), and every object its declaration
names ('partcad.usage.references_how': the interfaces it implements, ...). Not
PartCAD's own '//builtin' packages, which are PartCAD rather than something a
package depends on, as 'partcad.object_dependencies' counts them too.

**What a verdict is.** One of the five a report has ('partcad.qual.report'):
'passed', 'failed', 'warned', 'skipped' or 'not-applicable', for every check
the run asked of the object, read the way the IDE's Qualification tabs read
them. An object that could not be made at all is 'not-made', with no checks.

'simulations' is each simulation of the object's 'qual: sim:' that
'qual.simulate' ran, by name: 'passed' or 'failed' by its 'validation:' (a run
that did not deliver is 'failed'), and 'skipped' for one that states no
'validation:' to judge it by. The 'sim' check, which runs them all, is a check
like any other, under 'tests'. A run with another plugin than the declaration
names ('--plugin') is not recorded: it is not what the object claims.

A package's own 'requirements:' -- the yes-or-no ones said of every part it
declares -- are the package's 'requirements' check, under its own 'tests',
beside its 'verdict'.

**Partial runs.** A run of one object, or of some checks ('-f', '--basic', ...),
rewrites only what it ran: the other objects keep their entries, and an object
keeps the verdicts of the checks and the simulations the run did not ask --
unless its hash moved, in which case they were verdicts on something else, and
go. So does the package's own 'tests' when its hash moves, or when a run finds
any object of it moved, or gone: they are said of everything the package
declares. A run over the whole package also drops the objects the package no
longer declares. Keys the file holds that are not PartCAD's are left where they
are, at either level.

A declaration the package refused for a name another of its objects has is not
written under that name, which is the object's the package serves: it is one of
the package's 'problems'.

**Which packages get one.** Those whose files are the user's: inside the
workspace's root and not a copy PartCAD downloaded or a revision it wrote out
('in_workspace'). Nothing is written into a package of the index.

**Deterministic, deliberately.** No time, no PartCAD version, no machine is in
it: the receipt is meant to be committed beside the package, and the git hook
'pc init' installs fails a commit whose receipt has changes that are not staged
('pc qual test --pre-commit' prints where each receipt is, for it to ask git) --
a file that changed on every run would fail every commit.

A receipt that cannot be written is an error of the run, whatever its tests
said: a file that is there and is not a receipt is left as it is, and said so.
"""

import copy
import hashlib
import io
import json
import os
import posixpath
import threading
import typing

from .. import logging as pc_logging
from . import config as qual_config
from .qualification import FAILED, NOT_APPLICABLE, PASSED, SKIPPED, _report, status_of

# The file a package's receipt is written to unless its 'qual: receipt:' names another.
DEFAULT_FILE = "partcad-qual.yaml"

# The key of a package's 'qual:' section that names it. The rest of that section
# is the qualification plugins the package supplies (see 'partcad.qual.plugin'),
# so no plugin can be called this.
KEY = "receipt"

# What an object that could not be made at all is recorded as, in place of the
# verdicts of checks none of which could be asked of it.
NOT_MADE = "not-made"

# The verdicts of a whole object and of a whole package are two of a check's:
# PASSED and FAILED, as 'partcad.qual.qualification' names them.

# The keys of a declaration that are what people say about an object rather
# than what it is: no check reads them, and a comment written from the 3D view
# (see 'partcad_utils.comments') must not move every receipt it is in.
UNREAD_KEYS = frozenset({"comments", "desc", "docs"})

# The kinds of object that are shapes, whose preparation records what they are
# made of ('Shape.made_from').
_SHAPE_KINDS = ("sketch", "part", "assembly", "scene")

# The kinds a receipt records, as the package declares them (see 'declared').
_RECORDED_KINDS = ("sketch", "interface", "part", "assembly", "scene")

# PartCAD's keys of a receipt and of each of its objects, in the order written.
_TOP_KEYS = ("package", "hash", "verdict", "problems", "tests", "objects")
_OBJECT_KEYS = ("kind", "hash", "dependencies", "verdict", "tests", "simulations")

HEADER = (
    "# The qualification receipt of a PartCAD package, written by every qualification run, of\n"
    "# 'pc qual test' and of the IDE's tabs: every object they qualified, with its hash -- its\n"
    "# declaration, the files it is built from and the hashes of what it uses ('dependencies') --\n"
    "# and the verdict of each check and each simulation run on it at that hash. A run of some\n"
    "# objects or some checks rewrites only what it ran. Named by 'qual: receipt:' in\n"
    "# partcad.yaml, which says 'false' to write none.\n"
)


class ReceiptError(Exception):
    """A receipt that is there and is not one PartCAD can read: left as it is rather than replaced."""


def file_of(project) -> typing.Optional[str]:
    """Where the receipt of 'project' is written, as a path inside it with '/' separators; None for none.

    'qual: receipt:' in its 'partcad.yaml': a file inside the package, 'false'
    for none, and 'partcad-qual.yaml' when it says nothing (or 'true'). A path
    that leaves the package is refused with a warning, and nothing is written:
    a receipt is the package's.
    """
    section = (getattr(project, "config_obj", None) or {}).get(qual_config.SECTION)
    value = section.get(KEY, True) if isinstance(section, dict) else True
    if value is None or value is True:
        return DEFAULT_FILE
    if value is False:
        return None
    if isinstance(value, str) and value.strip():
        relative = value.strip().replace("\\", "/")
        normalized = posixpath.normpath(relative)
        # Judged alike on every system, as the package is checked out on all of
        # them: no root ('/etc', which Windows calls relative to the drive), and
        # no ':' in any part of it -- 'C:' is a drive on Windows wherever it
        # stands ('./C:/x' as much as 'C:/x'), and 'x.yaml:y' a stream of
        # 'x.yaml', where POSIX takes either for a file name.
        rooted = posixpath.isabs(relative) or ":" in normalized
        if not rooted and normalized not in (".", "..") and not normalized.startswith("../"):
            return normalized
    pc_logging.warning(
        "%s: 'qual: %s: %s' is not a file inside the package: no qualification receipt is written"
        % (project.name, KEY, value)
    )
    return None


def _within(path: str, directory: str) -> bool:
    path, directory = os.path.realpath(path), os.path.realpath(directory)
    return path == directory or path.startswith(directory.rstrip(os.sep) + os.sep)


def in_workspace(ctx, project) -> bool:
    """Whether 'project' is the user's own, to write a receipt into: inside the workspace, and not a copy.

    Inside the directory of the context's root package; not one of PartCAD's
    own '//builtin' packages; not a revision of a package ('//pkg@v1', which is
    a commit, not files anybody edits); not a copy PartCAD downloaded or keeps
    anywhere under its internal state directory.
    """
    from .. import object_dependencies, package_versions

    directory = getattr(project, "config_dir", None)
    if not directory or not os.path.isdir(directory):
        return False
    name = getattr(project, "name", "") or ""
    if object_dependencies.is_builtin(name) or package_versions.is_versioned(name):
        return False
    if getattr(project, "revision_sha", None) or package_versions.exported_sha(directory) is not None:
        return False
    if ctx.is_downloaded(project):
        return False
    state_dir = getattr(ctx.user_config, "internal_state_dir", None)
    if state_dir and _within(directory, state_dir):
        return False
    root = ctx.root_path if os.path.isdir(ctx.root_path) else os.path.dirname(ctx.root_path)
    return _within(directory, root)


class Recorder:
    """What one run asked of which object, and the verdict: what the receipts it leaves are written from.

    Handed down by 'qual.run' to every place a run puts a check to an object of
    its own accord -- a package's walk ('Project.test_log_wrapper_async') and an
    object named on the command line -- and to nowhere else: a check that runs
    the others over what an object is made of (an assembly's manufacturability)
    asks them on that object's behalf, and those are not verdicts on the parts.
    """

    def __init__(self):
        self._lock = threading.Lock()
        # package -> name -> {"shape", "kind", "tests": {check: verdict},
        # "simulations": {name: verdict}, "made": bool}
        self._objects: dict = {}
        # package -> {check: verdict}, for the checks of a package as a whole.
        self._package_tests: dict = {}
        # package -> the project, for every package walked as a whole.
        self._walked: dict = {}
        # package -> what was wrong with it as a whole, as said.
        self._problems: dict = {}
        # package -> the project, for every package anything was recorded of.
        self._projects: dict = {}

    def _entry(self, package: str, name: str, kind: str) -> dict:
        objects = self._objects.setdefault(package, {})
        return objects.setdefault(name, {"shape": None, "kind": kind, "tests": {}, "simulations": {}, "made": True})

    def record(self, shape, check: str, verdict: str) -> None:
        """'check' gave 'verdict' on 'shape', a shape or an interface."""
        self._note(shape, "tests", check, verdict)

    def record_simulation(self, shape, simulation: str, verdict: str) -> None:
        """The simulation 'simulation' of 'shape''s 'qual: sim:' ran, and came to 'verdict'."""
        self._note(shape, "simulations", simulation, verdict)

    def _note(self, shape, section: str, name: str, verdict: str) -> None:
        package = getattr(shape, "project_name", None) or getattr(getattr(shape, "project", None), "name", None)
        if not package:
            return
        kind = getattr(shape, "kind", None) or "interface"
        with self._lock:
            entry = self._entry(package, shape.name, kind)
            entry["shape"] = shape
            entry[section][name] = verdict
            project = getattr(shape, "project", None)
            if project is not None:
                self._projects.setdefault(package, project)

    def record_package(self, project, check: str, verdict: str) -> None:
        """'check' gave 'verdict' on the package 'project' as a whole (its own 'requirements:')."""
        with self._lock:
            self._package_tests.setdefault(project.name, {})[check] = verdict
            self._projects.setdefault(project.name, project)

    def unmade(self, project, kind: str, name: str) -> None:
        """'project' declares '<kind> <name>', and it could not be made: nothing could be asked of it."""
        with self._lock:
            entry = self._entry(project.name, name, kind)
            entry["made"] = False
            self._projects.setdefault(project.name, project)

    def walked(self, project, problems: typing.Iterable[str] = ()) -> None:
        """'project' was qualified as a whole -- every object it declares -- and was wrong as a whole in 'problems'."""
        with self._lock:
            self._walked[project.name] = project
            self._projects[project.name] = project
            self._problems[project.name] = list(problems)

    def packages(self) -> list:
        with self._lock:
            return sorted(set(self._objects) | set(self._walked) | set(self._package_tests))

    def package_tests(self, package: str) -> dict:
        with self._lock:
            return dict(self._package_tests.get(package, {}))

    def objects(self, package: str) -> dict:
        with self._lock:
            return dict(self._objects.get(package, {}))

    def project(self, package: str):
        with self._lock:
            return self._projects.get(package)

    def was_walked(self, package: str) -> bool:
        with self._lock:
            return package in self._walked

    def problems(self, package: str) -> typing.Optional[list]:
        with self._lock:
            return list(self._problems[package]) if package in self._problems else None


async def recorded_async(recorder: typing.Optional[Recorder], test, shape, verdict_coroutine) -> bool:
    """Await a check's verdict on a shape, and note it on 'recorder', read as a report reads it.

    What the check says on the way to it is collected the way 'partcad.qual.report'
    collects it -- the check hands it to whoever listens for that check and that
    shape -- so that a pass that was a warning, a skip or "not applicable" is
    recorded as one, rather than as the bare boolean the run itself goes by.
    """
    if recorder is None:
        return await verdict_coroutine
    notes: list = []
    token = _report.set((test, shape, notes))
    try:
        verdict = await verdict_coroutine
    finally:
        _report.reset(token)
    status = status_of(verdict, notes)
    if status == PASSED:
        # Decided from what the object is, as the report decides it, and not
        # from what the check said: a verdict read back from the cache says
        # nothing on the way, and a check that did not apply would otherwise be
        # 'not-applicable' on the run that worked it out and 'passed' on every
        # run after it -- a receipt that changes when nothing did.
        try:
            if test.inapplicable(shape) is not None:
                status = NOT_APPLICABLE
        except Exception:  # pylint: disable=broad-except
            pass
    recorder.record(shape, test.name, status)
    return verdict


async def recorded_interface_async(recorder: typing.Optional[Recorder], interface, verdict_coroutine) -> bool:
    """Await an interface's qualification -- that it builds, the one check it is asked -- and note it."""
    verdict = await verdict_coroutine
    if recorder is not None:
        from .registry import INTERFACE_CHECK

        recorder.record(interface, INTERFACE_CHECK, PASSED if verdict else FAILED)
    return verdict


def record_results(recorder: Recorder, obj, results: typing.Iterable) -> None:
    """Note the verdicts of a report ('partcad.qual.report.run_async' with 'verify') on 'obj', as a run notes its own.

    Which is how what the IDE's Qualification tabs run is recorded too: they ask
    'qual.report', not 'qual.run', and a verdict reached there is as much a
    verdict as one reached on the command line. An interface is asked one check
    by a run, whether it builds, and the report lists the others as not applying
    to it: only that one is recorded, as a run records it. A check not run has
    no verdict to record.
    """
    from .registry import INTERFACE_CHECK

    interface = getattr(obj, "kind", None) is None
    for result in results:
        status = getattr(result, "status", None)
        if status is None or (interface and result.name != INTERFACE_CHECK):
            continue
        recorder.record(obj, result.name, status)


def _canonical(value) -> str:
    """'value' as the text a hash is taken of: JSON with its keys sorted, the same on every machine."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _digest(value) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _section(by_kind, kind) -> dict:
    """The '<kind>' section of a project's mapping of them, or an empty one.

    A section can be there and hold nothing -- a package whose objects a
    repository plugin serves has 'None' for the parts it declares none of --
    and a kind can be one nobody knows: a dependency made from a shape that
    does not say what it is.
    """
    section = by_kind.get(kind) if isinstance(by_kind, dict) else None
    return section if isinstance(section, dict) else {}


def _base(name: str) -> str:
    return name.partition(";")[0]


def _source_digest(path: str, repository) -> typing.Optional[str]:
    """What the file at 'path' holds, as 'partcad.changes' says it; a symbolic link by what it says and what it holds.

    Git keeps a link as its target, and 'partcad.changes' asks after it as git
    does. What an object is built from is what the link points at, though, and a
    verdict on it is one on that content: so a link's digest folds in the digest
    of the file it leads to, read the same way (through the repository's filters
    when it is in the repository's working tree).
    """
    from .. import changes

    digest = changes._digest(path, repository)
    if digest is None or not os.path.islink(path):
        return digest
    target = os.path.realpath(path)
    held = None
    if repository is not None and _within(target, repository.repo.workdir):
        held = changes._digest(target, repository)
    if held is None:
        held = changes._digest(target)
    return _digest({"link": digest, "target": held})


class Hashes:
    """Every object's hash, worked out once per run however many objects use it."""

    def __init__(self, ctx):
        self.ctx = ctx
        # (package, name, held) -> (hash, {dependency: hash})
        self._done: dict = {}
        self._busy: set = set()
        # package -> the repository its files are read through, or None
        self._repositories: dict = {}

    def _repository(self, project):
        from .. import package_versions

        if project.name not in self._repositories:
            self._repositories[project.name] = package_versions.repository_of(project.config_dir)
        return self._repositories[project.name]

    def _declaration(self, project, kind: str, name: str, shape=None):
        """The declaration as 'pc copy' writes it, less what nobody checks; a made object's own config otherwise."""
        from .. import serialize

        try:
            if _section(getattr(project, "broken_objects", None), kind).get(_base(name)) is not None:
                # Could not be made, and said so as the run asked for it: its
                # declaration as the package holds it, rather than as 'pc copy'
                # writes it, which makes the object to find its file -- failing,
                # and saying so, all over again. Its entry is 'not-made' anyway.
                declared = copy.deepcopy(serialize.config_of(project, kind, name))
                if isinstance(declared, dict):
                    for key in serialize.DERIVED_KEYS:
                        declared.pop(key, None)
            else:
                declared = serialize.declaration(project, kind, name)
        except Exception:  # pylint: disable=broad-except
            # Not declared by its package: a part a STEP assembly produces,
            # say, which is what its file is. Its configuration as it was made
            # is the nearest thing to a declaration it has.
            config = getattr(shape, "config", None)
            declared = dict(config) if isinstance(config, dict) else None
            if declared is not None:
                for key in serialize.DERIVED_KEYS + ("path",):
                    declared.pop(key, None)
        if isinstance(declared, dict):
            declared = {key: value for key, value in declared.items() if key not in UNREAD_KEYS}
        return declared

    def _files(self, project, kind: str, name: str) -> dict:
        """The files '<kind> <name>' is built from, by path inside its package, each by the id git gives it."""
        from .. import changes

        repository = self._repository(project)
        return {
            rel: _source_digest(os.path.join(project.config_dir, *rel.split("/")), repository)
            for rel in changes.object_files(project, kind, _base(name))
        }

    async def _uses(self, project, kind: str, name: str, shape) -> dict:
        """What '<kind> <name>' uses: {(package, name): (kind, the shape when it is held)}, '//builtin' left out."""
        from .. import object_dependencies, usage

        found: dict = {}
        if shape is not None and kind in _SHAPE_KINDS:
            try:
                # Done already by every check that keyed a verdict on it, and
                # so cheap; asked here for the ones whose checks did not.
                await shape.prepare_async(wait=True)
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("%s:%s: not prepared for its receipt: %s" % (project.name, name, e))
            for made_from in list(getattr(shape, "made_from", None) or ()):
                package = getattr(made_from, "project_name", None)
                used = getattr(made_from, "name", None)
                if not package or not used or (package == project.name and used == name):
                    continue
                found.setdefault((package, used), (getattr(made_from, "kind", None), made_from))
        raw = _section(getattr(project, "_object_configs", None), kind).get(_base(name))
        if raw is None:
            try:
                raw = project.object_config(kind, _base(name))
            except Exception:  # pylint: disable=broad-except
                raw = None
        try:
            named = usage.references_how(project, kind, raw) if raw is not None else []
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("%s:%s: could not tell what it names: %s" % (project.name, name, e))
            named = []
        for package, used, _how in named:
            package = usage._canonical(self.ctx, package)
            if (package, used) in found or (package == project.name and used == _base(name)):
                continue
            used_kind = usage._kind_of(self.ctx, package, used)
            if used_kind is None:
                # Not an object: a plugin a 'path:' names, a simulation's
                # implementation. What does not resolve to anything is the
                # checks' to report, not a dependency.
                continue
            found[(package, used)] = (used_kind, None)
        return {key: value for key, value in found.items() if not object_dependencies.is_builtin(key[0])}

    async def of_async(
        self, package: str, kind: str, name: str, shape=None
    ) -> typing.Tuple[typing.Optional[str], dict]:
        """The hash of '<package>:<name>', a '<kind>', and the hash of each object it uses, by full name.

        'shape' is the object itself, when the caller holds it: what it was
        made of is then read off it, as well as what its declaration names.
        An object reached only by a name in a declaration is not made for
        this, because asking for an object that is not made yet is building
        it; it is hashed by what is declared and what is on disk.
        """
        key = (package, name, shape is not None)
        if key in self._done:
            return self._done[key]
        if key in self._busy:
            # A cycle of objects using each other: named, and not followed round.
            return None, {}
        self._busy.add(key)
        try:
            project = self.ctx.get_project(package)
            if project is None:
                return None, {}
            dependencies = {}
            uses = await self._uses(project, kind, name, shape)
            for (used_package, used), (used_kind, used_shape) in sorted(uses.items(), key=lambda item: item[0]):
                found, _ = await self.of_async(used_package, used_kind, used, used_shape)
                dependencies["%s:%s" % (used_package, used)] = found
            value = _digest(
                {
                    "kind": kind,
                    "declaration": self._declaration(project, kind, name, shape),
                    "files": self._files(project, kind, name),
                    "dependencies": dependencies,
                }
            )
            self._done[key] = (value, dependencies)
            return self._done[key]
        finally:
            self._busy.discard(key)


def package_hash(project) -> str:
    """The hash of a package's own declaration: what it says about itself, outside what it declares."""
    from .. import changes

    declared = changes._package_declaration(project)
    return _digest({key: value for key, value in declared.items() if key not in UNREAD_KEYS})


def declared(project) -> set:
    """The names of everything 'project' declares that a receipt can record.

    As its 'partcad.yaml' writes them, whatever 'unless' leaves out on this
    machine: an object one platform passes over is still the package's, and its
    entry is the one another platform wrote. With whatever a package that is a
    plugin's lists besides.
    """
    from partcad_utils.object_names import SECTIONS

    config = getattr(project, "config_obj", None) or {}
    names = set()
    for kind in _RECORDED_KINDS:
        section = config.get(SECTIONS[kind])
        if isinstance(section, dict):
            names.update(str(name) for name in section)
        try:
            names.update(project.object_configs(kind) or {})
        except Exception:  # pylint: disable=broad-except
            continue
    return names


def object_verdict(entry: dict) -> str:
    """An object's verdict from its entry: not made, failed when a check or a simulation failed, passed otherwise."""
    if entry.get("verdict") == NOT_MADE and not entry.get("tests") and not entry.get("simulations"):
        return NOT_MADE
    verdicts = list((entry.get("tests") or {}).values()) + list((entry.get("simulations") or {}).values())
    return FAILED if FAILED in verdicts else PASSED


def simulation_verdict(result) -> str:
    """A run of one simulation ('partcad.simulation.SimulationResult') as the receipt records it."""
    if result.error is not None or result.passed is False:
        return FAILED
    if result.passed is None:
        # It ran, and states no 'validation:' to judge the run by.
        return SKIPPED
    return PASSED


def _kept(entry: dict, key: str, same: bool) -> dict:
    """What 'entry' holds under 'key', when it is still about the same thing."""
    value = entry.get(key)
    return dict(value) if same and isinstance(value, dict) else {}


def merge(existing: typing.Optional[dict], package: str, package_digest: str, entries: dict, **run) -> dict:
    """The receipt 'existing' was, with what this run found laid over it.

    'entries' is {name: {"kind", "hash", "dependencies", "tests", "simulations",
    "made"}}, of what this run asked of. 'run' says what else the run knows:
    'declared', the names the package declares, when it was walked as a whole,
    'problems', what was wrong with it as a whole then, and 'package_tests', the
    verdicts of the checks of the package as a whole it asked.
    """
    existing = dict(existing or {})
    objects = existing.get("objects")
    objects = dict(objects) if isinstance(objects, dict) else {}
    # Whether anything the package declares is not what the receipt last said
    # it was: what the package's own checks said of it is then said of
    # something else ('requirements:' are said of every part it declares).
    moved = False
    names = run.get("declared")
    if names is not None:
        kept = {name: entry for name, entry in objects.items() if _base(str(name)) in names}
        moved = len(kept) != len(objects)
        objects = kept
    for name, found in entries.items():
        old = objects.get(name)
        entry = dict(old) if isinstance(old, dict) else {}
        same = entry.get("hash") == found["hash"] and entry.get("kind") == found["kind"]
        moved = moved or not same
        tests = _kept(entry, "tests", same)
        simulations = _kept(entry, "simulations", same)
        if found.get("made", True):
            tests.update(found["tests"])
            simulations.update(found.get("simulations") or {})
        else:
            tests, simulations = {}, {}
        entry["kind"] = found["kind"]
        entry["hash"] = found["hash"]
        entry["dependencies"] = dict(sorted(found["dependencies"].items()))
        entry["tests"] = dict(sorted(tests.items()))
        entry["simulations"] = dict(sorted(simulations.items()))
        entry["verdict"] = PASSED if found.get("made", True) else NOT_MADE
        entry["verdict"] = object_verdict(entry)
        objects[name] = entry

    problems = run.get("problems")
    if problems is None:
        problems = existing.get("problems") if isinstance(existing.get("problems"), list) else []
    ordered_objects = {}
    for name in sorted(objects, key=str):
        entry = objects[name]
        if not isinstance(entry, dict):
            continue
        ordered = {key: entry[key] for key in _OBJECT_KEYS if key in entry}
        if not ordered.get("dependencies"):
            ordered.pop("dependencies", None)
        for key in ("tests", "simulations"):
            if not ordered.get(key):
                ordered.pop(key, None)
        ordered.update({key: value for key, value in entry.items() if key not in _OBJECT_KEYS})
        ordered_objects[name] = ordered

    package_tests = _kept(existing, "tests", existing.get("hash") == package_digest and not moved)
    package_tests.update(run.get("package_tests") or {})

    failed = (
        bool(problems)
        or FAILED in package_tests.values()
        or any(
            entry.get("verdict") in (FAILED, NOT_MADE) for entry in ordered_objects.values() if isinstance(entry, dict)
        )
    )
    receipt = {"package": package, "hash": package_digest, "verdict": FAILED if failed else PASSED}
    if problems:
        receipt["problems"] = list(problems)
    if package_tests:
        receipt["tests"] = dict(sorted(package_tests.items()))
    receipt["objects"] = ordered_objects
    receipt.update({key: value for key, value in existing.items() if key not in _TOP_KEYS})
    return receipt


def dumps(receipt: dict) -> str:
    """A receipt as the file holds it: the header, then the YAML, wide enough never to fold a line."""
    import ruamel.yaml

    yaml = ruamel.yaml.YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.width = 4096
    stream = io.StringIO()
    yaml.dump(_plain(receipt), stream)
    return HEADER + stream.getvalue()


def _plain(value):
    """'value' with every mapping a plain dict and every sequence a list, so that the YAML says nothing else."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def loads(text: str) -> dict:
    """What a receipt file holds; raises ReceiptError for a file that is not a receipt PartCAD can read.

    A mapping not laid out as PartCAD writes one -- 'package', 'hash' and
    'verdict' strings, and 'objects' -- is somebody else's file (the package's
    own 'partcad.yaml', named by mistake) and not a receipt to lay this run's
    findings over: replaced, it would be gone. Which package it names is not
    asked: a package that moved keeps its receipt. An empty file is an empty
    receipt.
    """
    import ruamel.yaml

    try:
        value = ruamel.yaml.YAML(typ="safe", pure=True).load(text)
    except Exception as e:  # pylint: disable=broad-except
        raise ReceiptError("it is not YAML: %s" % e) from e
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ReceiptError("it is not a mapping")
    if value and not (
        all(isinstance(value.get(key), str) for key in ("package", "hash", "verdict"))
        and isinstance(value.get("objects"), dict)
    ):
        raise ReceiptError("it is not laid out as one: 'package', 'hash', 'verdict' and 'objects'")
    return value


def _write(path: str, text: str) -> None:
    """Replace the file at 'path' with 'text' in one step, so that nobody reads half of it."""
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    temporary = os.path.join(directory, ".%s.%d.tmp" % (os.path.basename(path), os.getpid()))
    try:
        with open(temporary, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


async def _entries(hashes: Hashes, package: str, recorded_objects: dict) -> dict:
    entries = {}
    for name in sorted(recorded_objects):
        found = recorded_objects[name]
        kind = found["kind"]
        digest, dependencies = await hashes.of_async(package, kind, name, found["shape"])
        entries[name] = {
            "kind": kind,
            "hash": digest,
            "dependencies": dependencies,
            "tests": dict(found["tests"]),
            "simulations": dict(found.get("simulations") or {}),
            "made": found["made"],
        }
    return entries


# One lock per receipt file, for the requests a daemon serves at once.
_locks: dict = {}
_locks_lock = threading.Lock()


def _lock_of(path: str) -> threading.Lock:
    key = os.path.normcase(os.path.abspath(path))
    with _locks_lock:
        return _locks.setdefault(key, threading.Lock())


def _rewrite(path: str, package: str, digest: str, entries: dict, names, problems, package_tests=None) -> bool:
    """Merge 'entries' into the receipt at 'path' and write it when that changed it; whether it did."""
    before = None
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            before = f.read()
    try:
        existing = loads(before) if before is not None else {}
    except ReceiptError as e:
        raise ReceiptError(
            "%s is there and is not a qualification receipt PartCAD can read (%s); move it, or name another file in "
            "'qual: %s:'" % (path, e, KEY)
        )
    text = dumps(
        merge(existing, package, digest, entries, declared=names, problems=problems, package_tests=package_tests)
    )
    if text == before:
        return False
    _write(path, text)
    return True


async def write_async(ctx, recorder: Recorder) -> list:
    """Write the receipt of every package of the workspace 'recorder' has anything of, and say what was written.

    One answer per package that has a receipt -- {'package', 'file' (inside the
    package), 'path' (where it is on this machine), 'changed', and 'error' when it
    could not be written} -- in the order of the packages' names. A package
    that writes none ('qual: receipt: false', or not the user's) is not in it.
    """
    hashes = Hashes(ctx)
    answers = []
    for package in recorder.packages():
        project = recorder.project(package) or ctx.get_project(package)
        if project is None or not in_workspace(ctx, project):
            continue
        relative = file_of(project)
        if relative is None:
            continue
        path = os.path.join(project.config_dir, *relative.split("/"))
        answer = {"package": package, "file": relative, "path": path, "changed": False}
        answers.append(answer)
        try:
            if not _within(path, project.config_dir):
                # A link on the way -- the file or a directory above it -- that
                # leads out of the package: 'file_of' reads the path as written.
                raise ReceiptError(
                    "%s leads out of the package through a symbolic link; name a file inside it in 'qual: %s:'"
                    % (relative, KEY)
                )
            entries = await _entries(hashes, package, recorder.objects(package))
            walked = recorder.was_walked(package)
            names = declared(project) if walked else None
            digest = package_hash(project)
            # Read, merged and written by one request at a time: the IDE's
            # tabs ask for their subtypes at once, and two runs merging into
            # the same file each from what it was would lose one's verdicts.
            with _lock_of(path):
                changed = _rewrite(
                    path, package, digest, entries, names, recorder.problems(package), recorder.package_tests(package)
                )
                if changed:
                    answer["changed"] = True
                    pc_logging.info("Wrote the qualification receipt of %s: %s" % (package, relative))
                else:
                    pc_logging.debug("The qualification receipt of %s is as it was: %s" % (package, relative))
        except Exception as e:  # pylint: disable=broad-except
            # Whatever it was: the verdicts are the run's answer, and a receipt
            # that could not be worked out is said here rather than taking them
            # with it. An interruption is not an 'Exception', and still stops it.
            answer["error"] = str(e) or type(e).__name__
            # An error, and not a warning: the receipt is what the run leaves,
            # and a run that could not leave it -- or left the one before it in
            # place -- has not done what it was asked, whatever its tests said.
            pc_logging.error("Could not write the qualification receipt of %s: %s" % (package, e))
    return answers
