#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How an object afloat moves in waves, by Capytaine: a boundary element solve of the flow round its hull.

The object is put where it floats (`floating.py`), and what of its skin is under the
surface is cut into panels. Capytaine then finds two flows for each period of the
waves: the one the hull makes by moving, which adds to its mass and takes energy away
in waves of its own, and the one the waves make round it held still, which pushes it.
With its weight, its inertia and what the water lifts it by, that is how far it moves
for a metre of wave.

The waves are small beside the hull and the water has no viscosity in it: no slamming,
no water on the deck, no bilge keel. What damps a roll is mostly that viscosity, so a
part of the critical damping is added, which is the scenario's to state.
"""

import math
import os
import sys

# `runpy.run_path()` leaves the script's directory off `sys.path`.
sys.path.append(os.path.dirname(__file__))

from floating import (  # noqa: E402
    UNSETTLED,
    Hull,
    attitude_of,
    closed,
    length_of,
    level_of,
    over_the_rim,
    under,
)

DOFS = ("Surge", "Sway", "Heave", "Roll", "Pitch", "Yaw")
HEAVE, ROLL, PITCH = 2, 3, 4
# The periods asked about where none are stated: these many times the one it heaves at by itself.
SPREAD = (0.5, 0.7, 0.85, 1.0, 1.15, 1.35, 1.6, 2.0, 2.6, 3.5)
# How near each other two rounds of a natural period are brought, and how many there are at most.
NEAR, ROUNDS = 1e-3, 12
# How many times as many panels as were asked for are too many: the solve takes the square of them in memory.
MOST_OVER = 1.6
# And how many there are at most, whatever was asked for: two tables of their square, of 16 bytes each.
MOST = 6000
# How much of what a hull displaces may go when small panels are made into fewer, before it is given back.
LOST = 0.05


def process(path, request):
    import cae_support

    try:
        return _answer(path, request)
    except (cae_support.ToolFailed, ValueError) as e:
        return cae_support.failed(e)


def panels_of(triangles, count):
    """What of a closed skin is under Z = 0 as about `count` triangles, each corner of them in metres, every one of a size."""
    import numpy as np

    def halved(pieces, longest):
        while True:
            sides = np.linalg.norm(pieces - np.roll(pieces, -1, axis=1), axis=2)
            long = sides.max(axis=1) > longest
            if not long.any():
                return pieces
            whole, turn = pieces[long], sides[long].argmax(axis=1)
            rows = np.arange(len(whole))
            a, b, c = whole[rows, turn], whole[rows, (turn + 1) % 3], whole[rows, (turn + 2) % 3]
            middle = (a + b) / 2.0
            pieces = np.concatenate([pieces[~long], np.stack([a, middle, c], 1), np.stack([middle, b, c], 1)])

    wet = fewer(_clipped(triangles) * 1e-3, count)
    if len(wet) > MOST:
        raise ValueError(
            "the hull is %d panels under the surface, which take %.1f GB, and %d are the most there may be"
            % (len(wet), 2 * 16e-9 * len(wet) ** 2, MOST)
        )
    area = 0.5 * np.linalg.norm(np.cross(wet[:, 1] - wet[:, 0], wet[:, 2] - wet[:, 0]), axis=1).sum()
    # An equilateral triangle of the size that makes so many of them.
    side = math.sqrt(area / count * 4.0 / math.sqrt(3.0))
    # Halving makes none of them equilateral, and some of them thin: finer by steps, until there are as many as asked.
    longest = 4.0 * side
    pieces = halved(wet, longest)
    while len(pieces) < 0.8 * count:
        longest *= 0.85
        finer = halved(pieces, longest)
        if len(finer) > MOST_OVER * count:
            break
        pieces = finer
    sizes = 0.5 * np.linalg.norm(np.cross(pieces[:, 1] - pieces[:, 0], pieces[:, 2] - pieces[:, 0]), axis=1)
    return pieces[sizes > 1e-6 * side**2]


def fewer(pieces, count):
    """About `count` panels in the place of far more, as a kernel cuts a rounded hull into; all of them where there are few enough.

    Corners that are near each other are made one, of a size that grows until there are few enough. What is in the
    surface stays in it. Flat panels round a hull hold less than it does, so it is drawn that much larger again,
    and refused where that would be more than a twentieth.
    """
    import numpy as np

    if len(pieces) <= MOST_OVER * count:
        return pieces

    def holds(of):
        return -float(np.einsum("ij,ij->", of[:, 0], np.cross(of[:, 1], of[:, 2]))) / 6.0

    corners = pieces.reshape(-1, 3)
    level = np.abs(corners[:, 2]) < 1e-9
    area = 0.5 * np.linalg.norm(np.cross(pieces[:, 1] - pieces[:, 0], pieces[:, 2] - pieces[:, 0]), axis=1).sum()
    size = 0.35 * math.sqrt(area / count)
    whole = holds(pieces)
    for _ in range(12):
        keys = np.concatenate([np.round(corners / size).astype(np.int64), level[:, None]], axis=1)
        _known, of = np.unique(keys, axis=0, return_inverse=True)
        of = of.reshape(-1)
        middles = np.stack([np.bincount(of, weights=corners[:, k]) / np.bincount(of) for k in range(3)], axis=1)
        found = middles[_left(of.reshape(-1, 3))]
        # What lies in the surface is no part of the hull.
        found = found[(found[:, :, 2] < -1e-9).any(axis=1)]
        if abs(holds(found) - whole) > LOST * abs(whole):
            raise ValueError(
                "the hull is drawn with %d triangles under the surface, and cannot be drawn with about %d and still displace "
                "what it does: state more 'panels', up to %d" % (len(pieces), count, MOST)
            )
        if len(found) <= MOST_OVER * count:
            middle = np.asarray([*corners[:, :2].mean(axis=0), 0.0])
            return middle + (found - middle) * (whole / holds(found)) ** (1.0 / 3.0)
        size *= 1.25
    return found


def _left(faces):
    """The faces, each by its three corners, that are still a skin when some corners have become one.

    Two that have the same corners and look opposite ways are the two sides of what has become a sheet. Neither is
    left: with one of them gone and not the other, the skin has a hole, and the water would push the hull to that side.
    """
    import numpy as np

    faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 2] != faces[:, 0])]
    # Which way each goes round its corners, from the least of them up.
    first = faces.argmin(axis=1)
    rows = np.arange(len(faces))
    way = np.where(faces[rows, (first + 1) % 3] < faces[rows, (first + 2) % 3], 1, -1)
    known, of = np.unique(np.sort(faces, axis=1), axis=0, return_inverse=True)
    ways = np.bincount(of.reshape(-1), weights=way, minlength=len(known))
    known = known[ways != 0]
    return np.where((ways[ways != 0] > 0)[:, None], known, known[:, [0, 2, 1]])


def _clipped(triangles):
    """The part of each triangle under Z = 0."""
    import numpy as np

    found = []
    for corners in triangles:
        kept = []
        for k in range(3):
            a, b = corners[k], corners[(k + 1) % 3]
            if a[2] <= 0:
                kept.append(a)
            if (a[2] < 0 < b[2]) or (b[2] < 0 < a[2]):
                kept.append(a + (b - a) * a[2] / (a[2] - b[2]))
        found += [(kept[0], kept[k], kept[k + 1]) for k in range(1, len(kept) - 1)]
    found = np.asarray(found, dtype=float)
    # What lies in the surface is no part of the hull.
    return found[(found[:, :, 2] < -1e-9).any(axis=1)]


class Floating:
    """A hull afloat, as Capytaine has it: its panels, its weight and what the water lifts it by."""

    def __init__(self, panels, mass, center, inertia, density, gravity):
        import capytaine as cpt
        import numpy as np

        self.cpt, self.density, self.gravity = cpt, density, gravity
        mesh = cpt.Mesh(vertices=panels.reshape(-1, 3), faces=np.arange(3 * len(panels)).reshape(-1, 3))
        lid = mesh.generate_lid()
        self.body = cpt.FloatingBody(
            mesh=mesh,
            lid_mesh=lid if lid.nb_faces else None,
            dofs=cpt.rigid_body_dofs(rotation_center=tuple(center)),
            center_of_mass=tuple(center),
            mass=mass,
            name="hull",
        )
        self.solver = cpt.BEMSolver()
        self.mass = np.zeros((6, 6))
        self.mass[:3, :3] = mass * np.eye(3)
        self.mass[3:, 3:] = np.asarray(inertia, dtype=float)
        stiff = self.body.compute_hydrostatic_stiffness(rho=density, g=gravity)
        self.stiffness = np.asarray([[float(stiff.sel(influenced_dof=a, radiating_dof=b)) for b in DOFS] for a in DOFS])

    def _radiate(self, omega, dof):
        problem = self.cpt.RadiationProblem(
            body=self.body, radiating_dof=dof, omega=omega, rho=self.density, g=self.gravity
        )
        return self.solver.solve(problem, keep_details=False)

    def moving(self, omega):
        """What the hull's own motion does at `omega`: (the mass added to it, the damping), six by six."""
        import numpy as np

        found = [self._radiate(omega, dof) for dof in DOFS]
        added = np.asarray([[each.added_masses[a] for each in found] for a in DOFS])
        damping = np.asarray([[each.radiation_dampings[a] for each in found] for a in DOFS])
        return added, damping

    def pushed(self, omega, heading):
        """What waves of a metre going `heading` degrees from X push the hull held still with, six complex numbers."""
        import numpy as np

        problem = self.cpt.DiffractionProblem(
            body=self.body, omega=omega, wave_direction=math.radians(heading), rho=self.density, g=self.gravity
        )
        scattered = self.solver.solve(problem, keep_details=False)
        waves = self.cpt.bem.airy_waves.froude_krylov_force(problem)
        return np.asarray([scattered.forces[a] + waves[a] for a in DOFS])

    def natural(self, at):
        """The period of the motion `at` by itself, in s, and whether it was found; None for one nothing brings back.

        Of that motion and no other: what of it goes into the others is `aside`.
        """
        stiff = self.stiffness[at, at]
        if stiff <= 0.0:
            return None, True
        own = self.mass[at, at]
        omega, before = math.sqrt(stiff / own), None
        for _ in range(ROUNDS):
            added = self._radiate(omega, DOFS[at]).added_masses[DOFS[at]]
            better = math.sqrt(stiff / (own + added))
            if abs(better - omega) < NEAR * omega:
                return 2.0 * math.pi / better, True
            # Where the straight line through this one and the one before comes to itself. The water that a light hull
            # takes along may be ten times its own, and halfway there each time was still on its way after twelve.
            wanted = better
            if before is not None:
                slope = (better - before[1]) / (omega - before[0])
                if abs(1.0 - slope) > 0.1:
                    wanted = (better - slope * omega) / (1.0 - slope)
            before = omega, better
            omega = min(max(wanted, 0.5 * min(omega, better)), 2.0 * max(omega, better))
        return 2.0 * math.pi / omega, False

    def aside(self, period, at):
        """How much of a motion goes into the others, that its period has nothing of: the most of any, of 1.

        What the two share, of their inertia or of their stiffness, over what each has of its own.
        """
        import numpy as np

        added, _damping = self.moving(2.0 * math.pi / period)
        most = 0.0
        for shared in (self.mass + added, self.stiffness):
            own = np.diag(shared)
            for other in range(len(DOFS)):
                if other != at and own[other] > 0 and own[at] > 0:
                    most = max(most, abs(shared[at, other]) / math.sqrt(own[at] * own[other]))
        return most

    def answers(self, omega, headings, roll):
        """How far it moves for a metre of wave, the most of any of `headings`: (heave in m, roll and pitch in degrees)."""
        import numpy as np

        added, damping = self.moving(omega)
        extra = np.zeros((6, 6))
        if self.stiffness[ROLL, ROLL] > 0:
            critical = 2.0 * math.sqrt(self.stiffness[ROLL, ROLL] * (self.mass[ROLL, ROLL] + added[ROLL, ROLL]))
            extra[ROLL, ROLL] = roll * critical
        whole = -(omega**2) * (self.mass + added) - 1j * omega * (damping + extra) + self.stiffness
        moved = np.asarray([np.abs(np.linalg.solve(whole, self.pushed(omega, each))) for each in headings]).max(axis=0)
        return moved[HEAVE], math.degrees(moved[ROLL]), math.degrees(moved[PITCH]), added, damping


def _numbers(request, key, least, most):
    stated = request.get(key)
    stated = [stated] if isinstance(stated, (int, float)) else list(stated or [])
    if any(isinstance(each, bool) or not isinstance(each, (int, float)) or not least < each <= most for each in stated):
        raise ValueError("'%s' is a list of numbers over %g and up to %g; got %s" % (key, least, most, stated))
    return [float(each) for each in stated]


def _answer(path, request):
    import cae_support
    import flow_shape
    import numpy as np

    world = request["world"]
    density, surface = float(world["medium"]["density"]), world.get("surface")
    if surface is None:
        raise ValueError("the scene has no 'surface:', and waves are on one")
    if float(request["stream"]["speed"]) > 0.0:
        raise ValueError("waves are asked of a fluid that stands still: 'stream: {speed: 0}'")
    if "mass" not in request:
        raise ValueError("no mass was handed over: whoever declares this type has to say 'reads: [mass]'")
    mass, center, inertia = request["mass"], request.get("center_of_mass"), request.get("inertia")
    if not mass or center is None or not inertia:
        raise ValueError(
            "the object's mass, where it is centred or its inertia is not known: state what it is made of, or its 'physics:'"
        )
    level, strong = level_of(world)
    skin, ways, rim = closed(request["wrapped"], level, mass / density * 1e9)
    center = level @ np.asarray(center, dtype=float)
    whole = under(skin, float(skin[:, :, 2].max()) + 1.0)[0]
    if density * whole * 1e-9 <= mass:
        raise ValueError(
            "it sinks: it weighs %.4g kg, and all of it is in the place of %.4g kg of the medium"
            % (mass, density * whole * 1e-9)
        )
    # Where it floats, and turned as it settles there.
    hull = Hull(skin, center, mass / density * 1e9)
    turn, left = hull.settle()
    water, _lifted, weighed = hull.afloat(turn)
    down = np.asarray([weighed[0], weighed[1], water])
    along = length_of(skin, request.get("forward"))
    heel, trim = attitude_of(turn, along)
    # Its length is X from here on, which a roll is about: the waves' headings are turned with it.
    toward = turn @ along
    bearing = math.atan2(toward[1], toward[0])
    ahead = np.asarray(
        [[math.cos(bearing), math.sin(bearing), 0.0], [-math.sin(bearing), math.cos(bearing), 0.0], [0.0, 0.0, 1.0]]
    )
    to = ahead @ turn @ level
    pull = to @ np.asarray(inertia, dtype=float) @ to.T

    count = int(request.get("panels", 800))
    panels = panels_of((skin @ turn.T - down) @ ahead.T, count)
    afloat = Floating(panels, float(mass), ahead @ (weighed - down) * 1e-3, pull, density, strong)
    motions = {"heave": HEAVE, "roll": ROLL, "pitch": PITCH}
    found = {name: afloat.natural(at) for name, at in motions.items()}
    natural = {name: period for name, (period, _known) in found.items()}
    aside = {name: afloat.aside(period, motions[name]) for name, period in natural.items() if period is not None}
    shortest = 2.0 * math.pi * math.sqrt(afloat.body.minimal_computable_wavelength / (2.0 * math.pi * strong))
    # Its own choice is of waves the panels can say something of; a stated one that they cannot is told.
    periods = _numbers(request, "periods", 0.0, 1000.0) or [
        max(each * natural["heave"], 1.01 * shortest * each / SPREAD[0]) for each in SPREAD
    ]
    headings = _numbers(request, "headings", -360.0, 360.0) or [0.0, 45.0, 90.0, 135.0, 180.0]
    roll = float(request.get("roll_damping", 0.05))
    if not 0.0 <= roll < 1.0:
        raise ValueError("'roll_damping' is a part of the critical damping, from 0 up to 1; got %g" % roll)
    met = [each - math.degrees(bearing) for each in headings]
    moved = [afloat.answers(2.0 * math.pi / each, met, roll) for each in periods]
    measured = {
        "displacement": float(mass),
        "periods": periods,
        "rao_heave": [float(each[0]) for each in moved],
        "rao_roll": [each[1] for each in moved],
        "rao_pitch": [each[2] for each in moved],
        "heave_added_mass": [float(each[3][HEAVE, HEAVE]) for each in moved],
        "heave_damping": [float(each[4][HEAVE, HEAVE]) for each in moved],
    }
    measured.update({"%s_period" % name: each for name, each in natural.items() if each is not None})

    findings = [
        {
            "severity": "error",
            "message": "Nothing brings it back when it turns in %s: it is not stable where it floats" % name,
        }
        for name in ("roll", "pitch")
        if natural[name] is None
    ]
    if left > UNSETTLED:
        findings.append(
            {
                "severity": "error",
                "message": "Where it settles was not found: it was left about %.2g degrees from there, and everything here is "
                "of where it was left" % left,
            }
        )
    dry = None if ways is None else over_the_rim(ways, turn, water)
    if dry is not None and dry <= 0.0:
        findings.append(
            {
                "severity": "error",
                "message": "It fills: where it floats, the lowest way in over its rim is %.3g mm under the surface, and "
                "everything here is of it dry inside" % -dry,
            }
        )
    unknown = [name for name, (_period, known) in found.items() if not known]
    if unknown:
        findings.append(
            {
                "severity": "error",
                "message": "The period it moves at by itself was not found in %s: the water it takes along still changed it by "
                "more than %g %% after %d rounds" % (" and ".join(unknown), 100 * NEAR, ROUNDS),
            }
        )
    if min(periods) < shortest:
        findings.append(
            {
                "severity": "error",
                "message": "The panels are too large for waves of %.3g s, whose length has fewer than eight of them: the "
                "shortest these can say anything of is %.3g s. State more 'panels'" % (min(periods), shortest),
            }
        )

    floor = world.get("ground")
    drawn = (flow_shape.triangles_of(request["wrapped"]) @ level.T @ turn.T - down) @ level
    depth = np.maximum(-(drawn.reshape(-1, 3) @ level.T)[:, 2], 0.0) * 1e-3 * density * strong
    kept = cae_support.Record(request)
    result = kept.result((drawn.reshape(-1, 3) * 1e-3).tolist(), np.arange(len(depth)).reshape(-1, 3).tolist())
    result.field("pressure", depth.tolist(), unit="Pa", location="point", quantity="pressure of the still medium")
    result.default("pressure")
    kept.write()
    return {
        "success": True,
        "findings": findings,
        "measurements": measured,
        "units": {
            "periods": "s",
            "rao_heave": "m/m",
            "rao_roll": "degrees/m",
            "rao_pitch": "degrees/m",
            "heave_added_mass": "kg",
            "heave_damping": "N*s/m",
            "heave_period": "s",
            "roll_period": "s",
            "pitch_period": "s",
        },
        "quality": {"method": "boundary elements", "panels": len(panels)},
        "notes": [
            "Afloat with %.3g degrees of heel and %.3g of trim, by %d panels under the surface; each motion for a metre of wave "
            "is the most of any heading of %s degrees"
            % (heel, trim, len(panels), ", ".join("%g" % each for each in headings)),
            "It rolls about its length, [%.3g, %.3g, 0] in the scene, and pitches across it" % tuple(along[:2]),
            "Each period is of that motion alone. What it has in common with the others, over what each has of its own, "
            "comes to %s, and is in none of the three; it is in how far the hull moves for a wave"
            % ", ".join("%.2g for %s" % (much, name) for name, much in aside.items()),
            "The water has no bottom%s"
            % (
                ": the scene's ground is not in it, and waves longer than twice the depth would feel one"
                if floor
                else ""
            ),
            *(
                []
                if dry is None
                else [
                    "It is open at the top, and taken as closed at the lowest place of its rim, %.4g mm up as it is drawn: "
                    "%.3g mm over the still water, and no wave is looked at for coming over that" % (rim, dry)
                ]
            ),
            "The water has no viscosity in it, which is most of what damps a roll: %.3g of the critical damping is added "
            "('roll_damping'), and 'rao_roll' near 'roll_period' is as good as that is" % roll,
        ],
    }
