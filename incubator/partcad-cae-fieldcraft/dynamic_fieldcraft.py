#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc cae dynamic`, by FieldCraft: the natural frequencies of one part as it is held.

`fix:` holds the faces its ports cover still in every direction; FieldCraft's
block Lanczos eigensolver (`solve.frequency`) finds the lowest `modes`
frequencies. A first frequency under `min_frequency` is a finding: the part
would ring with whatever drives it there.

What comes back: `measurements` (`first_frequency` and `frequencies`, in Hz);
the result as values, a step per mode with its frequency and the mode's shape at
every node, scaled so that its largest motion is one; `quality`, with the share
of the part's mass the modes found move along each axis (FieldCraft's
cumulative effective mass, in per cent: under 90 or so, more modes would find
more); and the files kept for `pc cae export`.
"""

import glob
import os
import sys
import tempfile

sys.path.append(os.path.dirname(__file__))
import fieldcraft_common as fc  # noqa: E402
from fieldcraft_common import support  # noqa: E402

STEP = "Modes"
AXES = ("x", "y", "z")


def process(path, request):
    try:
        return _analyse(path, request)
    except (support.ToolMissing, support.ToolFailed, support.Misconfigured) as e:
        return support.failed(e)


def _analyse(path, request):
    request = support.numbers(request, optional=("min_frequency",))
    findings = []
    fixed, fixed_records, fixed_empty = support.condition_groups(request, "fix", "fix")
    findings.extend(fc.nothing_covered(record) for record in fixed_empty)
    if not fixed_records:
        # A free part has six rigid-body modes at nought; FieldCraft would find
        # them and nothing about how the part is held.
        raise support.ToolFailed(
            "'dynamic:' holds nothing, so the part is free to float: name at least one interface under 'fix:', "
            "on a port that covers a surface of the part"
        )
    kept = fc.record_of(request)

    with tempfile.TemporaryDirectory() as work:
        work = fc.case_dir(work)
        coarser = None
        if fc.mesh_study(request):
            try:
                coarser = solve(request, fixed, os.path.join(work, "coarser"), coarser=2.0)
            except support.ToolFailed as e:
                findings.append(fc.coarser_failed(e))
        found = solve(request, fixed, work, keep=True)
        fc.keep(kept, found["files"])

    frequencies = found["frequencies"]
    if not frequencies:
        raise support.ToolFailed("FieldCraft found no natural frequency")
    first = frequencies[0]
    measured = {"first_frequency": first, "frequencies": frequencies}
    low = support.frequency(first, request.get("min_frequency"))
    if low is not None:
        findings.append(low)

    quality = fc.quality_of(found, "block Lanczos modes", found["reply"])
    quality.update(mass_fractions(found["reply"]))
    if coarser is not None and coarser["frequencies"]:
        change = abs(first - coarser["frequencies"][0]) / max(first, 1e-12)
        quality["mesh_sensitivity"] = 100.0 * change
        late = fc.sensitivity_finding(change, request, "first natural frequency")
        if late is not None:
            findings.append(late)

    _hand_over(kept, found, request)
    notes = [
        "Natural frequencies %s Hz, over %d elements"
        % (", ".join(support.figures(f, 6) for f in frequencies), found["elements"])
    ]
    notes.extend(found["notes"])
    return {"success": True, "findings": findings, "measurements": measured, "quality": quality, "notes": notes}


def solve(request, fixed, work, coarser=1.0, keep=False):
    """Mesh, define and solve the modes; what FieldCraft wrote and answered."""
    mesh, msh = fc.mesh_part(request, fixed, work, int(request.get("mesh_order", 2)), coarser=coarser)
    commands = commands_for(request, msh, fixed, work)
    with fc.Session(work, request) as session:
        replies = session.batch(commands)
        files, notes = [], []
        if keep:
            extra, notes = fc.extras(session, request, work, [STEP])
            written = [os.path.join(work, "modes.pvd")] + mode_files(work)
            files = [(fc.MSH, msh), (fc.CASE_SCRIPT, os.path.join(work, fc.SCRIPT))]
            files += [(fc.VTU, each) for each in written] + extra
        version = session.version
    reply = fc.reply_of(commands, replies, "solve.frequency")
    modes = []
    for each in mode_files(work):
        points, cells, fields, data = fc.read_vtu(each)
        modes.append((points, cells, fields, data))
    if not modes:
        raise support.ToolFailed("FieldCraft wrote no mode shape")
    return {
        "points": modes[0][0],
        "cells": modes[0][1],
        "modes": modes,
        "elements": mesh.element_count,
        "reply": reply,
        "frequencies": frequencies_of(reply, modes[0][3]),
        "files": files,
        "notes": notes,
        "version": version,
    }


def mode_files(work):
    """The modes FieldCraft wrote beside 'modes.pvd', in order: 'modes_0000.vtu', 'modes_0001.vtu', ..."""
    return sorted(glob.glob(os.path.join(work, "modes_*.vtu")))


def commands_for(request, msh, fixed, work):
    commands = fc.import_mesh(msh)
    commands.append(
        {
            "command": "model.material.create",
            "params": {
                "name": "material",
                "elastic": {
                    "type": "isotropic",
                    "young": float(request.get("youngs_modulus", 2.1e11)),
                    "poisson": float(request.get("poissons_ratio", 0.30)),
                },
                "density": float(request.get("density", 7850)),
            },
        }
    )
    commands.append(fc.solid_section("material"))
    for name in fixed:
        commands.append(
            {
                "command": "model.boundary_condition.create",
                "params": {"name": name, "type": "fixed", "target": {"set": name}},
            }
        )
    procedure = {"type": "frequency", "modes": int(request.get("modes", 6))}
    if request.get("max_frequency") is not None:
        procedure["max_hz"] = float(request["max_frequency"])
    commands.append(
        {
            "command": "model.step.create",
            "params": {"name": STEP, "procedure": procedure, "boundary_conditions": list(fixed), "loads": []},
        }
    )
    solve_params = {"step": STEP}
    if request.get("mass") in ("consistent", "lumped"):
        solve_params["mass"] = request["mass"]
    commands.append({"command": "solve.frequency", "params": solve_params})
    # A '.pvd' path writes every mode, each beside it as 'modes_NNNN.vtu' with
    # its mode and frequency as field data.
    commands.append(
        {
            "command": "results.export.vtu",
            "params": {"step": STEP, "path": os.path.join(work, "modes.pvd"), "encoding": "ascii"},
        }
    )
    return commands


def frequencies_of(reply, data=None):
    """The frequencies, Hz, lowest first: from the solve's reply, else from an exported mode's field data."""
    found = []
    for mode in (reply or {}).get("modes") or []:
        if isinstance(mode, dict) and isinstance(mode.get("frequency"), (int, float)):
            found.append(float(mode["frequency"]))
    if not found and data and data.get("frequency"):
        found = [float(value) for value in data["frequency"]]
    return sorted(found)


def mass_fractions(reply):
    """The share of the part's mass the modes move along X, Y and Z, in per cent, as quality: FieldCraft's cumulative effective mass."""
    total = (reply or {}).get("cumulative_mass_fraction")
    if not isinstance(total, (list, tuple)) or len(total) < 3:
        return {}
    found = {}
    for axis, value in zip(AXES, total[:3]):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            found["mass_fraction_%s" % axis] = float(value)
    return found


def first_mode(fields):
    """A mode's displacement magnitude at every point, its largest one: what the oldest model drew."""
    return normalised(fields.get("mode_shape") or fields.get("displacement") or [])[1]


def normalised(vectors):
    """A mode's shape scaled so that its largest motion is one: '(vectors, magnitudes)'."""
    sizes = fc.magnitude(vectors)
    if not sizes:
        raise support.ToolFailed("FieldCraft wrote no mode shape")
    top = max(sizes) or 1.0
    return [[float(c) / top for c in vector] for vector in vectors], [size / top for size in sizes]


def _hand_over(kept, found, request):
    """The result as values: a step per mode, with its number and frequency, and its shape at every node."""
    result = fc.result_from(kept, found["points"], found["cells"])
    frequencies = found["frequencies"]
    for index, (_points, _cells, fields, data) in enumerate(found["modes"]):
        vectors, _sizes = normalised(fields.get("mode_shape") or fields.get("displacement") or [])
        frequency = data.get("frequency", [None])[0] if data.get("frequency") else None
        if frequency is None and index < len(frequencies):
            frequency = frequencies[index]
        result.step(index, mode=index + 1, frequency=frequency)
        result.field(
            "mode_shape", vectors, unit="", kind="vector", step=index, quantity="mode shape, its largest motion one"
        )
    minimum = request.get("min_frequency")
    if minimum is not None and frequencies:
        result.limit(
            None,
            threshold=minimum,
            peak=frequencies[0],
            unit="Hz",
            quantity="first natural frequency",
            name="lowest natural frequency allowed",
            bound="lower",
        )
    result.default("mode_shape")
    kept.write()


if __name__ == "__partcad_export__":
    pass
