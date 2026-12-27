---
name: cae-fea-from-sim
description: Turn what a simulation of an assembly, or a flow around it, measured into a stress analysis of one part in it - run a simulation the assembly declares (`multibody:`) and read the forces and moments on the body the part is welded into at the end, or solve a flow (`cfd:`) and read what the wind or the water pushes each member with; work out which of them load the part and where, and add the part a named FEA scenario (an entry of its `fea:`, beside any it has) that applies them as forces with directions in its own frame, then run it with `pc cae fea -f` and, in an IDE, show the result in the Digital Thread. Use for /pc:cae-fea-from-sim, or when the user asks how a simulated motion or the wind stresses a part, wants an FEA "under the loads from the simulation", or asks whether a gear, a shaft or a bracket survives what a mechanism does to it, or a post, a mast or a spar the wind on it.
---

# pc:cae-fea-from-sim
Find out what a mechanism does to one of its parts, and analyse the part under
it. `$ARGUMENTS` names three things: the **assembly**, the **simulation** (the
name of an entry in its `multibody:`), and the **part** (a link path in the
assembly, such as `lower/knee-worm-gear/gear`, or a part name such as
`motion/worm_gear_28t` when only one placement of it is in the assembly). Ask
for whichever is missing; `pc --no-ansi info -a <assembly>` prints the
assembly's `multibody:` scenarios, and the result of a run lists its parts.

What you produce is a new **FEA scenario** -- one named entry of the part's
`fea:` section, which is a map of scenarios the way `multibody:` is a map of
simulations -- whose every number came out of the simulation, a run of that
scenario with its result, and a short account of how each load got from the
simulation to the part. You add a scenario; you never replace the section. A
part may already be analysed under other loads -- by hand, or from another
simulation or another moment of this one -- and those scenarios are somebody's
questions too.

A rigid-body simulation knows what acts on each **body**, and a body is often
several parts welded together. What passes between two parts of one body is
the body's own business: no simulation reports it. So reading the loads is
arithmetic, which the helper beside this file does for you, and turning them
into the part's loads is engineering, which you do and explain. Never present
the second as if it were the first.

**From a flow instead.** Where the name given is an entry of the assembly's `cfd:`
with `domain: around`, the loads are the stream's. Do §1 and §2 as "From a flow"
at the end says, then go on from §3: the engineering, the scenario and the report
are the same.

Pass `--no-ansi` on every run (it is global and goes before the subcommand). Make
sure PartCAD is available as `/pc:sys-init` describes.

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

A `feature:` on a scenario (§4) names a requirement the analysis is evidence
for, and changes none. Never add, change or remove a feature so that a scenario
has something to name, and never relax a requirement because the analysis says
the part does not meet it: that is the finding to report (§7).

## 1. Run the simulation

```sh
mkdir -p /tmp/pc-sim-fea
pc --no-ansi cae multibody -a <assembly> -f <simulation> --json > /tmp/pc-sim-fea/sim.json 2> /tmp/pc-sim-fea/sim.log
```

`--json` prints the whole result on standard output and the log goes to
standard error, so keep them apart. Check, in this order:

- the run happened (`"error": null`); a run that did not is reported with what
  it said, and there is nothing to analyse;
- the result has `parts` -- which body each part is in -- and the bodies have
  `loads`. A plugin that reports neither is older than loads, or was run with
  `params: {loads: false}`: say so, and stop. MuJoCo reports every load;
  Gazebo reports what each joint passes and each body's weight, and names in
  `warnings` what it does not (a weld to the world, contacts, accelerations);
- what `warnings` says. A load an engine could not report is named there, and
  an analysis that leaves it out has to say so.

The loads this skill uses are the **`after`** reading -- the state the run ended
in. If the user asks about the worst moment rather than the end, run with
`params: {samples: N}` and pick the sample with the largest load on the part's
body; say which instant you used.

## 2. Read the loads in the part's frame

```sh
python <this skill's directory>/part_loads.py loads /tmp/pc-sim-fea/sim.json <part>
```

It finds the part's body and where the part sits in it, and prints every load on
that body with `at` (mm), `force` (N) and `torque` (N·m about `at`) in the
**part's own frame** -- the frame its ports, and so an FEA scenario, are
written in -- beside:

- `apparent_gravity`: the scene's gravity less the acceleration of the part's
  origin, `g - a`, in m/s² and the part's frame -- on a body that turns, its
  centre of mass's and what the turning adds that far from it. That is the
  scenario's `gravity:` below: the part's own weight, and what its acceleration
  flings it by;
- `total`: the loads added up. For a body every load of which was reported it is
  the body's mass times its acceleration; on Gazebo it need not be;
- `scenario`: the name the FEA scenario of these loads goes under (section 4) --
  the simulation's, and the reading's for any reading but `after`.

`point` puts a point (or with `--direction` a direction) of another part's frame
into this part's -- which is how you find where a mating part touches it:

```sh
python <this skill's directory>/part_loads.py point /tmp/pc-sim-fea/sim.json <other part> <part> X Y Z
```

Read each load: what it is (`kind`), what it comes from (`from`), and for a
joint its name (`joint`). Find the connection that made each joint in the ASSY
file -- its `joint:` or `<child link>-<target link>` -- and note which
interfaces of which parts it joins. `pc --no-ansi info <part>` lists the
part's interfaces, instances and ports, with each port's location in its frame.

## 3. Work out what loads the part

Every condition of an FEA scenario lands on a port of an interface the part
implements, so each load has to end at one. Three cases:

**The part is the whole body.** Every load on the body acts on the part. A joint's
load lands on the interface the connection used on this part; a contact lands on
the port nearest its `at`. Its gravity is `apparent_gravity`.

**A load acts at one of the part's own ports.** A joint whose connection is at
an interface of this part (its `at` is at one of the part's ports) passes its
force there: that is a `load:` on that port.

**The load reaches the part through what it does.** The part is welded into a
larger body, and a load on the body passes through it on its way somewhere:
a gear carries the torque of the shaft it is keyed to, a lever carries the force
at its tip, a bracket carries what hangs from it. Work it out by statics, and
write down how:

- Find the **path**: where the load enters the part and where it leaves. The
  ASSY says what the part is connected to; the loads say what is pushed where.
  Loads that bypass the part (a shaft's bending carried by its bearings, not by
  the gear on it) are not its loads.
- **Hold the part where its load leaves to the rest of its body** -- the bolts
  of a hub, the bore it is pressed on: those interfaces are its `fix:`, and the
  analysis finds their reactions. Fixing one side and loading the other is how a
  stress analysis is posed; the loads need not balance, the fixed side does.
- **Load it where the load enters**, as the force that does the job there. A
  gear transmitting a torque `T` about its axis carries, at the tooth in mesh,
  a tangential force `T / r` (`r` the pitch radius, in metres) along the pitch
  circle, and a separating force `T / r · tan α` (`α` the pressure angle, 20°
  unless the part says otherwise) toward its axis; a worm wheel's axial force is
  the worm's tangential one, `T / r · tan λ` for a lead angle `λ`, and is small --
  say whether you included it. Which tooth is in mesh is the one nearest the
  mating part: put the mating part's teeth (or its axis) into this part's frame
  with `point`, and take the nearest tooth port (`pc info` lists them). A torque
  the gear's own frame gives as `torque` about its axis is the `T` -- check the
  axis against the part's geometry, and the sign: the force has to turn the gear
  *against* the torque the rest of the body applies, which is what holds it.
- A moment that lands on one port has no spelling in a scenario (a `load:` is
  a force). Load two ports a known distance apart with the couple, or move the
  `fix:` there and load the rest.

Every load becomes a **force with a direction**, `[x N, y N, z N]` in the part's
frame, and the scenario's `gravity:` is `apparent_gravity`. Leave out a load of
nought; round to three or four significant figures.

## 4. Add the FEA scenario

On the part itself if the package being worked in declares it. A part from a
dependency -- a bought gear, a vendor's bracket -- is analysed through a
reference to it in the package that declares the assembly: the loads are a fact
about this product, not about the part. Name it after the part and the product,
and keep the source's geometry and ports. If such a reference already exists
from an earlier run, add to it rather than making another.

**Name the scenario after where its loads came from** -- the `scenario` that
`part_loads.py loads` printed: the simulation's name for its `after` reading
(`dropped`), and with the reading for any other (`dropped-t0.02` for a sample at
0.020 s). Use another only when the user asks for one (`dropped-worst` for the
worst moment, say). Engine-specific runs of one claim get the simulation's own
name too (`dropped_in_gazebo`). Then:

- **Read the part's `fea:` first** (`pc --no-ansi info <part>` prints its
  configuration, or read `partcad.yaml`). Every scenario already there stays
  exactly as it is.
- If a scenario **of that name is already there**, it is the one an earlier run
  of this skill wrote from the same reading: show the user the old loads beside
  the new and ask before replacing it, rather than overwriting a scenario
  somebody may have edited since.
- If the section is still in the old **unnamed form** -- `fea:` holding `fix:`
  and `load:` itself rather than names -- move what it holds under a name first
  (`default`, which is what PartCAD already calls it, or a better one if its
  comments say where it came from), then add yours beside it. Say that you did.
- If the simulation names the requirement it demonstrates (`feature:` on the
  `multibody:` scenario), give the scenario the same `feature:`: the analysis is
  evidence for the same claim, and the IDE's Requirements tab lists it there.

```yaml
parts:
  knee-gear:
    type: alias
    source: //pub/robotics/parts/gobilda:motion/worm_gear_28t
    desc: The knee's worm gear, as the arm loads it
    fea:
      # Any scenario already here stays; this one is added beside it.
      dropped:
        desc: At rest at the end of 'dropped', held by the worm at tooth 13
        # Who reads a direction and a gravity: an implementation whose 'reads:'
        # lists 'force' and 'gravity'. CalculiX, Elmer, Code_Aster and MOOSE do.
        implementation: //pub/feature/cae/calculix:fea
        # Where its load leaves: bolted to the hub by its four threaded holes.
        fix:
          //pub/robotics/parts/gobilda:4xM4-16mm-pattern-threaded-thru-4mm: [outer]
        load:
          # Where it enters: the knee's -2.59 N*m about the gear's axis, held by the
          # worm at tooth 13 (pitch radius 17.75 mm): 145.9 N along the pitch circle
          # and 53.1 N toward the axis (20 deg pressure angle).
          "//pub/robotics/parts/gobilda:gear-28t;module=1.25,shift=0.2":
            "13-tooth": [0 N, -2.7 N, -155.2 N]
        # g - a in the gear's frame: its own weight, standing on its edge.
        gravity: [0, -8.962, -3.990]
```

The keys of a scenario besides the conditions: `desc:` (say which simulation,
which reading, which engine), `feature:`, `implementation:`, and `params:` --
the implementation's parameters for this scenario alone, such as a finer
`mesh_size` where the load is concentrated. A scenario cannot be named after any
of those keys or after a condition (`fix`, `load`, `gravity`).

- A name under an interface is an instance of it, or one of its **ports** -- the
  way one tooth of a gear, whose teeth are the ports of one instance, is named.
  `pc info <part>` lists both.
- `implementation:` has to name one that **reads** what the scenario states: a
  direction (`force`) and a `gravity`. PartCAD refuses an analysis to one that
  does not, saying so, rather than letting it pull every load straight down.
- The material: a part whose `material` names a catalogued one is analysed as
  that material without anything written here -- `pc info <part>` lists what it
  is handed under `Material` (`Youngs modulus`, `Yield strength`, ...), and
  `pc info -m <material>` the material's own values, before any part names it.
  Otherwise an alias
  may carry its own `analysis: fea:` -- `youngs_modulus`, `poissons_ratio`,
  `yield_strength` (Pa), `density` (kg/m³) -- for what the part is made of, when
  the implementation's defaults (steel) are not it. That is the implementation's
  configuration for every scenario of the part, not part of yours: add it only
  if it is missing, and say where the numbers come from.
- Comments say, for every condition, which load of which simulation it came
  from, at what time, and the arithmetic. A reader has to be able to redo it.

## 5. Run the analysis

Run your scenario by name -- `-f` -- so that the part's other scenarios are not
re-run for this question:

```sh
pc --no-ansi cae fea -f <scenario> :<part> 2>&1
```

The log carries the peak stress and displacement the implementation measured,
and the **findings** -- what it wants acted on (an empty list is a pass, for a
scenario that states no `validation:`; one that states the user's limit as
`validation: peak_von_mises <= 120` is judged by that instead, as `/pc:cae-add`
describes -- and only when the user gave you the limit). Read the
warnings too: a condition that reached no material did nothing, and an analysis
with a condition doing nothing is answering another question. A port whose
sketch "lies on no surface" (a gear's tooth, whose sketch is its cross-section
at the pitch circle; a hole's outline over the hole) is applied to the surface
within `port_radius` of the port instead, and PartCAD says so and how much
area that was: check it is the surface you meant. CalculiX applies every
condition to the mesh nodes near its port either way, and names a port it found
no node near. Any implementation whose `reads:` lists `force` and `gravity`
will do -- CalculiX, Elmer, Code_Aster, MOOSE; on the same part they should
agree to within what their meshes differ by. The model is written
beside the package as `<part>.fea.<scenario>.glb`. `pc qual test -f fea :<part>` runs
every scenario of the part as a check, yours included.

A picture of the result, to look at or to hand on, is
`pc --no-ansi cae render --fea -f <scenario> -t png -O ./out :<part>`: the result
coloured by PartCAD, drawn unlit (a pixel is the colour of the value there), with a
legend that says whether the test failed and - from the result's own numbers -
whether the material held or failed (`Material held: <material> - von Mises stress
peaks at 120 MPa, under its yield strength over a safety factor of 1.5 of 167 MPa
(28% to spare)`), and a colour bar with its numbers, its unit and the limit marked.
It is drawn from the run's record and solves nothing again; `--view front` or
`--size 800x600` draw another picture of the same run, `--range allowable` colours
it up to what the part is held to, `--field displacement --deformation 50` shows how
it moves, and `pc --no-ansi cae export --fea -f <scenario> -t vtu :<part>` hands every
field to ParaView. A solver package from before results hands over a coloured model
only: its picture has a bar with no numbers, and those options are said to be unused.

If the daemon was already running when you edited an ASSY file, `pc daemon stop`
first: it rereads a changed `partcad.yaml` on its own, and an ASSY file it does
not.

## 6. Show it, where there is somewhere to show it

In an IDE -- `TERM_PROGRAM` is `vscode` (Visual Studio Code, VSCodium, the
PartCAD IDE), or `pc --no-ansi ide state` answers rather than saying no IDE is
running -- open the result in the Digital Thread, on its FEA tab, with your
scenario selected in the tab's list:

```sh
pc --no-ansi ide view --analysis-fea-static --scenario <scenario> :<part>
```

Opening the tab runs the selected scenario, as clicking it does, and shows the
stresses with the findings under them. Elsewhere, say where the model file is.

## 7. Report

- The simulation and the instant (`after`, at `t` s), and the engine.
- Every load on the part's body, and what became of it: a condition on which
  port, or why it does not load the part.
- The scenario you added -- its name, the part and the file -- and any scenario
  you moved, renamed or (with the user's word) replaced.
- What the analysis measured (peak stress against the allowable, displacement)
  and its findings, and what was left out: an axial force, a contact the engine
  did not report, a moment that was not spelled.

## From a flow (instead of §1 and §2)

A flow around an assembly says what pushes each of its **members** - the links of
its own ASSY file - and nothing of what passes between them, or of any weight.

```sh
mkdir -p /tmp/pc-sim-fea
pc --no-ansi cae cfd -a -f <scenario> --json --whole <assembly> > /tmp/pc-sim-fea/flow.json 2> /tmp/pc-sim-fea/flow.log
python <this skill's directory>/part_loads.py flow /tmp/pc-sim-fea/flow.json <member> [<member>...] \
  [--at yaw=45] [--frame <member>] [--about X Y Z]
```

`--json` alone prints the findings; `--whole` is what has the numbers. Check that
the scenario ran, who answered it (`implementation`) and what its findings and
`quality` say. **A screening (`bluff`) has no lift in it and shares its drag out by
shadow**: fine for a first look at a post, and not for what holds a roof down. Ask
a solver (`-i`) for that, or say in the report that uplift is not in the numbers.

`flow` prints, for each point of a sweep, the `force` (N) on the named members taken
together, their `moment` (N·m) about `--about` (mm; the frame's origin if not
said), and `through`, where the force's line passes nearest to it - all in the frame
of the first member named, or of `--frame`. `largest` is the point with the largest
force. That is not always the worst one for the part: with several supports it is
the point that loads *this* one most, so work the split out for each point before
choosing, and say which you chose.

Then by statics (§3), as for a simulation:

- **What the part holds up is its load too.** A post bears the wind on itself and
  its share of the wind on the roof: name the roof as the member, the post as the
  frame, and the post's head as `--about`.
- **Share it between the supports.** A force through the middle of four like posts
  is a quarter each; a moment is a pair of forces, up on one side and down on the
  other, over the distance between them. Write the arithmetic down.
- **The weight is not in a flow.** Add what the part carries of the weight above
  it, or leave it out where that is the worse case (uplift), and say which. The
  part's own weight is the scenario's `gravity:`, and CalculiX takes 9.81 m/s² along the part's
  -Z where none is stated: state it when the part does not stand as it is drawn, or
  `params: {self_weight: false}` to leave it out.
- A flow is steady: a gust, and what sheds from a bluff body, are not in it.

**Where the arithmetic is one line, leave it to PartCAD**: a load may name the
scenario it comes from instead of its number, and is worked out again whenever
that one's answer changes:

```yaml
load:
  post-head:
    from: cfd/storm                                  # <analysis>/<scenario>
    of: ":carport"                                   # whose; this object if left out
    at: yaw=45                                       # a point of a sweep has to be named
    take: '[f / 4 for f in bodies["roof"]["force"]]' # what a validation: there reads, in N
    in: post-high-left                               # the member whose frame it is wanted in
```

Write it so where the sharing is that simple, and still say in the comments why it
is shared that way. Write numbers where it is not - moments, statics over several
members - since a reader has to be able to redo them. `in:` is needed for a force with a
direction of an assembly, and names one of the assembly's own members, not a member of
one. A part that is inside such a member, and turned in it, has no frame here: with `in:` naming the
member around it the load is off by that turn, so write numbers where it is more than a few degrees. What a
load came to is in the log of the FEA's run and under `made_of` of its `--json --whole`: read it there. A finding that
the load "had not settled" is the flow's to mend, not the FEA's: solve that one for longer or on a finer mesh. A `multibody` run is read the same way (`from: multibody/dropped`, over `after`) for
a **number** only: its bodies move, so PartCAD refuses three of them, `in:` or not. Use
`part_loads.py` for a load with a direction.

The scenario's name is the `scenario` that `flow` printed: the flow's, and the
point's (`storm-yaw45`). Its comments say which flow, which point, which
implementation and on how many cells.
