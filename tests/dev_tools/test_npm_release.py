#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How the npm packages in `web/` are published: `publish-npm` in `deploy.yml`.

npm trusts a workflow by its file name and its environment, and what goes wrong
there is seen only by a release: so what npm was told, and what keeps everybody
else's code away from the right to publish, is checked here.
"""

import json
import pathlib

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
WEB = ROOT / "web"
PACKAGES = json.loads((WEB / "package.json").read_text(encoding="utf-8"))["workspaces"]


def _jobs(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))["jobs"]


def test_npm_is_told_the_truth_about_who_publishes():
    """The file, the environment and the permission npm compares, as the documentation gives them."""
    job = _jobs("deploy.yml")["publish-npm"]
    assert job["environment"]["name"] == "npm"
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert job["if"] == "github.ref == 'refs/heads/main'"
    guide = (ROOT / "docs" / "source" / "contributing.rst").read_text(encoding="utf-8")
    assert "the workflow ``deploy.yml`` and the environment ``npm``" in guide


def test_what_was_tested_is_what_is_published():
    """After the approval, the tarballs of `npm.yml`, and nothing built again."""
    jobs = _jobs("deploy.yml")
    assert set(jobs["publish-npm"]["needs"]) == {"publish-to-pypi", "build-npm-packages"}
    assert jobs["build-npm-packages"]["uses"] == "./.github/workflows/npm.yml"
    uploaded = [
        step["with"]["name"]
        for step in _jobs("npm.yml")["build"]["steps"]
        if step.get("uses", "").startswith("actions/upload-artifact")
    ]
    downloaded = [
        step["with"]["name"]
        for step in jobs["publish-npm"]["steps"]
        if step.get("uses", "").startswith("actions/download-artifact")
    ]
    assert uploaded == downloaded == ["partcad-npm"]


def test_nobody_elses_code_runs_where_it_could_publish():
    commands = [step["run"] for step in _jobs("deploy.yml")["publish-npm"]["steps"] if "run" in step]
    assert commands == [
        'npm install --global "npm@${NPM_VERSION}"',
        "node web/scripts/publish.mjs npm-packages",
    ]
    text = (WORKFLOWS / "npm.yml").read_text(encoding="utf-8")
    assert "secrets." not in text and "id-token" not in text


@pytest.mark.parametrize("name", PACKAGES)
def test_a_package_can_be_published(name):
    """npm refuses a package whose `repository` is not the one it is published from."""
    manifest = json.loads((WEB / name / "package.json").read_text(encoding="utf-8"))
    assert manifest["repository"]["url"] == "git+https://github.com/partcad/partcad.git"
    assert manifest["repository"]["directory"] == "web/" + name
    assert manifest["publishConfig"] == {"access": "public"}
    assert not {"install", "postinstall", "preinstall"} & manifest["scripts"].keys()
