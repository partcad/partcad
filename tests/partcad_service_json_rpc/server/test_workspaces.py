#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`git` workspaces, and the list as it is changed while a server runs (section 6 of `docs/design/server.md`).

With the `git` of this machine and repositories in a temporary directory; nothing here reaches a network.
"""

import asyncio
import contextlib
import json
import os
import shutil
import stat
import subprocess
from types import SimpleNamespace

import pytest
from gateway_harness import until

from partcad_service_json_rpc.server.config import ConfigError, from_data
from partcad_service_json_rpc.server.repository import Changed, Repository, RepositoryError, environment, url_problem
from partcad_service_json_rpc.server.workspaces import Workspaces

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

FORBIDDEN, INVALID_PARAMS, USAGE_ERROR = -32005, -32602, -32002


class Upstream:
    """The repository a team pushes to, and somebody who pushes to it."""

    def __init__(self, directory):
        self.url = os.path.join(directory, "upstream.git")
        self.work = os.path.join(directory, "pusher")
        # Nobody's own git configuration decides what these commits are.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.url], check=True, env=self.env)
        subprocess.run(["git", "init", "-q", "-b", "main", self.work], check=True, env=self.env)
        self.git("remote", "add", "origin", self.url)

    def git(self, *args, cwd=None):
        who = ["-c", "user.name=A", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false"]
        done = subprocess.run(
            ["git", *who, *args], cwd=cwd or self.work, env=self.env, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    def push(self, branch="main", tag=None, force=False, **files):
        """Commit ``files`` (their names with '_' for '.') and push them; the commit."""
        for name, text in files.items():
            with open(os.path.join(self.work, name.replace("_", ".")), "w", encoding="utf-8") as f:
                f.write(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")
        self.git("push", "-q", *(["--force"] if force else []), "origin", "HEAD:refs/heads/" + branch)
        if tag:
            self.git("tag", tag)
            self.git("push", "-q", "origin", tag)
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def upstream(state_dir):
    made = Upstream(state_dir)
    made.push(partcad_yaml="name: //robot\n", arm_py="1\n")
    return made


def _read(directory, name):
    with open(os.path.join(directory, name), encoding="utf-8") as f:
        return f.read()


def _moved_to(directory, name, text):
    """Whether the file is there with ``text``, asked while the server may be moving the tree.

    git takes a file away before it writes the one that replaces it, so one read at
    that moment is of no file: not yet, rather than a failure.
    """
    try:
        return _read(directory, name) == text
    except FileNotFoundError:
        return False


def _write(directory, name, text):
    with open(os.path.join(directory, name), "w", encoding="utf-8") as f:
        f.write(text)


# ---- the clone


def test_a_repository_is_cloned_at_its_ref_and_moved_to_it(upstream, state_dir):
    """Specification 31, of the clone: a branch follows, and a tag and a commit stay."""
    first = upstream.git("rev-parse", "HEAD")
    tagged = upstream.push(tag="v1", arm_py="2\n")

    async def run():
        root = os.path.join(state_dir, "w")
        clones = {
            ref: Repository(upstream.url, ref, os.path.join(root, "c%d" % number), {})
            for number, ref in enumerate((None, "main", "refs/heads/main", "v1", first, first[:12]))
        }
        for clone in clones.values():
            assert not clone.present()
            await clone.ensure()
        at = {ref: (await clone.status()).commit for ref, clone in clones.items()}
        assert at == {
            None: tagged,
            "main": tagged,
            "refs/heads/main": tagged,
            "v1": tagged,
            first: first,
            first[:12]: first,
        }
        # Nothing of how it was made is left beside it.
        assert sorted(name for name in os.listdir(root) if name.startswith(".cloning")) == []
        if shutil.which("git-lfs"):
            # For whoever runs git in it later too, whatever the machine's own configuration says.
            assert upstream.git("config", "filter.lfs.required", cwd=clones["main"].directory) == "true"
        # A commit made in a branch is on the branch.
        assert upstream.git("symbolic-ref", "--short", "HEAD", cwd=clones["main"].directory) == "main"

        pushed = upstream.push(arm_py="3\n")
        assert (await clones["main"].status()).behind == 0  # as far as it knows
        for ref, clone in clones.items():
            before, status = await clone.sync()
            assert before == at[ref] and not status.dirty and status.behind == 0
            assert status.commit == (pushed if ref in (None, "main", "refs/heads/main") else at[ref])
        assert _read(clones["main"].directory, "arm.py") == "3\n"

    asyncio.run(run())


def test_a_tree_with_changes_of_its_own_is_left_as_it_is(upstream, state_dir):
    """Specification 31, of the refusal: a changed file, a new one, and a commit nobody else has."""

    async def run():
        clone = Repository(upstream.url, "main", os.path.join(state_dir, "w", "robot"), {})
        await clone.ensure()
        there = (await clone.status()).commit
        upstream.push(arm_py="2\n")

        def edit():
            _write(clone.directory, "arm.py", "mine\n")

        def render():
            _write(clone.directory, "arm.svg", "<svg/>\n")

        def commit():
            edit()
            upstream.git("commit", "-q", "-am", "mine", cwd=clone.directory)

        for change, changed, ahead in ((edit, ("arm.py",), 0), (render, ("arm.svg",), 0), (commit, (), 1)):
            change()
            with pytest.raises(Changed) as left:
                await clone.sync()
            status = left.value.status
            assert (status.changes, status.changed, status.ahead, status.behind) == (changed, len(changed), ahead, 1)
            assert _read(clone.directory, "arm.svg" if change is render else "arm.py") in ("mine\n", "<svg/>\n")

            before, status = await clone.sync(discard=True)
            assert not status.dirty and status.commit != there and _read(clone.directory, "arm.py") == "2\n"
            assert not os.path.exists(os.path.join(clone.directory, "arm.svg"))
            # Back to where it was, for the next way to change it.
            upstream.git("reset", "-q", "--hard", there, cwd=clone.directory)

    asyncio.run(run())


def test_a_branch_that_was_rewritten_is_followed(upstream, state_dir):
    """The commit it was at is on no branch any more, and nobody made it here either."""

    async def run():
        upstream.push(arm_py="2\n")
        clone = Repository(upstream.url, "main", os.path.join(state_dir, "w", "robot"), {})
        await clone.ensure()
        upstream.git("reset", "-q", "--hard", "HEAD~1")
        rewritten = upstream.push(force=True, arm_py="other\n")
        _, status = await clone.sync()
        assert status.commit == rewritten and _read(clone.directory, "arm.py") == "other\n"

    asyncio.run(run())


def test_a_file_written_after_the_look_is_not_written_over(upstream, state_dir, monkeypatch):
    """Between looking whether a tree is clean and moving it, somebody writes in it by hand."""

    async def run():
        clone = Repository(upstream.url, "main", os.path.join(state_dir, "w", "robot"), {})
        await clone.ensure()
        upstream.push(arm_py="2\n", arm_svg="theirs\n")
        looked = clone.status

        looks = []

        async def status():
            clean = await looked()
            looks.append(1)
            if len(looks) == 2:
                # The last look, in the workspace's own turn.
                _write(clone.directory, "arm.svg", "mine\n")
            return clean

        monkeypatch.setattr(clone, "status", status)
        with pytest.raises(RepositoryError, match="arm.svg"):
            await clone.sync()
        assert _read(clone.directory, "arm.svg") == "mine\n" and _read(clone.directory, "arm.py") == "1\n"

    asyncio.run(run())


def test_what_is_in_the_way_is_left_alone(upstream, state_dir):
    async def run():
        directory = os.path.join(state_dir, "w", "robot")
        os.makedirs(directory)
        _write(directory, "notes.txt", "mine")
        with pytest.raises(RepositoryError, match="left alone"):
            await Repository(upstream.url, None, directory, {}).ensure()
        assert os.listdir(directory) == ["notes.txt"]
        shutil.rmtree(directory)
        await Repository(upstream.url, None, directory, {}).ensure()
        other = Repository(upstream.url + "/", None, directory, {})
        with pytest.raises(RepositoryError, match="another repository"):
            await other.ensure()
        with pytest.raises(RepositoryError, match="no branch, tag or commit 'nothing'"):
            await Repository(upstream.url, "nothing", directory + "2", {}).ensure()
        assert not os.path.exists(directory + "2")

    asyncio.run(run())


def test_a_ref_the_configuration_changed_is_moved_to(upstream, state_dir, caplog):
    """As the server starts with it, and not where it would lose something: then it is served as it is, and said."""
    upstream.push(branch="next", arm_py="next\n")
    directory = os.path.join(state_dir, "w", "robot")

    async def run():
        await Repository(upstream.url, "main", directory, {}).ensure()
        assert _read(directory, "arm.py") == "1\n"
        await Repository(upstream.url, "next", directory, {}).ensure()
        assert _read(directory, "arm.py") == "next\n"
        _write(directory, "arm.py", "mine\n")
        await Repository(upstream.url, "main", directory, {}).ensure()
        assert _read(directory, "arm.py") == "mine\n"

    with caplog.at_level("WARNING"):
        asyncio.run(run())
    assert "stays at 'next'" in caplog.text


def test_nothing_of_the_repository_s_is_run(upstream, state_dir):
    """A hook in the clone is a file somebody wrote there."""
    ran = os.path.join(state_dir, "ran")

    async def run():
        clone = Repository(upstream.url, "main", os.path.join(state_dir, "w", "robot"), {})
        await clone.ensure()
        for name in ("post-checkout", "reference-transaction", "post-merge"):
            hook = os.path.join(clone.directory, ".git", "hooks", name)
            os.makedirs(os.path.dirname(hook), exist_ok=True)
            _write(os.path.dirname(hook), name, "#!/bin/sh\ntouch %s\n" % ran)
            os.chmod(hook, 0o755)
        upstream.push(arm_py="2\n")
        await clone.sync()
        assert _read(clone.directory, "arm.py") == "2\n" and not os.path.exists(ran)

    asyncio.run(run())


# ---- whose credential (specification 32), and where it goes


def _offered(env, host):
    """What git would send to ``host``, asked as it asks its helpers."""
    done = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=%s\n\n" % host,
        env={**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull},
        capture_output=True,
        text=True,
        check=False,
    )
    return dict(line.split("=", 1) for line in done.stdout.splitlines()) if done.returncode == 0 else None


def test_a_credential_is_offered_to_its_host_alone(tmp_path):
    auth = {"git.example.com": {"username": "robot", "password": "p%w'\"$x"}}
    env = environment("https://git.example.com/team/robot.git", auth, os.environ, str(tmp_path / "askpass"))
    offered = _offered(env, "git.example.com")
    assert offered is not None and (offered["username"], offered["password"]) == ("robot", "p%w'\"$x")
    # Where the repository keeps its LFS files, or sends git on to, is the repository's to say.
    assert _offered(env, "lfs.example.org") is None
    # In no setting: those are what an error of git's quotes.
    settings = [value for key, value in env.items() if key.startswith("GIT_CONFIG_")]
    assert settings and not any("p%w" in value for value in settings)
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    # A host with none of its own is asked with what there is for the rest.
    env = environment("https://other.example.com/x.git", {"default": {"password": "d"}}, {**os.environ}, "")
    offered = _offered(env, "other.example.com")
    assert offered is not None and offered["password"] == "d"


def test_ssh_is_never_asked_a_question(tmp_path):
    def ssh(auth, url="git@git.example.com:team/robot.git"):
        return environment(url, auth, {}, "/askpass")

    assert "BatchMode=yes" in ssh({})["GIT_SSH_COMMAND"]
    keyed = ssh({"git.example.com": {"sshKey": "/keys/my key"}})
    assert "-i '/keys/my key' -o IdentitiesOnly=yes" in keyed["GIT_SSH_COMMAND"]
    assert "BatchMode=yes" in keyed["GIT_SSH_COMMAND"]
    locked = ssh(
        {"git.example.com": {"sshKey": "/keys/k", "sshKeyPassphrase": "pass-phrase"}}, "ssh://git@git.example.com/x.git"
    )
    assert locked["SSH_ASKPASS"] == "/askpass" and "StrictHostKeyChecking=yes" in locked["GIT_SSH_COMMAND"]
    assert "pass-phrase" not in locked["GIT_SSH_COMMAND"] and locked["PARTCAD_GIT_PASSPHRASE"] == "pass-phrase"


def test_a_passphrase_is_said_by_a_program_that_holds_none(upstream, state_dir):
    clone = Repository(upstream.url, None, os.path.join(state_dir, "w", "robot"), {})
    path = clone._askpass()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o700
    said = subprocess.run([path], env={"PARTCAD_GIT_PASSPHRASE": "a b"}, capture_output=True, text=True, check=True)
    assert said.stdout == "a b\n"


@pytest.mark.parametrize(
    "url",
    [
        "http://git.example.com/x.git",
        "git://git.example.com/x.git",
        "ext::sh -c touch% /tmp/x",
        "--upload-pack=touch /tmp/x",
        "-x@host:path",
        "git@-oProxyCommand=x:path",
        "git@host:-path",
        "ssh://-oProxyCommand=x/path",
        "ssh://-l@host/path",
        "ssh://git:secret@host/path",
        "https://token@git.example.com/x.git",
        "https://git.example.com/x.git?token=secret",
        "https:///x.git",
        "robot",
    ],
)
def test_a_url_that_is_not_fetched_from(url, state_dir):
    assert url_problem(url) is not None
    with pytest.raises(ConfigError, match="'robot'") as refused:
        from_data({"workspaces": {"list": [{"name": "robot", "git": {"url": url}}]}}, state_dir)
    assert "secret" not in str(refused.value)


@pytest.mark.parametrize(
    "url",
    ["https://git.example.com:8443/x.git", "ssh://git@host:22/x", "git@host:team/x.git", "/srv/x.git", "file:///srv/x"],
)
def test_a_url_that_is(url):
    assert url_problem(url) is None


@pytest.mark.parametrize("ref", ["-x", "a..b", "a b", "--upload-pack=x", "@{u}", "a:b", "x\n"])
def test_a_ref_is_a_ref(ref, state_dir):
    with pytest.raises(ConfigError, match="git.ref"):
        from_data({"workspaces": {"list": [{"name": "robot", "git": {"url": "/srv/x", "ref": ref}}]}}, state_dir)


# ---- through the gateway


def _config(upstream, **more):
    return {
        "roles": {"administrator": ["token:admin"], "editor": ["token:ed"], "viewer": ["token:vi"]},
        "workspaces": {"list": [{"name": "robot", "git": {"url": upstream.url, "ref": "main"}}]},
        **more,
    }


async def _listed(client):
    return {entry["name"]: entry for entry in (await client.call("server.workspace.list"))["result"]["workspaces"]}


def test_a_workspace_is_cloned_when_somebody_first_asks_for_it(serving, connected, upstream, state_dir):
    """Specification 31, whole: who may move it, what it answers, and what a refusal says."""

    async def run():
        async with serving(_config(upstream), registry={"list.all": lambda session, params: "served"}) as running:
            tokens = {name: running.token(name) for name in ("admin", "ed", "vi")}
            directory = os.path.join(state_dir, "server", "workspaces", "robot")
            async with connected(running, tokens["vi"]) as client:
                assert (await _listed(client))["robot"]["state"] == "absent"
                assert not os.path.exists(directory)
            async with connected(running, tokens["vi"], "robot") as client:
                assert (await client.call("list.all"))["result"] == "served"
                entry = (await _listed(client))["robot"]
                assert entry["state"] == "ready" and entry["source"] == "git" and entry["connections"] == 1
                assert upstream.url not in json.dumps(entry)
                refused = (await client.call("server.workspace.sync", {"name": "robot"}))["error"]
                assert refused["code"] == FORBIDDEN and "editor" in refused["message"]
            pushed = upstream.push(arm_py="2\n")
            async with connected(running, tokens["ed"]) as client:
                moved = (await client.call("server.workspace.sync", {"name": "robot"}))["result"]
                assert moved["moved"] and moved["commit"] == pushed and _read(directory, "arm.py") == "2\n"
                assert not (await client.call("server.workspace.sync", {"name": "robot"}))["result"]["moved"]
                _write(directory, "arm.svg", "<svg/>")
                upstream.push(arm_py="3\n")
                refused = (await client.call("server.workspace.sync", {"name": "robot"}))["error"]
                assert refused["code"] == USAGE_ERROR and "arm.svg" in refused["message"]
                assert refused["data"]["behind"] == 1 and refused["data"]["files"] == ["arm.svg"]
                entry = (await _listed(client))["robot"]
                assert (entry["state"], entry["behind"], entry["changes"]) == ("dirty", 1, 1)
                refused = (await client.call("server.workspace.sync", {"name": "robot", "discard": True}))["error"]
                assert refused["code"] == FORBIDDEN and "administrator" in refused["message"]
                assert os.path.exists(os.path.join(directory, "arm.svg"))
                for params in ({}, {"name": 5}, {"name": "elsewhere"}, {"name": "robot", "discard": "yes"}):
                    assert (await client.call("server.workspace.sync", params))["error"]["code"] == INVALID_PARAMS
            async with connected(running, tokens["admin"]) as client:
                moved = (await client.call("server.workspace.sync", {"name": "robot", "discard": True}))["result"]
                assert moved["moved"] and _read(directory, "arm.py") == "3\n"
            # Which workspace it was about is in the log, and what else was asked is not.
            lines = [line for line in running.lines() if line.get("method") == "server.workspace.sync"]
            assert {line.get("workspace") for line in lines} == {"robot", "elsewhere", None}
            assert "discard" not in running.log.getvalue()

    asyncio.run(run())


def test_a_clone_that_takes_long_is_waited_for_and_goes_on(serving, connected, upstream, monkeypatch):
    from partcad_service_json_rpc.server import workspaces

    monkeypatch.setattr(workspaces, "CLONE_WAIT_SECONDS", 0.05)

    async def run():
        async with serving(_config(upstream), registry={"list.all": lambda session, params: "served"}) as running:
            token = running.token("vi")
            workspace = running.gateway.workspaces.get("robot")
            go, clone = asyncio.Event(), workspace.repository._clone

            async def slow():
                await go.wait()
                await clone()

            monkeypatch.setattr(workspace.repository, "_clone", slow)
            import aiohttp

            for _ in range(2):
                with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
                    async with connected(running, token, "robot"):
                        pass
                assert refused.value.status == 503 and refused.value.headers["Retry-After"]
            async with connected(running, token) as client:
                assert (await _listed(client))["robot"]["state"] == "cloning"
            go.set()
            await workspace._making
            async with connected(running, token, "robot") as client:
                assert (await client.call("list.all"))["result"] == "served"

    asyncio.run(run())


def test_a_repository_that_cannot_be_had_is_the_log_s_to_explain(serving, connected, state_dir, caplog):
    import aiohttp

    data = {"workspaces": {"list": [{"name": "robot", "git": {"url": "/nowhere/secret-project.git"}}]}}

    async def run():
        async with serving({**data, "roles": {"viewer": ["*"]}}) as running:
            token = running.token("vi")
            with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
                async with connected(running, token, "robot"):
                    pass
            assert refused.value.status == 503
            async with connected(running, token) as client:
                listed = await _listed(client)
                assert listed["robot"]["state"] == "failed" and "secret-project" not in json.dumps(listed)

    with caplog.at_level("INFO"):
        asyncio.run(run())
    assert "secret-project" in caplog.text


def test_only_the_server_s_own_credentials_reach_git(serving, connected, state_dir, monkeypatch):
    """Specification 32, of the whole server: whatever a client sends as its own, git is run with the server's."""
    bin_dir, told = os.path.join(state_dir, "bin"), os.path.join(state_dir, "told")
    os.makedirs(bin_dir)
    # Says what it was run with, and fails as a host that is not there does.
    _write(bin_dir, "git", '#!/bin/sh\nenv >> %s\necho "$@" >> %s\nexit 128\n' % (told, told))
    os.chmod(os.path.join(bin_dir, "git"), 0o755)
    monkeypatch.setenv("PATH", bin_dir + os.pathsep + os.environ["PATH"])
    from partcad_utils import user_config

    own = SimpleNamespace(to_dict=lambda: {"git.example.com": {"username": "server", "password": "the-servers"}})
    monkeypatch.setattr(user_config, "user_config", SimpleNamespace(git_auth=own))
    theirs = {"git.auth": {"git.example.com": {"username": "client", "password": "the-clients"}}}
    git = {"url": "https://git.example.com/robot.git"}

    async def run():
        async with serving(
            {"roles": {"administrator": ["*"]}, "workspaces": {"list": [{"name": "robot", "git": git}]}}
        ) as running:
            async with connected(running, running.token("admin")) as client:
                asked = {"name": "robot", "userConfig": theirs, **theirs}
                assert (await client.call("server.workspace.sync", asked))["error"]["code"] == USAGE_ERROR
                # And there is no way to give the server one with a workspace either.
                for entry in ({"name": "b", "git": {**git, **theirs}}, {"name": "b", "git": git, "userConfig": theirs}):
                    assert (await client.call("server.workspace.add", entry))["error"]["code"] == INVALID_PARAMS

    asyncio.run(run())
    with open(told, encoding="utf-8") as f:
        said = f.read()
    assert "PARTCAD_GIT_PASSWORD=the-servers" in said and "the-clients" not in said
    # In the environment, and in no argument.
    assert not any("the-servers" in line for line in said.splitlines() if line.startswith("clone"))


def test_a_workspace_is_added_and_removed_while_it_runs(serving, connected, upstream, make_workspace, state_dir):
    parts = make_workspace("parts")
    kept = os.path.join(state_dir, "server", "workspaces.yaml")

    async def run():
        data = _config(upstream)
        async with serving(data, registry={"list.all": lambda session, params: "served"}) as running:
            admin, editor = running.token("admin"), running.token("ed")
            async with connected(running, editor, "robot") as client:
                for method in ("server.workspace.add", "server.workspace.remove"):
                    refused = (await client.call(method, {"name": "parts", "directory": parts}))["error"]
                    assert refused["code"] == FORBIDDEN
            async with connected(running, admin) as client:
                added = (await client.call("server.workspace.add", {"name": "parts", "directory": parts}))["result"]
                assert added["state"] == "ready"
                await client.call("server.workspace.add", {"name": "clone", "git": {"url": upstream.url}})
                for entry, reason in (
                    ({"name": "parts", "directory": "/srv/x"}, "listed twice"),
                    ({"name": "again", "directory": parts}, "too"),
                    ({"name": "../x", "directory": "/srv/x"}, "match"),
                    ({"name": "x"}, "one of"),
                    ({"name": "x", "directory": "/srv/x", "git": {"url": upstream.url}}, "one of"),
                    ({"name": "x", "directory": "relative"}, "absolute"),
                    ({"name": "x", "directory": "/srv/x", "access": {"viewer": ["group:x"]}}, "nobody can be"),
                    ({"name": "x", "git": {"url": "ext::sh"}}, "git.url"),
                    ([], ""),
                ):
                    refused = (await client.call("server.workspace.add", entry))["error"]
                    assert refused["code"] == INVALID_PARAMS and reason in refused["message"], entry
                assert set(await _listed(client)) == {"robot", "parts", "clone"}
                refused = (await client.call("server.workspace.remove", {"name": "robot"}))["error"]
                assert refused["code"] == USAGE_ERROR and "configuration" in refused["message"]
            assert stat.S_IMODE(os.stat(kept).st_mode) == 0o600
        # A server that is started again has them.
        async with serving(data, registry={"list.all": lambda session, params: "served"}) as running:
            assert {workspace.name for workspace in running.gateway.workspaces} == {"robot", "parts", "clone"}

    asyncio.run(run())


def test_whoever_is_on_a_workspace_that_is_removed_finishes_and_is_let_go(serving, connected, make_workspace):
    import threading

    parts = make_workspace("parts")
    release, started = threading.Event(), threading.Event()

    def slow(session, params):
        started.set()
        release.wait(60)
        return "finished"

    async def run():
        roles = {"administrator": ["token:admin"], "viewer": ["*"]}
        async with serving({"roles": roles}, registry={"list.all": slow}) as running:
            admin, viewer = running.token("admin"), running.token("vi")
            async with connected(running, admin) as client:
                await client.call("server.workspace.add", {"name": "parts", "directory": parts})
                async with connected(running, viewer, "parts") as reader:
                    asked = await reader.ask("list.all")
                    assert await asyncio.to_thread(started.wait, 60)
                    assert (await client.call("server.workspace.remove", {"name": "parts"}))["result"]["removed"]
                    release.set()
                    assert (await reader.answer(asked))["result"] == "finished"
                    assert await reader.message() is None
                assert await _listed(client) == {}
            assert not running.gateway.daemon._connections
            assert os.path.exists(os.path.join(parts, "partcad.yaml"))

    asyncio.run(run())


def test_a_list_nobody_can_read_stops_the_server(state_dir):
    config = from_data({}, state_dir)
    os.makedirs(config.server_dir, exist_ok=True)
    path = os.path.join(config.server_dir, "workspaces.yaml")
    for text in ("{", "[]", "{list: [{name: x}]}", "list: 5"):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        with pytest.raises(ConfigError):
            Workspaces(config, turn=None)


def test_a_workspace_nobody_is_on_is_refreshed(serving, connected, upstream, state_dir, monkeypatch):
    from partcad_service_json_rpc.server import app

    monkeypatch.setattr(app, "REFRESH_LOOK_SECONDS", 0.02)
    data = _config(upstream)
    data["workspaces"]["list"][0]["git"]["refresh"] = 10

    async def run():
        async with serving(data, registry={"list.all": lambda session, params: "served"}) as running:
            workspace = running.gateway.workspaces.get("robot")
            directory = workspace.directory
            token = running.token("ed")

            async with connected(running, token, "robot") as client:
                await client.call("list.all")
                # Not before: one that began while nobody was on it goes on to its end.
                workspace.refresh = 0.05
                upstream.push(arm_py="2\n")
                await asyncio.sleep(0.5)
                # Not under somebody who is working with it.
                assert _read(directory, "arm.py") == "1\n"
            await until(lambda: _moved_to(directory, "arm.py", "2\n"))
            _write(directory, "arm.svg", "mine")
            upstream.push(arm_py="3\n")
            await asyncio.sleep(0.5)
            assert _read(directory, "arm.py") == "2\n" and _read(directory, "arm.svg") == "mine"

    asyncio.run(run())


def test_who_asked_for_a_sync_may_go_and_it_is_finished(serving, connected, upstream, monkeypatch):
    """A checkout given up half way is a tree nobody meant."""

    async def run():
        async with serving(_config(upstream)) as running:
            workspace = running.gateway.workspaces.get("robot")
            await workspace.prepare()
            pushed = upstream.push(arm_py="2\n")
            go, checkout, begun = asyncio.Event(), workspace.repository._checkout, asyncio.Event()

            async def slow(*args, **kwargs):
                begun.set()
                await go.wait()
                await checkout(*args, **kwargs)

            monkeypatch.setattr(workspace.repository, "_checkout", slow)
            with contextlib.suppress(Exception):
                async with connected(running, running.token("ed")) as client:
                    await client.ask("server.workspace.sync", {"name": "robot"})
                    await asyncio.wait_for(begun.wait(), 60)
                    # The connection answers what else it is asked meanwhile.
                    assert "result" in await client.call("server.info")
            go.set()
            deadline = asyncio.get_running_loop().time() + 60
            while (await workspace.repository.status()).commit != pushed:
                assert asyncio.get_running_loop().time() < deadline
                await asyncio.sleep(0.05)
            await asyncio.sleep(0)
            assert [line["outcome"] for line in running.lines() if line.get("method") == "server.workspace.sync"] == [
                "cancelled"
            ]

    asyncio.run(run())
