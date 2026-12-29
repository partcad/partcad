from build123d import Align, Box, Pos


def box(x, y, z, at=(0, 0, 0)):
    return Pos(*at) * Box(x, y, z, align=(Align.MIN, Align.MIN, Align.MIN))


show_object(box(10, 10, 20, (10, 0, 0)) + box(30, 10, 3, (0, 0, 20)))  # noqa: F821
