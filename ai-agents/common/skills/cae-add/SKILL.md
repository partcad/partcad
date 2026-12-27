---
name: cae-add
description: Add an engineering-analysis scenario to a PartCAD part - static stress (FEA), natural frequencies (dynamic), heat (thermal) or flow (CFD) - from conditions the user states (what holds it, what loads it and how much, the material, the limit it must stay under), as a named entry of the part's `fea:`, `dynamic:`, `thermal:` or `cfd:` beside any already there; run it with `pc cae`, read the result against its limits, and show it in the IDE's Analysis tab. Use for /pc:cae-add or when the user asks to add an FEA, a stress check, a load case, a modal or vibration check, a thermal or heat check, or a flow analysis to a part ("check it holds 5 kg at the tip", "make sure it stays under 85 C"), or how far a 3D print of it warps (`pc cae warpage`). When a part's loads come from a simulation, or from the wind on the assembly it is in, use /pc:cae-fea-from-sim; when the question is how the whole object behaves (what it does when it is let go, whether it reaches) use /pc:cae-multibody-add.
---

# pc:cae-add
Add one analysis scenario to a part - or a flow (`cfd:`) to an assembly - run it, and say what it found.
`$ARGUMENTS` names the part and the question.

A scenario is a set of boundary conditions -- what is held, what is pushed,
heated or driven -- and the answer is only as good as they are. How a part is
really held and loaded is an engineering judgement, and a plausible-looking guess
at it produces a plausible-looking number that is wrong. So this skill **never
guesses a condition**: every one comes from the user, or from a measurement
(`/pc:cae-fea-from-sim`), and the skill's job is to write it down exactly, run
it, and read the result honestly.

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

1. **Which part?** `pc --no-ansi info <part> 2>&1`. A structural or a thermal
   analysis belongs to a part, never to an assembly: state it on the part that
   bears the load. A flow (`cfd`) may be an assembly's too, and `/pc:cae-fea-from-sim` turns what it pushes a member with into that part's own analysis.
   A part from a dependency (a bought bracket) is analysed through an alias of
   it in this package (`type: alias`, `source: <path>`), since the loads are a
   fact about this product, not about the part.
2. **Which analysis?**

   | The question | Analysis | `pc cae` |
   | --- | --- | --- |
   | Does it break or bend too far under a load? | static stress | `fea` |
   | At what frequencies does it ring, held so? | modal | `dynamic` |
   | How hot does it get? | heat conduction | `thermal` |
   | How does a fluid flow through it? (the part *is* the fluid volume, unless the scenario says `domain: inside` or `around`; an assembly always says which) | flow | `cfd` |
   | How does a fluid flow around it? (`domain: around`, in a world named with `scene:`, such as `//builtin/scene:ground-air`, or `medium:`; see "Who answers a flow around" below) | flow | `cfd` |
   | How far does its 3D print warp? (`manufacturing: fff:`) | warpage | `warpage`: no scenario, go to §9 |

3. **Where do the loads come from?** From a simulation the package already
   declares: stop and use `/pc:cae-fea-from-sim`, which measures them. From a
   description ("strong enough for a shelf"): ask for the conditions (§3). If the
   question is what the whole object *does* - tips over when it is let go, reaches
   something - it is a simulation check: `/pc:cae-multibody-add`. Whether a steady
   wind or current would tip it, slide it or lift it is a flow's margins, and is
   for this skill (`cfd`, "Who answers a flow around" below).

## 2. Make sure PartCAD is available

Resolve a command as `/pc:sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc:sys-setup executable` first. Pass `--no-ansi` and read both streams
(`2>&1`). Ask once whether an IDE is watching: `TERM_PROGRAM` is `vscode`, or
`pc --no-ansi ide state > /dev/null` answers rather than saying that no PartCAD
IDE is running.

## 3. Get the conditions, and what they hang on

`pc --no-ansi info <part> 2>&1` lists, under **Ports**, every interface the part
implements, its instances and their ports, and under **Material** what it is
analysed as (`Youngs modulus`, `Yield strength`, `Thermal conductivity`).

Ask the user for each of these, in their terms, and write down their answer:

- **Held**: which interface, instance or port is fixed (`fea`, `dynamic`, a wall
  in `cfd`), or held at a temperature (`thermal`).
- **Loaded**: where, how much and which way. A force (`30 N`, `0.5 kN`), a mass
  (`2 kg`, or a bare number, read as kg) pulling straight down, or three values,
  a force with a direction in the part's own frame (`[0 N, 0 N, -77 N]`). Heat in
  watts (`1 W`), a film coefficient in W/(m²·K) for convection, temperatures in
  °C (`20 C`, `300 K` and `100 F` are converted).
- **Gravity** (`fea` only): `gravity: [x, y, z]` in m/s² in the part's frame, when
  it does not stand the way it is drawn.
- **The limit**: what makes the answer a failure (§5).

If a place it is held or loaded is not a port yet, add one first with
`/pc:des-interfaces-add`; a condition names an interface, or an instance or port
under one, never a face. If the material is missing or wrong, say so: a part with
none is analysed with the implementation's default, which is steel.

For a flow **around** an object there is no port to name. Ask instead:

- **The world**: what it is in and what it stands on, as a scene (`scene:`), or a
  fluid alone (`medium:`). There is no default for either.
- **The stream**: how fast, and from which sides. A wind that can come from
  anywhere is a sweep of `yaw`, not the one angle that looks worst. A design wind
  speed is the user's to give: which one holds depends on where the thing stands,
  what it is and which code applies, so ask, and do not quote a code from memory.
- **The ground**: `fixed` under what stands on it, `moving` under what drives along
  it, `none` in free air or deep water.
- **What the numbers are made with**, when they are to be compared with somebody
  else's: the area and the length *that source* used (`reference:`). A coefficient
  over another area is another number.

Show the user the scenario before writing it. Do not fill in a condition they
did not give.

## 4. Write the scenario

Into the part's declaration in `partcad.yaml`, by hand: there is no command that
adds one. Read the section first; every scenario already there stays exactly as
it is. A scenario of the same name is replaced only on the user's word. An old
unnamed section (`fea:` holding `fix:` itself) is read as a scenario `default`:
move it under that name before adding yours, and say so.

From `examples/feature_cae/partcad.yaml`, one of each:

```yaml
parts:
  cantilever:
    implements:
      beam-root: [[-50, 0, 0], [0, 0, 1], 0]
      beam-tip: [[50, 0, 0], [0, 0, 1], 0]
    fea:
      tip-load:
        desc: Clamped at the root and pulled down by 100 N at the tip
        implementation: //pub/feature/cae/calculix:fea
        fix:
          - beam-root
        load:
          beam-tip: 100 N
    dynamic:
      clamped:
        desc: Clamped at the root and left to ring
        implementation: //pub/feature/cae/elmer:dynamic
        fix:
          - beam-root
    thermal:
      tip-heated:
        desc: Held at 20 C at the root and heated by 1 W at the tip
        implementation: //pub/feature/cae/elmer:thermal
        temperature:
          beam-root: 20 C
        heat:
          beam-tip: 1 W
  pipe:
    cfd:
      poiseuille:
        desc: Driven by 5 mN at the inlet and leaving at the outlet
        implementation: //pub/feature/cae/openfoam:cfd
        load:
          pipe-inlet: 0.005 N
        outlet:
          - pipe-outlet
```

A load that another scenario works out - a post's share of the wind on a roof - may
name it instead of its number, `beam-tip: {from: cfd/storm, of: ":carport", at:
yaw=45, take: 'drag / 4'}`, and is worked out again when that answer changes;
`/pc:cae-fea-from-sim` says when to. Never do so to avoid asking for a load nobody
has stated.

And one of a flow around an object:

```yaml
assemblies:
  chair:
    cfd:
      gale:
        desc: A fresh gale, from five sides
        domain: around
        scene: //builtin/scene:ground-air
        stream:
          speed: 20 m/s                    # km/h, mph and kn too
          yaw: [0, 45, 90, 135, 180]       # degrees about up: a sweep, a run each
        ground: fixed
        reference: {area: frontal}         # the default: its shadow; or an area, 0.3 m^2
        validation:
          stands: min(tipping_margin) >= 1.5
          stays: min(sliding_margin) >= 1.5
```

Under a sweep every measurement is a list, a value per point, and the criteria are
held to all of them: `min(...)`, `max(...)`. The margins need the object's mass (a
material on every part of it), and sliding the `mu` of both its material and the
ground's, which `//builtin/scene` states for none of its floors: one PartCAD
cannot work out is not there, and the log says why. Ask for a floor's friction, with
its source; never make one up. A criterion that reads what is not known says why
("which is not known: the ground of its scene states no friction"): that is the
finding to report, not a reason to drop the criterion.

**A world of the package's own** is a scene, and is where a floor's material goes, whose
`mu` is its friction:

```yaml
materials:
  concrete: {formal: Concrete, density: 2300, mu: 1.0}      # and where the number came from
scenes:
  patio:
    type: assy
    path: patio.assy
    gravity: [0, 0, -9.81]                                   # m/s^2
    medium: //pub/std/manufacturing/material/fluid:air
    ground: {height: 0, material: ":concrete"}
    parameters:                                              # the scenario fills these in
      subject: {type: string, default: ":chair"}
      subject_kind: {type: string, default: assembly}
```

with `patio.assy` placing whatever it is asked about where it is drawn:

```yaml
links:
  - {{ param_subject_kind }}: "{{ param_subject }}"
    location: [[0, 0, 0], [0, 0, 1], 0]
```

PartCAD takes the lower of the two materials' `mu`, the ground's and that of what stands on it.

**Who answers a flow around.** `bluff` of PartCAD's screening package
(`incubator/partcad-cae-screening` in PartCAD's repository) takes a flat plate's
coefficient over the object's shadow, in seconds: no lift, no shape, and no safe side
- it is over for a cube, under for a chair, and three times too hopeful of a
roof, which is lifted: have the flow solved for what lies along the wind. OpenFOAM's `cfd` solves the flow, in
minutes or hours - write `timeout: <seconds>` beside its `stream:`, so that
`pc qual test --fast-only` leaves it to whoever asks for it, and generously: a solve
that takes longer is stopped and lost, and one run is given longer with
`PC_DAEMON_IDLE_TIMEOUT=0` - and its answer moves with `mesh_size`: run it on two meshes before
believing a number, and report both. The public index has neither yet, so a
scenario names one the package depends on itself. Screen first, solve what the
verdict turns on, and say which of the two each number came from.

Keys of every scenario: `desc:` (the conditions in words, and where they came
from), `feature:` (the requirement it is evidence for: a name or a list, declared
by `/pc:req-add`; where that feature states `conditions:`, ask the scenario under
them, and `pc --no-ansi req test` says whether it ensures the feature), `implementation:` (who runs it; left out, the
configuration's `caeFeaImplementation`, `caeDynamicImplementation`,
`caeThermalImplementation` or `caeCfdImplementation` decides, which
`pc --no-ansi config 2>&1` prints as `cae_fea_implementation` and so on),
`params:` (§5), and `remesh:` (the part remade by a remesh plugin before it is
meshed: `//pub/feature/remesh/quadwild-bimdf:quadmesh;quadSize=2`, or
`{plugin: ..., with: {quadSize: 2}}`; `pc cae <analysis> --remesh`/`--no-remesh`
override it for a run). Conditions: `fea` takes `fix`, `load`, `gravity`; `dynamic`
`fix`; `thermal` `temperature`, `heat`, `convection` (every other surface is
insulated); `cfd` `load`, `outlet`, `fix` (every unnamed surface is a wall), or with
`domain: around` `scene`, `medium`, `offset`, `stream`, `ground`, `reference`, `disk`. A
name under an interface is an instance or a port: `load: {rail: {left: 30 N}}`.
A scenario cannot be named after any of these keys. A directed force or a
`gravity:` needs an implementation that reads them; CalculiX, Elmer, Code_Aster
and MOOSE do, and PartCAD refuses the rest rather than pull every load straight
down.

## 5. Set the limits

Set the limits from the user's requirement, not from the result, and put them
on the scenario as its `validation:`: a Python expression over what the
implementation measured, true when the part is what it has to be. A scenario
that states one is judged by it: the findings of the implementation's own
thresholds (printed with `[limit: <parameter>]`) are still reported, and do not
decide. Any other finding still fails it -- it says the numbers are not to be
trusted, such as a condition that reached no surface.

```yaml
    fea:
      hung-kilo:
        feature: carries-a-kilo     # the requirement it demonstrates, if there is one
        fix: [root]
        load:
          tip: 1 kg
        validation:
          strong-enough: peak_von_mises <= 40
          stiff-enough: peak_displacement <= %thickness / 10%
          load-landed: reaction >= 9.5
```

One expression, a list of them, or a map of names to them as here: each is a
criterion with a verdict of its own, and the scenario holds when all do. Name
them when there is more than one. A limit that depends on the design is written
over the part's own `parameters:` in `%...%`, not as the number it comes to today
(so a single `%` is not a remainder: `a %% b` is). A condition that depends on it
is said the same way: `disk: {rotor: "%thrust% N"}`, `load: {tip: "%payload% kg"}`
(quoted, and only where it is a quantity). Beside the measurements a
criterion may read the part's own `mass` (kg), `weight` (N), `center_of_mass`
(mm), `volume` (mm³) and `bounds` (mm).

The names, and the units they are in:

| Analysis | Names |
| --- | --- |
| `fea` | `peak_von_mises` (MPa), `peak_displacement` (mm), `reaction` (N, the total force the fixtures hold the part with -- a lower bound on it proves the load landed) |
| `dynamic` | `first_frequency` (Hz), `frequencies` (Hz, a list, lowest first: `min(frequencies) > 200`) |
| `thermal` | `peak_temperature`, `min_temperature` (°C) |
| `cfd` | `flow_rate` (m³/s), `peak_speed`, `mean_speed` (m/s), `pressure_drop` (Pa), `reynolds` |
| `cfd`, `domain: around` | `drag`, `lift`, `side` (N), `cd`, `cl`, `cs`, `cm`, `drag_area`, `frontal_area` (m²), `tipping_margin`, `sliding_margin`, `liftoff_margin` (over 1 it stays), `tipping_speed`, `sliding_speed`, `liftoff_speed` (m/s), `strouhal_frequency` (Hz), `peak_pressure`, `min_pressure` (Pa); of a sweep of `pitch`, `neutral_point` (mm) and `static_margin` |

`pc --no-ansi cae info <analysis> 2>&1` lists them, and any an implementation
measures under names of its own are read the same way.
The names and units are PartCAD's, so the expression means the same under `-i`.
A run that says the implementation **did not measure** a name it reads means
that implementation cannot work that number out, or predates measurements
altogether: CalculiX's `cfd` measures nothing (its numbers are not to be relied
on yet), and code_saturne has no `pressure_drop`. Choose another implementation
with `-i`, or fall back to its parameters (below), and say so in the report.

Without a `validation:`, a scenario passes when the implementation reports no
**finding**, and what counts as a finding is set by the implementation's
parameters. Three places, each overriding the one before: the package's
`analysis: <analysis>:`, the part's `analysis: <analysis>:`, and the scenario's `params:`.
`null` switches a check off.

```yaml
    analysis:
      fea:
        max_displacement: 2       # every fea scenario of this part
    fea:
      hung-kilo:
        params:
          max_displacement: 0.5   # this scenario alone
        fix: [root]
        load:
          tip: 1 kg
```

| Analysis | Limits (default) | Other parameters |
| --- | --- | --- |
| `fea` | `safety_factor` (1.5: stress over yield / 1.5 is a finding), `max_displacement` (1.0 mm) | `mesh_size`, `self_weight`, `youngs_modulus`, `yield_strength` (Pa), `density` |
| `dynamic` | `min_frequency` (Hz; unset) | `modes` (6) |
| `thermal` | `max_temperature` (°C; unset) | `ambient_temperature`, `conductivity` |
| `cfd` | `max_velocity` (50 m/s), `min_flow_rate` (m³/s; unset) | |

A `dynamic` or `thermal` scenario with no limit set finds nothing whatever it
measures: set one. No command lists an implementation's parameters; after a
first run they are commented in its own `partcad.yaml`, fetched under
`~/.partcad/git/` (`grep -lE '^(analysis|cae):' ~/.partcad/git/*/partcad.yaml`).

Two of CalculiX's are parts of the **largest dimension** of what is analysed, so a long
thin part needs both: `mesh_size` (0.05), whose cells have to be smaller than the
thinnest section - "gmsh produced no volume elements" is what a mesh too coarse for
the part says - and `port_radius` (0.05), how far round a port it holds or loads. On a
rod 320 mm long and 4 mm across the defaults are 16 mm each. Halve `mesh_size` until
the answer stops moving, and hold a beam to the formula for one.

## 6. Run it and read it

```sh
pc --no-ansi cae fea -f <scenario> :<part> 2>&1          # one scenario; dynamic, thermal, cfd the same
pc --no-ansi cae fea -f <scenario> :<part> --json 2>/dev/null   # the findings alone, as JSON
```

Options: `-f` one scenario by name (otherwise every one), `-i <package>:<type>`
another implementation for this run, `-O <dir>` where the model goes (it must
exist; otherwise beside the package, as `<part>.<analysis>.<scenario>.glb`),
`-P` the package, `-p name=value` the part's own `parameters:` (not the
implementation's). Exit status is 1 when a scenario fails -- its `validation:`
does not hold or it found something that is not a `[limit: ...]`, or, stating
none, it has any finding -- or did not run. The first
run fetches the implementation and builds its sandbox: minutes.

Read four things in the log:

- the measurement, logged (`INFO`) whether it passes or not:
  `Peak von Mises stress 5.95 MPa (15% of the allowable 40 MPa), peak displacement 1.04 mm`;
- the findings, or `... found nothing to report` -- or `... reported no finding - 1 warning from its
  record`, under a warning that the result's record says a limit is not held: the run passes, and that
  warning is still the one to read;
- with a `validation:`, whether each criterion holds, and every measurement
  it was judged on, each with its unit;
- every other warning: a condition that reached no surface did nothing, and the
  analysis then answered another question -- a validation does not catch that
  unless it bounds something the missing condition would have moved.

To look at the result rather than read it: `pc --no-ansi cae render --fea -f <scenario>
-t png -O ./out :<part>` draws it with its legend -- the verdict, the material held or
failed with its peak and limit, and a colour bar with numbers and the limit marked --
from the run's record, solving nothing again. `--field <name>`, `--range
auto|allowable|<low>:<high>`, `--deformation <factor>` and `--step <mode>` choose what
is coloured (`--dynamic -t webm --step 3` is the third mode swinging), and `pc cae
export -t vtu` writes every field for ParaView. Of a sweep each writes a file a point,
or the one `--point yaw=45` names.

`--json` prints a list, each finding with `severity`, `message`, `where` and
`scenario`; a `validation:` that does not hold is one of them, with `where:
validation`. The exit status is the verdict: without a validation `[]` is a
pass, and with one a finding carrying `limit` -- the implementation's own
threshold -- does not fail it. A
pass says nothing about conditions the scenario does not state. A failure is a finding about the design: report it, and change
neither the limit nor the conditions to make it pass unless the user asks.
`pc --no-ansi qual test -f <analysis> :<part> 2>&1` runs every scenario as a
check, which is what `/pc:qual-test` does.

Through PartCAD's MCP server (`pc mcp`), `pc cae render` and `pc cae export` are the
`cae_render` and `cae_export` tools, with the same options, and what a part's runs can be
written as is `output.formats` with `subject: cae` (through `execute`) - which lists a video
or a `vtu` only for a solver that hands over its values (`result: values`).

## 7. Show it in the IDE

Where an IDE is watching, open the tab with your scenario selected; opening it
runs the scenario, as clicking it does:

```sh
# or --analysis-fea-dynamic, -fea-thermal, -cfd-internal, -cfd-external
pc --no-ansi ide view --analysis-fea-static --scenario <scenario> :<part> 2>&1
```

Elsewhere, give the path of the model file.

## 8. Report

The scenario as written, with whose conditions they were; the limits and where
they are set -- its `validation:`, or the implementation's parameters; what it
measured against them; the findings, verbatim; and every warning that bears on
whether the answer means anything.

## 9. A print's warpage

`warpage` is asked of a part printed on a filament printer and takes no
conditions: what it is run under is how the part is made. So there is no scenario
to write, §3 to §5 do not apply, and the skill's job is to find out what is not
stated yet. The command that says so also runs the analysis once nothing is
missing, and that can take hours: tell the user, and get their agreement, before
the first run.

```sh
pc --no-ansi cae warpage :<printed part> 2>&1
```

It names every figure nobody stated, with where it goes. Ask the user for each:
they are facts about their printer, their filament and their design, and a guess
is an answer about another print.

- **The printer**, under the part's `manufacturing: fff:`: `layerHeight`,
  `lineWidth`, `feed`, `travel`, `nozzleTemperature`, `bedTemperature`,
  `chamberTemperature`, `releaseTemperature` (what the bed has cooled to when the
  print comes off), and `coolingCoefficient`, in W/(m²·K). `fan: 100%` is the
  other way to say the last, instead of it; PartCAD cannot work the coefficient
  out from it yet, and says so.
- **The material**: `youngsModulus`, `poissonsRatio`, `density`,
  `thermalConductivity`, `specificHeat`, `thermalExpansion`, `glassTransition`.
  From the filament's datasheet, with the source written beside each.
- **The design's tolerance**: the `tolerance:` of the part `source:` names. It is
  what the print is held to. Never loosen it to make the print pass.

Each face and edge is then listed with how far it comes out from the design and
the tolerance, the furthest first; the exit status is 1 when one is out or could
not be judged. `-I` tunes
the solver for a run (`pc --no-ansi cae params warpage`), and never the print.

To have `pc qual test` check it every time, give the part a `warpage:` section:
`warpage: {}`, or one with `feature:`, the requirement it is evidence for.
Nothing else about the print goes in it. The tab is **Analysis > Warpage**:
`pc --no-ansi ide view --analysis-warpage :<printed part>`. A picture of the
answer is `pc --no-ansi cae render --warpage -t png :<printed part>`;
`--deformation 20` draws the print bent 20 times as far. While the answer is
cached it solves nothing again. After a change to the part, its print settings or
its material it solves the print first, which can take hours.

The default solver, Dawn, needs a license key beyond a small print. It is the
user's: tell them to put it in `~/.partcad/config.yaml` as the error says, and do
not ask for it, write it in a package or put it on a command line.
