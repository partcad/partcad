#
# PartCAD print service packages, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A print as the project of a slicer: a '.3mf' with the model and every setting it is to be sliced with.

The kind Bambu Studio and OrcaSlicer save, for the printer 3DAPI prints on. Its
settings are three presets OrcaSlicer publishes - the machine, the process and
the filament - with what the part was analysed with written over them, so that
a slicer reads a whole project out of it: how the printer starts as well as how
many walls there are.

The presets are OrcaSlicer's, under its own licence (AGPL-3.0), and are not in
this package: they are read from its repository, at one commit and by digest,
the first time they are needed.
"""

import hashlib
import io
import json
import os
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from xml.sax.saxutils import quoteattr

from printing import Refused

# OrcaSlicer 2.3.1.
VERSION = "2.3.1"
SOURCE = "https://raw.githubusercontent.com/OrcaSlicer/OrcaSlicer/f2d10a0b5760c142e532e09f26fabd485579234c/"
SOURCE_DIRECTORY = "resources/profiles/BBL/"
MACHINE = "Bambu Lab P1S 0.4 nozzle"
PROCESS = "0.20mm Standard @BBL X1C"
FILAMENTS = {"pla": "Generic PLA", "petg": "Generic PETG"}

# Every file the presets above are made of, by its SHA-256.
FILES = {
    "machine/Bambu Lab P1S 0.4 nozzle.json": "355040ef76c728c9b965148935eeb94a911ccc2ce38eb57ab9674ef6178e3ece",
    "machine/fdm_bbl_3dp_001_common.json": "93f924104f631a0174d05cbdc205888b7e5414e7759fe7271359a1f55a88f3de",
    "machine/fdm_machine_common.json": "5b7b50ddc53d98a515ac109e19d10cdd4732f386119ec42347d82480acc7b6ad",
    "process/0.20mm Standard @BBL X1C.json": "f293adaf1eb48a14dee40cf611a664c9246a3c01b3829ce5afcd7900645a2372",
    "process/fdm_process_single_0.20.json": "ef2f442677b516910e1ae687575cd37079a6312884f636761e0569ab9fcba4e3",
    "process/fdm_process_single_common.json": "8b667b6bdee7f3048bf84ccf07ab7bdee78eb1d23a2f05df5b0085280fbdc0c1",
    "process/fdm_process_common.json": "0facd39dce89d7e2bb8c877b2c1eed6bc737b6211121b532cdba867ee10849a8",
    "filament/Generic PLA.json": "c8c71a010b8e24fc99467849e31844db7d7bf5544969c865c22eaae73e47120c",
    "filament/Generic PLA @base.json": "530b745e2062c4c577d7acce3601ac7586fc65de394726252354bec0ade3e4c5",
    "filament/fdm_filament_pla.json": "28c7d86b5a9de358cdcf08627893e9badc60d996973b071ac4e65bb47083d5cf",
    "filament/fdm_filament_common.json": "a79df47371c58390302dec3bfb8edf4538e7c6140fc3891e529447544c249d51",
    "filament/Generic PETG.json": "bd00a0a084f9cbfa7287eb1715505847edc4a5c816b82cab2679f6a56edea9b7",
    "filament/Generic PETG @base.json": "6f6c6f213537cf75ab87f5eae7454a876ca268208d70f6b241c5396224a95b1a",
    "filament/fdm_filament_pet.json": "c838940b09485d46eda24b05c4d62e08ae758b6c5890a27d515ec5180243821b",
}

# Where a preset says which it is rather than what it sets.
ABOUT = (
    "compatible_printers compatible_printers_condition compatible_prints compatible_prints_condition description "
    "filament_id from inherits instantiation name setting_id type version"
).split()

# The middle of the P1S's plate.
CENTRE = (128.0, 128.0)

# What of a print PartCAD analysed, by the slicer's names: what 3DAPI's copy is held to.
WIDTHS = ("outer_wall_line_width", "inner_wall_line_width", "sparse_infill_line_width", "top_surface_line_width")
HELD = (
    "layer_height",
    "wall_loops",
    "top_shell_layers",
    "bottom_shell_layers",
    "sparse_infill_density",
    "sparse_infill_pattern",
) + WIDTHS

# PartCAD's settings that are numbers of the process as they are.
COUNTS = {"walls": "wall_loops", "topLayers": "top_shell_layers", "bottomLayers": "bottom_shell_layers"}
# PartCAD's infill patterns that the slicer has under another name.
PATTERNS = {"rectilinear": "zig-zag", "lines": "line"}
SPEEDS = ("outer_wall_speed", "inner_wall_speed", "sparse_infill_speed", "internal_solid_infill_speed")
ACCELERATIONS = ("default_acceleration", "outer_wall_acceleration", "top_surface_acceleration")

# What this package's printer states where the presets set each kind of line
# apart: a part printed at these is printed at the presets' own.
PRINTER = {"lineWidth": 0.42, "feed": 200.0 * 60.0, "travel": 500.0 * 60.0, "acceleration": 5000.0}

SETTINGS_FILE = "Metadata/project_settings.config"
MODEL_SETTINGS_FILE = "Metadata/model_settings.config"
# Far more than either has: a project out of somebody's storage is read with a bound.
LARGEST_SETTINGS = 8 * 1000 * 1000


class NotAProject(Exception):
    """A file that holds no slicer's settings."""


def text(value) -> str:
    """A number as the slicer writes one: no more digits than it has."""
    return ("%.6f" % float(value)).rstrip("0").rstrip(".") or "0"


def like(preset, value: str):
    """A value the way the preset has it: for each of its extruders, or once."""
    return [value] * len(preset) if isinstance(preset, list) else value


def cache() -> str:
    return os.path.join(tempfile.gettempdir(), "partcad-3dapi", "orcaslicer-" + VERSION)


def published(name: str) -> dict:
    """One of OrcaSlicer's files, out of the cache where it is there, and never one that is not the one named above."""
    kept = os.path.join(cache(), hashlib.sha256(name.encode("utf-8")).hexdigest()[:16] + ".json")
    try:
        with open(kept, "rb") as stream:
            data = stream.read(LARGEST_SETTINGS)
        if hashlib.sha256(data).hexdigest() == FILES[name]:
            return json.loads(data)
    except OSError:
        pass
    address = SOURCE + urllib.parse.quote(SOURCE_DIRECTORY + name)
    try:
        with urllib.request.urlopen(
            urllib.request.Request(address, headers={"User-Agent": "partcad"}), timeout=60
        ) as answer:
            data = answer.read(LARGEST_SETTINGS)
    except (urllib.error.URLError, OSError) as e:
        raise Refused("the settings of the printer could not be read from OrcaSlicer's repository: %s" % e)
    if hashlib.sha256(data).hexdigest() != FILES[name]:
        raise Refused("OrcaSlicer's repository answered with another file than its '%s'" % name)
    try:
        os.makedirs(os.path.dirname(kept), exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=os.path.dirname(kept))
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.replace(temporary, kept)
    except OSError:
        pass  # Read again the next time.
    return json.loads(data)


def preset(kind: str, name: str) -> dict:
    """A preset with everything it inherits, the nearest over the rest."""
    chain = []
    while name:
        found = published("%s/%s.json" % (kind, name))
        chain.append(found)
        name = found.get("inherits")
    done = {}
    for found in reversed(chain):
        done.update(found)
    return done


def settings(printed: dict, plastic: str, color: str) -> dict:
    """The project's settings: the presets of the printer, with 'printed' - what the part was analysed with - over them."""
    machine, process = preset("machine", MACHINE), preset("process", PROCESS)
    filament = preset("filament", FILAMENTS[plastic])
    said = {"process": {}, "filament": {}}

    if printed.get("layerHeight") is not None:
        said["process"]["layer_height"] = text(printed["layerHeight"])
        said["process"]["initial_layer_print_height"] = text(printed["layerHeight"])
    for key, name in COUNTS.items():
        if printed.get(key) is not None:
            said["process"][name] = str(int(printed[key]))
    if printed.get("infill") is not None:
        said["process"]["sparse_infill_density"] = text(float(printed["infill"]) * 100.0) + "%"
    if printed.get("infillPattern"):
        pattern = str(printed["infillPattern"])
        said["process"]["sparse_infill_pattern"] = PATTERNS.get(pattern, pattern)
    # The presets print the inside wider and faster than the outside, and
    # PartCAD has one figure for both: a part that has its own is given it.
    for key, names, unit in (
        ("lineWidth", WIDTHS, 1.0),
        ("feed", SPEEDS, 60.0),  # mm/min here, mm/s there
        ("travel", ("travel_speed",), 60.0),
        ("acceleration", ACCELERATIONS, 1.0),
    ):
        if printed.get(key) and abs(printed[key] - PRINTER[key]) > 1e-6:
            for name in names:
                said["process"][name] = like(process.get(name), text(printed[key] / unit))
    # As 3DAPI asks for them.
    said["process"]["enable_support"] = "1"
    said["process"]["support_on_build_plate_only"] = "1"

    if printed.get("nozzleTemperature"):
        for name in ("nozzle_temperature", "nozzle_temperature_initial_layer"):
            said["filament"][name] = [text(printed["nozzleTemperature"])]
    if printed.get("bedTemperature"):
        for name in ("hot_plate_temp", "textured_plate_temp"):
            said["filament"][name] = [text(printed["bedTemperature"])]
            said["filament"][name + "_initial_layer"] = [text(printed["bedTemperature"])]

    whole = {}
    for loaded, own in ((machine, {}), (process, said["process"]), (filament, said["filament"])):
        whole.update({key: value for key, value in loaded.items() if key not in ABOUT})
        whole.update(own)

    def changed(loaded, own):
        return ";".join(sorted(key for key, value in own.items() if loaded.get(key) != value))

    whole.update(
        {
            "from": "project",
            "name": "project_settings",
            "version": VERSION,
            "print_settings_id": PROCESS,
            "filament_settings_id": [FILAMENTS[plastic]],
            "printer_settings_id": MACHINE,
            "print_compatible_printers": [MACHINE],
            "different_settings_to_system": [
                changed(process, said["process"]),
                changed(filament, said["filament"]),
                "",
            ],
            "inherits_group": ["", "", ""],
            "filament_ids": [filament.get("filament_id") or ""],
            "filament_colour": [color],
            "curr_bed_type": "Textured PEI Plate",
        }
    )
    return whole


CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
</Types>
"""
RELATIONSHIP = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Target="%s" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>
"""
MODEL = """<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" \
xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" \
xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p">
%s</model>
"""
# "Application" is how these slicers tell their own projects from a mere model: OrcaSlicer writes the same.
PROJECT = """ <metadata name="Application">BambuStudio-%s</metadata>
 <metadata name="BambuStudio:3mfVersion">1</metadata>
 <resources>
  <object id="2" p:UUID="00000001-61cb-4c03-9d28-80fed5dfa1dc" type="model">
   <components>
    <component p:path="/3D/Objects/part_1.model" objectid="1" p:UUID="00010000-b206-40ff-9872-83e8017abed1"/>
   </components>
  </object>
 </resources>
 <build p:UUID="2c7c17d8-22b5-4d84-8835-1976022ea369">
  <item objectid="2" p:UUID="00000002-b1ec-4553-aec9-835e5b724bb4" transform="1 0 0 0 1 0 0 0 1 %s %s 0" printable="1"/>
 </build>
"""
MODEL_SETTINGS = """<?xml version="1.0" encoding="UTF-8"?>
<config>
  <object id="2">
    <metadata key="name" value=%(name)s/>
    <metadata key="extruder" value="1"/>
    <part id="1" subtype="normal_part">
      <metadata key="name" value=%(name)s/>
      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>
    </part>
  </object>
  <plate>
    <metadata key="plater_id" value="1"/>
    <metadata key="plater_name" value=""/>
    <metadata key="locked" value="false"/>
    <model_instance>
      <metadata key="object_id" value="2"/>
      <metadata key="instance_id" value="0"/>
    </model_instance>
  </plate>
</config>
"""


def write(name: str, mesh, whole: dict) -> bytes:
    """The project's file: 'mesh' in the middle of the plate, one filament, and the settings. The same print is the same bytes."""
    body = ['<resources>\n  <object id="1" type="model">\n   <mesh>\n    <vertices>\n']
    body += ['     <vertex x="%s" y="%s" z="%s"/>\n' % tuple(text(at) for at in vertex) for vertex in mesh.vertices]
    body.append("    </vertices>\n    <triangles>\n")
    body += ['     <triangle v1="%d" v2="%d" v3="%d"/>\n' % triangle for triangle in mesh.triangles]
    body.append("    </triangles>\n   </mesh>\n  </object>\n </resources>\n <build/>\n")
    corner = tuple(text(CENTRE[i] - mesh.size[i] / 2.0) for i in (0, 1))
    files = (
        ("[Content_Types].xml", CONTENT_TYPES),
        ("_rels/.rels", RELATIONSHIP % "/3D/3dmodel.model"),
        ("3D/3dmodel.model", MODEL % (PROJECT % ((VERSION,) + corner))),
        ("3D/_rels/3dmodel.model.rels", RELATIONSHIP % "/3D/Objects/part_1.model"),
        ("3D/Objects/part_1.model", MODEL % (" " + "".join(body))),
        (MODEL_SETTINGS_FILE, MODEL_SETTINGS % {"name": quoteattr(name)}),
        (SETTINGS_FILE, json.dumps(whole, indent=4, sort_keys=True)),
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in files:
            entry = zipfile.ZipInfo(path, (2026, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, content)
    return out.getvalue()


def settings_in(data: bytes) -> dict:
    """The settings a project is sliced with: its own, and over them those it sets for its one object.

    Raises NotAProject for a file that is none.
    """

    def read(archive, name):
        with archive.open(name) as stream:
            found = stream.read(LARGEST_SETTINGS + 1)
        if len(found) > LARGEST_SETTINGS:
            raise NotAProject("its settings are over %d MB" % (LARGEST_SETTINGS // 1000000))
        return found.decode("utf-8")

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            found = json.loads(read(archive, SETTINGS_FILE))
            if not isinstance(found, dict):
                raise NotAProject("its settings are not settings")
            if MODEL_SETTINGS_FILE in archive.namelist():
                for tag in re.findall(r"<metadata\b[^>]*>", read(archive, MODEL_SETTINGS_FILE)):
                    pair = dict(re.findall(r'\b(key|value)="([^"]*)"', tag))
                    if pair.get("key") in HELD and "value" in pair:
                        found[pair["key"]] = pair["value"]
            return found
    except (KeyError, ValueError, OSError, RuntimeError, NotImplementedError, zipfile.BadZipFile) as e:
        raise NotAProject("it is no project with settings in it (%s)" % e)


def differences(asked: dict, prints: dict) -> list:
    """What 'prints' does otherwise than 'asked', among what PartCAD analysed, in words; '[]' for nothing."""
    found = []
    for key in HELD:
        if key in asked and value(prints.get(key)) != value(asked[key]):
            theirs = "nothing" if prints.get(key) is None else first(prints[key])
            found.append("%s %s, not %s" % (key.replace("_", " "), theirs, first(asked[key])))
    return found


def first(said):
    return said[0] if isinstance(said, list) and said else said


def value(said):
    """A setting as something to compare: '0.20' is 0.2, and '15%' is not 15."""
    said = str(first(said)).strip()
    share = said.endswith("%")
    try:
        return (float(said.rstrip("%")), share)
    except ValueError:
        return said
