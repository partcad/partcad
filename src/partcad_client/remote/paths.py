#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The workspace's directory here and the one on the server, each named as the other on the way.

A client names the workspace by its absolute path on its own machine, and the
server's copy of it is somewhere else (section 10.3 of ``docs/design/server.md``).
No list of which parameter is a path is kept: a string that begins with the
absolute path of this workspace's root is a path into it.

* **To the server**, a string that *is* the local root, or begins with it and a
  separator -- as a path or as a ``file://`` URL -- has it replaced. Never inside a
  text: what somebody writes in a comment is theirs.
* **To the client**, the server's root is replaced wherever it is in a string, so that
  a message naming ``/var/lib/partcad/workspaces/robot/arm.py`` names the user's own
  file.

A path outside the workspace maps to nothing, goes as it is, and is refused by the
server. Attachments are never looked into.

And two things of a request stay at home. ``userConfig`` is this machine's whole
configuration, the credentials of its git hosts and caches among it; a server takes
only what the request is about (``server_policy.OF_A_CLIENT``), so only that is
sent. The telemetry summary is for a daemon of this machine to compare with its own.
"""

import json
import re
from typing import Any, Iterator, List, Optional, Sequence, Tuple
from urllib.parse import quote, unquote

from partcad_utils.frame_stream import END, MAX_HEADER, FrameError, parse_header
from partcad_utils.server_policy import OF_A_CLIENT

_FILE = "file://"
_DRIVE = re.compile(r"/?[A-Za-z]:(?=[\\/]|$)")
# What a file's name does not have in the middle of a message.
_REST = r"""(?:/[^\s"'<>|*?:,;()\[\]{}]*)?"""


def _is_windows(root: str) -> bool:
    return _DRIVE.match(root) is not None or root.startswith("\\\\")


class PathMap:
    """Maps between ``roots``, the spellings of the workspace's root here, and ``server_root``, its root there.

    The first of ``roots`` is what the server's is shown as. Whether this is a
    Windows path is read off it rather than off this process, so that both can be
    tried anywhere.
    """

    def __init__(self, roots: Sequence[str], server_root: str):
        self._windows = _is_windows(roots[0])
        self._roots = [root.rstrip("/\\") for root in dict.fromkeys(roots) if root.rstrip("/\\")]
        self._server = server_root.rstrip("/")
        self.local = self._roots[0] if self._roots else roots[0]
        # Nothing to do where the two are one, as on a server of this very machine.
        self.identity = not self._server or not self._roots or self._roots == [self._server]
        if not self.identity:
            url = _FILE + quote(self._server)
            # The root, not the beginning of a longer name, and not the end of a
            # longer path.
            end = r"(?![\w-]|\.\w)"
            self._in_text = re.compile(
                r"(?P<url>%s%s)(?P<url_rest>%s)|(?<![\w./\\-])%s%s(?P<rest>%s)"
                % (re.escape(url), end, _REST, re.escape(self._server), end, _REST)
            )
            # A string that is one path, spaces and all.
            self._whole = re.compile(r"""%s(?P<rest>(?:/[^\n"<>|*?:]*)?)""" % re.escape(self._server))

    def may_be_in(self, body: bytes) -> bool:
        """Whether the server's root can be in the JSON ``body`` at all: a quick no, so that a big one is not read.

        Where the root is plain, it is in the text as it is; one that JSON or a URL
        would spell another way is looked for by reading.
        """
        plain = quote(self._server) == self._server
        return not plain or self._server.encode("ascii") in body

    # ---- to the server

    def to_server(self, value: Any) -> Any:
        """``value`` with every path into the workspace here named as the server's."""
        if self.identity:
            return value
        if isinstance(value, str):
            return self._string_to_server(value)
        if isinstance(value, dict):
            return {key: self.to_server(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.to_server(item) for item in value]
        return value

    def _string_to_server(self, text: str) -> str:
        if text[: len(_FILE)].lower() == _FILE:
            path = unquote(text[len(_FILE) :])
            if path.lower().startswith("localhost/"):
                path = path[len("localhost") :]
            if self._windows and _DRIVE.match(path) and path.startswith("/"):
                # 'file:///C:/x' is 'C:/x'.
                path = path[1:]
            mapped = self._path_to_server(path)
            return text if mapped is None else _FILE + quote(mapped)
        mapped = self._path_to_server(text)
        return text if mapped is None else mapped

    def _path_to_server(self, path: str) -> Optional[str]:
        for root in self._roots:
            head, rest = path[: len(root)], path[len(root) :]
            if self._windows:
                same = head.replace("/", "\\").lower() == root.replace("/", "\\").lower()
            else:
                same = head == root
            if same and (not rest or rest[0] == "/" or (self._windows and rest[0] == "\\")):
                return self._server + (rest.replace("\\", "/") if self._windows else rest)
        return None

    # ---- to the client

    def to_local(self, value: Any) -> Any:
        """``value`` with the server's root, wherever a string has it, named as the one here."""
        if self.identity:
            return value
        if isinstance(value, str):
            return self._string_to_local(value)
        if isinstance(value, dict):
            return {key: self.to_local(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.to_local(item) for item in value]
        return value

    def _here(self, rest: str) -> str:
        return self.local + (rest.replace("/", "\\") if self._windows else rest)

    def _string_to_local(self, text: str) -> str:
        if self._server not in text and quote(self._server) not in text:
            return text
        whole = self._whole.fullmatch(text)
        if whole is not None:
            return self._here(whole.group("rest"))

        def replace(found) -> str:
            if found.group("url") is None:
                return self._here(found.group("rest"))
            local = self.local.replace("\\", "/") if self._windows else self.local
            return (
                _FILE
                + ("/" if self._windows and not local.startswith("/") else "")
                + quote(local, safe="/:")
                + (found.group("url_rest"))
            )

        return self._in_text.sub(replace, text)


def at_home(params: Any) -> Any:
    """``params`` without what is this machine's alone: see the module's docstring."""
    if not isinstance(params, dict) or not ("userConfig" in params or "telemetry" in params):
        return params
    kept = {key: value for key, value in params.items() if key != "telemetry"}
    config = kept.get("userConfig")
    if isinstance(config, dict):
        kept["userConfig"] = {key: config[key] for key in OF_A_CLIENT if key in config}
    return kept


class MappedFrames:
    """Passes a stream of frames on with ``rewrite`` applied to each one's body, and its attachments as they are."""

    def __init__(self, rewrite):
        self._rewrite = rewrite
        self._buffer = bytearray()
        self._left = 0

    def feed(self, data: bytes) -> Iterator[bytes]:
        """The bytes to pass on for ``data``: each frame once its body is whole, and its attachments as they come."""
        self._buffer += data
        while self._buffer:
            if self._left:
                taken = bytes(self._buffer[: self._left])
                del self._buffer[: len(taken)]
                self._left -= len(taken)
                yield taken
                continue
            end = self._buffer.find(END, 0, MAX_HEADER + len(END))
            if end < 0:
                if len(self._buffer) > MAX_HEADER:
                    raise FrameError("a message's header does not end")
                return
            head = bytes(self._buffer[:end])
            header = parse_header(head)
            whole = end + len(END) + header.body
            if len(self._buffer) < whole:
                return
            body = bytes(self._buffer[end + len(END) : whole])
            del self._buffer[:whole]
            self._left = header.segments
            yield with_body(head, body, self._rewrite(body))


class WholeFrames:
    """Cuts what a client writes into its messages: each with its attachments, and its body besides."""

    def __init__(self):
        self._buffer = bytearray()

    def feed(self, data: bytes) -> Iterator[Tuple[bytes, bytes]]:
        self._buffer += data
        while True:
            end = self._buffer.find(END, 0, MAX_HEADER + len(END))
            if end < 0:
                if len(self._buffer) > MAX_HEADER:
                    raise FrameError("a message's header does not end")
                return
            header = parse_header(bytes(self._buffer[:end]))
            begins = end + len(END)
            if len(self._buffer) < begins + header.total:
                return
            frame = bytes(self._buffer[: begins + header.total])
            del self._buffer[: len(frame)]
            yield frame, frame[begins : begins + header.body]


def with_body(head: bytes, before: bytes, body: bytes) -> bytes:
    """A frame's header and its body, which was ``before`` and is now ``body``."""
    if body is before or body == before:
        return head + END + before
    lines: List[bytes] = [
        b"Content-Length: %d" % len(body) if line.lower().startswith(b"content-length:") else line
        for line in head.split(b"\r\n")
    ]
    return b"\r\n".join(lines) + END + body


def _dumps(message: Any) -> bytes:
    try:
        return json.dumps(message, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        # A lone surrogate, escaped as 'framing.encode_message' escapes one.
        return json.dumps(message).encode("ascii")


def request_rewriter(paths: PathMap, asking=None):
    """What a request's body becomes on its way to the server; ``asking`` adds what this end wants of it."""

    def rewrite(body: bytes) -> bytes:
        message = said = json.loads(body)
        if asking is not None:
            message = asking(message)
        if isinstance(message, dict) and "params" in message:
            # What names an attachment ('{"$attachment": 0}') is data here like the
            # rest, and stays what it says.
            message = {**message, "params": paths.to_server(at_home(message["params"]))}
        return body if message == said else _dumps(message)

    return rewrite


def answer_rewriter(paths: PathMap):
    """What an answer's, or an event's, body becomes on its way back."""

    def rewrite(body: bytes) -> bytes:
        if paths.identity or not paths.may_be_in(body):
            return body
        message = json.loads(body)
        mapped = paths.to_local(message)
        return body if mapped == message else _dumps(mapped)

    return rewrite
