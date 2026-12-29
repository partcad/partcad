from build123d import *

# The tip is at the origin and the handle is up.
with BuildPart() as screwdriver:
    Cone(1, 3, 6, align=(Align.CENTER, Align.CENTER, Align.MIN))
    with Locations((0, 0, 6)):
        Cylinder(3, 94, align=(Align.CENTER, Align.CENTER, Align.MIN))
    with Locations((0, 0, 100)):
        Cylinder(12, 80, align=(Align.CENTER, Align.CENTER, Align.MIN))

show_object(screwdriver)
