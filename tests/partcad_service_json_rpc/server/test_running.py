#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A server from its start to its end, as the process it is: the lock, the sockets, the signals and how it ended.

In this process, whose main thread is the server's: signals are taken nowhere else. Whoever uses it is a thread.
`test_server_e2e.py` has `partcad-json-rpc --http` itself.
"""

import json
import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time

import pytest
from gateway_harness import SRC, a_daemon

from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.server import command
from partcad_service_json_rpc.server import server as server_module
from partcad_service_json_rpc.server.config import ConfigError, from_data
from partcad_service_json_rpc.server.server import AlreadyRunning, bind_unix, prepare_server_dir, run

SIGNALS = ("SIGTERM", "SIGINT", "SIGHUP")


@pytest.fixture
def said(monkeypatch):
    """What the server says, a line at a time: `said.wait(text)` returns the line that has it."""

    class Said(list):
        def __init__(self):
            super().__init__()
            self._came = threading.Condition()

        def __call__(self, text):
            with self._came:
                self.append(text)
                self._came.notify_all()

        def wait(self, text, count=1):
            with self._came:
                assert self._came.wait_for(lambda: len(self.of(text)) >= count, 60), (text, list(self))
                return self.of(text)[count - 1]

        def of(self, text):
            return [line for line in self if text in line]

    made = Said()
    monkeypatch.setattr(server_module, "_say", made)
    return made


@pytest.fixture
def signals():
    """This process's own handlers, put back once a loop that had them took them away."""
    held = {name: signal.getsignal(getattr(signal, name)) for name in SIGNALS}
    yield
    for name, handler in held.items():
        signal.signal(getattr(signal, name), handler)


class Beside(threading.Thread):
    """What somebody does to the server that has this process's main thread, and what became of it."""

    def __init__(self, act):
        super().__init__(daemon=True)
        self._act, self.error = act, None
        self.start()

    def run(self):
        try:
            self._act()
        except BaseException as e:  # pylint: disable=broad-except
            self.error = e
            # Or the server would wait to be told to end.
            os.kill(os.getpid(), signal.SIGTERM)

    def over(self):
        self.join(60)
        assert not self.is_alive()
        if self.error is not None:
            raise self.error


def _data(state_dir, **more):
    path = os.path.join(state_dir, "server", "s.sock")
    listen = [{"address": "127.0.0.1:0", "auth": ["token"]}, {"address": "unix:" + path, "auth": ["peer"]}]
    return {"listen": listen, "diagnostics": {"listen": "127.0.0.1:0"}, "shutdown": {"grace": 0.2}, **more}


def _asked(address, path="/healthz"):
    """The status and the text of one HTTP request to where a server said it listens."""
    if address.startswith("unix:"):
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.connect(address[len("unix:") :])
    else:
        host, port = address.rpartition("//")[2].split("/")[0].split(":")
        connection = socket.create_connection((host, int(port)), 60)
    with connection:
        connection.settimeout(60)
        connection.sendall(("GET %s HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n" % path).encode())
        answer = b""
        while piece := connection.recv(65536):
            answer += piece
    head, _, body = answer.partition(b"\r\n\r\n")
    return int(head.split()[1]), body.decode()


def test_a_server_says_where_it_is_and_makes_the_token_of_its_first_run(state_dir, said, signals, capsys):
    config = from_data(_data(state_dir), state_dir)
    path = config.listen[1].path

    def use():
        address = said.wait("listening on http").split()[-1]
        assert _asked(address)[0] == 200 and _asked("unix:" + path)[0] == 200
        assert os.stat(path).st_mode & 0o777 == 0o660
        metrics = said.wait("metrics on").split()[-1]
        assert "partcad" in _asked(metrics, "/metrics")[1]
        # Nobody else takes this state directory meanwhile.
        with pytest.raises(AlreadyRunning, match="Another PartCAD server runs"):
            prepare_server_dir(config)
        os.kill(os.getpid(), signal.SIGTERM)

    using = Beside(use)
    ended = run(config, daemon=lambda: a_daemon(config))
    using.over()
    assert ended == (True, False)
    # Said once, and good: only its hash is kept.
    first = capsys.readouterr().err
    assert first.count("this server had no tokens") == 1
    token = next(line.strip() for line in first.splitlines() if line.startswith("    "))
    with open(config.token_file, encoding="utf-8") as f:
        assert token not in f.read()
    assert said.of("stopping: finishing what is being served, for 0.2s at most")
    assert not os.path.exists(path)

    # Started again it makes no other, and it is there to be started: the lock went with it.
    using = Beside(lambda: (said.wait("listening on http", 2), os.kill(os.getpid(), signal.SIGINT)))
    assert run(config, daemon=lambda: a_daemon(config)).idle
    using.over()
    assert "had no tokens" not in capsys.readouterr().err


def test_an_administrator_restarts_it_and_a_hangup_reads_its_configuration_again(state_dir, said, signals):
    daemon = {}
    changed = []

    def again():
        if len(changed) == 1:
            raise ConfigError("'limits' has to be a mapping")
        return from_data(_data(state_dir, shutdown={"grace": 0.3}), state_dir)

    def use():
        said.wait("listening on unix")
        # One with a mistake in it changes nothing, and is said.
        changed.append(1)
        os.kill(os.getpid(), signal.SIGHUP)
        said.wait("goes on with what it had: 'limits'")
        changed.append(2)
        os.kill(os.getpid(), signal.SIGHUP)
        said.wait("was read again, and applies")
        gateway = daemon["gateway"]
        gateway.loop.call_soon_threadsafe(gateway.it.restart_asked.set)

    # The gateway is the server's own, made as it starts.
    real = server_module.Gateway

    class Known(real):
        def __init__(self, *args, **options):
            super().__init__(*args, **options)
            import asyncio
            import types

            daemon["gateway"] = types.SimpleNamespace(it=self, loop=asyncio.get_running_loop())

    config = from_data(_data(state_dir), state_dir)
    using = Beside(use)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(server_module, "Gateway", Known)
        ended = run(config, again=again, daemon=lambda: a_daemon(config))
    using.over()
    assert ended.restarting
    # And by what was read again.
    assert said.of("restarting, as an administrator asked: finishing what is being served, for 0.3s at most")


def test_what_a_server_cannot_start_with_is_said_before_anything_listens(state_dir, said):
    config = from_data(_data(state_dir), state_dir)
    os.makedirs(config.server_dir, mode=0o700)
    # Somebody else's to write is somebody else's to decide who may use the server.
    os.chmod(config.server_dir, 0o770)
    with pytest.raises(ConfigError, match="has to be this user's own"):
        run(config)
    os.chmod(config.server_dir, 0o700)
    with open(config.token_file, "w", encoding="utf-8") as f:
        f.write("[not a file of tokens")
    with pytest.raises(ConfigError, match="tokens"):
        run(config)
    os.unlink(config.token_file)
    beneath = from_data(_data(state_dir), os.path.join(config.server_dir, "file"))
    with open(os.path.join(config.server_dir, "file"), "w", encoding="utf-8"):
        pass
    with pytest.raises(ConfigError, match="cannot be used"):
        run(beneath)
    assert said == []
    # The address of another, on a server that has already begun to listen.
    with socket.create_server(("127.0.0.1", 0)) as taken:
        address = "127.0.0.1:%d" % taken.getsockname()[1]
        data = _data(state_dir)
        data["listen"].append({"address": address, "auth": ["token"]})
        with pytest.raises(ConfigError, match="Cannot listen on " + address):
            run(from_data(data, state_dir), daemon=lambda: a_daemon(config))
    assert not os.path.exists(config.listen[1].path)


def test_a_socket_somebody_left_is_replaced_and_one_in_use_is_not(state_dir):
    path = os.path.join(state_dir, "s.sock")
    left = bind_unix(path)
    left.close()
    assert os.path.exists(path)
    with bind_unix(path) as listening:
        listening.listen(1)
        with pytest.raises(AlreadyRunning, match="listens on the socket"):
            bind_unix(path)
        assert os.path.exists(path)
    os.unlink(path)
    with open(path, "w", encoding="utf-8") as f:
        f.write("mine")
    with pytest.raises(ConfigError, match="not a socket, and it is left alone"):
        bind_unix(path)
    with open(path, encoding="utf-8") as f:
        assert f.read() == "mine"
    with pytest.raises(ConfigError, match="Cannot listen on the socket"):
        bind_unix(os.path.join(state_dir, "nowhere", "s.sock"))
    with pytest.raises(ConfigError, match="too long"):
        bind_unix(os.path.join(state_dir, "x" * 100))


# ---- `partcad-json-rpc --http`, and the status it ends with


@pytest.fixture
def started(state_dir, monkeypatch):
    """`serve` with a configuration in a file; the process's own state directory and levels are put back."""
    from partcad_utils.user_config import user_config

    held = user_config.__dict__
    user_config.__dict__ = dict(held, _said=dict(held["_said"]))
    logger = logging.getLogger("partcad_service_json_rpc.server")
    level = logger.level
    for name in [name for name in os.environ if name.startswith("PC_SERVER_")]:
        monkeypatch.delenv(name)

    def start(data, **options):
        path = os.path.join(state_dir, "server.yaml")
        with open(path, "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
        return command.serve(path, lambda directory: Session(), state_dir=state_dir, **options)

    start.logger = logger
    yield start
    logger.setLevel(level)
    user_config.__dict__ = held


def test_the_status_says_whether_it_is_to_be_started_again(state_dir, started, said, signals, monkeypatch, capsys):
    def use():
        said.wait("listening on unix")
        os.kill(os.getpid(), signal.SIGTERM)

    using = Beside(use)
    assert started(_data(state_dir), verbose=True) == 0
    using.over()
    assert started.logger.level == logging.DEBUG
    assert started("{") == started({"limits": {"contexts": "many"}}) == command.CONFIG_EXIT_STATUS
    assert "contexts" in capsys.readouterr().err

    # How it ended, for whoever keeps it running: and with nothing left behind that would keep it here.
    ends, left = [], []
    monkeypatch.setattr(server_module, "run", lambda config, **how: ends.pop())
    monkeypatch.setattr(command, "_leave", left.append)
    ends.append(server_module.Ended(idle=True, restarting=True))
    assert started(_data(state_dir)) == command.RESTART_EXIT_STATUS and left == []
    assert "with status 75" in capsys.readouterr().err
    ends.append(server_module.Ended(idle=False, restarting=False))
    assert started(_data(state_dir)) == 0 and left == [0]


def test_what_is_still_running_does_not_keep_the_process(tmp_path):
    """A part's own script cannot be stopped, and the interpreter would wait for its thread."""
    script = (
        "import threading, time\n"
        "from partcad_service_json_rpc.server import command\n"
        "threading.Thread(target=time.sleep, args=(600,)).start()\n"
        "print('said')\n"
        "command._leave(75)\n"
    )
    began = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-c", script], env=dict(os.environ, PYTHONPATH=SRC), capture_output=True, timeout=300
    )
    assert (done.returncode, done.stdout) == (75, b"said\n") and time.monotonic() - began < 300
