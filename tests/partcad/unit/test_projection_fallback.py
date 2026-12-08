#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A projection asked for the exact way, whose sandbox crashes, is drawn the polygonal way.

OpenCASCADE's exact hidden-line algorithm reads past the end of an array
(Open-Cascade-SAS/OCCT#1546) and can take the sandbox down with it, at random,
on a model with many edges. A file type that says 'projection: exact' -- PartCAD's
own 'dxf' does, unless it is told otherwise -- is therefore not failed when its sandbox dies of a fault
in native code: it is drawn again with 'projection: polygonal', with a warning
saying what crashed, why, and what the file lost, and that file is not
remembered in the cache (see 'output.projection_fallback').

The implementation here is a script of the test's own, which dies the way it is
told to whenever it is asked for the exact projection; the wrapper is the real
one, run by this interpreter, and only the runtime around it is a stand-in. No
CAD sandbox is needed.
"""

import asyncio
import logging
import os
import signal
import subprocess
import sys
import textwrap
import types

import pytest

import partcad as pc
from partcad import output, process_crash, process_output, runtime
from partcad.cache import Cache

# Writes down every projection it is asked for, and dies the way 'die' says when
# it draws the exact one -- which it does as 'render_svg.exact_projection' says:
# when asked to, or, asked for neither, when the file is reproducible.
# 'container' dies as a container reports a segfault (128 plus the signal),
# 'signal' by a real SIGSEGV, 'exit' by a failure that is no fault. What 'says'
# holds is handed back as the file's own warnings, as it was given.
DRAW = textwrap.dedent("""
    import os
    import signal


    def process(path, request):
        projection = request.get("projection")
        with open(request["log"], "a") as f:
            f.write("%s\\n" % projection)
        if projection == "exact" or (projection is None and request.get("reproducible")):
            how = request.get("die", "container")
            if how == "signal":
                os.kill(os.getpid(), signal.SIGSEGV)
            os._exit(3 if how == "exit" else 128 + 11)
        with open(path, "w") as f:
            f.write("drawn %s" % projection)
        result = {"success": True, "files": []}
        if request.get("says"):
            result["warnings"] = request["says"]
        return result
    """)


class _Sandbox:
    """A Python runtime that runs what it is asked with this interpreter, and keeps count."""

    EXCHANGES_FILES = False

    def __init__(self):
        self.calls = []

    def get_session(self, name):
        return {"name": name, "path": None, "dirty": False, "deps": [], "missing": []}

    async def prepare_for_package(self, project, session=None):
        pass

    async def ensure_async(self, python_package, session=None, path=None, force=False):
        pass

    async def run_async(self, cmd, stdin="", session=None, **_kwargs):
        data = runtime.stdin_bytes(stdin)
        cmd = [part for part in cmd if part != "python"]
        self.calls.append(cmd)
        finished = await asyncio.to_thread(subprocess.run, [sys.executable, *cmd], input=data, capture_output=True)
        stderr = process_output.decode(finished.stderr)
        return finished.returncode, process_output.answer(finished.stdout), stderr if finished.returncode else ""


@pytest.fixture
def package(tmp_path, monkeypatch):
    """A part whose 'drawing' file type is 'draw.py', declared with what the test says."""
    sandbox = _Sandbox()
    log = tmp_path / "asked.log"

    def make(fields, together=""):
        root = tmp_path / "package"
        root.mkdir(exist_ok=True)
        (root / "partcad.yaml").write_text(
            "name: //drawings\nparts:\n  bracket:\n    type: step\n    path: bracket.step\nrender:\n"
            "  drawing: {path: draw.py, extension: drawing, log: '%s', %s}\n%s"
            % (str(log).replace("\\", "/"), fields, together)
        )
        (root / "draw.py").write_text(DRAW)
        (root / "bracket.step").write_text("ISO-10303-21; bracket")
        ctx = pc.Context(str(root))
        ctx.cache_artifacts = Cache(
            "artifacts",
            types.SimpleNamespace(
                cache=True,
                internal_state_dir=str(tmp_path / "state"),
                cache_min_entry_size=1,
                cache_max_entry_size=10 * 1024 * 1024,
            ),
        )
        monkeypatch.setattr(ctx, "get_python_runtime", lambda version=None, image=None: sandbox)
        return ctx

    async def get_wrapped(self, _ctx):
        # A tree with no geometry in it: the wrapper decodes nothing.
        return {"name": self.name, "label": None}

    monkeypatch.setattr(pc.shape.Shape, "get_wrapped", get_wrapped)

    def asked():
        return log.read_text().split() if log.exists() else []

    return make, sandbox, tmp_path / "out", asked


def _render(ctx, out, formats="drawing"):
    part = ctx.get_part("//:bracket")
    return asyncio.run(part.render_async(ctx, formats, output_dir=str(out)))


def _drawing(out):
    with open(os.path.join(str(out), "bracket.drawing")) as f:
        return f.read()


def _warnings(caplog):
    return [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]


def test_a_file_whose_exact_projection_crashed_is_drawn_the_polygonal_way_and_says_why(package, caplog):
    make, sandbox, out, asked = package
    ctx = make("projection: exact")

    with caplog.at_level(logging.WARNING):
        _render(ctx, out)

    assert asked() == ["exact", "polygonal"]
    assert _drawing(out) == "drawn polygonal"
    (warning,) = [message for message in _warnings(caplog) if "polygonal hidden-line projection" in message]
    # What happened, why, and what it cost this file -- and what to do about it.
    assert "The DRAWING was drawn with the polygonal hidden-line projection instead of the exact one" in warning
    assert "crashed (exit code 139: killed by signal 11 (SIGSEGV))" in warning
    assert "Open-Cascade-SAS/OCCT#1546" in warning
    assert "chains of short straight lines" in warning
    assert "'projection: polygonal'" in warning
    # It was not asked for reproducibly, so nothing is said about that.
    assert "not reproducible" not in warning


def test_a_drawing_that_fell_back_is_not_remembered(package):
    """The crash is intermittent: the next render tries the exact way again rather than being handed the fallback."""
    make, sandbox, out, asked = package
    ctx = make("projection: exact")

    _render(ctx, out)
    os.remove(os.path.join(str(out), "bracket.drawing"))
    _render(ctx, out)

    assert asked() == ["exact", "polygonal", "exact", "polygonal"]
    assert len(sandbox.calls) == 4


def test_a_reproducible_drawing_that_fell_back_is_told_it_is_not_reproducible(package, caplog):
    make, sandbox, out, asked = package
    ctx = make("projection: exact, reproducible: true")

    with caplog.at_level(logging.WARNING):
        _render(ctx, out)

    assert _drawing(out) == "drawn polygonal"
    assert any("it is not reproducible" in message for message in _warnings(caplog))


def test_a_file_that_fell_back_keeps_a_warning_it_gave_as_one_string(package, caplog):
    """A file's warnings are one string or a list of them ('output.messages'); the fallback's joins either."""
    make, sandbox, out, asked = package
    ctx = make("projection: exact, says: 'the title block was left out'")

    with caplog.at_level(logging.WARNING):
        _render(ctx, out)

    assert _drawing(out) == "drawn polygonal"
    warnings = _warnings(caplog)
    assert any("the title block was left out" in message for message in warnings), warnings
    assert any("polygonal hidden-line projection" in message for message in warnings), warnings


@pytest.mark.skipif(os.name == "nt", reason="a sandbox is killed here by a POSIX signal")
def test_a_real_segfault_is_one_too(package, caplog):
    make, sandbox, out, asked = package
    ctx = make("projection: exact, die: signal")

    with caplog.at_level(logging.WARNING):
        _render(ctx, out)

    assert _drawing(out) == "drawn polygonal"
    assert any("crashed (killed by signal 11 (SIGSEGV))" in message for message in _warnings(caplog))


def test_a_failure_that_is_no_crash_is_reported_as_it_is(package):
    """Only a fault in native code is what the polygonal projection gets around; anything else would fail again."""
    make, sandbox, out, asked = package
    ctx = make("projection: exact, die: exit")

    with pytest.raises(Exception, match="Failed to execute command"):
        _render(ctx, out)
    assert asked() == ["exact"]


def test_a_file_that_did_not_say_exact_is_not_drawn_again(package):
    """Drawn exact only because it is reproducible, it fails: a drawing kept to be compared is not drawn otherwise."""
    make, sandbox, out, asked = package
    ctx = make("reproducible: true")

    with pytest.raises(Exception, match="Failed to execute command"):
        _render(ctx, out)
    assert asked() == ["None"]


def test_a_file_written_with_others_falls_back_on_its_own(package, caplog):
    """The call writing several dies on the exact one; the others are answered and it is drawn again alone, then polygonal."""
    make, sandbox, out, asked = package
    ctx = make(
        "projection: exact",
        together="  other: {path: draw.py, extension: other, log: '%s', projection: polygonal}\n"
        % str(out.parent / "asked.log").replace("\\", "/"),
    )

    with caplog.at_level(logging.WARNING):
        results = _render(ctx, out, ["other", "drawing"])

    assert all(result["success"] for result in results.values())
    assert _drawing(out) == "drawn polygonal"
    with open(os.path.join(str(out), "bracket.other")) as f:
        assert f.read() == "drawn polygonal"
    # The call of both, and then one file at a time: the drawing alone the
    # exact way and alone the polygonal way, and the other alone if the call of
    # both died before it got to it.
    files = [(len(call) - 1) // 3 for call in sandbox.calls]
    assert files[0] == 2 and set(files[1:]) == {1} and len(files) in (3, 4), files
    assert sum("polygonal hidden-line projection" in message for message in _warnings(caplog)) == 1


def test_the_request_to_fall_back_with_asks_for_polygonal_and_nothing_else_changes():
    request = {"projection": "exact", "reproducible": True, "viewport_up": [0, 1, 0]}

    retry = output.projection_fallback(request)

    assert retry == dict(request, projection="polygonal")
    assert request["projection"] == "exact"
    assert output.projection_fallback({"projection": "polygonal"}) is None
    assert output.projection_fallback({"reproducible": True}) is None


@pytest.mark.parametrize(
    "returncode, fault",
    [
        (-signal.SIGSEGV, True),
        (128 + signal.SIGSEGV, True),
        (128 + signal.SIGABRT, True),
        (0xC0000005, True),
        (-signal.SIGTERM if hasattr(signal, "SIGTERM") else -15, False),
        (128 + 9, False),
        (1, False),
        (3, False),
        (None, False),
    ],
)
def test_a_native_fault_is_recognised_however_it_is_reported(returncode, fault):
    assert process_crash.native_fault(returncode) is fault


def test_a_fault_a_container_reported_is_named_by_its_signal():
    assert process_crash.describe_native_fault(139) == "exit code 139: killed by signal 11 (SIGSEGV)"
    assert process_crash.describe_native_fault(-11) == "killed by signal 11 (SIGSEGV)"
    assert process_crash.describe_native_fault(3) == "exit code 3"


def _builtin(ctx, format_name, layer=None):
    """The implementation of 'format_name' a package re-tuning the built-in one with 'layer' gets."""
    config = output.stamp(output.normalize(output.builtin_formats(ctx, output.RENDER)[format_name]), "//builtin/render")
    return output.Implementation(output.RENDER, format_name, output.merge(config, layer or {}))


def test_the_builtin_dxf_asks_for_the_exact_projection():
    ctx = pc.init("examples")
    assert output.implied_projection(_builtin(ctx, "dxf")) == "exact"
    # Re-tuned rather than replaced, it is still PartCAD's DXF.
    assert output.implied_projection(_builtin(ctx, "dxf", {"line_weight": 2.0})) == "exact"
    # And the pictures leave it to 'reproducible', as they always have.
    for name in ("svg", "png", "jpeg"):
        assert output.implied_projection(_builtin(ctx, name)) is None


def test_the_builtin_dxf_does_not_declare_its_projection_for_every_dxf():
    """'//builtin/render' declares none: what it declares is layered under another package's 'dxf' too."""
    ctx = pc.init("examples")
    for name in ("dxf", "svg", "png", "jpeg"):
        assert output.PROJECTION_KEY not in output.builtin_formats(ctx, output.RENDER)[name]


def test_a_dxf_another_implementation_writes_is_not_told_which_projection(package):
    """A package that writes its own 'dxf' is handed no 'projection' it did not ask for.

    That is what a technical drawing published as '//pub/feature/render/draftwright'
    was handed, as the built-in 'dxf''s 'projection: exact', and it read the
    word as first- or third-angle projection: the drawing failed.
    """
    make, sandbox, out, asked = package
    ctx = make(
        "projection: polygonal",
        together="  dxf: {path: draw.py, extension: dxf, log: '%s'}\n"
        % str(out.parent / "asked.log").replace("\\", "/"),
    )

    _render(ctx, out, "dxf")

    assert asked() == ["None"]
    with open(os.path.join(str(out), "bracket.dxf")) as f:
        assert f.read() == "drawn None"
