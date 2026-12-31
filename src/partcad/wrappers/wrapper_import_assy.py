#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

# This script is executed within the python sandbox environment (python runtime)
# to read a STEP assembly and split it into parts + an assembly tree, so the core
# process never has to touch a live OCP object (nor OCCT's STEP-CAF reader) to
# import an assembly. It parses the XDE tree, zeroes each part's placement, writes
# the parts out as STEP files into 'output_folder', and returns a plain-data tree
# the core turns into an .assy file. Deduplication (by bounding box + volume) and
# the OCCT work all happen here; the core only registers the parts and writes YAML.

import hashlib
import math
import os
import sys

# Pinned before the CAD imports below, which load OCP and with it VTK's bundled
# copy of expat: see the note in ocp_serialize. Without this the standard
# library's pyexpat binds to VTK's older expat and any later xml.dom use dies
# with an undefined-symbol ImportError.
import pyexpat  # noqa: F401

from OCP.XCAFApp import XCAFApp_Application
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TDF import TDF_Label, TDF_AttributeIterator
from OCP.TDataStd import TDataStd_Name
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDocStd import TDocStd_Document

from OCP.TopoDS import TopoDS_Shape
from OCP.TopLoc import TopLoc_Location
from OCP.gp import gp_Trsf
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs

from OCP.BRepBndLib import BRepBndLib
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp

from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SOLID, TopAbs_VERTEX

sys.path.append(os.path.dirname(__file__))
from occt_compat import TDF_LabelSequence, Bnd_Box
import step_cmf
import step_kinematics
import step_metadata
import step_products
import step_repair
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again. 2: the parts keep the colours and materials their
# definitions state (see step_cmf), and an instance's own colour is said of the
# link that places it. 3: a colour is read as the sRGB its file states. 4: a
# file PartCAD wrote keeps PartCAD's references (see step_cmf).
# 5: each node says what its product is (see step_products), and the root how
# the file says its occurrences are mated. 6: a product of several solids and
# nothing else is a part per solid, the whole file's as a component's, and one
# with anything beside its solids is one part rather than its solids alone; a
# product split into its solids says so ('split'), and each of its bodies says
# what it is of its STEP product (see 'describe'). 7: every sub-assembly says where
# its own origin is ('origin'), which it is moved to as a part. 8: each solid of
# a component is placed once, where the component's definition has it, rather
# than shifted back by the component's placement in its file (see '_within').
CACHE_VERSION = 8

# signature -> path of the STEP file written for the first shape with it. A later
# shape whose signature matches reuses that file rather than writing a new one.
_shape_cache = {}
# Paths already written, so a distinct geometry that happens to share a STEP label
# with an earlier one gets a fresh file instead of overwriting it.
_used_files = set()
# What the file being imported states of colours and materials ('step_cmf.Facts').
_facts = None
# What the file being imported says its products are ('step_products.read').
_products = None


def get_label_name(label: TDF_Label, default="Unnamed") -> str:
    """Extracts the name from a label if available, otherwise returns the default name."""
    if label.IsNull():
        return default
    iterator = TDF_AttributeIterator(label)
    while iterator.More():
        attr = iterator.Value()
        # OCP 7.9 dropped the static Standard_GUID.IsEqual_s in favour of the
        # instance method IsSame, which compares the same way.
        if attr.ID().IsSame(TDataStd_Name.GetID_s()):
            return attr.Get().ToExtString()  # pyright: ignore[reportAttributeAccessIssue]  # a TDataStd_Name
        iterator.Next()
    return default


def clone_transformation(src: gp_Trsf) -> gp_Trsf:
    """Creates a deep copy of a gp_Trsf transformation matrix."""
    new_trsf = gp_Trsf()
    new_trsf.SetValues(
        src.Value(1, 1),
        src.Value(1, 2),
        src.Value(1, 3),
        src.Value(1, 4),
        src.Value(2, 1),
        src.Value(2, 2),
        src.Value(2, 3),
        src.Value(2, 4),
        src.Value(3, 1),
        src.Value(3, 2),
        src.Value(3, 3),
        src.Value(3, 4),
    )
    return new_trsf


def invert_transformation(src: gp_Trsf) -> gp_Trsf:
    """Returns the inverse of a transformation matrix."""
    inverted_trsf = clone_transformation(src)
    inverted_trsf.Invert()
    return inverted_trsf


def transformation_difference(t1: gp_Trsf, t2: gp_Trsf) -> float:
    """Computes the maximum absolute difference between corresponding matrix elements."""
    return max(abs(t1.Value(row, col) - t2.Value(row, col)) for row in range(1, 4) for col in range(1, 5))


def combine_transformations(parent: gp_Trsf, local: gp_Trsf, tolerance=1e-7) -> gp_Trsf:
    """
    Computes the resulting transformation by applying parent * local.
    If the difference between (parent * local) and local is below the tolerance,
    returns local, assuming it already includes the parent transformation.
    """
    combined_trsf = gp_Trsf()
    combined_trsf.Multiply(parent)
    combined_trsf.Multiply(local)

    return clone_transformation(local if transformation_difference(combined_trsf, local) < tolerance else combined_trsf)


def convert_location(trsf: gp_Trsf, precision=5):
    """
    Converts a transformation into a format: [[tx, ty, tz], [ax, ay, az], angle],
    with rounded values to the specified precision.
    """
    translation = [
        round(trsf.TranslationPart().X(), precision),
        round(trsf.TranslationPart().Y(), precision),
        round(trsf.TranslationPart().Z(), precision),
    ]

    quaternion = trsf.GetRotation()
    w, x, y, z = quaternion.W(), quaternion.X(), quaternion.Y(), quaternion.Z()

    norm = math.sqrt(w * w + x * x + y * y + z * z)
    if norm < 1e-6:
        return [translation, [1.0, 0.0, 0.0], 0.0]

    rotation_angle = 2.0 * math.atan2(math.sqrt(x**2 + y**2 + z**2), w)
    rotation_angle_deg = round(math.degrees(rotation_angle), precision)

    sin_half_angle = math.sin(rotation_angle / 2.0)
    if abs(sin_half_angle) < 1e-6:
        rotation_axis = [1.0, 0.0, 0.0]
    else:
        rotation_axis = [
            round(x / sin_half_angle, precision),
            round(y / sin_half_angle, precision),
            round(z / sin_half_angle, precision),
        ]

    return [translation, rotation_axis, rotation_angle_deg]


def save_shape_to_step(shape: TopoDS_Shape, filename: str):
    """Saves a TopoDS_Shape to a STEP file."""
    wrapper_common.quiet_occt()
    writer = STEPControl_Writer()
    if writer.Transfer(shape, STEPControl_AsIs) != 1 or writer.Write(filename) != 1:
        raise ValueError(f"Failed to write STEP file: {filename}")


def shape_signature(shape: TopoDS_Shape) -> tuple:
    """Computes a unique signature for a shape based on its bounding box and volume."""
    bbox = Bnd_Box()
    BRepBndLib.Add_s(shape, bbox)
    xmin, ymin, zmin, xmax, ymax, zmax = bbox.Get()

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    volume = props.Mass()

    return tuple(round(v, 5) for v in (xmin, ymin, zmin, xmax, ymax, zmax, volume))


def _solids(shape):
    solids = []
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        solids.append(explorer.Current())
        explorer.Next()
    return solids


def _separate_solids(shape):
    """The solids of 'shape' when it is several of them and nothing else; None otherwise.

    What a STEP assembly makes a part of each: a product the file draws as
    several bodies and places as one (a sensor and its bracket, a bolt and its
    nut). A shape with anything beside its solids - a face, a shell no solid
    bounds, an edge or a point of no solid - is not taken apart: a part of each
    solid would drop what is beside them, so the shape stays one part, and is
    judged as it is.
    """
    solids = _solids(shape)
    if len(solids) < 2 or any(
        TopExp_Explorer(shape, kind, TopAbs_SOLID).More() for kind in (TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX)
    ):
        return None
    return solids


def _within(shape, solid) -> gp_Trsf:
    """Where 'solid' is in the definition 'shape' is placed from: its location, less the one 'shape' has.

    A component's shape comes placed where its parent puts it, and so does
    every solid in it; 'combined_trsf', which places the component, would then
    place each solid twice. Where it is placed comes out right either way, but
    not what the solid's file holds: a solid placed twice is written shifted
    back by its placement, so the same solid placed in two places is two
    files, and two parts in the bill of materials.
    """
    return shape.Location().Inverted().Multiplied(solid.Location()).Transformation()


def _solid_parts(name, shape, solids, combined_trsf, override=None):
    """The sub-assembly of 'name' that is a part per solid of 'shape': '<name>_solid<n>', each where it is."""
    children = []
    for idx, solid in enumerate(solids, start=1):
        solid_trsf = combine_transformations(combined_trsf, _within(shape, solid), tolerance=1e-7)
        child = {"type": "part", "name": f"{name}_solid{idx}", "shape": solid, "trsf": solid_trsf}
        if override is not None:
            child["override"] = override
        children.append(child)
    return {"type": "assembly", "name": name, "trsf": combined_trsf, "children": children, "split": True}


def parse_label_recursive(
    label,
    shape_tool,
    parent_trsf: gp_Trsf,
    visited,
    bodies=None,
    descend=False,
    nested=False,
    tagged=False,
):
    """
    Recursively traverses the XDE tree:
      - If it's an Assembly, processes child components.
      - If it's a STEP product of one solid, or of anything beside its solids, creates a part.
      - If it's a STEP product of several solids and nothing else - a component or
        the whole file - splits it into a sub-assembly of a part per solid
        ('_separate_solids'): a part is usually one solid, and what a file draws as
        several bodies (a sensor and its bracket, a bolt and its nut) is an
        assembly of them, each sub-assembly of which is also a part, for the few
        that are wanted whole (see 'flatten_assembly_tree''s 'origin'). One with
        anything beside its solids is not taken apart, so that nothing it holds
        is dropped, and is judged as the part it is.

    'bodies', when given, is what a part can be made of in a shape -- a list of
    them, empty when there is nothing -- and decides both of the last two in the
    solids' place: a shape it finds nothing in is no part at all, and one it finds
    several in is split into them. A reader that has to hand over a body that did
    not come through whole, so that it is judged rather than lost, says what a
    body is.

    'descend' is for a file that states a mechanism, whose links are occurrences
    at any depth: a component that places an assembly is read as that assembly,
    its own components each a node under the name the file gives it, where it
    would otherwise be split into the solids of its compound. 'tagged' says
    the file is a copy with its occurrences tagged (see
    'step_kinematics.tag_text'), which 'descend' needs and a file whose
    products say what they are asks for too: each node is then told the
    occurrence that placed it, read off its label's name, and the name is left
    as it would have been. 'nested' says that 'label' is a component of such an
    assembly, so that the shape it gives is placed in that assembly's
    coordinates, which 'parent_trsf' places in the file's, rather than in the
    file's own.
    """
    if label in visited:
        return None
    visited.add(label)

    # Compute transformation
    local_trsf = shape_tool.GetLocation_s(label).Transformation()
    combined_trsf = combine_transformations(parent_trsf, local_trsf, tolerance=1e-7)

    name = get_label_name(label, default="Unnamed")
    occurrence = None
    if tagged:
        occurrence, name = step_kinematics.untag(name)

    node = _parse_node(
        label,
        shape_tool,
        combined_trsf,
        name,
        visited,
        bodies,
        descend,
        parent_trsf if nested else None,
        tagged,
    )
    if node is not None and occurrence is not None:
        node["occurrence"] = occurrence
    if node is not None and node.get("split"):
        # Which product each solid is a body of - the root's where nothing
        # placed it - which tells two products' bodies apart (see '_body_of').
        for child in node["children"]:
            child["body_of"] = occurrence
    return node


def _parse_node(label, shape_tool, combined_trsf, name, visited, bodies, descend, placed_in, tagged=False):
    """The node of one label, its placement and its name worked out (see 'parse_label_recursive')."""
    # Handle Assembly
    if shape_tool.IsAssembly_s(label):
        node = {"type": "assembly", "name": name, "trsf": combined_trsf, "children": []}

        child_labels = TDF_LabelSequence()
        shape_tool.GetComponents_s(label, child_labels)

        for i in range(child_labels.Length()):
            child_label = child_labels.Value(i + 1)
            child_node = parse_label_recursive(
                child_label, shape_tool, combined_trsf, visited, bodies, descend, tagged=tagged
            )
            if child_node:
                node["children"].append(child_node)

        return node

    # A component placing an assembly, read as that assembly. Its components are
    # the definition's, shared by every place it is used, so each placement
    # reads them afresh.
    if descend and shape_tool.IsReference_s(label):
        referred = TDF_Label()
        if shape_tool.GetReferredShape_s(label, referred) and shape_tool.IsAssembly_s(referred):
            node = {"type": "assembly", "name": name, "trsf": combined_trsf, "children": []}
            child_labels = TDF_LabelSequence()
            shape_tool.GetComponents_s(referred, child_labels)
            seen = set()
            for i in range(child_labels.Length()):
                child_node = parse_label_recursive(
                    child_labels.Value(i + 1), shape_tool, combined_trsf, seen, bodies, descend, True, tagged
                )
                if child_node:
                    node["children"].append(child_node)
            return node

    # The colour this instance sets itself, whatever its definition says: an
    # overriding style on an occurrence, said of the link that places it.
    override = step_cmf.instance_color(label)

    shape = shape_tool.GetShape_s(label)
    if placed_in is not None and not shape.IsNull():
        # Into the file's coordinates, where every other shape is.
        shape = shape.Moved(TopLoc_Location(placed_in))
    if shape.IsNull():
        return None

    # A product - the whole file's or a component's - of several solids and
    # nothing else is a part per solid; any other is one part, as it is.
    if bodies is None:
        solids = _separate_solids(shape)
        if solids is not None:
            return _solid_parts(name, shape, solids, combined_trsf, override)
        return {"type": "part", "name": name, "shape": shape, "trsf": combined_trsf, "override": override}

    # A reader that says what a body is: every shape split by it.
    solids = bodies(shape)
    if not solids:
        return None
    if len(solids) == 1:
        # The body alone, without the curves and points beside it.
        solid = solids[0]
        solid_trsf = combine_transformations(combined_trsf, _within(shape, solid), tolerance=1e-7)
        return {"type": "part", "name": name, "shape": solid, "trsf": solid_trsf, "override": override}
    child_nodes = []
    for idx, solid in enumerate(solids, start=1):
        solid_trsf = combine_transformations(combined_trsf, _within(shape, solid), tolerance=1e-7)
        child_nodes.append({"type": "part", "name": f"{name}_solid{idx}", "shape": solid, "trsf": solid_trsf})
    # One product drawn as several solids: what the file says the product is
    # belongs to this group, not to any one solid of it.
    return {"type": "assembly", "name": name, "trsf": combined_trsf, "children": child_nodes, "split": True}


def parse_step_tree(step_file: str, bodies=None, descend=False, tagged=False):
    """Reads a STEP file and returns a hierarchical structure of its components.

    'bodies' is what a part can be made of in a shape, 'descend' whether a
    component placing an assembly is read as one, and 'tagged' whether the
    file is a copy with its occurrences tagged (see 'parse_label_recursive').
    """
    if not os.path.isfile(step_file):
        raise FileNotFoundError(step_file)

    app = XCAFApp_Application.GetApplication_s()
    doc = TDocStd_Document(TCollection_ExtendedString("XDE-doc"))
    app.NewDocument(TCollection_ExtendedString("XmlXCAF"), doc)

    wrapper_common.quiet_occt()
    reader = STEPCAFControl_Reader()
    # What OpenCASCADE would crash on is repaired first (see step_repair).
    with step_repair.readable(step_file) as readable_path:
        read = reader.ReadFile(readable_path)
    if read != IFSelect_RetDone or reader.Transfer(doc) != 1:
        raise ValueError(f"Failed to read STEP file: {step_file}")
    return parse_document(doc, bodies=bodies, descend=descend, tagged=tagged)


def parse_document(doc, bodies=None, descend=False, tagged=False):
    """The hierarchical structure of an XCAF document's components, and what it states of their CMF.

    'bodies', 'descend' and 'tagged' are as 'parse_label_recursive' takes them.
    """
    shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    root_nodes = []
    free_shapes = TDF_LabelSequence()
    shape_tool.GetFreeShapes(free_shapes)
    identity_trsf = gp_Trsf()

    for i in range(free_shapes.Length()):
        label = free_shapes.Value(i + 1)
        root_nodes.append(
            parse_label_recursive(label, shape_tool, identity_trsf, set(), bodies, descend, tagged=tagged)
        )

    # What the file states of its products' colours and materials, for the
    # part files to keep (see 'flatten_assembly_tree').
    global _facts
    _facts = step_cmf.Facts(doc)
    return root_nodes


def flatten_assembly_tree(node, output_folder: str, precision: int):
    """Converts a hierarchical assembly tree into flat data, writing STEP files.

    Assembly nodes become '{"type": "assembly", "name", "links": [...], "origin"}',
    'origin' moving what the sub-assembly holds from where the file places it
    to the sub-assembly's own origin, which is where it is as one part. Part
    nodes have their placement zeroed out, are written to a STEP file under
    'output_folder' (deduplicated by signature), and become
    '{"type": "part", "name", "part_file", "location"}'. The core resolves
    'part_file' to a registered part name and builds the .assy from this tree.
    """
    node_type = node["type"]
    node_name = node["name"]
    global_trsf = node["trsf"]

    if node_type == "assembly":
        flat = {
            "type": "assembly",
            "name": node_name,
            "links": [flatten_assembly_tree(ch, output_folder, precision) for ch in node.get("children", [])],
        }
        if node.get("occurrence") is not None:
            flat["occurrence"] = node["occurrence"]
        if node.get("split"):
            flat["split"] = True
        # The placements below are the file's, folded down from every parent:
        # the inverse of this one puts them back where the sub-assembly's own
        # definition has them.
        flat["origin"] = convert_location(invert_transformation(global_trsf), precision)
        return flat

    shape = node["shape"]
    zeroed_shape = BRepBuilderAPI_Transform(shape, invert_transformation(global_trsf), True).Shape()
    # What the definition states, matched by partner: the instance's solids are
    # its definition's, placed. Addressed by index, which the copy above keeps.
    section = step_cmf.section_of(shape, _facts, by_partner=True) if _facts is not None else None
    # Two definitions of one geometry in two colours are two parts.
    # What the body is, whatever it is called: its geometry and how it looks.
    body = shape_signature(zeroed_shape) + _colors_of(section)
    signature = body + _part_number_of(node) + _body_of(node)

    if signature in _shape_cache:
        part_file = _shape_cache[signature]
    else:
        # 'import_part' used Path(part_name).name for the file name, so any path
        # separator a STEP label carried is dropped from the file on disk.
        file_safe_name = os.path.basename(node_name)
        part_file = os.path.join(output_folder, f"{file_safe_name}.step")
        # STEP assemblies often repeat component names across different geometry.
        # If this name's file is already taken by another signature, pick a fresh
        # one so the second shape does not overwrite the first's file (which would
        # silently give the first part the second's geometry).
        suffix = 1
        while part_file in _used_files:
            part_file = os.path.join(output_folder, f"{file_safe_name}_{suffix}.step")
            suffix += 1
        _used_files.add(part_file)
        if section is not None:
            step_cmf.write(part_file, zeroed_shape, section)
        else:
            save_shape_to_step(zeroed_shape, part_file)
        _shape_cache[signature] = part_file

    link = {
        "type": "part",
        "name": node_name,
        "part_file": part_file,
        "location": convert_location(global_trsf, precision),
    }
    override = node.get("override")
    if override is not None:
        link["cmf"] = {"color": override[0], "rgba": list(override[1])}
    if node.get("occurrence") is not None:
        link["occurrence"] = node["occurrence"]
    if "body_of" in node:
        # Which body of its product this is, by what it is - its geometry and
        # its look, which tell its files apart within the product - and by no
        # name: the same body of the same product is one item of its SKU
        # whatever file, and whatever name in it, it comes from, and two
        # bodies of one product are two items (see '_bodies_of').
        link["body_item"] = "body-" + hashlib.sha256(repr(body).encode()).hexdigest()[:12]
    return link


def _part_number_of(node) -> tuple:
    """The part number of the product a node places, as part of its signature: two part numbers are two parts.

    Only a number that is more than the product's name: most exporters write
    the name again as the id, and FreeCAD names every copy of a part a product
    of its own, which a signature keyed on that would split into a BoM line per
    copy.
    """
    if _products is None or node.get("occurrence") is None:
        return ()
    facts = step_products.of_occurrence(_products, node["occurrence"])
    number = facts.get("id")
    return (number,) if number and number != facts.get("name") else ()


def _body_of(node) -> tuple:
    """What of its product a body's signature holds: two products' bodies of one geometry are two parts.

    The part number, as '_part_number_of' takes it, the density, and whether
    it is made or bought and from whom: what is said of each body is what its
    product says of all of it (see 'describe'), so one file for the bodies of
    two products would give one of them the other's weight, or the other's
    supplier.
    """
    if _products is None or "body_of" not in node:
        return ()
    facts = step_products.of_occurrence(_products, node["body_of"])
    number = facts.get("id")
    key = (number,) if number and number != facts.get("name") else ()
    if facts.get("density") is not None:
        key += (("density", facts["density"]),)
    if facts.get("makeOrBuy"):
        key += (("makeOrBuy", facts["makeOrBuy"]),)
    if facts.get("organizations"):
        organizations = facts["organizations"]
        key += (("organizations", tuple((role, tuple(organizations[role])) for role in sorted(organizations))),)
    return key


def _colors_of(section) -> tuple:
    """What a part's section states, as part of its signature: two parts of one geometry in different colours or
    materials are two parts."""
    if section is None:
        return ()
    stated = tuple((s.color or "", s.material or "", s.finish or "") for s in section.sets)
    return stated + tuple(section.faces) + tuple(section.solids)


def flatten(node, output_folder: str, precision: int, products=None):
    """'flatten_assembly_tree' for one whole tree: its files, and nothing remembered from another.

    'products' is what the file says its products are, which tells two parts of
    one geometry apart by their part numbers.
    """
    global _products
    _shape_cache.clear()
    _used_files.clear()
    _products = products
    try:
        return flatten_assembly_tree(node, output_folder, precision)
    finally:
        _products = None


def read_mechanism(text: str):
    """What the Part 21 'text' states of how its parts move (see 'step_kinematics'), with a pair at least; or None.

    Returns ``(mechanism, warnings)``.
    """
    mechanism = step_kinematics.read(text)
    if mechanism is None:
        return None, []
    if not mechanism["pairs"]:
        return None, mechanism["warnings"] + [
            "The file states kinematic links and no pair that joins two of them: the assembly is read without them"
        ]
    return mechanism, []


def describe(node, descriptions, products=None):
    """Say what each node of a flattened tree is, where the file's products say so.

    A node is described by the product its occurrence uses, and the root by the
    product nothing uses (see 'step_metadata.descriptions'). What else the file
    says that product is - its part number, its version, whether it is made or
    bought and from whom, its density, what its writer measured of it (see
    'step_products') - is the node's 'product'. The solids a product is split
    into are parts of it rather than it: what the product is stays with the
    group they are ('split'), and each of them is weighed at the density the
    product states, which is that of what all of it is made of, and is one of
    the items the product is when it is bought ('bodyOf', see '_bodies_of').
    """

    def walk(node):
        description = descriptions["occurrences"].get(node.get("occurrence"))
        if description:
            node["description"] = description
        if products is not None and node.get("occurrence") is not None:
            facts = step_products.of_occurrence(products, node["occurrence"])
            if facts:
                node["product"] = facts
                _bodies_of(node)
        for child in node.get("links", []):
            walk(child)

    walk(node)
    if descriptions.get("root") and "occurrence" not in node:
        node["description"] = descriptions["root"]
    if products is not None and "occurrence" not in node:
        facts = step_products.of_occurrence(products, None)
        if facts:
            node["product"] = facts
            _bodies_of(node)
    return node


def _bodies_of(node):
    """Say of each solid a 'split' product node is made of what it is of that product, and nothing else of it.

    Its density, which is the product's ('density'), and which product it is
    a body of: the product's part number, whether it is made or bought and
    from whom, which of its bodies this is (by its geometry, so that the same
    body of one product read from two files is one item of it) and how many of
    it the product is made of ('bodyOf'). A product that is bought is one SKU
    of several items, and each body is one of them: ordering the product once
    orders every body of it.
    """
    facts = node.get("product") or {}
    if not node.get("split") or not facts:
        return
    links = [link for link in node.get("links", []) if link.get("type") == "part"]
    copies = {}
    for link in links:
        copies[link["part_file"]] = copies.get(link["part_file"], 0) + 1
    product = {key: facts[key] for key in ("id", "name", "makeOrBuy", "organizations") if facts.get(key)}
    for link in links:
        if "product" in link:
            continue
        body = {}
        if facts.get("density") is not None:
            body["density"] = facts["density"]
        if product:
            item = link.get("body_item") or os.path.splitext(os.path.basename(link["part_file"]))[0]
            body["bodyOf"] = dict(product, item=item, count=copies[link["part_file"]])
        if body:
            link["product"] = body


def place_mechanism(mechanism: dict, root: dict) -> dict:
    """The mechanism, tied to the nodes of the tree read with it.

    ``{"name", "base", "links", "pairs", "states", "warnings"}``. Each link is
    ``{"name", "occurrences", "root", "frame"}``: the occurrence records whose
    nodes it is made of (a node's whole subtree, but for what another link
    claims within it), whether it is the whole assembly, and where its
    coordinates are -- the placement, in the file's, of the occurrence its
    frames are stated in. The pairs are as 'step_kinematics.read' gives them.
    With no links, the mechanism could not be put on the tree, and the warnings
    say why.
    """
    nodes = {}

    def walk(node):
        if node.get("occurrence") is not None:
            nodes.setdefault(node["occurrence"], []).append(node)
        for child in node.get("children", []):
            walk(child)

    walk(root)
    claims, warnings = step_kinematics.resolve(
        mechanism, {occurrence: len(found) for occurrence, found in nodes.items()}
    )
    placed = {"name": mechanism["name"], "base": mechanism["base"], "warnings": mechanism["warnings"] + warnings}
    if claims is None:
        placed.update(links=[], pairs=[])
        return placed

    links = []
    for name, claim in claims.items():
        frame = gp_Trsf() if claim["frame"] in (None, "root") else nodes[claim["frame"]][0]["trsf"]
        links.append(
            {
                "name": name,
                "occurrences": claim["occurrences"],
                "root": claim["root"],
                "frame": convert_location(frame, 12),
            }
        )
    placed.update(links=links, pairs=mechanism["pairs"], states=mechanism.get("states") or [])
    return placed


def process(request):
    """The tree of the assembly file a request names, and what it states of how its parts move.

    Returns ``(root, mechanism)``: the mechanism is read only when the request
    asks for it ('"mechanism": true') and the file states one, and is None
    otherwise.
    """
    assembly_file = request["assembly_file"]
    file_type = request["file_type"]
    assembly_name = request["assembly_name"]
    output_folder = request["output_folder"]
    precision = request.get("precision", 5)

    # Nothing a previous file stated: 'parse_document' states this one's, and
    # 'flatten' starts the files afresh.
    global _facts
    _facts = None

    if file_type.lower() not in ("step", "stp"):
        raise ValueError(f"Unsupported assembly file type: {file_type}")
    with open(assembly_file, "rb") as f:
        # Part 21 is 7-bit text with escapes for anything else, so latin-1 is a
        # lossless way to get at it as a string.
        text = f.read().decode("latin-1")

    mechanism, warnings = read_mechanism(text) if request.get("mechanism") else (None, [])
    descriptions = step_metadata.descriptions(text)
    products = step_products.read(text)
    mated = step_products.matings(text)
    if mechanism is not None or descriptions["occurrences"] or mated["mated"] or step_products.informative(products):
        # Read so that every node knows the occurrence that placed it: what a
        # link is made of, and what a product says it is, are said of those.
        with step_kinematics.tagged(assembly_file, text) as tagged_path:
            root_nodes = parse_step_tree(tagged_path, descend=mechanism is not None, tagged=True)
    else:
        root_nodes = parse_step_tree(assembly_file)
    if not root_nodes or all(node is None for node in root_nodes):
        raise ValueError(f"No shapes found in {assembly_file}")
    root_nodes = [node for node in root_nodes if node is not None]

    # If multiple root nodes exist, wrap them in a synthetic top-level assembly.
    if len(root_nodes) > 1:
        final_structure = {
            "type": "assembly",
            "name": f"{assembly_name}_top",
            "trsf": gp_Trsf(),
            "children": root_nodes,
        }
    else:
        final_structure = root_nodes[0]

    placed = None
    if mechanism is not None:
        placed = place_mechanism(mechanism, final_structure)
    elif warnings:
        placed = {"warnings": warnings, "links": [], "pairs": []}
    root = describe(flatten(final_structure, output_folder, precision, products), descriptions, products)
    if mated["mated"] or mated["constraints"]:
        root["matings"] = mated
    return root, placed


if __name__ == "__main__":
    # argv[1] carries the operation name for readability in process listings; the
    # authoritative request travels via stdin.
    _, request = wrapper_common.handle_input()
    try:
        root, mechanism = process(request)
        model = {"success": True, "exception": None, "root": root, "mechanism": mechanism}
    except Exception as e:
        wrapper_common.handle_exception(e)
        model = {"success": False, "exception": str(e), "root": None, "mechanism": None}
    wrapper_common.handle_output(model)
