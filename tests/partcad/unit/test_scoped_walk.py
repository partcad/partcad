#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A walk over a subtree imports that subtree, and nothing beside it.

A workspace's root is often a package of the public index, and declares the
index as an 'onlyInRoot' dependency: 'examples/' is '//pub/examples/partcad' and
imports '//pub'. 'pc list all -r //pub/examples/partcad' followed that dependency
and loaded all of the index, plugin-backed catalogs included, to list the few
dozen packages below the examples. What it listed was right, so only what gets
loaded shows the difference, and that is what is asserted here.
"""

import pytest
import yaml

import partcad as pc

ROOT = "//pub/examples/mine"


def _package(path, config):
    path.mkdir(parents=True, exist_ok=True)
    (path / "partcad.yaml").write_text(yaml.safe_dump(config))


@pytest.fixture
def ctx(tmp_path):
    """A root that is a package of the index it imports, as 'examples/' is."""
    workspace = tmp_path / "workspace"
    index = tmp_path / "index"
    _package(
        workspace,
        {
            "name": ROOT,
            "dependencies": {"pub": {"type": "local", "path": str(index), "onlyInRoot": True}},
        },
    )
    _package(workspace / "sub", {"desc": "sub"})
    _package(workspace / "sub" / "deep", {"desc": "deep"})
    # Beside '//pub/examples/mine/sub', and named so that only a path comparison tells.
    _package(workspace / "subway", {"desc": "subway"})
    _package(
        index,
        {
            # Below the root, and declared by the index rather than by the root.
            "dependencies": {"examples/mine/contributed": {"type": "local", "path": "../contributed"}},
        },
    )
    _package(tmp_path / "contributed", {"desc": "contributed"})
    _package(index / "catalog", {"desc": "catalog"})
    _package(index / "catalog" / "category", {"desc": "category"})
    return pc.Context(str(workspace))


def _walk(ctx, parent_name=None):
    return {p["name"] for p in ctx.get_all_packages(parent_name=parent_name, has_stuff=False)}


def test_nothing_outside_of_the_requested_package_is_loaded(ctx):
    _walk(ctx, ROOT)

    assert "//pub/catalog" not in ctx.projects
    assert "//pub/catalog/category" not in ctx.projects


def test_everything_below_the_requested_package_is_still_found(ctx):
    """Including what a package above it declares there, which is why those are still imported."""
    assert _walk(ctx, ROOT) == {
        ROOT,
        ROOT + "/sub",
        ROOT + "/sub/deep",
        ROOT + "/subway",
        ROOT + "/contributed",
    }


def test_a_walk_from_below_the_root_does_not_load_its_siblings(ctx):
    assert ctx.get_project(ROOT + "/sub") is not None  # as every operation does before it walks

    assert _walk(ctx, ROOT + "/sub") == {ROOT + "/sub", ROOT + "/sub/deep"}
    assert ROOT + "/subway" not in ctx.projects
    assert "//pub/catalog" not in ctx.projects


def test_a_walk_of_the_index_loads_all_of_it(ctx):
    assert ctx.get_project("//pub") is not None

    assert {"//pub", "//pub/catalog", "//pub/catalog/category"} <= _walk(ctx, "//pub")


def test_a_walk_with_no_package_named_loads_everything_the_workspace_reaches(ctx):
    assert {ROOT, ROOT + "/sub", "//pub", "//pub/catalog", "//pub/catalog/category"} <= _walk(ctx)
