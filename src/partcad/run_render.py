#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A simulation's run drawn by PartCAD from its poses: afterwards from the cache, or beside the run as it goes.

What 'pc qual sim render' does with a plugin that writes a poses feed
(docs/design/export-and-render.md, 4.3 and 4.4; 'partcad_utils.feed'). The run is
made, or read back from the cache, as every run is ('simulation.run_async'); its
frames are cache entries under its key ('feeds.Frames'); and the file type of
'simulation: render:' is handed the scene the run was in, its first and last
state, and a directory holding its frames - a spool of the kind a producer
writes, which this writes for it - to draw from ('run_render.py' in
'//builtin/render', 'run_poses').

**Afterwards.** A run read back from the cache hands over no frame: its frames
are read back from the cache by number, written into the directory and drawn.
One the cache no longer holds is a miss, as any other: the run is made again
('fresh'), and drawn from what it hands over. The sheet and the pictures before
and after need no frame - the record holds the two states - and are never a
miss of a frame.

**Live.** A video asked of a run that is made now is drawn as the run goes: the
first frame that lands starts the renderer, every frame is written into the
directory as it lands and read from there by the renderer while the run goes on,
and the end is written once the run is over, with what it failed of. The video
grows where it is written ('on_video' is handed each piece it grew by), and a
run that fails, times out or is stopped halfway leaves a video of what ran.

Where the renderer shares this machine's files, it reads each frame where it
lands and writes the video where it is read. Where it is sent its files - the
'docker' sandbox in 'upload' mode, the 'remote' one - it is sent the frames
there are when it starts, each that lands afterwards is sent into the
container it runs in ('Sender', its service's 'deliver'), and the video it
writes is read out of there by offset as it grows ('_tail_remote', its
service's 'tail'), so that a client sees it grow as it does next door
('record_render.exchanging'). Where neither can be - a container of the
implementation's own, a service too old to answer them - it is drawn once the
run is over, from the same frames ('record_render.fuses_live').

A client that asked for the live feed is told of each frame on the request's
notification stream ('events', as 'partcad_utils.feed' says them), and an
older one passes the events over.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import typing

from partcad_utils import feed as pc_feed

from . import feeds as pc_feeds
from . import logging as pc_logging
from . import record_render
from . import simulation as pc_simulation

if typing.TYPE_CHECKING:
    from .context import Context
    from .output import Implementation
    from .scene import Scene
    from .shape import Shape

# The marker written into the directory of frames once the run is over: what the
# renderer stops waiting at. Its twin is 'run_poses.END' in '//builtin/render'.
END = "end.json"

# How often a video drawn live is looked at for what it grew by, in seconds.
VIDEO_POLL_SECONDS = 0.1

# How long a frame that landed is held before it is sent to a renderer in a
# sandbox that is sent its files, in seconds, and how long between two asks
# while that renderer has not started yet: a batch is one request.
SEND_SECONDS = 0.25

# The most one sending carries, in bytes: what is left goes in the next one.
# Below what the container takes at once ('container_service.COLLECT_MAX_BYTES').
SEND_MAX_BYTES = 8 << 20

# How long a video drawn live is given to close once its run was stopped from
# outside, in seconds: what is left to draw of the frames that landed, and the
# encoder's end ('partcad_utils.feed').
CLOSE_SECONDS = pc_feed.CLOSE_SECONDS

# How far a watch's video may fall behind the run, in seconds of it, before it
# goes to the newest frame landed (review G3 of the D re-check): a watch shows
# the run as it happens ('render_run.KEEP_UP_KEY').
KEEP_UP_SECONDS = 1.0

# How long a run waits for the renderer that draws it as it goes to be ready -
# its sandbox made, which on a new state directory installs what it needs - and
# how often it looks (review H5 of the G re-check).
READY_SECONDS = 900.0
READY_POLL_SECONDS = 0.05


# What marks a frame PartCAD refused as it landed, in the spool a drawing
# reads: an empty file under the frame's name ('Fuser.mark_refused'). No frame
# of either kind is empty, and nothing but PartCAD writes into that spool,
# atomically; the drawing holds the picture before it there
# ('builtin/render/run_poses.REFUSED', 'run_mesh.MeshFrames.refused').
REFUSED_BYTES = b""


def refused_said(index: int, rate: float) -> str:
    """Why a picture of frame 'index' of a run cannot be drawn: it was refused as the run handed it over."""
    return (
        "frame %d of the run, at %g s, was refused when the run handed it over, as was said then: there is no "
        "picture of it - a picture of any frame the run kept can be drawn" % (index, index / rate if rate else 0.0)
    )


class Fuser(pc_feeds.Listener):
    """Where a run's frames are put for whatever draws them, as they land: a spool written here and read by the renderer.

    'on_first' is called once, when the first frame lands. 'on_ready', a
    coroutine function, is awaited before the producer of a run that is made -
    not read back - is started ('feeds.Listener.ready_async'): what starts a
    renderer drawing beside it, and waits until it is ready (review H5 of the G
    re-check). 'events' is told of each frame, as the client that asked for the
    live feed is ('partcad_utils.feed.event'); None tells nobody.
    """

    def __init__(self, spool, on_first=None, events=None, on_ready=None):
        self.spool = spool
        self.on_first = on_first
        self.on_ready = on_ready
        self.events = events
        # Where what lands is put instead of the spool, once set: a renderer
        # that was sent the spool as it stood is sent the rest ('Sender').
        self.sink: typing.Optional[typing.Callable[[str, bytes], None]] = None
        self.count = 0
        self.manifest = None
        self.started = False
        self.ended = False
        self.error = None
        # Set while a video drawn beside the run is still being handed on: the
        # client is then told of the end once the last of it has been
        # ('tell_end'), so that what it has when it is told is the whole file.
        self.hold_end = False
        self._told_end = False
        # Of a mesh feed: the frames kept in the spool as they landed
        # ('mesh_files'), and why one could not be, the first time.
        self.kept = set()
        self.unkept = None
        self.headers = {}
        # The numbers of frames refused as they landed, not yet marked in the
        # spool: each is marked - an empty file under its name, which nothing
        # but PartCAD writes there - once a later frame lands, so that a
        # drawing holds the picture before it in its place (review W1 of stage
        # 9) and one refused at the end adds nothing to the run.
        self._refused = []

    def refused(self, numbers) -> None:
        self._refused.extend(numbers)

    def _mark_refused(self, below) -> None:
        """Mark in the spool each frame refused before frame 'below' lands ('REFUSED_BYTES')."""
        if not self._refused or min(self._refused) >= below:
            return
        marked = sorted(index for index in self._refused if index < below)
        self._refused = [index for index in self._refused if index >= below]
        self.mark_refused(marked)

    def mark_refused(self, numbers) -> None:
        """Write the mark of a refused frame - nothing, under its name - for each of 'numbers'."""
        for index in numbers:
            name = pc_feed.mesh_frame_name(index) if self.spool.kind == pc_feed.MESH else pc_feed.frame_name(index)
            self._put(name, REFUSED_BYTES)

    def _tell(self, kind, **payload) -> None:
        if self.events is None:
            return
        try:
            self.events(pc_feed.event(kind, **payload))
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("A client could not be told of the feed: %s" % e)

    def _put(self, name, data) -> None:
        if self.sink is not None:
            self.sink(name, data)
        else:
            self.spool.put(name, data, atomic=True)

    def put_manifest(self, manifest) -> None:
        if manifest is None or self.manifest is not None:
            return
        self.manifest = manifest
        self._put(pc_feed.MANIFEST, pc_feed.encode(manifest))

    def put_frames(self, frames) -> None:
        """'[(index, frame)]', each written into the spool under its number.

        Of a mesh feed, nothing: what lands is a frame's header, kept here -
        what a drawing is held to before any frame is read ('mesh_bounds_said')
        - and the frame is kept as it lands ('mesh_files'); counted all the same.
        """
        for index, frame in frames:
            if self.spool.kind != pc_feed.MESH:
                self._mark_refused(index)
                self._put(pc_feed.frame_name(index), pc_feed.encode(frame))
            else:
                self.headers[index] = frame
            self.count = max(self.count, index + 1)

    def mesh_files(self, frames) -> None:
        """Keep each mesh frame of a run being made, as it lands, in the spool the drawing reads ('Spool.keep_file').

        A poses frame is written into the spool as it lands; a mesh frame is
        kept the same way, so that a run just made is drawn from the frames it
        handed over, once, whether or not the cache could take them (review V1
        of stage 9) - and copied out of the cache only where the run was read
        back from it ('_draw_afterwards').
        """
        if self.spool.kind != pc_feed.MESH:
            return
        for index, _header, data in frames:
            try:
                self._mark_refused(index)
                self.spool.keep_file(pc_feed.mesh_frame_name(index), data.handle)
                self.kept.add(index)
            except (OSError, ValueError) as e:
                if self.unkept is None:
                    self.unkept = "frame %d could not be kept for the drawing: %s" % (index, e)

    def frames(self, manifest, frames) -> None:
        if manifest is not None and self.manifest is None:
            self.put_manifest(manifest)
            self._tell(pc_feed.START_EVENT, manifest=manifest)
        self.put_frames(frames)
        for index, frame in frames:
            if self.spool.kind == pc_feed.MESH:
                # Told of by its header: its time, its counts - no array.
                said = {"index": index, "time": frame.get("time"), "points": frame.get("points")}
                if frame.get("triangles"):
                    said["triangles"] = frame["triangles"]
                self._tell(pc_feed.FRAME_EVENT, **said)
                continue
            said = {"index": index, "time": frame.get("time"), "bodies": frame.get("bodies")}
            if frame.get("joints"):
                said["joints"] = frame["joints"]
            self._tell(pc_feed.FRAME_EVENT, **said)
        if frames and not self.started:
            self.started = True
            if self.on_first is not None:
                self.on_first()

    async def ready_async(self) -> None:
        if self.on_ready is not None:
            await self.on_ready()

    def end(self, error=None) -> None:
        if self.ended:
            return
        self.ended = True
        self.error = error
        self._put(END, json.dumps({"error": error, "frames": self.count}).encode("utf-8"))
        if not self.hold_end:
            self.tell_end()

    def tell_end(self, **video) -> None:
        """Tell the client the feed is over, once: with how large the video drawn beside it came to, where there is one.

        A client is told of the end of a feed it was told the start of: a run
        read back from the cache hands over nothing, live. Told last of all
        where a video was drawn beside the run - after every piece of it,
        rewritten pieces included - so that the client's copy is the file.
        """
        if self._told_end or not self.started:
            return
        self._told_end = True
        self._tell(
            pc_feed.END_EVENT, frames=self.count, error=self.error if self.ended else "the run was stopped", **video
        )


def _needs_frames(impl: Implementation, request) -> bool:
    """Whether a render reads frames: a video, a 3D one, a trajectory, or a picture at a time - not the sheet, nor 'before' or 'after'."""
    made = str(impl.parameters.get("output_format") or "").lower()
    at = request.get("at")
    if made in ("video", "trajectory") or (made == "glb" and at is None):
        return True
    return at is not None and at not in ("before", "after")


# The renderer's own edge: a time within this of a frame's start is in it
# ('render_run._EDGE', with which 'wanted' agrees).
_EDGE = 1e-6


def wanted(request, count: int, rate: float, refused: typing.AbstractSet[int] = frozenset()):
    """The numbers of the frames a look at a run draws, out of its 'count' at 'rate' - what is read and staged for it.

    The one frame shown at '--at'; the frames a stretch from '--from' to '--to'
    touches; every one where neither is said. Worked out as the renderer works
    them out ('render_run.frame_index', 'frame_range'); a time it would refuse
    leaves every frame to it, which refuses it with its own words. Of those, the
    'refused' - frames the run handed over and PartCAD refused - are not read:
    they are not there (review W1 of stage 9).
    """
    return [index for index in _wanted(request, count, rate) if index not in refused]


def _wanted(request, count: int, rate: float):

    def seconds(key, default):
        value = request.get(key)
        if value is None:
            return default
        if isinstance(value, bool):
            return None
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) and value >= 0 else None

    at = request.get("at")
    if at is not None and at not in ("before", "after"):
        moment = seconds("at", None)
        if moment is None:
            return range(count)
        return [min(max(0, int(math.floor(moment * rate + _EDGE))), max(0, count - 1))]
    start, end = seconds("from", 0.0), seconds("to", count / rate if rate else 0.0)
    if start is None or end is None:
        return range(count)
    first = max(0, int(math.floor(start * rate + _EDGE)))
    last = min(int(math.ceil(end * rate - _EDGE)), count)
    return range(first, max(first, last))


def mesh_wanted(
    request, count: int, rate: float, triangles_at, frames_read: bool, refused: typing.AbstractSet[int] = frozenset()
) -> list:
    """The frames a look at a mesh run reads: those it draws, and for each the frame whose triangles it has.

    The sheet and the pictures before and after are of its first and last
    frames kept (a mesh run's states are its frames: the record holds none of
    its geometry); anything else is what 'wanted' says. A refused frame is none
    of them ('wanted').
    """
    if frames_read:
        drawn = wanted(request, count, rate, refused)
    else:
        kept = [index for index in range(count) if index not in refused]
        drawn = [kept[0], kept[-1]] if kept else []
    said = sorted(int(i) for i in triangles_at if isinstance(i, int) and not isinstance(i, bool))
    import bisect

    needed = set(drawn)
    for index in drawn:
        at = bisect.bisect_right(said, index) - 1
        if at >= 0:
            needed.add(said[at])
    return sorted(i for i in needed if 0 <= i < count)


def is_video(impl: Implementation) -> bool:
    return str(impl.parameters.get("output_format") or "").lower() == "video"


class _Pieces:
    """What of a growing video was handed on, piece by piece: each by its offset and digest.

    A muxer goes back over what it wrote - a cluster's size once it is closed,
    the header and the index once the file is - so the pieces a client was
    handed as the file grew are not all of them the file. Once it is closed,
    every piece that no longer holds what was sent is sent again at its offset
    ('settle'), and the client's copy is then the file, byte for byte.
    """

    def __init__(self, on_video):
        self.on_video = on_video
        self.sent = {}
        self.end = 0

    def put(self, offset, data) -> None:
        for start in range(0, len(data), pc_feed.MAX_VIDEO_CHUNK):
            piece = bytes(data[start : start + pc_feed.MAX_VIDEO_CHUNK])
            self.on_video(offset + start, piece)
            self.sent[offset + start] = (len(piece), hashlib.sha256(piece).digest())
        self.end = max(self.end, offset + len(data))

    def settle(self, path) -> typing.Optional[int]:
        """The file at 'path' as it was closed: what was sent of it and is no longer so, sent again, and what follows. Its size."""
        try:
            with open(path, "rb") as f:
                size = os.fstat(f.fileno()).st_size
                for offset in sorted(self.sent):
                    length, digest = self.sent[offset]
                    if offset >= size:
                        continue
                    f.seek(offset)
                    data = f.read(length)
                    if hashlib.sha256(data).digest() != digest:
                        self.put(offset, data)
                f.seek(self.end)
                while True:
                    data = f.read(pc_feed.MAX_VIDEO_CHUNK)
                    if not data:
                        break
                    self.put(self.end, data)
        except FileNotFoundError:
            return None
        return size


async def _tail(path, pieces: _Pieces, done: asyncio.Event) -> typing.Optional[int]:
    """Hand on each piece 'path' grows by until 'done' is set; then the file as it was closed ('_Pieces.settle'): its size.

    Only what the file first found there grows by: the file written as a stream
    is put in place of by the same file closed ('matroska_finish'), and what
    that one holds past where the stream ended - its cue points - is no more of
    the stream. Read as growth, it reached a client before anything said the
    file was being written again, and the editor's player, appending what came
    as a stream, found cue points inside a cluster and stopped (review E1).
    """
    first = []

    def grown():
        try:
            with open(path, "rb") as f:
                if not _same_file(first, os.fstat(f.fileno())):
                    return
                f.seek(pieces.end)
                while True:
                    data = f.read(pc_feed.MAX_VIDEO_CHUNK)
                    if not data:
                        return
                    pieces.put(pieces.end, data)
        except FileNotFoundError:
            return

    while not done.is_set():
        grown()
        try:
            await asyncio.wait_for(done.wait(), VIDEO_POLL_SECONDS)
        except asyncio.TimeoutError:
            pass
    return pieces.settle(path)


async def _tail_remote(runtime, path, pieces: _Pieces, done: asyncio.Event) -> typing.Optional[int]:
    """'_tail' of a video written in a sandbox that is sent its files: read out of there by offset, and here once it is back.

    Asked of the container while the render runs ('tail_async'); nothing there
    yet, or no command writing it, is nothing yet. Once 'done' is set the file
    has come back whole with the render's answer, and is settled here.
    """
    first = []
    while not done.is_set():
        try:
            found = await runtime.tail_async(path, pieces.end)
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("The video could not be read from the sandbox as it grows: %s" % e)
            found = None
        # The file the stream was found in, as '_tail' reads it: once another is
        # in its place, the rest comes with the answer. A container that does
        # not say which file it read is read as before.
        if found and len(found) > 2 and found[2] is not None and not _same_file(first, found[2]):
            found = None
        data = found[0] if found else b""
        if data:
            pieces.put(pieces.end, data)
        if data and found and found[1] > pieces.end:
            # More than one answer carries: asked for again at once.
            continue
        try:
            await asyncio.wait_for(done.wait(), VIDEO_POLL_SECONDS)
        except asyncio.TimeoutError:
            pass
    return pieces.settle(path)


def _same_file(first: list, now) -> bool:
    """Whether 'now' is the file first seen ('first', empty until then): an 'os.stat_result', or a container's '<device>:<inode>'."""
    ident = (now.st_dev, now.st_ino) if isinstance(now, os.stat_result) else now
    if not first:
        first.append(ident)
    return first[0] == ident


class Sender:
    """What lands of a run after its renderer started, sent into the sandbox it runs in: frames, then the end.

    For a renderer in a sandbox that is sent its files: it was sent the spool as
    it stood when it started, and is sent every frame after it into the same
    directory, by name and whole ('deliver_async'), in the order they landed -
    so that the end, which it stops waiting at, comes after the last frame. A
    sending nobody takes - the renderer has not started yet - is tried again; it
    stops when the end was taken or the renderer is over.
    """

    def __init__(self, runtime, path):
        self.runtime = runtime
        self.path = path
        self.queue = []
        self.wake = asyncio.Event()
        self.sent = 0

    def put(self, name, data) -> None:
        self.queue.append((name, bytes(data)))
        self.wake.set()

    def _batch(self) -> list:
        batch, size = [], 0
        for name, data in self.queue:
            if batch and size + len(data) > SEND_MAX_BYTES:
                break
            # One name once in a batch: a later one is the newer and goes next.
            if any(name == taken for taken, _ in batch):
                break
            batch.append((name, data))
            size += len(data)
        return batch

    async def run_async(self, render) -> None:
        """Send what lands until the end was taken or 'render' - the renderer's task - is over."""
        while True:
            if not self.queue:
                if render.done():
                    return
                self.wake.clear()
                woken = asyncio.ensure_future(self.wake.wait())
                try:
                    await asyncio.wait({render, woken}, timeout=SEND_SECONDS, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    # Not left pending past the wait it was for.
                    if not woken.done():
                        woken.cancel()
                continue
            batch = self._batch()
            try:
                written = await self.runtime.deliver_async(self.path, dict(batch))
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("Frames could not be sent to the renderer: %s" % e)
                written = None
            if written is None:
                if render.done():
                    return
                await asyncio.sleep(SEND_SECONDS)
                continue
            del self.queue[: len(batch)]
            self.sent += len(batch)
            if any(name == END for name, _ in batch):
                return


async def render_async(
    ctx: Context,
    shape: Shape,
    kind: str,
    declaration,
    impl: Implementation,
    request: dict,
    path: str,
    plugin: typing.Optional[str] = None,
    impl_params: typing.Optional[dict] = None,
    events: typing.Optional[typing.Callable[[dict], None]] = None,
    on_video: typing.Optional[typing.Callable[[int, bytes], None]] = None,
    after_run: typing.Optional[typing.Callable[[object], dict]] = None,
    closing: float = CLOSE_SECONDS,
    keep_up: bool = False,
) -> tuple[typing.Any, typing.Any]:
    """Make (or read back) one simulation's run and draw it with 'impl' into 'path': '(run result, render result)'.

    'request' is the render's, as 'record_render.render_async' takes it, without
    what this adds: the frames, the states and the scene. 'events' is told of the
    feed as it lands, and 'on_video' of what a video drawn live grows by;
    'after_run', handed the run's result, answers what the request is drawn
    with besides once the run is known - the sheet's text. The
    render result is None where nothing could be drawn - the run failed before
    it handed over a frame - and a video drawn live of a run that failed is
    what ran: its result says so ('run_error').

    'closing' is how long a video drawn live is given to close once the request
    is stopped from outside: the video of what ran, for whoever stopped it to
    keep - 'pc qual sim render' with Ctrl-C. None, or 0, stops it at once: a
    client that was watching it grow and stopped watching is waiting for nothing
    of it (review D2 - the Digital Thread drew 26 seconds more of a run nobody
    was looking at any more, with the next request waiting behind it).

    'keep_up' is said by a client that watches: a video drawn live goes to the
    newest frame where it falls more than 'KEEP_UP_SECONDS' behind the run,
    and is then a preview (its result's 'skipped'). One that passed over no
    frame of a run that ended well is the run's video, and is stored as the
    answer to the same request asked again without 'live' ('_kept_as_drawn'):
    the drawing afterwards it would have been is not made again (review G3 of
    the D re-check).
    """
    scene = pc_simulation.scene_of(ctx, shape, kind, declaration)
    wrapped = await scene.get_wrapped(ctx)
    # Whom what the drawing's type says is of: the simulation, not the scene it
    # is drawn in (review V3 of stage 9).
    who = "%s:%s: the simulation '%s'" % (shape.project_name, shape.name, declaration.name)
    # And what its drawing is an action of, and opens a window for: the object
    # simulated (review W4 of stage 9).
    subject = (shape.project_name, shape.name)
    # A mesh run is drawn once it is over (its frames are files in the cache,
    # which a drawing reads; nothing of them is handed on as it lands), a poses
    # run as it goes too.
    feed_kind = pc_simulation.feed_kind_of(ctx, shape, declaration, plugin)
    live = is_video(impl) and record_render.fuses_live(ctx, impl) and feed_kind != pc_feed.MESH
    # The sandbox the renderer is sent its files in, where it is: what lands
    # after it started is sent there, and the video read out of there.
    remote = record_render.exchanging(ctx, impl) if live else None
    holder = {}

    async def make(fresh):
        spool = pc_feeds.Spool(ctx, "draw-%s" % declaration.name, kind=feed_kind or pc_feed.POSES)
        holder.setdefault("spools", []).append(spool)

        def start():
            # The run is being made: its video is drawn beside it, from the
            # frames as they land, into the file asked for.
            asked: dict[str, typing.Any] = dict(
                request, poses_live=True, feed_rate=pc_simulation.FEED_RATE, poses_closing=closing or 0
            )
            if keep_up:
                asked["poses_keep_up"] = KEEP_UP_SECONDS
            if remote is None:
                # Where it says it is ready, which is looked for here.
                asked["poses_ready"] = holder["ready"] = _ready_path(path)
            if remote is not None:
                # Sent the spool as it stands, which is then written no more
                # here: what lands after is sent into the sandbox.
                sender = Sender(remote, spool.path)
                fuser.sink = sender.put
            holder["task"] = asyncio.ensure_future(
                record_render.render_async(
                    ctx,
                    scene,
                    impl,
                    {"poses": spool.path},
                    asked,
                    path,
                    wrapped=wrapped,
                    cache=False,
                    who=who,
                    subject=subject,
                )
            )
            if remote is not None:
                holder["sender"] = asyncio.ensure_future(sender.run_async(holder["task"]))
            if on_video is not None:
                holder["done"] = asyncio.Event()
                pieces = _Pieces(on_video)
                tail = (
                    _tail_remote(remote, os.path.abspath(path), pieces, holder["done"])
                    if remote is not None
                    else _tail(path, pieces, holder["done"])
                )
                holder["tail"] = asyncio.ensure_future(tail)
                # The client told of the end once the last piece is handed on.
                fuser.hold_end = True
                holder["fuser"] = fuser

        async def prepare():
            # Started, and ready - its sandbox made and its scene loaded - before
            # the plugin is: the first frame waits for nothing (review H5).
            start()
            await _until_ready(holder)

        fuser = Fuser(spool, events=events, on_ready=prepare if live else None)
        result = await pc_simulation.run_async(
            ctx,
            shape,
            kind,
            declaration,
            plugin=plugin,
            impl_params=impl_params,
            report=False,
            listener=fuser,
            fresh=fresh,
        )
        # Ended by the run as it ends ('feeds.Run.finish'); and here where it
        # never started, so that nothing waits on a marker no one writes.
        fuser.end(result.error)
        return result, fuser, spool

    try:
        result, fuser, spool = await make(False)
        if "task" in holder and not fuser.count:
            # Started for a run that handed over no frame - one that failed
            # first: nothing to draw, and the run's own error is its answer.
            await _stand_down(holder)
        if "task" in holder:
            drawn = await _finish_live(holder)
            await _kept_as_drawn(ctx, impl, request, path, result, fuser, after_run, drawn)
            return result, drawn
        if result.error is not None and not fuser.count:
            return result, None
        # No frame landed: the run was read back from the cache, frames and all.
        from_cache = not fuser.count
        drawn = await _draw_afterwards(ctx, scene, wrapped, impl, request, path, result, fuser, after_run, who, subject)
        if from_cache and drawn is not _MISSED:
            say_cut("%s:%s: the simulation '%s'" % (shape.project_name, shape.name, declaration.name), result)
            # What was said of its feed as it ended, said again for the same
            # run read back - and with this answer (review W4 of stage 9).
            for said in ((result.result or {}).get("feed") or {}).get("warnings") or []:
                if isinstance(said, str):
                    pc_logging.warning("%s: %s" % (who, said))
                    pc_logging.said("%s: %s" % (who, said))
        if drawn is _MISSED:
            pc_logging.info(
                "%s:%s: the simulation '%s': the cache no longer holds the frames of its run; running it again"
                % (shape.project_name, shape.name, declaration.name)
            )
            result, fuser, spool = await make(True)
            if "task" in holder and not fuser.count:
                await _stand_down(holder)
            if "task" in holder:
                drawn = await _finish_live(holder)
                await _kept_as_drawn(ctx, impl, request, path, result, fuser, after_run, drawn)
                return result, drawn
            if result.error is not None and not fuser.count:
                return result, None
            drawn = await _draw_afterwards(
                ctx, scene, wrapped, impl, request, path, result, fuser, after_run, who, subject
            )
            if drawn is _MISSED:
                # Run again, and still nothing to draw from: said, rather than
                # answered with no drawing for the caller to trip over.
                raise record_render.RenderError(
                    "the cache no longer holds the frames of its run, and running it again handed over none"
                )
        return result, drawn
    finally:
        _forget_ready(holder)
        task = holder.get("task")
        if task is not None and not task.done():
            # Stopped from outside while the run went on: its end is written
            # ('feeds.Run.finish'), and the renderer is given the time to close
            # the video of what ran - which is the video somebody most wants,
            # unless whoever asked said there is nobody to want it ('closing').
            try:
                if not closing:
                    raise asyncio.TimeoutError()
                await _closing(task, closing)
            except BaseException:  # pylint: disable=broad-except
                task.cancel()
        try:
            await _hand_on_the_rest(holder)
        except BaseException as e:  # pylint: disable=broad-except
            pc_logging.debug("The video could not be handed on to its end: %s" % e)
        sender = holder.get("sender")
        if sender is not None and not sender.done():
            sender.cancel()
        for spool in holder.get("spools", []):
            spool.close()


async def _closing(task, closing: float) -> None:
    """Wait 'closing' seconds at most for 'task' to close the video of what ran; raise TimeoutError where it did not.

    Unless the request is abandoned meanwhile ('interruption.Scope.abandon'):
    a second Ctrl-C, or a client that has gone, leaves nobody to keep the video,
    and the closing stops then - it ran on for a 'pc' that had left, and the
    next request waited behind it (review G2 of the D re-check).
    """
    from partcad_utils import interruption

    loop = asyncio.get_running_loop()
    abandoned = asyncio.Event()
    scope = interruption.current()
    unregister = scope.on_abandon(lambda: loop.call_soon_threadsafe(abandoned.set)) if scope is not None else None
    waiter = asyncio.ensure_future(abandoned.wait())
    try:
        await asyncio.wait({task, waiter}, timeout=closing, return_when=asyncio.FIRST_COMPLETED)
    finally:
        waiter.cancel()
        if unregister is not None:
            unregister()
    if not task.done():
        raise asyncio.TimeoutError()
    if not task.cancelled():
        # Taken, as waiting on it took it: how the renderer ended is the request's to say, not the loop's.
        task.exception()


# What drawing afterwards answers where the cache no longer holds a frame of the run.
_MISSED = object()


async def _draw_afterwards(
    ctx: Context,
    scene: Scene,
    wrapped,
    impl: Implementation,
    request,
    path,
    result,
    fuser,
    after_run=None,
    who=None,
    subject=None,
):
    """Draw a run that is over with 'impl' into 'path', its frames read back from the cache where none landed: its result.

    '_MISSED' where a frame it needs is one the cache no longer holds - a miss,
    as any other, which the caller answers by running it again, or not.
    """
    summary = (result.result or {}).get("feed") or {}
    from . import output as pc_output

    takes = pc_output.takes_frames(impl)
    if takes is not None and summary.get("kind") != takes:
        raise record_render.RenderError(
            "'%s' takes the frames of a %s ('frames: %s'), and this run's plugin hands over %s"
            % (impl.format_name, takes, takes, ("its %s" % summary["kind"]) if summary.get("kind") else "none")
        )
    count = int(summary.get("frames") or 0)
    rate = float(summary.get("rate") or pc_simulation.FEED_RATE)
    # The frames the run handed over and PartCAD refused: left out - never
    # asked of the cache, which never had them - the picture before each held
    # in its place (review W1 of stage 9: their absence was taken for an
    # eviction, the plugin ran again, and the run still could not be drawn).
    refused = set(pc_feeds.numbers_of(summary.get("refused"), below=count))
    at = request.get("at")
    if refused and _needs_frames(impl, request) and at is not None and at not in ("before", "after"):
        shown = list(_wanted(request, count, rate))
        if len(shown) == 1 and shown[0] in refused:
            raise record_render.RenderError(refused_said(shown[0], rate))
    if summary.get("kind") == pc_feed.MESH:
        # Its frames are files in the cache: those this look draws - its first
        # and last for the sheet - and the frames whose triangles they have,
        # copied into the spool a drawing reads, none read here. A type that
        # takes mesh frames is handed every frame of the stretch.
        indices = mesh_wanted(
            request,
            count,
            rate,
            summary.get("triangles_at") or [],
            _needs_frames(impl, request) or takes is not None,
            refused,
        )
        if not indices:
            raise record_render.RenderError(
                "every frame of the run was refused as it was handed over: nothing of it can be drawn"
            )
        # Those the run just made kept as they landed are drawn from there;
        # only what it did not keep is asked of the cache - all of them, for a
        # run read back from it.
        missing = [index for index in indices if index not in fuser.kept]
        # And those it kept that this drawing does not draw are not left for
        # it to find: a type handed the spool is handed what it asked for.
        drawing = set(indices)
        for index in sorted(fuser.kept - drawing):
            fuser.spool.drop_file(pc_feed.mesh_frame_name(index))
        fuser.kept &= drawing
        store = pc_feeds.Frames(getattr(ctx, "cache_artifacts", None), result.artifact_key, kind=pc_feed.MESH)
        # Held to the bounds whoever asked set by the frames' headers alone,
        # before any is copied into the spool or anything is started to draw
        # them (review V4 of stage 9): a type a package supplies is handed the
        # whole stretch, and nothing of PartCAD's draws it.
        headers = {index: fuser.headers[index] for index in indices if index in fuser.kept and index in fuser.headers}
        if missing:
            found = await store.headers_async(missing)
            if found is None:
                if fuser.kept or fuser.unkept is not None:
                    # Made just now, and still not all there: running it again
                    # would end the same way.
                    raise record_render.RenderError(unkept_said(fuser, store))
                return _MISSED
            headers.update(found)
        from . import cae as pc_cae

        over = mesh_bounds_said(
            pc_cae.draw_limits(ctx),
            headers,
            holds_all=takes is not None or _holds_all(impl),
            picture=takes is None and not _reads_a_stretch(impl),
        )
        if over is not None:
            raise record_render.RenderError(over)
        if missing:
            restored = await store.restore_async(missing, fuser.spool)
            if restored is None:
                if fuser.kept or fuser.unkept is not None:
                    raise record_render.RenderError(unkept_said(fuser, store))
                return _MISSED
        fuser.count = max(fuser.count, count)
        _refused_marked(fuser, refused, indices, takes)
    elif _needs_frames(impl, request) and not fuser.count:
        # Read back from the cache: so are its frames, by number - only those
        # this look draws ('wanted'), so that one the cache no longer holds is
        # a miss only where it is drawn.
        indices = wanted(request, count, rate, refused)
        frames = await pc_feeds.Frames(getattr(ctx, "cache_artifacts", None), result.artifact_key).read_async(indices)
        if frames is None:
            return _MISSED
        fuser.put_frames([(frame["index"], frame) for frame in frames])
        _refused_marked(fuser, refused, indices, takes)
    fuser.put_manifest(summary.get("manifest"))
    asked = _afterwards(request, result, fuser, after_run)
    inputs = {"poses": fuser.spool.path}
    if takes is not None:
        # What such a type reads: the directory of the frames, as
        # 'partcad_utils.feed' says them ('output.FRAMES_KEY').
        inputs = {"mesh_frames": fuser.spool.path}
    if summary.get("kind") == pc_feed.MESH:
        # What reads a mesh run's arrays is the drawing: under the bounds
        # whoever asked set ('drawMaxMemory', 'drawMaxTriangles', 'drawMaxWork').
        from . import cae as pc_cae

        asked["draw_limits"] = pc_cae.draw_limits(ctx)
    return await record_render.render_async(
        ctx,
        scene,
        impl,
        inputs,
        asked,
        path,
        wrapped=wrapped,
        keyed={"run": result.artifact_key},
        # The run's key stands for its frames: they are read back from it.
        unkeyed=("poses", "mesh_frames"),
        who=who,
        subject=subject,
    )


# What a drawing past 'drawMaxWork' asks for, as the drawing's own
# ('wrappers/draw_bound.MESH_WORK_ASKS', which a test holds this to).
MESH_WORK_ASKS = {
    "run": "ask for a shorter stretch (--from, --to) or fewer frames (--fps)",
    "picture": "a picture reads no fewer, so it is drawn only with that setting raised",
}

# How a drawing's bounds are named, as the drawing's own ('wrappers/draw_bound.SETTINGS', which a test holds this to).
BOUND_NAMES = {
    "memory": ("drawMaxMemory", "PC_DRAW_MAX_MEMORY"),
    "triangles": ("drawMaxTriangles", "PC_DRAW_MAX_TRIANGLES"),
    "work": ("drawMaxWork", "PC_DRAW_MAX_WORK"),
}


def _bound(name) -> str:
    return "the '%s' setting (%s)" % BOUND_NAMES[name]


def _holds_all(impl: Implementation) -> bool:
    """Whether a built-in drawing of a mesh run holds every frame it is handed at once: a glTF's targets do."""
    return str(impl.format_name).lower() == "glb"


def _reads_a_stretch(impl: Implementation) -> bool:
    """Whether a look at a run reads a stretch of its frames - a video, a 3D one, a trajectory - rather than a picture's."""
    return str(impl.parameters.get("output_format") or "").lower() in ("video", "glb", "trajectory")


def mesh_bounds_said(limits: dict, headers: dict, holds_all: bool = False, picture: bool = False):
    """Why drawing the mesh frames 'headers' ('{index: header}') is past a bound whoever asked set; None where it is not.

    Worked out of their headers alone - nothing of a frame past its header is
    read here, or copied anywhere first - in the sentences the drawing would
    say: each frame's triangles - which the frames after it that say none
    are drawn with - against 'drawMaxTriangles'; the frames times their points
    against 'drawMaxWork'; and what is held of them against 'drawMaxMemory' -
    every frame handed over, for a drawing that holds them all (a type that
    takes frames, a glTF's targets), else the largest, read twice over as a
    frame is.
    """
    ordered = sorted(headers.items())
    largest = (None, 0)
    total = 0
    points = 0
    for index, header in ordered:
        # A frame that says no triangles is drawn with those of the frame
        # before it that said some, which is among those handed over: the
        # frame named is the one whose triangles they are.
        triangles = int(header.get("triangles") or 0)
        if triangles > limits["triangles"]:
            return "frame %d has %d triangles, more than the %d a drawing makes - %s says how many" % (
                index,
                triangles,
                limits["triangles"],
                _bound("triangles"),
            )
        sizes = pc_feed.mesh_sizes(header)
        held = sizes["end"] - sizes["points"][0]
        total += held
        if held > largest[1]:
            largest = (index, held)
        points = max(points, int(header.get("points") or 0))
    work = len(ordered) * points
    if work > limits["work"]:
        # What to ask for instead, by what is drawn - a picture reads no
        # fewer (review W4 of stage 9) - as the drawing says it
        # ('wrappers/draw_bound.mesh_work_said', which a test holds this to).
        look = "picture" if picture else "run"
        return (
            "%s would read %d frame%s of %d points%s - %d points, more than the %d a drawing reads - %s says how many: %s"
            % (
                "a picture of this run" if picture else "a drawing of this run",
                len(ordered),
                "" if len(ordered) == 1 else "s",
                points,
                "" if len(ordered) == 1 else " each",
                work,
                limits["work"],
                _bound("work"),
                MESH_WORK_ASKS[look],
            )
        )
    from . import records

    if holds_all and total > limits["memory"]:
        return "the %d frames it is handed hold %s, more than the %s a drawing may hold - %s says how much" % (
            (len(ordered),) + records.sizes_said(total, limits["memory"]) + (_bound("memory"),)
        )
    if not holds_all and 2 * largest[1] > limits["memory"]:
        return "frame %d would hold %s as it is read, more than the %s a drawing may hold - %s says how much" % (
            (largest[0],) + records.sizes_said(2 * largest[1], limits["memory"]) + (_bound("memory"),)
        )
    return None


def _refused_marked(fuser, refused, indices, takes) -> None:
    """The refused frames between the first and the last of 'indices' marked in the spool a drawing reads - for PartCAD's own drawing.

    A type a package supplies that takes frames ('takes') is handed the frames
    as 'partcad_utils.feed' says them, which has no such mark: any written as
    they landed is taken back, and it is handed the frames kept.
    """
    if takes is not None:
        for index in refused:
            fuser.spool.drop_file(pc_feed.mesh_frame_name(index))
        return
    if not refused or not indices:
        return
    low, high = min(indices), max(indices)
    fuser.mark_refused(sorted(index for index in refused if low < index < high))


def unkept_said(fuser, store) -> str:
    """Why a mesh run just made cannot be drawn: some of its frames were kept neither for the drawing nor in the cache."""
    why = [fuser.unkept] if fuser.unkept else []
    why.append("the file cache does not hold them" if store.enabled else "the file cache is off")
    return "the frames of this mesh run were not kept: %s" % "; and ".join(why)


def _afterwards(request, result, fuser, after_run=None) -> dict:
    """What a run that is over is drawn with: 'request', what 'after_run' adds, its two states and its feed's summary."""
    summary = (result.result or {}).get("feed") or {}
    found = (result.result or {}) if result.error is None else {}
    asked = dict(request)
    if after_run is not None:
        asked.update(after_run(result) or {})
    asked["states"] = {moment: found.get(moment) for moment in ("before", "after") if found.get(moment)}
    asked["feed_frames"] = int(summary.get("frames") or 0) or fuser.count
    asked["feed_rate"] = float(summary.get("rate") or pc_simulation.FEED_RATE)
    cut = pc_feeds.cut_of(summary)
    if cut is not None:
        # Wherever the run's length is said, that its bound cut it is said too.
        asked["feed_cut"] = cut
    return asked


async def _kept_as_drawn(ctx: Context, impl: Implementation, request, path, result, fuser, after_run, drawn) -> None:
    """Store a video drawn live as the answer to its request without 'live', where it is the run's video.

    That is where it passed over none of its frames ('skipped'), of a run that
    ended well and that its bound did not cut, and no body left the picture
    ('left_frame'): it then holds every frame, framed as the video drawn
    afterwards is - on where the bodies start, with room, wherever the run stays
    inside that (review H4 of the G re-check). The first 'pc qual sim render
    -t webm' after a watch - "Save to ..." - drew all of it again (55.3 s on four
    cores); now it is read back. A preview is not stored: the whole video is
    drawn when it is asked for, once (review G3 of the D re-check).
    """
    video = (drawn or {}).get("video") or {} if isinstance(drawn, dict) else {}
    if result.error is not None or not isinstance(drawn, dict) or not drawn.get("success"):
        return
    # Nor one a body left the picture of: drawn afterwards, it is framed on all
    # the run went through (review H4 of the G re-check). A renderer that does
    # not say is taken to have.
    if video.get("skipped") or video.get("left_frame", True) or drawn.get("run_error"):
        return
    summary = (result.result or {}).get("feed") or {}
    if pc_feeds.cut_of(summary) is not None or not getattr(result, "artifact_key", None):
        return
    try:
        stored = await record_render.store_async(
            ctx,
            impl,
            {"poses": fuser.spool.path},
            _afterwards(request, result, fuser, after_run),
            path,
            drawn,
            keyed={"run": result.artifact_key},
            unkeyed=("poses",),
        )
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("The video drawn live could not be stored: %s" % e)
        return
    if stored:
        pc_logging.debug("The video drawn live is the run's: stored as its answer")


def say_cut(where, result) -> None:
    """Say that what a run read back from the cache hands out ends where its bound cut it - where it was.

    A run cut by the frames a run keeps ('simulation.maxFrames') says so as it
    runs ('simulation.run_async'); read back from the cache it said nothing,
    and 'pc qual sim export -t csv' wrote ten frames of twenty-six without a word
    (review of stage 6, L2). Said wherever its frames are handed out - a
    trajectory, a picture, a video - once for each.
    """
    summary = ((result.result or {}) if result.error is None else {}).get("feed")
    cut = pc_feeds.cut_of(summary)
    if cut is not None:
        pc_logging.warning(
            "%s: its run was cut at t = %g s by the %d frames a run keeps ('simulation.maxFrames', "
            "PC_SIMULATION_MAX_FRAMES): what is handed out of it ends there" % (where, cut["time"], cut["frames"])
        )


def fed(result) -> bool:
    """Whether a run was made by a plugin that writes its poses, or a mesh: its answer says what its feed handed over."""
    return bool(((getattr(result, "result", None) or {}).get("feed") or {}).get("kind") in pc_feed.KINDS)


async def pictures_async(ctx: Context, result, directory: str, video: bool = True) -> dict:
    """The pictures a run that fed is shown with - before, after - and its recording, drawn by PartCAD: '{moment: path}'.

    What the IDE's Multibody tab opens on, which a plugin that writes its poses
    no longer draws (4.3: "the pictures the Multibody tab opens on ... are
    outputs: rendered ... and cached as renders"). From where the run's pictures
    were asked to be taken ('result.snapshot') and at their size, the recording
    at the size 'simulation.videoResolution' says; read from the record's two
    states and the frames the cache holds, never by running it again: a
    recording whose frames are gone is left out, and said. Without the credit
    line: they are shown inside PartCAD, not handed out as files.
    """
    shape, kind, declaration = result.subject, result.kind, result.declaration
    plugin = result.plugin
    snapshot = result.snapshot or {}
    if shape is None or plugin is None:
        return {}
    scene = pc_simulation.scene_of(ctx, shape, kind, declaration)
    wrapped = await scene.get_wrapped(ctx)
    view = {key: snapshot[key] for key in ("viewport_origin", "viewport_up") if snapshot.get(key)}
    found = {}
    fed_kind = (((result.result or {}).get("feed") or {}).get("kind")) or pc_feed.POSES
    with pc_feeds.Spool(ctx, "show-%s" % declaration.name, kind=fed_kind) as spool:
        fuser = Fuser(spool)
        asks = [("before", "png", {"at": "before"}), ("after", "png", {"at": "after"})]
        recording = pc_simulation.video_request(ctx, snapshot) if video and snapshot else None
        if recording:
            asks.append(("video", "webm", {}))
        for moment, fmt, asked in asks:
            impl = record_render.getopts(
                ctx,
                record_render.SIMULATE,
                fmt,
                shape,
                declaration.config,
                impl_project=plugin.project,
                impl_name=plugin.format_name,
            )
            size = recording if moment == "video" else snapshot
            assert size is not None
            request = dict(asked, credit=False, **view)
            if size.get("width") and size.get("height"):
                request["size"] = "%dx%d" % (int(size["width"]), int(size["height"]))
            path = os.path.join(directory, "%s.%s" % (moment, impl.extension(fmt)))
            try:
                drawn = await _draw_afterwards(
                    ctx,
                    scene,
                    wrapped,
                    impl,
                    request,
                    path,
                    result,
                    fuser,
                    who="%s: the simulation '%s'" % (result.object_name, declaration.name),
                )
            except Exception as e:  # pylint: disable=broad-except
                if moment != "video":
                    raise
                # A recording this machine cannot encode - no GStreamer and no
                # FFmpeg - is left out, and said, as one whose frames are gone
                # is: the pictures drawn before it are the tab's all the same,
                # and were thrown away with it.
                pc_logging.warning(
                    "%s: the simulation '%s' is shown without its recording, which could not be drawn: %s"
                    % (result.object_name, declaration.name, e)
                )
                continue
            if drawn is _MISSED:
                pc_logging.warning(
                    "%s: the simulation '%s': the cache no longer holds the frames of its run, so it is shown "
                    "without its recording" % (result.object_name, declaration.name)
                )
                continue
            found[moment] = path
    return found


async def _stand_down(holder) -> None:
    """Put away a renderer started beside a run that handed over no frame: it ends at the run's end, unread."""
    task = holder.get("task")
    try:
        if task is not None:
            await asyncio.wait_for(asyncio.shield(task), CLOSE_SECONDS)
    except asyncio.TimeoutError:
        assert task is not None
        task.cancel()
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("The video drawn beside a run that handed over no frame: %s" % e)
    try:
        await _hand_on_the_rest(holder)
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("The video drawn beside a run that handed over no frame: %s" % e)
    sender = holder.pop("sender", None)
    if sender is not None and not sender.done():
        sender.cancel()
    for key in ("task", "tail", "done", "fuser", "handed"):
        holder.pop(key, None)


def _ready_path(path) -> str:
    """Where a renderer drawing beside a run says it is ready ('render_run.READY_KEY'): beside the file it draws."""
    return os.path.join(os.path.dirname(os.path.abspath(path)), ".%s.ready" % os.path.basename(path))


async def _until_ready(holder) -> None:
    """Wait until the renderer drawing beside a run says it is ready - or has ended, or 'READY_SECONDS' have gone by.

    Ready is its sandbox made and its scene loaded, waiting for the first frame.
    In a sandbox this machine shares no files with it says so where nobody here
    reads it, and the run is started at once.
    """
    ready = holder.get("ready")
    if not ready:
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + READY_SECONDS
    while not os.path.exists(ready):
        task = holder.get("task")
        if task is None or task.done():
            return
        if loop.time() > deadline:
            pc_logging.debug("The video drawn beside the run did not say it was ready: the run is started")
            return
        await asyncio.sleep(READY_POLL_SECONDS)
    _forget_ready(holder)


def _forget_ready(holder) -> None:
    ready = holder.pop("ready", None)
    if ready:
        try:
            os.remove(ready)
        except OSError:
            pass


async def _finish_live(holder):
    """The video drawn beside the run, once it has drawn the last frame - with what it grew by handed on to the end."""
    try:
        return await holder["task"]
    finally:
        await _hand_on_the_rest(holder)


def _skipped(task) -> int:
    """How many frames the renderer's task passed over to keep up with the run, where it ended with a video; else 0."""
    if task is None or not task.done() or task.cancelled() or task.exception() is not None:
        return 0
    drawn = task.result()
    video = drawn.get("video") if isinstance(drawn, dict) else None
    skipped = video.get("skipped") if isinstance(video, dict) else None
    return skipped if isinstance(skipped, int) and not isinstance(skipped, bool) and skipped > 0 else 0


async def _hand_on_the_rest(holder) -> None:
    """Once the renderer is over: what the video grew by to its end and what was rewritten in it, then the end - told last.

    Once, whichever way the render ends: when the client is told the feed is
    over, the copy it grew is the file the renderer closed, byte for byte, and
    as large as the end says ('video_size').
    """
    if holder.get("handed"):
        return
    holder["handed"] = True
    size = None
    if "done" in holder:
        holder["done"].set()
        try:
            size = await holder["tail"]
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("The video could not be handed on to its end: %s" % e)
    fuser = holder.get("fuser")
    if fuser is not None:
        said = {"video_size": size} if size is not None else {}
        skipped = _skipped(holder.get("task"))
        if skipped:
            # A preview: how many of its frames the watch passed over to keep up.
            said["skipped"] = skipped
        fuser.tell_end(**said)
