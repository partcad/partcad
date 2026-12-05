"""A base plate, its thickness the project's."""

import build123d as bd
from cad import model
from spec import THICKNESS


@model
def plate():
    body = bd.Box(60, 40, THICKNESS)
    body.label = "plate"
    body.color = "#c0c0c0"
    return body


if __name__ == "__main__":
    plate()
