from build123d import *

# An M3 x 8 mm pan head screw with a No. 2 Phillips recess. The underside of its
# head is at Z = 0 and its shank points down; its thread is not drawn, so the
# shank is as thick as the hole a thread is cut into.
with BuildPart() as screw:
    Cylinder(2.8, 2.4, align=(Align.CENTER, Align.CENTER, Align.MIN))
    fillet(screw.edges().group_by(Axis.Z)[-1], 1)
    Cylinder(1.25, 8, align=(Align.CENTER, Align.CENTER, Align.MAX))
    # The recess: a cross that narrows on the way in.
    for angle in (0, 90):
        with BuildSketch(Plane.XY.offset(2.4).rotated((0, 0, angle))):
            Rectangle(3.2, 0.8)
        with BuildSketch(Plane.XY.offset(0.6).rotated((0, 0, angle))):
            Rectangle(1.2, 0.5)
        loft(mode=Mode.SUBTRACT)

show_object(screw)
