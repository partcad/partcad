# Flows around things whose answer is known

PartCAD ships no solver, so `pc cae cfd` is only as right as whoever answers it. A flow *around* an object has no
formula to hold an answer to, as the pipe of [`feature_cae`](../feature_cae/README.md) has. What it has is wind tunnels:
three of these shapes were put in one, and the numbers were published. Four more are of a kind that theory has an answer for.

```shell
pc cae cfd :cube      # a cube on the ground, a face and an edge to the stream; and in free air
pc cae cfd :plate     # a thin square plate, square to it
pc cae cfd :ahmed     # a car reduced to what its drag comes from: half an hour, and a solver
```

```shell
pc cae cfd :elliptical-wing   # what it lifts, and what lifting costs it
pc cae cfd :hovering-disk     # how fast a rotor drives the air through itself
pc cae cfd :barge             # how deep a box floats, and how stiffly
pc cae cfd :buoy              # how often a cylinder goes up and down by itself: minutes
```

Each is one `cfd:` scenario with `domain: around`: the object, the air, and a `stream:`. PartCAD measures the shadow the
object throws along it, whoever answers says what the stream pushes it with, and `cd` is the second over the first. The
rotor, the barge and the buoy stand in air and water that are still, `stream: {speed: 0}`.

## Who answers

| | What it is | Takes |
| --- | --- | --- |
| [`screening:bluff`](https://github.com/partcad/partcad-cae-screening) | arithmetic: a force coefficient on each face | seconds |
| [`openfoam:cfd`](https://github.com/partcad/partcad-cae-openfoam) | the averaged equations of the flow, solved over a mesh of the air | minutes |

| [`screening:rotor`](https://github.com/partcad/partcad-cae-screening) | the momentum a rotor gives the air | seconds |
| [`screening:hydrostatics`](https://github.com/partcad/partcad-cae-screening) | what is displaced, cut out of the shape | seconds |
| [`aerosandbox:cfd`](https://github.com/partcad/partcad-cae-aerosandbox) | a lattice of vortices over what lifts | seconds |
| [`capytaine:cfd`](https://github.com/partcad/partcad-cae-capytaine) | the waves an object makes and meets, over panels of its skin | minutes |

All of them are in the public index, under `//pub/feature/cae/`. The cube and the plate name the first, so that they are
answered wherever PartCAD runs. Ask the second about either with `-i //pub/feature/cae/openfoam:cfd`.

> **OpenFOAM's `domain: around` is not released yet.** It is on the branch `claude/analysis-framework` of
> `partcad/partcad-cae-openfoam`. Until the public index pins a revision that has it, the package it pins refuses these
> scenarios, naming what it does not read, and `:ahmed` cannot be answered. It says `timeout:`, so whatever runs with
> `--fast-only`, as PartCAD's own CI does, passes it over.

## What each answered

| | Published | `screening:bluff` | `openfoam:cfd` | on how many cells |
| --- | --- | --- | --- | --- |
| `cube` on the ground, a face to the stream | 1.05 [1] | 1.14 | *1.20*, *1.28*, *1.21* | 22, 47 and 177 thousand |
| the same, an edge to it | 0.80 [1] | 0.81 | *0.90*, *0.92* | 51 and 208 thousand |
| `cube` in free air, a face to the stream | about 1.15 [2] | 1.14 | *1.11*, 1.09, 1.07 | 38, 71 and 243 thousand |
| `plate` | 1.17 [1] | 1.14 | 1.22, 1.22 | 154 and 258 thousand |
| `ahmed` | 0.285 [3], 0.299 [4] | - | 0.49, 0.35, 0.294 | 44, 91 and 405 thousand |

OpenFOAM's are of its v1912, one mesh at a time, and every one that was run is here. In italics are those whose own
findings say not to trust them. `partcad-cae-openfoam`'s README has what each of them said.

[1] S. F. Hoerner, *Fluid-Dynamic Drag*, 1965, page 3-17, figures 32 and 33, at Reynolds numbers from 10⁴ to 10⁶: the cube
was tested on a wind tunnel's floor.
[2] D. I. Greenwell, *Modelling of Static Aerodynamics of Helicopter Underslung Loads*, ICAS 2008, figure 2, whose curve
is ESDU 71016's: read off the plot.
[3] S. R. Ahmed, G. Ramm, G. Faltin, *Some Salient Features of the Time-Averaged Ground Vehicle Wake*, SAE 840300, 1984, as
COMSOL's *Airflow over an Ahmed Body* tabulates it.
[4] W. Meile et al., as N. Ashton et al. tabulate it in *AhmedML* (arXiv 2407.20801, table 1).

And what theory has an answer for:

| | Theory | Answered | by |
| --- | --- | --- | --- |
| `elliptical-wing`: lift slope, for a radian | 4.91 [5] | 4.75 | `aerosandbox:cfd` |
| the same: drag of lifting, over `cl² / (π AR)` | 1 | 1.01 | `aerosandbox:cfd` |
| `hovering-disk`: speed through it | 4.92 m/s [6] | 4.92 m/s | `screening:rotor` |
| the same | 4.92 m/s | 4.95, 4.94 m/s | `openfoam:cfd`, with cells of 12.7 and 6.35 mm |
| `barge`: draught | 146.2 mm | 146.2 mm | `screening:hydrostatics` |
| the same: metacentric height | 128.3 mm | 128.3 mm | `screening:hydrostatics` |
| `buoy`: heave period | between 2.006 and 2.26 s [7] | 2.14 s | `capytaine:cfd` |

[5] H. B. Helmbold's formula for a wing with a chord, `2π AR / (2 + √(4 + AR²))`. Prandtl's line of vortices, which has none,
comes to `2π / (1 + 2/AR)` = 5.03.
[6] `√(T / (2 ρ A))`, from the momentum of what goes through.
[7] `2π √((m + a) / (ρ g A))`, with no water taken along (`a = 0`), and with as much as a ball of its radius holds.

**The rotor and the barge are formulas held to formulas**: they say that `rotor` and `hydrostatics` were put together right and
nothing more. **The wing** is 3 % under Helmbold, and why is not known; four times the panels bring it to 4.78. **The buoy** is the
one a solver could have got wrong, and its bounds are wide: how much water goes with it has no formula.

**The screening** takes a flat plate's coefficient for each face, so the plate says only that a formula was copied right,
and the cube what that is worth on something else: 9 % over on the ground face on, and right edge on. It has nothing to say
of the Ahmed body, whose rounded nose and tapered tail are there to be nothing like a plate.

**OpenFOAM** is within several percent on the cube and the plate in free air. On the ground it pushes the cube too hard, by
a seventh to a fifth, and says itself that those runs did not settle: its stream has no slower air near the ground, and a
wake that swings is not a thing an averaged solve can follow.

**The Ahmed body has not converged.** 0.294 lies between the two published numbers, and each halving of the mesh so far
took 28 % and then 16 % off it, so that is where it was passing when the meshes ran out, not where it stopped. By default
OpenFOAM's package solves every scenario on a mesh twice as coarse as well, and an answer that moves by more than a tenth
between the two is a finding. This one moves by a fifth, and the scenario allows it a quarter so that it can be shown.

## The scenarios hold them to it

`validation: abs(cd - 1.17) <= 0.1` is a criterion like any other, so `pc qual test :plate` fails the day an
implementation starts to answer something else. The wing is held to its formula within 5 %, and the buoy to its
bounds. The Ahmed body states none: what to hold it to is for whoever has found a mesh on which it stops moving.
