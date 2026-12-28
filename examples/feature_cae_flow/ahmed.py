# The Ahmed body with its 25 degree slant: a car reduced to what its drag comes from.
# Its nose is at X = 0 and it stands 50 mm over the road, with no stilts under it.
import math

from build123d import *

LENGTH, WIDTH, HEIGHT = 1044.0, 389.0, 288.0
CLEARANCE = 50.0
NOSE_RADIUS = 100.0
SLANT_LENGTH, SLANT = 222.0, 25.0

body = Pos(LENGTH / 2, 0, CLEARANCE + HEIGHT / 2) * Box(LENGTH, WIDTH, HEIGHT)
body = fillet(body.faces().sort_by(Axis.X)[0].edges(), NOSE_RADIUS)

run = SLANT_LENGTH * math.cos(math.radians(SLANT))
fall = SLANT_LENGTH * math.sin(math.radians(SLANT))
roof = CLEARANCE + HEIGHT
past = 10.0
off = Polyline(
    (LENGTH - run, roof),
    (LENGTH + past, roof - fall - past * math.tan(math.radians(SLANT))),
    (LENGTH + past, roof + past),
    (LENGTH - run, roof + past),
    close=True,
)
show_object(body - extrude(Plane.XZ * make_face(off), WIDTH, both=True))
