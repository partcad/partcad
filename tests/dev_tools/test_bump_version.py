#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`dev-tools/ci/bump-version.sh`: one bump for a burst of merges, none for nothing.

Run against a real `git` and a local repository standing in for GitHub; only
`bump-my-version` is a stand-in, which commits and tags as the real one does.
"""

import os
import pathlib
import shutil
import subprocess
import sys

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "dev-tools" / "ci" / "bump-version.sh"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "version-bump.yml"

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="a bash script, run on Linux runners only")

BUMP = """#!/bin/bash
set -e
part="${@: -1}"
IFS=. read -r major minor patch < version
case "$part" in
  major) new="$((major + 1)).0.0" ;;
  minor) new="$major.$((minor + 1)).0" ;;
  patch) new="$major.$minor.$((patch + 1))" ;;
esac
echo "$new" > version
message="Version $new"
while [ $# -gt 0 ]; do
  if [ "$1" = --message ]; then
    message="${2//'{new_version}'/$new}"
    message="${message//'{$PC_BUMP_CHANGES}'/"$PC_BUMP_CHANGES"}"
  fi
  shift
done
git commit -qam "$message"
git tag -a "$new" -m "$new"
"""


class Repository:
    def __init__(self, path):
        self.path = path
        self.origin = path / "origin.git"
        self.author = path / "author"
        self.runner = path / "runner"
        self.bin = path / "bin"
        self.bin.mkdir()
        (self.bin / "bump-my-version").write_text(BUMP)
        (self.bin / "bump-my-version").chmod(0o755)
        config = path / "gitconfig"
        config.write_text("[user]\n\tname = Test\n\temail = test@example.com\n[init]\n\tdefaultBranch = devel\n")
        self.env = dict(
            os.environ,
            PATH="%s%s%s" % (self.bin, os.pathsep, os.environ["PATH"]),
            GIT_CONFIG_GLOBAL=str(config),
            GIT_CONFIG_NOSYSTEM="1",
        )
        for name in [name for name in self.env if name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")]:
            del self.env[name]
        self.git(path, "init", "-q", "--bare", str(self.origin))
        self.git(path, "init", "-q", str(self.author))
        self.git(self.author, "remote", "add", "origin", str(self.origin))
        (self.author / "version").write_text("1.2.3\n")
        # The script as the bump's own checkout has it, so that "git reset
        # --hard" rewrites the file bash is reading.
        shutil.copy(SCRIPT, self.author / "bump-version.sh")
        self.git(self.author, "add", ".")
        self.land("Version 1.2.3")

    def git(self, where, *arguments):
        command = ["git", "-C", str(where), *arguments]
        return subprocess.run(command, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def land(self, subject):
        self.git(self.author, "commit", "-q", "--allow-empty", "-m", subject)
        self.git(self.author, "push", "-q", "origin", "HEAD:devel")
        return self.git(self.author, "rev-parse", "HEAD")

    def start(self, sha, quiet=0, max_wait=60):
        self.git(self.path, "clone", "-q", str(self.origin), str(self.runner))
        env = dict(
            self.env, TRIGGERING_SHA=sha, PC_BUMP_QUIET=str(quiet), PC_BUMP_MAX_WAIT=str(max_wait), PC_BUMP_POLL="1"
        )
        return subprocess.Popen(
            ["./bump-version.sh"],
            cwd=self.runner,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

    def bump(self, sha, **waits):
        process = self.start(sha, **waits)
        output, _ = process.communicate(timeout=120)
        return process.returncode, output

    def release(self):
        self.git(self.author, "push", "-q", "origin", "HEAD:main")

    def message(self):
        return self.git(self.origin, "log", "-1", "--format=%B", "devel")

    def subjects(self):
        return self.git(self.origin, "log", "--format=%s", "devel").splitlines()


@pytest.fixture
def repository(tmp_path):
    return Repository(tmp_path)


def test_a_merge_is_bumped_and_tagged(repository):
    sha = repository.land("A fix (#1)")
    status, output = repository.bump(sha)
    assert status == 0, output
    assert repository.subjects()[0] == "Version 1.2.4"
    assert repository.git(repository.origin, "rev-parse", "1.2.4^{commit}") == repository.git(
        repository.origin, "rev-parse", "devel"
    )


def test_the_message_lists_what_landed_since_the_last_release(repository):
    """Since the release, not the last bump: any bump may be the one that is released."""
    repository.land("In the last release (#1)")
    repository.land("Version updated from 1.2.3 to 1.2.4")
    repository.release()
    repository.land("A fix (#2)")
    repository.land("Version 1.2.5")
    repository.land("[SKIP] A note (#3)")
    sha = repository.land("Braces {x} & $HOME, 100% (#4)")
    status, output = repository.bump(sha)
    assert status == 0, output
    assert repository.message().split("\n", 1)[1] == (
        "\n- Braces {x} & $HOME, 100% (#4)\n- [SKIP] A note (#3)\n- A fix (#2)"
    )


def test_without_a_main_the_message_lists_what_landed_since_the_last_bump(repository):
    repository.land("An older one (#1)")
    repository.land("Version 1.2.4")
    sha = repository.land("A fix (#2)")
    status, output = repository.bump(sha)
    assert status == 0, output
    assert repository.message().split("\n", 1)[1] == "\n- A fix (#2)"


def test_a_title_does_not_stop_ci_for_the_bump(repository):
    repository.land("A typo [skip ci] (#1)")
    repository.land("Nested [[no ci]] (#3)")
    sha = repository.land("Another [CI Skip] (#2)")
    status, output = repository.bump(sha)
    assert status == 0, output
    assert repository.message().split("\n", 1)[1] == (
        "\n- Another (CI Skip) (#2)\n- Nested [(no ci)] (#3)\n- A typo (skip ci) (#1)"
    )


def test_a_title_that_only_starts_like_a_bump_is_not_one(repository):
    sha = repository.land("Version 1.2.4 of the format (#1)")
    status, output = repository.bump(sha)
    assert status == 0, output
    assert repository.message() == "Version 1.2.4\n\n- Version 1.2.4 of the format (#1)"


def test_a_merge_that_is_in_a_bump_already_gets_no_other(repository):
    sha = repository.land("A fix (#1)")
    repository.land("Version 1.2.4")
    before = repository.subjects()
    # A wait far longer than the test may take: there must be none.
    status, output = repository.bump(sha, quiet=600, max_wait=600)
    assert status == 0, output
    assert "Nothing to do" in output
    assert repository.subjects() == before


def test_what_asks_for_no_release_gets_none(repository):
    sha = repository.land("A fix (#1)")
    repository.land("Version 1.2.4")
    repository.land("[SKIP] A note (#2)")
    before = repository.subjects()
    status, output = repository.bump(sha)
    assert status == 0, output
    assert repository.subjects() == before


@pytest.mark.parametrize(
    "subjects, version",
    [
        (["[FEATURE] Colour (#1)", "A fix (#2)"], "1.3.0"),
        (["[MAJOR] Everything (#1)", "[FEATURE] Colour (#2)", "A fix (#3)"], "2.0.0"),
        (["Mentions [MAJOR] in passing (#1)"], "1.2.4"),
    ],
)
def test_the_largest_part_asked_for_is_what_moves(repository, subjects, version):
    for subject in subjects:
        sha = repository.land(subject)
    status, output = repository.bump(sha)
    assert status == 0, output
    assert repository.subjects()[0] == "Version " + version


def test_what_lands_while_it_waits_is_in_the_same_bump(repository):
    sha = repository.land("A fix (#1)")
    process = repository.start(sha, quiet=10)
    # Until the script has seen the tip it starts from; what lands before that
    # is simply part of it.
    assert any(line.startswith("Waiting for 'devel'") for line in process.stdout)
    repository.land("Another (#2)")
    output, _ = process.communicate(timeout=120)
    assert process.returncode == 0, output
    assert "waiting for it to be quiet again" in output
    assert repository.subjects()[:3] == ["Version 1.2.4", "Another (#2)", "A fix (#1)"]


def test_it_does_not_wait_for_ever(repository):
    sha = repository.land("A fix (#1)")
    status, output = repository.bump(sha, quiet=600, max_wait=2)
    assert status == 0, output
    assert "has not been quiet" in output
    assert repository.subjects()[0] == "Version 1.2.4"


def test_a_fetch_that_fails_is_no_evidence_of_quiet(repository):
    """Every fetch of the wait fails here, so it lasts as long as it may rather than ending quiet."""
    sha = repository.land("A fix (#1)")
    real = shutil.which("git")
    git = repository.bin / "git"
    git.write_text('#!/bin/sh\n[ "$1 $2" = "fetch --quiet" ] && exit 1\nexec "%s" "$@"\n' % real)
    git.chmod(0o755)
    status, output = repository.bump(sha, quiet=1, max_wait=4)
    assert status == 0, output
    assert "has not been quiet" in output


def test_a_history_that_cannot_be_read_is_not_nothing_to_do(repository):
    sha = repository.land("A fix (#1)")
    real = shutil.which("git")
    git = repository.bin / "git"
    git.write_text('#!/bin/sh\n[ "$1" = log ] && exit 128\nexec "%s" "$@"\n' % real)
    git.chmod(0o755)
    status, output = repository.bump(sha)
    assert status != 0, output
    assert "Nothing to do" not in output


@pytest.mark.parametrize("after", [[], ["Something else (#2)"]])
def test_a_merge_that_vanished_stops_it(repository, after):
    sha = repository.land("A fix (#1)")
    repository.git(repository.author, "reset", "-q", "--hard", "HEAD~1")
    repository.git(repository.author, "push", "-q", "--force", "origin", "HEAD:devel")
    for subject in after:
        repository.land(subject)
    before = repository.subjects()
    status, output = repository.bump(sha)
    assert status == 1, output
    assert "no longer in 'devel'" in output
    assert repository.subjects() == before


def test_the_workflow_runs_it_and_outlasts_the_wait():
    job = yaml.safe_load(WORKFLOW.read_text())["jobs"]["update_version_and_tag"]
    step = [step for step in job["steps"] if "bump-version.sh" in step.get("run", "")]
    assert len(step) == 1
    assert step[0]["env"] == {"TRIGGERING_SHA": "${{ github.sha }}"}
    assert job["timeout-minutes"] >= 45


def test_a_push_that_asks_for_no_bump_does_not_displace_one_that_does():
    """GitHub keeps one pending run per group, so a run that does nothing has to be in another."""
    workflow = yaml.safe_load(WORKFLOW.read_text())
    group = workflow["concurrency"]["group"]
    for condition in (
        "startsWith(github.event.head_commit.message, '[SKIP]')",
        "(startsWith(github.event.head_commit.message, 'Version ')"
        " && github.event.head_commit.author.name == 'github-actions[bot]')",
    ):
        assert condition in group
        assert "!" + condition in workflow["jobs"]["update_version_and_tag"]["if"]
    assert "github.sha" in group
    assert workflow["concurrency"]["cancel-in-progress"] is False
