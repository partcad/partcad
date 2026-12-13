---
name: des-assy-gen
description: Generate a PartCAD assembly (an ASSY that composes parts with placement and/or mates) from a description, writing down what it is required to be, generating or reusing the component parts, settling the placements on temporary layout sketches that /pc:des-sketch-gen measures and validates, and validating the result with the PartCAD CLI - including measuring the placements again on the assembly's own projections. Use for /pc:des-assy-gen or when the user asks to generate or create an assembly, mechanism, or multi-part product.
---

# pc:des-assy-gen
Generate a PartCAD **assembly**: an `.assy` file that composes parts (and
sub-assemblies) into one product. The text after the command (`$ARGUMENTS`) is
the assembly description. *You* author both the ASSY and its component parts and
prove the whole thing **passes `pc qual test`**. There is no legacy `ai` assembly
pipeline — this capability is new.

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

What §3 writes is yours: the requirements this task introduces for the assembly,
from the description. An assembly that already declares `requirements:` comes
with them, and every part it reuses (§2) comes with its own: a part that does
not fit the assembly is replaced or regenerated, never required to be something
else. Add beside an assembly's own only what the description asks for and they
do not already say.

## 1. Decompose

`$ARGUMENTS` is the description. Break it into components and the
spatial/mechanical relationships between them: which parts, how many of each, and
how they attach to or move relative to one another. Clarify only load-bearing
ambiguities. Where nothing was put together — objects standing where they stand,
a room, a workcell, a world — the request is a scene, not an assembly: follow
`/pc:des-scene-gen` instead.

Where the components go is a set of dimensions as much as a part's size is:
the gap between two parts, the pitch of a row of them, how high a shelf sits,
how far a bracket stands in from an edge. Note every one the description or a
reference gives; §3 settles them on sketches before any of them becomes a
`location:`.

Keep apart what the *product* is required to be — what it does, what it mounts
to, how heavy it may be, what it must be made of or assembled with — from the
decomposition, which is your design. The first is written down in §3 as the
assembly's `requirements:`. A component that the description asks things of
directly ("a lid that snaps on") gets those as requirements of its own when
`/pc:des-part-gen` generates it.

## 2. Inventory or generate the parts

First ask, once, whether an IDE is watching, as `/pc:des-part-gen` §2 does:

```sh
pc --no-ansi ide state > /dev/null   # fails saying no PartCAD IDE is running when there is none
pc --no-ansi list parts              # what already exists to reuse
```

If one is, everything this run produces is shown in the IDE's 3D view as it
takes shape: each part it generates (`/pc:des-part-gen` §7), then the assembly
(§6).

Reuse existing parts; generate any missing component with the `/pc:des-part-gen`
flow. Each part must pass `pc qual test` on its own before you compose it, and name
the material it is made of (`/pc:des-part-gen` §5): the assembly's mass is its
parts' added up, and a part with none is simply left out of the sum.

Two properties of a part decide how it may be used here:

- **`private: true`**: the part is its package's own. An assembly in *another*
  package cannot link it, alias it or enrich it - the link is refused, naming
  the package it is private to - so reuse what that package publishes instead.
  Within one package, private parts are linked like any other.
- **`visual:`**: what a *picture* of the part draws in its place (see
  `/pc:des-part-gen` §5). It is placed, connected, tested, exported and simulated as
  itself; only the IDE's 3D view and `pc design render`'s pictures draw the visual. A
  part whose visual is larger or smaller than it can look wrong in a render
  while the assembly is right: judge placements on `--no-visuals` renders.

## 3. Author the ASSY

### First, lay the placements out on sketches

Before writing any placement, run `/pc:des-sketch-gen` §3–§8 on **layout
sketches** (its §9): `<name>/layout-top`, the footprint, and an elevation —
`<name>/layout-front` or `<name>/layout-right` — for whichever views carry the
placements the description, a reference picture or a model of the product gives.

- **The targets are the placement dimensions** — centre to centre, the gap
  between two faces, an offset from the base, a height — with their source and
  the two features each is measured between. Normalize the input as
  `/pc:des-sketch-gen` §4 says: a photo of the product is a 3D projection, a STEP of
  the whole of it is projected with `pc adhoc render part`.
- **Draw each component as its outline in that view**, or at least its box:
  `pc --no-ansi info <part>` gives its `BoundingBox`, and the box is drawn where
  the part's *origin* is going, turned the way its `location:` will turn it. A
  part whose box starts at (−5, −5, 0) and whose origin goes to (40, 20) is a
  rectangle from (35, 15). Then the position the layout validates for each
  component *is* its `location:`, not a number to be worked out again.
- Render with both projections, reconcile them and measure the gaps and
  pitches between the outlines with `measure.py` (in the `/pc:des-sketch-gen`
  skill's directory; its §5.2 and §7), and iterate until every one is within
  tolerance. Write the `location:` values
  from the layout's constants.

A layout is worth drawing even where the components end up joined by
`connect:` (§5): the connected result has to land where the layout says, and §6
measures that it does.

### Then write the ASSY

Scaffold (this creates the empty file and the `assemblies:` entry), then write
`<name>.assy`:

```sh
pc --no-ansi add assembly assy <name>.assy
```

Scaffold a new assembly only. For one `partcad.yaml` declares already, skip `pc
add assembly`: it writes a whole new declaration over the old one, and the
assembly's `requirements:` go with it. Rewrite its `.assy`, and change its
declaration in place.

An ASSY file is a tree of nodes under `links:` (reference: PartCAD "Assembly YAML"
docs, `docs/source/assy.rst`).

**Container — the top level, and any grouping node:**

```yaml
name: <optional>
description: <the description>
location: <optional [[x,y,z], [ax,ay,az], angle_deg]>
links:
  - <node>
  - <node>
```

**Part node** — places a part; use **exactly one** placement method:

```yaml
# explicit placement (translation, then rotation of angle_deg about the axis):
- part: <part-in-this-package  or  //package:part>
  name: <optional instance name>
  location: [[x, y, z], [ax, ay, az], angle_deg]
```

```yaml
# OR connect by ports (no interface mating):
- part: <...>
  connectPorts:
    with: <this part's port, if it has more than one>
    name: <target instance already in the assembly>
    to: <target port, if the target has more than one>
```

```yaml
# OR connect by interfaces (universal mating):
- part: <...>
  connect:
    with: <this part's interface, if more than one>
    name: <target instance already in the assembly>
    to: <target interface, if more than one compatible>
    # optional disambiguation: withInstance / withPort / toInstance / toPort
```

`location`, `connectPorts`, and `connect` are **mutually exclusive** — pick one
per node. `with` names the interface/port on the part being added; `to` names it
on the part already in the assembly.

Both `connectPorts` and `connect` also take two optional sections that describe
the connection rather than place it:

```yaml
- part: <...>
  connect:
    name: <target instance already in the assembly>
    comment: <free form context for a human or an LLM; never parsed>
    how:
      stage: <label; consecutive nodes sharing it are connected at the same time>
      pushForceMin: <force in N the part stays pressed against the target with; with a negative moveZ (an overlap: the parts deformed from their designed shape), they are expected to overlap that far>
      pushForceMax: <force in N, default 5>
      pushDistance: <staging distance in mm; default 1.5x the part's length along the interface Z>
      turnDirection: <cw (default) or ccw>
      turnTorqueMax: <torque in N*m, default 0>
      threadStep: <lead in mm per full turn, default 0.00>
      holdWith: <interface(s) to hold the part being added by>
      holdWithInstance: <instance(s) of holdWith>
      holdWithForceMin/Max: <force in N to hold it with, default 3/7; holdWithForce sets both>
      holdTo: <interface(s) to hold the target by>
      holdToInstance: <instance(s) of holdTo>
      holdToForceMin/Max: <force in N to hold the target with, default 3/7; holdToForce sets both>
```

`pushDirection` is not a field: it is deduced from the interfaces (an
interface's +Z points into the object it belongs to, which is the way an
incoming part travels) and reported with the rest.

It matters beyond the picture: `pc qual test`'s `insertion` check sweeps every
connected link along its push direction, from outside everything placed before
it, and reports what it would run into. So the order of `links:` is the build
order -- a board after the walls, a screw after the lid is on, is a finding --
links that go in together share a `how: stage:`, and a target port whose +Z
points out of its object makes the incoming part come in through it. Something
that has to go in as one piece (a board on its carrier) is a declared
sub-assembly, placed by one link.

Everything that is **required** to perform the assembly must be codified in
`how` and the other fields — never only in `comment`, which no tool reads. The
`hold*` fields default to the `connect:` section of the part or assembly
definition in `partcad.yaml`:

```yaml
parts:
  <name>:
    type: step
    connect: # (optional) what this part contributes to every connection
      hold: <interface(s) to hold it by>
      holdInstance: <instance(s) of hold>
      holdForceMin/Max: <force in N; holdForce sets both>
```

`threadStep` defaults to the thread of the interfaces being connected, declared
once on the interface that introduces it:

```yaml
interfaces:
  m3:
    threadStep: 0.5   # inherited by every interface that inherits m3
    selfScrew: false  # true when it cuts its own thread instead of matching one
```

Two connected interfaces must agree on `threadStep` unless one declares
`selfScrew`. Run `pc qual test <name>` to check that: it fails an assembly whose
instructions contradict themselves — a mismatched thread, or a `*Min` above its
`*Max` — and passes one that takes every default.

**Sub-assembly node** — identical to a part node but with `assembly:` instead of
`part:`, and it may carry its own nested `links:`.

Prefer `connect`/`connectPorts` when the parts define interfaces/ports; otherwise
use explicit `location`. Work in millimeters and degrees.

**Do not guess the names** `with:`, `to:`, `withInstance:`, `toInstance:`,
`withPort:` and `toPort:` take. Ask each part what it has, and read the exact
spelling out of the log:

```sh
mkdir -p /tmp/pc-render                                  # -O needs the directory to exist
pc design render -t png -O /tmp/pc-render --with-all <part>
```

That draws every port of the part with its name, and every interface instance
with a line out to the ports that belong to it — and lists all of them in the
log, under the `N port(s) drawn on the projection:` line, which is the list to
copy from. `pc info <part>` reports the same names as text.

Then mark the assembly **not manufacturable** in `partcad.yaml` (it is generated,
not a catalog item) so `pc qual test` passes:

```yaml
assemblies:
  <name>:
    type: assy
    path: <name>.assy
    manufacturable: false
```

Then write down what the product is required to be, on the same declaration —
beside whatever it requires already, which stays as it is written (see "The
requirements are not yours to change" above):

```yaml
assemblies:
  <name>:
    requirements:
      features:                       # what the product has to do, a name and a sentence each
        tool-free: Assembled without tools: everything snaps or slides together
        fasteners: Uses M3 fasteners only
        stable: Stands on a desk without tipping when the lid is open
      interfaces:                     # how it mounts to what is outside it, where the description says
        //pub/std/...:<interface>: null
      physics:
        mass: "<1.5"                  # kg: the sum of what it holds
```

- **`features:`** carries most of it, stated the way the user stated it. The
  ones about the product as a whole — what it is made of, how it goes together,
  how many parts — are read off the bill of materials and the instructions by
  `/pc:qual-test`, so state them in words those can answer.
- **`ports:`** and **`interfaces:`** are what the assembly offers to whatever
  it is mounted to, which is what its `map:` externalizes (§5). Anything may be
  `null` — `[null, [0, 0, -1], null]` is "faces down, wherever it is" — and the
  middle element is the way a port faces, not a rotation axis.
- **`physics:`** — a mass requirement is checked against the sum of what the
  assembly holds, so every part in it has to state a mass or name a material
  with a density. Require only what the description bounds.
- A `qual: sim:` entry that demonstrates a feature names it with
  `feature: <name>`.

Leave out what nobody asked for: a requirement you invented is a design decision
written where nobody will question it.

Do not add a `manufacturing:` section: `assy` is the only method an assembly has
and it comes with the type. (`additive`/`subtractive`/`forming`/`sheet_metal`,
and `engraving`/`etching`, are ways of making a *part* and mean nothing here.)
Marking it manufacturable instead makes `pc qual test` require that every part in
it can be bought or made from a declared supplier — only do that when that is
true.

## 4. Group what repeats into sub-assemblies

An assembly of any size repeats itself, and a flat file hides that: a reader
cannot see that four of those brackets are the same bracket, PartCAD builds each
one from nothing, and the instruction book walks through the same six steps four
times.

So once the parts are in the right places, look at what recurs and give each
recurring group a name of its own. Name them `<product>/<piece>` — an object
whose name has a `/` in it is written into that sub-directory, so the pieces sit
together beside the thing they belong to.

```yaml
assemblies:
  gearbox/idler-stage:
    type: assy
    desc: One idler on its shaft, with the bearing either side
```

Three things follow from it, and they are the reason to do it rather than a
tidiness argument:

* **It is built once.** Every further use is a cache hit, and a change inside
  one piece rebuilds that piece rather than the product.
* **It is an object in its own right**, so it can be rendered, tested and
  inspected alone — which matters most when the whole product is too big or too
  slow to render at all.
* **The instruction book documents it once**, and says how many to make.

Judge the split by what the design actually repeats, not by carving the model
into even parts. A group that occurs once is not a piece; a group that occurs
eight times is, even if it is three parts.

A piece that exists only to build this product, and that nothing in another
package should place on its own, may say `private: true`: the product still
links it, and other packages build on the product rather than on how it happens
to be grouped inside, which leaves you free to regroup it later.

**Check the arithmetic**: the parts in each piece, multiplied by how many times
the piece is used, plus whatever is left loose, has to come to what you started
with. It is the cheapest test there is and it catches a piece that quietly
gained or lost a part.

## 5. Replace the coordinates with connections

A part placed by `location:` is a part nothing holds up. The file says where it
ended up, not what puts it there — so nothing can check it, an instruction book
can only say "at (144, 9.6, 0)", and moving anything means recomputing
everything downstream by hand. A part joined through its ports says the thing
that is true: *this* feature of it meets *that* feature of what it sits on, and
PartCAD works out the coordinates.

Convert in this order, and verify after each step (§6).

### Find the pairs by where the ports are

Two ports are a joint when they are at the same point. That is the whole test,
and it is the same test whatever the parts are:

* Compute every port of the part in the pose it is already in.
* Compute every port of the parts already placed.
* A pair at the same point, within a tolerance that reflects how the
  coordinates were written, is a joint.

**Do not derive port names from a part's name or its nominal grid.** A part
whose name says it is 2 by 2 may carry four ports on one face and one on the
other; a part with a hollow middle has ports round its rim and none inside.
Naming conventions are a convenience, not a contract — ask the part where its
ports are (`pc info <part>`, or read `implements:` out of its configuration) and
match on position.

### Grow the order; do not follow the construction order

A joint may only name a node placed before it, so the order the nodes are
written in decides how many of them can be joined at all. Written in the order
the thing is physically built, a whole first layer has nothing beneath it and
all of it stays on coordinates.

It does not have to be written that way. A part joins to what is under it *or*
to what is over it, and the second breaks the deadlock: place one part of the
first layer, add the part above that bridges it to its neighbour, and the
neighbour then joins upward into that bridge. So grow the order — take whatever
can be joined to what is already down, and only when nothing can, place another
part by coordinates and carry on. Break ties by the original order, so a piece
that needs no help still reads the way it was written.

### The first node needs no location at all

Neither coordinates nor a joint: it *is* the assembly's origin, and where that
goes is for whatever places the assembly to decide. Saying it twice is how the
two come to disagree.

That moves the assembly's frame onto that node, so **whatever places the
assembly has to take up the difference** — by the offset the node used to sit
at, turned the way the assembly is turned. An assembly whose parts are all
placed against one shared grid is the exception: leaving its first node's
coordinates out moves that node and nothing else.

### A turn is a difference, not an orientation

When a part is joined to one that lies a different way, the joint carries the
difference between the two — not how either of them lies on its own. A part
turned a quarter turn, sitting on another turned the same quarter turn, is not
turned relative to what it sits on and the joint needs no turn at all.

Getting this backwards is the most expensive mistake in the conversion, because
the result still *builds*: the part lands one feature away, which looks like a
near miss rather than a wrong rule.

Where a joint does need a turn, prefer a port pair that does not: parts usually
meet over several features, and a pair that lies square avoids the question
entirely. Take the turned pair only when it is the only one.

### Let sub-assemblies join each other

A port inside a sub-assembly is the sub-assembly's own business until it says
otherwise. `map:` is how it says otherwise — a name of its choosing against the
node inside it, the interface that node implements, and the instance:

```yaml
assemblies:
  gearbox/idler-stage:
    type: assy
    map:
      shaft-out: [bearing-b, //pub/std/bearing:bore, outer]
```

The interface is not renamed — it is a contract — but the instance name is the
piece's to pick. The parent then connects to `shaft-out` like any other port.
The map does not reach inside a sub-assembly of a sub-assembly: that one
externalizes what it wants seen, and this one maps *that*. A boundary is crossed
one object at a time, which is what keeps a piece free to be rearranged inside
without breaking what connects to it.

Note that a sub-assembly is joined through a port of a *part* inside it, and
that part may lie differently from the sub-assembly itself — in which case the
joint turns the whole piece by the difference. The rule above applies unchanged;
it is just easier to miss one level up.

### When a part has no port where the joint is

Leave it on coordinates and say why. A joint through an interface a part has not
got is not a joint, and one through a port in the wrong place is a joint that
lies — it will place something silently wrong, which is worse than coordinates
that are merely silent.

Then fix it where it belongs: a part missing a mating feature it really has is a
gap in the package that serves the part, not something to work around in the
assembly. Report it to that package's repository or fix it there, and the
assembly gets shorter for free.

A part that is a standard part under a name of its own (an `enrich`, such as a
leg cut from a post) has the standard part's ports. Where the joint is *near*
one of them rather than on it, give it a name of the leg's own with `map:`
instead of declaring a new port by coordinates: `{port: <its port>, moveX: ...,
turnZ: ...}`, in the frame of that port, written in terms of the enrich's `with`
values where it depends on them (`"%length * 25.4%"`). See "New names for what
an object has" in the configuration docs.

### Do not predict a mate; try it

Where a joint comes out wrong and the geometry says it should not, stop
reasoning about the kernel's mate arithmetic and ask it. Build a throwaway
assembly holding every hypothesis — each candidate port of the part, against
each candidate port of the target, at each candidate turn — beside the same part
placed by the coordinates you are trying to reproduce. Instantiate it once and
read back where everything landed. Whatever matches the reference is the answer.

It costs one instantiation and it is not a guess. Two of the conversions this
guidance came from were settled this way after several rounds of plausible
reasoning had each produced a different wrong answer.

## 6. Validate, render it from several angles, iterate

```sh
pc --no-ansi qual test <name>             # build gate: geometry instantiates, and the requirements are met
```

Its `requirements` check holds the assembly to the `ports:`, `interfaces:` and
`physics:` written down in §3 and says which one is not met and what it found;
`pc --no-ansi -v qual test -f requirements <name>` lists every one. The features
are yours to check, against the views below.

### Prove each step changed nothing

Grouping into pieces and replacing coordinates with joints are both supposed to
leave the product exactly as it was. Neither announces it when they do not: the
assembly still builds, still renders, and a part one feature out of place looks
like the design.

So compare, rather than look. Instantiate the assembly before and after, walk it
down to the parts, and check every part is the same part at the same place. No
CLI command prints that — `pc info <name>` gives the configuration, the ports and a
hash of the source, which changes when the file is rewritten however little the
geometry moved — so walk the tree yourself:

```python
import asyncio, json, sys
import partcad as pc
from partcad.geom import Location

ctx = pc.init(".")
assembly = ctx.get_assembly("//<package>:<name>")
asyncio.run(assembly.do_instantiate())

def placed(location):
    """A child's placement as a Location, whichever way it is written."""
    return location if isinstance(location, Location) else Location(location)

out = []
def walk(node, where):
    for child in node.children:
        item = child.item
        here = where * placed(child.location)       # where the child is in the world
        if hasattr(item, "do_instantiate"):         # a sub-assembly, which is lazy
            asyncio.run(item.do_instantiate())
            walk(item, here)
        else:
            out.append([item.name, repr(here)])
walk(assembly, Location([[0, 0, 0], [0, 0, 1], 0]))
json.dump(out, open(sys.argv[1], "w"), indent=1)
```

`a * b` is `b` placed inside `a`, so each part comes out where it is in the
world, however deep it sits.

Run it against the tree before the change and after it, and diff the two.

A render is not the check. Two drawings of an assembly with one part moved are
nearly identical pictures, and anti-aliasing alone will differ between two runs
that are geometrically the same — so a pixel diff answers a question you did not
ask. Compare the placements.

Two cautions from doing this badly:

* **Compare in world coordinates once a frame has moved.** Dropping the first
  node's location moves the assembly's own frame, so every part inside it
  "differs" while the product is untouched. The walk composes the transforms
  down through the tree — rotations included — so compare where each part ends
  up in the end, and never a child's own `location`, which is relative to its
  parent.
* **Compare as a multiset, not pairwise.** Sorted lists of *(part, position)*
  shift wholesale when one entry changes, so a single misplaced part reads as
  dozens of differences and buries what actually moved.

Expect zero. A conversion that moves one part has a bug, not a rounding
difference.

That gate passes for an assembly whose parts are all in the wrong place, so the
design is decided by looking at it — and one picture cannot decide it. An
assembly is judged on *where* its components are, and position along the viewing
direction is precisely what a projection collapses: a part offset into the
screen, mirrored, or turned a quarter turn sits perfectly in the one view that
hides the error. Render **four** — `front`, `top` and `right` to place things in
all three axes, `iso` to see the product whole. A rendered file is named after
the object, so give each view a directory of its own or they overwrite each
other:

```sh
for view in front top right iso; do
  mkdir -p /tmp/pc-render/$view                     # -O expects it to exist
  pc --no-ansi design render -t png --view $view -O /tmp/pc-render/$view <name>
done
```

Each view directory gets `<name>.png` plus one file per sub-assembly, since a
sub-assembly is an object in its own right. View all four of `<name>.png` — and
the sub-assemblies' own views when a nesting is what went wrong — and check
against the decomposition from §1:

- every component is there, as many times as it should be, and nothing else is;
- each one is where it belongs in all three axes — a placement is only confirmed
  by two views that share no viewing direction, and by measuring it (below);
- each one is oriented as it belongs, including where a symmetric part hides it:
  a flipped bracket reads the same from the front and differs from the top;
- nothing interpenetrates that should not, and nothing floats where it should
  seat — a gap and a contact look alike from the front and separate from the side.

Add `back`, `left` or `bottom` when a component stays hidden behind another in
all four, and `--viewport-origin X,Y,Z` / `--viewport-up X,Y,Z` to look along a
joint no named view shows. `/pc:des-render` covers these options in full.

Where a component is in the wrong place and the ASSY uses `connect:` rather
than `location:`, the views tell you *that* it is wrong; *When a connection
comes out wrong*, below, tells you *why*.

### Measure the placements

The PNGs show where things are; the layout's numbers are measured. Render the
views the layout covered as SVG and measure them with `measure.py`, in the
`/pc:des-sketch-gen` skill's directory:

```sh
for view in top front; do                          # the polygonal projection: a whole assembly is cheap in it
  mkdir -p /tmp/pc-render/svg/$view
  pc --no-ansi design render -t svg --view $view --no-reproducible --no-credit -O /tmp/pc-render/svg/$view <name>
  python3 <the /pc:des-sketch-gen skill's directory>/measure.py svg /tmp/pc-render/svg/$view/<name>.svg
done
```

Where a part declares a `visual:`, these SVGs draw the visual; add
`--no-visuals` to measure the part itself, which is what the layout placed. A
render is one layer, and `measure.py` reads all of it: render what you measure
without `--with-ports` or `--with-interfaces`, which it cannot tell from the
parts (an export can, but takes no `--view`).

A whole assembly is a crowded drawing. To measure between two components,
render only those two — `--filter '[<a>, <b>]'` (`/pc:des-render` §8), into a
directory of its own — so every edge measured is attributable to one of them.
Render that pair with both of PartCAD's projections and reconcile them, as
`/pc:des-sketch-gen` §5.2 says. A pair at a time is also what keeps the exact
projection cheap: on a whole large assembly it takes minutes and can fail
outright.

```sh
D=/tmp/pc-render/svg/top-<a>-<b>
mkdir -p $D/polygonal $D/exact
pc --no-ansi design render -t svg --view top --no-reproducible --no-credit -O $D/polygonal --filter '[<a>, <b>]' <name>
pc --no-ansi design render -t svg --view top --reproducible --no-credit -O $D/exact --filter '[<a>, <b>]' <name>
python3 <the /pc:des-sketch-gen skill's directory>/measure.py compare $D/exact/<name>.svg $D/polygonal/<name>.svg
```

The walk above gives each part's place in the world, composed down the tree;
compare those with the layout's origin positions as well. The projection is what measures a *gap*,
which depends on the parts' shapes as much as on where they are.

Every row of the layout's table has to be within its tolerance on the
assembly. One that is not is a placement to correct from the error, the way
`/pc:des-sketch-gen` §8 reads it — and, under `connect:`, a port in the wrong place
on a part (the next section) rather than a number to adjust in the ASSY. An
error in PartCAD itself rather than in the ASSY is `/pc:sys-issue-report`.

### When a connection comes out wrong

A part in the wrong place tells you *that* a `connect:` is wrong, not *why* —
ports and interfaces are not geometry, so nothing about them is on the plain
render. Draw them:

```sh
mkdir -p /tmp/pc-render/ports
# Every port of every part. Add --with-interfaces for each interface joined to
# its ports, or --with-all for both.
pc --no-ansi design render -t png --view iso -O /tmp/pc-render/ports --with-ports <name>
```

These write `<name>.png` like any other render, so an overlay needs a directory
of its own or it lands on top of the plain views from above — and `--no-ansi`
because the port names are reported on stderr, which is half of what makes the
picture readable.

On an assembly these walk everything inside it and place each child's ports
where the assembly put the child, so both ends of a connection are on one
picture. Each port is a coordinate frame whose **long arrow is `+Z`** — the
direction a part travels along when it is connected through that port — and each
is named `<part-instance>:<port>`.

Being a frame rather than geometry does not exempt it from what §4 is about: one
projection still collapses the axis a port is offset along, so two frames a
millimetre apart along the line of sight are drawn one on top of the other. When
the `iso` view leaves that ambiguous, render the overlay from the same four
views the geometry was checked from.

Read the picture:

- **Connected as intended**: the two frames coincide and their `+Z` arrows point
  in **opposite** directions.
- **A fixed gap between the two frames**: the connection resolved, but one of
  the parts places that port wrong. Fix the part's `implements:`, not the ASSY —
  and use `/pc:des-interfaces-add` for that.
- **Frames coincide but the part is rotated**: the ports met and the roll (their
  `X` axes) is what disagrees, or the wrong instance of a symmetric interface was
  picked. Pin it with `withInstance:`/`toInstance:`.
- **The part did not move at all**: the `connect:` named something that does not
  exist or is ambiguous. The log lists every port drawn, with its exact name —
  compare it against what the ASSY says.
- **Two parts connected through the wrong pair**: `--with-interfaces` shows
  which ports each interface instance owns, which is what a `connect:` selects
  by. If a bolt pattern shows up as four separate instances rather than one with
  four ports, the interface is declared wrong.

Iterate on the `--with-ports` render, not the plain one, for as long as a
connection is the thing being fixed. A part whose own port is in the wrong place
is fixed in the part, not in the ASSY — render that part on its own with
`--with-all` (`/pc:des-interfaces-add` covers reading it) before touching the
assembly that uses it.

Then adjust the placements or mates, re-test, and re-render. Iterate until every
view matches. `pc ide view <name>` gives an interactive view.

### Show each version that renders

Under an IDE (§2), show the assembly in its 3D view at every step where it
passes the basic checks: it builds (`pc qual test` finds nothing wrong with its
geometry; a requirement not met yet does not count against it) and the four
views above rendered without an error. That is the first ASSY that does, each
regrouping into sub-assemblies (§4), each coordinate replaced by a connection
(§5), and every fix after that. Do it right after the renders, before you
compare anything:

```sh
pc --no-ansi ide view <name>
```

Add `--design-3d` to the first show of the run, if no part was shown before it,
to bring the 3D tab forward; after that, leave the viewer on whatever tab the
person has chosen. The 3D view turns the model on its own (its Animate box is
on by default wherever there is a graphics card), keeps the angle the turn had
reached from one object to the next, and brings the camera in or out over a
second until each fits. So the person watching sees each generated part take
shape, then the assembly come together and settle, on one continuous turn. A
name shown again is fitted only while the view's Auto-fit box is ticked (the
default); someone zoomed in unticks it, and their view stays as they set it.

Show only what passed. A version that does not build or render stays off the
screen, so the view always holds the last version that worked. The show is for
the person, not a check: the four PNGs and the placement comparison above
still decide whether the design is right. If a show warns that no IDE was
detected, the window has been closed, so stop showing.

## 7. Make it ready to simulate

An assembly that looks right in every view can still tip over, slide apart or
sink, and nothing above notices. `pc qual test --simulation` places it in a world, runs a physics
engine and checks a claim about what happens; what it needs from you are the
facts the engine cannot guess.

**Weigh it.** `pc --no-ansi info <name>` adds up `MassProperties` over the
parts — the total `mass` (kg), the combined `centerOfMass` (mm) and the inertia —
and names any part whose mass is not known. Check the total against the real
product, and that the centre of mass is where it has to be: over the footprint
of whatever it stands on, and low for anything that must not tip. Fix a wrong
mass in the part (`/pc:des-part-gen` §6), not by stating one on the assembly.

**Put it on the floor.** A scene's floor is the plane z = 0, and the default
scene places the assembly's origin there. Built from parts whose base is on
z = 0 it needs nothing; whatever reaches below z = 0 needs an `offset:` that
lifts it by exactly that much — more and it starts with a drop, less and it
starts inside the floor.

**State the claim the description makes.** When the user's intent is physical —
it stands, it does not tip, it floats, it holds a load — write it as a
`qual: sim:` with a `validation:`:

```yaml
dependencies:
  sim-mujoco:   # PartCAD implements no simulator; this package is MuJoCo's
    type: git
    url: https://github.com/partcad/partcad-sim-mujoco.git
    track: main
    revision: <the commit `pc add dep` / `pc update` wrote>

assemblies:
  <name>:
    qual:
      sim:
        stands:
          desc: Set down on the floor, nothing slides, sinks or tips over
          feature: stable                        # the feature of its requirements (§3) this demonstrates
          path: sim-mujoco:mujoco
          offset: [[0, 0, 10], [0, 0, 1], 0]   # only if it reaches 10 mm below z = 0
          validation: |
            all(
                max(abs(a - b) for a, b in zip(after["bodies"][n]["pos"], before["bodies"][n]["pos"])) < 5.0
                and abs(sum(a * b for a, b in zip(after["bodies"][n]["quat"], before["bodies"][n]["quat"]))) > 0.996
                for n in before["bodies"]
            )
```

Add the dependency with `pc add dep sim-mujoco https://github.com/partcad/partcad-sim-mujoco.git`
rather than by hand: it writes `track: main` and pins `revision:` to the commit
`main` is at now. Loading never moves that pin; `pc update` does, when the user
wants what is newer.

`before` and `after` give every body's `pos` (mm) and `quat` (`w x y z`) at the
start and the end of the run, ten seconds by default. This one says no body
moved more than 5 mm or turned more than 10° (`|q₀·q₁| > cos 5°`). Put each
threshold between what settling does — a millimetre or so of contact softness —
and what failure does: a part that falls moves its own size. The other claims
are the same pattern:

- *it floats*: in a scene filled with water (below), every body rises —
  `min(after[...]["pos"][2] - before[...]["pos"][2] ...) > 20.0`. The water has
  no surface, so a floating body rises for as long as the run lasts.
- *it holds a load*: add the load as a part that states its `mass`, placed where
  it bears, and claim that nothing moves.
- *it falls*, *it slides off*, *it sinks*, where that is the point: the opposite
  inequality.

When a claim fails, fix the design, not the threshold.

**What holds it together.** Everything in an assembly is attached: a part placed
by `location:`, or by a `connect:` that keeps no freedom, is welded to what holds
it, and welded parts are one rigid body. A connection is a **joint** — its child a
body of its own — only where a `motion:` keeps a freedom: on the interface
(`/pc:des-interfaces-add`), on the mating, or on the connection (`connect: {motion:
revolute}`; `motion: fixed` locks one). So a cantilever stands, and a hinge swings
only where it is declared. When what you were asked for is an arrangement rather
than a product — a stack of blocks, a workcell — declare it under `scenes:`
instead, where every element is a free body, with the same `qual: sim:`, and run
it with `pc qual test --simulation <name>`. `/pc:des-scene-gen` is the flow for that.

**Name the joint the mechanism has.** One `type` per physical joint:

| The mechanism | `motion:` |
|---|---|
| a hinge, a wheel on its axle | `revolute`; a stop on one side is `limits: {upper: 30}`, none at all is no range |
| a slide, a carriage on a rail | `prismatic` |
| a shaft that turns and slides in a plain bore | `cylindrical` |
| a nut on a thread | `screw`, with the interface's `threadStep` |
| a cardan joint, a two-axis gimbal | `universal` |
| a ball and socket | `ball`, bounded by one angle: `limits: {upper: 30}` |
| a puck on a table, a part sliding in a plane | `planar` |
| a part that rests on another and is not held | `floating`: a body of its own |

Not `continuous`, which is a deprecated spelling of a `revolute` with no bounds.
A set of freedoms no physical joint has — an XY stage's two moves, three turns each
with its own range — is a *composite*: model the body it leaves out (the stage's
carriage, the gimbal's ring) as a part, joined by native joints. `pc --no-ansi
info -a <name>` lists the joints with the `type` each one is.

**Choose what the engine writes.** MuJoCo (`sim-mujoco`) writes every type.
Gazebo (`sim-gazebo`) refuses `cylindrical`, `planar` and composites, and cannot
state a ball's bound. A URDF export (`pc design export -t urdf`) refuses `cylindrical`,
`screw`, `universal`, `ball` and composites; for a URDF read only for its
kinematics (ROS, MoveIt) the export's `composites: massless` writes them through
links with no mass, which simulators drop. A claim that must run in Gazebo, or a
robot that must be a URDF, is built of the types those write — a cylindrical
pair as a sleeve on a `revolute` and a carriage on a `prismatic`.

**Where the joint starts.** `toParams` on the connection is where it starts, and
the parameter at zero is its zero: the assembly is drawn there, and a simulation
starts the mechanism there.

**Under water, in the air, off Earth.** The default scene is Earth's gravity in a
vacuum. Anything else is a scene that says so, which the `qual: sim:` names with
`scene: :<scene>`:

```yaml
scenes:
  underwater:
    type: assy
    path: underwater.assy
    medium: //pub/std/manufacturing/material/fluid:seawater   # or fluid:water, fluid:air
    gravity: [0, 0, -9.81]   # m/s^2: Moon -1.62, Mars -3.72, orbit 0
    parameters:
      subject: { type: string, default: <name> }      # pc qual test --simulation sets this
      subject_kind: { type: string, default: assembly } # or part, or scene
```

```yaml
# underwater.assy -- it places the subject itself, so the qual: sim: entry has no offset:
links:
  - {{ param_subject_kind }}: "{{ param_subject }}"
    name: subject
    location: [[0, 0, 100], [0, 0, 1], 0]
```

**Run it:**

```sh
pc --no-ansi qual test --simulation <name>             # every claim; exits non-zero when one fails
pc --no-ansi qual test --simulation --json <name>      # what the engine reported, before and after
pc --no-ansi qual test <name>            # runs the same claims as its `sim` check
```

## 8. Finalize

Summarize the structure — parts, sub-assemblies, key placements with the
layout's table (target, measured on the assembly, error), total mass and what
`pc qual test --simulation` found — and how to view it (`pc ide view <name>`, which under an
IDE is what is already on screen, or `pc design render -t png --with-all <name>` for a
picture with the connection metadata on it). Offer `/pc:qual-test <name>` (an
assembly) for a verdict on every requirement, the features included: it reads
the bill of materials and the assembly instructions as well as the renders.

Remove the layout sketches — their declarations and their files
(`/pc:des-sketch-gen` §9) — unless the user wants them kept, and then mark them
`private: true`: they are this assembly's working, not something to build on.
Say which parts are drawn as a `visual:`, and which objects are private.

Say what is still placed by coordinates and why, one reason per case. "The rest
use `location:`" tells the next reader nothing; "these four sit where nothing
below them carries a port, and that part's package declares none on that face"
tells them where to look and what would remove it. An assembly that is honest
about its remaining coordinates is one somebody can finish.

For an assembly whose connections are worth keeping a picture of, declare the
drawing as a file type so `pc design render` keeps it up to date along with everything
else:

```yaml
assemblies:
  <name>:
    render:
      svg-with-ports:
        package: //builtin/render
        path: render_svg.py
        extension: ports.svg
        with_ports: true
```

`examples/feature_interface` does this for a part and for the assembly it
belongs to.
