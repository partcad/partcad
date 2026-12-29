#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The Windows named-pipe rendezvous: its name, and probing what answers on it.

The counterpart of the AF_UNIX half of :mod:`partcad_utils.workspace`, and here
for the same reason: the daemon serves the pipe these functions name, and clients
look for it under the same name, so the name is computed in one place. Serving
the pipe is `partcad_service_json_rpc.win_pipe`; stopping and enumerating is
`partcad_client.daemon`.

NOTE: Windows-only. It is not exercised in the Linux dev container / CI;
Windows-specific APIs are reached only inside functions so the module still
byte-compiles (and imports) on POSIX.
"""

import asyncio
import hashlib
import os

from . import framing
from .workspace import LIVENESS_METHOD, user_component, workspace_hash

_HEADER_SEP = b"\r\n\r\n"
STOP_METHOD = "daemon.stop"

PIPE_PREFIX = r"\\.\pipe"
PIPE_BASENAME_PREFIX = "partcad-"


def owner_hash(state_dir: str) -> str:
    """Whose daemons a pipe's name says it is among: this user's, in ``state_dir``.

    Pipes have one namespace for the whole machine, so the name carries what
    the directory carries on POSIX (`partcad_utils.workspace`): two users, or
    two state directories, never share a pipe for the same workspace.
    """
    owner = "%s\0%s" % (user_component(), os.path.normcase(os.path.normpath(state_dir)))
    return hashlib.sha256(owner.encode("utf-8")).hexdigest()[:16]


def pipe_basename_prefix(state_dir: str) -> str:
    """What the name of every pipe of this user's daemons in ``state_dir`` starts with."""
    return "%s%s-" % (PIPE_BASENAME_PREFIX, owner_hash(state_dir))


def pipe_name(root_path: str, state_dir: str) -> str:
    return "%s\\%s%s" % (PIPE_PREFIX, pipe_basename_prefix(state_dir), workspace_hash(root_path))


def is_legacy_pipe_basename(name: str) -> bool:
    """A pipe named by a release from before the state directory was part of the name."""
    suffix = name[len(PIPE_BASENAME_PREFIX) :]
    return name.startswith(PIPE_BASENAME_PREFIX) and len(suffix) == 16 and all(c in "0123456789abcdef" for c in suffix)


def is_pipe_alive(name: str, timeout: float = 1.0) -> bool:
    """True if a daemon answers rpc.discover on the named pipe."""
    reply = pipe_request(name, LIVENESS_METHOD, timeout)
    return isinstance(reply, dict) and reply.get("id") == 0 and "result" in reply


def pipe_request(name: str, method: str, timeout: float, params=None):
    """Send one request over the named pipe and return the reply (None on error)."""
    try:
        return asyncio.run(_pipe_roundtrip(name, method, timeout, params))
    except Exception:  # pylint: disable=broad-except
        return None


async def _pipe_roundtrip(name: str, method: str, timeout: float, params=None):  # pragma: no cover - Windows only
    loop = asyncio.get_event_loop()
    transport = None
    try:
        # ProactorEventLoop.create_pipe_connection connects to a named pipe.
        reader = asyncio.StreamReader()
        protocol = asyncio.StreamReaderProtocol(reader)
        transport, _ = await asyncio.wait_for(
            loop.create_pipe_connection(lambda: protocol, name),  # pyright: ignore[reportAttributeAccessIssue]
            timeout=timeout,
        )
        writer = asyncio.StreamWriter(transport, protocol, reader, loop)
        write_frame(writer, {"jsonrpc": "2.0", "id": 0, "method": method, "params": params or {}})
        await writer.drain()
        return await asyncio.wait_for(read_frame(reader), timeout=timeout)
    finally:
        if transport is not None:
            transport.close()


def write_frame(writer, message, attachments: bool = False) -> None:
    """One message on an asyncio stream, framed as ``partcad_utils.framing`` frames it.

    ``attachments`` as there: only for a peer that said it reads them.
    """
    for piece in framing.encode_message(message, attachments):
        for chunk in framing.piece_chunks(piece):
            writer.write(chunk)


async def read_frame(reader, peer=None):
    """One message from an asyncio stream, or None at its end.

    ``peer`` is told what the sender said it reads (``framing.Peer``).
    """
    try:
        raw = await reader.readuntil(_HEADER_SEP)
    except asyncio.IncompleteReadError:
        return None
    headers = framing.parse_headers(raw)
    framing.observe(headers, peer)
    length = int(headers.get("content-length", 0))
    try:
        body = await reader.readexactly(length)
        segments = [await reader.readexactly(size) for size in framing.attachment_lengths(headers)]
    except asyncio.IncompleteReadError:
        return None
    return framing.decode_body(body, segments)
