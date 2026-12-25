#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How a remote's credential is had, and where the one ``pc remote login`` was given is kept.

``token`` is one the server issued: ``PC_REMOTE_TOKEN`` in the environment (a CI job's),
else what was logged in with. The first goes only to a remote this command was told of:
exported for one server, it is not to be sent to another because of the directory
somebody is in. ``command`` is a command this machine runs, which prints
one -- the exec credential plugin of ``kubectl`` -- so that PartCAD imports no
cloud's SDK.

Kept in ``<state dir>/remotes/<name>/credentials.json``, for its owner alone, and not
in the configuration file, which ``pc config`` reads back and people paste.
"""

import contextlib
import datetime
import json
import os
import shutil
import subprocess
import tempfile
import time
from typing import Any, Dict, Mapping, NamedTuple, Optional

from partcad_client.client import RemoteError

from .config import COMMAND, MTLS, NAME, NONE, OIDC, Remote

TOKEN_VARIABLE = "PC_REMOTE_TOKEN"

# How long before a credential expires another is had.
FRESH_SECONDS = 60.0
# How long a command that prints one is given: it may ask the network, and may not
# ask a person.
COMMAND_SECONDS = 60.0


class Credential(NamedTuple):
    token: str
    # Seconds since the epoch; None for one that says nothing of it.
    expires: Optional[float] = None
    # Of a login: what renews the token, and with whom ('oidc.Provider').
    refresh: Optional[str] = None
    provider: Optional[Dict[str, Any]] = None

    def __repr__(self) -> str:
        # What a traceback and a debugging line would otherwise say.
        return "Credential(..., expires=%r)" % self.expires

    def fresh(self, now: Optional[float] = None) -> bool:
        return self.expires is None or (time.time() if now is None else now) < self.expires - FRESH_SECONDS


def directory(state_dir: str, name: str) -> str:
    if not NAME.fullmatch(name):
        # A directory is made, and removed whole, by this name.
        raise RemoteError("'%s' cannot be the name of a remote" % name)
    return os.path.join(state_dir, "remotes", name)


def credentials_path(state_dir: str, name: str) -> str:
    return os.path.join(directory(state_dir, name), "credentials.json")


def save(state_dir: str, name: str, credential: Credential) -> str:
    """Keep ``credential`` for the remote ``name``: whole, and readable by its owner alone; the file's path."""
    where = directory(state_dir, name)
    path = credentials_path(state_dir, name)
    data = {key: value for key, value in credential._asdict().items() if value is not None}
    os.makedirs(where, mode=0o700, exist_ok=True)
    # 'mkstemp' makes it 0600, whatever the umask.
    fd, temporary = tempfile.mkstemp(prefix=".credentials-", dir=where)
    try:
        with open(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
    return path


def load(state_dir: str, name: str) -> Optional[Credential]:
    """What :func:`save` kept, or None for a remote nobody logged in to."""
    path = credentials_path(state_dir, name)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return Credential(
            str(data["token"]),
            None if data.get("expires") is None else float(data["expires"]),
            data.get("refresh"),
            data.get("provider"),
        )
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise RemoteError(
            "The credentials of the remote '%s' cannot be read from %s (%s); 'pc remote login %s' writes them again"
            % (name, path, type(e).__name__, name)
        ) from e


def forget(state_dir: str, name: str) -> bool:
    """Remove what was kept for the remote ``name``; whether there was anything."""
    where = directory(state_dir, name)
    if not os.path.isdir(where):
        return False
    shutil.rmtree(where)
    return True


def usable(token: str) -> str:
    """``token`` as a header holds it, or :class:`RemoteError`: what a pipe or a file adds is taken off."""
    token = token.strip()
    if not token or not token.isascii() or any(character.isspace() for character in token):
        # Not said what it was.
        raise RemoteError("That is not a token: it has to be one word of ASCII")
    return token


def _expiry(value) -> Optional[float]:
    """When a command says its token expires: seconds since the epoch, or an ISO 8601 date."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    try:
        # 'Z' is not read by 'fromisoformat' before Python 3.11.
        parsed = datetime.datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError as e:
        raise RemoteError("the 'expiry' it printed is neither a number of seconds nor a date") from e
    return (parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=datetime.timezone.utc)).timestamp()


def from_command(remote: Remote) -> Credential:
    """What the command of ``remote`` prints: a token, or JSON with ``token`` and ``expiry``."""
    argv = list(remote.auth["command"])
    where = "The command that has the credential of the remote '%s' (%s)" % (remote.name, argv[0])
    try:
        result = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=COMMAND_SECONDS,
            check=False,
        )
    except FileNotFoundError as e:
        raise RemoteError("%s is not there" % where) from e
    except subprocess.TimeoutExpired as e:
        raise RemoteError("%s was still running after %gs" % (where, COMMAND_SECONDS)) from e
    except OSError as e:
        raise RemoteError("%s could not be run: %s" % (where, e)) from e
    if result.returncode != 0:
        # What it wrote to standard error, which is for a person. Never its standard
        # output, which is where a token would be.
        said = result.stderr.decode("utf-8", errors="replace").strip()[-2000:]
        raise RemoteError("%s failed with status %d%s" % (where, result.returncode, ":\n" + said if said else ""))
    try:
        text = result.stdout.decode("utf-8").strip()
        data = json.loads(text) if text.startswith("{") else {"token": text}
        if not isinstance(data.get("token"), str):
            raise RemoteError("it printed JSON with no 'token'")
        return Credential(usable(data["token"]), _expiry(data.get("expiry")))
    except (RemoteError, ValueError) as e:
        reason = str(e) if isinstance(e, RemoteError) else "it printed neither a token nor JSON"
        raise RemoteError("%s did not give one: %s" % (where, reason)) from e


def credential_for(remote: Remote, state_dir: str, environ: Optional[Mapping[str, str]] = None) -> Optional[Credential]:
    """The credential to open a connection to ``remote`` with, None for one that takes none."""
    environ = os.environ if environ is None else environ
    if remote.auth_type in (NONE, MTLS):
        # A certificate is shown in the handshake ('tunnel.ssl_context').
        return None
    if remote.auth_type == COMMAND:
        return from_command(remote)
    given = (environ.get(TOKEN_VARIABLE) or "").strip()
    if given and remote.named:
        return Credential(usable(given))
    if remote.auth_type == OIDC:
        return _login(remote, state_dir)
    kept = load(state_dir, remote.name)
    if kept is None:
        raise RemoteError(
            "Nobody is logged in to the remote '%s': 'pc remote login %s' takes the token its server gave you "
            "(and %s is one for a script, sent only to a remote that is named, by PC_REMOTE or '--remote'%s)"
            % (remote.name, remote.name, TOKEN_VARIABLE, ": it is set, and this one was not" if given else "")
        )
    return kept


def _login(remote: Remote, state_dir: str) -> Credential:
    """What ``pc remote login`` was given by the identity provider, renewed where it is about to run out."""
    import asyncio

    from filelock import FileLock

    again = "'pc remote login %s' logs in again" % remote.name
    kept = load(state_dir, remote.name)
    if kept is None:
        raise RemoteError("Nobody is logged in to the remote '%s': 'pc remote login %s'" % (remote.name, remote.name))
    if kept.fresh():
        return kept
    # Two commands at once are two renewals, and a provider may take a refresh token
    # once and end the login of whoever shows it a second time.
    with FileLock(os.path.join(directory(state_dir, remote.name), ".lock"), timeout=120, mode=0o600):
        kept = load(state_dir, remote.name)
        if kept is not None and kept.fresh():
            return kept
        if kept is None or not kept.refresh:
            raise RemoteError("Your login to the remote '%s' has run out; %s" % (remote.name, again))
        from .oidc import renew

        try:
            renewed = asyncio.run(renew(kept))
        except RemoteError:
            if kept.expires is not None and time.time() < kept.expires:
                # The provider is out of reach, and what there is is still good.
                return kept
            raise
        if renewed is None:
            raise RemoteError("Your login to the remote '%s' has ended; %s" % (remote.name, again))
        save(state_dir, remote.name, renewed)
        return renewed
