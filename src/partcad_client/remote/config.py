#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The remotes in the user's configuration, and which of them serves the workspace a command is about.

.. code-block:: yaml

    remotes:
      farm:
        url: https://partcad.example.com
        workspace: robot                 # which of the server's
        auth: { type: token }
        cache: { url: "s3://acme-cad/partcad/" }   # where it keeps its own, as it says it

A command runs against a remote when ``--remote`` or ``PC_REMOTE`` names one, or when
the workspace it runs in does, in a file of its checkout's or its repository's
(``partcad_utils.workspace_config``, which ``pc remote use`` writes); otherwise against
the local daemon, as always. Nothing is sent to a server because one happens to be
configured.

A repository's file is somebody else's, and may say where a remote is. So a remote
whose address nothing else says is held to what such a file may say of one, whichever
file says it: nothing of this machine's is run for it, read for it or sent to it
(``Remote.repository``).
"""

import re
from typing import Any, Dict, Mapping, NamedTuple, Optional, Tuple
from urllib.parse import unquote, urlsplit

from partcad_client.client import RemoteError
from partcad_utils import cache_place, workspace_config
from partcad_utils.server_protocol import is_loopback
from partcad_utils.workspace_config import LOCAL

SECTION = workspace_config.REMOTES

TOKEN = "token"
COMMAND = "command"
OIDC = "oidc"
MTLS = "mtls"
NONE = "none"
AUTH_TYPES = (TOKEN, OIDC, COMMAND, MTLS, NONE)

NAME = workspace_config.REMOTE_NAME
# What an 'auth' of each type says beside it. An unknown key is refused here as well.
_AUTH_KEYS = {
    TOKEN: set(),
    # All of it optional: the server says who its identity provider is.
    OIDC: {"issuer", "clientId", "clientSecret", "scopes", "loginToken", "redirectUri", "caFile"},
    COMMAND: {"command"},
    MTLS: {"certFile", "keyFile"},
    NONE: set(),
}
_KEYS = {"url", "workspace", "auth", "caFile", "service", "cache"}


class Address(NamedTuple):
    """Where a remote is: over what, and what of it that takes."""

    scheme: str
    # 'https://host[:port]' or 'http://localhost[:port]'
    base: str = ""
    # A socket's path, or the workspace's directory over SSH.
    path: str = ""
    # What 'ssh' is told: '[user@]host', and a port.
    destination: str = ""
    port: Optional[int] = None


class Remote(NamedTuple):
    name: str
    url: str
    address: Address
    workspace: Optional[str]
    auth: Mapping[str, Any]
    ca_file: Optional[str]
    # What 'ssh' runs on the host, for one whose PATH does not have it.
    service: str
    # Whether this very command was told of it ('--remote', PC_REMOTE, or its name as an
    # argument), rather than by the settings of the workspace.
    named: bool = False
    # Whether nothing but the repository's own file says that this is where it is.
    repository: bool = False

    @property
    def auth_type(self) -> str:
        return self.auth["type"]


def parse_url(name: str, url: str) -> Address:
    """What the URL of a remote says, or :class:`RemoteError` where a client would not go there."""
    where = "The remote '%s'" % name
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as e:
        raise RemoteError("%s has a URL that is not one: %s" % (where, e)) from e
    scheme = parts.scheme.lower()
    if parts.query or parts.fragment:
        raise RemoteError("%s has a URL with more after its path: a credential is never put in one" % where)
    if scheme in ("https", "http"):
        if parts.username is not None or parts.password is not None:
            raise RemoteError(
                "%s has a URL with a user in it: 'pc remote login %s' is how its credential is kept" % (where, name)
            )
        if not parts.hostname:
            raise RemoteError("%s has a URL with no host" % where)
        if parts.path.strip("/"):
            raise RemoteError(
                "%s has a URL with a path (%s): the workspace is said apart ('--workspace')" % (where, parts.path)
            )
        if scheme == "http" and not is_loopback(parts.hostname):
            # A token sent in the clear is a token published.
            raise RemoteError(
                "%s is not reached over TLS: 'http://' is for this machine alone ('http://localhost'), and '%s' is "
                "another" % (where, parts.hostname)
            )
        return Address(scheme, base="%s://%s" % (scheme, parts.netloc))
    if scheme == "unix":
        path = unquote(parts.path)
        if parts.netloc or not path.startswith("/"):
            raise RemoteError("%s has to be 'unix:///' and the path of a socket, and is '%s'" % (where, url))
        return Address(scheme, base="http://localhost", path=path)
    if scheme == "ssh":
        path = unquote(parts.path)
        host = parts.hostname or ""
        user = parts.username
        if parts.password is not None:
            raise RemoteError("%s has a password in its URL: let 'ssh' ask for it, or use a key" % where)
        if not host or len(path) < 2:
            raise RemoteError(
                "%s has to be 'ssh://[user@]host[:port]/' and the directory of the workspace there, and is '%s'"
                % (where, url)
            )
        for part in (host, user or "x"):
            # What begins with a dash is an option to 'ssh', which can run anything.
            if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@%:-]*", part):
                raise RemoteError("%s names a host or a user 'ssh' would not take: '%s'" % (where, part))
        return Address(scheme, path=path, destination="%s@%s" % (user, host) if user else host, port=port)
    raise RemoteError("%s has to be reached by 'https://', 'unix://' or 'ssh://', and not by '%s'" % (where, url))


def redirect(where: str, uri: str) -> Tuple[str, int, str]:
    """The host, the port and the path of a 'redirectUri', which has to be this machine's: a login's code goes there."""
    try:
        parts = urlsplit(uri)
        host, port = parts.hostname or "", parts.port or 0
    except ValueError:
        host, port, parts = "", 0, urlsplit("")
    if parts.scheme != "http" or host not in ("127.0.0.1", "localhost", "::1") or parts.query or parts.fragment:
        raise RemoteError(
            "%s has a 'redirectUri' that is not this machine's own, which is where a login has to come back to: "
            "'http://localhost:8000/'" % where
        )
    return host, port, parts.path or "/"


def parse(name: str, entry: Any) -> Remote:
    """One entry of the 'remotes' section, or :class:`RemoteError` saying what is wrong with it."""
    where = "The remote '%s'" % name
    if not NAME.fullmatch(str(name)) or name == LOCAL:
        raise RemoteError(
            "'%s' cannot be the name of a remote: it has to be up to 32 letters, digits, '.', '_' and '-', and '%s' is "
            "the daemon of this machine" % (name, LOCAL)
        )
    if not isinstance(entry, Mapping) or not isinstance(entry.get("url"), str):
        raise RemoteError("%s has no 'url'" % where)
    unknown = sorted(set(map(str, entry)) - _KEYS)
    if unknown:
        raise RemoteError("%s has no key %s (it has: %s)" % (where, ", ".join(unknown), ", ".join(sorted(_KEYS))))
    address = parse_url(name, entry["url"])
    workspace = entry.get("workspace")
    if workspace is not None and (
        not isinstance(workspace, str) or not workspace_config.REMOTE_WORKSPACE.fullmatch(workspace)
    ):
        raise RemoteError("%s has a 'workspace' no server would have: %r" % (where, workspace))
    if workspace is not None and address.scheme == "ssh":
        raise RemoteError("%s is reached over SSH, where the workspace is the path in its URL" % where)
    auth = entry.get("auth")
    if auth is None:
        auth = {"type": TOKEN if address.scheme in ("https", "http") else NONE}
    if not isinstance(auth, Mapping) or auth.get("type") not in AUTH_TYPES:
        raise RemoteError("%s has an 'auth' whose 'type' is none of %s" % (where, ", ".join(AUTH_TYPES)))
    if auth["type"] == COMMAND:
        command = auth.get("command")
        if not isinstance(command, (list, tuple)) or not command or not all(isinstance(item, str) for item in command):
            raise RemoteError("%s has an 'auth' of the type 'command' with no 'command': a list of arguments" % where)
    unknown = sorted(set(map(str, auth)) - _AUTH_KEYS[auth["type"]] - {"type"})
    if unknown:
        # By its name and not its value, which may be the credential somebody put there.
        raise RemoteError(
            "%s has an 'auth' of the type '%s', which has no %s" % (where, auth["type"], ", ".join(unknown))
        )
    if auth["type"] == MTLS:
        if address.scheme != "https":
            raise RemoteError("%s has a client certificate, which is shown over 'https://' alone" % where)
        if not all(isinstance(auth.get(key), str) for key in ("certFile", "keyFile")):
            raise RemoteError("%s has an 'auth' of the type 'mtls' without its 'certFile' and 'keyFile'" % where)
    if auth["type"] == OIDC:
        scopes = auth.get("scopes")
        texts = [auth.get(key) for key in _AUTH_KEYS[OIDC] - {"scopes"}]
        if not all(value is None or isinstance(value, str) for value in texts) or not (
            scopes is None or (isinstance(scopes, (list, tuple)) and all(isinstance(scope, str) for scope in scopes))
        ):
            raise RemoteError("%s has an 'auth' of the type 'oidc' with a value that is not text" % where)
        if auth.get("loginToken") not in (None, "access", "id"):
            raise RemoteError("%s has a 'loginToken' that is neither 'access' nor 'id'" % where)
        if auth.get("redirectUri"):
            redirect(where, auth["redirectUri"])
    if auth["type"] != NONE and address.scheme == "ssh":
        raise RemoteError("%s is reached over SSH, which does its own authentication: it takes no 'auth'" % where)
    service = entry.get("service")
    if service is not None and (address.scheme != "ssh" or not isinstance(service, str)):
        raise RemoteError("%s has a 'service', which is what 'ssh' runs on the host of an 'ssh://' remote" % where)
    if entry.get("cache"):
        try:
            cache_place.told_by_a_server(entry["cache"])
        except ValueError as e:
            raise RemoteError("%s has a 'cache' that is none: %s" % (where, e)) from e
    ca_file = entry.get("caFile")
    return Remote(
        name=name,
        url=entry["url"],
        address=address,
        workspace=workspace,
        auth=dict(auth),
        ca_file=str(ca_file) if ca_file else None,
        service=service or "partcad-json-rpc",
    )


def load_remotes(user_config) -> Dict[str, Any]:
    """The 'remotes' section as it is written: a name to an entry, each read by :func:`parse` when it is wanted.

    One that is wrong is then an error of whoever asks for it, and not of every
    command on the machine.
    """
    section = user_config.get(SECTION)
    if section is None:
        return {}
    if not isinstance(section, Mapping):
        raise RemoteError("'%s' in the user configuration has to be a mapping of names to remotes" % SECTION)
    return dict(section)


def named(user_config, name: str) -> Remote:
    """The remote called ``name``, or :class:`RemoteError` naming the ones there are."""
    remotes = load_remotes(user_config)
    if name not in remotes:
        raise RemoteError(
            "There is no remote called '%s' (%s); 'pc remote add' makes one"
            % (name, "there are: " + ", ".join(sorted(map(str, remotes))) if remotes else "there are none")
        )
    from_where = getattr(user_config, "where_a_remote_is_from", None)
    repository = from_where is not None and from_where(name) == "repository"
    if repository:
        why = workspace_config.why_not_carried(name, remotes[name])
        if why is not None:
            raise RemoteError(
                "Only this repository's '%s' says where the remote '%s' is, and nothing of this machine's is for an "
                "address it chose: %s. 'pc remote add %s <url>' says the address yourself"
                % (workspace_config.REPOSITORY_FILE, name, why, name)
            )
    return parse(name, remotes[name])._replace(named=True, repository=repository)


def selected(user_config) -> Optional[Remote]:
    """The remote that serves the workspace this process acts on, or None for the daemon of this machine.

    ``UserConfig.remote``: ``--remote`` and ``PC_REMOTE`` first, which 'local' can say
    too, and then what the workspace's own settings name ('pc remote use'). Of one that is
    used for its cache alone ('remoteCacheOnly') the workspace is this machine's to serve;
    a remote this very command names serves it, whatever a file says of another.
    """
    asked = getattr(user_config, "remote", None)
    if not asked or asked == LOCAL:
        return None
    was_named = getattr(user_config, "is_remote_named", None)
    told = was_named is None or was_named()
    if getattr(user_config, "remote_cache_only", False) and (not told or user_config.outranks_files("remoteCacheOnly")):
        return None
    try:
        return named(user_config, asked)._replace(named=told)
    except RemoteError as e:
        if told:
            raise
        # Forgotten since, or a state directory of somebody who had it.
        raise RemoteError("%s. This workspace is given to it: 'pc remote use --local' takes it back" % e) from e


def notice(user_config, root: str, state_dir: str) -> Optional[str]:
    """What the user is told where it is the repository that has this checkout use a remote; None from the second time on.

    Once for each server and each way of using it: one that names another is news again.
    """
    name = getattr(user_config, "remote", None)
    whose = getattr(user_config, "whose", None)
    if not name or name == LOCAL or whose is None or user_config.is_remote_named() or whose("remote") != "repository":
        return None
    entry = load_remotes(user_config).get(name)
    url = entry.get("url") if isinstance(entry, Mapping) else None
    does = "is served by" if selected(user_config) is not None else "reads the cache of"
    said = "This workspace %s the PartCAD server '%s' (%s): %s of the repository says so" % (
        does,
        name,
        url,
        workspace_config.REPOSITORY_FILE.replace("\\", "/"),
    )
    if not workspace_config.first_time(root, state_dir, said):
        return None
    return said + ". 'pc remote use --local' has this machine serve it, and reads no cache of theirs"
