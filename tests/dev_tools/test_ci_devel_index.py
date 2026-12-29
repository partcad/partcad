#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""CI on any branch but `main` reads the public index's `devel`.

A wheel or a bundle reads the index's `main` unless told otherwise, and that is
what most CI jobs install. So a package corrected in the index's `devel` went on
failing PartCAD's `devel`, where the two are developed together, until the index
was released. `PC_DEVEL_INDEX` is what tells it otherwise, and it has to be said
in each workflow, since a called one inherits no `env`, and again to each
container, which inherits none either.
"""

import pathlib
import re

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"

# True on a pull request ("refs/pull/<n>/merge"), a merge group and a tag too.
NOT_MAIN = "${{ github.ref != 'refs/heads/main' }}"

# `pc` as a command, the module behind it, or a suite that runs either.
RUNS_PC = re.compile(
    r"(?:^|[\s(;&|])(?:pc|pytest|behave)(?:\)|\s+[-a-z\\])|partcad_cli\.click\.command|test-partcad-image\.sh",
)

# These run the word without PartCAD ever loading a package in them:
EXEMPT = {
    "browsers.yml": "tests of the browser extension",
    "deploy.yml": "'pc version', of the wheel being released",
}


def _load(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _scripts(workflow):
    """Every script of every step, without the comments in it."""
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            script = step.get("run") or (step.get("with") or {}).get("runCmd") or ""
            yield step, "\n".join(line for line in script.splitlines() if not line.lstrip().startswith("#"))


def _running_pc():
    names = sorted(path.name for path in WORKFLOWS.glob("*.yml"))
    return [name for name in names if any(RUNS_PC.search(script) for _, script in _scripts(_load(name)))]


def test_the_workflows_that_run_pc_are_found():
    assert {"build.yml", "build-standalone.yml", "build-ide-standalone.yml", "test.yml", "test-dev.yml"} <= set(
        _running_pc()
    )


@pytest.mark.parametrize("name", [name for name in _running_pc() if name not in EXEMPT])
def test_a_workflow_that_runs_pc_says_which_index(name):
    assert (_load(name).get("env") or {}).get("PC_DEVEL_INDEX") == NOT_MAIN


def test_the_dev_container_is_told_too():
    steps = [
        step
        for step, script in _scripts(_load("test-dev.yml"))
        if str(step.get("uses", "")).startswith("devcontainers/ci@") and RUNS_PC.search(script)
    ]
    assert len(steps) >= 3
    for step in steps:
        assert "PC_DEVEL_INDEX=${{ env.PC_DEVEL_INDEX }}" in step["with"].get("env", ""), step["name"]


def test_the_partcad_image_is_told_too():
    script = (REPO_ROOT / "dev-tools" / "ci" / "test-partcad-image.sh").read_text(encoding="utf-8")
    assert re.search(r"run_in\(\) \{.*?-e PC_DEVEL_INDEX.*?\n\}", script, re.DOTALL)
    assert '-e PC_DEVEL_INDEX "${PC_IMAGE}" mcp' in script
