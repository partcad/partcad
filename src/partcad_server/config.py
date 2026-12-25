#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The configuration of a server: one file, the environment over it, and what is refused before anything listens.

Section 7 of ``docs/design/server.md`` is the form of it and section 8.1 is **the
rule**: no TCP listener serves without authenticating, and a server does not
start in a configuration where one would. Everything refused here is refused with
a sentence that names the listener, by :class:`ConfigError`, at start-up -- never
warned about, because whoever wrote ``0.0.0.0`` does not read the log of a service
that came up and appeared to work.

The form is a JSON schema, ``partcad_utils/schema/server.schema.json``, which this
holds a configuration to and the environment is read by: ``PC_SERVER_WORKERS__MAX``
is the ``max`` of ``workers`` because the schema has one. A variable that names no key is
refused too, since a misspelt security setting is one that is not set.
"""

import json
import os
import re
import ssl
from dataclasses import dataclass, field
from ipaddress import IPv4Network, IPv6Network, ip_network
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union

import yaml

from partcad_utils.server_policy import ROLES, PolicyError, ServerPolicy
from partcad_utils.server_protocol import host_name, is_loopback

from .repository import REF, url_problem

ENV_PREFIX = "PC_SERVER_"
# Names the file itself, and is no key of it.
CONFIG_VARIABLE = "PC_SERVER_CONFIG"
SYSTEM_CONFIG = "/etc/partcad/server.yaml"

PEER = "peer"
TOKEN = "token"
# What a principal of each authenticator is identified as: '<prefix>:<name>'.
PRINCIPAL_PREFIXES = {PEER: "user", TOKEN: "token"}
# The authenticators whose principals belong to groups.
WITH_GROUPS: Tuple[str, ...] = ()

DEFAULT_DIAGNOSTICS = "127.0.0.1:8018"


class ConfigError(ValueError):
    """The server does not start with this configuration; the message says which part, and why."""


@dataclass(frozen=True)
class Listener:
    address: str
    auth: Tuple[str, ...]
    # One of the two: a path, or a host and a port.
    path: Optional[str] = None
    host: Optional[str] = None
    port: int = 0
    cert_file: Optional[str] = None
    key_file: Optional[str] = None
    tls_upstream: bool = False
    trusted_proxies: Tuple[Union[IPv4Network, IPv6Network], ...] = ()

    @property
    def is_unix(self) -> bool:
        return self.path is not None

    @property
    def is_loopback(self) -> bool:
        return not self.is_unix and is_loopback(self.host)

    @property
    def tls(self) -> bool:
        return self.cert_file is not None

    def ssl_context(self) -> Optional[ssl.SSLContext]:
        if not self.tls:
            return None
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        assert self.cert_file is not None
        try:
            context.load_cert_chain(self.cert_file, self.key_file)
        except (OSError, ssl.SSLError) as e:
            raise ConfigError(
                "The certificate of the listener %s cannot be used (%s, %s): %s"
                % (self.address, self.cert_file, self.key_file, e)
            ) from e
        return context


@dataclass(frozen=True)
class GitConfig:
    url: str
    ref: Optional[str] = None
    # Seconds; None for a workspace moved only when somebody asks.
    refresh: Optional[float] = None


@dataclass(frozen=True)
class WorkspaceConfig:
    name: str
    # Where it is, whichever way its files came there.
    directory: str
    access: Optional[Mapping[str, Tuple[str, ...]]] = None
    git: Optional[GitConfig] = None


@dataclass
class ServerConfig:
    state_dir: str
    listen: List[Listener]
    server_names: Tuple[str, ...] = ()
    allowed_origins: Tuple[str, ...] = ()
    peer_users: Tuple[str, ...] = ()
    token_file: str = ""
    # Never shown: a 'repr' of a configuration ends up in tracebacks and logs.
    token_value: Optional[str] = field(default=None, repr=False)
    roles: Optional[Mapping[str, Tuple[str, ...]]] = None
    workspaces_root: str = ""
    workspaces: List[WorkspaceConfig] = field(default_factory=list)
    workers_max: int = 8
    idle_timeout: float = 1800.0
    client_allow: Optional[Tuple[str, ...]] = None
    max_connections: int = 256
    max_request_size: int = 16 * 1024 * 1024
    max_connection_age: float = 86400.0
    grace: float = 30.0
    stop_workers: bool = True
    audit_to: str = "stdout"
    diagnostics: Optional[Tuple[str, int]] = None
    # The file it was read from, None where there was none.
    source: Optional[str] = None

    @property
    def server_dir(self) -> str:
        return server_dir(self.state_dir)


def server_dir(state_dir: str) -> str:
    """Where a server keeps what is its own, in the state directory its workers share."""
    return os.path.join(state_dir, "server")


def schema() -> Dict[str, Any]:
    """The configuration's schema, which both this and the deployment tooling are held to."""
    import partcad_utils

    path = os.path.join(os.path.dirname(partcad_utils.__file__), "schema", "server.schema.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def config_path(named: Optional[str], state_dir: str, environ: Mapping[str, str]) -> Optional[str]:
    """The configuration file that applies, or None where there is none.

    One that is *named* has to be there: a server that was pointed at a file and
    started without it would be configured by nobody.
    """
    for path in (named, environ.get(CONFIG_VARIABLE)):
        if path:
            if not os.path.isfile(path):
                raise ConfigError("The server configuration %s is not there" % path)
            return os.path.abspath(path)
    for path in (SYSTEM_CONFIG, os.path.join(server_dir(state_dir), "server.yaml")):
        if os.path.isfile(path):
            return path
    return None


def load(state_dir: str, path: Optional[str] = None, environ: Optional[Mapping[str, str]] = None) -> ServerConfig:
    """The configuration of the server whose state is in ``state_dir``; :class:`ConfigError` when it may not start."""
    environ = os.environ if environ is None else environ
    path = config_path(path, state_dir, environ)
    data: Any = {}
    if path is not None:
        try:
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise ConfigError("The server configuration %s cannot be read: %s" % (path, _one_line(e))) from e
        data = {} if data is None else data
        if not isinstance(data, dict):
            raise ConfigError("The server configuration %s has to be a mapping" % path)
    data = with_environment(data, environ)
    config = from_data(data, state_dir, where=path or "the environment")
    config.source = path
    return config


def _one_line(error: Exception) -> str:
    """What a YAML error says of where it is, without the text around it, which can be a secret."""
    mark = getattr(error, "problem_mark", None)
    if mark is not None:
        return "%s at line %d, column %d" % (
            getattr(error, "problem", "") or "not YAML",
            mark.line + 1,
            mark.column + 1,
        )
    return str(error)


# ---- the environment


def _variable(key: str) -> str:
    """A key of the file as the environment spells it: 'idleTimeout' is IDLE_TIMEOUT."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key).upper()


def with_environment(data: Mapping[str, Any], environ: Mapping[str, str]) -> Dict[str, Any]:
    """``data`` with every ``PC_SERVER_*`` variable set over it."""
    whole = schema()
    merged = dict(data)
    for name in sorted(environ):
        if not name.startswith(ENV_PREFIX) or name == CONFIG_VARIABLE:
            continue
        found, at = whole, merged
        steps = name[len(ENV_PREFIX) :].split("__")
        for index, step in enumerate(steps):
            found = _resolve(whole, found)
            keys = {_variable(key): key for key in found.get("properties") or {}}
            if step not in keys:
                raise ConfigError(
                    "%s sets nothing: a server's configuration has no such key (%s)"
                    % (name, ", ".join(ENV_PREFIX + "__".join([*steps[:index], key]) for key in sorted(keys)) or "none")
                )
            key = keys[step]
            found = found["properties"][key]
            if index == len(steps) - 1:
                at[key] = _from_text(name, environ[name], _resolve(whole, found))
            else:
                below = at.get(key)
                at[key] = dict(below) if isinstance(below, dict) else {}
                at = at[key]
    return merged


def _resolve(whole: Mapping[str, Any], found: Mapping[str, Any]) -> Mapping[str, Any]:
    ref = found.get("$ref")
    return whole["$defs"][ref.rsplit("/", 1)[1]] if ref else found


def _from_text(name: str, text: str, form: Mapping[str, Any]) -> Any:
    """What a variable's text says. A string is the text itself: a token of digits is not a number."""
    if form.get("type") == "string" or ("enum" in form and "type" not in form):
        return text
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ConfigError("%s cannot be read: it has to be YAML or JSON (%s)" % (name, _one_line(e))) from e


# ---- what it means, and what is refused


def from_data(data: Mapping[str, Any], state_dir: str, where: str = "the configuration") -> ServerConfig:
    """The configuration ``data`` holds, when the server may start with it."""
    import jsonschema

    validator = jsonschema.Draft202012Validator(schema())
    problems = sorted(validator.iter_errors(data), key=lambda e: list(map(str, e.absolute_path)))
    if problems:
        raise ConfigError("%s: %s" % (where, "; ".join(_said(problem) for problem in problems)))

    listen = [_listener(entry) for entry in data.get("listen") or [_default_listener(state_dir)]]
    names = tuple(host_name(name) or name.lower() for name in data.get("serverNames") or ())
    auth = data.get("auth") or {}
    token = auth.get("token") or {}
    workspaces = data.get("workspaces") or {}
    workers = data.get("workers") or {}
    limits = data.get("limits") or {}
    shutdown = data.get("shutdown") or {}
    allow = (data.get("clientConfig") or {}).get("allow")
    config = ServerConfig(
        state_dir=state_dir,
        listen=listen,
        server_names=names,
        allowed_origins=tuple(origin.rstrip("/").lower() for origin in data.get("allowedOrigins") or ()),
        peer_users=tuple((auth.get("peer") or {}).get("users") or ()),
        token_file=os.path.abspath(token.get("file") or os.path.join(server_dir(state_dir), "tokens")),
        token_value=_secret(token, "value", "auth.token"),
        roles=_roles(data.get("roles")),
        workspaces_root=workspaces.get("root") or os.path.join(server_dir(state_dir), "workspaces"),
        client_allow=None if allow is None else tuple(allow),
    )
    if not os.path.isabs(config.workspaces_root):
        raise ConfigError("'workspaces.root' has to be an absolute path, and is %r" % config.workspaces_root)
    config.workspaces = [_workspace(entry, config.workspaces_root) for entry in workspaces.get("list") or ()]
    config.workers_max = workers.get("max", config.workers_max)
    config.idle_timeout = float(workers.get("idleTimeout", config.idle_timeout))
    config.max_connections = limits.get("maxConnections", config.max_connections)
    config.max_request_size = limits.get("maxRequestSize", config.max_request_size)
    config.max_connection_age = float(limits.get("maxConnectionAge", config.max_connection_age))
    config.grace = float(shutdown.get("grace", config.grace))
    config.stop_workers = shutdown.get("workers", "stop") == "stop"
    config.audit_to = (data.get("audit") or {}).get("to", config.audit_to)
    config.diagnostics = _diagnostics(data.get("diagnostics") or {}, listen)

    for listener in listen:
        _hold_to_the_rule(listener, names)
    hold_workspaces(config.workspaces)
    _hold_roles(config)
    if config.token_value is not None and len(config.token_value) < 32:
        raise ConfigError(
            "'auth.token.value' is %d characters: a token has to be 32 at least, and random ('openssl rand -hex 32')"
            % len(config.token_value)
        )
    if config.audit_to != "stdout" and not os.path.isabs(config.audit_to):
        raise ConfigError("'audit.to' has to be 'stdout' or the absolute path of a file, and is %r" % config.audit_to)
    try:
        ServerPolicy(os.path.abspath(os.sep), config.client_allow)
    except PolicyError as e:
        raise ConfigError("'clientConfig': %s" % e) from e
    return config


def _said(problem) -> str:
    """A schema's complaint by the key it is about, without the value, which can be a secret."""
    at = "".join("[%d]" % step if isinstance(step, int) else ".%s" % step for step in problem.absolute_path).lstrip(".")
    if problem.validator == "additionalProperties":
        known = set(problem.schema.get("properties") or {})
        unknown = sorted(str(key) for key in problem.instance if key not in known)
        said = "has no key %s (it has: %s)" % (", ".join(unknown), ", ".join(sorted(known)))
    elif problem.validator == "required":
        said = "needs %s" % ", ".join(key for key in problem.validator_value if key not in problem.instance)
    elif problem.validator == "enum":
        said = "has to be one of %s" % ", ".join(str(value) for value in problem.validator_value)
    elif problem.validator == "type":
        expected = problem.validator_value
        said = "has to be %s" % (" or ".join(expected) if isinstance(expected, list) else expected)
    elif problem.validator == "oneOf":
        said = "needs one of %s, and only one" % " and ".join(
            "'%s'" % key for option in problem.validator_value for key in option.get("required") or ()
        )
    elif problem.validator == "not":
        said = "takes one of %s, not both" % " and ".join(problem.validator_value.get("required") or ())
    elif problem.validator == "pattern":
        said = "has to match %s" % problem.validator_value
    else:
        said = "is refused by '%s: %s'" % (problem.validator, problem.validator_value)
    return "%s %s" % ("'%s'" % at if at else "it", said)


def _secret(section: Mapping[str, Any], key: str, where: str) -> Optional[str]:
    """A value that may be in a file of its own ('<key>File'), as a secret is mounted into a container."""
    path = section.get(key + "File")
    if path is None:
        return section.get(key)
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, ValueError) as e:
        raise ConfigError("'%s.%sFile' cannot be read: %s" % (where, key, e)) from e


def _default_listener(state_dir: str) -> Dict[str, Any]:
    return {"address": "unix:" + os.path.join(server_dir(state_dir), "server.sock"), "auth": [PEER]}


def split_address(address: str, what: str) -> Tuple[str, int]:
    """The host and the port of 'HOST:PORT' or '[IPv6]:PORT'."""
    host, colon, port = address.rpartition(":")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    elif ":" in host:
        host = ""
    if not colon or not host or not re.fullmatch(r"[0-9]{1,5}", port) or int(port) > 65535:
        raise ConfigError("%s has to be 'HOST:PORT', and is %r" % (what, address))
    return host, int(port)


def _listener(entry: Mapping[str, Any]) -> Listener:
    address = entry["address"]
    what = "The address of a listener"
    path = host = None
    port = 0
    if address.startswith("unix:"):
        path = address[len("unix:") :]
        # 'unix:///run/x' is the same socket: a URL's spelling of it.
        path = "/" + path.lstrip("/") if path.startswith("/") else path
        if not os.path.isabs(path):
            raise ConfigError("%s has to be 'unix:' and an absolute path, and is %r" % (what, address))
        if entry.get("tls"):
            raise ConfigError("The listener %s is a socket of this machine, and serves no TLS" % address)
    else:
        host, port = split_address(address, what)
    tls = entry.get("tls") or {}
    proxies = []
    for network in entry.get("trustedProxies") or ():
        try:
            proxies.append(ip_network(network, strict=False))
        except ValueError as e:
            raise ConfigError("'trustedProxies' of the listener %s: %s" % (address, e)) from e
    return Listener(
        address=address,
        auth=tuple(entry["auth"]),
        path=path,
        host=host,
        port=port,
        cert_file=tls.get("certFile"),
        key_file=tls.get("keyFile"),
        tls_upstream=bool(entry.get("tlsTerminatedUpstream")),
        trusted_proxies=tuple(proxies),
    )


def _hold_to_the_rule(listener: Listener, names: Tuple[str, ...]) -> None:
    """Section 8.1: what is refused of one listener."""
    where = "The listener %s" % listener.address
    if listener.is_unix:
        if not listener.auth:
            raise ConfigError("%s authenticates nobody: its 'auth' is empty" % where)
        return
    network = [name for name in listener.auth if name != PEER]
    if not network:
        raise ConfigError(
            "%s would serve whoever reaches it, and whoever reaches a PartCAD server runs code on it: its 'auth' %s. "
            "Give it 'token', or listen on a unix socket"
            % (where, "names only 'peer', which is asked of a unix socket" if listener.auth else "is empty")
        )
    if not listener.is_loopback:
        if not listener.tls and not listener.tls_upstream:
            raise ConfigError(
                "%s would have credentials sent to it in the clear: give it 'tls', or say 'tlsTerminatedUpstream: "
                "true' where what is in front of it serves the TLS" % where
            )
        if not names:
            raise ConfigError(
                "%s is on a network and the server has no 'serverNames': a request is held to the names the server is "
                "known by, so nothing could be served" % where
            )


def _diagnostics(section: Mapping[str, Any], listen: List[Listener]) -> Optional[Tuple[str, int]]:
    if "listen" in section:
        address = section["listen"]
        return None if address is None else split_address(address, "'diagnostics.listen'")
    if all(listener.is_unix for listener in listen):
        return None
    return split_address(DEFAULT_DIAGNOSTICS, "'diagnostics.listen'")


def _workspace(entry: Mapping[str, Any], root: str) -> WorkspaceConfig:
    """One entry of the list, already held to the schema."""
    name, access = entry["name"], _roles(entry.get("access"))
    git = entry.get("git")
    if git is None:
        return WorkspaceConfig(name, entry["directory"], access)
    problem = url_problem(git["url"])
    if problem is not None:
        raise ConfigError("The workspace '%s' has a 'git.url' that %s" % (name, problem))
    ref = git.get("ref")
    if ref is not None and not REF.fullmatch(ref):
        raise ConfigError("The workspace '%s' has a 'git.ref' that names no branch, tag or commit: %r" % (name, ref))
    return WorkspaceConfig(name, os.path.join(root, name), access, GitConfig(git["url"], ref, git.get("refresh")))


def workspace_entry(config: ServerConfig, entry: Any) -> WorkspaceConfig:
    """What somebody adds to a running server's list, held to all that an entry of the file is held to."""
    import jsonschema

    whole = schema()
    validator = jsonschema.Draft202012Validator({"$ref": "#/$defs/workspace", "$defs": whole["$defs"]})
    problems = sorted(validator.iter_errors(entry), key=lambda e: list(map(str, e.absolute_path)))
    if problems:
        raise ConfigError("the workspace: %s" % "; ".join(_said(problem) for problem in problems))
    made = _workspace(entry, config.workspaces_root)
    _hold_section("'access%%s' of the workspace '%s'" % made.name, made.access, config)
    return made


def hold_workspaces(workspaces: List[WorkspaceConfig]) -> None:
    """No name twice, and no directory: one directory is one daemon, which has one policy."""
    seen: Dict[str, str] = {}
    names = set()
    for workspace in workspaces:
        where = "The workspace '%s'" % workspace.name
        if workspace.name in names:
            raise ConfigError("%s is listed twice" % where)
        names.add(workspace.name)
        if not os.path.isabs(workspace.directory):
            raise ConfigError("%s has to be the absolute path of a directory, and is %r" % (where, workspace.directory))
        real = os.path.realpath(workspace.directory)
        if real in seen:
            raise ConfigError("%s is the directory of the workspace '%s' too: %s" % (where, seen[real], real))
        seen[real] = workspace.name


# ---- roles


def _roles(section: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Tuple[str, ...]]]:
    return None if section is None else {role: tuple(section[role]) for role in ROLES if role in section}


def _hold_roles(config: ServerConfig) -> None:
    """Section 8.1: a role nothing can ever hold, and a workspace nobody is admitted to, are mistakes."""
    _hold_section("'roles%s'", config.roles, config)
    for workspace in config.workspaces:
        _hold_section("'access%%s' of the workspace '%s'" % workspace.name, workspace.access, config)


def _hold_section(where: str, section: Optional[Mapping[str, Tuple[str, ...]]], config: ServerConfig) -> None:
    if section is None:
        return
    accepted = {name for listener in config.listen for name in listener.auth}

    def problem(subject: str) -> Optional[str]:
        if subject == "*":
            return None
        prefix = subject.partition(":")[0]
        if prefix == "group":
            if accepted & set(WITH_GROUPS):
                return None
            return "no listener accepts an authenticator whose principals have groups"
        for name in accepted:
            if PRINCIPAL_PREFIXES.get(name) == prefix:
                return None
        return "no listener accepts an authenticator of such principals"

    if not section:
        raise ConfigError("%s names no role, so it admits nobody: leave it out, or say who holds one" % (where % ""))
    for role, subjects in section.items():
        here = where % ("." + role)
        if not subjects:
            raise ConfigError("%s names nobody: leave the role out" % here)
        for subject in subjects:
            said = problem(subject)
            if said is not None:
                raise ConfigError("%s names %s, which nobody can be: %s" % (here, subject, said))
