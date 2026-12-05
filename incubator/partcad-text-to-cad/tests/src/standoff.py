"""An M3 standoff."""

import build123d as bd
from cad import model


@model
def standoff_m3():
    body = bd.Cylinder(3, 10) - bd.Cylinder(1.5, 10)
    body.label = "standoff"
    body.color = "#d4af37"
    return body


if __name__ == "__main__":
    standoff_m3()
