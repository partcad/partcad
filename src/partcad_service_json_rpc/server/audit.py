#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The audit log: one JSON object per line, for each connection and each call (section 9.4 of ``docs/design/server.md``).

**Never a parameter and never a credential.** A parameter can be a design, and
whoever collects a deployment's logs is not everybody who may see one. So nothing
here is handed a request: a caller says which of :data:`FIELDS` it knows, and any
other name is an error of the program's rather than a line with it in.
"""

import datetime
import json
import os
import sys
from typing import Any, Optional, TextIO

FIELDS = (
    "event",
    "node",
    "principal",
    "name",
    "auth",
    "source",
    "workspace",
    "method",
    "id",
    "outcome",
    "code",
    "ms",
)

CONNECT = "connect"
DISCONNECT = "disconnect"
CALL = "call"
DENY = "deny"
AUTH_FAILURE = "auth_failure"

OK = "ok"
ERROR = "error"
CANCELLED = "cancelled"
# A notification: it was passed on, and nothing says what came of it.
SENT = "sent"


def _short(value: Any) -> Any:
    """A name a client made up, as a log holds it: a method or an id can be any text at all."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text = value if isinstance(value, str) else type(value).__name__
    return text if len(text) <= 128 else text[:128] + "..."


class AuditLog:
    """Writes to standard output, or appends to a file only its owner can read."""

    def __init__(self, to: str = "stdout", stream: Optional[TextIO] = None, node: Optional[str] = None):
        """``node`` is which server this is, in every line: where the logs of several are collected, it is what tells them apart."""
        self.node = node
        self._path = None if to == "stdout" or stream is not None else to
        self._stream = stream
        self.reopen()

    def reopen(self) -> None:
        """Open the file again: what a log rotated from under a server needs."""
        if self._path is None:
            return
        fd = os.open(self._path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        old, self._stream = self._stream, open(fd, "w", encoding="utf-8")
        if old is not None:
            old.close()

    def write(self, event: str, **fields: Any) -> None:
        unknown = set(fields) - set(FIELDS)
        if unknown:
            raise TypeError("The audit log records no %s" % ", ".join(sorted(unknown)))
        now = datetime.datetime.now(datetime.timezone.utc)
        record = {"time": now.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (now.microsecond // 1000), "event": event}
        fields.setdefault("node", self.node)
        record.update({key: _short(fields[key]) for key in FIELDS if fields.get(key) is not None})
        stream = self._stream if self._stream is not None else sys.stdout
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        stream.flush()

    def close(self) -> None:
        if self._path is not None and self._stream is not None:
            self._stream.close()
            self._stream = None
