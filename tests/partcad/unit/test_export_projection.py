#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""An export of a drawing is drawn the exact way, and 'reproducible' means on it what it means everywhere.

'pc design export -t svg|dxf' writes the object's data, read back as geometry,
so a circle has to come back a circle: the export's projection is the exact one
by implication, as the DXF render's always was ('output.implied_projection').
Whether the file is the same bytes every time is a question of its own -
'reproducible', 'false' by default on an export as everywhere else - and only
it rounds the numbers and fixes a DXF's clock (docs/design/export-and-render.md,
3.1; the review of the stage-2 fixes, F7).
"""

import asyncio
import os
import re

import pytest

import partcad as pc
from partcad import output

# --- What is implied, read from the declarations -----------------------------------


def _builtin(ctx, section, format_name, layer=None):
    """The implementation of 'format_name' in 'section' that a package re-tuning the built-in one with 'layer' gets."""
    config = output.stamp(output.normalize(output.builtin_formats(ctx, section)[format_name]), "//builtin/render")
    return output.Implementation(section, format_name, output.merge(config, layer or {}))


@pytest.fixture(scope="module")
def ctx():
    return pc.Context("examples")


@pytest.mark.parametrize("name", ["svg", "dxf"])
def test_an_export_of_a_drawing_is_drawn_the_exact_way_whatever_reproducible_says(ctx, name):
    for layer in (None, {"reproducible": False}, {"reproducible": True}, {"line_weight": 2.0}):
        assert output.implied_projection(_builtin(ctx, output.EXPORT, name, layer)) == "exact", layer


def test_the_render_of_an_svg_is_left_to_reproducible_and_the_dxf_render_is_exact(ctx):
    assert output.implied_projection(_builtin(ctx, output.RENDER, "svg")) is None
    assert output.implied_projection(_builtin(ctx, output.RENDER, "dxf")) == "exact"


def test_neither_export_declares_reproducible_true(ctx):
    """'false', the default everywhere: the exact projection is no longer bought with it."""
    for name in ("svg", "dxf"):
        declared = output.builtin_formats(ctx, output.EXPORT)[name]
        assert output.as_flag(declared.get(output.REPRODUCIBLE_KEY)) is False
        assert output.PROJECTION_KEY not in declared


def test_an_export_another_package_writes_is_told_no_projection(ctx):
    impl = output.Implementation(output.EXPORT, "svg", {"path": "draw.py", "package": "//mine"})
    assert output.implied_projection(impl) is None


# --- What is drawn, through the real path ---------------------------------------------

PACKAGE = """\
name: //
parts:
  washer:
    type: build123d
    path: washer.py
"""

WASHER = """\
import build123d as bd

with bd.BuildPart() as result:
    bd.Cylinder(20, 3)
    bd.Hole(8)

if "show_object" in locals():
    show_object(result.part.wrapped, name="washer")
"""


@pytest.fixture
def washer(tmp_path):
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    (tmp_path / "washer.py").write_text(WASHER)
    context = pc.Context(str(tmp_path))
    return context, context.get_part("//:washer"), tmp_path


def _export(washer, format_name, name="washer", **options):
    context, part, tmp_path = washer
    path = str(tmp_path / ("%s.%s" % (name, format_name)))
    asyncio.run(part.render_async(context, format_name, filepath=path, verb=output.EXPORT, **options))
    return path


@pytest.mark.cad
@pytest.mark.slow
@pytest.mark.parametrize("reproducible", [None, False])
def test_an_svg_export_draws_a_circle_as_a_circle_and_rounds_nothing_it_was_not_asked_to(washer, reproducible):
    """A washer seen at an angle: its rims as elliptical arcs and its two sides - a dozen elements, not a hundred lines.

    The polygonal projection draws each rim as the edges of a triangulation of
    it; the exact one as the curve it is.
    """
    options = {} if reproducible is None else {"reproducible": reproducible}
    text = open(_export(washer, "svg", **options), encoding="utf-8").read()

    visible = re.search(r'<g[^>]*\bid="Visible"[^>]*>(.*?)</g>', text, re.S).group(1)
    assert len(re.findall(r"<line\b", visible)) <= 4
    assert re.search(r'\bd="[^"]*\bA\s', visible), "no elliptical arc: the rims were not drawn as curves"
    assert len(re.findall(r"<(?:line|circle|ellipse|path)\b", visible)) <= 16
    # And not rounded to 'precision': a measurement goes in as the float it is.
    numbers = re.findall(r"-?\d+\.(\d+)", visible)
    assert numbers and max(len(digits) for digits in numbers) > 10


def _header(path, name):
    """A header variable as the file has it - read from the text, because 'ezdxf.readfile' stamps its own clock and GUID."""
    lines = [line.strip() for line in open(path, encoding="utf-8").read().splitlines()]
    index = lines.index(name)
    return lines[index + 2]


@pytest.mark.cad
@pytest.mark.slow
def test_a_dxf_export_has_its_circles_and_the_real_header_unless_asked_for_the_same_bytes(washer):
    import ezdxf

    path = _export(washer, "dxf")
    document = ezdxf.readfile(path)
    kinds = [entity.dxftype() for entity in document.modelspace() if entity.dxf.layer == "Visible"]
    assert kinds.count("CIRCLE") + kinds.count("ELLIPSE") + kinds.count("ARC") >= 2 and kinds.count("LINE") <= 4
    # When it was made, and a GUID of its own: what a drawing that records that writes.
    assert float(_header(path, "$TDCREATE")) != 2451545.0
    assert set(_header(path, "$VERSIONGUID").strip("{}").replace("-", "")) != {"0"}

    fixed = _export(washer, "dxf", name="fixed", reproducible=True)
    assert float(_header(fixed, "$TDCREATE")) == 2451545.0
    assert set(_header(fixed, "$VERSIONGUID").strip("{}").replace("-", "")) == {"0"}


# --- A projection that takes minutes is waited for (F3) ---------------------------


@pytest.mark.parametrize(
    "script, request_, exact",
    [
        ("render_dxf.py", {"projection": "exact"}, True),
        ("render_svg.py", {"projection": "exact", "reproducible": False}, True),
        ("render_svg.py", {"reproducible": True}, True),
        ("render_svg.py", {"reproducible": False}, False),
        ("render_svg.py", {"projection": "polygonal", "reproducible": True}, False),
        ("render_png.py", {"reproducible": True, "style": "shaded"}, False),
        ("render_png.py", {"reproducible": True, "style": "lines"}, True),
        ("write_step.py", {"projection": "exact"}, False),
        # '//builtin/draft''s sheet: four views, the exact way where it is
        # reproducible - and 'projection' there may be the angle instead.
        ("render_draft.py", {"reproducible": True}, True),
        ("render_draft.py", {"reproducible": False}, False),
        ("render_draft.py", {"projection": "exact"}, True),
        ("render_draft.py", {"projection": "first", "reproducible": True}, True),
        ("render_draft.py", {"projection": "third", "reproducible": False}, False),
    ],
)
def test_which_runs_project_the_exact_way(script, request_, exact):
    impl = output.Implementation(output.RENDER, "x", {"path": script})
    assert output.projects_exactly(impl, request_) is exact


@pytest.fixture
def markers():
    """The timeout windows the code under test opened, as a daemon forwards them."""
    import logging

    from partcad_utils import logging_remote_server as remote_server

    saved = logging.getLogger("partcad").level
    events = []
    remote_server.init(events.append)
    try:
        yield lambda: [e for e in events if e["kind"] in ("timeout_start", "timeout_end")]
    finally:
        remote_server.fini()
        logging.getLogger("partcad").setLevel(saved)


@pytest.mark.cad
@pytest.mark.slow
def test_an_exact_projection_opens_a_window_the_client_waits_in_and_a_fast_one_none(washer, markers):
    """Silent for minutes on an assembly, so the client is told to wait, and why - not left to give up at five."""
    context, part, tmp_path = washer
    # Drawn, not read back from what another test drew: a window is opened around a run.
    config = pc.UserConfig()
    config.cache_bypass = True
    context = pc.Context(str(tmp_path), user_config=config)
    washer = (context, context.get_part("//:washer"), tmp_path)
    _export(washer, "dxf")
    opened = [marker for marker in markers() if marker["kind"] == "timeout_start"]
    assert len(opened) == 1 and opened[0]["seconds"] == output.PROJECTION_WINDOW_SECONDS
    assert opened[0]["reason"] == "projecting the 'dxf' file of washer exactly" and opened[0]["item"] == "washer"
    assert [marker["kind"] for marker in markers()] == ["timeout_start", "timeout_end"]

    context, part, tmp_path = washer
    asyncio.run(part.render_async(context, "svg", filepath=str(tmp_path / "picture.svg"), verb=output.RENDER))
    assert len(markers()) == 2


@pytest.mark.cad
@pytest.mark.slow
def test_a_real_exact_projection_makes_its_marker_and_leaves_none_behind(washer, monkeypatch):
    """Q7 (a), end to end: the marker appears while the sandbox projects, and is gone once the file is written."""
    from partcad import shape as shape_module

    context, part, tmp_path = washer
    config = pc.UserConfig()
    config.cache_bypass = True
    context = pc.Context(str(tmp_path), user_config=config)
    washer = (context, context.get_part("//:washer"), tmp_path)
    seen = []
    say = shape_module._say_exact_later

    def watching(shape, exact, markers=()):
        async def watch():
            while True:
                seen.extend(marker for marker in markers if os.path.exists(marker) and marker not in seen)
                await asyncio.sleep(0.01)

        task = asyncio.get_running_loop().create_task(watch())
        told = say(shape, exact, markers)

        class Both:
            def cancel(self):
                task.cancel()
                if told is not None:
                    told.cancel()

        return Both()

    monkeypatch.setattr(shape_module, "_say_exact_later", watching)
    path = _export(washer, "dxf")

    assert seen == [output.projecting_marker(path)]
    assert os.path.exists(path) and not os.path.exists(seen[0])
    assert not [name for name in os.listdir(tmp_path) if name.endswith(".projecting")]


@pytest.mark.cad
@pytest.mark.parametrize("format_name", ["svg", "dxf"])
@pytest.mark.parametrize("origin, up", [((0, 0, 100), [0.0, 1.0, 0.0]), ((0, 0, -100), [0.0, -1.0, 0.0])])
def test_a_part_seen_from_straight_above_or_below_is_drawn_as_the_top_or_bottom_view(tmp_path, format_name, origin, up):
    """Q13 (a): the default up (Z) lies along that line of sight, and OpenCASCADE refused it ("gp_Dir::Crossed()")."""
    import sys

    import build123d as b3d

    sys.path.insert(0, os.path.join(os.path.dirname(pc.__file__), "builtin", "render"))
    import render_dxf
    import render_svg

    writer = render_svg if format_name == "svg" else render_dxf
    result = writer.process(
        str(tmp_path / ("box." + format_name)),
        {"wrapped": b3d.Box(10, 20, 5).wrapped, "viewport_origin": list(origin), "scale": 1.0},
    )

    assert result["success"], result.get("exception")
    assert result["viewport"]["viewport_up"] == up


def test_an_up_across_the_line_of_sight_is_kept():
    import sys

    sys.path.insert(0, os.path.join(os.path.dirname(pc.__file__), "builtin", "render"))
    import render_svg

    assert render_svg.upright((100, -100, 100), (0, 0, 1)) == (0, 0, 1)
    assert render_svg.upright((0, 0, 100), (1, 0, 0)) == (1, 0, 0)
    assert render_svg.upright((100, 0, 0), (1, 0, 0)) == (0, 0, 1)


def _request_for(tmp_path, kwargs, declared="    width: 256\n    height: 192\n"):
    import shutil

    box = os.path.join(os.path.dirname(__file__), "..", "..", "..", "examples", "produce_part_brep", "box.brep")
    (tmp_path / "partcad.yaml").write_text(
        "parts:\n  box:\n    type: brep\n    path: box.brep\nrender:\n  png:\n" + declared
    )
    shutil.copy(box, tmp_path / "box.brep")
    ctx = pc.Context(str(tmp_path))
    part = ctx.get_part("//:box")
    impl, _ = part.output_getopts(ctx, "png", project=ctx.get_project("//"), verb=output.RENDER)
    return asyncio.run(part._output_request(ctx, {"brep": b""}, impl, kwargs))


def test_a_size_given_for_the_run_wins_over_the_sides_a_package_states(tmp_path):
    """Q13 (b): 'pc design render --size 1080p' of examples/feature_render drew its 256 by 192 regardless."""
    request = _request_for(tmp_path, {"size": "1080p"})

    assert request["size"] == "1080p"
    assert "width" not in request and "height" not in request


def test_a_side_given_for_the_run_as_well_still_says_its_side(tmp_path):
    request = _request_for(tmp_path, {"size": "1080p", "width": 640})

    assert request["width"] == 640 and "height" not in request


def test_without_a_size_for_the_run_the_package_s_sides_are_what_is_drawn(tmp_path):
    request = _request_for(tmp_path, {"size": None})

    assert request["width"] == 256 and request["height"] == 192


@pytest.mark.parametrize(
    "kind, types, said",
    [
        (
            "part",
            ["svg"],
            "projecting the 'svg' file exactly, with the hidden lines worked out from the part's surfaces",
        ),
        (
            "assembly",
            ["svg", "dxf"],
            "projecting the 'dxf' and 'svg' files exactly, with the hidden lines worked out from the "
            "assembly's surfaces: minutes rather than seconds for an assembly",
        ),
        (
            "part",
            ["drawing"],
            "projecting the 'drawing' file exactly, with the hidden lines worked out from the part's surfaces",
        ),
    ],
)
def test_an_exact_projection_is_said_once_of_what_the_object_is(kind, types, said):
    """A type called 'drawing' is not 'drawing drawing'; only an assembly takes minutes (M8)."""
    from types import SimpleNamespace

    from partcad import shape as shape_module

    outputs = [SimpleNamespace(impl=SimpleNamespace(format_name=name)) for name in types]
    assert shape_module._exact_projection(kind, outputs) == said
    assert said.count("drawing") <= 1
    assert ("minutes" in said) == (kind == "assembly")


def test_nothing_is_said_of_projecting_a_sketch(monkeypatch):
    """Q7 (a): drawn from its own curves, it has no hidden lines to wait for - so no timer, and nothing to cancel."""
    from types import SimpleNamespace

    from partcad import shape as shape_module

    said = []
    monkeypatch.setattr(shape_module.pc_logging, "info", lambda message, *args: said.append(message))
    monkeypatch.setattr(output, "EXACT_SAID_AFTER", 0.0)
    outline = SimpleNamespace(project_name="//p", name="outline", kind="sketch")
    outputs = [SimpleNamespace(impl=SimpleNamespace(format_name="dxf"))]

    async def run():
        told = shape_module._say_exact_later(outline, outputs, ["/nowhere"])
        await asyncio.sleep(0.1)
        return told

    assert asyncio.run(run()) is None
    assert said == []


def test_an_exact_projection_is_counted_from_when_it_begins_not_from_when_the_sandbox_starts(monkeypatch, tmp_path):
    """Q7 (a): a cold interpreter importing the CAD stack ran past the time before anything was projected.

    The seconds start when the sandbox makes the file its request names
    ('output.PROJECTING_KEY'), and a run that ends before the projection has
    run them says nothing however long it took to start.
    """
    from types import SimpleNamespace

    from partcad import shape as shape_module

    said = []
    monkeypatch.setattr(shape_module.pc_logging, "info", lambda message, *args: said.append(message))
    monkeypatch.setattr(output, "EXACT_SAID_AFTER", 0.1)
    monkeypatch.setattr(output, "PROJECTING_POLL", 0.01)
    plate = SimpleNamespace(project_name="//p", name="plate", kind="part")
    outputs = [SimpleNamespace(impl=SimpleNamespace(format_name="dxf"))]
    marker = str(tmp_path / output.projecting_marker("plate.dxf"))

    async def run(begins_after, ends_after):
        told = shape_module._say_exact_later(plate, outputs, [marker])
        try:
            if begins_after is not None:
                await asyncio.sleep(begins_after)
                open(marker, "w").close()
                await asyncio.sleep(ends_after)
            else:
                await asyncio.sleep(ends_after)
        finally:
            told.cancel()
            if os.path.exists(marker):
                os.unlink(marker)

    # Starting took three times the time, and the projection then ended sooner.
    asyncio.run(run(0.3, 0.02))
    assert said == []
    # Never began (a sandbox that died importing): nothing, however long.
    asyncio.run(run(None, 0.3))
    assert said == []
    # Began, and ran past it.
    asyncio.run(run(0.05, 0.3))
    assert said == [
        "//p:plate: projecting the 'dxf' file exactly, with the hidden lines worked out from the part's surfaces"
    ]


def test_the_marker_is_hidden_beside_the_file_it_is_for():
    assert output.projecting_marker(os.path.join("out", "plate.dxf")) == os.path.join("out", ".plate.dxf.projecting")


@pytest.mark.cad
def test_the_sandbox_makes_the_marker_once_as_the_exact_projection_begins(tmp_path):
    """The other half: 'wrapper_export' hands each file's marker over, and the projection makes it as it begins."""
    import sys

    import build123d as b3d

    wrappers = os.path.join(os.path.dirname(pc.__file__), "wrappers")
    sys.path.insert(0, wrappers)
    sys.path.insert(0, os.path.join(os.path.dirname(pc.__file__), "builtin", "render"))
    import projection
    import wrapper_common
    import wrapper_export

    assert wrapper_export.PROJECTING_KEY == output.PROJECTING_KEY
    marker = tmp_path / ".box.svg.projecting"
    try:
        wrapper_common.projecting = str(marker)
        projection.project(b3d.Box(10, 20, 5), (0, 0, 100), (0, 1, 0), (0, 0, 0), reproducible=False)
        assert not marker.exists(), "the polygonal projection is no exact one"
        projection.project(b3d.Box(10, 20, 5), (0, 0, 100), (0, 1, 0), (0, 0, 0), reproducible=True)
        assert marker.exists() and wrapper_common.projecting is None
        marker.unlink()
        projection.project(b3d.Box(10, 20, 5), (0, 0, 100), (0, 1, 0), (0, 0, 0), reproducible=True)
        assert not marker.exists(), "once a file"

        # Handed over by the wrapper for each file it writes, and cleared for one naming none.
        script = tmp_path / "said.py"
        script.write_text(
            "import wrapper_common\n"
            "open(path, 'w').write(str(wrapper_common.projecting))\n"
            "output = {'success': True}\n"
        )
        wrapper_export.process(str(script), str(tmp_path / "a.txt"), {})  # sanity: the script runs
        for request, expected in (({output.PROJECTING_KEY: str(marker)}, str(marker)), ({}, "None")):
            wrapper_common.projecting = "left over"
            result = wrapper_export.run(str(script), str(tmp_path / "said.txt"), request)
            assert result["success"], result
            assert (tmp_path / "said.txt").read_text() == expected
    finally:
        wrapper_common.projecting = None


def test_an_exact_projection_is_said_once_it_has_run_a_while_and_once_a_request(monkeypatch):
    """P6: said by a timer, once a projection has run past 'output.EXACT_SAID_AFTER' - not a line for every object and
    type as each starts - and once a request whatever else runs past it; a run that ends sooner says nothing."""
    from types import SimpleNamespace

    from partcad import shape as shape_module
    from partcad_utils import interruption

    said = []
    monkeypatch.setattr(shape_module.pc_logging, "info", lambda message, *args: said.append(message))
    monkeypatch.setattr(output, "EXACT_SAID_AFTER", 0.05)
    outputs = [SimpleNamespace(impl=SimpleNamespace(format_name="dxf"))]
    plate = SimpleNamespace(project_name="//p", name="plate", kind="part")
    pair = SimpleNamespace(project_name="//p", name="pair", kind="assembly")

    async def run(shape, seconds):
        told = shape_module._say_exact_later(shape, outputs)
        try:
            await asyncio.sleep(seconds)
        finally:
            told.cancel()

    async def request():
        await run(plate, 0.0)  # ends before the time: nothing
        await asyncio.gather(run(plate, 0.2), run(pair, 0.2))

    with interruption.serving(interruption.Scope()):
        asyncio.run(request())
    assert said == [
        "//p:plate: projecting the 'dxf' file exactly, with the hidden lines worked out from the part's surfaces"
    ]
    # Another request is told again.
    with interruption.serving(interruption.Scope()):
        asyncio.run(run(pair, 0.2))
    assert (
        len(said) == 2
        and said[1].startswith("//p:pair: ")
        and said[1].endswith("minutes rather than seconds for an assembly")
    )


def test_every_exact_projection_says_it_has_begun():
    """Q7 (a): an exact projection that made no marker would never be said, however long it ran.

    Every call into OpenCASCADE's exact hidden-line algorithm among the scripts
    PartCAD ships - build123d's 'project_to_viewport' or 'HLRBRep_Algo' itself -
    is preceded, within a few lines, by 'projection._begun()'.
    """
    root = os.path.dirname(pc.__file__)
    calls = []
    for directory in ("wrappers", "builtin"):
        for here, _dirs, files in os.walk(os.path.join(root, directory)):
            for name in files:
                if not name.endswith(".py"):
                    continue
                lines = open(os.path.join(here, name), encoding="utf-8").read().splitlines()
                for number, line in enumerate(lines):
                    code = line.split("#", 1)[0]
                    if "project_to_viewport(" in code or "HLRBRep_Algo()" in code:
                        before = lines[max(0, number - 8) : number]
                        calls.append((name, number + 1, any("_begun()" in previous for previous in before)))
    assert len(calls) >= 4, calls
    assert [call for call in calls if not call[2]] == []
