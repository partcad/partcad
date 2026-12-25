#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Turning frames into a video file, with GStreamer - or FFmpeg, where GStreamer is missing.

'render_video.py' draws the frames; everything after that - the codec, the
container, the text over the picture, the logo in its corner, the music under it,
and appending to a video that is already there - is GStreamer's, run as
'gst-launch-1.0' with the frames on its standard input. This module only builds
the pipelines, runs them, and reads back what a finished file says about itself.

GStreamer is not a Python package, so pip cannot put it in a sandbox. It is
found where the sandbox runs ('find_tool'): on the PATH, where a GStreamer
installer puts it on each operating system, or wherever 'PC_GSTREAMER' says.
Where Docker runs PartCAD's sandboxes, the video file types run in PartCAD's
GStreamer image, which carries it (see 'dockerImage' in '//builtin/render').

Which elements this machine's GStreamer has is asked of it ('has_element'), and
each codec names the encoders that can write it in order of preference, so that
a GStreamer without x264 (a build that leaves out the GPL plugins) still writes
H.264 with OpenH264.

A machine with no GStreamer - and no Docker to run PartCAD's image in - encodes
with FFmpeg instead ('backend'): the 'ffmpeg' of the 'imageio-ffmpeg' wheel,
which a sandbox installs with pip, or one 'PC_FFMPEG' names or the PATH holds.
It is handed the same frames with the same options and writes the same
containers ('FFmpegPipeline'); what it does not do is what GStreamer adds on
the way - text over the picture, a logo, filters and a soundtrack - which a
video asking for any of them is refused, by name, without GStreamer.
'PC_VIDEO_ENCODER' ('gstreamer' or 'ffmpeg') picks one where both are there.

Nothing here imports anything but the standard library, and numpy where frames
and samples are handled: it is tested without the CAD stack, and 'pc
healthcheck' asks it where GStreamer is from a PartCAD that has no numpy. Nor
from one that has all of the standard library: a frozen bundle carries only
the modules its own code imports, and this file is data to it, so what only the
sandbox side needs ('wave') is imported where it is used.
"""

import functools
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time

LAUNCH = "gst-launch-1.0"
INSPECT = "gst-inspect-1.0"
DISCOVERER = "gst-discoverer-1.0"

# Where to look for GStreamer before giving up: a path to 'gst-launch-1.0' or to
# the directory holding it. For a machine with GStreamer somewhere none of the
# places below are.
ENV_VAR = "PC_GSTREAMER"

# Which of the two encoders to use where both are there: 'gstreamer' or 'ffmpeg'.
# Unset, GStreamer where it is found and FFmpeg where it is not ('backend').
ENCODER_VAR = "PC_VIDEO_ENCODER"
BACKENDS = ("gstreamer", "ffmpeg")

# Where to find FFmpeg before the 'imageio-ffmpeg' wheel and the PATH: a path to
# 'ffmpeg' or to the directory holding it.
FFMPEG_VAR = "PC_FFMPEG"

# Where the official installers put the tools, for a GStreamer that is installed
# but not on the PATH - which on macOS and Windows is the usual case.
KNOWN_DIRECTORIES = (
    "/Library/Frameworks/GStreamer.framework/Commands",
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "C:\\gstreamer\\1.0\\msvc_x86_64\\bin",
    "C:\\Program Files\\gstreamer\\1.0\\msvc_x86_64\\bin",
)
# And the variables those installers set on Windows.
ROOT_VARIABLES = ("GSTREAMER_1_0_ROOT_MSVC_X86_64", "GSTREAMER_1_0_ROOT_X86_64", "GSTREAMER_1_0_ROOT_MINGW_X86_64")

# What a video says about where its turn stopped, so that a video appended to it
# starts from there. A tag of the container: the comment, in most of them. See
# 'state_text'.
STATE_MARKER = "partcad-video/1"

# The same, in an Ogg file, as Vorbis comments: the key-value pairs every Ogg
# codec carries in a header of its own (see 'write_comments'). One pair per
# value, rather than 'STATE_MARKER''s sentence in a COMMENT, because that is
# what the format is made of: a reader of the file sees PARTCAD_ANGLES and its
# value, as it sees TITLE and its. PARTCAD_VIDEO is the version of what the
# others mean, as 'STATE_MARKER''s '/1' is.
COMMENT_VERSION = "PARTCAD_VIDEO"
COMMENT_ANGLES = "PARTCAD_ANGLES"
COMMENT_FRAMES = "PARTCAD_FRAMES"
COMMENT_FPS = "PARTCAD_FPS"
COMMENT_TITLE = "TITLE"

# The audio every file is mixed in: what a soundtrack is decoded to, cut, faded
# and written as WAV in, before the encoder of the container's choice takes it.
AUDIO_RATE = 48000
AUDIO_CHANNELS = 2

# The longest a cluster of a Matroska or WebM file written live is left open,
# in milliseconds. FFmpeg writes a cluster only once it is closed (five seconds
# by default), and a client reading the file as it grows can decode it only as
# far as the clusters it has. A cluster is closed once it holds this much: the
# frame that would take it past starts the next one - so every frame is a
# cluster of its own, written as it is encoded, and what a client holds of a
# video drawn as a run lands is behind what was drawn by a frame's encoding, not
# by a cluster's half second (review H5 of the G re-check).
LIVE_CLUSTER_MS = 1

# The containers PartCAD writes, by the name a file type's 'container' gives:
#
#   'muxer'      the GStreamer element that writes it, and its properties;
#   'video'      the codecs it carries, the default first;
#   'audio'      likewise for the soundtrack;
#   'state_tag'  the tag where where a turn stopped is kept. Each muxer keeps
#                some tags and drops the rest without a word, so this is the
#                one this muxer was found to keep: the comment everywhere it is
#                kept, and the album for ASF, which drops the comment. None for
#                Ogg, which keeps none of them -
#   'comments'   - and keeps its state as Vorbis comments instead, written
#                into the video's comment header once the file is (see
#                'write_comments'). GStreamer's Theora encoder writes no tags,
#                and the Vorbis and Opus ones only into a soundtrack's header,
#                which a video need not have.
#   'faststart'  whether the index goes at the front, so that a browser or a
#                social network can start playing before it has the whole file.
#
# ASF - WMV - carries no soundtrack here. GStreamer's own ASF muxer drops video
# frames once it interleaves audio with them - a few in thirty, and a different
# few with every packet size tried - and libav's writes timestamps that make a
# second of video two thousand hours long. Without audio the first is sound.
CONTAINERS = {
    "mp4": {"muxer": "mp4mux", "video": ("h264", "h265"), "audio": ("aac", "mp3"), "state_tag": "comment", "faststart": True},
    "mov": {"muxer": "qtmux", "video": ("h264", "h265", "mjpeg"), "audio": ("aac", "mp3"), "state_tag": "comment", "faststart": True},
    "mkv": {"muxer": "matroskamux", "video": ("h264", "h265", "vp9", "vp8", "theora"), "audio": ("aac", "opus", "vorbis", "mp3"), "state_tag": "comment"},
    "webm": {"muxer": "webmmux", "video": ("vp9", "vp8"), "audio": ("opus", "vorbis"), "state_tag": "comment"},
    "avi": {"muxer": "avimux", "video": ("h264", "mjpeg", "mpeg4"), "audio": ("mp3",), "state_tag": "comment"},
    "asf": {"muxer": "asfmux", "video": ("wmv2",), "audio": (), "state_tag": "album"},
    "ogg": {"muxer": "oggmux", "video": ("theora",), "audio": ("vorbis", "opus"), "state_tag": None, "comments": True},
}  # fmt: skip

# The containers that are Matroska: what a video written live in is written as a stream ('matroska_finish').
MATROSKA_CONTAINERS = ("mkv", "webm")

# The codecs, by name: the encoders that write each one, best first, the parser
# that has to follow the encoder for the muxer to accept what it writes, and the
# caps between them.
VIDEO_CODECS = {
    "h264": {"encoders": ("x264enc", "openh264enc"), "parse": "h264parse", "caps": "video/x-h264,profile=high"},
    "h265": {"encoders": ("x265enc",), "parse": "h265parse", "caps": None},
    "vp9": {"encoders": ("vp9enc",), "parse": None, "caps": None},
    "vp8": {"encoders": ("vp8enc",), "parse": None, "caps": None},
    "theora": {"encoders": ("theoraenc",), "parse": None, "caps": None},
    "wmv2": {"encoders": ("avenc_wmv2",), "parse": None, "caps": None},
    "mjpeg": {"encoders": ("jpegenc",), "parse": None, "caps": None},
    "mpeg4": {"encoders": ("avenc_mpeg4",), "parse": "mpeg4videoparse", "caps": None},
}
AUDIO_CODECS = {
    "aac": {"encoders": ("avenc_aac", "voaacenc", "fdkaacenc"), "parse": "aacparse"},
    "mp3": {"encoders": ("lamemp3enc",), "parse": "mpegaudioparse"},
    "opus": {"encoders": ("opusenc",), "parse": None},
    "vorbis": {"encoders": ("vorbisenc",), "parse": None},
    "wma": {"encoders": ("avenc_wmav2",), "parse": None},
}

# The trade between how long encoding takes and how small the file comes out,
# in x264's words, which are the ones most people know: each step is roughly
# twice the time of the one before it for a few percent less file. Every encoder
# is told the nearest thing it has.
PRESETS = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow")
DEFAULT_PRESET = "medium"

# How much of the picture survives the encoder, from 0 to 100. What it means to
# each encoder is in 'video_encoder'; the default is x264's CRF 18, which is
# usually taken to be visually lossless - what a video uploaded somewhere that
# encodes it again should be.
DEFAULT_QUALITY = 65

# A keyframe every this many seconds: what a player can start from, and what a
# social network cuts a preview at.
KEYFRAME_SECONDS = 2

# How long a pipeline is given to connect to the socket the frames before the new
# ones are handed to it over, at a time: it is checked for having died meanwhile.
CONNECT_TIMEOUT = 5

# How long GStreamer is given to exit once it has said it stopped on an error.
#
# 'gst-launch-1.0' prints "ERROR: ..." when an element of the pipeline fails,
# and that is final: the file is not going to be written. It prints it on the
# thread of the element that failed and asks its main loop to quit there; once
# the loop has returned, it shuts the pipeline down and exits, in milliseconds
# (25 at the most, where it was measured, under twice as many busy threads as
# there were CPUs). But an element that fails as the pipeline is being started
# - on its first buffer, such as a subtitle file 'subparse' cannot recognise -
# asks a main loop that has not started yet, and GLib's main loop forgets
# being asked to quit when it starts. 'gst-launch-1.0' then runs it for ever,
# its pipeline stopped short of playing and nothing left that would end it:
# about one such failure in two, on GStreamer 1.20 and 1.24 alike, and its
# main branch quits the same way. Whoever was writing it frames, or waiting
# for it to finish, waited for ever. So it is given this long after saying
# so - far more than one that is going to exit takes - and then stopped.
# Stopping one that was about to exit costs nothing: the write has failed
# either way, and what it was in the middle of writing is in a directory that
# goes with it ('scratch_environment').
ERROR_GRACE = 2.0

# How often the watch over a running GStreamer reads what it has said.
ERROR_POLL = 0.25


class GStreamerError(Exception):
    """GStreamer is missing, lacks what a file needs, or failed writing it."""


# The debug categories a failed write reports on, as 'GST_DEBUG' takes them.
#
# The elements of the branch a text is drawn from: 'filesrc' reads the subtitle
# file, 'subparse' works out what kind of file it is, and 'textoverlay' draws
# it. A failure in that branch reads only "streaming stopped, reason
# not-negotiated" in what GStreamer prints, which is the same few words for a
# file it could not recognise ("File too small to be a subtitles file", in the
# debug log), for caps the overlay refused, and for a 'subparse' that finished
# reading its file only as the pipeline was being shut down - the overlay's
# "video EOS" coming before the parser's second "initialising parser", which
# is what the Pytest cells on CI showed (see 'wait-text' in
# 'render_video.text_overlays'). The debug log is what tells them apart.
# Written to a file of its own (GST_DEBUG_FILE), so what GStreamer prints is
# unchanged, and read only when the write fails.
DIAGNOSTIC_DEBUG = "filesrc:5,subparse:5,basetextoverlay:4"

# How much of that log a failure carries: its last lines, as many as fit.
DIAGNOSTIC_TAIL = 3000


def escape(value):
    """'value' as the inside of a double-quoted string of a GStreamer pipeline."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def prop(name, value):
    """A property of an element, quoted: '<name>="<value>"'.

    'gst-launch-1.0' joins its arguments into one pipeline description, and a
    value with a space in it - a font, a path - is one value only when the whole
    of it is quoted.
    """
    return '%s="%s"' % (name, escape(value))


# ---------------------------------------------------------------------------
# Finding GStreamer
# ---------------------------------------------------------------------------


def find_tool(name=LAUNCH, environ=None):
    """The path of one of GStreamer's tools, or None if this machine has none.

    Looked for where 'PC_GSTREAMER' says, on the PATH, beside 'gst-launch-1.0' if
    that was found, and where the installers put it.
    """
    environ = os.environ if environ is None else environ
    candidates = []
    configured = (environ.get(ENV_VAR) or "").strip()
    if configured:
        candidates.append(configured if os.path.isdir(configured) else os.path.dirname(configured))
    for variable in ROOT_VARIABLES:
        root = (environ.get(variable) or "").strip()
        if root:
            candidates.append(os.path.join(root, "bin"))
    for directory in candidates:
        found = shutil.which(name, path=directory)
        if found:
            return found
    found = shutil.which(name, path=environ.get("PATH"))
    if found:
        return found
    for directory in KNOWN_DIRECTORIES:
        if os.path.isdir(directory):
            found = shutil.which(name, path=directory)
            if found:
                return found
    return None


MISSING = (
    "GStreamer is not installed where this video is rendered: '%s' was not found on the PATH, in '%s', or where "
    "GStreamer's installers put it. Install GStreamer with its 'good', 'bad', 'ugly' and 'libav' plugins "
    "(on Debian and Ubuntu: apt install gstreamer1.0-tools gstreamer1.0-plugins-base-apps "
    "gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly gstreamer1.0-libav "
    "gstreamer1.0-x), or render in the 'docker' or 'remote' sandbox, where the video file types run in "
    "PartCAD's GStreamer image."
)


def launcher():
    """'gst-launch-1.0', or GStreamerError saying how to get it."""
    found = find_tool(LAUNCH)
    if not found:
        raise GStreamerError(MISSING % (LAUNCH, ENV_VAR))
    return found


@functools.lru_cache(maxsize=None)
def has_element(name):
    """Whether this machine's GStreamer has the element 'name'."""
    inspect = find_tool(INSPECT)
    if not inspect:
        # Without the inspector there is no asking; assume the element is there
        # and let the pipeline say otherwise.
        return True
    try:
        return subprocess.run([inspect, "--exists", name], capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return True


def first_element(names, what):
    """The first of 'names' this GStreamer has, or GStreamerError naming 'what' needs one."""
    for name in names:
        if has_element(name):
            return name
    raise GStreamerError(
        "GStreamer here has none of %s, which %s needs: install the GStreamer plugins that provide %s"
        % (", ".join(names), what, "it" if len(names) == 1 else "one of them")
    )


# ---------------------------------------------------------------------------
# Encoders
# ---------------------------------------------------------------------------


def preset_index(preset):
    """Where 'preset' is among 'PRESETS', 0 being the fastest."""
    text = str(preset or DEFAULT_PRESET).strip().lower()
    if text not in PRESETS:
        raise ValueError("'preset' is one of %s, not %r" % (", ".join(PRESETS), preset))
    return PRESETS.index(text)


def quality_of(quality):
    """'quality' as a number from 0 to 100."""
    value = DEFAULT_QUALITY if quality is None else float(quality)
    if not 0 <= value <= 100:
        raise ValueError("'quality' is a number from 0 to 100, not %r" % (quality,))
    return value


def video_encoder(element, preset, quality, bitrate, fps, width, height, threads=0):
    """The encoder element and its properties, as pipeline tokens.

    'preset' trades time for size ('PRESETS'); 'quality' (0-100) is how much of
    the picture survives, as each encoder's own constant-quality setting -
    x264's and x265's CRF of 51 * (100 - quality) / 100, libvpx's constant
    quality level of 63 * (100 - quality) / 100, Theora's quality of 63 *
    quality / 100, JPEG's quality - or, for an encoder that has none, a bitrate
    worked out from it. 'bitrate', in kbit/s, asks for that bitrate instead.
    """
    speed = preset_index(preset)
    quality = quality_of(quality)
    keyframes = max(1, int(round(fps * KEYFRAME_SECONDS)))
    # Bits a pixel of a frame is worth, where an encoder has to be told a
    # bitrate: from a fiftieth of a bit to three tenths, rising with quality.
    estimate = int((0.02 + 0.28 * (quality / 100.0) ** 2) * width * height * fps / 1000.0)
    kbps = int(bitrate) if bitrate else estimate
    tokens = [element]
    if element in ("x264enc", "x265enc"):
        tokens.append("speed-preset=%s" % PRESETS[speed])
        tokens.append("key-int-max=%d" % keyframes)
        crf = int(round(51 * (100 - quality) / 100.0))
        if element == "x264enc":
            if bitrate:
                tokens.append("bitrate=%d" % kbps)
            else:
                # 'qual' is x264's constant-quality mode, and 'quantizer' its CRF.
                tokens += ["pass=qual", "quantizer=%d" % crf]
        else:
            tokens.append(prop("option-string", "bitrate=%d" % kbps if bitrate else "crf=%d" % crf))
    elif element in ("vp8enc", "vp9enc"):
        tokens.append("deadline=1000000")
        tokens.append("cpu-used=%d" % max(0, 8 - speed))
        tokens.append("keyframe-max-dist=%d" % keyframes)
        if threads:
            tokens.append("threads=%d" % threads)
        if element == "vp9enc":
            tokens.append("row-mt=true")
        if bitrate:
            tokens += ["end-usage=vbr", "target-bitrate=%d" % (kbps * 1000)]
        else:
            # Constrained quality: the level is what is aimed for, and the
            # bitrate only a ceiling over it - set to what the best quality is
            # worth, so that it never decides.
            ceiling = int(0.3 * width * height * fps)
            level = int(round(63 * (100 - quality) / 100.0))
            tokens += ["end-usage=cq", "cq-level=%d" % level, "target-bitrate=%d" % ceiling]
    elif element == "theoraenc":
        tokens.append("speed-level=%d" % (2 if speed <= 2 else 1 if speed <= 5 else 0))
        tokens.append("keyframe-force=%d" % keyframes)
        if bitrate:
            tokens.append("bitrate=%d" % kbps)
        else:
            tokens.append("quality=%d" % int(round(63 * quality / 100.0)))
    elif element == "openh264enc":
        tokens.append("complexity=%s" % ("low" if speed <= 2 else "medium" if speed <= 5 else "high"))
        tokens.append("bitrate=%d" % (kbps * 1000))
        tokens.append("gop-size=%d" % keyframes)
    elif element == "jpegenc":
        tokens.append("quality=%d" % int(round(quality)))
    elif element.startswith("avenc_"):
        tokens.append("bitrate=%d" % (kbps * 1000))
        tokens.append("gop-size=%d" % keyframes)
    return tokens


def audio_encoder(element, bitrate):
    """The audio encoder element and its properties, at 'bitrate' kbit/s."""
    kbps = int(bitrate)
    if element == "lamemp3enc":
        return [element, "target=bitrate", "cbr=true", "bitrate=%d" % kbps]
    if element in ("opusenc", "vorbisenc", "voaacenc", "fdkaacenc") or element.startswith("avenc_"):
        return [element, "bitrate=%d" % (kbps * 1000)]
    return [element]


def codec_for(container, codec, kind):
    """The codec a file of 'container' is written with: 'codec' if it carries it, its default if 'codec' is None."""
    carried = CONTAINERS[container][kind]
    if not carried:
        raise ValueError("A '%s' file carries no %s here" % (container, "video" if kind == "video" else "soundtrack"))
    if codec is None:
        return carried[0]
    codec = str(codec).strip().lower()
    if codec not in carried:
        raise ValueError(
            "A '%s' file carries %s %s, not '%s'"
            % (container, "the video codecs" if kind == "video" else "the audio codecs", ", ".join(carried), codec)
        )
    return codec


# ---------------------------------------------------------------------------
# What a file says about itself
# ---------------------------------------------------------------------------


def state_text(angles, frames, fps):
    """What a video keeps about where its turn stopped: the angle its next frame would be drawn at.

    The next frame's rather than the last one's, so that a video appended to this
    one starts where this one would have gone on, and no angle is shown twice.
    """
    return "%s angles=%s frames=%d fps=%s" % (
        STATE_MARKER,
        ",".join("%.6g" % angle for angle in angles),
        int(frames),
        "%.6g" % fps,
    )


_STATE = re.compile(re.escape(STATE_MARKER) + r"\s+angles=([-+0-9.eE]+),([-+0-9.eE]+),([-+0-9.eE]+)")


def parse_state(text):
    """The '(x, y, z)' angles 'state_text' wrote, found anywhere in 'text'; None if it is not there."""
    match = _STATE.search(text or "")
    if not match:
        return None
    return tuple(float(group) for group in match.groups())


def keeps_state(container):
    """Whether a file of 'container' can say where its turn stopped."""
    spec = CONTAINERS[container]
    return bool(spec["state_tag"] or spec.get("comments"))


def state_comments(angles, frames, fps):
    """What 'state_text' says, as the Vorbis comments an Ogg file keeps it in: '[(key, value)]'."""
    return [
        (COMMENT_VERSION, "1"),
        (COMMENT_ANGLES, ",".join("%.6g" % angle for angle in angles)),
        (COMMENT_FRAMES, "%d" % int(frames)),
        (COMMENT_FPS, "%.6g" % fps),
    ]


def comments_state(comments):
    """The '(x, y, z)' angles 'state_comments' wrote, out of '{KEY: value}'; None if they are not there."""
    if comments.get(COMMENT_VERSION) != "1" or COMMENT_ANGLES not in comments:
        return None
    try:
        angles = tuple(float(value) for value in comments[COMMENT_ANGLES].split(","))
    except ValueError:
        return None
    return angles if len(angles) == 3 else None


def read_state(path, text=""):
    """Where the turn of the video at 'path' stopped, or None if it does not say.

    From its Vorbis comments, for an Ogg file, and from what the discoverer
    printed of its tags ('text', see 'discover') for anything else.
    """
    with open(path, "rb") as stream:
        ogg = stream.read(4) == OGG_CAPTURE
    if ogg:
        return comments_state(read_comments(path))
    return parse_state(text)


def discover(path):
    """What GStreamer finds in the video at 'path': '{duration, video, audio, text, width, height}'.

    'duration' in seconds, whether it has a video and an audio stream, the
    whole of what the discoverer printed - the tags among it - for
    'parse_state', and the size of its frames (None where it says none). Asked
    of FFmpeg where that is the encoder ('backend'), with the same answer.

    A Matroska or WebM file's length is what its clusters hold where its header
    says none or less ('matroska_length'): a file written live states no length,
    and what a client holds of one that was cut off is as long as what came.
    """
    found = _ffmpeg_discover(path) if backend() == "ffmpeg" else _gst_discover(path)
    held = matroska_length(path)
    if held is not None and (found["duration"] is None or held > found["duration"] + 1e-3):
        found["duration"] = held
    return found


# The EBML IDs 'matroska_length' reads: the file's header, the segment and the
# elements directly in it, a cluster's timecode and blocks, and where the
# segment says its timecode scale and a track its frames' length.
_EBML = 0x1A45DFA3
_SEGMENT = 0x18538067
_SEGMENT_CHILDREN = (0x114D9B74, 0x1549A966, 0x1654AE6B, 0x1F43B675, 0x1C53BB6B, 0x1941A469, 0x1043A770, 0x1254C367)
_INFO, _TRACKS, _CLUSTER = 0x1549A966, 0x1654AE6B, 0x1F43B675
_TIMECODE_SCALE, _TRACK_ENTRY, _DEFAULT_DURATION = 0x2AD7B1, 0xAE, 0x23E383
_CLUSTER_TIMECODE, _SIMPLE_BLOCK, _BLOCK_GROUP, _BLOCK = 0xE7, 0xA3, 0xA0, 0xA1
# A track's number and its kind - 1 a video, 2 an audio track - in its entry.
_TRACK_NUMBER, _TRACK_TYPE, _VIDEO_TRACK = 0xD7, 0x83, 1
# A size every bit of which is set is "not known": a segment or a cluster written live.
_UNKNOWN = object()


# How much of a Matroska file 'matroska_length' holds at once: it reads element
# headers, never their bodies, so a piece of this size at a time, wherever the
# headers are.
_PIECE = 64 << 10
# The longest a Matroska file is taken to play, in seconds: a week. Past it - or
# under nought - what its numbers say is no length ('matroska_length').
MATROSKA_MAX_SECONDS = 7 * 24 * 3600.0
# The most elements 'matroska_length' walks before it says no length (review K9): sixty-four megabytes of two-byte
# elements took 42 s. Ten minutes at 120 frames a second is 72,000 blocks and their clusters' few elements each.
MATROSKA_MAX_ELEMENTS = 4_000_000
# An EBML unsigned integer is at most eight bytes: one said longer is no number.
_UINT_BYTES = 8


class _Pieces:
    """The bytes of a file read a piece at a time ('_PIECE'): the few at a place the parser asks for, never all."""

    def __init__(self, stream, size):
        self.stream, self.size = stream, size
        self.start, self.data = 0, b""

    def get(self, at, count):
        """Up to 'count' bytes from 'at' (fewer at the end of the file; none past it)."""
        if at < 0 or count <= 0 or at >= self.size:
            return b""
        if not (self.start <= at and at + count <= self.start + len(self.data)):
            self.stream.seek(at)
            self.data = self.stream.read(max(_PIECE, count))
            self.start = at
        offset = at - self.start
        return self.data[offset : offset + count]


def _vint(data, at, marker) -> tuple:
    """The variable-length integer at 'at': '(value, length)', its marker bit kept for an ID and dropped for a size.

    'data' is a '_Pieces' (or bytes). '(None, 0)' where there is none: a first
    byte of nought, which no integer of eight bytes or fewer starts with, or the
    end of the file inside it.
    """
    head = data.get(at, 1) if isinstance(data, _Pieces) else data[at : at + 1]
    if not head:
        return None, 0
    first = head[0]
    length = 1
    while length <= 8 and not first & (0x80 >> (length - 1)):
        length += 1
    if length > 8:
        return None, 0
    whole = data.get(at, length) if isinstance(data, _Pieces) else data[at : at + length]
    if len(whole) < length:
        return None, 0
    value = first if marker else first & (0xFF >> length)
    for byte in whole[1:]:
        value = (value << 8) | byte
    if not marker and value == (1 << (7 * length)) - 1:
        return _UNKNOWN, length
    return value, length


def _uint(data, at=0, size=None):
    """The unsigned integer of 'size' bytes at 'at' - None for one said longer than eight bytes, or cut off."""
    if size is None:
        at, size = 0, len(data)
    if size > _UINT_BYTES:
        return None
    raw = data.get(at, size) if isinstance(data, _Pieces) else data[at : at + size]
    if len(raw) < size:
        return None
    return int.from_bytes(raw, "big") if raw else 0


def matroska_length(path):
    """How long the Matroska or WebM file at 'path' plays, in seconds, by its clusters; None where it is no such file.

    The latest time a block of it is shown at, plus a frame's length - its
    track's, or the step between its blocks - read from the element headers
    alone. A file cut off part of the way through is as long as the blocks it
    holds; one written live states a size for neither its segment nor its
    clusters, which then end where the next of the segment's own elements starts.

    Read in pieces ('_PIECE'), headers only, each element once and no more than
    MATROSKA_MAX_ELEMENTS of them, so the work is bounded whatever the file
    holds and the memory is a piece whatever it says; every number in it is
    eight bytes at most ('_uint'), and the answer is None or a length from
    nought to MATROSKA_MAX_SECONDS. Of a file with a video track, the length is
    that track's - its blocks, its frame - and not an audio track's beside it
    (review K9: 2.053 s where the video was 2.023). Never raises: a file that
    says what no Matroska file does is no length.
    """
    try:
        with open(path, "rb") as f:
            return _matroska_length(_Pieces(f, os.fstat(f.fileno()).st_size))
    except OSError:
        return None


def _matroska_length(data):
    ident, length = _vint(data, 0, True)
    if ident != _EBML:
        return None
    size, width = _vint(data, length, False)
    if size is None or size is _UNKNOWN:
        return None
    at = length + width + size
    ident, length = _vint(data, at, True)
    size, width = _vint(data, at + length, False)
    if ident != _SEGMENT or size is None:
        return None
    at += length + width
    end = data.size if size is _UNKNOWN else min(data.size, at + size)
    scale = 1000000
    # Each track's number, kind and frame, read from its entry as it is passed.
    entries, entry = [], None
    # Every block's time, by track: the video track's are the length.
    shown_by_track = {}
    cluster_time, cluster_end = None, None
    walked = 0
    while at < end:
        walked += 1
        if walked > MATROSKA_MAX_ELEMENTS:
            return None
        ident, length = _vint(data, at, True)
        size, width = _vint(data, at + length, False)
        if ident is None or size is None:
            break
        body = at + length + width
        if entry is not None and at >= entry["end"]:
            entries.append(entry)
            entry = None
        if cluster_end is not None and (at >= cluster_end or ident in _SEGMENT_CHILDREN):
            cluster_time, cluster_end = None, None
        if ident == _CLUSTER:
            cluster_time = 0
            cluster_end = end if size is _UNKNOWN else body + size
            at = body
            continue
        if size is _UNKNOWN:
            break
        if ident == _TRACK_ENTRY:
            entry = {"end": body + size}
        if ident in (_INFO, _TRACKS, _TRACK_ENTRY, _BLOCK_GROUP):
            # Read into: what is wanted is inside.
            at = body
            continue
        if ident == _TIMECODE_SCALE:
            scale = _uint(data, body, size) or scale
        elif ident == _TRACK_NUMBER and entry is not None:
            entry["number"] = _uint(data, body, size)
        elif ident == _TRACK_TYPE and entry is not None:
            entry["type"] = _uint(data, body, size)
        elif ident == _DEFAULT_DURATION and entry is not None:
            entry["frame"] = _uint(data, body, size)
        elif ident == _CLUSTER_TIMECODE and cluster_end is not None:
            # A cluster whose time is no number places none of its blocks.
            cluster_time = _uint(data, body, size)
        elif ident in (_SIMPLE_BLOCK, _BLOCK) and cluster_time is not None and body + size <= data.size:
            track, track_width = _vint(data, body, False)
            relative = data.get(body + track_width, 2) if track is not None else b""
            if track is not None and track is not _UNKNOWN and len(relative) == 2:
                shown = cluster_time + int.from_bytes(relative, "big", signed=True)
                held = shown_by_track.setdefault(track, [None, None, 0])
                held[0] = shown if held[0] is None else min(held[0], shown)
                held[1] = shown if held[1] is None else max(held[1], shown)
                held[2] += 1
        at = body + size
    if entry is not None:
        entries.append(entry)
    tracks = {said["number"]: said for said in entries if said.get("number") is not None}
    # The video track's blocks where there is one, and every block where none is said.
    video = [n for n, said in tracks.items() if said.get("type") == _VIDEO_TRACK and n in shown_by_track]
    chosen = [shown_by_track[video[0]]] if video else list(shown_by_track.values())
    if video:
        frame = tracks[video[0]].get("frame")
    else:
        frame = next((said["frame"] for said in entries if said.get("frame")), None)
    first = min((held[0] for held in chosen), default=None)
    last = max((held[1] for held in chosen), default=None)
    count = sum(held[2] for held in chosen)
    if not count:
        return None
    assert first is not None and last is not None
    seconds = last * scale / 1e9
    if frame:
        step = frame / 1e9
    elif count > 1:
        step = (last - first) * scale / 1e9 / (count - 1)
    else:
        step = 0.0
    length = seconds + step
    if not 0.0 <= length <= MATROSKA_MAX_SECONDS:
        return None
    return length


# What 'matroska_finish' writes and leaves out: the segment's index of its own
# elements and its cue points, the length in the segment's information, and what
# a cluster may say of where it is (its position, the previous one's size),
# which a cluster moved no longer is - with the checksums of what is rewritten.
_SEEK_HEAD, _SEEK, _SEEK_ID, _SEEK_POSITION = 0x114D9B74, 0x4DBB, 0x53AB, 0x53AC
_CUES, _CUE_POINT, _CUE_TIME, _CUE_TRACK_POSITIONS = 0x1C53BB6B, 0xBB, 0xB3, 0xB7
_CUE_TRACK, _CUE_CLUSTER_POSITION = 0xF7, 0xF1
_DURATION, _VOID, _CRC32, _POSITION, _PREV_SIZE = 0x4489, 0xEC, 0xBF, 0xA7, 0xAB
# The segment's title, which a player shows: what a preview is written with ('matroska_finish').
_TITLE = 0x7BA9
_REFERENCE_BLOCK = 0xFB
_DROPPED_IN_CLUSTER = (_VOID, _CRC32, _POSITION, _PREV_SIZE)
# The segment's own elements copied as they are, after its information and
# tracks: tags, chapters and attachments.
_KEPT_TOP = (0x1254C367, 0x1043A770, 0x1941A469)


def _ebml_id(ident):
    return ident.to_bytes((ident.bit_length() + 7) // 8, "big")


def _ebml_size(size):
    """'size' as an EBML size eight bytes wide: wide enough for any, and one width for every element written."""
    return ((1 << 56) | size).to_bytes(8, "big")


def _ebml_uint(ident, value):
    body = value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big")
    return _ebml_id(ident) + _ebml_size(len(body)) + body


def _ebml_element(ident, body):
    return _ebml_id(ident) + _ebml_size(len(body)) + body


def matroska_finish(path, title=None) -> bool:
    """Write the Matroska or WebM file at 'path', written live, again as one that says how long it plays; whether it did.

    A file written as a stream ('streamable=true', FFmpeg's '-live 1') says no
    length and has no index: a player shows its duration as unknown until it
    has read it to its end, and seeks in it by reading. Once it is closed, it is
    written again - its header and tracks as they are, its information with a
    'Duration' ('matroska_length'), every cluster with its size, and after them
    the cue points (one at each cluster's first key frame of the video track)
    and, before everything, the index of where those are - and put in place of
    it. What is in each cluster is copied as it is, but for what says where it
    is, which it no longer is (review D12).

    Read in pieces, a cluster at a time - no more held than one cluster - and
    bounded as 'matroska_length' is. A file that is no Matroska file, or says
    what it does not do live, is left as it is: False. 'title', where given, is
    its title in place of any it had: what a preview says it is (review G3 of
    the D re-check).
    """
    try:
        with open(path, "rb") as f:
            data = _Pieces(f, os.fstat(f.fileno()).st_size)
            plan = _finish_plan(data)
            if plan is None:
                return False
            length = _matroska_length(data)
            if length is None:
                return False
            directory = os.path.dirname(os.path.abspath(path))
            fd, partial = tempfile.mkstemp(prefix=".%s.partial.finish-" % os.path.basename(path), dir=directory)
            try:
                with os.fdopen(fd, "wb") as out:
                    _finish_write(f, data, plan, length, out, title=title)
            except BaseException:
                if os.path.exists(partial):
                    os.remove(partial)
                raise
        # Put in place once the file it replaces is closed: Windows refuses to
        # replace a file that is open, and the rewriting is then lost.
        try:
            os.replace(partial, path)
        except BaseException:
            if os.path.exists(partial):
                os.remove(partial)
            raise
    except OSError:
        return False
    return True


def _finish_plan(data):
    """What 'matroska_finish' writes, read from the headers: None where the file is not one it can write again."""
    ident, length = _vint(data, 0, True)
    if ident != _EBML:
        return None
    size, width = _vint(data, length, False)
    if size is None or size is _UNKNOWN:
        return None
    header = (0, length + width + size)
    at = header[1]
    ident, length = _vint(data, at, True)
    size, width = _vint(data, at + length, False)
    if ident != _SEGMENT or size is None:
        return None
    at += length + width
    end = data.size if size is _UNKNOWN else min(data.size, at + size)
    plan = {"header": header, "info": None, "tracks": None, "kept": [], "clusters": [], "scale": 1000000}
    video = None
    walked = 0
    while at < end:
        walked += 1
        if walked > MATROSKA_MAX_ELEMENTS:
            return None
        ident, length = _vint(data, at, True)
        size, width = _vint(data, at + length, False)
        if ident is None or size is None:
            break
        body = at + length + width
        if ident == _CLUSTER:
            cluster = {"children": [], "time": None, "cue": None}
            child = body
            stop = end if size is _UNKNOWN else min(end, body + size)
            while child < stop:
                walked += 1
                if walked > MATROSKA_MAX_ELEMENTS:
                    return None
                kind, kind_length = _vint(data, child, True)
                if kind is None or (size is _UNKNOWN and kind in _SEGMENT_CHILDREN):
                    # Of no size of its own, it ends where the segment's next element starts.
                    stop = child
                    break
                kind_size, kind_width = _vint(data, child + kind_length, False)
                if (
                    kind_size is None
                    or kind_size is _UNKNOWN
                    or child + kind_length + kind_width + kind_size > data.size
                ):
                    # Cut off, or no size of its own: the cluster ends where it can be read to.
                    stop = child
                    break
                inner = child + kind_length + kind_width
                if kind == _CLUSTER_TIMECODE:
                    cluster["time"] = _uint(data, inner, kind_size)
                elif kind in (_SIMPLE_BLOCK, _BLOCK_GROUP) and cluster["cue"] is None:
                    key = _key_block(data, inner, kind_size, kind == _SIMPLE_BLOCK)
                    if key is not None and (video is None or key[0] == video):
                        cluster["cue"] = key
                if kind not in _DROPPED_IN_CLUSTER:
                    cluster["children"].append((child, inner + kind_size))
                child = inner + kind_size
            if cluster["time"] is None:
                return None
            plan["clusters"].append(cluster)
            at = stop if size is _UNKNOWN else body + size
            continue
        if size is _UNKNOWN:
            return None
        if ident == _INFO:
            plan["info"] = (body, body + size)
            scale = _info_scale(data, body, body + size)
            if scale:
                plan["scale"] = scale
        elif ident == _TRACKS:
            plan["tracks"] = (at, body + size)
            video = _video_track(data, body, body + size)
        elif ident in _KEPT_TOP:
            plan["kept"].append((at, body + size))
        at = body + size
    if plan["info"] is None or plan["tracks"] is None or not plan["clusters"]:
        return None
    return plan


def _info_scale(data, start, stop):
    at = start
    while at < stop:
        ident, length = _vint(data, at, True)
        size, width = _vint(data, at + length, False)
        if ident is None or size is None or size is _UNKNOWN:
            return None
        if ident == _TIMECODE_SCALE:
            return _uint(data, at + length + width, size)
        at += length + width + size
    return None


def _video_track(data, start, stop):
    """The number of the first video track among the tracks from 'start' to 'stop', or None."""
    at = start
    while at < stop:
        ident, length = _vint(data, at, True)
        size, width = _vint(data, at + length, False)
        if ident is None or size is None or size is _UNKNOWN:
            return None
        body = at + length + width
        if ident == _TRACK_ENTRY:
            number = kind = None
            child = body
            while child < body + size:
                kind_id, kind_length = _vint(data, child, True)
                kind_size, kind_width = _vint(data, child + kind_length, False)
                if kind_id is None or kind_size is None or kind_size is _UNKNOWN:
                    return None
                inner = child + kind_length + kind_width
                if kind_id == _TRACK_NUMBER:
                    number = _uint(data, inner, kind_size)
                elif kind_id == _TRACK_TYPE:
                    kind = _uint(data, inner, kind_size)
                child = inner + kind_size
            if kind == _VIDEO_TRACK and number is not None:
                return number
        at = body + size
    return None


def _key_block(data, start, size, simple):
    """'(track, relative time)' of the block from 'start' when it is a key frame; None when it is not, or not readable."""
    if not simple:
        # A group's block is a key frame where it refers to no other.
        at, block, referred = start, None, False
        while at < start + size:
            ident, length = _vint(data, at, True)
            body_size, width = _vint(data, at + length, False)
            if ident is None or body_size is None or body_size is _UNKNOWN:
                return None
            if ident == _BLOCK:
                block = (at + length + width, body_size)
            elif ident == _REFERENCE_BLOCK:
                referred = True
            at += length + width + body_size
        if block is None or referred:
            return None
        start, size = block
    track, track_width = _vint(data, start, False)
    head = data.get(start + track_width, 3)
    if track is None or track is _UNKNOWN or len(head) < 3:
        return None
    if simple and not head[2] & 0x80:
        return None
    return track, int.from_bytes(head[:2], "big", signed=True)


def _finish_write(f, data, plan, length, out, title=None):
    """'matroska_finish''s file, written to 'out' from 'f' as 'plan' says - with 'title' as its title, where given."""
    import struct

    def copy(start, stop):
        f.seek(start)
        left = stop - start
        while left > 0:
            piece = f.read(min(_PIECE, left))
            if not piece:
                raise OSError("the file ended before its element did")
            out.write(piece)
            left -= len(piece)

    def read(start, stop):
        f.seek(start)
        return f.read(stop - start)

    # The information, with its length and without a length or a checksum it had.
    info = b""
    at, stop = plan["info"]
    while at < stop:
        ident, id_length = _vint(data, at, True)
        size, width = _vint(data, at + id_length, False)
        end = at + id_length + width + size
        if ident not in (_DURATION, _CRC32, _VOID) and not (title is not None and ident == _TITLE):
            info += read(at, end)
        at = end
    duration = length * 1e9 / plan["scale"]
    if title is not None:
        info += _ebml_element(_TITLE, str(title).encode("utf-8"))
    info = _ebml_element(_INFO, info + _ebml_id(_DURATION) + _ebml_size(8) + struct.pack(">d", duration))
    tracks = read(*plan["tracks"])
    kept = [read(*span) for span in plan["kept"]]
    clusters = []
    for cluster in plan["clusters"]:
        clusters.append(sum(stop - start for start, stop in cluster["children"]))
    # Where each is, from the start of the segment's body: the index first, of
    # a size known before any position is, since every position in it is eight
    # bytes wide.
    seek_entries = 3 + len(kept)
    seek_entry = len(
        _ebml_element(_SEEK, _ebml_element(_SEEK_ID, b"\0" * 4) + _ebml_element(_SEEK_POSITION, b"\0" * 8))
    )
    seek_size = len(_ebml_id(_SEEK_HEAD)) + 8 + seek_entries * seek_entry
    position = seek_size
    info_at = position
    position += len(info)
    tracks_at = position
    position += len(tracks)
    kept_at = []
    for element in kept:
        kept_at.append(position)
        position += len(element)
    cluster_at = []
    for body in clusters:
        cluster_at.append(position)
        position += len(_ebml_id(_CLUSTER)) + 8 + body
    cues = b""
    cued = any(cluster["cue"] is not None for cluster in plan["clusters"])
    for cluster, place in zip(plan["clusters"], cluster_at):
        if cluster["cue"] is None:
            continue
        track, relative = cluster["cue"]
        positions = _ebml_uint(_CUE_TRACK, track) + _ebml_uint(_CUE_CLUSTER_POSITION, place)
        cues += _ebml_element(
            _CUE_POINT,
            _ebml_uint(_CUE_TIME, max(0, cluster["time"] + relative)) + _ebml_element(_CUE_TRACK_POSITIONS, positions),
        )
    cues_element = _ebml_element(_CUES, cues) if cued else b""
    cues_at = position
    position += len(cues_element)

    def seek(ident, where):
        return _ebml_element(
            _SEEK, _ebml_element(_SEEK_ID, _ebml_id(ident)) + _ebml_element(_SEEK_POSITION, where.to_bytes(8, "big"))
        )

    entries = seek(_INFO, info_at) + seek(_TRACKS, tracks_at)
    for element, where in zip(kept, kept_at):
        ident, _length = _vint(element, 0, True)
        entries += seek(ident, where)
    # Without cues, the index's last entry points at the first cluster.
    entries += seek(_CUES, cues_at) if cues_element else seek(_CLUSTER, cluster_at[0])
    seek_head = _ebml_element(_SEEK_HEAD, entries)
    assert len(seek_head) == seek_size, (len(seek_head), seek_size)

    copy(*plan["header"])
    out.write(_ebml_id(_SEGMENT) + _ebml_size(position))
    out.write(seek_head)
    out.write(info)
    out.write(tracks)
    for element in kept:
        out.write(element)
    for cluster, body in zip(plan["clusters"], clusters):
        out.write(_ebml_id(_CLUSTER) + _ebml_size(body))
        for start, stop in cluster["children"]:
            copy(start, stop)
    out.write(cues_element)


def _gst_discover(path):
    """'discover', asked of GStreamer's discoverer."""
    tool = find_tool(DISCOVERER)
    if not tool:
        raise GStreamerError(MISSING % (DISCOVERER, ENV_VAR))
    try:
        run = subprocess.run([tool, "-v", path], capture_output=True, timeout=300)
    except subprocess.SubprocessError as e:
        raise GStreamerError("Could not read '%s': %s" % (path, e)) from e
    text = run.stdout.decode("utf-8", "replace")
    if run.returncode != 0:
        raise GStreamerError("Could not read '%s': %s" % (path, (text + run.stderr.decode("utf-8", "replace"))[-500:]))
    duration = None
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if match:
        duration = int(match.group(1)) * 3600 + int(match.group(2)) * 60 + float(match.group(3))
    width = re.search(r"^\s*Width:\s*(\d+)", text, re.MULTILINE)
    height = re.search(r"^\s*Height:\s*(\d+)", text, re.MULTILINE)
    return {
        "duration": duration,
        "video": bool(re.search(r"^\s*video #\d+", text, re.MULTILINE)),
        "audio": bool(re.search(r"^\s*audio #\d+", text, re.MULTILINE)),
        "text": text,
        "width": int(width.group(1)) if width else None,
        "height": int(height.group(1)) if height else None,
    }


# ---------------------------------------------------------------------------
# Audio
# ---------------------------------------------------------------------------


def decode_audio(path, seconds=None, start=0.0):
    """The audio of the file at 'path' as float samples, (frames, channels), from 'start' for 'seconds'.

    Decoded by GStreamer, so anything it can play will do - an MP3, the
    soundtrack of a video. Only as much as is asked for is read: the decoder is
    stopped once it has written that much, so cutting a few seconds out of a long
    track does not decode the rest of it.
    """
    import numpy as np

    argv = [
        launcher(),
        "-q",
        "filesrc",
        prop("location", path),
        "!",
        "decodebin",
        "!",
        "audioconvert",
        "!",
        "audioresample",
        "!",
        "audio/x-raw,format=S16LE,layout=interleaved,rate=%d,channels=%d" % (AUDIO_RATE, AUDIO_CHANNELS),
        "!",
        "fdsink",
        "fd=1",
    ]
    frame_bytes = 2 * AUDIO_CHANNELS
    skip = int(round(max(0.0, float(start)) * AUDIO_RATE)) * frame_bytes
    wanted = None if seconds is None else skip + int(round(seconds * AUDIO_RATE)) * frame_bytes
    chunks, read = [], 0
    # What it says goes to a file rather than a pipe: a pipe nobody reads while
    # the samples are being read fills, and the decoder stops writing either.
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors)
        assert process.stdout is not None
        try:
            while wanted is None or read < wanted:
                chunk = process.stdout.read(1 << 20 if wanted is None else min(1 << 20, wanted - read))
                if not chunk:
                    break
                chunks.append(chunk)
                read += len(chunk)
        finally:
            if wanted is not None and read >= wanted and process.poll() is None:
                process.kill()
            process.stdout.close()
            process.wait()
        if process.returncode != 0 and not (wanted is not None and read >= wanted):
            errors.seek(0)
            raise GStreamerError(
                "Could not decode the audio of '%s': %s" % (path, errors.read().decode("utf-8", "replace")[-500:])
            )
    data = b"".join(chunks)
    data = data[skip : len(data) - (len(data) % frame_bytes)] if len(data) > skip else b""
    samples = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    return samples.reshape(-1, AUDIO_CHANNELS)


def fit_audio(samples, seconds, loop=False):
    """'samples' cut or padded to 'seconds': looped to fill it if 'loop', and silence after it otherwise."""
    import numpy as np

    wanted = int(round(seconds * AUDIO_RATE))
    if len(samples) >= wanted:
        return samples[:wanted]
    if loop and len(samples):
        repeats = -(-wanted // len(samples))
        return np.tile(samples, (repeats, 1))[:wanted]
    return np.concatenate([samples, np.zeros((wanted - len(samples), AUDIO_CHANNELS), dtype=np.float32)])


def fade_audio(samples, fade_in=0.0, fade_out=0.0, volume=1.0):
    """'samples' at 'volume', faded in and out over that many seconds."""
    import numpy as np

    samples = samples * np.float32(volume)
    count = len(samples)
    for seconds, rising in ((fade_in, True), (fade_out, False)):
        length = min(count, int(round(max(0.0, float(seconds or 0)) * AUDIO_RATE)))
        if length <= 0:
            continue
        ramp = np.linspace(0.0, 1.0, length, dtype=np.float32)[:, None]
        if rising:
            samples[:length] *= ramp
        else:
            samples[count - length :] *= ramp[::-1]
    return samples


def write_wav(path, samples):
    """'samples' as a 16-bit WAV file, which is what the encoding pipeline reads the soundtrack from."""
    import wave

    import numpy as np

    data = (np.clip(samples, -1.0, 1.0) * 32767.0).round().astype("<i2").tobytes()
    with wave.open(path, "wb") as out:
        out.setnchannels(AUDIO_CHANNELS)
        out.setsampwidth(2)
        out.setframerate(AUDIO_RATE)
        out.writeframes(data)


# ---------------------------------------------------------------------------
# Text and images over the picture
# ---------------------------------------------------------------------------


def srt_time(seconds):
    millis = int(round(max(0.0, seconds) * 1000))
    hours, millis = divmod(millis, 3600000)
    minutes, millis = divmod(millis, 60000)
    secs, millis = divmod(millis, 1000)
    return "%02d:%02d:%02d,%03d" % (hours, minutes, secs, millis)


def srt(cues):
    """'[(start, end, text)]' as a SubRip file, which is how a text is timed on the picture."""
    blocks = []
    for index, (start, end, text) in enumerate(cues, start=1):
        blocks.append("%d\n%s --> %s\n%s\n" % (index, srt_time(start), srt_time(end), str(text).strip() or " "))
    return "\n".join(blocks) + "\n"


def argb(color, alpha=1.0):
    """A colour as the 0xAARRGGBB integer 'textoverlay' takes."""
    digits = str(color).strip().lstrip("#")
    if len(digits) == 3:
        digits = "".join(digit * 2 for digit in digits)
    if len(digits) not in (6, 8):
        raise ValueError("Not a colour: %r" % (color,))
    value = int(digits[:6], 16)
    a = int(digits[6:8], 16) if len(digits) == 8 else int(round(alpha * 255))
    return "0x%08X" % ((a << 24) | value)


def image_size(path):
    """'(width, height)' of a PNG or a JPEG, read from its header; None for anything else."""
    try:
        with open(path, "rb") as stream:
            head = stream.read(32)
            if head.startswith(b"\x89PNG\r\n\x1a\n") and head[12:16] == b"IHDR":
                return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
            if not head.startswith(b"\xff\xd8"):
                return None
            stream.seek(2)
            while True:
                marker = stream.read(4)
                if len(marker) < 4 or marker[0] != 0xFF:
                    return None
                length = int.from_bytes(marker[2:4], "big")
                if marker[1] in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    data = stream.read(5)
                    return int.from_bytes(data[3:5], "big"), int.from_bytes(data[1:3], "big")
                stream.seek(length - 2, os.SEEK_CUR)
    except OSError:
        return None


# ---------------------------------------------------------------------------
# The pipeline
# ---------------------------------------------------------------------------


def _hand_over(stream, data):
    """Write a frame to an encoder's standard input, all of it, now.

    A frame smaller than the pipe's buffer stays in it until the next ones fill
    it, and since Python 3.14 that buffer is 128 KiB rather than 8: a small
    video drawn live was then frames behind its run. Flushed rather than opened
    unbuffered, because an unbuffered write may take only part of what it is given.
    """
    stream.write(data)
    stream.flush()


class Pipeline:
    """One encoding run: frames in on standard input, a video file out.

    'video' is the chain the raw frames go through before the encoder - filters
    and overlays, as tokens (see 'render_video'); 'sources' are branches that
    feed them, such as the subtitle file a 'textoverlay' reads its text from;
    'prefix' says that frames are put before the new ones - those of the video
    being appended to, handed to 'run'; 'audio' is a WAV file to mux beside
    them; 'tags' the container's tags.
    """

    def __init__(
        self,
        output,
        container,
        width,
        height,
        fps,
        video_codec=None,
        audio_codec=None,
        preset=DEFAULT_PRESET,
        quality=None,
        bitrate=None,
        audio_bitrate=192,
        video=(),
        sources=(),
        prefix=False,
        audio=None,
        tags=None,
        threads=0,
        live=False,
    ):
        if container not in CONTAINERS:
            raise ValueError("Unknown container '%s'; one of %s" % (container, ", ".join(sorted(CONTAINERS))))
        self.output = output
        self.container = container
        self.width = int(width)
        self.height = int(height)
        self.fps = fps
        self.video_codec = codec_for(container, video_codec, "video")
        self.audio_codec = codec_for(container, audio_codec, "audio") if audio else None
        self.preset = preset
        self.quality = quality
        self.bitrate = bitrate
        self.audio_bitrate = audio_bitrate
        self.video = list(video)
        self.sources = list(sources)
        self.prefix = prefix
        self.port = None
        self.audio = audio
        self.tags = dict(tags or {})
        self.threads = threads
        # Whether the file is to grow as the frames come - a video drawn beside
        # a run still going, which somebody may be watching: the encoder holds
        # no frame back to look ahead, and what it writes is written at once,
        # rather than once a buffer is full. A video so written is as playable
        # when it is closed, and a little larger.
        self.live = bool(live)

    # Which encoder writes the file: see 'backend'.
    backend = "gstreamer"

    @property
    def frame_bytes(self):
        return self.width * self.height * 3

    def plane_strides(self):
        """'rawvideoparse''s row length, in bytes: a frame's rows as they are written, packed."""
        return 'plane-strides="<%d>"' % (self.width * 3)

    def framerate(self):
        """The frame rate as GStreamer's fraction."""
        fps = float(self.fps)
        if fps.is_integer():
            return "%d/1" % int(fps)
        return "%d/1000" % int(round(fps * 1000))

    def raw_caps(self):
        return "video/x-raw,format=I420,width=%d,height=%d,framerate=%s,pixel-aspect-ratio=1/1" % (
            self.width,
            self.height,
            self.framerate(),
        )

    def argv(self):
        """The whole command, ready to run."""
        spec = CONTAINERS[self.container]
        codec = VIDEO_CODECS[self.video_codec]
        encoder = first_element(codec["encoders"], "a '%s' video in %s" % (self.video_codec, self.container))
        muxer = first_element((spec["muxer"],), "a '%s' file" % self.container)

        # The new frames: raw RGB, a frame at a time, through the overlays.
        new = ["fdsrc", "fd=0", "blocksize=%d" % self.frame_bytes, "!"]
        new += [
            "rawvideoparse",
            "width=%d" % self.width,
            "height=%d" % self.height,
            "format=rgb",
            # Rows packed, as the frames are written: 'rawvideoparse' takes a
            # row of RGB to be padded to four bytes, and every row of a frame
            # whose width times three is not a multiple of four - 854 pixels,
            # 480p's - started two bytes later than the one above it.
            self.plane_strides(),
            "framerate=%s" % self.framerate(),
            "!",
            "videoconvert",
            "!",
        ]
        for element in self.video:
            new += list(element) + ["!"]
        new += ["videoconvert", "!", self.raw_caps()]

        encode = ["queue"]
        if self.live:
            # One frame waiting in front of the encoder, and no more: a video
            # drawn live is handed its frames no later than its bound after
            # they landed ('render_run._drawn_as_they_land'), and a queue of a
            # second of them in front of the encoder would undo that (review
            # V11 of stage 9).
            encode += ["max-size-buffers=1", "max-size-bytes=0", "max-size-time=0"]
        encode += ["!"]
        encode += video_encoder(
            encoder, self.preset, self.quality, self.bitrate, float(self.fps), self.width, self.height, self.threads
        )
        if self.live and encoder in ("vp8enc", "vp9enc"):
            # Twenty-five frames held back to look ahead, by default.
            encode.append("lag-in-frames=0")
        encode += ["!"]
        if codec["caps"] and encoder == "x264enc":
            encode += [codec["caps"], "!"]
        if codec["parse"]:
            encode += [codec["parse"], "!"]
        if self.tags:
            tags = ",".join('%s="%s"' % (key, escape(value)) for key, value in self.tags.items())
            encode += ["taginject", prop("tags", tags), "!"]
        encode += [muxer, "name=mux"]
        if spec.get("faststart"):
            encode.append("faststart=true")
        if self.live and muxer in ("matroskamux", "webmmux"):
            encode.append("max-cluster-duration=%d" % (LIVE_CLUSTER_MS * 1000000))
            # Written as a stream: a header that says no length, and nothing
            # gone back over. Otherwise the header written first says what the
            # muxer knew then - 0.3 s - until the file is closed, and what a
            # client holds of it, if it never gets the end, plays that long.
            encode.append("streamable=true")
        encode += ["!", "filesink", prop("location", self.output)]
        if self.live:
            # Written as it comes, not 64 KB at a time.
            encode.append("buffer-mode=unbuffered")

        tokens = [launcher(), "-q", "-e"]
        if self.prefix:
            # The frames to put first, then the new ones: 'concat' plays its
            # inputs one after the other, in the order they were linked to it,
            # which is the order they are written in here. The overlays are on
            # the new frames' branch, so they are drawn on the new frames alone.
            #
            # The frames to put first arrive over a socket on this machine rather
            # than as the video they were decoded from: a demuxer sends what a
            # file's tags say ahead of its first frame, a muxer keeps the first
            # value it is told of each tag, and 'taginject' only ever adds - so a
            # video appended to through a decoder in this pipeline kept the state
            # of where its first part stopped turning, and lost the state of
            # where the new part did. Decoded frames carry no tags.
            tokens += ["tcpclientsrc", "host=127.0.0.1", "port=%d" % self.port, "!"]
            tokens += [
                "rawvideoparse",
                "width=%d" % self.width,
                "height=%d" % self.height,
                "format=rgb",
                self.plane_strides(),
                "framerate=%s" % self.framerate(),
                "!",
                "videoconvert",
                "!",
                self.raw_caps(),
                "!",
                "joined.",
            ]
            # Each input's timestamps start at nought, and 'concat' says where the
            # second one starts in its segment rather than in its timestamps,
            # which an encoder that reorders frames reads as time running
            # backwards: two frames of the join were written seconds out of
            # place. One segment, and timestamps that run on, are what it needs.
            tokens += new + ["!", "joined.", "concat", "name=joined", "!", "identity", "single-segment=true", "!"]
            tokens += encode
        else:
            tokens += new + ["!"] + encode

        if self.audio:
            assert self.audio_codec is not None
            audio = AUDIO_CODECS[self.audio_codec]
            element = first_element(audio["encoders"], "a '%s' soundtrack in %s" % (self.audio_codec, self.container))
            tokens += ["filesrc", prop("location", self.audio), "!", "wavparse", "!", "audioconvert", "!"]
            tokens += ["audioresample", "!", "queue", "!"]
            tokens += audio_encoder(element, self.audio_bitrate) + ["!"]
            if audio["parse"]:
                tokens += [audio["parse"], "!"]
            tokens += ["mux."]

        for source in self.sources:
            tokens += list(source)
        return tokens

    def run(self, frames, log=None, prefix=()):
        """Encode 'frames' - an iterable of (height, width, 3) uint8 arrays - into the output file.

        'prefix' is the frames to put before them, in the same form, for a
        pipeline made with 'prefix' - see 'decode_frames'. Returns how many
        frames of each were written, as '(prefix, frames)'. Raises GStreamerError
        with what GStreamer said when it fails.
        """
        server = None
        if self.prefix:
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            server.settimeout(CONNECT_TIMEOUT)
            self.port = server.getsockname()[1]
        argv = self.argv()
        if log is not None:
            log(" ".join(argv))
        # Its logs and its scratch directory beside the file it writes, rather
        # than in the system's temporary directory, and named '.<file>.partial...'
        # after it - the file itself where it is written under that name, as a
        # video drawn whole is: a renderer killed - a cancelled or timed-out
        # video, its whole process group - removes nothing, and its caller
        # removes all that is named so once its sandbox is gone
        # ('shape.remove_partials'; reviews N11, one left in /tmp each time,
        # and H8 of the G re-check, '.partcad-gstreamer-*' and the logs left in
        # the directory the user named).
        stem = partial_stem(self.output)
        errors_path = stem + ".gstreamer.log"
        debug_path = stem + ".gstreamer-debug.log"
        written = [0, 0]
        broken = False
        diagnosis = ""
        scratch = tempfile.mkdtemp(prefix=os.path.basename(stem) + ".gstreamer-", dir=os.path.dirname(stem))
        try:
            with open(errors_path, "wb") as errors:
                # Its own output to files of its own, never to the pipes of the
                # interpreter running this: whatever a sandbox interpreter starts
                # inherits those, and keeps them open for as long as it lives.
                process = subprocess.Popen(
                    argv,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=errors,
                    env=scratch_environment(scratch, diagnostic_environment(debug_path)),
                )
                assert process.stdin is not None
                watch = _ErrorWatch(process, errors_path)
                watch.start()
                try:
                    if server is not None:
                        broken = not self._send_prefix(server, process, prefix, written)
                    if not broken:
                        for frame in frames:
                            try:
                                _hand_over(process.stdin, self._bytes(frame))
                            except (BrokenPipeError, OSError):
                                broken = True
                                break
                            written[1] += 1
                except BaseException:
                    process.kill()
                    process.wait()
                    raise
                finally:
                    try:
                        process.stdin.close()
                    except (BrokenPipeError, OSError):
                        broken = True
                status = process.wait()
                watch.stop()
            with open(errors_path, "rb") as stream:
                said = stream.read().decode("utf-8", "replace")
            if watch.killed:
                said += "\n(It did not exit within %gs of saying so, and was stopped.)" % watch.grace
            if status != 0 or broken:
                # Before the files it read are gone: the subtitle files live
                # in a directory the caller removes once this returns.
                diagnosis = diagnose(argv, debug_path)
        finally:
            if server is not None:
                server.close()
            # First, as what cannot fail: the logs below can.
            shutil.rmtree(scratch, ignore_errors=True)
            for path in (errors_path, debug_path):
                if os.path.exists(path):
                    os.remove(path)
        if status != 0 or broken:
            raise GStreamerError(
                "GStreamer failed writing '%s' (exit status %s): %s%s"
                % (self.output, status, said.strip()[-2000:], diagnosis)
            )
        return tuple(written)

    def _bytes(self, frame):
        import numpy as np

        if frame.shape != (self.height, self.width, 3) or frame.dtype != np.uint8:
            raise ValueError(
                "A frame is %s %s, not (%d, %d, 3) uint8" % (frame.shape, frame.dtype, self.height, self.width)
            )
        return np.ascontiguousarray(frame).tobytes()

    def _send_prefix(self, server, process, prefix, written):
        """Hand 'prefix' to the pipeline's socket; False if the pipeline was gone before it took it."""
        while True:
            try:
                connection, _ = server.accept()
                break
            except socket.timeout:
                if process.poll() is not None:
                    return False
        with connection:
            for frame in prefix:
                try:
                    connection.sendall(self._bytes(frame))
                except OSError:
                    return False
                written[0] += 1
            # The end of the stream, which is what moves 'concat' on to the new frames.
            connection.shutdown(socket.SHUT_WR)
        return True


class _ErrorWatch:
    """Stops a GStreamer that has said it failed and has not exited ERROR_GRACE seconds later.

    A thread, because what waits on it may be the write of a frame it is no
    longer reading as much as 'wait' (see 'ERROR_GRACE'). It reads the file
    GStreamer's own output goes to, and does nothing else.
    """

    def __init__(self, process, errors_path, grace=None, poll=None):
        self.process = process
        self.errors_path = errors_path
        self.grace = ERROR_GRACE if grace is None else grace
        self.poll = ERROR_POLL if poll is None else poll
        self.killed = False
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._run, name="gstreamer-error-watch", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._done.set()
        self._thread.join()

    def _said_error(self):
        try:
            with open(self.errors_path, "rb") as stream:
                return any(line.startswith(b"ERROR:") for line in stream)
        except OSError:
            return False

    def _run(self):
        since = None
        while not self._done.wait(self.poll):
            if self.process.poll() is not None:
                return
            if since is None:
                if self._said_error():
                    since = time.monotonic()
            elif time.monotonic() - since >= self.grace:
                self.killed = True
                self.process.kill()
                return


def partial_stem(path) -> str:
    """'.<file>.partial' beside 'path': what everything made while 'path' is written is named after.

    'path' itself where it is already so named - a video drawn whole is written
    under that name and put in place - and '.<name>.partial' beside it where it
    is written where it will stay, as one drawn live is.
    """
    directory, name = os.path.split(os.path.abspath(str(path)))
    if name.startswith(".") and name.endswith(".partial"):
        return os.path.join(directory, name)
    return os.path.join(directory, ".%s.partial" % name)


def diagnostic_environment(debug_path, environ=None):
    """The environment a write runs GStreamer in: this one, with 'DIAGNOSTIC_DEBUG' logged to 'debug_path'.

    Unless 'GST_DEBUG' is set already: whoever set it is debugging GStreamer
    themselves, and their categories and their file are left alone.
    """
    environ = dict(os.environ if environ is None else environ)
    if not (environ.get("GST_DEBUG") or "").strip():
        environ["GST_DEBUG"] = DIAGNOSTIC_DEBUG
        environ["GST_DEBUG_FILE"] = debug_path
        environ["GST_DEBUG_NO_COLOR"] = "1"
    return environ


# The variables GLib, and so GStreamer, takes the temporary directory from:
# TMPDIR on Linux and macOS, TEMP and TMP on Windows.
TEMPORARY_VARIABLES = ("TMPDIR", "TEMP", "TMP")


def scratch_environment(directory, environ):
    """'environ', with the temporary directory GStreamer writes to set to 'directory'.

    A muxer writing the index at the front of a file ('faststart') first writes
    the rest of the file to one of its own in the temporary directory, and
    removes it when the pipeline is shut down - which a GStreamer that has to
    be stopped ('ERROR_GRACE') never is: it left one behind in the system's
    temporary directory each time. In a directory of its own, removed after
    the write however it ended, whatever it leaves goes with it - and that
    directory is beside the file written ('Pipeline.run'), so that a renderer
    killed before it could remove it leaves it where its output was.
    """
    environ = dict(environ)
    for name in TEMPORARY_VARIABLES:
        environ[name] = directory
    return environ


def _locations(argv):
    """The files the 'filesrc' elements of 'argv' read, as 'prop' wrote them."""
    found = []
    for index, token in enumerate(argv[:-1]):
        following = argv[index + 1]
        if token == "filesrc" and following.startswith('location="') and following.endswith('"'):
            # 'escape' backslashes a backslash and a quote; one pass undoes it.
            found.append(re.sub(r"\\(.)", r"\1", following[len('location="') : -1]))
    return found


def diagnose(argv, debug_path):
    """What a failed write adds to GStreamer's own words: the files it read, and the end of its debug log."""
    lines = []
    for location in _locations(argv):
        try:
            size = "%d bytes" % os.path.getsize(location)
        except OSError as e:
            size = "unreadable (%s)" % (e.strerror or e)
        lines.append("  %s: %s" % (location, size))
    parts = []
    if lines:
        parts.append("The files it read, as they are now:\n" + "\n".join(lines))
    try:
        with open(debug_path, "rb") as stream:
            debug = stream.read().decode("utf-8", "replace").strip()
    except OSError:
        debug = ""
    if debug:
        parts.append("The end of its debug log (%s):\n%s" % (DIAGNOSTIC_DEBUG, debug[-DIAGNOSTIC_TAIL:]))
    return "".join("\n" + part for part in parts)


def frames_in(duration, fps):
    """How many frames a video 'duration' seconds long has at 'fps': to the nearest frame, and one at the least.

    One at the least, if it lasts at all: a video of a single frame at 25
    frames a second lasts 0.04s, which is no whole frame at 10 a second, and
    counted as none it was left out of the video appended to it altogether.
    """
    if not duration or duration <= 0:
        return 0
    return max(1, int(round(duration * float(fps))))


def row_stride(width):
    """How many bytes a row of 'width' RGB pixels takes in a GStreamer buffer: three a pixel, up to a multiple of four."""
    return (int(width) * 3 + 3) // 4 * 4


# What a decoder may hand 'decode_frames': what the codecs decode to, so that
# nothing is converted here that was not before, and no packed RGB. The JPEG decoder makes
# RGB itself where that is what it is asked for, and Ubuntu 22.04's (1.20.3) then
# drops every frame whose width is no multiple of 16 - 854, 480p's - and ends in
# success, so that a Motion JPEG video was read back as no frames at all. Planar RGB,
# 'GBR', is what a decoder that has only RGB (PNG's) is converted to, and back from,
# exactly: the YUV formats alone cost it up to 7 levels in 255.
DECODED_FORMATS = (
    "I420",
    "YV12",
    "NV12",
    "Y42B",
    "YUY2",
    "UYVY",
    "Y444",
    "AYUV",
    "GRAY8",
    "I420_10LE",
    "P010_10LE",
    "I422_10LE",
    "Y444_10LE",
    "GBR",
)


def decode_frames(path, width, height, fps, limit=None, duration=None):
    """The frames of the video at 'path', as (height, width, 3) uint8 arrays, one at a time.

    Scaled into a frame of 'width' by 'height' - with bars rather than stretched,
    where the two are not the same shape - and to 'fps', dropping or repeating
    frames, so that they can go before frames of that size and rate. As many as
    the video's length holds at 'fps' - 'duration', in seconds, or what
    'discover' says it is when that is None - and at most 'limit' of them: the
    rate is changed by repeating frames to fill the time between their
    timestamps, and a file whose timestamps are wrong can say there are hours
    between two of them.
    """
    import numpy as np

    if backend() == "ffmpeg":
        yield from _ffmpeg_frames(path, width, height, fps, limit=limit, duration=duration)
        return

    # The frame rate converter ('videorate') also repeats a frame once more at
    # the end of a stream whose end nothing stated - which is how the Matroska
    # (and so WebM) and AVI demuxers leave it; MP4's, Ogg's and ASF's state it,
    # and it fills exactly up to there. Since GStreamer 1.28 it sends each
    # frame as soon as its time has come, rather than once the next one
    # arrives, and still sends the one it holds at the end "at least once": the
    # last frame a second time, a frame's length past the end of the file. So
    # a ten-frame video was read back as eleven, and one appended to it grew
    # by a frame each time. Counted by its length, a video is read back as the
    # frames it was written with, whichever GStreamer reads it.
    if duration is None:
        duration = discover(path)["duration"]
    if duration is not None:
        length = frames_in(duration, fps)
        limit = length if limit is None else min(limit, length)

    argv = [
        launcher(),
        "-q",
        "filesrc",
        prop("location", path),
        "!",
        "decodebin",
        "!",
        # Whatever YUV it is decoded to, as it is, and never straight to packed RGB
        # (see 'DECODED_FORMATS').
        "videoconvert",
        "!",
        "video/x-raw,format=(string){%s}" % ",".join(DECODED_FORMATS),
        "!",
        "videoconvert",
        "!",
        "videoscale",
        "add-borders=true",
        "!",
        "videorate",
        "!",
        "video/x-raw,format=RGB,width=%d,height=%d,framerate=%s,pixel-aspect-ratio=1/1"
        % (width, height, Pipeline(path, "mp4", width, height, fps).framerate()),
        "!",
        "fdsink",
        "fd=1",
    ]
    # GStreamer pads every row of RGB to four bytes ('Pipeline.plane_strides'
    # says the same of what it is written), so a row is read whole and its
    # padding dropped: read packed, an 854-pixel frame came back sheared.
    stride = row_stride(width)
    size = stride * height
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors)
        assert process.stdout is not None
        count = 0
        ended = False
        try:
            while limit is None or count < limit:
                data = process.stdout.read(size)
                if len(data) < size:
                    ended = True
                    break
                count += 1
                rows = np.frombuffer(data, dtype=np.uint8).reshape(height, stride)
                yield np.ascontiguousarray(rows[:, : width * 3]).reshape(height, width, 3)
        finally:
            # Stopped when it is still writing once there are as many frames
            # as were wanted - the one past the end above, typically - or once
            # whoever was reading them has stopped. How it exits then is no
            # failure, and is not the same everywhere: by a signal on Linux
            # and macOS, and with status 1 on Windows. One whose output has
            # ended is exiting by itself, and is waited for: how it exits says
            # whether what it wrote was the whole video.
            stopped = not ended and process.poll() is None
            if stopped:
                process.kill()
            process.stdout.close()
            status = process.wait()
        if status != 0 and not stopped:
            errors.seek(0)
            raise GStreamerError(
                "Could not decode '%s': %s" % (path, errors.read().decode("utf-8", "replace").strip()[-1000:])
            )


# ---------------------------------------------------------------------------
# Vorbis comments, in Ogg
# ---------------------------------------------------------------------------
#
# An Ogg file is a sequence of pages, each of one logical stream - one per
# codec - and each carrying the stream's packets cut into segments of up to 255
# bytes. Every codec Ogg carries begins with header packets, and the second of
# them is the stream's comments: a vendor string and a list of 'KEY=value'
# pairs, the format Vorbis defined and Theora and Opus took over. GStreamer's
# Theora encoder writes that header empty whatever it is told, so the comments
# are written into it here, once the file is written: the page that holds the
# header is rebuilt with the comments in it and its checksum worked out again,
# and every other byte of the file is copied as it is.

OGG_CAPTURE = b"OggS"

# The identifying start of each codec's comment header, and whether a framing
# bit follows the comments (Vorbis's does; Theora's and Opus's do not).
COMMENT_HEADERS = ((b"\x81theora", False), (b"\x03vorbis", True), (b"OpusTags", False))

# Ogg's CRC: the polynomial 0x04C11DB7, from nought, not reflected, not
# inverted - not zlib's.
_OGG_CRC = []
for _byte in range(256):
    _value = _byte << 24
    for _ in range(8):
        _value = ((_value << 1) ^ 0x04C11DB7) if _value & 0x80000000 else (_value << 1)
    _OGG_CRC.append(_value & 0xFFFFFFFF)


def ogg_crc(data):
    """The checksum of an Ogg page, 'data' being the page with its checksum field nought."""
    crc = 0
    for byte in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _OGG_CRC[((crc >> 24) & 0xFF) ^ byte]
    return crc


class OggPage:
    """One page of an Ogg file: its header up to the segment count, its segment sizes, and its body."""

    def __init__(self, header, lacing, body):
        self.header = header
        self.lacing = lacing
        self.body = body

    @property
    def serial(self):
        return int.from_bytes(self.header[14:18], "little")

    @property
    def continued(self):
        """Whether the page begins with the rest of a packet an earlier page began."""
        return bool(self.header[5] & 1)

    def packets(self):
        """The packets ending on this page and the one it leaves unfinished: '([bytes], bytes or None)'.

        The first one is only the end of a packet if the page is 'continued'.
        """
        finished, current, offset = [], [], 0
        for size in self.lacing:
            current.append(self.body[offset : offset + size])
            offset += size
            if size < 255:
                finished.append(b"".join(current))
                current = []
        return finished, (b"".join(current) if current else None)

    def raw(self):
        """The page as it is, checksum included."""
        return self.header + bytes([len(self.lacing)]) + bytes(self.lacing) + self.body

    def to_bytes(self):
        """The page with its checksum worked out afresh."""
        page = bytearray(self.raw())
        page[22:26] = b"\0\0\0\0"
        page[22:26] = ogg_crc(bytes(page)).to_bytes(4, "little")
        return bytes(page)


def _read_page(stream):
    """The next page of 'stream', or None at its end."""
    header = stream.read(27)
    if len(header) < 27:
        return None
    if header[:4] != OGG_CAPTURE:
        raise GStreamerError("Not an Ogg page, at %d" % (stream.tell() - len(header)))
    lacing = stream.read(header[26])
    body = stream.read(sum(lacing))
    return OggPage(header[:26], lacing, body)


def _lacing(size):
    """How a packet of 'size' bytes is cut into segments: as many 255s as fit, then the rest, nought included."""
    return [255] * (size // 255) + [size % 255]


def parse_comments(packet):
    """A comment header as '(vendor, [(key, value)], codec)', or None if 'packet' is not one."""
    for start, _framing in COMMENT_HEADERS:
        if packet.startswith(start):
            break
    else:
        return None
    offset = len(start)
    length = int.from_bytes(packet[offset : offset + 4], "little")
    vendor = packet[offset + 4 : offset + 4 + length]
    offset += 4 + length
    count = int.from_bytes(packet[offset : offset + 4], "little")
    offset += 4
    comments = []
    for _ in range(count):
        length = int.from_bytes(packet[offset : offset + 4], "little")
        text = packet[offset + 4 : offset + 4 + length].decode("utf-8", "replace")
        offset += 4 + length
        key, _, value = text.partition("=")
        comments.append((key, value))
    return vendor, comments, start


def build_comments(start, vendor, comments):
    """A comment header of the codec 'start' names, holding 'vendor' and 'comments'."""
    framing = dict(COMMENT_HEADERS)[start]
    out = bytearray(start)
    out += len(vendor).to_bytes(4, "little") + vendor
    out += len(comments).to_bytes(4, "little")
    for key, value in comments:
        if not key or "=" in key or not all(0x20 <= ord(char) <= 0x7D for char in key):
            raise ValueError("Not the key of a Vorbis comment: %r" % (key,))
        text = ("%s=%s" % (key, value)).encode("utf-8")
        out += len(text).to_bytes(4, "little") + text
    if framing:
        out.append(1)
    return bytes(out)


# How far into an Ogg file its comments are looked for: the header packets of
# every stream come before any of their data, so they are on the first few pages.
_HEADER_PAGES = 64


def read_comments(path):
    """The Vorbis comments of the Ogg file at 'path', as '{KEY: value}', keys upper case.

    The comments of every stream in it: the video's, and a soundtrack's.
    """
    found = {}
    pending = {}
    with open(path, "rb") as stream:
        for _ in range(_HEADER_PAGES):
            page = _read_page(stream)
            if page is None:
                break
            finished, unfinished = page.packets()
            if page.continued and finished:
                finished[0] = pending.pop(page.serial, b"") + finished[0]
            elif page.continued and unfinished is not None:
                unfinished = pending.pop(page.serial, b"") + unfinished
            for packet in finished:
                parsed = parse_comments(packet)
                if parsed is not None:
                    for key, value in parsed[1]:
                        found[key.upper()] = value
            if unfinished is not None:
                pending[page.serial] = unfinished
    return found


def write_comments(path, comments):
    """Set 'comments' - '[(key, value)]' - in the comment header of the video in the Ogg file at 'path'.

    Every comment already there under another key is kept. The header's page is
    rewritten in place, so the file has to be as GStreamer's Ogg muxer writes it:
    the comment header beginning a page of its own, and ending on it. The page
    keeps its number, so no other page changes.
    """
    keys = {key.upper() for key, _value in comments}
    rewritten = path + ".comments"
    done = False
    with open(path, "rb") as source, open(rewritten, "wb") as target:
        while not done:
            page = _read_page(source)
            if page is None:
                break
            finished, _unfinished = page.packets()
            parsed = parse_comments(finished[0]) if finished and not page.continued else None
            if parsed is not None and parsed[2] == COMMENT_HEADERS[0][0]:
                vendor, kept, start = parsed
                kept = [(key, value) for key, value in kept if key.upper() not in keys]
                header = build_comments(start, vendor, kept + list(comments))
                old = len(finished[0])
                lacing = _lacing(len(header)) + list(page.lacing[len(_lacing(old)) :])
                if len(lacing) > 255:
                    raise GStreamerError("The comments of '%s' do not fit on the page its header is on" % path)
                page = OggPage(page.header, bytes(lacing), header + page.body[old:])
                done = True
            # Every page but the rewritten one is copied as it was read, its
            # checksum and all.
            target.write(page.to_bytes() if done else page.raw())
        shutil.copyfileobj(source, target)
    if not done:
        os.remove(rewritten)
        raise GStreamerError("'%s' has no Theora comment header to write the video's comments into" % path)
    os.replace(rewritten, path)


# ---------------------------------------------------------------------------
# FFmpeg, where there is no GStreamer
# ---------------------------------------------------------------------------
#
# The plain case - frames to a file, a file back to frames - with the 'ffmpeg'
# of the 'imageio-ffmpeg' wheel the simulation plugins already use, so that a
# machine with neither GStreamer nor Docker still gets a video (see
# docs/design/export-and-render.md, 13). Every container and codec GStreamer
# writes here, FFmpeg writes too, from the same quality and preset.

# Each codec's encoder in FFmpeg, and the pixel format it is handed.
FFMPEG_CODECS = {
    "h264": ("libx264", "yuv420p"),
    "h265": ("libx265", "yuv420p"),
    "vp9": ("libvpx-vp9", "yuv420p"),
    "vp8": ("libvpx", "yuv420p"),
    "theora": ("libtheora", "yuv420p"),
    "wmv2": ("wmv2", "yuv420p"),
    "mjpeg": ("mjpeg", "yuvj420p"),
    "mpeg4": ("mpeg4", "yuv420p"),
}

# Each container as FFmpeg names its muxer.
FFMPEG_MUXERS = {
    "mp4": "mp4",
    "mov": "mov",
    "mkv": "matroska",
    "webm": "webm",
    "avi": "avi",
    "asf": "asf",
    "ogg": "ogg",
}

FFMPEG_MISSING = (
    "Neither GStreamer nor FFmpeg is where this video is rendered: GStreamer's '%s' was not found on the PATH, in "
    "'%s', or where its installers put it, and FFmpeg was not found where '%s' says, in the 'imageio-ffmpeg' "
    "package, or on the PATH. Install either - GStreamer with its 'good', 'bad', 'ugly' and 'libav' plugins (on "
    "Debian and Ubuntu: apt install gstreamer1.0-tools gstreamer1.0-plugins-base-apps gstreamer1.0-plugins-good "
    "gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly gstreamer1.0-libav gstreamer1.0-x), or 'pip install "
    "imageio-ffmpeg' - or render in the 'docker' or 'remote' sandbox, where the video file types run in "
    "PartCAD's GStreamer image."
)


def find_ffmpeg(environ=None):
    """The path of an 'ffmpeg', or None: where 'PC_FFMPEG' says, the 'imageio-ffmpeg' wheel's, or the PATH's."""
    environ = os.environ if environ is None else environ
    configured = (environ.get(FFMPEG_VAR) or "").strip()
    if configured:
        found = shutil.which("ffmpeg", path=configured) if os.path.isdir(configured) else shutil.which(configured)
        if found:
            return found
    try:
        import imageio_ffmpeg  # pyright: ignore[reportMissingImports]

        found = imageio_ffmpeg.get_ffmpeg_exe()
        if found and os.path.isfile(found):
            return found
    except Exception:  # pylint: disable=broad-except
        # Not installed, or installed without its binary: the PATH is next.
        pass
    return shutil.which("ffmpeg", path=environ.get("PATH"))


def backend(environ=None):
    """Which encoder this machine writes videos with: 'gstreamer', or 'ffmpeg' where GStreamer is missing.

    'PC_VIDEO_ENCODER' picks one, and is held to it: a machine told to use one it
    does not have is told so. GStreamerError, naming both, where there is neither.
    """
    environ = os.environ if environ is None else environ
    chosen = (environ.get(ENCODER_VAR) or "").strip().lower()
    if chosen and chosen not in BACKENDS:
        raise GStreamerError("'%s' is one of %s, not %r" % (ENCODER_VAR, ", ".join(BACKENDS), chosen))
    if chosen == "ffmpeg":
        if not find_ffmpeg(environ):
            raise GStreamerError(FFMPEG_MISSING % (LAUNCH, ENV_VAR, FFMPEG_VAR))
        return "ffmpeg"
    if chosen == "gstreamer" or find_tool(LAUNCH, environ):
        if not find_tool(LAUNCH, environ):
            raise GStreamerError(MISSING % (LAUNCH, ENV_VAR))
        return "gstreamer"
    if find_ffmpeg(environ):
        return "ffmpeg"
    raise GStreamerError(FFMPEG_MISSING % (LAUNCH, ENV_VAR, FFMPEG_VAR))


def ffmpeg():
    """FFmpeg's path, or GStreamerError saying how to get one."""
    found = find_ffmpeg()
    if not found:
        raise GStreamerError(FFMPEG_MISSING % (LAUNCH, ENV_VAR, FFMPEG_VAR))
    return found


# What only GStreamer adds to a video on the way, by the 'Pipeline' argument it is.
GSTREAMER_ONLY = (("video", "text over the picture, a logo or a filter"), ("sources", "text over the picture"))


def pipeline(output, container, width, height, fps, **options):
    """What writes a video of 'container' at 'output': a GStreamer 'Pipeline', or an 'FFmpegPipeline' (see 'backend').

    The same arguments either way. FFmpeg refuses what only GStreamer does -
    text, a logo, a filter or a soundtrack - by name, rather than writing a
    video without it.
    """
    if backend() == "gstreamer":
        return Pipeline(output, container, width, height, fps, **options)
    asked = []
    for key, what in GSTREAMER_ONLY + (("audio", "a soundtrack"),):
        if options.get(key) and what not in asked:
            asked.append(what)
    if asked:
        named = asked[0] if len(asked) == 1 else "%s and %s" % (", ".join(asked[:-1]), asked[-1])
        if (os.environ.get(ENCODER_VAR) or "").strip().lower() == "ffmpeg" and find_tool(LAUNCH):
            # GStreamer is here; FFmpeg was asked for by name.
            why = "and %s=ffmpeg asks for FFmpeg: leave it unset to have GStreamer write it" % ENCODER_VAR
        else:
            why = "and this machine has FFmpeg alone: install GStreamer (see '%s')" % ENV_VAR
        raise GStreamerError(
            "This video asks for %s, which only GStreamer adds, %s, or ask for the video without %s"
            % (named, why, "it" if len(asked) == 1 else "them")
        )
    for key in ("video", "sources", "audio", "audio_codec", "audio_bitrate"):
        options.pop(key, None)
    return FFmpegPipeline(output, container, width, height, fps, **options)


class FFmpegPipeline(Pipeline):
    """'Pipeline' written by FFmpeg: raw frames in on standard input, a video file out.

    The frames, the container, the codec, the preset, the quality and the tags
    are GStreamer's pipeline's own; the frames to put first ('prefix') are
    written ahead of the new ones on the same input, since nothing here draws on
    the new frames alone.
    """

    backend = "ffmpeg"

    def __init__(
        self,
        output,
        container,
        width,
        height,
        fps,
        video_codec=None,
        preset=DEFAULT_PRESET,
        quality=None,
        bitrate=None,
        prefix=False,
        tags=None,
        threads=0,
        live=False,
    ):
        super().__init__(
            output,
            container,
            width,
            height,
            fps,
            video_codec=video_codec,
            preset=preset,
            quality=quality,
            bitrate=bitrate,
            prefix=prefix,
            tags=tags,
            threads=threads,
            live=live,
        )

    def argv(self):
        """The whole command, ready to run."""
        encoder, pixels = FFMPEG_CODECS[self.video_codec]
        quality = quality_of(self.quality)
        speed = preset_index(self.preset)
        fps = float(self.fps)
        keyframes = max(1, int(round(fps * KEYFRAME_SECONDS)))
        tokens = [ffmpeg(), "-hide_banner", "-loglevel", "error", "-y"]
        tokens += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (self.width, self.height)]
        if self.live:
            # One frame read ahead of the encoder, as GStreamer's queue is held
            # to one: no backlog in front of it (review V11 of stage 9).
            tokens += ["-thread_queue_size", "1"]
        tokens += ["-r", self.framerate(), "-i", "-"]
        tokens += ["-an", "-c:v", encoder, "-pix_fmt", pixels, "-g", str(keyframes)]
        if self.threads:
            tokens += ["-threads", str(int(self.threads))]
        kbps = int(self.bitrate) if self.bitrate else None
        if encoder in ("libx264", "libx265"):
            tokens += ["-preset", PRESETS[speed]]
            if kbps:
                tokens += ["-b:v", "%dk" % kbps]
            else:
                tokens += ["-crf", str(int(round(51 * (100 - quality) / 100.0)))]
            if encoder == "libx264":
                tokens += ["-profile:v", "high"]
        elif encoder in ("libvpx", "libvpx-vp9"):
            tokens += ["-deadline", "good", "-cpu-used", str(max(0, min(5, 8 - speed)))]
            if self.live:
                tokens += ["-lag-in-frames", "0"]
            if encoder == "libvpx-vp9":
                tokens += ["-row-mt", "1"]
            if kbps:
                tokens += ["-b:v", "%dk" % kbps]
            else:
                level = int(round(63 * (100 - quality) / 100.0))
                if encoder == "libvpx-vp9":
                    # Constant quality: the level alone decides.
                    tokens += ["-crf", str(level), "-b:v", "0"]
                else:
                    # VP8's constrained quality, under a ceiling of what the best is worth.
                    ceiling = int(0.3 * self.width * self.height * fps / 1000)
                    tokens += ["-crf", str(max(4, level)), "-b:v", "%dk" % ceiling]
        elif encoder == "libtheora":
            tokens += ["-b:v", "%dk" % kbps] if kbps else ["-q:v", "%g" % round(10 * quality / 100.0, 1)]
        elif encoder == "mjpeg":
            tokens += ["-q:v", str(max(2, min(31, int(round(31 - 29 * quality / 100.0)))))]
        else:
            estimate = int((0.02 + 0.28 * (quality / 100.0) ** 2) * self.width * self.height * fps / 1000.0)
            tokens += ["-b:v", "%dk" % (kbps or max(1, estimate))]
        for key, value in self.tags.items():
            tokens += ["-metadata", "%s=%s" % (key, value)]
        if CONTAINERS[self.container].get("faststart"):
            tokens += ["-movflags", "+faststart"]
        if self.live:
            tokens += ["-flush_packets", "1"]
            if FFMPEG_MUXERS[self.container] in ("matroska", "webm"):
                # A cluster closed every half second, and written as a stream
                # ('streamable=true' above): nothing gone back over.
                tokens += ["-cluster_time_limit", str(LIVE_CLUSTER_MS), "-live", "1"]
        tokens += ["-f", FFMPEG_MUXERS[self.container], self.output]
        return tokens

    def run(self, frames, log=None, prefix=()):
        """Encode 'prefix' and then 'frames' into the output file; '(prefix, frames)' written, as 'Pipeline.run'."""
        argv = self.argv()
        if log is not None:
            log(" ".join(argv))
        written = [0, 0]
        broken = False
        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors)
            assert process.stdin is not None
            try:
                for slot, source in ((0, prefix if self.prefix else ()), (1, frames)):
                    for frame in source:
                        try:
                            _hand_over(process.stdin, self._bytes(frame))
                        except (BrokenPipeError, OSError):
                            broken = True
                            break
                        written[slot] += 1
                    if broken:
                        break
            except BaseException:
                process.kill()
                process.wait()
                raise
            finally:
                try:
                    process.stdin.close()
                except (BrokenPipeError, OSError):
                    broken = True
            status = process.wait()
            errors.seek(0)
            said = errors.read().decode("utf-8", "replace")
        if status != 0 or broken:
            raise GStreamerError(
                "FFmpeg failed writing '%s' (exit status %s): %s" % (self.output, status, said.strip()[-2000:])
            )
        return tuple(written)


def _ffmpeg_discover(path):
    """'discover', asked of FFmpeg: what 'ffmpeg -i' says of the file, read the way the discoverer's text is."""
    try:
        run = subprocess.run([ffmpeg(), "-hide_banner", "-i", path], capture_output=True, timeout=300)
    except subprocess.SubprocessError as e:
        raise GStreamerError("Could not read '%s': %s" % (path, e)) from e
    text = run.stderr.decode("utf-8", "replace")
    duration = None
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if match:
        duration = int(match.group(1)) * 3600 + int(match.group(2)) * 60 + float(match.group(3))
    if duration is None and not re.search(r"Stream #", text):
        raise GStreamerError("Could not read '%s': %s" % (path, text.strip()[-500:]))
    size = re.search(r"Stream #[^\n]*Video:[^\n]*?(\d{2,5})x(\d{2,5})", text)
    # The tags as the discoverer prints them, so that 'parse_state' finds a
    # state written in a comment either way: 'comment: ...', one a line.
    tags = "\n".join(
        "%s: %s" % (key.strip().lower(), value.strip())
        for key, value in re.findall(r"^\s+(\w+)\s*:\s*(.*)$", text, re.MULTILINE)
    )
    return {
        "duration": duration,
        "video": bool(re.search(r"Stream #[^\n]*Video:", text)),
        "audio": bool(re.search(r"Stream #[^\n]*Audio:", text)),
        "text": tags,
        "width": int(size.group(1)) if size else None,
        "height": int(size.group(2)) if size else None,
    }


def _ffmpeg_frames(path, width, height, fps, limit=None, duration=None):
    """'decode_frames', by FFmpeg: scaled into 'width' by 'height' with bars, at 'fps', as many as the video lasts."""
    import numpy as np

    if duration is None:
        duration = _ffmpeg_discover(path)["duration"]
    if duration is not None:
        length = frames_in(duration, fps)
        limit = length if limit is None else min(limit, length)
    scale = "scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=%s" % (
        width,
        height,
        width,
        height,
        Pipeline(path, "mp4", width, height, fps).framerate(),
    )
    argv = [ffmpeg(), "-hide_banner", "-loglevel", "error", "-i", path, "-vf", scale, "-f", "rawvideo"]
    argv += ["-pix_fmt", "rgb24", "-"]
    size = width * height * 3
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors)
        assert process.stdout is not None
        count = 0
        ended = False
        try:
            while limit is None or count < limit:
                data = process.stdout.read(size)
                if len(data) < size:
                    ended = True
                    break
                count += 1
                yield np.frombuffer(data, dtype=np.uint8).reshape(height, width, 3)
        finally:
            stopped = not ended and process.poll() is None
            if stopped:
                process.kill()
            process.stdout.close()
            status = process.wait()
        if status != 0 and not stopped:
            errors.seek(0)
            raise GStreamerError(
                "Could not decode '%s': %s" % (path, errors.read().decode("utf-8", "replace").strip()[-1000:])
            )
