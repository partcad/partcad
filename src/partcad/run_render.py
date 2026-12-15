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
run that fails, times out or is stopped halfway leaves a video of what ran. Only
where the renderer shares this machine's files ('record_render.fuses_live');
elsewhere it is drawn once the run is over, from the same frames.

A client that asked for the live feed is told of each frame on the request's
notification stream ('events', as 'partcad_utils.feed' says them), and an
older one passes the events over.
"""

from __future__ import annotations

import asyncio
import json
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

    def put_manifest(self, manifest) -> None:
        if manifest is None or self.manifest is not None:
            return
        self.manifest = manifest
        self.spool.put(pc_feed.MANIFEST, pc_feed.encode(manifest), atomic=True)

    def put_frames(self, frames) -> None:
        """'[(index, frame)]', each written into the spool under its number."""
        for index, frame in frames:
            self.spool.put(pc_feed.frame_name(index), pc_feed.encode(frame), atomic=True)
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
        self.spool.put(END, json.dumps({"error": error, "frames": self.count}).encode("utf-8"), atomic=True)
        self._tell(pc_feed.END_EVENT, frames=self.count, error=error)


def _needs_frames(impl, request) -> bool:
    """Whether a render reads frames: a video, or a picture at a time - not the sheet, and not 'before' or 'after'."""
    if str(impl.parameters.get("output_format") or "").lower() == "video":
        return True
    at = request.get("at")
    return at is not None and at not in ("before", "after")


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
):
    """Make (or read back) one simulation's run and draw it with 'impl' into 'path': '(run result, render result)'.

    'request' is the render's, as 'record_render.render_async' takes it, without
    what this adds: the frames, the states and the scene. 'events' is told of the
    feed as it lands, and 'on_video' of what a video drawn live grows by. The
    render result is None where nothing could be drawn - the run failed before
    it handed over a frame - and a video drawn live of a run that failed is
    what ran: its result says so ('run_error').
    """
    scene = pc_simulation.scene_of(ctx, shape, kind, declaration)
    wrapped = await scene.get_wrapped(ctx)
    live = is_video(impl) and record_render.fuses_live(ctx, impl)
    holder = {}

    async def make(fresh):
        spool = pc_feeds.Spool(ctx, "draw-%s" % declaration.name)
        holder.setdefault("spools", []).append(spool)

        def start():
            # The run is being made: its video is drawn beside it, from the
            # frames as they land, into the file asked for.
            asked = dict(request, poses_live=True, feed_rate=pc_simulation.FEED_RATE)
            holder["task"] = asyncio.ensure_future(
                record_render.render_async(
                    ctx, scene, impl, {"poses": spool.path}, asked, path, wrapped=wrapped, cache=False
                )
            )
            if on_video is not None:
                holder["done"] = asyncio.Event()
                holder["tail"] = asyncio.ensure_future(_tail(path, on_video, holder["done"]))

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
        summary = (result.result or {}).get("feed") or {}
        if _needs_frames(impl, request) and not fuser.count:
            # Read back from the cache: so are its frames, by number.
            count = int(summary.get("frames") or 0)
            frames = await pc_feeds.Frames(getattr(ctx, "cache_artifacts", None), result.artifact_key).read_async(
                range(count)
            )
            if frames is None:
                pc_logging.info(
                    "%s:%s: the simulation '%s': the cache no longer holds the frames of its run; running it again"
                    % (shape.project_name, shape.name, declaration.name)
                )
                result, fuser, spool = await make(True)
                if "task" in holder:
                    return result, await _finish_live(holder)
                if result.error is not None and not fuser.count:
                    return result, None
                summary = (result.result or {}).get("feed") or {}
            else:
                fuser.put_frames([(frame["index"], frame) for frame in frames])
        fuser.put_manifest(summary.get("manifest"))
        found = (result.result or {}) if result.error is None else {}
        asked = dict(request)
        asked["states"] = {moment: found.get(moment) for moment in ("before", "after") if found.get(moment)}
        asked["feed_frames"] = fuser.count or int(summary.get("frames") or 0)
        asked["feed_rate"] = float(summary.get("rate") or pc_simulation.FEED_RATE)
        drawn = await record_render.render_async(
            ctx,
            scene,
            impl,
            {"poses": spool.path},
            asked,
            path,
            wrapped=wrapped,
            keyed={"run": result.artifact_key},
        )
        return result, drawn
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
        for spool in holder.get("spools", []):
            spool.close()


async def _finish_live(holder):
    """The video drawn beside the run, once it has drawn the last frame - with what it grew by handed on to the end."""
    try:
        return await holder["task"]
    finally:
        if "done" in holder:
            holder["done"].set()
            await holder["tail"]
