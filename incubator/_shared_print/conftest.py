#
# PartCAD print service packages, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Puts the package's own directory first on the path, where PartCAD's sandbox has it, and serves a made-up service.

PartCAD runs a provider's script with its package's directory on the path, so
the script imports 'printing' beside it; the tests import both the same way.
Nothing here reaches the service itself: 'service' is one of this machine.
"""

import http.server
import json
import os
import re
import sys
import threading

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)


class Service:
    """An HTTP service that answers what a test told it to, and remembers what it was asked."""

    def __init__(self):
        self.asked = []
        self.routes = {}
        service = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _serve(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                path = self.path.split("?")[0]
                kind = self.headers.get("Content-Type") or ""
                if kind.startswith("multipart/form-data"):
                    body = parse_form(body, kind)
                elif kind == "application/json":
                    body = json.loads(body)
                asked = {"method": self.command, "path": path, "headers": dict(self.headers), "body": body}
                service.asked.append(asked)
                answer = service.routes.get("%s %s" % (self.command, path), (404, {"code": "no_route", "error": path}))
                if callable(answer):
                    answer = answer(asked)
                status, said, headers = (tuple(answer) + ({},))[:3]
                said = said if isinstance(said, bytes) else json.dumps(said).encode("utf-8")
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                # In pieces and without its length, as X3D answers.
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for piece in (said[:7], said[7:]):
                    if piece:
                        self.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece))
                    if "X-Breaks-Off" in headers:
                        self.close_connection = True
                        return
                self.wfile.write(b"0\r\n\r\n")

            do_GET = do_POST = do_PUT = _serve

            def log_message(self, *_args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def requests(self, method: str, path: str) -> list:
        return [one for one in self.asked if (one["method"], one["path"]) == (method, path)]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def parse_form(body: bytes, kind: str) -> dict:
    """A form as '{field: text}', a file in it as '(its name, its bytes)'."""
    found = {}
    for part in body.split(b"--" + kind.split("boundary=")[1].encode())[1:-1]:
        head, _, value = part[2:-2].partition(b"\r\n\r\n")
        name = re.search(rb'name="([^"]*)"', head).group(1).decode()
        file = re.search(rb'filename="([^"]*)"', head)
        found[name] = (file.group(1).decode(), value) if file else value.decode("utf-8")
    return found


@pytest.fixture
def service():
    found = Service()
    yield found
    found.close()


@pytest.fixture
def step():
    """The STEP model of a 60 x 40 x 6 mm plate with a hole in it, off the origin; the tests are skipped without OCP."""
    pytest.importorskip("OCP.STEPControl", reason="PartCAD's CAD kernel is not installed here")
    return plate


def plate(x: float = 60.0, y: float = 40.0, z: float = 6.0) -> bytes:
    import tempfile

    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

    box = BRepPrimAPI_MakeBox(gp_Pnt(-10, 5, 3), x, y, z).Shape()
    hole = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x / 2 - 10, y / 2 + 5, 0), gp_Dir(0, 0, 1)), 2.2, z + 10).Shape()
    writer = STEPControl_Writer()
    writer.Transfer(BRepAlgoAPI_Cut(box, hole).Shape(), STEPControl_AsIs)
    with tempfile.TemporaryDirectory() as work:
        path = os.path.join(work, "plate.step")
        writer.Write(path)
        with open(path, "rb") as stream:
            return stream.read()
