# A lifting surface: one NACA aerofoil from its middle out to either tip, its span along Y and its nose towards -X.
# The middle of it is on Y = 0, with a quarter of the chord there on X = 0.
import math

from build123d import *

span = 1500.0
root = 200.0  # the chord in the middle
tip = 140.0  # and at the tips
camber = 2.0  # in hundredths of the chord, 40 % of the way along it
thickness = 12.0  # in hundredths of the chord
incidence = 0.0  # how far its nose is turned up, in degrees
dihedral = 0.0  # how far each half rises, in degrees
half = "both"  # both of them, or the left one, over -Y, or the right one


def aerofoil(count=40):
    # NACA's four digits: what NACA report 460 (1933) has them as.
    m, p, t = camber / 100.0, 0.4, thickness / 100.0
    top, bottom = [], []
    for k in range(count + 1):
        x = 0.5 * (1.0 - math.cos(math.pi * k / count))
        half = 5 * t * (0.2969 * x**0.5 - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1015 * x**4)
        line = m / p**2 * (2 * p * x - x**2) if x < p else m / (1 - p) ** 2 * (1 - 2 * p + 2 * p * x - x**2)
        top.append((x, line + half))
        bottom.append((x, line - half))
    return top[::-1] + bottom[1:]


def section(y, chord):
    turn, rise = math.radians(incidence), abs(y) * math.tan(math.radians(dihedral))
    points = []
    for x, z in aerofoil():
        x, z = (x - 0.25) * chord, z * chord
        points.append((x * math.cos(turn) + z * math.sin(turn), z * math.cos(turn) - x * math.sin(turn) + rise))
    return Plane.XZ.offset(-y) * make_face([Spline(*points), Line(points[-1], points[0])])


cuts = {"left": [(-span / 2, tip), (0, root)], "right": [(0, root), (span / 2, tip)]}
cuts["both"] = cuts["left"] + cuts["right"][1:]
show_object(loft([section(y, chord) for y, chord in cuts[half]], ruled=True))
