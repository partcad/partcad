#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What an IFC file says, read with IfcOpenShell: shared by the 'ifc' part type and the 'ifc' assembly reader.

An IFC file (ISO 16739, the Industry Foundation Classes) describes a building
or a plant as the *elements* it is made of - a wall, a pipe segment, a valve, a
beam - each with its own placement, geometry, material and named property sets,
and each of the elements that carry a medium with the *ports* it is connected
through ('IfcDistributionPort'). Both readers want the same things out of it,
so they are worked out here and only here:

  * **Which elements.** Every 'IfcElement' with a representation, but the
    features cut into another one (an opening, a void: the geometry of the
    element they belong to already has them cut out) and the virtual elements,
    which bound a space rather than fill one ('physical_elements'). A spatial
    element - a site, a building, a storey, a space - is where things are, not
    one of them, and a port is a point of connection, not geometry.
  * **Where.** Lengths in millimetres, whatever unit the file measures in
    ('length_scale'): IfcOpenShell builds geometry in metres, and the file
    states its placements in its own unit.
  * **Ports.** Each element's ports, by name, with where each is and which way
    it faces - the frame its placement states, in the frame of the part the
    element becomes - and what IFC says of it: whether the medium flows out of
    it, into it, or either way, which system it belongs to, and which port of
    which element it is connected to ('ports_of').
  * **What it is.** What the file says of the element itself, in its own words:
    its class and type, its name, its description and tag, the storey it is in,
    what it is made of, and its property sets and quantities ('element_facts').

Nothing here builds geometry: that is the part type's, in 'part_ifc.py'.
"""

import math
import os
import re
import tempfile

# Millimetres in a metre: IfcOpenShell builds geometry in metres.
MM_PER_M = 1000.0

# What a file's header may name its schema as, and what IfcOpenShell reads that schema as.
SCHEMA_ALIASES = {"IFC4X3": "IFC4X3_ADD2"}

# The tokens of a file's header that say where it names its schema, read as STEP
# reads them: a string ('...', with a quote in it doubled), a comment, the start
# of the data section and the 'FILE_SCHEMA' keyword. A 'DATA;' or a
# 'FILE_SCHEMA' in a string or a comment - a file may be called anything - is
# neither. Everything else is passed over.
_HEADER_TOKENS = re.compile(rb"'(?:[^']|'')*'|/\*.*?\*/|\bDATA\s*;|\bFILE_SCHEMA\b|[^'/DF]+|.", re.S)

# How many digits a placement is rounded to: a micrometre at millimetre scale.
PRECISION = 6

# What an object or port name may hold (see the 'parts' and 'ports' sections of
# the package schema), less the '/' that separates one element's from another's.
_NOT_IN_A_NAME = re.compile(r"[^A-Za-z0-9_.-]+")

# The 'IfcElement' subtypes that are not a thing of their own: an opening or a
# projection is part of the element it is cut into or added to (and IfcOpenShell
# builds that element with it), and a virtual element bounds a space rather
# than filling one.
NOT_PHYSICAL = ("IfcFeatureElement", "IfcVirtualElement")


def name_of(raw, fallback):
    """A name an object or a port can have, out of what the file called it, or 'fallback' when it called it nothing."""
    name = _NOT_IN_A_NAME.sub("_", str(raw or "")).strip("_.-")
    return name or fallback


def unique(names):
    """'names' with every one told apart from the ones before it, by a number after it."""
    taken = set()
    result = []
    for name in names:
        candidate, count = name, 1
        while candidate in taken:
            count += 1
            candidate = "%s_%d" % (name, count)
        taken.add(candidate)
        result.append(candidate)
    return result


def _mend_from_pointer():
    """IfcOpenShell's 'file.from_pointer', made to work under 'python -O'.

    0.8.5 binds the file it answers with inside an 'assert', which '-O' leaves
    out - and a sandbox runs its scripts with '-OO' - so that asking an element
    for its file, as most of 'ifcopenshell.util' and 'ifcopenshell.api' does,
    raises 'UnboundLocalError'.
    """
    import ifcopenshell
    from ifcopenshell.file import file_dict

    def from_pointer(address):
        found = file_dict[address][0]()
        if found is None:
            raise RuntimeError("the IFC file of this element is no longer open")
        return found

    ifcopenshell.file.from_pointer = staticmethod(from_pointer)


def open_model(path):
    """The IFC file at 'path', read: in the schema its header names, or in the one IfcOpenShell knows that one as.

    IFC 4.3 was published as 'IFC4X3_ADD2', and some exporters write a header
    that says plain 'IFC4X3' ('SCHEMA_ALIASES'), which IfcOpenShell either does
    not know or reads as another edition of the schema. Such a file is read from
    a copy whose header says 'IFC4X3_ADD2' - as IfcOpenShell opens a zipped
    model, from a copy in a temporary directory, which it reads whole before
    the copy goes.
    """
    import ifcopenshell

    _mend_from_pointer()
    try:
        model = ifcopenshell.open(path)
        if model.schema_identifier not in SCHEMA_ALIASES:
            return model
        raise ifcopenshell.SchemaError(model.schema_identifier)
    except ifcopenshell.SchemaError:
        with open(path, "rb") as f:
            data = f.read()
        found = _header_schema(data)
        alias = SCHEMA_ALIASES.get(data[found[0] : found[1]].decode("ascii", "replace").upper()) if found else None
        if alias is None:
            raise
        assert found is not None
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copy = os.path.join(folder, "model.ifc")
        with open(copy, "wb") as f:
            f.write(data[: found[0]] + alias.encode("ascii") + data[found[1] :])
        return ifcopenshell.open(copy)


def _header_schema(data):
    """'(start, end)' of the first schema name the header's 'FILE_SCHEMA' states, in 'data'; None if it states none."""
    stated = False
    for token in _HEADER_TOKENS.finditer(data):
        text = token.group()
        if text.startswith(b"'") and len(text) > 1:
            if stated:
                return token.start() + 1, token.end() - 1
        elif text == b"FILE_SCHEMA":
            stated = True
        elif text.startswith(b"DATA") and text.endswith(b";"):
            return None
    return None


def length_scale(model):
    """Millimetres in one length unit of 'model'."""
    import ifcopenshell.util.unit

    return float(ifcopenshell.util.unit.calculate_unit_scale(model)) * MM_PER_M


def physical_elements(model):
    """Every element of 'model' that is a thing of its own with a shape, in the order the file states them."""
    found = []
    for element in model.by_type("IfcElement"):
        if any(element.is_a(kind) for kind in NOT_PHYSICAL):
            continue
        if getattr(element, "Representation", None) is None:
            continue
        found.append(element)
    return sorted(found, key=lambda element: element.id())


def find_element(model, which):
    """The physical element 'which' names - its GlobalId, or its name - refusing a name two elements have."""
    which = str(which).strip()
    elements = physical_elements(model)
    by_id = [element for element in elements if element.GlobalId == which]
    if by_id:
        return by_id[0]
    by_name = [element for element in elements if (element.Name or "") == which]
    if len(by_name) == 1:
        return by_name[0]
    if len(by_name) > 1:
        raise ValueError(
            "%d elements are called '%s': name one by its GlobalId (%s)"
            % (len(by_name), which, ", ".join(element.GlobalId for element in by_name))
        )
    raise ValueError("no element has the GlobalId or the name '%s'" % which)


# --------------------------------------------------------------------------
# Placements: 4x4 matrices, as lists of rows, in millimetres.
# --------------------------------------------------------------------------


def identity():
    return [[1.0 if row == column else 0.0 for column in range(4)] for row in range(4)]


def multiply(a, b):
    """The product of two 4x4 matrices: 'b' first, then 'a'."""
    return [[sum(a[row][k] * b[k][column] for k in range(4)) for column in range(4)] for row in range(4)]


def inverse(matrix):
    """The inverse of a rigid 4x4 transform: its rotation transposed, and its translation undone."""
    rotation = [[matrix[column][row] for column in range(3)] for row in range(3)]
    translation = [matrix[row][3] for row in range(3)]
    moved = [-sum(rotation[row][k] * translation[k] for k in range(3)) for row in range(3)]
    return [rotation[row] + [moved[row]] for row in range(3)] + [[0.0, 0.0, 0.0, 1.0]]


def orthonormal(matrix):
    """'matrix' with its rotation made exactly orthonormal: a file's directions are only as exact as it writes them."""
    z = _unit([matrix[row][2] for row in range(3)])
    if z is None:
        return matrix
    x = [matrix[row][0] for row in range(3)]
    dot = sum(x[k] * z[k] for k in range(3))
    x = _unit([x[k] - dot * z[k] for k in range(3)])
    if x is None:
        return matrix
    y = _cross(z, x)
    return [[x[row], y[row], z[row], matrix[row][3]] for row in range(3)] + [[0.0, 0.0, 0.0, 1.0]]


def _unit(vector):
    length = math.sqrt(sum(value * value for value in vector))
    if length < 1e-12:
        return None
    return [value / length for value in vector]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def world_matrix(product, scale):
    """Where 'product' is in the file's world, as a 4x4 matrix in millimetres ('scale' millimetres a unit).

    Only a local placement - which is what every placement but a grid's and an
    alignment's is - is followed; anything else is at the origin.
    """
    import ifcopenshell.util.placement

    placement = getattr(product, "ObjectPlacement", None)
    if placement is None:
        return identity()
    try:
        raw = ifcopenshell.util.placement.get_local_placement(placement)
    except Exception:  # pylint: disable=broad-except
        return identity()
    matrix = [[float(raw[row][column]) for column in range(4)] for row in range(4)]
    for row in range(3):
        matrix[row][3] *= scale
    return orthonormal(matrix)


def packed(matrix, precision=PRECISION):
    """'matrix' as PartCAD writes a location: '[[x, y, z], [axis x, y, z], angle in degrees]'."""
    w, x, y, z = _quaternion(matrix)
    sine = math.sqrt(max(0.0, x * x + y * y + z * z))
    if sine < 1e-12:
        axis, angle = [0.0, 0.0, 1.0], 0.0
    else:
        angle = math.degrees(2.0 * math.atan2(sine, w))
        axis = [x / sine, y / sine, z / sine]
        if angle > 180.0:
            angle, axis = 360.0 - angle, [-value for value in axis]

    def tidy(value):
        value = round(float(value), precision)
        return 0.0 if value == 0.0 else value

    return [[tidy(matrix[row][3]) for row in range(3)], [tidy(value) for value in axis], tidy(angle)]


def _quaternion(matrix):
    """The unit quaternion '(w, x, y, z)' of the rotation of 'matrix'."""
    m = matrix
    trace = m[0][0] + m[1][1] + m[2][2]
    if trace > 0.0:
        s = math.sqrt(trace + 1.0) * 2.0
        return 0.25 * s, (m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s
    if m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2.0
        return (m[2][1] - m[1][2]) / s, 0.25 * s, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s
    if m[1][1] > m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2.0
        return (m[0][2] - m[2][0]) / s, (m[0][1] + m[1][0]) / s, 0.25 * s, (m[1][2] + m[2][1]) / s
    s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2.0
    return (m[1][0] - m[0][1]) / s, (m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, 0.25 * s


def from_packed(location):
    """The 4x4 matrix of a packed location: the inverse of 'packed'."""
    (tx, ty, tz), axis, angle = location
    axis = _unit([float(value) for value in axis]) or [0.0, 0.0, 1.0]
    half = math.radians(float(angle)) / 2.0
    w, (x, y, z) = math.cos(half), [value * math.sin(half) for value in axis]
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y), float(tx)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x), float(ty)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y), float(tz)],
        [0.0, 0.0, 0.0, 1.0],
    ]


# --------------------------------------------------------------------------
# Ports
# --------------------------------------------------------------------------


def ports_of(element):
    """The ports of 'element', by name, and in the order the file states them where two have one name.

    By name rather than in the file's order alone: a file that holds the
    element on its own - an assembly part's - states its ports in whatever
    order it was written in, and the same element is to have the same ports
    whichever file it is read from.
    """
    import ifcopenshell.util.system

    return sorted(ifcopenshell.util.system.get_ports(element) or [], key=lambda port: (port.Name or "", port.id()))


def connected_port(port):
    """The port 'port' is connected to, or None."""
    import ifcopenshell.util.system

    try:
        return ifcopenshell.util.system.get_connected_port(port)
    except Exception:  # pylint: disable=broad-except
        return None


def port_element(port):
    """The element 'port' is a port of, or None."""
    import ifcopenshell.util.system

    try:
        return ifcopenshell.util.system.get_port_element(port)
    except Exception:  # pylint: disable=broad-except
        return None


def port_names(ports):
    """{port: name} for 'ports' of one element: the name the file gives each, made one a port can have and unique."""
    names = unique([name_of(port.Name, "port%d" % index) for index, port in enumerate(ports, start=1)])
    return dict(zip(ports, names))


def port_facts(port, element_names=None):
    """What IFC says of 'port', in its own words, beside where it is.

    'element_names' maps an element to the name it is known by here, which is
    what the element a port is connected to is said as when it has one.
    """
    facts = {"GlobalId": port.GlobalId, "Class": port.is_a()}
    for attribute in ("FlowDirection", "PredefinedType", "SystemType"):
        value = getattr(port, attribute, None)
        if value not in (None, "", "NOTDEFINED"):
            facts[attribute] = str(value)
    if port.Description:
        facts["Description"] = port.Description
    other = connected_port(port)
    if other is not None:
        owner = port_element(other)
        connection = {"Port": other.Name or other.GlobalId, "PortGlobalId": other.GlobalId}
        if owner is not None:
            connection["Element"] = (element_names or {}).get(owner) or owner.Name or owner.GlobalId
            connection["ElementGlobalId"] = owner.GlobalId
        facts["ConnectedTo"] = connection
    return facts


# What turns a port of IFC's, whose Z faces out of its element, into one of
# PartCAD's, whose Z faces into its part: a half turn about the line halfway
# between its X and its Y, so its Z is reversed and its X and Y swapped. That is
# how PartCAD turns one port round to face another ('joint.FACING'), so two
# connected ports both turned this way still face each other, and are turned
# about their axis by the turn the file has between them, the other way round:
# a connection's 'turnZ' is the file's with its sign changed, and nought where
# the file's is. (A half turn about X instead would add half a turn to every
# connection's, nought included.)
FACING_IN = [[0.0, 1.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0], [0.0, 0.0, -1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]


def element_ports(element, frame, scale, prefix="", element_names=None):
    """{name: {"location": packed, "file": facts}} of the ports of 'element', placed in 'frame'.

    'frame' is the inverse of the frame the part the element is built into is
    in (4x4, millimetres): the identity for a part in the file's world, and the
    inverse of the element's own placement for a part that is the element alone.
    A port that states no placement is at its element's origin. 'prefix' is put
    before each name: the element's name and a '/' when several elements make
    one part.

    Where the file puts each port, facing the way PartCAD's ports face: into
    the part. An IFC port's Z faces out of its element - a pipe's outlet faces
    on along the pipe, and the inlet of what it is connected to faces back at
    it - so each is turned round, as PartCAD turns a port to face another (see
    'FACING_IN'). That keeps the two of a connection facing each other, and
    makes what moves one part along their axis ('moveZ') mean what it means
    everywhere else: positive apart, negative into each other.
    """
    ports = ports_of(element)
    names = port_names(ports)
    element_world = world_matrix(element, scale)
    found = {}
    for port in ports:
        where = world_matrix(port, scale) if port.ObjectPlacement is not None else element_world
        found[prefix + names[port]] = {
            "location": packed(multiply(multiply(frame, where), FACING_IN)),
            "file": port_facts(port, element_names),
        }
    return found


# --------------------------------------------------------------------------
# A part of a file
# --------------------------------------------------------------------------


def element_names(elements):
    """{element: name} for 'elements': what the file calls each, made one an object can have and unique."""
    return dict(zip(elements, unique([name_of(each.Name, "%s_%d" % (each.is_a(), each.id())) for each in elements])))


def part_of(model, element=None):
    """'(elements, frame, names)': what a part of 'model' is made of, the inverse of the frame it is in, and their names.

    'element' names one element (its GlobalId, or its name), and the part is
    that one at its own origin; without it, the part is every element, where
    the file places it. This is the one answer to "what is a part of this
    file", which the part type builds and the reader's 'as_part' states the
    ports of.
    """
    scale = length_scale(model)
    if element:
        elements = [find_element(model, element)]
        frame = inverse(world_matrix(elements[0], scale))
    else:
        elements = physical_elements(model)
        frame = identity()
    return elements, frame, element_names(elements)


def part_ports(model, elements, frame, names):
    """{name: {"location", "file"}} of the ports of a part made of 'elements' (see 'part_of').

    Named as the file names them when the part is one element, and as
    '<element>/<port>' when it is several, since two elements may each have
    a port of one name.
    """
    scale = length_scale(model)
    ports = {}
    for each in elements:
        prefix = "" if len(elements) == 1 else names[each] + "/"
        ports.update(element_ports(each, frame, scale, prefix=prefix, element_names=names))
    return ports


# --------------------------------------------------------------------------
# What the file says
# --------------------------------------------------------------------------


def _plain(value):
    """'value' as plain data: what a property set holds, without IfcOpenShell's ids."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items() if key != "id"}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, float):
        return round(value, 9)
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    return str(value)


def materials_of(element, scale):
    """'(names, description)': the materials 'element' is made of, by name, and how the file states them.

    The names are distinct and in the order stated; the description is a name
    for one material, and for a set of them - layers, profiles, constituents, a
    list - what each is, with a layer's thickness in millimetres. A part has
    one material, so a set of several is only described for now: parts made of
    layers are partcad/partcad#1059, with IFC's layer sets as its reference case.
    """
    import ifcopenshell.util.element

    try:
        material = ifcopenshell.util.element.get_material(element, should_skip_usage=True)
    except Exception:  # pylint: disable=broad-except
        material = None
    if material is None:
        return [], None

    def name(entity):
        return (getattr(entity, "Name", None) or "") if entity is not None else ""

    if material.is_a("IfcMaterial"):
        return ([material.Name] if material.Name else []), material.Name
    entries = []
    names = []
    if material.is_a("IfcMaterialLayerSet"):
        for layer in material.MaterialLayers or []:
            entry = {"Material": name(layer.Material)}
            if layer.LayerThickness is not None:
                entry["Thickness"] = round(float(layer.LayerThickness) * scale, PRECISION)
            if getattr(layer, "Name", None):
                entry["Name"] = layer.Name
            entries.append(entry)
            names.append(name(layer.Material))
        kind = "Layers"
    elif material.is_a("IfcMaterialProfileSet"):
        for profile in material.MaterialProfiles or []:
            entry = {"Material": name(profile.Material)}
            if getattr(profile, "Name", None):
                entry["Name"] = profile.Name
            if getattr(profile, "Profile", None) is not None and getattr(profile.Profile, "ProfileName", None):
                entry["Profile"] = profile.Profile.ProfileName
            entries.append(entry)
            names.append(name(profile.Material))
        kind = "Profiles"
    elif material.is_a("IfcMaterialConstituentSet"):
        for constituent in material.MaterialConstituents or []:
            entry = {"Material": name(constituent.Material)}
            if getattr(constituent, "Name", None):
                entry["Name"] = constituent.Name
            if getattr(constituent, "Fraction", None) is not None:
                entry["Fraction"] = constituent.Fraction
            entries.append(entry)
            names.append(name(constituent.Material))
        kind = "Constituents"
    elif material.is_a("IfcMaterialList"):
        for each in material.Materials or []:
            entries.append({"Material": name(each)})
            names.append(name(each))
        kind = "Materials"
    else:
        return [], None
    distinct = []
    for each in names:
        if each and each not in distinct:
            distinct.append(each)
    description = {kind: entries}
    if getattr(material, "LayerSetName", None) or getattr(material, "Name", None):
        description["Name"] = getattr(material, "LayerSetName", None) or material.Name
    return distinct, description


def element_facts(element, scale):
    """What the file says of 'element' itself: what 'pc info' shows of the part it becomes, as IFC words it."""
    import ifcopenshell.util.element

    facts = {"Class": element.is_a(), "GlobalId": element.GlobalId}
    for attribute in ("Name", "Description", "ObjectType", "Tag"):
        value = getattr(element, attribute, None)
        if value:
            facts[attribute] = value
    try:
        predefined = ifcopenshell.util.element.get_predefined_type(element)
    except Exception:  # pylint: disable=broad-except
        predefined = None
    if predefined and predefined not in ("NOTDEFINED", "USERDEFINED"):
        facts["PredefinedType"] = predefined
    try:
        element_type = ifcopenshell.util.element.get_type(element)
    except Exception:  # pylint: disable=broad-except
        element_type = None
    if element_type is not None:
        facts["Type"] = {"Class": element_type.is_a(), "Name": element_type.Name or element_type.GlobalId}
    try:
        container = ifcopenshell.util.element.get_container(element)
    except Exception:  # pylint: disable=broad-except
        container = None
    if container is not None:
        facts["Container"] = "%s '%s'" % (container.is_a(), container.Name or container.GlobalId)
    _, material = materials_of(element, scale)
    if material is not None:
        facts["Material"] = material
    for key, only in (("PropertySets", "psets_only"), ("Quantities", "qtos_only")):
        try:
            found = ifcopenshell.util.element.get_psets(element, **{only: True})
        except Exception:  # pylint: disable=broad-except
            found = None
        if found:
            facts[key] = _plain(found)
    return facts


def file_facts(model):
    """What the file says of itself: its schema, who wrote it with what, the project and the unit it measures in."""
    import ifcopenshell.util.unit

    facts = {"Schema": model.schema}
    try:
        header = model.header.file_name
        for key, attribute in (
            ("Name", "name"),
            ("TimeStamp", "time_stamp"),
            ("Author", "author"),
            ("Organization", "organization"),
            ("PreprocessorVersion", "preprocessor_version"),
            ("OriginatingSystem", "originating_system"),
        ):
            value = getattr(header, attribute, None)
            if isinstance(value, (list, tuple)):
                value = ", ".join(str(item) for item in value if item)
            if value:
                facts[key] = str(value)
    except Exception:  # pylint: disable=broad-except
        pass
    projects = model.by_type("IfcProject")
    if projects and projects[0].Name:
        facts["Project"] = projects[0].Name
    try:
        unit = ifcopenshell.util.unit.get_project_unit(model, "LENGTHUNIT")
        if unit is not None:
            facts["LengthUnit"] = ifcopenshell.util.unit.get_full_unit_name(unit)
    except Exception:  # pylint: disable=broad-except
        pass
    return facts


# --------------------------------------------------------------------------
# One element as a file of its own
# --------------------------------------------------------------------------


def _axis2(model, matrix):
    """An 'IfcAxis2Placement3D' of 'matrix', in 'model''s length unit ('matrix' in it too)."""
    return model.createIfcAxis2Placement3D(
        model.createIfcCartesianPoint([float(matrix[row][3]) for row in range(3)]),
        model.createIfcDirection([float(matrix[row][2]) for row in range(3)]),
        model.createIfcDirection([float(matrix[row][0]) for row in range(3)]),
    )


def _in_units(matrix, scale):
    """'matrix' (millimetres) in a file's length unit, 'scale' millimetres each."""
    result = [list(row) for row in matrix]
    for row in range(3):
        result[row][3] /= scale
    return result


def write_element(model, element, path):
    """Write 'element' of 'model' to 'path' as an IFC file of its own, at its own origin.

    What it is made of comes with it - its geometry and its type's, its
    material, its property sets, its styles, its ports and the openings cut
    into it - and the length unit and schema of 'model', so that it is read as
    it was. Its placement is undone: it is a part, and a part is where its own
    geometry is; where 'model' placed it is the assembly's to say. Its ports,
    and its openings, are placed relative to it, where they were.
    """
    import ifcopenshell.api.project
    import ifcopenshell.api.root
    import ifcopenshell.api.system
    import ifcopenshell.guid

    scale = length_scale(model)
    element_world = world_matrix(element, scale)
    to_element = inverse(element_world)

    target = ifcopenshell.api.project.create_file(version=model.schema)
    # Who wrote it, with what: IFC2X3 states it of every entity with a
    # GlobalId, and IfcOpenShell finds them in the file it writes into.
    for kind in ("IfcPersonAndOrganization", "IfcApplication"):
        found = model.by_type(kind)
        if found:
            target.add(found[0])
    source_project = (model.by_type("IfcProject") or [None])[0]
    project = ifcopenshell.api.root.create_entity(
        target, ifc_class="IfcProject", name=(source_project.Name if source_project is not None else None)
    )
    if source_project is not None and source_project.UnitsInContext is not None:
        # The same units, so that nothing is converted on the way: what is
        # copied is in the unit the file measures in.
        project.UnitsInContext = target.add(source_project.UnitsInContext)
    copied = ifcopenshell.api.project.append_asset(target, library=model, element=element)

    # Only this element: an asset may bring the elements it aggregates.
    for other in list(target.by_type("IfcElement")):
        if other != copied and not any(other.is_a(kind) for kind in NOT_PHYSICAL) and other.Representation is not None:
            if other.GlobalId != element.GlobalId:
                ifcopenshell.api.root.remove_product(target, product=other)

    origin = target.createIfcLocalPlacement(None, _axis2(target, identity()))

    def rehome(source_product, target_product):
        """Place 'target_product' relative to the element, where 'source_product' was."""
        relative = multiply(to_element, world_matrix(source_product, scale))
        target_product.ObjectPlacement = target.createIfcLocalPlacement(
            origin, _axis2(target, _in_units(relative, scale))
        )

    # Its ports, which an asset brings along only where they are nested in it
    # (IFC4): an IFC2X3 port is connected to its element instead, and is
    # brought along here.
    copied_ports = {port.GlobalId: port for port in ports_of(copied)}
    for source in ports_of(element):
        port = copied_ports.get(source.GlobalId)
        if port is None:
            port = target.add(source)
            ifcopenshell.api.system.assign_port(target, element=copied, port=port)
        if source.ObjectPlacement is not None:
            rehome(source, port)
        else:
            port.ObjectPlacement = origin
    # The openings cut into it, placed relative to it where they were: brought
    # along with it by the asset where IfcOpenShell does, and here otherwise.
    for relation in getattr(element, "HasOpenings", None) or []:
        opening = relation.RelatedOpeningElement
        if _has_guid(target, opening.GlobalId):
            rehome(opening, target.by_guid(opening.GlobalId))
            continue
        new_opening = target.createIfcOpeningElement(
            opening.GlobalId,
            None,
            opening.Name,
            opening.Description,
            opening.ObjectType,
            None,
            target.add(opening.Representation) if opening.Representation is not None else None,
            opening.Tag,
        )
        rehome(opening, new_opening)
        target.createIfcRelVoidsElement(ifcopenshell.guid.new(), None, None, None, copied, new_opening)
    copied.ObjectPlacement = origin
    target.write(path)
    return path


def _has_guid(model, guid):
    try:
        model.by_guid(guid)
        return True
    except RuntimeError:
        return False
