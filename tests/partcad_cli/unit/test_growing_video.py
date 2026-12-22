#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The client's copy of a video drawn beside a run ('exported.Growing'): written where each piece says, cut at the end (W2)."""

import base64

from partcad_cli.click import exported
from partcad_utils import feed


def _piece(offset, data, name="run.webm"):
    return feed.event(feed.VIDEO_EVENT, name=name, offset=offset, data=base64.b64encode(data).decode("ascii"))


def _end(size, name="run.webm"):
    return feed.event(feed.END_EVENT, frames=3, error=None, name=name, video_size=size)


def test_a_piece_sent_again_goes_back_over_what_came_and_the_end_cuts_the_file(tmp_path):
    growing = exported.Growing(str(tmp_path))
    for event in (_piece(0, b"HEADER??"), _piece(8, b"cluster-1"), _piece(17, b"cluster-2+index")):
        growing.event("log", event)
    # The muxer went back over its header, and wrote less at the end than it first did.
    growing.event("log", _piece(6, b"OK"))
    growing.event("log", _end(24))
    growing.close()
    assert (tmp_path / "run.webm").read_bytes() == b"HEADEROKcluster-1cluster"


def test_a_piece_past_what_came_is_a_piece_lost_and_nothing_more_is_written(tmp_path):
    growing = exported.Growing(str(tmp_path))
    growing.event("log", _piece(0, b"abc"))
    growing.event("log", _piece(10, b"far"))
    growing.event("log", _piece(3, b"def"))
    growing.event("log", _end(2))
    growing.close()
    assert (tmp_path / "run.webm").read_bytes() == b"abc"


def test_an_end_naming_nothing_written_or_no_size_changes_nothing(tmp_path):
    growing = exported.Growing(str(tmp_path))
    growing.event("log", _piece(0, b"abcdef"))
    for event in (
        _end(2, name="other.webm"),
        feed.event(feed.END_EVENT, frames=3, error=None),
        _end(-1),
        _end(True),
        _end(2, name="../run.webm"),
    ):
        growing.event("log", event)
    growing.close()
    assert (tmp_path / "run.webm").read_bytes() == b"abcdef"


def test_a_video_growing_here_is_what_a_first_ctrl_c_waits_for_until_its_end_comes(tmp_path):
    """Review G2 of the D re-check: 'pc qual sim render' left the moment it was stopped, with a video that said no length.

    'closing' is what the client waits for after a first Ctrl-C: nothing
    before any piece came - there is no video to close - and nothing once the
    end of the one that grows here came.
    """
    growing = exported.Growing(str(tmp_path))
    assert growing.closing() is None
    growing.event("log", _end(0, name="other.webm"))
    assert growing.closing() is None
    growing.event("log", _piece(0, b"HEADER"))
    assert growing.closing() == exported.Growing.CLOSING
    assert "Ctrl-C again" in growing.closing()
    # Another video's end is not this one's.
    growing.event("log", _end(6, name="other.webm"))
    assert growing.closing() == exported.Growing.CLOSING
    growing.event("log", _end(6))
    assert growing.closing() is None
    growing.close()
    assert (tmp_path / "run.webm").read_bytes() == b"HEADER"


def test_what_is_no_piece_of_a_video_is_passed_over_and_nothing_is_written(tmp_path):
    growing = exported.Growing(str(tmp_path))
    good = base64.b64encode(b"webm").decode("ascii")
    for method, params in [
        ("progress", _piece(0, b"webm")),
        ("log", "not a mapping"),
        ("log", feed.event(feed.START_EVENT, frames=3)),
        ("log", feed.event(feed.VIDEO_EVENT, name=".hidden.webm", offset=0, data=good)),
        ("log", feed.event(feed.VIDEO_EVENT, name="a/b.webm", offset=0, data=good)),
        ("log", feed.event(feed.VIDEO_EVENT, name="x" * 300, offset=0, data=good)),
        ("log", feed.event(feed.VIDEO_EVENT, name="run.webm", offset=True, data=good)),
        ("log", feed.event(feed.VIDEO_EVENT, name="run.webm", offset=-1, data=good)),
        ("log", feed.event(feed.VIDEO_EVENT, name="run.webm", offset=0, data="not base64!")),
        ("log", feed.event(feed.VIDEO_EVENT, name="run.webm", offset=0)),
        # A first piece that is not the file's beginning: nothing to put it after.
        ("log", _piece(4, b"late")),
    ]:
        growing.event(method, params)
    assert growing.files == {} and sorted(p.name for p in tmp_path.iterdir()) == []
    growing.close()


def test_a_video_that_cannot_be_written_here_is_a_video_lost_and_nothing_more(tmp_path):
    growing = exported.Growing(str(tmp_path / "not-there"))
    growing.event("log", _piece(0, b"webm"))
    assert growing.files == {"run.webm": False}
    growing.event("log", _piece(4, b"more"))
    growing.event("log", _end(8))
    assert growing.files == {"run.webm": False} and growing.closing() is None
    growing.close()
