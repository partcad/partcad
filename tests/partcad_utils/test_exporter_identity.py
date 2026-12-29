#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which exporter wrote a copy: a version and what its wrappers and built-in packages hold.

'pc ide open' makes a copy again when another exporter made it, and the version
alone does not say that: a checkout changes its wrappers without changing its
version, and so does the editable install every developer runs. So what the
files hold is in the identity, and only what they hold -- not when they were
written, which a fresh checkout of the same tree changes.
"""

import os

from partcad_utils import exporter_identity


def _tree(root, files):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return str(root)


def test_a_tree_is_what_its_files_hold(tmp_path):
    one = _tree(tmp_path / "one", {"wrapper_export.py": b"A = 1\n", "sub/render_svg.py": b"B = 2\n"})
    same = _tree(tmp_path / "same", {"wrapper_export.py": b"A = 1\n", "sub/render_svg.py": b"B = 2\n"})
    edited = _tree(tmp_path / "edited", {"wrapper_export.py": b"A = 1\n", "sub/render_svg.py": b"B = 3\n"})
    renamed = _tree(tmp_path / "renamed", {"wrapper_export.py": b"A = 1\n", "sub/render_dxf.py": b"B = 2\n"})

    assert exporter_identity.tree_digest(one) == exporter_identity.tree_digest(same)
    assert exporter_identity.tree_digest(one) != exporter_identity.tree_digest(edited)
    assert exporter_identity.tree_digest(one) != exporter_identity.tree_digest(renamed)


def test_a_tree_is_not_when_its_files_were_written(tmp_path):
    root = _tree(tmp_path / "tree", {"wrapper_export.py": b"A = 1\n"})
    before = exporter_identity.tree_digest(root)
    os.utime(os.path.join(root, "wrapper_export.py"), (1_000_000_000, 1_000_000_000))
    assert exporter_identity.tree_digest(root) == before


def test_what_is_not_code_is_left_out_of_a_tree(tmp_path):
    root = _tree(tmp_path / "tree", {"wrapper_export.py": b"A = 1\n"})
    before = exporter_identity.tree_digest(root)
    _tree(tmp_path / "tree", {"__pycache__/wrapper_export.cpython-313.pyc": b"\x00", ".git/HEAD": b"ref"})
    assert exporter_identity.tree_digest(root) == before


def test_no_tree_and_no_file_have_no_digest(tmp_path):
    assert exporter_identity.tree_digest(str(tmp_path / "absent")) is None
    assert exporter_identity.file_digest(str(tmp_path / "absent")) is None


def test_the_identity_changes_with_the_version_and_with_what_a_wrapper_holds(tmp_path, monkeypatch):
    import importlib.util

    package = tmp_path / "partcad"
    _tree(package, {"wrappers/wrapper_export.py": b"A = 1\n", "builtin/render/partcad.yaml": b"name: render\n"})
    spec = importlib.util.spec_from_loader("partcad", loader=None, is_package=True)
    spec.submodule_search_locations = [str(package)]
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: spec if name == "partcad" else None)

    first = exporter_identity.identity("1.2.3")
    assert exporter_identity.identity("1.2.3") == first
    assert exporter_identity.identity("1.2.4") != first

    (package / "wrappers" / "wrapper_export.py").write_bytes(b"A = 2\n")
    edited = exporter_identity.identity("1.2.3")
    assert edited != first

    (package / "builtin" / "render" / "partcad.yaml").write_bytes(b"name: render2\n")
    assert exporter_identity.identity("1.2.3") != edited
