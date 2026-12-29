#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Rendering the log display on the daemon, for clients that cannot.

The CLI receives structured events and replays them through
`logging_ansi_terminal`, which owns the colours and the multi-line progress
footer. The VS Code extension is TypeScript and cannot host that state machine,
so it printed `LEVEL: message` in one colour and dropped every process/action
marker -- and the alternative was a second implementation of the footer in
another language.

A client asks for `log.mode {"ansi": true}` once, on connecting, and from then
on its log events arrive already drawn. What is covered here is that the drawing
is the CLI's own, that asking turns the structured stream *off* rather than
doubling it, and that one connection's footer cannot reach another's terminal.
"""

import logging

from partcad_utils.logging_ansi_render import AnsiEventRenderer, event_to_record

ESC = chr(27)


def render(events):
    """Feed events to a renderer and return everything it drew."""
    drawn = []
    renderer = AnsiEventRenderer(drawn.append)
    for event in events:
        renderer.handle(event)
    renderer.close()
    return "".join(drawn)


def test_a_log_record_is_drawn_with_its_level_colour():
    out = render([{"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "hello"}])
    assert "hello" in out
    # COLOR_INFO, the green+bold the CLI prefixes an INFO line with.
    assert ESC + "[92m" + ESC + "[1m" in out
    assert "INFO:" in out


def test_the_message_is_not_read_as_a_format_string():
    """A '%' in a log line must survive: it arrives as data, not as a template."""
    out = render([{"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "100% of 5 %s done"}])
    assert "100% of 5 %s done" in out


def test_a_process_draws_the_progress_footer():
    out = render(
        [
            {"kind": "process_start", "op": "Load", "package": "//pub", "item": None},
            {"kind": "action_start", "op": "Fetch", "package": "//pub", "item": "index"},
            {"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "working"},
        ]
    )
    # The footer: the "[ running / total ]" line, the action beneath it, and the
    # no-wrap guard around them.
    assert "[ 1 / 1 ]" in out
    assert "Load" in out and "//pub:index" in out
    assert ESC + "[?7l" in out and ESC + "[?7h" in out


def test_the_footer_is_erased_before_the_next_line_is_written():
    """The redraw is cursor-relative: up one line and erase, once per footer line."""
    out = render(
        [
            {"kind": "process_start", "op": "Load", "package": "//pub", "item": None},
            {"kind": "action_start", "op": "Fetch", "package": "//pub", "item": "index"},
            {"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "working"},
        ]
    )
    assert ESC + "[1A" + ESC + "[2K" in out


def test_a_process_that_ends_takes_its_footer_with_it():
    out = render(
        [
            {"kind": "process_start", "op": "Load", "package": "//pub", "item": None},
            {"kind": "process_end", "op": "Load", "package": "//pub", "item": None},
        ]
    )
    # Nothing of the footer is left behind: the last thing drawn is the erase.
    assert out.endswith(ESC + "[2K") or out == ""


def test_an_unknown_event_is_not_drawn():
    assert render([{"kind": "items", "packages": []}]) == ""
    assert event_to_record({"kind": "stats"}) is None


def test_two_renderers_keep_their_own_footers():
    """One per connection: the footer erases by cursor position, so a shared
    renderer would have each client erasing lines from the other's terminal."""
    first, second = [], []
    a = AnsiEventRenderer(first.append)
    b = AnsiEventRenderer(second.append)
    a.handle({"kind": "process_start", "op": "Load", "package": "//a", "item": None})
    a.handle({"kind": "action_start", "op": "Fetch", "package": "//a", "item": "x"})
    a.handle({"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "a"})
    b.handle({"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "b"})
    a.close()
    b.close()

    # The second renderer never started a process, so it has no footer to erase
    # and must not emit the cursor movements the first one does.
    assert ESC + "[1A" in "".join(first)
    assert ESC + "[1A" not in "".join(second)
    assert "a" in "".join(first) and "b" in "".join(second)


# ---------------------------------------------------------------------------
# The transport half: asking replaces the structured stream, it does not add to
# it. Sending both would double the traffic and give the client two renderings
# of the same line to reconcile.
# ---------------------------------------------------------------------------

import base64
import io

from partcad_service_json_rpc.transport import stdio
from partcad_utils.framing import read_message, write_message


class _Emitter:
    """The bit of the session the transport binds a sink to."""

    def __init__(self):
        self.sink = None

    def set_sink(self, sink):
        self.sink = sink

    def emit(self, event, payload=None):
        if self.sink is not None:
            self.sink(event, payload)


class _Session:
    def __init__(self):
        self.emitter = _Emitter()


def _serve(requests, handler):
    """Run the stdio transport over in-memory streams and return what it wrote."""
    inbound = io.BytesIO()
    for request in requests:
        write_message(inbound, request)
    inbound.seek(0)
    outbound = io.BytesIO()
    stdio.serve(inbound, outbound, _Session(), {"speak": handler})
    outbound.seek(0)

    messages = []
    while True:
        message = read_message(outbound)
        if message is None:
            return messages
        messages.append(message)


def _speak(session, params):
    session.emitter.emit("log", {"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "hello"})
    return {"said": True}


def test_without_asking_the_client_gets_the_structured_records():
    messages = _serve([{"jsonrpc": "2.0", "id": 1, "method": "speak", "params": {}}], _speak)
    methods = [m.get("method") for m in messages if "method" in m]
    assert methods == ["log"]


def test_asking_for_ansi_replaces_the_records_with_the_drawing():
    messages = _serve(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"ansi": True}},
            {"jsonrpc": "2.0", "id": 2, "method": "speak", "params": {}},
        ],
        _speak,
    )
    assert {"jsonrpc": "2.0", "id": 1, "result": {"ansi": True}} in messages

    methods = [m.get("method") for m in messages if "method" in m]
    assert "log" not in methods, "the structured stream must stop, not run beside the drawing"
    assert "terminal" in methods

    # A client that did not say it reads text is one from before, and reads base64.
    drawn = "".join(
        base64.b64decode(m["params"]["line"]).decode("utf-8") for m in messages if m.get("method") == "terminal"
    )
    assert "hello" in drawn
    assert ESC + "[92m" in drawn, "the drawing carries the colours, which the records did not"


def test_a_client_that_reads_text_gets_the_drawing_as_text():
    """No base64: JSON carries any string, the escape characters included."""
    messages = _serve(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"ansi": True, "text": True}},
            {"jsonrpc": "2.0", "id": 2, "method": "speak", "params": {}},
        ],
        _speak,
    )
    assert {"jsonrpc": "2.0", "id": 1, "result": {"ansi": True, "text": True}} in messages

    pieces = [m["params"] for m in messages if m.get("method") == "terminal"]
    assert pieces and all(set(piece) == {"text"} for piece in pieces)
    drawn = "".join(piece["text"] for piece in pieces)
    assert "hello" in drawn
    assert ESC + "[92m" in drawn


def test_text_is_not_promised_to_a_client_that_turned_the_drawing_off():
    messages = _serve(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"ansi": False, "text": True}},
            {"jsonrpc": "2.0", "id": 2, "method": "speak", "params": {}},
        ],
        _speak,
    )
    assert {"jsonrpc": "2.0", "id": 1, "result": {"ansi": False}} in messages
    assert [m.get("method") for m in messages if "method" in m] == ["log"]


def _speak_and_work(session, params):
    """A request that logs at every level, and runs a process with an action in it."""
    say = session.emitter.emit
    say("log", {"kind": "process_start", "op": "Inspect", "package": "//p", "item": "bracket"})
    say("log", {"kind": "action_start", "op": "Render", "package": "//p", "item": "bracket"})
    for levelno, levelname in ((logging.DEBUG, "DEBUG"), (logging.INFO, "INFO")):
        say("log", {"kind": "log", "levelno": levelno, "levelname": levelname, "message": levelname.lower()})
    for levelno, levelname in ((logging.WARNING, "WARNING"), (logging.ERROR, "ERROR")):
        say("log", {"kind": "log", "levelno": levelno, "levelname": levelname, "message": levelname.lower()})
    say("log", {"kind": "action_end", "op": "Render", "package": "//p", "item": "bracket"})
    say("log", {"kind": "process_end", "op": "Inspect", "package": "//p", "item": "bracket"})
    return {"said": True}


def test_events_beside_the_drawing_are_the_progress_markers_and_the_warnings():
    """What a client shows on its own besides the drawing: what is running, and what went wrong.

    The VS Code extension draws the banners of the Digital Thread and its
    notifications from these; the rest of the records are in the drawing, and
    are not sent twice.
    """
    messages = _serve(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"ansi": True, "text": True, "events": True}},
            {"jsonrpc": "2.0", "id": 2, "method": "speak", "params": {}},
        ],
        _speak_and_work,
    )
    assert {"jsonrpc": "2.0", "id": 1, "result": {"ansi": True, "text": True, "events": True}} in messages

    beside = [m["params"] for m in messages if m.get("method") == "log"]
    assert [event["kind"] for event in beside] == [
        "process_start",
        "action_start",
        "log",
        "log",
        "action_end",
        "process_end",
    ]
    assert [event["levelname"] for event in beside if event["kind"] == "log"] == ["WARNING", "ERROR"]
    # And the drawing still has every one of them, the info line included.
    drawn = "".join(m["params"]["text"] for m in messages if m.get("method") == "terminal")
    assert "info" in drawn and "warning" in drawn and "error" in drawn


def test_events_are_not_promised_without_the_drawing():
    """A connection that gets no drawing gets every structured event already: nothing to promise."""
    messages = _serve(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"ansi": False, "events": True}},
            {"jsonrpc": "2.0", "id": 2, "method": "speak", "params": {}},
        ],
        _speak_and_work,
    )
    assert {"jsonrpc": "2.0", "id": 1, "result": {"ansi": False}} in messages
    assert len([m for m in messages if m.get("method") == "log"]) == 8


def test_the_mode_can_be_turned_back_off():
    messages = _serve(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"ansi": True}},
            {"jsonrpc": "2.0", "id": 2, "method": "log.mode", "params": {"ansi": False}},
            {"jsonrpc": "2.0", "id": 3, "method": "speak", "params": {}},
        ],
        _speak,
    )
    assert {"jsonrpc": "2.0", "id": 2, "result": {"ansi": False}} in messages
    methods = [m.get("method") for m in messages if "method" in m]
    assert "log" in methods and "terminal" not in methods


def test_array_params_are_refused_rather_than_ending_the_connection():
    """`log.mode` bypasses the dispatcher, so it does its own parameter check.

    JSON-RPC allows `params` to be an array. `.get` on a list raises, and the
    transports catch neither -- the socket handler would drop the connection and
    the stdio loop would exit, both instead of answering the request.
    """
    messages = _serve(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": ["ansi"]},
            {"jsonrpc": "2.0", "id": 2, "method": "speak", "params": {}},
        ],
        _speak,
    )

    errors = [m for m in messages if m.get("id") == 1 and "error" in m]
    assert errors, f"expected an error for array params, got {messages}"
    assert errors[0]["error"]["code"] == -32602

    # And the connection is still serving: the request after it was answered.
    assert any(m.get("id") == 2 for m in messages), "the transport stopped instead of carrying on"


def test_absent_params_are_allowed():
    """`log.mode` with no params at all means "not ansi", not a protocol error."""
    messages = _serve([{"jsonrpc": "2.0", "id": 1, "method": "log.mode"}], _speak)
    assert {"jsonrpc": "2.0", "id": 1, "result": {"ansi": False}} in messages


def test_an_action_ended_twice_is_reported_rather_than_waited_on_forever():
    """The daemon drives the renderer synchronously, from the thread that logged.

    So whatever the renderer itself logs comes straight back into it on that same
    thread. It used to report an action ending with nothing open under its key
    while holding its own lock, and the report waited for that lock for good -- and
    with it the event loop of the request being served, which is how a daemon
    rendering an assembly instruction book for the IDE stopped answering anybody,
    using no CPU at all. Two actions open under one key are what makes an end find
    nothing, and 'tests/conftest.py' fails a test that opens them; this is about
    the renderer surviving one that does anyway.
    """
    import threading

    from partcad_utils import logging_remote_server

    drawn = []
    renderer = AnsiEventRenderer(drawn.append)
    # Wired as 'Session' wires it for a connection that asked for ANSI.
    logging_remote_server.init(renderer.handle)
    try:

        def overlap():
            logging_remote_server._action_start("BoundingBox", "//pkg", "screw")
            logging_remote_server._action_start("BoundingBox", "//pkg", "screw")
            logging_remote_server._action_end("BoundingBox", "//pkg", "screw")
            logging_remote_server._action_end("BoundingBox", "//pkg", "screw")

        thread = threading.Thread(target=overlap, daemon=True)
        thread.start()
        thread.join(timeout=10)
        assert not thread.is_alive(), "the renderer deadlocked on its own report"
    finally:
        logging_remote_server.fini()
        renderer.close()

    assert "action_key not found: BoundingBox-//pkg:screw" in "".join(drawn)


# ---------------------------------------------------------------------------
# How far an action has got, and a process inside a process
# ---------------------------------------------------------------------------


def test_an_action_that_says_how_far_it_has_got_shows_it_on_its_line():
    out = render(
        [
            {"kind": "process_start", "op": "Open", "package": "cube.step", "item": "freecad"},
            {"kind": "action_start", "op": "Download", "package": "linuxserver/freecad:latest", "item": None},
            {
                "kind": "action_progress",
                "op": "Download",
                "package": "linuxserver/freecad:latest",
                "item": None,
                "progress": 0.426,
            },
            {"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "working"},
        ]
    )
    # Between the action's name and what it works on, rounded down: 42.6% is not done to 43%.
    assert "[Download]" + ESC + "[0m [42%] linuxserver/freecad:latest [" in out


def test_an_action_that_says_nothing_about_progress_has_no_percentage():
    out = render(
        [
            {"kind": "process_start", "op": "Load", "package": "//pub", "item": None},
            {"kind": "action_start", "op": "Fetch", "package": "//pub", "item": "index"},
            {"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "working"},
        ]
    )
    assert "[Fetch]" + ESC + "[0m //pub:index [" in out
    assert "%]" not in out


def test_progress_after_its_action_ended_is_nothing():
    """A report can arrive just after the end of what it is about; it has no line to go on."""
    out = render(
        [
            {"kind": "process_start", "op": "Open", "package": "cube.step", "item": None},
            {"kind": "action_start", "op": "Download", "package": "img", "item": None},
            {"kind": "action_end", "op": "Download", "package": "img", "item": None},
            {"kind": "action_progress", "op": "Download", "package": "img", "item": None, "progress": 1.0},
            {"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "after"},
        ]
    )
    assert "after" in out
    assert "[100%]" not in out


def test_a_process_inside_a_process_is_one_of_its_lines():
    """`pc ide open` holds its process open while the daemon's own is forwarded into it.

    It used to raise "nested processes" from the renderer -- on the CLI, inside
    the thread that writes every log line, so everything after it was lost.
    """
    out = render(
        [
            {"kind": "process_start", "op": "Open", "package": "cube.step", "item": "blender"},
            {"kind": "process_start", "op": "Convert", "package": "adhoc", "item": None},
            {"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "converting"},
            {"kind": "process_end", "op": "Convert", "package": "adhoc", "item": None},
            {"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "converted"},
            {"kind": "process_end", "op": "Open", "package": "cube.step", "item": "blender"},
        ]
    )
    converting = out[out.index("converting") : out.index("converted")]
    # The outer process heads the footer, and the inner one is a line of it.
    assert "Open" in converting and "cube.step:blender" in converting
    assert "[Convert]" + ESC + "[0m adhoc [" in converting
    after = out[out.index("converted") :]
    assert "[Convert]" not in after
    assert "[ 0 / 1 ]" in after


def test_ending_the_outer_process_ends_what_was_open_inside_it():
    drawn = []
    renderer = AnsiEventRenderer(drawn.append)
    for event in (
        {"kind": "process_start", "op": "Open", "package": "cube.step", "item": None},
        {"kind": "process_start", "op": "InitCtx", "package": "/w", "item": None},
        {"kind": "process_end", "op": "Open", "package": "cube.step", "item": None},
        # A process after it is a process of its own, not a line of one that ended.
        {"kind": "process_start", "op": "Render", "package": "//pub", "item": None},
        {"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "next"},
    ):
        renderer.handle(event)
    renderer.close()
    after = "".join(drawn)
    after = after[after.index("next") :]
    assert "Render" in after and "InitCtx" not in after
    assert "[ 0 / 0 ]" in after


def test_progress_survives_the_trip_from_the_daemon():
    """The server writes it into the event, and the renderer reads it back off the record."""
    from partcad_utils import logging_remote_server

    record = logging.LogRecord("partcad", logging.CRITICAL, "", 0, "", (), None)
    record.pc_event, record.op, record.package, record.item, record.progress = (
        "action_progress",
        "Download",
        "img",
        None,
        0.5,
    )
    event = logging_remote_server.record_to_event(record)
    assert event == {"kind": "action_progress", "op": "Download", "package": "img", "item": None, "progress": 0.5}
    assert event_to_record(event).progress == 0.5
