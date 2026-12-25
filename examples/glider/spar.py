# Half of the wing's spar: a round rod from the middle of the glider to where its half of the lift acts, along Y.
from build123d import *

diameter = 4.0
length = 320.0

show_object(Plane.XZ.offset(-length) * extrude(Circle(diameter / 2), amount=length))
