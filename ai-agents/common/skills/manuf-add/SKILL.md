---
name: manuf-add
description: Declare how a PartCAD part or sketch is made - its `manufacturing:` section with the method (additive, subtractive - or engraving and etching, which are subtractive - forming), the design or stock it is made from, and the machine with its settings (a printer's `fff:` layer height, walls, top and bottom layers, infill; a router's `cnc:` cutter and feeds; `laser:`, `drill:`, a saw's `cut:`, a mold's `mold:`), plus a package's `cam:` defaults - then write the machine's route with `pc design cam` (including `--materialize`), check it with `pc qual test` and show it in Design > CAM and Manufacturing > Build. Use for /pc:manuf-add or when the user asks how a part is made, to make a part 3D printable, machinable or laser-cut, to engrave or etch a mark, to set infill, walls, layers, cutter or feeds, or to produce G-code or a toolpath. For build or buy use /pc:manuf-bvb, for bought parts and quotes /pc:manuf-buy, for the material and colour /pc:des-cmf.
---

# pc:manuf-add
Say how a part is made, and produce what the machine follows. `$ARGUMENTS`
names the part (or sketch) and how it is to be made.

"How it is made" lives in three places, and each thing has exactly one of them:

| What | Where |
| --- | --- |
| The method, what it is made from, the machine and the job (cutter, feeds, layers, infill) | the part's own `manufacturing:` section |
| Defaults for every part of the package, and how the file is written (`units`, `precision`, `tolerance`, `comments`) | the package's `cam:` section |
| What it is made of, the filament or the sheet's material | the part's CMF `material` parameter: `/pc:des-cmf` |

An object has no `cam:` section of its own any more; `manufacturing:` takes no
`material:`. Two places to say one thing are two answers that disagree, which is
why PartCAD refuses both. Do not invent keys: every key below is in PartCAD's
documentation ("Making and buying", and "Routes" for `cam:`), and `pc lint`
refuses the rest.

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

## 1. Work out which case you are in

Find the package and the part: `pc --no-ansi list parts 2>&1`, then
`pc --no-ansi info <part> 2>&1`, which prints its declaration, any
`manufacturing:` it already has and, for a part that is made, its mass and
volume. Then match what the user said to a method and a machine:

| The user says | `method` | `source:` names | Machine subsection |
| --- | --- | --- | --- |
| printed, 3D printed, FDM | `additive` | the design (optional) | `fff:` |
| routed, milled, CNC | `subtractive` | the stock (required) | `cnc:`, or none |
| engraved, a groove along a drawing | `engraving` | the stock (required) | `cnc:`, or none; `depth:` is required, under `manufacturing:` or `cnc:` |
| etched, a mark 0.001 in deep | `etching` | the stock (required) | `cnc:`, or none |
| laser cut | `subtractive` | the stock | `laser:` |
| drilled | `subtractive` | the stock | `drill:` |
| sawn or cut to length | `subtractive` | the stock | `cut:` |
| molded, cast | `forming` | | `mold:` |
| bent sheet metal, a PCB | `sheet_metal`, `pcbBasic` | | see the documentation |
| bought | not this skill: `vendor:` and `sku:`, `/pc:manuf-buy` | | |

Then decide whether the part keeps its own geometry or *is* what the machine
makes:

- **Its own geometry.** A part with a `type:` that adds `manufacturing:`. A
  printed part that names no `source` is its own design.
- **What the machine makes.** A part with **no** `type:` that names its design
  (a print) or its stock and an `instructions:` drawing (a cut). `pc info` then
  shows `type: manufactured`, and the part weighs what the printer deposits or
  what the cutter leaves. The design says `manufacturable: false`, because only
  its prints are made. The tutorial "A printed stand under load" in PartCAD's
  documentation is the worked example.

Take the second form when the user cares what the printed part weighs or how
strong it is, or wants several prints of one design. Otherwise take the first.

## 2. Make sure PartCAD is available

Resolve a command as `/pc:sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc:sys-setup executable` first. Pass `--no-ansi` on every run and read both
streams (`2>&1`).

## 3. Write the declaration

A print, from the tutorial and the documentation:

```yaml
parts:
  stand:                      # the stand, printed
    parameters:
      tolerance: {type: float, default: 0.2}
    manufacturing:
      method: additive
      source: stand-design    # the design, which says manufacturable: false
      fff:
        toolAxis: -Z          # printed as modelled (the default)
        layerHeight: 0.2 mm
        walls: 2
        topLayers: 2
        bottomLayers: 2
        infill: 10%           # or 0.1; a bare number above 1 is refused
        infillPattern: grid
```

`fff:` also takes `nozzle`, `filament`, `lineWidth`, `feed`, and how the printer
moves: `travel` (its speed between lines), `acceleration` (`1500 mm/s^2`) and
`jerk` (`8 mm/s`). The built-in route draws `rectilinear`, `grid`, `lines` and
`concentric` infill and refuses any other pattern. What it is printed at
(`nozzleTemperature`, `bedTemperature`, `chamberTemperature`,
`releaseTemperature`, and `fan` or `coolingCoefficient`) has no default: tell the
user rather than invent one.

**State what the print is to be, and leave the machine to the printer.** Walls,
layers, infill and which way up are the part's. The nozzle, the speeds and the
temperatures are the printer's, and a printer in the user's shop
(`/pc:manuf-tools`), or the one of the service the part is bought from, says them.
`pc design cam` logs which printer it wrote for.

**The print checks judge a part by its own printer and material, and assume
neither.** `printability` reads the thinnest wall from `lineWidth:` and how much
of an overhang and how long a bridge hold up from the part's material, whose
`fff:` states `maxOverhangAngle:` and `maxBridge:`; `print-time` plans at
`feed:`, `travel:`, `acceleration:` and `jerk:`. A part to be made that leaves
one out fails `not checked: ...` or `not timed: ...`, naming the key. Ask the
user for their printer's figures (its firmware's `M203`/`M204`/`M205`, or its
slicer profile) rather than inventing them, and name a material that states its
`fff:` (the standard catalogue's `pla`, `abs` and `petg` do) or state the
figures on the part under `qual: topology: printability:` when the user knows
better. A part that says `manufacturable: false`, or is bought, is not checked.

A routed part, with the stock it is cut from:

```yaml
  panel:
    type: build123d
    path: panel.py
    parameters:
      tolerance: {type: float, default: 0.1}
    manufacturing:
      method: subtractive
      source: stock           # required: the piece it is cut out of
      cnc:
        operation: profile    # profile, pocket or engrave
        diameter: 6 mm        # the cutter: no default, ask the user
        depth_per_pass: 3 mm
        feed: 2400 mm/min
        speed: 18000 rpm
```

An engraved or etched part says so in one word. `engraving` is that routed
part with `operation: engrave` (the cutter follows the drawing itself, offset by
nothing) and has to say how deep; `etching` is an engraving 0.001 in deep and
takes no `depth:`:

```yaml
  nameplate:                  # no type: it is the stock with the lettering cut in
    manufacturing:
      method: engraving       # or etching, with no depth
      source: blank
      instructions: lettering # the drawing the cutter follows
      depth: 0.5 mm
      cnc:
        diameter: 0.3 mm
```

Both are done on the router and nothing else: a `laser:`, `drill:` or `cut:`,
`kerf`, `power` or `peck`, or an `operation` other than `engrave` is refused,
and so is an engraving with no `depth:` (it would be cut through). A part cut
any other way says `method: subtractive`.

A laser takes `kerf` and `power` and has no `diameter`, `depth` or `safe_z`. A
drill takes `peck` and has no `depth`, `feed` or `operation`. A saw takes
`cut: {toolAxis: +Y, cuts: [{length: $length in}]}`, and a mold takes
`mold: {shrinkage: 1.5%}`. The other job keys are `depth` (through, by
default), `plunge`, `safe_z` (a clearance above the top), `stepover`,
`direction` (`climb` or `conventional`), `toolAxis` or `along` (one, not both;
`-Z` by default), `implementation` and `desc`. A sketch's section has no
`method:` and must say `depth:`.

Rules that are not obvious:

- **Settings go under the machine.** `infill:` directly under `manufacturing:`
  is refused with "'infill:' is a setting of the printer; write it under 'fff:'".
  Cut keys written directly under `manufacturing:` are shared by every machine
  the part names, and a machine's own value outranks them.
- **`diameter:` is never guessed.** A route cut with a cutter nobody chose is
  wrong by exactly the amount nobody noticed. Ask.
- **Several machines are alternatives**, not stages: `pc design cam -m <machine>`
  picks one. Stages are a chain of parts, each the next one's `source`.
- **A part that is made needs a `tolerance`** parameter that is not zero. A
  print may take it from its design.
- A length is a number with a unit (`6 mm`, `0.25 in`), and a bare number is
  millimetres. A feed is `2400 mm/min` or `40 mm/s`, and a speed is rpm.

Package-wide defaults go in the package's `cam:`, under the file type:

```yaml
cam:
  gcode:                      # //builtin/cam:gcode, the default implementation
    feed: 2400 mm/min
    plunge: 600 mm/min
    depth_per_pass: 3 mm
    safe_z: 8 mm
    direction: climb
```

## 4. Produce the route

```sh
mkdir -p <dir>                                     # -O expects it to exist
pc --no-ansi design cam -O <dir> <part> 2>&1              # writes <dir>/<part>.nc
pc --no-ansi design cam --json -O <dir> <part> 2>&1       # and says what it took
pc --no-ansi design cam -m laser -O <dir> <part> 2>&1     # one of several machines: <part>.laser.nc
pc --no-ansi design cam -s -O <dir> <sketch> 2>&1         # a sketch (the flag only skips a lookup)
pc --no-ansi design cam -O <dir> 2>&1                     # every object of the package that says how it is made
```

Through PartCAD's MCP server (`pc mcp`) the route is the `design_cam` tool, written into a
`path` of the workspace, with `machine`, `implementation`, `kind: sketch` and `materialize`
as the command has them.

`-P <package>` (or `<package>...` for the subtree), `...:<name>`, `-r` and
`-x <package>` walk packages. `-p <name>=<value>` sets a parameter, and
`-i <package>:<file type>` picks another implementation for this run. Without
`-O`, files go where the package's configuration puts them, which is the
package's own directory. That changes the user's tree, so use `-O` unless they
asked for that. The command exits non-zero and names every object that produced
no route.

`--json` reports the machine, the operation, layers and passes, the cut length,
and for a print the filament length, the volume it deposits, how long the route
takes (`print_time`, seconds) and warnings. At the material's density, that
volume is what the print weighs.

**A printer's route is a file for a printer only when it was written for one.**
With the user's printer in their shop, or a service's when the part is bought,
the log says `is printed on <printer>` and the file is `<part>.gcode`: it homes and
heats as that printer says, on its bed, at its speeds. With none it is PartCAD's
model of the print, `<part>.nc`: no homing, no heating, no start or end G-code, and
its Z is the design's own. Then put the printer in the shop (`/pc:manuf-tools`), or
export the design (`/pc:des-export`, STL or 3MF) and slice it with the settings
declared here. PartCAD's own route lays no supports either way. A router's or a
laser's program is a 2.5D route: before it goes near a machine, the user checks
the units, the zero and `safe_z`.

`pc design cam --materialize <part>` also writes what the machine makes into the
part's own file (its `path:`, else `<part>.brep`; `.step` for `type: step`,
`.py` for `type: sdf`). From then on that file *is* the part, and it is not
worked out again. It is large: a 20 mm printed cube is several MB. Without the
flag, PartCAD works the same answer out on demand and caches it. Materialize
only when the user asks, and say which file it adds to the package.

## 5. Check it

```sh
pc --no-ansi lint 2>&1
pc --no-ansi qual test -f manufacturability <part> 2>&1   # every manufacturability-* check
pc --no-ansi qual test -f cam <part> 2>&1
pc --no-ansi qual test -f materialize <part> 2>&1         # a part with geometry of its own
pc --no-ansi qual test -f print <part> 2>&1               # a print: printability and print-time
pc --no-ansi info <part> 2>&1                             # the print's mass and volume
```

A check that passes prints nothing, and the exit status is the verdict. Each
failure names its fix, and PartCAD's documentation lists them all (Digital
Thread → Qualification → Qualification tests). Fix the declaration and run
again.

For a print, `-f print` asks the layers the route is written from, in the
orientation `fff:` names:

- `printability` **fails** `a wall 0.30 mm thick, thinner than the 0.45 mm line
  its printer lays ('fff: lineWidth') ...: nothing is printed there`. The
  feature is missing from the print. Thicken the wall in the design, or narrow
  `fff: lineWidth:` if the user's nozzle lays one that thin, or state
  `qual: topology: printability: minWall:` when the user says their slicer
  prints thinner.
- It **warns** `... mm² hangs past vertical by more than the 45° PLA holds up
  ('fff: maxOverhangAngle'), with a free edge`: the print needs support. Try
  another `fff: along:` first, and run the check again: the orientation decides
  it. Otherwise a chamfer the material holds up under the hanging edge, or a
  teardrop for a round hole on its side, is a change to the design: ask before
  making it. PartCAD's own router lays no support, so any overhang warns;
  `qual: topology: printability: maxOverhangArea:` accepts what the user is
  happy to support themselves.
- It **warns** `a bridge spans 25.0 mm ..., longer than the 10 mm PLA holds up`:
  shorten the span, add a pillar, or print along another axis; the part's own
  `maxBridge:` raises the limit when the user knows their material does better.
- It **fails** `not checked: ...` when the printer or the material does not
  state a figure it needs: ask the user for it (see the printer above).
- `print-time` says `prints in about 1 h 09 min on PartCAD's own route, as its
  printer states it (...)`, or `on its router's program (...)` for a part a
  slicer package routes (`implementation:`). Report it as PartCAD's estimate of
  that program. On PartCAD's own route it counts no supports and no heating. On
  a slicer's program it counts the supports the slicer lays, and no heating. It fails
  `not timed: ...` where the printer does not say how it moves, and otherwise
  only above a stated `qual: basic: print-time: maxMinutes:`. Raise
  `fff: feed:` or `layerHeight:`, or print less infill, to bring it down.

Each finding is drawn on the part in the IDE's Topology tab.

## 6. Show it in the IDE

In an IDE (`TERM_PROGRAM` is `vscode`, or `pc --no-ansi ide state` answers
rather than saying no IDE is running), open the route and then how the part is
made:

```sh
pc --no-ansi ide view --design-cam <part> 2>&1
pc --no-ansi ide view --manufacturing-build <part> 2>&1
```

## 7. Report

Say what was declared (method, source, machine and each setting) and which
settings the user still has to choose (a cutter, a printer's temperatures).
Say where the route was written and what `--json` said (layers, filament,
mass), whether `--materialize` added a file, and each check's verdict. For a
print, say how long it takes and what `printability` found, with the
orientation it was asked in.
