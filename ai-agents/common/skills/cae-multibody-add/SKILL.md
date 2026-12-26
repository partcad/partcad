---
name: cae-multibody-add
description: Turn an expected behaviour of a PartCAD part, assembly or scene ("it does not tip over", "the stack does not slide on a 15 degree slope", "the float rises", "the arm reaches the shelf") into a simulation check - declare it as a scenario of its `multibody:` with `pc qual add --multibody`, tied to the requirement it demonstrates, write the `validation:` expression from what a first run reports, run it with `pc cae multibody` (with its before and after states, snapshots and video), and show it on the IDE's Analysis > Multibody and Qualification > Multibody tabs. Use for /pc:cae-multibody-add or when the user asks to add a simulation, a physics check, a stability or tip-over test, or to prove a behaviour by simulating it. For whether a part breaks or bends under a load use /pc:cae-add; to turn what a simulation measured into a stress analysis use /pc:cae-fea-from-sim; to judge every requirement use /pc:qual-test.
---

# pc:cae-multibody-add
Make a behaviour something PartCAD checks every time: a simulation the object
declares, and a validation that says whether it happened. `$ARGUMENTS` names the
object and the behaviour.

A simulation is the analysis `multibody`: a scenario of the object's `multibody:`
section, run by `pc cae multibody` and held to by `pc qual test`. (Older packages declare the same
scenarios under `qual: sim:`, with the engine as `path:`; both are read, and a
new one goes under `multibody:`.)

A simulation is a claim: put the object in a world, let physics run, and look at
where everything ended up. The claim is only worth having if its validation
would fail when the behaviour does not happen. So write the validation from the
numbers a real run reports, with a threshold well clear of both outcomes, never
from what you expect the engine to say.

## The requirements are not yours to change

An object's `requirements:` are the requirements for its design -- what whoever
asked for it needs -- and not a description of the design. Never change a
requirement you did not introduce yourself in the task at hand, whatever its
kind (a feature, a parameter, a port, an interface, a physical property, a
match, a `has_` requirement): do not edit, relax, tighten, rename or remove it
-- in `partcad.yaml`, with `pc req`, or with any tool that writes it -- and
never to make a check pass. A requirement the design does not meet is a finding:
change the design, or report it with what was found instead. One that looks
wrong, contradictory or impossible is for whoever wrote it to change: say why,
and ask.

## 1. Work out the case

1. **Which object, and what kind?** `pc --no-ansi info <object> 2>&1`. A part,
   an assembly or a scene can declare simulations; a sketch cannot. In an
   **assembly** everything attached is one rigid body (a joint is a joint); in a
   **scene** every element is a body of its own, which is what a stack of loose
   blocks is. If the parts should move against each other and the object is an
   assembly that welds them, say so before going on.
2. **Is a simulation the right check?** Motion, contact, gravity and time are.
   "Holds 2 kg without bending" is a stress question: `/pc:cae-add`. "Weighs under
   50 g" is a measured requirement: `/pc:req-add`.
3. **Which requirement does it stand for?** `pc --no-ansi req list <object>
   --kind feature 2>&1`. A simulation names the feature it demonstrates with
   `feature:`, and `pc qual test` fails an object whose simulation names a
   feature its requirements do not declare. Where the feature states
   `conditions:`, simulate it under them (its `scene`, `gravity`, `medium`,
   `duration`): the feature is met when the simulation is asked under all of
   them, passes, and measures what the feature expects. If the behaviour is not a feature
   yet, agree its wording with the user and add it first
   (`pc --no-ansi req add feature <object> <name> "<sentence>" 2>&1`, see
   `/pc:req-add`). A feature whose conditions say `kind:` is shown by a scenario of that
   kind and no other: do not name one of `kind: cfd` here. Where the user asks what
   happens, and not whether something holds, leave `feature:` out.

## 2. Make sure PartCAD is available

Resolve a command as `/pc:sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc:sys-setup executable` first. Pass `--no-ansi` and read both streams
(`2>&1`). Ask once whether an IDE is watching: `TERM_PROGRAM` is `vscode`, or
`pc --no-ansi ide state > /dev/null` answers rather than saying that no PartCAD
IDE is running.

## 3. Choose the engine and the world

**The engine** is a plugin, named by `implementation:`; left out, it is the user
configuration's `caeMultibodyImplementation`, MuJoCo unless they say otherwise. A package
that imports the public index as `pub` (which `pc init` does) has MuJoCo as
`//pub/feature/simulate/mujoco:mujoco`. One that does not needs it as a
dependency (`sim-mujoco`, `https://github.com/partcad/partcad-sim-mujoco.git`,
whose simulation is then `sim-mujoco:mujoco`): adding one is `/pc:ops-deps-add`.
MuJoCo is installed into the plugin's sandbox on the first run, which is slow.

**The world** is `scene:`. Left out, it is `//builtin/scene:subject`: the object,
a floor, and the engine's own Earth gravity, which is what "stands up on its
own" means. A tilted floor, a tank of water, a shelf to reach are a scene of the
package's own that takes the object as a parameter. Write one only for a behaviour that
needs it. It is an entry of `scenes:`, written by hand, whose three parameters PartCAD
fills in:

```yaml
scenes:
  windy:
    type: assy
    path: windy.assy
    gravity: [0, 0, -9.81]                                   # m/s^2: the scene's to say
    medium:                                                  # what fills it, and which way that goes by
      material: //pub/std/manufacturing/material/fluid:air
      velocity: [-10, 0, 0]                                  # m/s; left out, it stands still
    parameters:
      subject: {type: string, default: ":chair"}
      subject_kind: {type: string, default: assembly}
      subject_offset: {type: string, default: "0 0 0 0 0 1 0"}   # `offset:`; without it that is ignored
```

```yaml
# windy.assy
{%- set o = param_subject_offset.split() %}
links:
  - {{ param_subject_kind }}: "{{ param_subject }}"
    name: chair                                              # what its body is called in the report
    location: [[{{ o[0] }}, {{ o[1] }}, {{ o[2] }}], [{{ o[3] }}, {{ o[4] }}, {{ o[5] }}], {{ o[6] }}]
```

**What grips the floor** is the engine's to say where nobody else does: MuJoCo's own floor has a friction of 1,
and MuJoCo takes the higher of the two in a contact, so on it nothing slides that has less. PartCAD's `sliding_margin`
takes the lower. Say so in the report wherever sliding matters.

**What the air or the water does to it** is the engine's own drag of a box, unless
`aero: {from: cfd/<scenario>}` says that a flow around the object is to be used: a
`domain: around` scenario (written by hand, as `/pc:cae-add` shows one) with a sweep of the sides it will meet
the stream from. The wind of the run is the `velocity` of its scene's `medium:`, and not the `speed` of that
scenario: with none stated, the air stands still. That is what a thing that lifts, tumbles or glides needs. The
scene has to have a `medium:`, the engine to read `aero`, and `body:` is named
where more than one body is free to move. **Sweep every side the body will turn to the
stream**: outside of it nothing is known, and the run stops with a finding that says how
far in. What keeps its nose to the stream takes a few degrees either way of `yaw`
and `pitch`; what tumbles takes `yaw: [0, 45, ... 315]` by `pitch: [-89, -45, 0, 45, 89]`,
40 points, which a screening does in seconds and a solver in hours. Do not answer the
finding with `aero_outside: hold`: that is for looking at a run, not for a verdict.
The flow has to be of the run's own medium, at one speed, with no `disk:` and, unless the
run has a `ground:`, `ground: none`.

**Where it starts** is `offset:`, the object's origin in that world:
`[[x, y, z], [axis x, axis y, axis z], angle]`, in mm and degrees. An object
drawn about its own centre is lifted by half its height to stand on the floor;
of a part, `pc --no-ansi info <object> 2>&1` prints the bounding box, and of an assembly
`before` in the report of §4 shows where it stands. One drawn standing on Z = 0 needs none.

**How long** is `params:` (`duration`, seconds of simulated time, 10 by
default; `samples`, readings at evenly spaced instants; `gravity`, m/s²;
`timestep`; `timeout`, wall-clock seconds). `gravity` is the scene's where there is one of the package's own. `-I`
on the command line takes only what `pc --no-ansi cae params multibody` lists.

## 4. Declare it, without a validation, and run it

Declare first with no `validation:`: such a simulation is run and reported, and
its report is what the validation will be written against.

```sh
pc --no-ansi qual add <object> stands --multibody \
  --desc "Stands upright with the block on it" \
  --set feature=holds-block \
  --set 'offset=[[0, 0, 10], [0, 0, 1], 0]' \
  --set 'params={duration: 2.0, samples: 10}' 2>&1
pc --no-ansi cae multibody -f stands <object> --json > run.json 2> run.log
```

Read `run.log` as well: what was ignored (an `offset` the scene does not take) or is not in the run (a flow with no
lift) is a warning there, and not in the JSON.

`pc qual add` options: `--multibody`, `--path PACKAGE:NAME` (the engine),
`--set KEY=VALUE` (repeated; each value read as YAML: `scene`, `offset`,
`params`, `aero`, `feature`, `validation`), `--desc`, `--replace`, `-P` the package,
`-a`/`-S` for an assembly or a scene. A name already declared is refused.
`--path` is not looked up when the entry is written, so a wrong one shows only
when it runs.

The `--json` report has, per scenario, `ok`, `error`, `validation` (each criterion
and the names of what it read), `snapshots`
(`before` and `after` PNGs), `video`, `before` and `after` (each
`time`, `bodies`, `joints`), and `result`, the whole of what the engine said: `samples` (when `params` asked for some),
`simulator`, `duration`, `gravity`, and, of an engine that says so, `warnings` naming what it could
not report. Each
body, named after the link that places it (a part simulated on its own is one
body, `subject`), has `pos` (mm, world frame), `quat` (`[w, x, y, z]`), `mass`,
`com`, `acc`, `angvel`, `angacc` and `loads`. Look at
the two snapshots too: a run whose numbers look right can still have started
with the object inside the floor.

## 5. Write the validation

One Python expression over `before`, `after` and `result`, true when the
behaviour happened -- or several, a list or a map of names to them, each a
criterion with a verdict of its own: a claim per body says which body broke it,
where `all(... for b in after["bodies"])` blames every one. A limit that depends
on the design is written over the object's `parameters:` in `%...%`
(`< %width / 4%`; a remainder is `a %% b`), and the object's own `mass`,
`weight`, `center_of_mass` and `bounds` can be read too. Only the builtins over numbers and collections (`abs`,
`all`, `any`, `min`, `max`, `sum`, `len`, `zip`, `sorted`, `round`, `range`, `map`,
`filter`...), no imports; `x ** 0.5` is a square root. Walk every body, so that
it still holds when a link is renamed. From `examples/feature_simulate`, nothing
moved 5 mm:

```yaml
validation: |
  max(
      sum((a - b) ** 2 for a, b in zip(after["bodies"][name]["pos"], before["bodies"][name]["pos"])) ** 0.5
      for name in before["bodies"]
  ) < 5.0
```

Nothing tipped more than about 25 degrees (the body's Z axis still points up):

```
all(1 - 2 * (after["bodies"][n]["quat"][1] ** 2 + after["bodies"][n]["quat"][2] ** 2) > 0.9 for n in before["bodies"])
```

Pick the threshold from the run in §4 and from what failure would look like: a
block that tips over ends up 90 degrees off, so 0.9 is far from both. Then write
it with `--replace`, which replaces the **whole** entry, so pass every key again:

```sh
pc --no-ansi qual add <object> stands --multibody --replace \
  --desc "Stands upright with the block on it" \
  --set feature=holds-block --set 'offset=[[0, 0, 10], [0, 0, 1], 0]' \
  --set 'params={duration: 2.0, samples: 10}' \
  --set 'validation=all(1 - 2 * (after["bodies"][n]["quat"][1] ** 2 + after["bodies"][n]["quat"][2] ** 2) > 0.9 for n in before["bodies"])' 2>&1
```

Then read the entry in `partcad.yaml`: `--set` parses the value as YAML, so an
expression with `: ` in it, or one starting with `[` or `{`, can be written as
something other than text. If it was, write that one key by hand as a `|`
block, as above. There is no `pc qual remove`: removing a simulation is an edit
of `partcad.yaml`, made only on the user's word.

## 6. Run it and check it

```sh
mkdir -p ./sim-out
pc --no-ansi cae multibody -f stands <object> 2>&1
pc --no-ansi cae render --multibody -f stands -t webm -O ./sim-out <object> 2>&1
pc --no-ansi qual test -f multibody <object> 2>&1     # the same runs, as the check 'pc qual test' makes
```

`pc --no-ansi cae export --multibody -f stands -t yaml --at after -O ./sim-out <object>`
writes the state it ended in (`--at before`, the one it began in; `-t json`), without judging the run, and `-t <type>` what the plugin keeps of it (the model as
simulated), byte for byte; a type it does not keep is refused with the ones it does.
`pc --no-ansi cae render --multibody -f stands -t png -O ./sim-out <object>` draws the run on one sheet -
its description, the picture before and after, and whether the validation held - which is the
thing to look at before believing a verdict; `--at after` is the one picture, and
`-t mp4 --from 1 --to 3` two seconds of the recording. Neither simulates again. `-i //pub/feature/simulate/gazebo:gazebo` runs
it in another engine for comparison. Results are cached;
`pc --no-ansi --cache-bypass cae multibody ...` runs again. A run that could not be made (no engine, no container
runtime) is not evidence either way: say so.

Before calling it done, say how far the result is from the threshold, and why
the opposite behaviour would fail it. A validation that passes whatever happens
proves nothing. Where the user asked what the object does and it does the opposite of what the
validation says, the check fails, and is right to: ask whether it is to stay in the package, since
`pc qual test` fails with it.

Through PartCAD's MCP server (`pc mcp`) these are the `cae`, `cae_export` and `cae_render`
tools with the analysis `multibody`, and what a run can be written as is
`output.formats` with `subject: cae` and `analyses: [multibody]` (through `execute`) - a trajectory (`csv`) and a
3D video (`glb`) only for a plugin that hands over its poses (`feed: poses`).

## 7. Show it in the IDE

Where §2 found one:

```sh
pc --no-ansi ide view --analysis-multibody --scenario stands <object> 2>&1        # the run, played
pc --no-ansi ide view --qualification-multibody --scenario stands <object> 2>&1   # judged
```

The first plays the run, with the states before and after it. The second lists the
criteria with a tick or a cross each and colours what they read - the values of
the `after` state, and the bodies in 3D: a criterion that holds and colours
nothing you expected does not say what you meant.
The feature's row on the Requirements tab now carries a banner for it.

## 8. Report

The declaration as written; the feature it stands for; what the run measured
against the threshold; the verdict; the paths of the snapshots, the states and
the video; and anything that makes the run weaker evidence (a default friction
nobody chose, a scene simplified for the purpose).
