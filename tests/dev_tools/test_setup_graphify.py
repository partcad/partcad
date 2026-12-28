#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`dev-tools/setup-graphify.sh`: optional, local, and kept out of everybody's way.

It is run as a dev container is created and by `dev-tools/setup-native.sh`, and
nothing but a coding agent uses what it sets up: where it fails, both go on.
"""

import pathlib
import re
import shutil
import subprocess
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "dev-tools" / "setup-graphify.sh"
VERSION = re.search(r'GRAPHIFY_VERSION="([^"]+)"', SCRIPT.read_text(encoding="utf-8")).group(1)

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="a shell script, for the dev container and POSIX hosts")

# What the script runs besides what it looks for: no Python, uv, conda or rg.
TOOLS = ("bash", "env", "sed", "head", "dirname", "id")

GRAPHIFY = """#!/bin/sh
[ "$1" = --version ] && echo "graphify %s" && exit 0
echo "$GRAPHIFY_BACKEND $*" >> "%s"
"""


@pytest.fixture
def checkout(tmp_path):
    """A checkout holding nothing but the script, and a machine holding nothing but what the script assumes."""
    (tmp_path / "repo" / "dev-tools").mkdir(parents=True)
    shutil.copy(SCRIPT, tmp_path / "repo" / "dev-tools")
    (tmp_path / "bin").mkdir()
    for tool in TOOLS:
        (tmp_path / "bin" / tool).symlink_to(shutil.which(tool))
    return tmp_path


def _run(checkout, *arguments):
    env = {"HOME": str(checkout / "home"), "PATH": str(checkout / "bin")}
    script = checkout / "repo" / "dev-tools" / SCRIPT.name
    return subprocess.run([str(script), *arguments], env=env, capture_output=True, text=True, timeout=60)


def _install(checkout, version=VERSION):
    """A graphify where the script puts one, writing down what it is asked for; returns where."""
    calls = checkout / "calls"
    command = checkout / "home" / ".local" / "bin" / "graphify"
    command.parent.mkdir(parents=True)
    command.write_text(GRAPHIFY % (version, calls))
    command.chmod(0o755)
    (checkout / "bin" / "rg").symlink_to(shutil.which("true"))
    return calls


@posix_only
def test_the_graph_is_built_once_and_then_updated_and_no_model_is_asked(checkout):
    calls = _install(checkout)
    assert _run(checkout).returncode == 0
    assert calls.read_text().splitlines() == ["none extract . --code-only"]

    (checkout / "repo" / "graphify-out").mkdir()
    (checkout / "repo" / "graphify-out" / "graph.json").write_text("{}")
    assert _run(checkout).returncode == 0
    assert calls.read_text().splitlines()[1:] == ["none update ."]


@posix_only
def test_the_command_alone_builds_no_graph(checkout):
    calls = _install(checkout)
    assert _run(checkout, "--install").returncode == 0
    assert not calls.exists()


@posix_only
@pytest.mark.parametrize("version", [None, "0.0.1"])
def test_a_machine_that_cannot_have_it_is_told_what_it_needs(checkout, version):
    """Another version of it does not do: the notes are about the pinned one."""
    calls = _install(checkout, version) if version else checkout / "calls"
    result = _run(checkout)
    assert result.returncode != 0
    assert "needs Python 3.11.5" in result.stderr
    assert not calls.exists()


def test_neither_environment_fails_without_it():
    native = (REPO_ROOT / "dev-tools" / "setup-native.sh").read_text(encoding="utf-8")
    assert "if ! ./dev-tools/setup-graphify.sh; then" in native

    # The command is JSON in a file with comments, and has no quote of its own.
    devcontainer = (REPO_ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8")
    command = re.search(r'^\s*"Graphify": "([^"]+)"', devcontainer, re.MULTILINE).group(1)
    assert "./dev-tools/setup-graphify.sh; } || echo " in command
    # Every CI job that starts the dev container would wait for it.
    assert command.startswith("[ -n '${localEnv:CI}' ] || ")


def test_the_tests_stay_out_of_the_graph():
    """Their stand-ins for PartCAD's classes make Graphify follow no type hint at all (docs/notes/graphify.md)."""
    ignored = (REPO_ROOT / ".graphifyignore").read_text(encoding="utf-8").splitlines()
    assert "/tests/" in ignored
    assert "/src/" not in ignored
