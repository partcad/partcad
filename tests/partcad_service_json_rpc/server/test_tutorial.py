#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Specification 73 of `docs/design/server.md`: the tutorial says what there is, and what it says to run does what it says.

What of it needs an account of somebody's is `server/terraform`'s own tests: the module, and the example the
tutorial includes. The rest is run here as it is written there, against a server configured as a machine of that
cluster is, with a store that speaks S3 in place of S3.
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import click
import pytest
from gateway_harness import SRC, User
from s3_server import serve_s3
from test_workspaces import Upstream

from partcad_cli.click.command import cli

ROOT = Path(SRC).parent
TUTORIAL = ROOT / "docs" / "source" / "server" / "tutorial_aws_cluster.rst"
EXAMPLE = ROOT / "server" / "terraform" / "examples" / "aws-fleet"
MODULE = ROOT / "server" / "terraform" / "modules" / "aws-fleet"
CLUSTER = "https://cad.example.com"


def _blocks(text, language):
    """Every block of code of a language, its indentation taken off."""
    found = re.findall(r"^( *)\.\. code-block:: %s\n\n((?:\1  .*\n|\n)+)" % language, text, re.MULTILINE)
    return ["\n".join(line[len(indent) + 2 :] for line in body.splitlines()).strip() for indent, body in found]


def _section(title):
    text = TUTORIAL.read_text(encoding="utf-8")
    start = text.index("\n%s\n=" % title)
    following = re.search(r"\n[^\n]+\n={3,}\n", text[start + len(title) + 2 :])
    return text[start : start + len(title) + 2 + following.start()] if following else text[start:]


def _words(line):
    """A line as a shell reads it, without what is said after it."""
    return shlex.split(line, comments=True)


def _commands(title):
    """Every line of the shell in a section, by block."""
    return [[line for line in map(_words, block.splitlines()) if line] for block in _blocks(_section(title), "bash")]


def _every_pc():
    text = TUTORIAL.read_text(encoding="utf-8")
    lines = [line for block in _blocks(text, "bash") for line in block.splitlines()]
    # And what is said in a sentence: "``pc remote use --local``".
    lines += re.findall(r"``(pc [^`]+)``", text)
    return sorted({line.partition("#")[0].strip() for line in lines if line.startswith("pc ")})


@pytest.mark.parametrize("line", _every_pc())
def test_every_command_is_one_pc_has(line, tmp_path, monkeypatch):
    """Each is read as `pc` reads it, down to its last option, and run by nobody."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "out").mkdir()
    # Named in a sentence, as "everything 'pc remote' does", it need not be whole.
    named = "``%s``" % line in TUTORIAL.read_text(encoding="utf-8")
    words, command, context = _words(line)[1:], cli, None
    while True:
        try:
            # A name that is not known, and an option that is not there, are refused here.
            context = command.make_context(command.name, list(words), parent=context)
        except (click.MissingParameter, click.exceptions.Exit):
            assert named and not words, line
            return
        rest = [*context.protected_args, *context.args]
        if not isinstance(command, click.Group):
            assert not rest, line
            return
        name, command, words = command.resolve_command(context, rest)
        assert command is not None, "%s: there is no '%s'" % (line, name)


def _names(path, kind):
    return {name for file in path.glob("*.tf") for name in re.findall(r'^%s "(\w+)"' % kind, file.read_text(), re.M)}


def test_what_it_names_of_the_module_is_the_module_s():
    text = TUTORIAL.read_text(encoding="utf-8")
    assert "literalinclude:: %s\n" % os.path.relpath(EXAMPLE / "main.tf", TUTORIAL.parent).replace(os.sep, "/") in text
    variables, outputs = _names(MODULE, "variable"), _names(MODULE, "output")
    example = (EXAMPLE / "main.tf").read_text(encoding="utf-8")
    # What the example is told, by the names it takes.
    [told] = [block for block in _blocks(text, "ini") if "certificate_arn" in block]
    given = set(re.findall(r"^(\w+) *=", told, re.MULTILINE))
    assert given and given <= _names(EXAMPLE, "variable")
    # Every other name with an underscore, or beside which there is a value, is one of the module's.
    named = {name for name in re.findall(r"``([a-z]+(?:_[a-z]+)+)(?: = [^`]*)?``", text)}
    assert {"drain_seconds", "config_secret", "tokens_secret", "cache_readers"} <= named
    # But a key of 'cache', and one of AWS's own configuration.
    assert named - {"expire_days", "role_arn"} <= variables | outputs, named - variables - outputs
    assert "expire_days" in (MODULE / "common.tf").read_text(encoding="utf-8")
    for name in ("instances", "warmup", "workspaces", "auth", "oidc"):
        assert "``%s``" % name in text and name in variables
        assert re.search(r"^  %s +=" % name, example, re.MULTILINE), name
    assert _names(EXAMPLE, "output") <= outputs
    # The secrets are the ones the text makes.
    made = set(re.findall(r"create-secret --name (\S+)", text))
    assert made == {"cad-config", "cad-tokens"} and all('"%s"' % name in text for name in made)


# ---- the commands, run


class Shell:
    """Somebody who types what the tutorial says, at a machine of their own."""

    def __init__(self, user, url, token, env):
        self.user, self.url, self.token = user, url, token
        self.cwd = user.home
        user.env.update(env)

    def type(self, block):
        """Run every line of a block; what each `pc` said."""
        said = []
        for words in block:
            words = [re.sub(r"\$(\w+)", lambda found: self.user.env[found.group(1)], word) for word in words]
            if words[0] == "cd":
                assert words[1].startswith("~/")
                self.cwd = os.path.join(self.user.home, words[1][2:])
            elif words[0] == "export":
                self.user.env.update(word.split("=", 1) for word in words[1:])
            elif words[:2] == ["mkdir", "-p"]:
                os.makedirs(os.path.join(self.cwd, words[2]), exist_ok=True)
            else:
                assert words[0] == "pc", words
                said.append(self.pc(*words[1:]))
        return said

    def pc(self, *words):
        """One command: to the server here, which has a token for whoever has no browser to log in with."""
        words = [self.url if word == CLUSTER else word for word in words if word != "--no-ansi"]
        if words[:2] == ["remote", "add"] and "--auth" in words:
            at = words.index("--auth")
            assert words[at + 1] == "oidc"
            del words[at : at + 2]
        login = words[:2] == ["remote", "login"]
        return self.user.pc(*words, cwd=self.cwd, stdin=self.token + "\n" if login else "")


PART = "  %s:\n    type: build123d\n    path: part.py\n    parameters:\n      size: {type: float, default: %d}\n"
SCRIPT = "from build123d import *\n\nsize = 10.0\nshow_object(Box(size, 10, 10))\n"


@pytest.mark.slow
@pytest.mark.cad
def test_what_it_says_to_run_does_what_it_says(server_process, state_dir, monkeypatch):
    upstream = Upstream(state_dir)
    commit = upstream.push(partcad_yaml="parts:\n" + PART % ("robot", 10), part_py=SCRIPT)
    aws = {"AWS_ACCESS_KEY_ID": "id", "AWS_SECRET_ACCESS_KEY": "secret", "AWS_EC2_METADATA_DISABLED": "true"}

    ana, job = (User(os.path.join(state_dir, name)) for name in ("ana", "job"))
    # Every script runs in this interpreter, which has what it needs: nothing is installed.
    monkeypatch.setenv("PC_PYTHON_SANDBOX", "none")
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    for user in (ana, job):
        shutil.rmtree(user.root)
        user.env.update(PC_PYTHON_SANDBOX="none", PATH=os.environ["PATH"])
    # The job's token is made as step 5 makes it, and the server is given the file.
    [_, made] = _commands("Step 5: let CI fill the cache")
    [make, keep] = made
    assert keep[:3] == ["aws", "secretsmanager", "create-secret"] and keep[-1] == "file://tokens"
    tokens = os.path.join(job.home, "tokens")
    ci = job.pc(*make[1:], cwd=job.home).splitlines()[0]
    person = job.pc("server", "token", "add", "ana", "--file", "tokens", cwd=job.home).splitlines()[0]

    with serve_s3() as (store, objects):
        for name, value in {
            **aws,
            "AWS_ENDPOINT_URL": store,
            "PC_CACHE_BUCKET": "s3://cad-cache/partcad/",
            "PC_CACHE_BUCKET_REGION": "eu-central-1",
        }.items():
            monkeypatch.setenv(name, value)
        # What the module makes of the example: a list that is fixed, read-only, and a job that may ask for more.
        server = server_process(
            {
                "listen": [{"address": "127.0.0.1:0", "auth": ["token"]}],
                "diagnostics": {"listen": None},
                "auth": {"token": {"file": tokens}},
                "roles": {"viewer": ["token:ana"], "editor": ["token:ci"]},
                "workspaces": {
                    "fixed": True,
                    "list": [
                        {
                            "name": "robot",
                            "readOnly": True,
                            "git": {"url": upstream.url, "ref": "main", "refresh": 300},
                        }
                    ],
                },
                "warmup": {"workspaces": ["robot"]},
                "audit": {"node": "i-0123"},
            }
        )
        engineer = Shell(ana, server.url(), person, {"AWS_ENDPOINT_URL": store, "AWS_EC2_METADATA_DISABLED": "true"})

        # Step 3
        [block] = _commands("Step 3: check it from your own machine")
        _, _, status, parts, rendered = engineer.type(block)
        assert "i-0123" in status and commit[:7] in status and "s3://cad-cache/partcad/" in status
        assert "robot" in parts and "Traceback" not in rendered
        with open(os.path.join(engineer.cwd, "out", "robot.svg"), encoding="utf-8") as f:
            assert "<svg" in f.read()
        assert objects, "nothing of it is in the cache"

        # Step 4: the profile is one that has keys here, there being nobody to change a role with.
        checkout = os.path.join(ana.home, "src", "robot")
        subprocess.run(["git", "clone", "-q", upstream.url, checkout], check=True, env=upstream.env)
        os.makedirs(os.path.join(ana.home, ".aws"))
        section = _section("Step 4: what each engineer does")
        [profile] = [
            name for block in _blocks(section, "ini") for name in re.findall(r"^\[profile (.+)\]", block, re.M)
        ]
        with open(os.path.join(ana.home, ".aws", "credentials"), "w", encoding="utf-8") as f:
            f.write("[%s]\naws_access_key_id = id\naws_secret_access_key = secret\n" % profile)
        remote, served = _commands("Step 4: what each engineer does")
        engineer.pc("remote", "remove", "cad")
        engineer.type(remote)
        # An edit of hers, which the cluster knows nothing of.
        with open(os.path.join(checkout, "partcad.yaml"), "a", encoding="utf-8") as f:
            f.write(PART % ("mine", 10))
        engineer.type(served)
        assert "mine" not in engineer.pc("list", "parts")
        # Given back to her machine, and told of the bucket in its own settings, which are where 'pc config' says.
        engineer.pc("remote", "use", "--local")
        [settings] = _blocks(section, "yaml")
        settings = settings.replace("<the output cache_url>", "s3://cad-cache/partcad/")
        [path] = set(re.findall(r"(/\S+/config\.yaml)", engineer.pc("config"))) - {
            os.path.join(ana.home, ".partcad", "config.yaml")
        }
        with open(path, "w", encoding="utf-8") as f:
            f.write(settings + "\n")
        assert "mine" in engineer.pc("list", "parts")
        before = len(objects.requests)
        engineer.pc("design", "export", "-t", "step", ":robot")
        asked = objects.requests[before:]
        assert any(verb in ("GET", "HEAD") and name in objects for verb, name in asked), asked
        assert not [name for verb, name in asked if verb == "PUT"]
        assert "s3://cad-cache/partcad/" in engineer.pc("config")

        # Step 5: something is merged, and the job has the cluster build it.
        merged = upstream.push(partcad_yaml="parts:\n" + PART % ("robot", 10) + PART % ("arm", 20))
        there = len(objects)
        runner = Shell(job, server.url(), ci, {"CAD_TOKEN": ci})
        kept = sorted(os.listdir(job.home))
        _, moved, built = runner.type(_commands("Step 5: let CI fill the cache")[0])
        assert merged[:7] in moved, moved
        assert "Built: 2 files, and none written" in built
        assert len(objects) > there
        assert not [name for name in set(os.listdir(job.home)) - set(kept) if name.endswith(".step")]

        # And taking it down.
        section = _section("Taking it down")
        undone = [_words(line)[1:] for line in re.findall(r"``(pc [^`]+)``", section)]
        assert len(undone) == 2
        for words in undone:
            engineer.pc(*words)
        assert "cad-cache" not in engineer.pc("config")


def test_there_is_no_step_nobody_runs():
    """A step more is one more to run above."""
    text = TUTORIAL.read_text(encoding="utf-8")
    assert re.findall(r"^Step (\d):", text, re.MULTILINE) == list("12345")
    assert [len(_commands(title)) for title in re.findall(r"^(Step \d: .*)$", text, re.MULTILINE)] == [0, 2, 1, 2, 2]
    assert "Not in a release" not in text
