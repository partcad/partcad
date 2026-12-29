import cadquery as cq

# An M3 x 12 mm screw: the underside of its head is at Z = 0, and its shank
# points down.
head = cq.Workplane("XY").circle(2.75).extrude(3)
shank = cq.Workplane("XY").circle(1.5).extrude(-12)
show_object(head.union(shank))
