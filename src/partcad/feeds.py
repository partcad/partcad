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

A **mesh** feed ('partcad_utils.feed.MESH') is taken the same way, with one
difference that is the point of it: its frames hold arrays - points, values,
colours, triangles - and this process reads none of them (the rule of review
N1: no model array in the daemon). Of a mesh frame it reads the header, which
says the counts, bounds them by name and says how long the file has to be; a
file that is not as long as its counts say is no frame. The frame then goes
into the cache as a file, a piece at a time, from the descriptor its header was
read through ('Frames.store_async'), and comes out of it the same way into the
directory a drawing reads ('Frames.restore_async'): what reads the arrays is
the drawing process, under its own bounds ('drawMaxMemory', 'drawMaxTriangles',
'drawMaxWork').
"""

from __future__ import annotations

import json
import os
import re
import secrets
import stat
import typing

from partcad_utils import feed as pc_feed
from partcad_utils import no_follow

from . import cache_artifacts
from . import logging as pc_logging
from . import records
from .cache_hash import CacheHash

if typing.TYPE_CHECKING:
    from .context import Context

# What tells one refusal of a kind from the next: a name it quotes, a frame's number, a time, a length.
_NUMBERS = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|[0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?")


def _said_triangles(handle) -> typing.Optional[bool]:
    """Whether the mesh frame open as 'handle', refused for something else - its time, its length - said triangles; None where its header cannot be read to say.

    Read leniently, its header and nothing past it: whether the frames after it
    that say none would have been drawn with its triangles.
    """
    try:
        handle.seek(0)
        lead = handle.read(len(pc_feed.MESH_MAGIC) + 4)
        if len(lead) != len(pc_feed.MESH_MAGIC) + 4 or not lead.startswith(pc_feed.MESH_MAGIC):
            return None
        length = int.from_bytes(lead[len(pc_feed.MESH_MAGIC) :], "little")
        if not 0 < length <= pc_feed.MAX_MESH_HEADER:
            return None
        found = json.loads(handle.read(length).decode("utf-8"))
    except (OSError, ValueError):
        return None
    said = found.get("triangles", 0) if isinstance(found, dict) else None
    if isinstance(said, bool) or not isinstance(said, int):
        return None
    return said > 0


def ranges_of(numbers) -> list:
    """'[[first, last], ...]' of the sorted whole numbers 'numbers', each unbroken run of them as one pair."""
    found = []
    for number in numbers:
        if found and number == found[-1][1] + 1:
            found[-1][1] = number
        else:
            found.append([number, number])
    return found


def numbers_of(ranges, below=None) -> list:
    """The whole numbers '[[first, last], ...]' ('ranges_of') stands for - none of it below nought, or from 'below' on - and nothing of what is no such list."""
    found = []
    if not isinstance(ranges, list):
        return found
    for pair in ranges:
        if not isinstance(pair, list) or len(pair) != 2:
            continue
        first, last = pair
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (first, last)) or first < 0 or last < first:
            continue
        stop = last + 1 if below is None else min(last + 1, below)
        found.extend(range(first, stop))
    return sorted(set(found))


def numbers_said(numbers) -> str:
    """'frame 5', 'frames 5 and 9', 'frames 3 to 7', 'frames 3, 5 to 9 and 12 more': which frames, in a few words."""
    ranges = ranges_of(sorted(numbers))
    parts = ["%d to %d" % (first, last) if last > first else "%d" % first for first, last in ranges[:3]]
    rest = sum(last - first + 1 for first, last in ranges[3:])
    if rest:
        parts.append("%d more" % rest)
    if len(numbers) == 1:
        return "frame %s" % parts[0]
    return "frames %s" % (parts[0] if len(parts) == 1 else "%s and %s" % (", ".join(parts[:-1]), parts[-1]))


# Where the spools are, under the internal state directory's cache directory:
# beside the tiers of the file cache, and swept with them.
SPOOLS = os.path.join("cache", "feeds")

# What a frame entry and the manifest are stored as under the run's feed key.
MANIFEST_ENTRY = "manifest"
# What a mesh frame is stored as, under a key of its own ('Frames.mesh_hash').
MESH_ENTRY = "mesh"

# The piece a mesh frame is copied in, in bytes: never held whole.
COPY_PIECE = 1 << 20


def entry_name(index: int) -> str:
    """The name frame 'index' is stored under, beside the manifest."""
    return "frame-%08d" % int(index)


class Spool:
    """One run's spool: made inside the cache directory, held open through no link, taken out of, removed.

    'path' is what the producer is handed. Every read and removal goes through
    the descriptor the spool was opened with ('records.Opened'), never the path:
    a process the producer left behind can swap it for a link at any moment.
    """

    def __init__(self, ctx: Context, label: str = "", kind: str = pc_feed.POSES):
        # Which feed it holds ('partcad_utils.feed.KINDS'): what its frames are named and hold.
        self.kind = kind if kind in pc_feed.KINDS else pc_feed.POSES
        root = os.path.join(ctx.user_config.internal_state_dir, SPOOLS)
        os.makedirs(root, exist_ok=True)
        label = re.sub(r"[^A-Za-z0-9_.-]", "_", str(label or ""))[:40]
        self.path = os.path.join(root, "%s%s" % (secrets.token_hex(8), "-" + label if label else ""))
        # In use while this lasts: 'pc system prune' sweeps the spools and the
        # links in 'cache/feeds' that no run holds - a dead run's, or what a
        # plugin left there in a spool's place - and leaves this one.
        records._acquire(self.path)  # pylint: disable=protected-access
        self.record = records.open_record(self.path)
        # What reads it back by a path below it reads through what is held
        # ('records.holder'): a render keyed on its frames, among them.
        records.register(self.record)
        self.manifest = None
        # What the producer said of where its bound stopped it ('feed.CUT'), once it did.
        self.cut = None
        # What was refused, by kind: '{kind: [the first said, how many more]}', in the order first said.
        self._refused = {}
        # The numbers of the frames refused for what they are, in order (review
        # W1 of stage 9): what a drawing leaves out, the picture before each
        # held in its place - not what a gap or a divergence ended the run at.
        self.refused = []
        # Of a mesh feed: '(number, said)' of a frame refused since the last
        # one that said its triangles, which said triangles (True) or could not
        # be read to say (None) - so that a frame after it that says none is
        # not drawn with triangles that were somebody else's.
        self._lost = None
        self.taken = 0
        self._strays = set()
        # The frame taken last - its number and its time - and where each body
        # was last seen: a frame comes once, in order and later than the last,
        # and one that leaves a body out has it where it last was.
        self._last = None
        self._seen = {}
        # The time the run diverged at, once a frame put a body past MAX_POSITION.
        self.diverged = None
        # Frames are taken in the order of their numbers, from nought: the next
        # number to take; the one a drain found missing while a later one was
        # there ('drain'); and, once a missing one is the producer's fault, the
        # number the run was drawn up to.
        self._next = 0
        self._waiting = None
        self.gap = None
        # What has been said once of this run, by its kind.
        self._told = set()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def swapped(self) -> typing.Optional[str]:
        """What is in the spool's place, as a sentence, where its path no longer names the directory PartCAD made; else None.

        A plugin, or what it left running, can rename the spool and put a link
        in its place: nothing is read through the path, only through what is
        held ('records.Opened'), so nothing of what the link names is read -
        and the run says so (review V9 of stage 9: it said nothing).
        """
        if self.record.closed or self.record.still_there():
            return None
        try:
            status = os.lstat(self.path)
        except OSError:
            what = "nothing - it was moved away"
        else:
            if no_follow.is_link(status):
                what = "a link"
            elif stat.S_ISDIR(status.st_mode):
                what = "another directory"
            else:
                what = "a file"
        return (
            "its spool was replaced by %s while the run went on: nothing was read through what is there now, only "
            "the frames written into the spool PartCAD made" % what
        )

    def close(self) -> None:
        """Remove the spool and whatever is left in it, through what is held and following no link, and let go of it.

        Emptied through its descriptor, and removed while its path still names
        it ('records.remove_staging'). Where it does not, what the run left in
        the feeds directory is removed too ('_left_behind'): the spool wherever
        it was renamed to, and anything else named after it - a link in its
        place among them - none of which is any other run's.
        """
        swapped = not self.record.closed and not self.record.still_there()
        identity = getattr(self.record, "identity", None)
        try:
            records.remove_staging(self.record)
        except OSError as e:
            pc_logging.debug("The feed's spool %s could not be removed: %s" % (self.path, e))
        finally:
            try:
                self._left_behind(identity if swapped else None)
            except OSError as e:
                pc_logging.debug("What the run left beside its spool %s could not be removed: %s" % (self.path, e))
            try:
                records._release(self.path)  # pylint: disable=protected-access
                # Its lock file goes with it, as a record's does.
                records.removed_unless_in_use(self.path)
            except OSError:
                pass

    def _left_behind(self, identity) -> None:
        """Remove from the feeds directory what this run left there that is no spool of it, following no link.

        Every name there that begins with the spool's own - drawn at random
        for this run, so no other run's - other than the spool itself: a link
        a plugin put in its place, the spool renamed ('identity', what it was
        opened as, found by what it is rather than by its name), a file
        beside it. Nothing outside the feeds directory is touched, nor what a
        link names.
        """
        if not no_follow.BY_DIRECTORY:
            self._left_behind_by_path(identity)
            return
        root, own = os.path.split(self.path)
        at = os.open(root, os.O_RDONLY | no_follow.DIRECTORY | no_follow.NOFOLLOW)
        try:
            for name in os.listdir(at):
                if name.endswith(records.LOCK_SUFFIX) or (name == own and identity is None):
                    # Its lock, which goes as it is let go of; the spool
                    # itself, removed already.
                    continue
                if not name.startswith(own):
                    # The spool renamed to anything at all is still found, by what it is.
                    try:
                        status = os.stat(name, dir_fd=at, follow_symlinks=False)
                    except OSError:
                        continue
                    if identity is None or not stat.S_ISDIR(status.st_mode):
                        continue
                    if (status.st_dev, status.st_ino) != tuple(identity):
                        continue
                try:
                    no_follow.remove_tree_at(at, name)
                except OSError as e:
                    pc_logging.debug("%s, left beside the feed's spool, could not be removed: %s" % (name, e))
        finally:
            os.close(at)

    def _left_behind_by_path(self, identity) -> None:
        """'_left_behind' where nothing is held (Windows): each name found by 'lstat', a link removed as the link it is.

        It did nothing there, and the spool a plugin had renamed stayed in the
        feeds directory for good. By path, so a process racing this one can get
        between the look and the removal - the known limit of 'records.Opened'
        there - but nothing a link names is entered: a link or a junction is
        unlinked, and only a directory that is the spool as it was opened is
        removed whole.
        """
        import shutil

        root, own = os.path.split(self.path)
        for name in os.listdir(root):
            if name.endswith(records.LOCK_SUFFIX) or (name == own and identity is None):
                continue
            path = os.path.join(root, name)
            try:
                status = os.lstat(path)
            except OSError:
                continue
            if not name.startswith(own) and (
                identity is None
                or no_follow.is_link(status)
                or not stat.S_ISDIR(status.st_mode)
                or (status.st_dev, status.st_ino) != tuple(identity)
            ):
                continue
            try:
                if no_follow.is_link(status):
                    try:
                        os.unlink(path)
                    except OSError:
                        # A link to a directory, or a junction, on Windows.
                        os.rmdir(path)
                elif stat.S_ISDIR(status.st_mode):
                    shutil.rmtree(path)
                else:
                    os.unlink(path)
            except OSError as e:
                pc_logging.debug("%s, left beside the feed's spool, could not be removed: %s" % (name, e))

    def _names(self) -> list:
        try:
            if self.record.fd is not None:
                return os.listdir(self.record.fd)
            # By its path, where nothing is held (Windows): only while the path
            # still names the spool PartCAD made. Listed through a link in its
            # place, what the link named was taken for the spool's and removed.
            if not self.record.still_there():
                return []
            return os.listdir(str(self.record))
        except OSError:
            return []

    def _by_path(self, name) -> str:
        """'name' in the spool by its path, where nothing is held (Windows): while the path still names the spool, else OSError.

        Written through a link in the spool's place, a frame would land in
        whatever directory the link named.
        """
        if not self.record.still_there():
            raise OSError("the feed's spool %s is no longer the directory PartCAD made" % self.path)
        return os.path.join(str(self.record), name)

    def _remove(self, name) -> None:
        try:
            if self.record.fd is not None:
                no_follow.remove_at(self.record.fd, name)
            elif self.record.still_there():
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
            self._said(
                "%s is not a regular file of the spool, reached through no link: removed unread" % pc_feed.quote(name)
            )
            return None
        with handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return None
            size = records.size_of(handle)
            if size > limit:
                self._said(
                    "%s is %d bytes, more than the %d a frame may be: removed unread"
                    % (pc_feed.quote(name), size, limit)
                )
                return None
            data = handle.read(size + 1)
        return data if len(data) == size else None

    def put(self, name, data, atomic=False) -> None:
        """Write 'data' as 'name' into the spool through its descriptor, whatever is there removed and never followed.

        What a sandbox that is sent files hands back of the spool lands here,
        to be taken out as any frame is: held to the same rules. With 'atomic',
        written under a name that begins with a dot and then renamed, as a
        producer writes a frame: what PartCAD writes for a renderer reading the
        spool as it fills ('partcad.run_render').
        """
        if not isinstance(name, str) or "/" in name or "\\" in name or name in ("", ".", ".."):
            self._said("%s is no name a spool's file can have: left out" % pc_feed.quote(name))
            return
        most = (
            pc_feed.MAX_MESH_FRAME_BYTES
            if pc_feed.frame_index(name, pc_feed.MESH) is not None
            else max(pc_feed.MAX_FRAME_BYTES, pc_feed.MAX_MANIFEST_BYTES)
        )
        if len(data) > most:
            self._said("%s is %d bytes, more than a frame may be: left out" % (pc_feed.quote(name), len(data)))
            return
        written = ".%s.partial" % name if atomic else name
        self._remove(written)
        if not atomic:
            self._remove(name)
        if self.record.fd is not None:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | no_follow.NOFOLLOW | no_follow.BINARY
            with os.fdopen(os.open(written, flags, 0o644, dir_fd=self.record.fd), "wb") as f:
                f.write(data)
            if atomic:
                os.replace(written, name, src_dir_fd=self.record.fd, dst_dir_fd=self.record.fd)
        else:
            with open(self._by_path(written), "xb") as f:
                f.write(data)
            if atomic:
                os.replace(self._by_path(written), self._by_path(name))

    def put_file(self, name, source) -> int:
        """Copy the binary file 'source' into the spool as 'name', atomically, a piece at a time: the bytes copied.

        What a mesh frame read back from the cache is written into a drawing's
        spool with: through the descriptor, following no link, never held whole.
        """
        if not isinstance(name, str) or "/" in name or "\\" in name or name in ("", ".", ".."):
            raise ValueError("%s is no name a spool's file can have" % pc_feed.quote(name))
        written = ".%s.partial" % name
        self._remove(written)
        copied = 0
        if self.record.fd is not None:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | no_follow.NOFOLLOW | no_follow.BINARY
            target = os.fdopen(os.open(written, flags, 0o644, dir_fd=self.record.fd), "wb")
        else:
            target = open(self._by_path(written), "xb")
        with target:
            while True:
                piece = source.read(COPY_PIECE)
                if not piece:
                    break
                target.write(piece)
                copied += len(piece)
                if copied > pc_feed.MAX_MESH_FRAME_BYTES:
                    raise ValueError(
                        "%s is more than the %d bytes a frame may be" % (name, pc_feed.MAX_MESH_FRAME_BYTES)
                    )
        if self.record.fd is not None:
            os.replace(written, name, src_dir_fd=self.record.fd, dst_dir_fd=self.record.fd)
        else:
            os.replace(self._by_path(written), self._by_path(name))
        return copied

    def keep_file(self, name, handle) -> int:
        """Put the binary file open as 'handle' into the spool as 'name', atomically: its length.

        What a drawing keeps of a mesh frame its run has just handed over, so
        that the run is drawn from the frames it handed over whatever the cache
        did with them (review V1 of stage 9: with the file cache off or full, a
        mesh run could not be drawn at all, and its plugin ran twice). The same
        file, linked by its descriptor where the system can (Linux's
        '/proc/self/fd'): the file whose header was read, never a name looked up
        again in a directory the producer writes into, and nothing copied. Else
        copied through that descriptor, a piece at a time ('put_file').
        """
        if not isinstance(name, str) or "/" in name or "\\" in name or name in ("", ".", ".."):
            raise ValueError("%s is no name a spool's file can have" % pc_feed.quote(name))
        size = os.fstat(handle.fileno()).st_size
        if self.record.fd is not None and os.path.isdir("/proc/self/fd"):
            written = ".%s.partial" % name
            self._remove(written)
            try:
                os.link("/proc/self/fd/%d" % handle.fileno(), written, dst_dir_fd=self.record.fd, follow_symlinks=True)
            except (OSError, NotImplementedError, TypeError):
                pass
            else:
                os.replace(written, name, src_dir_fd=self.record.fd, dst_dir_fd=self.record.fd)
                return size
        handle.seek(0)
        return self.put_file(name, handle)

    def drop_file(self, name) -> None:
        """Remove the file 'name' from the spool, where it is there: what a drawing kept and will not draw."""
        if isinstance(name, str) and "/" not in name and "\\" not in name and name not in ("", ".", ".."):
            self._remove(name)

    def _take_mesh(self, name, index):
        """'(header, handle)' of the mesh frame 'name', its header read and nothing else - or None, said, where it is none.

        Opened through the spool's descriptor and no link; its length asked of
        the file system before anything is read, and refused above what a mesh
        frame may be; then only its first bytes are read: the header, which
        bounds its counts by name and says how long the file has to be
        ('partcad_utils.feed.read_mesh_header': its magic and length, then
        that many bytes, nothing past them). The arrays are left in it, for the
        drawing process. The handle is the caller's to close.
        """
        handle = records.open_file(self.record, name)
        if handle is None:
            self._said(
                "%s is not a regular file of the spool, reached through no link: removed unread" % pc_feed.quote(name)
            )
            return None
        try:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                handle.close()
                return None
            size = records.size_of(handle)
            if size > pc_feed.MAX_MESH_FRAME_BYTES:
                self._said(
                    "%s is %d bytes, more than the %d a mesh frame may be: removed unread"
                    % (pc_feed.quote(name), size, pc_feed.MAX_MESH_FRAME_BYTES)
                )
                handle.close()
                self._lose(index, None)
                return None
            header = pc_feed.read_mesh_header(handle, index, size)
        except pc_feed.FeedError as e:
            self._said("frame %d is not one: %s" % (index, e))
            self._lose(index, _said_triangles(handle))
            handle.close()
            return None
        except OSError:
            handle.close()
            self._lose(index, None)
            return None
        header["bytes"] = size
        return header, handle

    def _lose(self, index, said) -> None:
        """Frame 'index' of a mesh feed was refused: where it said triangles, or could not be read to say, the frames after it that say none are not drawn with older ones."""
        if said is not False:
            self._lost = (index, said)

    def remove_taken(self, name) -> None:
        """Remove the frame 'name' from the spool, once what was taken of it is where it goes."""
        self._remove(name)

    def _once(self, kind, problem) -> None:
        """Say 'problem' the first time something of 'kind' happens in this run, and nothing the times after."""
        if kind not in self._told:
            self._told.add(kind)
            self._said(problem)

    def _accepted(self, index, frame):
        """'frame' as it is kept, or None where it is refused: numbered once and in order, later than the last, its bodies the manifest's.

        A body the manifest does not name is left out of it, and said; one the
        frame leaves out is put where it was last seen.
        """
        if self.diverged is not None:
            return None
        if self.kind == pc_feed.MESH:
            return self._accepted_mesh(index, frame)
        far = [name for name, pose in frame["bodies"].items() if max(abs(c) for c in pose["pos"]) > MAX_POSITION]
        if far:
            self.diverged = frame["time"]
            self._once(
                "diverged",
                "the run diverged at t = %.6g s: frame %d puts %s more than %g km from the scene's origin, so it and "
                "every frame after it are left out and the run is drawn up to it"
                % (frame["time"], index, pc_feed.quote(far[0]), MAX_POSITION / 1e6),
            )
            return None
        if self._last is not None:
            last_index, last_time = self._last
            if index <= last_index:
                self._once(
                    "order",
                    "frame %d came after frame %d: a frame is numbered once and in order, and this one and every "
                    "other that is not are left out" % (index, last_index),
                )
                return None
            if not frame["time"] > last_time:
                self._once(
                    "time",
                    "frame %d is at %.6g s, not after frame %d at %.6g s: time goes forward, and this frame and every "
                    "other that does not are left out" % (index, frame["time"], last_index, last_time),
                )
                return None
        named = set((self.manifest or {}).get("bodies") or ())
        bodies = dict(frame["bodies"])
        if named:
            unknown = sorted(set(bodies) - named)
            if unknown:
                self._once(
                    "unknown",
                    "frame %d moves %s, which the feed's manifest does not name: no frame of it is drawn"
                    % (
                        index,
                        ", ".join(pc_feed.quote(name) for name in unknown[:3])
                        + (" and more" if len(unknown) > 3 else ""),
                    ),
                )
                for name in unknown:
                    del bodies[name]
        for name, pose in self._seen.items():
            bodies.setdefault(name, pose)
        self._seen.update(bodies)
        self._last = (index, frame["time"])
        return dict(frame, bodies=bodies)

    def _accepted_mesh(self, index, header):
        """'header' as it is kept, or None where it is refused: numbered once and in order, later than the last, triangles first.

        Where its points are is not known here - no array is read - so a frame
        that puts one past MAX_POSITION, or that is not a number, is refused by
        what draws it; here, the order, the time and whether any triangles were
        said by the time it came: a frame that says none has the last ones said.
        """
        if self._last is not None:
            last_index, last_time = self._last
            if index <= last_index:
                self._once(
                    "order",
                    "frame %d came after frame %d: a frame is numbered once and in order, and this one and every "
                    "other that is not are left out" % (index, last_index),
                )
                return None
            if not header["time"] > last_time:
                self._once(
                    "time",
                    "frame %d is at %.6g s, not after frame %d at %.6g s: time goes forward, and this frame and every "
                    "other that does not are left out" % (index, header["time"], last_index, last_time),
                )
                return None
        if header["triangles"]:
            self._triangles = (index, header["points"])
            self._lost = None
        elif self._lost is not None:
            lost, said = self._lost
            self._once(
                "lost",
                "frame %d says no triangles, and frame %d before it, which %s, was refused: the triangles it would "
                "be drawn with are not there, so it is left out, as is every frame after it that says none until "
                "one says its triangles"
                % (index, lost, "said triangles" if said else "could not be read to say whether it said triangles"),
            )
            return None
        elif getattr(self, "_triangles", None) is None:
            self._once(
                "triangles",
                "frame %d says no triangles, and no frame before it did: the triangles are said with the first "
                "frame, so this one and every other before them are left out" % index,
            )
            return None
        elif self._triangles[1] != header["points"]:
            self._once(
                "points",
                "frame %d has %d points and says no triangles, and the triangles of frame %d are of %d points: a "
                "frame whose points change says its triangles, so this one is left out"
                % (index, header["points"], self._triangles[0], self._triangles[1]),
            )
            return None
        self._last = (index, header["time"])
        return dict(header, triangles_at=self._triangles[0])

    def _said(self, problem) -> None:
        """Say 'problem' - once for each kind of refusal: the first, and how many more like it ('problems').

        A kind is the sentence with its numbers and the names it quotes taken
        out - which frame, at what time, how long, which stray - so that a run of a hundred thousand frames each
        refused for one reason is one sentence, not a hundred thousand (review
        V6 of stage 9: as many warnings, and 57 s spent saying them).
        """
        kind = _NUMBERS.sub("#", problem)
        seen = self._refused.get(kind)
        if seen is None:
            self._refused[kind] = [problem, 0]
        elif problem != seen[0]:
            seen[1] += 1

    @property
    def problems(self) -> list:
        """Each kind of refusal said once: the first of them, and how many more there were like it."""
        return [
            first if more == 0 else "%s - and %d more like it" % (first, more) for first, more in self._refused.values()
        ]

    def drain(self, final=False) -> list:
        """What the producer has written since the last time, taken out of the spool: '[(index, frame, bytes)]', in order.

        The manifest is read once, when it is there ('manifest'). Frames are
        taken in the order of their numbers, from nought: a drain takes the
        unbroken run of them that follows the last one taken, and leaves what
        lies beyond a missing number for the next drain - a listing of a
        directory being written into is not a prefix of what is in it, so a
        frame can first be listed after a later one was. A number still missing
        at the next drain is the producer's fault - it writes each frame before
        the next one, and the one listed after it was there by then - and so is
        one still missing when the run is over ('final'), and a number that
        comes twice: each is said once, and the run is drawn up to the gap.
        A frame is removed whatever it held; one that is no frame is said in
        'problems' and left out. A file still being written - its name begins
        with a dot - is left for the next time, and anything else is a stray,
        removed unread.
        """
        with records.one_wait():
            return self._drain(final)

    def _drain(self, final) -> list:
        """'drain' itself, inside the one wait every file it opens shares ('records.one_wait')."""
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
        if self.cut is None and pc_feed.CUT in names:
            data = self._read(pc_feed.CUT, pc_feed.MAX_CUT_BYTES)
            self._remove(pc_feed.CUT)
            if data is not None:
                try:
                    self.cut = pc_feed.decode_cut(data)
                except pc_feed.FeedError as e:
                    self._said("what the feed said of its bound is not that: %s" % e)
        numbered = []
        for name in names:
            if name in (pc_feed.MANIFEST, pc_feed.CUT):
                continue
            index = pc_feed.frame_index(name, self.kind)
            if index is not None:
                numbered.append((index, name))
            elif pc_feed.is_partial(name):
                continue
            else:
                self._remove(name)
                if name not in self._strays:
                    self._strays.add(name)
                    self._said("%s is no frame of the feed: removed unread" % pc_feed.quote(name))
        missing = None
        for index, name in sorted(numbered):
            if self.gap is not None:
                # Past a gap that was the producer's: nothing after it is drawn.
                self._remove(name)
                continue
            if index < self._next:
                self._remove(name)
                self._once(
                    "twice",
                    "frame %d came twice: a frame is numbered once, so the second is left out" % index,
                )
                continue
            if index > self._next:
                if final or self._waiting == self._next:
                    self.gap = self._next
                    self._once(
                        "gap",
                        "frame %d never came, though frame %d did: frames are numbered from nought without a gap, "
                        "so the run is drawn up to the frame before it and what came after it is left out"
                        % (self._next, index),
                    )
                    self._remove(name)
                    continue
                # Not listed yet, or still being renamed into place: the next drain takes it.
                missing = self._next
                break
            self._next = index + 1
            if self.kind == pc_feed.MESH:
                # Its header and nothing else: the arrays stay in the file, which
                # is the caller's to store from and remove ('Run._take_async').
                found = self._take_mesh(name, index)
                if found is None:
                    self.refused.append(index)
                    self._remove(name)
                    continue
                header, handle = found
                kept = self._accepted(index, header)
                if kept is None:
                    self.refused.append(index)
                    if header.get("triangles"):
                        self._lose(index, True)
                    handle.close()
                    self._remove(name)
                    continue
                frames.append((index, kept, MeshFrame(name, handle, header["bytes"])))
                continue
            data = self._read(name, pc_feed.MAX_FRAME_BYTES)
            self._remove(name)
            if data is None:
                self.refused.append(index)
                continue
            try:
                decoded = pc_feed.decode_frame(data, index)
            except pc_feed.FeedError as e:
                self._said("frame %d is not one: %s" % (index, e))
                self.refused.append(index)
                continue
            if self.diverged is not None:
                # Past where the run diverged: it is drawn up to there, and this is left out with the rest.
                continue
            kept = self._accepted(index, decoded)
            if kept is None:
                if self.diverged is None:
                    self.refused.append(index)
                continue
            if kept != decoded:
                data = pc_feed.encode(kept)
            frames.append((index, kept, data))
        self._waiting = missing
        self.taken += len(frames)
        return frames


class MeshFrame:
    """A mesh frame taken out of a spool: its name there, the handle its header was read through, and its length.

    What the run stores from, a piece at a time ('Frames.store_async'), and
    then closes and removes ('Spool.remove_taken').
    """

    def __init__(self, name, handle, size):
        self.name = name
        self.handle = handle
        self.size = size

    def close(self) -> None:
        try:
            self.handle.close()
        except OSError:
            pass


# The farthest from the scene's origin a body can be, in millimetres - a thousand
# kilometres, which no scene is: a frame that puts one farther is where the run
# diverged, not a place to draw (a diverging engine writes 1e300, which drew a
# blank video, overflowed the renderer and made a glTF with no finite bounds).
MAX_POSITION = 1e9

# How many frames one store or one read asks of the cache at once: a run of
# minutes is thousands of them, which a tier answers in pieces of this size
# rather than in one request that holds them all.
BATCH = 256


class Frames:
    """A run's frames, as cache entries under its key: stored as they land, read back by number.

    'key' is the run's artifact key ('simulation._artifact_hash'). The manifest
    is stored as an entry of its own, beside them. Asked in batches ('BATCH');
    what failed to be stored is kept in 'problems', for the run to say.
    """

    def __init__(self, cache, key: typing.Optional[str], kind: str = pc_feed.POSES):
        self.cache = cache
        self.key = key
        self.kind = kind
        self.problems = []
        self.hash = None
        if key and cache is not None and getattr(cache, "enabled", False):
            self.hash = CacheHash("feed:%s" % key, cache=True)
            self.hash.add_string(key)

    def mesh_hash(self, index: int) -> CacheHash:
        """The key mesh frame 'index' is stored under, as a file of its own: the run's key and its number."""
        found = CacheHash("feed:%s:%d" % (self.key, int(index)), cache=True)
        found.add_string(self.key)
        found.add_string("mesh frame %d" % int(index))
        return found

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
        """Store '[(index, frame, bytes)]', each under its number; how many some tier took.

        Of a mesh feed, '[(index, header, MeshFrame)]': each frame copied into
        the cache from the descriptor its header was read through, a piece at a
        time - none of its arrays is read here.
        """
        if not self.enabled or not frames:
            return 0
        frames = list(frames)
        if self.kind == pc_feed.MESH:
            stored = 0
            for index, _header, frame in frames:
                try:
                    took = await self.cache.write_file_async(
                        self.mesh_hash(index), MESH_ENTRY, frame.handle, frame.size
                    )
                except Exception as e:  # pylint: disable=broad-except
                    took = False
                    if not self.problems:
                        self.problems.append(str(e))
                if took:
                    stored += 1
                elif not self.problems:
                    self.problems.append("no tier of the cache took frame %d" % index)
            return stored
        stored = 0
        for start in range(0, len(frames), BATCH):
            batch = frames[start : start + BATCH]
            took = await cache_artifacts.store_entries_async(
                self.cache, self.hash, {entry_name(index): data for index, _frame, data in batch}, self.problems
            )
            if took < len(batch) and not self.problems:
                self.problems.append("no tier of the cache took %d of them" % (len(batch) - took))
            stored += took
        return stored

    async def manifest_async(self) -> typing.Optional[dict]:
        if not self.enabled:
            return None
        found = await cache_artifacts.restore_entries_async(self.cache, self.hash, [MANIFEST_ENTRY])
        try:
            return pc_feed.decode_manifest(found[MANIFEST_ENTRY]) if MANIFEST_ENTRY in found else None
        except pc_feed.FeedError:
            return None

    async def headers_async(self, indices) -> typing.Optional[dict]:
        """Mesh frames 'indices''s headers, '{index: header}', read out of the cache and nothing else of them - or None on a miss.

        What a drawing is held to before any frame is copied into its spool
        (review V4 of stage 9: every frame of a stretch was copied, 106 MB of
        them, before a bound was looked at).
        """
        if not self.enabled:
            return None
        found = {}
        for index in indices:
            source = await self.cache.open_data_async(self.mesh_hash(index), MESH_ENTRY)
            if source is None:
                return None
            with source:
                try:
                    found[index] = pc_feed.read_mesh_header(source, index)
                except (pc_feed.FeedError, OSError, ValueError):
                    return None
        return found

    async def restore_async(self, indices, spool: "Spool") -> typing.Optional[list]:
        """Mesh frames 'indices' put back into 'spool' under their names, their headers in order - or None on a miss.

        Copied out of the cache a piece at a time, into the spool a drawing
        reads; only the header of each is read here, which has to be what it
        was (its number, its length): an entry that is not is a miss, as any
        other, and the run is made again.
        """
        if not self.enabled:
            return None
        headers = []
        for index in indices:
            source = await self.cache.open_data_async(self.mesh_hash(index), MESH_ENTRY)
            if source is None:
                return None
            with source:
                try:
                    header = pc_feed.read_mesh_header(source, index)
                    source.seek(0)
                    size = spool.put_file(pc_feed.mesh_frame_name(index), source)
                except (pc_feed.FeedError, OSError, ValueError):
                    return None
            if size != pc_feed.mesh_sizes(header)["end"]:
                return None
            headers.append(header)
        return headers

    async def read_async(self, indices) -> typing.Optional[list]:
        """Frames 'indices', in order - or None where the cache no longer holds one of them: a miss, as any other."""
        if not self.enabled:
            return None
        indices = list(indices)
        frames = []
        for start in range(0, len(indices), BATCH):
            batch = indices[start : start + BATCH]
            found = await cache_artifacts.restore_entries_async(self.cache, self.hash, [entry_name(i) for i in batch])
            for index in batch:
                data = found.get(entry_name(index))
                if data is None:
                    return None
                try:
                    frames.append(pc_feed.decode_frame(data, index))
                except pc_feed.FeedError:
                    return None
        return frames


# How often the spool is taken out of while the producer runs, in seconds: a
# frame is handed on this late at most, and the spool is listed this often.
INTERVAL = 0.1


class Listener:
    """What is told of a run's feed as it lands: each batch of frames, and the end - for a live video, a client's events.

    The default tells nothing. 'frames' is called with the manifest (None until
    one was read) and '[(index, frame)]' in order; 'end' once, with the error
    the run ended with or None.
    """

    def frames(self, manifest, frames) -> None:
        pass

    def mesh_files(self, frames) -> None:
        """Of a mesh feed, '[(index, header, MeshFrame)]' as they land, before they leave the producer's spool.

        A listener that draws the run keeps what it will draw from here
        ('Spool.keep_file'), as a poses frame is written into its spool: the run
        is then drawn from the frames it handed over, whatever the cache did
        with them. Called before 'frames'; the default keeps nothing.
        """
        pass

    def refused(self, numbers) -> None:
        """The numbers of frames the run handed over and PartCAD refused, as they are refused ('Spool.refused').

        A listener that draws the run as it goes holds the picture before each
        in its place; the default does nothing.
        """
        pass

    def end(self, error=None) -> None:
        pass

    async def ready_async(self) -> None:
        """Asked once, just before the producer of a run that is made - not read back - is started.

        What draws the run beside it is started and made ready here, so that the
        first frame waits for nothing (review H5 of the G re-check: a watch's
        renderer was started by the first frame, three seconds behind it - and
        on a new state directory installed its sandbox while the run went on).
        """
        return None


class Run:
    """One run's feed as it lands: its spool taken out of while the producer runs, each frame stored and handed on.

    'spool' is where the producer writes ('Spool'), 'frames' where its frames are
    kept ('Frames'), 'listener' who is told of them ('Listener'). 'watch_async'
    runs the producer and takes the spool out of every INTERVAL while it does,
    and once more when it is over - what a sandbox that is sent files hands
    back with its answer is written into the spool by then. A producer that
    fails halfway has handed over what ran.
    """

    def __init__(
        self,
        spool: Spool,
        frames: Frames,
        rate: float,
        listener: typing.Optional[Listener] = None,
        limit: typing.Optional[int] = None,
    ):
        self.spool = spool
        self.frames = frames
        self.rate = float(rate)
        # The most frames kept ('simulation.maxFrames'); the time the last one
        # kept was at, once a frame past it was handed over.
        self.limit = int(limit) if limit else pc_feed.MAX_FRAMES
        self.reached = None
        self.listener = listener or Listener()
        self.count = 0
        # The frames taken - stored or not; the rest of 'count' was refused
        # by its header, or never came (review V9 of stage 9).
        self.taken = 0
        self.stored = 0
        self.manifest = None
        self.last_time = None
        self._manifest_stored = False
        # Of a mesh feed: the frames that said their triangles, and the most
        # points and triangles a frame had - what a drawing reads back with a
        # frame, and what the work of drawing them is worked out from.
        self.triangles_at = []
        self.points = 0
        self.triangles = 0
        # How many of the spool's refused numbers the listener was told of.
        self._refused_told = 0

    @property
    def kind(self) -> str:
        return self.spool.kind

    def request(self) -> dict:
        """What the producer is asked for: the feed and its spool ('partcad_utils.feed.requested')."""
        return {
            pc_feed.REQUEST_KEY: {
                pc_feed.SPOOL: self.spool.path,
                pc_feed.KIND: self.spool.kind,
                pc_feed.RATE: self.rate,
                pc_feed.LIMIT: self.limit,
            },
            pc_feed.SPOOL_KEY: self.spool.path,
        }

    async def _take_async(self, runtime=None, final=False) -> None:
        collect = getattr(runtime, "collect_async", None) if getattr(runtime, "EXCHANGES_FILES", False) else None
        if collect is not None:
            # In a container sent files, the spool is over there: what appeared
            # in it is asked for while the command runs, and written into the
            # spool here as it would have been written by a producer next door.
            try:
                for name, data in (await collect(self.spool.path) or {}).items():
                    self.spool.put(name, data)
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("The feed could not be collected from the sandbox: %s" % e)
        taken = self.spool.drain(final=final)
        refused = self.spool.refused[self._refused_told :]
        self._refused_told = len(self.spool.refused)
        if refused:
            try:
                self.listener.refused([index for index in refused if index < self.limit])
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("A listener of the feed could not be told of a frame refused: %s" % e)
        try:
            await self._keep_async(taken)
        finally:
            for _index, _frame, data in taken:
                if isinstance(data, MeshFrame):
                    # Stored from, or refused: closed, and out of the spool.
                    data.close()
                    self.spool.remove_taken(data.name)

    async def _keep_async(self, taken) -> None:
        if taken and taken[-1][0] >= self.limit:
            # Past the bound: kept no more, and the time reached is said once.
            kept = [item for item in taken if item[0] < self.limit]
            if self.reached is None:
                self.reached = kept[-1][1]["time"] if kept else self.last_time
            taken = kept
        if self.spool.manifest is not None and not self._manifest_stored:
            self.manifest = self.spool.manifest
            self._manifest_stored = True
            await self.frames.store_manifest_async(self.manifest)
        if not taken:
            return
        if self.kind == pc_feed.MESH:
            for index, header, _data in taken:
                if header.get("triangles"):
                    self.triangles_at.append(index)
                self.points = max(self.points, header["points"])
                self.triangles = max(self.triangles, header.get("triangles") or 0)
            try:
                self.listener.mesh_files(taken)
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("A listener of the feed could not keep its frames: %s" % e)
        self.stored += await self.frames.store_async(taken)
        self.taken += len(taken)
        self.count = max(self.count, taken[-1][0] + 1)
        self.last_time = taken[-1][1]["time"]
        try:
            self.listener.frames(self.manifest, [(index, frame) for index, frame, _data in taken])
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("A listener of the feed failed: %s" % e)

    async def watch_async(self, awaitable, runtime=None):
        """Await 'awaitable' - the producer's run - taking the spool out of as it runs; its answer."""
        import asyncio

        task = asyncio.ensure_future(awaitable)
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=INTERVAL)
                await self._take_async(runtime)
            return task.result()
        finally:
            if not task.done():
                task.cancel()
            try:
                await self._take_async(None, final=True)
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("The feed's last frames could not be taken: %s" % e)
            if self.spool.cut is not None and self.reached is None:
                # The producer stopped at the bound and said so: the run was cut
                # at the last frame it handed over.
                self.reached = self.last_time if self.last_time is not None else 0.0

    def finish(self, error=None) -> None:
        """Tell the listener the run is over - with what it failed of, or None - once its answer is judged."""
        if getattr(self, "_finished", False):
            return
        self._finished = True
        try:
            self.listener.end(None if error is None else str(error) or type(error).__name__)
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("A listener of the feed failed at its end: %s" % e)

    def unstored(self) -> typing.Optional[str]:
        """What failed of storing the frames taken, as a sentence - or None where every one is in the cache (or none was asked).

        Of the frames taken: one refused by its header was never to be stored,
        and is said by 'missing' (review V9 of stage 9: it was counted here).
        """
        if not self.frames.enabled or self.stored >= self.taken:
            return None
        said = "%d of its %d frames could not be stored in the cache" % (self.taken - self.stored, self.taken)
        if self.frames.problems:
            said += " (%s)" % self.frames.problems[0]
        return said

    def missing(self) -> typing.Optional[str]:
        """Which frames the run handed over were refused, and what is drawn of it, as a sentence; None where none was.

        Said when the run ends (review V9 of stage 9: it was found at the first
        render). A refused frame is left out: a video or a glTF of the run is
        drawn from the frames kept, the picture before each refused one held in
        its place (review W1 of stage 9: a mesh run with one refused frame could
        not be drawn whole, and ran its plugin again) - and a picture of the
        refused frame itself is what cannot be drawn.
        """
        refused = self.spool.refused
        if not refused:
            return None
        one = len(refused) == 1
        said = "%d frame%s it handed over %s refused, as said above (%s)" % (
            len(refused),
            "" if one else "s",
            "was" if one else "were",
            numbers_said(refused),
        )
        if not self.taken:
            return said + ": it kept none, so nothing of it can be drawn"
        return said + (
            ": %s left out - a video or a glTF of the run is drawn from the %d frame%s it kept, the picture before "
            "%s held in its place, and a picture of %s cannot be drawn"
            % (
                "it is" if one else "they are",
                self.taken,
                "" if self.taken == 1 else "s",
                "it" if one else "each",
                "it" if one else "one of them",
            )
        )

    def summary(self) -> dict:
        """What the run's answer says of its feed, kept with it in the cache: enough to read its frames back.

        A run its bound cut ('simulation.maxFrames') says so - '"cut": {"frames":
        <the bound>, "time": <the last frame kept>}' - so that wherever its length
        is said, that it was cut is said too, and a request that may keep more
        runs it again ('cut_short').
        """
        found = {"kind": self.kind, "rate": self.rate, "frames": self.count}
        if self.kind == pc_feed.MESH:
            # Which frames said their triangles - a drawing reads the last one
            # said with each frame - and the most points and triangles a frame had.
            found["triangles_at"] = list(self.triangles_at)
            found["points"] = self.points
            found["triangles"] = self.triangles
        refused = [index for index in self.spool.refused if index < self.count]
        if refused:
            # The frames of the run refused, as ranges: left out of a drawing,
            # never asked of the cache (review W1 of stage 9).
            found["refused"] = ranges_of(refused)
        if self.manifest is not None:
            found["manifest"] = self.manifest
        if self.last_time is not None:
            found["duration"] = self.last_time
        if self.reached is not None:
            found["cut"] = {"frames": self.limit, "time": self.reached}
        return found


def cut_of(summary) -> typing.Optional[dict]:
    """'{"frames", "time"}' where a run's feed ('Run.summary') was cut at its bound, or None."""
    found = summary.get("cut") if isinstance(summary, dict) else None
    if not isinstance(found, dict):
        return None
    frames, time = found.get("frames"), found.get("time")
    if isinstance(frames, bool) or not isinstance(frames, int) or frames <= 0:
        return None
    if isinstance(time, bool) or not isinstance(time, (int, float)):
        return None
    return {"frames": frames, "time": float(time)}


def cut_short(summary, limit) -> bool:
    """Whether a run's feed was cut at a bound below 'limit' - the frames a request now may keep - and so is run again."""
    found = cut_of(summary)
    return found is not None and found["frames"] < (int(limit) if limit else pc_feed.MAX_FRAMES)
