#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a server says of itself and of its caller: ``pc remote status``, and the check ``pc remote login`` makes."""

import asyncio
import io
from typing import Any, List, NamedTuple, Optional, Tuple

from partcad_client import wakeup
from partcad_client.client import RemoteError
from partcad_utils.cache_place import Place
from partcad_utils.framing import encode_message, read_message

from .config import Remote
from .credentials import Credential
from .tunnel import CONNECT_SECONDS, NotLoggedIn, SshTunnel, WebSocketTunnel


def _version() -> str:
    from partcad_client import __version__

    return __version__


# A method, and what it is asked with.
Call = Tuple[str, dict]


async def _ask(tunnel, remote: Remote, calls: List[Call], seconds: Optional[float] = CONNECT_SECONDS) -> List[Any]:
    """The result of each of ``calls``, asked one after another over ``tunnel``."""
    received = b""
    results = []
    for number, (method, params) in enumerate(calls, 1):
        request = {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
        await tunnel.send(b"".join(encode_message(request)))
        while True:
            stream = io.BytesIO(received)
            message = read_message(stream)
            if message is None:
                data = await asyncio.wait_for(tunnel.receive(), seconds)
                if data is None:
                    raise RemoteError(
                        "The remote '%s' (%s) went away before it answered: %s"
                        % (remote.name, remote.url, tunnel.why_closed)
                    )
                received += data
                continue
            received = received[stream.tell() :]
            if message.get("id") == number:
                if "error" in message:
                    raise RemoteError("The remote '%s' answered: %s" % (remote.name, message["error"].get("message")))
                results.append(message.get("result"))
                break
    return results


async def _with(
    remote: Remote,
    state_dir: str,
    calls: List[Call],
    credential: Optional[Credential] = None,
    seconds: Optional[float] = CONNECT_SECONDS,
) -> Tuple[Any, Any]:
    if remote.address.scheme == "ssh":
        tunnel: Any = await SshTunnel.open(remote)
    else:
        tunnel = await WebSocketTunnel.open(remote, state_dir, None, credential)
    try:
        return tunnel.version, await _ask(tunnel, remote, calls, seconds)
    finally:
        await tunnel.close()


def whoami(remote: Remote, credential: Credential) -> dict:
    """The principal ``credential`` is to the server of ``remote``; :class:`RemoteError` where it is none."""
    try:
        _, (info,) = wakeup.run(_with(remote, "", [("server.info", {})], credential))
    except NotLoggedIn as e:
        raise RemoteError(
            "The server of the remote '%s' (%s) does not take this credential, and it was not kept"
            % (remote.name, remote.url)
        ) from e
    return info["principal"]


def ask(remote: Remote, state_dir: str, method: str, params: dict) -> Any:
    """What the server of ``remote`` answers one of its own methods, however long it takes: a sync is a transfer."""
    _, (result,) = wakeup.run(_with(remote, state_dir, [(method, params)], seconds=None))
    return result


def older(one: Optional[str], other: str) -> bool:
    """Whether the release ``one`` is before ``other``; not for what is no release."""
    from packaging.version import InvalidVersion, Version

    try:
        return one is not None and Version(one) < Version(other)
    except InvalidVersion:
        return False


class Use(NamedTuple):
    """How the workspace the question is asked in uses the remote it is asked of."""

    root: str
    # The file that says so: "the repository's .partcad/config.yaml", or None where the command named it.
    says: Optional[str]
    # 'remoteCacheOnly': this machine serves the workspace.
    cache_only: bool
    # What its settings say the server's cache is, None where they say nothing.
    told: Optional[Place]
    # The bucket this machine reads for it.
    reads: Optional[Place]


def _report_cache(remote: Remote, info: dict, use: Optional[Use], lines: List[str], warnings):
    """Where the server's cache is, and whether the workspace that uses this remote reads it."""
    from .cache import told

    try:
        cache = told(remote, info)
    except RemoteError as e:
        warnings.append(str(e))
        return
    read = use is not None and cache is not None and use.reads is not None and use.reads.where == cache.where
    if cache is not None:
        lines.append("cache:      %s%s" % (cache.url, " <- read by this workspace" if read else ""))
    if use is None or read:
        return
    if use.told is not None and (cache is None or use.told.where != cache.where):
        # 'pc remote use' wrote it, and the server has moved since; or somebody by hand.
        warnings.append(
            "this workspace is told that the server's cache is %s, and it is %s: 'pc remote use %s' asks again"
            % (use.told.url, "another" if cache is not None else "none", remote.name)
        )
    elif cache is not None and use.told is None:
        lines.append("            not read by this workspace: 'pc remote use %s' has it read" % remote.name)
    elif cache is not None:
        lines.append("            not read by this workspace, as its settings say")


def report(remote: Remote, state_dir: str, use: Optional[Use] = None):
    """What ``pc remote status`` prints: lines, and warnings. ``use`` is of the workspace it is asked in, where that uses it."""
    warnings: List[str] = []
    lines = ["remote:     %s" % remote.name, "url:        %s" % remote.url]
    if remote.address.scheme == "ssh":
        _, (answer,) = wakeup.run(_with(remote, state_dir, [("version", {})]))
        version = answer.get("partcad") if isinstance(answer, dict) else None
        lines += ["workspace:  %s" % remote.address.path, "serves:     by 'ssh', with no server there"]
    else:
        version, (info, listed) = wakeup.run(
            _with(remote, state_dir, [("server.info", {}), ("server.workspace.list", {})])
        )
        lines += ["logged in:  as %s (%s)" % (info["principal"]["id"], info["principal"]["auth"])]
        if info.get("node"):
            lines.append("machine:    %s" % info["node"])
        spoken = info["protocol"]
        lines += ["protocol:   %s to %s" % (spoken["minimum"], spoken["maximum"])]
        for entry in listed["workspaces"]:
            mark = " <- this remote" if entry["name"] == remote.workspace else ""
            state = entry["state"]
            if entry.get("commit"):
                # Of the machine that answered: another may be there a little later.
                state += " at %s" % entry["commit"][:12]
            if entry.get("readOnly"):
                state += ", read-only"
            lines.append("workspace:  %s (%s, you are its %s)%s" % (entry["name"], state, entry["role"], mark))
        if not listed["workspaces"]:
            lines.append("workspace:  none for you")
        _report_cache(remote, info, use, lines, warnings)
    own = _version()
    lines += ["version:    %s there, %s here" % (version or "unknown", own)]
    if older(version, own):
        warnings.append(
            "the server's PartCAD is older than this one: a command it does not know yet is answered 'Method not found'"
        )
    names = [] if remote.address.scheme == "ssh" else [entry["name"] for entry in listed["workspaces"]]
    if remote.address.scheme != "ssh" and remote.workspace is not None and remote.workspace not in names:
        warnings.append("the server has no workspace '%s' for you" % remote.workspace)
    if use is not None:
        lines.append(
            "serves:     %s" % use.root
            if not use.cache_only
            else "serves:     nothing here: this machine serves %s, and reads the cache" % use.root
        )
        if use.says is not None:
            lines.append("            %s says so" % use.says)
    return lines, warnings
