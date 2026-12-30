#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a client is told when a message could not be sent: why, and not only that (`partcad_client.remote.line`)."""

import asyncio
import json

import pytest

from partcad_client.remote.line import Line
from partcad_utils.framing import encode_message


class Gone:
    """A tunnel whose other end went before anything was written: an `ssh` that could not connect."""

    root = "/srv/robot"
    runs_out = False
    why_closed = "ssh could not connect, and says why above"

    def __init__(self):
        self.noticed = asyncio.Event()

    async def send(self, data):
        # The writer notices first: the reader is told a moment later.
        asyncio.get_running_loop().call_later(0.2, self.noticed.set)
        raise ConnectionResetError("Connection lost")

    async def receive(self):
        await self.noticed.wait()
        return None

    async def close(self):
        pass


def test_a_message_that_could_not_be_sent_is_refused_once_it_is_known_why():
    """The writer and the reader of a tunnel find out that it is gone in either order, and the client reads one reason."""

    async def run():
        said = []

        async def opened(stranger):
            return Gone()

        async def ready():
            return None

        line = Line("farm", "/home/ana/robot", opened, lambda piece: None, ready, said.append)
        await line.connect()
        message = {"jsonrpc": "2.0", "id": 1, "method": "context.create", "params": {}}
        with pytest.raises(OSError):
            await line.send(b"".join(encode_message(message)), json.loads(json.dumps(message)))
        # Not later: whoever catches that asks why at once ('link.RemoteClient').
        assert said == [Gone.why_closed] and line.ended

    asyncio.run(run())
