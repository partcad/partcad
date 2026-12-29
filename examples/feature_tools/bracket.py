from build123d import *

with BuildPart() as bracket:
    Box(30, 12, 2)
    with Locations((-10, 0, 1), (10, 0, 1)):
        Hole(1.7)

show_object(bracket)
