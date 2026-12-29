#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What comes back of a command into a directory is put there whole: written beside its name, renamed to it.

A feed's spool is taken out of while the run goes on (`partcad.feeds`), and in a
container that is sent files, the frames a run wrote after the last `collect`
come back with the answer - written into the spool on another thread while that
goes on. Written over in place, such a frame was there, empty, between being
made and being written, and a drain that listed it then refused it ("frame 18
is not one: a frame is JSON") and drew the run without it.
"""

import os

import pytest

from partcad_utils import container_files, container_service, no_follow


class Held(str):
    """A path with the descriptor of the directory it named, as 'records.Opened' is."""

    def __new__(cls, path):
        self = super().__new__(cls, path)
        self.fd = os.open(path, os.O_RDONLY | no_follow.DIRECTORY)
        return self

    def close(self):
        os.close(self.fd)


FRAME = b'{"index": 18, "time": 0.72}'
NEW = {"frame-00000018.json": FRAME, "model.xml": b"<mujoco/>", "run.sh": b"#!/bin/sh\n"}
BACK = {
    "dirs": [],
    "files": [
        ["frame-00000018.json", 0o644, FRAME],
        ["model.xml", 0o644, b"<mujoco/>"],
        ["run.sh", 0o755, b"#!/bin/sh\n"],
    ],
}


def _directory(tmp_path):
    spool = tmp_path / "spool"
    spool.mkdir()
    # Two files the answer writes over, one of them of a mode of its own.
    (spool / "model.xml").write_bytes(b"old")
    (spool / "run.sh").write_bytes(b"old")
    if os.name != "nt":
        os.chmod(spool / "model.xml", 0o600)
        os.chmod(spool / "run.sh", 0o600)
    return spool


def _write_back(spool, how):
    if how == "held":
        held = Held(str(spool))
        try:
            container_files.write_back({"output_dirs": {str(spool): BACK}}, output_dirs=[held])
        finally:
            held.close()
    else:
        container_files.write_back({"output_dirs": {str(spool): BACK}}, output_dirs=[str(spool)])


def _ways():
    ways = [pytest.param("path", id="by its path")]
    ways.append(
        pytest.param(
            "held",
            id="through its descriptor",
            marks=pytest.mark.skipif(not no_follow.BY_DIRECTORY, reason="descriptors"),
        )
    )
    return ways


@pytest.mark.parametrize("how", _ways())
def test_a_reader_of_the_directory_finds_each_file_whole_or_not_at_all_while_the_answer_lands(
    tmp_path, monkeypatch, how
):
    spool = _directory(tmp_path)
    seen = []
    unpack = container_service.unpack_blob

    def unpacking(data):
        # The moment a file's bytes are about to be written: what a drain
        # listing the directory now finds at each name.
        seen.append({name: (spool / name).read_bytes() for name in sorted(os.listdir(spool))})
        return unpack(data)

    monkeypatch.setattr(container_service, "unpack_blob", unpacking)
    _write_back(spool, how)

    assert len(seen) == 3
    for found in seen:
        for name, data in found.items():
            if name.startswith("."):
                # Being written: a drain leaves it ('partcad_utils.feed.is_partial').
                continue
            assert data in (b"old", NEW[name]), "%s was found as %r" % (name, data)
    assert sorted(os.listdir(spool)) == sorted(NEW)
    for name, data in NEW.items():
        assert (spool / name).read_bytes() == data
    if os.name != "nt":
        # Written over, a file keeps its mode, its execute bits as they came back.
        assert os.stat(spool / "model.xml").st_mode & 0o777 == 0o600
        assert os.stat(spool / "run.sh").st_mode & 0o777 == 0o711
        assert not os.stat(spool / "frame-00000018.json").st_mode & 0o111


@pytest.mark.parametrize("how", _ways())
def test_a_file_that_cannot_be_written_back_leaves_nothing_beside_its_name(tmp_path, monkeypatch, how):
    spool = _directory(tmp_path)

    def failing(data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(container_service, "unpack_blob", failing)
    with pytest.raises(OSError, match="No space left"):
        _write_back(spool, how)
    # The first file was not put in place, what was there is as it was, and
    # nothing it was being written under is left.
    assert sorted(os.listdir(spool)) == ["model.xml", "run.sh"]
    assert (spool / "model.xml").read_bytes() == b"old"


def _refused(source, target, *args, **kwargs):
    raise PermissionError(13, "The process cannot access the file because it is being used by another process")


@pytest.mark.parametrize("held", [True, False], ids=["Windows", "elsewhere"])
def test_where_a_held_file_cannot_be_replaced_it_is_written_over_on_windows_only(tmp_path, monkeypatch, held):
    spool = tmp_path / "spool"
    spool.mkdir()
    (spool / "model.xml").write_bytes(b"old")
    monkeypatch.setattr(container_files, "_WRITTEN_OVER_WHERE_HELD", held)
    monkeypatch.setattr(container_files.os, "replace", _refused)
    back = {"dirs": [], "files": [["model.xml", 0o644, b"<mujoco/>"]]}
    if held:
        container_files.write_back({"output_dirs": {str(spool): back}}, output_dirs=[str(spool)])
        assert (spool / "model.xml").read_bytes() == b"<mujoco/>"
    else:
        with pytest.raises(PermissionError):
            container_files.write_back({"output_dirs": {str(spool): back}}, output_dirs=[str(spool)])
        assert (spool / "model.xml").read_bytes() == b"old"
    assert os.listdir(spool) == ["model.xml"]


def test_a_new_file_whose_rename_is_refused_is_not_written_some_other_way(tmp_path, monkeypatch):
    spool = tmp_path / "spool"
    spool.mkdir()
    monkeypatch.setattr(container_files, "_WRITTEN_OVER_WHERE_HELD", True)
    monkeypatch.setattr(container_files.os, "replace", _refused)
    back = {"dirs": [], "files": [["frame-00000018.json", 0o644, FRAME]]}
    with pytest.raises(PermissionError):
        container_files.write_back({"output_dirs": {str(spool): back}}, output_dirs=[str(spool)])
    assert os.listdir(spool) == []
