# partcad-cae-aerosandbox

How a wing flies, for [PartCAD](https://github.com/partcad/partcad): a `cfd:` scenario with `domain: around`, answered by
[AeroSandbox](https://github.com/peterdsharpe/AeroSandbox)'s vortex lattice in seconds a point.

```yaml
assemblies:
  glider:
    cfd:
      pitch:
        implementation: //pub/feature/cae/aerosandbox:cfd
        domain: around
        scene: //builtin/scene:air
        stream: {speed: 9 m/s, pitch: [-2, 0, 2, 4, 6]}
        reference: {area: 0.253 m^2, length: 170 mm}
        params: {surfaces: [wing, tail]}
        validation:
          stable: static_margin >= 0.05
```

| Answers with | |
| --- | --- |
| `force`, `moment` | what the air does to all of its surfaces together, in the scene's frame |
| `bodies` | the same of each member: what a stress analysis of the wing's spar begins with |
| `induced_drag` | N, the part of the drag that lifting costs |
| `cl_max` | the most the object lifts before its wing begins to stall, over the scenario's `reference: area` |
| the model | the lattice, coloured by the pressure each panel carries, and what is not in it |

PartCAD works out the rest: `lift`, `drag` and their coefficients, and of a sweep of the pitch `lift_slope`,
`neutral_point` and `static_margin`. **State the `reference:`** - a wing as a plan, and its mean chord. Without it
PartCAD takes the object's shadow, which is another area at every pitch.

## What is worked out

**The wing is read back out of the solid** (`planform.py`). Nothing in a solid says where a leading edge is, so each surface is
cut across its span - the longest side of its box - at `stations` places, and each cut read for its nose, its tail, and
the aerofoil between them. A wing tapered from 200 to 120 mm, swept, raised and twisted, made of a NACA 2412, comes
back with its chords within 0.3 %, its twist within 0.02 degrees and its camber and thickness within 0.2 % of the chord
(`test_lattice.py`). What is thicker than 40 % of its chord is refused as a body, and so is what has its span within 30
degrees of the stream, and one member that is two surfaces, such as an aeroplane in one piece: make its wing and its
tail members of their own. Members that meet end to end, the two halves of a wing, are flown as one, and each is told
what it bears itself. Where a pod or a fuselage keeps them apart nothing carries the lift across, and the run says so: with
30 mm between the halves of a 2 m wing it lifts 13 % less, and costs 12 % more to.

**The lattice** is AeroSandbox's `VortexLatticeMethod`, on the surfaces' camber: how they lift, what that costs, and what the
wing does to the tail. It has no viscosity, so **an aerofoil's own drag** is added from NeuralFoil, a model fitted to a
great many solutions of XFoil's.

**The stall** is where the first strip of the largest surface gets to the most its aerofoil lifts. The lattice says how
each strip's lift goes with the angle, NeuralFoil how much its aerofoil can do, and the angle where the two first meet is
where `cl_max` is taken. AeroSandbox says of NeuralFoil that its most is often 10 to 30 % too high for NACA's
aerofoils; it is brought down by `section_stall`, 0.83, the middle of that. That is an assumption, and every run says
so. A point past the stall is a finding: what a lattice answers there is not to be believed.

## What is not in it

- **A fuselage, a boom, a pod, a propeller.** Members that `surfaces:` does not name are left out, their drag among it, and every
  run names them. The drag is then too low, and the glide ratio too good.
- **What happens past the stall**, how it begins on a swept wing, and any spin.
- **The gap between a wing and its flap**, a hinge, and an aerofoil with more than one element.
- **The ground**, which every run in a scene that has one says, and a wind that is slower near it.
- **A gas that is squeezed.** A stream past 0.3 of the speed of sound is a finding.

## Held to

An elliptical wing of an aspect ratio of 8, 2 m across, of a NACA 0012, at 15 m/s in air, 4 degrees up:

| | Here, 256 panels | With 1152 | Theory |
| --- | --- | --- | --- |
| lift slope, per radian | 4.75 | 4.78 | 4.91, Helmbold's `2 pi AR / (2 + sqrt(4 + AR^2))`; 5.03, Prandtl's `2 pi / (1 + 2 / AR)` |
| `cl` | 0.332 | 0.334 | |
| induced drag, over the pressure and the area | 0.00441 | 0.00444 | `cl^2 / (pi AR)`: 0.00438, 0.00443 |

So lifting costs what it should, to 1 %, and the slope stays 3 % under Helmbold's and 5 % under Prandtl's as the panels get
smaller. Both are formulas for a wing drawn as less than it is; why the lattice is under the nearer of the two is not known here.

Two halves with no gap between them are one wing, to 1 %. A wing and a tail turn the nose down as it goes up when the
weight is ahead of where they lift together, and up when it is behind; a fin turns it into a stream from one side, and raised
wings roll away from it. Those are signs, and no numbers of anybody else's.

**No aeroplane has been measured against it here**, and no `cl_max` against a wing in a tunnel: that is an aerofoil's most by
a fitted model, times an assumption.

AeroSandbox is asked for by one version, 4.3.0: which wing a panel is of is a name of its own that it may change.

## Parameters

`pc cae params cfd -i //pub/feature/cae/aerosandbox:cfd` lists them: `surfaces`, `stations`, `strips`, `panels` and
`section_stall`.

## Tests

```shell
pytest -c /dev/null --rootdir . .
```

beside an installed `partcad` that has `domain: around`, and `aerosandbox`.

## License

Apache License, Version 2.0. AeroSandbox is MIT's.
