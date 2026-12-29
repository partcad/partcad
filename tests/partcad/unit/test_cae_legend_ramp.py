#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The Analysis tabs draw the colour bar beside a result in PartCAD's ramp: their copy of it is the ramp."""

import os
import re
import sys

import partcad as pc

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import cae_support  # noqa: E402

LEGEND = os.path.join(os.path.dirname(__file__), "..", "..", "..", "ide", "vscode", "src", "webview", "caeLegend.ts")


def test_the_tab_s_ramp_is_the_one_results_are_coloured_in():
    with open(LEGEND, encoding="utf-8") as f:
        source = f.read()
    block = re.search(r"export const RAMP[^=]*=\s*\[(.*?)\];", source, re.S).group(1)
    stops = [tuple(float(c) for c in stop.split(",")) for stop in re.findall(r"\[([^\[\]]+)\]", block)]
    assert stops == [tuple(stop) for stop in cae_support._RAMP]  # pylint: disable=protected-access
