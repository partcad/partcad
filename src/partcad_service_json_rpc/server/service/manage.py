#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Installing the server as a service of this machine, asking how it is, and taking it back.

What is written says it is ours (``templates.MARK``) and which directories were made
for it, so that taking it back leaves the machine as it was: a file that does not say
so is somebody else's, and stays as it is.
"""

import http.client
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

from ..config import ServerConfig
from . import templates
from .templates import LABEL, MARK, NAME, PROGRAM, Service

_MADE = "made for it: "
_MANAGER_SECONDS = 180


class ServiceError(RuntimeError):
    """It cannot be installed, or taken back; the message says why and what to do."""


class Result(NamedTuple):
    status: int
    said: str


def _run(argv: Sequence[str]) -> Result:
    try:
        done = subprocess.run(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            timeout=_MANAGER_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return Result(127, str(e))
    return Result(done.returncode, done.stdout.strip())


class Manager:
    """The service manager of this machine, for one user (``system`` false) or for all of it."""

    def __init__(
        self,
        system: bool = False,
        platform: str = sys.platform,
        root: str = "/",
        home: Optional[str] = None,
        uid: Optional[int] = None,
        run: Callable[[Sequence[str]], Result] = _run,
    ):
        """``root``, ``home``, ``uid`` and ``run`` are for a test, which has no service manager to spare."""
        if platform not in ("linux", "darwin"):
            raise ServiceError("A PartCAD server runs on Linux and macOS; on Windows, run it in WSL or in a container")
        self.system = system
        self.mac = platform == "darwin"
        self._root = root
        self._home = home or os.path.expanduser("~")
        self._uid = os.geteuid() if uid is None else uid
        self._run = run

    # ---- what is where

    def _at(self, path: str) -> str:
        return os.path.join(self._root, path.lstrip("/"))

    @property
    def unit(self) -> str:
        if self.mac:
            return (
                self._at("/Library/LaunchDaemons/%s.plist" % LABEL)
                if self.system
                else os.path.join(self._home, "Library", "LaunchAgents", LABEL + ".plist")
            )
        if self.system:
            return self._at("/etc/systemd/system/%s.service" % NAME)
        config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(self._home, ".config")
        return os.path.join(config, "systemd", "user", NAME + ".service")

    def _systemctl(self, *arguments: str) -> List[str]:
        return ["systemctl", *([] if self.system else ["--user"]), *arguments]

    @property
    def _domain(self) -> str:
        return "system" if self.system else "gui/%d" % self._uid

    # ---- installing

    def install(self, service: Service, begin: Optional[str] = None) -> List[str]:
        """Write the unit, have it started now and at every start of the machine; what to tell the user of it.

        ``begin`` is where a user's own service has its configuration written, for a user
        who has none: a service is started in no workspace, so there is something to say.
        """
        if self.system and self._uid != 0:
            raise ServiceError("A service of the whole machine is installed by its administrator: run this with 'sudo'")
        if self.system and _in_a_home(service.executable):
            raise ServiceError(
                "%s is in somebody's home directory, which the service is kept from reading: install PartCAD for the "
                "whole machine ('/opt', '/usr/local') and run that 'pc'" % service.executable
            )
        files: Dict[str, str] = {}
        if self.mac:
            files[self.unit] = templates.launchd(service, system=self.system)
        elif self.system:
            files[self._at("/etc/sysusers.d/partcad.conf")] = templates.sysusers()
            files[self.unit] = templates.systemd_system(service)
        else:
            files[self.unit] = templates.systemd_user(service)
        for path in files:
            if os.path.lexists(path) and not _is_ours(path):
                raise ServiceError("%s is there and was not written by this: it is left alone" % path)
        said = []
        if self.system:
            config = self._at(templates.SYSTEM_CONFIG)
            if not os.path.exists(config):
                _write(config, templates.system_config(self.mac))
                said.append("%s is a configuration to begin with: who may use the server is yours to say" % config)
        if begin is not None and not os.path.exists(begin):
            _write(begin, _beginning(begin), private=True)
            said.append("%s is a configuration to begin with: which workspaces it serves is yours to say" % begin)
        for path, text in files.items():
            _write(path, text)
        steps = self._starting()
        for step in steps:
            result = self._run(step)
            if result.status != 0:
                raise ServiceError(
                    "%s was written, and '%s' failed (%d): %s" % (self.unit, " ".join(step), result.status, result.said)
                )
        said.insert(
            0,
            "%s runs now, and from every %s on" % (NAME, "start of this machine" if self.system else "log-in of yours"),
        )
        if not self.mac and not self.system:
            said.append("'loginctl enable-linger' keeps it running while you are logged out")
        return said

    def _starting(self) -> List[List[str]]:
        if self.mac:
            # One of ours that is there already is taken out first: launchd reads a file once.
            self._run(["launchctl", "bootout", "%s/%s" % (self._domain, LABEL)])
            return [["launchctl", "bootstrap", self._domain, self.unit]]
        steps = [["systemd-sysusers", "partcad.conf"]] if self.system else []
        return [
            *steps,
            self._systemctl("daemon-reload"),
            self._systemctl("enable", NAME),
            self._systemctl("restart", NAME),
        ]

    # ---- taking it back

    def uninstall(self, begun: Optional[str] = None) -> List[str]:
        """Stop it, and remove what was written; what stays, for the user to know. ``begun`` is what ``begin`` was."""
        if self.system and self._uid != 0:
            raise ServiceError("A service of the whole machine is removed by its administrator: run this with 'sudo'")
        if not os.path.lexists(self.unit):
            raise ServiceError("No PartCAD server is installed as a service%s" % ("" if self.system else " of yours"))
        if not _is_ours(self.unit):
            raise ServiceError("%s was not written by 'pc server install': it is left alone" % self.unit)
        if self.mac:
            stopped = self._run(["launchctl", "bootout", "%s/%s" % (self._domain, LABEL)])
            # 3: there is no such service, which is what is wanted.
            failed = stopped.status not in (0, 3)
        else:
            stopped = self._run(self._systemctl("disable", "--now", NAME))
            failed = stopped.status != 0
        if failed:
            raise ServiceError("The service could not be stopped, and is left as it was: %s" % stopped.said)
        _remove(self.unit)
        kept = []
        if self.system:
            config = self._at(templates.SYSTEM_CONFIG)
            if _text(config) == _with_made(templates.system_config(self.mac), _made(config)):
                # Nobody wrote a word into it.
                _remove(config)
            elif os.path.exists(config):
                kept.append("%s, which is yours" % config)
        if self.system and not self.mac:
            _remove(self._at("/etc/sysusers.d/partcad.conf"))
            kept.append("the user '%s'" % templates.SYSTEM_USER)
            kept.append("%s, with its workspaces and tokens" % templates.SYSTEM_STATE)
        if begun is not None and _text(begun) == _with_made(_beginning(begun), _made(begun)):
            _remove(begun)
        elif begun is not None and os.path.exists(begun):
            kept.append("%s, which is yours" % begun)
        if not self.mac:
            self._run(self._systemctl("daemon-reload"))
            self._run(self._systemctl("reset-failed", NAME))
        return ["%s is a service no more" % NAME, *(["Left as they are: " + "; ".join(kept)] if kept else [])]

    # ---- how it is

    def status(self) -> Tuple[bool, str]:
        """Whether the manager runs it, and what it says of it in one line."""
        if not os.path.lexists(self.unit):
            return False, "not installed"
        if self.mac:
            result = self._run(["launchctl", "print", "%s/%s" % (self._domain, LABEL)])
            found = re.search(r"^\s*state = (.+)$", result.said, re.MULTILINE)
            state = found.group(1).strip() if found else "not loaded"
            return state == "running", state
        active = self._run(self._systemctl("is-active", NAME)).said.splitlines()
        enabled = self._run(self._systemctl("is-enabled", NAME)).said.splitlines()
        state = active[0] if active else "unknown"
        return state == "active", "%s, %s" % (state, enabled[0] if enabled else "unknown")


def _beginning(config: str) -> str:
    """The configuration a user's own service begins with, at ``config``: a socket beside it."""
    return templates.user_config(os.path.join(os.path.dirname(config), "server.sock"))


def _in_a_home(path: str) -> bool:
    """Whether ``path`` is in somebody's home directory: as it is written, or where it leads.

    Either is enough. A program elsewhere may be a link into a home, and '/home' may be a link itself: to
    '/var/home' on some Linux systems, and to '/System/Volumes/Data/home' on macOS.
    """
    homes = ("/home/", "/root/", "/run/user/", "/Users/")
    return os.path.abspath(path).startswith(homes) or os.path.realpath(path).startswith(homes)


# ---- the files


def _text(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, ValueError):
        return ""


def _is_ours(path: str) -> bool:
    return not os.path.islink(path) and MARK in _text(path)


def _made(path: str) -> List[str]:
    """The directories the file at ``path`` says were made for it, the deepest first."""
    found = re.search(re.escape(_MADE) + r"(\[.*\])", _text(path))
    return json.loads(found.group(1)) if found else []


def _with_made(text: str, made: List[str]) -> str:
    """``text`` saying which directories were made for it, in a comment of its own kind."""
    if not made:
        return text
    said = _MADE + json.dumps(made)
    if text.startswith("<?xml"):
        # Two dashes end an XML comment; JSON can write one of them another way.
        return text.rstrip("\n") + "\n<!-- %s -->\n" % said.replace("--", "-\\u002d")
    return text.rstrip("\n") + "\n# %s\n" % said


def _write(path: str, text: str, private: bool = False) -> None:
    before = _made(path)
    made, directory = [], os.path.dirname(path)
    while not os.path.isdir(directory):
        made.append(directory)
        directory = os.path.dirname(directory)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if private and made:
            # The server's own directory, which it does not use where others can write.
            for directory in made:
                os.chmod(directory, 0o700)
        temporary = "%s.%d" % (path, os.getpid())
        with open(temporary, "w", encoding="utf-8") as f:
            f.write(_with_made(text, made or before))
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    except OSError as e:
        raise ServiceError("%s could not be written: %s" % (path, e)) from e


def _remove(path: str) -> None:
    made = _made(path)
    try:
        os.unlink(path)
    except FileNotFoundError:
        return
    except OSError as e:
        raise ServiceError("%s could not be removed: %s" % (path, e)) from e
    for directory in made:
        try:
            os.rmdir(directory)
        except OSError:
            # Somebody put something in it since.
            return


# ---- which server this is


def executable() -> str:
    """The ``partcad-json-rpc`` this very PartCAD came with, whole; :class:`ServiceError` where there is none beside it."""
    beside = [os.path.dirname(os.path.realpath(sys.executable)) if getattr(sys, "frozen", False) else ""]
    # A virtual environment's python is a link: what is beside the link is its.
    beside += [os.path.dirname(os.path.abspath(sys.executable)), os.path.dirname(os.path.abspath(sys.argv[0]))]
    for directory in filter(None, beside):
        path = os.path.join(directory, PROGRAM)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    found = shutil.which(PROGRAM)
    if found:
        return os.path.abspath(found)
    raise ServiceError("There is no '%s' beside this PartCAD to run" % PROGRAM)


# ---- whether it answers


class _OverSocket(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._path)


def ready(config: ServerConfig, seconds: float = 10.0) -> Tuple[bool, str]:
    """Whether the server ``config`` configures says it is ready, asked where it listens; and what it said."""
    said = "it has no listener that can be asked without a certificate"
    for listener in config.listen:
        if listener.client_ca_file is not None:
            continue
        connection: http.client.HTTPConnection
        if listener.path is not None:
            connection = _OverSocket(listener.path, seconds)
        else:
            host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(listener.host or "", listener.host or "")
            if listener.tls:
                # This machine's own server, asked by its address and sent nothing: whose
                # certificate it shows is for its clients to hold it to.
                context = ssl.create_default_context()
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                connection = http.client.HTTPSConnection(host, listener.port, timeout=seconds, context=context)
            else:
                connection = http.client.HTTPConnection(host, listener.port, timeout=seconds)
        try:
            connection.request("GET", "/readyz")
            answer = connection.getresponse()
            text = answer.read(200).decode("utf-8", errors="replace").strip()
            return answer.status == 200, "%s answers: %s" % (
                listener.address,
                "ready" if answer.status == 200 else text,
            )
        except (OSError, http.client.HTTPException) as e:
            said = "%s does not answer: %s" % (listener.address, e)
        finally:
            connection.close()
    return False, said
