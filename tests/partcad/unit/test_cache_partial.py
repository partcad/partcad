#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a process killed while it stored a cache entry left is swept (review G5 of the D re-check).

A write puts an entry beside it as '<entry>.<uuid>.tmp' and renames it into
place once it is whole, removing it where the write fails - and a daemon killed
meanwhile left 22 MB of an artifact in 'cache/artifacts' for good.
"""

import os
import signal
import subprocess
import sys
import time

import pytest

from partcad import cache_backend_files

sys.path.insert(0, os.path.dirname(__file__))

HOUR = 3600.0


def _aged(path, seconds):
    then = time.time() - seconds
    os.utime(path, (then, then))


def test_a_partial_entry_nothing_has_written_for_an_hour_is_removed_and_nothing_else(tmp_path):
    root = tmp_path / "cache"
    artifacts = root / "artifacts"
    artifacts.mkdir(parents=True)
    old = artifacts / ("0123abcd.artifact.%s.tmp" % ("a" * 32))
    old.write_bytes(b"x" * 1000)
    _aged(old, 2 * HOUR)
    fresh = artifacts / ("0123abcd.artifact.%s.tmp" % ("b" * 32))
    fresh.write_bytes(b"y")
    entry = artifacts / "0123abcd.artifact"
    entry.write_bytes(b"whole")
    _aged(entry, 2 * HOUR)
    # Not a partial entry by its name: kept, however old.
    other = artifacts / "notes.tmp"
    other.write_bytes(b"z")
    _aged(other, 2 * HOUR)
    # Nothing is reached through a link, nor is a directory named as one removed.
    elsewhere = tmp_path / "elsewhere.bin"
    elsewhere.write_bytes(b"keep")
    link = artifacts / ("link.%s.tmp" % ("c" * 32))
    link.symlink_to(elsewhere)
    directory = artifacts / ("dir.%s.tmp" % ("d" * 32))
    directory.mkdir()
    shapes = root / "shapes"
    shapes.mkdir()
    old_shape = shapes / ("ffff.shape.%s.tmp" % ("e" * 32))
    old_shape.write_bytes(b"s" * 10)
    _aged(old_shape, 2 * HOUR)

    assert cache_backend_files.sweep_partial(str(root)) == (2, 1010)
    assert not old.exists() and not old_shape.exists()
    assert fresh.exists() and entry.exists() and other.exists() and directory.is_dir()
    assert link.is_symlink() and elsewhere.read_bytes() == b"keep"
    # A cache directory that is not there is nothing to sweep.
    assert cache_backend_files.sweep_partial(str(tmp_path / "nowhere")) == (0, 0)


_WRITER = r"""
import asyncio, os, sys

from partcad import cache_backend_files


class Config:
    internal_state_dir = sys.argv[1]
    cache_min_entry_size = 0
    cache_max_entry_size = 0
    cache_files_min_build_time = 0.0


class Endless:
    def readinto(self, buffer):
        if not getattr(self, "said", False):
            self.said = True
            print("writing", flush=True)
        buffer[:] = b"\0" * len(buffer)
        return len(buffer)


backend = cache_backend_files.FilesCacheBackend(Config(), "artifacts")
asyncio.run(backend.write_file_async("0123abcd.artifact", Endless()))
"""


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
def test_what_a_writer_killed_while_it_stored_an_entry_left_is_swept_once_it_is_old(tmp_path):
    state = tmp_path / "state"
    env = dict(os.environ)
    src = os.path.dirname(os.path.dirname(os.path.abspath(cache_backend_files.__file__)))
    env["PYTHONPATH"] = os.pathsep.join([src] + [p for p in [env.get("PYTHONPATH")] if p])
    env["PC_TELEMETRY_TYPE"] = "none"
    writer = subprocess.Popen(
        [sys.executable, "-c", _WRITER, str(state)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env
    )
    try:
        assert writer.stdout.readline() == b"writing\n", writer.stderr.read()
        artifacts = state / "cache" / "artifacts"
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not any(name.endswith(".tmp") for name in os.listdir(artifacts)):
            time.sleep(0.05)
        writer.send_signal(signal.SIGKILL)
        writer.wait(30)
    finally:
        if writer.poll() is None:
            writer.kill()
            writer.wait()
    (left,) = [name for name in os.listdir(artifacts) if name.endswith(".tmp")]
    assert left.startswith("0123abcd.artifact.")
    # Still being written, as far as anybody can tell: kept.
    assert cache_backend_files.sweep_partial(str(state / "cache")) == (0, 0)
    size = (artifacts / left).stat().st_size
    assert cache_backend_files.sweep_partial(str(state / "cache"), now=time.time() + 2 * HOUR) == (1, size)
    assert os.listdir(artifacts) == []


def test_prune_says_what_it_removed(tmp_path, caplog):
    import logging

    from partcad_cli.click.commands.system import prune

    artifacts = tmp_path / "cache" / "artifacts"
    artifacts.mkdir(parents=True)
    old = artifacts / ("0123abcd.artifact.%s.tmp" % ("a" * 32))
    old.write_bytes(b"x" * 2_000_000)
    _aged(old, 2 * HOUR)
    with caplog.at_level(logging.INFO):
        prune._remove_partial_cache_entries(str(tmp_path))
    assert not old.exists()
    said = [r.getMessage() for r in caplog.records if "partial cache entr" in r.getMessage()]
    assert said and "Removed 1 partial cache entry(ies), 2.0 MB" in said[0], said


def _no_room(*args, **kwargs):
    import errno

    raise OSError(errno.ENOSPC, "No space left on device")


def test_a_cache_that_cannot_store_anything_says_so_once_in_each_request(tmp_path, monkeypatch, caplog):
    """Review G6 of the D re-check: with the cache directory full every ask solved again in silence - three asks,
    three runs, exit 0, no word. Now each request says, once, that nothing could be stored there and why."""
    import asyncio
    import io
    import logging

    from cache_config import CacheUserConfig

    from partcad_utils import interruption

    monkeypatch.setattr(cache_backend_files, "_TOLD_UNSTORED", set())
    backend = cache_backend_files.FilesCacheBackend(CacheUserConfig(tmp_path), "artifacts")
    monkeypatch.setattr(cache_backend_files.aiofiles, "open", _no_room)
    monkeypatch.setattr("builtins.open", _no_room)

    async def ask():
        # An ask stores many entries, in both ways a tier writes one.
        for index in range(3):
            await backend.write_async({"entry-%d" % index: b"x"})
        assert await backend.write_file_async("big", io.BytesIO(b"y" * 10)) is False

    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            with interruption.serving(interruption.Scope()):
                asyncio.run(ask())
        # A process serving no request says it once, however often it asks.
        asyncio.run(ask())
        asyncio.run(ask())
    said = [r.getMessage() for r in caplog.records if "Nothing could be stored in the cache" in r.getMessage()]
    assert len(said) == 4, said
    assert str(tmp_path / "cache") in said[0] and "No space left on device" in said[0]
    assert "pc system prune" in said[0] and "PC_CACHE_FILES=false" in said[0]


def test_a_write_that_fails_otherwise_than_by_the_file_system_says_nothing_more(tmp_path, monkeypatch, caplog):
    import asyncio
    import io
    import logging

    from cache_config import CacheUserConfig

    monkeypatch.setattr(cache_backend_files, "_TOLD_UNSTORED", set())
    backend = cache_backend_files.FilesCacheBackend(CacheUserConfig(tmp_path), "artifacts")

    class Broken(io.RawIOBase):
        def readinto(self, buffer):
            raise ValueError("not a file")

    with caplog.at_level(logging.WARNING):
        assert asyncio.run(backend.write_file_async("big", Broken())) is False
    assert not [r for r in caplog.records if "Nothing could be stored" in r.getMessage()]


def test_an_entry_that_cannot_even_be_packed_beside_a_full_cache_says_so_once_in_each_request(
    tmp_path, monkeypatch, caplog
):
    """Review H2 of the G re-check: G6 did not hold for an analysis - with the cache full, 'pc cae fea' three times and
    'cae render' said nothing and solved again each time: its result is packed into a temporary file beside the files
    tier first, that failed with ENOSPC before any tier was written, and only '--verbose' said so."""
    import asyncio
    import logging
    import types

    from partcad import cache_artifacts
    from partcad.cache import Cache
    from partcad_utils import interruption

    monkeypatch.setattr(cache_backend_files, "_TOLD_UNSTORED", set())
    config = types.SimpleNamespace(
        cache=True, internal_state_dir=str(tmp_path / "state"), cache_min_entry_size=1, cache_max_entry_size=1 << 20
    )
    cache = Cache("artifacts", config)
    record = tmp_path / "record"
    record.mkdir()
    (record / "result.json").write_text("{}")
    question = cache_artifacts.question_hash("//pkg:obj#fea", "subject-key", {"question": 1})
    monkeypatch.setattr(cache_artifacts.tempfile, "TemporaryFile", _no_room)

    async def ask():
        for _ in range(2):
            stored = await cache_artifacts.store_async(cache, question, {"success": True}, directory=str(record))
            assert stored is False

    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            with interruption.serving(interruption.Scope()):
                asyncio.run(ask())
    said = [r.getMessage() for r in caplog.records if "Nothing could be stored in the cache" in r.getMessage()]
    assert len(said) == 3, said
    assert str(tmp_path / "state" / "cache") in said[0] and "No space left on device" in said[0], said
