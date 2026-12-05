"""A bracket in two configurations, as text-to-cad's skill writes one: a tunable width, and a wide variant."""

import build123d as bd
from cad import model

WIDTH = model.param("width", 40.0, min=10, max=100, unit="mm")
THICKNESS = 6.0
BORE = 8.0


def bracket_body(width, thickness, bore):
    body = bd.Box(width, 20, thickness) - bd.Cylinder(bore / 2, thickness)
    body.label = "bracket"
    body.color = "#4a6fa5"
    return body


@model
def bracket():
    return bracket_body(WIDTH, THICKNESS, BORE)


@model
def bracket_wide():
    return bracket_body(60, THICKNESS, BORE)


if __name__ == "__main__":
    bracket()
    bracket_wide()
