#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The 'ifc' assembly type: an IFC file as an assembly, a part per element, placed where the file places it.

IFC is a list of placed elements rather than a tree of products: a wall, a
beam, a pipe segment, a valve, each with its own placement, geometry, material,
property sets and - for the ones that carry a medium - the ports it is
connected to its neighbours through. Read as an assembly, each element that is
a thing of its own (see 'ifc_model.physical_elements') is a part, placed where
the file places it, and the assembly holds them side by side: one list, which
is what lets an element be connected to any other one by its ports.

Each element is written out as an IFC file of its own - its geometry and its
type's, its material, property sets, styles, its ports and the openings cut
into it, at its own origin ('ifc_model.write_element') - and is read by the
'ifc' part type, so a part of an IFC assembly is read exactly as an IFC part
is, colours, material and all. What the spatial structure says - the site, the
building, the storey an element is on - stays in the element's file, which is
what 'pc info' of the part reports.

A part node carries the ports of its element, in the part's own frame
('ports'), and the result carries the connections the file makes between them
('IfcRelConnectsPorts'): which port of which part meets which port of which.
The assembly type places its parts by their placements and has no use for
either; 'pc import assembly' declares each part with its ports and connects
the parts by them ('connectPorts:').

A part is usually one solid, so an element drawn as several bodies - a hanger and
the bolts through it, written as one 'IfcBuildingElementProxy' - is a sub-assembly
of a part per body ('<element>_solid<n>', each the element's file read with
the 'ifc' part type's 'body' parameter). The sub-assembly is the whole element
as a part as well, for the few that are wanted whole: its node names the
element's file, and the assembly registers it under the element's own name,
placed nowhere and listed nowhere (see 'AssemblyFactoryImported.handle_node').
An element with anything but solids in it, or with ports, which belong to the
element and not to one of its bodies, is left whole, as it is when it is
imported as a part.

The import contract is 'wrappers/wrapper_import.py''s: a file goes in, a tree of
placed parts comes out, each part naming the file it is read from.
"""

import os
import sys
from typing import Any

# Siblings are imported by bare name, and the sandbox sets PYTHONSAFEPATH.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# Raise with any change to what this produces (see 'partcad.code_version'),
# including to what 'ifc_model' reads and to the IfcOpenShell it is read with.
#
# 2: every port is turned to face into its part (see 'ifc_model.FACING_IN').
# 3: read with IfcOpenShell 0.8.5.
# 4: an element of several bodies is a part per body, and is one part as well.
CACHE_VERSION = 4


def _description(element):
    """What a part of 'element' is described as: what the file says it is, and what it calls it."""
    words = [element.Description or "", element.Name or ""]
    said = " - ".join(word for word in words if word)
    return "%s%s" % (element.is_a(), (": " + said) if said else "")


def _bodies(part_file):
    """How many bodies an element's file is, as the reader takes it apart (see 'part_ifc.bodies_of')."""
    import part_ifc

    shape, _, _, _ = part_ifc.read(part_file)
    return part_ifc.bodies_of(shape)


def _body_parts(node, element, count, precision, taken):
    """'node', an element of 'count' bodies, as the sub-assembly of a part per body.

    A part is registered by its name, so a body is named apart from every name
    in 'taken' - every element's, and every body's named before it - which it
    is added to: a file may hold an element called '<element>_solid1' too.
    """
    import ifc_model

    links = []
    for index in range(1, count + 1):
        name = base = "%s_solid%d" % (node["name"], index)
        number = 1
        while name in taken:
            number += 1
            name = "%s_%d" % (base, number)
        taken.add(name)
        link: dict[str, Any] = dict(node, name=name)
        link["location"] = ifc_model.packed(ifc_model.identity(), precision)
        link["part_desc"] = "%s - body %d of %d" % (_description(element), index, count)
        link["part_parameters"] = {"body": {"type": "int", "default": index}}
        links.append(link)
    # The element as one part as well: its own file, read whole.
    whole = {key: node[key] for key in ("part_file", "part_type", "part_desc", "element_noun") if key in node}
    return dict(
        whole,
        type="assembly",
        name=node["name"],
        location=node["location"],
        links=links,
        element=node["element"],
    )


def read(source, output_folder, precision=None):
    """The tree, connections and facts of the IFC file at 'source', one IFC file per element written into 'output_folder'.

    An element of several bodies is a sub-assembly of a part per body (see the module).
    """
    import ifc_model

    precision = ifc_model.PRECISION if precision is None else int(precision)
    model = ifc_model.open_model(source)
    scale = ifc_model.length_scale(model)
    elements = ifc_model.physical_elements(model)
    if not elements:
        raise RuntimeError("%s holds no element with a shape" % os.path.basename(source))
    os.makedirs(output_folder, exist_ok=True)

    names = ifc_model.element_names(elements)
    taken = set(names.values())
    links = []
    port_names = {}
    warnings = []
    for element in elements:
        name = names[element]
        part_file = os.path.join(output_folder, name + ".ifc")
        try:
            ifc_model.write_element(model, element, part_file)
        except Exception as e:  # pylint: disable=broad-except
            warnings.append(
                "the element '%s' (%s) could not be written out, and is left out: %s" % (name, element.GlobalId, e)
            )
            continue
        world = ifc_model.world_matrix(element, scale)
        frame = ifc_model.inverse(world)
        ports = ifc_model.element_ports(element, frame, scale, element_names=names)
        named = ifc_model.port_names(ifc_model.ports_of(element))
        for port, port_name in named.items():
            port_names[port] = (name, port_name)
        node = {
            "type": "part",
            "name": name,
            "part_file": part_file,
            "part_type": "ifc",
            "location": ifc_model.packed(world, precision),
            "part_desc": _description(element),
            "element_noun": element.is_a(),
            "element": {"GlobalId": element.GlobalId, "Class": element.is_a()},
        }
        if ports:
            node["ports"] = {port_name: port["location"] for port_name, port in ports.items()}
            node["port_facts"] = {port_name: port["file"] for port_name, port in ports.items()}
        else:
            try:
                count = _bodies(part_file)
            except Exception as e:  # pylint: disable=broad-except
                # Built as the part it is otherwise, which says what is wrong
                # with it when it is used - and the rest are read all the same.
                warnings.append(
                    "the element '%s' (%s) could not be built to count its bodies, and is left whole: %s"
                    % (name, element.GlobalId, e)
                )
                count = 1
            if count > 1:
                node = _body_parts(node, element, count, precision, taken)
        links.append(node)
    if not links:
        raise RuntimeError("%s: no element could be written out" % os.path.basename(source))

    # Each connection once, from the port that says it is connected and to the
    # one it is connected to, in the order the file states the ports.
    connections = []
    seen = set()
    for port in sorted(port_names, key=lambda each: each.id()):
        other = ifc_model.connected_port(port)
        if other is None or other not in port_names:
            continue
        pair = frozenset((port.id(), other.id()))
        if pair in seen or port == other:
            continue
        seen.add(pair)
        (from_link, from_port), (to_link, to_port) = port_names[port], port_names[other]
        if from_link == to_link:
            continue
        connection: dict[str, Any] = {
            "from": {"link": from_link, "port": from_port},
            "to": {"link": to_link, "port": to_port},
        }
        flow = getattr(port, "FlowDirection", None)
        if flow and flow != "NOTDEFINED":
            connection["flow"] = str(flow)
        connections.append(connection)

    model_name = ifc_model.name_of(os.path.splitext(os.path.basename(source))[0], "model")
    # Of the elements written out, which are the assembly's parts.
    classes = {}
    for link in links:
        classes[link["element"]["Class"]] = classes.get(link["element"]["Class"], 0) + 1
    info = {
        "IFC": ifc_model.file_facts(model),
        "IfcElements": {"Count": len(links), "Classes": dict(sorted(classes.items()))},
    }
    if connections:
        info["IfcElements"]["PortConnections"] = len(connections)
    root = {"type": "assembly", "name": model_name, "links": links}
    projects = model.by_type("IfcProject")
    if projects and (projects[0].Description or projects[0].Name):
        # What the assembly is described as when it is imported (see 'import_assy').
        root["description"] = projects[0].Description or "The IFC project '%s'" % projects[0].Name
    return {
        "root": root,
        "model_name": model_name,
        "connections": connections,
        "info": info,
        "warnings": warnings,
    }


def read_as_part(source, element=None):
    """What a part of the IFC file at 'source' is, as an 'ifc' part reads it: a part node and the ports it has.

    The answer to 'as_part' (the declaration's 'partPorts'): nothing is
    written, and nothing is built - a port is a placement.
    """
    import ifc_model

    model = ifc_model.open_model(source)
    elements, frame, names = ifc_model.part_of(model, element)
    if not elements:
        raise RuntimeError("%s holds no element with a shape" % os.path.basename(source))
    ports = ifc_model.part_ports(model, elements, frame, names)
    node: dict[str, Any] = {
        "type": "part",
        "name": ifc_model.name_of(os.path.splitext(os.path.basename(source))[0], "part"),
    }
    if ports:
        node["ports"] = {name: port["location"] for name, port in ports.items()}
        node["port_facts"] = {name: port["file"] for name, port in ports.items()}
    if len(elements) == 1:
        node["part_desc"] = _description(elements[0])
    return {"root": node}


def process(_path, request):
    if request.get("as_part"):
        return read_as_part(request["source_file"], request.get("element") or None)
    return read(request["source_file"], request["output_folder"], request.get("precision"))
