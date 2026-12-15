#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Removing a tree below a directory descriptor, following no link."""

import os

import pytest

from partcad_utils import no_follow

pytestmark = pytest.mark.skipif(
    not no_follow.BY_DIRECTORY or not hasattr(os, "symlink"), reason="descriptors and symbolic links"
)


def _target(tmp_path):
    target = tmp_path / "victim"
    (target / "inside").mkdir(parents=True)
    (target / "precious").write_text("the user's")
    (target / "inside" / "deeper").write_text("the user's too")
    return target


def _untouched(target):
    assert sorted(os.listdir(target)) == ["inside", "precious"]
    assert (target / "precious").read_text() == "the user's"
    assert (target / "inside" / "deeper").read_text() == "the user's too"


def test_a_link_inside_a_tree_is_removed_as_the_link_it_is_and_its_target_left(tmp_path):
    """R9: statting an entry through its link took a link to a directory for the directory."""
    target = _target(tmp_path)
    tree = tmp_path / "records" / "run"
    (tree / "sub").mkdir(parents=True)
    (tree / "kept.txt").write_text("the run's")
    os.symlink(target, tree / "to-a-directory")
    os.symlink(target / "precious", tree / "sub" / "to-a-file")
    os.symlink(tmp_path / "nothing-here", tree / "dangling")

    at = os.open(tmp_path / "records", os.O_RDONLY | no_follow.DIRECTORY)
    try:
        no_follow.remove_tree_at(at, "run")
    finally:
        os.close(at)

    assert not os.path.lexists(tree)
    _untouched(target)


def test_a_tree_that_is_itself_a_link_is_not_entered(tmp_path):
    target = _target(tmp_path)
    (tmp_path / "records").mkdir()
    os.symlink(target, tmp_path / "records" / "run")

    at = os.open(tmp_path / "records", os.O_RDONLY | no_follow.DIRECTORY)
    try:
        with pytest.raises(OSError):
            no_follow.remove_tree_at(at, "run")
    finally:
        os.close(at)

    _untouched(target)
