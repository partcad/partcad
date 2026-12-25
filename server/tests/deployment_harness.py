#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the tests of the deployment tooling share: where the files are, and the programs that read them.

A program that is not here skips the tests that need it, and says which. In CI it is a failure
(`PC_TEST_SERVER_TOOLS=1`): a job that skips what it is for says nothing.
"""

import os
import pathlib
import shutil

import pytest

SERVER = pathlib.Path(__file__).resolve().parents[1]
REPO_ROOT = SERVER.parent


def program(name, variable=None):
    """The path of a program this test needs, or a skip that names it."""
    path = os.environ.get(variable) if variable else None
    path = path or shutil.which(name)
    if path is None:
        missing = "%s is not here%s" % (name, " (%s names one)" % variable if variable else "")
        if os.environ.get("PC_TEST_SERVER_TOOLS") == "1":
            pytest.fail(missing)
        pytest.skip(missing)
    return path
