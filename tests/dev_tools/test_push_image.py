#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`dev-tools/ci/push-image.sh`: a push ghcr.io fails at random is tried again.

`docker push` asks for each layer right after uploading it, ghcr.io sometimes
answers 404, and docker gives the whole push up over that one answer ("unknown
blob"). The run that bumps the version is the only one that publishes a
release's images, so one such answer used to cost the release its image.
"""

import os
import pathlib
import shutil
import subprocess
import sys

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "dev-tools" / "ci" / "push-image.sh"
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
IMAGE = "ghcr.io/partcad/partcad-container-kicad:1.2.3"

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="a POSIX script, run on Linux runners only")


def _push(tmp_path, failures, *arguments, delays="0 0 0"):
    """Run the script against a `docker` that fails the first `failures` times; return the result and the calls."""
    calls = tmp_path / "calls"
    calls.write_text("")
    docker = tmp_path / "docker"
    docker.write_text(
        '#!/bin/sh\necho "$*" >> "%s"\n[ "$(wc -l < "%s")" -gt %d ] && exit 0\necho "unknown blob" >&2\nexit 7\n'
        % (calls, calls, failures)
    )
    docker.chmod(0o755)
    env = dict(os.environ, PATH="%s%s%s" % (tmp_path, os.pathsep, os.environ["PATH"]), PC_PUSH_DELAYS=delays)
    result = subprocess.run([str(SCRIPT), *arguments], env=env, capture_output=True, text=True, timeout=60)
    return result, calls.read_text().splitlines()


@posix_only
def test_a_push_that_works_is_made_once(tmp_path):
    result, calls = _push(tmp_path, 0, IMAGE)
    assert result.returncode == 0, result.stderr
    assert calls == ["push " + IMAGE]
    assert "::" not in result.stdout + result.stderr


@posix_only
def test_a_push_that_fails_is_tried_again(tmp_path):
    result, calls = _push(tmp_path, 2, IMAGE)
    assert result.returncode == 0, result.stderr
    assert calls == ["push " + IMAGE] * 3
    assert result.stdout.count("::warning::") == 2


@posix_only
def test_the_last_attempt_counts(tmp_path):
    result, calls = _push(tmp_path, 3, IMAGE)
    assert result.returncode == 0, result.stderr
    assert len(calls) == 4


@posix_only
def test_a_push_that_never_works_fails_with_dockers_own_status(tmp_path):
    """A job that published nothing has to be red: what waits for it is about to look for the image."""
    result, calls = _push(tmp_path, 100, IMAGE)
    assert result.returncode == 7
    assert len(calls) == 4
    assert "::error::" in result.stderr


@posix_only
@pytest.mark.skipif(not shutil.which("timeout"), reason="no 'timeout' command, as on macOS")
def test_a_push_that_hangs_is_tried_again(tmp_path, monkeypatch):
    """0.10.151 has no dev container image because one push said nothing until its job was cancelled."""
    monkeypatch.setenv("PC_PUSH_TIMEOUT", "2")
    calls = tmp_path / "calls"
    docker = tmp_path / "docker"
    docker.write_text(
        '#!/bin/sh\necho "$*" >> "%s"\n[ "$(wc -l < "%s")" -gt 1 ] && exit 0\nexec sleep 50\n' % (calls, calls)
    )
    docker.chmod(0o755)
    monkeypatch.setenv("PATH", "%s%s%s" % (tmp_path, os.pathsep, os.environ["PATH"]))
    monkeypatch.setenv("PC_PUSH_DELAYS", "0")
    result = subprocess.run([str(SCRIPT), IMAGE], capture_output=True, text=True, timeout=40)
    assert result.returncode == 0, result.stderr
    assert calls.read_text().splitlines() == ["push " + IMAGE] * 2
    assert result.stdout.count("::warning::") == 1


@posix_only
def test_it_does_not_push_nothing(tmp_path):
    for arguments in ((), ("",)):
        result, calls = _push(tmp_path, 0, *arguments)
        assert result.returncode == 2
        assert calls == []


def test_no_workflow_leaves_a_push_to_devcontainers_ci():
    """That action pushes once, in a post-job step nothing can repeat."""
    found = []
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in (yaml.safe_load(workflow.read_text(encoding="utf-8")).get("jobs") or {}).items():
            for step in job.get("steps") or []:
                if str(step.get("uses", "")).startswith("devcontainers/ci"):
                    found.append((workflow.name, name, step["with"].get("push")))
    assert found, "no step uses devcontainers/ci any more"
    assert [f for f in found if f[2] != "never"] == []
