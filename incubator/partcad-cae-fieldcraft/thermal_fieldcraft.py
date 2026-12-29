#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc cae thermal`, by FieldCraft: steady heat conduction through one part.

`temperature:` holds the faces its ports cover at a temperature (Celsius);
`heat:` puts a power (W) in through them, spread evenly over their area;
`convection:` cools them by a film coefficient (W/(m^2*K)) towards
`ambient_temperature`. Every other surface is insulated. Solved by FieldCraft's
heat conduction solver (`solve.heat`); a part hotter than `max_temperature`
anywhere is a finding.

What comes back: `measurements` (`peak_temperature` and `min_temperature` in
Celsius, and `heat_input` in W of this package's own); the result as values,
the temperature at every node and the heat flux through it; `quality`; and the
files kept for `pc cae export`.
"""

import os
import sys
import tempfile

sys.path.append(os.path.dirname(__file__))
import fieldcraft_common as fc  # noqa: E402
from fieldcraft_common import support  # noqa: E402

STEP = "Heat"


def process(path, request):
    try:
        return _analyse(path, request)
    except (support.ToolMissing, support.ToolFailed, support.Misconfigured) as e:
        return support.failed(e)


def _analyse(path, request):
    request = support.numbers(request, optional=("max_temperature",))
    findings = []
    held, held_records, held_empty = support.condition_groups(request, "temperature", "temperature")
    heated, heated_records, heated_empty = support.condition_groups(request, "heat", "heat")
    cooled, cooled_records, cooled_empty = support.condition_groups(request, "convection", "convection")
    findings.extend(fc.nothing_covered(record) for record in held_empty + heated_empty + cooled_empty)
    if not held_records and not cooled_records:
        raise support.ToolFailed(
            "'thermal:' gives the heat nowhere to go: hold a surface at a 'temperature:', or cool one by "
            "'convection:', on a port that covers a surface of the part. Without one there is no steady state"
        )
    asked = (held, held_records, heated, heated_records, cooled, cooled_records)
    kept = fc.record_of(request)

    with tempfile.TemporaryDirectory() as work:
        work = fc.case_dir(work)
        coarser = None
        if fc.mesh_study(request):
            try:
                coarser = solve(request, asked, os.path.join(work, "coarser"), coarser=2.0)
            except support.ToolFailed as e:
                findings.append(fc.coarser_failed(e))
        found = solve(request, asked, work, keep=True)
        fc.keep(kept, found["files"])

    temperature = fc.scalar(found["fields"].get("temperature", []))
    if not temperature:
        raise support.ToolFailed("FieldCraft wrote no temperatures")
    hottest, coldest = max(temperature), min(temperature)
    hottest_at = fc.peak_at(found["points"], temperature)
    put_in = sum(float(record["heat"]) for record in heated_records)
    measured = {"peak_temperature": hottest, "min_temperature": coldest, "heat_input": put_in}
    hot = support.temperature(hottest, request.get("max_temperature"), at=hottest_at)
    if hot is not None:
        findings.append(hot)

    quality = fc.quality_of(found, "steady heat conduction", found["reply"])
    if coarser is not None:
        then = max(fc.scalar(coarser["fields"].get("temperature", [])) or [hottest])
        # Of the rise the part sees, from its coldest to its hottest: a
        # temperature has no zero a share of it could be of.
        change = abs(hottest - then) / max(hottest - coldest, 1e-9)
        quality["mesh_sensitivity"] = 100.0 * change
        late = fc.sensitivity_finding(change, request, "hottest temperature")
        if late is not None:
            findings.append(late)

    _hand_over(kept, found, temperature, hottest, hottest_at, request)
    notes = [
        "Temperature from %s C to %s C, %s W put in, over %d elements"
        % (support.figures(coldest, 4), support.figures(hottest, 4), support.figures(put_in, 4), found["elements"])
    ]
    notes.extend(found["notes"])
    return {
        "success": True,
        "findings": findings,
        "measurements": measured,
        "units": {"heat_input": "W"},
        "quality": quality,
        "notes": notes,
    }


def solve(request, asked, work, coarser=1.0, keep=False):
    """Mesh, define and solve the steady heat step; what FieldCraft wrote and answered."""
    held, held_records, heated, heated_records, cooled, cooled_records = asked
    groups = {**held, **heated, **cooled}
    mesh, msh = fc.mesh_part(request, groups, work, int(request.get("mesh_order", 2)), coarser=coarser)
    commands = commands_for(request, msh, held, held_records, heated, heated_records, cooled, cooled_records, work)
    vtu = os.path.join(work, "result.vtu")
    with fc.Session(work, request) as session:
        replies = session.batch(commands)
        files, notes = [], []
        if keep:
            # FieldCraft 0.11.0 writes no deck of a heat step in any of its formats
            # ('not written to decks yet'), so none is asked for unless the run asks.
            extra, notes = fc.extras(session, dict(request, decks=request.get("decks", ())), work, [STEP])
            files = [(fc.MSH, msh), (fc.CASE_SCRIPT, os.path.join(work, fc.SCRIPT)), (fc.VTU, vtu)] + extra
        version = session.version
    points, cells, fields, _data = fc.read_vtu(vtu)
    return {
        "points": points,
        "cells": cells,
        "fields": fields,
        "elements": mesh.element_count,
        "reply": fc.reply_of(commands, replies, "solve.heat"),
        "files": files,
        "notes": notes,
        "version": version,
    }


def _hand_over(kept, found, temperature, hottest, hottest_at, request):
    """The result as values: the temperature at every node, the heat flux through it, and the limit judged."""
    result = fc.result_from(kept, found["points"], found["cells"])
    result.field("temperature", temperature, unit="C", quantity="temperature")
    flux = found["fields"].get("heat_flux")
    if flux and len(flux[0]) == 3:
        result.field("heat_flux", flux, unit="W/m^2", kind="vector", quantity="heat flux")
    limit = request.get("max_temperature")
    if limit is not None:
        result.limit(
            "temperature",
            threshold=limit,
            peak=hottest,
            unit="C",
            name="hottest temperature allowed",
            at=hottest_at,
        )
    result.default("temperature")
    kept.write()


def commands_for(request, msh, held, held_records, heated, heated_records, cooled, cooled_records, work):
    """The engine commands: the conductor, a condition per group, a steady heat step, its solve and its export."""
    ambient = float(request.get("ambient_temperature", 20.0))
    commands = fc.import_mesh(msh)
    commands.append(
        {
            "command": "model.material.create",
            "params": {
                "name": "material",
                "thermal": {"conductivity": float(request.get("conductivity", 50.0))},
                "density": float(request.get("density", 7850)),
            },
        }
    )
    commands.append(fc.solid_section("material"))

    conditions, loads = [], []
    for name, record in zip(held, held_records):
        conditions.append(name)
        commands.append(
            {
                "command": "model.boundary_condition.create",
                "params": {
                    "name": name,
                    "type": "temperature",
                    "target": {"set": name},
                    "value": float(record["temperature"]),
                },
            }
        )
    for name, record in zip(heated, heated_records):
        # A power over the area it goes in through: a flux, into the part.
        loads.append(name)
        flux = float(record["heat"]) / (float(record["area"]) * fc.M2_PER_MM2)
        commands.append(
            {
                "command": "model.load.create",
                "params": {"name": name, "type": "surface_flux", "set": name, "flux": flux},
            }
        )
    for name, record in zip(cooled, cooled_records):
        loads.append(name)
        commands.append(
            {
                "command": "model.load.create",
                "params": {
                    "name": name,
                    "type": "convection",
                    "set": name,
                    "film": float(record["convection"]),
                    "sink": ambient,
                },
            }
        )

    commands.append(
        {
            "command": "model.step.create",
            "params": {
                "name": STEP,
                "procedure": {"type": "heat_transfer"},
                "boundary_conditions": conditions,
                "loads": loads,
            },
        }
    )
    commands.append({"command": "solve.heat", "params": {"step": STEP}})
    commands.append(
        {
            "command": "results.export.vtu",
            "params": {"step": STEP, "path": os.path.join(work, "result.vtu"), "encoding": "ascii"},
        }
    )
    return commands


# Importable as a module by its tests, and executed by PartCAD's meta-wrapper
# under the run name below -- so nothing here runs on import.
if __name__ == "__partcad_export__":
    pass
