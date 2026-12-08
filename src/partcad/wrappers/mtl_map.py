#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a texture map statement of a Wavefront material library ('.mtl') says: its file, and how it is laid.

A map statement is its keyword ('map_Kd', 'bump', ...), its options, and the
file, which may have spaces in it (the rest of the line):

    map_Kd -s 2 2 1 -o 0.5 0 0 textures/wood grain.png

The options that move the image on the surface are read - '-o', which shifts
where it starts, and '-s', which scales it - since a face's texture coordinates
are laid by them ('uv * scale + offset', as three.js and Blender read them);
every other option is skipped with its values, and named in 'skipped' for
whoever says what was not carried.

Plain Python: read both by the 'obj' part type in its sandbox ('wrapper_obj')
and by the core, which copies and keys a part on the images its libraries name
('partcad.part_factory_obj.obj_companions').
"""

# How many values each option takes: a number for a fixed count, and a range
# '(fewest, most)' for those whose values run on while they are numbers.
OPTIONS = {
    "-blendu": 1,
    "-blendv": 1,
    "-bm": 1,
    "-boost": 1,
    "-cc": 1,
    "-clamp": 1,
    "-imfchan": 1,
    "-mm": 2,
    "-o": (1, 3),
    "-s": (1, 3),
    "-t": (1, 3),
    "-texres": 1,
    "-type": 1,
}


def _number(text):
    try:
        return float(text)
    except ValueError:
        return None


class MapStatement:
    """A map statement's file ('name', None for none), its offset and scale in 'u' and 'v', and the options skipped."""

    __slots__ = ("name", "offset", "scale", "skipped")

    def __init__(self, name, offset=(0.0, 0.0), scale=(1.0, 1.0), skipped=()):
        self.name = name
        self.offset = offset
        self.scale = scale
        self.skipped = tuple(skipped)

    def laid(self, uv):
        """'(u, v)' of a face's corner as this statement lays the image on it."""
        return (uv[0] * self.scale[0] + self.offset[0], uv[1] * self.scale[1] + self.offset[1])


def parse(values) -> MapStatement:
    """The 'MapStatement' of what follows a map statement's keyword, split on whitespace."""
    values = list(values)
    offset, scale, skipped = [0.0, 0.0], [1.0, 1.0], []
    index = 0
    while index < len(values) and values[index].startswith("-") and values[index].lower() in OPTIONS:
        option = values[index].lower()
        count = OPTIONS[option]
        index += 1
        if isinstance(count, tuple):
            fewest, most = count
            numbers = []
            while index < len(values) and len(numbers) < most and _number(values[index]) is not None:
                numbers.append(_number(values[index]))
                index += 1
            if len(numbers) < fewest:
                break
            if option == "-o":
                offset[: min(2, len(numbers))] = numbers[:2]
            elif option == "-s":
                # A value left out is 1, as Blender's reader and tinyobjloader have it.
                scale = [numbers[0], numbers[1] if len(numbers) > 1 else 1.0]
            else:
                skipped.append(option)
        else:
            index += count
            if option not in ("-blendu", "-blendv", "-texres", "-imfchan"):
                # Those change nothing of how a picture looks; the rest do.
                skipped.append(option)
    name = " ".join(values[index:]).strip() or None
    return MapStatement(name, tuple(offset), tuple(scale), skipped)
