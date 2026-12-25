# An elliptical wing with no twist and no camber, its span along Y and its nose towards -X: a NACA 0012 in every section,
# all of whose quarter chords are on the Y axis.
import math

from build123d import *

SPAN, RATIO = 2000.0, 8.0  # the ratio of the span's square to the area
ROOT = 4 * SPAN / (math.pi * RATIO)  # the chord in the middle

xs = [0.5 * (1 - math.cos(math.pi * k / 30)) for k in range(31)]
half = [0.6 * (0.2969 * x**0.5 - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1015 * x**4) for x in xs]
outline = list(zip(xs, half))[::-1] + [(x, -z) for x, z in zip(xs, half)][1:]


def section(turn):
    chord = ROOT * math.sin(turn)
    points = [((x - 0.25) * chord, z * chord) for x, z in outline]
    return Plane.XZ.offset(0.5 * SPAN * math.cos(turn)) * make_face(Polyline(*points, close=True))


# As close to the tips as a chord a sixteenth of the middle one's.
stations = [0.06 + (math.pi - 0.12) * k / 40 for k in range(41)]
show_object(loft([section(turn) for turn in stations], ruled=True))
