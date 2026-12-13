#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The snap: how it finds PartCAD's state, and how a release publishes it.

The snap used to point `PC_INTERNAL_STATE_DIR` at its own directory, which made
its `pc` a stranger to every daemon and cache another PartCAD on the machine had
made and -- the variable outranking the configuration -- deaf to
`pc system set internal-state-dir`. Nothing fails when that comes back: the snap
still installs and runs, in a directory of its own.

The publishing half has three places that have to agree about which snaps exist:
the recipe's platforms, the architectures the "Standalone" workflow packs on the
release path, and the ones "deploy.yml" checks and uploads. A snap packed and not
uploaded is a store that stays on the previous release for that architecture;
one uploaded and not packed is a release that fails after PyPI has published.
"""

import json
import pathlib
import re

import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"


def _yaml(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _deploy_jobs():
    return _yaml(WORKFLOWS / "deploy.yml")["jobs"]


def _run_scripts(job):
    return "\n".join(step.get("run", "") for step in job["steps"])


def test_the_snap_is_classic_and_leaves_the_state_directory_to_partcad():
    recipe = _yaml(REPO_ROOT / ".snapcraft.yaml")

    assert recipe["confinement"] == "classic"
    environments = [recipe.get("environment") or {}]
    environments += [(app or {}).get("environment") or {} for app in recipe.get("apps", {}).values()]
    for environment in environments:
        assert "PC_INTERNAL_STATE_DIR" not in environment


def test_the_snap_job_runs_on_the_release_path():
    job = _yaml(WORKFLOWS / "build-standalone.yml")["jobs"]["snap"]

    # `inputs.called` is set only when "deploy.yml" calls the workflow.
    assert "inputs.called" in job["if"]


def test_the_release_packs_checks_and_uploads_the_same_architectures():
    recipe_arches = set(_yaml(REPO_ROOT / ".snapcraft.yaml")["platforms"])

    standalone = _yaml(WORKFLOWS / "build-standalone.yml")
    # The release path is the deep tier, which is past the queue tier: it packs
    # SNAP_CORE and SNAP_QUEUE_ONLY together.
    packed = {leg["arch"] for key in ("SNAP_CORE", "SNAP_QUEUE_ONLY") for leg in json.loads(standalone["env"][key])}

    jobs = _deploy_jobs()
    checked = set(re.search(r"for arch in ([a-z0-9 ]+); do", _run_scripts(jobs["check-snap"])).group(1).split())
    uploaded = set(re.search(r"for arch in ([a-z0-9 ]+); do", _run_scripts(jobs["publish-snap"])).group(1).split())

    assert recipe_arches == packed == checked == uploaded


def test_the_snaps_are_checked_on_the_rehearsal_and_uploaded_only_after_the_release_is_approved():
    jobs = _deploy_jobs()
    check = jobs["check-snap"]
    publish = jobs["publish-snap"]

    assert check["needs"] == "build-standalone"
    assert "if" not in check, "the rehearsal on a version tag has to check the snaps too"
    assert "secrets." not in json.dumps(check)

    assert set(publish["needs"]) == {"check-snap", "publish-to-pypi"}
    assert publish["if"] == "github.ref == 'refs/heads/main'"
    # The environment that holds the store credentials, and admits only "main".
    assert publish["environment"]["name"] == "snap-store"
    script = _run_scripts(publish)
    assert "snapcraft upload" in script
    assert "--release=stable" in script
    assert any(
        step.get("env", {}).get("SNAPCRAFT_STORE_CREDENTIALS") == "${{ secrets.SNAPCRAFT_STORE_CREDENTIALS }}"
        for step in publish["steps"]
    )
