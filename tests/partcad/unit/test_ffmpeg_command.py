#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What FFmpeg is asked to write ('video_encode.FFmpegPipeline.argv'), container by container and codec by codec.

The FFmpeg backend writes a video where GStreamer is missing, and the tests
that encode with it skip on a machine with no FFmpeg - every CI runner. What
it is asked to do is decided here, though, and not by FFmpeg: the encoder and
pixel format of each codec, how a quality becomes a constant-quality level or
a bitrate, the preset, the key frame interval, the tags, and what a video
written live adds so that a client holding part of it can play that part (one
frame read ahead, no frames held back, a cluster closed every frame, written
as a stream). So each command is held to what it was when a video it wrote
was checked by eye and by PartCAD's decoder - with a stand-in for FFmpeg's
path, which the command names first and which nothing here runs.
"""

import os
import sys

import pytest

from partcad import output

RENDER = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
if RENDER not in sys.path:
    sys.path.append(RENDER)

import video_encode  # noqa: E402

READ = ["-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "320x240"]


@pytest.fixture
def ffmpeg(tmp_path, monkeypatch):
    """A file at FFmpeg's place, where 'PC_FFMPEG' says: what the command names first."""
    fake = tmp_path / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    fake.write_text("#!/bin/sh\nexit 0\n")
    fake.chmod(0o755)
    monkeypatch.setenv(video_encode.FFMPEG_VAR, str(fake))
    return str(fake)


def _argv(container, codec=None, **said):
    return video_encode.FFmpegPipeline("/out/v." + container, container, 320, 240, 25, video_codec=codec, **said).argv()


@pytest.mark.parametrize(
    "container, codec, said, asked",
    [
        (
            "mp4",
            None,
            {},
            "-r 25/1 -i - -an -c:v libx264 -pix_fmt yuv420p -g 50 -preset medium -crf 18 -profile:v high "
            "-movflags +faststart -f mp4",
        ),
        (
            "webm",
            "vp9",
            {"live": True},
            "-thread_queue_size 1 -r 25/1 -i - -an -c:v libvpx-vp9 -pix_fmt yuv420p -g 50 -deadline good -cpu-used 3 "
            "-lag-in-frames 0 -row-mt 1 -crf 22 -b:v 0 -flush_packets 1 -cluster_time_limit 1 -live 1 -f webm",
        ),
        (
            "webm",
            "vp8",
            {},
            "-r 25/1 -i - -an -c:v libvpx -pix_fmt yuv420p -g 50 -deadline good -cpu-used 3 -crf 22 -b:v 576k -f webm",
        ),
        (
            "mkv",
            "vp8",
            {"live": True, "quality": 100},
            "-thread_queue_size 1 -r 25/1 -i - -an -c:v libvpx -pix_fmt yuv420p -g 50 -deadline good -cpu-used 3 "
            "-lag-in-frames 0 -crf 4 -b:v 576k -flush_packets 1 -cluster_time_limit 1 -live 1 -f matroska",
        ),
        ("ogg", None, {}, "-r 25/1 -i - -an -c:v libtheora -pix_fmt yuv420p -g 50 -q:v 6.5 -f ogg"),
        ("ogg", None, {"bitrate": 800}, "-r 25/1 -i - -an -c:v libtheora -pix_fmt yuv420p -g 50 -b:v 800k -f ogg"),
        ("avi", "mjpeg", {}, "-r 25/1 -i - -an -c:v mjpeg -pix_fmt yuvj420p -g 50 -q:v 12 -f avi"),
        ("asf", None, {}, "-r 25/1 -i - -an -c:v wmv2 -pix_fmt yuv420p -g 50 -b:v 265k -f asf"),
        (
            "mov",
            "h265",
            {"bitrate": 2000, "tags": {"title": "Run"}, "threads": 2},
            "-r 25/1 -i - -an -c:v libx265 -pix_fmt yuv420p -g 50 -threads 2 -preset medium -b:v 2000k "
            "-metadata title=Run -movflags +faststart -f mov",
        ),
    ],
    ids=[
        "mp4: H.264 at constant quality, fast start",
        "webm live: VP9, nothing held back, a stream",
        "webm: VP8 under a ceiling",
        "mkv live: VP8 at its best",
        "ogg: Theora by quality",
        "ogg: Theora by bitrate",
        "avi: Motion JPEG",
        "asf: WMV by an estimated bitrate",
        "mov: H.265 by bitrate, tagged, two threads",
    ],
)
def test_what_ffmpeg_is_asked_to_write(ffmpeg, container, codec, said, asked):
    argv = _argv(container, codec, **said)
    assert argv[0] == ffmpeg
    assert argv[1 : len(READ) + 1] == READ
    assert " ".join(argv[len(READ) + 1 :]) == asked + " /out/v." + container


def test_a_container_s_codec_is_held_to_what_it_carries(ffmpeg):
    with pytest.raises(ValueError, match="A 'mp4' file carries the video codecs h264, h265, not 'mpeg4'"):
        _argv("mp4", "mpeg4")


def test_without_ffmpeg_the_command_says_how_to_get_one(tmp_path, monkeypatch):
    monkeypatch.setenv(video_encode.FFMPEG_VAR, str(tmp_path / "nowhere"))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setitem(sys.modules, "imageio_ffmpeg", None)
    with pytest.raises(video_encode.GStreamerError, match="imageio-ffmpeg"):
        _argv("webm", "vp8")
