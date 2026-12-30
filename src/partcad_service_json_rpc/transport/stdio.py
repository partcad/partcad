#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Framed, bidirectional JSON-RPC over stdin/stdout.

This is the default transport. The extension talks to it with
``vscode-jsonrpc`` using the same ``Content-Length`` framing the Language Server
Protocol uses. Server-to-client notifications (the event stream) share the
output stream with responses, guarded by a lock so the log-streaming thread and
the dispatch loop never interleave a frame.

Requests are read on the calling thread and served on others, those about one
context one at a time and in order (``dispatch.Dispatch``), as the socket daemon serves them: the
reader goes on reading while a request runs, which is how a ``$/cancelRequest``
reaches it (see ``core.cancellation``). Writing stays on whichever thread has
something to write: this channel has one client, and a client that does not
read its own answers delays nobody else.
"""

import os
import sys
import threading
import typing
from typing import BinaryIO, Mapping

from partcad_utils.framing import AttachmentError, encode_message, piece_chunks, read_message

from ..rpc.dispatcher import Dispatcher, Handler
from .connection import Connection
from .dispatch import Dispatch

if typing.TYPE_CHECKING:
    from ..core.session import Session


def serve(read_stream: BinaryIO, write_stream: BinaryIO, session: "Session", registry: Mapping[str, Handler]) -> None:
    """Serve JSON-RPC over the given binary streams until end of input."""
    lock = threading.Lock()

    def write(message):
        # Encoded outside the guard below: an answer JSON cannot carry raises,
        # and 'Dispatch._answer' answers the request with that instead. Only a
        # write to a client that has gone is nobody's to hear about - and a
        # ValueError is both a closed stream and a circular answer.
        pieces = encode_message(message, client.peer.attachments)
        try:
            with lock:
                # A file in it is read a chunk at a time as it is written
                # ('framing.FileAttachment').
                for piece in pieces:
                    for chunk in piece_chunks(piece):
                        write_stream.write(chunk)
                write_stream.flush()
        except AttachmentError as e:
            # Found short after its frame had begun: nothing after it could be
            # read, so the stream is ended, as a socket's connection is dropped.
            sys.stderr.write("partcad-json-rpc: an answer could not be written whole (%s); closing\n" % e)
            try:
                write_stream.close()
            except (OSError, ValueError):
                pass
        except (OSError, ValueError):
            # The client has closed its end: nobody is left to answer.
            pass

    dispatch = Dispatch(Dispatcher(registry), session)
    # The one connection there is here, and the same as a socket's in all it may
    # say of itself: `partcad.serviceChannel: stdio` is a transport choice and not
    # also a change in what the terminal looks like.
    client = Connection(session, dispatch, write)
    # This channel has one client for its life, so what is of no request is its
    # to hear as well.
    session.emitter.set_sink(client.sink)
    try:
        while True:
            request = read_message(read_stream, client.peer)
            if request is None:
                break
            client.take(request)
    finally:
        # Everything that was asked is answered before this returns, as it was
        # when each request was answered before the next was read: the end of
        # the input is the client done *sending*, and it may still be reading.
        client.requests.wait_idle()
        dispatch.stop()
        client.close()


def serve_stdio(session: "Session", registry: Mapping[str, Handler]) -> None:
    """Serve over the process's real stdin/stdout (binary buffers)."""
    serve(_private_input(), sys.stdout.buffer, session, registry)


def _private_input() -> BinaryIO:
    """The requests' stream: standard input, moved off fd 0, which becomes the null device.

    The reader waits on it while a request runs, and the request starts
    processes -- git, a sandbox's wrappers -- that inherit standard input
    unless told otherwise. On Windows that is the same pipe, and a synchronous
    read pending on a pipe holds up whatever else touches it: the child sat
    waiting on its own standard input for as long as this one waited for the
    client's next request, which was forever (every `pc qual test` over this
    channel). Anywhere, a child reading it would take the client's requests.
    Moved to a descriptor no child inherits, it is this reader's alone, as the
    detached daemon's is (`daemon._serve_detached`).
    """
    fd = os.dup(sys.stdin.fileno())
    with open(os.devnull, "rb") as devnull:
        os.dup2(devnull.fileno(), sys.stdin.fileno())
    return open(fd, "rb")
