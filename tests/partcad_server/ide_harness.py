#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""An editor's Digital Thread, as far as whoever shows it something can tell."""

import socket
import threading

from partcad_ide_client import protocol


class FakeIde:
    """The smallest server that speaks the protocol, standing in for the IDE.

    Binds an ephemeral port rather than the constant one so the suite never
    collides with a PartCAD IDE the developer actually has open.

    'capabilities' None is an IDE from before them, which says nothing and reads
    JSON frames only - and drops the connection at a binary one, as such an IDE
    does. Given CAP_OFFER it answers offers from what it holds, which is what it
    was sent; 'forget' is how many shows it answers as having let go of
    everything it was offered meanwhile.
    """

    def __init__(self, reply=True, ack=None, capabilities=None, forget=0):
        self.reply = reply
        # More to say in the acknowledgement: what an IDE answers a 'state' with.
        self.ack = ack or {}
        self.capabilities = capabilities
        self.forget = forget
        self.held = {}
        self.received = []
        # The kind of frame each message came in.
        self.kinds = []
        self.connections = 0
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind(("127.0.0.1", 0))
        self._socket.listen(4)
        # Poll rather than block: closing a listening socket does not reliably
        # wake a thread already parked in accept(), so close() would otherwise
        # have to wait out its join timeout on every test that never connects.
        self._socket.settimeout(0.05)
        self.port = self._socket.getsockname()[1]
        self._stop = threading.Event()
        # 'hang_up()': close the connection being served, from this end.
        self._hang_up = threading.Event()
        self._hung_up = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._socket.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            self.connections += 1
            with conn:
                conn.settimeout(0.05)
                try:
                    self._handle(conn)
                except OSError:
                    pass
            if self._hang_up.is_set():
                self._hang_up.clear()
                self._hung_up.set()

    def _handle(self, conn):
        while not self._stop.is_set():
            if self._hang_up.is_set():
                return
            try:
                header = self._read_exactly(conn, protocol.HEADER_LENGTH)
            except TimeoutError:
                continue
            if header is None:
                return
            kind, length = protocol.read_header(header)
            if kind != protocol.KIND_JSON and self.capabilities is None:
                # What an extension from before binary frames does with one.
                return
            # The idle poll above is only safe between frames; once a header has
            # arrived the rest of the frame is already on its way, so wait for it.
            conn.settimeout(5)
            payload = self._read_exactly(conn, length)
            conn.settimeout(0.05)
            if payload is None:
                return
            message = protocol.decode_payload(payload, kind)
            self.received.append(message)
            self.kinds.append(kind)
            if not self.reply:
                return
            ack = {"type": protocol.MSG_ACK, "id": message.get("id"), "ok": True}
            if self.capabilities is not None:
                ack[protocol.KEY_CAPABILITIES] = list(self.capabilities)
                ack.update(self._answer(message))
            ack.update(self.ack.get(message.get("type"), {}))
            conn.sendall(protocol.encode_frame(ack))

    def _answer(self, message):
        """What an IDE that accepts offers says beyond 'ok'."""
        if protocol.CAP_OFFER not in self.capabilities:
            return {}
        if message["type"] == protocol.MSG_OFFER:
            return {protocol.KEY_MISSING: [d for d in message[protocol.KEY_DIGESTS] if d not in self.held]}
        if message["type"] == protocol.MSG_GEOMETRY:
            self.held.update(message[protocol.KEY_GEOMETRY])
            return {}
        if message["type"] == protocol.MSG_SHOW:
            table = message[protocol.KEY_OBJECT].get(protocol.KEY_GEOMETRY) or {}
            if self.forget > 0:
                self.forget -= 1
                self.held.clear()
            missing = [digest for digest, payload in table.items() if payload is None and digest not in self.held]
            if missing:
                return {"ok": False, protocol.KEY_MISSING: missing}
            self.held.update({digest: payload for digest, payload in table.items() if payload is not None})
        return {}

    def shown(self):
        """The geometry of the last show as the IDE ends up with it: what came with it, or what it held."""
        show = [message for message in self.received if message["type"] == protocol.MSG_SHOW][-1]
        table = show[protocol.KEY_OBJECT].get(protocol.KEY_GEOMETRY) or {}
        return {digest: self.held[digest] if payload is None else payload for digest, payload in table.items()}

    def types(self):
        return [message["type"] for message in self.received]

    @staticmethod
    def _read_exactly(conn, length):
        chunks = []
        remaining = length
        while remaining > 0:
            chunk = conn.recv(remaining)
            if not chunk:
                return None
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def hang_up(self):
        """Close the connection being served from this end, as an IDE that restarts does.

        Between frames, and only once it is closed: the client is left holding a
        connection whose far end has gone, and nothing it writes afterwards is
        read by this server.
        """
        self._hung_up.clear()
        self._hang_up.set()
        assert self._hung_up.wait(timeout=10), "the fake IDE did not hang up"

    def close(self):
        self._stop.set()
        self._socket.close()
        self._thread.join(timeout=5)
