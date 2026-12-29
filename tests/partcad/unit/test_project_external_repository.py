#!/usr/bin/env python3
#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#
"""Unit tests for plugin-backed packages (ProjectExternalRepository).

These inject a fake repository in place of the plugin subprocess/endpoint, so
the lazy object-access layer is exercised without a runtime or a CAD kernel.
"""

import asyncio
import json
import os
import shutil
import textwrap
import threading
import time
import uuid

import pytest

import partcad as pc
from partcad import context as pc_context
from partcad.cache import Cache
from partcad.cache_backend_files import FilesCacheBackend
from partcad.project_external_repository import ProjectExternalRepository


class FakeRepository:
    """Stands in for a repository plugin; records the keys it is asked for."""

    def __init__(self, data):
        self.data = data
        self.keys = []

    async def get_data(self, key):
        self.keys.append(key)
        return self.data.get(key)


def _make_repo(ctx, data):
    repo = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", config_obj={})
    fake = FakeRepository(data)
    repo._repository = fake
    return repo, fake


def test_request_memoizes_by_key():
    ctx = pc.Context("examples")
    repo, _ = _make_repo(ctx, {})
    calls = []
    handler = lambda: (calls.append(1), ["a", "b"])[1]
    assert repo.request("k", handler) == ["a", "b"]
    assert repo.request("k", handler) == ["a", "b"]
    assert len(calls) == 1  # handler invoked once


def test_construction_defers_everything():
    ctx = pc.Context("examples")
    repo, fake = _make_repo(ctx, {"objects/part": {"bolt": {"type": "step"}}})
    # Nothing is enumerated, instantiated or fetched at construction: not the
    # object configs, and not even a single request to the repository.
    assert repo._object_configs["part"] is None
    assert fake.keys == []


def test_accessing_parts_enumerates_lazily():
    # Objects are enumerated the first time a package's 'parts' are accessed,
    # not eagerly at load, so a large repository stays cheap to import.
    ctx = pc.Context("examples")
    repo, fake = _make_repo(ctx, {"objects/part": {"bolt": {"type": "step"}}})
    assert fake.keys == []
    _ = repo.parts  # first access triggers enumeration
    assert "objects/part" in fake.keys


def test_enumeration_is_lazy_and_cached():
    ctx = pc.Context("examples")
    data = {"objects/part": {"bolt": {"type": "step"}, "nut": {"type": "step"}}}
    repo, fake = _make_repo(ctx, data)

    assert sorted(repo.object_names("part")) == ["bolt", "nut"]
    assert fake.keys == ["objects/part"]

    # A subsequent enumeration and single lookups come from the cache.
    repo.object_configs("part")
    # Normalized on the way out - the declaration carries the name it is
    # declared under, and what the package says about anything it produces,
    # whether or not anything has been made out of it yet.
    assert repo.object_config("part", "bolt") == {
        "type": "step",
        "name": "bolt",
        "orig_name": "bolt",
        "manufacturable": True,
    }
    assert fake.keys == ["objects/part"]  # no new remote calls


def test_single_fetch_avoids_full_enumeration():
    ctx = pc.Context("examples")
    data = {"objects/part/bolt": {"type": "step", "path": "bolt.step"}}
    repo, fake = _make_repo(ctx, data)

    # Asking for one object before enumerating fetches just that object.
    config = repo.object_config("part", "bolt")
    assert config["type"] == "step" and config["path"] == "bolt.step"
    # A file-backed object is tagged so its file is materialized on demand.
    assert config["fileFrom"] == "plugin"
    assert fake.keys == ["objects/part/bolt"]
    assert "objects/part" not in fake.keys


def test_a_lookup_by_name_asks_for_that_one_object(tmp_path):
    """Not for the catalog it is in.

    'object_config' falls back to a targeted single fetch precisely so that a
    plugin-backed package can serve one object without listing everything it
    has - and 'get_object' defeated that by taking the enumerated mapping as an
    argument, which materialized it at the call site before the lookup began.
    'pc render //pub/universe/lego/ldraw/bricks:3001' is the case: one part, and
    a round trip for the category.
    """
    data = {
        "objects/part/bolt": {"type": "step", "path": "bolt.step"},
        "objects/part": {"bolt": {"type": "step"}, "nut": {"type": "step"}},
    }
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    fake = FakeRepository(data)
    repo._repository = fake

    repo.get_part("bolt", quiet=True)

    assert fake.keys == ["objects/part/bolt"]
    assert "objects/part" not in fake.keys


def test_a_parametrized_lookup_reads_a_normalized_base(tmp_path):
    """The declaration the variant is derived from is a declaration.

    The parameterized branch used to index the raw enumerated mapping, so what
    it copied was whatever the plugin sent - without the 'name' and the
    'manufacturable' that every other reader of a declaration is handed (see
    'Project._normalized').
    """
    data = {"objects/part/widget": {"type": "step", "parameters": {"width": {"default": 2.0}}}}
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    repo._repository = FakeRepository(data)

    base = repo.get_part_config("widget")
    assert base["name"] == "widget"
    assert base["manufacturable"] is True


def test_an_instance_of_a_plugin_part_records_its_own_material_after_the_part(tmp_path):
    """'block;material=...' reports its own material once 'block' was made, for a plugin-backed part too.

    Fetched by name, the declaration is a new copy each time ('_augment' tags a
    file-backed one), but the 'properties:' it states are the plugin's own
    dictionary in every copy - which is where making 'block' records the
    material it was asked for. So the second copy, which the instance is made
    from, already said 'block''s material (see 'Project._remember_declared_properties').
    """
    data = {
        "objects/part/block": {
            "type": "step",
            "path": "block.step",
            "parameters": {"material": {"type": "string", "default": "//cat:pla"}},
            "properties": {"physics": {"mass": 1.0}},
        }
    }
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    repo._repository = FakeRepository(data)

    assert repo.get_part("block")._shape_properties() == {"physics": {"mass": 1.0}, "material": "//cat:pla"}
    instance = repo.get_part("block;material=//cat:abs")

    assert instance._shape_properties() == {"physics": {"mass": 1.0}, "material": "//cat:abs"}


def test_ensure_enumerated_async_warms_the_sync_accessors():
    """After the async warm-up, the sync accessors never bridge to async."""
    ctx = pc.Context("examples")
    data = {"objects/part": {"bolt": {"type": "step"}}, "deps": ["child"]}
    repo, fake = _make_repo(ctx, data)

    asyncio.run(repo.ensure_enumerated_async())

    # Now these are pure cache reads (no event loop involved).
    assert repo.object_names("part") == ["bolt"]
    assert list(repo.dependencies()) == ["child"]


def test_on_disk_cache_persists_across_instances():
    """A second package instance is served from disk without re-querying."""
    ctx = pc.Context("examples")
    cache = Cache("external/test_persist", ctx.user_config)
    try:
        data = {"objects/part": {"bolt": {"type": "step"}}}

        first, fake1 = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", cache=cache), FakeRepository(data)
        first._repository = fake1
        assert first.object_names("part") == ["bolt"]
        # Fetched from the repository, and the metadata with it, before the
        # answer is written: it is what says whether the answer may be.
        assert fake1.keys == ["objects/part", "meta"]

        # A fresh in-memory instance sharing the on-disk cache; its repository
        # would return nothing, so a correct read must come from disk.
        second, fake2 = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", cache=cache), FakeRepository({})
        second._repository = fake2
        assert second.object_names("part") == ["bolt"]
        assert fake2.keys == []  # served from disk, repository never called
    finally:
        # The entries have to go, or the next run is served from them and never
        # queries the repository at all. Only the local tier writes a directory;
        # a developer who has a remote tier switched on gets nothing extra here.
        for backend in cache.backends:
            if isinstance(backend, FilesCacheBackend):
                shutil.rmtree(backend.cache_dir, ignore_errors=True)


def test_the_users_overrides_of_the_plugin_are_part_of_the_cache_key(monkeypatch):
    """Logging in, or changing a preference, is not answered from what was cached before it."""
    from partcad import project_external_repository as per

    ctx = pc.Context("examples")
    cache = Cache("external/test_overrides", ctx.user_config)
    overrides = {}
    monkeypatch.setattr(per, "parameter_overrides", lambda user_config=None: overrides)
    try:

        def package(data):
            repo = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", plugin_ref="//site:site_repo", cache=cache)
            repo._repository = FakeRepository(data)
            return repo

        assert package({"objects/part": {"preview": {"type": "gltf"}}}).object_names("part") == ["preview"]
        overrides["//site:site_repo"] = {"token": "t"}
        signed_in = package({"objects/part": {"original": {"type": "step"}}})
        assert signed_in.object_names("part") == ["original"]
        assert signed_in._repository.keys == ["objects/part", "meta"]
        # Another plugin's overrides are not this one's business.
        overrides["//other:repo"] = {"token": "u"}
        again = package({})
        assert again.object_names("part") == ["original"] and again._repository.keys == []
    finally:
        for backend in cache.backends:
            if isinstance(backend, FilesCacheBackend):
                shutil.rmtree(backend.cache_dir, ignore_errors=True)


def test_what_the_plugin_is_told_about_the_user_is_part_of_the_cache_key(monkeypatch):
    """A catalogue that serves the user's country is not answered from what it served another country."""
    ctx = pc.Context("examples")
    cache = Cache("external/test_user_info_%s" % uuid.uuid4().hex, ctx.user_config)
    told = {"country": "US", "currency": "USD"}
    monkeypatch.setattr(ctx.user_config, "user_info", lambda: dict(told))
    try:

        def asked(name):
            """Whether the plugin was asked, for a package answering 'name' if it is."""
            repo = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", plugin_ref="//site:site_repo", cache=cache)
            repo._repository = FakeRepository({"objects/part": {name: {"type": "ifc"}}})
            names = repo.object_names("part")
            return bool(repo._repository.keys), names

        assert asked("A35") == (True, ["A35"])
        assert asked("unasked") == (False, ["A35"])
        told.update(country="LV", currency="EUR")
        assert asked("ABR9020") == (True, ["ABR9020"])
        # And back: what was answered for the United States still is.
        told.update(country="US", currency="USD")
        assert asked("unasked") == (False, ["A35"])
    finally:
        for backend in cache.backends:
            if isinstance(backend, FilesCacheBackend):
                shutil.rmtree(backend.cache_dir, ignore_errors=True)


def test_a_credential_is_part_of_the_cache_key_by_whether_it_is_set_and_not_by_what_it_is(monkeypatch):
    """A new token - Printables' last minutes - is answered from what the one before it fetched.

    The file a site hands over is the same whichever token asked for it, and
    keyed on the token's value, every 'pc login' would fetch everything again.
    Logging in, logging out and a preference still count.
    """
    from partcad import project_external_repository as per

    ctx = pc.Context("examples")
    cache = Cache("external/test_credentials_%s" % uuid.uuid4().hex, ctx.user_config)
    overrides = {}
    monkeypatch.setattr(per, "parameter_overrides", lambda user_config=None: overrides)
    try:

        def asked(name):
            """Whether the plugin was asked, for a package answering 'name' if it is."""
            repo = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", plugin_ref="//site:site_repo", cache=cache)
            repo._repository = FakeRepository({"objects/part": {name: {"type": "step"}}})
            names = repo.object_names("part")
            return bool(repo._repository.keys), names

        assert asked("anonymous") == (True, ["anonymous"])
        # Set to nothing is not set: the plugin asks as nobody.
        overrides["//site:site_repo"] = {"token": ""}
        assert asked("unasked") == (False, ["anonymous"])
        overrides["//site:site_repo"] = {"token": "first-token"}
        assert asked("signed-in") == (True, ["signed-in"])
        overrides["//site:site_repo"] = {"token": "renewed-token"}
        assert asked("unasked") == (False, ["signed-in"])
        overrides["//site:site_repo"] = {"token": "renewed-token", "formats": "stl"}
        assert asked("stl") == (True, ["stl"])

        # And the key says nothing of the token, wherever it was set.
        overrides["//site"] = {"session": "package-wide-secret"}
        repo = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", plugin_ref="//site:site_repo", cache=cache)
        said = repo._plugin_overrides()
        assert "renewed-token" not in said and "package-wide-secret" not in said
        assert json.loads(said) == {"token": "<set>", "formats": "stl", "": {"session": "<set>"}}

        # A credential kept as a mapping is set or not as a whole: a renewed session is not a new key.
        overrides.pop("//site")
        overrides["//site:site_repo"] = {"session": {"id": "first-session", "expires": 1}}
        assert asked("signed-in-again") == (True, ["signed-in-again"])
        overrides["//site:site_repo"] = {"session": {"id": "renewed-session", "expires": 2}}
        assert asked("unasked") == (False, ["signed-in-again"])
        repo = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", plugin_ref="//site:site_repo", cache=cache)
        assert json.loads(repo._plugin_overrides()) == {"session": "<set>"}

        # And one in a list, as an array parameter may hold: its name still counts, its value does not.
        overrides["//site:site_repo"] = {"accounts": [{"name": "ann", "token": "first"}]}
        assert asked("ann") == (True, ["ann"])
        overrides["//site:site_repo"] = {"accounts": [{"name": "ann", "token": "renewed"}]}
        assert asked("unasked") == (False, ["ann"])
        overrides["//site:site_repo"] = {"accounts": [{"name": "bob", "token": "renewed"}]}
        assert asked("bob") == (True, ["bob"])
    finally:
        for backend in cache.backends:
            if isinstance(backend, FilesCacheBackend):
                shutil.rmtree(backend.cache_dir, ignore_errors=True)


def test_a_package_that_says_persist_false_keeps_its_answers_for_the_process_only():
    """Its plugin's answers are not written to disk, nor read from it; its metadata is, since it says so."""
    ctx = pc.Context("examples")
    cache = Cache("external/test_persist_false_%s" % uuid.uuid4().hex, ctx.user_config)
    try:
        meta = {"objectKinds": ["part"], "persist": False}
        data = {"meta": meta, "objects/part": {"place": {"type": "heightmap", "cache": False}}}

        def package(data):
            repo = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", cache=cache)
            repo._repository = FakeRepository(data)
            return repo

        first = package(data)
        assert asyncio.run(first.get_data_async("meta")) == meta
        assert first.object_names("part") == ["place"]
        assert first.persists() is False
        assert first._repository.keys == ["meta", "objects/part"]
        # Another process: the metadata comes from disk, and says to ask the plugin again for the rest.
        second = package(data)
        assert second.object_names("part") == ["place"]
        assert second._repository.keys == ["objects/part"]
        assert second.persists() is False
    finally:
        for backend in cache.backends:
            if isinstance(backend, FilesCacheBackend):
                shutil.rmtree(backend.cache_dir, ignore_errors=True)


def test_an_object_asked_for_before_the_metadata_is_not_written_where_the_metadata_forbids_it():
    """A fresh cache, or a forced refresh: the metadata is fetched before the first answer would be written."""
    ctx = pc.Context("examples")
    cache = Cache("external/test_persist_first_%s" % uuid.uuid4().hex, ctx.user_config)
    try:
        meta = {"objectKinds": ["part"], "persist": False}
        data = {"meta": meta, "objects/part/place": {"type": "heightmap", "cache": False}}

        def package():
            repo = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", cache=cache)
            repo._repository = FakeRepository(data)
            return repo

        first = package()
        assert asyncio.run(first.get_data_async("objects/part/place")) == data["objects/part/place"]
        assert first._repository.keys == ["objects/part/place", "meta"]
        assert first.persists() is False
        # Another process finds the metadata on disk, and not the object.
        second = package()
        asyncio.run(second.get_data_async("objects/part/place"))
        assert second._repository.keys == ["objects/part/place"]

        # A forced refresh reads nothing from disk, and still writes nothing it may not.
        ctx.user_config.force_update = True
        try:
            third = package()
            asyncio.run(third.get_data_async("objects/part/place"))
            assert third._repository.keys == ["objects/part/place", "meta"]
        finally:
            ctx.user_config.force_update = False
        fourth = package()
        asyncio.run(fourth.get_data_async("objects/part/place"))
        assert fourth._repository.keys == ["objects/part/place"]
    finally:
        for backend in cache.backends:
            if isinstance(backend, FilesCacheBackend):
                shutil.rmtree(backend.cache_dir, ignore_errors=True)


def test_an_object_is_not_written_when_the_metadata_cannot_be_had():
    """A failed metadata request is no answer: nothing is written, and the metadata is asked for again."""
    ctx = pc.Context("examples")
    cache = Cache("external/test_persist_failed_%s" % uuid.uuid4().hex, ctx.user_config)

    class Flaky(FakeRepository):
        def __init__(self, data):
            super().__init__(data)
            self.down = True

        async def get_data(self, key):
            if key == "meta" and self.down:
                self.keys.append(key)
                raise ConnectionError("the repository did not answer")
            return await super().get_data(key)

    try:
        data = {
            "meta": {"objectKinds": ["part"], "persist": False},
            "objects/part/place": {"type": "heightmap"},
            "objects/part": {"place": {"type": "heightmap"}},
        }
        first = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", cache=cache)
        first._repository = Flaky(data)
        assert asyncio.run(first.get_data_async("objects/part/place")) == data["objects/part/place"]
        assert first._repository.keys == ["objects/part/place", "meta"]
        # The metadata is still unknown here, and asked for again when the next answer is to be written.
        first._repository.down = False
        asyncio.run(first.get_data_async("objects/part"))
        assert first._repository.keys == ["objects/part/place", "meta", "objects/part", "meta"]
        assert first.persists() is False
        # Nothing of either answer reached the disk.
        second = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", cache=cache)
        second._repository = FakeRepository(data)
        asyncio.run(second.get_data_async("objects/part/place"))
        assert second._repository.keys == ["objects/part/place"]
    finally:
        for backend in cache.backends:
            if isinstance(backend, FilesCacheBackend):
                shutil.rmtree(backend.cache_dir, ignore_errors=True)


def test_a_file_a_non_persisting_package_serves_is_removed_when_the_process_exits(tmp_path, monkeypatch):
    import base64

    from partcad import file_factory_plugin

    class Package:
        def __init__(self, persists):
            self._persists = persists

        def persists(self):
            return self._persists

        async def get_data_async(self, key):
            return base64.b64encode(b"heights").decode()

    registered = []
    monkeypatch.setattr(file_factory_plugin, "_FORGOTTEN", set())
    monkeypatch.setattr(file_factory_plugin.atexit, "register", registered.append)
    for persists, name in ((True, "kept.npy"), (False, "place.npy"), (False, "other.npy")):
        factory = file_factory_plugin.FileFactoryPlugin(None, Package(persists), None, {"path": name})
        asyncio.run(factory.download(str(tmp_path / name)))
        assert (tmp_path / name).read_bytes() == b"heights"
    # Registered once, however many files.
    assert registered == [file_factory_plugin._remove_forgotten]
    registered[0]()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["kept.npy"]


def test_file_backed_configs_are_tagged_for_materialization():
    """Served configs with a 'path' get fileFrom=plugin; others are untouched."""
    ctx = pc.Context("examples")
    data = {
        "objects/part": {
            "bolt": {"type": "step", "path": "bolt.step"},
            "ref": {"type": "alias", "source": "//x:y"},
        }
    }
    repo, _ = _make_repo(ctx, data)
    configs = repo.object_configs("part")
    assert configs["bolt"]["fileFrom"] == "plugin"  # file-backed -> materialized
    assert "fileFrom" not in configs["ref"]  # alias has no file


def test_tagging_survives_async_warmup():
    """The import-time warm-up must tag configs too, not just lazy access.

    The async warm-up runs first in the real flow; if it skipped the tagging,
    a file-backed part would demand its file at list time instead of deferring
    to materialization.
    """
    ctx = pc.Context("examples")
    data = {"objects/part": {"bolt": {"type": "step", "path": "bolt.step"}}}
    repo, _ = _make_repo(ctx, data)
    asyncio.run(repo.ensure_enumerated_async())
    assert repo.object_config("part", "bolt")["fileFrom"] == "plugin"


def test_metadata_materializes_from_the_repository():
    """Package-level metadata comes from the 'meta' key; identity is protected."""
    ctx = pc.Context("examples")
    data = {
        "meta": {"desc": "A remote package", "manufacturable": False, "render": {"svg": {}}, "name": "//evil"},
    }
    repo, _ = _make_repo(ctx, data)
    asyncio.run(repo.ensure_enumerated_async())

    assert repo.desc == "A remote package"
    assert repo.is_manufacturable is False
    assert repo.config_obj["render"] == {"svg": {}}
    assert repo.name == "//ext"  # identity is never overridden by metadata


def test_a_plugin_package_that_names_no_supplier_has_none():
    """An empty set, and not a missing attribute.

    A plugin-backed package skips the object initialization a local one does,
    and the suppliers used to be skipped with it - so asking any part of one
    who sells it raised AttributeError instead of answering "nobody".
    """
    ctx = pc.Context("examples")
    repo, _ = _make_repo(ctx, {"meta": {"desc": "No store"}})
    assert repo.get_suppliers() == {}


def test_the_suppliers_come_from_the_metadata():
    ctx = pc.Context("examples")
    repo, _ = _make_repo(ctx, {"meta": {"suppliers": {"//pub/svc/store:shop": {"discount": "x"}}}})
    asyncio.run(repo.ensure_enumerated_async())
    assert repo.get_suppliers() == {"//pub/svc/store:shop": {"discount": "x"}}


def test_the_suppliers_are_read_without_a_traversal():
    """A package looked up on its own still says who sells it.

    'pc supply quote' of one part resolves that part's package and nothing
    else, so no traversal has applied its metadata by the time the suppliers
    are asked for. Asking is what fetches it, and only once.
    """
    ctx = pc.Context("examples")
    repo, fake = _make_repo(ctx, {"meta": {"suppliers": ["//pub/svc/store:shop"]}})
    assert fake.keys == []
    assert repo.get_suppliers() == {"//pub/svc/store:shop": {}}
    assert repo.get_suppliers() == {"//pub/svc/store:shop": {}}
    assert fake.keys == ["meta"]
    # The traversal arriving later applies nothing twice.
    asyncio.run(repo.ensure_enumerated_async())
    assert fake.keys == ["meta", "deps"]


def test_the_metadata_counts_as_applied_only_once_it_has_been():
    """The flag a reader skips the work on is the last thing to be set.

    It used to be the first, so a 'get_suppliers()' on another thread could
    see it, skip the metadata, and read the constructor's empty suppliers
    while this thread was still on its way to setting them.
    """
    ctx = pc.Context("examples")
    repo, _ = _make_repo(ctx, {"meta": {"suppliers": ["//pub/svc/store:shop"]}})
    seen = []
    init_suppliers = repo.init_suppliers

    def observing():
        seen.append(repo._meta_applied)
        init_suppliers()

    repo.init_suppliers = observing
    assert repo.get_suppliers() == {"//pub/svc/store:shop": {}}
    assert seen == [False]
    assert repo._meta_applied


def test_concurrent_lookups_apply_the_metadata_once_and_all_see_it():
    ctx = pc.Context("examples")
    repo, fake = _make_repo(ctx, {"meta": {"suppliers": ["//pub/svc/store:shop"]}})
    applied = []
    init_suppliers = repo.init_suppliers

    def counting():
        applied.append(1)
        time.sleep(0.05)  # widen the window a lookup used to fall into
        init_suppliers()

    repo.init_suppliers = counting
    results = []
    threads = [threading.Thread(target=lambda: results.append(repo.get_suppliers())) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [{"//pub/svc/store:shop": {}}] * 8
    assert len(applied) == 1
    assert fake.keys.count("meta") == 1


def test_a_supplier_is_resolved_against_the_package_that_names_it():
    ctx = pc.Context("examples")
    repo, _ = _make_repo(ctx, {"meta": {"suppliers": "shop"}})
    assert repo.get_suppliers() == {"//ext:shop": {}}


@pytest.mark.parametrize(
    "package, supplier",
    [
        ("//x/digikey/products", "..:digikey"),
        ("//x/digikey/products/resistors", "../..:digikey"),
        ("//x/digikey/products/resistors/chip", "../../..:digikey"),
    ],
)
def test_a_catalogue_names_its_own_store_relatively_from_any_depth(package, supplier):
    """However deep the plugin serves a package, its suppliers are read from where it is.

    A catalogue served as '<package>/products/<category>/<subcategory>' names
    the store beside it at the top of its own package with one '..' per level,
    so that it works wherever the package is imported rather than only at its
    place in the public index. Every '..' after the first used to be lost.
    """
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, package, "/tmp/ext", config_obj={})
    repo._repository = FakeRepository({"meta": {"suppliers": {supplier: {}}}})
    assert repo.get_suppliers() == {"//x/digikey:digikey": {}}


def test_a_supplier_lookup_from_a_loop_never_stops_it(monkeypatch):
    """Who sells a part is asked from a loop, so the metadata is fetched on it.

    'pc supply find' and the IDE's cart ask from inside a coroutine, where the
    synchronous 'get_suppliers()' would complete its fetch on another thread
    with the loop stopped - the wait 'Context._warm_project_async' is there to
    keep a part lookup out of.
    """
    ctx = pc.Context("examples")
    repo, fake = _make_repo(ctx, {"meta": {"suppliers": ["//pub/svc/store:shop"]}})
    stopped = []
    original = ProjectExternalRepository._run_elsewhere

    def waited_for(coroutine):
        stopped.append(coroutine.__qualname__)
        return original(coroutine)

    monkeypatch.setattr(ProjectExternalRepository, "_run_elsewhere", staticmethod(waited_for))

    assert asyncio.run(repo.get_suppliers_async()) == {"//pub/svc/store:shop": {}}
    assert stopped == []
    assert fake.keys == ["meta"]


def test_a_local_package_answers_a_supplier_lookup_from_a_loop_as_it_always_has():
    ctx = pc.Context("examples/provider_store")
    project = ctx.get_project("//")
    assert asyncio.run(project.get_suppliers_async()) == project.get_suppliers()


def test_a_child_is_told_the_plugin_and_not_the_cache_version():
    """A child carries the plugin reference and nothing about the cache.

    The version belongs to the plugin, and a child names the same plugin, so it
    arrives at the same namespace by reading the same script. Passing the number
    between packages would make every child a place it could be wrong.
    """
    ctx = pc.Context("examples")
    top = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", plugin_ref="//ext:remote")
    top._repository = FakeRepository({"deps": ["motors"]})
    child = top.dependencies()["motors"]
    assert child["plugin"] == "//ext:remote"
    assert "cacheVersion" not in child


def test_hierarchy_forwards_under_a_subfolder():
    """A child of the hierarchy scopes its requests to its subfolder."""
    ctx = pc.Context("examples")
    data = {
        "deps": ["motors"],
        "motors/objects/part": {"rotor": {"type": "step"}},
    }
    top = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", plugin_ref="//ext:remote")
    fake = FakeRepository(data)
    top._repository = fake

    # The top package advertises its children with their subfolders.
    assert top.dependencies()["motors"]["subfolder"] == "motors"

    # A child scoped to 'motors' fetches 'motors/objects/part'.
    child = ProjectExternalRepository(ctx, "//ext/motors", "/tmp/ext", plugin_ref="//ext:remote", subfolder="motors")
    child._repository = fake
    assert child.object_names("part") == ["rotor"]
    assert "motors/objects/part" in fake.keys


# --- asked from a loop, under the context's lock (#704) ----------------------
#
# 'Context.get_project()' holds the context's lock all the way down to the
# package it is after, and asks every package on the way for its
# 'dependencies()'. For a plugin-backed package that is a fetch, and on a thread
# that runs a loop - an assembly resolving its parts - the fetch is completed on
# a worker thread while the asking thread waits. Resolving the plugin is a
# 'get_project()' too, so a worker that did it waited for the lock the thread
# waiting for it held: 'pc qual test' over //pub stopped, with no CPU spent, on the
# first plugin-backed package it reached with nothing cached.


class _ImpatientLock:
    """The context's lock, except that waiting long for it is an error.

    A regression here is a deadlock, and a deadlocked worker thread is one the
    interpreter waits for on its way out: the test would not fail, the run
    would hang. This turns it into a failure the fetch reports, and the lookup
    comes back without the package.
    """

    def __init__(self):
        self._lock = threading.RLock()

    def __enter__(self):
        if not self._lock.acquire(timeout=10):
            raise TimeoutError("waited 10 seconds for the context's lock")

    def __exit__(self, *_args):
        self._lock.release()


def _plugin_package_under_a_root(tmp_path, data):
    """A root hosting a repository plugin, and a package that plugin serves.

    The package is loaded but has neither resolved its plugin nor fetched
    anything, which is how a hierarchy's top package is found by the first
    lookup into it when the plugin's cache is cold.
    """
    root = tmp_path / "root"
    root.mkdir()
    (root / "partcad.yaml").write_text("name: //test\n")
    ctx = pc.Context(str(root))
    ctx.lock = _ImpatientLock()
    fake = FakeRepository(data)
    # What the repository's factory registers on the package declaring it.
    ctx.get_project("//test").repositories["remote"] = fake
    ext = ProjectExternalRepository(ctx, "//test/ext", str(tmp_path), plugin_ref="//test:remote", config_obj={})
    ctx.projects[ext.name] = ext
    return ctx, ext, fake


def test_a_lookup_from_a_loop_resolves_through_a_cold_plugin_package(tmp_path):
    ctx, _, fake = _plugin_package_under_a_root(tmp_path, {"deps": ["motors"]})

    async def as_an_assembly_asks():
        return ctx.get_project("//test/ext/motors")

    found = asyncio.run(as_an_assembly_asks())

    assert found is not None and found.name == "//test/ext/motors"
    assert fake.keys == ["deps"]


def test_a_plugin_that_cannot_be_resolved_is_reported_only_when_it_is_needed():
    """Resolving on the waiting thread must not report what the cache answers.

    From a loop the plugin is resolved on the thread that waits, between the
    worker's look at the caches and its fetch - and only if the caches missed.
    A failure to resolve is an error only for a fetch that needed the plugin;
    one logged for a fetch that did not would still be the command's exit
    status.
    """
    ctx = pc.Context("examples")
    cache = Cache("external/test_unresolvable", ctx.user_config)
    errors = []
    original = pc.logging.error
    try:
        first = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", cache=cache)
        first._repository = FakeRepository({"deps": ["child"]})
        assert list(first.dependencies()) == ["child"]  # now on disk

        second = ProjectExternalRepository(ctx, "//ext", "/tmp/ext", plugin_ref="//nowhere:remote", cache=cache)

        def unresolvable():
            raise RuntimeError("no such package")

        second._get_repository = unresolvable
        pc.logging.error = lambda msg, *a: errors.append(msg)

        async def from_a_loop(key):
            return second.get_data(key)

        assert asyncio.run(from_a_loop("deps")) == ["child"]
        assert errors == []

        assert asyncio.run(from_a_loop("meta")) is None  # not cached: needs the plugin
        assert len(errors) == 1 and "no such package" in errors[0], errors
    finally:
        pc.logging.error = original
        for backend in cache.backends:
            if isinstance(backend, FilesCacheBackend):
                shutil.rmtree(backend.cache_dir, ignore_errors=True)


def test_a_plugin_nobody_declares_is_looked_for_only_when_it_is_needed(tmp_path):
    """The same through the real resolution, which reports a missing plugin itself.

    Resolving a repository the hosting package does not declare logs that it is
    not there - from 'Project.get_repository' and again from '_get_repository'.
    Neither may happen for a fetch the on-disk cache answers.
    """
    root = tmp_path / "root"
    root.mkdir()
    (root / "partcad.yaml").write_text("name: //test\n")
    ctx = pc.Context(str(root))
    cache = Cache("external/test_missing_plugin", ctx.user_config)
    errors = []
    original = pc.logging.error
    try:
        first = ProjectExternalRepository(ctx, "//test/ext", str(tmp_path), cache=cache, config_obj={})
        first._repository = FakeRepository({"deps": ["child"]})
        assert list(first.dependencies()) == ["child"]  # now on disk

        second = ProjectExternalRepository(
            ctx, "//test/ext", str(tmp_path), plugin_ref="//test:missing", cache=cache, config_obj={}
        )
        ctx.projects[second.name] = second
        pc.logging.error = lambda msg, *a: errors.append(msg % a if a else msg)

        async def from_a_loop(key):
            return second.get_data(key)

        assert asyncio.run(from_a_loop("deps")) == ["child"]
        assert errors == []

        assert asyncio.run(from_a_loop("meta")) is None  # not cached: needs the plugin
        assert any("repository plugin not found" in error for error in errors), errors
    finally:
        pc.logging.error = original
        for backend in cache.backends:
            if isinstance(backend, FilesCacheBackend):
                shutil.rmtree(backend.cache_dir, ignore_errors=True)


def test_an_assembly_resolving_a_cold_plugin_part_never_stops_its_loop(tmp_path, monkeypatch):
    """Nothing it reads is fetched by a synchronous call that waits with the loop stopped.

    Resolving through the lock no longer deadlocks, but waiting is still
    waiting: a synchronous fetch from a loop holds up every other task on it,
    including a sandbox process whose input the loop is writing, and the
    environment lock and process slot that process's task holds - which the
    fetch, running the plugin in a sandbox, may need. 'pc qual test' over //pub
    stopped that way on macOS after #704's cycle was gone: the test's thread
    waiting in 'get_data' for a part's declaration, and a 'wrapper_bbox.py'
    waiting for the rest of its input.
    """
    ctx, _, fake = _plugin_package_under_a_root(
        tmp_path,
        {"deps": ["motors"], "motors/objects/part/rotor": {"type": "step", "path": "rotor.step"}},
    )
    # The child is imported the way a real one is, with an on-disk cache named
    # after the plugin - which outlives the test unless it lives in the test's
    # own directory, and a declaration read from it would never be fetched.
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    stopped = []
    original = ProjectExternalRepository._run_elsewhere

    def waited_for(coroutine):
        stopped.append(coroutine.__qualname__)
        return original(coroutine)

    monkeypatch.setattr(ProjectExternalRepository, "_run_elsewhere", staticmethod(waited_for))

    part = asyncio.run(ctx.get_part_async("//test/ext/motors:rotor"))

    assert part is not None and part.name == "rotor"
    assert stopped == []
    assert "deps" in fake.keys and "motors/objects/part/rotor" in fake.keys


# --- 'objectKinds': the kinds a repository says it does not have -------------
#
# A package has ten kinds of object and every one of them is a separate key -
# which, for a plugin-backed package, is a separate run of the plugin's script.
# A repository that says which kinds it holds is not asked about the rest.
#
# The declaration is read out of the metadata the traversal has already
# fetched, so these warm it the way 'ensure_enumerated_async' does.


def test_a_kind_the_metadata_leaves_out_is_never_asked_for():
    ctx = pc.Context("examples")
    data = {
        "meta": {"desc": "Parts only", "objectKinds": ["part"]},
        "objects/part": {"bolt": {"type": "step"}},
        # Served, but never asked for: the metadata does not list the kind.
        "objects/sketch": {"outline": {"type": "basic"}},
    }
    repo, fake = _make_repo(ctx, data)
    asyncio.run(repo.ensure_enumerated_async())

    assert repo.object_names("part") == ["bolt"]
    assert repo.object_names("sketch") == []
    assert repo.object_config("sketch", "outline") is None
    assert "objects/sketch" not in fake.keys
    assert "objects/sketch/outline" not in fake.keys


def test_a_repository_that_says_nothing_is_asked_about_everything():
    """The default, and what every repository written before this did."""
    ctx = pc.Context("examples")
    data = {"meta": {"desc": "No declaration"}, "objects/sketch": {"outline": {"type": "basic"}}}
    repo, fake = _make_repo(ctx, data)
    asyncio.run(repo.ensure_enumerated_async())

    assert repo.object_names("sketch") == ["outline"]
    assert "objects/sketch" in fake.keys


def test_a_malformed_declaration_is_ignored_rather_than_guessed_at():
    ctx = pc.Context("examples")
    data = {"meta": {"objectKinds": "part"}, "objects/sketch": {"outline": {"type": "basic"}}}
    repo, fake = _make_repo(ctx, data)
    asyncio.run(repo.ensure_enumerated_async())

    assert repo.object_names("sketch") == ["outline"]
    assert "objects/sketch" in fake.keys


def test_the_declaration_is_never_worth_a_round_trip_of_its_own():
    """It narrows what is asked for; it must not add a question to find out.

    A package reached without the traversal has not read its metadata, so the
    kinds are asked for as they always were - one fetch, not two.
    """
    ctx = pc.Context("examples")
    data = {
        "meta": {"objectKinds": ["part"]},
        "objects/part": {"bolt": {"type": "step"}},
        "objects/sketch": {"outline": {"type": "basic"}},
    }
    repo, fake = _make_repo(ctx, data)

    assert repo.object_names("part") == ["bolt"]
    assert fake.keys == ["objects/part"]  # no 'meta' fetched to decide


# --- prefetching the kinds a listing is about to read ------------------------


def test_prefetch_fetches_the_declared_kinds_together():
    ctx = pc.Context("examples")
    data = {
        "meta": {"objectKinds": ["part", "assembly"]},
        "objects/part": {"bolt": {"type": "step"}},
        "objects/assembly": {"rig": {"type": "assy"}},
    }
    repo, fake = _make_repo(ctx, data)
    asyncio.run(repo.ensure_enumerated_async())

    asyncio.run(repo.prefetch_object_configs_async(("sketch", "part", "assembly", "scene")))
    # Only the declared kinds were asked for...
    assert sorted(k for k in fake.keys if k.startswith("objects/")) == [
        "objects/assembly",
        "objects/part",
    ]

    # ...and the synchronous accessors that follow add no round trips at all.
    before = list(fake.keys)
    assert repo.object_names("part") == ["bolt"]
    assert repo.object_names("assembly") == ["rig"]
    assert repo.object_names("sketch") == []
    assert repo.object_names("scene") == []
    assert fake.keys == before


def test_prefetch_of_an_undeclared_repository_warms_every_kind_asked_for():
    ctx = pc.Context("examples")
    data = {"objects/part": {"bolt": {"type": "step"}}}
    repo, fake = _make_repo(ctx, data)

    asyncio.run(repo.prefetch_object_configs_async(("part", "scene")))
    assert sorted(k for k in fake.keys if k.startswith("objects/")) == ["objects/part", "objects/scene"]
    before = list(fake.keys)
    assert repo.object_names("part") == ["bolt"]
    assert fake.keys == before


def test_a_local_package_has_nothing_to_prefetch():
    """The hook exists on every package; for a local one it is a no-op."""
    ctx = pc.Context("examples")
    project = ctx.get_project(ctx.name)
    assert project is not None
    before = project.object_count("part")
    asyncio.run(project.prefetch_object_configs_async(("part",)))
    assert project.object_count("part") == before


def test_a_malformed_declaration_is_complained_about_once():
    """Ten kinds asked about must not be ten copies of the same warning."""
    ctx = pc.Context("examples")
    data = {"meta": {"objectKinds": "part"}, "objects/sketch": {"outline": {"type": "basic"}}}
    repo, _ = _make_repo(ctx, data)
    asyncio.run(repo.ensure_enumerated_async())

    warnings = []
    original = pc.logging.warning
    pc.logging.warning = lambda msg, *a: warnings.append(msg)
    try:
        for kind in ("sketch", "part", "assembly", "scene"):
            repo.object_names(kind)
    finally:
        pc.logging.warning = original
    assert len(warnings) == 1, warnings


# --- the listing warms what it is about to read ------------------------------
#
# 'Context.get_all_packages(has_stuff=True)' prefetches HAS_STUFF_KINDS before
# 'get_packages' reads them back one at a time. Nothing exercised that wiring:
# the two 'get_all_packages' calls elsewhere in the suite pass has_stuff=False,
# which skips the prefetch entirely, so the whole point of the change went
# untested. These go in through the listing rather than through
# 'prefetch_object_configs', so that the wiring is what is under test: a
# listing that stopped prefetching would still pass a test that prefetched for
# it.


def _listing_context(tmp_path, data, name="//test/ext"):
    """A context with one plugin-backed package in it, ready to be listed.

    The package is injected rather than imported: a real one would need a
    plugin to run, and what is under test here is the listing rather than the
    import. Everything after that point sees an ordinary loaded package.
    """
    (tmp_path / "partcad.yaml").write_text("name: //test\ndesc: root\n")
    ctx = pc.Context(str(tmp_path))
    repo = ProjectExternalRepository(ctx, name, "/tmp/ext", config_obj={})
    fake = FakeRepository(data)
    repo._repository = fake
    asyncio.run(repo.ensure_enumerated_async())  # as the import would have
    ctx.projects[name] = repo
    return ctx, repo, fake


def _record_prefetches(repo):
    """What the listing asks this package to warm, in the order it asks."""
    asked = []
    original = repo.prefetch_object_configs_async

    async def spy(kinds):
        asked.append(tuple(kinds))
        await original(kinds)

    repo.prefetch_object_configs_async = spy
    return asked


def test_the_listing_warms_the_kinds_it_is_about_to_read(tmp_path):
    ctx, repo, fake = _listing_context(
        tmp_path, {"meta": {"objectKinds": ["part"]}, "objects/part": {"bolt": {"type": "step"}}}
    )
    asked = _record_prefetches(repo)

    listed = [package["name"] for package in ctx.get_all_packages(has_stuff=True)]

    # The listing warmed the package, once, for exactly the kinds it filters on.
    assert asked == [pc_context.HAS_STUFF_KINDS]
    # Only the declared kind was a round trip; the other three are answered from
    # the metadata -- and there is only one of it, so what 'get_packages' read
    # back afterwards was the memo. That cache hit is the whole point.
    assert [k for k in fake.keys if k.startswith("objects/")] == ["objects/part"]
    assert "//test/ext" in listed


def test_a_listing_that_filters_on_nothing_warms_nothing(tmp_path):
    """has_stuff=False reads no kinds out of the packages, so it warms none."""
    ctx, repo, fake = _listing_context(tmp_path, {"objects/part": {"bolt": {"type": "step"}}})
    asked = _record_prefetches(repo)

    listed = [package["name"] for package in ctx.get_all_packages(has_stuff=False)]

    assert asked == []
    assert [k for k in fake.keys if k.startswith("objects/")] == []
    assert "//test/ext" in listed


def test_the_listing_skips_packages_outside_the_parent(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "partcad.yaml").write_text("desc: sub\n")
    ctx, repo, fake = _listing_context(tmp_path, {"objects/part": {"bolt": {"type": "step"}}})
    ctx.import_all()  # so that '//test/sub' is a package a listing can start from
    asked = _record_prefetches(repo)

    # '//test/sub' is not this package's parent, so nothing is warmed for it --
    # and in particular no round trip is sent to a repository out of scope.
    ctx.get_all_packages(parent_name="//test/sub", has_stuff=True)
    assert asked == []
    assert [k for k in fake.keys if k.startswith("objects/")] == []


def test_the_kinds_a_walk_does_not_filter_on_are_warmed_too(tmp_path):
    """'pc list interfaces -r' walks every package, so nothing gated warms it.

    The walk is not gated on 'has_stuff' for the kinds that are not geometry
    (interfaces, software, materials), so until the listing warmed the kind
    itself, each package of a plugin-backed tree was asked for its enumeration
    as the walk reached it - one round trip per package, each waited out end to
    end. LDraw has ninety-odd categories.
    """
    ctx, repo, fake = _listing_context(tmp_path, {"objects/interface": {"thru": {"desc": "an opening"}}})
    asked = _record_prefetches(repo)

    ctx.prefetch_object_configs("//test", ["interface"])

    assert asked == [("interface",)]
    assert [k for k in fake.keys if k.startswith("objects/")] == ["objects/interface"]
    # ...and reading it back is the memo, not a second round trip.
    assert list(repo.object_descriptions("interface")) == ["thru"]
    assert [k for k in fake.keys if k.startswith("objects/")] == ["objects/interface"]


def test_warming_several_packages_is_one_wait_rather_than_one_each(tmp_path):
    """They go in flight together, which is the whole of the difference."""
    import time

    # Half a second rather than a fifth: the bound below is the same fraction of
    # a serial run either way, but its headroom over one wait is a whole second
    # instead of 0.4 s, and a loaded runner -- under pytest-xdist, every runner --
    # spends some of that before the first wait has even begun.
    delay = 0.5
    packages = 6

    class SlowRepository:
        def __init__(self, data):
            self.data = data

        async def get_data(self, key):
            await asyncio.sleep(delay)
            return self.data.get(key)

    (tmp_path / "partcad.yaml").write_text("name: //test\ndesc: root\n")
    ctx = pc.Context(str(tmp_path))
    for index in range(packages):
        name = "//test/cat%d" % index
        repo = ProjectExternalRepository(ctx, name, "/tmp/ext", config_obj={})
        repo._repository = SlowRepository({"objects/interface": {"i%d" % index: {}}})
        ctx.projects[name] = repo

    started = time.time()
    ctx.prefetch_object_configs("//test", ["interface"])
    for index in range(packages):
        assert ctx.projects["//test/cat%d" % index].object_count("interface") == 1
    elapsed = time.time() - started

    # One wait, not six. Generously bounded: what it must not be is serial.
    assert elapsed < delay * packages / 2


def test_an_unreachable_repository_does_not_take_the_listing_down(tmp_path):
    """The prefetch is a warm-up; nothing downstream depends on it having worked."""

    class Unreachable:
        async def get_data(self, key):
            raise RuntimeError("the repository is not answering")

    ctx, repo, _ = _listing_context(tmp_path, {})
    repo._repository = Unreachable()

    ctx.get_all_packages(has_stuff=True)  # must not raise
    # ...and the package is still readable afterwards, the slow way.
    assert repo.object_count("part") == 0


def test_listing_one_kind_does_not_instantiate_the_others():
    """'pc list assemblies' must not build every part of every package.

    Reading one of the three eager dictionaries used to instantiate all three,
    so a recursive listing of assemblies over the public index created every
    LDraw part of every category - hundreds per package, each through the
    'InitWrapper' factory - to report that those packages hold no assemblies.
    """
    ctx = pc.Context("examples")
    data = {
        "objects/part": {"bolt": {"type": "step"}, "nut": {"type": "step"}},
        "objects/sketch": {"outline": {"type": "dxf"}},
        "objects/assembly": {},
    }
    repo, fake = _make_repo(ctx, data)

    assert repo.assemblies == {}
    # The assemblies were enumerated; the parts and the sketches were not even
    # asked for, let alone instantiated.
    assert repo._parts == {} and repo._sketches == {}
    assert fake.keys == ["objects/assembly"]


def test_each_kind_is_instantiated_on_its_own_first_access():
    """Per kind, and still once per kind."""
    ctx = pc.Context("examples")
    data = {
        "objects/part": {"bolt": {"type": "step"}},
        "objects/sketch": {},
        "objects/assembly": {},
    }
    repo, fake = _make_repo(ctx, data)

    assert repo.assemblies == {}
    assert repo._instantiated_kinds == {"assembly"}
    assert fake.keys == ["objects/assembly"]

    _ = repo.parts
    assert repo._instantiated_kinds == {"assembly", "part"}
    assert fake.keys == ["objects/assembly", "objects/part"]

    # Read again: no second enumeration and no second instantiation pass.
    _ = repo.parts
    assert fake.keys == ["objects/assembly", "objects/part"]


def test_a_package_still_loading_resolves_its_plugin_from_itself(tmp_path):
    """Not by looking itself up again, which answers None until it has loaded.

    'get_project(self.name)' starts from the root and takes the context's lock
    to arrive at the object already in hand - and while the package is still
    being loaded, which is when a plugin-backed package is first asked for its
    dependencies, it has nothing to arrive at.
    """
    ctx, ext, fake = _plugin_package_under_a_root(tmp_path, {"deps": []})
    del ctx.projects[ext.name]  # not registered yet: still being loaded
    assert ext._get_repository() is fake


# --- What a repository may do beyond serving declarations ---------------------


def test_an_instance_the_repository_resolves_is_its_own_declaration(tmp_path):
    """A repository that says it resolves instances is asked for the instance by its whole name.

    What comes back is the instance - here another file, in another format,
    which no parameter value applied to the base could have said.
    """
    data = {
        "meta": {"instanceKinds": ["part"]},
        "objects/part/thing": {
            "type": "stl",
            "path": "thing/1.stl",
            "parameters": {"format": {"type": "string", "default": "stl"}},
        },
        "objects/part/thing;format=step": {
            "type": "step",
            "path": "thing/2.step",
            "parameters": {"format": {"type": "string", "default": "step"}},
        },
    }
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    fake = FakeRepository(data)
    repo._repository = fake

    part = repo.get_part("thing;format=step", quiet=True)

    assert part is not None
    assert "objects/part/thing;format=step" in fake.keys
    assert part.config["type"] == "step"
    assert part.config["orig_name"] == "thing"
    # Normalized like any declaration, and fetched from the plugin like any of its files.
    assert part.config["fileFrom"] == "plugin"
    assert part.config["manufacturable"] is True
    # Reached by its name, and not added to what the package lists.
    assert "thing;format=step" not in (repo._object_configs.get("part") or {})


def test_an_instance_is_named_the_way_partcad_spells_it(tmp_path):
    """The parameters sorted, so one instance is one key however it was asked for."""
    data = {
        "meta": {"instanceKinds": ["part"]},
        "objects/part/thing": {
            "type": "stl",
            "path": "thing/1.stl",
            "parameters": {"file": {"type": "string", "default": "1"}, "format": {"type": "string", "default": ""}},
        },
        "objects/part/thing;file=2,format=step": {"type": "step", "path": "thing/2.step"},
    }
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    repo._repository = FakeRepository(data)

    part = repo.get_part("thing;format=step,file=2", quiet=True)

    assert part is not None and part.config["type"] == "step"


def _stopped_loops(monkeypatch):
    """The fetches a synchronous call waited for with its loop stopped, by name, as they happen."""
    stopped = []
    original = ProjectExternalRepository._run_elsewhere

    def waited_for(coroutine):
        stopped.append(coroutine.__qualname__)
        return original(coroutine)

    monkeypatch.setattr(ProjectExternalRepository, "_run_elsewhere", staticmethod(waited_for))
    return stopped


# A repository that resolves the instances of parts and of assemblies itself.
INSTANCES = {
    "meta": {"instanceKinds": ["part", "assembly"]},
    "objects/part/thing": {
        "type": "stl",
        "path": "thing/1.stl",
        "parameters": {"format": {"type": "string", "default": "stl"}},
    },
    "objects/part/thing;format=step": {"type": "step", "path": "thing/2.step"},
    "objects/assembly/frame": {
        "type": "assy",
        "path": "frame.assy",
        "parameters": {"size": {"type": "int", "default": 1}},
    },
    "objects/assembly/frame;size=2": {"type": "assy", "path": "frame-2.assy"},
}


def _instance_repo(tmp_path):
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    fake = FakeRepository(INSTANCES)
    repo._repository = fake
    return repo, fake


def test_a_part_instance_the_repository_resolves_is_fetched_without_stopping_the_loop(tmp_path, monkeypatch):
    """The instance's declaration, and the metadata that says to ask for one, are awaited rather than waited for.

    'get_part_async' used to await the base declaration and nothing else, and
    the synchronous lookup that followed fetched the instance - and before
    that the metadata - with the loop stopped, which is what 'pc qual test' over
    //pub once hung on (see the test above about a cold plugin part).
    """
    repo, fake = _instance_repo(tmp_path)
    stopped = _stopped_loops(monkeypatch)

    part = asyncio.run(repo.get_part_async("thing;format=step", quiet=True))

    assert part is not None and part.config["type"] == "step"
    assert stopped == []
    assert "objects/part/thing;format=step" in fake.keys


def test_an_instance_asked_for_by_its_parameters_is_the_one_fetched(tmp_path, monkeypatch):
    """Values handed over apart from the name make the same key the lookup asks for."""
    repo, fake = _instance_repo(tmp_path)
    stopped = _stopped_loops(monkeypatch)

    part = asyncio.run(repo.get_part_async("thing", {"format": "step"}, quiet=True))

    assert part is not None and part.config["type"] == "step"
    assert stopped == []
    assert "objects/part/thing;format=step" in fake.keys


def test_an_assembly_instance_the_repository_resolves_is_fetched_without_stopping_the_loop(tmp_path, monkeypatch):
    """'get_assembly_async' is to an assembly what 'get_part_async' is to a part."""
    repo, fake = _instance_repo(tmp_path)
    stopped = _stopped_loops(monkeypatch)

    assembly = asyncio.run(repo.get_assembly_async("frame;size=2", quiet=True))

    assert assembly is not None and assembly.config["path"] == "frame-2.assy"
    assert stopped == []
    assert "objects/assembly/frame;size=2" in fake.keys


def test_a_package_that_resolves_no_instances_is_asked_for_none_by_the_warm_up(tmp_path, monkeypatch):
    """The metadata says so, and nothing is fetched for an instance the parameters are applied to instead."""
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    fake = FakeRepository(
        {
            "meta": {},
            "objects/part/widget": {"type": "step", "path": "w.step", "parameters": {"width": {"default": 2.0}}},
        }
    )
    repo._repository = fake
    stopped = _stopped_loops(monkeypatch)

    part = asyncio.run(repo.get_part_async("widget;width=3", quiet=True))

    assert part is not None and part.config["parameters"]["width"]["value"] == 3.0
    assert stopped == []
    assert not any(";" in key for key in fake.keys)


def test_the_context_resolves_an_assembly_instance_of_a_cold_plugin_package_without_stopping_its_loop(
    tmp_path, monkeypatch
):
    """Through 'Context.get_assembly_async': the packages above it warmed first, then its declarations."""
    data = {"deps": ["motors"]}
    data.update({"motors/" + key: value for key, value in INSTANCES.items()})
    ctx, _, fake = _plugin_package_under_a_root(tmp_path, data)
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    stopped = _stopped_loops(monkeypatch)

    assembly = asyncio.run(ctx.get_assembly_async("//test/ext/motors:frame;size=2"))

    assert assembly is not None and assembly.config["path"] == "frame-2.assy"
    assert stopped == []
    assert "motors/objects/assembly/frame;size=2" in fake.keys


def test_a_repository_that_does_not_resolve_instances_is_never_asked_for_one(tmp_path):
    """Without 'instanceKinds' the parameters are applied to the base, as they always were."""
    data = {
        "meta": {},
        "objects/part/widget": {"type": "step", "path": "w.step", "parameters": {"width": {"default": 2.0}}},
    }
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    fake = FakeRepository(data)
    repo._repository = fake

    part = repo.get_part("widget;width=3", quiet=True)

    assert part is not None
    assert not any(";" in key for key in fake.keys)
    assert part.config["parameters"]["width"]["value"] == 3.0


def test_an_instance_the_repository_has_no_answer_for_does_not_exist(tmp_path):
    """A repository that resolves instances resolves all of them; one it has no answer for is not there.

    Falling back to the base would build the model's default file under a name
    that says it is another one.
    """
    data = {
        "meta": {"instanceKinds": ["part"]},
        "objects/part/widget": {"type": "step", "path": "w.step", "parameters": {"file": {"type": "string"}}},
    }
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    fake = FakeRepository(data)
    repo._repository = fake

    assert repo.get_part("widget;file=typo", quiet=True) is None
    assert "objects/part/widget;file=typo" in fake.keys


def test_a_hit_that_is_not_a_declaration_is_listed_and_not_remembered(tmp_path):
    """A repository may find what it cannot serve; that is a hit, not an object."""
    data = {
        "meta": {"searchKinds": ["part"]},
        "search/part?q=clip": {"elsewhere-1": {"desc": "Found on a site nobody serves", "url": "https://x/1"}},
    }
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    repo._repository = FakeRepository(data)

    hits = repo.search("part", "clip")

    assert [hit.desc for hit in hits] == ["Found on a site nobody serves"]
    assert "objects/part/elsewhere-1" not in repo._request_cache


def test_a_repository_that_searches_is_asked_with_a_query_string(tmp_path):
    data = {
        "meta": {"searchKinds": ["part"]},
        "search/part?q=cable+clip&limit=2": {
            "763622;file=1": {"type": "stl", "path": "a.stl", "desc": "Cable clip", "url": "https://x/1"},
            "763623": {"type": "stl", "path": "b.stl", "desc": "Another clip"},
        },
    }
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    fake = FakeRepository(data)
    repo._repository = fake

    assert repo.searches("part")
    assert not repo.searches("assembly")
    hits = repo.search("part", "cable clip", 2)

    assert [hit.name for hit in hits] == ["763622;file=1", "763623"]
    assert hits[0].desc == "Cable clip" and hits[0].url == "https://x/1"
    assert hits[0].project_name == "//ext" and hits[0].is_search_hit
    # What the search said about each hit is what instantiating it reads, so
    # the plugin is not asked about it again.
    asked = list(fake.keys)
    assert repo.object_config("part", "763623")["desc"] == "Another clip"
    assert fake.keys == asked


def test_a_search_is_never_kept_on_disk(tmp_path):
    """A catalog moves on, so the same search asked again is asked again."""
    data = {"meta": {"searchKinds": ["part"]}, "search/part?q=clip": {"a": {"type": "stl", "path": "a.stl"}}}
    ctx = pc.Context("examples")
    cache = Cache("external/test-search", ctx.user_config)
    first = ProjectExternalRepository(ctx, "//ext", str(tmp_path), cache=cache, config_obj={})
    first._repository = FakeRepository(data)
    assert [hit.name for hit in first.search("part", "clip")] == ["a"]

    second = ProjectExternalRepository(ctx, "//ext", str(tmp_path), cache=cache, config_obj={})
    fake = FakeRepository(data)
    second._repository = fake
    assert [hit.name for hit in second.search("part", "clip")] == ["a"]
    assert "search/part?q=clip" in fake.keys


def test_a_search_is_scoped_to_the_subfolder(tmp_path):
    data = {"meta": {"searchKinds": ["part"]}, "motors/meta": {"searchKinds": ["part"]}}
    data["motors/search/part?q=nema"] = {"nema17": {"type": "step", "path": "n.step"}}
    ctx = pc.Context("examples")
    child = ProjectExternalRepository(ctx, "//ext/motors", str(tmp_path), subfolder="motors", config_obj={})
    child._repository = FakeRepository(data)

    assert [hit.name for hit in child.search("part", "nema")] == ["nema17"]


def test_a_repository_that_does_not_search_is_not_asked_to(tmp_path):
    data = {"meta": {"objectKinds": ["part"]}}
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    fake = FakeRepository(data)
    repo._repository = fake

    assert not repo.searches("part")
    assert repo.search("part", "clip") == []
    assert not any(key.startswith("search/") for key in fake.keys)


def test_a_malformed_search_answer_is_reported_rather_than_listed(tmp_path, caplog):
    data = {"meta": {"searchKinds": ["part"]}, "search/part?q=clip": "not a mapping"}
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    repo._repository = FakeRepository(data)

    assert repo.search("part", "clip") == []


def test_the_search_action_asks_a_repository_that_searches(tmp_path, monkeypatch):
    """'pc search parts' hands the keyword to the repository rather than matching what it lists."""
    from partcad.actions.shape import search_parts

    data = {
        "meta": {"searchKinds": ["part"], "objectKinds": ["part"]},
        "objects/part": {},
        "search/part?q=clip&limit=3": {"763622": {"type": "stl", "path": "a.stl", "desc": "Cable clip"}},
    }
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    fake = FakeRepository(data)
    repo._repository = fake
    monkeypatch.setattr(ctx, "get_project", lambda name: repo if name == "//ext" else None)

    found = search_parts(ctx, "//ext", False, "clip", None, 3)

    assert [hit.name for hit in found] == ["763622"]
    assert "objects/part" not in fake.keys


def test_a_repository_says_whether_its_search_covers_its_tree(tmp_path):
    """'searchScope: tree' in the metadata, and only for a kind it searches."""
    ctx = pc.Context("examples")
    tree = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    tree._repository = FakeRepository({"meta": {"searchKinds": ["part"], "searchScope": "tree"}})
    assert tree.searches_tree("part")
    assert not tree.searches_tree("assembly")

    each = ProjectExternalRepository(ctx, "//ext2", str(tmp_path), config_obj={})
    each._repository = FakeRepository({"meta": {"searchKinds": ["part"]}})
    assert each.searches("part") and not each.searches_tree("part")


def _searchable_tree(tmp_path, monkeypatch, scope):
    """'//ext' and its category '//ext/motors', one plugin, each asked what it finds for 'nema'."""
    meta = {"searchKinds": ["part"], "objectKinds": ["part"]}
    if scope:
        meta["searchScope"] = scope
    data = {
        "meta": meta,
        "motors/meta": meta,
        "search/part?q=nema": {"nema17": {"type": "step", "path": "n.step"}},
        "motors/search/part?q=nema": {"nema17": {"type": "step", "path": "n.step"}},
    }
    ctx = pc.Context("examples")
    fake = FakeRepository(data)
    top = ProjectExternalRepository(ctx, "//ext", str(tmp_path), plugin_ref="//:plugin", config_obj={})
    child = ProjectExternalRepository(
        ctx, "//ext/motors", str(tmp_path), plugin_ref="//:plugin", subfolder="motors", config_obj={}
    )
    top._repository = child._repository = fake
    packages = {"//ext": top, "//ext/motors": child}
    monkeypatch.setattr(ctx, "get_project", lambda name: packages.get(name))
    monkeypatch.setattr(ctx, "get_all_packages", lambda parent_name=None, **kw: [{"name": n} for n in packages])
    return ctx, fake


def test_a_recursive_search_asks_a_tree_that_covers_itself_once(tmp_path, monkeypatch):
    from partcad.actions.shape import search_parts

    ctx, fake = _searchable_tree(tmp_path, monkeypatch, "tree")
    found = search_parts(ctx, "//ext", True, "nema", None, None)

    assert [hit.name for hit in found] == ["nema17"]
    assert "search/part?q=nema" in fake.keys
    assert "motors/search/part?q=nema" not in fake.keys


def test_a_recursive_search_asks_every_package_of_a_tree_that_does_not(tmp_path, monkeypatch):
    """IKEA's categories hold what their parents do not, so each of them is asked."""
    from partcad.actions.shape import search_parts

    ctx, fake = _searchable_tree(tmp_path, monkeypatch, None)
    found = search_parts(ctx, "//ext", True, "nema", None, None)

    assert [hit.project_name for hit in found] == ["//ext", "//ext/motors"]
    assert "motors/search/part?q=nema" in fake.keys


def test_each_package_asks_every_package_of_a_tree_that_covers_itself(tmp_path, monkeypatch):
    """'--each-package': every category is asked, and each hit is named in the category it is in."""
    from partcad.actions.shape import search_parts

    ctx, fake = _searchable_tree(tmp_path, monkeypatch, "tree")
    found = search_parts(ctx, "//ext", True, "nema", None, None, each_package=True)

    assert [hit.project_name for hit in found] == ["//ext", "//ext/motors"]
    assert "motors/search/part?q=nema" in fake.keys


def test_a_search_started_below_the_top_asks_where_it_started(tmp_path, monkeypatch):
    """The covering package is the one the search starts in, or above it in the list - not one outside it."""
    from partcad.actions.shape import search_parts

    ctx, fake = _searchable_tree(tmp_path, monkeypatch, "tree")
    found = search_parts(ctx, "//ext/motors", False, "nema", None, None)

    assert [hit.project_name for hit in found] == ["//ext/motors"]
    assert "search/part?q=nema" not in fake.keys


def test_a_catalogues_pack_aliases_count_once_a_search_has_found_them(tmp_path):
    """A part a catalogue sells in several packs is bought through them, once they are loaded - by a search, say."""
    from partcad import procurement

    data = {
        "meta": {"searchKinds": ["part"]},
        "objects/part": {},
        "search/part?q=10k": {
            "RC0603~yageo": {"type": "step", "path": "r.step"},
            "R-CT": {"type": "alias", "source": ":RC0603~yageo", "vendor": "digikey", "sku": "R-CT"},
            "R-TR": {
                "type": "alias",
                "source": ":RC0603~yageo",
                "vendor": "digikey",
                "sku": "R-TR",
                "count_per_sku": 5000,
            },
        },
    }
    ctx, repo, _fake = _listing_context(tmp_path, data)
    assert procurement.alias_offers(ctx, "//test/ext:RC0603~yageo") == []

    repo.search("part", "10k")

    offers = procurement.alias_offers(ctx, "//test/ext:RC0603~yageo")
    assert [(name, record.sku, record.count_per_sku) for name, record in offers] == [
        ("//test/ext:R-CT", "R-CT", 1),
        ("//test/ext:R-TR", "R-TR", 5000),
    ]


def test_only_a_kept_declaration_moves_the_count_the_alias_index_is_keyed_on(tmp_path):
    """Fetching what is not an object of the kind - a search page, the metadata - does not rebuild the index."""
    data = {
        "meta": {"searchKinds": ["part"]},
        "objects/part": {},
        "search/part?q=10k": {
            "RC0603~yageo": {"type": "step", "path": "r.step"},
            "R-CT": {"type": "alias", "source": ":RC0603~yageo", "vendor": "digikey", "sku": "R-CT"},
        },
    }
    ctx, repo, _fake = _listing_context(tmp_path, data)
    count = repo.known_object_count("part")
    with repo._request_lock:
        repo._request_cache[repo._scope("search/part?q=nothing")] = {}
        # A lookup that found nothing is kept too, as None.
        repo._request_cache[repo._scope("objects/part/nowhere")] = None
    assert repo.known_object_count("part") == count

    repo.search("part", "10k")

    assert repo.known_object_count("part") == count + 2


def test_a_package_that_searches_has_something_in_it(tmp_path):
    """Listed by 'pc list packages -r' though it lists nothing: a distributor's category is one."""
    ctx, repo, _fake = _listing_context(tmp_path, {"meta": {"searchKinds": ["part"]}, "objects/part": {}})

    names = [p["name"] for p in ctx.get_all_packages(has_stuff=True)]
    assert "//test/ext" in names


def test_a_limit_that_is_not_a_positive_number_is_no_limit(tmp_path):
    """A JSON-RPC caller can send anything; it is not an error, and not one hit either."""
    data = {"meta": {"searchKinds": ["part"]}, "search/part?q=clip": {"a": {"type": "stl"}, "b": {"type": "stl"}}}
    ctx = pc.Context("examples")
    repo = ProjectExternalRepository(ctx, "//ext", str(tmp_path), config_obj={})
    repo._repository = FakeRepository(data)
    for limit in ("abc", -1, 0, None):
        assert [hit.name for hit in repo.search("part", "clip", limit)] == ["a", "b"], limit
    assert all("limit" not in key for key in repo._repository.keys)


# --- the key taken apart, for the plugin -------------------------------------------


@pytest.mark.parametrize(
    "key, query",
    [
        ("meta", {"what": "meta"}),
        ("deps", {"what": "deps"}),
        ("objects/part", {"what": "objects", "kind": "part"}),
        ("objects/part/763622", {"what": "object", "kind": "part", "name": "763622", "parameters": {}}),
        (
            "objects/part/763622;file=a%3Bb.stl,format=stl",
            {"what": "object", "kind": "part", "name": "763622", "parameters": {"file": "a;b.stl", "format": "stl"}},
        ),
        # A comma with no '=' continues the value, as 'parse_parameterized_name' reads it.
        (
            "objects/part/x;include=A,B",
            {"what": "object", "kind": "part", "name": "x", "parameters": {"include": "A,B"}},
        ),
        ("search/part?q=cable+clip&limit=5", {"what": "search", "kind": "part", "text": "cable clip", "limit": 5}),
        ("search/part?q=a%2Fb&limit=x", {"what": "search", "kind": "part", "text": "a/b"}),
        ("search/part?limit=0", {"what": "search", "kind": "part", "text": ""}),
        ("files/models/763622/a b.stl", {"what": "file", "path": "models/763622/a b.stl"}),
    ],
)
def test_a_key_is_taken_apart_the_way_partcad_spells_it(key, query):
    from partcad.project_external_repository import query_of

    assert query_of(key) == query


@pytest.fixture
def served_by(tmp_path):
    """'served_by(script)': the package '//models' of a package in 'tmp_path', served by the plugin 'script'.

    A real 'basic' plugin, run in the sandbox like any other. PartCAD keeps a
    plugin's answers on disk keyed on the plugin's name, so each one gets a name
    of its own - what a test sees is what its plugin answered, not what an
    earlier run's did - and is forgotten afterwards. The state directory stays
    where it is: moving it would move the sandbox too, and build a whole new one
    beside the one every other test shares.
    """
    made = []

    def serve(script):
        name = "plugin_" + uuid.uuid4().hex[:12]
        (tmp_path / (name + ".py")).write_text(textwrap.dedent(script))
        (tmp_path / "partcad.yaml").write_text(
            "dependencies:\n  models:\n    type: external\n    plugin: :%s\n"
            "repositories:\n  %s:\n    type: basic\n    path: %s.py\n" % (name, name, name)
        )
        ctx = pc.Context(str(tmp_path))
        models = ctx.get_project("//models")
        made.append((ctx.user_config.internal_state_dir, models.path))
        return models

    yield serve
    for state, path in made:
        shutil.rmtree(path, ignore_errors=True)
        shutil.rmtree(os.path.join(state, "cache", "external", os.path.basename(path)), ignore_errors=True)


def test_a_plugin_is_handed_the_key_taken_apart_and_the_key_as_well(served_by):
    models = served_by("""
        import json

        if __name__ == "get":
            key = request["key"]
            if key == "meta":
                output = {"result": {"instanceKinds": ["part"]}}
            elif key.startswith("objects/part/"):
                said = {"key": key, "query": request.get("query")}
                output = {"result": {"type": "step", "path": "x.step", "desc": json.dumps(said)}}
            else:
                output = {"result": None}
        else:
            output = {}
        """)
    config = models._fetch_object_instance_config("part", "763622;file=a%3Bb.stl,format=stl")
    said = json.loads(config["desc"])
    assert said["key"] == "objects/part/763622;file=a%3Bb.stl,format=stl"
    assert said["query"] == {
        "what": "object",
        "kind": "part",
        "name": "763622",
        "parameters": {"file": "a;b.stl", "format": "stl"},
        "subfolder": "",
    }


def test_a_plugin_imports_partcads_model_site_toolkit_wherever_it_runs(served_by):
    """'import plugin_models' is how a model-site plugin gets the toolkit: it is a wrapper, on the sandbox's path."""
    models = served_by("""
        import plugin_models

        if __name__ == "get":
            key = request["key"]
            if key == "meta":
                output = {"result": {"instanceKinds": ["part"]}}
            elif key.startswith("objects/part/"):
                q = request["query"]
                name = plugin_models.format_name(q["name"], q["parameters"])
                output = {"result": {"type": "step", "path": "x.step", "desc": name}}
            else:
                output = {"result": None}
        else:
            output = {}
        """)
    config = models._fetch_object_instance_config("part", "1;file=a%2Cb=c.stl")
    # Decoded by PartCAD on the way in, spelled the way PartCAD spells it on the way out.
    assert config["desc"] == "1;file=a%2Cb=c.stl"


def test_two_projects_with_a_plugin_of_one_name_are_each_answered_by_their_own(tmp_path):
    """The plugin's answers are kept by where it is declared, not by its name alone.

    Every project's root package is '//', so a plugin ':name' in two projects is
    '//:name' in both; kept under that, the second project was answered from the
    first one's cache. The name is the same in both here - and new to this run,
    so no earlier run's answers are in the way either.
    """
    name = "plugin_" + uuid.uuid4().hex[:12]
    made = []
    try:
        for project in ("first", "second"):
            directory = tmp_path / project
            directory.mkdir()
            (directory / (name + ".py")).write_text(textwrap.dedent("""
                if __name__ == "get":
                    key = request["key"]
                    if key == "meta":
                        output = {"result": {"instanceKinds": ["part"]}}
                    elif key.startswith("objects/part/"):
                        output = {"result": {"type": "step", "path": "x.step", "desc": "%s"}}
                    else:
                        output = {"result": None}
                else:
                    output = {}
                """ % project))
            (directory / "partcad.yaml").write_text(
                "dependencies:\n  models:\n    type: external\n    plugin: :%s\n"
                "repositories:\n  %s:\n    type: basic\n    path: %s.py\n" % (name, name, name)
            )
            ctx = pc.Context(str(directory))
            models = ctx.get_project("//models")
            made.append((ctx.user_config.internal_state_dir, models.path))
            assert models._fetch_object_instance_config("part", "1;file=a")["desc"] == project
        assert made[0][1] != made[1][1]
    finally:
        for state, path in made:
            shutil.rmtree(path, ignore_errors=True)
            shutil.rmtree(os.path.join(state, "cache", "external", os.path.basename(path)), ignore_errors=True)


# --------------------------------------------------------------------------- #
# A file that did not come says why                                           #
# --------------------------------------------------------------------------- #


def test_a_plugins_reason_for_answering_nothing_is_kept_by_key():
    """'Repository.get_data' keeps what the wrapper handed back as 'error', and forgets it on an answer."""
    from partcad.plugin_repository import Repository

    answers = {
        "files/a.stl": {"result": None, "error": {"kind": "Refused", "message": "a human check"}},
        "files/b.stl": {"result": "Yg=="},
        "files/c.stl": {"result": None},
    }

    async def query_data(key, query=None):
        return answers[key]

    repository = Repository("test", {})
    repository.query_data = query_data
    for key in answers:
        asyncio.run(repository.get_data(key))
    assert repository.refusal("files/a.stl") == {"kind": "Refused", "message": "a human check"}
    assert repository.refusal("files/b.stl") is None
    assert repository.refusal("files/c.stl") is None
    answers["files/a.stl"] = {"result": "YQ=="}
    asyncio.run(repository.get_data("files/a.stl"))
    assert repository.refusal("files/a.stl") is None


def test_a_package_reads_its_plugins_reason_under_its_own_scope():
    ctx = pc.Context("examples")
    repo, fake = _make_repo(ctx, {})
    repo._subfolder = "models"
    fake.refusal = lambda key: {"kind": "NeedsCredentials", "message": "log in"} if key == "models/files/x" else None
    assert repo.refusal("files/x") == "log in"
    assert repo.refusal("files/y") is None
    # A repository that keeps no reasons is one that gave none.
    repo._repository = FakeRepository({})
    assert repo.refusal("files/x") is None


def test_a_file_the_plugin_did_not_provide_is_reported_with_its_reason(tmp_path):
    from partcad import file_factory_plugin

    class Package:
        def __init__(self, why):
            self.why = why

        async def get_data_async(self, key):
            return None

        def refusal(self, key):
            assert key == "files/556482/tree.stl"
            return self.why

    said = "printables: tree.stl takes a signed-in Printables user: run 'pc login'"
    factory = file_factory_plugin.FileFactoryPlugin(None, Package(said), None, {"path": "556482/tree.stl"})
    with pytest.raises(Exception, match="did not provide the file: 556482/tree.stl: printables: .* run 'pc login'"):
        asyncio.run(factory.download(str(tmp_path / "tree.stl")))
    # And as before where the plugin gave no reason.
    factory = file_factory_plugin.FileFactoryPlugin(None, Package(None), None, {"path": "556482/tree.stl"})
    with pytest.raises(Exception, match=r"did not provide the file: 556482/tree.stl$"):
        asyncio.run(factory.download(str(tmp_path / "tree.stl")))
