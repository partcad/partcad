#
# PartCAD print service packages, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the plugin of every 3D print service does around the service itself.

One copy per package, byte for byte: edit the one in PartCAD's
`incubator/_shared_print` and run its `copy.sh` (each package's tests hold its
copy to `printing.sha256`). It needs nothing but Python and, for the model, the
OCP PartCAD runs a provider with. In it:

* **the part** as PartCAD hands it over (`parts_of`, `settings_of`,
  `mesh_of`): how many, of what, printed how, and its model as a mesh lying the
  way up it was analysed;
* **the service** (`Api`): JSON and forms over HTTPS, with what went wrong said
  in the service's own words;
* **the money** (`cents`, `agreed`): in whole cents, and never more than
  somebody agreed to;
* **the quote** (`encode_quote`, `decode_quote`): everything ordering it takes,
  in its id, so that nothing about anybody is kept on disk;
* **who it goes to** (`ship_to`), and **the key** (`fingerprint`).
"""

import base64
import hashlib
import http.client
import json
import math
import os
import re
import struct
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib

# How finely a model is turned into triangles: a hundredth of a millimetre and
# a tenth of a radian, which is finer than any nozzle here draws.
MESH_TOLERANCE = 0.01
MESH_ANGLE = 0.1
# Two corners closer than this are one corner of the mesh, in millimetres.
WELD = 1e-5

ERROR = "error"
WARNING = "warning"
INFO = "info"

# What a printed part's 'toolAxis:' may be, as the way the nozzle points.
AXES = {
    "+x": (1.0, 0.0, 0.0),
    "-x": (-1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0),
    "-y": (0.0, -1.0, 0.0),
    "+z": (0.0, 0.0, 1.0),
    "-z": (0.0, 0.0, -1.0),
}


class Refused(Exception):
    """What was asked will not be done, by the service or on the user's behalf; the message says why."""


class NotLoggedIn(Refused):
    """There is no key, or the service does not take the one there is."""


class ApiError(Refused):
    """The service answered with a failure: its HTTP status, its own code for it, and its sentence."""

    def __init__(self, service: str, status: int, code: str, message: str, retry_after=None, details=None):
        self.status = status
        self.code = code
        self.retry_after = retry_after
        self.details = details or {}
        said = "%s refused: %s (%s)" % (service, message or "it did not say why", code or status)
        if status == 429 and retry_after is not None and "again" not in message:
            # For somebody who does not wait: some leave the time to the header alone.
            said += ", ask again in %d min" % max(1, math.ceil(retry_after / 60.0))
        super().__init__(said)


class Unanswered(Refused):
    """The service did not answer, or not with what it should have, so whether it did what was asked is not known."""


class Unreachable(Unanswered):
    """Nothing came back at all: the network, or the service, is down."""


class Later(Refused):
    """What was asked is not done yet, and goes on in 'after' seconds, for somebody who can wait until then."""

    def __init__(self, message: str, after: float):
        self.after = after
        super().__init__(message)


#
# Answering at once
#
# A service can take minutes to price a part, or give so many prices an hour, and PartCAD stops a
# script after three minutes. So a script does not wait for one: it does what can be done now and says
# how far that is ('status'), what it needs to go on ('state'), and when that is worth a try
# ('retryAfter'). PartCAD keeps it with the quote, and hands 'state' back the next time. This is what a
# request that says 'nonBlocking' is answered; a PartCAD from before it does not say
# so, and is waited for and told what went wrong, as ever.
#

COMPLETED = "completed"
PENDING = "pending"
CONNECTING = "connecting"
FAILED = "failed"

# How long a script goes on starting things, in seconds, before it says how far it is.
AT_ONCE = 30.0
# When somebody who is not there is tried again.
RECONNECT = 30.0
# What a gateway answers for a service that is not there now.
GATEWAY = (502, 503, 504)


def non_blocking(request: dict) -> bool:
    return request.get("nonBlocking") is True


def not_there(e) -> bool:
    """Whether what failed is that the service was not reached, rather than something it said."""
    return isinstance(e, Unreachable) or (isinstance(e, ApiError) and e.status in GATEWAY)


def wait_after(e):
    """The seconds after which what failed is worth another try, or None where waiting is no help."""
    if isinstance(e, Later):
        return e.after
    if isinstance(e, ApiError) and e.status == 429:
        # A service that does not say is asked again in a minute.
        return 60.0 if e.retry_after is None else e.retry_after
    if not_there(e):
        return getattr(e, "retry_after", None) or RECONNECT
    return None


def goes_on(request: dict, e) -> bool:
    """Whether what failed is to be gone on with later rather than given up."""
    return non_blocking(request) and wait_after(e) is not None


def resumed(request: dict, whose: str) -> dict:
    """What this script said the last time, to go on from; empty the first time, and for what another account was told."""
    known = request.get("state")
    return known if isinstance(known, dict) and known.get("k") == whose else {}


def later(request: dict, e: Refused, message: str, whose: str, **known) -> dict:
    """The answer in place of the one that is not finished; for somebody who waits for it, or where it is no help, 'e'."""
    if not goes_on(request, e):
        raise e
    return {
        "status": CONNECTING if not_there(e) else PENDING,
        "retryAfter": wait_after(e),
        "message": "%s: %s" % (message, e) if not_there(e) else message,
        "state": dict(known, k=whose),
    }


def gave_up(request: dict, e: Refused, whose: str, **known) -> dict:
    """The answer in place of the one that is not to be had, with what was found out all the same; 'e' for who waits."""
    if not non_blocking(request):
        raise e
    return {"status": FAILED, "error": str(e), "state": dict(known, k=whose)}


def answered(request: dict, ask) -> dict:
    """What 'ask()' answers, with the status it has: it is done, or says how far it is, or why it is not to be had."""
    if not non_blocking(request):
        return ask()
    try:
        return dict({"status": COMPLETED}, **ask())
    except Refused as e:
        # What was found out before it went wrong is still so, and is there for whoever tries again.
        state = request.get("state")
        if goes_on(request, e):
            status = CONNECTING if not_there(e) else PENDING
            return {"status": status, "retryAfter": wait_after(e), "message": str(e), "state": state}
        return {"status": FAILED, "error": str(e), "state": state}


#
# The part
#


def finding(severity: str, message: str) -> dict:
    return {"severity": severity, "message": message}


def label_of(name: str) -> str:
    """What a part is called, out of its whole path: '//pub/a:b;size=3' is 'b;size=3'."""
    return str(name).rsplit(":", 1)[-1] or str(name)


def count_of(part: dict) -> int:
    count = part.get("count", 1)
    if isinstance(count, bool) or int(count) != float(count) or int(count) < 1:
        raise Refused("%r is no number of parts" % (count,))
    return int(count)


def bytes_of(value) -> bytes:
    """A model as bytes: how it comes depends on the sandbox, as bytes or as base64 of them."""
    if isinstance(value, str):
        return base64.b64decode(value)
    return bytes(value or b"")


def parts_of(request: dict) -> list:
    """The parts of the cart, as '(label, part)', each of them a print with a model to print."""
    parts = (request.get("cart") or {}).get("parts") or {}
    if not parts:
        raise Refused("there is nothing in the cart")
    return [(label_of(name), part) for name, part in parts.items()]


def names_of(request: dict) -> list:
    """What PartCAD calls each of 'parts_of()', which is what it is answered their 'prices' by."""
    return list(request["cart"]["parts"])


def step_of(label: str, part: dict) -> bytes:
    if part.get("format") != "step" or not part.get("binary"):
        raise Refused("%s: no STEP model was sent" % label)
    return bytes_of(part["binary"])


def settings_of(part: dict) -> dict:
    """What the part is printed at, as numbers: PartCAD's 'fff:' settings on this service's printer."""
    making = part.get("manufacturing") or {}
    return dict((making.get("machines") or {}).get("fff") or {})


def material_of(part: dict) -> str:
    return str(part.get("material") or "")


# What a colour written as a word is to CSS, which is what PartCAD reads one as:
# a part that says 'color: red' arrives as '//builtin/color:rgba;color=FF0000FF'.
CSS = {
    "beige": "F5F5DC",
    "black": "000000",
    "blue": "0000FF",
    "brown": "A52A2A",
    "cyan": "00FFFF",
    "gray": "808080",
    "green": "008000",
    "lavender": "E6E6FA",
    "orange": "FFA500",
    "pink": "FFC0CB",
    "purple": "800080",
    "red": "FF0000",
    "silver": "C0C0C0",
    "white": "FFFFFF",
    "yellow": "FFFF00",
}
RGBA = "//builtin/color:rgba"


def package_of(request: dict) -> str:
    """The package of the plugin, by the name whoever imports it gave it: the colours it stocks are declared there."""
    return str(request.get("plugin") or "").rpartition(":")[0] or "//"


def color_slug(name: str) -> str:
    """What the package declares a colour of the service's as: 'silk-gold' for "Silk Gold"."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def color_names(stock, package: str) -> list:
    """The colours as 'caps' lists them: every reference a part's colour can arrive as, since PartCAD compares them whole."""
    names = []
    for name in stock:
        names.append("%s:%s" % (package, color_slug(name)))
        if name.lower() in CSS:
            names.append("%s;color=%sFF" % (RGBA, CSS[name.lower()]))
    return [{"name": name} for name in names]


def color_of(part: dict, stock, default: str, package: str) -> str:
    """The service's own name of the part's colour among 'stock', or 'default' for a part that names none."""
    wanted = str(part.get("color") or "").strip()
    for name in stock:
        if wanted:
            if wanted in [one["name"] for one in color_names([name], package)]:
                return name
        elif name.lower() == default.strip().lower():
            return name
    raise Refused(
        "%s is not a colour it has: it has %s, declared here as %s"
        % (
            wanted or default,
            ", ".join(stock),
            ", ".join("%s:%s" % (package, color_slug(name)) for name in stock[:2]) + "...",
        )
    )


def rotation(axis: str):
    """The quarter turn that points the nozzle's 'axis' down, as '(axis, degrees)', or None: PartCAD's own six cases."""
    named = str(axis or "-Z").strip().lower()
    if named not in AXES and "+" + named in AXES:
        named = "+" + named
    if named not in AXES:
        raise Refused("%r is no way for a nozzle to point: it is one of %s" % (axis, ", ".join(sorted(AXES))))
    x, y, z = AXES[named]
    if z < 0:
        return None
    if z > 0:
        return ((1.0, 0.0, 0.0), 180.0)
    if x:
        return ((0.0, 1.0, 0.0), 90.0 if x > 0 else -90.0)
    return ((1.0, 0.0, 0.0), -90.0 if y > 0 else 90.0)


class Mesh:
    """A model as triangles, in millimetres, standing on z = 0 with its corner at the origin."""

    def __init__(self, vertices: list, triangles: list):
        self.vertices = vertices
        self.triangles = triangles

    @property
    def size(self) -> tuple:
        return tuple(max(v[i] for v in self.vertices) for i in range(3))

    @property
    def closed(self) -> bool:
        """Whether it holds water: every edge between two triangles, that run along it in opposite directions."""
        edges = set()
        for a, b, c in self.triangles:
            for edge in ((a, b), (b, c), (c, a)):
                if edge in edges:
                    return False
                edges.add(edge)
        return all((b, a) in edges for a, b in edges)

    @property
    def volume(self) -> float:
        total = 0.0
        for a, b, c in self.triangles:
            (ax, ay, az), (bx, by, bz), (cx, cy, cz) = self.vertices[a], self.vertices[b], self.vertices[c]
            total += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
        return total / 6.0

    @property
    def footprint(self) -> float:
        """How much of it lies flat on the bed, in square millimetres."""
        total = 0.0
        for a, b, c in self.triangles:
            if all(abs(self.vertices[i][2]) < 1e-3 for i in (a, b, c)):
                (ax, ay, _), (bx, by, _), (cx, cy, _) = self.vertices[a], self.vertices[b], self.vertices[c]
                total += abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) / 2.0
        return total

    def stl(self) -> bytes:
        """The mesh as a binary STL. The same mesh is the same bytes."""
        out = [b"PartCAD".ljust(80, b" "), struct.pack("<I", len(self.triangles))]
        for triangle in self.triangles:
            a, b, c = (self.vertices[i] for i in triangle)
            ux, uy, uz = (b[i] - a[i] for i in range(3))
            vx, vy, vz = (c[i] - a[i] for i in range(3))
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            out.append(struct.pack("<12fH", nx / length, ny / length, nz / length, *a, *b, *c, 0))
        return b"".join(out)


def mesh_of(step: bytes, axis: str = None) -> Mesh:
    """The STEP model as a mesh, turned so that the nozzle comes from above, the way the part says it is printed."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    reader = STEPControl_Reader()
    handle, path = tempfile.mkstemp(suffix=".step")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(step)
        if reader.ReadFile(path) != IFSelect_RetDone:
            raise Refused("its STEP model cannot be read")
    finally:
        os.unlink(path)
    reader.TransferRoots()
    shape = reader.OneShape()
    if shape.IsNull():
        raise Refused("its STEP model holds no shape")
    turn = rotation(axis)
    if turn is not None:
        (ax, ay, az), degrees = turn
        trsf = gp_Trsf()
        trsf.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(ax, ay, az)), math.radians(degrees))
        shape = BRepBuilderAPI_Transform(shape, trsf, True).Shape()
    BRepMesh_IncrementalMesh(shape, MESH_TOLERANCE, False, MESH_ANGLE, False)

    vertices, index, triangles = [], {}, []
    faces = TopExp_Explorer(shape, TopAbs_FACE)
    while faces.More():
        face = TopoDS.Face_s(faces.Current())
        faces.Next()
        location = TopLoc_Location()
        drawn = BRep_Tool.Triangulation_s(face, location)
        if drawn is None:
            continue
        placed = location.Transformation()
        corners = []
        for i in range(1, drawn.NbNodes() + 1):
            point = drawn.Node(i).Transformed(placed)
            # Neighbouring faces share the points of the edge between them.
            key = (round(point.X() / WELD), round(point.Y() / WELD), round(point.Z() / WELD))
            if key not in index:
                index[key] = len(vertices)
                vertices.append((point.X(), point.Y(), point.Z()))
            corners.append(index[key])
        for i in range(1, drawn.NbTriangles() + 1):
            a, b, c = (corners[n - 1] for n in drawn.Triangle(i).Get())
            if len({a, b, c}) == 3:
                triangles.append((a, c, b) if face.Orientation() == TopAbs_REVERSED else (a, b, c))
    if not triangles:
        raise Refused("its STEP model has no surface to print")
    low = [min(v[i] for v in vertices) for i in range(3)]
    vertices = [tuple(round(v[i] - low[i], 6) for i in range(3)) for v in vertices]
    return Mesh(vertices, triangles)


#
# The service
#


def secure(address: str) -> bool:
    """Whether an address is an https one, or of this machine, which is where a test's service is."""
    parts = urllib.parse.urlsplit(str(address))
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1"))


# How long a script has, in seconds: PartCAD stops one it asked something after
# 180 ('plugin.query.timeout'), and nobody hears then what it was doing.
LASTS = 165.0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


class _SecureRedirect(urllib.request.HTTPRedirectHandler):
    """Where a storage sends a request on to is held to what its own address is."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not secure(newurl):
            raise Refused(
                "%s sends it on to an address that is not https" % urllib.parse.urlsplit(req.full_url).hostname
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Api:
    """A service's API: every request carries the key, and every failure is an ApiError in the service's words.

    'headers' is what carries the key. The key goes to 'base' and nowhere else:
    'put' and 'fetch', which are for the storage a service hands out signed
    addresses of, send none. It is made as the script starts, and nothing it
    asks outlasts the script's time ('left'). One that does not wait ('waits')
    says so to who is to be asked again later, instead of asking again itself.
    """

    def __init__(
        self, service: str, base: str, headers: dict, timeout: float = 60.0, sleep=time.sleep, *, waits: bool = True
    ):
        self.service = service
        self.waits = waits
        self.began = None
        self.base = base.rstrip("/")
        self.headers = headers
        self.timeout = timeout
        self.sleep = sleep
        self.until = time.time() + LASTS
        if not secure(self.base):
            raise Refused("%s is not an https address: a key is not sent to it" % self.base)
        # A redirect is answered as the failure it is here: followed, it would take the key along.
        self.opener = urllib.request.build_opener(_NoRedirect())
        self.storage = urllib.request.build_opener(_SecureRedirect())

    def left(self) -> float:
        """The seconds the script has left."""
        return self.until - time.time()

    def time_for(self, lasts: float) -> bool:
        """Whether there is time to start something that takes 'lasts' seconds, the script answering at once or not.

        The first thing there always is, once there is time for it at all, so that a
        script that is asked again gets further every time.
        """
        if self.left() < lasts:
            return False
        if self.waits:
            return True
        if self.began is None:
            self.began = time.time()
        return time.time() - self.began < AT_ONCE

    def call(self, method: str, path: str, body=None, fields=None, files=None, headers=None, query=None) -> dict:
        """The answer to one request: 'body' is sent as JSON, 'fields' and 'files' as a form.

        Asked to slow down for up to half a minute, one that waits does, and asks again.
        """
        address = self.base + path
        if query:
            address += "?" + urllib.parse.urlencode(query, doseq=True)
        sent = dict(self.headers)
        sent.update(headers or {})
        sent["Accept"] = "application/json"
        data = None
        if fields is not None or files:
            data, sent["Content-Type"] = form(fields or {}, files or {})
        elif body is not None:
            data, sent["Content-Type"] = json.dumps(body).encode("utf-8"), "application/json"
        for again in (True, True, False):
            status, answered, answer = self._send(method, address, data, sent, opener=self.opener)
            if status != 429:
                break
            wait = seconds(answered.get("Retry-After"))
            if not again or not self.waits or wait is None or wait > min(30, self.left()):
                break
            self.sleep(wait)
        try:
            said = json.loads(answer.decode("utf-8")) if answer.strip() else {}
        except ValueError:
            said = None
        if status >= 300:
            raise self._refusal(status, answered, said)
        if not isinstance(said, dict):
            raise Unanswered("%s answered %s %s with something that is not JSON" % (self.service, method, path))
        return said

    def put(self, address: str, data: bytes, headers: dict):
        """Send a file to the signed address the service gave for it, without the key."""
        if not secure(address):
            raise Refused("%s gave no https address to send the file to" % self.service)
        status, _, _ = self._send("PUT", address, data, dict(headers or {}))
        if not 200 <= status < 300:
            # One that is sent elsewhere is not there either: a file is not sent on ('urllib').
            raise ApiError(self.service, status, "", "its storage did not take the file")

    def fetch(self, address: str, limit: int) -> bytes:
        """Read a file from the signed address the service gave for it, without the key; 'limit' bytes at most."""
        if not secure(address):
            raise Refused("%s gave no https address for its file" % self.service)
        status, _, answer = self._send("GET", address, None, {}, limit + 1)
        if not 200 <= status < 300:
            raise ApiError(self.service, status, "", "its storage did not hand the file over")
        if len(answer) > limit:
            raise Refused("%s's file is over %d MB" % (self.service, limit // 1000000))
        return answer

    def _send(self, method: str, address: str, data, headers: dict, limit=None, opener=None) -> tuple:
        # No limit is None and not -1: Python 3.11 reads -1 of an answer sent in chunks with their markers in it.
        headers = dict(headers)
        headers.setdefault("User-Agent", "partcad")
        request = urllib.request.Request(address, data=data, method=method, headers=headers)
        try:
            try:
                with (opener or self.storage).open(request, timeout=max(1.0, min(self.timeout, self.left()))) as answer:
                    return answer.status, answer.headers, answer.read(limit)
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, e.headers, e.read()
        except http.client.HTTPException as e:
            # It ended in the middle, or was none: what was asked may have been done.
            raise Unanswered(
                "%s did not answer in full: %s" % (urllib.parse.urlsplit(address).hostname, str(e) or type(e).__name__)
            )
        except (urllib.error.URLError, OSError) as e:
            raise Unreachable(
                "%s did not answer: %s" % (urllib.parse.urlsplit(address).hostname, getattr(e, "reason", None) or e)
            )

    def _refusal(self, status: int, headers, said) -> Refused:
        said = said if isinstance(said, dict) else {}
        code = said.get("code") if isinstance(said.get("code"), str) else ""
        message = next((said[key] for key in ("message", "error") if isinstance(said.get(key), str)), "")
        if status == 401:
            return NotLoggedIn("%s does not take the key: %s" % (self.service, message or "it did not say why"))
        details = said.get("details") if isinstance(said.get("details"), dict) else {}
        return ApiError(self.service, status, code, message, seconds(headers.get("Retry-After")), details)


def seconds(value):
    """A 'Retry-After' in seconds, or None for one that is a date or nothing."""
    try:
        after = float(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, after) if math.isfinite(after) else None


def form(fields: dict, files: dict) -> tuple:
    """A 'multipart/form-data' body and its content type. 'files' are '{field: (file name, bytes, type)}'."""
    boundary = "partcad-" + uuid.uuid4().hex
    out = []
    for name, value in fields.items():
        if isinstance(value, bool):
            value = "true" if value else "false"
        out.append(
            ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (boundary, name, value)).encode()
        )
    for name, (file_name, data, kind) in files.items():
        head = '--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: %s\r\n\r\n'
        out.append((head % (boundary, name, file_name, kind)).encode() + data + b"\r\n")
    out.append(("--%s--\r\n" % boundary).encode())
    return b"".join(out), "multipart/form-data; boundary=" + boundary


def file_name(label: str, extension: str) -> str:
    """A name a service shows a part by, with nothing in it but what a file name anywhere may hold."""
    return (re.sub(r"[^A-Za-z0-9._-]+", "-", label).strip("-.") or "part")[:80] + "." + extension


def need(value, path: str, kind, where: str):
    """What is at the dotted 'path' of what the service answered 'where', which has to be a 'kind'."""
    for key in path.split("."):
        value = value.get(key) if isinstance(value, dict) else None
    if not isinstance(value, kind) or (isinstance(value, bool) and kind is not bool):
        raise Unanswered("%s answered without a usable '%s', so it is not relied on" % (where, path))
    return value


#
# The money
#


def cents(amount, where: str = "the price") -> int:
    """An amount of money in whole cents, from a number or its text."""
    try:
        value = float(amount) if not isinstance(amount, bool) else math.nan
    except (TypeError, ValueError):
        value = math.nan
    if not math.isfinite(value) or value < 0:
        raise Unanswered("%s is %r, which is no amount" % (where, amount))
    return int(round(value * 100))


def dollars(count: int, currency: str = "USD") -> str:
    return ("$%.2f" if currency == "USD" else currency + " %.2f") % (count / 100.0)


def flag(value, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def agreed(request: dict):
    """What somebody agreed to pay, as '(cents, currency)', or None for a dry run, which orders nothing.

    An order nobody agreed to a total of is refused: 'pc supply order' shows
    what it comes to, asks, and only then orders it.
    """
    if flag(request.get("dryRun")):
        return None
    if request.get("maxTotal") is None:
        raise Refused(
            "nothing is ordered without a total somebody agreed to pay ('maxTotal'): 'pc supply order' shows it and asks"
        )
    currency = str(request.get("currency") or "").strip().upper()
    if not currency:
        raise Refused("nothing is ordered for a total in no currency ('currency')")
    return cents(request["maxTotal"], "the total agreed to"), currency


#
# The quote
#


def encode_quote(prefix: str, record: dict) -> str:
    """A quote as the id 'pc supply order' is handed back, with everything ordering it takes inside."""
    packed = zlib.compress(json.dumps(record, separators=(",", ":"), sort_keys=True).encode("utf-8"), 9)
    return prefix + "." + base64.urlsafe_b64encode(packed).decode("ascii").rstrip("=")


def decode_quote(prefix: str, quote_id, max_age_hours: float) -> dict:
    if not isinstance(quote_id, str) or not quote_id.startswith(prefix + "."):
        raise Refused("%r is not a quote of this plugin: quote again with 'pc supply quote'" % (quote_id,))
    try:
        packed = quote_id[len(prefix) + 1 :]
        # Bounded: an id is a line somebody pastes.
        unpacking = zlib.decompressobj()
        unpacked = unpacking.decompress(base64.urlsafe_b64decode(packed + "=" * (-len(packed) % 4)), 1 << 20)
        if not unpacking.eof:
            raise ValueError("cut short")
        record = json.loads(unpacked)
        age = (time.time() - float(record["t"])) / 3600.0
    except Exception:
        raise Refused("%r is not a whole quote of this plugin: copy it again, or quote again" % (quote_id,))
    if age > max_age_hours:
        raise Refused("this quote is %d hours old, and is good for %d: quote again" % (age, max_age_hours))
    return record


def order_key(quote_id: str, line: int = 0) -> str:
    """The name of one order of a quote, the same each time it is tried: a service orders nothing twice under it."""
    return "partcad-%s-%d" % (hashlib.sha256(quote_id.encode("utf-8")).hexdigest()[:32], line)


def digest(fields: dict, data: bytes = b"") -> str:
    """What tells one request from another: its fields and its file."""
    said = json.dumps(fields, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(said + b"\0" + data).hexdigest()[:32]


def fingerprint(key: str) -> str:
    """What tells a quote's account from another's without saying the key."""
    return hashlib.sha256(("partcad:" + key).encode("utf-8")).hexdigest()[:12]


#
# Who it goes to
#


def country_of(request: dict) -> str:
    """The country the parts go to, as two letters, or '' where PartCAD was not told."""
    address = (request.get("user") or {}).get("shippingAddress") or {}
    country = address.get("countryCode") or (request.get("userInfo") or {}).get("country") or ""
    return str(country).strip().upper()


def ship_to(request: dict, required=("name", "line1", "city", "zip", "country")) -> dict:
    """The user's shipping address, out of the 'user' section of their configuration.

    Raises Refused, naming what to add and where, if a 'required' field is not there.
    """
    said = (request.get("user") or {}).get("shippingAddress") or {}

    def text(key):
        return str(said.get(key) or "").strip()

    address = {
        "name": " ".join(part for part in (text("firstName"), text("lastName")) if part) or text("company"),
        "company": text("company"),
        "line1": text("line1"),
        "line2": text("line2"),
        "city": text("city"),
        "state": text("stateCode"),
        "zip": text("zipCode"),
        "country": text("countryCode").upper(),
        "email": text("email"),
        "phone": text("phone"),
    }
    names = {"name": "firstName' and 'lastName", "state": "stateCode", "zip": "zipCode", "country": "countryCode"}
    missing = [key for key in required if not address[key]]
    if missing:
        raise Refused(
            "PartCAD does not know where to send it: add '%s' to 'shippingAddress:' in the 'user:' section of your "
            "PartCAD configuration (~/.partcad/config.yaml)" % "', '".join(names.get(key, key) for key in missing)
        )
    return address


def place(address: dict) -> str:
    """Where a parcel goes, in the few words a person checks it by."""
    return ", ".join(address[key] for key in ("city", "state", "zip", "country") if address.get(key))
