#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The 'torchcad' part type: a TorchCAD program, as the solids it outputs.

A part's file is a TorchCAD program - a YAML file of parameters, shapes and an
output - and what is built of it is what TorchCAD meshes of that output. The
part's parameters are the program's, by name (an imported program's as
'<import>.<name>'), and three more say how it is built:

  * 'resolution' - how many cells across its bounds the program is sampled in;
    the program's own 'bounds: resolution' by default;
  * 'unit' - what a length of 1 in the program is: 'mm' (the default), 'cm',
    'm' or 'in';
  * 'bodies' - which of the program's outputs the part is, one name or a list;
    what the program says under 'render', or all of them, by default.

A part that sets one of those three where the program has a parameter of the
same name is refused: there is no telling which of the two was meant.

**What TorchCAD lets pass is an error here**, because a part that is not the one
described must not be built, and what a part type writes to standard error is
seen by nobody:

  * a parameter the program does not have: TorchCAD ignores it;
  * a parameter of an imported program: TorchCAD ignores that too until the
    program has been evaluated once, so it is, first;
  * a parameter others are derived from ('bindings: derived'): TorchCAD's
    'with_params' leaves those as they were, so they are derived again;
  * a shape that reaches past the program's bounds, which is cut off there, and
    a wall too thin for the grid, which comes out with holes. TorchCAD warns of
    both.

What it cannot know is a *cut* narrower than a cell of the grid: TorchCAD loses
all or some of it and says nothing. So 'pc info' says how wide a cell is and
which faces of the program are not on the part - the ones inside another shape,
as they should be, and a lost cut's.

**What it builds.** TorchCAD hands over triangles, with every edge and corner
where the geometry has it. The ones that lie in one plane are made one face, so
a flat side is a flat face; a round one stays as many facets. A closed surface
inside a body is a cavity of it, and not a second body.

It runs on the CPU, wherever it runs, so that a part is the same part on every
machine it is built on.
"""

import math
import os
import warnings

import numpy as np
import yaml

# Raise it with any change that changes what is built (see "Part types" in
# PartCAD's plugin documentation).
CACHE_VERSION = 1

UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}
SETTINGS = ("resolution", "unit", "bodies")

# What PartCAD lets any part state of itself (its look, what it is made of). Not
# the program's, unless the program has a parameter called that.
OF_THE_PART = ("color", "material", "finish")

# Two corners of the mesh closer than this share of the part's size are one:
# TorchCAD puts some down twice, a millionth of it apart at most, where a shape
# passes through a point of its grid, and its real edges are far longer.
SAME_POINT = 2e-6

# How far a solid may be from the triangles it is made of, as a share of its volume.
VOLUME_TOLERANCE = 1e-6


class ProgramError(Exception):
    """What is wrong with a program or with what it is given, in words for whoever wrote the part."""


# -- The program, as its files state it --------------------------------------------------------------------------


class Program:
    """A TorchCAD program's file: the parameters it takes, and the files it reads.

    Read apart from TorchCAD, which offers neither. 'imports' are the programs
    it imports, by the name each is imported under, and 'given' what the
    importing program sets the parameters of this one to.
    """

    def __init__(self, path, given=None, above=()):
        self.path = os.path.abspath(path)
        if self.path in above:
            raise ProgramError("%s imports itself" % self.path)
        try:
            with open(self.path, encoding="utf-8") as stream:
                config = yaml.safe_load(stream)
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
            raise ProgramError("%s cannot be read: %s" % (self.path, e))
        if not isinstance(config, dict) or not isinstance(config.get("shapes"), dict):
            raise ProgramError("%s is not a TorchCAD program: it has no 'shapes'" % self.path)

        self.config = config
        self.bindings = config.get("bindings") or {}
        self.defaults = dict(config.get("params") or {})
        self.derived = set()
        for binding in self.bindings.values():
            for entry in (binding.get("map") or {}).values():
                self.defaults.update(entry)
            self.derived.update(binding.get("derived") or {})
        self.defaults.update(given or {})

        self.imports = {}
        for name, spec in (config.get("import") or {}).items():
            file, params = (spec, None) if isinstance(spec, str) else (spec.get("file"), spec.get("params"))
            if not file:
                raise ProgramError("%s: the import '%s' names no file" % (self.path, name))
            self.imports[name] = Program(self._beside(file), params, (*above, self.path))

    def _beside(self, file):
        return os.path.normpath(os.path.join(os.path.dirname(self.path), file))

    def parameters(self):
        """The default of every parameter that can be set, by name: an imported program's as '<import>.<name>'."""
        found = {name: value for name, value in self.defaults.items() if name not in self.derived}
        for prefix, program in self.imports.items():
            found.update(("%s.%s" % (prefix, name), value) for name, value in program.parameters().items())
        return found

    def files(self):
        """Every file the program is read from besides its own: the programs it imports, and the assets of them all.

        An asset is an imported geometry's baked field, or a neural shape's
        directory, all of it: what its code reads is its own business.
        """
        found = []
        for program in self.imports.values():
            found += [program.path, *program.files()]
        for shape in self.config["shapes"].values():
            if not isinstance(shape, dict):
                continue
            if isinstance(shape.get("asset"), str):
                found.append(self._beside(shape["asset"]))
            if str(shape.get("type")).startswith("neural") and isinstance(shape.get("path"), str):
                for directory, inside, names in os.walk(self._beside(shape["path"])):
                    inside[:] = sorted(name for name in inside if name != "__pycache__")
                    found += [os.path.join(directory, name) for name in sorted(names)]
        return sorted(set(found) - {self.path})


# -- What the part says ------------------------------------------------------------------------------------------


def _number(name, value):
    """'value' as TorchCAD takes it: a number, or a list of them."""
    values = value if isinstance(value, (list, tuple)) else [value]
    for one in values:
        if isinstance(one, bool) or not isinstance(one, (int, float)) or not math.isfinite(one):
            raise ProgramError("The parameter '%s' is %r: a TorchCAD parameter is a number, or a list" % (name, value))
    return [float(one) for one in values] if isinstance(value, (list, tuple)) else float(value)


def divide(program, parameters):
    """'(overrides, settings)': which of the part's parameters are the program's, and which say how it is built."""
    known = program.parameters()
    overrides, settings = {}, {}
    for name, value in parameters.items():
        if name in SETTINGS:
            if name in known:
                raise ProgramError(
                    "'%s' is a parameter of the program and a setting of the 'torchcad' part type as well: "
                    "rename the program's, or leave it out of the part's" % name
                )
            settings[name] = value
        elif name in known:
            value, default = _number(name, value), known[name]
            wanted = len(default) if isinstance(default, (list, tuple)) else None
            if wanted != (len(value) if isinstance(value, list) else None):
                raise ProgramError("The parameter '%s' is %r, and the program's is %r" % (name, value, default))
            overrides[name] = value
        elif name in OF_THE_PART:
            continue
        else:
            raise ProgramError(
                "The program has no parameter '%s' to set. It has: %s" % (name, ", ".join(sorted(known)) or "none")
            )
    return overrides, settings


def read_settings(settings, outputs):
    """'(resolution or None, scale, bodies or None)', of a program whose outputs are 'outputs'."""
    resolution = settings.get("resolution")
    if resolution is not None:
        if isinstance(resolution, bool) or not isinstance(resolution, (int, float)) or resolution != int(resolution):
            raise ProgramError("'resolution' is %r: it is a whole number of cells" % (resolution,))
        resolution = int(resolution)
        if resolution < 1:
            raise ProgramError("'resolution' is %d: it is at least 1" % resolution)

    unit = settings.get("unit", "mm")
    if unit not in UNITS:
        raise ProgramError("'unit' is %r: it is one of %s" % (unit, ", ".join(UNITS)))

    bodies = settings.get("bodies")
    if bodies is not None:
        bodies = [bodies] if isinstance(bodies, str) else list(bodies)
        unknown = [name for name in bodies if name not in outputs]
        if unknown or not bodies:
            raise ProgramError("'bodies' is %r: the program outputs %s" % (settings["bodies"], ", ".join(outputs)))
    return resolution, UNITS[unit], bodies


# -- TorchCAD ----------------------------------------------------------------------------------------------------


def _rebound(program, overrides, prefix=""):
    """The bindings to set again, '{name: columns}', in every program an override is of.

    Derived parameters are worked out by TorchCAD only as a binding is set, and
    a binding is set whole: its columns are what is overridden and, where that
    is not, what they were.
    """
    found = {}
    own = {name: overrides[prefix + name] for name in program.defaults if prefix + name in overrides}
    if own and program.derived:
        values = {**program.defaults, **own}
        for name, binding in program.bindings.items():
            columns = [0.0] * int(binding["shape"][1])
            for where, entry in (binding.get("map") or {}).items():
                value = values[next(iter(entry))]
                value = value if isinstance(value, (list, tuple)) else [value]
                start = int(str(where).split(":")[0])
                columns[start : start + len(value)] = value
            found[prefix + name] = columns
    for name, imported in program.imports.items():
        found.update(_rebound(imported, overrides, "%s%s." % (prefix, name)))
    return found


def load(program, overrides):
    """The TorchCAD program of 'program', with 'overrides' set."""
    import torch
    from torchcad import CADProgram

    loaded = CADProgram.load_from_yaml(program.path)
    if loaded.batch_size != 1:
        raise ProgramError("The program's 'bounds: batch_size' is %d: a part is one design, so 1" % loaded.batch_size)
    if not overrides:
        return loaded
    # Evaluated once, anywhere, for the imported programs to be loaded: until
    # they are, TorchCAD drops what is set in them without a word.
    loaded(torch.zeros(1, 3))
    loaded = loaded.with_params(**overrides)
    bindings = _rebound(program, overrides)
    if bindings:
        loaded = loaded.with_bindings(
            **{name: torch.tensor([columns], dtype=torch.float32) for name, columns in bindings.items()}
        )
    return loaded


def mesh(loaded, resolution, bodies):
    """'({body: (points, triangles)}, about)' of a loaded program: 'about' is what 'pc info' says of it.

    That is the cell of the grid it was sampled in, in the program's lengths,
    its faces by TorchCAD's names for them, and what TorchCAD warned of.
    """
    from torchcad.mesh import ClippingWarning, ThinFaceWarning

    if bodies and loaded.is_multi_body:
        loaded.config["render"] = bodies
    with warnings.catch_warnings(record=True) as said:
        warnings.simplefilter("always")
        try:
            meshes = loaded.feature_mesh(resolution=resolution)
        except NotImplementedError:
            # Smooth cuts and intersections, and a blend of three shapes or
            # more: TorchCAD's other mesher takes them. It names no faces.
            meshes = loaded.mesh(resolution=resolution)
    if not isinstance(meshes, dict):
        meshes = {loaded.body_names[0]: meshes}

    wrong = [str(one.message) for one in said if issubclass(one.category, ClippingWarning)]
    if wrong:
        raise ProgramError("The part is cut off by the program's bounds: %s" % " ".join(wrong))
    wrong = [str(one.message) for one in said if issubclass(one.category, ThinFaceWarning)]
    if wrong:
        raise ProgramError("The part has walls too thin for its 'resolution': %s" % " ".join(wrong))

    found, faces, hidden, cell = {}, [], [], 0.0
    for body, result in meshes.items():
        points = result.vertices[0].detach().cpu().numpy().astype(np.float64)
        triangles = result.faces[0].detach().cpu().numpy().astype(np.int64)
        if not len(triangles):
            raise ProgramError("The program's output '%s' is empty" % body)
        found[body] = (points, triangles)
        extent = max(float(high) - float(low) for low, high in zip(result.xyz_min, result.xyz_max))
        cell = max(cell, extent / result.resolution)
        labels = getattr(result, "labels", None)
        if labels:
            sizes = np.diff(np.asarray(labels[0].face_offsets))
            for name, size in zip(labels[0].face_names, sizes):
                (faces if size else hidden).append(name)
    about = {"Bodies": list(meshes), "Cell": cell}
    about.update({"Faces": faces} if faces else {})
    about.update({"Faces not on the part": hidden} if hidden else {})
    about.update({"Warnings": sorted({str(one.message) for one in said})} if said else {})
    return found, about


# -- Solids ------------------------------------------------------------------------------------------------------


def _volume(points, triangles):
    a, b, c = (points[triangles[:, corner]] for corner in range(3))
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def _inside(point, points, triangles):
    """Whether 'point' is inside the closed surface: by how much of the view from it the surface takes up."""
    a, b, c = (points[triangles[:, corner]] - point for corner in range(3))
    la, lb, lc = (np.linalg.norm(side, axis=1) for side in (a, b, c))
    over = np.einsum("ij,ij->i", a, np.cross(b, c))
    under = la * lb * lc
    for first, second, length in ((a, b, lc), (b, c, la), (c, a, lb)):
        under = under + np.einsum("ij,ij->i", first, second) * length
    return abs(np.arctan2(over, under).sum()) > math.pi


def _joined(points, triangles, reach):
    """'triangles' with the ends of every edge shorter than 'reach' made one, and those that leaves nothing of gone."""
    parent = np.arange(len(points))

    def find(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    edges = np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]])
    short = edges[np.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1) < reach]
    if not len(short):
        return triangles
    for one, other in short.tolist():
        first, second = sorted((find(one), find(other)))
        parent[second] = first
    triangles = np.array([find(node) for node in range(len(points))])[triangles]
    a, b, c = triangles.T
    triangles = triangles[(a != b) & (b != c) & (c != a)]
    # Two that now lie on each other, back to back, are a fold with nothing in it.
    corners, which = np.unique(np.sort(triangles, axis=1), axis=0, return_inverse=True)
    return triangles[np.bincount(which.reshape(-1), minlength=len(corners))[which.reshape(-1)] != 2]


def _unflattened(points, triangles, reach):
    """'triangles' with none whose three corners are in line: its longest side is swapped for the other diagonal.

    Such a triangle covers nothing, and holds the surface together all the same:
    its middle corner is where two neighbours meet.
    """
    triangles = triangles.copy()
    for _pass in range(8):
        corners = points[triangles]
        sides = np.linalg.norm(np.roll(corners, -1, axis=1) - corners, axis=2)
        twice = np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1)
        flat = np.nonzero(twice < reach * sides.max(axis=1))[0]
        if not len(flat):
            break
        owner = {(int(t[i]), int(t[(i + 1) % 3])): n for n, t in enumerate(triangles) for i in range(3)}
        touched = set()
        for number in flat.tolist():
            side = int(sides[number].argmax())
            start, end, middle = (int(triangles[number][(side + step) % 3]) for step in range(3))
            other = owner.get((end, start))
            if other is None or number in touched or other in touched:
                continue
            far = next(int(corner) for corner in triangles[other] if corner not in (start, end))
            if far == middle:
                continue
            triangles[number], triangles[other] = (start, far, middle), (far, end, middle)
            touched.update((number, other))
        if not touched:
            break
    return triangles


def arrange(points, triangles):
    """'(points, [(outside, [cavity, ...]), ...])': a body's triangles as closed surfaces, and what is inside what.

    TorchCAD's triangles face out of the material, so a surface around a hole
    in it bounds a negative volume.
    """
    import mesh_brep

    points, triangles = mesh_brep.weld(points, triangles)
    reach = SAME_POINT * float(np.ptp(points, axis=0).max())
    triangles = _unflattened(points, _joined(points, triangles, reach), reach)
    points, triangles = mesh_brep.weld(points, triangles)
    points, pieces, _dropped = mesh_brep.split(points, triangles)
    if not all(piece.closed for piece in pieces):
        raise ProgramError("the surface does not close: raise the 'resolution'")
    surfaces = [(triangles[piece.triangles], _volume(points, triangles[piece.triangles])) for piece in pieces]
    outsides = sorted(((s, v) for s, v in surfaces if v > 0), key=lambda each: each[1])
    solids = [(surface, []) for surface, _volume_of in outsides]
    for surface, volume in surfaces:
        if volume > 0:
            continue
        # The smallest body around it, which an island in a cavity's own is.
        around = next((s for s in solids if _inside(points[surface[0][0]], points, s[0])), None)
        if around is None:
            raise ProgramError("the surface is inside out: raise the 'resolution'")
        around[1].append(surface)
    return points, solids


def _measured(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    properties = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, properties)
    return properties.Mass()


def _merged(solid, volume):
    """'solid' with the triangles of one plane made one face, or as it is where OpenCASCADE cannot do that."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.TopAbs import TopAbs_SOLID

    unify = ShapeUpgrade_UnifySameDomain(solid, True, True, False)
    unify.Build()
    merged = unify.Shape()
    if merged.IsNull() or merged.ShapeType() != TopAbs_SOLID or not BRepCheck_Analyzer(merged).IsValid():
        return solid
    return merged if abs(_measured(merged) - volume) <= VOLUME_TOLERANCE * volume else solid


def solids(points, triangles):
    """The solids a body's triangles bound, each with its cavities."""
    import mesh_brep
    from OCP.BRep import BRep_Builder

    points, arranged = arrange(points, triangles)
    found = []
    for outside, cavities in arranged:
        numbers = np.arange(len(outside))
        solid = mesh_brep.build(points, mesh_brep.Piece(numbers, outside, True)).shape
        for cavity in cavities:
            shell = mesh_brep.build(points, mesh_brep.Piece(np.arange(len(cavity)), cavity, False)).shape
            shell.Closed(True)
            BRep_Builder().Add(solid, shell)
        found.append(_merged(solid, _volume(points, outside) + sum(_volume(points, cavity) for cavity in cavities)))
    return found


def _compound(shapes):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    compound = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(compound)
    for shape in shapes:
        builder.Add(compound, shape)
    return compound


def build(path, parameters):
    """The part: what a part type hands back to PartCAD (see 'wrappers/wrapper_part_type.py')."""
    import css_color

    program = Program(path)
    overrides, settings = divide(program, parameters)
    loaded = load(program, overrides)
    resolution, scale, bodies = read_settings(settings, loaded.body_names)
    meshes, about = mesh(loaded, resolution, bodies)
    about["Cell"] = "%.4g mm" % (about["Cell"] * scale)

    shapes, looks = [], []
    for body, (points, triangles) in meshes.items():
        try:
            made = solids(points * scale, triangles)
        except ProgramError as e:
            raise ProgramError("The program's output '%s': %s" % (body, e))
        colour = css_color.parse(str(loaded.output_colors.get(body, "")))
        shapes += made
        looks += [{"rgba": list(colour)} if colour else None] * len(made)

    output = {
        "shape": shapes[0] if len(shapes) == 1 else _compound(shapes),
        "sections": {"TorchCAD": about},
        "dependencies": program.files(),
    }
    if any(looks):
        output["cmf"] = {"solids": looks}
    return output


if __name__ == "__partcad_part__":
    try:
        output = build(request["path"], request.get("parameters") or {})  # noqa: F821  (PartCAD's, see above)
    except ProgramError as e:
        output = {"exception": str(e)}
