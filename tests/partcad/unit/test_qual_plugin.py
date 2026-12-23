#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A qualification test a plugin supplies, run through 'wrappers/wrapper_qual.py' (see 'partcad.qual.plugin').

The plugin is a package's own: a 'qual:' section declaring one 'other' test, a
script that counts, and parts that declare it -- one it passes, one it fails, and
the mistakes a declaration can make.
"""

import asyncio
import os
import shutil

import pytest

import partcad as pc
from partcad.qual import registry, report

BOX = os.path.join(os.path.dirname(__file__), "..", "..", "..", "examples", "produce_part_brep", "box.brep")

PACKAGE = """
qual:
  tally:
    desc: Counts, and says whether the count is three
    path: tally.py
    subtype: other
    expected: 3
parts:
  right:
    type: brep
    path: box.brep
    qual:
      other:
        count:
          path: :tally
  wrong:
    type: brep
    path: box.brep
    qual:
      other:
        count:
          path: :tally
          expected: 2
  misplaced:
    type: brep
    path: box.brep
    qual:
      basic:
        count:
          path: :tally
  missing:
    type: brep
    path: box.brep
    qual:
      other:
        count:
          path: :nothing
  plain:
    type: brep
    path: box.brep
"""

SCRIPT = """
import os

def process(path, request):
    with open(os.path.join(path, "seen.txt"), "w") as stream:
        stream.write(request["subject"])
    ok = request["expected"] == 3
    return {
        "success": True,
        "passed": ok,
        "findings": [{"level": "info" if ok else "error", "text": "counted %s" % request["expected"]}],
        "report": {
            "title": "Tally",
            "verdict": "GO" if ok else "NO-GO",
            "rows": [{"severity": "info", "subject": request["subject"], "kind": request["subject_kind"]}],
        },
    }
"""


@pytest.fixture(autouse=True)
def _runs_of_the_test_s_own(tmp_path, monkeypatch):
    """The plugins' run directories in the test's own directory, never the user's '~/.partcad' - and nothing else moved.

    Every test here once had a state directory of its own, to keep its run
    directories out of '~/.partcad'; and with it a Python sandbox of its own,
    617 MB built for each test and left behind, 8.3 GB a run (review of stage
    6, L13). The sandbox, and the locks that keep two processes from building
    it at once, are where every other test has them; the run directories - the
    only thing these tests left in the state directory, a few KB - are the
    test's own.
    """
    from partcad.qual import plugin

    real = plugin.run_directory
    monkeypatch.setattr(
        plugin,
        "run_directory",
        lambda ctx, shape, name: os.path.join(str(tmp_path / "qual-runs"), os.path.basename(real(ctx, shape, name))),
    )


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    (tmp_path / "tally.py").write_text(SCRIPT)
    shutil.copy(BOX, tmp_path / "box.brep")
    config = pc.UserConfig()
    config.cache_bypass = True
    return pc.Context(str(tmp_path), user_config=config)


def _other(ctx, name, subtypes=("other",)):
    part = ctx.get_part("//:%s" % name)
    return {result.name: result for result in asyncio.run(report.run_async(ctx, part, subtypes=list(subtypes)))}


def test_a_declared_test_is_run_by_its_plugin_and_its_report_handed_on(ctx):
    count = _other(ctx, "right")["count"]
    assert (count.subtype, count.status) == ("other", report.PASSED)
    (handed,) = count.reports
    assert handed["title"] == "Tally" and handed["verdict"] == "GO"
    assert handed["rows"] == [
        {"severity": "info", "subject": "%s:right" % ctx.get_part("//:right").project_name, "kind": "part"}
    ]
    assert count.doc["applies"].startswith("the object that declares it")


def test_what_the_object_declares_overrides_the_plugins_default(ctx):
    count = _other(ctx, "wrong")["count"]
    assert count.status == report.FAILED
    assert {"level": "error", "text": "counted 2"} in count.findings
    assert count.reports[0]["verdict"] == "NO-GO"


def test_a_test_declared_under_another_subtype_than_its_plugin_supplies_fails_saying_where(ctx):
    count = _other(ctx, "misplaced", ("basic",))["count"]
    assert count.status == report.FAILED
    assert "declare it under 'qual: other:'" in count.findings[0]["text"]


def test_a_plugin_nobody_declares_fails_saying_what_there_is(ctx):
    count = _other(ctx, "missing")["count"]
    assert count.status == report.FAILED
    assert "declares no qualification plugin 'nothing'" in count.findings[0]["text"]
    assert "It declares: tally" in count.findings[0]["text"]


def test_an_object_that_declares_nothing_has_no_other_tests(ctx):
    assert _other(ctx, "plain") == {}


def test_a_package_walk_asks_each_object_what_it_declares(ctx):
    project = ctx.get_project("//")
    assert asyncio.run(project.test_async(ctx, subtypes=["other"], prefix="count")) is False


# --- What a plugin that reads a drawing is handed ---------------------------------

KEEPING = """
import os
import shutil

def process(path, request):
    shutil.copyfile(request["subject_file"], os.path.join(path, "handed" + os.path.splitext(request["subject_file"])[1]))
    return {"success": True, "passed": True, "findings": []}
"""

DRAWING_PACKAGE = """
qual:
  reads_svg:
    path: keep.py
    subtype: other
    format: svg
  reads_dxf:
    path: keep.py
    subtype: other
    format: dxf
  reads_png:
    path: keep.py
    subtype: other
    format: png
parts:
  box:
    type: brep
    path: box.brep
    qual:
      other:
        svg:
          path: :reads_svg
        dxf:
          path: :reads_dxf
        png:
          path: :reads_png
"""


@pytest.mark.slow
@pytest.mark.parametrize("format_name", ["svg", "dxf"])
def test_a_plugin_that_reads_a_drawing_is_handed_the_export_and_no_credit_line(tmp_path, format_name):
    """The object's own data, for a test to judge: every layer, what the object is, at its size - not the picture.

    It was handed the render: everything on one layer, "Rendered by PartCAD" as
    28 polylines of a DXF, and an SVG fitted to a picture's size.
    """
    from partcad.qual import plugin

    (tmp_path / "partcad.yaml").write_text(DRAWING_PACKAGE)
    (tmp_path / "keep.py").write_text(KEEPING)
    shutil.copy(BOX, tmp_path / "box.brep")
    config = pc.UserConfig()
    config.cache_bypass = True
    context = pc.Context(str(tmp_path), user_config=config)

    results = _other(context, "box")
    assert results[format_name].status == report.PASSED, results[format_name].doc
    handed = os.path.join(
        plugin.run_directory(context, context.get_part("//:box"), format_name), "handed." + format_name
    )
    text = open(handed, encoding="utf-8", errors="replace").read()

    if format_name == "svg":
        assert "partcad-object" in text and "partcad-credit" not in text
        assert 'id="Drawing"' not in text
    else:
        import ezdxf

        layers = {entity.dxf.layer for entity in ezdxf.readfile(handed).modelspace()}
        assert layers and layers != {"0"}
        assert "PARTCAD_NAME" in text
        assert not any(entity.dxftype() == "LWPOLYLINE" for entity in ezdxf.readfile(handed).modelspace())


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links")
def test_a_link_left_in_place_of_a_run_directory_is_removed_and_not_written_through(tmp_path, caplog):
    """Q1: 'rmtree' then 'makedirs' left a link to a directory in place, and the plugin wrote through it."""
    import logging

    from partcad.qual import plugin

    package = tmp_path / "package"
    package.mkdir()
    (package / "partcad.yaml").write_text(PACKAGE)
    (package / "tally.py").write_text(SCRIPT)
    shutil.copy(BOX, package / "box.brep")
    config = pc.UserConfig()
    config.cache_bypass = True
    context = pc.Context(str(package), user_config=config)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "precious").write_text("the user's")
    where = plugin.run_directory(context, context.get_part("//:right"), "count")
    os.makedirs(os.path.dirname(where))
    os.symlink(victim, where)

    with caplog.at_level(logging.WARNING):
        count = _other(context, "right")["count"]

    assert count.status == report.PASSED
    assert os.listdir(victim) == ["precious"]
    assert not os.path.islink(where) and os.path.isfile(os.path.join(where, "seen.txt"))
    assert "its run directory had been replaced by a link or a file, which was removed and not followed" in caplog.text


@pytest.mark.slow
@pytest.mark.cad
def test_d2_a_plugin_that_reads_a_picture_is_handed_it_without_the_credit_line(tmp_path):
    """A picture is a render, which carries the line unless it is told not to: the plugin's export tells it.

    The survivor D2 of the review of stage 3 part A: an SVG or a DXF is handed as the export, which carries no
    line whatever the request says, so only a picture shows whether the plugin's request says no.
    """
    from PIL import Image

    from partcad import output
    from partcad.qual import plugin

    (tmp_path / "partcad.yaml").write_text(DRAWING_PACKAGE)
    (tmp_path / "keep.py").write_text(KEEPING)
    shutil.copy(BOX, tmp_path / "box.brep")
    config = pc.UserConfig()
    config.cache_bypass = True
    context = pc.Context(str(tmp_path), user_config=config)

    results = _other(context, "box")
    assert results["png"].status == report.PASSED, results["png"].doc
    handed = os.path.join(plugin.run_directory(context, context.get_part("//:box"), "png"), "handed.png")
    plain, credited = str(tmp_path / "plain.png"), str(tmp_path / "credited.png")
    part = context.get_part("//:box")
    asyncio.run(part.render_async(context, "png", filepath=plain, verb=output.RENDER, **{output.CREDIT_KEY: False}))
    asyncio.run(part.render_async(context, "png", filepath=credited, verb=output.RENDER))

    def pixels(path):
        return list(Image.open(path).convert("RGBA").getdata())

    assert pixels(handed) == pixels(plain)
    assert pixels(handed) != pixels(credited)


# --- S1 of the review of the stage-3 fixes: the run directory is the one opened -------
#
# The subject was exported into the run directory by its path, after the
# directory was emptied: with the path swapped for a link by a process an
# earlier run left behind, PartCAD wrote the object into whatever the link
# named. It is now written into a directory of PartCAD's own and copied into the
# run directory as it is held open ('records.put_tree'), and the check is not
# started on a path that no longer names it.

SUBJECT_PACKAGE = """
qual:
  tally:
    path: tally.py
    subtype: other
    format: stl
    expected: 3
parts:
  right:
    type: brep
    path: box.brep
    qual:
      other:
        count:
          path: :tally
"""


def _subject_ctx(tmp_path, monkeypatch):
    from partcad.shape import Shape

    package = tmp_path / "package"
    package.mkdir()
    (package / "partcad.yaml").write_text(SUBJECT_PACKAGE)
    (package / "tally.py").write_text(SCRIPT)
    shutil.copy(BOX, package / "box.brep")
    config = pc.UserConfig()
    config.cache_bypass = True
    asked = []

    async def render_async(self, ctx, format_name, project=None, filepath=None, **kwargs):
        asked.append(filepath)
        with open(filepath, "w") as f:
            f.write("solid box\nendsolid box\n")
        return {}

    monkeypatch.setattr(Shape, "render_async", render_async)
    return pc.Context(str(package), user_config=config), asked


def test_the_subject_is_written_outside_the_run_directory_and_copied_into_the_one_opened(tmp_path, monkeypatch):
    from partcad.qual import plugin

    context, asked = _subject_ctx(tmp_path, monkeypatch)

    count = _other(context, "right")["count"]

    assert count.status == report.PASSED, count.doc
    where = plugin.run_directory(context, context.get_part("//:right"), "count")
    (exported,) = asked
    assert not os.path.abspath(exported).startswith(os.path.abspath(where) + os.sep)
    assert open(os.path.join(where, "subject.stl")).read().startswith("solid box")
    assert os.path.isfile(os.path.join(where, "seen.txt"))


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolic links, and descriptors")
@pytest.mark.parametrize("how", ["renamed", "removed"])
def test_a_run_directory_swapped_as_the_subject_goes_in_reaches_nothing_and_the_check_is_not_run(
    tmp_path, monkeypatch, how
):
    from partcad import records

    context, _asked = _subject_ctx(tmp_path, monkeypatch)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "precious").write_text("the user's")
    real = records.put_tree
    swapped = []

    def swap_then(directory, source):
        if not swapped:
            swapped.append(str(directory))
            if how == "renamed":
                os.rename(str(directory), str(directory) + ".aside")
            else:
                shutil.rmtree(str(directory))
            os.symlink(victim, str(directory))
        return real(directory, source)

    monkeypatch.setattr(records, "put_tree", swap_then)

    count = _other(context, "right")["count"]

    assert swapped
    assert os.listdir(victim) == ["precious"]
    assert count.status != report.PASSED


def test_the_object_s_own_export_block_is_in_the_key_of_a_verdict_on_its_export(tmp_path, monkeypatch):
    """The shape's key leaves its 'export:' out; a check handed that export keys on it instead.

    Another tolerance is another file to judge, and so another verdict - while the
    part itself, which the block does not change, keeps its key.
    """
    import asyncio

    from partcad.qual import registry

    context, _asked = _subject_ctx(tmp_path, monkeypatch)
    part = context.get_part("//:right")
    (check,) = [q for q in registry.declared(part, ["other"]) if q.name == "count"]
    before = asyncio.run(check.cache_key_suffix(context, part))
    shape_key = part.get_cache_key()

    part.config["export"] = {"stl": {"tolerance": 0.5}}
    assert asyncio.run(check.cache_key_suffix(context, part)) != before
    # And the shape's key - copied at creation - is the same for a part read
    # again with the block written in.
    (tmp_path / "package" / "partcad.yaml").write_text(
        SUBJECT_PACKAGE.replace("    type: brep\n", "    type: brep\n    export: {stl: {tolerance: 0.5}}\n")
    )
    again = pc.Context(str(tmp_path / "package"), user_config=context.user_config)
    assert again.get_part("//:right").get_cache_key() == shape_key


def _identity(tmp_path, name, package=PACKAGE, script=SCRIPT):
    """What the check 'count' of the object 'name' is, in a package written afresh."""
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "partcad.yaml").write_text(package)
    (tmp_path / "tally.py").write_text(script)
    shutil.copy(BOX, tmp_path / "box.brep")
    ctx = pc.Context(str(tmp_path))
    part = ctx.get_part("//:%s" % name)
    (check,) = [test for test in registry.for_shape(registry.builtin(), part) if test.name == "count"]
    return asyncio.run(check.identity_async(ctx, part))


def test_a_check_of_a_plugin_is_told_by_the_plugin_s_hash(tmp_path):
    """In the place of the version PartCAD's own checks have: a plugin has no number anybody has to remember to move."""
    right = _identity(tmp_path / "a", "right")
    assert sorted(right) == ["hash", "plugin"]
    assert _identity(tmp_path / "b", "right") == right

    # Its code edited, or its declaration, is another plugin, and another test.
    for name, changed in {
        "code": {"script": SCRIPT + "\n# edited\n"},
        "declaration": {"package": PACKAGE.replace("expected: 3", "expected: 4", 1)},
    }.items():
        edited = _identity(tmp_path / name, "right", **changed)
        assert edited["plugin"] != right["plugin"] and edited["hash"] != right["hash"], name

    # What an object asks of it is the test's alone.
    wrong = _identity(tmp_path / "c", "wrong")
    assert wrong["plugin"] == right["plugin"] and wrong["hash"] != right["hash"]


def test_a_check_whose_plugin_is_not_there_has_no_hash(tmp_path):
    assert _identity(tmp_path / "a", "missing")["hash"] is None
