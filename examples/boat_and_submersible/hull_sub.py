# The pressure hull of a submersible: a tube with a round end on either side, along X.
from build123d import *

length = 900.0  # over the ends
radius = 100.0
wall = 6.0


def capsule(r, reach):
    middle = Cylinder(r, reach - 2 * r, rotation=(0, 90, 0))
    return middle + Pos(reach / 2 - r, 0, 0) * Sphere(r) + Pos(r - reach / 2, 0, 0) * Sphere(r)


show_object(capsule(radius, length) - capsule(radius - wall, length - 2 * wall))
