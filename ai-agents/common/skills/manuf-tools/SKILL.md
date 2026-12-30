---
name: manuf-tools
description: Put the tools the user has into their PartCAD shop - a 3D printer above all, and a router, a laser, a screwdriver, a vise - with `pc manuf tools` and `pc manuf shops`, and write the `tool:` section that describes one nobody has described yet (a printer's nozzle, speeds, temperatures per material, limits, fan and start and end G-code), from the user's own figures or a cited datasheet. A printed part is then routed, checked and analysed for the printer it is really printed on. Use for /pc:manuf-tools or when the user names their printer, asks for G-code their printer can run, wants a print time or warpage for their own machine, or keeps several workshops. To declare how a part is made use /pc:manuf-add; to choose what is built and what is bought use /pc:manuf-bvb.
---

# pc:manuf-tools
Record what the user makes things with. `$ARGUMENTS` names the tool, or says
what they have.

A tool is a part or an assembly with a `tool:` section. Which ones *this* user
has is in their **shop**, on their machine, beside their Build vs Buy choices:
a list of tools, one of each type the default. Nothing about a shop is in a
package, so nothing here is committed unless a new tool had to be described.

What it changes: a printed part the user **builds** is routed for the default
`3d-printer` of the shop, and `pc design cam`, `pc cae`, `pc qual test` and the
IDE all ask of that route. One made to order is routed for the printer of the
service that would make it, where that service names one, whatever is in the shop.
One bought by its vendor and SKU has no printer: it is taken as it is declared.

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

## 1. Make sure PartCAD is available

Resolve a command as `/pc:sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc:sys-setup executable` first. Pass `--no-ansi` and read both streams
(`2>&1`).

## 2. See what is there

```sh
pc --no-ansi manuf shops list 2>&1        # '*' marks the shop in use
pc --no-ansi manuf tools list 2>&1         # and the default tool of each type
```

A shop has an **alias**, which is what every command takes, and a **name**, which
is only shown: speak to the user of the name, and write the alias. The first shop
is `default`, "My garage". Use the shop in use unless the user means another
(`--shop <alias>`). Make a new one only when they say they have a second workshop:
`pc --no-ansi manuf shops add <alias> --name "<what they call it>"`. `PC_SHOP=<alias>`
before a command, or `shop: <alias>` in `~/.partcad/config.yaml`, says which one is
in use; in an editor it is the workspace's setting `partcad.shop`, which the
"My Shops" view of the PartCAD side bar chooses.

## 3. Find the tool, or describe it

`pc --no-ansi manuf tools find 2>&1` lists the tools of the workspace's own packages
and PartCAD's (`//builtin/tools:screwdriver`), marking those already in the shop.
For one of another package look with `/pc:des-search`; `pc --no-ansi info <object>
2>&1` prints its declaration, and it is a tool if that has a `tool:` section. If
there is none, describe it in the user's own package. The part needs some
geometry (a STEP file of the machine, or a box of its size) and
`manufacturable: false`.

`type` is one of `cnc`, `laser`, `drill`, `saw`, `3d-printer`, `driver` (what
screws or presses) and `holder` (what holds parts or tools). `interfaces:` names
interfaces the object already implements: a `driver` has to name its `tip`, a
`holder` its `hold`, and both may name their `grip`, the points they are held by.
Those come first, with `/pc:des-interfaces-add`.

A printer, every key of it:

```yaml
parts:
  my-printer:
    type: step
    manufacturable: false
    tool:
      type: 3d-printer
      volume: [220 mm, 220 mm, 250 mm]
      origin: corner              # or center: where X0 Y0 is on the bed
      fff:                        # all eight are required
        nozzle: 0.4 mm
        filament: 1.75 mm
        layerHeight: 0.2 mm
        lineWidth: 0.45 mm
        feed: 60 mm/s
        travel: 150 mm/s
        acceleration: 1500 mm/s^2
        jerk: 8 mm/s
      materials:                  # the temperatures: here for each, or in fff:
        //pub/std/manufacturing/material/plastic:pla:
          nozzleTemperature: 210 C
          bedTemperature: 60 C
          fan: 1.0
      limits: {layerHeight: [0.1 mm, 0.3 mm], nozzleTemperature: 260 C, bedTemperature: 100 C}
      cooling: {stopped: 10, full: 60}   # W/(m^2*K); only a warpage analysis needs it
      gcode:
        retraction: {length: 0.8 mm, speed: 35 mm/s, lift: 0.2 mm}
        start: |
          G28
          M190 S{bedTemperature}
          M109 S{nozzleTemperature}
        end: |
          M104 S0
          M140 S0
          M84
```

- **Never invent a figure.** These are written into a program that heats and moves
  a real machine. Ask the user for their slicer's printer profile or their
  firmware's settings (`M203`, `M204`, `M205`), or cite the maker's page in a
  comment beside the figure. Leave out what is optional and unknown (`cooling`,
  `limits`), and say what that costs: `pc cae warpage` needs `cooling:` to use a
  `fan:`, and `chamberTemperature` (the air around the print) and
  `releaseTemperature` (the bed as the print comes off it) in `fff:`.
- **`start:` and `end:` are the user's own**, copied from the machine's profile
  in their slicer, with PartCAD's names between the braces: a slicer's
  `{first_layer_temperature}` is `{nozzleTemperature}` here. Any other name is
  refused, with the ones there are. A brace that is not a name is doubled, `{{`.
- Leave `toolAxis:` out: which way up a part is printed is the part's own.
- A printer with a slicer of its own names it: `fff: implementation:
  <package>:<file type>`, and its profile under `params:`. A slicer from
  `//pub/feature/cam` knows nothing of this printer's bed, start or end: tell it
  with a script of the printer's package, `cam: <type>: {path: slicer.py, proxy:
  //pub/feature/cam/prusaslicer:gcode}`, whose `proxy(path, request)` runs that
  slicer. `examples/feature_tools/slicer.py` in the PartCAD repository is one to
  start from.

## 4. Put it in the shop

```sh
pc --no-ansi lint 2>&1
pc --no-ansi manuf tools add <tool> 2>&1              # its first of a type is the default
pc --no-ansi manuf tools add --default <tool> 2>&1    # or make this one the default
```

`add` refuses what is no tool, or a printer that leaves out what it needs, and
says what. `update --default <tool>` changes which one is used, and `remove`
takes one out of the shop and leaves the object alone. Ask before changing a
default or removing anything: other work reads the same shop.

## 5. Check what it does to a part

```sh
pc --no-ansi design cam --json -O <scratch dir> <part> 2>&1
pc --no-ansi qual test -f print <part> 2>&1
```

The log says which printer the part `is printed on`, and why. If it names a
service's, the part is bought: `/pc:manuf-bvb` is where the user chooses to build
it. If it says the part `is taken as it is declared`, it says why there. A part
the printer cannot print (another nozzle, a layer it does not lay, a temperature
it does not reach, a part bigger than its volume) is an error that says so: it is
the part or the printer that has to change, on the user's word.

**Before the first real print**, tell the user to read the start and the end of
the program and to run it with a hand on the power switch. PartCAD lays no
supports, and nobody has run this program on that machine yet.

## 6. Say what a step is done with

A tool can be named where it is used, on the connection of an ASSY file: `how:
tool: <object>`, or `how: tool: driver` for whatever this user drives screws with.
The instructions then show it at that step. That belongs to whoever designs the
assembly: `/pc:des-assy-gen`.

## 7. Report

The shop as it is now, by its name, with the default of each type; each figure of a new
printer and where it came from; and, for the part the user asked about, the
printer it is printed on, how long that takes, and what the checks said.
