from build123d import *

# A base with a plate on it, and a gantry with a head over the plate.
with BuildPart() as printer:
    Box(320, 320, 30, align=(Align.CENTER, Align.CENTER, Align.MIN))
    with Locations((0, 0, 30)):
        Box(230, 230, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
    with Locations((-145, 0, 30), (145, 0, 30)):
        Box(20, 30, 330, align=(Align.CENTER, Align.CENTER, Align.MIN))
    with Locations((0, 0, 340)):
        Box(310, 30, 20, align=(Align.CENTER, Align.CENTER, Align.MIN))
    with Locations((0, 0, 290)):
        Box(40, 40, 60, align=(Align.CENTER, Align.CENTER, Align.MIN))

show_object(printer)
