#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How the import traversal schedules its work, and 'Context.import_dependencies'.

The traversal imports every package below the one it starts from on PartCAD's
pool, and it used to do that a level at a time: every import of a level had to
finish before any package they had loaded was looked at. One slow clone held
back everything below all of its siblings. 'pc update' walks the whole tree,
which for a workspace importing '//pub' is the whole public index, so that wait
was most of its wall time.
"""

import threading

import yaml

import partcad as pc


def _package(path, config):
    path.mkdir(parents=True, exist_ok=True)
    (path / "partcad.yaml").write_text(yaml.safe_dump(config))


def test_a_package_is_walked_as_soon_as_it_has_loaded_not_once_its_siblings_have(tmp_path, monkeypatch):
    _package(tmp_path, {"desc": "root"})
    _package(tmp_path / "slow", {"desc": "slow"})
    _package(tmp_path / "fast", {"desc": "fast"})
    _package(tmp_path / "fast" / "child", {"desc": "child"})
    ctx = pc.Context(str(tmp_path), search_root=False)
    reached = threading.Event()
    waited = []
    import_project = pc.Context.import_project

    def importing(self, parent, config):
        # '//slow' finishes only once the walk has gone below its sibling,
        # which a walk that waits for the whole level first never does.
        if config["name"] == "//slow":
            waited.append(reached.wait(timeout=30))
        project = import_project(self, parent, config)
        if config["name"] == "//fast/child":
            reached.set()
        return project

    monkeypatch.setattr(pc.Context, "import_project", importing)

    names = {p["name"] for p in ctx.get_all_packages(has_stuff=False)}

    assert waited == [True]
    assert {"//", "//slow", "//fast", "//fast/child"} <= names


def _workspace(tmp_path):
    _package(
        tmp_path,
        {
            "dependencies": {
                "lib": {"type": "local", "path": "lib"},
                "bad": {"type": "nonsense"},
            }
        },
    )
    _package(tmp_path / "lib", {"desc": "lib"})
    _package(tmp_path / "lib" / "below", {"desc": "below"})
    ctx = pc.Context(str(tmp_path), search_root=False)
    root = ctx.get_project("//")
    return ctx, root, root.dependencies()


def test_the_dependencies_are_imported_and_nothing_below_them(tmp_path):
    ctx, root, declared = _workspace(tmp_path)

    imported = ctx.import_dependencies([(root, "lib", declared["lib"])])

    assert [p.name for p in imported] == ["//lib"]
    assert "//lib/below" not in ctx.projects


def test_recursive_imports_everything_below_them_too(tmp_path):
    ctx, root, declared = _workspace(tmp_path)

    imported = ctx.import_dependencies([(root, "lib", declared["lib"])], recursive=True)

    assert sorted(p.name for p in imported) == ["//lib", "//lib/below"]


def test_a_dependency_that_does_not_load_is_left_out_and_the_rest_are_imported(tmp_path):
    """'import_project' answers None for it, having said why; the walk goes on without it."""
    ctx, root, declared = _workspace(tmp_path)

    imported = ctx.import_dependencies(
        [(root, "bad", declared["bad"]), (root, "lib", declared["lib"])],
        recursive=True,
    )

    assert sorted(p.name for p in imported) == ["//lib", "//lib/below"]


def test_nothing_to_import_imports_nothing(tmp_path):
    ctx, _, _ = _workspace(tmp_path)

    assert ctx.import_dependencies([]) == []
