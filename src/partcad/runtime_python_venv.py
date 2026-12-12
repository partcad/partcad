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
choose an interpreter version -- a venv is made *from* an interpreter, so what
the host has is what a package gets -- and it says so when the host's version is
not the one asked for, rather than quietly rendering on the wrong one.
"""

import os
import shutil
import subprocess
import sys

from . import logging as pc_logging
from . import runtime_python, sandbox_versions, telemetry


@telemetry.instrument()
class VenvPythonRuntime(runtime_python.PythonRuntime):
    def __init__(self, ctx, version=None):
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

        The one named for the version asked for where the host has it, so a
        package that asks for 3.11 gets 3.11 on a host that has several. Failing
        that, whatever 'python3' is, and failing that the interpreter PartCAD
        itself is running on -- which always exists, and is the answer that needs
        no PATH at all.

        Except that a sandbox carrying the CAD stack passes over any of those
        that is newer than sandbox_versions.MAX_PYTHON_VERSION_CAD while the
        host has one that is not: the stack has no wheel there, so a sandbox
        built from it renders nothing. PartCAD running on 3.15, with 'python3'
        on PATH being that same 3.15, built every such sandbox from it and every
        part failed on "No module named 'OCP'". It looks for the others by
        name (see '_candidates_by_version'), and only when the host has none of
        them settles for the first of the above -- which then fails installing
        the stack, saying so.
        """
        candidates = self._candidates()
        if self.carries_cad_stack:
            for path, version in candidates:
                if self._renders_on(path, version):
                    return path
            for path, version in self._candidates_by_version():
                if self._renders_on(path, version):
                    return path
        return candidates[0][0]

    def _candidates(self) -> list:
        """The host's interpreters, best first, each with its version where its name says it."""
        found = []
        if os.name != "nt":
            for name, version in (("python%s" % self.version, self.version), ("python3", None), ("python", None)):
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

        The one asked for, then each after it up to the CAD ceiling, then each
        before it down to sandbox_versions.MIN_PYTHON_VERSION_CADQUERY: newer
        first, because a version is asked for as a floor more often than as a
        ceiling, and no lower than CadQuery's floor, below which part of the
        stack would not install either. A version asked for with a patch
        component ("3.13.1") is looked for by its "3.13", which is the name an
        interpreter is installed under.

        Not on Windows, where an interpreter is not installed under its version's
        name; the 'py' launcher that knows them is not an interpreter to build a
        venv from.
        """
        if os.name == "nt":
            return []
        try:
            asked = sandbox_versions.major_minor_tuple(self.version)
        except ValueError:
            asked = sandbox_versions.major_minor_tuple(sandbox_versions.DEFAULT_PYTHON_VERSION)
        ceiling = sandbox_versions.major_minor_tuple(sandbox_versions.MAX_PYTHON_VERSION_CAD)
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

    def _renders_on(self, path: str, version) -> bool:
        """Whether the CAD stack can be installed on 'path': at or below the ceiling, or of a version unknown.

        Asked of the interpreter itself when its name does not say, and not
        remembered: what 'interpreter_version' later asks is the environment's
        question, and this is only the choice of what to build it from.
        """
        if version is None:
            version = self._probe_version(path)
        return version is None or sandbox_versions.carries_cad_stack(version)

    def _probe_version(self, interpreter: str) -> str | None:
        """Ask 'interpreter' its 'major.minor', or None if it would not say."""
        try:
            return (
                subprocess.run(
                    [interpreter, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                    capture_output=True,
                    text=True,
                    # Python prints in the locale's encoding, which text mode reads it
                    # in; a byte that comes out wrong is no reason to fail.
                    errors="replace",
                    timeout=60,
                ).stdout.strip()
                or None
            )
        except Exception as e:
            pc_logging.debug("Could not ask %s its version: %s" % (interpreter, e))
            return None

    def interpreter_version(self) -> str:
        """The version of the interpreter the environment is, or is about to be, built from.

        Not the version asked for: a venv is made *from* an interpreter, and the
        host's is what this one gets (see '_host_interpreter'). Everything
        version-dependent that the base installs is decided from this, since it
        is what pip resolves against -- asked for 3.11 on a host with only 3.14,
        deciding from the request installed 'backports.zstd', which has no
        release for 3.14, and the command failed on pip after its work was done.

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

    def _report_version(self) -> None:
        """Say so when the host cannot give the version that was asked for.

        Once per sandbox, and a warning rather than a refusal: rendering on
        3.12 when a package asked for 3.11 usually works, and refusing to render
        at all is worse than saying which interpreter did it. What is installed
        follows the interpreter rather than the request (see
        'interpreter_version'), so the warning is about the rendering alone.
        """
        actual = self.interpreter_version()
        if actual != self.version:
            message = (
                "Python %s was asked for and this host has %s; the '%s' sandbox is built from the host's"
                " interpreter, so %s is what this renders on. Install conda for a sandbox that can provision"
                " an interpreter of its own." % (self.version, actual, self.sandbox, actual)
            )
            if self.carries_cad_stack and not sandbox_versions.carries_cad_stack(actual):
                # What will fail next is pip, on the first package of the stack,
                # saying only that it found no version of it.
                message += (
                    " The CAD packages PartCAD pins are built for Python %s at the newest, so they cannot be"
                    " installed on %s: a Python %s or older on PATH would do as well."
                    % (sandbox_versions.MAX_PYTHON_VERSION_CAD, actual, sandbox_versions.MAX_PYTHON_VERSION_CAD)
                )
            pc_logging.warning(message)

    def _create_locked(self) -> list:
        """The command that builds the environment, or an empty list.

        Empty when it is already there, which is the common case: an environment
        is built once and used by every render afterwards.
        """
        if os.path.exists(self.venv_exec_path):
            self.exec_path = self.venv_exec_path
            return []
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self._report_version()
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

    def once(self):
        if self.provisioned:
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
        if self.provisioned:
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
