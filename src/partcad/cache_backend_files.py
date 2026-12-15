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
import uuid
from pathlib import Path

import aiofiles
import aiofiles.os

from . import telemetry
from .cache_backend import CacheBackend

# How many entries are read, looked at or written at once, each holding a file
# open: a run's frames are thousands of entries asked for together, and opening
# all of them at once ran out of descriptors under the usual limit (1024, 256 on
# macOS) - every one of them then a miss, or a store that failed whole.
FILES_AT_ONCE = 32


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
