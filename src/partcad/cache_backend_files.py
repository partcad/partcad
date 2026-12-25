#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The filesystem tier of the cache ('cacheFiles').

One file per entry, named after the entry, under the per-user internal state
directory. The payload is written byte for byte - a shape entry is the
zstd-compressed BREP frame the core holds in memory, so there is nothing to
encode on the way in and nothing to decode on the way out.
"""

import asyncio
import os
import re
import stat
import time
import uuid
import weakref
from pathlib import Path

import aiofiles
import aiofiles.os

from . import logging as pc_logging
from . import telemetry
from .cache_backend import CacheBackend

# How many entries are read, looked at or written at once, each holding a file
# open: a run's frames are thousands of entries asked for together, and opening
# all of them at once ran out of descriptors under the usual limit (1024, 256 on
# macOS) - every one of them then a miss, or a store that failed whole.
FILES_AT_ONCE = 32

# How much of an entry is held at once as it is copied in from a file
# ('write_file_async').
COPY_CHUNK = 1 << 20

# What a write of an entry puts beside it until it is whole: '<entry>.<uuid>.tmp'.
_PARTIAL = re.compile(r"\.[0-9a-f]{32}\.tmp\Z")

# How long a partial entry may go unwritten before it is a dead process's: a
# writer writes it a piece at a time, and a piece is a megabyte at most.
PARTIAL_SECONDS = 3600.0


# Which cache directories a write failed in has been said of: once in each
# request a daemon serves, and once in a process serving none (review G6).
_TOLD_UNSTORED = set()
_TOLD_UNSTORED_BY_REQUEST = weakref.WeakKeyDictionary()


def say_unstored(directory, error: Exception) -> None:
    """Say, once in the request being served, that nothing could be stored in the cache at 'directory', and why.

    Review G6 of the D re-check: with the cache directory full, every ask
    solved again in silence - three asks, three runs, exit 0, no word. A
    warning, since what is asked is made all the same, and only the time it
    took says anything is amiss.
    """
    from partcad_utils import interruption

    scope = interruption.current()
    told = _TOLD_UNSTORED if scope is None else _TOLD_UNSTORED_BY_REQUEST.setdefault(scope, set())
    key = str(directory)
    if key in told:
        return
    told.add(key)
    reason = getattr(error, "strerror", None) or str(error) or error.__class__.__name__
    pc_logging.warning(
        "Nothing could be stored in the cache at %s: %s. What is asked for is made again every time until it can "
        "be: make room there ('pc system prune' removes what PartCAD can), or turn this cache off "
        "('cacheFiles: false', PC_CACHE_FILES=false)" % (directory, reason)
    )


def sweep_partial(cache_root, older_than: float = PARTIAL_SECONDS, now=None) -> tuple:
    """Remove the partial entries under each tier of 'cache_root' nothing has written for 'older_than': '(count, bytes)'.

    A write puts an entry beside it under a name of its own and renames it into
    place once it is whole ('write_file_async', '_write_async'), and removes it
    where the write fails - but a process killed meanwhile leaves it for good
    (review G5 of the D re-check: 22 MB of an artifact, in 'cache/artifacts').
    The cache is every process's of this user at once, so a partial entry is
    a dead process's only by its age. Asked where a dead daemon's leavings are
    swept: as a daemon starts, and by 'pc system prune'. Nothing is reached
    through a link; never raises.
    """
    now = time.time() if now is None else now
    removed, size = 0, 0
    try:
        tiers = [entry for entry in os.scandir(cache_root) if entry.is_dir(follow_symlinks=False)]
    except OSError:
        return 0, 0
    for tier in tiers:
        try:
            entries = list(os.scandir(tier.path))
        except OSError:
            continue
        for entry in entries:
            if not _PARTIAL.search(entry.name):
                continue
            try:
                found = entry.stat(follow_symlinks=False)
                if not stat.S_ISREG(found.st_mode) or now - found.st_mtime < older_than:
                    continue
                os.unlink(entry.path)
            except OSError:
                continue
            removed += 1
            size += found.st_size
    return removed, size


@telemetry.instrument()
class FilesCacheBackend(CacheBackend):
    """Cache entries as files under '<internal state dir>/cache/<data type>'."""

    name = "files"
    max_entry_size_setting = "cacheFilesMaxEntrySize"
    stores_names = True

    def __init__(self, user_config, data_type: str) -> None:
        super().__init__(
            user_config,
            data_type,
            min_entry_size=user_config.cache_min_entry_size,
            max_entry_size=user_config.cache_max_entry_size,
            min_build_seconds=getattr(user_config, "cache_files_min_build_time", 0.0),
        )
        self.cache_dir = Path(user_config.internal_state_dir) / "cache" / data_type
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def path(self, name: str) -> Path:
        return self.cache_dir / name

    async def _read_async(self, names: list[str]) -> dict[str, bytes]:
        at_once = asyncio.Semaphore(FILES_AT_ONCE)

        async def task_item(name: str):
            async with at_once:
                try:
                    async with aiofiles.open(self.path(name), "rb") as f:
                        return name, await f.read()
                except FileNotFoundError:
                    return name, None

        results = await asyncio.gather(*[asyncio.create_task(task_item(name)) for name in names])
        return {name: data for name, data in results if data is not None}

    async def open_async(self, name: str):
        """The entry 'name' as a binary file to read a piece at a time, or None where there is none (or it is empty).

        Opened once: an entry replaced while it is read is read as it was when
        it was opened, since a write puts a new file in its place
        ('_write_async') rather than writing into this one. See
        'Cache.open_data_async'.
        """
        try:
            # The buffer said, and small: what reads a header of an entry reads a
            # buffer of it, which since Python 3.14 is 128 KiB by default - of
            # each of a run's frames. A copy asks for more than this at a time,
            # and goes past the buffer.
            opened = open(self.path(name), "rb", buffering=8192)
        except FileNotFoundError:
            return None
        except OSError as e:
            pc_logging.debug("cache: %s: open failed: %s" % (self.name, e))
            return None
        try:
            if os.fstat(opened.fileno()).st_size > 0:
                return opened
        except OSError:
            pass
        opened.close()
        return None

    async def write_file_async(self, name: str, source) -> bool:
        """Store what the binary file 'source' holds from where it is as the entry 'name', a piece at a time.

        Through a temporary file in the same directory, as '_write_async'
        does, so that a reader never sees half an entry. False, and nothing
        left behind, where it cannot be written. See 'Cache.write_file_async'.
        """
        path = self.path(name)
        tmp_path = path.with_name("%s.%s.tmp" % (path.name, uuid.uuid4().hex))

        def copy() -> None:
            # Through one buffer, filled again each time: 'shutil.copyfileobj'
            # holds the piece it read and the one it is reading.
            buffer = bytearray(COPY_CHUNK)
            view = memoryview(buffer)
            try:
                with open(tmp_path, "wb") as f:
                    while True:
                        count = source.readinto(buffer)
                        if not count:
                            break
                        f.write(view[:count])
                os.replace(tmp_path, path)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise

        try:
            await asyncio.get_running_loop().run_in_executor(None, copy)
        except Exception as e:
            pc_logging.debug("cache: %s: write failed: %s" % (self.name, e))
            self.unstored(e)
            return False
        return True

    def unstored(self, error: Exception) -> None:
        """A write into this directory failed: where it is the file system's refusal - full, read-only - say so ('say_unstored')."""
        if isinstance(error, OSError):
            say_unstored(self.cache_dir.parent, error)

    async def _contains_async(self, names: list[str]) -> dict[str, bool]:
        # One stat() per entry instead of one read: the caller is asking
        # whether a shape has to be built, and a cached assembly can be many
        # megabytes that would be read and dropped to answer it.
        at_once = asyncio.Semaphore(FILES_AT_ONCE)

        async def task_item(name: str):
            async with at_once:
                try:
                    stat = await aiofiles.os.stat(self.path(name))
                except OSError:
                    return name, False
            return name, stat.st_size > 0

        results = await asyncio.gather(*[asyncio.create_task(task_item(name)) for name in names])
        return dict(results)

    async def _write_async(self, items: dict[str, bytes]) -> dict[str, bool]:
        saved = {}
        at_once = asyncio.Semaphore(FILES_AT_ONCE)

        async def task_item(name: str, value: bytes) -> None:
            async with at_once:
                await write_one(name, value)

        async def write_one(name: str, value: bytes) -> None:
            # Through a temporary file in the same directory: opening the entry
            # itself for writing truncates what is there before the new payload
            # is complete, and a read running at the same time would come back
            # with an empty or half-written frame.
            path = self.path(name)
            tmp_path = path.with_name("%s.%s.tmp" % (path.name, uuid.uuid4().hex))
            try:
                async with aiofiles.open(tmp_path, "wb") as f:
                    await f.write(value)
                os.replace(tmp_path, path)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise
            saved[name] = True

        await asyncio.gather(*[asyncio.create_task(task_item(name, value)) for name, value in items.items()])
        return saved
