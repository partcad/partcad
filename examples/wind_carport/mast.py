# A sign on a square steel tube with a plate welded under it, standing on z = 0. The sign looks along X.
from build123d import *

height = 3000.0  # to the top of the sign
width = 60.0  # across the tube
wall = 4.0  # of the tube
side = 600.0  # of the sign, which is square

BASE = (Align.CENTER, Align.CENTER, Align.MIN)
tube = Box(width, width, height, align=BASE) - Box(width - 2 * wall, width - 2 * wall, height, align=BASE)
foot = Box(250, 250, 15, align=BASE)
sign = Pos(-width / 2 - 2, 0, height - side) * Box(4, side, side, align=BASE)
show_object(tube + foot + sign)
