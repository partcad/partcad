---
name: pc-des-gen
description: Generate PartCAD geometry from a description, automatically deciding whether the request is a single part, a multi-part assembly, a scene (an arrangement of objects - a room, an interior, a workcell, a world), or a 2D sketch and following the matching flow. Use for /pc-des-gen or when the user asks to generate, create, or model something in PartCAD without saying whether it is a part, an assembly, a scene, or a sketch.
metadata:
  partcad: 0.10.107
---

# pc-des-gen
Entry point for PartCAD generation when the user has not said whether they want a
single **part**, an **assembly**, a **scene**, or a 2D **sketch**. The text after
the command (`$ARGUMENTS`) is the description of what to build. Decide which it is, tell the
user your choice, then follow that flow — passing the same description through.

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

Whichever flow you pick holds to this. What it writes as the object's
`requirements:` is what this task introduces from the description, beside
whatever the object already requires, which stays as it is written.

## Decide: part, assembly, scene, or sketch?

- **Part** → `/pc-des-part-gen`. One continuous piece of 3D geometry — a bracket, a
  gear, a housing, a knob. Modeled as a single script, even when intricate.
- **Assembly** → `/pc-des-assy-gen`. Several distinct 3D components that fit or
  move relative to each other — a gearbox, a robot arm, a body with a lid,
  anything joined by fasteners.
- **Scene** → `/pc-des-scene-gen`. Objects arranged where they stand rather than
  put together into a product — a room, a building interior, an office floor, a
  workcell, a table laid out, a world to simulate something in.
- **Landscape** → `/pc-des-landscape-gen`. A piece of the real world, at an address
  or coordinates — its terrain, streets, buildings and trees, from public data —
  to drop objects into and test them there.
- **Sketch** → `/pc-des-sketch-gen`. A 2D profile, outline, or blueprint — a gasket
  shape, a plate outline, a cross-section to be extruded later.

Heuristics:

- "2D", "profile", "outline", "sketch", "cross-section", "blueprint", "trace
  this drawing" → **sketch**.
- One noun, "a"/"single", one manufacturing process, one printed/machined piece
  → **part**.
- Plurals, "with", "attached to", "... and a ...", moving joints, fasteners, or
  named sub-components → **assembly**.
- A place or a setting — "a room", "an apartment", "an office", "a kitchen", "a
  workcell", "a garden", "on the Moon", "in orbit" — or things "standing",
  "laid out" or "arranged" somewhere → **scene**. A product *in* such a place
  is still an assembly, which the scene then places.
- A real place — an address, coordinates, two corners, "the terrain at",
  "this street", "a test ground at" — → **landscape**. What is tested there is
  placed in a scene of the user's own, as `/pc-des-landscape-gen` §5 says.

If it is genuinely ambiguous, ask one short question. Otherwise proceed with your
best judgment and state which you picked — the user can redirect.

A physical claim in the description — it stands, it does not tip, it floats, it
holds a load, it works under water or on the Moon — is part of the request, not
decoration: carry it into the part, assembly or scene flow, which makes the
result ready to simulate and checks the claim with `pc qual test --simulation`.

## Then

- Sketch → follow **`/pc-des-sketch-gen`**.
- Part → follow **`/pc-des-part-gen`**.
- Assembly → follow **`/pc-des-assy-gen`** (which itself uses `/pc-des-part-gen` for
  any missing components).
- Scene → follow **`/pc-des-scene-gen`** (which models its objects as `basic`
  primitives, and uses `/pc-des-part-gen` and `/pc-des-assy-gen` where more detail
  is called for).
- Landscape → follow **`/pc-des-landscape-gen`**, then place what is tested in it
  the way `/pc-des-scene-gen` places objects.

All four settle the dimensions before they model: `/pc-des-sketch-gen` measures
the targets out of whatever the input is — a description, a drawing, a photo, a
3D file — and iterates a sketch until it measures the same, and the part,
assembly and scene flows run it on temporary sketches first, then measure their
own result against the same numbers. Pass every reference image, drawing or
file the user gave through to the flow you pick: those are what the dimensions
are measured from.

The part, assembly and scene flows write down what the object is required to
be as its `requirements:` before judging the result against them, and
`/pc-qual-test` gives a verdict on every one of them afterwards.

All four model what the object **is** - a part is a correct physical body - and
keep two other things apart from it, each explained in the flow that uses it:
`visual:`, the part a *picture* of a part draws in its place and nothing else ever
sees (`/pc-des-part-gen` §5; a floor plan's walls in `/pc-des-scene-gen` §4), and
`private: true`, which keeps an object - a helper sketch, a part's visual, a
layout - to its own package, so that no other package builds on it
(`/pc-des-sketch-gen` §9).
