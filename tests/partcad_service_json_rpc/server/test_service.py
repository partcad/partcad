#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The server as a service of the machine: what is written, what is taken back, and a configuration read again.

There is no service manager to spare in a test, so `run` stands in for `systemctl` and `launchctl` and says what it was
asked. The units themselves are held to `systemd-analyze` where this machine has it.
"""

import asyncio
import os
import pathlib
import plistlib
import shutil
import signal
import ssl
import subprocess
import sys
import time

import aiohttp
import pytest
from gateway_harness import Caller, data_for
from issuer_harness import certificate

from partcad_service_json_rpc.server.config import ConfigError, from_data, load
from partcad_service_json_rpc.server.service import manage, templates
from partcad_service_json_rpc.server.service.manage import Manager, Result, ServiceError

SERVICE = pathlib.Path(__file__).resolve().parents[3] / "server" / "service"


class Told:
    """A service manager that does as it is told, or says it cannot."""

    def __init__(self, **answers):
        self.asked = []
        self.answers = answers

    def __call__(self, argv):
        self.asked.append(list(argv))
        for word, result in self.answers.items():
            if word.replace("_", "-") in argv:
                return result
        return Result(0, "")


def _files(directory):
    """Everything under `directory`: the directories, and what is in each file."""
    found = {}
    for where, directories, files in os.walk(directory):
        found.update({os.path.join(where, name): None for name in directories})
        for name in files:
            with open(os.path.join(where, name), encoding="utf-8") as f:
                found[os.path.join(where, name)] = f.read()
    return found


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """A machine of the test's: a root and a home, with something in each already."""
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    for directory in ("root/etc/systemd/system", "root/Library/LaunchDaemons", "home/.config"):
        (tmp_path / directory).mkdir(parents=True)
    (tmp_path / "home/.config/other.conf").write_text("mine", encoding="utf-8")

    def manager(told=None, **options):
        options = {"platform": "linux", "uid": 0 if options.get("system") else 1000, **options}
        return Manager(root=str(tmp_path / "root"), home=str(tmp_path / "home"), run=told or Told(), **options)

    manager.path = str(tmp_path)
    return manager


# ---- installed and taken back (specification 33)


@pytest.mark.parametrize("platform", ["linux", "darwin"])
@pytest.mark.parametrize("system", [False, True])
def test_a_machine_is_left_as_it_was(machine, platform, system):
    before = _files(machine.path)
    told = Told()
    manager = machine(told, platform=platform, system=system)
    service = templates.Service(executable="/opt/partcad/partcad-json-rpc")
    manager.install(service)
    unit = manager.unit
    with open(unit, encoding="utf-8") as f:
        assert "/opt/partcad/partcad-json-rpc" in f.read()
    started = told.asked[-1]
    assert ("bootstrap" in started) if platform == "darwin" else (started[-2:] == ["restart", "partcad-server"])
    assert ("--user" in started) is (platform == "linux" and not system)
    # Installed again, over itself: an upgrade, or another configuration.
    manager.install(service._replace(executable="/opt/other/partcad-json-rpc"))
    with open(unit, encoding="utf-8") as f:
        assert "/opt/other/partcad-json-rpc" in f.read()
    manager.uninstall()
    assert _files(machine.path) == before
    with pytest.raises(ServiceError, match="No PartCAD server is installed"):
        manager.uninstall()


def test_what_is_somebody_else_s_is_left_alone(machine):
    manager = machine()
    os.makedirs(os.path.dirname(manager.unit))
    with open(manager.unit, "w", encoding="utf-8") as f:
        f.write("[Service]\nExecStart=/usr/bin/mine\n")
    before = _files(machine.path)
    for do in (lambda: manager.install(templates.Service()), manager.uninstall):
        with pytest.raises(ServiceError, match="left alone"):
            do()
    assert _files(machine.path) == before
    # And what somebody put beside it since stays.
    os.unlink(manager.unit)
    os.rmdir(os.path.dirname(manager.unit))
    manager.install(templates.Service())
    beside = os.path.join(os.path.dirname(manager.unit), "mine.service")
    with open(beside, "w", encoding="utf-8") as f:
        f.write("mine")
    manager.uninstall()
    assert os.path.exists(beside) and not os.path.exists(manager.unit)


def test_a_configuration_somebody_wrote_in_is_kept(machine):
    manager = machine(system=True)
    said = manager.install(templates.Service())
    config = os.path.join(machine.path, "root/etc/partcad/server.yaml")
    assert any(config in line for line in said)
    with open(config, "a", encoding="utf-8") as f:
        f.write("serverNames: [farm]\n")
    manager.install(templates.Service())
    assert "farm" in _files(machine.path)[config]
    assert any("which is yours" in line for line in manager.uninstall())
    assert os.path.exists(config)


def test_a_service_of_a_user_with_no_configuration_begins_with_one(machine):
    """It is started in no workspace, so a server that serves the one it is started in would not start (section 11)."""
    before = _files(machine.path)
    begin = os.path.join(machine.path, "home/.partcad/server/server.yaml")
    manager = machine()
    assert any(begin in line for line in manager.install(templates.Service(), begin))
    config = load(os.path.join(machine.path, "home/.partcad"), environ={}, here=os.path.join(machine.path, "home"))
    (listener,) = config.listen
    assert config.source == begin and listener.path == begin.replace("server.yaml", "server.sock")
    assert listener.auth == ("peer",) and config.workspaces == []
    # Nobody else may write what says who may use it.
    assert os.stat(os.path.dirname(begin)).st_mode & 0o777 == 0o700
    manager.uninstall(begin)
    assert _files(machine.path) == before
    # Theirs, from the first word they write into it.
    manager.install(templates.Service(), begin)
    with open(begin, "a", encoding="utf-8") as f:
        f.write("limits: {contexts: 4}\n")
    manager.install(templates.Service(), begin)
    assert any(begin in line and "which is yours" in line for line in manager.uninstall(begin))
    assert "contexts: 4" in _files(machine.path)[begin]


def test_what_cannot_be_done_is_said(machine):
    with pytest.raises(ServiceError, match="sudo"):
        machine(system=True, uid=1000).install(templates.Service())
    with pytest.raises(ServiceError, match="home directory"):
        machine(system=True).install(templates.Service(executable="/home/ana/.venv/bin/partcad-json-rpc"))
    with pytest.raises(ServiceError, match="Linux and macOS"):
        Manager(platform="win32")
    failing = machine(Told(enable=Result(1, "Failed to connect to bus")))
    with pytest.raises(ServiceError, match="Failed to connect to bus"):
        failing.install(templates.Service())
    # One that cannot be stopped is not half removed.
    failing = machine(Told(disable=Result(1, "Failed to connect to bus")))
    with pytest.raises(ServiceError, match="left as it was"):
        failing.uninstall()
    assert os.path.exists(failing.unit)


@pytest.mark.parametrize(
    "written, leads_to",
    [
        # '/home' is a link itself: on some Linux systems, and on macOS.
        ("/home/ana/bin/partcad-json-rpc", "/var/home/ana/bin/partcad-json-rpc"),
        ("/home/ana/bin/partcad-json-rpc", "/System/Volumes/Data/home/ana/bin/partcad-json-rpc"),
        # And a program elsewhere may be a link into one.
        ("/usr/local/bin/partcad-json-rpc", "/home/ana/bin/partcad-json-rpc"),
    ],
)
def test_a_home_is_one_as_it_is_written_and_where_it_leads(machine, monkeypatch, written, leads_to):
    real = os.path.realpath
    monkeypatch.setattr(manage.os.path, "realpath", lambda path, **more: leads_to if path == written else real(path))
    with pytest.raises(ServiceError, match="home directory"):
        machine(system=True).install(templates.Service(executable=written))


def test_how_it_is(machine):
    manager = machine(Told(is_active=Result(3, "inactive"), is_enabled=Result(0, "enabled")))
    assert manager.status() == (False, "not installed")
    manager.install(templates.Service())
    assert manager.status() == (False, "inactive, enabled")
    manager = machine(Told(is_active=Result(0, "active"), is_enabled=Result(0, "enabled")))
    assert manager.status() == (True, "active, enabled")
    manager = machine(Told(print=Result(0, "gui/501/x = {\n\tstate = running\n}")), platform="darwin")
    manager.install(templates.Service())
    assert manager.status() == (True, "running")


def test_the_unit_names_this_installation_s_server():
    """Specification 33."""
    path = manage.executable()
    assert os.path.isabs(path) and os.path.dirname(path) == os.path.dirname(os.path.abspath(sys.executable))
    said = subprocess.run([path, "--version"], capture_output=True, text=True, check=True, timeout=120).stdout
    assert said.startswith("partcad-json-rpc ")


# ---- the text (specification 34)


def test_every_file_of_server_service_is_what_its_template_renders():
    """To write them again: `python -c` over `partcad_service_json_rpc.server.service.templates.rendered()`, as `server/AGENTS.md` says."""
    there = {}
    for where, _, files in os.walk(SERVICE):
        for name in files:
            path = os.path.join(where, name)
            with open(path, encoding="utf-8") as f:
                there[os.path.relpath(path, SERVICE).replace(os.sep, "/")] = f.read()
    assert there == templates.rendered()


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="needs systemd-analyze")
@pytest.mark.parametrize("kind", ["user", "system"])
def test_systemd_understands_the_unit(kind, tmp_path):
    awkward = tmp_path / "a b%c$d"
    awkward.mkdir()
    executable = awkward / "partcad-json-rpc"
    executable.write_text("#!/bin/sh\n", encoding="utf-8")
    executable.chmod(0o755)
    service = templates.Service(
        executable=str(executable),
        arguments=("--config", str(awkward / 'x"y.yaml')),
        environment={"PATH": '/usr/bin:/a b/%h:"q"'},
        user="root",
    )
    text = templates.systemd_user(service) if kind == "user" else templates.systemd_system(service)
    unit = tmp_path / "partcad-server.service"
    unit.write_text(text, encoding="utf-8")
    done = subprocess.run(
        [
            "systemd-analyze",
            "verify",
            "--recursive-errors=no",
            "--man=no",
            *(["--user"] if kind == "user" else []),
            str(unit),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        env={**os.environ, "XDG_RUNTIME_DIR": str(tmp_path)},
    )
    # Of the unit: a container has much else for it to say.
    complaints = [line for line in (done.stdout + done.stderr).splitlines() if "partcad-server" in line]
    assert complaints == [], done.stderr


def test_launchd_is_told_the_same():
    service = templates.Service(
        executable="/Applications/A & B/partcad-json-rpc",
        arguments=("--config", "/x <y>.yaml"),
        environment={"PATH": "/usr/bin"},
        user="cad",
        grace=60,
        log="/tmp/x.log",
    )
    agent = plistlib.loads(templates.launchd(service).encode("utf-8"))
    assert agent["Label"] == "org.partcad.server" and "UserName" not in agent
    assert agent["ProgramArguments"] == ["/Applications/A & B/partcad-json-rpc", "--http", "--config", "/x <y>.yaml"]
    assert agent["EnvironmentVariables"] == {"PATH": "/usr/bin"} and agent["ExitTimeOut"] == 90
    assert plistlib.loads(templates.launchd(service, system=True).encode("utf-8"))["UserName"] == "cad"


def test_a_server_starts_with_the_configuration_a_system_service_begins_with(state_dir):
    import yaml

    config = from_data(yaml.safe_load(templates.system_config()), state_dir)
    [listener] = config.listen
    assert listener.path == templates.SYSTEM_SOCKET and listener.auth == ("peer",)
    uncommented = "\n".join(
        line[2:] if line.startswith(("# roles", "#   ", "# workspaces")) else line
        for line in templates.system_config().splitlines()
    )
    config = from_data(yaml.safe_load(uncommented), state_dir)
    assert [workspace.name for workspace in config.workspaces] == ["robot"] and config.roles


# ---- whether it answers


def test_a_server_is_asked_where_it_listens(serving, make_workspace, state_dir):
    async def run():
        path = os.path.join(state_dir, "s.sock")
        data = {"listen": [{"address": "unix:" + path, "auth": ["peer"]}]}
        config = from_data(data, state_dir)
        loop = asyncio.get_running_loop()
        answers, said = await loop.run_in_executor(None, manage.ready, config)
        assert not answers and "does not answer" in said
        async with serving(data) as running:
            assert await loop.run_in_executor(None, manage.ready, config) == (True, "unix:%s answers: ready" % path)
            running.gateway.draining = True
            assert await loop.run_in_executor(None, manage.ready, config) == (False, "unix:%s answers: stopping" % path)
            running.gateway.draining = False

    asyncio.run(run())


def test_one_that_listens_with_a_certificate_is_asked_though_its_name_is_not_this_machine_s(
    serving, make_workspace, state_dir
):
    """Whose certificate it shows is for its clients to hold it to; it is sent nothing here."""
    own = certificate(state_dir, "server", certificate(state_dir, "ca", ca=True))
    tls = {"certFile": own[0], "keyFile": own[1]}

    async def run():
        ask = asyncio.get_running_loop().run_in_executor
        async with serving({"listen": [{"address": "127.0.0.1:0", "auth": ["token"], "tls": tls}]}) as running:
            port = running.url.rpartition(":")[2]
            data = {"listen": [{"address": "0.0.0.0:" + port, "auth": ["token"], "tls": tls}], "serverNames": ["farm"]}
            assert await ask(None, manage.ready, from_data(data, state_dir)) == (
                True,
                "0.0.0.0:%s answers: ready" % port,
            )
        plain = {"listen": [{"address": "127.0.0.1:" + port, "auth": ["token"]}]}
        answers, said = await ask(None, manage.ready, from_data(plain, state_dir))
        assert not answers and "127.0.0.1:%s does not answer" % port in said

    asyncio.run(run())


def test_a_manager_that_cannot_be_run_and_a_file_that_cannot_be_written_are_said(machine, monkeypatch, tmp_path):
    assert manage._run([str(tmp_path / "systemctl")]).status == 127
    assert manage._run([sys.executable, "-c", "print('enabled'); raise SystemExit(4)"]) == Result(4, "enabled")
    with pytest.raises(ServiceError, match="removed by its administrator"):
        machine(system=True, uid=1000).uninstall()
    # A file where a directory has to be.
    (tmp_path / "home/.config/systemd").write_text("mine", encoding="utf-8")
    with pytest.raises(ServiceError, match="could not be written"):
        machine().install(templates.Service())
    monkeypatch.setattr(manage.sys, "executable", str(tmp_path / "python"))
    monkeypatch.setattr(manage.sys, "argv", [str(tmp_path / "pc")])
    monkeypatch.setattr(manage.shutil, "which", lambda name: None)
    with pytest.raises(ServiceError, match="There is no 'partcad-json-rpc' beside this PartCAD"):
        manage.executable()
    monkeypatch.setattr(manage.shutil, "which", lambda name: "/opt/partcad/" + name)
    assert manage.executable() == "/opt/partcad/partcad-json-rpc"


# ---- a configuration read again


def _served(**more):
    return {"roles": {"editor": ["token:ana"]}, **more}


def test_what_is_read_again_applies_and_the_connections_stay(serving, connected, make_workspace, state_dir):
    robot, arm, base = make_workspace("robot"), make_workspace("arm"), make_workspace("base")
    calls = []

    def answer(session, params):
        calls.append(params)
        return "served"

    def data(*names, **more):
        listed = [{"name": name, "directory": path} for name, path in names]
        return {
            "listen": [{"address": "127.0.0.1:0", "auth": ["token"]}],
            "diagnostics": {"listen": None},
            "workspaces": {"list": listed},
            **_served(**more),
        }

    async def run():
        both = (("robot", robot), ("arm", arm))
        async with serving(data(*both), registry={"list.all": answer, "add.object": answer}) as running:
            token = running.token("ana")
            async with connected(running, token, "robot") as client, connected(running, token, "arm") as other:
                assert (await client.call("add.object"))["result"] == "served"
                assert (await other.call("list.all"))["result"] == "served"
                kept = running.gateway.workspaces.get("robot")
                # Another workspace, one fewer, and somebody who may do less than they could.
                changed = data(("robot", robot), ("base", base), roles={"viewer": ["token:ana"]})
                await running.gateway.reconfigure(from_data(changed, state_dir))
                assert running.gateway.workspaces.get("robot") is kept
                assert (await client.call("list.all"))["result"] == "served"
                refused = (await client.call("add.object"))["error"]
                assert refused["code"] == -32005 and "editor" in refused["message"]
                assert await other.message() is None
                listed = (await client.call("server.workspace.list"))["result"]["workspaces"]
                assert [entry["name"] for entry in listed] == ["base", "robot"]
                # And somebody who may do nothing any more.
                changed = data(("robot", robot), roles={"viewer": ["token:somebody"]})
                await running.gateway.reconfigure(from_data(changed, state_dir))
                assert (await client.call("list.all"))["error"]["code"] == -32005
            # What takes a restart changes nothing at all.
            for more in (
                {"listen": [{"address": "127.0.0.1:1", "auth": ["token"]}]},
                {"diagnostics": {"listen": "127.0.0.1:1"}},
            ):
                changed = {**data(("robot", robot), roles={"viewer": ["*"]}), **more}
                with pytest.raises(ConfigError, match="takes a restart"):
                    await running.gateway.reconfigure(from_data(changed, state_dir))
                assert running.gateway.roles == {"viewer": ("token:somebody",)}
            # A way in that is closed closes on whoever came by it.
            await running.gateway.reconfigure(from_data(data(("robot", robot)), state_dir))
            async with connected(running, token, "robot") as client:
                assert (await client.call("list.all"))["result"] == "served"
                issuer = {"alias": "sso", "issuer": "https://x", "audiences": ["a"], "claims": {"groups": "g"}}
                changed = data(("robot", robot), roles={"viewer": ["*"]}, auth={"oidc": [issuer]})
                changed["listen"][0]["auth"] = ["oidc"]
                await running.gateway.reconfigure(from_data(changed, state_dir))
                assert await client.message() is None and client.ws.close_code == 4401
            with pytest.raises(aiohttp.WSServerHandshakeError):
                async with connected(running, token, "robot"):
                    pass

    asyncio.run(run())


def test_sighup_reads_the_configuration_and_the_certificate_again(server_process, state_dir, make_workspace):
    """`systemctl reload`, of the process: a certificate that was renewed, and a file with a mistake in it."""
    import json

    root = make_workspace("robot")
    authority = certificate(state_dir, "ca", ca=True)
    first = certificate(state_dir, "server", authority)
    tls = {"certFile": first[0], "keyFile": first[1]}
    data = data_for(root, auth={"token": {"value": "t" * 40}})
    data["listen"][0]["tls"] = tls
    server = server_process(data)
    url = server.listening(r"https://\S+").replace("127.0.0.1", "localhost")
    host, port = url[len("https://") :].split(":")

    def shown():
        context = ssl.create_default_context(cafile=authority[0])
        import socket

        with context.wrap_socket(socket.create_connection((host, int(port)), 60), server_hostname=host) as connection:
            return connection.getpeercert()["serialNumber"]

    def reload(said):
        count = server.said().count(said)
        server.process.send_signal(signal.SIGHUP)
        deadline = time.monotonic() + 60
        while server.said().count(said) == count:
            assert server.process.poll() is None and time.monotonic() < deadline, server.said()
            time.sleep(0.05)

    async def run():
        context = ssl.create_default_context(cafile=authority[0])
        loop = asyncio.get_running_loop()
        headers = {"Authorization": "Bearer " + "t" * 40}
        async with aiohttp.ClientSession(trust_env=False) as http:
            async with http.ws_connect(url + "/v1/connect", headers=headers, ssl=context) as ws:
                client = Caller(ws)
                assert (await client.call("server.info"))["result"]["role"] == "administrator"
                before = await loop.run_in_executor(None, shown)
                certificate(state_dir, "server", authority)
                await loop.run_in_executor(None, reload, "read again, and applies")
                assert await loop.run_in_executor(None, shown) != before
                with open(server.config, "w", encoding="utf-8") as f:
                    f.write("{")
                await loop.run_in_executor(None, reload, "goes on with what it had")
                # The connection was there through both, and the token is what it was.
                assert (await client.call("server.info"))["result"]["role"] == "administrator"
                with open(server.config, "w", encoding="utf-8") as f:
                    json.dump({**data, "roles": {"viewer": ["*"]}}, f)
                await loop.run_in_executor(None, reload, "read again, and applies")
                assert (await client.call("server.info"))["result"]["role"] == "viewer"

    asyncio.run(run())
    server.process.terminate()
    assert server.process.wait(60) == 0
    assert "Traceback" not in server.said()


def test_a_server_says_that_the_users_configuration_changed_and_goes_on(tmp_path, monkeypatch):
    """A daemon starts itself again (`config_restart`); a server would cut everybody's connections by it."""
    from partcad_service_json_rpc import config_restart
    from partcad_service_json_rpc.server import server

    path = tmp_path / "config.yaml"
    path.write_text("country: NL\n", encoding="utf-8")
    said = []
    monkeypatch.setattr(config_restart, "config_path", lambda: str(path))
    monkeypatch.setattr(server, "_say", said.append)
    watching = server._mind_user_config()
    assert watching is not None
    try:
        path.write_text("country: US\n", encoding="utf-8")
        deadline = time.monotonic() + 60
        while not said:
            assert time.monotonic() < deadline
            time.sleep(0.05)
    finally:
        watching.stop()
    assert str(path) in said[0] and "restarted" in said[0]
