# A post: a square steel tube with a plate welded on either end, standing on z = 0.
from build123d import *

length = 2300.0  # of the post, its plates with it
width = 120.0  # across the tube
wall = 4.0  # of the tube
plate = 10.0  # the thickness of a plate

BASE = (Align.CENTER, Align.CENTER, Align.MIN)
tube = Box(width, width, length, align=BASE) - Box(width - 2 * wall, width - 2 * wall, length, align=BASE)
foot = Box(width + 100, width + 100, plate, align=BASE)
show_object(tube + foot + Pos(0, 0, length - plate) * foot)
