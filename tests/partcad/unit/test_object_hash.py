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
import copy
import shutil

import pytest
import yaml

import partcad as pc
from partcad import object_hash, sandbox_versions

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
    assert not _changed(tmp_path, lambda package: package.update(pythonVersion=default))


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
