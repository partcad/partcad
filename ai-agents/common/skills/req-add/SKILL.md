---
name: req-add
description: Write down what an existing PartCAD part, assembly, scene or sketch is required to be - its features in words, and the ports, interfaces, physical properties (its dimensions among them), matches, price and "is it specified" checks PartCAD measures - in terms of what the object is for rather than how it happens to be modelled now, using `pc req add`, `pc req list --verify`, `pc req remove` and `pc req test`. Use for /pc:req-add or when the user asks to add, write, capture, change or remove requirements of an object that already exists ("it has to weigh under 50 g", "the mounting face must point down", "require it to hold 2 kg"). For a new part, /pc:des-part-gen writes the requirements first; to judge whether the requirements are met, use /pc:qual-test.
---

# pc:req-add
Write requirements for an object that already exists, or add to the ones it has.
`$ARGUMENTS` names the object and, usually, what it has to do.

Requirements written after the design tend to describe the design, and then
everything meets them. So the rule of this skill is that a requirement says what
the object is **for**, in the words of whoever needs it, and never what the
model currently measures. "Takes a 1 kg load at the free end" is a requirement;
"is 6 mm thick" is a fact about today's model, and writing it down only makes
the next good change fail a test.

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

1. **Which object?** `pc --no-ansi info <object> 2>&1` resolves it whatever kind
   it is. It is the package's to change only if it is declared in this package's
   own `partcad.yaml`:
   - an **alias** (`type: alias`) is refused ("it is an alias of ...; change them
     there"): its requirements are its source's. Offer to write them on the
     source instead, if that is in this package.
   - an object in a `partcad.yaml` that is a Jinja2 template is refused too: edit
     the template by hand, or leave it.
2. **What is there already?** `pc --no-ansi req list <object> 2>&1` prints the
   section as PartCAD reads it. Everything already there stays unless the user
   asks for a change (§5).
3. **What is it for?** Read its `desc:`, the comments on it
   (`pc --no-ansi comment list <object> 2>&1`), and what uses it
   (`pc --no-ansi ops used-by --load <object> 2>&1`). Then ask the user anything
   those do not say. Do not make up a purpose from the geometry.

## 2. Make sure PartCAD is available

Resolve a command as `/pc:sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc:sys-setup executable` first. Pass `--no-ansi` on every run and read both
streams (`2>&1`): logs go to stderr.

Ask once whether an IDE is watching: `TERM_PROGRAM` is `vscode`, or
`pc --no-ansi ide state > /dev/null` answers rather than saying that no PartCAD
IDE is running.

## 3. Agree on the requirements before writing any

Make a list, one line per requirement, and show it to the user. For each, say
which kind it is and where it came from (what they said, a comment, an assembly
that mates with a port). Anything you inferred rather than were told is marked
as a proposal, and is written only once the user agrees: a requirement is a
statement about what someone needs, and only they can make it.

| Kind | What it says | Checked by |
| --- | --- | --- |
| `feature` | a name and a sentence: "takes an M3 screw from either side" | a person or `/pc:qual-test` |
| `feature` with conditions | behaviour, when it has to hold, and what is measured then: "holds a 2 kg shelf" with at least 20 N on `shelf`, bending under 1 mm | `pc req test`, by running a scenario that names it |
| `port` | a port that has to be there, and where and which way it faces | `pc req test` |
| `interface` | an interface it has to implement, and where | `pc req test` |
| `physics` | a physical property with a value: mass, centre of mass, inertia, overall dimensions... | `pc req test` |
| `match` | volume, displacement or mass within a percentage of another object's | `pc req test` |
| `price` | what buying one may cost, in a currency (`USD`, `EUR`) | `pc req test` |
| `has` | that it is specified: colour, material, finish, weight; or depends on nothing outside its package (`dependencies`) or outside `//pub` (`private_dependencies`) | `pc req test` |

**Ask for the conditions of a feature about behaviour.** "Holds a shelf", "does
not tip over", "stays cool", "survives a storm" mean nothing measurable until
somebody says how heavy, on what slope, at what power, in what wind. Ask the
user for them, and for what would count as holding: how far may it bend, how hot
may it get. Never invent a condition or an expectation: a number you made up is
one PartCAD then reports as met. If the user does not know, write the
sentence alone and say in your report that it states no conditions, so that
only a reader can judge it. A feature about looks, or about what fits
where, has no conditions; do not ask for any.

Keep to what was asked for. A stock size or a tool belongs to manufacturing, not
here. A number goes in only when somebody needs that number: "under 50 g" because
a drone carries it, not because the model weighs 47 g today.

## 4. Write them

One requirement per command. Each refuses one that is already there (§5).
Values are typed as they would be on the command line: `5` is the number, `>5`
or `!0` a comparison. Comparisons joined with commas all have to hold
(`'>0,<=1'`); constants joined with commas are alternatives (`1,2,4`). Quote
them for the shell (a bare `>` is a redirection), not for YAML.

```sh
pc --no-ansi req add feature <object> either-side "Takes an M3 screw from either side" 2>&1
pc --no-ansi req add feature <object> holds-shelf "Holds a 2 kg shelf at its free end without visible bending" \
  --condition kind=fea --condition 'load.shelf=>=20 N' --expect 'peak_displacement <= 1' 2>&1
pc --no-ansi req add port <object> top --direction 0 0 1 2>&1                  # faces up, anywhere
pc --no-ansi req add port <object> top --position null null '>=20' --angle 0 --boundary <sketch> 2>&1
pc --no-ansi req add interface <object> m3-thru 2>&1                            # implemented, anywhere
pc --no-ansi req add interface <object> foot --direction 0 0 -1 --instance left --instance right 2>&1
pc --no-ansi req add physics <object> mass --value '<0.05' 2>&1                 # kg
pc --no-ansi req add physics <object> centerOfMass --vector null null '<10' 2>&1  # mm
pc --no-ansi req add physics <object> inertia.ixx --value '>0' 2>&1             # kg*m^2
pc --no-ansi req add physics <object> dimensions --vector '<=40' '<=40' null 2>&1  # mm, its bounding box
pc --no-ansi req add physics <object> mass --value '<=%width * 0.0005%' 2>&1      # a constraint on 'width'
pc --no-ansi req add param <object> lip --value '<=%width / 4%' 2>&1             # what it is built with
pc --no-ansi req add price <object> USD --value '<=12' 2>&1
pc --no-ansi req add match <object> <other> --mass 5 --volume 10% 2>&1
pc --no-ansi req add has <object> material 2>&1
pc --no-ansi req add has <object> private_dependencies --not 2>&1
```

- `--condition NAME=VALUE`, repeated, is a condition as a scenario of the kind
  `kind` names states it: `fix`, `load`, `gravity` for `fea`; `fix` for
  `dynamic`; `temperature`, `heat`, `convection` for `thermal`; `fix`, `load`,
  `outlet`, `domain`, `scene`, `medium`, `stream`, `ground`, `disk` for `cfd`
  (`stream.speed=>=20 m/s`, `stream.yaw=[0, 90, 180]`: from each of those sides); `scene`, `gravity`, `medium`, `duration` for
  `multibody`. What lands on one interface is `load.<interface>`. The value is a
  constant or a comparison, with its unit (`>=20 N`); a bare number of a
  load is kilograms. `--expect`, repeated, is a criterion as a `validation:` is
  written, over what that kind measures (`peak_displacement`; of a flow around an
  object `tipping_margin`, `sliding_margin`, `drag`...). Of a condition that sweeps, each is a list, a value for each
  side, and the criterion says which it means: `min(tipping_margin) >= 1`. A package's own features take neither.
  `--replace` with another sentence alone keeps both. A `gravity` condition needs
  a scene or a `params:` that states one: an engine's own is seldom declared.
- `--direction X Y Z` is the way the port's or the instance's **Z axis points**
  (`0 0 -1` faces down). It is *not* the axis in an `implements:` location,
  which is what the location is rotated about: `[[0,0,0],[0,0,-1],0]` faces up.
  Read where a port really faces from `pc --no-ansi info <object>` before
  requiring one.
- Every coordinate is a number, a comparison, or `null` for "no requirement";
  leave out whatever does not matter. Positions are millimetres in the object's
  own frame.
- `--instance ''` is the unnamed instance of an interface, and `--instance`
  repeats for several. The interface name is looked up first, so a typo is
  refused rather than written.
- `physics` fields: `mass` (kg), `density` (kg/m³), `centerOfMass` (mm, a
  vector), `inertia` (kg·m², one member as `inertia.ixx` ... `inertia.izz`),
  `inertiaOrientation`, and the contact and friction fields a simulation reads
  (`friction`, `restitution`, `contactStiffness`...). A mass PartCAD cannot work
  out (no material, no density) fails as "not known" rather than passing.
  `dimensions` (mm, a vector) is the size of its bounding box along its own X,
  Y and Z, always measured: "fits in a 40 mm cube" is `'<=40' '<=40' '<=40'`.
- **Constraints.** A value that depends on a parameter the user sets -- "as wide
  as it is asked to be", "a lip no deeper than a quarter of its width" -- is
  written with `%...%` over the object's parameters (`'%width%'`,
  `'<=%width / 4%'`), and is worked out for each instance checked from what it
  is built with. A parameter's `--value` is how one parameter is held to the
  others; its `--min`, `--max` and `--default` are of the declaration, worked
  out over the defaults. A name the object has no parameter by fails as
  "cannot be worked out", and `pc lint` points at it.
- `price` is keyed by the currency's ISO 4217 code and held to the total of
  the object's supply quote (`pc supply quote`): only where the user named a
  budget, in the currency they named. PartCAD has no exchange rate, so an
  object nobody sells in that currency fails as "not known"; several currencies are
  alternatives.
- `match` adds each amount beside the ones already required against that object.
- `has` names `color`, `material`, `finish`, `weight` (or `mass`),
  `dependencies` or `private_dependencies`; `--not` requires the opposite.
  Of an assembly, each applies to every part in it.

A whole requirement can come from standard input instead of the options, as the
YAML its place in `requirements:` holds, written as by hand (so `'>0'` is
quoted), or as JSON with `--json`. `--stdin` and the value options are refused
together:

```sh
printf '%s\n' "ixx: '>0'" "iyy: '>0'" | pc --no-ansi req add physics <object> inertia --stdin 2>&1
echo '[null, [0, 0, 1], null]' | pc --no-ansi req add port <object> top --stdin --json 2>&1
```

Every command takes `-P <package>`, and `-a`, `-S`, `-s` to say the object is an
assembly, a scene or a sketch without looking it up.

## 5. Changing and removing

A requirement that is already there is refused. `--replace` overwrites it, and
is used only when the user asked for that change: show the old value beside the
new one first, because somebody else may have written the old one for a reason.

Remove one only on the user's word, the same way, naming the kind. These two are
the one exception to "The requirements are not yours to change", and it is the
user's: the user named the requirement and asked for the change in this task.
Never replace or remove one on your own judgement, and never to make a check pass.

The commands, naming the kind:

```sh
pc --no-ansi req remove physics <object> mass 2>&1          # or inertia.ixx
pc --no-ansi req remove interface <object> foot --instance left 2>&1
pc --no-ansi req remove match <object> <other> --mass 2>&1  # no amount option: all of them
pc --no-ansi req remove price <object> USD 2>&1
pc --no-ansi req remove feature <object> holds-shelf 2>&1
```

(`pc req rm` is the same command.) Removing a **feature** that a simulation or an
analysis scenario names (its `feature:`) is refused; `--with-references` also
takes it out of each of those. Say which ones before passing it: the simulation
then stops being evidence for anything.

## 6. Check them

```sh
pc --no-ansi req list --verify <object> 2>&1          # the section, and a verdict per measured requirement
pc --no-ansi req test <object> 2>&1                   # 'pc qual test --basic --filter requirements'; exit 1 on a failure
```

`--verify` adds `checks:`, each with `section`, `name`, `requirement`, `passed`
and `detail` (what was found instead). `pc req test` logs each one not met as
`Qualification failed: ...: requirements: <section>: <name>: <required>: <found>`.
`--kind <kind>` narrows the list; `--json` prints it as JSON.

A requirement that fails is a **finding**, not a mistake in the requirement:
report it, and do not loosen the requirement or change the model to make it
pass unless the user asks. A failure because something is "not known" (no
material) is reported as that.

A feature that states conditions is met when a scenario **ensures** it: one that
names it (`feature:`), is of its kind, is asked under all of its conditions, runs,
passes its own `validation:` and meets the `--expect`. Both commands above run
the scenarios it takes. "no scenario names it" is what to expect until one is
written; "names it, and its 'load: shelf' is 10 N, where >=20 N is required" means that the
scenario asks for too little, and it is the scenario that changes.

A feature that is a sentence is not measured. Either way the scenario is written
by another skill: a simulation by `/pc:cae-multibody-add`, an analysis scenario by
`/pc:cae-add`. Whether a sentence is met is judged by `/pc:qual-test`.

## 7. Show it in the IDE

Where an IDE is watching (§2), bring the object up:

```sh
pc --no-ansi ide view <object> 2>&1
```

`pc ide view` has no flag for the **Requirements** tab, and the daemon refuses
that tab by name, so ask the user to click Requirements, the first tab of the
Digital Thread. It lists each measured requirement with a green or a red mark,
then the features, each with a banner per simulation or scenario that names it,
and, of one that states conditions, which scenario ensures it or why none does.
`pc --no-ansi ide state 2>&1` says which tab is open and where its screenshot is,
if you need to see it.

## 8. Report

List what was written, by kind, with the words the user agreed to, and what
`pc req list --verify` said of each measured one. Name every failure with what
was found instead, every feature with no evidence yet (and the skill that would
add it), every feature about behaviour left without conditions, and anything proposed that the user did not accept.
