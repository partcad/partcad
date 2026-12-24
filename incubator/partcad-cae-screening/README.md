# partcad-cae-screening

Answers in seconds for [PartCAD](https://github.com/partcad/partcad)'s analyses: closed forms over exact
geometry, with no mesh of the fluid and no solver to install.

```shell
pc cae cfd -i //pub/feature/cae/screening:bluff :sign
```

Nothing here solves a flow. A screening says whether a question is worth an hour of a solver's time, holds a
solver's answer to something, and lets a requirement be checked wherever PartCAD runs. It does not replace the
solver where the answer matters, and every run says so: `method: screening` in its `quality`, and a note.

## `bluff`: what a stream pushes a bluff body with

For a `cfd:` scenario with `domain: around`, of a sign, a chair, a shed: something the stream goes round rather than
along. It is the arithmetic of a wind code:

    drag = force coefficient x (density x speed^2 / 2) x the area of the shadow along the stream

acting at the middle of the shadow. PartCAD measures the shadow from the geometry, and works out what follows: whether
the object tips over or slides, and at what speed.

| Answers with | |
| --- | --- |
| `drag` | N, along the stream |
| `moment` | N·m, about the scenario's reference point |
| `bodies` | for an assembly, the force and the moment on each member: its share of what the stream meets first, and nothing for one that stands behind another |
| the model | the object, coloured by the push it was given |

### The coefficient

`force_coefficient` is the scenario's to state, from a wind code or a measurement of the shape:

```yaml
cfd:
  gale:
    implementation: //pub/feature/cae/screening:bluff
    params: {force_coefficient: 1.05}
```

Left out, it is a **flat plate's** of the shadow's proportions, normal to the stream: `1.10 + 0.02 (a/b + b/a)`, and
never more than 1.98.

| Body | This package, by itself | Published |
| --- | --- | --- |
| A square plate, normal to the stream | 1.14 | 1.14 [1], measured 1.067 [1]; 1.17 [2] |
| A plate of 9 to 1 | 1.28 | 1.281 [1], measured 1.182 [1] |
| A cube, a face to the stream | 1.14 | 1.05 [2] |
| A cube, an edge to the stream | 1.14 to 1.15 | 0.80 [2] |
| A square prism between walls, so of no end | 1.98 | 2.05 [2] |

[1] X. Ortiz, D. Rival, D. Wood, *Forces and Moments on Flat Plates of Small Aspect Ratio with Application to PV Wind
Loads and Small Wind Turbine Blades*, Energies 2015, 8, 2438-2453, Table 2. The formula is ESDU 70015's, as they give
it: their equation 3 is printed with 1.11, and the values in their table are worked out with 1.10.
[2] S. F. Hoerner, *Fluid-Dynamic Drag*, 1965, page 3-17, figures 32 and 33, at Reynolds numbers of 10⁴ to 10⁶. The
cubes were tested on a wind tunnel's floor.

So the first two rows say that a formula was copied right, and the rest what it is worth on something that is not a
plate: **over** for a compact body, by 9 % for a cube square to the stream and by nearly half for one edge on, and
further for anything rounded.

**It is not always over.** A shape that catches the stream in a corner is pushed harder than a plate: a chair of three
boxes, facing 20 m/s of wind, came to 121 N here and to 150 N when `partcad-cae-openfoam` solved the flow round it, a
quarter more, and tipped at 12 m/s rather than 14. Take a margin, or solve it.

### What is not in it

- **Lift.** None is worked out, so there is no `lift` and no `liftoff_margin`: it is not known, rather than nought. A
  roof, a canopy or a tilted panel is lifted as much as it is pushed, and is not a question for this.
- **The ground.** The stream has one speed at every height, and what the ground does to it is left out. A scenario with
  `ground: moving` is refused.
- **What stands upwind.** A scene with more in it than the object is refused.
- **Gusts**, and anything else that changes with time.

## Tests

```shell
pytest -c /dev/null --rootdir . .
```

beside an installed `partcad`, 0.10.135 or later.

## License

Apache License 2.0.
