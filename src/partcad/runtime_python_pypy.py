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

from . import runtime_python_conda, telemetry

if typing.TYPE_CHECKING:
    from .context import Context


@telemetry.instrument()
class PyPyPythonRuntime(runtime_python_conda.CondaPythonRuntime):
    # Not forked from a zygote (see 'sandbox_zygote'): what PyPy makes of a
    # preloaded CAD stack and a fork without an exec has never been tried.
    FORK_WRAPPERS = False

    def __init__(self, ctx: "Context", version=None):
        super().__init__(ctx, version, variant="pypy")

        self.exec_name = "pypy" if os.name != "nt" else "pypy.exe"
        which = shutil.which(self.exec_name)
        if which is None:
            raise Exception(
                "ERROR: PartCAD is configured to use missing pypy to execute Python scripts (CadQuery, build123d etc)"
            )
        self.exec_path = which
