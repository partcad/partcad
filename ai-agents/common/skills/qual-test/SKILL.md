---
name: qual-test
description: Validate a PartCAD part, assembly, scene or sketch against the requirements its `requirements:` section declares - run `pc qual test` for the ports, interfaces and physics PartCAD measures, run every simulation and every engineering analysis scenario, render it from every angle that matters with its ports and interfaces drawn, read the bill of materials and the assembly instructions of an assembly, and reason about whether each feature is met. Use for /pc:qual-test, when the user asks whether a design meets its requirements, or when the IDE's Requirements tab points here ("Validate using /pc-qual-test").
---

# pc:qual-test
Decide whether an object is what it was required to be. `$ARGUMENTS` names the
object (a part by default; an assembly, a scene or a sketch when the user says
so, or when the package declares it as one).

An object's `requirements:` has two halves, and they are validated two ways:

- **What PartCAD measures** — `parameters:` (each one declared, as the
  requirement says, and read by the design), `ports:`, `interfaces:`, `physics:`
  and `match:` (the volume, the displacement and the mass within a percentage of
  another object's). These are checked by `pc qual test` (its `requirements` check), and its
  verdict is the verdict. You report it; you do not second-guess it.
- **`features:` that state `conditions:` or `expect:`** — behaviour, with when it
  has to hold and what is measured then. PartCAD checks these too, in the same
  `requirements` check: one of the scenarios that name the feature has to ensure it.
  Its verdict is the verdict. "Not known" (the scenario runs in a container or on a
  GPU, and there is none here; the check is skipped) is "cannot tell"; "did not
  run" for any other reason is a failure to fix.
- **`features:` that are sentences** — a name and a sentence each: "takes an M3 screw from either
  side", "does not tip over on a 10° slope". Some are demonstrated by a
  simulation that names them (`feature:` on a `multibody:` scenario), or by an
  engineering analysis scenario that does (`feature:` on a scenario of a part's
  `fea:`, `dynamic:`, `thermal:` or `cfd:`, or on its `warpage:`), or by a
  plugin's check that does (`feature:` on an entry of `qual: basic:`,
  `topology:` or `other:`). Every one of them is for *you* to
  judge, from evidence you gathered and can point at.

The verdict on a feature is never a guess. If nothing you gathered shows it,
the verdict is "cannot tell" and you say what evidence would settle it — not
"met".

Pass `--no-ansi` on every run (it is global and goes before the subcommand): the
output is then plain text, logged to stderr, so capture both streams (`2>&1`).
Make sure PartCAD is available as `/pc:sys-init` describes.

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

This skill judges, and changes nothing. A requirement not met is reported as not
met, with what was found instead, and one that cannot be judged as "cannot
tell". Never change a requirement, or the design, to reach a verdict, and never
add a requirement so that there is something to validate.

## 1. Read what is required

Find the object in `partcad.yaml` and read its `requirements:`, its
`qual:` section and its analysis sections: `multibody:` (its simulations, which an
older package has under `qual: sim:`), `cfd:`, and, for a part, `fea:`, `dynamic:`,
`thermal:` and `warpage:`. `pc --no-ansi info <object>` (whatever kind of object it
is) prints the declaration too, through whatever an alias or an enrich points
at.

```yaml
requirements:
  features:
    <name>: <what it has to have or do>
    <name>:                                      # behaviour: PartCAD's to judge
      desc: <what it has to do>
      conditions: {kind: fea, load: {<interface>: ">=20 N"}}   # when
      expect: peak_displacement <= 1             # and what is measured then
  parameters:
    <parameter>:                                 # declared, and used by the design
      min: "<=30"                                # and as much of its declaration as matters
  ports:
    <port>: [<position>, <direction>, <angle>]   # any part null: no requirement
  interfaces:
    <interface>: null                            # implemented, anywhere
  physics:
    mass: "<0.5"                                 # kg
  match:
    <other object>:
      mass: 5%                                   # within 5% of what that object weighs
multibody:
  <simulation>:
    implementation: <package>:<plugin>           # the engine that runs it
    feature: <name>                              # this simulation demonstrates that feature
    ...
fea:                                             # and dynamic:, thermal:, cfd:
  <scenario>:
    feature: <name>                              # this analysis scenario demonstrates that feature
    ...
```

A paragraph, a list, or headings mapped to paragraphs under `requirements:` are
the older free-form spelling, and are features too.

If the object declares no requirements at all, say so and stop: there is nothing
to validate against. Offer to write them down — `/pc:des-part-gen` and
`/pc:des-assy-gen` say how — rather than inventing what the object was for.

Make a list: every feature, and every port, interface and physical property
required. Each gets a verdict in §6.

Then read what people have said about it: `pc --no-ansi comment list <object>`
(the `comment_list` MCP tool says the same). Each thread is about the object as
a whole or something in it — a face or an edge (`face:12`, or a selection the
way its script would write one: `faces(">Z")`, `faces().sort_by(Axis.Z)[-1]`), a
link of an assembly — and a thread nobody answered with a fix often names the
very feature that is not met. Treat what a comment claims as something to check,
not as evidence: it is a person's remark, not a measurement.

## 2. Run `pc qual test`

If the object is a part with a `warpage:` section (read in §1), this run solves
its print, which can take hours. Say so and get the user's agreement first.
Without it, run the other checks one at a time (`-f <check>`) and report
`warpage` as not run.

```sh
pc --no-ansi qual test <object> 2>&1                       # whatever kind of object it is
pc --no-ansi -v qual test -f requirements <object> 2>&1    # every requirement, met or not
```

The first is the whole suite, every subtype of qualification test: whether the
object builds, and everything else PartCAD asks of it -- basic tests (words),
topology tests (places on the object: parts that overlap, faces and edges of a
part to be made that nothing tolerances, faces and edges that are badly made,
and on a printed part the walls too thin to print, what hangs over air and the
bridges too long to hold up), its simulations, and the tests other
tools supply through plugins that it declares under `qual: other:`. Every
built-in test, what it asks and what to do when it fails, is listed in PartCAD's
documentation (Digital Thread → Qualification → Qualification tests), and the
IDE's Qualification tabs -- Basic, Topology, Simulation, Other -- show the same
verdicts test by test. A failure there that is not a requirement still matters to
the features — a part that is a surface rather than a solid (`shell`) is not
going to "carry a load", whatever the renders look like.

The second lists each port, interface and physical property: a met one at
`DEBUG` (hence `-v`) and one that is not as `Qualification failed: ...: requirements:
<section>: <name>: <required>: <found>`. A requirement on something PartCAD
cannot find out — a mass with no density to work it out from, an assembly one of
whose parts weighs nothing known — fails as "not known". Report it that way; it is not met as
far as anybody can show.

A printed part (`manufacturing: method: additive`), and an assembly of them, is
also told how the print goes (`pc --no-ansi qual test -f print <object> 2>&1`):
`printability` fails a wall thinner than the printer's `lineWidth`, which is
missing from the print, and warns of an overhang that needs support or a bridge
that sags past what the part's material states (`fff: maxOverhangAngle:`,
`maxBridge:`), each in the orientation `fff:` names; `print-time` says how long
the part's program takes -- PartCAD's own route, or a slicer package's where the
part names one -- at the printer's stated `feed`, `travel`, `acceleration` and
`jerk` (no heating), and fails only above a stated `maxMinutes`. Neither assumes a figure: a part to be made whose printer or
material leaves one out fails `not checked: ...` or `not timed: ...`, naming it
-- report that as missing data to ask the user for, not as a defect of the
design. Neither applies to a part that is `manufacturable: false` or bought. A requirement that the part "prints without support" or "prints in
under an hour" takes these verdicts as its evidence; say that the time is
PartCAD's estimate, not a slicer's.

## 3. Run the simulations

Where the object declares any (`multibody:`; without one the command is refused), run
`pc cae multibody` as well as `pc qual test`, every time, even though `pc qual test`
already ran the same simulations as its `multibody` check: that check gives a verdict, and this
gives what happened.

```sh
pc --no-ansi cae multibody <object> --json 2>&1               # a part, an assembly or a scene
```

Simulations (`multibody:`, or an older `qual: sim:`) are declared by a part, an
assembly or a scene, and `pc cae multibody` takes all three. A sketch has nothing to simulate.

Every simulation runs and its `validation:` is evaluated, criterion by
criterion: `validation.criteria` in the `--json` says of each whether it holds and
what it read (`reads`), so report which claim failed. A simulation
that names a feature is evidence for that feature, and `--json` gives what
happened (`before`, `after`) as well as the verdict — read it, because a
validation can pass for the wrong reason. A run that could not be made (no
simulator imported, no container runtime) is not evidence either way: say so.

A simulation naming a feature the requirements do not declare is a
mistake `pc qual test` already reported; mention it.

Run the scenarios of every other analysis it declares the same way - an assembly may
declare a flow, `cfd:`, and a part any of them - for the same reason -- `pc qual test`'s `fea`, `dynamic`, `thermal` and `cfd` checks give
the verdict, and this gives what each scenario found:

```sh
pc --no-ansi cae <analysis> <object> 2>&1                 # every scenario; -f <scenario> for one
pc --no-ansi cae <analysis> <object> --json --whole       # the same with every number; --json alone is the findings
```

once for each of `fea`, `dynamic`, `thermal` and `cfd` that the object declares
(read in §1), and not for one it does not.

A printed part with a `warpage:` section is held to its design's tolerance by the
`warpage` check, on the same terms: `pc --no-ansi cae warpage <part> --json` lists
how far each face and edge comes out. It covers warping and shrinking only, and
was agreed to before §2's `pc qual test` started it. A printed part without the
section is not checked: offer it, and do not start it unasked.

A scenario that names a feature is evidence for it: no findings says the
implementation saw nothing wrong under exactly those conditions, and the log
carries what it measured (a peak stress, a first frequency, a temperature) --
read that against the feature's sentence, since "holds 2 kg" is only shown by a
scenario that loads it with 2 kg. One that could not run is not evidence either
way: say so.

## 4. Look at it

Render from every angle a feature needs, with the ports and interfaces drawn —
a requirement about where something connects is checked by seeing it:

```sh
for view in front back left right top bottom iso; do
  mkdir -p /tmp/pc-validate/$view                   # -O expects it to exist
  pc --no-ansi design render -t png --view $view --with-all -O /tmp/pc-validate/$view <object>
done
```

(`-a` before `-t` for an assembly, `-S` for a scene, `-s` for a sketch.) View
every picture. Then look specifically
at what the features talk about: a feature about a face is checked from the view
that faces it, and a feature about a hole from along its axis
(`--viewport-origin X,Y,Z --viewport-up X,Y,Z`, see `/pc:des-render`). For an
assembly, `--with-internals` draws the ports of what is inside, which is how a
connection that came out wrong is found. Numbers are read off `pc info` (the
measured bounding box and volume) or a dimensioned drawing (`/pc:des-describe`),
never estimated from pixels.

A feature stated against another object — "the same shape as the original",
"interchangeable with the part it replaces" — is evidenced by reading the two
against each other rather than by looking at both:

```sh
pc --no-ansi compare --surface-distance 1 <other object> <object> 2>&1
```

It reports how their volumes and masses differ, and how far this object's
surface is from the other's, point by point, against the two tolerances added
up; it exits 1 when they are further apart than that. Quote the numbers.

## 5. For an assembly: how it is bought and how it is put together

```sh
pc --no-ansi bom <assembly> 2>&1
mkdir -p /tmp/pc-validate/instructions
pc --no-ansi instructions -t html --ignore-manufacturability -O /tmp/pc-validate/instructions <assembly> 2>&1
```

Read the bill of materials — what is in it, how many of each, what is bought and
from whom — and the instructions, step by step. Features about the product as
a whole ("uses only M3 fasteners", "assembled without glue", "fewer than ten
parts") are answered here rather than in a picture.

## 6. Judge, and report

One line per requirement:

| Requirement | Verdict | Evidence |
| --- | --- | --- |
| port `top` faces down | met | `pc qual test -f requirements` |
| `mass` < 0.5 kg | not met | 0.62 kg, worked out from the volume and PLA |
| feature `stands` | met | simulation `upright` validated; `after` shows a tilt of 0.3° |
| feature `m3-either-side` | met | top and bottom views show both counterbores |
| feature `survives-drop` | cannot tell | no simulation names it; needs an impact analysis |

- The measured requirements take `pc qual test`'s verdict, unchanged, and so does
  a feature that states conditions: name the scenario that ensures it, or say
  what the check says of why none does.
- A feature that is a sentence is **met** only when something you gathered shows it — a
  simulation that validated, a view in which it is visible, a line of the bill of
  materials, a step of the instructions — and the evidence column names which.
- **Not met** says what is wrong and where it shows.
- **Cannot tell** says what would settle it: a view, a simulation with a
  `feature:` naming it, an analysis.

End with the count (met, not met, cannot tell) and, for each requirement not
met, what in the design would have to change. Change nothing unless asked: this
skill reports. When the user asks for the findings to be left on the object, write
each one as a comment where it shows — `pc comment add <object> -m "<finding>"
--ref '<what it is about>'`, or the `comment_add` MCP tool — so that it is pinned
there in the IDE's 3D view. The same marks are on the IDE's Requirements tab, where
"Needs review" on a feature points here, with a button that copies this command.
