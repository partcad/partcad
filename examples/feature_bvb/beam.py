import cadquery as cq

# A 120 x 40 x 6 mm beam. A bracket goes on each end: the four holes in the
# corners take the ends of the screws that hold the bracket together, and the
# one between them takes the screw that holds the bracket to the beam.
points = [(x + dx, dy) for x in (-40, 40) for dx, dy in ((-14, -14), (14, -14), (-14, 14), (14, 14), (0, 0))]
shape = (
    cq.Workplane("XY")
    .box(120, 40, 6, centered=(True, True, False))
    .faces(">Z")
    .workplane(origin=(0, 0, 0))
    .pushPoints(points)
    .hole(3.4)
)
show_object(shape)
