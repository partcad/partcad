# Flows around things whose drag has been measured

PartCAD ships no solver, so `pc cae cfd` is only as right as whoever answers it. A flow *around* an object has no
formula to hold an answer to, as the pipe of [`feature_cae`](../feature_cae/README.md) has. What it has is wind tunnels:
these three shapes were put in one, and the numbers were published.

```shell
pc cae cfd :cube      # a cube in free air, a face to the stream
pc cae cfd :plate     # a thin square plate, square to it
pc cae cfd :ahmed     # a car reduced to what its drag comes from: minutes, and a solver
```

Each is one `cfd:` scenario with `domain: around`: the object, the air, and a `stream:`. PartCAD measures the shadow the
object throws along it, whoever answers says what the stream pushes it with, and `cd` is the second over the first.

## Who answers

| | What it is | Takes |
| --- | --- | --- |
| [`screening:bluff`](../../incubator/partcad-cae-screening/README.md) | a wind code's arithmetic: a force coefficient over the shadow | seconds |
| [`openfoam:cfd`](https://github.com/partcad/partcad-cae-openfoam) | the averaged equations of the flow, solved over a mesh of the air | minutes |

The cube and the plate name the first, so that they are answered wherever PartCAD runs. Ask the second about either with
`-i //pub/feature/cae/openfoam:cfd`.

> **OpenFOAM's `domain: around` is not released yet.** It is on the branch `claude/analysis-framework` of
> `partcad/partcad-cae-openfoam`. Until the public index pins a revision that has it, the package it pins refuses these
> scenarios, naming what it does not read, and `:ahmed` cannot be answered. It says `timeout:`, so whatever runs with
> `--fast-only`, as PartCAD's own CI does, passes it over.

## What each answered

| | Measured | `screening:bluff` | `openfoam:cfd` | |
| --- | --- | --- | --- | --- |
| `cube` | 1.05 [1] | 1.14 | 1.04 | 62,000 cells, 143 s |
| `plate` | 1.17 [1] | 1.14 | 1.22 | 50,000 cells, 66 s |
| `ahmed` | 0.285 [2], 0.299 [3] | - | 0.316 | 243,000 cells, 154 s, as declared here |
| | | | 0.280 | 743,000 cells (`mesh_size: 0.010`), 1,609 s |

OpenFOAM's are of its v1912, and the time is its solver's alone, on one core: with the mesh and the reading of the answer,
`ahmed` took 363 s.

[1] S. F. Hoerner, *Fluid-Dynamic Drag*, 1965, page 3-17, figure 32: at Reynolds numbers from 10⁴ to 10⁶, the cube on a
wind tunnel's floor.
[2] S. R. Ahmed, G. Ramm, G. Faltin, *Some Salient Features of the Time-Averaged Ground Vehicle Wake*, SAE 840300, 1984, as
COMSOL's *Airflow over an Ahmed Body* tabulates it.
[3] W. Meile et al., as N. Ashton et al. tabulate it in *AhmedML* (arXiv 2407.20801, table 1).

**The screening** takes a flat plate's coefficient for whatever it is asked about, so the plate says only that a formula
was copied right, and the cube what that is worth on something else: 9 % over. It has nothing to say of the Ahmed body,
whose rounded nose and tapered tail are there to be nothing like a plate: it would answer 1.14.

**OpenFOAM** is within a few percent on the cube and the plate, and on the Ahmed body once the mesh is fine enough. On a
coarse one, of 67,000 cells, it answered 0.41. The Ahmed body's drag is in how the flow leaves its slanted tail, which a
coarse mesh does not see, where a cube's is in its size. Halve `mesh_size` before believing a number.

## The scenarios hold them to it

`validation: abs(cd - 1.05) <= 0.1` is a criterion like any other, so `pc qual test :cube` fails the day an
implementation starts to answer something else. The Ahmed body states none: what to hold it to is for whoever has
settled on a mesh.
