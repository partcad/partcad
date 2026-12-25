#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

"""What a context kept warm compares to tell that a file changed: 'file_fingerprint', and the record a key keeps of it.

A file of up to twice the sample size is fingerprinted by all of its content, a
bigger one by its status and its first and last sample - 64 KiB unless
'fileFingerprintSampleSize' says otherwise. Each test that needs "two writes
inside one tick of the file system's clock" puts the modification time back
after the second write, which is what such a clock does to it, rather than
racing a real clock that may or may not be that coarse.
"""

import os
import types

import pytest

import partcad_utils.user_config as user_config_module
from partcad import cache_hash, discovered_dependencies
from partcad.cache_hash import CacheHash, file_fingerprint, fingerprint_changed
from partcad.user_config import FILE_FINGERPRINT_SAMPLE_SIZE, UserConfig

SAMPLE = FILE_FINGERPRINT_SAMPLE_SIZE
WHOLE_MAX = 2 * SAMPLE


@pytest.fixture(autouse=True)
def default_sample(monkeypatch):
    """The process's sample size is set by whichever request a daemon served last; here, the default, and put back."""
    monkeypatch.setattr(cache_hash, "_sample_size", SAMPLE)


def _rewrite_in_one_tick(path, data: bytes, at: int = 0) -> None:
    """Write 'data' into 'path' at offset 'at', in place, and put the modification time back as it was."""
    before = os.stat(path)
    with open(path, "r+b") as f:
        f.seek(at)
        f.write(data)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def _large(tmp_path, size: int = 4 * WHOLE_MAX):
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


def test_a_file_up_to_twice_the_sample_is_read_whole_and_a_bigger_one_is_sampled(tmp_path):
    whole = tmp_path / "whole"
    whole.write_bytes(bytes(WHOLE_MAX))
    sampled = tmp_path / "sampled"
    sampled.write_bytes(bytes(WHOLE_MAX + 1))

    assert file_fingerprint(str(whole))[:2] == ("whole", SAMPLE)
    # Half each end, so that a file just over the threshold is read all but a byte.
    assert file_fingerprint(str(sampled))[:2] == ("sampled", SAMPLE)


def test_the_sample_defaults_to_64_kib():
    assert FILE_FINGERPRINT_SAMPLE_SIZE == 64 * 1024


#
# A large file: its status, and its two ends
#


def test_an_edit_to_either_end_of_a_large_file_is_a_change_even_where_its_status_is_not(tmp_path, monkeypatch):
    path = _large(tmp_path)
    size = os.stat(path).st_size
    # A status that cannot tell anything apart, so that the sample is all that can.
    monkeypatch.setattr(cache_hash, "file_identity", lambda f: ("the same",))
    before = file_fingerprint(str(path))

    for at in (0, SAMPLE - 1, size - SAMPLE, size - 1):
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
# The sample size: configured, and followed
#


def _home(tmp_path, monkeypatch, config: str = None):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PC_FILE_FINGERPRINT_SAMPLE_SIZE", raising=False)
    if config is not None:
        (tmp_path / ".partcad").mkdir()
        (tmp_path / ".partcad" / "config.yaml").write_text(config)


def test_the_sample_is_64_kib_unless_configured(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch)

    assert UserConfig().file_fingerprint_sample_size == 64 * 1024


def test_the_sample_is_read_from_the_users_configuration_file(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, "fileFingerprintSampleSize: 4096\n")

    assert UserConfig().file_fingerprint_sample_size == 4096


def test_the_sample_is_read_from_the_environment(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, "fileFingerprintSampleSize: 4096\n")
    monkeypatch.setenv("PC_FILE_FINGERPRINT_SAMPLE_SIZE", "1000")

    assert UserConfig().file_fingerprint_sample_size == 1000


@pytest.mark.parametrize("value", ["0", "-1", "1.5", "big", "true", "inf"])
def test_a_sample_that_is_not_a_number_of_bytes_is_the_default(tmp_path, monkeypatch, value):
    _home(tmp_path, monkeypatch, "fileFingerprintSampleSize: %s\n" % value)

    assert UserConfig().file_fingerprint_sample_size == 64 * 1024


def test_the_sample_travels_with_a_configuration_to_the_daemon(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, "fileFingerprintSampleSize: 4096\n")
    data = UserConfig().to_dict()

    assert data["fileFingerprintSampleSize"] == 4096
    _home(tmp_path / "daemon", monkeypatch)
    assert UserConfig(settings=data).file_fingerprint_sample_size == 4096


def test_files_are_fingerprinted_as_the_process_s_configuration_says(tmp_path, monkeypatch):
    path = tmp_path / "part.step"
    path.write_bytes(bytes(100))

    def configured(**config):
        # Read once in a process, and again only here.
        monkeypatch.setattr(user_config_module, "user_config", types.SimpleNamespace(**config))
        monkeypatch.setattr(cache_hash, "_sample_size", None)

    configured(file_fingerprint_sample_size=10)
    assert cache_hash.fingerprint_sample_size() == 10
    assert file_fingerprint(str(path))[:2] == ("sampled", 10)

    configured(file_fingerprint_sample_size=50)
    assert file_fingerprint(str(path))[:2] == ("whole", 50)

    # A configuration that says nothing about it is the default.
    configured()
    assert cache_hash.fingerprint_sample_size() == SAMPLE


def test_a_file_is_compared_with_the_sample_it_was_fingerprinted_with(tmp_path, monkeypatch):
    """A setting moved is not an edit to every big file.

    Taken with the sample configured now, a fingerprint of a file over twice
    the smaller of the two sizes is never equal to one taken with the other,
    and everything made out of that file would be reloaded on every command.
    """
    path = tmp_path / "part.step"
    path.write_bytes(bytes(100))
    recorded = file_fingerprint(str(path), 10)

    monkeypatch.setattr(cache_hash, "_sample_size", 1000)

    assert file_fingerprint(str(path)) != recorded
    assert not fingerprint_changed(str(path), recorded)
    _rewrite_in_one_tick(path, b"\x01", 0)
    assert fingerprint_changed(str(path), recorded)


def test_a_file_that_was_not_there_is_compared_as_one_appearing(tmp_path):
    path = tmp_path / "later.step"
    recorded = file_fingerprint(str(path))

    assert not fingerprint_changed(str(path), recorded)
    path.write_bytes(b"")
    assert fingerprint_changed(str(path), recorded)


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


def test_a_file_both_keys_remember_is_kept_as_the_replaced_one_remembers_it(tmp_path):
    """The replaced key took its fingerprint first - before the build read the file - and the oldest is kept."""
    path = tmp_path / "sizes.txt"
    path.write_bytes(b"10")
    old = CacheHash("crate", cache=True)
    old.note_file(str(path))
    before = old.files[str(path)]

    path.write_bytes(b"20")
    new = CacheHash("crate", cache=True)
    new.note_file(str(path))
    new.inherit_files(old)

    assert new.files[str(path)] == before
    assert fingerprint_changed(str(path), new.files[str(path)])
