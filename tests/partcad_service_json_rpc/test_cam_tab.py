#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The Digital Thread's CAM tab and "Extra details" box, as the daemon serves them.

'cam.settings' and 'cam.save', and what 'inspect.object' takes besides a section:
'extra_details', 'detail' and 'cam'. Against a real context of a package written
to a temporary directory; what is shown is caught where it leaves for the IDE
('partcad.viewer.show'), and nothing is made by a machine unless a test says so -
what a print is made of is pinned beside 'partcad.cam_view' and the wrappers.
"""

import os
from types import SimpleNamespace

import pytest

import partcad as pc
import partcad.viewer
from partcad import cam_view, printers
from partcad.shape import Shape
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError
from partcad_service_json_rpc.rpc.methods import build_registry

PACKAGE = """\
name: //camdemo

parts:
  block:
    type: basic
    cuboid: [20, 10, 5]
  print:
    desc: The block, printed
    manufacturing:
      method: additive
      source: block
      fff:
        infill: 20%   # sparse, to see inside
"""


@pytest.fixture
def package(tmp_path):
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    return tmp_path


@pytest.fixture
def session(package):
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(str(package))
    return session


@pytest.fixture
def shown(monkeypatch):
    """What is sent to the IDE, caught on its way: '(tree, how it is shown)' per show."""
    caught = []

    async def show(ctx, tree, **kwargs):
        caught.append((tree, kwargs))
        return True

    monkeypatch.setattr(partcad.viewer, "show", show)
    return caught


@pytest.fixture
def made(monkeypatch):
    """What a part's machine is asked to make, with a stand-in for what it makes: a 20 x 10 x 5 mm block."""
    asked = []

    async def materialize(self, ctx, machine=None, write=False, **kwargs):
        asked.append({"settings": dict(self.config["manufacturing"].get("fff") or {}), "write": write})
        design = await ctx.get_part("//camdemo:block").get_wrapped(ctx)
        made = {"product": dict(design), "stats": {"layers": 25, "volume": 650.0, "solid_volume": 1000.0}}
        if write:
            from partcad.part_factory_manufactured import materialized_path

            path = materialized_path(ctx.get_project(self.project_name), self.config)
            with open(path, "w") as f:
                f.write("materialized")
            made["written"] = path
        return made

    monkeypatch.setattr(Shape, "materialize_async", materialize)
    cam_view.forget_products()
    return asked


def test_both_are_methods_of_the_daemon():
    registry = build_registry()
    assert registry["cam.settings"].__wrapped__ is operations.cam_settings
    assert registry["cam.save"].__wrapped__ is operations.cam_save


def test_the_settings_of_a_print(session):
    answer = operations.cam_settings(session, {"package": "//", "object": "print"})
    assert answer["object"] == "//camdemo:print" and answer["machine"] == "fff"
    infill = next(control for control in answer["controls"] if control["key"] == "infill")
    assert infill["value"] == "20%" and infill["type"] == "fraction"


def test_a_part_no_machine_makes_is_answered_with_why(session):
    answer = operations.cam_settings(session, {"package": "//", "object": "block"})
    assert answer["refused"] and "controls" not in answer
    with pytest.raises(JsonRpcError) as caught:
        operations.cam_settings(session, {"package": "//", "object": "nope"})
    assert "Part //camdemo:nope is not found" in caught.value.message


def test_save_writes_the_declaration(session, package, made):
    answer = operations.cam_save(session, {"package": "//", "object": "print", "settings": {"infill": "35%"}})
    assert answer == {
        "object": "//camdemo:print",
        "config": str(package / "partcad.yaml"),
        "materialized": None,
        "stats": None,
    }
    assert "infill: 35%   # sparse, to see inside" in (package / "partcad.yaml").read_text()
    # Not materialized, so nothing is made again.
    assert made == []
    # And the next request reads what was saved.
    again = operations.cam_settings(session, {"package": "//", "object": "print"})
    assert next(control for control in again["controls"] if control["key"] == "infill")["value"] == "35%"


def test_save_makes_the_materialized_file_again(session, package, made):
    (package / "print.brep").write_text("an old print")

    answer = operations.cam_save(session, {"package": "//", "object": "print", "settings": {"walls": 3}})

    assert answer["materialized"] == str(package / "print.brep")
    assert answer["stats"]["layers"] == 25
    assert (package / "print.brep").read_text() == "materialized"
    # Made with what was saved, as the package now reads.
    assert made == [{"settings": {"infill": "20%", "walls": 3}, "write": True}]


@pytest.mark.parametrize("printed", [False, True])
def test_a_route_written_with_the_parts_file_is_said_not_to_be_its_printers(session, monkeypatch, printed):
    """The part's file is one on every machine, so what is written with it is of no printer of anybody's shop."""
    asked, said = [], []

    async def materialize(self, ctx, **_kwargs):
        asked.append(self)
        return {"route": "/out/print.nc", "written": "/out/print.brep", "stats": {}}

    async def as_made(ctx, shape, root=None):
        return SimpleNamespace(config={"printedOn": printers.Spec(printer="//shop:mini")}) if printed else shape

    monkeypatch.setattr(Shape, "materialize_async", materialize)
    monkeypatch.setattr(printers, "as_made_async", as_made)
    monkeypatch.setattr(pc.logging, "warning", said.append)
    tools = {"3d-printer": "//shop:mini"}
    answer = operations.cam_route(session, {"package": "//", "object": "print", "materialize": True, "tools": tools})
    assert answer["routes"][0]["filepath"] == "/out/print.nc"
    assert [part.config.get("printedOn") for part in asked] == [None], "as it is declared"
    assert [("not a program for //shop:mini" in each) for each in said] == ([True] if printed else [])


@pytest.mark.parametrize("failure", ["config", "other"])
def test_save_that_cannot_make_the_file_again_puts_the_settings_back(session, package, monkeypatch, failure):
    """The file still holds what the old settings made: a declaration saying otherwise is what Save must not leave."""
    (package / "print.brep").write_text("an old print")
    before = (package / "partcad.yaml").read_text()

    async def broken(self, ctx, machine=None, write=False, **kwargs):
        if failure == "config":
            raise pc.cam.CamFailed("the printer is out of filament")
        raise RuntimeError("the sandbox went away")

    monkeypatch.setattr(Shape, "materialize_async", broken)
    cam_view.forget_products()
    expected = JsonRpcError if failure == "config" else RuntimeError
    with pytest.raises(expected) as caught:
        operations.cam_save(session, {"package": "//", "object": "print", "settings": {"infill": "35%"}})
    if failure == "config":
        assert caught.value.code == operations.USAGE_ERROR
        assert "settings are as they were" in caught.value.message and "out of filament" in caught.value.message
    assert (package / "partcad.yaml").read_text() == before
    assert (package / "print.brep").read_text() == "an old print"
    # And the next request reads the settings as they were.
    again = operations.cam_settings(session, {"package": "//", "object": "print"})
    assert next(control for control in again["controls"] if control["key"] == "infill")["value"] == "20%"


def test_settings_put_back_are_read_back_within_one_tick_of_the_save(session, package, monkeypatch):
    """Windows stamps a file's time by a clock tick of about 16 ms, and a Save put back is the same size as it.

    The file was last written a while before the Save, so the Save is seen; the
    Save and putting it back land in one tick, so to a stat the file put back is
    the file saved, and the package went on reading the settings that were
    refused. A 'partcad.yaml' is fingerprinted by its content now, which sees
    that - but one bigger than twice 'fileFingerprintSampleSize' still by its
    status and a sample, which an edit in the middle can leave as they were. So the
    fingerprint here is that status, with a clock that moves once, as the Save
    writes, and then stands: the package is reloaded because the Save says so,
    not because the file looks different.
    """
    import partcad.context
    import partcad.project_local
    from partcad.project import Project

    tick = [0]

    def stamped(filename, sample=None):
        try:
            return (tick[0], os.stat(filename).st_size)
        except OSError:
            return None

    save = Project.set_machine_settings

    def saved_a_tick_later(self, *args, **kwargs):
        tick[0] += 1
        return save(self, *args, **kwargs)

    monkeypatch.setattr(
        partcad.context, "fingerprint_changed", lambda filename, recorded: stamped(filename) != recorded
    )
    monkeypatch.setattr(partcad.project_local, "file_fingerprint", stamped)
    monkeypatch.setattr(Project, "set_machine_settings", saved_a_tick_later)
    (package / "print.brep").write_text("an old print")

    async def broken(self, ctx, machine=None, write=False, **kwargs):
        raise pc.cam.CamFailed("the printer is out of filament")

    monkeypatch.setattr(Shape, "materialize_async", broken)
    cam_view.forget_products()
    operations.cam_settings(session, {"package": "//", "object": "print"})
    with pytest.raises(JsonRpcError):
        operations.cam_save(session, {"package": "//", "object": "print", "settings": {"infill": "35%"}})

    again = operations.cam_settings(session, {"package": "//", "object": "print"})
    assert next(control for control in again["controls"] if control["key"] == "infill")["value"] == "20%"


@pytest.mark.parametrize("failure", ["config", "other"])
@pytest.mark.parametrize("change", ["edit", "remove"])
def test_failed_save_does_not_restore_over_a_later_edit(session, package, monkeypatch, failure, change):
    config = package / "partcad.yaml"
    (package / "print.brep").write_text("an old print", encoding="utf-8")
    later = []

    async def broken(*args, **kwargs):
        if change == "edit":
            edited = config.read_bytes().replace(b"The block, printed", b"Another author's description")
            config.write_bytes(edited)
            later.append(edited)
        else:
            config.unlink()
        if failure == "config":
            raise pc.cam.CamFailed("the product could not be rebuilt")
        raise RuntimeError("the sandbox went away")

    monkeypatch.setattr(cam_view, "rematerialize_async", broken)
    with pytest.raises(JsonRpcError) as caught:
        operations.cam_save(session, {"package": "//", "object": "print", "settings": {"infill": "35%"}})
    assert "not restored" in caught.value.message
    assert "changed" in caught.value.message
    if change == "edit":
        assert config.read_bytes() == later[0]
        assert session.partcad_ctx.get_part("//camdemo:print").config["desc"] == "Another author's description"
    else:
        assert not config.exists()
    assert (package / "print.brep").read_text(encoding="utf-8") == "an old print"


def test_failed_save_snapshots_after_another_writer_has_finished(session, package, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Event

    config = package / "partcad.yaml"
    project = session.partcad_ctx.get_project("//camdemo")
    editing = project._editing
    attempted = Event()

    @contextmanager
    def announced_edit():
        attempted.set()
        with editing():
            yield

    async def broken(*args, **kwargs):
        raise pc.cam.CamFailed("the product could not be rebuilt")

    monkeypatch.setattr(project, "_editing", announced_edit)
    monkeypatch.setattr(cam_view, "rematerialize_async", broken)
    with ThreadPoolExecutor(max_workers=1) as workers:
        with editing():
            save = workers.submit(
                operations.cam_save, session, {"package": "//", "object": "print", "settings": {"infill": "35%"}}
            )
            assert attempted.wait(30)
            edited = config.read_bytes().replace(b"The block, printed", b"Another author's description")
            config.write_bytes(edited)
        with pytest.raises(JsonRpcError):
            save.result(timeout=60)
    assert config.read_bytes() == edited


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_failed_save_replaces_the_complete_original_bytes(session, package, monkeypatch, newline):
    import builtins

    config = package / "partcad.yaml"
    config.write_bytes(config.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", newline))
    before = config.read_bytes()
    original_open = builtins.open

    def never_truncate(path, mode="r", *args, **kwargs):
        assert not (os.path.realpath(path) == os.path.realpath(config) and "w" in mode)
        return original_open(path, mode, *args, **kwargs)

    async def broken(*args, **kwargs):
        # A reader must never see the declaration truncated during rollback.
        monkeypatch.setattr(operations, "open", never_truncate, raising=False)
        raise pc.cam.CamFailed("the product could not be rebuilt")

    monkeypatch.setattr(cam_view, "rematerialize_async", broken)
    with pytest.raises(JsonRpcError):
        operations.cam_save(session, {"package": "//", "object": "print", "settings": {"infill": "35%"}})
    assert config.read_bytes() == before


def test_failed_rollback_keeps_the_saved_declaration_and_removes_its_temporary_file(session, package, monkeypatch):
    config = package / "partcad.yaml"
    saved = []
    files = []

    def refused(source, target):
        raise PermissionError("the declaration cannot be replaced")

    async def broken(*args, **kwargs):
        saved.append(config.read_bytes())
        files.append(set(package.iterdir()))
        monkeypatch.setattr(os, "replace", refused)
        raise pc.cam.CamFailed("the product could not be rebuilt")

    monkeypatch.setattr(cam_view, "rematerialize_async", broken)
    with pytest.raises(JsonRpcError) as caught:
        operations.cam_save(session, {"package": "//", "object": "print", "settings": {"infill": "35%"}})
    assert "not restored" in caught.value.message
    assert "cannot be replaced" in caught.value.message
    assert config.read_bytes() == saved[0]
    assert set(package.iterdir()) == files[0]


def test_failed_save_preserves_an_unreadable_later_edit_and_clears_products(session, package, monkeypatch):
    config = package / "partcad.yaml"
    later = b"parts: [\n"
    cleared = []
    forget = cam_view.forget_products

    def forget_products():
        cleared.append(True)
        forget()

    async def broken(*args, **kwargs):
        config.write_bytes(later)
        monkeypatch.setattr(cam_view, "forget_products", forget_products)
        raise pc.cam.CamFailed("the product could not be rebuilt")

    monkeypatch.setattr(cam_view, "rematerialize_async", broken)
    with pytest.raises(JsonRpcError) as caught:
        operations.cam_save(session, {"package": "//", "object": "print", "settings": {"infill": "35%"}})
    assert "not restored" in caught.value.message and "changed" in caught.value.message
    assert "could not be rebuilt" in caught.value.message
    assert config.read_bytes() == later
    assert cleared == [True]


@pytest.mark.parametrize("settings", [[], False, 0, ""])
def test_save_refuses_settings_that_are_not_a_mapping(session, package, made, settings):
    before = (package / "partcad.yaml").read_text()
    with pytest.raises(JsonRpcError) as caught:
        operations.cam_save(session, {"package": "//", "object": "print", "settings": settings})
    assert caught.value.code == operations.USAGE_ERROR
    assert (package / "partcad.yaml").read_text() == before


def test_save_refuses_what_the_machine_does_not_take_and_writes_nothing(session, package, made):
    before = (package / "partcad.yaml").read_text()
    for settings in ({"infill": "150%"}, {"diameter": "6"}, {"walls": True}, {"walls": [3]}):
        with pytest.raises(JsonRpcError) as caught:
            operations.cam_save(session, {"package": "//", "object": "print", "settings": settings})
        assert caught.value.code == operations.USAGE_ERROR
    assert (package / "partcad.yaml").read_text() == before
    with pytest.raises(JsonRpcError) as caught:
        operations.cam_save(session, {"package": "//", "object": "block", "settings": {"infill": "30%"}})
    assert "manufacturing method" in caught.value.message


def test_a_part_shows_with_extra_details_unless_asked_otherwise(session, shown):
    operations.inspect_object(session, {"package": "//", "object": "block"})
    operations.inspect_object(session, {"package": "//", "object": "block", "extra_details": False})
    assert [kwargs["extra_details"] for _, kwargs in shown] == [True, False]
    assert all(kwargs["cam"] is None for _, kwargs in shown)


@pytest.mark.parametrize(
    "params, message",
    [
        ({"extra_details": "yes"}, "'extra_details' is true or false"),
        ({"detail": "medium"}, "A level of detail is one of low, high"),
        ({"cam": "fff"}, "'cam' is"),
        ({"cam": {"settings": ["infill"]}}, "'cam: settings' maps"),
        ({"cam": {"settings": []}}, "'cam: settings' maps"),
        ({"cam": {"settings": False}}, "'cam: settings' maps"),
        ({"cam": {"settings": {"infill": {"a": 1}}}}, "'cam: settings: infill'"),
        ({"cam": {"machine": 3}}, "'cam: machine'"),
    ],
)
def test_how_a_show_is_drawn_is_checked_before_anything_is_built(session, shown, params, message):
    with pytest.raises(JsonRpcError) as caught:
        operations.inspect_object(session, dict(params, package="//", object="print"))
    assert caught.value.code == operations.USAGE_ERROR
    assert message in caught.value.message
    assert shown == []


def test_the_cam_tab_shows_what_the_machine_makes_with_the_settings_tried(session, shown, made, package):
    answer = operations.inspect_object(
        session, {"package": "//", "object": "print", "cam": {"settings": {"infill": "40%"}}}
    )

    assert answer == {"stats": {"layers": 25, "volume": 650.0, "solid_volume": 1000.0}}
    [(tree, kwargs)] = shown
    assert kwargs["cam"] == {"settings": {"infill": "40%"}}
    assert tree["name"] == "//camdemo:print"
    assert made == [{"settings": {"infill": "40%"}, "write": False}]
    # Tried, not written.
    assert "infill: 20%" in (package / "partcad.yaml").read_text()


def test_the_cam_tab_says_why_a_setting_tried_is_not_one(session, shown, made):
    with pytest.raises(JsonRpcError) as caught:
        operations.inspect_object(session, {"package": "//", "object": "print", "cam": {"settings": {"infill": "x"}}})
    assert caught.value.code == operations.USAGE_ERROR
    assert "infill" in caught.value.message
    assert shown == [] and made == []


def test_only_a_part_a_machine_makes_has_a_cam_drawing(session, shown):
    with pytest.raises(JsonRpcError) as caught:
        operations.inspect_object(session, {"package": "//", "object": "block", "cam": {"settings": {}}})
    assert "manufacturing method" in caught.value.message
    assert shown == []
