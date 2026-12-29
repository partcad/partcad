#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What PartCAD copies into a record before an implementation runs ('records.put_tree'): directories and files, nothing else.

The scene a simulation is handed is written into its record from a directory
PartCAD made - by its path, or through the descriptor 'staging' holds - and
copied the way 'put' writes a model: every directory and regular file below
it, a link or a named pipe in it passed over and never followed, and whatever
is in the record in the way of what is copied - a file where a directory goes,
a directory where a file goes, an older file - replaced rather than written
through.
"""

import os

import pytest

from partcad import records

POSIX = os.name != "nt"


def _source(root):
    """'root' as PartCAD writes a scene: a file, a directory of files below it, and - on POSIX - a link and a pipe."""
    root.mkdir()
    (root / "scene.xml").write_text("<scene/>")
    (root / "meshes").mkdir()
    (root / "meshes" / "block.stl").write_text("solid block")
    (root / "meshes" / "deeper").mkdir()
    (root / "meshes" / "deeper" / "floor.stl").write_text("solid floor")
    if POSIX:
        os.symlink(root / "scene.xml", root / "link.xml")
        os.symlink(root / "meshes", root / "linked-meshes")
        os.mkfifo(root / "pipe")
    return root


def _in_the_way(record):
    """A record holding what is in the way of the copy: a file where a directory goes, a directory where a file goes.

    Only where a record is written through its descriptor: on Windows, which
    has no 'dir_fd', it is written by its path, and what is in the way stays
    in the way - the known limit 'put_tree' says it has there.
    """
    record.mkdir()
    if POSIX:
        (record / "meshes").write_text("a file where a directory goes")
        (record / "scene.xml").mkdir()
        (record / "scene.xml" / "inside").write_text("a directory where a file goes")
    (record / "kept.txt").write_text("what the record had besides")
    return record


def _tree(root):
    found = {}
    for directory, dirs, files in os.walk(root):
        for name in dirs + files:
            path = os.path.join(directory, name)
            relative = os.path.relpath(path, root).replace(os.sep, "/")
            found[relative] = "dir" if os.path.isdir(path) else open(path).read()
    return found


EXPECTED = {
    "kept.txt": "what the record had besides",
    "scene.xml": "<scene/>",
    "meshes": "dir",
    "meshes/block.stl": "solid block",
    "meshes/deeper": "dir",
    "meshes/deeper/floor.stl": "solid floor",
}


def test_a_directory_by_its_path_is_copied_whole_but_for_what_is_no_file(tmp_path):
    source = _source(tmp_path / "scene")
    record = _in_the_way(tmp_path / "record")
    records.put_tree(str(record), str(source))
    assert _tree(record) == EXPECTED


@pytest.mark.skipif(not POSIX, reason="a staging directory is held by its descriptor where there is 'dir_fd'")
def test_a_staging_directory_is_copied_through_what_it_holds(tmp_path):
    record = _in_the_way(tmp_path / "record")
    with records.staging("scene-", directory=str(tmp_path)) as held:
        root = _source(tmp_path / "written")
        for name in os.listdir(root):
            os.rename(root / name, os.path.join(str(held), name))
        records.put_tree(str(record), held)
    assert _tree(record) == EXPECTED


def test_a_record_that_is_not_there_is_not_written(tmp_path):
    source = _source(tmp_path / "scene")
    with pytest.raises(records.NotARecord):
        records.put_tree(str(tmp_path / "no-record"), str(source))
