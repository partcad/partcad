# The hull of a small boat of foam, open at the top: its bow at +X, its keel's line on Z = 0.
from build123d import *

length = 1200.0
beam = 260.0
depth = 220.0  # from the keel to the deck
side = 12.0  # how wide the deck is on either side of the cockpit, in mm


def section(x, half, chine, rise):
    # A hard-chined frame: the keel, the chine and the deck's edge, and their mirror image.
    points = [(0, rise), (0.85 * half, rise + chine), (half, depth), (-half, depth), (-0.85 * half, rise + chine)]
    return Plane((x, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0)) * make_face(Polyline(*points, close=True))


def room(x, half, floor):
    # What is open of it there: from the chine up, as wide as the deck beside it leaves.
    top, bottom = half - side, min(half - side, 0.85 * half - 16)
    points = [(top, depth + 1), (bottom, floor), (-bottom, floor), (-top, depth + 1)]
    return Plane((x, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0)) * make_face(Polyline(*points, close=True))


frames = [
    section(-length / 2, beam * 0.45, 60, 10),
    section(0, beam * 0.5, 70, 0),
    section(length * 0.3, beam * 0.38, 90, 5),
    section(length / 2, beam * 0.06, 110, 60),
]
hull = loft(frames, ruled=True)
# From 40 mm off the stern to a deck over the bow.
rooms = [room(40 - length / 2, beam * 0.453, 80), room(0, beam * 0.5, 80), room(length * 0.25, beam * 0.4, 100)]
show_object(hull - loft(rooms, ruled=True))
