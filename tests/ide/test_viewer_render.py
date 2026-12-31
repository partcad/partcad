#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The IDE's 3D view draws a finish as a shaded `pc render` does, on WebGL and on WebGPU.

`raster_scene.finished_light` says how a face whose CMF finish states its roughness
and metalness is lit, and the 3D view says the same thing three ways: a patch to
three's Phong shader under WebGL, a lighting model of its own under WebGPU, and the
same arithmetic on the CPU in the canvas painter (`ide/vscode/src/webview/finish.ts`).
The painter's arithmetic is pinned by the extension's own tests; the two shaders
cannot be checked without a GPU, which is what this is for.

A sphere is drawn with the view's own materials under the view's own light rig, in
a real Chromium-family browser (SwiftShader where there is no GPU), into a
floating point target before tone mapping, and each sampled pixel is compared with
what `finished_light` says it is at that point. Rough and smooth, metal and not,
of a weaker specular and a denser index, glowing, drawn with an image, scaled by
a metallic-roughness image, and switched off as the Opacity slider below 100%
switches it - and with no finish at all, which holds the harness itself to
three's Phong.

**Off unless asked for**: `PC_TEST_IDE_RENDER=1`. It needs the extension's
`node_modules` (`npm ci` in `ide/vscode`), `npx` to fetch the pinned esbuild that
bundles the page, and a browser: `PC_TEST_BROWSER`, or the first of Google Chrome
or Chromium on `PATH`, then Playwright's. CI runs it in the `IDE (end to end)` job
on Linux. Where the browser has no WebGPU adapter, the WebGPU half is skipped and
says why.

    PC_TEST_IDE_RENDER=1 poetry run pytest tests/ide/test_viewer_render.py -p no:error-for-skips --dist no
"""

import asyncio
import contextlib
import functools
import glob
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("PC_TEST_IDE_RENDER") != "1",
    reason="set PC_TEST_IDE_RENDER=1 to draw the 3D view's finishes in a real browser",
)

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
EXTENSION = os.path.join(REPO, "ide", "vscode")
ENTRY = os.path.join(os.path.dirname(__file__), "viewer_render", "entry.ts")
# The page WebGL is taken away in, an ES module: the 3D view awaits as it loads.
LOST_ENTRY = os.path.join(os.path.dirname(__file__), "viewer_render", "lost.ts")
# Pinned, like every tool a CI job fetches. Bump it deliberately.
ESBUILD = "esbuild@0.24.0"

GOLDENROD = 0xDAA520
COPPER = 0xB87333
RED = 0xFF0000
SLATE = 0x336699
# A look of the 3D view's: the studio dimmed, a blue-grey ambient light, and a
# warm sun, a green point light that fades out before it reaches the far side,
# and a magenta spot with a soft edge.
LOOK = {
    "studio": 0.4,
    "ambient": "#203040",
    "lights": [
        {"type": "directional", "color": "#FFE0B0", "intensity": 0.8, "direction": [-0.4, -1.0, -0.6]},
        {"type": "point", "color": "#40FF60", "intensity": 1.2, "position": [2.0, 0.5, 1.5], "range": 4.0},
        {
            "type": "spot",
            "color": "#FF40C0",
            "intensity": 1.5,
            "position": [-1.5, 2.0, 2.5],
            "direction": [0.5, -0.7, -0.9],
            "angle": 25.0,
            "penumbra": 0.5,
        },
    ],
}
CASES = [
    {"color": GOLDENROD},
    {"color": GOLDENROD, "finish": {"roughness": 0.5, "metallic": 0.0}},
    {"color": COPPER, "finish": {"roughness": 0.3, "metallic": 1.0}},
    {"color": RED, "finish": {"roughness": 0.15, "metallic": 0.5}},
    {"color": SLATE, "finish": {"roughness": 0.9, "metallic": 0.0}},
    {"color": COPPER, "finish": {"roughness": 0.3, "metallic": 1.0}, "plain": True},
    {"color": COPPER, "finish": {"roughness": 0.3, "metallic": 1.0}, "textured": True},
    {"color": RED, "finish": {"roughness": 0.15, "metallic": 0.5}, "textured": True},
    # How strong the specular is and what the index is: a weaker and a denser dielectric, and a half metal.
    {"color": SLATE, "finish": {"roughness": 0.2, "metallic": 0.0, "specular": 0.3}},
    {"color": SLATE, "finish": {"roughness": 0.2, "metallic": 0.0, "ior": 2.4}},
    {"color": RED, "finish": {"roughness": 0.15, "metallic": 0.5, "specular": 0.2, "ior": 1.33}},
    # And the light it gives off, added.
    {"color": SLATE, "finish": {"roughness": 0.5, "metallic": 0.0, "emission": {"color": 0x30FF40, "strength": 0.6}}},
    # A metallic-roughness image scaling the finish, point by point: on a colour,
    # on an image, and switched off with the finish.
    {"color": COPPER, "finish": {"roughness": 0.6, "metallic": 1.0}, "metalRoughness": [128, 128]},
    {"color": RED, "finish": {"roughness": 0.5, "metallic": 0.8}, "textured": True, "metalRoughness": [64, 200]},
    {"color": COPPER, "finish": {"roughness": 0.6, "metallic": 1.0}, "metalRoughness": [128, 128], "plain": True},
    # Lit as a look says - the studio scaled, an ambient colour, lights of the
    # scene's own in their colours - as the 3D view and a shaded render both
    # light it ('applyLook' in 'scene.ts', 'raster_scene.Lighting'): with no
    # finish, a finish, and a metal reflecting them. Positions in the page's
    # frame, Y up.
    {"color": GOLDENROD, "look": LOOK},
    {"color": SLATE, "finish": {"roughness": 0.3, "metallic": 0.0}, "look": LOOK},
    {"color": COPPER, "finish": {"roughness": 0.4, "metallic": 1.0}, "look": LOOK},
    {"color": GOLDENROD, "look": {"studio": 0.0, "ambient": "#404040", "lights": [LOOK["lights"][0]]}},
]
# What a face lets through is not among them: it is a blend with what is behind
# it, which this harness - one sphere, read before tone mapping - has nothing of.

# How far a pixel may be from 'finished_light': float arithmetic in a shader
# against numpy's, and a sphere of triangles against a sphere. Measured at
# well under these on SwiftShader (a median of 0.05%, the 95th percentile at
# 0.6% for the sharpest highlight).
MEDIAN = 0.005
PERCENTILE_95 = 0.02


def _find_browser():
    named = os.environ.get("PC_TEST_BROWSER")
    if named:
        return shutil.which(named) or named
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    roots = [
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH"),
        "/opt/pw-browsers",
        os.path.expanduser("~/.cache/ms-playwright"),
    ]
    for root in filter(None, roots):
        for candidate in sorted(glob.glob(os.path.join(root, "chromium-*", "chrome-linux*", "chrome")), reverse=True):
            return candidate
    return None


def _free_port():
    with contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="module")
def page_dir():
    """The page and its bundle, in a directory of their own."""
    npx = shutil.which("npx")
    if npx is None:
        pytest.fail("npx is needed to bundle the page")
    if not os.path.isdir(os.path.join(EXTENSION, "node_modules", "three")):
        pytest.fail("the extension's dependencies are not installed: run 'npm ci' in ide/vscode")
    root = tempfile.mkdtemp(prefix="partcad-viewer-render-")
    env = dict(os.environ, NODE_PATH=os.path.join(EXTENSION, "node_modules"))
    for entry, kind, name in ((ENTRY, "iife", "bundle.js"), (LOST_ENTRY, "esm", "lost.js")):
        bundled = subprocess.run(
            [
                npx,
                "--yes",
                ESBUILD,
                entry,
                "--bundle",
                "--format=%s" % kind,
                "--log-level=warning",
                "--resolve-extensions=.ts,.js",
                "--outfile=%s" % os.path.join(root, name),
            ],
            cwd=EXTENSION,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=600,
        )
        assert bundled.returncode == 0, "esbuild failed:\n%s" % bundled.stdout
    with open(os.path.join(root, "index.html"), "w", encoding="utf-8") as page:
        # 'surface.ts' reports to the extension host, which a plain page stands in for.
        page.write(
            "<!doctype html><html><body>"
            "<script>window.acquireVsCodeApi = () => ({ postMessage() {}, getState() {}, setState() {} });</script>"
            '<script src="bundle.js"></script></body></html>'
        )
    with open(os.path.join(root, "lost.html"), "w", encoding="utf-8") as page:
        page.write(
            "<!doctype html><html><head><style>canvas { display: block; width: 100%; height: 100%; }</style></head><body>"
            '<div id="viewer"><div id="overlay"></div></div>'
            "<script>window.acquireVsCodeApi = () => ({ postMessage() {}, getState() {}, setState() {} });</script>"
            '<script type="module" src="lost.js"></script></body></html>'
        )
    yield root
    shutil.rmtree(root, ignore_errors=True)


@pytest.fixture(scope="module")
def page_url(page_dir):
    """The page, served from this machine: WebGPU is offered to a secure context, which 'localhost' is."""
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=page_dir)
    handler.log_message = lambda *args: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield "http://localhost:%d/index.html" % server.server_address[1]
    server.shutdown()


@pytest.fixture(scope="module")
def browser(page_url):
    """A headless browser on a profile of its own, on the page, with its DevTools port."""
    binary = _find_browser()
    if binary is None:
        pytest.fail("no Chromium-family browser found; set PC_TEST_BROWSER")
    port = _free_port()
    profile = tempfile.mkdtemp(prefix="partcad-viewer-render-profile-")
    process = subprocess.Popen(
        [
            binary,
            "--headless=new",
            "--remote-debugging-port=%d" % port,
            "--user-data-dir=%s" % profile,
            "--no-first-run",
            "--no-default-browser-check",
            "--no-sandbox",
            "--no-proxy-server",
            # A GPU where there is none: SwiftShader, for WebGL and for WebGPU.
            "--use-gl=angle",
            "--use-angle=swiftshader",
            "--enable-unsafe-swiftshader",
            "--enable-unsafe-webgpu",
            "--enable-features=Vulkan",
            "--use-webgpu-adapter=swiftshader",
            page_url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 60
        while True:
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d/json/list" % port, timeout=5) as response:  # nosec
                    pages = [t for t in json.load(response) if t.get("type") == "page" and t.get("url") == page_url]
                if pages:
                    break
            except OSError:
                pass
            if time.monotonic() > deadline or process.poll() is not None:
                pytest.fail("the browser did not open the page (%s)" % binary)
            time.sleep(0.25)
        yield pages[0]["webSocketDebuggerUrl"]
    finally:
        process.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(10)
        shutil.rmtree(profile, ignore_errors=True)


def _evaluate(
    url: str,
    expression: str,
    ready: str = "typeof run === 'function' && typeof glassOnTheSurface === 'function'",
    navigate: str | None = None,
):
    """The value of 'expression', awaited, in the page at DevTools 'url', once the page has loaded its bundle.

    'navigate' opens another page there first, afresh, and 'ready' is what says that it has loaded.

    The browser lists the page as soon as it opens it, before its script has
    run, so 'run' is waited for rather than assumed - with a minute of headroom,
    since the bundle is three twice over (its core and its WebGPU build).
    """

    async def session():
        import aiohttp

        async with aiohttp.ClientSession() as http_session:
            async with http_session.ws_connect(url, max_msg_size=0) as ws:
                counter = 0

                async def call(method, params):
                    nonlocal counter
                    counter += 1
                    mine = counter
                    await ws.send_json({"id": mine, "method": method, "params": params})
                    while True:
                        message = await asyncio.wait_for(ws.receive_json(), 300)
                        if message.get("id") == mine:
                            return message

                async def evaluate(text):
                    params = {"expression": text, "awaitPromise": True, "returnByValue": True}
                    message = await call("Runtime.evaluate", params)
                    if "exceptionDetails" in message.get("result", {}):
                        raise RuntimeError(message["result"]["exceptionDetails"])
                    return message["result"]["result"].get("value")

                if navigate is not None:
                    await call("Page.navigate", {"url": navigate})
                deadline = time.monotonic() + 60
                while await evaluate(ready) is not True:
                    if time.monotonic() > deadline:
                        raise RuntimeError("the page did not load its bundle")
                    await asyncio.sleep(0.2)
                return await evaluate(expression)

    return asyncio.run(session())


def _expected(case, points, eye):
    """What 'raster_scene' draws each point of the unit sphere as, for 'case': three's frame turned into PartCAD's."""
    import numpy as np

    import partcad as pc

    render = os.path.join(os.path.dirname(pc.__file__), "builtin", "render")
    if render not in sys.path:
        sys.path.append(render)
    import raster_scene

    def to_partcad(vectors):
        vectors = np.asarray(vectors, dtype=np.float64)
        # glTF's (x, y, z) is PartCAD's (x, -z, y).
        return np.stack([vectors[:, 0], -vectors[:, 2], vectors[:, 1]], axis=1)

    p = to_partcad(points)
    n = p / np.linalg.norm(p, axis=1, keepdims=True)
    eye = to_partcad([eye])[0]
    c = case["color"]
    channels = np.array([(c >> 16) & 255, (c >> 8) & 255, c & 255]) / 255.0
    albedo = np.repeat([raster_scene.srgb_to_linear(channels)], len(p), axis=0)
    look = case.get("look") or {}
    lighting = raster_scene.Lighting.of(
        {
            **look,
            # The lights stand in three's frame, as the page places them.
            "lights": [
                {
                    **light,
                    **{key: to_partcad([light[key]])[0] for key in ("position", "direction") if key in light},
                }
                for light in look.get("lights", [])
            ],
        }
    )
    irradiance = raster_scene.diffuse(p, n, 1.0, lighting)
    if "finish" in case and not case.get("plain"):
        finish = case["finish"]
        roughness = np.full(len(p), finish["roughness"])
        metallic = np.full(len(p), finish["metallic"])
        if "metalRoughness" in case:
            # glTF's metallic-roughness image: its green scales the roughness, its blue the metalness.
            green, blue = case["metalRoughness"]
            roughness, metallic = roughness * green / 255.0, metallic * blue / 255.0
        specular = np.full(len(p), finish.get("specular", raster_scene.DEFAULT_SPECULAR))
        ior = np.full(len(p), finish.get("ior", raster_scene.DEFAULT_IOR))
        lit = raster_scene.finished_light(
            p, n, eye, 1.0, albedo, roughness, metallic, irradiance, specular, ior, None, lighting
        )
        glow = np.zeros(3)
        if "emission" in finish:
            e = finish["emission"]["color"]
            rgb = np.array([(e >> 16) & 255, (e >> 8) & 255, e & 255]) / 255.0
            glow = raster_scene.srgb_to_linear(rgb) * finish["emission"]["strength"]
        # A one-pixel image of the colour is that colour, as '_textured' tints a metal by it.
        return albedo * lit[0] + lit[1] + glow
    return albedo * (irradiance / np.pi) + raster_scene.specular(p, n, eye, 1.0, lighting)


@pytest.mark.parametrize("backend", ["webgl", "webgpu"])
def test_the_3d_view_draws_a_finish_as_the_shaded_render_does(browser, backend):
    import numpy as np

    answer = _evaluate(browser, "run(%s, %s)" % (json.dumps(backend), json.dumps(CASES)))
    if answer.get("unavailable"):
        pytest.skip("%s is not available in this browser: %s" % (backend, answer["unavailable"]))
    failures = []
    for case, drawn in zip(CASES, answer["drawn"], strict=True):
        points = [sample["p"] for sample in drawn["samples"]]
        assert len(points) > 40, "too little of the sphere was sampled"
        got = np.array([sample["rgb"] for sample in drawn["samples"]])
        want = _expected(case, points, drawn["eye"])
        relative = np.abs(got - want) / np.maximum(want, 1e-3)
        median, high = float(np.median(relative)), float(np.percentile(relative, 95))
        print("%s %s: median %.4f, 95th percentile %.4f" % (backend, json.dumps(case), median, high))
        if median > MEDIAN or high > PERCENTILE_95:
            failures.append("%s: median %.4f, 95th percentile %.4f" % (json.dumps(case), median, high))
    assert not failures, "drawn otherwise than 'finished_light' says, on %s:\n%s" % (backend, "\n".join(failures))


def test_a_window_without_webgl_draws_with_webgpu_even_where_it_cannot_present(browser):
    """No WebGL: the pane draws with WebGPU, off the screen where the window cannot present a WebGPU canvas.

    SwiftShader - what a browser with no GPU has for WebGPU - loses its device
    the moment a canvas asks it for a frame, and draws into a texture well; so
    the pane draws there and copies each frame onto a 2D canvas
    ('offscreenSurface' in 'surface.ts'). At an odd width, whose rows three may
    hand back padded, the frame still has the box in the middle of it.
    """
    answer = _evaluate(browser, "surface()")
    print("surface: %s" % json.dumps(answer))
    if answer["backend"] == "software":
        pytest.skip("this browser gives no WebGPU adapter: the pane draws with the painter")
    assert answer["backend"] == "webgpu"
    red, green, blue, alpha = answer["centre"]
    assert alpha == 255 and red > 150 and green < 40 and blue < 40, "the box is not where it was drawn: %s" % answer


def test_a_pane_without_webgl_keeps_its_picture_when_its_size_is_set_to_the_size_it_has(browser):
    """Review D6: off the screen, the pane's picture is a 2D canvas a frame is read back into, and setting a canvas's
    size clears it - to the size it had, too. Every resize cleared the picture until the next frame was read back:
    the Analysis tab's result was blank whenever its size was set again and nothing asked for a frame in time, and
    the browser suite's analysis case failed after the glass case left the page without WebGL. A size that changes
    nothing leaves the picture as it is."""
    answer = _evaluate(browser, "resizedToItsSize()")
    print("resized to its size: %s" % json.dumps(answer))
    if not answer["readsBack"]:
        pytest.skip("this browser presents its WebGPU canvas, or has none: no frame is read back")
    red, green, blue, alpha = answer["before"]
    assert alpha == 255 and red > 150, "the box was never drawn: %s" % answer
    assert answer["after"] == answer["before"], "the picture went with a size that changed nothing: %s" % answer


def test_clear_glass_with_nothing_behind_it_is_painted_over_the_pane_s_background(browser):
    """The painter, with nothing behind a clear face: what it lets through is the pane's background.

    It multiplies what is behind a clear face by what the face lets through,
    then adds the face's own light. On a transparent canvas, a multiply over a
    pixel with nothing in it is the tint itself, opaque, so clear glass with
    nothing behind it used to be painted white over a dark editor. Each frame
    now starts from the pane's own background ('background.ts'): on a page of a
    dark grey, a box of clear white glass with no specular and no diffuse colour
    is that grey.
    """
    answer = _evaluate(browser, "glass()")
    print("glass: %s" % json.dumps(answer))
    red, green, blue, alpha = answer["centre"]
    assert alpha == 255, "the frame does not start from the background: %s" % answer
    assert all(20 <= channel <= 60 for channel in (red, green, blue)), "the glass is not clear: %s" % answer


def test_clear_glass_adds_its_light_to_the_pane_s_background_on_every_backend(browser):
    """A window with no WebGL: clear glass in front of the pane's background is that background, plus its own light.

    Every pane now draws its background into the frame, opaque
    ('Surface.setBackground'), rather than leaving the page to show through. On
    WebGPU that is what lets a clear face's light reach the screen at all:
    three's output pass divides a pixel's colour by its alpha before it tone
    maps, so the light a clear face adds over a pixel with nothing in it, alpha 0,
    was lost ('unset', logged). The background is cleared to what the tone
    mapping turns back into it ('untoneMapped'), so a box of clear glass with no
    specular is drawn as the background, byte for byte give or take; one giving
    off a grey glow is a brighter grey.
    """
    answer = _evaluate(browser, "glassOnTheSurface([30, 30, 30], 0x404040)")
    print("glass on the surface: %s" % json.dumps(answer))
    plain, glowing = answer["plain"], answer["glowing"]
    assert plain[3] == 255 and glowing[3] == 255, "the frame is not opaque: %s" % answer
    assert all(abs(channel - 30) <= 3 for channel in plain[:3]), "clear glass is not the background: %s" % answer
    assert all(channel >= 50 for channel in glowing[:3]), "the glass's own light is lost: %s" % answer
    assert max(glowing[:3]) - min(glowing[:3]) <= 3, "a grey glow is not grey: %s" % answer


@pytest.mark.parametrize(
    "css, rgb",
    [
        ("slategray", [112, 128, 144]),
        ("hsl(220 13% 15%)", [33, 37, 43]),
        # Spelt by the canvas in a space of their own, so read off a pixel drawn in them.
        ("lab(29% 39 20)", [124, 35, 40]),
        ("color-mix(in srgb, red 50%, blue)", [128, 0, 128]),
        ("lab(29% 39 20 / 0.5)", None),
        ("no-such-colour", None),
    ],
)
def test_a_colour_setting_is_read_whatever_css_it_is_written_in(browser, css, rgb):
    """'partcad.viewer.background' and '.ambientLight' are any opaque CSS colour, as the page draws it (see 'pageRgb')."""
    answer = _evaluate(browser, "pageRgb(%s) ?? null" % json.dumps(css))
    if rgb is None:
        assert answer is None
    else:
        assert answer is not None and all(abs(got - want) <= 2 for got, want in zip(answer, rgb)), answer


def test_a_run_s_animated_gltf_plays_in_the_simulation_tab_s_3d_view(browser):
    """The Multibody tab's 3D player ('simulation3d.ts'), in a real browser with the real three: a run's animated
    glTF is read, its length is the slider's, its time moves while it plays, and the slider moves it to a time."""
    answer = _evaluate(browser, "playRun()")
    print("playRun: %s" % json.dumps(answer))
    assert answer["error"] is None, answer
    assert answer["drew"], answer
    assert answer["max"] == "2", answer
    assert answer["first"].endswith("of 2 s"), answer
    assert answer["played"] != answer["first"], "the run did not play: %s" % answer
    assert answer["sought"] == "1 s of 2 s", answer
    # At its end the slider says the end and the run is posed there, not at its start again (review G10).
    assert answer["ended"] == "2 s of 2 s", answer
    assert answer["endX"] is not None and answer["endX"] > 0.99, answer
    # A run drawn from its poses is in its own colours: no scale is drawn beside it.
    assert answer["legend"] is False, answer


def test_a_run_played_in_3d_is_framed_on_what_moves_not_on_the_ground(browser):
    """Review D11: the stage framed the ground plane, and two 20 mm blocks were about 12 pixels in a 560 pixel stage.
    It frames what moves over the whole run - the nodes the run's animation names, at each of its times - and the
    ground only sets how far the camera sees."""
    answer = _evaluate(browser, "playRunFramed()")
    picture = os.environ.get("PC_TEST_IDE_RENDER_PICTURES")
    if picture and answer.get("picture"):
        import base64

        with open(os.path.join(picture, "run-framed.png"), "wb") as f:
            f.write(base64.b64decode(answer["picture"].split(",", 1)[1]))
    summary = {key: value for key, value in answer.items() if key != "picture"}
    print("playRunFramed: %s" % json.dumps(summary))
    assert answer["error"] is None, summary
    # Read as it plays, which is how the tab shows a run (review G1 of the D re-check: it was paused, and read blank).
    assert answer["playing"] == "Pause", summary
    # The blocks and the 30 mm one slides over are some 70 mm across: a third of the stage at least, not a dozen pixels.
    assert answer["columns"] >= answer["width"] / 3, summary
    assert answer["columns"] < answer["width"], summary


def test_the_scene_a_run_left_is_coloured_by_its_criteria_and_again_without_another_model(browser):
    """Qualification's Multibody tab in 3D: a body a criterion that does not hold read is red, one that only criteria
    that hold read is green, and the rest is faded - found by the name the state has, whatever three makes of it."""
    answer = _evaluate(browser, "stageJudged()")
    picture = os.environ.get("PC_TEST_IDE_RENDER_PICTURES")
    if picture:
        import base64

        for name in ("judged", "singled"):
            with open(os.path.join(picture, "stage-%s.png" % name), "wb") as f:
                f.write(base64.b64decode(answer[name]["picture"].split(",", 1)[1]))
    summary = {
        key: ({k: v for k, v in value.items() if k != "picture"} if isinstance(value, dict) else value)
        for key, value in answer.items()
    }
    print("stageJudged: %s" % json.dumps(summary))
    assert answer["error"] is None and answer["bar"] is False, summary
    # Framed on the bodies, not on the two-metre ground: each a good part of the 400 by 300 picture.
    assert answer["judged"]["red"] > 1000 and answer["judged"]["green"] > 1000, summary
    assert answer["singled"]["red"] == 0 and answer["singled"]["green"] > 1000, summary
    assert answer["sameModel"], summary


def test_the_stage_of_a_run_fills_its_place_on_a_dense_screen(browser):
    """On a screen of two pixels to one the stage's canvas has twice its size in pixels, and is shown at its size: with
    none said in the stylesheet it was shown twice as large, and the run was in the stage's bottom right corner."""
    with open(os.path.join(EXTENSION, "resources", "css", "viewer.css"), encoding="utf-8") as sheet:
        answer = _evaluate(browser, "stageOnADenseScreen(%s)" % json.dumps(sheet.read()))
    width, height = answer["stage"]
    assert width > 300 and height > 200, answer
    assert answer["pixels"] == [2 * width, 2 * height], answer
    assert answer["shown"] == [width, height], answer


def test_a_run_painted_without_a_gpu_paints_its_ground_under_what_stands_on_it(browser):
    """Review G1 of the D re-check: the framing case, run with the rest of this file under load, came to a window with
    neither WebGL nor WebGPU, and the painter drew a ground two metres across over the 20 mm blocks on it - its
    triangles' middles, cut at the near plane, nearer than theirs - leaving slivers of gold. The stage has the painter
    paint what stands still and is flat first ('paintStillFirst')."""
    answer = _evaluate(browser, "paintedRunGround()")
    picture = os.environ.get("PC_TEST_IDE_RENDER_PICTURES")
    if picture:
        import base64

        for name in ("before", "after"):
            with open(os.path.join(picture, "run-painted-%s.png" % name), "wb") as f:
                f.write(base64.b64decode(answer[name]["picture"].split(",", 1)[1]))
    summary = {
        key: ({k: v for k, v in value.items() if k != "picture"} if isinstance(value, dict) else value)
        for key, value in answer.items()
    }
    print("paintedRunGround: %s" % json.dumps(summary))
    assert answer["first"] == 1 and answer["groundOrder"] == -1, summary
    # Both blocks: a quarter of the picture across at least (169 of 560 columns here), where before the ground hid one
    # (93) - half as wide again, and no shorter.
    assert answer["after"]["columns"] >= answer["width"] / 4, summary
    assert answer["after"]["columns"] >= 1.5 * answer["before"]["columns"], summary
    assert answer["after"]["rows"] >= answer["before"]["rows"], summary


def test_a_scene_in_which_nothing_moves_is_framed_on_what_stands_on_its_ground(browser):
    """Qualification > Multibody in 3D: with its ground drawn, framed on all of it the bodies were a speck."""
    answer = _evaluate(browser, "stillFraming()")
    assert answer["size"] == pytest.approx([0.02, 0.02, 0.02]) and answer["at"] == pytest.approx([0.3, 0.01, 0.0])
    # And a ground with nothing on it is all there is to see.
    assert answer["alone"] == pytest.approx([2.0, 0.0, 2.0])


def _mesh_run_glb(tmp_path) -> str:
    """The glTF 'render_run.py' writes of the bending plate's 50 frames ('test_run_mesh'), as base64."""
    import base64

    sys.path.insert(0, os.path.join(REPO, "tests", "partcad", "unit"))
    try:
        import test_run_mesh
    finally:
        sys.path.pop(0)
    frames = test_run_mesh._write(tmp_path / "frames")  # pylint: disable=protected-access
    path = tmp_path / "plate.glb"
    result = test_run_mesh._render(  # pylint: disable=protected-access
        path, test_run_mesh._request(frames, output_format="glb", feed_frames=50, feed_rate=25.0)
    )
    assert result["success"], result
    assert result["glb"]["kind"] == "morph", result
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _keep_pictures(answer, names, prefix):
    picture = os.environ.get("PC_TEST_IDE_RENDER_PICTURES")
    if picture:
        import base64

        for name in names:
            with open(os.path.join(picture, "%s-%s.png" % (prefix, name)), "wb") as f:
                f.write(base64.b64decode(answer[name]["picture"].split(",", 1)[1]))
    return {
        key: ({k: v for k, v in value.items() if k != "picture"} if isinstance(value, dict) else value)
        for key, value in answer.items()
    }


def test_a_mesh_run_plays_in_the_simulation_tab_s_3d_view_its_colours_moving_with_it(browser, tmp_path):
    """Stage 9: a run whose plugin hands over a mesh is played by the tab's 3D player as a poses run is - the glTF of
    morph targets 'render_run.py' writes, its points and its colours on PartCAD's ramp a target a frame. Near its
    start the plate is flat and all of it the ramp's low blue; at its end its far edge has come down 20 mm and is the
    ramp's high red."""
    answer = _evaluate(browser, "playMeshRun(%s)" % json.dumps(_mesh_run_glb(tmp_path)))
    summary = _keep_pictures(answer, ("early", "late"), "mesh-run")
    print("playMeshRun: %s" % json.dumps(summary))
    assert answer["error"] is None, summary
    # 49 frames at 25 a second, as float32 key times have it.
    assert float(answer["max"]) == pytest.approx(1.96, abs=1e-4), summary
    early, late = answer["early"], answer["late"]
    assert early["columns"] >= answer["width"] / 4, summary
    assert early["blue"] > 1000 and early["red"] < early["blue"] / 50, summary
    assert late["red"] > 1000 and late["red"] > 10 * max(early["red"], 1), summary
    # The plate came down: what it takes is taller at its end than near its start.
    assert late["rows"] > early["rows"], summary
    # Beside it, the scale its colours are on, as the Analysis tab draws a result's beside it (review V8 of stage
    # 9): the words the glTF says it in - a picture's ('scale_said') - and PartCAD's ramp from its low end.
    legend = answer["legend"]
    assert legend["shown"], summary
    assert legend["ends"] == ["0 mm", "20 mm"], summary
    assert legend["rows"] == ["Colour: deflection (mm)"], summary
    assert legend["ramp"].startswith("linear-gradient(to right, rgb(59, 77, 191) 0%"), summary


def test_a_mesh_run_painted_without_a_gpu_is_painted_its_colours_frame_by_frame(browser, tmp_path):
    """Stage 9: the painter projects with three's 'Projector', which moves a morphed mesh's points and not its colours:
    the stage blends them itself before each picture ('blendMorphColours'). Without that, the bent plate is the blue
    of its first frame; with it, its far edge is red."""
    answer = _evaluate(browser, "paintedMeshRun(%s)" % json.dumps(_mesh_run_glb(tmp_path)))
    summary = _keep_pictures(answer, ("early", "late", "unblended"), "mesh-run-painted")
    print("paintedMeshRun: %s" % json.dumps(summary))
    early, late, unblended = answer["early"], answer["late"], answer["unblended"]
    assert early["blue"] > 1000 and early["red"] == 0, summary
    assert late["red"] > 1000, summary
    assert unblended["red"] == 0 and unblended["blue"] > 1000, summary
    # The same geometry either way: the points moved by the targets with or without the colours.
    assert abs(unblended["rows"] - late["rows"]) <= 2 and abs(unblended["columns"] - late["columns"]) <= 2, summary


def test_an_analysis_draws_its_conditions_and_pins_its_findings_on_the_result(browser):
    """The Analysis tab's result ('cae.ts', 'caeMarks.ts'), in a real browser with the real three: the cantilever's
    fixture is drawn in the fixture's blue, its 100 N load in the load's red and its pinned warning in amber - and a
    result with no conditions and no findings has none of the three. The conditions are listed beside the model, and
    the warning in the findings band carries its pin's number."""
    marked = _evaluate(browser, "analysisMarks(true)")
    plain = _evaluate(browser, "analysisMarks(false)")
    picture = os.environ.get("PC_TEST_IDE_RENDER_PICTURES")
    if picture:
        # Where whoever runs this by hand looks at what was drawn.
        import base64

        for name, answer in (("marked", marked), ("plain", plain)):
            if answer.get("picture"):
                with open(os.path.join(picture, "analysis-%s.png" % name), "wb") as f:
                    f.write(base64.b64decode(answer["picture"].split(",", 1)[1]))
    summary = {key: value for key, value in marked.items() if key != "picture"}
    print("analysisMarks: %s" % json.dumps(summary))
    assert marked["error"] is None, summary
    assert marked["beam"] > 0 and plain["beam"] > 0, "the result was not drawn: %s" % summary
    assert marked["fix"] > 20 and marked["load"] > 20 and marked["pin"] > 20, summary
    assert plain["error"] is None, plain.get("error")
    assert plain["fix"] == 0 and plain["load"] == 0 and plain["pin"] == 0, {
        key: value for key, value in plain.items() if key != "picture"
    }
    assert "beam-root: fixed" in marked["side"] and "beam-tip: 100 N" in marked["side"], summary
    assert marked["sideHidden"] is False and plain["sideHidden"] is True, summary
    assert marked["pinBadge"] == "1", summary


def test_an_analysis_result_coloured_again_is_drawn_in_place_and_played(browser):
    """The Analysis tab's controls ('caeControls.ts', B2 10.2 item 4), in a real browser with the real three: another
    field chosen asks 'cae.render' for the model coloured by it - only what the glb reads, and nothing the reader
    left as it was - and what comes back is drawn in place of the run's own model, from where it was looked at
    rather than framed afresh (the beam that comes back twice as long is drawn longer), with its legend beside it;
    "Play" draws the video over the model and "Stop" takes it away, as does another choice made while it plays."""
    answer = _evaluate(browser, "analysisRedrawn()")
    picture = os.environ.get("PC_TEST_IDE_RENDER_PICTURES")
    if picture and answer.get("picture"):
        import base64

        with open(os.path.join(picture, "analysis-redrawn.png"), "wb") as f:
            f.write(base64.b64decode(answer["picture"].split(",", 1)[1]))
    summary = {key: value for key, value in answer.items() if key != "picture"}
    print("analysisRedrawn: %s" % json.dumps(summary))
    assert answer["error"] is None, summary
    assert answer["fieldDisabled"] is False, summary
    assert answer["asks"][0] == {"format": "glb", "field": "displacement"}, summary
    assert answer["redrawn"] is True and answer["greyAfter"] == 0, summary
    assert answer["redWidth"] > 1.2 * answer["greyWidth"], summary
    assert "Coloured again: displacement" in answer["side"], summary
    assert "Coloured by the run" not in answer["side"], summary
    assert answer["asks"][1] == {"format": "webm", "field": "displacement"}, summary
    assert answer["video"] is True and answer["playSays"] == "Stop", summary
    assert answer["stopped"] is True and answer["playSaysAfter"] == "Play", summary
    # Another choice while it plays: the video was of the choice before.
    assert answer["videoAfterChoice"] is False and answer["playSaysAfterChoice"] == "Play", summary
    # Review D8: "Stop" from the moment it is pressed; a choice made while the video is drawn takes it back, and the
    # video that comes anyway is not played over the newer model; "Stop" before it came asks for it to be taken back,
    # and it is not played when it comes.
    assert answer["heldFormats"] == ["webm", "glb", "webm"], summary
    assert answer["playSaysWhileDrawn"] == "Stop" and answer["playSaysAfterNewerChoice"] == "Play", summary
    assert answer["supersededVideoPlayed"] is False, summary
    assert answer["stopsAsked"] == 1 and answer["playSaysAfterStop"] == "Play", summary
    assert answer["stoppedVideoPlayed"] is False, summary


def test_an_analysis_result_cut_to_a_section_is_coloured_again_cut(browser):
    """Review D9: a section and the controls are not either-or. While the tab's result is cut its controls stay
    enabled; a choice asks 'cae.render' with the section and is drawn as the cut, keeping the analysis's own cut
    in the run's colours off it; another section asks the choice again cut to that one; and the section cleared
    asks the choice whole, drawn in place of the cut - a cut asked of the section before not drawn."""
    answer = _evaluate(browser, "analysisCut()")
    picture = os.environ.get("PC_TEST_IDE_RENDER_PICTURES")
    if picture and answer.get("picture"):
        import base64

        with open(os.path.join(picture, "analysis-cut.png"), "wb") as f:
            f.write(base64.b64decode(answer["picture"].split(",", 1)[1]))
    summary = {key: value for key, value in answer.items() if key != "picture"}
    print("analysisCut: %s" % json.dumps(summary))
    assert answer["error"] is None, summary
    assert answer["ownCutDrawn"] is True, summary
    assert (answer["fieldDisabled"], answer["deformationDisabled"], answer["playDisabled"]) == (False, False, False)
    assert answer["cutAsk"] == {"format": "glb", "field": "displacement", "section": {"x": [0, 5]}}, summary
    assert answer["choiceCutDrawn"] is True and answer["ownCutKeptOff"] is True, summary
    assert answer["recutAsk"] == {"format": "glb", "field": "displacement", "section": {"x": [0, 3]}}, summary
    assert answer["wholeAsk"] == {"format": "glb", "field": "displacement"}, summary
    assert answer["wholeDrawn"] is True and answer["asks"] == 3, summary


@pytest.fixture()
def lose_webgl(browser, page_url):
    """Take WebGL away from a pane, on a page of its own; the page every other test draws on is opened again after."""

    def take(pane: str, how: str) -> dict:
        answer = _evaluate(
            browser,
            "takeWebGLAway(%s, %s)" % (json.dumps(pane), json.dumps(how)),
            ready="typeof takeWebGLAway === 'function'",
            navigate=page_url.replace("index.html", "lost.html"),
        )
        print("takeWebGLAway %s %s: %s" % (pane, how, json.dumps(answer)))
        assert answer["webgl"] is True, "this browser gave the pane no WebGL to take away"
        return answer

    yield take
    _evaluate(browser, "true", navigate=page_url)


def _drawn_on_the_cpu(answer: dict) -> None:
    """The pane goes on with the painter, in one canvas, and says so: once, as an error."""
    assert answer["canvases"] == 1 and answer["same"] is False and answer["painted"] is True, answer
    assert answer["notices"] == 1, answer
    assert [message["level"] for message in answer["messages"]] == ["error"], answer
    assert "graphics card" in answer["messages"][0]["title"], answer


@pytest.mark.parametrize("pane", ["scene", "analysis", "simulation"])
def test_a_pane_whose_webgl_is_gone_goes_on_without_a_gpu(lose_webgl, pane):
    """VS Code's GPU process crashed while a view was open: the canvas was a broken page's icon, and nothing said why.

    The pane draws the same model from the same place with the painter - as many pixels of it, give or take its
    edges - and an error says what happened. Lost while a section slider was dragged, which WebGL clips the model
    for and the painter cannot, it is drawn whole. The wheel zooms on the canvas that took the other's place, and
    Fit works, though the model was being dragged and the pointer was let go of after the canvas was gone.
    """
    answer = lose_webgl(pane, "gone")
    _drawn_on_the_cpu(answer)
    assert answer["before"] > 1000, answer
    assert abs(answer["after"] - answer["before"]) < 0.05 * answer["before"], answer
    if pane != "simulation":
        assert answer["clipped"] is True, answer
        assert 0.2 * answer["before"] < answer["half"] < 0.95 * answer["before"], answer
        assert answer["clips"] is False, answer
        assert answer["zoomed"] is True, answer
    if pane == "scene":
        # The panel is told, for its Animate box.
        assert answer["told"] == 1 and answer["onCpu"] is True, answer
        assert answer["fits"] is True, answer
    if pane == "simulation":
        assert answer["said"] == "software", answer


@pytest.mark.parametrize("pane", ["scene", "analysis", "simulation"])
def test_a_pane_given_its_webgl_back_goes_on_with_it(lose_webgl, pane):
    """A laptop woken from sleep: the context comes back a moment later, and nobody has to be told."""
    answer = lose_webgl(pane, "restored")
    assert answer["canvases"] == 1 and answer["same"] is True and answer["painted"] is False, answer
    assert answer["notices"] == 0 and answer["messages"] == [], answer
    assert answer["before"] > 1000 and answer["after"] > 1000, answer


def test_a_pane_whose_shaders_do_not_link_goes_on_without_a_gpu(lose_webgl):
    """What a GPU process that died in the middle of a frame looks like: no shader links, and no log says why."""
    answer = lose_webgl("scene", "shader")
    _drawn_on_the_cpu(answer)
    assert answer["after"] > 1000, answer
    assert "shader" in answer["messages"][0]["details"][0], answer
