#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2023-12-30
#
# Licensed under Apache License, Version 2.0.

import os
import shutil
import typing

from . import runtime_python, telemetry

if typing.TYPE_CHECKING:
    from .context import Context


@telemetry.instrument()
class NonePythonRuntime(runtime_python.PythonRuntime):
    exec_name: str

    def __init__(self, ctx: "Context", version=None):
        super().__init__(ctx, "none", version)

        which = shutil.which("python")
        if which is not None:
            self.exec_path = which
        else:
            which3 = shutil.which("python3")
            if which3 is not None:
                self.exec_path = which3
            else:
                self.exec_path = which

        # What 'exec_path' answered when asked its 'major.minor'; see 'interpreter_version'.
        self._interpreter_version = None

    def interpreter_version(self) -> str:
        """The version of the interpreter on PATH, which is the only one this can run.

        Asked for 3.11 - the default - on a host with 3.14, deciding from the
        request installed 'backports.zstd', which has no release for 3.14, and
        nothing rendered. Asked of the interpreter once; the version asked for
        if there is none, or it will not say.
        """
        if self._interpreter_version is None:
            probed = self._probe_version(self.exec_path) if self.exec_path else None
            self._interpreter_version = probed or self.version
        return self._interpreter_version

    def _refuse_another_version(self) -> None:
        self.refuse_version(
            self.interpreter_version(), self.exec_path, "runs the Python on PATH", "a 'python' that is %s"
        )

    def once(self):
        self._refuse_another_version()
        os.makedirs(self.path, exist_ok=True)
        super().once()

    async def once_async(self):
        self._refuse_another_version()
        os.makedirs(self.path, exist_ok=True)
        await super().once_async()
