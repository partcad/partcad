#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc` as a user of a server: the commands, against `partcad-json-rpc --http` with PartCAD in it, and over `ssh`.

A user with a home and a state directory of their own, whose copy of the workspace is not where the server's is. No
command here needs a CAD sandbox.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import time

import pytest
from gateway_harness import EXAMPLES, User, data_for, end_what_runs_in
from ide_harness import FakeIde
from issuer_harness import certificate

from partcad_ide_client import protocol
from partcad_utils import framing
from partcad_utils.framing import read_message, write_message

TOKEN = "t" * 40


class Forwarded:
    """A client of the daemon's protocol that knows nothing of servers: the editor extension, as far as this goes."""

    def __init__(self, endpoint):
        self._endpoint = endpoint
        self.logged = []
        self._id = 0

    def __enter__(self):
        self._connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._connection.settimeout(240)
        self._connection.connect(self._endpoint)
        self._stream = self._connection.makefile("rwb")
        return self

    def __exit__(self, *exc):
        self._stream.close()
        self._connection.close()

    def ask(self, method, params):
        self._id += 1
        write_message(self._stream, {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        while True:
            message = read_message(self._stream)
            assert message is not None, "the forwarder closed the connection"
            if message.get("id") == self._id:
                assert "result" in message, message
                return message["result"]
            self.logged.append(json.dumps(message))


def shows(editor):
    return [message for message in editor.received if message["type"] == protocol.MSG_SHOW]


def test_pc_works_on_a_server_s_workspace(server_process, state_dir, user):
    """What stage 3 proves itself by: a list and an inspection, through `--remote`, and through the forwarder."""
    root = os.path.join(state_dir, "srv", "robot")
    shutil.copytree(os.path.join(EXAMPLES, "produce_part_basic"), root)
    # The server's copy has a part this user's does not: which one answered is then to be seen.
    with open(os.path.join(root, "partcad.yaml"), "a", encoding="utf-8") as f:
        f.write("sketches:\n  only-there:\n    type: svg\n    summary: Held by the server alone\n")
    with open(os.path.join(root, "only-there.svg"), "w", encoding="utf-8") as f:
        f.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><path d="M0 0h9v9H0z"/></svg>')
    server = server_process(data_for(root, auth={"token": {"value": TOKEN}}))

    user.pc("remote", "add", "farm", server.url(), "--workspace", "robot")
    assert "pc remote login farm" in user.pc("--remote", "farm", "list", "parts", fails=True)
    said = user.pc("remote", "login", "farm", stdin="wrong\n", fails=True)
    assert "does not take this credential" in said and "wrong" not in said
    assert "token:default" in user.pc("remote", "login", "farm", stdin=TOKEN + "\n")
    config = user.pc("config")
    assert server.url() in config and TOKEN not in config

    # Named for one command. The object is described from the file, which is said to be this user's.
    said = user.pc("--remote", "farm", "list", "parts")
    assert "cube" in said and "cylinder" in said
    assert "Held by the server alone" in user.pc(
        "--remote", "farm", "ide", "view", "--verbal", "--sketch", "only-there"
    )
    # Given to it from now on: a workspace, and not whatever directory somebody was in.
    assert "is not a PartCAD workspace" in user.pc("remote", "use", "farm", cwd=user.home, fails=True)
    with open(os.path.join(user.home, ".partcad", "config.yaml"), encoding="utf-8") as f:
        before = f.read()
    assert "of this checkout alone" in user.pc("remote", "use", "farm")
    with open(os.path.join(user.home, ".partcad", "config.yaml"), encoding="utf-8") as f:
        assert f.read() == before
    said = user.pc("info", "cube_01")
    assert root not in said, said
    said = user.pc("remote", "status")
    assert "robot (" in said and "administrator" in said and "serves:     " + user.root in said
    assert user.daemons() == []

    # And as the editor extension does it: the endpoint 'pc daemon start' prints, spoken to as a daemon.
    endpoint = user.pc("daemon", "start").strip().splitlines()[-1]
    assert endpoint.endswith("remote-farm.socket")
    assert user.pc("daemon", "start").strip().splitlines()[-1] == endpoint
    with Forwarded(endpoint) as service:
        context = service.ask("context.create", {"url": "file://" + user.root})["context"]
        service.ask("list.objects", {"context": context, "kind": "sketches"})
        assert any("only-there" in line for line in service.logged)
        # An object, and the file it is read from, which is this user's own.
        source = service.ask("object.source", {"context": context, "object": "only-there", "kind": "sketch"})
        assert source["path"] == os.path.join(user.root, "only-there.svg")
    assert user.daemons() == []

    user.pc("daemon", "stop")
    assert not os.path.exists(endpoint)
    assert "daemon.stop" not in {line.get("method") for line in server.lines()}
    # The server went on.
    assert "cube" in user.pc("list", "parts")
    assert "only-there" not in user.pc("--remote", "local", "list", "sketches")
    assert len(user.daemons()) == 1
    assert TOKEN not in json.dumps(server.lines())
    user.pc("remote", "remove", "farm")
    assert not os.path.exists(os.path.join(user.state_dir, "remotes", "farm"))


@pytest.mark.cad
def test_a_file_is_made_on_the_server_and_comes_back(server_process, state_dir, user, monkeypatch, request):
    """The other half of that proof, a render: in the server's workspace by `--remote`, and as bytes by the forwarder."""
    monkeypatch.setenv("PC_PYTHON_SANDBOX", "none")
    # Somebody has an editor open on the server's machine too, which is nobody's to draw in.
    editor, theirs = FakeIde(capabilities=[protocol.CAP_BINARY, protocol.CAP_OFFER]), FakeIde()
    request.addfinalizer(editor.close)
    request.addfinalizer(theirs.close)
    monkeypatch.setenv("PARTCAD_IDE_PORT", str(theirs.port))
    user.env["PARTCAD_IDE_PORT"] = str(editor.port)
    root = os.path.join(state_dir, "srv", "robot")
    shutil.copytree(os.path.join(EXAMPLES, "produce_part_basic"), root)
    server = server_process(data_for(root, auth={"token": {"value": TOKEN}}))
    user.pc("remote", "add", "farm", server.url(), "--workspace", "robot")
    user.env.update(PC_REMOTE_TOKEN=TOKEN, PC_REMOTE="farm")
    user.pc("design", "export", "-t", "step", "cube_01")
    with open(os.path.join(root, "cube_01.step"), "rb") as f:
        assert f.read().startswith(b"ISO-10303-21;")
    assert not os.path.exists(os.path.join(user.root, "cube_01.step"))
    with Forwarded(user.pc("daemon", "start").strip().splitlines()[-1]) as service:
        context = service.ask("context.create", {"url": "file://" + user.root})["context"]
        asked = {"context": context, "object": "cube_01", "kind": "part", "format": "step"}
        made = service.ask("render.inline", asked)
        assert framing.as_bytes(made["content"]).startswith(b"ISO-10303-21;")
        # The editor asks for a show as it asks a daemon here, and is shown it as by one.
        assert editor.received == []
        service.ask("inspect.object", {"context": context, "object": "cube_01"})
        [(name, camera)] = [(show["name"], show["keepCamera"]) for show in shows(editor)]
        assert (name, camera) == ("cube_01", False)
        [first] = editor.shown().values()
        assert framing.as_bytes(first)[:4] == b"glTF"
        service.ask("inspect.object", {"context": context, "object": "cube_01"})
        assert shows(editor)[-1]["keepCamera"] is True
        # The same geometry again is offered, and not sent.
        assert editor.types().count(protocol.MSG_OFFER) == 2
        assert list(shows(editor)[-1][protocol.KEY_OBJECT][protocol.KEY_GEOMETRY].values()) == [None]
    # A command is an end of its own. (This stand-in listens to one at a time, and the forwarder has the first.)
    another = FakeIde()
    request.addfinalizer(another.close)
    user.env["PARTCAD_IDE_PORT"] = str(another.port)
    said = user.pc("ide", "view", "cylinder_01")
    assert shows(another)[-1]["name"] == "cylinder_01" and "No PartCAD IDE" not in said
    another.close()
    assert "No PartCAD IDE with an open Digital Thread detected" in user.pc("ide", "view", "cylinder_01")
    assert theirs.connections == 0
    user.pc("daemon", "stop")
    assert user.daemons() == []


def test_ssh_needs_no_server(state_dir, user):
    """Specification 28: with an `ssh` that runs what it is told to on this machine, as the host's shell would."""
    root = os.path.join(state_dir, "srv", "my robot")
    shutil.copytree(os.path.join(EXAMPLES, "produce_part_basic"), root)
    bin_dir = os.path.join(state_dir, "bin")
    os.makedirs(bin_dir)
    told = os.path.join(state_dir, "told")
    with open(os.path.join(bin_dir, "ssh"), "w", encoding="utf-8") as f:
        # The last argument is what the host's shell is given; the state directory is the host's own.
        f.write('#!/bin/sh\nprintf "%%s\\n" "$@" > "%s"\n' % told)
        f.write('for last; do :; done\ncd / && PC_INTERNAL_STATE_DIR="%s" exec sh -c "$last"\n' % (state_dir + "/h"))
    os.chmod(os.path.join(bin_dir, "ssh"), 0o755)
    user.env["PATH"] = bin_dir + os.pathsep + user.env["PATH"]

    service = "%s -m partcad_service_json_rpc" % sys.executable
    url = "ssh://ana@farm:2222" + root.replace(" ", "%20")
    user.pc("remote", "add", "farm", url, "--service", service)
    user.pc("remote", "use", "farm")
    said = user.pc("list", "parts")
    assert "cube" in said and "cylinder" in said and root not in said
    with open(told, encoding="utf-8") as f:
        words = f.read().splitlines()
    assert words[:3] == ["-T", "-p", "2222"] and "ana@farm" in words
    assert words[-1] == "cd '%s' && exec %s --stdio" % (root, service)
    assert "by 'ssh'" in user.pc("remote", "status")
    # Nothing is left running on either machine.
    from partcad_client import daemon

    assert user.daemons() == [] and daemon.live_daemon_dirs(state_dir=state_dir + "/h") == []

    # An 'ssh' that cannot connect is its own explanation, and not a reason to run here.
    with open(os.path.join(bin_dir, "ssh"), "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\necho 'ssh: connect to host farm port 2222: Connection refused' >&2\nexit 255\n")
    said = user.pc("list", "parts", fails=True)
    assert "ssh could not connect" in said and "Connection refused" in said and user.daemons() == []


def test_one_workspace_is_a_server_s_and_the_one_beside_it_this_machine_s(server_process, state_dir, user):
    """Specification 55, with two of one user's workspaces open at the same time."""
    root = os.path.join(state_dir, "srv", "robot")
    shutil.copytree(os.path.join(EXAMPLES, "produce_part_basic"), root)
    beside = os.path.join(user.home, "beside")
    shutil.copytree(user.root, beside)
    server = server_process(data_for(root, auth={"token": {"value": TOKEN}}))
    user.pc("remote", "add", "farm", server.url(), "--workspace", "robot")
    user.pc("remote", "login", "farm", stdin=TOKEN + "\n")

    # Both open: this machine's daemon serves each.
    here = user.pc("daemon", "start").strip().splitlines()[-1]
    other = user.pc("daemon", "start", cwd=beside).strip().splitlines()[-1]
    assert here != other and len(user.daemons()) == 2
    assert "is served by the remote 'farm'" in user.pc("remote", "use", "farm")
    endpoint = user.pc("daemon", "start").strip().splitlines()[-1]
    assert endpoint.endswith("remote-farm.socket")
    assert user.pc("daemon", "start", cwd=beside).strip().splitlines()[-1] == other
    with Forwarded(endpoint) as given, Forwarded(other) as kept:
        there = given.ask("context.create", {"url": "file://" + user.root})["context"]
        given.ask("list.objects", {"context": there, "kind": "parts"})
        kept.ask("list.objects", {"context": kept.ask("context.create", {"url": "file://" + beside})["context"]})
        assert given.ask("server.workspace.list", {})["workspaces"][0]["name"] == "robot"
    said = user.pc("remote", "status")
    assert "serves:     " + user.root in said and "this checkout's " in said and "says so" in said
    assert "served by this machine" in user.pc("remote", "status", cwd=beside)
    # And back: 'none' is said, and not only left unsaid.
    assert "is served by this machine" in user.pc("remote", "use", "--local")
    assert user.pc("daemon", "start").strip().splitlines()[-1] == here
    assert "remote: local  (this checkout's)" in user.pc("config")


def test_a_session_brings_what_its_workspace_is_configured_with(state_dir, user):
    """Specification 88, as the editor extension does it: a daemon reads neither file, and leaves for neither."""

    def start(*args, **how):
        return json.loads(user.pc("daemon", "start", "--json", *args, **how).strip().splitlines()[-1])

    began = start()
    pid = os.path.join(os.path.dirname(began["endpoint"]), "pid")
    with open(pid, encoding="utf-8") as f:
        served_by = f.read()
    repository, checkout = began["files"]
    assert repository == os.path.join(user.root, ".partcad", "config.yaml") and checkout.startswith(user.state_dir)
    assert not os.path.exists(repository) and not os.path.exists(checkout) and began["notice"] is None

    with Forwarded(began["endpoint"]) as before:

        def look(session, config):
            """Load the package, with the configuration its session begins with where it says one, and list it."""
            begins = {"path": user.root, **({} if config is None else {"userConfig": config})}
            session.ask("ensure_loaded", begins)
            session.logged.clear()
            session.ask("package.load", begins)
            return any("cube" in line for line in session.logged)

        assert look(before, began["userConfig"])
        os.makedirs(os.path.dirname(repository))
        with open(repository, "w", encoding="utf-8") as f:
            f.write("cacheBucket: s3://theirs\ncacheBucketWrite: false\n")
        with open(checkout, "w", encoding="utf-8") as f:
            f.write("country: SE\n")
        os.chmod(checkout, 0o600)
        # Asked again, with what this machine's `pc` was told besides.
        again = start()
        assert again["endpoint"] == began["endpoint"]
        assert again["userConfig"]["country"] == "SE" and began["userConfig"].get("country") != "SE"
        assert (again["userConfig"]["cacheBucket"], again["userConfig"]["cacheBucketWrite"]) == ("s3://theirs/", False)
        # Long enough for whoever watched them to have seen it.
        time.sleep(3)
        with open(pid, encoding="utf-8") as f:
            assert f.read() == served_by
        with Forwarded(again["endpoint"]) as after:
            assert look(after, again["userConfig"]) and look(before, None)
    said = user.pc("daemon", "status", "config")
    assert "country: SE" not in said and "theirs" not in said and "of this checkout" not in said
    said = user.pc("config")
    assert "country: SE  (this checkout's)" in said and "cache_bucket: s3://theirs/  (the repository's)" in said
    # And with nothing started, for a window that runs a service of its own.
    user.pc("daemon", "stop")
    assert start("--only-config")["userConfig"]["country"] == "SE" and user.daemons() == []


def test_a_workspace_follows_the_cache_of_its_remote(server_process, state_dir, user, monkeypatch):
    """Specifications 84, 86 and 64, against a server. Nothing is built, so nobody asks the bucket for anything."""
    monkeypatch.setenv("PC_CACHE_BUCKET", "az://acmecad/cache/partcad")
    server = server_process(data_for(user.root, auth={"token": {"value": TOKEN}}))
    user.pc("remote", "add", "farm", server.url(), "--workspace", "robot")
    # Not logged in: it is given to the remote as it always was, and told what is missing.
    said = user.pc("remote", "use", "farm")
    assert "is served by the remote 'farm'" in said and "could not be asked for its cache" in said
    user.pc("remote", "login", "farm", stdin=TOKEN + "\n")
    said = user.pc("remote", "status")
    assert "cache:      az://acmecad/cache/partcad/\n" in said and "'pc remote use farm' has it read" in said

    said = user.pc("remote", "use", "farm")
    assert "az://acmecad/cache/partcad/ first" in said and "'az login'" in said and "remotes.farm.cache" in said
    assert "partcad/ <- read by this workspace" in user.pc("remote", "status")
    read = "Cache of its remote: az://acmecad/cache/partcad/, read and never written"
    assert read in user.pc("config")
    # How it is used: for its cache alone, and for all but it.
    said = user.pc("remote", "use", "farm", "--cache-only")
    assert "is served by this machine, and reads the cache of the remote 'farm'" in said
    said = user.pc("remote", "status")
    assert "partcad/ <- read" in said and "serves:     nothing here: this machine serves" in said
    assert user.pc("daemon", "start").strip().splitlines()[-1].endswith("/socket") and read in user.pc("config")
    assert "first, which is read" not in user.pc("remote", "use", "farm", "--no-cache")
    said = user.pc("remote", "status")
    assert "not read by this workspace, as its settings say" in said and "serves:     " + user.root in said
    # What it is not asked with.
    for asked, why in (
        (("farm", "--cache-profile", "cad"), "No such option"),
        (("farm", "--workspace", "robot"), "No such option"),
        (("farm", "--cache-only", "--no-cache"), "uses nothing of the remote"),
        (("--local", "--cache-only"), "name it"),
        (("farm", "--local"), "Name a remote"),
        (("nowhere",), "no remote called 'nowhere'"),
        # Over 'http://' to this machine: no address for a repository to name.
        (("farm", "--save"), "not for a repository to say"),
    ):
        assert why in user.pc("remote", "use", *asked, fails=True)
    assert "not read here" in user.pc("config")
    user.pc("remote", "use", "--local")
    assert "Cache of its remote" not in user.pc("config") and "served by this machine" in user.pc("remote", "status")
    # A server that has moved its cache since.
    user.pc("remote", "use", "farm")
    server.process.terminate()
    server.process.wait(60)
    monkeypatch.setenv("PC_CACHE_BUCKET", "az://acmecad/elsewhere")
    moved = server_process(data_for(user.root, auth={"token": {"value": TOKEN}}))
    user.pc("remote", "add", "farm", moved.url(), "--workspace", "robot", "--replace")
    user.pc("remote", "login", "farm", stdin=TOKEN + "\n")
    said = user.pc("remote", "status")
    assert "cache:      az://acmecad/elsewhere/" in said and "'pc remote use farm' asks again" in said


def test_a_repository_carries_its_server_and_whoever_clones_it_is_told(server_process, state_dir, user, monkeypatch):
    """Specifications 81 to 85, as it is: an administrator, a commit, and somebody who has only the clone."""
    git = shutil.which("git")
    if git is None:
        pytest.skip("there is no git here")
    for name in ("NO_PROXY", "no_proxy"):
        user.env[name] = "localhost,127.0.0.1"
    monkeypatch.setenv("PC_CACHE_BUCKET", "az://acmecad/cache")
    authority = certificate(state_dir, "ca", ca=True)
    own = certificate(state_dir, "server", authority)
    root = os.path.join(state_dir, "srv", "robot")
    shutil.copytree(os.path.join(EXAMPLES, "produce_part_basic"), root)
    listen = [{"address": "127.0.0.1:0", "auth": ["token"], "tls": {"certFile": own[0], "keyFile": own[1]}}]
    server = server_process({**data_for(root, auth={"token": {"value": TOKEN}}), "listen": listen})
    # Which is how a machine knows an authority of its company's: nothing of PartCAD's says it.
    user.env["SSL_CERT_FILE"] = authority[0]
    user.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

    def run_git(*args, cwd=user.root):
        subprocess.run(
            [git, "-c", "user.name=a", "-c", "user.email=a@example.com", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
        )

    run_git("init", "-q")
    with open(os.path.join(user.root, ".gitignore"), "w", encoding="utf-8") as f:
        f.write(".partcad\n")
    user.pc("remote", "add", "farm", server.url(), "--workspace", "robot")
    user.pc("remote", "login", "farm", stdin=TOKEN + "\n")
    user.pc("remote", "use", "farm")
    said = user.pc("remote", "use", "farm", "--save")
    path = os.path.join(user.root, ".partcad", "config.yaml")
    assert "%s says so" % path in said and "Commit " in said and "have git ignore it" in said
    # As it is told to.
    with open(os.path.join(user.root, ".gitignore"), "w", encoding="utf-8") as f:
        f.write(".partcad/*\n!.partcad/config.yaml\n")
    assert "ignore" not in user.pc("remote", "use", "farm", "--save")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert TOKEN not in text and "az://acmecad/cache/" in text
    assert "the repository's " + path in user.pc("remote", "status")
    run_git("add", "-A")
    run_git("commit", "-q", "-m", "x")

    # Somebody else, on another machine: no remote of their own, and no login.
    other = User(os.path.join(state_dir, "o"))
    other.env.update({key: user.env[key] for key in ("SSL_CERT_FILE", "NO_PROXY", "no_proxy")})
    shutil.rmtree(other.root)
    run_git("clone", "-q", user.root, other.root, cwd=state_dir)
    said = other.pc("list", "parts", fails=True)
    # Told once where it is about to go, and by whose word.
    told = "is served by the PartCAD server 'farm' (%s)" % server.url()
    assert told in said and "pc remote use --local" in said and "pc remote login farm" in said
    said = other.pc("list", "parts", fails=True)
    assert told not in said and "pc remote login farm" in said
    assert "This repository says that the remote 'farm' is at " + server.url() in other.pc(
        "remote", "login", "farm", stdin=TOKEN + "\n"
    )
    assert "cube" in other.pc("list", "parts")
    assert "robot" in other.pc("remote", "list") and "of this repository" in other.pc("remote", "list")
    # Another address under that name gets nothing of theirs.
    before = len(server.lines())
    with open(os.path.join(other.root, ".partcad", "config.yaml"), "w", encoding="utf-8") as f:
        f.write(text.replace("127.0.0.1", "localhost"))
    said = other.pc("list", "parts", fails=True)
    assert "is served by the PartCAD server 'farm' (https://localhost" in said and "not sent here" in said
    assert len(server.lines()) == before
    # Nor does whoever has one of that name, and logs in to it here, send this one anything.
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace("127.0.0.1", "localhost"))
    said = user.pc("remote", "login", "farm", stdin=TOKEN + "\n", fails=True)
    assert "nothing was sent" in said and server.url() in said and TOKEN not in said
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    assert len(server.lines()) == before
    # And this user's word for their own checkout is the last.
    other.pc("remote", "use", "--local")
    assert "cube" in other.pc("list", "parts") and len(other.daemons()) == 1
    assert len(server.lines()) == before
    # Taken out of the repository again.
    said = user.pc("remote", "use", "--local", "--save")
    assert "is served by this machine" in said and "Commit" in said


def test_no_daemon_outlives_a_test(state_dir):
    """What `state_dir` does as it ends, whoever a test makes a user of: what runs in it ends, and nothing else does."""
    here, there = (User(os.path.join(state_dir, name)) for name in ("a", "b"))
    for user in (here, there):
        user.pc("list", "parts")
        assert len(user.daemons()) == 1
    end_what_runs_in(os.path.join(state_dir, "a"))
    assert here.daemons() == [] and len(there.daemons()) == 1


def test_a_server_is_told_of_its_workspaces_from_the_command_line(server_process, state_dir, user):
    """`pc server workspace`, over the socket of the server of this machine."""
    path = os.path.join(state_dir, "server", "server.sock")
    server = server_process({"listen": [{"address": "unix:" + path, "auth": ["peer"]}]})
    server.listening()
    user.env["PC_INTERNAL_STATE_DIR"] = state_dir
    config = ("--config", server.config)
    # The first thing a new administrator does, and what it is worth until somebody is let in.
    said = user.pc("server", "token", "add", "ana", *config)
    assert "has no 'roles'" in said and "'token:ana' under 'roles'" in said
    assert "There are no workspaces" in user.pc("server", "workspace", "list", *config)
    assert "one of them" in user.pc("server", "workspace", "add", "robot", *config, fails=True)
    user.pc("server", "workspace", "add", "robot", "--directory", user.root, *config)
    said = user.pc("server", "workspace", "list", *config)
    assert said.split()[:3] == ["robot", "directory", "ready"] and "administrator" in said
    assert "not a clone" in user.pc("server", "workspace", "sync", "robot", *config, fails=True)
    # What a client then does with it.
    user.pc("remote", "add", "here", "unix://" + path, "--workspace", "robot")
    assert "cube_01" in user.pc("--remote", "here", "list", "parts")
    user.pc("server", "workspace", "remove", "robot", *config)
    assert "There are no workspaces" in user.pc("--remote", "here", "server", "workspace", "list")
    server.process.terminate()
    assert server.process.wait(60) == 0
    assert "cannot be reached" in user.pc("server", "workspace", "list", *config, fails=True)
