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
import json
import math
import os
import typing

from partcad_utils import feed as pc_feed

from . import feeds as pc_feeds
from . import logging as pc_logging
from . import record_render
from . import simulation as pc_simulation

# The marker written into the directory of frames once the run is over: what the
# renderer stops waiting at. Its twin is 'run_poses.END' in '//builtin/render'.
END = "end.json"

# How often a video drawn live is looked at for what it grew by, in seconds.
VIDEO_POLL_SECONDS = 0.25

# How long a frame that landed is held before it is sent to a renderer in a
# sandbox that is sent its files, in seconds, and how long between two asks
# while that renderer has not started yet: a batch is one request.
SEND_SECONDS = 0.25

# The most one sending carries, in bytes: what is left goes in the next one.
# Below what the container takes at once ('container_service.COLLECT_MAX_BYTES').
SEND_MAX_BYTES = 8 << 20

# How long a video drawn live is given to close once its run was stopped from
# outside, in seconds: what is left to draw of the frames that landed, and the
# encoder's end.
CLOSE_SECONDS = 120.0


class Fuser(pc_feeds.Listener):
    """Where a run's frames are put for whatever draws them, as they land: a spool written here and read by the renderer.

    'on_first' is called once, when the first frame lands - the run is being
    made, not read back - which is what starts a renderer drawing beside it.
    'events' is told of each frame, as the client that asked for the live feed
    is ('partcad_utils.feed.event'); None tells nobody.
    """

    def __init__(self, spool, on_first=None, events=None):
        self.spool = spool
        self.on_first = on_first
        self.events = events
        # Where what lands is put instead of the spool, once set: a renderer
        # that was sent the spool as it stood is sent the rest ('Sender').
        self.sink = None
        self.count = 0
        self.manifest = None
        self.started = False
        self.ended = False
        self.error = None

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
        """'[(index, frame)]', each written into the spool under its number."""
        for index, frame in frames:
            self._put(pc_feed.frame_name(index), pc_feed.encode(frame))
            self.count = max(self.count, index + 1)

    def frames(self, manifest, frames) -> None:
        if manifest is not None and self.manifest is None:
            self.put_manifest(manifest)
            self._tell(pc_feed.START_EVENT, manifest=manifest)
        self.put_frames(frames)
        for index, frame in frames:
            said = {"index": index, "time": frame.get("time"), "bodies": frame.get("bodies")}
            if frame.get("joints"):
                said["joints"] = frame["joints"]
            self._tell(pc_feed.FRAME_EVENT, **said)
        if frames and not self.started:
            self.started = True
            if self.on_first is not None:
                self.on_first()

    def end(self, error=None) -> None:
        if self.ended:
            return
        self.ended = True
        self.error = error
        self._put(END, json.dumps({"error": error, "frames": self.count}).encode("utf-8"))
        if self.started:
            # A client is told of the end of a feed it was told the start of:
            # a run read back from the cache hands over nothing, live.
            self._tell(pc_feed.END_EVENT, frames=self.count, error=error)


def _needs_frames(impl, request) -> bool:
    """Whether a render reads frames: a video, a 3D one, or a picture at a time - not the sheet, nor 'before' or 'after'."""
    if str(impl.parameters.get("output_format") or "").lower() in ("video", "glb"):
        return True
    at = request.get("at")
    return at is not None and at not in ("before", "after")


# The renderer's own edge: a time within this of a frame's start is in it
# ('render_run._EDGE', with which 'wanted' agrees).
_EDGE = 1e-6


def wanted(request, count: int, rate: float):
    """The numbers of the frames a look at a run draws, out of its 'count' at 'rate' - what is read and staged for it.

    The one frame shown at '--at'; the frames a stretch from '--from' to '--to'
    touches; every one where neither is said. Worked out as the renderer works
    them out ('render_run.frame_index', 'frame_range'); a time it would refuse
    leaves every frame to it, which refuses it with its own words.
    """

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


def is_video(impl) -> bool:
    return str(impl.parameters.get("output_format") or "").lower() == "video"


async def _tail(path, on_video, done: asyncio.Event) -> None:
    """Hand 'on_video' each piece 'path' grows by, '(offset, bytes)', until 'done' is set - and once more after."""
    offset = 0

    def grown():
        nonlocal offset
        try:
            with open(path, "rb") as f:
                f.seek(offset)
                while True:
                    data = f.read(pc_feed.MAX_VIDEO_CHUNK)
                    if not data:
                        return
                    on_video(offset, data)
                    offset += len(data)
        except FileNotFoundError:
            return

    while not done.is_set():
        grown()
        try:
            await asyncio.wait_for(done.wait(), VIDEO_POLL_SECONDS)
        except asyncio.TimeoutError:
            pass


async def _tail_remote(runtime, path, on_video, done: asyncio.Event) -> None:
    """'_tail' of a video written in a sandbox that is sent its files: read out of there by offset, and here once it is back.

    Asked of the container while the render runs ('tail_async'); nothing there
    yet, or no command writing it, is nothing yet. Once 'done' is set the file
    has come back whole with the render's answer, and what it holds past what
    was handed on is read here.
    """
    offset = 0
    while not done.is_set():
        try:
            found = await runtime.tail_async(path, offset)
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("The video could not be read from the sandbox as it grows: %s" % e)
            found = None
        data = found[0] if found else b""
        for start in range(0, len(data), pc_feed.MAX_VIDEO_CHUNK):
            on_video(offset, data[start : start + pc_feed.MAX_VIDEO_CHUNK])
            offset += len(data[start : start + pc_feed.MAX_VIDEO_CHUNK])
        if data and found[1] > offset:
            # More than one answer carries: asked for again at once.
            continue
        try:
            await asyncio.wait_for(done.wait(), VIDEO_POLL_SECONDS)
        except asyncio.TimeoutError:
            pass
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            while True:
                data = f.read(pc_feed.MAX_VIDEO_CHUNK)
                if not data:
                    return
                on_video(offset, data)
                offset += len(data)
    except FileNotFoundError:
        return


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
    ctx,
    shape,
    kind: str,
    declaration,
    impl,
    request: dict,
    path: str,
    plugin: typing.Optional[str] = None,
    impl_params: typing.Optional[dict] = None,
    events: typing.Optional[typing.Callable[[dict], None]] = None,
    on_video: typing.Optional[typing.Callable[[int, bytes], None]] = None,
    after_run: typing.Optional[typing.Callable[[object], dict]] = None,
):
    """Make (or read back) one simulation's run and draw it with 'impl' into 'path': '(run result, render result)'.

    'request' is the render's, as 'record_render.render_async' takes it, without
    what this adds: the frames, the states and the scene. 'events' is told of the
    feed as it lands, and 'on_video' of what a video drawn live grows by;
    'after_run', handed the run's result, answers what the request is drawn
    with besides once the run is known - the sheet's text. The
    render result is None where nothing could be drawn - the run failed before
    it handed over a frame - and a video drawn live of a run that failed is
    what ran: its result says so ('run_error').
    """
    scene = pc_simulation.scene_of(ctx, shape, kind, declaration)
    wrapped = await scene.get_wrapped(ctx)
    live = is_video(impl) and record_render.fuses_live(ctx, impl)
    # The sandbox the renderer is sent its files in, where it is: what lands
    # after it started is sent there, and the video read out of there.
    remote = record_render.exchanging(ctx, impl) if live else None
    holder = {}

    async def make(fresh):
        spool = pc_feeds.Spool(ctx, "draw-%s" % declaration.name)
        holder.setdefault("spools", []).append(spool)

        def start():
            # The run is being made: its video is drawn beside it, from the
            # frames as they land, into the file asked for.
            asked = dict(request, poses_live=True, feed_rate=pc_simulation.FEED_RATE)
            if remote is not None:
                # Sent the spool as it stands, which is then written no more
                # here: what lands after is sent into the sandbox.
                sender = Sender(remote, spool.path)
                fuser.sink = sender.put
            holder["task"] = asyncio.ensure_future(
                record_render.render_async(
                    ctx, scene, impl, {"poses": spool.path}, asked, path, wrapped=wrapped, cache=False
                )
            )
            if remote is not None:
                holder["sender"] = asyncio.ensure_future(sender.run_async(holder["task"]))
            if on_video is not None:
                holder["done"] = asyncio.Event()
                tail = (
                    _tail_remote(remote, os.path.abspath(path), on_video, holder["done"])
                    if remote is not None
                    else _tail(path, on_video, holder["done"])
                )
                holder["tail"] = asyncio.ensure_future(tail)

        fuser = Fuser(spool, on_first=start if live else None, events=events)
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
        if "task" in holder:
            return result, await _finish_live(holder)
        if result.error is not None and not fuser.count:
            return result, None
        drawn = await _draw_afterwards(ctx, scene, wrapped, impl, request, path, result, fuser, after_run)
        if drawn is _MISSED:
            pc_logging.info(
                "%s:%s: the simulation '%s': the cache no longer holds the frames of its run; running it again"
                % (shape.project_name, shape.name, declaration.name)
            )
            result, fuser, spool = await make(True)
            if "task" in holder:
                return result, await _finish_live(holder)
            if result.error is not None and not fuser.count:
                return result, None
            drawn = await _draw_afterwards(ctx, scene, wrapped, impl, request, path, result, fuser, after_run)
        return result, (None if drawn is _MISSED else drawn)
    finally:
        task = holder.get("task")
        if task is not None and not task.done():
            # Stopped from outside while the run went on: its end is written
            # ('feeds.Run.finish'), and the renderer is given the time to close
            # the video of what ran - which is the video somebody most wants.
            try:
                await asyncio.wait_for(asyncio.shield(task), CLOSE_SECONDS)
            except BaseException:  # pylint: disable=broad-except
                task.cancel()
        if "done" in holder:
            holder["done"].set()
        sender = holder.get("sender")
        if sender is not None and not sender.done():
            sender.cancel()
        for spool in holder.get("spools", []):
            spool.close()


# What drawing afterwards answers where the cache no longer holds a frame of the run.
_MISSED = object()


async def _draw_afterwards(ctx, scene, wrapped, impl, request, path, result, fuser, after_run=None):
    """Draw a run that is over with 'impl' into 'path', its frames read back from the cache where none landed: its result.

    '_MISSED' where a frame it needs is one the cache no longer holds - a miss,
    as any other, which the caller answers by running it again, or not.
    """
    summary = (result.result or {}).get("feed") or {}
    if _needs_frames(impl, request) and not fuser.count:
        # Read back from the cache: so are its frames, by number - only those
        # this look draws ('wanted'), so that one the cache no longer holds is
        # a miss only where it is drawn.
        count = int(summary.get("frames") or 0)
        rate = float(summary.get("rate") or pc_simulation.FEED_RATE)
        frames = await pc_feeds.Frames(getattr(ctx, "cache_artifacts", None), result.artifact_key).read_async(
            wanted(request, count, rate)
        )
        if frames is None:
            return _MISSED
        fuser.put_frames([(frame["index"], frame) for frame in frames])
    fuser.put_manifest(summary.get("manifest"))
    found = (result.result or {}) if result.error is None else {}
    asked = dict(request)
    if after_run is not None:
        asked.update(after_run(result) or {})
    asked["states"] = {moment: found.get(moment) for moment in ("before", "after") if found.get(moment)}
    asked["feed_frames"] = int(summary.get("frames") or 0) or fuser.count
    asked["feed_rate"] = float(summary.get("rate") or pc_simulation.FEED_RATE)
    return await record_render.render_async(
        ctx,
        scene,
        impl,
        {"poses": fuser.spool.path},
        asked,
        path,
        wrapped=wrapped,
        keyed={"run": result.artifact_key},
    )


def fed(result) -> bool:
    """Whether a run was made by a plugin that writes its poses: its answer says what its feed handed over."""
    return bool(((getattr(result, "result", None) or {}).get("feed") or {}).get("kind") == pc_feed.POSES)


async def pictures_async(ctx, result, directory: str, video: bool = True) -> dict:
    """The pictures a run that fed is shown with - before, after - and its recording, drawn by PartCAD: '{moment: path}'.

    What the IDE's Simulation tab opens on, which a plugin that writes its poses
    no longer draws (4.3: "the pictures the Simulation tab opens on ... are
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
    with pc_feeds.Spool(ctx, "show-%s" % declaration.name) as spool:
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
            request = dict(asked, credit=False, **view)
            if size.get("width") and size.get("height"):
                request["size"] = "%dx%d" % (int(size["width"]), int(size["height"]))
            path = os.path.join(directory, "%s.%s" % (moment, impl.extension(fmt)))
            drawn = await _draw_afterwards(ctx, scene, wrapped, impl, request, path, result, fuser)
            if drawn is _MISSED:
                pc_logging.warning(
                    "%s: the simulation '%s': the cache no longer holds the frames of its run, so it is shown "
                    "without its recording" % (result.object_name, declaration.name)
                )
                continue
            found[moment] = path
    return found


async def _finish_live(holder):
    """The video drawn beside the run, once it has drawn the last frame - with what it grew by handed on to the end."""
    try:
        return await holder["task"]
    finally:
        if "done" in holder:
            holder["done"].set()
            await holder["tail"]
