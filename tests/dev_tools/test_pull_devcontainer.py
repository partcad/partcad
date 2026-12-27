#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`dev-tools/ci/pull-devcontainer.sh`: a release with no dev container image fails nobody.

One job of one run publishes the image `.devcontainer/devcontainer.json` pins.
Twice it did not, and every job that starts the dev container then failed on
every branch at that version.
"""

import os
import pathlib
import re
import subprocess
import sys

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "dev-tools" / "ci" / "pull-devcontainer.sh"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "test-dev.yml"
DEVCONTAINER_JSON = REPO_ROOT / ".devcontainer" / "devcontainer.json"
PINNED = re.search(r'"image": "([^"]+)"', DEVCONTAINER_JSON.read_text(encoding="utf-8")).group(1)
OWN = PINNED + "-my_branch"

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="a POSIX script, run on Linux runners only")

# Answers each "docker pull" with the next line of the file named after the
# image's tag, and the last of them from then on.
DOCKER = """#!/bin/sh
echo "$*" >> "%(calls)s"
[ "$1" = pull ] || exit 0
answers="%(answers)s/${2##*:}"
answer="$(head -n 1 "$answers")"
[ "$(wc -l < "$answers")" -gt 1 ] && sed -i 1d "$answers"
[ "$answer" = ok ] && exit 0
echo "Error response from daemon: $answer" >&2
exit 1
"""


def _pull(tmp_path, pinned, own, image=OWN):
    calls = tmp_path / "calls"
    calls.write_text("")
    answers = tmp_path / "answers"
    answers.mkdir()
    for name, lines in ((OWN, own), (PINNED, pinned)):
        (answers / name.rpartition(":")[2]).write_text("".join(line + "\n" for line in lines))
    docker = tmp_path / "docker"
    docker.write_text(DOCKER % {"calls": calls, "answers": answers})
    docker.chmod(0o755)
    env = dict(os.environ, PATH="%s%s%s" % (tmp_path, os.pathsep, os.environ["PATH"]), PC_PULL_DELAYS="0 0")
    result = subprocess.run([str(SCRIPT), image], env=env, capture_output=True, text=True, timeout=60)
    return result, calls.read_text().splitlines()


@posix_only
def test_the_pinned_image_is_used_when_it_is_there(tmp_path):
    result, calls = _pull(tmp_path, ["ok"], ["ok"])
    assert result.returncode == 0, result.stderr
    assert calls == ["pull " + PINNED]
    assert "::" not in result.stdout


@posix_only
def test_a_pull_that_fails_for_a_moment_is_tried_again(tmp_path):
    result, calls = _pull(tmp_path, ["503 Service Unavailable", "ok"], ["ok"])
    assert result.returncode == 0, result.stderr
    assert calls == ["pull " + PINNED] * 2


@posix_only
@pytest.mark.parametrize("missing", ["manifest unknown", "ghcr.io/partcad/partcad-devcontainer:1: not found"])
def test_the_image_this_run_built_stands_in_for_a_missing_one(tmp_path, missing):
    result, calls = _pull(tmp_path, [missing], ["ok"])
    assert result.returncode == 0, result.stderr
    assert calls == ["pull " + PINNED, "pull " + OWN, "tag %s %s" % (OWN, PINNED)]


@posix_only
@pytest.mark.parametrize("image", [OWN, PINNED])
def test_it_is_built_here_when_there_is_neither(tmp_path, image):
    """A pull request from a fork cannot publish what it built, so there is nothing to stand in."""
    result, calls = _pull(tmp_path, ["manifest unknown"], ["manifest unknown"], image)
    assert result.returncode == 0, result.stderr
    assert calls[-1] == "build --tag %s %s" % (PINNED, REPO_ROOT / ".devcontainer")
    assert len(calls) == (3 if image == OWN else 2)


@posix_only
def test_a_registry_that_stays_down_is_given_up_on(tmp_path):
    result, calls = _pull(tmp_path, ["503"], ["503"])
    assert result.returncode == 0, result.stderr
    assert calls[:6] == ["pull " + PINNED] * 3 + ["pull " + OWN] * 3
    assert calls[6].startswith("build ")


def test_every_job_that_starts_the_dev_container_asks_for_its_image_first():
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    checked = 0
    for name, job in jobs.items():
        steps = job.get("steps", [])
        starts = [
            index
            for index, step in enumerate(steps)
            if step.get("uses", "").startswith("devcontainers/ci@")
            and step["with"]["configFile"] == ".devcontainer/devcontainer.json"
        ]
        if not starts:
            continue
        pulls = [index for index, step in enumerate(steps) if "pull-devcontainer.sh" in step.get("run", "")]
        logins = [index for index, step in enumerate(steps) if step.get("uses", "").startswith("docker/login-action@")]
        assert pulls and logins[0] < pulls[0] < starts[0], name
        assert "outputs.IMAGE_TAG" in steps[pulls[0]]["env"]["IMAGE"], name
        checked += 1
    assert checked == 4
