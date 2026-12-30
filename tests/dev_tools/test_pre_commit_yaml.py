#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the `check-yaml` hook would say of the YAML under `server/`, for a machine that has no pre-commit.

A template of a chart, or a tag of a tool's own, is no YAML to the hook, and is found in CI alone otherwise.
"""

import pathlib
import re

import pytest
import yaml

ruamel = pytest.importorskip("ruamel.yaml")

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


def _excluded():
    config = yaml.safe_load((REPO_ROOT / "dev-tools" / "pre-commit-config.yaml").read_text(encoding="utf-8"))
    [hook] = [hook for repo in config["repos"] for hook in repo["hooks"] if hook["id"] == "check-yaml"]
    # What the hook would do otherwise with an option of its own is not what is read here.
    assert not hook.get("args")
    return re.compile(hook["exclude"])


def _files(directory):
    found = [path for path in (REPO_ROOT / directory).rglob("*") if path.suffix in (".yaml", ".yml")]
    return sorted(str(path.relative_to(REPO_ROOT).as_posix()) for path in found if ".terraform" not in str(path))


def test_every_file_under_server_is_yaml_to_the_hook():
    excluded = _excluded()
    read = [name for name in _files("server") if not excluded.search(name)]
    assert len(read) > 10
    wrong = {}
    for name in read:
        try:
            # As the hook reads one: the safe types, and one document.
            ruamel.YAML(typ="safe").load((REPO_ROOT / name).read_text(encoding="utf-8"))
        except ruamel.YAMLError as e:
            wrong[name] = str(e)
    assert not wrong


def test_what_is_held_out_is_the_chart_s_templates():
    excluded = _excluded()
    held_out = [name for name in _files("server") if excluded.search(name)]
    assert held_out and all(name.startswith("server/helm/partcad-server/templates/") for name in held_out)
