#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

"""What a context kept warm compares to tell that a file changed: 'file_fingerprint', and the record a key keeps of it.

A file of up to 100 KiB is fingerprinted by all of its content, a bigger one by
its status and its first and last 50 KiB. Each test that needs "two writes
inside one tick of the file system's clock" puts the modification time back
after the second write, which is what such a clock does to it, rather than
racing a real clock that may or may not be that coarse.
"""

import os

from partcad import cache_hash, discovered_dependencies
from partcad.cache_hash import FINGERPRINT_SAMPLE, FINGERPRINT_WHOLE_MAX, CacheHash, file_fingerprint


def _rewrite_in_one_tick(path, data: bytes, at: int = 0) -> None:
    """Write 'data' into 'path' at offset 'at', in place, and put the modification time back as it was."""
    before = os.stat(path)
    with open(path, "r+b") as f:
        f.seek(at)
        f.write(data)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def _large(tmp_path, size: int = 4 * FINGERPRINT_WHOLE_MAX):
    path = tmp_path / "large.step"
    path.write_bytes(bytes(size))
    return path


#
# A small file: all of its content
#


def test_a_small_file_rewritten_to_the_same_size_in_one_tick_is_a_change(tmp_path):
    """#1019's edit, made inside one tick: the size and the modification time are what they were."""
    path = tmp_path / "cube.py"
    path.write_bytes(b"bd.Box(5, 5, 5)\n")
    before = file_fingerprint(str(path))

    _rewrite_in_one_tick(path, b"bd.Box(9, 5, 5)\n")

    assert file_fingerprint(str(path)) != before


def test_a_small_file_touched_or_saved_unchanged_is_not_a_change(tmp_path):
    path = tmp_path / "partcad.yaml"
    path.write_bytes(b"parts: {}\n")
    before = file_fingerprint(str(path))

    path.write_bytes(b"parts: {}\n")
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000_000))

    assert file_fingerprint(str(path)) == before


def test_a_file_that_is_not_there_has_none_and_one_appearing_is_a_change(tmp_path):
    path = tmp_path / "later.step"
    assert file_fingerprint(str(path)) is None

    path.write_bytes(b"")

    assert file_fingerprint(str(path)) is not None


def test_a_file_up_to_the_threshold_is_read_whole_and_a_bigger_one_is_sampled(tmp_path):
    whole = tmp_path / "whole"
    whole.write_bytes(bytes(FINGERPRINT_WHOLE_MAX))
    sampled = tmp_path / "sampled"
    sampled.write_bytes(bytes(FINGERPRINT_WHOLE_MAX + 1))

    assert file_fingerprint(str(whole))[0] == "whole"
    assert file_fingerprint(str(sampled))[0] == "sampled"
    # Half each, so that a file just over the threshold is read all but a byte.
    assert 2 * FINGERPRINT_SAMPLE == FINGERPRINT_WHOLE_MAX


#
# A large file: its status, and its two ends
#


def test_an_edit_to_either_end_of_a_large_file_is_a_change_even_where_its_status_is_not(tmp_path, monkeypatch):
    path = _large(tmp_path)
    size = os.stat(path).st_size
    # A status that cannot tell anything apart, so that the sample is all that can.
    monkeypatch.setattr(cache_hash, "file_identity", lambda f: ("the same",))
    before = file_fingerprint(str(path))

    for at in (0, FINGERPRINT_SAMPLE - 1, size - FINGERPRINT_SAMPLE, size - 1):
        _rewrite_in_one_tick(path, b"\x01", at)
        assert file_fingerprint(str(path)) != before, at
        _rewrite_in_one_tick(path, b"\x00", at)
        assert file_fingerprint(str(path)) == before, at


def test_an_edit_to_the_middle_of_a_large_file_is_a_change_by_its_status(tmp_path):
    path = _large(tmp_path)
    before = file_fingerprint(str(path))

    _rewrite_in_one_tick(path, b"\x01", os.stat(path).st_size // 2)
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    assert file_fingerprint(str(path)) != before


def test_an_edit_to_the_middle_of_a_large_file_that_its_status_cannot_tell_is_missed(tmp_path, monkeypatch):
    """The one edit a fingerprint misses, written down: same length, the middle only, inside one tick.

    Not a wish: a fingerprint is taken of every file again on every command,
    and reading all of a STEP file of hundreds of megabytes that often is not
    what anybody would want instead. A cache key does read all of it.
    """
    path = _large(tmp_path)
    monkeypatch.setattr(cache_hash, "file_identity", lambda f: ("the same",))
    before = file_fingerprint(str(path))

    _rewrite_in_one_tick(path, b"\x01", os.stat(path).st_size // 2)

    assert file_fingerprint(str(path)) == before


def test_a_large_file_with_no_change_time_still_goes_by_its_status(tmp_path, monkeypatch):
    """Where 'file_identity' has nothing to give (Windows before Python 3.12), the rest of the status stands in."""
    path = _large(tmp_path)
    monkeypatch.setattr(cache_hash, "file_identity", lambda f: None)
    before = file_fingerprint(str(path))

    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    assert file_fingerprint(str(path)) != before


#
# What a key remembers of its files
#


def test_a_key_remembers_its_files_as_they_were_before_it_read_them(tmp_path, monkeypatch):
    """An edit landing between the fingerprint and the read is a change the next time, not a file remembered as read.

    Remembered after the read, it would be the edited file, compared as
    unchanged ever after, while the key - and the object built under it - were
    of the file before the edit.
    """
    path = tmp_path / "cube.py"
    path.write_bytes(b"bd.Box(5, 5, 5)\n")
    read = cache_hash.file_digest

    def edited_meanwhile(filename):
        path.write_bytes(b"bd.Box(9, 5, 5)\n")
        return read(filename)

    monkeypatch.setattr(cache_hash, "file_digest", edited_meanwhile)
    key = CacheHash("cube", cache=True)
    key.set_dependencies([str(path)])
    key.get()

    assert key.files[str(path)] != file_fingerprint(str(path))


def test_a_key_with_caching_disabled_still_remembers_its_files(tmp_path):
    """A shape that is not cached is still kept in memory, and is just as stale after an edit."""
    path = tmp_path / "cube.py"
    path.write_bytes(b"one")
    key = CacheHash("cube", cache=False)
    key.set_dependencies([str(path)])

    key.note_dependencies()

    assert key.get() is None
    assert key.files == {str(path): file_fingerprint(str(path))}


def test_the_first_fingerprint_of_a_file_is_the_one_kept(tmp_path):
    path = tmp_path / "cube.py"
    path.write_bytes(b"one")
    key = CacheHash("cube", cache=True)
    key.note_file(str(path))
    first = key.files[str(path)]

    path.write_bytes(b"two")
    key.note_file(str(path))
    key.add_filename(str(path))

    assert key.files[str(path)] == first


def test_a_key_continued_remembers_the_files_of_the_one_it_continues(tmp_path):
    """A snapshot, and the key a part's reported files continue it into, are worked out from those files too."""
    declared = tmp_path / "stage.usda"
    declared.write_bytes(b"#usda 1.0\n")
    layer = tmp_path / "layer.usda"
    layer.write_bytes(b"#usda 1.0\n")
    key = CacheHash("stage", cache=True)
    key.set_dependencies([str(declared)])

    snapshot = key.snapshot()
    snapshot.get()
    continued = discovered_dependencies.keyed_on(snapshot, ["layer.usda"], str(tmp_path))

    assert set(snapshot.files) == {str(declared)}
    assert set(continued.files) == {str(declared), os.path.normpath(str(layer))}


def test_a_key_replacing_another_takes_on_what_it_remembers(tmp_path):
    path = tmp_path / "cube.py"
    path.write_bytes(b"one")
    old = CacheHash("cube", cache=True)
    old.note_file(str(path))

    new = CacheHash("cube", cache=False)
    new.inherit_files(old)

    assert new.files == old.files
