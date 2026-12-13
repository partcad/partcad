#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What each built-in qualification check is, when it applies, and what to do when it fails.

Written once, here, and read in two places that must not disagree: the IDE's
Qualification tabs, which show the entry of the check selected beside its verdict
(see 'partcad.qual.report'), and the documentation, whose list of checks
('docs/source/digital_thread/lifecycle/qualification_tests.rst') is generated
from this module, a section per subtype. A test keeps the two in step
('tests/partcad/unit/test_test_catalog.py'): every check in
'partcad.qual.registry' has an entry and nothing else does, and the page says
what 'rst()' writes.

    poetry run python -m partcad.qual.catalog --write    # after editing an entry

An entry is a title -- what the check asks, in a few words -- what it applies to,
and a text in a small markup both readers render the same way:

- blocks are separated by blank lines;
- a block starting with '### ' is a heading;
- a block of lines starting with '- ' is a list, an item continuing on lines
  indented by two spaces;
- a block between two lines of three backticks is code, in the language named
  after the first;
- anything else is a paragraph, its lines joined;
- inside a paragraph or an item, text between backticks is code.

Nothing else is interpreted, by either reader.
"""

import re
import sys
import typing

# The headings every entry is written with, so that the same question is found
# in the same place in each of them.
APPLIES = "When it does not apply"
FAILS = "When it fails"
SETTINGS = "Settings"


class Entry:
    def __init__(self, title: str, applies: str, text: str):
        self.title = title
        self.applies = applies
        self.text = text


TESTS: typing.Dict[str, Entry] = {
    "cad": Entry(
        "Builds",
        "every part, assembly, scene, sketch and interface",
        """
Whether the object builds: its script runs, its file reads, its assembly puts
together, and something comes out. It is the first question, and every other
check that looks at geometry takes it as answered - a check that finds no shape
to measure passes and leaves the failure here, so that one broken object is one
failure and not a dozen.

An interface has no geometry, so this is the one question it is asked: whether
its ports and everything it inherits, implements or mates with can be built. A
run that leaves this check out - `-f requirements`, `--topology` - asks nothing
of an interface.

### When it does not apply

Never: everything PartCAD tests is built first.

### When it fails

- `Failed to get the shape`: building it produced nothing. The reason is in the
  log above the verdict - the error the script raised, the file that could not
  be read or fetched, the link of an assembly that names an object nobody
  declares. Build it on its own to see it again: `pc --no-ansi info <object>`
  or `pc --no-ansi design render -t png <object>`.
- A verdict remembered from an earlier run is said again with "remembered from
  an earlier run": once the cause is fixed, `pc --cache-bypass qual test` asks again
  rather than reading the cache.
""",
    ),
    "manufacturability": Entry(
        "Can be made or bought",
        "every object that does not say `manufacturable: false`",
        """
Whether the object can be had: bought from somebody who sells it, or made by a
method it declares. It asks for exactly what `pc supply` would order and what
`pc instructions` would tell somebody to do.

- Every object has to be reproducible: one read from a file the package fetches
  (`fileFrom:`) has to pin the file with `fileHash:`, or name a vendor and SKU to
  order it by, so that it is known which bytes it is made from.
- A part is bought (`vendor:` and `sku:`, and a supplier that carries it) or made
  (`manufacturing:` with a `method:`). A part that is made needs a manufacturing
  tolerance, and the stock it is made from (`manufacturing: source:`) has to pass
  these checks itself. The `software:` it declares has to resolve, to the file
  that was meant.
- An assembly is either sold assembled (bought, and nothing inside it is looked
  at), or assembled: then every step has to be one somebody can follow - each
  item after the first says what it is joined to and how - and everything it is
  procured from has to pass these checks on its own.

### When it does not apply

An object that says `manufacturable: false` - a model of something somebody else
makes, an import kept as it arrived, a scene (which is not manufacturable unless
it says so). A sketch is checked for being reproducible and for nothing else.

### When it fails

- `It is not reproducible: ...`: pin the file with `fileHash:` (`pc add` writes
  one for an object it adds from a URL), carry the file in the package, or name
  a `vendor:` and `sku:`.
- `Cannot be purchased or manufactured`: add a `manufacturing:` section with a
  `method:` (see the `manufacturability-*` checks for each method), or a
  `vendor:` and `sku:` - or say `manufacturable: false` if nobody is going to
  make it.
- `No suppliers found` / `No suppliers provide the part`: name a supplier that
  carries it, or make it instead.
- `No manufacturing tolerance is specified`: give the part a `tolerance`, which
  a part that is made needs to be made to anything.
- `The stock '...' it is made from is not found` / `cannot be had`: fix the name
  under `manufacturing: source:`, or make the stock obtainable.
- `Step '...' can't be followed: ...`: give that link a `connect:` and say how it
  goes on - a `how:`, or a mating or an interface that says it.
- `Missing part or assembly '...' is referenced` / `Non-manufacturable ... is
  referenced`: what the assembly is made of has to exist and be manufacturable.

### Settings

`manufacturable:` on the object or its package; `vendor:`, `sku:`, `fileFrom:`,
`fileHash:`, `software:`, `manufacturing:` and the part's `tolerance`.
""",
    ),
    "manufacturability-additive": Entry(
        "Additive: a closed solid to print",
        "a part with `manufacturing: method: additive`",
        """
Whether a part to be printed can be: its declaration can be read, and what is
printed is a closed solid - a body with no open edges, which is what a slicer
needs to know what is inside it. What is printed is the design the part names
under `manufacturing: source:`, or the part itself where it names none.

### When it does not apply

Anything but a part, and a part made by any other method.

### When it fails

- `The additive declaration says ...`: the `fff:` printer has a key it does not
  take or a value it cannot read, a printer's setting is written directly under
  `manufacturing:` instead of under `fff:`, a cut's key is written on a printed
  part, or a `visual:` is written there rather than on the part itself; the
  sentence names which.
- `The design '...' it is printed from is not found`: fix the name under
  `manufacturing: source:`.
- `The design '...' is not solid` / `The shape is not solid`: what is printed
  has open edges - faces that do not meet. Close the model in the tool it comes
  from, or export it as a solid rather than as a surface.
- `Failed to get the shape`: it did not build; see `cad`.

### Settings

`manufacturing:` - `source:` (the design) and `fff:` (the printer: `toolAxis`
or `along`, `nozzle`, `filament`, `layerHeight`, `lineWidth`, `walls`,
`topLayers`, `bottomLayers`, `infill`, `infillPattern`, `feed`).
""",
    ),
    "materialize": Entry(
        "Made as it says it is",
        "a part with `manufacturing: method: additive`, `subtractive` (or `engraving` or `etching`, which are "
        "subtractive) or `forming` that names a `source:` and has a geometry of its own",
        """
Whether a part is what its machine makes by following its instructions: the
print its design's route deposits, what a router, a laser, a drill or a saw
leaves of its stock, what a mold gives back of its cavity. `pc design cam --materialize`
writes that into the part's own file; this asks whether the file - or a model
somebody drew, or an as-printed scan - still is it. Compared by volume and
extent, within the part's tolerance; a print may also match its outside (its
sections stacked up), which is what a part modelled solid is. A cut part or a
molding that is the right size is compared by shape as well, since a hole
moved across a plate changes neither: what either has that the other has not
may be no deeper than the tolerance anywhere.

A part that names several machines is held to what each of them makes, since
each is a claim that it could be made that way.

### When it does not apply

Anything but a part; a part made some other way or naming nothing it is made
from; and a part with no geometry of its own - no `type:`, no file yet - which
*is* what its machine makes. Nor a cut part that names no machine and no job,
which no machine makes anything of; or a router, a laser or a drill cutting a
part along its own geometry (no `instructions:`), which is then the design the
machine follows rather than a claim about what it leaves - a pocket leaves the
stock with the part taken out of it, and a profile leaves the part less what a
2.5-axis route cannot cut, which `pc design cam` warns about as it routes it.

### When it fails

- `It is not the size its machine makes it` / `It is not what its machine
  makes` / `It is not the shape its machine makes`: the file is from other
  settings, another design or another stock. The last says where the first
  difference found is, and how deep. Run `pc design cam --materialize` to write what
  the machine makes now, or fix the manufacturing settings.
- `It could not be compared with what its machine makes`: the boolean between
  the two failed; the sentence says why.
- `What its machine makes could not be worked out`: see `pc design cam` for the route;
  the sentence says why.

### Settings

`manufacturing:` - `source:`, `instructions:` and the machine's subsection;
the part's `tolerance`.
""",
    ),
    "manufacturability-subtractive": Entry(
        "Subtractive: cut from its stock",
        "a part with `manufacturing: method: subtractive`, or `engraving` or `etching`, which are subtractive",
        """
Whether a part to be cut out of stock can be: the machine sections can be
read, the stock is named, the part is a closed solid, and it lies inside its stock
with material to take away. Cutting removes material and never adds it, so a
part that sticks out of its stock cannot be cut from it. An engraved or etched
part is cut from its stock like any other, and is checked the same way.

### When it does not apply

Anything but a part, and a part made by any other method.

### When it fails

- `The subtractive declaration says ...`: asked first, and of a part however
  it is had, bought included: a `cnc:`, `laser:`, `drill:` or `cut:` section
  has a key it does not take, or a value it cannot read; the sentence names it.
- `The engraving declaration says ...`, `The etching declaration says ...`:
  asked first too, and either the part says something its method is not -- an
  engraving with no `depth:`, an etching with one, a machine other than `cnc:`,
  an `operation:` other than `engrave` -- which is corrected as the sentence
  says, or by saying `method: subtractive` for a cut of another kind; or its
  `cnc:` is not a section, or has a key it does not take or a value it cannot
  read, as for a subtractive part, and the sentence names it.
- `The subtractive declaration states no 'source', and it is built here: ...`
  (`The engraving declaration ...` or `The etching declaration ...` for a part
  that says so): name the stock the part is cut from under
  `manufacturing: source:` - or have it bought. A stock is used only to build,
  so a part that is bought may name none: one bought by its SKU passes this
  question, and one bought made to order from a manufacturer that cuts it from
  its own stock makes this check depend on
  `manufacturability`: it runs that check for the part, even where `-f` did not
  ask for it, and fails with what it found if no manufacturer would make it
  (`... finds it is not made: ...`). The sentence says why it is built here:
  marked "build" in Build vs Buy, an SKU no supplier carries, or nobody to buy
  it from at all.
- `It does not fit the stock '...': ... mm3 of it is outside`: make the stock
  larger, or place it so that it encloses the part.
- `The stock '...' is the same solid as the part, so nothing is cut from it`:
  `source:` names the part itself, or a copy of it; name the blank instead.
- `The shape is not solid`: close the model, as for `manufacturability-additive`.
""",
    ),
    "manufacturability-forming": Entry(
        "Forming: a closed solid",
        "a part with `manufacturing: method: forming`",
        """
Whether a part to be formed - moulded, cast, pressed - is a closed solid.

### When it does not apply

Anything but a part, and a part made by any other method.

### When it fails

- `The shape is not solid`: the part has open edges; close the model.
- `Failed to get the shape`: it did not build; see `cad`.
""",
    ),
    "manufacturability-sheet-metal": Entry(
        "Sheet metal: a flat blank and bends",
        "a part with `manufacturing: method: sheet_metal`",
        """
Whether a sheet metal part can be bent out of what it names: a blank that is
flat on both faces (`source:`), and a sketch of the bend lines (`instructions:`)
in which every line says its angle, its inner radius and which way it goes.
Both questions are asked every time, so one run says everything that is wrong.

### When it does not apply

Anything but a part, and a part made by any other method.

### When it fails

- `The sheet metal declaration states no 'source' (or 'instructions'), and it
  is built here: ...`: name the flat blank and the sketch of the bend lines - or
  have it bought. A part that is bought may name neither: by its SKU, or made
  to order from a manufacturer that cuts and bends it from its own sheet, and
  then this check depends on `manufacturability`, as
  `manufacturability-subtractive` does.
- `... is not flat on the bottom` (or `top`): `source:` has to be the flat blank,
  not the bent part.
- `... draws no bend lines`: the sketch has to draw each bend as a line; a layer
  can be picked with parameters (`bends;include=BEND_UP,BEND_DOWN`).
- `The bend drawn by the ... cannot be made: ...`: annotate the line with an
  `angle` above 0 and below 360 degrees, a `radius` above 0 (a bend, not a fold),
  and a `direction` of `up` or `down`.
""",
    ),
    "manufacturability-laser": Entry(
        "Laser: faces along or across the beam",
        "a part made by `method: subtractive` that names a `laser:` machine",
        """
Whether a laser cutting along the tool axis can make the part: every face has to
be either a wall along the axis or a face across it, and there has to be a wall
to cut. A laser cuts straight through, so a chamfer, a taper or a fillet that is
neither is not something it can make. Thickness, material and power are not
checked.

### When it does not apply

Anything but a part, a part made by another method, and a subtractive part that
names no `laser:` machine - a part that names no machine at all is taken to be
milled.

### When it fails

- `A laser cutting along ... cannot make it: N of its faces are neither along
  ... nor across it`: remove the faces at an angle (the worst is named), or set
  `toolAxis:` to the direction the beam really goes.
- `It has no wall along ... for a laser to cut`: the axis is wrong, or the part
  is not something a laser makes.

### Settings

`manufacturing: laser:` - `toolAxis:` (or `along:`, default `-Z`) and the job
keys (`kerf`, `power`, `feed`, `direction`, `implementation`).
""",
    ),
    "manufacturability-drill": Entry(
        "Drill: round holes along the axis",
        "a part made by `method: subtractive` that names a `drill:` machine",
        """
Whether a drill working along the tool axis can make what is taken away: every
wall has to be along the axis and round. Measured on the material removed from
the stock when `source:` names one, and on the part itself otherwise.

### When it does not apply

Anything but a part, a part made by another method, and a subtractive part that
names no `drill:` machine.

### When it fails

- `There is no hole along ... for a drill to make`: the axis is wrong, or there
  is nothing to drill.
- `A drill only makes round holes, and N of the M walls along ... are not
  round`: make the holes round, or cut the other shapes another way. When the
  stock is not named, the part's own outline counts as drilled: name it with
  `source:`.
- `A drill working along ... cannot make it`: some walls are not along the axis;
  check `toolAxis:`.

### Settings

`manufacturing: drill:` - `toolAxis:` (or `along:`), and the job keys
(`diameter`, `peck`, `plunge`, `speed`, `safe_z`); `manufacturing: source:`.
""",
    ),
    "manufacturability-cut": Entry(
        "Cut: the cuts make the part",
        "a part made by `method: subtractive` that names a `cut:` machine",
        """
Whether cutting the stock where the part says gives the part: each declared cut
is a plane, the stock is cut at every one, and what is left has to be the part.
No cut may take nothing off.

### When it does not apply

Anything but a part, a part made by another method, and a subtractive part that
names no `cut:` machine. A part that names no stock passes here, since
`manufacturability-subtractive` already says so.

### When it fails

- `Cut #N (...) takes nothing off the stock`: the length is longer than the
  stock, or the axis points away from it -- or, for one instance of a parametric
  part, the part is as big as its stock there, and `manufacturing: skip:` says
  that instance is the stock (`skip: "%length >= 96%"`).
- `Cutting the stock '...' at ... does not make it: ...`: the cuts leave too much
  or too little; correct the lengths or the axes.

### Settings

`manufacturing: cut:` - `toolAxis:` (or `along:`) and `cuts:`, each a `length`
and an optional axis of its own.
""",
    ),
    "connect": Entry(
        "Connection instructions",
        "assemblies and scenes",
        """
Whether the assembly's connection instructions can be followed as written:
whether anything had to be bent to put it together - a `how:` whose minimum is
above its maximum, two interfaces that disagree about the thread they share and
neither cuts its own, a motion or a physics the joined ends contradict, a joint
named twice, a chain that closes on itself. An assembly that says nothing about
how its items go on has nothing to contradict, and passes.

### When it does not apply

Anything but an assembly or a scene.

### When it fails

Each failure is `<link>: <what had to be repaired>`. Fix the declaration it
names: the `how:` of that link, the interfaces or the mating it joins, or the
joint. The list of what is reported is in "Testing the instructions" of the
assembly documentation.
""",
    ),
    "connectivity": Entry(
        "Everything is held in place",
        "assemblies and scenes",
        """
Whether everything an assembly places is placed once, on a port that takes it,
and held there. Three mistakes that render perfectly:

- the same part twice in the same place;
- two items connected to one port, when its interface does not say
  `multiConnect: true`;
- an item placed by coordinates (`location:`) among items that connect, which
  says where it ends up but not what holds it there.

An assembly that is to be made (`manufacturable`) is held to more: no item may
be placed by coordinates, and every item after the first has to connect to
something.

An assembly bought whole (one declaring `vendor` and `sku`) is its vendor's to
put together: the coordinates in its file draw it, so nothing in it has to
connect to anything, and an assembly holding it does not look inside it for
that. The same part twice in one place, and two items on one port, are still
reported.

### When it does not apply

Anything but an assembly or a scene.

### When it fails

- `'a' and 'b' are the same part in the same place`: remove one, or move it.
- `'a' and 'b' are both connected to '...' of '...'`: connect one of them
  elsewhere, or say `multiConnect: true` on the interface if the port does take
  several.
- `'...' is placed by coordinates ...`: replace its `location:` with a `connect:`
  to what holds it.

### Settings

On the assembly, under `qual: basic: connectivity:`: `allowDuplicates: true` to
allow the same part twice in one place, and `requireAnchored: false` to allow
items placed by coordinates.
""",
    ),
    "requirements": Entry(
        "Meets its requirements",
        "objects whose `requirements:` require parameters, ports, interfaces, physical properties, a match with"
        " another object or a price",
        """
Whether the model is what its `requirements:` say it has to be, as far as that
can be measured: each required parameter is declared, with the type, the range
(`min` and `max`), the default and the `enum` required of it, and is used by the
design - read by its script or its template, worked out into an expression of
its declaration, or acted on by PartCAD itself; each required port is there,
facing where it has to; each
required interface is implemented, its instances where they have to be; and each
required physical property - its mass, its centre of mass, its inertia, its
friction, its overall dimensions - has a value that meets the requirement; its
volume, its displacement and its mass are within the percentage `match:` allows
of each object it names - the numbers `pc compare <that object> <this one>`
reports; and what buying one costs, the total of its supply quote, is within the
`price:` required in the currency it is quoted in. A required value that is a
constraint (`%...%`) is worked out first, over the parameters of the instance
being tested. Asked again every time, never read from the cache.

The `features:` are sentences rather than measurements, and are judged by the
`/pc:qual-test` agent skill. What this check asks of them is only that a
`qual: sim:` entry or an analysis scenario naming one (`feature:`) names one that
is declared.

### When it does not apply

An object that requires no parameter, port, interface, physical property, match
with another object, price or `has_` fact (`has_color`, `has_material`, `has_finish`,
`has_weight`, `has_dependencies`, `has_private_dependencies`), and whose
simulations and analysis scenarios name no feature.

### When it fails

Each failure is `<section>: <name>: <required>: <found>` - what was asked for and
what is there instead. The requirements are what the design was asked to be, so
what fails is the design, and the design is what changes. A requirement that is
itself wrong is for whoever wrote it to change - never to make this check pass.

- `parameters: <name>: ...: it declares no parameter '<name>'`: declare it under
  the object's `parameters:`, with the type and the range required.
- `parameters: <name>: ...: its min is 0, and has to be 10` (or its `max`, its
  type, its default, its `enum`): change the declaration to say what is
  required, and the design to take it. A required `min: 10` is a range that starts
  at 10 exactly; `min: '<=10'` is one that reaches down to 10, or further.
- `parameters: <name>: ...: it is not used: its script, x.py, never reads it`:
  the design declares the parameter and ignores its value. Make the script (or
  the template, as `param_<name>`) use it.
- `parameters: <name>: ...: not known whether it is used: ...`: the object is
  made by something PartCAD does not read - a file read as it is, a type a
  plugin supplies - and nothing in its declaration names the parameter. Make the
  design use it where PartCAD can see it: a `%...%` expression of the
  declaration, or a script or a template it reads.
- A port or an interface instance that is missing, or faces the wrong way: move
  it in the model.
- `not known: ...`: PartCAD could not find out the value - a mass with no
  density to work it out from. State the value in a `physics:` section, or give
  the part a `material:` with a density. "Not known" is not "met".
- `match: <amount> of <object>: within N%: ... more than N%`: the volume, the
  displacement or the mass is further from the other object's than the
  requirement allows. Run `pc compare --displacement <object> <this one>` for
  the whole comparison, and change the model.
- `...; with its parameters, it requires <value>`: the requirement is a
  constraint, and that is what it came to for the instance tested. Change the
  model, or test the instance it was meant for (`-p <name>=<value>`).
- `'<value>' cannot be worked out with its parameters: name '<x>' is not
  defined`: a constraint names a parameter the object does not declare.
  `pc lint` points at it.
- `price: <currency>: ...: not known in <currency>: it is quoted as ...`:
  PartCAD has no exchange rate. Require the price in a currency the object can
  be bought in (`pc supply quote <object>` says which), or have it quoted in the
  one required. `no one currency buys all of it` is the same, for an object
  whose parts are sold in different currencies.
- `unreadable`: the requirement itself cannot be read; the detail says why.
""",
    ),
    "cmf": Entry(
        "Colour, material and finish are specified",
        "parts and assemblies that are to be made",
        """
Whether what is to be made says what it is made of and what it looks like: for
a part, a material on every solid and a colour on every face - the colour its
material claims counts - each a declaration that claims it can be had
(`manufacturable: true`), and a finish that is one too where a finish is stated
(none stated is as produced). Where each comes from - the part's source, its
`color`, `material` and `finish` parameters - is in "CMF" of the configuration
documentation.

An assembly that sets CMF itself - its own CMF parameters, a link's `params:`
naming a colour, a material or a finish, a `properties: color:` - is drawing
what it holds rather than specifying it, and is manufacturable only if it is
bought whole: if it declares `vendor` and `sku`. An assembly bought whole is
judged by its own CMF, and nothing inside it is.

It warns rather than fails, unless the object says `qual: basic: cmf: require:
true`, or its package says `cmf: require: true`.

### When it does not apply

A sketch; an object that is not to be made (`manufacturable: false`); a part
that is bought (`vendor` and `sku`), in whatever its vendor sells it in.

### When it fails

- `no colour on N face(s)` or `no material on N solid(s)`: state the missing
  component as the part's `color` or `material` parameter, or in its source.
- `the color '...' is display-only`: name a colour declaration that claims it
  can be had, instead of an `rgba` or a `manufacturable: false` one.
- `it sets CMF itself (...)`: declare the variant as a part - an `enrich` that
  fixes `color` - and link that, or declare `vendor` and `sku` on the
  assembly if it is bought as it is.

### Settings

`require: true` to fail on what it finds rather than warn: on the object, as
`qual: basic: cmf: require: true`, and on its package, for every object of it, as
`cmf: require: true`.
""",
    ),
    "degenerate": Entry(
        "Has size in every direction",
        "parts",
        """
Whether a part has size in every direction. A part that built as a flat disc or
an empty box - a brick whose subfile could not be fetched, a script that
returned the wrong thing - renders, exports and measures, and is not the part
that was meant. Read from the box measured when the part was built, so it costs
next to nothing.

### When it does not apply

A sketch, which is flat by definition, and an assembly or a scene, which is
checked through its parts.

### When it fails

- `The shape built but occupies no space at all`: nothing came out of the build
  but an empty shape; find the geometry that went missing.
- `The shape is flat in ...`: it is less than a thousandth of a millimetre thick
  in one direction - a missing extrusion, a missing file, a surface where a solid
  was meant.

A part that has size but has pieces that do not - a sliver of a face, an edge of
no length - passes this and is shown those pieces by `defects`. This one stays
about the whole part, in words: a box that is flat has nothing in it to point at.
""",
    ),
    "shell": Entry(
        "A body, not a skin",
        "parts",
        """
Whether a part is a body rather than a skin: a set of faces with nothing said
about which side of them is material renders and exports like the part that was
meant, while every boolean against it comes back with no solid in it - so
interference, CAM, FEA and any mass computed from it are wrong. Read straight
out of the geometry the part has already produced, so it costs nothing.

### When it does not apply

A sketch, which is not a body, and an assembly or a scene, which is checked
through its parts.

### When it fails

`The shape is a skin rather than a body: N shell(s) that no solid bounds itself
with`. A shell a script returns is closed into a solid automatically, so either
those faces enclose nothing - close them - or they come from a file that states
the part as a surface: export it from its tool as a solid instead.
""",
    ),
    "solidity": Entry(
        "Not inside out",
        "parts",
        """
Whether every solid of a part has a positive volume. A solid whose faces are
oriented inward measures the right size and a negative volume: it renders
correctly, and every boolean against it is wrong. Asked before `interference`,
deliberately, since an inside-out part overlaps things it is nowhere near.

### When it does not apply

A sketch, which has no solid, and an assembly or a scene, which is checked
through its parts.

### When it fails

`... a constituent solid measures ... mm^3`: negative means the faces are
oriented inward - fix their winding in the source (an LDraw part, for one, has to
state it); zero means the solid encloses nothing.
""",
    ),
    "validity": Entry(
        "A well-formed solid",
        "parts",
        """
Whether the geometry kernel certifies a part's solid as well formed. It reports
and never fails: the parts it has the most to say about are often ones nothing
is functionally wrong with. A part it reports on is one to expect trouble from
in anything exacting - booleans, meshing for print, CAM - so treat a strange
result from those as this rather than as the tool.

### When it does not apply

A sketch, which is not a body, and an assembly or a scene, which is checked
through its parts.

### When it fails

It does not fail. When it says `the geometry is a solid but not a well formed
one`, look at `defects` in the Topology tab, which shows the faces and edges that
are the reason; rebuild the part more simply where it can be - fewer tiny faces,
no self-intersections - or re-export it from its source.
""",
    ),
    "validation": Entry(
        "What the source says it measured",
        "a part that states a `validation:` - which every part of a `type: step` assembly does whose product its "
        "file gives geometric validation properties, and any part may declare",
        """
Whether a part's geometry is what its source says its writer measured: the
CAx-IF practice's geometric validation properties, which a STEP file states so
that whoever reads it can tell whether what they read is what was written. The
volume is compared, and the centroid; by the practice's own thresholds, a volume
within 1% of the stated one and a centroid within 0.1% of the part's bounding-box
diagonal (1 mm, on a part under 20 mm across) pass without a word, ones within
10% and 1% (5 mm) are reported, and anything further off fails.

### When it does not apply

A part that states no `validation:`, a sketch, an assembly and a scene.

### When it fails

`... it is not the geometry its source describes`: the part was read as
something other than what was written - a solid lost or split, a placement
folded in wrongly, a file repaired on the way in. Read the part on its own
(`pc ide view`) beside the file in the CAD tool that wrote it. A value whose unit
the file did not state was read in the units of its representation, and is only
ever reported (`in units its source did not state`): a misread unit is out by a
power of a thousand.
""",
    ),
    "interference": Entry(
        "Parts do not overlap",
        "assemblies and scenes",
        """
Whether the parts of an assembly share space. Boxes are used only to pick the
pairs worth asking about; the answer comes from intersecting the two solids and
measuring what they share. Each sub-assembly declared in the package answers
for its own inside with its own verdict, so only what crosses its boundary is
looked at here. It is the most expensive of the geometry checks.

An overlap that is meant to be there is read from the joint between the two:
a port, an interface or a mating that says `selfScrew` (a screw cutting its own
thread, a nail making its own hole), a mating that says `snapIn` (a pin pushed
past a feature), a connection whose `how:` says either,
a connection whose `how:` states a `pushForceMin` and whose `moveZ` is
negative, taking the item into the other past where their ports meet (two parts
pressed into each other and held there, and so deformed from their designed
shape), and a connection's `interferes:`, naming the further items the same act
of joining drives through -- never the item the connection is to, whose overlap
is the joint's own to say. Nothing is ever excused for a pair of parts by name.

### When it does not apply

Anything but an assembly or a scene.

### When it fails

- `'a' and 'b' share N mm^3`: the two are in each other. Each such failure
  leaves an assembly to look at: the two parts where the assembly places them,
  and a sub-assembly named `interference` holding what they share, one part per
  volume, drawn in red. The IDE's Topology tab shows it with everything but the
  overlap faded (**Show**); `pc ide view` and its name
  (`<assembly>/interference/<a>+<b>`) shows it whole, and switching the two parts
  off leaves the overlap alone. Then move one of them - or, if the overlap is the
  joint, say so on the joint.
- `'...' does not pass on its own`: a sub-assembly has overlaps of its own; test
  it.
- `could not decide whether 'a' and 'b' overlap`: the kernel's boolean of the two
  did not complete, which is not an answer of "they are clear". It fails, on
  every platform: the same OpenCASCADE built for another one can complete what
  this one gave up on, and a pass here was a verdict that turned on the machine.
  It is usually two surfaces drawn on each other - a screw's thread at the very
  size of its hole's, a shaft the size of its bore - that the real parts clear.
- `'...' names '...' in 'interferes:', which is not a link`: correct the name; it
  is a link of the same `links:` list as the connection.
- `'...' names '...' in 'interferes:', the link it is connected to` -- a warning
  for now, honoured, and a failure in a later release: the connection names its
  own target as a third party. Say the overlap where the joint is (`selfScrew` or
  `snapIn` on an interface, the mating, a port or the connection's `how:`, or a
  `pushForceMin` in its `how:` with a negative `moveZ`), or, if none of these is
  true, the two are drawn overlapping where they should not be: fix the
  geometry, or the ports that place it.
- An object marked `manufacturable: false` (a scene, unless it says otherwise) is
  told what overlaps rather than failed for it.

### Settings

On the assembly, under `qual: topology: interference:`: `minVolume:` (in mm^3,
default 0.05), below which an overlap is taken for the arithmetic of two surfaces
that touch, and `minFraction:`, the same floor as a share of the smaller part.
""",
    ),
    "insertion": Entry(
        "Each part can be put in, fastened and moved",
        "assemblies",
        """
Whether each item of an assembly can get to where it is. Three questions, all
answered by sweeping what moves along a straight line and intersecting what it
sweeps with what is in its way:

- **Insertion.** Each connected item travels into place along the direction its
  connection gives it (its push direction: the target port's +Z, which points
  into the object the port belongs to), from outside everything placed before
  its stage began, in a straight line to its seat. The order of a `links:` list
  is the order it is built in; links of one `how: stage:` go in together and are
  not in each other's way. The item a list starts with is what the rest hang
  from, and is not swept. What it connects to is in its way like anything else,
  which is what turns a port declared the wrong way round into a finding.
- **Tool access.** A driven connection - screwed (`threadStep`), turned
  (`turnTorqueMax`) or cutting its own way in (`selfScrew`) - needs a straight,
  open way for the tool along the fastener's axis, from outside the assembly,
  with everything placed by the end of its stage there. The tool is a cylinder
  as wide as the fastener. Nothing a joint excuses is excused for it, and only
  what the fastener is driven into or onto is not in its way: a nut's socket
  goes over the bolt standing up through it.
- **Travel.** What slides on a limited joint - the joint's child, and what is
  connected to it - moves from where it is assembled to each end of its range,
  past everything else. A screw joint is swept for the distance it advances, as
  though what turns were round about its axis.

A declared sub-assembly goes in as one piece and answers for its own inside with
its own verdict; one bought whole (`vendor:` and `sku:`) is not entered at all.
A nested `links:` list is a sequence of its own. What a joint says passes
through is excused as for `interference` (`selfScrew`, `snapIn`,
`interferes:`), and a modelled thread is excused against what it screws into,
on the way in: what it connects to, and whatever it meets only within the room
it takes up where it ends - a tapped hole behind the clearance hole of what it
connects to, which nothing declares. A pair that overlaps where it is assembled
is left to `interference`, which reports it.

It does not fail anything yet: what it finds is said as a warning, while the
packages of the index are brought into line with it. It is the most expensive
check there is - a boolean for each face of what moves against each part in its
way - so it is given 120 seconds per assembly, or as long as the assembly
declares building it may take (`timeout:`); what it has not got to by then is
said, and not called clear.

### When it does not apply

Anything but an assembly. A scene is a world rather than something put
together, so it does not apply to one either.

### When it fails

- `'x' cannot go in along -X, as its connection to 'y' says: it runs into 'z'
  N mm before it is seated`: fix the port's direction, so that its +Z points
  into its object, or the order of the links, so that 'x' goes in before 'z'
  does. Each such finding leaves an assembly to look at
  (`<assembly>/insertion/<x>+<z>`): 'x' where it first touches, 'z', and in red
  what the rest of the way would share with it.
- `the tool that drives 'x' (N mm across, along -Z) cannot reach it: 'z' is in
  the way`: put a hole for the tool in 'z', or drive 'x' in an earlier stage.
- `'x' cannot travel its full range of A to B mm: at N mm it runs into 'z'`:
  change the joint's limits, or make room for it. The range and where it stops
  are in the terms its `limits:` were written in.
- `'x' could not be checked: ...`: the sweep of 'x' could not be trusted (a
  curved face that still faces both ways along its path, a prism that is not a
  valid solid). Not a pass: the verdict is not remembered.
- `the check stopped after N s with K of its M steps not checked: ...`: the
  assembly is larger than the check could get through in its time. Declare a
  `timeout:` on it to give it longer (which `--fast-only` then passes over). As
  above, the verdict is not remembered.
- `'...' does not pass on its own`: a sub-assembly cannot be put together on its
  own; test it, or put it in as a sub-assembly fitted as one piece.
- `'x' is placed by coordinates, so it has no direction to go in along: not
  checked`, and the same of a hinge or a joint that does not slide in a straight
  line: said, not failed.

Its limits: straight lines only, so an item that has to be tilted in, turned in
a bayonet or flexed past something cannot be described yet; items of one stage
are not checked against each other on the way in; flexible parts are rigid; the
tool is as wide as the fastener; hinges are not swept yet.

### Settings

On the assembly, under `qual: topology: insertion:`: `minVolume:` (in mm^3,
default 0.05), the floor under the arithmetic as for `interference`; `tools:`
(default true), whether to check tool access; `travel:` (default true), whether
to check the travel of sliding joints. There is no list of excused pairs: as
for `interference`, the joint is where an exception is stated.
""",
    ),
    "defects": Entry(
        "No badly made faces or edges",
        "parts",
        """
Which faces and edges of a part are badly made, shown where they are. `validity`
says that the geometry kernel will not certify a part, and `degenerate` that a
part has no size in some direction; both are about the whole of it. This finds
the pieces that are the reason, and leaves them behind to look at:

- **free** edges of a solid - an edge that bounds one face only, which is a hole
  in its skin (a part meshed from triangles that were never joined has hundreds);
- **slivers** - an edge shorter than a thousandth of a millimetre, or a face
  narrower than that, which a mesher chokes on and a CAM path stalls at: the
  `degenerate` question asked of each piece;
- faces and edges the kernel finds fault with on their own - a wire that crosses
  itself, a curve that leaves its surface - by the kernel's own name for it.

The faces and the edges (as tubes along them) are left behind in an assembly of
the part and, in a sub-assembly named `focus`, the pieces, drawn in red and
orange. The IDE's Topology tab shows them with the rest of the part faded and a
callout on each (**Show**). Like `validity`, it reports and never fails.

### When it does not apply

A sketch, a surface by its type (a wall), a part that holds no solid (`shell`
reports that), and an assembly or a scene, which is checked through its parts.

### When it fails

It does not fail. When it reports `K of its N faces ... are defective`, rebuild
those pieces in the part's source - join the free edges, merge or remove the
slivers - or re-export it from its tool. When every face is defective, nothing
is drawn: that is the whole part, and `validity` says the same of it.

### Settings

On the part, under `qual: topology: defects:`: `minLength:` (mm, default 0.001),
the length below which an edge, and the width below which a face, is a sliver.
""",
    ),
    "tolerance-surfaces": Entry(
        "Every face of a part to be made is toleranced",
        "parts that are to be made (`manufacturing:`)",
        """
Whether every face of a part that is to be made says how precisely it has to be
made. A face is covered by the part's general tolerance - its `tolerance:`, or
the `tolerance` parameter of a type that takes one, which is a drawing's "unless
otherwise stated" - or by a dimension or a geometric tolerance of the STEP file
the part is read from that refers to it. `manufacturability` asks only whether
the part states a tolerance at all, and passes a file that tolerances some of its
features; this asks which.

The faces nothing covers are counted, the largest is named, and all of them are
left behind to look at: an assembly of the part and, in a sub-assembly named
`focus`, the faces themselves, drawn in red. The IDE's Topology tab shows it with
the rest of the part faded and a callout on each of the largest (**Show**).

Only some of its faces, though. A part that tolerances nothing at all has every
face untoleranced, and showing all of them singles nothing out: that part states
no tolerance, which is `manufacturability`'s finding, and this check does not
apply to it.

### When it does not apply

Anything but a part; a part that says `manufacturable: false`; a part that is
bought (`vendor:` and `sku:`) or does not say how it is made; a surface by its
type (a wall); a part that states no general tolerance and whose file tolerances
nothing (`manufacturability` fails it).

### When it fails

- `K of its N faces have no tolerance`: the file tolerances some faces and not
  these, and there is no general tolerance to cover the rest. Tolerance them, or
  state a general tolerance for the ones that need nothing tighter.
- `none of its N faces has a tolerance ... that is all of it`: the part's general
  tolerance is set not to count (`general: false`) and its file tolerances
  nothing, or nothing of the size counted. Said in words, with nothing drawn.

### Settings

On the part, under `qual: topology: tolerance-surfaces:`: `minArea:` (mm^2),
below which a face - a fillet, a chamfer - is not reported, and `general: false`,
which stops a general tolerance from covering the faces, for a part every face of
which has to be toleranced on its own.
""",
    ),
    "tolerance-edges": Entry(
        "Every edge of a part to be made is toleranced",
        "parts that are to be made (`manufacturing:`)",
        """
The same question as `tolerance-surfaces`, of every edge: an edge is covered by
the part's general tolerance, by a dimension or a tolerance of its STEP file that
refers to it, or by both of the faces it is where they meet being covered. A seam
- the edge a round surface is cut along to be described - is not a feature of
the part and is not counted.

The edges nothing covers are left behind as tubes along them, drawn in orange, in
the same kind of assembly `tolerance-surfaces` leaves, and shown the same way.

### When it does not apply

As for `tolerance-surfaces`.

### When it fails

- `K of its N edges have no tolerance`, `none of its N edges has a tolerance ...
  that is all of it`: as for `tolerance-surfaces` - a general tolerance covers
  every edge, and an edge between two toleranced faces is covered by them.

### Settings

On the part, under `qual: topology: tolerance-edges:`: `minLength:` (mm), below
which an edge is not reported, and `general: false`, as for
`tolerance-surfaces`.
""",
    ),
    "printability": Entry(
        "Prints without support or missing walls",
        "a part with `manufacturing: method: additive` that is to be made",
        """
Whether a printed part prints as it is drawn, asked of the layers PartCAD's own
route lays down (the same sections `pc design cam` writes the route from), in the
orientation the printer's subsection names (`fff: along:` or `toolAxis:`) and at
the layer height and line width it states. What is asked is the part's design
(`manufacturing: source:`) where it names one, and the part itself otherwise.
Three things are looked for:

- a **thin wall**: narrower than the line its printer lays (`fff: lineWidth:`),
  or than the part's own `minWall`. The route has nothing to put there, so the
  feature is missing from the print. A failure.
- an **overhang**: layer area with nothing under it, hanging past vertical by
  more than its material holds up (the material's `fff: maxOverhangAngle:`),
  with a free edge. It needs support. A warning, above what the part's router
  supports (`maxOverhangArea`).
- a **long bridge**: area spanning air between two anchors, longer than its
  material holds up (the material's `fff: maxBridge:`). It prints, and sags. A
  warning.

**No limit is PartCAD's.** Each is its printer's, its material's (the part's
`properties: material:`, and the `fff:` under that material), or the part's own
under `qual: topology: printability:`, which outranks both - and every message
says which. A part that is to be made and whose printer or material does not
state one fails, naming where to state it; nothing is assumed in its place. How
much may hang without support is the part's router's: the package whose script
writes its route states `maxOverhangArea:` in its own declaration of the file
type, and `//builtin/cam:gcode` - what `pc design cam` writes a printer's route with
unless the part or its package names another - states 0, because it lays no
support. A package re-tuning that router does not change it; a router of a
package's own that states nothing leaves the part unjudged, as a printer that
does not state its line does.

The orientation decides overhangs and bridges: a T printed stem down hangs its
plate over air, and printed plate down hangs nothing. Each kind found is left
behind to look at - the layers it is on, drawn in red, with a callout on each
place - in the IDE's Topology tab. A finding that is all of the part is said and
not drawn.

It does not see what a slicer adds (supports, brims, seams), does not judge the
finish of a surface or the strength of a print, does not know about a second
material, and reads the roof of a round hole printed on its side as the
overhang it is.

### When it does not apply

Anything that is not a part made by `additive`. A part that is not to be made:
one that says `manufacturable: false` (unless an assembly that is made holds it
to being made), or one that is bought (`vendor:` and `sku:`). A part whose
additive declaration cannot be read, whose design is not found, does not build
or is not a closed solid: `manufacturability-additive` reports those.

### When it fails

- `not checked: its printer does not say how wide a line it lays ('fff:
  lineWidth:')`, `... it names no material ...`, `... its material '...' does
  not say how long a bridge it holds up ...`: state the figure where the
  sentence says - the printer's `fff:`, the material's `fff:` in its catalogue,
  or the part's own `qual: topology: printability:`.
- `a wall 0.30 mm thick, thinner than the 0.45 mm line its printer lays ('fff:
  lineWidth'), ...: nothing is printed there`: thicken the wall in the design,
  narrow the line (`fff: lineWidth:`, with a nozzle that lays it), or state the
  thinnest wall the part means to have (`minWall:`). Walls alike - one
  thickness over one stretch of height, such as the four beside a motor's screw
  holes - are one sentence (`4 walls 0.30 mm thick, ...`), and so are bridges
  alike.
- `... hangs past vertical by more than the 45° PLA holds up ...` (a warning):
  print it along another axis (`fff: along:`), turn the hanging edge into a
  chamfer its material holds up, make a round hole printed on its side a
  teardrop, or have a router that lays support write its route (one whose
  declaration states the `maxOverhangArea` it carries).
- `a bridge spans 25.0 mm ..., longer than the 10 mm PLA holds up ...` (a
  warning): shorten the span, add a pillar under it, or print it along another
  axis.
- A sentence about a parameter: it is not the number it has to be.
- A verdict remembered from an earlier run says so; `pc --cache-bypass qual test`
  asks again.

### Settings

On the part's printer, under `manufacturing: fff:`: `lineWidth:` and
`layerHeight:`. On its material, under the material's `fff:`:
`maxOverhangAngle:` (degrees from vertical, from 0 to under 90) and `maxBridge:`
(mm). On the part, under `qual: topology: printability:`, each outranking the
printer's or the material's: `maxOverhangAngle:`, `maxBridge:`, `minWall:` (mm)
and `maxOverhangArea:` (mm², over what its router states). On a route
implementation, in its own `cam:` declaration of the file type:
`maxOverhangArea:` (mm² of overhang it supports: 0 for one that lays no support,
`.inf` for one that lays it wherever a print needs it).
""",
    ),
    "print-time": Entry(
        "How long it takes to print",
        "a part made by `additive` that is to be made, and an assembly holding one",
        """
How long a printed part's program takes to run, said on every printed part
that is to be made: the program its router writes - PartCAD's own route
(`//builtin/cam:gcode`) unless the part or its package names a slicer package
(`implementation:`) - timed by a planner of the kind a printer's firmware runs
(accelerating and slowing at corners), over the moves of that program, at the
speeds its printer states - `fff:` `feed` (printing), `travel`, `acceleration`
and `jerk`, with the route drawn at its `lineWidth` and `layerHeight`. PartCAD
assumes none of them: the feed is most of the time, and the same program takes
nearly 40% longer on a printer that accelerates at 500 mm/s² than on one at
10 000, so a printer that does not state them is not timed, and the check fails
naming what to state. It is that program's time, and the message says whose:
PartCAD's own route lays no support, and no program counts heating. Held to
within 1 % of PrusaSlicer's own estimate of PrusaSlicer's program at the same
machine limits.

On an assembly it is the sum over the printed parts it holds, each counted as
often as it is placed, not counting a part that is bought, nor what is inside a
sub-assembly that is bought whole (`vendor:` and `sku:`). A part that says it is
not manufacturable is counted all the same: an assembly that is made prints it.
Every part it cannot time is named at once.

### When it does not apply

Anything that is not a printed part, and an assembly none of whose parts is
printed. A part or an assembly that is not to be made: one that says
`manufacturable: false`, or one that is bought. A printed part whose design
`manufacturability-additive` reports.

### When it fails

- `not timed: its printer does not say how fast it travels between lines ('fff:
  travel:')`, and the same for `feed`, `acceleration`, `jerk`, `lineWidth` and
  `layerHeight`: state it in the printer's `fff:` subsection (`travel: 150
  mm/s`, `acceleration: 1500 mm/s^2`, `jerk: 8 mm/s`).
- `prints in about 1 h 09 min, longer than the 60 min it allows`: raise the speed
  (`fff: feed:`), the layer height (`fff: layerHeight:`) or the line width,
  print less infill, or allow more time.
- `its printed parts take about ...` on an assembly: the same, for the parts that
  take longest - the message names the longest.
- A route that could not be written or timed: `pc design cam` on the part says why.

### Settings

On the part's printer, under `manufacturing: fff:`: `feed:`, `travel:`,
`jerk:` (speeds; a bare number is mm/min, so write `60 mm/s`), `acceleration:`
(mm/s²), `lineWidth:` and `layerHeight:`. On a part or an assembly, under
`qual: basic: print-time:`: `maxMinutes:` (minutes, above 0). No limit unless it
is stated.
""",
    ),
    "cam": Entry(
        "A machine route can be produced",
        "parts and sketches that name a machine to be cut or printed on",
        """
Whether the program a machine makes the object with can be produced: for every
`cnc:`, `laser:`, `drill:` or `fff:` machine it names, the post-processor that
machine uses writes a route, and the route is thrown away. The same code as
`pc design cam`.

### When it does not apply

An object that names no machine to be routed on - nothing under
`manufacturing:` asks for one, or only a `cut:` or a `mold:`, neither of which
runs a program.

### When it fails

- A sentence about the section: a job key it cannot read; fix it.
- `the 'cam' implementation could not be resolved`: the implementation the
  machine names is not a dependency of the package, or does not declare the file
  type.
- `no route was produced by ...`: the post-processor's error follows; fix the
  tool or the outline it names, or run `pc design cam` to see the whole report.

It is skipped, with a warning, where the implementation cannot run on this
machine: start a container runtime, or install what it needs.
""",
    ),
    "fea": Entry(
        "Structural analysis (FEA)",
        "parts that declare an `fea:` section",
        """
Whether a part holds up under the loads each scenario of its `fea:` section
declares: every scenario is run by the implementation configured, and the part
passes when each of them ran and found nothing - the same analyses as `pc cae
fea`, which runs one of them with `-f <scenario>`.

### When it does not apply

Anything but a part, and a part that declares no `fea:` section.

### When it fails

- A sentence about a scenario (`'fea: loaded:' declares neither 'fix:' nor
  'load:'`, a key it does not take): fix the scenario it names.
- `FEA 'loaded' could not be run by ...`: the solver or the mesher is not
  installed, or failed; the report says which. Install it, or name another
  implementation.
- `FEA 'loaded' findings: ...`: the analysis ran and found a problem - a stress,
  a deflection - at the place named. Change the design, or the load if the load
  is what is wrong.

It is skipped, with a warning, only where the implementation runs in a container
and there is no container runtime here.

### Settings

`fea: <scenario>: fix:`, `load:` (a force; a bare number is kilograms),
`gravity:`, `implementation:` and `params:`; the user setting
`caeFeaImplementation`.
""",
    ),
    "dynamic": Entry(
        "Vibration analysis (Dynamic FEA)",
        "parts that declare a `dynamic:` section",
        """
Whether a part, held as each scenario of its `dynamic:` section says, rings only
where it may: the modal analysis of every scenario is run by the implementation
configured, and the part passes when each ran and found nothing - the same
analyses as `pc cae dynamic`. A natural
frequency is a property of the part and how it is held, not of what it carries,
so a scenario says only where it is held.

### When it does not apply

Anything but a part, and a part that declares no `dynamic:` section.

### When it fails

- A sentence about a scenario (`'dynamic: bolted:' declares none of 'fix:'`, a
  key it does not take, such as `load:`): fix the scenario it names.
- `DYNAMIC 'bolted' could not be run by ...`: the solver or the mesher is not
  installed, or failed; the report says which. Install it, or name another
  implementation.
- `DYNAMIC 'bolted' findings: ...`: the analysis ran and found a problem - a
  mode where the part must not ring. Change how it is held, or its stiffness or
  mass.

It is skipped, with a warning, only where the implementation runs in a container
and there is no container runtime here.

### Settings

`dynamic: <scenario>: fix:` (the interfaces it is held by), `implementation:`
and `params:`; the user setting `caeDynamicImplementation`.
""",
    ),
    "thermal": Entry(
        "Heat transfer",
        "parts that declare a `thermal:` section",
        """
Whether a part, heated and cooled as each scenario of its `thermal:` section
says, stays as cool as it has to: every scenario is run by the implementation
configured, and the part passes when each ran and found nothing - the same
analyses as `pc cae thermal`.

### When it does not apply

Anything but a part, and a part that declares no `thermal:` section.

### When it fails

- A sentence about a scenario (`'thermal: in-use:' declares none of
  'temperature:', 'heat:', 'convection:'`, a key it does not take): fix the
  scenario it names.
- `THERMAL 'in-use' could not be run by ...`: the solver or the mesher is not
  installed, or failed; the report says which. Install it, or name another
  implementation.
- `THERMAL 'in-use' findings: ...`: the analysis ran and found a problem - a temperature
  the part must not reach - at the place named. Change the design, how it is
  cooled, or the heat if the heat is what is wrong.

It is skipped, with a warning, only where the implementation runs in a container
and there is no container runtime here.

### Settings

`thermal: <scenario>: temperature:` (held at, in Celsius), `heat:` (put in, in
watts), `convection:` (a film coefficient, in W/(m^2*K)), `implementation:` and
`params:`; the user setting `caeThermalImplementation`.
""",
    ),
    "cfd": Entry(
        "Flow analysis (CFD)",
        "parts that declare a `cfd:` section",
        """
Whether a part behaves in the flow each scenario of its `cfd:` section declares:
every scenario is run by the implementation configured, and the part passes when
each ran and found nothing - the same analyses as `pc cae cfd`.

### When it does not apply

Anything but a part, and a part that declares no `cfd:` section.

### When it fails

- A sentence about a scenario: fix the scenario it names.
- `CFD '<scenario>' could not be run by ...`: the solver is not installed, or
  failed; the report says which.
- `CFD '<scenario>' findings: ...`: the analysis ran and found a problem at the
  place named.

It is skipped, with a warning, only where the implementation runs in a container
and there is no container runtime here.

### Settings

`cfd: <scenario>: fix:`, `load:`, `outlet:`, `implementation:` and `params:`;
the user setting `caeCfdImplementation`.
""",
    ),
    "warpage": Entry(
        "Warpage of a print",
        "parts printed on a filament printer that have a `warpage:` section",
        """
Whether the part comes off the printer within its design's tolerance: the program
`pc cam` writes for it is followed bead by bead as it cools, and each face and
edge of what comes off the bed is compared with the design's - the same analysis
as `pc cae warpage`.

### When it does not apply

A part that is not printed on a filament printer (`manufacturing: fff:`), and one
with no `warpage:` section: `pc cae warpage` runs without it, and a run can take
hours.

### When it fails

- `Edge 7: 0.26 mm, tolerance 0.20 mm`: that edge ends up further from the design
  than its tolerance allows. Print it in another orientation or on a warmer bed,
  let it cool longer before it comes off, or loosen the tolerance if it can be.
- `not judged`: the design states no general tolerance, or nothing is printed
  where one of its faces is.
- `cannot be analysed`: the printer or the material does not state what the
  analysis needs; each is named, with where it goes.
- `WARPAGE could not be run by ...`: the solver is not installed, or failed; the
  report says which.

It is skipped, with a warning, only where the implementation runs in a container
and there is no container runtime here.

### Settings

`manufacturing: fff:` (`nozzleTemperature:`, `bedTemperature:`,
`chamberTemperature:`, `releaseTemperature:`, `coolingCoefficient:`), the
material's own properties, the design's `tolerance:`, and
`warpage: implementation:` and `params:`; the user setting
`caeWarpageImplementation`.
""",
    ),
    "sim": Entry(
        "Does what its simulations say",
        "parts, assemblies and scenes that declare simulations (`qual: sim:`)",
        """
Whether the object does what its simulations say it does: each simulation
declared under `qual: sim:` is run - the object placed in its scene and handed to
the simulation plugin its `path:` names - and its `validation:` condition has to
hold over what came back. `pc qual test --simulation` runs these alone, and then
also prints everything the plugin reported (`--json`). It is the most expensive
question asked, and is asked last; the IDE plays each run in the Simulation tab.

### When it does not apply

Anything but a part, an assembly or a scene, and one that declares no
simulation.

### When it fails

- `... ran, and its 'validation' does not hold`: the object did not behave as
  claimed. Run `pc qual test --simulation --json` to see `before` and `after`, then change the
  design, or the condition if the condition is what is wrong.
- `... could not be run`: the plugin or the scene the entry names is not found,
  or the simulator failed; the report says which.
- `... states no 'validation'`: asked about by name, an entry with no condition
  fails; add one over `before` and `after`. Walked to as part of a package, it is
  skipped instead.

It is skipped, with a warning, where the simulator runs in a container and there
is no container runtime here.

### Settings

`qual: sim: <name>:` - `path:` (the plugin), `scene:`, `offset:`, `validation:`,
`params:`, and `feature:`, the feature of the requirements it demonstrates.
""",
    ),
}


def _blocks(text: str) -> list:
    """The blocks of an entry's text: headings, paragraphs, lists and code."""
    blocks = []
    lines = text.strip("\n").split("\n")
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        if line.startswith("```"):
            language = line[3:].strip()
            body = []
            index += 1
            while index < len(lines) and not lines[index].startswith("```"):
                body.append(lines[index])
                index += 1
            blocks.append({"type": "code", "language": language, "text": "\n".join(body)})
            index += 1
            continue
        chunk = []
        while index < len(lines) and lines[index].strip():
            chunk.append(lines[index])
            index += 1
        if chunk[0].startswith("### "):
            blocks.append({"type": "heading", "text": " ".join(part.strip() for part in chunk)[4:]})
        elif chunk[0].startswith("- "):
            items = []
            for part in chunk:
                if part.startswith("- "):
                    items.append(part[2:].strip())
                else:
                    items[-1] += " " + part.strip()
            blocks.append({"type": "list", "items": items})
        else:
            blocks.append({"type": "paragraph", "text": " ".join(part.strip() for part in chunk)})
    return blocks


def describe(name: str) -> typing.Optional[dict]:
    """The entry of the check named 'name', as the IDE draws it; None for a check with none."""
    entry = TESTS.get(name)
    if entry is None:
        return None
    return {"title": entry.title, "applies": entry.applies, "blocks": _blocks(entry.text)}


# Outside code, these mean something to reStructuredText that they do not mean
# in an entry, and are written escaped.
_RST_SPECIAL = re.compile(r"([*|\\])")
# A word ending in an underscore is a reference.
_RST_TRAILING_UNDERSCORE = re.compile(r"(\w)_(?=\W|$)")
# '**words**' is bold in an entry and in reStructuredText alike, so it is kept
# as markup rather than escaped into asterisks the page would print.
_STRONG = re.compile(r"\*\*([^*\s](?:[^*]*[^*\s])?)\*\*")


def _rst_escape(text: str) -> str:
    text = _RST_SPECIAL.sub(r"\\\1", text)
    return _RST_TRAILING_UNDERSCORE.sub(r"\1\\_", text)


def _rst_inline(text: str) -> str:
    parts = text.split("`")
    for index, part in enumerate(parts):
        if index % 2:
            parts[index] = "``%s``" % part
        else:
            pieces = _STRONG.split(part)
            parts[index] = "".join(
                "**%s**" % _rst_escape(piece) if odd % 2 else _rst_escape(piece) for odd, piece in enumerate(pieces)
            )
    return "".join(parts)


def _underline(text: str, character: str) -> str:
    return "%s\n%s" % (text, character * len(text))


# Where the generated part of the page begins and ends.
BEGIN = ".. BEGIN GENERATED FROM partcad.qual.catalog: run 'poetry run python -m partcad.qual.catalog --write'"
END = ".. END GENERATED FROM partcad.qual.catalog"

# What each subtype's section of the page says before its checks.
SUBTYPE_INTROS = {
    "basic": "Checks whose findings are words. `pc qual test --basic` runs these alone.",
    "topology": (
        "Checks whose findings are places on the object, left behind as geometry to look at. `pc qual test "
        "--topology` runs these alone."
    ),
    "sim": (
        "The simulations an object declares under `qual: sim:`, run and judged. `pc qual test --simulation` runs "
        "this alone."
    ),
    "other": "Checks of other tools' own, which plugins supply. None is built in.",
}


def _entry_rst(name: str) -> list:
    entry = TESTS[name]
    out = []
    out.append(".. _test-%s:" % name)
    out.append("")
    out.append(_underline("``%s``: %s" % (name, entry.title), "-"))
    out.append("")
    out.append("**Applies to** %s. ``pc qual test -f %s <object>`` runs it alone." % (_rst_inline(entry.applies), name))
    out.append("")
    for block in _blocks(entry.text):
        if block["type"] == "heading":
            out.append(_underline(block["text"], "^"))
        elif block["type"] == "paragraph":
            out.append(_rst_inline(block["text"]))
        elif block["type"] == "list":
            for item in block["items"]:
                out.append("* " + _rst_inline(item))
        elif block["type"] == "code":
            out.append(".. code-block:: %s" % (block["language"] or "text"))
            out.append("")
            out.extend(("   " + line) if line else "" for line in block["text"].split("\n"))
        out.append("")
    return out


def rst(names: typing.Optional[list] = None, subtypes: typing.Optional[dict] = None) -> str:
    """Every entry as a section of the documentation, in the order 'names' gives (registry order).

    With 'subtypes' -- each name's subtype -- the entries are grouped under a
    heading per subtype, in the order 'partcad.qual.config.SUBTYPES' gives.
    """
    from .config import SUBTYPES, TITLES

    names = names if names is not None else list(TESTS)
    out = []
    if subtypes is None:
        for name in names:
            out.extend(_entry_rst(name))
        return "\n".join(out).rstrip("\n") + "\n"
    for subtype in SUBTYPES:
        mine = [name for name in names if subtypes.get(name) == subtype]
        out.append(".. _qual-%s:" % subtype)
        out.append("")
        out.append(_underline(TITLES[subtype], "="))
        out.append("")
        out.append(_rst_inline(SUBTYPE_INTROS[subtype]))
        out.append("")
        for name in mine:
            out.extend(_entry_rst(name))
    return "\n".join(out).rstrip("\n") + "\n"


def registered() -> list:
    """The names of the built-in checks, in the order they run."""
    from .qualification import Qualification
    from .registry import builtin

    # Whatever cap is already set, so that asking for the names changes nothing.
    return [test.name for test in builtin(Qualification.MAX_CONCURRENT_TESTS)]


def registered_subtypes() -> dict:
    """The subtype of each built-in check, by name."""
    from .qualification import Qualification
    from .registry import builtin

    return {test.name: test.SUBTYPE for test in builtin(Qualification.MAX_CONCURRENT_TESTS)}


def page(text: str) -> str:
    """'text', a documentation page, with its generated part written afresh."""
    start = text.index(BEGIN) + len(BEGIN)
    end = text.index(END)
    return text[:start] + "\n\n" + rst(registered(), registered_subtypes()) + "\n" + text[end:]


PAGE = "docs/source/digital_thread/lifecycle/qualification_tests.rst"


def main(argv: list) -> int:
    with open(PAGE, encoding="utf-8") as stream:
        current = stream.read()
    written = page(current)
    if "--write" in argv:
        if written != current:
            with open(PAGE, "w", encoding="utf-8") as stream:
                stream.write(written)
        return 0
    sys.stdout.write(rst(registered(), registered_subtypes()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
