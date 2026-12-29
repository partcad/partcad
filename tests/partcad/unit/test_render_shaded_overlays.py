#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a shaded picture draws over the object: the ports, the interfaces and the callouts asked for.

The review of T, U1: a shaded PNG with '--with-ports' was byte for byte the
one without, while the log said the ports were drawn. They are drawn now - the
overlays a projection draws, projected with the picture's own camera - and
this looks at the pixels: the port's frame colour where the port is, and
nowhere on a picture that asked for none.
"""

import io
import os
import sys

import numpy as np
import pytest
from PIL import Image

import partcad as pc
from partcad import output

RENDER_DIR = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
WRAPPERS_DIR = os.path.join(os.path.dirname(pc.__file__), "wrappers")
for directory in (WRAPPERS_DIR, RENDER_DIR):
    if directory not in sys.path:
        sys.path.append(directory)

import raster_scene  # noqa: E402
import render_png  # noqa: E402
import render_raster  # noqa: E402
import render_svg  # noqa: E402

pytestmark = pytest.mark.cad

# A port on the middle of the top of a 40 x 20 x 10 mm box, facing up.
PORTS = [
    {
        "port": "mount",
        "interface": "//pkg:flange",
        "interface_label": "flange",
        "instance": None,
        "owner": None,
        "location": [[0, 0, 5], [0, 0, 1], 0],
    }
]


def _box():
    import build123d as b3d

    return b3d.Box(40, 20, 10).wrapped


def _request(**asked):
    return {
        "wrapped": _box(),
        "style": "shaded",
        "size": "400x300",
        "credit": False,
        "viewport_origin": [1, -1.5, 1.2],
        "ports": PORTS,
        **asked,
    }


def _picture(tmp_path, request, name):
    path = tmp_path / ("%s.png" % name)
    answer = render_png.process(str(path), request)
    assert answer["success"], answer
    return np.asarray(Image.open(io.BytesIO(path.read_bytes())).convert("RGB")).astype(int)


def _near(pixels, colour, tolerance=40):
    return np.abs(pixels - np.array(colour)).sum(axis=-1) < tolerance


def _where(request, point):
    """Where 'point' of the object's frame is on the picture 'request' draws: its own camera, as it frames it."""
    shaded = render_raster.Shaded(request, 400, 300).build([])
    render_raster.shaded_overlays(shaded, request, [])
    basis, eye = shaded.camera.turned(raster_scene.rotation(shaded.turn))
    flat = np.asarray([point], dtype=np.float64) - np.asarray(shaded.scene.center)
    x, y, _depth = raster_scene._project(flat, basis, eye, shaded.width, shaded.height, shaded.camera)
    return int(round(float(x[0]))), int(round(float(y[0])))


def test_a_shaded_picture_draws_a_port_s_frame_where_the_port_is(tmp_path):
    # Its name left off, so that nothing beside the object makes the picture
    # frame it differently: the two pictures are looked at alike.
    marked = _request(with_ports=True, **{render_svg.PORT_NAMES_KEY: False})
    plain = _request()
    with_port = _picture(tmp_path, marked, "marked")
    without = _picture(tmp_path, plain, "plain")
    x, y = _where(marked, (0, 0, 5))
    assert _where(plain, (0, 0, 5)) == (x, y)
    # On the box, where the port is, in the box's colour - and the port's frame drawn over it there.
    assert not _near(without[y, x], (255, 255, 255)) and not _near(without[y, x], render_svg.PORTS_COLOR)
    around = with_port[y - 2 : y + 3, x - 2 : x + 3]
    assert _near(around, render_svg.PORTS_COLOR).any(), around
    # Its arrow points up the picture from there: the port faces +Z.
    above = with_port[max(0, y - 40) : y, x - 3 : x + 4]
    assert _near(above, render_svg.PORTS_COLOR).sum() > 10
    # And nothing of the port's colour on the picture that asked for none.
    assert not _near(without, render_svg.PORTS_COLOR).any()


def test_a_shaded_picture_frames_the_names_it_draws_and_draws_the_interfaces(tmp_path):
    named = _picture(tmp_path, _request(with_ports=True, with_interfaces=True), "named")
    # Every port and interface name inside the picture: nothing of either colour on its edge.
    for colour in (render_svg.PORTS_COLOR, render_svg.INTERFACES_COLOR):
        drawn = _near(named, colour)
        assert drawn.any()
        assert not (drawn[0, :].any() or drawn[-1, :].any() or drawn[:, 0].any() or drawn[:, -1].any())


def test_an_overlay_that_cannot_be_laid_out_is_said_and_the_picture_is_still_drawn(tmp_path, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("no layout")

    monkeypatch.setattr(render_svg, "_overlay_edges", broken)
    path = tmp_path / "broken.png"
    answer = render_png.process(str(path), _request(with_ports=True))
    assert answer["success"], answer
    assert any("could not be drawn on the shaded picture: no layout" in w for w in answer.get("warnings", []))
