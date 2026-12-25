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
import subprocess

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


# What the kinds that are not Kubernetes' own are held to: a gateway's, and a cloud's policies.
CRDS = "https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json"
# The oldest the chart is for, and the newest.
KUBERNETES = ("1.29.0", "1.34.0")


def kubernetes_takes(text, tmp_path, version=KUBERNETES[-1]):
    """That Kubernetes' own schemas have nothing to say of what a tool rendered, and that each of its kinds had one."""
    path = tmp_path / "rendered.yaml"
    path.write_text(text, encoding="utf-8")
    done = subprocess.run(
        [program("kubeconform"), "-strict", "-summary", "-kubernetes-version", version]
        + ["-schema-location", "default", "-schema-location", CRDS, str(path)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Skipped: 0" in done.stdout
