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

## `rotor`: what a rotor takes

For a scenario with `domain: around` and a `disk:`, which is a rotor without its blades: a circle, drawn by the sketch of the
port it is on, that pushes the fluid along that port's axis with a thrust.

```yaml
cfd:
  hover:
    implementation: //pub/feature/cae/screening:rotor
    domain: around
    scene: //builtin/scene:air
    stream: {speed: 0}
    disk: {rotor: 3 N}
```

| Answers with | |
| --- | --- |
| `induced_speed` | m/s, how much faster than the stream the fluid goes through the hardest pushing of them |
| `ideal_power` | W, the thrust times the speed it goes through with, of all of them: the least any blades could do it with |
| `rotor_power` | W, that over `figure_of_merit` |
| `disk_loading` | N/m², the thrust over the area |

By the momentum of what goes through [4]: `thrust = 2 x density x area x v x sqrt(across^2 + (along + v)^2)`, where `along`
and `across` are the stream's parts along the disk's axis and over it. In a hover that is `v = sqrt(thrust / (2 x density x area))`.

- **`figure_of_merit` is an assumption until it is stated**, 0.6. A rotor's is what it is measured to be on a stand; the
  power goes with it one for one.
- Each rotor is by itself: nothing of one that works in another's wake, near the ground, or over an arm. No force on the
  object is worked out.
- A rotor going down into what it pushes away, slower than twice the hover's induced speed, has no stream tube to
  take the momentum of. That is a finding.

[4] H. Glauert, *A General Theory of the Autogyro*, Aeronautical Research Committee, Reports and Memoranda 1111, 1926. The
formula is its supposition for a rotor going forward, between the hover and the wing of fast flight, which are both exact.

`partcad-cae-openfoam` solves the same scenario: it has 4.86 m/s through a 254 mm rotor that pushes 3 N in a hover, where this has
4.92, and works out the downwash on the object besides.

## `hydrostatics`: where something floats

For a scenario with `domain: around` and `stream: {speed: 0}`, in a scene with a `surface:`, or wholly under in one without.

```yaml
cfd:
  afloat:
    implementation: //pub/feature/cae/screening:hydrostatics
    domain: around
    scene: //builtin/scene:sea
    stream: {speed: 0}
    validation:
      stands: metacentric_height >= 50
      comes-back: righting_range >= 60
```

| Afloat | |
| --- | --- |
| `draught`, `freeboard` | mm, how deep its lowest point is, and how far the lowest of its deck's edge is over the surface. The deck is the object's top, or at `deck` |
| `heel`, `trim` | degrees, how far it leans from how it is drawn, about its length and along it |
| `metacentric_height` | mm: it rights itself at first over 0 |
| `gz` | mm, its righting arm at each of `heel_angles` |
| `righting_range` | degrees, how far it can be heeled, either way, and still come back |
| `displacement` | kg |
| the model | the object as it ends up, in the pressure of what it is in |

| Wholly under | |
| --- | --- |
| `net_buoyancy` | N, what lifts it, less its weight |
| `trim_moment` | N·m, what turns it from how it is drawn |
| `metacentric_height` | mm, how far what lifts it is over what it weighs |

It is no approximation but for the triangles the object is drawn with. What it displaces is everything inside its outer skin,
its members made into one first: a hollow is air, and a ballast inside a hull is not counted twice. It settles from how it is
drawn, and one that is only balanced is followed to where it ends up. What it weighs is PartCAD's to say, so every member
is made of something, or states its `physics:`.

- **A boat that is open at the top displaces its planks alone, and sinks.** Draw the hull closed.
- **The heel is about the object's length**, the longer of its two level sides, with its trim as it was: a hull that trims as
  it is heeled is a little off.
- No wind, no waves, and nobody walking about on it. `partcad-cae-capytaine` has the second.

It is held to a barge's draught and metacentric height, to a wall-sided hull's righting arm and a barge's angle of loll, and
to a ball that turns about its middle, all within 0.2 % (`test_hydrostatics.py`).

## Tests

```shell
pytest -c /dev/null --rootdir . .
```

beside an installed `partcad` that has `domain: around`.

## License

Apache License 2.0.
