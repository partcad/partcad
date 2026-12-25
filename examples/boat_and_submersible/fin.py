# A thin plate from the hull down to the ballast.
from build123d import *

drop = 200.0

show_object(Box(150, 6, max(drop, 1.0)))
