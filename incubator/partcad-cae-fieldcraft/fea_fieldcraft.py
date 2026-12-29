#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc cae fea`, by FieldCraft: a linear static stress analysis of one part, and optionally its buckling.

`fix:` holds the faces its ports cover still in every direction; `load:` spreads
its force over the faces its ports cover in proportion to their area -- along
the direction the part states, a load written as `[x, y, z]` in its own frame,
and along -Z, where a weight goes, for a load written as a magnitude. Gravity
acts on the part's own mass too: the `gravity:` the part states, in its own
frame, or 9.81 m/s^2 along -Z unless `self_weight` is off.

Quadratic tetrahedra by default, meshed by gmsh with the faces each port covers
named, and solved by FieldCraft's own linear solver (`solve.static`).

With `buckling` on, the same loads are also a preload for a linear buckling
step (`solve.buckle`): the lowest load factor is how many times the loads the
part carries before it buckles, measured as `buckling_factor`, which a
criterion holds (`buckling_factor >= 3`); `min_buckling_factor` says the same
for every scenario of a package.

What comes back, as PartCAD's analysis framework reads it: `measurements`
(`peak_von_mises` in MPa, `peak_displacement` in mm, `reaction` in N, and
`buckling_factor` and `load_factors` of this package's own); the result as
values -- von Mises stress, displacement and the stress tensor at every node,
and the limits they were judged against -- which PartCAD colours; `quality`;
and the files kept for `pc cae export` (see `fieldcraft_common`).
"""

import math
import os
import sys
import tempfile

# `runpy.run_path()` leaves the script's directory off `sys.path`, so the
# sibling module below is not importable without saying where it is.
sys.path.append(os.path.dirname(__file__))
import fieldcraft_common as fc  # noqa: E402
from fieldcraft_common import ERROR, WARNING, support  # noqa: E402

STEP = "Load"
BUCKLE = "Buckle"
PA_PER_MPA = 1.0e6


def process(path, request):
    try:
        return _analyse(path, request)
    except (support.ToolMissing, support.ToolFailed, support.Misconfigured) as e:
        return support.failed(e)


def _analyse(path, request):
    request = support.numbers(
        request,
        required=(("yield_strength", 2.5e8), ("safety_factor", 1.5)),
        optional=("max_displacement", "min_buckling_factor"),
    )
    findings = []
    fixed, fixed_records, fixed_empty = support.condition_groups(request, "fix", "fix")
    loaded, loaded_records, loaded_empty = support.condition_groups(request, "load", "load")
    findings.extend(fc.nothing_covered(record) for record in fixed_empty + loaded_empty)
    if not fixed_records:
        # Nothing to react against: every node would move together and the
        # stiffness matrix is singular.
        raise support.ToolFailed(
            "'fea:' holds nothing, so the part is free to float: name at least one interface under 'fix:', "
            "on a port that covers a surface of the part"
        )
    asked = (fixed, loaded, loaded_records)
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

    points, fields = found["points"], found["fields"]
    displacement = fc.magnitude(fields.get("displacement", []))
    stress = fc.scalar(fields.get("von_mises", []))
    if not displacement or not stress:
        raise support.ToolFailed("FieldCraft wrote no displacements or no von Mises stresses")
    peak_stress = max(stress)
    peak_displacement = max(displacement) * fc.MM_PER_M
    stress_at = fc.peak_at(points, stress)
    moved_at = fc.peak_at(points, displacement)

    measured = {
        "peak_von_mises": peak_stress / PA_PER_MPA,
        "peak_displacement": peak_displacement,
    }
    reaction = reaction_of(found["static"])
    if reaction is not None:
        measured["reaction"] = reaction
    factors = load_factors(found["buckle"]) if found["buckle"] is not None else None
    lowest = None
    if factors is not None:
        measured["load_factors"] = factors
        positive = [factor for factor in factors if factor > 0]
        if positive:
            lowest = positive[0]
            measured["buckling_factor"] = lowest

    findings.extend(support.stress(peak_stress, request["yield_strength"], request["safety_factor"], at=stress_at))
    moved = support.displacement(peak_displacement, request.get("max_displacement"), at=moved_at)
    if moved is not None:
        findings.append(moved)
    if factors is not None:
        findings.extend(buckling_verdict(factors, request))

    quality = fc.quality_of(found, "linear static", found["static"])
    if coarser is not None:
        then = max(fc.magnitude(coarser["fields"].get("displacement", [])) or [0.0]) * fc.MM_PER_M
        change = abs(peak_displacement - then) / max(peak_displacement, 1e-12)
        quality["mesh_sensitivity"] = 100.0 * change
        late = fc.sensitivity_finding(change, request, "peak displacement")
        if late is not None:
            findings.append(late)

    _hand_over(kept, found, stress, request, peak_stress, peak_displacement, stress_at, moved_at)

    notes = [summary(peak_stress, peak_displacement, found["elements"], request)]
    if factors is not None:
        notes.append(buckling_summary(factors))
    notes.extend(found["notes"])
    return {"success": True, "findings": findings, "measurements": measured, "quality": quality, "notes": notes}


def solve(request, asked, work, coarser=1.0, keep=False):
    """Mesh, define and solve one static step (and its buckling); what it wrote and answered.

    'coarser' scales the mesh (2 is a mesh study's); 'keep' asks for the files a
    person takes the run elsewhere in as well, which only the run handed back
    needs.
    """
    fixed, loaded, loaded_records = asked
    mesh, msh = fc.mesh_part(request, {**fixed, **loaded}, work, int(request.get("mesh_order", 2)), coarser=coarser)
    commands, buckling = commands_for(request, msh, fixed, loaded, loaded_records, work)
    vtu = os.path.join(work, "result.vtu")
    with fc.Session(work, request) as session:
        replies = session.batch(commands)
        files, notes = [], []
        if keep:
            extra, notes = fc.extras(session, request, work, [STEP])
            files = [(fc.MSH, msh), (fc.CASE_SCRIPT, os.path.join(work, fc.SCRIPT)), (fc.VTU, vtu)] + extra
        version = session.version
    points, cells, fields, _data = fc.read_vtu(vtu)
    return {
        "points": points,
        "cells": cells,
        "fields": fields,
        "elements": mesh.element_count,
        "static": fc.reply_of(commands, replies, "solve.static"),
        "buckle": fc.reply_of(commands, replies, "solve.buckle") if buckling else None,
        "files": files,
        "notes": notes,
        "version": version,
    }


def _hand_over(kept, found, stress, request, peak_stress, peak_displacement, stress_at, moved_at):
    """The result as values, into the run's record: the fields at every node, and what each was judged against."""
    points, fields = found["points"], found["fields"]
    result = fc.result_from(kept, points, found["cells"])
    result.field("von_mises", [value / PA_PER_MPA for value in stress], unit="MPa", quantity="von Mises stress")
    result.field(
        "displacement",
        [[component * fc.MM_PER_M for component in vector] for vector in fields["displacement"]],
        unit="mm",
        kind="vector",
    )
    if fields.get("stress"):
        # VTK's order, XX YY ZZ XY YZ XZ, is the record's: XZ is ZX.
        result.field(
            "stress",
            [[component / PA_PER_MPA for component in tensor] for tensor in fields["stress"]],
            unit="MPa",
            kind="tensor",
            quantity="stress",
        )
    allowable = support.allowable(request["yield_strength"], request["safety_factor"])
    result.limit(
        "von_mises",
        threshold=allowable / PA_PER_MPA,
        peak=peak_stress / PA_PER_MPA,
        unit="MPa",
        name="yield strength over a safety factor of %s" % support.figures(request["safety_factor"]),
        at=stress_at,
    )
    limit = request.get("max_displacement")
    if limit is not None:
        result.limit(
            "displacement",
            threshold=limit,
            peak=peak_displacement,
            unit="mm",
            quantity="displacement",
            name="displacement allowed",
            at=moved_at,
        )
    # No limit for buckling: PartCAD pairs a limit with the finding of its
    # category ('partcad.cae.FINDING_CATEGORIES'), which has none for it, and
    # would say of every buckling limit not held that nothing reported it. The
    # finding carries the load factor and its threshold, and the measurement
    # is what a criterion reads.
    result.default("von_mises")
    kept.write()


def commands_for(request, msh, fixed, loaded, loaded_records, work):
    """The engine commands of the analysis, and whether they end in a buckling solve."""
    density = float(request.get("density", 7850))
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
                "density": density,
            },
        }
    )
    commands.append(fc.solid_section("material"))

    held = []
    for name in fixed:
        held.append(name)
        commands.append(
            {
                "command": "model.boundary_condition.create",
                "params": {"name": name, "type": "fixed", "target": {"set": name}},
            }
        )

    loads = []
    for name, record in zip(loaded, loaded_records):
        loads.append(name)
        # The total force on the port, split by area over the faces it covers:
        # a finer mesh does not load the part harder.
        commands.append(
            {
                "command": "model.load.create",
                "params": {
                    "name": name,
                    "type": "force",
                    "target": {"set": name},
                    "vector": force_of(record),
                    "distribution": "total",
                },
            }
        )
    gravity = gravity_of(request)
    if any(component != 0.0 for component in gravity):
        loads.append("weight")
        commands.append(
            {"command": "model.load.create", "params": {"name": "weight", "type": "gravity", "acceleration": gravity}}
        )

    commands.append(
        {
            "command": "model.step.create",
            "params": {"name": STEP, "procedure": {"type": "static"}, "boundary_conditions": held, "loads": loads},
        }
    )
    commands.append({"command": "solve.static", "params": {"step": STEP}})
    commands.append(
        {
            "command": "results.export.vtu",
            "params": {"step": STEP, "path": os.path.join(work, "result.vtu"), "encoding": "ascii"},
        }
    )

    buckling = fc.flag(request.get("buckling"), False)
    if buckling:
        commands.append(
            {
                "command": "model.step.create",
                "params": {
                    "name": BUCKLE,
                    "procedure": {"type": "buckle", "modes": int(request.get("buckling_modes", 3))},
                    "boundary_conditions": held,
                    "loads": loads,
                },
            }
        )
        commands.append({"command": "solve.buckle", "params": {"step": BUCKLE}})
    return commands, buckling


def force_of(record):
    """The force on one loaded port, newtons in the part's frame: as stated, or its magnitude straight down."""
    force = record.get("force")
    if isinstance(force, (list, tuple)) and len(force) == 3:
        return [float(component) for component in force]
    return [0.0, 0.0, -float(record["load"])]


def gravity_of(request):
    """The acceleration of free fall the part is weighed under, m/s^2 in its own frame.

    The part's own `gravity:` where it stated one -- a gravity of nought weighs
    nothing -- and otherwise 9.81 m/s^2 along -Z, unless `self_weight` is off.
    """
    stated = request.get("gravity")
    if isinstance(stated, (list, tuple)) and len(stated) == 3:
        return [float(component) for component in stated]
    return [0.0, 0.0, -9.81 if fc.flag(request.get("self_weight"), True) else 0.0]


def load_factors(reply):
    """The load factors a `solve.buckle` reply lists, lowest first, whatever it calls them."""
    found = []

    def collect(value):
        if isinstance(value, dict):
            for key in ("load_factor", "factor", "eigenvalue", "lambda"):
                if isinstance(value.get(key), (int, float)):
                    found.append(float(value[key]))
                    return
            for key in ("load_factors", "factors", "eigenvalues", "modes"):
                if key in value:
                    collect(value[key])
                    return
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, (int, float)):
                    found.append(float(item))
                else:
                    collect(item)

    collect(reply)
    return sorted(found, key=abs)


def reaction_of(reply):
    """The total force the fixtures hold the part with, N: the magnitude of the solve's `reaction_total`."""
    total = (reply or {}).get("reaction_total")
    if isinstance(total, (list, tuple)) and len(total) == 3:
        try:
            return math.sqrt(sum(float(component) ** 2 for component in total))
        except (TypeError, ValueError):
            return None
    return None


def buckling_verdict(factors, request):
    """What the load factors mean, as findings: buckling under the load itself, or under `min_buckling_factor` times it."""
    positive = [factor for factor in factors if factor > 0]
    if not positive:
        return [
            support.verdict(
                WARNING,
                "FieldCraft's buckling solve found no positive load factor, so buckling was not checked.",
                "buckling",
                kind="buckling",
            )
        ]
    lowest = positive[0]
    minimum = request.get("min_buckling_factor")
    fields = dict(kind="buckling", quantity="buckling load factor", peak=lowest, unit="")
    if lowest < 1.0:
        return [
            support.verdict(
                ERROR,
                "The part buckles under this load: the lowest load factor is %s." % support.figures(lowest),
                "buckling",
                "min_buckling_factor",
                threshold=1.0,
                **fields,
            )
        ]
    if minimum is not None and lowest < float(minimum):
        return [
            support.verdict(
                WARNING,
                "The part buckles at %s times this load, under the %s it is held to."
                % (support.figures(lowest), support.figures(minimum)),
                "buckling",
                "min_buckling_factor",
                threshold=float(minimum),
                **fields,
            )
        ]
    return []


def buckling_summary(factors):
    if not factors:
        return "Buckling: no load factor was reported"
    return "Buckling load factors %s" % ", ".join(support.figures(factor, 4) for factor in factors)


def summary(peak_stress, peak_displacement, elements, request):
    """The one line said of every run: its peaks, and the peak stress as a share of what the part is held to."""
    allowable = support.allowable(request["yield_strength"], request["safety_factor"])
    share = "%s%% of the allowable %s MPa" % (
        support.figures(100.0 * peak_stress / allowable),
        support.figures(allowable / PA_PER_MPA),
    )
    return "Peak von Mises stress %s MPa (%s), peak displacement %s mm, over %d elements" % (
        support.figures(peak_stress / PA_PER_MPA, 4),
        share,
        support.figures(peak_displacement, 4),
        elements,
    )


# Importable as a module by its tests, and executed by PartCAD's meta-wrapper
# under the run name below -- so nothing here runs on import.
if __name__ == "__partcad_export__":
    pass
