# A wheel, standing on Z = 0 on the flat its load presses into the tyre.
from build123d import *

RADIUS, WIDTH, FLAT = 340.0, 215.0, 5.0

wheel = Pos(0, 0, RADIUS - FLAT) * Rot(90, 0, 0) * Cylinder(RADIUS, WIDTH)
show_object(wheel - Pos(0, 0, -50) * Box(1000, 1000, 100))
