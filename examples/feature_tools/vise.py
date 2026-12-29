from build123d import *

# Two jaws, 30 mm apart, on a base.
with BuildPart() as vise:
    Box(60, 90, 25, align=(Align.CENTER, Align.CENTER, Align.MIN))
    with Locations((0, -22.5, 25), (0, 22.5, 25)):
        Box(60, 15, 30, align=(Align.CENTER, Align.CENTER, Align.MIN))

show_object(vise)
