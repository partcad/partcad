# Flows around things whose drag has been measured

PartCAD ships no solver, so `pc cae cfd` is only as right as whoever answers it. A flow *around* an object has no
formula to hold an answer to, as the pipe of [`feature_cae`](../feature_cae/README.md) has. What it has is wind tunnels:
these three shapes were put in one, and the numbers were published.

```shell
pc cae cfd :cube      # a cube on the ground, a face and an edge to the stream; and in free air
pc cae cfd :plate     # a thin square plate, square to it
pc cae cfd :ahmed     # a car reduced to what its drag comes from: half an hour, and a solver
```

Each is one `cfd:` scenario with `domain: around`: the object, the air, and a `stream:`. PartCAD measures the shadow the
object throws along it, whoever answers says what the stream pushes it with, and `cd` is the second over the first.

## Who answers

| | What it is | Takes |
| --- | --- | --- |
| [`screening:bluff`](../../incubator/partcad-cae-screening/README.md) | a wind code's arithmetic: a force coefficient on each face | seconds |
| [`openfoam:cfd`](https://github.com/partcad/partcad-cae-openfoam) | the averaged equations of the flow, solved over a mesh of the air | minutes |

The cube and the plate name the first, so that they are answered wherever PartCAD runs. Ask the second about either with
`-i //pub/feature/cae/openfoam:cfd`.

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
implementation starts to answer something else. The Ahmed body states none: what to hold it to is for whoever has
found a mesh on which it stops moving.
