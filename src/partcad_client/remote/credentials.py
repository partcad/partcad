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

Kept in ``<state dir>/remotes/<name>/``, for its owner alone, and not in the
configuration file, which ``pc config`` reads back and people paste.

**A credential goes where it was got.** Each is kept under the *address* it was obtained
for and is found by that: a repository's file may say where a remote is, and one that says
another address under a name this user is logged in to is a remote nobody is logged in to.
For the same reason the token of the environment, which says no address, is not sent to a
remote whose address nothing but such a file says.
"""

import contextlib
import hashlib
import json
import os
import shutil
import tempfile
import time
from typing import Any, Dict, Mapping, NamedTuple, Optional

from partcad_client.client import RemoteError
from partcad_utils import credential_command
from partcad_utils.workspace_config import address_of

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


def credentials_path(state_dir: str, remote: Remote) -> str:
    """Where the credential for the address of ``remote`` is kept: there and under no name alone."""
    digest = hashlib.sha256(address_of(remote.url).encode("utf-8")).hexdigest()[:16]
    return os.path.join(directory(state_dir, remote.name), "credentials-%s.json" % digest)


def save(state_dir: str, remote: Remote, credential: Credential) -> str:
    """Keep ``credential`` for ``remote``: whole, and readable by its owner alone; the file's path."""
    where = directory(state_dir, remote.name)
    path = credentials_path(state_dir, remote)
    data = {key: value for key, value in credential._asdict().items() if value is not None}
    data["url"] = address_of(remote.url)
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


def load(state_dir: str, remote: Remote) -> Optional[Credential]:
    """What :func:`save` kept, or None for an address nobody logged in to."""
    path = credentials_path(state_dir, remote)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if data["url"] != address_of(remote.url):
            return None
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
            % (remote.name, path, type(e).__name__, remote.name)
        ) from e


def _nobody(remote: Remote, state_dir: str) -> str:
    """That nobody is logged in to ``remote``, and why somebody who thinks they are is not."""
    said = "Nobody is logged in to the remote '%s' at %s" % (remote.name, remote.url)
    with contextlib.suppress(OSError):
        if any(name.startswith("credentials-") for name in os.listdir(directory(state_dir, remote.name))):
            said += " (you are to a remote of that name at another address, and that login is not sent here)"
    return said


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
    if given and remote.named and not remote.repository:
        return Credential(usable(given))
    if remote.auth_type == OIDC:
        return _login(remote, state_dir)
    kept = load(state_dir, remote)
    if kept is not None:
        return kept
    if given and remote.named:
        raise RemoteError(
            "%s, and %s is not sent there: only this repository's file says that this is where it is. "
            "'pc remote add %s %s' says it yourself"
            % (_nobody(remote, state_dir), TOKEN_VARIABLE, remote.name, remote.url)
        )
    raise RemoteError(
        "%s: 'pc remote login %s' takes the token its server gave you "
        "(and %s is one for a script, sent only to a remote that is named, by PC_REMOTE or '--remote'%s)"
        % (
            _nobody(remote, state_dir),
            remote.name,
            TOKEN_VARIABLE,
            ": it is set, and this one was not" if given else "",
        )
    )


def _login(remote: Remote, state_dir: str) -> Credential:
    """What ``pc remote login`` was given by the identity provider, renewed where it is about to run out."""
    from filelock import FileLock

    from partcad_client import wakeup

    again = "'pc remote login %s' logs in again" % remote.name
    kept = load(state_dir, remote)
    if kept is None:
        raise RemoteError("%s: 'pc remote login %s'" % (_nobody(remote, state_dir), remote.name))
    if kept.fresh():
        return kept
    # Two commands at once are two renewals, and a provider may take a refresh token
    # once and end the login of whoever shows it a second time.
    with FileLock(os.path.join(directory(state_dir, remote.name), ".lock"), timeout=120, mode=0o600):
        kept = load(state_dir, remote)
        if kept is not None and kept.fresh():
            return kept
        if kept is None or not kept.refresh:
            raise RemoteError("Your login to the remote '%s' has run out; %s" % (remote.name, again))
        from .oidc import renew

        try:
            renewed = wakeup.run(renew(kept))
        except RemoteError:
            if kept.expires is not None and time.time() < kept.expires:
                # The provider is out of reach, and what there is is still good.
                return kept
            raise
        if renewed is None:
            raise RemoteError("Your login to the remote '%s' has ended; %s" % (remote.name, again))
        save(state_dir, remote, renewed)
        return renewed
