---
name: pc-des-cmf
description: Give an object its colour, material and finish (CMF) - find a declaration to reuse with `pc list materials|colors|finishes` (the index's catalogue included), or declare one under `colors:`, `materials:` or `finishes:`, then assign it to a part, to an item of an assembly or scene, or to a variant, and check what PartCAD now weighs and draws with `pc info`. Use for /pc-des-cmf or when the user asks to set, change, add or check the colour, material, finish, surface, density, mass or weight of a part or assembly, to make something aluminium, PLA, steel, red or anodised, or to make a coloured variant. For a part's dimensions use /pc-des-params-add; for how a part is made use /pc-mfg-add; for an analysis that uses the material use /pc-cae-add.
metadata:
  partcad: 0.10.107
---

# pc-des-cmf
Say what an object is made of, what colour it is and how its surface is
finished, by reference to a declaration rather than as a picture. `$ARGUMENTS`
names the object and what it should be.

The material is the one of the three that changes results, not only looks:

- **Mass**: a part's mass, centre of mass and inertia are its volume at the
  material's `density`. With no material its mass is "not known", and so is
  every assembly's that contains it.
- **Analysis**: FEA reads `youngsModulus`, `poissonsRatio`, `yieldStrength` and
  `density`; heat transfer reads `thermalConductivity`; a simulation's contacts
  read `mu`. Without them an analysis has nothing to compute with (`/pc-cae-add`).
- **Making and buying**: additive manufacturing prints the part's `material`;
  the bill of materials and Build vs Buy list colour, material and finish per
  item, and a part in another colour is another item to buy or make.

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

1. **The object, and where the CMF goes.** A part's own CMF (every instance of
   it); a **variant** (the same part, as an item of its own, in another
   colour); one **item** of an assembly or a scene (only where it is placed); or
   a whole assembly, which colours its links but does not specify them (§4).
2. **What it states already.** `pc --no-ansi info <part> 2>&1` prints `CMF:` --
   each set with its `origin` (`declared`, or read from the source: a STEP
   file's face colours, a script's `set_cmf`) -- and `MassProperties`. What the
   source states is kept unless told otherwise (§4).
3. **What the user means.** "Aluminium" is a grade (6061-T6, 7075); "red" is a
   specific red if it is to be bought. Ask when the choice changes the mass or
   the purchase.

## 2. Make sure PartCAD is available

Resolve a command as `/pc-sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc-sys-setup executable` first.

Pass `--no-ansi` on every run, before the subcommand, and read both streams:
`pc --no-ansi list materials ... 2>&1`.

## 3. Reuse a declaration, or declare one

Look before declaring: a reused material brings its measured numbers.

```sh
pc --no-ansi list materials 2>&1                                      # this package
pc --no-ansi list materials //pub/std/manufacturing/material... 2>&1  # the index's catalogue
pc --no-ansi list colors //pub/... 2>&1                               # colours anywhere in the index (slow: walks all of it)
pc --no-ansi info -m //pub/std/manufacturing/material/plastic:pla 2>&1
```

The index has materials under `//pub/std/manufacturing/material/plastic`
(`pla`, `abs`, `petg`, ...), `/metal` (`al-6061-t6`, ...) and `/fluid`. It has
colours and finishes only from vendors (`//pub/universe/lego`,
`//pub/svc/commerce/ikea`), so a colour or finish is usually declared in the
package. `//pub` is reachable where the root package declares it
(`/pc-ops-deps-add`).

Declare under the package's `colors:`, `materials:` and `finishes:`
(`docs/source/config_cmf.rst`):

```yaml
colors:
  signal-red:
    desc: Acme's signal red, as sold in the 2026 catalogue
    display: "#C91A09"            # any CSS colour; quoted, or YAML reads a comment
    ids: {acme: "SR-200"}         # what a supplier calls it
  natural-white: "#F2EFE6"        # short form: a display and nothing else
materials:
  pla-local:
    full: Polylactic Acid
    density: 1240                 # kg/m^3
    youngsModulus: 3.5e+9         # Pa
    poissonsRatio: 0.36
    yieldStrength: 5.0e+7         # Pa
    color: ":natural-white"       # its natural colour: a part of it with no colour is this
finishes:
  satin:
    desc: Satin, VDI 3400 Ref 27
    ids: {vdi3400: "27"}          # also spi, moldtech
    display: {roughness: 0.6, metallic: 0}
  anodised-black: Black anodised, MIL-A-8625 Type II, Class 2   # short form: a description
```

Materials also take `formal`, `viscosity`, `thermalConductivity`, `mu` and
`tags`; every kind takes `url`, `aliases`, `parameters`, and `type: alias|enrich`
with `source:`/`with:`. Take numbers from a datasheet and say which; do not
guess one. A declaration claims it can be sourced as declared; one that is only
a picture says `manufacturable: false`.

A reference is `<package>:<name>`, or `:<name>` in this package. A bare colour
(`"#C91A09"`, `red`) is accepted but read, with a warning, as the display-only
`//builtin/color:rgba`, which makes the item not manufacturable.

## 4. Assign it

**A part's own CMF** -- every part type and every assembly type accepts the
parameters `color`, `material` and `finish`:

```yaml
parts:
  bracket:
    type: step
    parameters:
      material: {type: string, default: //pub/std/manufacturing/material/metal:al-6061-t6}
      finish: {type: string, default: ":anodised-black"}
  plate:
    type: build123d
    parameters:
      material: ":pla-local"      # short form
```

A script does not have to assign them. To state CMF for part of a shape, a
CadQuery or build123d script calls `set_cmf(obj, color=..., material=...)`
beside `show_object`. The parameter `sourceCmf` decides what of the source's
own CMF is kept: `keep` (the default; the parameters fill what it leaves
unset), `drop` (none of it), or a list such as `[color]` (all but those).

**A variant** -- a part of its own, with its own line in the bill of materials:

```yaml
  plate-red:
    type: enrich
    source: ":plate"
    with:
      color: ":signal-red"
      finish: ":satin"
```

or by name wherever an object is named: `":plate;color=:signal-red"`.

**One item of an assembly or a scene** -- the link's `params:` in its ASSY file:

```yaml
links:
  - part: plate
    name: right
    location: [[70, 0, 0], [0, 0, 1], 0]
    params:
      color: ":signal-red"
      finish: ":satin"
```

**A whole assembly** -- its own `color`/`material`/`finish` parameters pass to
every link that does not set its own. That draws the assembly; it does not
specify the parts, and an assembly that sets CMF is manufacturable only if it
is bought whole (`vendor` and `sku`). A variant that is to be made or bought is
declared as a part, as `plate-red` is.

## 5. Check it

```sh
pc --no-ansi info plate-red 2>&1           # CMF sets, the Material's numbers, MassProperties
pc --no-ansi info --color :signal-red 2>&1 # a declaration (also -m, --finish)
pc --no-ansi bom --json pair 2>&1          # per item of an assembly: its cmf
pc --no-ansi qual test -f cmf plate-red 2>&1
```

`pc info` of the part must show the colour, material and finish in `CMF:`, with
`origin: declared`, and `MassProperties` with `density` from "the material
//:pla-local" and a mass derived from it. Check that mass is plausible. `pc info`
of an assembly prints no CMF; `pc bom` lists each variant as its own line and
`--json` gives each item's `cmf`. The `cmf` check passes silently, and warns
"CMF not specified: it states no colour and no material" where nothing is set.

## 6. Show it in the IDE

In an IDE -- `TERM_PROGRAM` is `vscode`, or `pc --no-ansi ide state` answers
rather than saying no IDE is running -- open the object on its CMF tab, which
lists the colour, material and finish of each item:

```sh
pc --no-ansi ide view --design-cmf plate-red 2>&1
```

Elsewhere, a render shows the colours: `/pc-des-render`.

## 7. Report

Say what was assigned to what, by reference, and whether each declaration was
reused (from where) or declared here (with its source for any number). Give
the mass before and after, and name anything left unspecified -- an item with
no material, a colour that is only a display.
