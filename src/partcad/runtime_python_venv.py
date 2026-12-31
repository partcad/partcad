#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A sandbox that is a real virtual environment of its own.

The middle ground between the two sandboxes that existed before it, and the
reason it is the fallback rather than either of them:

  * 'conda' provisions the interpreter as well as the packages, so it can give a
    package the Python version it asked for. It has to be installed first, and
    on a host without it there was nothing to fall back to but:
  * 'none', which is not an environment at all. It runs whatever Python the host
    has and installs into it -- so rendering a part writes packages into the
    interpreter the user runs everything else with, and a machine whose Python
    is not writable (a system package manager's, a read-only image) cannot
    render at all.

This one creates a virtual environment at the sandbox's own path and both
installs into it and runs from it, which is what a sandbox is for. It cannot
bring an interpreter -- a venv is made *from* one, so it is of a version the host
has. A package that names none gets the host's that suits PartCAD best, and one
that names a version gets that one, or is told that the host has not got it.
"""

import os
import shutil
import sys
import typing

from . import logging as pc_logging
from . import runtime_python, sandbox_versions, telemetry

if typing.TYPE_CHECKING:
    from .context import Context


@telemetry.instrument()
class VenvPythonRuntime(runtime_python.PythonRuntime):
    def __init__(self, ctx: "Context", version=None):
        super().__init__(ctx, "venv", version)

        # What each interpreter answered when asked its 'major.minor' (None for
        # one that would not say), keyed by its path; see 'interpreter_version'.
        self._interpreter_versions = {}

        # The interpreter the environment is made *from*. Held separately
        # because 'exec_path' has to be this one while the environment is being
        # created and the environment's own one for everything afterwards, and
        # the machinery that runs a command reads 'exec_path'.
        self.host_exec_path = self._host_interpreter()
        self.exec_path = self.venv_exec_path if os.path.exists(self.venv_exec_path) else self.host_exec_path

    @property
    def venv_exec_path(self) -> str:
        """The interpreter inside the environment, once it exists."""
        if os.name == "nt":
            return os.path.join(self.path, "Scripts", self.exec_name)
        return os.path.join(self.path, "bin", self.exec_name)

    def _host_interpreter(self) -> str:
        """The host interpreter to build this environment from.

        The one of the version somebody asked for, whichever name the host has it
        under. Where the host has none, the first it has at all, which is only
        ever named: '_create_locked' refuses to build from it.

        For a default, the one named for it where the host has that; failing
        that, whatever 'python3' is, and failing that the interpreter PartCAD
        itself is running on -- which always exists, and is the answer that needs
        no PATH at all. But one newer than sandbox_versions.MAX_PYTHON_VERSION_CAD
        only where the host has none that is not: the CAD stack has no wheel
        there, so a sandbox built from it renders nothing. PartCAD running on
        3.15, with 'python3' on PATH being that same 3.15, built every such
        sandbox from it and every part failed on "No module named 'OCP'". It
        looks for the others by name (see '_candidates_by_version').
        """
        candidates = self._candidates()
        for path, version in candidates:
            if self._suits(path, version):
                return path
        if isinstance(self.version, sandbox_versions.Default):
            for path, version in self._candidates_by_version():
                if self._suits(path, version):
                    return path
            # None the stack is built for, so one that will at least do as a Python.
            for path, version in candidates:
                if self._suits(path, version, cad=False):
                    return path
        return candidates[0][0]

    def _candidates(self) -> list:
        """The host's interpreters, best first, each with its version where its name says it."""
        found = []
        if os.name != "nt":
            named = [("python%s" % self.version, self.version), ("python3", None), ("python", None)]
            if self.version.count(".") > 1:
                # What an interpreter is installed under: "3.13", of a "3.13.1".
                named.insert(1, ("python%s" % sandbox_versions.major_minor(self.version), None))
            for name, version in named:
                path = shutil.which(name)
                if path is not None:
                    found.append((path, version))
        else:
            path = shutil.which(self.exec_name)
            if path is not None:
                found.append((path, None))
        found.append((sys.executable, None))
        return found

    def _candidates_by_version(self) -> list:
        """'python3.<minor>' for each version a CAD sandbox can be built from, nearest the one asked for first.

        The one asked for, then each after it up to the newest that will do, then each
        before it down to sandbox_versions.MIN_PYTHON_VERSION_CADQUERY: no
        lower than CadQuery's floor, below which part of the stack would not
        install either.

        Not on Windows, where an interpreter is not installed under its version's
        name; the 'py' launcher that knows them is not an interpreter to build a
        venv from.
        """
        if os.name == "nt":
            return []
        asked = sandbox_versions.major_minor_tuple(self.version)
        ceiling = sandbox_versions.major_minor_tuple(
            getattr(self.version, "maximum", None) or sandbox_versions.MAX_PYTHON_VERSION_CAD
        )
        floor = sandbox_versions.major_minor_tuple(sandbox_versions.MIN_PYTHON_VERSION_CADQUERY)
        minors = list(range(asked[1], ceiling[1] + 1)) + list(
            range(min(asked[1], ceiling[1] + 1) - 1, floor[1] - 1, -1)
        )
        found = []
        for minor in minors:
            version = "%d.%d" % (ceiling[0], minor)
            path = shutil.which("python" + version)
            if path is not None:
                found.append((path, version))
        return found

    def _suits(self, path: str, version, cad: bool = True) -> bool:
        """Whether this environment may be built from 'path': a Python that was asked for, or whose version is unknown.

        And, for a default, one the CAD stack can be installed on, unless 'cad'
        says that nothing better is to be had. Asked of the interpreter itself
        when its name does not say, and not remembered: what
        'interpreter_version' later asks is the environment's question, and this
        is only the choice of what to build it from.
        """
        if version is None:
            version = self._probe_version(path)
        if version is None:
            return True
        if not self._is_asked_for(version, path):
            return False
        if not (cad and isinstance(self.version, sandbox_versions.Default)):
            return True
        # What a default was narrowed to for the script it is for ('Default.maximum').
        newest = self.version.maximum
        if newest is not None and not sandbox_versions.is_at_least(newest, sandbox_versions.major_minor(version)):
            return False
        return sandbox_versions.carries_cad_stack(version)

    def interpreter_version(self) -> str:
        """The version of the interpreter the environment is, or is about to be, built from.

        Asked of it, and not read from the version asked for: a venv is made
        *from* an interpreter of the host's (see '_host_interpreter'), and
        everything version-dependent that the base installs is decided from this,
        since it is what pip resolves against.

        The environment's own interpreter once it exists, the host's until then;
        the two are the same Python, unless the host's changed since the
        environment was built, and then the environment's is the one that runs.
        Asked once per interpreter. The version asked for if it will not say, which
        is what was assumed before this was asked at all.
        """
        interpreter = self.venv_exec_path if os.path.exists(self.venv_exec_path) else self.host_exec_path
        # Keyed by path, so the environment's interpreter is asked afresh once
        # it appears -- possibly built by another process, from another
        # interpreter -- and one that would not say is not asked again, at up
        # to a minute a time, before every provisioning command.
        if interpreter not in self._interpreter_versions:
            self._interpreter_versions[interpreter] = self._probe_version(interpreter)
        actual = self._interpreter_versions[interpreter] or self.version
        # Provisioning isolates below 3.11, and whether it has to is a question
        # about this interpreter too (see 'provisioning_flags').
        self.python_provisioning_flags = runtime_python.provisioning_flags(actual)
        return actual

    def flags_for(self, cmd):
        # Learn the interpreter's version before the first provisioning command,
        # so the flags that command gets are the ones for the interpreter it runs.
        if cmd and cmd[0] == "-m":
            self.interpreter_version()
        return super().flags_for(cmd)

    def _create_locked(self) -> list:
        """The command that builds the environment, or an empty list.

        Empty when it is already there, which is the common case: an environment
        is built once and used by every render afterwards.
        """
        if os.path.exists(self.venv_exec_path):
            self.exec_path = self.venv_exec_path
            return []
        self.refuse_version(
            self.interpreter_version(), self.host_exec_path, "is built from an interpreter of the host's"
        )
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        # Built by the host's interpreter, so 'exec_path' has to be that one for
        # the length of this command and the environment's own one afterwards.
        self.exec_path = self.host_exec_path
        return ["-m", "venv", "--upgrade-deps", self.path]

    def _created(self, exitcode, stderr) -> None:
        """Accept the environment, or fail with what actually went wrong.

        'run_onced_locked' reports an exit code rather than raising, so a failed
        '-m venv' -- no ensurepip, a full disk, a directory that cannot be
        written -- would otherwise be stepped straight past. 'exec_path' would
        then name an interpreter that was never created, and the first thing the
        base does with it is install a package: the error the user sees would be
        that install failing on a missing file, with the creation failure that
        caused it nowhere in sight.
        """
        if exitcode != 0 or not os.path.exists(self.venv_exec_path):
            raise Exception(
                "Failed to create the '%s' sandbox at %s: %s"
                % (self.sandbox, self.path, (stderr or "").strip() or "'-m venv' exited with %s" % exitcode)
            )
        self.exec_path = self.venv_exec_path

    def _adopt(self) -> bool:
        if not os.path.exists(self.venv_exec_path):
            return False
        self.exec_path = self.venv_exec_path
        return True

    def once(self):
        if self.found_provisioned():
            return
        with self.sync_lock(write=True):
            command = self._create_locked()
            if command:
                with (
                    pc_logging.Action("Venv", self.version, self.path),
                    self.install_window(self.path, "creating the sandbox " + self.path),
                ):
                    exitcode, _, stderr = self.run_onced_locked(command)
                self._created(exitcode, stderr)
        # Outside the lock above rather than inside it: the base takes the same
        # lock, and it is a file lock rather than a re-entrant one.
        super().once()

    async def once_async(self):
        if self.found_provisioned():
            return
        async with self.async_lock(write=True):
            command = self._create_locked()
            if command:
                with (
                    pc_logging.Action("Venv", self.version, self.path),
                    self.install_window(self.path, "creating the sandbox " + self.path),
                ):
                    exitcode, _, stderr = await self.run_async_onced_locked(command)
                self._created(exitcode, stderr)
        await super().once_async()
