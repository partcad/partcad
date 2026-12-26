#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What rotors do to the fluid they push, by the momentum of it, and the power that takes.

Each `disk:` of a scenario is a rotor without its blades: a circle, drawn by the
sketch of the port it is on, that pushes the fluid through itself with a thrust.
The fluid that goes through goes faster than the stream by the induced speed `v`,
and twice that far behind, so

    thrust = 2 x density x area x v x sqrt(across^2 + (along + v)^2)

where `along` is what of the stream goes through the disk the way it pushes, and
`across` what of it goes over it: Glauert's, which is the momentum of the stream
tube in a hover and in a climb, and a wing's of the disk's span in fast flight.

The power that gives the fluid is `thrust x (along + v)`: what lifts the weight, and what
the push itself costs. No blades take less. Real ones take more for the second by their
figure of merit, which is stated, and is a hover's: what a blade loses to the air it cuts
through grows with how fast it goes through the stream, and is not in it.

Where the stream comes back up through the disk it gives power instead of taking it: a
frame that flies nose up a little, and a rotor that comes down faster than twice its
hover's induced speed, which brakes it as a windmill. In between, coming straight down
into what it pushed, there is no stream tube to say this of.

Each rotor is by itself. Nothing of what they do to each other, to the object or to
the ground under it is in it, and no force on the object is measured.
"""

import math
import os
import sys

# `runpy.run_path()` leaves the script's directory off `sys.path`.
sys.path.append(os.path.dirname(__file__))

# Between a hover and a descent this many times as fast as the hover's induced speed, the
# fluid goes round and round through the disk and the stream tube this is worked out of is
# not there (Leishman, "Principles of Helicopter Aerodynamics").
WINDMILL = 2.0
# What is drawn: a disk of this many corners.
CORNERS = 72


def induced(thrust, area, density, along=0.0, across=0.0):
    """How much faster than the stream the fluid goes through a disk, in m/s, for a thrust in N over an area in m^2.

    The least of what solves Glauert's: there is one, but in a fast way down, where three
    do. That one is the windmill's, which grows out of no thrust at all; the largest is
    the climb's, carried on to where the stream goes the other way.
    """
    import numpy as np

    if thrust <= 0.0:
        return 0.0
    want = thrust / (2.0 * density * area)
    roots = np.roots([1.0, 2.0 * along, across**2 + along**2, 0.0, -(want**2)])
    near = 1e-6 * (math.sqrt(want) + abs(along) + across)
    found = min(float(each.real) for each in roots if abs(each.imag) <= near and each.real > 0.0)
    # The last figures, where two of them are nearly one.
    for _ in range(4):
        through = math.hypot(across, along + found)
        slope = through + found * (along + found) / through if through > 0.0 else 0.0
        if abs(slope) <= near:
            break
        found -= (found * through - want) / slope
    return found


class Rotor:
    """One disk in the stream: what goes through it, and what that takes."""

    def __init__(self, record, stream, density):
        self.name = record.get("instance") or record.get("interface_label") or record.get("port") or "?"
        self.thrust = float(record["disk"])
        if self.thrust < 0.0:
            raise ValueError(
                "'disk:' pushes the fluid along the port's axis with %.4g N: turn the port of '%s' round for the other way"
                % (self.thrust, self.name)
            )
        area = float(record.get("area") or 0.0) * 1e-6
        if area <= 0.0:
            raise ValueError("what the rotor on '%s' sweeps could not be read off its port's sketch" % self.name)
        self.area, self.axis, self.center = area, record["normal"], record["centroid"]
        through = [float(stream["speed"]) * each for each in stream["direction"]]
        self.along = sum(a * b for a, b in zip(through, self.axis))
        self.across = math.sqrt(max(sum(each**2 for each in through) - self.along**2, 0.0))
        self.hover = math.sqrt(self.thrust / (2.0 * density * area))
        self.induced = induced(self.thrust, area, density, self.along, self.across)
        self.power = self.thrust * (self.along + self.induced)

    def takes(self, merit):
        """W: what lifts it, as it is, and what the push costs over what it would cost ideal blades."""
        return self.thrust * (self.along + self.induced / merit)

    @property
    def recirculates(self):
        """Whether it comes down into what it has pushed: where the momentum of a stream tube says nothing."""
        return self.across < self.hover and -WINDMILL * self.hover < self.along < -1e-9


def process(path, request):
    import cae_support

    try:
        return _answer(path, request)
    except (cae_support.ToolFailed, ValueError) as e:
        return cae_support.failed(e)


def _drawn(rotors, request):
    """The object and its disks, each disk in the speed the fluid goes through it with."""
    import cae_support
    import flow_shape
    import numpy as np

    body = flow_shape.triangles_of(request["wrapped"])
    pieces, speeds = [body], [np.full(len(body), np.nan)]
    for rotor in rotors:
        axis = np.asarray(rotor.axis, dtype=float)
        side = np.cross(axis, [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0])
        side /= np.linalg.norm(side)
        other = np.cross(axis, side)
        radius = math.sqrt(rotor.area / math.pi) * 1e3
        turns = np.linspace(0.0, 2.0 * math.pi, CORNERS + 1)
        rim = np.asarray(rotor.center) + radius * (np.cos(turns)[:, None] * side + np.sin(turns)[:, None] * other)
        middle = np.repeat(np.asarray([rotor.center], dtype=float), CORNERS, axis=0)
        pieces.append(np.stack([middle, rim[:-1], rim[1:]], axis=1))
        speeds.append(np.full(CORNERS, rotor.along + rotor.induced))
    drawn, speed = np.concatenate(pieces), np.concatenate(speeds)
    kept = cae_support.Record(request)
    result = kept.result((drawn.reshape(-1, 3) * 1e-3).tolist(), np.arange(len(drawn) * 3).reshape(-1, 3).tolist())
    # No fluid goes through the object: it is there to say where its rotors are.
    speed = np.where(np.isnan(speed), 0.0, speed)
    result.field("through", speed.tolist(), unit="m/s", location="face", quantity="speed through the rotor")
    result.default("through")
    kept.write()


def _answer(path, request):
    merit = float(request.get("figure_of_merit") or 0.0)
    if not 0.0 < merit <= 1.0:
        raise ValueError("'figure_of_merit' is over 0 and no more than 1; got %g" % merit)
    density = float(request["world"]["medium"]["density"])
    records = [each for each in request.get("boundary") or [] if each.get("disk")]
    if not records:
        raise ValueError("the scenario states no 'disk:', and this works out nothing else")
    rotors = [Rotor(each, request["stream"], density) for each in records]
    _drawn(rotors, request)

    findings = [
        {
            "severity": "error",
            "message": "The rotor on '%s' goes down at %.3g m/s into the %.3g m/s it pushes away: the fluid goes round "
            "through it, and nothing here says how much power that takes" % (each.name, -each.along, each.hover),
        }
        for each in rotors
        if each.recirculates
    ]
    ideal = sum(each.power for each in rotors)
    taken = sum(each.takes(merit) for each in rotors)
    thrust, area = sum(each.thrust for each in rotors), sum(each.area for each in rotors)
    return {
        "success": True,
        "findings": findings,
        "measurements": {
            "disk_loading": thrust / area,
            "induced_speed": max(each.induced for each in rotors),
            "ideal_power": ideal,
            "rotor_power": taken,
        },
        "quality": {"method": "screening"},
        "notes": [
            "By momentum, with no flow solved: %d rotor%s, %.4g N over %.4g m^2, each by itself. What they do to each "
            "other and to the object is not in it, nor is any force on the object"
            % (len(rotors), "" if len(rotors) == 1 else "s", thrust, area),
            "'rotor_power' is what the push costs over a figure of merit of %.3g, the scenario's to state and a hover's, and "
            "what lifts the weight besides. What the blades lose to the air they cut through is not in it: next to nothing "
            "is missing in a hover, and most of it in fast flight" % merit,
            *(
                "The stream drives the rotor on '%s': it comes back through the disk at %.3g m/s, and gives %.3g W"
                % (each.name, -each.along - each.induced, -each.power)
                for each in rotors
                if each.power < 0.0 and not each.recirculates
            ),
        ],
    }
