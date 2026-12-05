"""The plate with two standoffs on it: an assembly that calls its parts, and reads a file of the project's."""

import json
from pathlib import Path

import build123d as bd
from cad import model
from plate import plate
from spec import THICKNESS
from standoff import standoff_m3

HERE = Path(__file__).resolve().parent
PITCH = model.param("pitch", 30.0, min=10, max=50, unit="mm")


@model(name="rig")
def assembly():
    lift = json.loads((HERE / "../data/layout.json").read_text())["lift"]
    base = plate().shape
    post = standoff_m3().shape
    z = (THICKNESS + post.bounding_box().size.Z) / 2 + lift
    left = bd.Pos(-PITCH / 2, 0, z) * post
    right = bd.Pos(PITCH / 2, 0, z) * post
    left.label, right.label = "standoff_left", "standoff_right"
    return bd.Compound(children=[base, left, right], label="assembly")


if __name__ == "__main__":
    assembly()
