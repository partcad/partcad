#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Finding Dawn, running it on an input file, and reading the field it leaves.

**Which Dawn.** The one its author distributes as a program
(https://github.com/jjcremmers/dawn): 64-bit x86 Linux, glibc 2.38 or newer. Its
releases replace one another on one branch, so what this package is written for
is the release it names, 2026.12.

**Where it is.** The executable `PARTCAD_DAWN` names, then `dawn` on `PATH`, then
the usual places.

**The license key.** Dawn runs without one up to "a small number of degrees of
freedom" (its installation guide), and needs one beyond that. Its documentation
does not say how the program is handed it, so nothing here pretends to know: the
key goes into the environment variable the user names (`license_key_variable`),
which Dawn's author tells those who are given a key, and one that is configured
with no such name is an error rather than a key that is quietly not used. It is
never written into a file or onto a command line.
"""

import glob
import os
import platform
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree

import cae_support as support

EXECUTABLE_ENV = "PARTCAD_DAWN"
DIRECTORIES = ("/opt/dawn/bin", "/usr/local/bin", os.path.expanduser("~/dawn/bin"))

# What a run that went to its end says (Dawn's installation guide, step 5).
FINISHED = "Runtime phase completed successfully"

PACKAGE = "//pub/feature/cae/dawn:warpage"

# What Dawn's writer may call each field: the first one there is taken. Its
# documentation does not name them.
DISPLACEMENTS = ("displacements", "displacement", "disp", "u")
TEMPERATURES = ("temperature", "temperatures", "temp", "T")
STRESSES = ("vonMisesStress", "Svm", "vonMises")
COMPONENTS = ("S11", "S22", "S33", "S23", "S13", "S12")

# What Dawn writes beside each result, and is none: where the nozzle is.
_NOZZLE = re.compile(r"_source(?:_t[0-9]+)?\.[a-z]+$")
# What it signs each result with, as text meshio cannot read: its version, the machine, who ran it.
_SIGNATURE = re.compile(r"<FieldData>.*?</FieldData>", re.DOTALL)

# How much of the end of what Dawn prints is kept, in bytes: enough for the lines a failure is said in.
KEPT = 1 << 17

MM_PER_M = 1000.0
KELVIN = 273.15


def find_dawn():
    named = os.environ.get(EXECUTABLE_ENV)
    if named:
        if os.path.isfile(named) and os.access(named, os.X_OK):
            return named
        raise support.ToolMissing("%s points at something that is not an executable: %s" % (EXECUTABLE_ENV, named))
    found = shutil.which("dawn")
    if found:
        return found
    for directory in DIRECTORIES:
        candidate = os.path.join(directory, "dawn")
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise support.ToolMissing(
        "Dawn is not available on this %s-%s machine. It is distributed for 64-bit x86 Linux only. Two ways to have "
        "it: run with a container runtime available, which gets the image named by 'dockerImage:' in partcad.yaml "
        "and carries Dawn -- or install it here as https://github.com/jjcremmers/dawn says, then put it on PATH or "
        "point %s at it. Searched: PATH, then %s"
        % (platform.system(), platform.machine(), EXECUTABLE_ENV, ", ".join(DIRECTORIES))
    )


def licensed(request):
    """The environment Dawn is run with, and whether it carries a key."""
    environment = dict(os.environ)
    # Another program's libraries, which Dawn's guide says to keep away from it.
    environment.pop("LD_LIBRARY_PATH", None)
    key = str(request.get("license_key") or "").strip()
    variable = str(request.get("license_key_variable") or "").strip()
    if not key:
        return environment, False
    if not variable:
        raise support.ToolFailed(
            "a license key is configured for Dawn, and not how Dawn is handed it, which its documentation does not "
            "say. Ask Dawn's author which environment variable it reads, and name it beside the key, in PartCAD's "
            "user configuration: 'parameters: %s: license_key_variable: <name>'" % PACKAGE
        )
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", variable):
        raise support.ToolFailed("'license_key_variable' is not the name of an environment variable: %r" % variable)
    environment[variable] = key
    return environment, True


def run(work, name, environment, has_key, unknowns):
    """Run Dawn on the input file 'name' in 'work'. Raises with the end of what it printed when it did not finish."""
    dawn = find_dawn()
    try:
        process = subprocess.Popen(
            [dawn, name],
            cwd=work,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
    except OSError as e:
        raise support.ToolMissing("Dawn could not be started (%s): %s" % (dawn, e)) from e
    # Only the end is kept: the material used prints every matrix it works out, which comes to gigabytes.
    kept = b""
    with process:
        while chunk := os.read(process.stdout.fileno(), 1 << 20):
            kept = (kept + chunk)[-KEPT:]
    completed, log = process, kept.decode("utf-8", "replace")
    if completed.returncode == 0 and FINISHED in log:
        return log
    said = "Dawn did not finish (exit %d):\n%s" % (completed.returncode, "\n".join(log.splitlines()[-25:]))
    if "GLIBC_" in log:
        said += "\nIt needs glibc 2.38 or newer: Ubuntu 24.04, Debian 13, or the image this package names."
    elif not has_key and re.search(r"licen[cs]e|degrees? of freedom", said, re.IGNORECASE):
        said += (
            "\nIt was run without a license key, and is then limited to a small number of unknowns: this print has "
            "about %s at this 'element_size'. A key is set in PartCAD's user configuration, as 'parameters: %s: "
            "license_key: <key>'." % (format(unknowns, ","), PACKAGE)
        )
    raise support.ToolFailed(said)


def _written(directory):
    """The files of the last moment Dawn wrote: by its '.pvd', which says when each is of, or by their numbers."""
    timed = []
    for path in glob.glob(os.path.join(directory, "*.pvd")):
        for entry in xml.etree.ElementTree.parse(path).iter("DataSet"):
            name, when = entry.get("file"), entry.get("timestep")
            if name and when:
                timed.append((float(when), os.path.normpath(os.path.join(directory, name))))
    timed = [(when, path) for when, path in timed if os.path.isfile(path) and not _NOZZLE.search(path)]
    if not timed:
        for path in glob.glob(os.path.join(directory, "**", "*.vtu"), recursive=True):
            numbers = re.findall(r"[0-9]+", os.path.basename(path))
            if not _NOZZLE.search(path):
                timed.append((float(numbers[-1]) if numbers else -1.0, path))
    if not timed:
        raise support.ToolFailed("Dawn finished and wrote no result")
    last = max(when for when, _ in timed)
    return sorted(path for when, path in timed if when == last)


def _mesh(path):
    """One result as meshio reads it, without its '_SIGNATURE'; None of a moment at which nothing was laid."""
    import meshio

    with open(path, encoding="utf-8", errors="replace") as f:
        text = _SIGNATURE.sub("", f.read())
    if re.search(r'<Piece\b[^>]*NumberOfCells="0"', text):
        return None
    handle, plain = tempfile.mkstemp(suffix=".vtu", dir=os.path.dirname(path))
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            f.write(text)
        return meshio.read(plain)
    finally:
        os.unlink(plain)


def _named(fields, names):
    lower = {name.lower(): name for name in fields}
    for name in names:
        if name.lower() in lower:
            return fields[lower[name.lower()]]
    return None


def temperatures(directory):
    """The coldest and the hottest of what was laid, in K, at each moment Dawn wrote into 'directory'."""
    import numpy as np

    seen = []
    for path in glob.glob(os.path.join(directory, "**", "*.vtu"), recursive=True):
        mesh = None if _NOZZLE.search(path) else _mesh(path)
        bricks = [block.data.reshape(-1) for block in mesh.cells if block.type == "hexahedron"] if mesh else []
        temperature = _named(mesh.point_data, TEMPERATURES) if bricks else None
        if temperature is not None:
            values = np.asarray(temperature, dtype=float).reshape(-1)[np.unique(np.concatenate(bricks))]
            # What is not a number would compare as within any bounds.
            seen.append((float(values.min()), float(values.max())) if np.isfinite(values).all() else (-np.inf, np.inf))
    return seen


def _von_mises(fields):
    """The von Mises stress at each point, from what there is of it; None where there is nothing."""
    import numpy as np

    said = _named(fields, STRESSES)
    if said is not None:
        return np.asarray(said, dtype=float).reshape(-1)
    parts = [_named(fields, (name,)) for name in COMPONENTS]
    if any(part is None for part in parts):
        return None
    xx, yy, zz, yz, xz, xy = (np.asarray(part, dtype=float).reshape(-1) for part in parts)
    return np.sqrt(0.5 * ((xx - yy) ** 2 + (yy - zz) ** 2 + (zz - xx) ** 2) + 3.0 * (yz * yz + xz * xz + xy * xy))


def read(directory):
    """What Dawn left at the end: (points, displacements, temperatures or None, von Mises stresses or None).

    One row per node of an element that was laid, in Dawn's own units: metres,
    kelvin and pascals.
    """
    import numpy as np

    found = []
    for path in _written(directory):
        mesh = _mesh(path)
        if mesh is None:
            continue
        bricks = [block.data for block in mesh.cells if block.type == "hexahedron"]
        if not bricks:
            continue  # The surface, or the nozzle Dawn draws.
        moved = _named(mesh.point_data, DISPLACEMENTS)
        if moved is None:
            found.append("%s: %s" % (os.path.basename(path), ", ".join(sorted(mesh.point_data)) or "nothing"))
            continue
        used = np.unique(np.concatenate([block.reshape(-1) for block in bricks]))
        temperature, stress = _named(mesh.point_data, TEMPERATURES), _von_mises(mesh.point_data)
        return (
            np.asarray(mesh.points, dtype=float)[used],
            np.asarray(moved, dtype=float)[used][:, :3],
            None if temperature is None else np.asarray(temperature, dtype=float).reshape(-1)[used],
            None if stress is None else stress[used],
        )
    raise support.ToolFailed(
        "Dawn finished, and its result holds no displacement of the print under a name this package knows (%s)%s"
        % (", ".join(DISPLACEMENTS), ". It holds, by file: %s" % "; ".join(found) if found else "")
    )
