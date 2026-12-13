#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

# A cable built by a script of its own. Placed by an assembly's 'route:', the
# part is handed the route as JSON in its 'route' parameter: the ends, each with
# its frame, and the path sampled along the way, with the knots where it passes
# the ends, the 'through' entries and the 'via' points. This one sweeps a
# circle along a spline through the knots and every tenth sample. Built on its
# own, with no route, it is a straight 100 mm cord.

import json

from build123d import Circle, Line, Plane, Spline, Vector, sweep

route: str = ""
radius: float = 2.5

if route:
    path = json.loads(route)["path"]
    samples = path["points"]
    keep = sorted(set(path["knots"]) | set(range(0, len(samples), 10)) | {len(samples) - 1})
    spine = Spline(*[Vector(*samples[i]) for i in keep], tangents=[path["z"][0], path["z"][-1]])
else:
    spine = Line((0, 0, 0), (0, 0, 100))
cord = sweep(Plane(origin=spine @ 0, z_dir=spine % 0) * Circle(radius), path=spine)
show_object(cord)
