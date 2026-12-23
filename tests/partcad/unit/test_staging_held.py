#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A directory PartCAD makes for code it runs to write into, held through its descriptor ('records.staging').

The attack it is for: code PartCAD ran leaves a process behind (or runs in a
container with the directory's parent bound in), renames the directory away
and puts a link to somebody else's directory in its place between the moment
it is made and the moment it is read. Whatever is written through the link
then lands there; what PartCAD reads back, copies into a record or removes is
the directory it made, through its descriptor - so nothing of where the link
points is ever read, copied or removed, and a run whose directory was swapped
is refused, saying so.
"""

import asyncio
import os
import shutil

import pytest

import partcad as pc
from partcad import output, records, shape, simulation

pytestmark = pytest.mark.skipif(
    not hasattr(os, "symlink") or not records._BY_DIRECTORY, reason="symbolic links, and descriptors"
)


@pytest.fixture
def victim(tmp_path):
    """Somebody else's directory, which nothing PartCAD does may read, copy, write or remove."""
    place = tmp_path / "victim"
    (place / "dir").mkdir(parents=True)
    (place / "private.txt").write_text("the user's secret")
    (place / "scene.pth").write_text("the user's path file")
    (place / "dir" / "scene.txt").write_text("the user's scene")
    return place


def _victim_untouched(victim):
    assert (victim / "private.txt").read_text() == "the user's secret"
    assert (victim / "scene.pth").read_text() == "the user's path file"
    assert sorted(os.listdir(victim)) == ["dir", "private.txt", "scene.pth"]


def _swap(path, victim):
    """What a process left behind does: the directory renamed away, and a link to the victim in its place."""
    os.rename(str(path), str(path) + ".aside")
    os.symlink(str(victim), str(path))
    return str(path) + ".aside"


def test_a_staging_directory_is_made_private_empty_and_held_and_removed_after():
    with records.staging("partcad-test-") as held:
        assert isinstance(held, records.Staged) and held.fd is not None
        status = os.lstat(str(held))
        assert oct(status.st_mode & 0o777) == oct(0o700)
        assert os.listdir(str(held)) == []
        assert records.holder(os.path.join(str(held), "a", "b.txt")) == (held, "a/b.txt")
        with open(os.path.join(str(held), "written.txt"), "w") as f:
            f.write("by path, as code PartCAD runs writes")
        assert records.read_written(os.path.join(str(held), "written.txt")) == b"by path, as code PartCAD runs writes"
        assert held.still_there()
    assert not os.path.exists(str(held))
    assert records.holder(os.path.join(str(held), "written.txt")) == (None, None)
    assert held.closed


def test_what_is_written_through_a_link_swapped_in_is_not_read_copied_or_removed(tmp_path, victim):
    record = tmp_path / "state" / "records" / "run"
    with records.opened(str(record)) as opened:
        with records.staging("partcad-test-") as held:
            with open(os.path.join(str(held), "mine.txt"), "w") as f:
                f.write("written before the swap")
            aside = _swap(held, victim)
            # What the code goes on to write by the path lands in the victim.
            with open(os.path.join(str(held), "scene.txt"), "w") as f:
                f.write("written through the link")

            assert not held.still_there()
            # Read back through what is held: the victim's files are not there.
            assert records.read_written(os.path.join(str(held), "private.txt")) is None
            assert records.read_written(os.path.join(str(held), "scene.txt")) is None
            assert records.read_written(os.path.join(str(held), "mine.txt")) == b"written before the swap"
            records.put_tree(opened, held)
            assert sorted(records.regular_files(opened)) == ["mine.txt"]
        # Left as it was found: the link, and through it the victim.
        assert os.path.islink(str(held))
        assert (victim / "scene.txt").read_text() == "written through the link"
        (victim / "scene.txt").unlink()
        _victim_untouched(victim)
        # And the directory that was made is emptied through its descriptor.
        assert os.listdir(aside) == []


def test_a_directory_swapped_in_is_not_read_and_is_not_removed(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "planted.txt").write_text("somebody else's")
    with records.staging("partcad-test-") as held:
        os.rename(str(held), str(tmp_path / "aside"))
        os.rename(str(other), str(held))
        assert not held.still_there()
        assert records.read_written(os.path.join(str(held), "planted.txt")) is None
    assert (tmp_path / "aside").is_dir() and os.listdir(str(tmp_path / "aside")) == []
    assert open(os.path.join(str(held), "planted.txt")).read() == "somebody else's"
    shutil.rmtree(str(held))


@pytest.mark.parametrize("kind", ["link", "fifo", "directory"])
def test_a_link_or_anything_but_a_file_where_the_output_should_be_is_not_read(tmp_path, victim, kind):
    with records.staging("partcad-test-") as held:
        where = os.path.join(str(held), "out.png")
        if kind == "link":
            os.symlink(str(victim / "private.txt"), where)
        elif kind == "fifo":
            os.mkfifo(where)
        else:
            os.mkdir(where)
        assert records.open_written(where) is None
        assert not records.is_written_file(where)
        record = tmp_path / "state" / "records" / "run"
        with records.opened(str(record)) as opened:
            records.put_tree(opened, held)
            assert records.regular_files(opened) == []
    _victim_untouched(victim)


def test_outside_every_held_directory_a_link_where_the_output_should_be_is_not_read(tmp_path, victim):
    where = tmp_path / "out.png"
    os.symlink(str(victim / "private.txt"), str(where))
    assert records.open_written(str(where)) is None
    (tmp_path / "real.png").write_bytes(b"\x89PNG")
    assert records.read_written(str(tmp_path / "real.png")) == b"\x89PNG"


@pytest.mark.parametrize("what", ["link", "full", "shared"])
def test_a_directory_not_the_one_just_made_is_refused_before_anything_is_written(tmp_path, monkeypatch, victim, what):
    import tempfile

    made = tmp_path / "made"

    def mkdtemp(prefix=None, dir=None):
        if what == "link":
            os.symlink(str(victim), str(made))
        else:
            made.mkdir(mode=0o755 if what == "shared" else 0o700)
            os.chmod(str(made), 0o755 if what == "shared" else 0o700)
            if what == "full":
                (made / "planted.txt").write_text("x")
        return str(made)

    monkeypatch.setattr(tempfile, "mkdtemp", mkdtemp)
    with pytest.raises(records.NotARecord):
        with records.staging("partcad-test-"):
            pass
    _victim_untouched(victim)


def _store(tmp_path):
    """A files-only cache of the test's own (as 'test_cache_artifacts' makes one)."""
    import types

    from partcad.cache import Cache

    config = types.SimpleNamespace(
        cache=True,
        internal_state_dir=str(tmp_path / "state"),
        cache_min_entry_size=1,
        cache_max_entry_size=10 * 1024 * 1024,
    )
    return Cache("artifacts", config)


def test_a_cached_file_put_back_into_a_held_directory_goes_through_it(tmp_path, victim):
    """The exporter's cache restores its file by the path it is asked for: into what is held, never through a swap."""
    from partcad import cache_artifacts
    from partcad.cache_hash import CacheHash

    store = _store(tmp_path)
    key = CacheHash("staging test", cache=store)
    key.add_string("a scene")
    source = tmp_path / "source.txt"
    source.write_text("the cached scene")
    assert asyncio.run(cache_artifacts.store_async(store, key, {"success": True}, files={"render": str(source)}))

    with records.staging("partcad-test-") as held:
        aside = _swap(held, victim)
        target = os.path.join(str(held), "dir", "scene.txt")
        found = asyncio.run(cache_artifacts.restore_async(store, key, files={"render": target}))
        assert found is not None
        assert open(os.path.join(aside, "dir", "scene.txt")).read() == "the cached scene"
        assert (victim / "dir" / "scene.txt").read_text() == "the user's scene"
    _victim_untouched(victim)


def test_a_file_stored_from_a_swapped_directory_is_not_the_victim_s(tmp_path, victim):
    from partcad import cache_artifacts
    from partcad.cache_hash import CacheHash

    store = _store(tmp_path)
    key = CacheHash("staging test", cache=store)
    key.add_string("a stored scene")
    with records.staging("partcad-test-") as held:
        _swap(held, victim)
        stored = asyncio.run(
            cache_artifacts.store_async(
                store, key, {"success": True}, files={"render": os.path.join(held, "private.txt")}
            )
        )
    assert not stored
    assert asyncio.run(cache_artifacts.restore_async(store, key, files={"render": str(tmp_path / "x")})) is None


def test_a_write_back_into_a_held_directory_goes_through_it_and_never_through_a_link(tmp_path, victim):
    """What a sandbox that is sent files sends back, for a file and for a directory, written through what is held."""
    from partcad_utils import container_files

    with records.staging("partcad-test-") as held:
        aside = _swap(held, victim)
        name = records.held_file(os.path.join(str(held), "dir", "scene.txt"))
        os.mkdir(os.path.join(aside, "dir"))
        container_files.write_back({"output_files": {str(name): b"sent back"}}, output_files=[name])
        assert open(os.path.join(aside, "dir", "scene.txt"), "rb").read() == b"sent back"
        container_files.write_back(
            {"output_dirs": {str(held): {"files": [["more.txt", 0o644, b"more"]]}}}, output_dirs=[held]
        )
        assert open(os.path.join(aside, "more.txt"), "rb").read() == b"more"
    assert not (victim / "more.txt").exists()
    assert (victim / "dir" / "scene.txt").read_text() == "the user's scene"
    _victim_untouched(victim)


def test_a_write_back_of_a_file_replaces_a_link_at_its_name_rather_than_writing_through_it(tmp_path, victim):
    from partcad_utils import container_files

    where = tmp_path / "out.png"
    os.symlink(str(victim / "private.txt"), str(where))
    container_files.write_back({"output_files": {str(where): b"\x89PNG"}}, output_files=[str(where)])
    assert not os.path.islink(str(where)) and where.read_bytes() == b"\x89PNG"
    _victim_untouched(victim)


#
# The two places the review found it: the scene of a simulation, the subject of a plugin's check
#


def _toy(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "run_it.py").write_text("output = {'success': True}\n", encoding="utf-8")
    (root / "write_it.py").write_text("output = {'success': True}\n", encoding="utf-8")
    (root / "partcad.yaml").write_text(
        "name: //sim\n"
        "simulation:\n  toy:\n    path: run_it.py\n    format: toyfmt\n"
        "export:\n  toyfmt:\n    path: write_it.py\n    extension: txt\n",
        encoding="utf-8",
    )
    config = pc.UserConfig()
    config.internal_state_dir = str(tmp_path / "state")
    return pc.Context(str(root), user_config=config)


def test_a_scene_whose_staging_was_swapped_before_it_was_written_is_refused_and_copies_nothing(
    tmp_path, monkeypatch, victim
):
    """The review's three of three: the scene's directory swapped for a link between its making and the render."""
    context = _toy(tmp_path)
    impl = simulation.resolve_plugin(context, "//", "//:toy")
    scene = context.get_scene("%s:subject" % output.BUILTIN_SCENE_PACKAGE)

    async def render_async(self, ctx, format_name, project=None, filepath=None, **kwargs):
        staging = os.path.dirname(filepath)
        _swap(staging, victim)
        # The exporter writes by its path, and so through the link.
        with open(filepath, "w") as f:
            f.write("written through the link")

    monkeypatch.setattr(shape.Shape, "render_async", render_async)
    record = tmp_path / "state" / "records" / "run"
    with records.opened(str(record)) as opened:
        with pytest.raises(Exception, match="was replaced while it was written"):
            asyncio.run(simulation._export_scene_async(context, scene, impl, opened))
        assert records.regular_files(opened) == []
    assert (victim / "dir" / "scene.txt").read_text() == "the user's scene"
    (victim / "scene.txt").unlink()
    _victim_untouched(victim)


def test_a_scene_written_where_it_was_asked_is_copied_into_the_record_as_before(tmp_path, monkeypatch):
    context = _toy(tmp_path)
    impl = simulation.resolve_plugin(context, "//", "//:toy")
    scene = context.get_scene("%s:subject" % output.BUILTIN_SCENE_PACKAGE)

    async def render_async(self, ctx, format_name, project=None, filepath=None, **kwargs):
        with open(filepath, "w") as f:
            f.write("the scene")
        os.mkdir(os.path.join(os.path.dirname(filepath), "scene_meshes"))
        with open(os.path.join(os.path.dirname(filepath), "scene_meshes", "a.stl"), "w") as f:
            f.write("solid a")

    monkeypatch.setattr(shape.Shape, "render_async", render_async)
    record = tmp_path / "state" / "records" / "run"
    with records.opened(str(record)) as opened:
        written = asyncio.run(simulation._export_scene_async(context, scene, impl, opened))
        assert os.path.basename(written) == "scene.txt"
        assert sorted(records.regular_files(opened)) == ["scene.txt", "scene_meshes/a.stl"]
    leftovers = [name for name in os.listdir(os.path.dirname(os.path.dirname(written))) if name.startswith("partcad-")]
    assert not [name for name in os.listdir(__import__("tempfile").gettempdir()) if name in leftovers]


def test_a_subject_whose_staging_was_swapped_is_refused_and_the_check_is_not_run(tmp_path, monkeypatch, victim):
    import test_qual_plugin as fixtures

    from partcad.qual import report
    from partcad.shape import Shape

    context, _asked = fixtures._subject_ctx(tmp_path, monkeypatch)

    async def render_async(self, ctx, format_name, project=None, filepath=None, **kwargs):
        _swap(os.path.dirname(filepath), victim)
        with open(filepath, "w") as f:
            f.write("solid box\nendsolid box\n")
        return {}

    monkeypatch.setattr(Shape, "render_async", render_async)
    count = fixtures._other(context, "right")["count"]
    assert count.status != report.PASSED
    from partcad.qual import plugin

    where = plugin.run_directory(context, context.get_part("//:right"), "count")
    assert not os.path.exists(os.path.join(where, "private.txt"))
    assert not os.path.exists(os.path.join(where, "scene.pth"))
    (victim / "subject.stl").unlink()
    _victim_untouched(victim)


#
# A link where the output should be, kind by kind: nothing of where it points is read
#


def test_a_render_answer_never_hands_out_a_link_where_the_render_should_be(tmp_path, victim):
    import types

    from partcad import logging as pc_logging
    from partcad_service_json_rpc.core import operations

    with records.staging("partcad-test-") as held:
        where = os.path.join(str(held), "render.png")
        os.symlink(str(victim / "private.txt"), where)
        assert operations._handed_out(where) is None
        with pytest.raises(RuntimeError, match="not a regular file"):
            operations._render_answer(None, "stem", where, types.SimpleNamespace(limit=1 << 30, used=0), "x")
        assert operations._inline_drawn(types.SimpleNamespace(logging=pc_logging), where, "video") is None
    _victim_untouched(victim)


def test_render_inline_answers_with_no_link_it_finds_among_what_was_written(tmp_path, victim):
    import sys

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "partcad_service_json_rpc"))
    try:
        import test_operations as fixtures
    finally:
        sys.path.pop(0)

    from partcad_service_json_rpc.core import operations
    from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

    # The victim holds a file of the very name the render writes.
    (victim / "dir" / "cube.png").write_bytes(b"the user's picture")

    class Linking(fixtures.FakeRenderable):
        async def render_async(self, ctx, format_name, output_dir=None, **kwargs):
            # A link where the file goes, and the directory itself swapped for
            # a link to the victim's: neither is read.
            os.symlink(str(victim / "private.txt"), os.path.join(output_dir, self.filename))
            _swap(output_dir, victim / "dir")
            return {}

    session = fixtures._inline_session()
    session.partcad_ctx.shapes[("part", "//:cube")] = Linking("cube", filename="cube.png", content=b"")
    with pytest.raises(JsonRpcError, match="No png file was produced"):
        operations.render_inline(session, {"package": "//", "object": "cube", "kind": "part", "format": "png"})
    assert (victim / "dir" / "cube.png").read_bytes() == b"the user's picture"
    (victim / "dir" / "cube.png").unlink()
    _victim_untouched(victim)


def test_a_thumbnail_drawn_as_a_link_is_no_thumbnail(tmp_path, victim):
    import types

    from partcad import thumbnail

    async def get_wrapped(ctx):
        return {"wrapped": True}

    async def render_async(ctx, format_name, filepath=None, **kwargs):
        os.symlink(str(victim / "private.txt"), filepath)

    shape_ = types.SimpleNamespace(
        project_name="//", name="cube", config={}, get_wrapped=get_wrapped, render_async=render_async
    )
    assert asyncio.run(thumbnail.svg_thumbnail_async(types.SimpleNamespace(), shape_, 64, 64)) is None
    _victim_untouched(victim)


def test_a_conversion_written_as_a_link_is_no_conversion(tmp_path, victim):
    import types

    async def render_async(ctx, part_type, filepath=None, **kwargs):
        os.symlink(str(victim / "private.txt"), filepath)

    converting = types.SimpleNamespace(project_name="//", name="cube", render_async=render_async)
    with pytest.raises(RuntimeError, match="produced no output"):
        asyncio.run(shape.Shape._convert_to_serialized(converting, "step", types.SimpleNamespace()))
    _victim_untouched(victim)


def test_what_is_moved_out_of_a_held_directory_is_what_is_in_it_and_no_link(tmp_path, victim):
    target = tmp_path / "remeshed"
    target.mkdir()
    with records.staging("writing-", directory=str(target)) as held:
        (open(os.path.join(str(held), "part.obj"), "w")).write("o part")
        os.symlink(str(victim / "private.txt"), os.path.join(str(held), "part.mtl"))
        records.move_out(held, str(target), last="part.obj")
    assert sorted(os.listdir(str(target))) == ["part.obj"]
    with records.staging("writing-", directory=str(target)) as held:
        (open(os.path.join(str(held), "mine.obj"), "w")).write("o mine")
        _swap(held, victim)
        records.move_out(held, str(target))
    assert sorted(os.listdir(str(target))) == [os.path.basename(str(held)) + ".aside", "mine.obj", "part.obj"] or (
        "private.txt" not in os.listdir(str(target))
    )
    assert "private.txt" not in os.listdir(str(target)) and "scene.pth" not in os.listdir(str(target))
    _victim_untouched(victim)


def test_an_openscad_mesh_left_as_a_link_is_not_kept(tmp_path, victim):
    import types

    from partcad.part_factory_scad import PartFactoryScad

    produced = tmp_path / "out.stl"
    os.symlink(str(victim / "private.txt"), str(produced))
    keeper = types.SimpleNamespace(
        project=types.SimpleNamespace(config_dir=str(tmp_path / "package")),
        ctx=types.SimpleNamespace(generated_files={}),
    )
    part = types.SimpleNamespace(project_name="//", name="bolt")
    with pytest.raises(RuntimeError, match="not a regular file"):
        PartFactoryScad._keep_generated(keeper, part, str(produced), ".stl")
    assert keeper.ctx.generated_files == {}
    _victim_untouched(victim)


def test_a_render_drawn_from_a_link_has_no_key(tmp_path, victim):
    import types

    from partcad import record_render

    impl = types.SimpleNamespace(
        domain=None, format_name="png", environment_cache_key=lambda: "", source_cache_key=lambda: ""
    )
    model = tmp_path / "model.glb"
    os.symlink(str(victim / "private.txt"), str(model))
    assert record_render.render_key(None, impl, "script.py", {"model": str(model)}, {}) is None
    # In a spool held, a link is passed over: what it points at is in no key.
    with records.staging("partcad-test-") as empty:
        nothing = record_render.render_key(None, impl, "script.py", {"poses": str(empty)}, {})
    with records.staging("partcad-test-") as held:
        os.symlink(str(victim / "private.txt"), os.path.join(str(held), "frame-00000000.json"))
        linked = record_render.render_key(None, impl, "script.py", {"poses": str(held)}, {})
        (victim / "private.txt").write_text("another secret")
        again = record_render.render_key(None, impl, "script.py", {"poses": str(held)}, {})
    assert linked.get() == nothing.get() == again.get()
