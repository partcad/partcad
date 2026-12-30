"""The slicer of 'desktop-printer': PrusaSlicer, told what PartCAD knows of the printer.

PartCAD runs this for every part printed on that printer, with the part, the settings it is printed at and the printer
in 'request'. 'proxy' is there because this file type says 'proxy:' in 'partcad.yaml': it asks the slicer named there,
and returns its answer.
"""

import os
import tempfile

# Where a print lies, which is PrusaSlicer's to say as it writes the program.
PLACES = {
    "minX": "{first_layer_print_min[0]}",
    "minY": "{first_layer_print_min[1]}",
    "maxX": "{first_layer_print_max[0]}",
    "maxY": "{first_layer_print_max[1]}",
    "maxZ": "{max_layer_z}",
}


def number(value):
    return ("%.4f" % value).rstrip("0").rstrip(".")


def program(pieces, values):
    """What the printer's programs start or end with, as PrusaSlicer has it in a config: on one line."""
    text = "".join(piece if kind == "text" else values[piece] for kind, piece in pieces)
    return text.strip().replace("\\", "\\\\").replace("\n", "\\n")


def config(request):
    """The printer, in PrusaSlicer's own terms. The part's settings are not here: PrusaSlicer is handed those."""
    printer = request["printer"]
    x, y, z = printer["volume"]
    left, front = (-x / 2, -y / 2) if printer["origin"] == "center" else (0, 0)
    corners = [(left, front), (left + x, front), (left + x, front + y), (left, front + y)]
    said = {
        "gcode_flavor": "marlin2",
        "bed_shape": ",".join("%sx%s" % (number(a), number(b)) for a, b in corners),
        "max_print_height": number(z),
    }

    for key, name in (("nozzleTemperature", "temperature"), ("bedTemperature", "bed_temperature")):
        if key in request:
            said[name] = said["first_layer_" + name] = number(request[key])
    if "fan" in request:
        # One speed for all of the print, which is what the part is analysed at.
        for name in ("min_fan_speed", "max_fan_speed", "bridge_fan_speed"):
            said[name] = number(100 * request["fan"])
        said["fan_always_on"], said["disable_fan_first_layers"] = 1, 0

    retraction = printer.get("retraction")
    if retraction:
        said["retract_length"] = number(retraction["length"])
        said["retract_speed"] = number(retraction["speed"] / 60)  # PrusaSlicer's speeds are in mm/s
        said["retract_lift"] = number(retraction.get("lift", 0))

    values = {key: number(value) for key, value in request.items() if isinstance(value, (int, float))}
    values["fan"] = said.get("max_fan_speed", "0")
    values.update(zip(("volumeX", "volumeY", "volumeZ"), map(number, printer["volume"])), **PLACES)
    for key in ("start", "end"):
        if key in printer:
            said[key + "_gcode"] = program(printer[key], values)
    return "".join("%s = %s\n" % item for item in said.items())


def process(path, request):
    if not request.get("printer"):
        return {"success": False, "exception": "This slicer is a printer's own: it has no program for no printer"}
    with tempfile.TemporaryDirectory() as directory:
        with open(os.path.join(directory, "printer.ini"), "w", encoding="utf-8") as f:
            f.write(config(request))
        # 'profile' is the config PrusaSlicer slices under what the part states, in 'package_dir'.
        result = proxy(path, {**request, "package_dir": directory, "profile": "printer.ini"})
    if result["success"]:
        # The program starts and ends as this printer's do. PartCAD warns of one that does not say so.
        result["stats"] = {**(result.get("stats") or {}), "printer": request["printer"]["name"]}
    return result
