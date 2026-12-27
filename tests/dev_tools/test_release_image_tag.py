#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`dev-tools/ci/release-image-tag.sh`: a release waits for the images "devel" is still publishing."""

import os
import pathlib
import subprocess
import sys

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "dev-tools" / "ci" / "release-image-tag.sh"
MOVING = "ghcr.io/partcad/partcad-container-python:py3.15-arm64"
RELEASE = "ghcr.io/partcad/partcad-container-python:1.2.3-py3.15-arm64"
INSPECT = "buildx imagetools inspect " + RELEASE
CREATE = "buildx imagetools create --tag %s %s" % (MOVING, RELEASE)

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="a POSIX script, run on Linux runners only")


def _release(tmp_path, missing, *arguments, wait="60"):
    """Run the script against a registry whose image is missing the first `missing` times; the result and the calls."""
    calls = tmp_path / "calls"
    calls.write_text("")
    docker = tmp_path / "docker"
    docker.write_text(
        '#!/bin/sh\necho "$*" >> "%s"\n[ "$3" = create ] && exit 0\n'
        '[ "$(wc -l < "%s")" -gt %d ] && exit 0\necho "ERROR: not found" >&2\nexit 1\n' % (calls, calls, missing)
    )
    docker.chmod(0o755)
    env = dict(
        os.environ,
        PATH="%s%s%s" % (tmp_path, os.pathsep, os.environ["PATH"]),
        PC_IMAGE_WAIT=wait,
        PC_IMAGE_POLL="0",
    )
    result = subprocess.run([str(SCRIPT), *arguments], env=env, capture_output=True, text=True, timeout=60)
    return result, calls.read_text().splitlines()


@posix_only
def test_an_image_that_is_there_is_released_at_once(tmp_path):
    result, calls = _release(tmp_path, 0, MOVING, RELEASE)
    assert result.returncode == 0, result.stderr
    assert calls == [INSPECT, CREATE]
    assert "Waiting" not in result.stdout


@posix_only
def test_an_image_still_being_published_is_waited_for(tmp_path):
    result, calls = _release(tmp_path, 3, MOVING, RELEASE)
    assert result.returncode == 0, result.stderr
    assert calls == [INSPECT] * 4 + [CREATE]
    assert result.stdout.count("Waiting") == 1


@posix_only
def test_an_image_that_never_comes_fails_and_moves_nothing(tmp_path):
    result, calls = _release(tmp_path, 1000, MOVING, RELEASE, wait="0")
    assert result.returncode == 1
    assert calls == [INSPECT]
    assert RELEASE in result.stderr and "not found" in result.stderr


@posix_only
def test_both_tags_are_needed(tmp_path):
    result, calls = _release(tmp_path, 0, MOVING)
    assert result.returncode == 2
    assert calls == []


def test_the_release_step_goes_through_the_script():
    """A bare 'imagetools create' there is a release that does not wait."""
    text = (REPO_ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    steps = yaml.safe_load(text)["jobs"]["build-containers"]["steps"]
    (step,) = [step for step in steps if step.get("name") == "Release the Python sandbox images"]
    assert step["run"].count("dev-tools/ci/release-image-tag.sh") == 2
    assert "imagetools create" not in step["run"]
