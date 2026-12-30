#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc server`: what one does to a server of this machine, and `pc daemon` where a server of another serves the workspace.

Run in this process: the services are asked of a stand-in for the machine's manager, and the workspaces of a server on a
thread. `test_remote_e2e.py`, `test_server_e2e.py` and `test_service.py` have the rest.
"""

import json
import logging
import os
import sys

import pytest
from gateway_harness import served_beside

from partcad_client import daemon

pytestmark = pytest.mark.skipif(os.name == "nt", reason="a PartCAD server runs on Linux and macOS")


@pytest.fixture
def machine(person, monkeypatch):
    """This machine with a service manager that does as it is told, and nobody's files but the test's."""
    from partcad_service_json_rpc.server.service import manage

    class Told(list):
        answers = {}

        def __call__(self, argv):
            self.append(list(argv))
            return next((said for word, said in self.answers.items() if word in argv), manage.Result(0, ""))

    told = Told()
    told.answers = {}
    real = manage.Manager
    told.root = os.path.join(person.directory, "root")

    def manager(system=False):
        return real(system=system, root=told.root, home=person.home, uid=0 if system else 1000, run=told)

    monkeypatch.setattr(manage, "Manager", manager)
    monkeypatch.setattr(manage, "executable", lambda: "/opt/partcad/partcad-json-rpc")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    told.unit = manager().unit
    return told


def _configure(person, **data):
    path = os.path.join(person.directory, "server.yaml")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"diagnostics": {"listen": None}, **data}, f)
    return path


# ---- a service


def test_a_service_is_installed_with_what_this_pc_is_configured_with(machine, person):
    said = person.pc("server", "install")
    own = os.path.join(person.state_dir, "server", "server.yaml")
    assert own in said and "'pc server status' asks how it is" in said
    with open(machine.unit, encoding="utf-8") as f:
        unit = f.read()
    # Its state directory is said, being no default, and so is where conda, Docker and git are.
    assert "/opt/partcad/partcad-json-rpc" in unit and person.state_dir in unit and os.environ["PATH"] in unit
    assert machine[-1][0] in ("systemctl", "launchctl") and os.path.exists(own)

    with open(machine.unit, encoding="utf-8") as f:
        before = f.read()
    # One it would not start with is said now, and nothing is installed over the one there is.
    wrong = _configure(person, listen=[{"address": "0.0.0.0:80", "auth": []}])
    assert "Usage" in person.pc("server", "install", "--config", wrong, fails=True)
    with open(machine.unit, encoding="utf-8") as f:
        assert f.read() == before
    mine = _configure(person, shutdown={"grace": 77})
    person.pc("server", "install", "--config", mine)
    with open(machine.unit, encoding="utf-8") as f:
        assert mine in f.read()

    said = person.pc("server", "uninstall")
    assert "a service no more" in said and not os.path.exists(machine.unit) and not os.path.exists(own)
    assert "No PartCAD server is installed" in person.pc("server", "uninstall", fails=True)


def test_a_service_of_the_machine_has_a_state_of_its_own(machine, person):
    mac = sys.platform == "darwin"
    whose = ("--run-as", "partcad") if mac else ()
    said = person.pc("server", "install", "--system", *whose)
    assert "'pc server status --system' asks how it is" in said
    installed = [os.path.join(where, name) for where, _, names in os.walk(machine.root) for name in names]
    text = "".join(open(path, encoding="utf-8").read() for path in installed)
    # Whose it is, and nothing of whoever installed it.
    assert "/opt/partcad/partcad-json-rpc" in text and "partcad" in text
    assert person.home not in text and person.state_dir not in text
    assert "a service no more" in person.pc("server", "uninstall", "--system")
    for asked in ([("--system",)] if mac else [("--run-as", "ana"), ("--system", "--run-as", "ana")]):
        assert "--run-as" in person.pc("server", "install", *asked, fails=True)


def test_a_manager_that_refuses_is_said(machine, person):
    from partcad_service_json_rpc.server.service.manage import Result

    machine.answers = {"enable": Result(1, "no bus"), "bootstrap": Result(1, "no bus")}
    assert "no bus" in person.pc("server", "install", fails=True)


def test_how_a_service_is_and_whether_it_answers_are_two_questions(machine, person):
    from partcad_service_json_rpc.server.service.manage import Result

    # Started by hand, for all the manager knows: what is asked is whether it can be used.
    path = os.path.join(person.directory, "srv", "s.sock")
    data = {"listen": [{"address": "unix:" + path, "auth": ["peer"]}]}
    config = _configure(person, **data)
    said = person.pc("server", "status", "--config", config, fails=True)
    assert "service:  not installed" in said and "does not answer" in said
    with served_beside(os.path.join(person.directory, "srv"), data):
        said = person.pc("server", "status", "--config", config)
        assert "service:  not installed" in said and "answers: ready" in said
        person.pc("server", "install", "--config", config)
        machine.answers = {"is-active": Result(0, "active"), "is-enabled": Result(0, "enabled")}
        machine.answers["print"] = Result(0, "x = {\n\tstate = running\n}")
        said = person.pc("server", "status", "--config", config)
        assert ("active, enabled" in said or "running" in said) and "answers: ready" in said


def test_a_configuration_is_checked_as_the_server_would(person):
    server = logging.getLogger("partcad_service_json_rpc.server")
    level = server.level
    try:
        good = _configure(person, limits={"contexts": 4})
        assert "%s: a server starts with this" % good in person.pc("server", "check", "--config", good)
        bad = _configure(person, limits={"contexts": "many"})
        assert "contexts" in person.pc("server", "check", "--config", bad, fails=True)
        certificate = _configure(
            person,
            serverNames=["farm"],
            listen=[{"address": "0.0.0.0:0", "auth": ["token"], "tls": {"certFile": "/none", "keyFile": "/none"}}],
        )
        assert "/none" in person.pc("server", "check", "--config", certificate, fails=True)
    finally:
        server.setLevel(level)


# ---- its tokens


def test_tokens_are_made_listed_and_taken_back(person):
    file = os.path.join(person.directory, "tokens")
    config = _configure(person, auth={"token": {"file": file}})
    said = person.pc("server", "token", "add", "ana", "--config", config)
    token = said.splitlines()[0]
    # A name nothing is given to: said while whoever made it is there to read it.
    assert "'token:ana'" in said and "has no 'roles'" in said
    assert "has no 'roles'" not in person.pc("server", "token", "add", "ci", "--expires", "90d", "--file", file)
    listed = person.pc("server", "token", "list", "--config", config)
    assert "ana\t" in listed and "does not expire" in listed and "until 20" in listed and token not in listed
    assert "is taken back" in person.pc("server", "token", "remove", "ana", "--config", config)
    assert "There is no token called 'ana'" in person.pc("server", "token", "remove", "ana", "--file", file, fails=True)
    assert "ana\t" not in person.pc("server", "token", "list", "--file", file)
    for asked, why in (
        (("add", "x", "--file", file, "--expires", "soon"), "--expires"),
        (("add", "x", "--file", file, "--config", config), "'--file' names the token file"),
        (("add", "ci", "--file", file), "ci"),
    ):
        assert why in person.pc("server", "token", *asked, fails=True)
    with open(file, "w", encoding="utf-8") as f:
        f.write("[not a file of tokens")
    for asked in (("list",), ("add", "x"), ("remove", "x")):
        assert file in person.pc("server", "token", *asked, "--file", file, fails=True)


# ---- its workspaces


def test_the_workspaces_of_a_server_are_its_own_to_say(person):
    """A clone, from added to taken out: what the server is asked, and what is told of its answer."""
    from test_workspaces import Upstream

    upstream = Upstream(person.directory)
    first = upstream.push(partcad_yaml="name: //arm\n")
    path = os.path.join(person.directory, "srv", "s.sock")
    data = {"listen": [{"address": "unix:" + path, "auth": ["peer"]}]}
    config = ("--config", _configure(person, **data))
    asking = ("server", "workspace")
    assert "cannot be reached" in person.pc(*asking, "list", *config, fails=True)
    with served_beside(os.path.join(person.directory, "srv"), data):
        assert "There are no workspaces here for you" in person.pc(*asking, "list", *config)
        for asked, why in (
            (("add", "robot"), "one of them"),
            (("add", "robot", "--directory", person.root, "--ref", "main"), "are of a repository"),
            (("sync", "nowhere"), "There is no workspace"),
        ):
            assert why in person.pc(*asking, *asked, *config, fails=True)
        assert "is served now\n" in person.pc(*asking, "add", "robot", "--directory", person.root, *config)
        said = person.pc(*asking, "add", "arm", "--git", upstream.url, "--ref", "main", "--refresh", "600", *config)
        assert "is served now; it is cloned when somebody first asks for it" in said
        assert "arm is at %s" % first[:12] in person.pc(*asking, "sync", "arm", *config)
        listed = person.pc(*asking, "list", *config)
        assert "robot\tdirectory\tready" in listed and "at %s (main)" % first[:12] in listed
        assert "arm is still at" in person.pc(*asking, "sync", "arm", *config)

        # Somebody pushes, and somebody else changed something on the server.
        second = upstream.push(partcad_yaml="name: //arm\ndesc: x\n")
        [clone] = [
            os.path.join(where, "arm")
            for where, names, _ in os.walk(os.path.join(person.directory, "srv"))
            if "arm" in names
        ]
        with open(os.path.join(clone, "partcad.yaml"), "a", encoding="utf-8") as f:
            f.write("# mine\n")
        assert "1 changed or new file(s) (partcad.yaml)" in person.pc(*asking, "sync", "arm", *config, fails=True)
        assert "1 file(s) changed" in person.pc(*asking, "list", *config)
        assert "at %s" % second[:12] in person.pc(*asking, "sync", "arm", "--discard", *config)
        assert "is served no more" in person.pc(*asking, "remove", "arm", *config)
        assert "arm" not in person.pc(*asking, "list", *config)

        # Asked by the name of a remote as well, whatever this machine's own server is.
        person.pc("remote", "add", "here", "unix://" + path, "--workspace", "robot")
        assert "robot\tdirectory" in person.pc("--remote", "here", *asking, "list")


def test_a_server_that_cannot_be_asked_says_what_it_lacks(person):
    config = _configure(person, listen=[{"address": "127.0.0.1:0", "auth": ["token"]}])
    said = person.pc("server", "workspace", "list", "--config", config, fails=True)
    assert "listens on no unix socket" in said and "'auth: [peer]'" in said
    person.pc("remote", "add", "host", "ssh://ana@farm/srv/robot")
    said = person.pc("--remote", "host", "server", "workspace", "list", fails=True)
    assert "over SSH, where there is no server to ask" in said


# ---- `pc daemon`, where a server of another machine serves the workspace


def test_the_daemon_of_a_remote_s_workspace_is_this_machine_s_end_of_it(person):
    data = {"workspaces": {"list": [{"name": "robot", "directory": person.root}]}}
    data.update(roles={"administrator": ["token:ana"], "viewer": ["token:vi"]}, audit={"node": "i-0123"})
    with served_beside(os.path.join(person.directory, "srv"), data) as running:
        person.pc("remote", "add", "farm", running.url, "--workspace", "robot")
        person.pc("remote", "use", "farm")
        # What it cannot do is its own error, and no reason to serve the workspace here.
        said = person.pc("daemon", "start", fails=True)
        assert "pc remote login farm" in said
        assert daemon.live_daemon_dirs(state_dir=person.state_dir) == []
        person.pc("remote", "login", "farm", stdin=running.token("vi") + "\n")
        endpoint = person.pc("daemon", "start").strip().splitlines()[-1]
        assert endpoint.endswith("remote-farm.socket") and os.path.exists(endpoint)
        # The same one again, for whoever asks next; and as the editor asks.
        assert person.pc("daemon", "start").strip().splitlines()[-1] == endpoint
        told = json.loads(person.pc("daemon", "start", "--json").strip().splitlines()[-1])
        assert told["endpoint"] == endpoint
        assert "administrator" in person.pc("daemon", "restart", fails=True)
        assert "Stopped the connection to the remote 'farm'" in person.pc("daemon", "stop")
        assert not os.path.exists(endpoint)
        assert "No connection to the remote 'farm' was running" in person.pc("daemon", "stop")
        # Every daemon of this user's, which is none, and the connections with them.
        assert person.pc("daemon", "start").strip().splitlines()[-1] == endpoint
        assert "Stopped the connections to remotes" in person.pc("daemon", "stop", "--all")
        assert not os.path.exists(endpoint)

        person.pc("remote", "login", "farm", stdin=running.token("ana") + "\n")
        assert not running.gateway.restart_asked.is_set()
        assert "i-0123" in person.pc("daemon", "restart")
        assert running.gateway.restart_asked.is_set()


def test_only_what_a_remote_serves_is_what_the_addon_asks_for(person):
    """FreeCAD's addon starts a daemon of its own, and asks only whether there is a server instead."""
    told = json.loads(person.pc("daemon", "start", "--only-remote", "--json").strip().splitlines()[-1])
    assert told["endpoint"] is None
    told = json.loads(person.pc("daemon", "start", "--only-config", "--json").strip().splitlines()[-1])
    assert told["endpoint"] is None and "userConfig" in told
    person.pc("remote", "add", "host", "ssh://ana@farm/srv/robot")
    assert "over SSH" in person.pc("--remote", "host", "daemon", "restart", fails=True)
    # Named and not there: an error of whoever named it.
    for command in ("start", "stop", "restart"):
        assert "nowhere" in person.pc("--remote", "nowhere", "daemon", command, fails=True)
