#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The one hash an object has ('partcad.object_hash', 'Shape.get_hash_async'): what moves it, and what does not.

Nothing here builds a shape: an object is told from what it was by what it is
declared as and made of, which is known before anything of it is built.
"""

import asyncio
import contextlib
import copy
import shutil

import pytest
import yaml

import partcad as pc
from partcad import discovered_dependencies, object_hash, sandbox_versions, wrapper_container
from partcad.cache import Cache
from partcad.shape import Shape
from partcad.type_wrapper import TypeWrapperFactory

SCRIPT = "from build123d import *\nshow_object(Box(1, 1, 1))\n"

PACKAGE = {
    "sketches": {"outline": {"type": "basic", "square": 10}},
    "interfaces": {"face": {"ports": {"p": {"sketch": "outline"}}}},
    "parts": {
        "sheet": {"type": "extrude", "sketch": "outline", "depth": 2},
        "bracket": {
            "type": "build123d",
            "implements": {"face": {}},
            "manufacturing": {"method": "subtractive", "source": "sheet"},
        },
        "copy": {"type": "alias", "source": "bracket"},
    },
    "assemblies": {"frame": {"type": "assy"}},
}


def _write(root, package, script=SCRIPT, assy="links:\n  - part: bracket\n"):
    root.mkdir(parents=True, exist_ok=True)
    (root / "partcad.yaml").write_text(yaml.safe_dump(package, sort_keys=False))
    (root / "bracket.py").write_text(script)
    (root / "frame.assy").write_text(assy)
    return root


def _described(root, kind, name):
    ctx = pc.Context(str(root), search_root=False)
    return asyncio.run(object_hash.described_async(ctx, ctx.get_project("//"), kind, name))


def _hash(root, kind="part", name="bracket"):
    return _described(root, kind, name)[0]


def _changed(tmp_path, change, kind="part", name="bracket"):
    """Whether 'change', made to the package, moves the hash of '<kind> <name>'."""
    package = copy.deepcopy(PACKAGE)
    change(package)
    return _hash(_write(tmp_path / "a", PACKAGE), kind, name) != _hash(_write(tmp_path / "b", package), kind, name)


def test_it_is_the_same_wherever_the_package_is(tmp_path):
    """In another directory, checked out on Windows, with the files written at another time."""
    here = _write(tmp_path / "here", PACKAGE)
    there = _write(tmp_path / "there", PACKAGE)
    (there / "bracket.py").write_bytes(SCRIPT.replace("\n", "\r\n").encode())
    for kind, name in (("part", "bracket"), ("sketch", "outline"), ("interface", "face"), ("assembly", "frame")):
        assert _hash(here, kind, name) is not None
        assert _hash(here, kind, name) == _hash(there, kind, name), name


def test_it_is_the_one_the_cache_is_kept_under(tmp_path):
    root = _write(tmp_path, PACKAGE)
    part = pc.Context(str(root), search_root=False).get_part("//:bracket")
    assert asyncio.run(part.get_cache_key_async()) == _hash(root)


def test_an_object_that_is_not_cached_has_one_all_the_same(tmp_path):
    package = copy.deepcopy(PACKAGE)
    package["parts"]["bracket"]["cache"] = False
    root = _write(tmp_path, package)
    part = pc.Context(str(root), search_root=False).get_part("//:bracket")
    assert asyncio.run(part.get_cache_key_async()) is None
    assert _hash(root) is not None


def test_what_people_say_about_an_object_is_not_what_it_is(tmp_path):
    def described(package):
        package["parts"]["bracket"].update(desc="Holds the shelf", comments=[{"text": "thicker?"}])
        package["parts"]["bracket"]["manufacturing"]["desc"] = "Laser it"

    assert not _changed(tmp_path, described)


def test_its_code_is_in_it(tmp_path):
    other = _write(tmp_path / "b", PACKAGE, script=SCRIPT.replace("1, 1, 1", "2, 1, 1"))
    assert _hash(_write(tmp_path / "a", PACKAGE)) != _hash(other)


# --------------------------------------------------------------------------- #
# 'manufacturing:'                                                            #
# --------------------------------------------------------------------------- #


def test_how_it_is_manufactured_is_in_it(tmp_path):
    assert _changed(tmp_path, lambda package: package["parts"]["bracket"]["manufacturing"].update(method="additive"))


def test_the_stock_is_in_it_by_what_the_stock_is(tmp_path):
    """And so is whatever the stock is made of."""

    def thicker(package):
        package["parts"]["sheet"]["depth"] = 3

    assert _changed(tmp_path / "stock", thicker)
    assert _changed(tmp_path / "sketch", lambda package: package["sketches"]["outline"].update(square=11))


def test_the_stock_is_not_in_it_by_what_the_stock_is_called(tmp_path):
    def renamed(package):
        parts = package["parts"]
        parts["plate"] = parts.pop("sheet")
        parts["bracket"]["manufacturing"]["source"] = "plate"

    assert not _changed(tmp_path / "renamed", renamed)

    def spelled_out(package):
        package["parts"]["bracket"]["manufacturing"]["source"] = "//:sheet"

    assert not _changed(tmp_path / "spelled", spelled_out)


def test_a_stock_that_is_not_there_is_told_from_one_that_is(tmp_path):
    def gone(package):
        del package["parts"]["sheet"]

    assert _changed(tmp_path, gone)


def test_an_object_made_of_itself_has_no_hash(tmp_path):
    package = copy.deepcopy(PACKAGE)
    package["parts"]["sheet"]["manufacturing"] = {"method": "subtractive", "source": "bracket"}
    root = _write(tmp_path, package)
    assert _hash(root) is None
    assert _hash(root, "assembly", "frame") is None


def test_a_part_that_names_itself_has_one(tmp_path):
    """It is made of nothing else, so everything it is made of is in its hash already."""
    package = copy.deepcopy(PACKAGE)
    package["parts"]["bracket"]["manufacturing"]["source"] = "bracket"
    root = _write(tmp_path / "itself", package)
    assert _hash(root) is not None
    (root / "bracket.py").write_text(SCRIPT.replace("1, 1, 1", "1, 1, 2"))
    assert _hash(root) != _hash(_write(tmp_path / "before", package))


@pytest.mark.parametrize("cached", [True, False], ids=["a design that is cached", "a design that is not"])
def test_what_makes_a_part_made_on_demand_is_in_it(tmp_path, monkeypatch, cached):
    package = copy.deepcopy(PACKAGE)
    package["parts"]["sheet"]["cache"] = cached
    package["parts"]["printed"] = {
        "manufacturing": {"method": "additive", "source": "sheet", "fff": {"layerHeight": 0.2}},
    }
    root = _write(tmp_path, package)
    hashes = []
    for implementation in ("//builtin/cam:fff", "//some/other:slicer"):
        ctx = pc.Context(str(root), search_root=False)
        # Put back afterwards: every context of the process shares the one configuration.
        monkeypatch.setattr(ctx.user_config, "cam_implementation", implementation)
        printed = ctx.get_part("//:printed")
        hashes.append(printed.get_hash())
        assert (printed.get_cache_key() is not None) is cached
    assert None not in hashes
    assert hashes[0] != hashes[1]


def test_what_a_part_is_made_from_moves_what_is_made_of_the_part(tmp_path):
    def thicker(package):
        package["parts"]["sheet"]["depth"] = 3

    assert _changed(tmp_path / "assembly", thicker, "assembly", "frame")
    assert _changed(tmp_path / "alias", thicker, "part", "copy")


def test_an_alias_is_what_it_points_at(tmp_path):
    root = _write(tmp_path, PACKAGE)
    assert _hash(root, "part", "copy") == _hash(root, "part", "bracket")


# --------------------------------------------------------------------------- #
# The Python that builds it                                                   #
# --------------------------------------------------------------------------- #


def test_the_python_of_the_package_is_in_it(tmp_path):
    assert _changed(tmp_path / "version", lambda package: package.update(pythonVersion="3.13"))
    assert _changed(tmp_path / "requirements", lambda package: package.update(pythonRequirements=["numpy==2.0.0"]))


def test_the_python_it_would_run_on_anyway_is_no_other(tmp_path):
    """What is hashed is the version it comes to, not whether the package wrote it down."""
    default = sandbox_versions.DEFAULT_PYTHON_VERSION
    assert not _changed(tmp_path, lambda package: package.update(pythonVersion=str(default)))


def test_requirements_are_the_same_wherever_they_are_said(tmp_path):
    """The package's and the part's are installed into one sandbox: what is in it is what counts."""
    package = dict(copy.deepcopy(PACKAGE), pythonRequirements=["numpy==2.0.0"])
    part = copy.deepcopy(PACKAGE)
    part["parts"]["bracket"]["pythonRequirements"] = ["numpy==2.0.0"]
    both = dict(copy.deepcopy(part), pythonRequirements=["numpy==2.0.0"])
    hashes = {_hash(_write(tmp_path / str(i), said)) for i, said in enumerate((package, part, both))}
    assert len(hashes) == 1
    assert hashes != {_hash(_write(tmp_path / "none", PACKAGE))}


def test_the_python_of_the_package_is_nothing_to_what_no_python_builds(tmp_path):
    """An extruded sketch is PartCAD's own to build: the versions the package pins for its scripts are not its."""

    def pinned(package):
        package["pythonRequirements"] = ["numpy==2.0.0"]

    assert _changed(tmp_path / "script", pinned)
    assert not _changed(tmp_path / "sketch", pinned, "interface", "face")


# --------------------------------------------------------------------------- #
# What it uses, and what is not a shape                                       #
# --------------------------------------------------------------------------- #


def test_everything_it_uses_is_listed_with_its_own_hash(tmp_path):
    root = _write(tmp_path, PACKAGE)
    digest, dependencies = _described(root, "part", "bracket")
    assert dependencies == {
        "//:face": _hash(root, "interface", "face"),
        "//:sheet": _hash(root, "part", "sheet"),
    }
    assert digest not in dependencies.values()


@pytest.mark.parametrize(
    "named",
    [
        {"visual": ":looks"},
        {"qual": {"sim": {"stands": {"path": "//builtin/none:none", "scene": ":world"}}}},
    ],
    ids=["what it is drawn as", "what it is simulated in"],
)
def test_what_is_in_no_hash_of_it_is_not_listed_nor_asked_for_one(tmp_path, monkeypatch, named):
    """Nothing of it can move the object's hash, and asking may be building it: a model only a build finds the files of."""
    package = copy.deepcopy(PACKAGE)
    package["parts"]["looks"] = {"type": "build123d", "path": "bracket.py"}
    package["scenes"] = {"world": {"type": "assy", "path": "frame.assy"}}
    before = _described(_write(tmp_path / "before", package), "part", "bracket")

    package["parts"]["bracket"].update(named)
    asked = []
    get_hash_async = Shape.get_hash_async

    async def noted(self):
        asked.append(self.name)
        return await get_hash_async(self)

    monkeypatch.setattr(Shape, "get_hash_async", noted)
    assert _described(_write(tmp_path / "after", package), "part", "bracket") == before
    assert not {"looks", "world"} & set(asked)


def test_an_instance_it_uses_is_listed_as_the_instance(tmp_path):
    package = copy.deepcopy(PACKAGE)
    package["parts"]["sheet"] = {"type": "build123d", "path": "bracket.py", "parameters": {"depth": 2}}
    package["parts"]["bracket"]["manufacturing"]["source"] = "sheet;depth=3"
    root = _write(tmp_path, package)
    _digest, dependencies = _described(root, "part", "bracket")
    assert sorted(dependencies) == ["//:face", "//:sheet;depth=3"]
    assert dependencies["//:sheet;depth=3"] == _hash(root, "part", "sheet;depth=3") != _hash(root, "part", "sheet")


def test_an_interface_is_its_ports_and_what_they_are_drawn_as(tmp_path):
    def wider(package):
        package["sketches"]["outline"]["square"] = 11

    assert _changed(tmp_path / "sketch", wider, "interface", "face")
    assert _changed(
        tmp_path / "port", lambda package: package["interfaces"]["face"]["ports"].update(q={}), "interface", "face"
    )


def test_an_object_that_cannot_be_made_is_told_by_its_declaration(tmp_path):
    package = copy.deepcopy(PACKAGE)
    package["parts"]["broken"] = {"type": "step", "path": "not-there.step"}
    root = _write(tmp_path / "a", package)
    broken = _hash(root, "part", "broken")
    assert broken is not None
    shutil.copytree(root, tmp_path / "b")
    assert _hash(tmp_path / "b", "part", "broken") == broken
    assert _hash(root, "part", "nothing-of-the-kind") is None


@pytest.mark.parametrize("key, value", [("vendor", "acme"), ("sku", "B-12"), ("url", "https://example.com")])
def test_who_sells_it_is_not_what_it_is(tmp_path, key, value):
    """A question for the checks that ask it, whose own hash it is in (see 'Qualification.READS')."""
    assert not _changed(tmp_path, lambda package: package["parts"]["bracket"].update({key: value}))


# --------------------------------------------------------------------------- #
# A type of a package's own                                                   #
# --------------------------------------------------------------------------- #


def _typed(root, of_type=(), of_part=(), **declared):
    """A part of a type of the package's own, declared with 'declared', each stating the requirements given."""
    package = {
        "partTypes": {"boxed": {"path": "reader.py", "pythonRequirements": list(of_type), **declared}},
        "parts": {"crate": {"type": ":boxed", "pythonRequirements": list(of_part)}},
    }
    root.mkdir(parents=True, exist_ok=True)
    (root / "partcad.yaml").write_text(yaml.safe_dump(package))
    (root / "reader.py").write_text("output = {}\n")
    return pc.Context(str(root), search_root=False).get_part("//:crate")


def test_a_requirement_is_the_same_whether_the_type_or_the_object_says_it(tmp_path):
    said = (["six==1.16.0"], []), ([], ["six==1.16.0"]), (["six==1.16.0"], ["six==1.16.0"])
    parts = [_typed(tmp_path / str(i), *each) for i, each in enumerate(said)]
    assert len({part.get_hash() for part in parts}) == 1
    assert len({part.environment_cache_key for part in parts}) == 1
    assert "six==1.16.0" in parts[0].environment_cache_key
    assert parts[0].get_hash() != _typed(tmp_path / "none").get_hash()


def test_two_versions_of_one_requirement_are_told_by_who_asks_for_which(tmp_path):
    """The type's is installed last, so it is the one that is there."""
    one = _typed(tmp_path / "one", ["six==1.16.0"], ["six==1.15.0"])
    other = _typed(tmp_path / "other", ["six==1.15.0"], ["six==1.16.0"])
    assert None not in (one.get_hash(), other.get_hash())
    assert one.get_hash() != other.get_hash()


@pytest.mark.parametrize(
    "declared",
    [{"requireSolid": True}, {"container": {"image": "ghcr.io/example/reader:1", "name": "reader"}}],
    ids=["held to a solid", "in a container known late"],
)
def test_a_preparation_that_failed_leaves_nothing_out_of_the_next(tmp_path, monkeypatch, declared):
    expected = _typed(tmp_path / "expected", **declared).get_hash()
    declaration = wrapper_container.declaration
    if "container" in declared:
        monkeypatch.setattr(wrapper_container, "declaration", lambda *_: None)
    part = _typed(tmp_path / "failed", **declared)
    monkeypatch.setattr(wrapper_container, "declaration", declaration)
    key_on_reported = TypeWrapperFactory._key_on_reported_async

    async def fails(self, shape):
        raise RuntimeError("the cache could not be read")

    monkeypatch.setattr(TypeWrapperFactory, "_key_on_reported_async", fails)
    with pytest.raises(RuntimeError):
        part.get_hash()
    monkeypatch.setattr(TypeWrapperFactory, "_key_on_reported_async", key_on_reported)
    assert part.get_hash() == expected is not None


@pytest.mark.parametrize("raises", [True, False], ids=["raising", "saying so"])
def test_an_object_only_a_build_can_tell_has_no_hash_until_it_builds(tmp_path, monkeypatch, raises):
    part = _typed(tmp_path, reportsDependencies=True)
    builds = []

    async def get_wrapped(ctx):
        builds.append(ctx)
        if raises:
            raise RuntimeError("it does not build")

    monkeypatch.setattr(part, "get_wrapped", get_wrapped)
    assert part.get_hash() is None
    assert part.get_hash() is None
    assert len(builds) == 1
    # What a build that goes through later is kept under, and what is said then.
    assert part.get_cache_key() is not None
    part.build_to_hash = None
    assert part.get_hash() is not None


@pytest.mark.parametrize("kept", [True, False], ids=["kept", "not kept"])
@pytest.mark.parametrize("known", [None, ["older.txt"]], ids=["the first build", "one that reads another file"])
def test_an_object_is_told_by_what_its_build_read_whether_or_not_the_list_is_kept(tmp_path, monkeypatch, known, kept):
    """A hash without those files would go on standing for it after one of them had changed."""
    factories = []
    key_on_discovered = TypeWrapperFactory._key_on_discovered

    async def remembered(self, shape):
        factories.append(self)
        await key_on_discovered(self, shape)

    async def read_data_async(self, key, keys):
        listed = known if keys == [discovered_dependencies.KEY] else None
        return {} if listed is None else {discovered_dependencies.KEY: discovered_dependencies.serialize(listed)}

    async def write_data_async(self, *args, **kwargs):
        if not kept:
            raise OSError("no space left on device")
        return {}

    monkeypatch.setattr(TypeWrapperFactory, "_key_on_discovered", remembered)
    monkeypatch.setattr(Cache, "read_data_async", read_data_async)
    monkeypatch.setattr(Cache, "write_data_async", write_data_async)
    part = _typed(tmp_path, reportsDependencies=True)
    for name in ("older.txt", "read.txt"):
        (tmp_path / name).write_text(name)
    asyncio.run(part.prepare_async())
    (factory,) = factories

    async def get_wrapped(ctx):
        """Nothing here builds: what the build does once its script has answered is all there is to ask."""

    monkeypatch.setattr(part, "get_wrapped", get_wrapped)
    with contextlib.nullcontext() if kept else pytest.raises(OSError):
        asyncio.run(factory._record_discovered(part, ["read.txt"]))
    assert part.get_hash() == discovered_dependencies.keyed_on(factory._declared_key, ["read.txt"], str(tmp_path)).get()


def test_an_object_read_back_rather_than_built_has_the_hash_it_is_kept_under(tmp_path, monkeypatch):
    """What reported a file is kept under a key that covers it, so nothing found without one has any."""
    part = _typed(tmp_path, reportsDependencies=True)

    async def get_wrapped(ctx):
        return {"brep": b"kept"}

    monkeypatch.setattr(part, "get_wrapped", get_wrapped)
    assert part.get_hash() == part.get_cache_key() is not None
