#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The units, and what is beside them, as text.

``server/service/`` in the repository holds each as it is with the defaults, for a
packager or an administrator to read and copy, and a test holds those to these.
"""

import json
from typing import Dict, Mapping, NamedTuple, Optional, Sequence
from xml.sax.saxutils import escape

# What the service is called. What it runs is the service of every workspace, asked to be a server.
NAME = "partcad-server"
PROGRAM = "partcad-json-rpc"
LABEL = "org.partcad.server"
SYSTEM_USER = "partcad"
SYSTEM_STATE = "/var/lib/partcad"
SYSTEM_CONFIG = "/etc/partcad/server.yaml"
SYSTEM_SOCKET = "/run/partcad/server.sock"
# macOS has no /run, and nothing that makes a directory for a service.
MAC_STATE = "/usr/local/var/partcad"
MAC_SOCKET = MAC_STATE + "/server/server.sock"

# What a file of ours says of itself: one that does not is somebody else's, and is
# neither written over nor removed.
MARK = "Written by 'pc server install'"
DEFAULT_EXECUTABLE = "/usr/local/bin/" + PROGRAM
# Beyond 'shutdown.grace', for what is still running to be let go of.
STOP_MARGIN = 30


class Service(NamedTuple):
    """What a unit says that is not the same for every server."""

    executable: str = DEFAULT_EXECUTABLE
    # What is run is '<executable> --http <arguments>'.
    arguments: Sequence[str] = ()
    environment: Mapping[str, str] = {}
    user: str = SYSTEM_USER
    grace: float = 30.0
    log: Optional[str] = None

    @property
    def command(self) -> Sequence[str]:
        return [self.executable, "--http", *self.arguments]


def _word(text: str, program: bool = False) -> str:
    """One word of a systemd command line, meant as it is. No variable is looked for in the program's own path."""
    text = text.replace("\\", "\\\\").replace("%", "%%").replace('"', '\\"')
    text = text if program else text.replace("$", "$$")
    return '"%s"' % text if not text or any(c in text for c in " \t'\"\\;") else text


def _environment(environment: Mapping[str, str]) -> str:
    lines = []
    for name, value in environment.items():
        text = ("%s=%s" % (name, value)).replace("\\", "\\\\").replace("%", "%%").replace('"', '\\"')
        lines.append('Environment="%s"\n' % text)
    return "".join(lines)


def systemd_user(service: Service) -> str:
    return """\
# %(mark)s. 'pc server uninstall' takes it back.
[Unit]
Description=PartCAD server
Documentation=https://partcad.readthedocs.io/

[Service]
Type=exec
ExecStart=%(command)s
ExecReload=/bin/kill -HUP $MAINPID
%(environment)sRestart=on-failure
RestartSec=5
# A configuration it does not start with is not one to try again.
RestartPreventExitStatus=2
# And this is a server that was asked to restart ('pc daemon restart').
RestartForceExitStatus=75
# The server finishes what it is serving; the sandboxes that are left then go with it.
KillMode=mixed
TimeoutStopSec=%(stop)d

[Install]
WantedBy=default.target
""" % _systemd(service)


def systemd_system(service: Service) -> str:
    return """\
# %(mark)s. 'pc server uninstall --system' takes it back.
[Unit]
Description=PartCAD server
Documentation=https://partcad.readthedocs.io/
Wants=network-online.target
After=network-online.target

[Service]
Type=exec
User=%(user)s
ExecStart=%(command)s
ExecReload=/bin/kill -HUP $MAINPID
%(environment)sRestart=on-failure
RestartSec=5
# A configuration it does not start with is not one to try again.
RestartPreventExitStatus=2
# And this is a server that was asked to restart ('pc daemon restart').
RestartForceExitStatus=75
# The server finishes what it is serving; the sandboxes that are left then go with it.
KillMode=mixed
TimeoutStopSec=%(stop)d

# /var/lib/partcad, /etc/partcad and /run/partcad.
StateDirectory=partcad
StateDirectoryMode=0700
ConfigurationDirectory=partcad
RuntimeDirectory=partcad
UMask=0077

# What it serves are programs: a CAD script is run. This is what they are kept from,
# and not from each other (docs/design/server.md, section 9.3).
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictSUIDSGID=yes
RestrictRealtime=yes
LockPersonality=yes
CapabilityBoundingSet=

[Install]
WantedBy=multi-user.target
""" % _systemd(service)


def _systemd(service: Service) -> Dict[str, object]:
    return {
        "mark": MARK,
        "user": service.user,
        "command": " ".join([_word(service.executable, program=True), *map(_word, service.command[1:])]),
        "environment": _environment(service.environment),
        "stop": int(service.grace) + STOP_MARGIN,
    }


def sysusers() -> str:
    return """\
# %s: the user the server runs as.
u %s - "PartCAD server" %s
""" % (MARK, SYSTEM_USER, SYSTEM_STATE)


def system_config(mac: bool = False) -> str:
    """A configuration to begin with: this machine's users, those that are let in, and nobody on the network."""
    return """\
# %(mark)s, and yours from there on: it is not written again.
#
# With this a server listens on a socket of this machine, for its own user and whoever
# is named under 'users' and is in %(group)s. Read
# https://partcad.readthedocs.io/ before it listens on a network.
listen:
  - address: unix:%(socket)s
    auth: [peer]
auth:
  peer:
    users: []
# roles:
#   administrator: ["user:ana"]
#   editor: ["user:ben"]
# workspaces:
#   list:
#     - name: robot
#       git: { url: "https://github.com/example/robot.git", ref: main }
""" % {
        "mark": MARK,
        "group": "the group of its user" if mac else "the group '%s'" % SYSTEM_USER,
        "socket": MAC_SOCKET if mac else SYSTEM_SOCKET,
    }


def user_config(socket: str) -> str:
    """The same for a service of one user's, whose workspaces are for that user alone to begin with."""
    return """\
# %(mark)s, and yours from there on: it is not written again.
#
# With this a server listens on a socket of this machine, for you alone. Read
# https://partcad.readthedocs.io/ before it listens on a network.
listen:
  - address: %(address)s
    auth: [peer]
# workspaces:
#   list:
#     - name: robot
#       directory: /home/ana/robot
""" % {"mark": MARK, "address": json.dumps("unix:" + socket)}


def launchd(service: Service, system: bool = False) -> str:
    strings = "".join("        <string>%s</string>\n" % escape(word) for word in service.command)
    environment = "".join(
        "        <key>%s</key>\n        <string>%s</string>\n" % (escape(name), escape(value))
        for name, value in service.environment.items()
    )
    more = "    <key>UserName</key>\n    <string>%s</string>\n" % escape(service.user) if system else ""
    if environment:
        more += "    <key>EnvironmentVariables</key>\n    <dict>\n%s    </dict>\n" % environment
    if service.log:
        more += "".join(
            "    <key>%s</key>\n    <string>%s</string>\n" % (key, escape(service.log))
            for key in ("StandardErrorPath", "StandardOutPath")
        )
    return """\
<?xml version="1.0" encoding="UTF-8"?>
<!-- %(mark)s. 'pc server uninstall' takes it back. -->
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>%(label)s</string>
    <key>ProgramArguments</key>
    <array>
%(strings)s    </array>
%(more)s    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <dict>
        <key>SuccessfulExit</key>
        <false/>
    </dict>
    <key>ThrottleInterval</key>
    <integer>10</integer>
    <key>ExitTimeOut</key>
    <integer>%(stop)d</integer>
</dict>
</plist>
""" % {
        "mark": MARK,
        "label": LABEL,
        "strings": strings,
        "more": more,
        "stop": int(service.grace) + STOP_MARGIN,
    }


def rendered() -> Dict[str, str]:
    """Every file of ``server/service/``, by its name there: each as it is with the defaults."""
    state = ("--internal-state-dir", SYSTEM_STATE)
    system = Service(arguments=state, environment={"HOME": SYSTEM_STATE})
    agent = Service(environment={"PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"})
    return {
        "systemd/user/partcad-server.service": systemd_user(Service()),
        "systemd/system/partcad-server.service": systemd_system(system),
        "sysusers.d/partcad.conf": sysusers(),
        "server.yaml": system_config(),
        "launchd/LaunchAgents/%s.plist" % LABEL: launchd(agent._replace(log="/tmp/partcad-server.log")),
        "launchd/LaunchDaemons/%s.plist"
        % LABEL: launchd(
            agent._replace(
                user="_partcad",
                arguments=("--internal-state-dir", MAC_STATE),
                log="/usr/local/var/log/partcad-server.log",
            ),
            system=True,
        ),
    }
