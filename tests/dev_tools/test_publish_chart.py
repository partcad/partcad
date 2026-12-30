#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a release does with the chart of the PartCAD server, against a `helm` that answers as the registry would."""

import os
import pathlib
import subprocess
import sys

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "dev-tools" / "ci" / "publish-chart.sh"
REF = "ghcr.io/partcad/charts/partcad-server"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="a script of a Linux runner's")

HELM = """#!/bin/bash
echo "$*" >>"$ASKED"
case "$1 $2" in
  "lint --strict") ;;
  "package "*) touch "$4/partcad-server-$CHART_VERSION.tgz" ;;
  "push "*) touch "$PUSHED" ;;
  "show chart")
    case "$3" in
      oci://*)
        if [ -n "${HELM_REGISTRY_CONFIG:-}" ]; then [ -z "$PRIVATE" ] || { echo "Error: denied" >&2; exit 1; }; fi
        [ -e "$PUSHED" ] || { echo "Error: $REGISTRY_SAYS" >&2; exit 1; }
        ;;
      *) printf 'appVersion: %s\\n' "$CHART_VERSION" ;;
    esac ;;
  *) exit 9 ;;
esac
"""


def _release(tmp_path, version="1.2.3", push="true", chart="1.2.3", published=False, says=None, private=False):
    programs = tmp_path / "bin"
    programs.mkdir(exist_ok=True)
    (programs / "helm").write_text(HELM, encoding="utf-8")
    (programs / "helm").chmod(0o755)
    pushed, asked = tmp_path / "pushed", tmp_path / "asked"
    if published:
        pushed.touch()
    asked.write_text("", encoding="utf-8")
    env = {key: value for key, value in os.environ.items() if not key.startswith(("HELM_", "PC_"))}
    env.update(
        PATH="%s:%s" % (programs, env["PATH"]),
        ASKED=str(asked),
        PUSHED=str(pushed),
        CHART_VERSION=chart,
        PRIVATE="yes" if private else "",
        REGISTRY_SAYS=says or 'failed to perform "FetchReference" on source: %s:%s: not found' % (REF, version),
        PC_PUSH=push,
    )
    done = subprocess.run(
        ["bash", str(SCRIPT), version], env=env, capture_output=True, text=True, check=False, timeout=60
    )
    return done, [line for line in asked.read_text(encoding="utf-8").splitlines() if line.startswith("push ")]


def test_a_chart_that_is_not_there_is_pushed_and_then_anybody_s(tmp_path):
    done, pushes = _release(tmp_path)
    assert done.returncode == 0, done.stderr
    [push] = pushes
    assert push.endswith("/partcad-server-1.2.3.tgz oci://ghcr.io/partcad/charts")


def test_a_tag_is_a_rehearsal(tmp_path):
    done, pushes = _release(tmp_path, push="false")
    assert done.returncode == 0 and not pushes


def test_what_is_published_is_left_as_it_is(tmp_path):
    done, pushes = _release(tmp_path, published=True)
    assert done.returncode == 0 and not pushes and "is left as it is" in done.stdout


@pytest.mark.parametrize("says", ["response status code 403: denied", "dial tcp: i/o timeout", "config: not found"])
def test_an_answer_that_is_not_not_found_pushes_nothing(tmp_path, says):
    done, pushes = _release(tmp_path, says=says)
    assert done.returncode == 1 and not pushes and says in done.stderr


def test_a_chart_of_another_release_is_not_this_one_s(tmp_path):
    done, pushes = _release(tmp_path, chart="1.2.2")
    assert done.returncode == 1 and not pushes


def test_a_package_nobody_can_pull_is_found_out(tmp_path):
    done, _ = _release(tmp_path, private=True)
    assert done.returncode == 1 and "public" in done.stderr


def test_it_is_published_after_the_image_it_installs():
    jobs = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8"))["jobs"]
    job = jobs["publish-chart"]
    assert "publish-image" in job["needs"]
    [step] = [step for step in job["steps"] if "publish-chart.sh" in step.get("run", "")]
    assert step["env"]["PC_PUSH"] == "${{ github.ref == 'refs/heads/main' }}"
