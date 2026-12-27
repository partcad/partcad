---
name: pc-des-render
description: Render a PartCAD object or a CAD file to a 2D image - PNG, JPEG, SVG or DXF - from one or many viewing angles (front, back, left, right, top, bottom, iso, or an arbitrary direction), with `pc design render` for an object a package declares or `pc adhoc render` for a file that belongs to no package. Use for /pc-des-render or when the user asks to render, draw, screenshot, preview, or produce an image or projection of a part, sketch, assembly or CAD file, or to see it from a particular view, or to draw an object's ports and interfaces on it (--with-ports / --with-interfaces / --with-all). For geometry another CAD tool can open use /pc-des-export or /pc-des-convert.
metadata:
  partcad: 0.10.152
---

# pc-des-render
Produce a picture of a shape: a 2D projection, in `png`, `jpeg`, `svg` or `dxf`.
`$ARGUMENTS` says what to render and, often, from where.

A render is not a conversion. It writes something to look at, not geometry
another CAD tool can go on working with — that is `/pc-des-export` (or `/pc-des-convert`
when the object should *become* the new format). The viewing angle only means
anything here.

Two commands do it:

- **`pc design render`** — an object a package declares. Reads the package's `render:`
  configuration, so the object is drawn the way the package publishes it.
- **`pc adhoc render`** — a file that belongs to no package. PartCAD wraps it in
  a throwaway package, writes the picture, and deletes the package again.

Through PartCAD's MCP server (`pc mcp`) the same command is the `design_render` tool:
its parameters are the options below - `viewport_origin` as `[x, y, z]` or `"x,y,z"`, `turn`
as one number or three, `section` as `{"z": [0, 5]}` or `"z=0:5"` - and with no `path` a PNG
or a JPEG comes back as the picture. What an object can be rendered as is
`output.formats` (through `execute`); a type of the export verb is `design_export`'s.

## 1. Work out which case you are in

Do this before running anything. It is the same first step in `/pc-des-convert` and
`/pc-des-export`.

1. **Is there a package?** PartCAD searches upward for `partcad.yaml`, so look in
   the current directory and above. `pc --no-ansi list all` lists what the package
   holds; if there is no package it says so.
2. **Does the reference name an object?** Check it against
   `pc --no-ansi list parts` / `list sketches` / `list assemblies`.
   `pc --no-ansi info <name>` succeeds only for an object that resolves.
3. **Does a file the user named belong to an object?** Someone who says "render
   `bracket.step`" inside a package usually means the part built from it. Read
   `partcad.yaml` and look for an object whose `path:` is that file — and note
   that a file-backed object *without* a `path:` is `<name>` plus the type's
   extension, so a part `bracket` of type `step` is `bracket.step` whether or not
   the path is written down.

**If 2 or 3 matched, it is an object: use `pc design render` (§3).** That way the
package's own `render:` options apply — its pixel size, its prefix, the viewport
it publishes the object with — and the picture matches every other picture of
that package.

**If there is no package, or the file is not one an object is built from, it is
ad-hoc: use `pc adhoc render` (§4).**

## 2. Make sure PartCAD is available

Resolve a command as `/pc-sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc-sys-setup executable` first.

Pass `--no-ansi` on every run so the output is plain text. It is a global flag
and goes before the subcommand, and it routes the logs to **stderr** — so
capture both streams when reading them: `pc --no-ansi design render ... 2>&1`.

## 3. An object in a package — `pc design render`

```sh
mkdir -p ./out                                          # -O expects the directory to exist
pc --no-ansi design render -t png -O ./out bracket             # a part
pc --no-ansi design render -t png -O ./out gearbox             # an assembly, found by its name
pc --no-ansi design render -t svg -O ./out outline             # a sketch (SVG suits one better than PNG)
pc --no-ansi design render -t png -O ./out -P //pub/std bolt   # an object in another package
pc --no-ansi design render -t png -O ./out bolt -p length=30   # with a value for one of its parameters
```

Formats: `png`, `jpeg`, `svg`, `dxf`, plus any a package implements itself.
`-t readme`, `-t pdf` and `-t html` are documents rather than projections (a
package README, or an assembly's bill of materials and instruction book) — they
take no viewing angle.

The file is written into `-O` and named after the object. Nothing about the
package changes.

A part may declare a `visual:` - another part a picture draws in its place, such
as the one-sided surface a floor plan's solid wall is drawn as. `svg`, `png`,
`jpeg` and the videos draw it; `dxf`, a drawing package's file types and every
export draw the part as it is. `--no-visuals` draws every part as it is in a
picture too, which is what to measure when the question is about the object
rather than its look:

```sh
pc --no-ansi design render -t svg --view top --no-visuals -O ./out living-room   # the walls with their thickness
```

An object that declares `parameters:` is rendered with particular values by
`-p <name>=<value>`, repeated for each — or by naming it `"bolt;length=30"`,
which is the same request, quoted because a shell ends the command at the `;`.
The file is named with the values, the parameters sorted by name and every
item of a list written out — `-p size=M4 -p length=30` writes
`bolt_length_30_size_M4.png` — so renders of several values sit side by side.

## 4. A file with no package — `pc adhoc render`

```sh
pc --no-ansi adhoc render part bracket.step bracket.png
pc --no-ansi adhoc render part --output svg bracket.step        # names the output after the input
pc --no-ansi adhoc render part --input step bracket.dat out.png
pc --no-ansi adhoc render sketch outline.svg outline.png
```

Both types are inferred from the file names; `--input` and `--output` (or `-t`,
as `pc design render` spells it) say them outright. The input may be any type PartCAD
reads — including the scripted ones it cannot write back out (`sdf`, `scad`,
`chili3d`), since reading is all a picture needs. A `.py` is read as `sdf`
unless told otherwise, so a build123d or CadQuery script takes `--input
build123d` or `--input cadquery`.

It takes what `pc design render` takes wherever that means something for a file in no
package:

```sh
pc --no-ansi adhoc render part --input build123d -t svg -O ./out bracket.py      # ./out/bracket.svg
pc --no-ansi adhoc render part --input build123d -t svg -p depth=12 bracket.py   # bracket_depth_12.svg
pc --no-ansi adhoc render part --reproducible bracket.step bracket.svg            # the exact projection
pc --no-ansi adhoc render part -t //builtin/draft:pdf bracket.step                 # PartCAD's dimensioned sheet
pc --no-ansi adhoc render part -e //pub/feature/render/draftwright -t pdf bracket.step
```

- Every picture says "Rendered by PartCAD", small: a raster in its bottom left
  corner, an SVG or a DXF in a strip added under the drawing, which makes the
  canvas taller and moves nothing in it. `--no-credit` leaves it off (here and in
  `pc design render`), which is what anything that *measures* the picture asks for.
- `-O` writes into a directory, under the input's name, when no output file is
  named; `-t` then says the file type.
- `-p <name>=<value>` sets a parameter of a script — a build123d or CadQuery
  script's parameters are its top-level assignments — and the value goes into
  the name of the file, as `pc design render` writes an instance's.
- `-e` reads the file type from a package: one in the public index, or the
  directory of a package on this machine. The output may then be any type that
  package declares.
- `--reproducible` / `--no-reproducible`, and `--turn`: see §5.
- `--style`, `--size`, `--background` and `--quality`: how a PNG or a JPEG is
  drawn, as for `pc design render` (see §5).

The rest of `pc design render`'s options have nothing to act on here: there is no
package to walk, the subcommand says what the file holds, and a file in no
package has no ports, no interfaces and no links.

`urdf` and `assy` are refused here: both only mean anything inside a package. Put
the file in one (`pc import assembly`) and render it with `pc design render`.

## 5. Choosing the angle, and the algorithm

Both commands take the same options for the angle.

`--view` names a direction — `front`, `back`, `left`, `right`, `top`, `bottom`,
`iso`. `--viewport-origin X,Y,Z` says which direction to look from — `0,-100,0`
is the front of any object, wherever it sits — and `--viewport-up X,Y,Z` which
way is up in the picture; each replaces the vector `--view` resolved to, so a
named view can be tilted by giving one of them alone:

```sh
pc --no-ansi design render -t png --view front -O ./out bracket
pc --no-ansi design render -t png --view top --viewport-up 0,1,0.5 -O ./out bracket
pc --no-ansi adhoc render part --viewport-origin 120,-40,60 bracket.step bracket.png
```

PartCAD is Z-up, with `+Y` pointing away from the front view — so `+X` is to the
right of it and `+Z` is up. Left unset, a part is drawn from the front-right-top
corner (`iso`), which is what makes it read as 3D, and a sketch head-on.

`--turn X,Y,Z` turns the object instead of moving the camera — by those degrees
about its own axes, through its middle, or by one number about Z — and goes with
any of the above. `--style shaded` draws a PNG or a JPEG lit and in
perspective, as the IDE's 3D view shows it, rather than as the projection's
lines; `--size` (`512x512` by default, or a name such as `square`) and
`--background` go with it. Both commands take all of these:

```sh
pc --no-ansi design render -t png --style shaded --turn 30 -O ./out bracket
pc --no-ansi adhoc render part --style shaded --size square bracket.step bracket.png
```

These are the same `viewport_origin` and `viewport_up` a `render:` file type is
configured with in `partcad.yaml`, passed for one command instead of written
down. So is `--reproducible` / `--no-reproducible`, which both commands take
too: the file type's `reproducible`, which chooses the hidden-line algorithm —
the exact one, which draws a curve as itself, or the polygonal one (the default
unless the package says otherwise), which draws it as a run of short lines. Pass
one of them when the drawing will be measured: `/pc-des-sketch-gen` §5.2 says why
both are measured, and how. If the user wants an object drawn that way *every* time, put it in the
configuration instead — and note this is only possible for an object in a
package, which is one more reason to prefer §3 over §4 when both would work:

```yaml
parts:
  bracket:
    type: step
    path: bracket.step
    render:
      png:
        viewport_origin: [0, -100, 0]
        viewport_up: [0, 0, 1]
```

## 6. Several angles at once

A rendered file is named after the object, so views written into one directory
overwrite each other. Give each its own directory (`pc design render`) or its own file
name (`pc adhoc render`):

```sh
for view in front top right iso; do
  mkdir -p ./out/$view
  pc --no-ansi design render -t png --view $view -O ./out/$view bracket
done
```

```sh
for view in front top right iso; do
  pc --no-ansi adhoc render part --view $view bracket.step bracket-$view.png
done
```

Then look at the images. Four views — `front`, `top`, `right`, `iso` — describe
most parts; add `back`, `left` or `bottom` only when the shape is not symmetric
about the axis in question.

## 7. Drawing the ports and interfaces

Ports and interfaces are not geometry — a port is a coordinate frame and an
interface is a named set of them — so nothing about them reaches a projection
unless it is asked for. `pc design render` draws them (`pc adhoc render` does not: a
file with no package has none):

```sh
mkdir -p ./out/ports
pc --no-ansi design render -t png --view iso -O ./out/ports --with-ports bracket
pc --no-ansi design render -t png --view iso -O ./out/ports --with-interfaces bracket   # overwrites the above
pc --no-ansi design render -t png --view iso -O ./out/ports --with-all bracket          # both at once
```

`--with-ports` marks and names every port, `--with-interfaces` names each
interface instance and joins it to the ports it owns, and `--with-all` draws
both. `--port <name>` narrows that to one port, repeated for several — named the
way the log names it, which for a port inside an assembly is the path of links
and then the port (`head:head_half_1:TL-m3`). It says *which* ports rather than
that any are drawn, so it goes with one of the three:

```sh
pc --no-ansi design render -t png --view iso -O ./out/ports --with-all --port TL-m3 bracket
```

On an assembly or a scene all three walk everything inside it and place
each child's ports where it put the child, which is how a connection that went
wrong is found: two frames that should have met and did not. Every port drawn is
also named on stderr, which is where the exact string for an Assembly YAML file
comes from — so `--no-ansi`, and read both streams.

The overlays are subject to §6 twice over: each writes `<name>.png` like any
other render and so needs a directory or a name of its own, and a frame offset
along the line of sight is hidden exactly as a feature would be, so an ambiguous
port is worth the same several views the shape got.

A package can ask for this permanently instead, with `with_ports:` or
`with_interfaces:` on one of its `render:` file types. `/pc-des-interfaces-add`
covers reading these drawings when the ports themselves are what is being
worked on.

`--without-port-names` and `--without-interface-names` draw the overlays
without their names, for a picture too crowded to read.
`--with-component-names` puts a callout on every part of the object, joined to
the middle of it, which is how to tell which part of an assembly is which on a
picture; `--with-component-prices` adds each part's price as a second row (its
share of the cheapest supplier quotes, the way `pc supply quote` finds them —
which asks every supplier, so it is slow, and a part nobody quoted has none):

```sh
pc --no-ansi design render -t png --view iso -O ./out/callouts --with-component-names robot-arm
```

`--with-materials` names the material of every *cluster* of one — the faces of
one material that touch or are closer than `materialClusterDistance` in the
user configuration (10 mm unless it says otherwise) — once per cluster rather
than once per part. It is how to check that the CMF a part states is the one
meant; a picture with no callout on it means nothing drawn states a material.

## 8. Rendering part of an assembly

`--filter` keeps only some of the links of an assembly or a scene, so a picture
can be of one sub-assembly without a declaration for it. It takes a JSON or YAML
*file* naming the links, or the same written out on the command line:

```sh
pc --no-ansi design render -t png -O ./out --filter ./head.yaml logo
pc --no-ansi design render -t png -O ./out --filter '{bone1: null, bone2: null}' logo
pc --no-ansi design render -t png -O ./out --filter '[bone1, bone2]' logo
```

A link the filter names is kept and a link it does not name is dropped. A link
named with nothing under it keeps everything under it; a link named with children
under it keeps those children and drops its other ones. A link is named the way
the Assembly YAML file names it — its `name:`, or the part or assembly it places
— which is also the name a `connect:` uses, so read the `.assy` file to find out
what the names are.

It needs the object named, and an assembly or a scene: a part has no links, and
neither has a whole package, so both are refused. It is subject to
§6 as well — the file is the one an unfiltered render would have written, under
the object's own name — so give each filter a directory of its own.

Nothing is written into the package. There are two other ways to ask for the
same thing, and the right one depends on how long the answer should last:

* a `filter:` on a `render:` file type in `partcad.yaml` — per file type, so one
  object can have a picture of one sub-assembly checked in beside the drawing of
  the whole of it. Use this when the user wants the subset *kept*; `--filter`
  overrides it for one run.
* `pc filter FILTER SRC DST`, which writes `DST.assy` and declares it beside
  `SRC`. Use this when the user wants the subset to *become* an object of the
  package — one that renders, exports and has a bill of materials of its own.

Say which you did rather than filtering the same assembly again and again.

## 9. Report what happened

Name the files that were written, with their paths, and which view each one is.
Nothing in this skill changes `partcad.yaml` — say so if the user might have
expected otherwise. If PartCAD printed an error, surface it verbatim; one in
PartCAD itself is `/pc-sys-issue-report`.

When the user wanted a description rather than the pictures themselves,
`/pc-des-describe` writes one from a render.
