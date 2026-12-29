from build123d import *

# A block with a hole for an M3 screw. A thread is not drawn: the hole is as it is
# printed, 2.5 mm across, which is the drill for that thread.
with BuildPart() as block:
    Box(24, 24, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
    fillet(block.edges().filter_by(Axis.Z), 4)
    chamfer(block.edges().group_by(Axis.Z)[-1], 1)
    with Locations((0, 0, 10)):
        Hole(1.25, 9)

show_object(block)
