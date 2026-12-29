from build123d import Align, Box, Pos


def box(x, y, z, at=(0, 0, 0)):
    return Pos(*at) * Box(x, y, z, align=(Align.MIN, Align.MIN, Align.MIN))


show_object(box(60, 30, 20) - box(25, 30, 10, (17.5, 0, 0)))  # noqa: F821
