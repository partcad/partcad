#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`web/core/prerender.py`, which writes what PartCAD's website shows.

What it must not do is what is hardest to see in what it writes: an external
repository is a store or a model site of any size, and is described from its
declaration without being asked anything. So the class that asks one is replaced
here, and the example packages that declare one are exported.

Nothing here builds geometry: the drawing is replaced where it matters, and
left out ('--metadata-only') everywhere else.
"""

import importlib.util
import json
import pathlib

import pytest

from partcad import object_hash, project_external_repository, shape_envelope
from partcad.qual import receipt

ROOT = pathlib.Path(__file__).resolve().parents[2]
CORE = ROOT / "web" / "core"

PACKAGE = """
name: //site
desc: What the tests export
dependencies:
  aside: {type: local, path: aside}
  //elsewhere: {type: local, path: ../elsewhere}
parts:
  box:
    type: basic
    cuboid: [10, 10, 10]
    desc: A box
  same: {type: alias, source: ":box"}
  lost: {type: alias, source: "//site/nowhere:box"}
colors:
  signal: {display: "#FF0000"}
"""


@pytest.fixture(scope="module")
def prerender():
    spec = importlib.util.spec_from_file_location("partcad_prerender", CORE / "prerender.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def export(prerender, tmp_path):
    """Export a package: (the exit status, the index, a function reading a file written beside it)."""

    def run(workspace, package, *options):
        index, output = tmp_path / "out" / "index.json", tmp_path / "out" / "partcad"
        arguments = ["--workspace", str(workspace), "--package", package, "--index", str(index)]
        status = prerender.main([*arguments, "--output", str(output), *options])

        def read(url):
            return json.loads((tmp_path / "out" / url).read_text(encoding="utf-8"))

        return status, read("index.json"), read

    return run


@pytest.fixture
def site(tmp_path):
    root = tmp_path / "site"
    for folder, content in (("", PACKAGE), ("aside", "desc: Beside it"), ("../elsewhere", "desc: Not below the site")):
        (root / folder).mkdir(exist_ok=True)
        (root / folder / "partcad.yaml").write_text(content, encoding="utf-8")
    return root


@pytest.mark.parametrize("example", ["plugin_repository_basic", "plugin_repository_full", "plugin_repository_tree"])
def test_an_external_repository_is_described_and_never_opened(export, monkeypatch, example):
    opened = []

    def refuse(self, *_args, **_kwargs):
        opened.append(self)
        raise AssertionError("an external repository was opened")

    monkeypatch.setattr(project_external_repository.ProjectExternalRepository, "__init__", refuse)
    package = "//pub/examples/partcad/" + example
    status, index, _read = export(ROOT / "examples", package, "--metadata-only")
    assert status == 0
    assert opened == []
    node = index["children"]["/example"]
    assert node["package"] == package + "/example"
    assert node["external"]["plugin"].startswith(package + ":")
    assert node["desc"]
    assert "children" not in node and "parts" not in node


def test_only_what_is_below_the_exported_package_is_its_child(export, site, capsys):
    _status, index, _read = export(site, "//site", "--metadata-only")
    assert list(index["children"]) == ["/aside"]
    assert (index["name"], index["package"]) == ("/", "//site")
    # Declared by a name of its own: elsewhere in the tree, rather than a child that is missing.
    assert "elsewhere" not in capsys.readouterr().err


def test_a_workspace_with_no_name_is_exported_as_the_root(export, site):
    (site / "partcad.yaml").write_text(PACKAGE.replace("name: //site", ""), encoding="utf-8")
    status, index, read = export(site, "//", "--metadata-only", "--exclude", "//:lost", "--exclude", "//elsewhere")
    assert status == 0
    assert (index["name"], index["package"]) == ("/", "//")
    assert {name: node["name"] for name, node in index["children"].items()} == {"/aside": "/aside"}
    assert read(index["parts"]["box"]["data"])["object"] == "//:box"


def test_an_object_that_fails_is_reported_and_the_rest_is_written(export, site, capsys):
    status, index, read = export(site, "//site", "--metadata-only")
    assert status == 1
    assert index["parts"]["lost"]["error"] is True
    assert "error" not in index["parts"]["box"]
    assert read(index["parts"]["lost"]["data"])["errors"]
    assert "//site:lost" in capsys.readouterr().err


def test_what_uses_an_object_is_what_refers_to_it(export, site):
    _status, index, read = export(site, "//site", "--metadata-only")
    assert [row["name"] for row in read(index["parts"]["same"]["data"])["dependencies"]] == ["box"]
    assert [row["name"] for row in read(index["parts"]["box"]["data"])["usedBy"]] == ["same"]
    assert index["colors"]["signal"]["display"].upper().startswith("#FF0000")


def test_there_are_no_results_without_a_receipt(export, site):
    _status, index, read = export(site, "//site", "--metadata-only")
    assert "qualification" not in read(index["parts"]["box"]["data"])


@pytest.mark.parametrize("current", [True, False])
def test_a_receipt_is_shown_and_an_old_one_said_to_be_old(prerender, export, site, current):
    import asyncio

    import partcad as pc

    ctx = pc.Context(str(site))
    part = ctx.get_part("//site:box")
    digest = asyncio.run(object_hash.of_async(ctx, ctx.get_project("//site"), "part", "box", part))
    assert digest
    entry = {
        "kind": "part",
        "hash": digest if current else "0" * len(digest),
        "verdict": "failed",
        "tests": {"cad": {"verdict": "passed", "version": 1}, "//site:mine": {"verdict": "failed"}},
        "simulations": {"falls": {"verdict": "passed"}},
    }
    recorded = {"package": "//site", "hash": "0", "verdict": "failed", "objects": {"box": entry}}
    (site / receipt.DEFAULT_FILE).write_text(receipt.dumps(recorded), encoding="utf-8")

    _status, index, read = export(site, "//site", "--metadata-only")
    shown = read(index["parts"]["box"]["data"])["qualification"]
    assert shown["file"] == receipt.DEFAULT_FILE
    assert shown["current"] is current
    tests = {test["name"]: (test["verdict"], test["subtype"]) for test in shown["tests"]}
    assert tests == {"cad": ("passed", "basic"), "//site:mine": ("failed", "other")}
    assert shown["simulations"] == {"falls": "passed"}
    # The package has a receipt that says nothing of this one.
    assert read(index["parts"]["same"]["data"])["qualification"] == {"file": receipt.DEFAULT_FILE}


def test_a_shape_is_stored_once_and_drawn_again_only_when_it_changes(prerender, export, site, monkeypatch, tmp_path):
    drawn = []

    async def representation(self, kind, made):
        drawn.append(made.name)
        child = {"name": "x", "gltfRef": "a", "metadata": {"left": "out"}, "properties": {"color": "#112233", "n": 1}}
        return {"name": made.name, "assembly": [child, child], shape_envelope.KEY_GEOMETRY: {"a": b"glb"}}

    async def picture(self, made, stem):
        path = pathlib.Path(self.path(stem + ".svg"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<svg/>", encoding="utf-8")
        return stem + ".svg"

    monkeypatch.setattr(prerender.Exporter, "representation", representation)
    monkeypatch.setattr(prerender.Exporter, "picture", picture)
    monkeypatch.setattr(prerender.Exporter, "manufacturing", lambda *_args: _nothing())
    monkeypatch.setattr(prerender.cmf, "report_async", lambda *_args: _nothing())

    _status, index, read = export(site, "//site")
    assert index["parts"]["box"]["cover"] == "partcad/box.part.svg"
    tree = read(read(index["parts"]["box"]["data"])["model"])
    (digest,) = tree["sizes"]
    child = {"name": "x", "gltfRef": digest, "properties": {"color": "#112233"}}
    assert tree["root"]["assembly"] == [child, child]
    geometry = tmp_path / "out" / "partcad" / "geometry"
    assert [path.name for path in geometry.iterdir()] == [digest + ".glb"]
    assert "box" in drawn

    drawn.clear()
    (geometry / ("0" * 64 + ".glb")).write_bytes(b"stale")
    (geometry / "README").write_text("not ours", encoding="utf-8")
    export(site, "//site", "--prune")
    assert "box" not in drawn
    assert sorted(path.name for path in geometry.iterdir()) == sorted([digest + ".glb", "README"])
    export(site, "//site", "--force")
    assert "box" in drawn


def test_a_scene_that_waits_for_its_subject_has_no_picture_and_did_not_fail(prerender, export, tmp_path, monkeypatch):
    """The scene an analysis puts its subject in holds nothing by itself. So does a misspelled one, which failed."""

    async def representation(self, kind, made):
        return {"name": made.name}

    async def render_async(self, *_args, **_kwargs):
        """What a render of nothing does: it says so in the log, and writes no file."""

    monkeypatch.setattr(prerender.Exporter, "representation", representation)
    monkeypatch.setattr(prerender.Assembly, "render_async", render_async)
    site = tmp_path / "scenes"
    site.mkdir()
    (site / "partcad.yaml").write_text(
        "name: //scenes\nscenes:\n  road: {type: assy}\n  same: {type: alias, source: ':road'}\n  lost: {type: assy}\n",
        encoding="utf-8",
    )
    (site / "road.assy").write_text("links:\n", encoding="utf-8")
    (site / "lost.assy").write_text("link:\n", encoding="utf-8")

    status, index, read = export(site, "//scenes")
    assert status == 1
    for name in ("road", "same"):
        row = index["scenes"][name]
        assert "error" not in row and "cover" not in row
        assert "errors" not in read(row["data"])
    assert index["scenes"]["lost"]["error"] is True
    assert "picture" in read(index["scenes"]["lost"]["data"])["errors"]


async def _nothing():
    return None


def test_nothing_of_this_machine_and_no_credential_is_published(prerender, site):
    import partcad as pc

    clean = prerender.cleaner(pc.Context(str(site)))
    assert clean({"path": str(site / "box.py"), "apiKey": "x", "blob": b"x", "size": float("inf")}) == {
        "path": "<workspace>/box.py",
        "size": "inf",
    }


@pytest.mark.parametrize(
    "text, expected",
    [
        (r"C:\Users\ann\ws\parts\box.py", "<workspace>/parts/box.py"),
        ("C:/Users/ann/ws/parts/box.py", "<workspace>/parts/box.py"),
        (r"c:\users\Ann\ws", "<workspace>"),
        # What `str()` of an `OSError` says: the path as Python would write it.
        (r"No such file: 'C:\\Users\\ann\\ws\\a b\\box.py'", "No such file: '<workspace>/a b/box.py'"),
        (r"C:\Users\ann\ws\a.py: C:\Users\ann\b.py", "<workspace>/a.py: ~/b.py"),
        (r"\d+ of C:\Windows", r"\d+ of C:\Windows"),
    ],
)
def test_no_spelling_of_a_windows_path_names_the_user(prerender, text, expected):
    places = [(r"C:\Users\ann\ws", "<workspace>"), (r"C:\Users\ann", "~")]
    assert prerender.hide_places(text, places, windows=True) == expected


def test_a_backslash_is_a_character_of_a_name_elsewhere(prerender):
    assert prerender.hide_places(r"/home/ann/ws/a\b", [("/home/ann/ws", "<workspace>")], windows=False) == (
        r"<workspace>/a\b"
    )


@pytest.mark.parametrize(
    "name, expected",
    [("bolt", "bolt"), ("a/b", "a/b"), ("a b?#%", "a~20b~3f~23~25"), ("../x", "~2e~2e/x"), ("a:b", "a~3ab")],
)
def test_a_file_is_named_for_any_file_system_and_stays_inside(prerender, name, expected):
    assert prerender.file_name(name) == expected


def test_the_component_reads_what_is_written(prerender):
    source = (CORE / "src" / "content.ts").read_text(encoding="utf-8")
    assert "export const FORMAT = %d\n" % prerender.FORMAT in source
    for kind, section in prerender.KIND_SECTIONS.items():
        assert "  %s: { section: '%s'" % (kind, section) in source


def test_the_package_is_of_this_release():
    import partcad

    package = json.loads((CORE / "package.json").read_text(encoding="utf-8"))
    assert package["version"] == partcad.__version__
