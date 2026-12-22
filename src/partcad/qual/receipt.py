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
          cad: {verdict: passed, version: 1, hash: 77e0...}
          flatness: {verdict: passed, plugin: c1d8..., hash: 05fa...}
          manufacturability: {verdict: failed, version: 1, hash: 2b64...}
          tolerance-edges: {verdict: not-applicable, version: 1, hash: e913...}
        simulations:
          stands-up: {verdict: passed, plugin: 90ab..., hash: 6c2f...}

**What a verdict is about** is two hashes, and it stands for as long as neither
has moved: the object's, and the test's.

*An object's hash* is the one hash it has, everywhere: 'pc ops hash' prints it,
and its cache entries are kept under it ('partcad.object_hash'). It is what the
object *is*, and nothing about where or when it was looked at: its declaration,
less what only describes it; the files it is built from; the Python and the
packages that build it; how it is manufactured; and the hash of everything it is
made of -- the part an assembly places, the sketch a part is extruded from, the
stock one is cut out of. So it is the same on every machine that has the same
files, and it changes when anything the object is made of does.

*A test's hash* is everything else its verdict turns on
('Qualification.identity_async'), kept beside the verdict rather than mixed into
the object's: which check it is and its version, the parameters the object
declares for it, who sells the object where that is what is asked, what it is
made of where that is. 'version' is what PartCAD's own checks are told apart by,
a number in the release's code ('Qualification.VERSION'); a check a plugin
supplies has 'plugin' in its place, the hash of the plugin -- its declaration, its
code and what it runs on -- and so has a simulation, of the simulator. A verdict
whose test has no hash (a plugin that is not there, a scene that does not
resolve) can be compared with nothing, and stands for the run it came from alone.

'provisional: true' beside a verdict says that it turned on something neither
hash is of: a shape that did not build, a solver or a network that was not there,
what a supplier quotes, a choice of the user's ('Qualification.NOT_CACHEABLE', for
which the tests cache does not remember it either). It is what was found, and the
place to look for it is the run after this one: nobody goes by it instead of
asking ('standing_async').

'dependencies' lists the hash of each object this one uses: what it was found to
be made of as it was prepared ('Shape.made_from'), and every object its
declaration names ('partcad.usage.references_how': the interfaces it implements,
...), but for what is in no hash of it: what it is drawn as ('visual:'), the
scene it is simulated in. It says what moved when the object's own hash did, and
nothing is built only to be listed ('object_hash.uses_async'). Not PartCAD's own
'//builtin' packages, which are PartCAD rather than something a package depends
on, as 'partcad.object_dependencies' counts them too.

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
unless its hash moved, in which case they were verdicts on something else, or
the hash of that test did, in which case they answered something else, and go.
So does the package's own 'tests' when its hash moves, or when a run finds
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

**Deterministic, deliberately.** No time and no machine is in it, and PartCAD's
own version only as far as it changes what is found: the versions of the checks,
and those in every object's hash of the code that builds it: the receipt is meant to be committed beside the package, and the git hook
'pc init' installs fails a commit whose receipt has changes that are not staged
('pc qual test --pre-commit' prints where each receipt is, for it to ask git) --
a file that changed on every run would fail every commit.

A receipt that cannot be written is an error of the run, whatever its tests
said: a file that is there and is not a receipt is left as it is, and said so.

**Read back.** The IDE's Qualification tabs show what a receipt holds of the
object on screen instead of running it again, as far as it stands
('standing_async', asked by 'qual.report' with 'saved'). Of any package that has
a receipt, the user's or not: the hashes say whether it is about these files, on
whichever machine it was reached, and the tab says whose file it is from. The file
holds verdicts and not what was said on the way to them; that is read from the
tests cache where this machine ran the check itself, and is a run away otherwise.
"""

import functools
import hashlib
import io
import json
import os
import posixpath
import threading
import typing

from .. import logging as pc_logging
from .. import object_hash
from . import config as qual_config
from .qualification import (
    FAILED,
    NOT_APPLICABLE,
    PASSED,
    PROVISIONAL,
    SKIPPED,
    WARNED,
    Qualification,
    _report,
    status_of,
)

# The file a package's receipt is written to unless its 'qual: receipt:' names another.
DEFAULT_FILE = "partcad-qual.yaml"

# The key of a package's 'qual:' section that names it. The rest of that section
# is the qualification plugins the package supplies (see 'partcad.qual.plugin'),
# so no plugin can be called this.
KEY = "receipt"

# The one check asked of a package as a whole: its own 'requirements:' (see
# 'partcad.qual.basic.requirements').
REQUIREMENTS = "requirements"

# What an object that could not be made at all is recorded as, in place of the
# verdicts of checks none of which could be asked of it.
NOT_MADE = "not-made"

# The verdicts of a whole object and of a whole package are two of a check's:
# PASSED and FAILED, as 'partcad.qual.qualification' names them.

# The keys of a package's declaration that are what people say about it rather
# than what it is: no check reads them, and a comment written from the 3D view
# (see 'partcad_utils.comments') must not move every receipt it is in.
UNREAD_KEYS = frozenset({"comments", "desc", "docs"})

# The kinds a receipt records, as the package declares them (see 'declared').
_RECORDED_KINDS = ("sketch", "interface", "part", "assembly", "scene")

# The keys of one verdict of a check or of a simulation, in the order written.
_VERDICT_KEYS = ("verdict", "version", "plugin", "hash", PROVISIONAL)

# The verdicts that are an answer, to go by for as long as they stand. A skip is
# a question nobody could answer on the machine that asked it, and is asked again.
_ANSWERS = (PASSED, FAILED, WARNED, NOT_APPLICABLE)

# The sections of an object's entry that hold verdicts.
_VERDICT_SECTIONS = ("tests", "simulations")

# PartCAD's keys of a receipt and of each of its objects, in the order written.
_TOP_KEYS = ("package", "hash", "verdict", "problems", "tests", "objects")
_OBJECT_KEYS = ("kind", "hash", "dependencies", "verdict", "tests", "simulations")

HEADER = (
    "# The qualification receipt of a PartCAD package, written by every qualification run, of\n"
    "# 'pc qual test' and of the IDE's tabs: every object they qualified, with its hash (the one\n"
    "# 'pc ops hash' prints) and those of what it uses ('dependencies'), and the verdict of each\n"
    "# check and each simulation run on it, with the hash of that test: its version or its plugin,\n"
    "# and what it was asked. A verdict stands while both hashes do, unless it is 'provisional':\n"
    "# it turned on something else, and is asked again. A run of some objects or some checks\n"
    "# rewrites only what it ran. Named by 'qual: receipt:' in partcad.yaml, which says 'false'\n"
    "# to write none.\n"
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

    'given' is what the run handed its checks that changes what they were asked
    ('--impl-param'), as their 'test_ctx' carries it: it is in their hashes.
    """

    def __init__(self, given: typing.Optional[dict] = None):
        self.given = dict(given or {})
        self._lock = threading.Lock()
        # package -> name -> {"shape", "kind", "tests": {check: verdict},
        # "simulations": {name: verdict}, "made": bool, "provisional": {(section, name)}}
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
        return objects.setdefault(
            name,
            {"shape": None, "kind": kind, "tests": {}, "simulations": {}, "made": True, "provisional": set()},
        )

    def record(self, shape, check: str, verdict: str, provisional: bool = False) -> None:
        """'check' gave 'verdict' on 'shape', a shape or an interface; 'provisional' for one not to go by later."""
        self._note(shape, "tests", check, verdict, provisional)

    def record_simulation(self, shape, simulation: str, verdict: str, provisional: bool = False) -> None:
        """The simulation 'simulation' of 'shape''s 'qual: sim:' ran, and came to 'verdict'."""
        self._note(shape, "simulations", simulation, verdict, provisional)

    def _note(self, shape, section: str, name: str, verdict: str, provisional: bool) -> None:
        package = getattr(shape, "project_name", None) or getattr(getattr(shape, "project", None), "name", None)
        if not package:
            return
        kind = getattr(shape, "kind", None) or "interface"
        with self._lock:
            entry = self._entry(package, shape.name, kind)
            entry["shape"] = shape
            entry[section][name] = verdict
            if provisional:
                entry["provisional"].add((section, name))
            else:
                entry["provisional"].discard((section, name))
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
    provisional = any(level == PROVISIONAL for level, _said in notes)
    if status in (PASSED, NOT_APPLICABLE):
        # Decided from what the object is, as the report decides it, and not
        # from what the check said: a verdict read back from the cache says
        # nothing on the way, and a check that did not apply would otherwise be
        # 'not-applicable' on the run that worked it out and 'passed' on every
        # run after it -- a receipt that changes when nothing did.
        try:
            if test.inapplicable(shape) is not None:
                # And stands, whatever a check that keeps none of its verdicts
                # says of them all: the declaration alone decides it.
                status, provisional = NOT_APPLICABLE, False
        except Exception:  # pylint: disable=broad-except
            pass
    recorder.record(shape, test.name, status, provisional=provisional)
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
        recorder.record(obj, result.name, status, provisional=bool(getattr(result, "provisional", False)))


def _canonical(value) -> str:
    """'value' as the text a hash is taken of: JSON with its keys sorted, the same on every machine."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _digest(value) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _base(name: str) -> str:
    return name.partition(";")[0]


def package_hash(project) -> str:
    """The hash of a package's own declaration: what it says about itself, outside what it declares."""
    from .. import changes

    declared = changes._package_declaration(project)
    return _digest({key: value for key, value in declared.items() if key not in UNREAD_KEYS})


def package_identity(project) -> dict:
    """What the package's own 'requirements' check is, as 'Qualification.identity_async' says it of an object's.

    It is asked of everything the package declares: what its own hash covers is
    what it requires, and its test's what each of its parts says of itself.
    """
    from .basic.requirements import RequirementsTest

    parts = (getattr(project, "config_obj", None) or {}).get("parts")
    described = {
        "test": REQUIREMENTS,
        "version": RequirementsTest.VERSION,
        "parts": {
            str(name): {key: value for key, value in part.items() if key not in UNREAD_KEYS}
            for name, part in (parts.items() if isinstance(parts, dict) else ())
            if isinstance(part, dict)
        },
    }
    return {"version": RequirementsTest.VERSION, "hash": _digest(described)[:32]}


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


def verdict_in(value) -> typing.Optional[str]:
    """The verdict one entry of 'tests' or 'simulations' holds: a mapping's 'verdict', or a bare one.

    A receipt written before a verdict was recorded with what it is about holds
    the word alone. It still says what was found, if not whether that stands.
    """
    return value.get("verdict") if isinstance(value, dict) else value


def object_verdict(entry: dict) -> str:
    """An object's verdict from its entry: not made, failed when a check or a simulation failed, passed otherwise."""
    if entry.get("verdict") == NOT_MADE and not entry.get("tests") and not entry.get("simulations"):
        return NOT_MADE
    verdicts = [verdict_in(value) for section in _VERDICT_SECTIONS for value in (entry.get(section) or {}).values()]
    return FAILED if FAILED in verdicts else PASSED


def simulation_verdict(result) -> str:
    """A run of one simulation ('partcad.simulation.SimulationResult') as the receipt records it."""
    if result.error is not None or result.passed is False:
        return FAILED
    if result.passed is None:
        # It ran, and states no 'validation:' to judge the run by.
        return SKIPPED
    return PASSED


def _verdicts(value) -> dict:
    return value if isinstance(value, dict) else {}


def _kept(entry: dict, section: str, same: bool, current: dict) -> dict:
    """The verdicts 'entry' holds under 'section' that still stand.

    Said of the 'same' object, by a test that is 'current': whose hash is what
    was recorded. One recorded without a hash stands for no run but its own.
    """
    if not same:
        return {}
    return {
        name: value
        for name, value in _verdicts(entry.get(section)).items()
        if isinstance(value, dict) and value.get("hash") and value["hash"] == current.get(name)
    }


def merge(existing: typing.Optional[dict], package: str, package_digest: str, entries: dict, **run) -> dict:
    """The receipt 'existing' was, with what this run found laid over it.

    'entries' is {name: {"kind", "hash", "dependencies", "tests", "simulations",
    "made", "current"}}, of what this run asked of: a verdict as the file holds
    it for each test it asked, and in 'current' the hash of each test the file
    may hold a verdict of, as {section: {name: hash}}. 'run' says what else the
    run knows: 'declared', the names the package declares, when it was walked as
    a whole, 'problems', what was wrong with it as a whole then, 'package_tests',
    the verdicts of the checks of the package as a whole it asked, and
    'package_current', their hashes.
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
        # An object nobody can tell apart from what it was is not the same one.
        same = found["hash"] is not None and entry.get("hash") == found["hash"] and entry.get("kind") == found["kind"]
        moved = moved or not same
        current = found.get("current") or {}
        tests = _kept(entry, "tests", same, current.get("tests") or {})
        simulations = _kept(entry, "simulations", same, current.get("simulations") or {})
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

    package_tests = _kept(
        existing, "tests", existing.get("hash") == package_digest and not moved, run.get("package_current") or {}
    )
    package_tests.update(run.get("package_tests") or {})

    failed = (
        bool(problems)
        or any(verdict_in(value) == FAILED for value in package_tests.values())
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
    """A receipt as the file holds it: the header, then the YAML, a line for each verdict and none of them folded."""
    import ruamel.yaml

    yaml = ruamel.yaml.YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.width = 4096
    stream = io.StringIO()
    laid_out = _plain(receipt)
    _on_one_line(laid_out)
    objects = laid_out.get("objects")
    for entry in objects.values() if isinstance(objects, dict) else ():
        _on_one_line(entry)
    yaml.dump(laid_out, stream)
    return HEADER + stream.getvalue()


def _on_one_line(entry) -> None:
    """Have each verdict of 'entry' written on the line of its test, so that one that changed is one line of a diff."""
    from ruamel.yaml.comments import CommentedMap

    if not isinstance(entry, dict):
        return
    for section in _VERDICT_SECTIONS:
        verdicts = entry.get(section)
        if not isinstance(verdicts, dict):
            continue
        for name, value in verdicts.items():
            if isinstance(value, dict):
                line = CommentedMap(
                    [(key, value[key]) for key in _VERDICT_KEYS if key in value]
                    + [(key, item) for key, item in value.items() if key not in _VERDICT_KEYS]
                )
                line.fa.set_flow_style()
                verdicts[name] = line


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


def _recorded(verdict: str, identity: dict, provisional: bool = False) -> dict:
    """One verdict as the receipt holds it, with what 'identity_async' says of the test that reached it."""
    recorded = {"verdict": verdict, **{key: value for key, value in identity.items() if value is not None}}
    if provisional:
        recorded[PROVISIONAL] = True
    return recorded


class _Tests:
    """What every test of one run is as it is asked of each object, worked out once."""

    def __init__(self, ctx, given: dict):
        self.ctx = ctx
        self.given = given
        # (package, name, section, test) -> what 'identity_async' said
        self._known: dict = {}

    async def of_async(self, shape, section: str, name: str) -> dict:
        """What the test 'name' of 'section' is as it is asked of 'shape'; '{}' for one there is not."""
        package = getattr(shape, "project_name", None) or getattr(getattr(shape, "project", None), "name", None)
        key = (package, getattr(shape, "name", None), section, name)
        if key not in self._known:
            try:
                self._known[key] = await self._identity_async(shape, section, name)
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("%s:%s: '%s' could not be told: %s" % (key[0], key[1], name, e))
                self._known[key] = {}
        return self._known[key]

    async def _identity_async(self, shape, section: str, name: str) -> dict:
        from .. import simulation as pc_simulation
        from . import registry, sim

        if shape is None:
            return {}
        if section == "simulations":
            for declaration in pc_simulation.of_shape(shape):
                if declaration.name == name:
                    return await sim.identity_async(self.ctx, shape, declaration)
            return {}
        if getattr(shape, "kind", None) is None:
            return registry.interface_identity() if name == registry.INTERFACE_CHECK else {}
        for test in registry.for_shape(registry.builtin(Qualification.MAX_CONCURRENT_TESTS), shape):
            if test.name == name:
                return await test.identity_async(self.ctx, shape, self.given)
        return {}


async def _entries(ctx, project, recorded_objects: dict, tests: _Tests) -> dict:
    """What this run found of each object of 'project', as 'merge' takes it."""
    entries = {}
    for name in sorted(recorded_objects):
        found = recorded_objects[name]
        kind, shape = found["kind"], found["shape"]
        if shape is None:
            # It could not be made, and said so as the run asked for it: told
            # by its declaration, without asking for it all over again.
            digest = object_hash.of_declaration(project, kind, name)
            dependencies = await object_hash.dependencies_async(ctx, project, kind, name)
        else:
            digest, dependencies = await object_hash.described_async(ctx, project, kind, name, shape)
        entries[name] = {
            "kind": kind,
            "hash": digest,
            "dependencies": dependencies,
            "made": found["made"],
            "current": {section: {} for section in _VERDICT_SECTIONS},
        }
        for section in _VERDICT_SECTIONS:
            entries[name][section] = {
                test: _recorded(
                    verdict,
                    await tests.of_async(shape, section, test),
                    (section, test) in found.get("provisional", ()),
                )
                for test, verdict in found[section].items()
            }
    return entries


def _unknown(existing: dict, entries: dict) -> list:
    """The verdicts 'existing' holds of 'entries', by '(object, section, test)', whose test nobody has asked after yet."""
    objects = _verdicts(existing.get("objects"))
    return [
        (name, section, test)
        for name, found in entries.items()
        if isinstance(objects.get(name), dict) and found["hash"] is not None
        if objects[name].get("hash") == found["hash"]
        for section in _VERDICT_SECTIONS
        for test in _verdicts(objects[name].get(section))
        if test not in found[section] and test not in found["current"][section]
    ]


# One lock per receipt file, for the requests a daemon serves at once.
_locks: dict = {}
_locks_lock = threading.Lock()


def _lock_of(path: str) -> threading.Lock:
    key = os.path.normcase(os.path.abspath(path))
    with _locks_lock:
        return _locks.setdefault(key, threading.Lock())


def _read(path: str) -> tuple:
    """The receipt at 'path': '(what it holds, its text)', '({}, None)' where there is none."""
    if not os.path.exists(path):
        return {}, None
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    try:
        return loads(text), text
    except ReceiptError as e:
        raise ReceiptError(
            "%s is there and is not a qualification receipt PartCAD can read (%s); move it, or name another file in "
            "'qual: %s:'" % (path, e, KEY)
        )


@functools.lru_cache(maxsize=8)
def _parsed(path: str, _mtime_ns: int, _size: int, _inode: int) -> dict:
    """The receipt at 'path' as it is there, to be read and not changed.

    Kept for as long as the file is the one it was: a receipt is some two
    thousand lines for every hundred objects, which takes a second or two to read, and
    each of the IDE's tabs asks for its few lines of it.
    """
    return _read(path)[0]


async def standing_async(ctx, shape, names: typing.Iterable[str]) -> typing.Tuple[typing.Optional[str], dict]:
    """What the receipt of the package of 'shape' says of it that still stands: '(file, {check: verdict})'.

    For the checks 'names', by name. 'file' is the receipt, inside the package,
    and None where there is nothing: no receipt, or none that can be read, or
    nothing in it that is about this object as it is, or about these checks as
    they are. The rule is the one a run keeps the verdicts it did not ask for by
    ('_kept'), and two things more, since nothing is asked here at all: a verdict
    that is 'provisional' is not gone by, nor a skip; and nothing is of an object
    that says it cannot be told by its hash ('cache: false'), as nothing of it is
    remembered in the tests cache.

    Nothing is run. The object is prepared, to have its hash, and only where the
    receipt has something to say of it. Whatever goes wrong is no answer rather
    than an error: the checks are there to be run, and the run says what is wrong
    with the receipt as it writes it.
    """
    try:
        return await _standing_async(ctx, shape, set(names))
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s: nothing is read from its receipt: %s" % (getattr(shape, "name", None), e))
        return None, {}


async def _standing_async(ctx, shape, names: set) -> typing.Tuple[typing.Optional[str], dict]:
    project = getattr(shape, "project", None) or ctx.get_project(shape.project_name)
    relative = file_of(project)
    if relative is None:
        return None, {}
    path = os.path.join(project.config_dir, *relative.split("/"))
    if not os.path.isfile(path) or not _within(path, project.config_dir):
        return None, {}
    there = os.stat(path)
    entry = _verdicts(_parsed(path, there.st_mtime_ns, there.st_size, there.st_ino).get("objects")).get(shape.name)
    kind = getattr(shape, "kind", None) or "interface"
    if not isinstance(entry, dict) or entry.get("kind") != kind:
        return None, {}
    asked = {
        name: value
        for name, value in _verdicts(entry.get("tests")).items()
        if name in names
        and isinstance(value, dict)
        and value.get("verdict") in _ANSWERS
        and value.get("hash")
        and not value.get(PROVISIONAL)
    }
    if not asked:
        return None, {}
    digest = await object_hash.of_async(ctx, project, kind, shape.name, shape)
    if digest is None or entry.get("hash") != digest:
        return None, {}
    cacheable = getattr(shape, "get_cacheable", None)
    if cacheable is not None and not cacheable():
        return None, {}
    tests = _Tests(ctx, {})
    current = {name: (await tests.of_async(shape, "tests", name)).get("hash") for name in asked}
    kept = _kept({"tests": asked}, "tests", True, current)
    return (relative, {name: value["verdict"] for name, value in kept.items()}) if kept else (None, {})


def _rewrite(path: str, package: str, digest: str, entries: dict, **run) -> bool:
    """Merge 'entries' into the receipt at 'path' and write it when that changed it; whether it did."""
    existing, before = _read(path)
    text = dumps(merge(existing, package, digest, entries, **run))
    if text == before:
        return False
    _write(path, text)
    return True


async def _merge_async(path: str, package: str, digest: str, entries: dict, shapes: dict, tests: _Tests, run) -> bool:
    """Lay 'entries' over the receipt at 'path', keeping of it what still stands; whether that changed it.

    Which of the verdicts it holds still stand takes the hash of each test as it
    is now, and asking may prepare an object: that is done before the file is
    taken. It is then read again and written by one request at a time -- the
    IDE's tabs ask for their subtypes at once, and two runs merging into the
    same file each from what it was would lose one's verdicts -- and where
    another run left a verdict there in between, that one is asked after too.
    """
    while True:
        with _lock_of(path):
            unknown = _unknown(_read(path)[0], entries)
            if not unknown:
                return _rewrite(path, package, digest, entries, **run)
        for name, section, test in unknown:
            identity = await tests.of_async(shapes[name], section, test)
            entries[name]["current"][section][test] = identity.get("hash")


async def write_async(ctx, recorder: Recorder) -> list:
    """Write the receipt of every package of the workspace 'recorder' has anything of, and say what was written.

    One answer per package that has a receipt -- {'package', 'file' (inside the
    package), 'path' (where it is on this machine), 'changed', and 'error' when it
    could not be written} -- in the order of the packages' names. A package
    that writes none ('qual: receipt: false', or not the user's) is not in it.
    """
    tests = _Tests(ctx, recorder.given)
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
            recorded_objects = recorder.objects(package)
            entries = await _entries(ctx, project, recorded_objects, tests)
            identity = package_identity(project)
            run = {
                "declared": declared(project) if recorder.was_walked(package) else None,
                "problems": recorder.problems(package),
                "package_tests": {
                    check: _recorded(verdict, identity) for check, verdict in recorder.package_tests(package).items()
                },
                "package_current": {REQUIREMENTS: identity["hash"]},
            }
            shapes = {name: found["shape"] for name, found in recorded_objects.items()}
            changed = await _merge_async(path, package, package_hash(project), entries, shapes, tests, run)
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
