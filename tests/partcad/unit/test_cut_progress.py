#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A long section cut says what it cuts and how long it may take (review R3 of the N re-check).

A section through the every-stop file was 57 s of silence before its refusal:
46 s of it the cut. The drawing process says what it cuts before it starts,
beside the file it writes ('result_prepare._cut_told'); the daemon reads that as
it waits ('cae._cut_watched'), says a long cut's line and opens a window sized
by it, so that a client waits for it rather than its default. What is pinned
here is the daemon's half, through the log hook the daemon forwards to its
client; 'test_cae_result_reader.py' pins that the cut is held to its bounds
before it is told.
"""

import asyncio
import json
import logging
import os

import pytest

from partcad import cae
from partcad_utils import logging_remote_server, timeouts


@pytest.fixture
def announced(caplog):
    """Everything the daemon's log hook would send a client, in order, its INFO lines among it."""
    events = []
    logging_remote_server.init(events.append)
    try:
        with caplog.at_level(logging.INFO, logger="partcad"):
            yield events
    finally:
        logging_remote_server.fini()


class _Shape:
    project_name = "//pub/beam"
    name = "beam"


async def _cutting(progress, counts, pause=0.8):
    """A drawing process that says what it cuts, as 'result_prepare' does, then takes its time."""
    with open(progress + ".partial", "w", encoding="utf-8") as f:
        json.dump({"cutting": counts}, f)
    os.replace(progress + ".partial", progress)
    await asyncio.sleep(pause)
    return {"success": True, "prepared": {}}


def test_a_long_cut_says_what_it_cuts_and_waits_for_it_in_a_window_of_its_own(tmp_path, announced):
    progress = str(tmp_path / ".client.glb.progress")
    counts = {"points": 16, "triangles": 7_000_000, "cells": 0, "corners": 0, "attributes": 32}
    answer = asyncio.run(cae._cut_watched(_cutting(progress, counts), progress, _Shape()))
    assert answer == {"success": True, "prepared": {}}
    said = [e["message"] for e in announced if e["kind"] == "log"]
    assert said.count("//pub/beam:beam: cutting a section of its result's 7000000 triangles") == 1, said
    windows = [
        (e["kind"], e[timeouts.SECONDS], e.get(timeouts.REASON)) for e in announced if e["kind"] in timeouts.KINDS
    ]
    # Twice what seven million take at a hundred thousand a second.
    assert windows == [
        (timeouts.START, 140.0, "cutting a section of 7000000 triangles"),
        (timeouts.END, 140.0, "cutting a section of 7000000 triangles"),
    ], windows
    # What it wrote is gone once it is over.
    assert not os.path.exists(progress)


def test_a_solid_cut_says_its_cells_and_a_short_one_or_a_silent_one_says_nothing(tmp_path, announced):
    progress = str(tmp_path / ".client.glb.progress")
    solid = {"points": 1_032_593, "triangles": 124_584, "cells": 1_000_000, "corners": 8_000_000}
    asyncio.run(cae._cut_watched(_cutting(progress, solid), progress, _Shape()))
    said = [e["message"] for e in announced if e["kind"] == "log"]
    assert "//pub/beam:beam: cutting a section of its result's 124584 triangles and 1000000 cells" in said, said
    # Twice 1.1 million at a hundred thousand a second is 22 s: never under a minute.
    starts = [e[timeouts.SECONDS] for e in announced if e["kind"] == timeouts.START]
    assert starts == [cae.CUT_WINDOW_MIN_SECONDS], starts
    del announced[:]

    # A cut of a few thousand triangles - a slider moved in the Analysis tab - says nothing, and waits in no window.
    asyncio.run(cae._cut_watched(_cutting(progress, {"triangles": 5_000, "cells": 0}), progress, _Shape()))
    # Nor does one whose sandbox shares no files with this machine, and writes nothing here.
    asyncio.run(cae._cut_watched(asyncio.sleep(0.8, result={"success": True}), progress, _Shape()))
    assert [e for e in announced if e["kind"] == "log" or e["kind"] in timeouts.KINDS] == []
    assert not os.path.exists(progress)
