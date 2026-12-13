from build123d import Align, Box, Pos


def box(x, y, z, at=(0, 0, 0)):
    return Pos(*at) * Box(x, y, z, align=(Align.MIN, Align.MIN, Align.MIN))


show_object(box(20, 20, 2) + box(0.3, 15, 10, (9.85, 2.5, 2)))  # noqa: F821
