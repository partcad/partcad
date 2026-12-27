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
holds a configuration to and the environment is read by: ``PC_SERVER_LIMITS__REQUESTS``
is ``requests`` of ``limits`` because the schema has one. A variable that names no key is
refused too, since a misspelt security setting is one that is not set.
"""

import json
import os
import re
import ssl
from dataclasses import dataclass, field
from ipaddress import IPv4Network, IPv6Network, ip_network
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union
from urllib.parse import urlsplit

import yaml

from partcad_utils.pcignore import PACKAGE_FILE
from partcad_utils.server_policy import ROLES, PolicyError, ServerPolicy
from partcad_utils.server_protocol import host_name, is_loopback
from partcad_utils.workspace import determine_root_path

from .auth.oidc import DEFAULT_ALGORITHMS, DEFAULT_SKEW, IssuerConfig
from .auth.proxy import HeadersConfig
from .repository import REF, url_problem

ENV_PREFIX = "PC_SERVER_"
# Names the file itself, and is no key of it.
CONFIG_VARIABLE = "PC_SERVER_CONFIG"
SYSTEM_CONFIG = "/etc/partcad/server.yaml"

PEER = "peer"
TOKEN = "token"
OIDC = "oidc"
PROXY_JWT = "proxy.jwt"
PROXY_HEADERS = "proxy.headers"
MTLS = "mtls"

# Where a server listens that is told nothing, and how it is asked in there.
DEFAULT_ADDRESS = "127.0.0.1:8017"
DEFAULT_DIAGNOSTICS = "127.0.0.1:8018"
# The workspace of one that is told of none: the one it was started in.
DEFAULT_WORKSPACE = "default"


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
    client_ca_file: Optional[str] = None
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
        self.load_certificates(context)
        return context

    def load_certificates(self, context: ssl.SSLContext) -> None:
        """Have ``context`` serve with what is in the files now, on every handshake from here on."""
        assert self.cert_file is not None
        try:
            context.load_cert_chain(self.cert_file, self.key_file)
            if self.client_ca_file is not None:
                context.load_verify_locations(self.client_ca_file)
                context.verify_mode = ssl.CERT_REQUIRED
        except (OSError, ssl.SSLError) as e:
            raise ConfigError(
                "The certificate of the listener %s cannot be used (%s, %s): %s"
                % (self.address, self.cert_file, ", ".join(filter(None, (self.key_file, self.client_ca_file))), e)
            ) from e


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
    # Whether what would be written into it is refused, whoever asks.
    read_only: bool = False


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
    oidc: Tuple[IssuerConfig, ...] = ()
    proxy_jwt: Optional[Tuple[str, IssuerConfig]] = None
    proxy_headers: Optional[HeadersConfig] = None
    roles: Optional[Mapping[str, Tuple[str, ...]]] = None
    workspaces_root: str = ""
    workspaces: List[WorkspaceConfig] = field(default_factory=list)
    # Whether the list is the configuration's alone, and not to be changed while the server runs.
    workspaces_fixed: bool = False
    # What is made ready before the server says it is, and for how long at the most.
    warmup: Tuple[str, ...] = ()
    warmup_timeout: float = 900.0
    client_allow: Optional[Tuple[str, ...]] = None
    # How many contexts are served at once; None for one for each core.
    max_requests: Optional[int] = None
    # How many stay warm; None for one for each core, and sixteen at least.
    max_contexts: Optional[int] = None
    max_connections: int = 256
    max_request_size: int = 16 * 1024 * 1024
    max_connection_age: float = 86400.0
    grace: float = 30.0
    audit_to: str = "stdout"
    # What this one is called where there are several; None for its machine's name.
    node: Optional[str] = None
    diagnostics: Optional[Tuple[str, int]] = None
    # The file it was read from, None where there was none.
    source: Optional[str] = None

    @property
    def server_dir(self) -> str:
        return server_dir(self.state_dir)


def server_dir(state_dir: str) -> str:
    """Where a server keeps what is its own, in PartCAD's state directory."""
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


def load(
    state_dir: str,
    path: Optional[str] = None,
    environ: Optional[Mapping[str, str]] = None,
    address: Optional[str] = None,
    here: Optional[str] = None,
) -> ServerConfig:
    """The configuration of the server whose state is in ``state_dir``; :class:`ConfigError` when it may not start.

    ``address`` is where it listens when the configuration does not say. ``here`` is
    the directory it is started in: a server that nobody configured serves the
    workspace it is in, and there has to be one.
    """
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
    if address is not None and data.get("listen"):
        raise ConfigError("The server's configuration says where it listens: leave out %s" % address)
    if here is not None and path is None and "workspaces" not in data:
        data = {**data, "workspaces": _started_in(here, alone=not data)}
    if address is not None:
        data["listen"] = [{"address": address, "auth": [TOKEN]}]
    config = from_data(data, state_dir, where=path or "the environment")
    config.source = path
    return config


def _started_in(here: str, alone: bool) -> Dict[str, Any]:
    """The workspaces of a server no file configures: the one it was started in, by the root PartCAD would load.

    ``alone`` is one that nothing configures at all, which without a workspace would
    be of no use to anybody.
    """
    root = determine_root_path(here)
    if os.path.isfile(os.path.join(root, PACKAGE_FILE)):
        return {"list": [{"name": DEFAULT_WORKSPACE, "directory": root}]}
    if alone:
        raise ConfigError(
            "There is no %s in %s, and no configuration that names a workspace: start the server in a package, or "
            "give it a '--config'" % (PACKAGE_FILE, here)
        )
    return {}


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

    listen = [_listener(entry) for entry in data.get("listen") or [{"address": DEFAULT_ADDRESS, "auth": [TOKEN]}]]
    names = tuple(host_name(name) or name.lower() for name in data.get("serverNames") or ())
    auth = data.get("auth") or {}
    token = auth.get("token") or {}
    workspaces = data.get("workspaces") or {}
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
        oidc=tuple(_issuer(entry) for entry in auth.get("oidc") or ()),
        proxy_jwt=_proxy_jwt((auth.get("proxy") or {}).get("jwt")),
        proxy_headers=_proxy_headers((auth.get("proxy") or {}).get("headers")),
        roles=_roles(data.get("roles")),
        workspaces_root=workspaces.get("root") or os.path.join(server_dir(state_dir), "workspaces"),
        workspaces_fixed=bool(workspaces.get("fixed")),
        client_allow=None if allow is None else tuple(allow),
    )
    if not os.path.isabs(config.workspaces_root):
        raise ConfigError("'workspaces.root' has to be an absolute path, and is %r" % config.workspaces_root)
    config.workspaces = [_workspace(entry, config.workspaces_root) for entry in workspaces.get("list") or ()]
    config.max_requests = limits.get("requests", config.max_requests)
    config.max_contexts = limits.get("contexts", config.max_contexts)
    config.max_connections = limits.get("maxConnections", config.max_connections)
    config.max_request_size = limits.get("maxRequestSize", config.max_request_size)
    config.max_connection_age = float(limits.get("maxConnectionAge", config.max_connection_age))
    config.grace = float(shutdown.get("grace", config.grace))
    config.audit_to = (data.get("audit") or {}).get("to", config.audit_to)
    config.node = (data.get("audit") or {}).get("node")
    warmup = data.get("warmup") or {}
    config.warmup = tuple(warmup.get("workspaces") or ())
    config.warmup_timeout = float(warmup.get("timeout", config.warmup_timeout))
    config.diagnostics = _diagnostics(data.get("diagnostics") or {}, listen)

    for listener in listen:
        _hold_to_the_rule(listener, names)
        _hold_to_what_is_configured(listener, config)
    hold_workspaces(config.workspaces)
    unknown = sorted(set(config.warmup) - {workspace.name for workspace in config.workspaces})
    if unknown:
        raise ConfigError("'warmup' names no workspace of the list: %s" % ", ".join(unknown))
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
    elif problem.validator == "not" and "enum" in problem.validator_value:
        said = "cannot be one of %s" % ", ".join(problem.validator_value["enum"])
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
        client_ca_file=tls.get("clientCaFile"),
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
            "Give it 'token' or 'oidc', or listen on a unix socket"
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


# Of a proxy that is known, what is the same in every deployment of it. What its
# documentation does not settle is asked for instead: the issuer a Pomerium or a
# Teleport names is its deployment's.
_JWT_PRESETS: Dict[str, Dict[str, Any]] = {
    "iap": {
        "header": "x-goog-iap-jwt-assertion",
        "issuer": "https://cloud.google.com/iap",
        "jwksUri": "https://www.gstatic.com/iap/verify/public_key-jwk",
        "algorithms": ["ES256"],
        "claims": {"name": "email"},
    },
    "cloudflare": {"header": "Cf-Access-Jwt-Assertion", "algorithms": ["RS256"], "claims": {"name": "email"}},
    "pomerium": {"header": "X-Pomerium-Jwt-Assertion", "claims": {"name": "email", "groups": "groups"}},
    "teleport": {"header": "Teleport-Jwt-Assertion", "claims": {"groups": "roles"}},
}
_JWT_KEYS = {"pomerium": "/.well-known/pomerium/jwks.json", "teleport": "/.well-known/jwks.json"}
_HEADERS_PRESETS: Dict[str, Dict[str, str]] = {
    "oauth2-proxy": {
        "userHeader": "X-Forwarded-User",
        "nameHeader": "X-Forwarded-Email",
        "groupsHeader": "X-Forwarded-Groups",
    },
    "easy-auth": {"userHeader": "X-MS-CLIENT-PRINCIPAL-ID", "nameHeader": "X-MS-CLIENT-PRINCIPAL-NAME"},
    "tailscale": {"userHeader": "Tailscale-User-Login", "nameHeader": "Tailscale-User-Name"},
}


def _over_https(url: str, what: str) -> str:
    """``url``, or :class:`ConfigError`: a key fetched in the clear is whoever's was on the way."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ConfigError(
            "%s has to be 'https://', and is %r: whoever can answer for it can sign for anybody" % (what, url)
        )
    return url


def _claims(entry: Mapping[str, Any]) -> Dict[str, Any]:
    claims = entry.get("claims") or {}
    return {
        "algorithms": tuple(entry.get("algorithms") or DEFAULT_ALGORITHMS),
        "ca_file": entry.get("caFile"),
        "clock_skew": float(entry.get("clockSkew", DEFAULT_SKEW)),
        "principal": claims.get("principal", "sub"),
        "display": claims.get("name"),
        "groups": claims.get("groups"),
        "required": dict(entry.get("requiredClaims") or {}),
    }


def _issuer(entry: Mapping[str, Any]) -> IssuerConfig:
    where = "of the issuer '%s' ('auth.oidc')" % entry["alias"]
    return IssuerConfig(
        alias=entry["alias"],
        issuer=_over_https(entry["issuer"], "The 'issuer' " + where),
        audiences=tuple(entry["audiences"]),
        jwks_uri=_over_https(entry["jwksUri"], "The 'jwksUri' " + where) if entry.get("jwksUri") else None,
        client_id=entry.get("clientId"),
        scopes=tuple(entry.get("scopes") or ("openid",)),
        login_token=entry.get("loginToken", "access"),
        **_claims(entry),
    )


def _proxy_jwt(entry: Optional[Mapping[str, Any]]) -> Optional[Tuple[str, IssuerConfig]]:
    """The header a proxy's assertion is in, and what it is held to."""
    if entry is None:
        return None
    where = "'auth.proxy.jwt'"
    preset = entry.get("preset")
    known = _JWT_PRESETS.get(preset or "", {})
    said = {**known, **entry, "claims": {**known.get("claims", {}), **(entry.get("claims") or {})}}
    for key, wants in (("team", ("cloudflare",)), ("address", tuple(_JWT_KEYS))):
        if entry.get(key) and preset not in wants:
            raise ConfigError(
                "%s has a '%s', which is of the preset%s alone" % (where, key, " '%s'" % "' and '".join(wants))
            )
    if preset == "cloudflare" and entry.get("team"):
        said.setdefault("issuer", "https://%s.cloudflareaccess.com" % entry["team"])
        said.setdefault("jwksUri", said["issuer"] + "/cdn-cgi/access/certs")
    if preset in _JWT_KEYS and entry.get("address"):
        said.setdefault("jwksUri", entry["address"].rstrip("/") + _JWT_KEYS[preset])
    missing = [key for key in ("header", "issuer", "audiences", "jwksUri") if not said.get(key)]
    if missing:
        hint = {"cloudflare": " ('team' says some of it)", "pomerium": " ('address' says where its keys are)"}
        hint["teleport"] = hint["pomerium"]
        raise ConfigError("%s needs %s%s" % (where, ", ".join(missing), hint.get(preset or "", "")))
    return said["header"], IssuerConfig(
        alias=said.get("alias") or preset or "proxy",
        issuer=said["issuer"],
        audiences=tuple(said["audiences"]),
        jwks_uri=_over_https(said["jwksUri"], "The 'jwksUri' of " + where),
        **_claims(said),
    )


def _proxy_headers(entry: Optional[Mapping[str, Any]]) -> Optional[HeadersConfig]:
    if entry is None:
        return None
    preset = entry.get("preset")
    said = {**_HEADERS_PRESETS.get(preset or "", {}), **entry}
    if not said.get("userHeader"):
        raise ConfigError("'auth.proxy.headers' needs a 'preset' or a 'userHeader'")
    return HeadersConfig(
        alias=said.get("alias") or preset or "proxy",
        user=said["userHeader"],
        display=said.get("nameHeader"),
        groups=said.get("groupsHeader"),
        encoded="X-MS-CLIENT-PRINCIPAL" if preset == "easy-auth" else None,
    )


def _hold_to_what_is_configured(listener: Listener, config: ServerConfig) -> None:
    """An authenticator a listener names has to have been told what to believe, and by whom."""
    where = "The listener %s" % listener.address
    for name, there in ((OIDC, config.oidc), (PROXY_JWT, config.proxy_jwt), (PROXY_HEADERS, config.proxy_headers)):
        if name in listener.auth and not there:
            raise ConfigError("%s accepts '%s', and there is no 'auth.%s' to say whose" % (where, name, name))
    if MTLS in listener.auth and listener.client_ca_file is None:
        raise ConfigError("%s accepts 'mtls', and its 'tls' has no 'clientCaFile' to say whose certificates" % where)
    if PROXY_HEADERS in listener.auth and not (listener.is_unix or listener.is_loopback or listener.trusted_proxies):
        raise ConfigError(
            "%s takes a proxy's unsigned headers for who is calling, and names no 'trustedProxies': anybody who reaches "
            "it could send them" % where
        )
    aliases = [issuer.alias for issuer in config.oidc if OIDC in listener.auth]
    aliases += [config.proxy_jwt[1].alias] if config.proxy_jwt and PROXY_JWT in listener.auth else []
    aliases += [config.proxy_headers.alias] if config.proxy_headers and PROXY_HEADERS in listener.auth else []
    if len(set(aliases)) != len(aliases):
        raise ConfigError(
            "%s knows two sources of principals by one alias (%s): what one says would be believed of the other"
            % (where, ", ".join(sorted({alias for alias in aliases if aliases.count(alias) > 1})))
        )


def _principals(config: ServerConfig) -> Tuple[Dict[str, str], bool]:
    """What the principals of this server's listeners begin with, and whether any of them can have groups."""
    accepted = {name for listener in config.listen for name in listener.auth}
    prefixes = {}
    groups = False
    if PEER in accepted:
        prefixes["user"] = PEER
    if TOKEN in accepted:
        prefixes["token"] = TOKEN
    if MTLS in accepted:
        prefixes["cert"], groups = MTLS, True
    issuers = list(config.oidc) if OIDC in accepted else []
    issuers += [config.proxy_jwt[1]] if config.proxy_jwt and PROXY_JWT in accepted else []
    for issuer in issuers:
        prefixes[issuer.alias] = OIDC
        groups = groups or issuer.groups is not None
    if config.proxy_headers and PROXY_HEADERS in accepted:
        prefixes[config.proxy_headers.alias] = PROXY_HEADERS
        groups = groups or bool(config.proxy_headers.groups or config.proxy_headers.encoded)
    return prefixes, groups


def _diagnostics(section: Mapping[str, Any], listen: List[Listener]) -> Optional[Tuple[str, int]]:
    if "listen" in section:
        address = section["listen"]
        return None if address is None else split_address(address, "'diagnostics.listen'")
    if all(listener.is_unix for listener in listen):
        return None
    return split_address(DEFAULT_DIAGNOSTICS, "'diagnostics.listen'")


def _workspace(entry: Mapping[str, Any], root: str) -> WorkspaceConfig:
    """One entry of the list, already held to the schema."""
    name, access, read_only = entry["name"], _roles(entry.get("access")), bool(entry.get("readOnly"))
    git = entry.get("git")
    if git is None:
        return WorkspaceConfig(name, entry["directory"], access, read_only=read_only)
    problem = url_problem(git["url"])
    if problem is not None:
        raise ConfigError("The workspace '%s' has a 'git.url' that %s" % (name, problem))
    ref = git.get("ref")
    if ref is not None and not REF.fullmatch(ref):
        raise ConfigError("The workspace '%s' has a 'git.ref' that names no branch, tag or commit: %r" % (name, ref))
    made = GitConfig(git["url"], ref, git.get("refresh"))
    return WorkspaceConfig(name, os.path.join(root, name), access, made, read_only)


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
    """No name twice, and no directory: who may use one is said of a name, and would not hold for the other."""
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
    prefixes, groups = _principals(config)

    def problem(subject: str) -> Optional[str]:
        if subject == "*":
            return None
        prefix = subject.partition(":")[0]
        if prefix == "group":
            return None if groups else "no listener accepts an authenticator whose principals have groups"
        if prefix in prefixes:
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
