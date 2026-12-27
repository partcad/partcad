import cadquery as cq

# A 40 x 40 x 4 mm plate: a clearance hole for an M3 screw in each corner, and
# one in the middle.
shape = (
    cq.Workplane("XY")
    .box(40, 40, 4, centered=(True, True, False))
    .faces(">Z")
    .workplane(origin=(0, 0, 0))
    .pushPoints([(-14, -14), (14, -14), (-14, 14), (14, 14), (0, 0)])
    .hole(3.4)
)
show_object(shape)
