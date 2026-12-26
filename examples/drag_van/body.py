# A delivery van's body, meeting the wind with its nose: it faces -X, so that a
# stream along +X comes from ahead. Millimetres, the front of the bumper at X = 0.
from build123d import *

roof_drop = 0.0  # how far the roof has come down at its rear edge
roof_taper = 1000.0  # over how much of its length

LENGTH, WIDTH = 5300.0, 1950.0
FLOOR, ROOF = 250.0, 2300.0

side = Polyline(
    (0, FLOOR),
    (0, 800),  # the bumper and the grille
    (250, 1050),  # the bonnet
    (900, 1250),  # the foot of the windscreen
    (1600, ROOF),
    (LENGTH - roof_taper, ROOF),
    (LENGTH, ROOF - roof_drop),
    (LENGTH, FLOOR),
    close=True,
)
body = extrude(Plane.XZ * make_face(side), WIDTH / 2, both=True)
# The corners the wind goes round: the nose's and the windscreen's, up both sides.
front = [
    edge
    for edge in body.edges()
    if edge.center().X < 1590 and abs(abs(edge.center().Y) - WIDTH / 2) < 1 and edge.center().Z > FLOOR + 1
]
show_object(fillet(front, 120))
