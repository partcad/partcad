#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What comes back of a command into a directory its caller holds open goes through that directory, never its path.

A record ('partcad.records.Opened') is a path with a descriptor. A sandbox that
is sent files writes back what the command wrote into its record; done by the
path, a record swapped for a link by a process an earlier run left behind had
the files written into whatever the link pointed at. The review of the stage-3
fixes (S1) found the scene of a simulation reaching a victim that way; this is
the same class, at the write-back.
"""

import os

import pytest

from partcad_utils import container_files, container_service, no_follow


class Held(str):
    """A path with the descriptor of the directory it named when it was opened, as 'records.Opened' is."""

    def __new__(cls, path):
        self = super().__new__(cls, path)
        self.fd = os.open(path, os.O_RDONLY | no_follow.DIRECTORY)
        return self

    def close(self):
        os.close(self.fd)


BACK = {
    "dirs": ["meshes", "empty"],
    "files": [
        ["model.xml", 0o644, b"<mujoco/>"],
        ["meshes/block.stl", 0o755, container_service.pack_blob(b"solid block\nendsolid block\n" * 64)],
    ],
}


def _victim(tmp_path):
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "precious").write_text("the user's")
    return victim


@pytest.mark.skipif(not no_follow.BY_DIRECTORY, reason="descriptors")
def test_a_held_directory_is_written_back_through_its_descriptor_as_a_path_would_have_been(tmp_path):
    record = tmp_path / "record"
    record.mkdir()
    held = Held(str(record))
    try:
        container_files.write_back({"output_dirs": {str(record): BACK}}, output_dirs=[held])
    finally:
        held.close()

    assert (record / "model.xml").read_bytes() == b"<mujoco/>"
    assert (record / "meshes" / "block.stl").read_text().startswith("solid block")
    assert (record / "empty").is_dir()
    assert os.stat(record / "meshes" / "block.stl").st_mode & 0o111


@pytest.mark.skipif(not hasattr(os, "symlink") or not no_follow.BY_DIRECTORY, reason="symbolic links, descriptors")
@pytest.mark.parametrize("how", ["renamed", "removed"])
def test_a_held_directory_swapped_for_a_link_writes_nothing_through_the_link(tmp_path, how):
    import shutil

    record = tmp_path / "record"
    record.mkdir()
    victim = _victim(tmp_path)
    held = Held(str(record))
    try:
        if how == "renamed":
            os.rename(record, tmp_path / "aside")
        else:
            shutil.rmtree(record)
        os.symlink(victim, record)
        try:
            container_files.write_back({"output_dirs": {str(record): BACK}}, output_dirs=[held])
        except OSError:
            # A directory removed from under its holder takes no files.
            assert how == "removed"
    finally:
        held.close()

    assert sorted(os.listdir(victim)) == ["precious"]
    if how == "renamed":
        # What came back is in the directory that was opened, wherever it is now.
        assert (tmp_path / "aside" / "model.xml").read_bytes() == b"<mujoco/>"


@pytest.mark.skipif(not hasattr(os, "symlink") or not no_follow.BY_DIRECTORY, reason="symbolic links, descriptors")
def test_a_link_inside_a_held_directory_is_replaced_and_never_written_through(tmp_path):
    record = tmp_path / "record"
    record.mkdir()
    victim = _victim(tmp_path)
    os.symlink(victim / "precious", record / "model.xml")
    os.symlink(victim, record / "meshes")
    held = Held(str(record))
    try:
        container_files.write_back({"output_dirs": {str(record): BACK}}, output_dirs=[held])
    finally:
        held.close()

    assert (victim / "precious").read_text() == "the user's"
    assert sorted(os.listdir(victim)) == ["precious"]
    assert not os.path.islink(record / "model.xml") and not os.path.islink(record / "meshes")
    assert (record / "meshes" / "block.stl").is_file()


@pytest.mark.skipif(not no_follow.BY_DIRECTORY, reason="descriptors")
@pytest.mark.parametrize("name", ["../out.txt", "/etc/out.txt", "a//b", "a/./b", ""])
def test_a_name_that_is_no_name_inside_the_directory_is_refused(tmp_path, name):
    record = tmp_path / "record"
    record.mkdir()
    held = Held(str(record))
    try:
        with pytest.raises(container_service.ExecuteError):
            container_files.write_back(
                {"output_dirs": {str(record): {"files": [[name, 0o644, b"x"]]}}}, output_dirs=[held]
            )
    finally:
        held.close()
    assert os.listdir(record) == []
