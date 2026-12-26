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
import json
import os
import shutil
import tempfile
import time
from typing import Any, Dict, Mapping, NamedTuple, Optional

from partcad_client.client import RemoteError
from partcad_utils import credential_command

from .config import COMMAND, MTLS, NAME, NONE, OIDC, Remote

TOKEN_VARIABLE = "PC_REMOTE_TOKEN"

# How long before a credential expires another is had.
FRESH_SECONDS = 60.0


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
    try:
        return credential_command.usable(token)
    except credential_command.CredentialError as e:
        raise RemoteError(str(e)) from e


def from_command(remote: Remote) -> Credential:
    """What the command of ``remote`` prints: a token, or JSON with ``token`` and ``expiry``."""
    try:
        return Credential(*credential_command.ask(remote.auth["command"], "the remote '%s'" % remote.name))
    except credential_command.CredentialError as e:
        raise RemoteError(str(e)) from e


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
