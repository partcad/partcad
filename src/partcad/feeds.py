#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a run's feed becomes on PartCAD's side: a spool taken out of as the producer writes, frames as cache entries.

The two ends agree on what a feed is in 'partcad_utils.feed'; this is PartCAD's
end of it (docs/design/export-and-render.md, 4.3):

  * **a spool** ('Spool') - a directory inside PartCAD's cache directory, made
    for one run, opened once through no link and held for as long as the run
    lasts ('records.open_record'), whose path the producer is handed. Taken out
    of ('Spool.drain') while the producer is still running: each frame read
    through the descriptor - no link followed, no file larger than a frame may
    be, only names a frame or the manifest can have - held to what a frame is,
    and removed. What is not a frame is removed unread and said once;
  * **frames as cache entries** ('Frames') - each one an entry of the artifact
    cache under the run's key and its number, beside the manifest, and nothing
    else: never a file in an output directory, a package or a record. They are
    separate, ordered and referred to by nothing, so that a cache that lets old
    ones go breaks nothing: a render that needs a frame the cache no longer
    holds is a miss, and the run is made again ('Frames.read_async').

The first and the last state of a run are in its record, as 'before' and
'after', so the sheet and the two pictures never depend on what the cache still
holds of the feed.
"""

from __future__ import annotations

import os
import secrets
import stat
import typing

from partcad_utils import feed as pc_feed
from partcad_utils import no_follow

from . import cache_artifacts
from . import logging as pc_logging
from . import records
from .cache_hash import CacheHash

# Where the spools are, under the internal state directory's cache directory:
# beside the tiers of the file cache, and swept with them.
SPOOLS = os.path.join("cache", "feeds")

# What a frame entry and the manifest are stored as under the run's feed key.
MANIFEST_ENTRY = "manifest"


def entry_name(index: int) -> str:
    """The name frame 'index' is stored under, beside the manifest."""
    return "frame-%08d" % int(index)


class Spool:
    """One run's spool: made inside the cache directory, held open through no link, taken out of, removed.

    'path' is what the producer is handed. Every read and removal goes through
    the descriptor the spool was opened with ('records.Opened'), never the path:
    a process the producer left behind can swap it for a link at any moment.
    """

    def __init__(self, ctx, label: str = ""):
        root = os.path.join(ctx.user_config.internal_state_dir, SPOOLS)
        os.makedirs(root, exist_ok=True)
        self.path = os.path.join(root, "%s%s" % (secrets.token_hex(8), "-" + label if label else ""))
        self.record = records.open_record(self.path)
        self.manifest = None
        self.problems = []
        self.taken = 0
        self._strays = set()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self) -> None:
        """Remove the spool and whatever is left in it, following no link, and let go of it."""
        try:
            parent = os.path.dirname(self.path)
            if no_follow.BY_DIRECTORY:
                at = os.open(parent, os.O_RDONLY | no_follow.DIRECTORY | no_follow.NOFOLLOW)
                try:
                    no_follow.remove_tree_at(at, os.path.basename(self.path))
                finally:
                    os.close(at)
            else:
                import shutil

                shutil.rmtree(self.path, ignore_errors=True)
        except OSError as e:
            pc_logging.debug("The feed's spool %s could not be removed: %s" % (self.path, e))
        finally:
            self.record.close()

    def _names(self) -> list:
        try:
            if self.record.fd is not None:
                return os.listdir(self.record.fd)
            return os.listdir(str(self.record))
        except OSError:
            return []

    def _remove(self, name) -> None:
        try:
            if self.record.fd is not None:
                no_follow.remove_at(self.record.fd, name)
            else:
                path = os.path.join(str(self.record), name)
                if os.path.isdir(path) and not os.path.islink(path):
                    import shutil

                    shutil.rmtree(path, ignore_errors=True)
                else:
                    os.remove(path)
        except OSError:
            pass

    def _read(self, name, limit) -> typing.Optional[bytes]:
        """The bytes of 'name' in the spool, read through no link and no more than 'limit' of them; None where it is not one."""
        handle = records.open_file(self.record, name)
        if handle is None:
            self._said("'%s' is not a regular file of the spool, reached through no link: removed unread" % name)
            return None
        with handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return None
            size = records.size_of(handle)
            if size > limit:
                self._said("'%s' is %d bytes, more than the %d a frame may be: removed unread" % (name, size, limit))
                return None
            data = handle.read(size + 1)
        return data if len(data) == size else None

    def _said(self, problem) -> None:
        if problem not in self.problems:
            self.problems.append(problem)

    def drain(self) -> list:
        """What the producer has written since the last time, taken out of the spool: '[(index, frame, bytes)]', in order.

        The manifest is read once, when it is there ('manifest'). A frame is
        removed whatever it held; one that is no frame is said in 'problems'
        and left out. A file still being written - its name begins with a dot -
        is left for the next time, and anything else is a stray, removed unread.
        """
        frames = []
        names = self._names()
        if self.manifest is None and pc_feed.MANIFEST in names:
            data = self._read(pc_feed.MANIFEST, pc_feed.MAX_MANIFEST_BYTES)
            self._remove(pc_feed.MANIFEST)
            if data is not None:
                try:
                    self.manifest = pc_feed.decode_manifest(data)
                except pc_feed.FeedError as e:
                    self._said("the feed's manifest is not one: %s" % e)
        numbered = []
        for name in names:
            if name == pc_feed.MANIFEST:
                continue
            index = pc_feed.frame_index(name)
            if index is not None:
                numbered.append((index, name))
            elif pc_feed.is_partial(name):
                continue
            else:
                self._remove(name)
                if name not in self._strays:
                    self._strays.add(name)
                    self._said("'%s' is no frame of the feed: removed unread" % name)
        for index, name in sorted(numbered):
            data = self._read(name, pc_feed.MAX_FRAME_BYTES)
            self._remove(name)
            if data is None:
                continue
            try:
                frames.append((index, pc_feed.decode_frame(data, index), data))
            except pc_feed.FeedError as e:
                self._said("frame %d is not one: %s" % (index, e))
        self.taken += len(frames)
        return frames


class Frames:
    """A run's frames, as cache entries under its key: stored as they land, read back by number.

    'key' is the run's artifact key ('simulation._artifact_hash'). The manifest
    is stored as an entry of its own, beside them.
    """

    def __init__(self, cache, key: typing.Optional[str]):
        self.cache = cache
        self.hash = None
        if key and cache is not None and getattr(cache, "enabled", False):
            self.hash = CacheHash("feed:%s" % key, cache=True)
            self.hash.add_string(key)

    @property
    def enabled(self) -> bool:
        return self.hash is not None

    async def store_manifest_async(self, manifest: dict) -> bool:
        if not self.enabled:
            return False
        return bool(
            await cache_artifacts.store_entries_async(self.cache, self.hash, {MANIFEST_ENTRY: pc_feed.encode(manifest)})
        )

    async def store_async(self, frames) -> int:
        """Store '[(index, frame, bytes)]', each under its number; how many some tier took."""
        if not self.enabled or not frames:
            return 0
        return await cache_artifacts.store_entries_async(
            self.cache, self.hash, {entry_name(index): data for index, _frame, data in frames}
        )

    async def manifest_async(self) -> typing.Optional[dict]:
        if not self.enabled:
            return None
        found = await cache_artifacts.restore_entries_async(self.cache, self.hash, [MANIFEST_ENTRY])
        try:
            return pc_feed.decode_manifest(found[MANIFEST_ENTRY]) if MANIFEST_ENTRY in found else None
        except pc_feed.FeedError:
            return None

    async def read_async(self, indices) -> typing.Optional[list]:
        """Frames 'indices', in order - or None where the cache no longer holds one of them: a miss, as any other."""
        if not self.enabled:
            return None
        indices = list(indices)
        found = await cache_artifacts.restore_entries_async(self.cache, self.hash, [entry_name(i) for i in indices])
        frames = []
        for index in indices:
            data = found.get(entry_name(index))
            if data is None:
                return None
            try:
                frames.append(pc_feed.decode_frame(data, index))
            except pc_feed.FeedError:
                return None
        return frames
