---
name: mfg-tools
description: Put the tools the user has into their PartCAD shop - a screwdriver, a vise, a router, a printer - with `pc manuf tools` and `pc manuf shops`, write the `tool:` section that describes one nobody has described yet (what kind of tool it is, which of its interfaces works on the part and which it is held by), and name the tool a step of an assembly is done with. The instructions then show it at that step. Use for /pc:mfg-tools or when the user says what tools they have, asks what a step is done with, or keeps several workshops. To choose what is built and what is bought use /pc:mfg-bvb; to declare how a part is made use /pc:mfg-add.
---

# pc:mfg-tools
Record what the user makes things with. `$ARGUMENTS` names the tool, or says
what they have.

A tool is a part or an assembly with a `tool:` section. Which ones *this* user
has is in their **shop**, on their machine, beside their Build vs Buy choices:
a list of tools, one of each type the default. Nothing about a shop is in a
package, so nothing here is committed unless a new tool had to be described.

What it changes: a step of an assembly that says it is done with a `driver` or a
`holder` is shown with the default one of the user's shop, by `pc instructions`
and by the IDE.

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
geometry (a STEP file of the tool, or a box of its size) and
`manufacturable: false`.

`type` is one of `cnc`, `laser`, `drill`, `saw`, `3d-printer`, `driver` (what
screws or presses) and `holder` (what holds parts or tools). `interfaces:` names
interfaces the object already implements: a `driver` has to name its `tip`, a
`holder` its `hold`, and both may name their `grip`, the points they are held by.
Those come first, with `/pc:des-interfaces-add`.

```yaml
parts:
  hex-key:
    type: step
    manufacturable: false
    implements:
      hex-5-tip: [[0, 0, 0], [0, 0, 1], 0]   # Z into the tool: away from the screw
    tool:
      type: driver
      interfaces:
        tip: hex-5-tip
```

Name what the object already has, and do not invent a size: take it from the
drawing, the STEP file or the user.

## 4. Put it in the shop

```sh
pc --no-ansi lint 2>&1
pc --no-ansi manuf tools add <tool> 2>&1              # its first of a type is the default
pc --no-ansi manuf tools add --default <tool> 2>&1    # or make this one the default
```

`add` refuses what is no tool, and says why. `update --default <tool>` changes
which one is used, and `remove` takes one out of the shop and leaves the object
alone. Ask before changing a default or removing anything: other work reads the
same shop.

## 5. Say what a step is done with

A tool can be named where it is used, on the connection of an ASSY file: `how:
tool: <object>`, or `how: tool: driver` for whatever this user drives screws with.
The instructions then show it at that step. That belongs to whoever designs the
assembly: `/pc:des-assy-gen`.

## 6. Report

The shop as it is now, by its name, with the default of each type; what was
described and where each size came from; and the steps that now name a tool.
