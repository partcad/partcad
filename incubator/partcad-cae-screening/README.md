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
along. It is the arithmetic of a wind code, a face at a time. Every face the stream meets first is pushed square to
itself:

    push = coefficient x incidence x (density x speed^2 / 2) x the area of the face it meets

PartCAD works out what follows: whether the object tips over or slides, and at what speed.

| Answers with | |
| --- | --- |
| `drag`, `side` | N, along the stream, and across it and level |
| `moment` | N·m, about the scenario's reference point |
| `bodies` | for an assembly, the force and the moment on each member: on what of it the stream meets first, and nothing for one that stands behind another |
| the model | the object, coloured by the push it was given |

### The coefficient

It is a **flat plate's** of the face's proportions, square to the stream: `1.10 + 0.02 (a/b + b/a)`, and never more than
1.98 [1]. The proportions are those of the box round the member the face is of. So an assembly's bars have a bar's each,
and a frame of them is pushed harder than a plate of its size, as it is.

**The incidence** is what is left of it where the stream comes at a slant:

- **on the broad sides of a plate**, a member four times thinner than it is wide, all of it down to 40 degrees, and in
  proportion to the angle below that. Holmes and others take the first [1], and the measurements in figure 4(c) of [1]
  show both.
- **on anything else**, the part of the stream's speed that is square to the face. What a cube's sides are pushed with goes
  almost in proportion to that [3].

`force_coefficient` is the scenario's to state instead, from a wind code or a measurement of the shape:

```yaml
cfd:
  gale:
    implementation: //pub/feature/cae/screening:bluff
    params: {force_coefficient: 1.05}
```

It is then the whole object's, over its shadow and **along the stream**, since that is what such a number is made with. A
panel turned to the wind by 45 degrees is pushed over by about half of what it should be that way.

| Body | This package, by itself | Published |
| --- | --- | --- |
| A square plate, square to the stream | 1.14 | 1.14 [1], measured 1.067 [1]; 1.17 [2] |
| A plate of 9 to 1 | 1.28 | 1.281 [1], measured 1.182 [1] |
| A square plate at 45 degrees, square to itself and over its own area | 1.14 | 1.15 [1]; measured 0.95 to 1.27 [1] |
| A cube on the ground, a face to the stream | 1.14 | 1.05 [2] |
| A cube on the ground, an edge to the stream | 0.81 | 0.80 [2] |
| A cube in free air, a face to the stream | 1.14 | about 1.15 [3] |
| A square prism between walls, so of no end | 1.98 | 2.05 [2] |

[1] X. Ortiz, D. Rival, D. Wood, *Forces and Moments on Flat Plates of Small Aspect Ratio with Application to PV Wind
Loads and Small Wind Turbine Blades*, Energies 2015, 8, 2438-2453, Table 2, figure 4 and page 2445. The formula is ESDU
70015's, as they give it: their equation 3 is printed with 1.11, and the values in their table are worked out with 1.10.
[2] S. F. Hoerner, *Fluid-Dynamic Drag*, 1965, page 3-17, figures 32 and 33, at Reynolds numbers of 10⁴ to 10⁶. The
cubes were tested on a wind tunnel's floor.
[3] D. I. Greenwell, *Modelling of Static Aerodynamics of Helicopter Underslung Loads*, 26th International Congress of
the Aeronautical Sciences, 2008: figure 2, whose curve is ESDU 71016's, read off the plot; and figure 16 with the text
beside it.

The first two rows say that a formula was copied right, and the rest what it is worth.

**It is not on the safe side, and not always over.**

- **A corner holds the wind.** A shape that catches the stream is pushed harder than its faces are one by one: see what
  the tutorial's garden chair came to when the flow round it was solved.
- **A part that is a frame by itself** - one solid, open inside - is taken for a plate of its size, and is pushed by as much
  as 70 % more. The run says so where the shadow fills less than 60 % of the box round it. An assembly of its bars does
  not have this.
- **A part that is a thin panel and something else in one solid** is no plate to it, so a stream at a slant pushes it over
  by less than it does. Make it an assembly.
- **Anything rounded** is pushed less than this says.

Take a margin, or have the flow solved.

### What is not in it

- **Lift.** None is worked out, so there is no `lift` and no `liftoff_margin`: it is not known, rather than nought. A
  roof, a canopy or a tilted panel is lifted as much as it is pushed, and is not a question for this.
- **What the ground does to the flow round the object.** A wind that is slower near the ground is in it, where the scene
  says so (its `medium: profile`): each place of a face is pushed by the pressure at its height. That the air cannot go
  under an object standing on the ground is not, and a scenario with `ground: moving` is refused.
- **What stands upwind.** A scene with more in it than the object is refused.
- **Gusts**, and anything else that changes with time.

## Tests

```shell
pytest -c /dev/null --rootdir . .
```

beside an installed `partcad` that has `domain: around`.

## License

Apache License 2.0.
