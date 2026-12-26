# partcad-cae-capytaine

How something afloat moves in waves, for [PartCAD](https://github.com/partcad/partcad): a `cfd:` scenario with `domain: around`
in a scene that has a `surface:`, answered by [Capytaine](https://github.com/capytaine/capytaine), a boundary element
solver of the flow round a hull.

```yaml
assemblies:
  boat:
    cfd:
      waves:
        implementation: //pub/feature/cae/capytaine:cfd
        domain: around
        scene: //builtin/scene:sea
        stream: {speed: 0}
        params: {periods: [1, 1.5, 2, 3, 4], headings: [0, 90, 180]}
        validation:
          rolls-out-of-step: not 2 <= roll_period <= 4
```

| Answers with | |
| --- | --- |
| `heave_period`, `roll_period`, `pitch_period` | s, what it goes up and down, over and fore and aft at by itself, with the water it takes along |
| `periods` | s, of the waves it was asked about, in the order of the lists below |
| `rao_heave` | m for a wave that rises a metre over still water, the most of any heading |
| `rao_roll`, `rao_pitch` | degrees for a metre of wave, the most of any heading |
| `heave_added_mass`, `heave_damping` | kg and N·s/m: the water a heave moves, and what it loses in the waves it makes |
| the model | the object where it floats, in the pressure of still water |

A metre of wave is its amplitude, from the still water up to its crest.

## What is worked out

**Where it floats**, by its weight and what it displaces: `floating.py`, which is the same file as
`partcad-cae-screening`'s, whose `hydrostatics` says whether it is stable there. PartCAD hands over what it weighs, where
that is centred and its inertia (`reads: [mass]`), so every member has to be made of something, or state its `physics:`.

**A hull that is open at the top is taken as closed at the lowest place of its rim**, by the same rule as `hydrostatics`, and a note says how
far that is over the still water. A wave that comes over it is not looked for: hold the rim to more than `rao_heave` and the roll come to. One
whose rim is under where it floats is a finding.

**It rolls about its length**, the level direction its skin is longest in, however it is drawn, or `forward`; it pitches
across that. `headings` are the scene's, from its X towards its Y.

**The panels.** What of its outer skin is under the water is cut into about `panels` triangles - or, of a hull a kernel has drawn
with far more, made into about so many, which displace what it does and are refused where they are too few for its shape - and a lid of a few more is laid on the
water inside it, which keeps the solve from finding a tank's own waves in there.

**The two flows**, for each period: the one the hull makes by moving, and the one the waves make round it held still.
All six motions are solved together. The memory goes with the square of the panels, 2 x 16 bytes for each two of them, and
6000 are the most there may be, which is 1.2 GB.

**The three periods** are each of a motion alone. What it shares with the others - a hull that is not the same at both ends pitches
as it heaves, and one whose weight is far from its roll's middle sways as it rolls - is left out of them, and every run says how
much there is of it for each, over what the two have of their own. How far it moves for a wave has all of it in.

## What is not in it

- **Viscosity**, which is most of what damps a roll. `roll_damping`, a part of the critical damping, is added in its
  place. It is an assumption, 0.05, until a test of the hull says otherwise, and `rao_roll` near `roll_period` is as good as that.
- **Waves that are not small** beside the hull: no water on the deck, no slamming, and no roll of 40 degrees, whatever
  the number for a metre of wave comes to.
- **Speed.** The hull stands still, and so does the water under the waves.
- **The bottom.** The water is without one, which every run says: a scene's `ground:` is not in it.
- **A mooring, or anything that holds it.**

A period whose waves have fewer than eight panels to their length is a finding. So is an object that nothing brings back, one
that was not brought to where it settles, and a period that did not come to rest in twelve rounds.

## Held to

| | Here | Known |
| --- | --- | --- |
| Half a ball under water, shaken infinitely fast: the water it takes with it | within 3 % of | half of what it displaces, exact |
| The same at 1.8 and 2.5 s: what a heave loses | within 3 % of | what the force of the waves says it has to, which is a law of the energy |
| An upright cylinder, 200 mm in radius and 1 m deep: its heave | 2.14 s | between 2.006 s, `2 pi sqrt(depth / g)` with no water taken along, and 2.26 s with as much as a ball of its radius holds |
| The same, held to the added mass Capytaine itself finds | within 0.2 % of | `2 pi sqrt((m + a) / (rho g A))`: that it is put together right, and nothing of the solver |
| A barge drawn along X and along Y, in waves turned with it | within 1 % of each other | the same |
| The same in waves of 12 s | goes up and down with them, within 5 % | 1 |

`test_waves.py` has them. **No hull in a tank has been held against it here.**

## Tests

```shell
pytest -c /dev/null --rootdir . .
```

beside an installed `partcad` that hands over `mass`, and `capytaine`.

## License

Apache License, Version 2.0, as Capytaine's own is.
