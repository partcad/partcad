#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The workspace's directory here and the one on a server, each named as the other on the way (`partcad_client.remote.paths`).

Specification 26 of `docs/design/server.md`. Whether an end is Windows is read off its root and not off the machine this
runs on, so both pairs are tried on every platform.
"""

import json

import pytest

from partcad_client.remote.paths import MappedFrames, PathMap, answer_rewriter, at_home, request_rewriter
from partcad_utils.frame_stream import FrameError
from partcad_utils.framing import encode_message, message_at
from partcad_utils.server_policy import CLIENT_BOUNDS, CLIENT_OPTIONS

SERVER = "/var/lib/partcad/workspaces/robot"
POSIX = PathMap(["/home/ana/robot"], SERVER)
WINDOWS = PathMap(["C:\\Users\\Ana\\robot"], SERVER)


@pytest.mark.parametrize(
    "paths, here, there",
    [
        (POSIX, "/home/ana/robot", SERVER),
        (POSIX, "/home/ana/robot/arm/base v2.py", SERVER + "/arm/base v2.py"),
        (POSIX, "file:///home/ana/robot", "file://" + SERVER),
        (POSIX, "file:///home/ana/robot/a%20b", "file://" + SERVER + "/a%20b"),
        (WINDOWS, "C:\\Users\\Ana\\robot", SERVER),
        (WINDOWS, "C:\\Users\\Ana\\robot\\arm\\base v2.py", SERVER + "/arm/base v2.py"),
        (WINDOWS, "file:///C:/Users/Ana/robot/a%20b", "file://" + SERVER + "/a%20b"),
    ],
)
def test_a_path_into_the_workspace_is_the_server_s_there_and_the_user_s_here(paths, here, there):
    """In values, both ways: between POSIX and POSIX, and between Windows and POSIX."""
    assert paths.to_server(here) == there
    assert paths.to_local(there) == here
    nested = {"url": here, "deep": [{"output_dir": here}, 5, None, True], here: "a key is nobody's path"}
    assert paths.to_server(nested) == {
        "url": there,
        "deep": [{"output_dir": there}, 5, None, True],
        here: "a key is nobody's path",
    }


@pytest.mark.parametrize("spelt", ["c:\\users\\ana\\ROBOT\\x", "C:/Users/Ana/robot/x", "file:///c:/Users/Ana/robot/x"])
def test_a_windows_path_is_one_however_it_is_spelt(spelt):
    assert WINDOWS.to_server(spelt).endswith(SERVER + "/x")


@pytest.mark.parametrize(
    "text",
    [
        "/home/ana/robot-other/x",
        "/home/ana",
        "/etc/passwd",
        "/home/ana/robotics",
        "//pub/robot",
        "bolt;length=10",
        # What somebody wrote is theirs, and is not looked into on the way out.
        "see /home/ana/robot/x",
        "file:///home/ana/other",
        "https://example.com/home/ana/robot/x",
        "",
    ],
)
def test_what_is_not_a_path_into_the_workspace_goes_as_it_is(text):
    assert POSIX.to_server(text) == text


def test_a_message_names_the_user_s_own_file():
    """In the text of a log line, wherever the server's root is in it."""
    said = "Failed to load '%s/arm/base.py', line 3 (%s/partcad.yaml): %s." % (SERVER, SERVER, SERVER)
    assert POSIX.to_local(said) == (
        "Failed to load '/home/ana/robot/arm/base.py', line 3 (/home/ana/robot/partcad.yaml): /home/ana/robot."
    )
    assert WINDOWS.to_local(said) == (
        "Failed to load 'C:\\Users\\Ana\\robot\\arm\\base.py', line 3 (C:\\Users\\Ana\\robot\\partcad.yaml): "
        "C:\\Users\\Ana\\robot."
    )
    assert POSIX.to_local("open file://%s/a now" % SERVER) == "open file:///home/ana/robot/a now"
    assert WINDOWS.to_local("open file://%s/a now" % SERVER) == "open file:///C:/Users/Ana/robot/a now"
    # Another directory whose name begins the same, and the root at the end of a longer path.
    for text in (SERVER + "-old/x", SERVER + "2", "/mnt" + SERVER + "/x", SERVER + ".bak"):
        assert POSIX.to_local(text) == text


def test_a_server_on_this_very_machine_maps_nothing():
    paths = PathMap(["/w/robot"], "/w/robot")
    assert paths.identity
    body = b'{"params": {"path": "/w/robot/x"}}'
    assert request_rewriter(paths)(body) is body


def test_the_credentials_of_this_machine_stay_on_it():
    """A server takes only what a request is about, so nothing else of the configuration is sent to one."""
    config = {key: 1 for key in (*CLIENT_OPTIONS, *CLIENT_BOUNDS)}
    secret = {"git.auth": {"github.com": {"password": "s"}}, "remoteSandboxToken": "s", "cacheS3Bucket": "s"}
    params = {
        "url": "file:///x",
        "userConfig": {**config, **secret, "internalStateDir": "/s"},
        "telemetry": {"env": "s"},
    }
    assert at_home(params) == {"url": "file:///x", "userConfig": config}
    assert "userConfig" in params and "git.auth" in params["userConfig"]
    for other in ([1], None, {"a": 1}, {"userConfig": None}):
        assert at_home(other) == other


@pytest.mark.parametrize("step", [1, 17, 1 << 20])
def test_a_frame_is_mapped_and_its_attachments_are_not_looked_into(step):
    marked = (SERVER + "/x").encode()
    messages = [
        {"jsonrpc": "2.0", "method": "log", "params": {"message": "in %s/x" % SERVER}},
        {"jsonrpc": "2.0", "id": 1, "result": {"path": SERVER + "/ünï", "content": marked, "again": b"\r\n\r\n"}},
        {"jsonrpc": "2.0", "id": 2, "result": None},
    ]
    frames = [b"".join(encode_message(message, attachments=True)) for message in messages]
    stream = b"".join(frames)
    mapped = MappedFrames(answer_rewriter(POSIX))
    out = b"".join(b"".join(mapped.feed(stream[at : at + step])) for at in range(0, len(stream), step))
    at, read = 0, []
    while at < len(out):
        message, at = message_at(out, at)
        read.append(message)
    assert read[0]["params"]["message"] == "in /home/ana/robot/x"
    assert read[1]["result"] == {"path": "/home/ana/robot/ünï", "content": marked, "again": b"\r\n\r\n"}
    # What there is nothing to map in passes byte for byte.
    assert out.endswith(frames[2])


def test_a_request_keeps_its_headers():
    sent = b"".join(
        encode_message({"id": 1, "method": "m", "params": {"path": "/home/ana/robot/x"}}, accept_attachments=True)
    )
    (out,) = MappedFrames(request_rewriter(POSIX)).feed(sent)
    head, body = out.split(b"\r\n\r\n", 1)
    assert b"Accept-Attachments: 1" in head and b"Content-Length: %d" % len(body) in head
    assert json.loads(body)["params"] == {"path": SERVER + "/x"}
    plain = b"".join(encode_message({"id": 1, "method": "m", "params": {"path": "x"}}))
    assert b"".join(MappedFrames(request_rewriter(POSIX)).feed(plain)) == plain


def test_a_string_json_cannot_carry_in_utf_8_arrives_as_it_was():
    message = {"id": 1, "result": [SERVER + "/x", "\ud800"]}
    out = b"".join(MappedFrames(answer_rewriter(POSIX)).feed(b"".join(encode_message(message))))
    assert message_at(out)[0]["result"] == ["/home/ana/robot/x", "\ud800"]


def test_what_is_not_the_protocol_is_not_guessed_at():
    with pytest.raises(FrameError):
        list(MappedFrames(answer_rewriter(POSIX)).feed(b"HTTP/1.1 200 OK\r\n\r\n"))
