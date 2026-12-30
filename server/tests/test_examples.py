#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Specification 35 of `docs/design/server.md`: what is given as an example is a configuration a server starts with."""

import re

import pytest
import yaml
from deployment_harness import REPO_ROOT, SERVER

CONFIGURATIONS = sorted([*SERVER.glob("config/*.yaml"), *SERVER.glob("compose/server*.yaml")])


@pytest.mark.parametrize("path", CONFIGURATIONS, ids=lambda path: str(path.relative_to(SERVER)))
def test_a_server_starts_with_every_example(path, accepted):
    text = path.read_text(encoding="utf-8")
    config = yaml.safe_load(text)
    # Two of Compose's are given the name they are known by in the environment.
    named = {} if "serverNames" in config or path.name == "socket.yaml" else {"PC_SERVER_SERVER_NAMES": '["x.example"]'}
    assert not named or "PARTCAD_DOMAIN" in (path.parent / path.name.replace("server", "compose")).read_text()
    accepted(text, named)


def test_there_is_an_example_of_every_authenticator():
    from partcad_service_json_rpc.server.config import schema

    known = schema()["properties"]["listen"]["items"]["properties"]["auth"]["items"]["enum"]
    shown = set()
    for path in SERVER.glob("config/*.yaml"):
        for listener in yaml.safe_load(path.read_text(encoding="utf-8"))["listen"]:
            shown.update(listener["auth"])
    assert shown == set(known)


def test_the_design_s_own_example_is_one_too(accepted):
    """Section 7.1, which is where the form of the file is written down."""
    design = (REPO_ROOT / "docs" / "design" / "server.md").read_text(encoding="utf-8")
    section = design[design.index("### 7.1 One file") : design.index("### 7.2 ")]
    [text] = re.findall(r"```yaml\n(.*?)```", section, re.DOTALL)
    for elided, said in {
        "list: [...]": "list: [{name: robot, directory: /srv/cad/robot}]",
        "workspaces: [...]": "workspaces: [robot]",
        "allow: [...]": "allow: [country]",
    }.items():
        assert elided in text
        text = text.replace(elided, said)
    config = yaml.safe_load(text)
    accepted(config)


def test_every_unit_is_what_its_template_renders():
    from partcad_service_json_rpc.server.service.templates import rendered

    service = SERVER / "service"
    there = {str(p.relative_to(service)): p.read_text(encoding="utf-8") for p in service.rglob("*") if p.is_file()}
    assert there == rendered()


@pytest.mark.parametrize("required", [False, True])
def test_a_program_that_is_not_here_is_a_failure_where_it_has_to_be(required, monkeypatch):
    """The job that is for these tests sets the variable: one that skipped what it is for would say nothing."""
    from deployment_harness import program

    monkeypatch.setenv("PC_TEST_SERVER_TOOLS", "1" if required else "")
    with pytest.raises(
        pytest.fail.Exception if required else pytest.skip.Exception, match="no-such-program is not here"
    ):
        program("no-such-program")
    workflow = (REPO_ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    assert 'PC_TEST_SERVER_TOOLS: "1"' in workflow
