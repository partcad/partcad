#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# A shelf. CQGI hands each parameter over by assigning it; 'spare' is handed
# over and never looked at again.
import cadquery as cq

width = 600
depth = 200
style = "plain"
holes = [10, 20]
spare = 3

result = cq.Workplane("XY").box(width, depth, 18)
for x in holes:
    result = result.faces(">Z").workplane().center(x, 0).hole(5)
if style == "oak":
    result = result.edges("|Z").fillet(2)
show_object(result)
