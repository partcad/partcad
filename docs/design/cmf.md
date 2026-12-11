# CMF - colour, material and finish: design

This is the design record for CMF in PartCAD: what colour, material and finish an item is, where that comes from,
how it is stored, checked and shown, and why. How to *use* it is the user documentation's job
(`docs/source/digital_thread/lifecycle/design_cmf.rst` and `docs/source/config_cmf.rst`); this file is for whoever
changes it. It carries the design and the requirements together: each section states what is decided, and the
requirements (with the scenarios that pin them) follow in [Specifications](#11-specifications).

Status words used below: **built** is on `devel` (with the pull request it came in, where that helps); **decided** is
agreed and not built yet; **open** is not agreed.

## Contents

1. [Goal](#1-goal)
2. [What PartCAD did before](#2-what-partcad-did-before)
3. [Declarations](#3-declarations)
4. [Names and references](#4-names-and-references)
5. [Where an item's CMF comes from](#5-where-an-items-cmf-comes-from)
6. [Storage: inside the BREP](#6-storage-inside-the-brep)
7. [Conventions and converters](#7-conventions-and-converters)
8. [Manufacturability](#8-manufacturability)
9. [Presentation](#9-presentation)
10. [LEGO, end to end](#10-lego-end-to-end)
11. [Specifications](#11-specifications)
12. [Decisions taken in review](#12-decisions-taken-in-review)
13. [Roadmap](#13-roadmap)

## 1. Goal

A product's colour, material and finish are part of what each of its items *is*. A red housing and a black housing
are two part numbers, ordered, stocked and inspected apart; LEGO sells an *element*, a design in a colour. A CMF
specification names each component by a vendor's catalogue or a standard - a colour by its catalogue name, a material
by its grade (`ABS`, `6061-T6`), a finish by its process and surface (`MIL-A-8625 Type II`, `VDI 3400 Ref 27`) - not
by an RGB value.

So in PartCAD:

- CMF is stated by an item's **definition** - the file or script it is built from, and its type parameters - and an
  assembly can only choose which items it places. CMF an assembly states itself is a picture of what it would look
  like, not a specification ([section 8](#8-manufacturability)).
- What a colour **looks like** (a display value, a hint) is kept apart from the **claim** that it can be sourced or
  made (a declaration).
- CMF is carried **with the geometry**, per face and per solid, so that a two-colour moulding is one item in two
  colours.
- Every view, command, export and document shows CMF the **same way**.

## 2. What PartCAD did before

| Where | What happened to CMF |
| --- | --- |
| `materials:` | Objects addressed as `<package>:<name>`: a name, a density, friction. No display, no claim, no aliases, no parameters. |
| `color`, `finish`, `texture` parameters | Reserved names. `color` was "not implemented yet" and accepted only by homogeneous part types; `finish` and `texture` did nothing. `texture` is no longer reserved: a texture is a colour's display ([section 9.1](#91-textures)). |
| `properties.color` | One `#RRGGBB` per node, inherited downward, drawn by the renderers and the IDE. |
| `wrapper_step.py` | `STEPControl_Reader`: every colour, material and name in the file discarded. |
| `export_step.py` | `STEPControl_Writer` of the flattened compound: no structure, names, colours or materials. |
| Script wrappers | `.wrapped` only; build123d's `.color`, `.material` and `.label` dropped. |
| OpenSCAD | Exported as `binstl`: colourless. |
| Cart and providers | Colour and finish matched as free strings, with `TODO: resolve … as a color object` (and as a finish object). |

## 3. Declarations

**Built** (this change's first pull request).

`colors:`, `materials:` and `finishes:` are three kinds of one **CMF declaration** (`partcad.cmf`). They share their
structure and differ only in their own facts:

| Field | Meaning |
| --- | --- |
| `desc`, `url` | What it is. |
| `display` | How to draw it. A **hint**, never a claim. A colour: any CSS colour notation (`#c91a09`, `rgb(201 26 9)`, `hsl(…)`, `oklch(…)`, `color(display-p3 …)`, `firebrick`), the reference of another colour whose display it takes, or an image to draw its surfaces with, `{image, size, color}` ([section 9.1](#91-textures)); its long form also says the light it gives off, `emission` (a strength, or a CSS colour), and how much light it lets through, `transmission` ([section 3.1](#31-light)). A material: the substance's look as it comes. A finish: `{roughness, metallic, specular}`, from 0 to 1, for a 3D view. |
| `manufacturable` | Whether the declaration is a **claim** that this can be sourced or made as declared. True unless stated. |
| `ids` | What other systems call it: a vendor's number, a standard's code, another CAD tool's library name (`{ldraw: 71, bricklink: 86}`). What converters match against ([section 7](#7-conventions-and-converters)). |
| `parameters` | A declaration may be parametric. Its string fields name parameters in PartCAD's own expression syntax (`%color%`, see `partcad.expr`), not Jinja2's, because `partcad.yaml` is rendered as a template before any reference gives a value. |
| `aliases` | Other names of itself in this package. |
| `type: alias`, `source` | This declaration is another name for the one `source` names, in any package. |

A **material** also states its physical facts (density, friction, viscosity) and may claim a colour for its natural
surface (`color:`): an unpainted aluminium part that states no colour is that colour, and counts as specified. A
**finish** names its process and surface specification through `ids` (`{vdi3400: "27"}`, `{spi: "B-2"}`,
`{moldtech: "MT-11010"}`). A part that states no finish is **as produced**, implied: nothing has to be declared for it.

A **material** also states how light goes through it, as optical facts rather than hints: its refractive index
(`ior`, from 1) and how much of the light it lets through (`transmission`, from 0 to 1) - see
[section 3.1](#31-light).

**A texture is a colour's display.** An image on a surface - wood grain, a fabric - is how a colour is drawn, in the
long form of its `display` ([section 9.1](#91-textures)). It is no CMF component of its own and no parameter: `texture`
was reserved for one, and is not any more. No finish or material states one; a material whose display or colour claim
names a textured colour is drawn with it, as it is drawn in that colour's display.

**Display colours are sRGB.** CSS, STEP (as OCCT writes `COLOUR_RGB`) and 3MF write sRGB; glTF's factors and OCCT's
`Quantity_Color` are linear and are converted at the edge. A colour outside sRGB is clipped channel by channel rather
than gamut-mapped: a display value is a hint. The edge with OCCT is `Quantity_TOC_sRGB`: its STEP reader turns a
`COLOUR_RGB` into linear values and its writer turns them back, so a colour is read as `Values(Quantity_TOC_sRGB)` and
written from it. (`step_cmf` first read `Red()`, the linear value, and wrote a display's bytes as linear ones: the two
cancelled in PartCAD's own round trip and read every other tool's `#C91A09` as `#950301`. Fixed with the exports.)

**PartCAD ships one colour, and no colour standard.** `//builtin/color` declares one thing, the parametric display-only
`rgba` (`//builtin/color:rgba;color=<RRGGBBAA>`, `manufacturable: false`): what anybody uses to colour a picture
without claiming anything. It ships with PartCAD rather than in the public index because PartCAD writes it - for a hex
or CSS colour, and for a source's colour nothing claims - and a reference PartCAD writes has to resolve in any context,
in the version of PartCAD that wrote it. Colour standards are licensed or trademarked, and a package that uses one
declares it itself, as each vendor declares its own colours.

### 3.1 Light

A surface is lit by more than its colour, its roughness and its metalness. Four more values say the rest, each where
it belongs and each optional; a declaration that says none of them is drawn exactly as before.

| Value | Said by | Meaning |
| --- | --- | --- |
| `specular` | a finish's `display` | How strong the specular reflection of what is no metal of the surface is, 0 to 1 (glTF's `KHR_materials_specular`): 0 a surface that reflects nothing, 1 (the default) what the index makes it. A finish's because a coat or a polish changes it and the substance does not. |
| `ior` | a material | The substance's refractive index, from 1 (glTF's `KHR_materials_ior`): 1.5 (the default) is glass and most plastics, 1.33 water, 2.4 diamond. With the specular strength it makes the share of the light the surface reflects head on, `((n - 1) / (n + 1))^2 * specular`, which is 0.04 at the defaults - the number every finish was drawn with. A metal has none: its reflection is its colour. |
| `transmission` | a material, and a colour's long-form `display` | How much of the light that is not reflected goes through the surface rather than into it, 0 to 1 (glTF's `KHR_materials_transmission`): what is behind it shows through it, tinted by its colour. A metal lets nothing through, whatever is said. |
| `emission` | a colour's long-form `display` | The light the surface gives off, added to what it reflects: a strength from 0, in the colour itself (`emission: 2`; 0 is none), or a CSS colour it glows in at a strength of 1 (`emission: "#7CFF5A"`) - glTF's `emissiveFactor` and `KHR_materials_emissive_strength`. |

Which value a face is drawn with follows from what a part says (`cmf.look_of`):

- **The index is always the material's.** A colour cannot change what a substance refracts.
- **A colour a part states is a pigment.** It hides what its material lets through: a red polycarbonate part is opaque
  red unless the colour itself says it is clear (`transmission`) - as a tinted, transparent colour does, the way a
  LEGO trans-red does.
- **A part that states no colour is drawn as its material comes**: in the look of the colour the material claims,
  and letting through what the material does where that colour says nothing of it. Clear polycarbonate is clear.
- **The specular strength is the finish's**, and a part with no finish has the default.
- **The emission is the colour's.** A material glows only as the colour it claims does: an LED's lens glows because
  of the colour it is in.

A material's `ior` and `transmission` are numbers like its density: they may be computed from its parameters
(`ior: "%round(1.3330 - 0.0001 * (temperature - 20), 4)%"`), and the schema holds them to their ranges: an `ior`
below 1 refuses the material, as a negative density does.

## 4. Names and references

**Built.**

A CMF declaration is named as the specification it comes from names it - `Medium Stone Grey`, `PA12, glass filled`,
`6061-T6 (SS)` - with no leading or trailing space. A YAML key is never read as a reference, so a declaration's name
may hold any text.

A **reference** is parsed, and the characters the parser gives a meaning to - `: ; , = # % * ? [ ]` - are written
percent-encoded inside one (`:PA12%2C glass filled`). The parser splits on the raw separators first and decodes each
name and value afterwards (`partcad_utils.utils.parse_parameterized_name`), so finding the separators is what it
always was. When PartCAD writes a name back out it escapes only what would otherwise be misread - a `,` in a value
that also holds an `=`, and a `%` that would read as an escape - so every name that could be written before is spelled
as it was, and a parametric reference can be a value of its own
(`Brick:3004;color=//builtin/color:rgba;color=C91A09FF`).

A reference is **canonicalised** before it becomes part of an item's name (`partcad.cmf.canonical`): aliases followed,
a relative reference (`:stone`, `stone`) made absolute against the package that wrote it, its name escaped. That
happens where a reference is written - an ASSY link's `params:`, an `enrich`'s or an alias's `with:` - so two packages
that alias one vendor colour differently name the same item. A colour value that is no declaration but a colour
(`#C91A09`, `red`) - what a `color` parameter could hold before - becomes the display-only `rgba` of it, with a
warning.

## 5. Where an item's CMF comes from

**Built:** the parameters on every type, a part's declared colour drawn, canonical references, the parameters written
into the payload, propagation through ASSY links, sources and converters ([section 7](#7-conventions-and-converters)),
STEP instance overrides on `pc import`.

Every part type and every assembly type accepts five object-type parameters: `color`, `material` and `finish` (each a
reference to a declaration of its kind), `sourceCmf` and `cmfConvention`. `tolerance` stays with the types that build
one homogeneous body.

When a part is built, each sub-shape's CMF is, component by component:

1. what the **source** states - the file, the script, the OpenSCAD model - converted by the type's `cmfConvention`
   ([section 7](#7-conventions-and-converters));
2. completed by the part's **CMF parameters** for the components still unset. `sourceCmf` decides what the source
   keeps: `keep` (the default) all of it, `drop` none of it, or a list (`[color]`) all but the components it names;
3. for colour, completed by the **material's colour claim**;
4. otherwise **unspecified**: drawn in the display default (OCCT goldenrod, `#DAA520`), and not manufacturable.

Inside a part the more specific sub-shape wins: a face's own over its solid's, a solid's over the part's. The
parameters are ordinary build inputs - keyed, and handed to a script that assigns them - so a variant in another CMF is
built and cached as an item of its own. That is accepted rather than optimised for: parts of one geometry share one
CMF far more often than not.

An **assembly's CMF parameters propagate** to its links as parameter values - colour, material and finish, each for a
link whose own `params:` do not set it and whose item does not state it already - recursively; an imported STEP
assembly writes an instance's overridden CMF as `params:` on that link. An item's own CMF is its own: a variant an
`enrich` fixes stays that variant wherever it is linked, and an assembly only fills in what is left, as a part's
parameters fill in what its source leaves. Either way a
link names the variant its parameters name. But CMF set by an assembly - its own parameters, a link's `params:`, or a
legacy `properties: color:` on it - is a finer-grained way of *drawing* the assembly, not a specification of the items
in it, and it costs the assembly its manufacturability ([section 8](#8-manufacturability)). A colour variant that is
to be made or bought as such is declared as a part - an `enrich` that fixes `color` - and linked by name.

## 6. Storage: inside the BREP

**Built.**

A shape's payload is its BREP followed by a binary **CMF section** and a footer. OCCT's readers read a BREP followed by
anything as the same geometry (verified for `BinTools` and `BRepTools`), so the payload stays a BREP to every reader:
an earlier PartCAD reading a newer cache, the Chili3D end, OCCT's own tools. Geometry and CMF are cached, digested and
shared together; parts of one geometry and one CMF share one entry.

```
payload := brep section footer
footer  := u32 len(section), b"PARTCMF1"                     (little-endian)
section := u16 n, n × (u16 len, utf-8)                       strings: references and origins
           u16 m, m × set                                    the palette
           i32 default                                       the part's own set, -1 for none
           runs(solids), runs(faces)
set     := i32 color, i32 material, i32 finish, i32 origin   string indices, -1 for none
           u8 r, u8 g, u8 b, u8 a                            display colour (sRGB)
           u8 roughness, u8 metallic                         finish display, 0..255 for 0..1
           u8 flags                                          1 colour, 2 roughness, 4 metallic present
runs(x) := u32 count of x, u32 k, k × (u32 length, i32 set)  in TopExp::MapShapes order; -1 for none
           [looks]                                           optional: the sets drawn with an image
           [optics]                                          optional: the sets lit beyond colour and finish
           [uvs]                                             optional: where each face is on an image a file lays
looks   := b"PCTX", u16 k, k × look, u16 j, j × image
look    := i32 set, i32 name, i32 image, f64 width, f64 height   name a string index; mm a copy covers
image   := u32 len, bytes                                    PNG or JPEG, each once
optics  := b"PCOP", u16 k, k × optic
optic   := i32 set, u8 flags, u8 specular, u8 transmission,  0..255 for 0..1
           f32 ior, u8 r, u8 g, u8 b, f32 strength           the emission, sRGB
flags   := 1 specular, 2 ior, 4 transmission, 8 emission present
uvs     := b"PCUV", u16 j, j × laid                          sets whose image the file lays (Texture.laid)
           u32 faces, u32 k, k × uvmap                       faces: how many the shape has
laid    := i32 set, u8 flags, u8 r, u8 g, u8 b               flags: 1 the image is tinted r, g, b (Texture.tint),
           [u8 m, m × (u8 kind, i32 image)]                  2 it has other maps (Texture.maps; images: looks')
uvmap   := u32 face, u8 n, n × (f64 x, f64 y, f64 z,         n is 3 or 4: the face's corners, in the shape's frame
           f32 u, f32 v)                                     unplaced, each with its place (u across, v up)
```

`looks` comes after everything a reader that knows no textures reads, so such a reader - an earlier PartCAD - reads every
set, with the colour it is drawn as where no image can be, and stops. The image itself is in the section rather than
named by it: a payload is drawn in a sandbox, a remote one included, and sent to the IDE, and wherever it goes its image
has to go too. That costs a copy of the image per distinct payload drawn with it - which is why an image is held to
16 MB and a few hundred kilobytes is what one should be - and nothing per placement, since a payload is shared.

`optics` comes after `looks` for the same reason: a set's specular strength, index, transmission and emission
([section 3.1](#31-light)) are in a trailer of their own, so a reader that knows only textures reads them and stops,
and one that knows neither stops before both. A section that says none of them is the bytes it was, and so is a
set's digest: a payload's cache key moves only where a set says one of them.

`uvs` comes after `optics`, again for the same reason: which images a file lays on its faces itself and where each face
is on its image ([section 9.1](#91-textures)). A reader that stops before it lays every image by the box, at its size,
as it laid every image before - the picture is wrong only on a part read from such a file, and a section with no such
image has no `uvs` and is the bytes it was. A map is kept only where an image the file lays draws its face
(`Section.compacted`): a package that claims the file's name for a colour of its own draws its own image, by the box.

Sub-shapes are addressed by their index in `TopExp::MapShapes` order, which is stable through PartCAD's codec
(verified for a box, a boolean result and a compound of three solids) and through `wrapper_common.solidify`, which
reuses a shell's faces. A producer hands `ocp_serialize` a mapping keyed by sub-shape identity, and indices are
computed at encode time. An operation that rebuilds faces (sewing, unifying, a boolean) carries CMF through OCCT's
history, or drops it with a warning - never silently.

A part's own CMF - its parameters - is written into the section by the **core**, not by each wrapper: after the part is
built and after any `offset`/`scale` (which rebuilds the payload), the core opens the payload with its bounded reader,
completes or replaces the section as `sourceCmf` says, and compresses it again (`partcad.cmf.apply_declared`). It needs
no kernel - the section is bytes after the BREP - so every part type gets it the same way, whatever built it. It is
applied each time the part is read, from a build or from the cache, and is **not** cached: what it comes to turns on
declarations the shape's cache key does not cover (what a colour's declaration says to draw it in, and later which
declaration claims a name a source uses), and an entry written with one package's answer would be served to another
package sharing the geometry. A part that states no CMF pays one dictionary lookup for it. What *is* cached with its
parts is an assembly's tree, and a file made from a tree: so an assembly's key covers what each of its items' CMF comes
to - the references, what their declarations draw them in and whether they are claims, and a version of the rule
(`cmf.key_of`) - and a drawing's or an export's key covers each node's summary (`shape_envelope.description`). Neither
adds anything where nothing states CMF, so those keys are what they were. A payload several nodes carry - the compound a script's components are pieces of - is given one
section, and those components are drawn in the part's own set: their faces are the compound's to address.

Whoever writes a section also records a **summary** in the node's `metadata` - the sets with their face and solid counts, and what
is unspecified - cached with the geometry, for consumers that do not load the CAD kernel: `pc qual test`, the BOM views, the
IDE's CMF tab. A drawing reads it too, to open a payload's section only where it addresses faces one by one: nearly
nothing does, and a drawing costs what it cost before.

*Rejected:* a separate table on the node (it pays off only when one geometry carries many CMFs, the case not optimised
for, and splits one fact across two places every reader joins); OCCT's XBF document (deterministic, but a different
format to every reader and bound to OCCT versions); one solid per CMF (a painted face is not a solid).

## 7. Conventions and converters

**Built:** the convention, the readers of STEP and IGES (through XCAF), of the native CAD formats (through the STEP
cadmpeg converts them to), build123d, CadQuery, OpenSCAD, 3MF and OpenUSD, `set_cmf`, the lookup by `ids`,
`cmfConventions:`, and STEP instance overrides on `pc import`. **Decided:** the `ldraw` reader
([section 10](#10-lego-end-to-end)). **Open:** a converter that has to run code of its own.

**One PartCAD convention.** On a shape, CMF is a palette of sets; each holds a canonical colour, material and finish
reference (each optional), the display values resolved for them, and their origin. Each solid has a material; each
face a colour and a finish, defaulting to its solid's.

**Converters** map another tool's convention into it. `cmfConvention` names one; each type has a default (`step`,
`3mf`, `gltf`, `obj`, `openscad`, `build123d`, `cadquery`, `ldraw`; `partcad` takes references, as `set_cmf` writes
them).
A source's reader - the wrapper that reads its file or runs its script - writes the source's facts into the CMF
section as they were stated, in sets of origin `raw:<convention>`: a colour's RGB and its name where it has one, a
material's designation. The core converts every such set as the part is read, before the part's own parameters
complete it, so nothing outside the core ever sees one. Converting is a lookup by `ids` among the declarations in
scope (the part's own package first, then the convention's `catalogs`), with the case folding the tool uses. A colour
it cannot match becomes the display-only `rgba` of the stated value; a material or finish stays unset, for the
parameters to complete; each is reported once per part. A package declares conventions of its own in
`cmfConventions:` - a variation on a builtin one, with its own `ids` key, `catalogs` and case folding - and a part
names one in `cmfConvention`, which never applies to what `set_cmf` said in PartCAD's own terms. A converter that has to
run code of its own (a tool whose names cannot be matched by a table) would be an implementation a package supplies,
the way file types are under `render:`; none needs one yet.

Built: `partcad` (identity), `step`, `build123d`, `cadquery`, `openscad`, `3mf`, `gltf` and `obj`; a CSS colour written where a
reference belongs is read as its `rgba` ([section 4](#4-names-and-references)). A STEP file PartCAD wrote states its
references in an attribute of its own ([section 9](#9-presentation), "Exports"), and the reader states them in sets of
origin `raw:partcad`, as `set_cmf` does: PartCAD's own terms, which no `cmfConvention` applies to. A reference that does
not resolve where the file is read is what an unclaimed name is - a colour drawn as stated and display-only, a material
or finish left for the parameters - and is not looked up under `ids.step` by its value.
`usd` is the `usd` part type's: a face's look named as its USD material is (`displayColor` where none is bound), with
the colour, and the roughness and metalness, the stage says, which a part type states beside its designations
(`wrapper_part_type`, which takes a specular strength, an index, a transmission and an emission too) and which are
drawn where no finish claims the name; it reads none of the rest of a USD material's light yet (`emissiveColor`,
`ior`). The `gltf` reader (`wrapper_import_gltf`)
states a primitive's material as glTF does: its name as the colour (a nameless one as the `#RRGGBB` it draws), its
linear base colour as sRGB, its roughness and metallic as the finish's display, its `emissiveFactor` and the
`KHR_materials_emissive_strength`, `_ior`, `_specular` and `_transmission` it uses, and only what the material states -
glTF's defaults of 1 are not stated for it; an extension it uses says its own default where it says nothing more, as
glTF reads it. Its `baseColorTexture` (a PNG or a JPEG: in the binary chunk, a `data:` URI or a file beside the `.gltf`,
which `gltf_companions` already copies and keys on) is the set's image, laid by the file (`Texture.laid`): each face's
triangle's corners and their `TEXCOORD_n`, moved as `KHR_texture_transform` says, are its `UvMap`
([section 9.1](#91-textures)); a material drawn with an image and no factor is drawn elsewhere in the image's mean
colour, which the core works out (`cmf_texture.mean_of`). A material
PartCAD's glTF export wrote is read as the references under its `extras.partcad`, in sets of origin `raw:partcad`, as
the STEP attribute is. The set covering most of a solid is the solid's (a material is a solid's, so the faces' agreed
one is said of it), and faces in another say theirs, so a part exported to glTF reads back with the sets it had.
The `obj` reader (`wrapper_obj`) states a face's material (`usemtl`) the same way, through the same code
(`cmf_capture.note_bodies`): its name as the colour, the `Kd` its `.mtl` library declares as the colour it displays
(with `d` or `Tr` as the alpha), `Pr` and `Pm` as the finish's display, and its `map_Kd` as the set's image, laid by
the file: each face's corners' `vt`, moved and scaled as the statement's `-o` and `-s` say (`mtl_map`), are its `UvMap`
([section 9.1](#91-textures)). The image is read beside the library, only at or below the OBJ's own directory, a PNG
or a JPEG of at most 16 MB; `obj_companions` lists it, so `pc import part` copies it and the part is keyed on it.
The Phong model the rest of a library states is said in PartCAD's light ([section 3.1](#31-light),
`wrapper_obj.optics_of`), each statement as what it means there and only under an illumination model (`illum`) that
uses it - a library states `Ks`, `Ni` and `Tf` whatever its model, and a model that does not use one says nothing by
it: `Ns`, the exponent of the specification's Blinn-Phong highlight `(H . N)^Ns`, is the roughness PartCAD draws that
highlight with, `(2 / (Ns + 2))^(1/4)` (the inverse of `shininess_of`), where `Pr` says none; `Ks` is the specular
strength, as a share of what the index reflects head on (`((n - 1) / (n + 1))^2`, 0.04 at 1.5), at most all of it, and
said only where it is less; `illum 0` and `1`, which have no highlight, are a specular strength of 0 and say no
roughness; `Ni` is the index under `illum 5`, `6` and `7`, which reflect as Fresnel does or refract, from 1; `Tf` is
the transmission, as the share its filter lets through, under `illum 6` and `7`, which refract the light they let
through; and `Ke` is the emission, at the strength of its brightest channel where that is more than 1. A library
PartCAD's OBJ export wrote carries the references after each `newmtl`, in a comment (`# partcad.cmf {...}`), read in
sets of origin `raw:partcad` as glTF's `extras` are. What else a material states that changes how it looks - its other
maps, a `map_Kd` it cannot draw and the options that change more than where it lies (`-clamp`, `-mm`, ...), `Ps`,
`Pc`/`Pcr`, `aniso`/`anisor`, a spectral or XYZ colour, an index below 1 - is said, once per part, not to be carried
(`wrapper_obj.unread_warning`); `Ka`, which PartCAD's light has no place for and nearly every writer states, is not.
`note_bodies` gives a body its commonest set only where every face's set says how it is drawn: a face in a material
that draws nothing (a name the library does not describe) would otherwise come back in the body's colour wherever the
part is read again, since a solid's colour is what its uncoloured faces take (a STEP file says it of the solid).

**Appearance names.** `gltf`, `obj` and `usd` are appearance conventions (`Convention.appearance`): what such a file
calls a material is one name for how a surface looks - its colour, its finish and what it is made of at once. Its
reader states it as the colour; the converter looks it up as a colour, a material and a finish, each of which may
claim it, and reports it only when none does. A colour nothing claims is the display-only `rgba` of its value, which
then keeps the source's name in a second parameter (`//builtin/color:rgba;color=CC1A0AFF,name=red_paint`,
`cmf.rgba_reference`), so that an export names the material as the source did (`cmf_export.reference_name`): an OBJ
read and written again keeps its material names.
`ldraw` is partcad-ldraw's to read. Open: telling the CAD tool that wrote a STEP file from its `FILE_NAME`
originating system, and conventions of its own for each of the tools the public index holds STEP files from
(`solidworks`, `onshape`, `fusion`, `inventor`, `creo`, `nx`, `catia`); a package declares such a convention in
`cmfConventions:` meanwhile.

### 7.1 Conventions surveyed

From vendor and standards documentation; *unverified* marks what could not be confirmed from a primary source.

| Source | Colour / appearance | Material | Finish | Occurrence overrides | Variants |
| --- | --- | --- | --- | --- | --- |
| STEP AP214/AP242 (CAx-IF *Model Styling and Organization* v1.10) | `STYLED_ITEM` chains ending in `COLOUR_RGB` or one of 8 pre-defined colours; a face is an `OVER_RIDING_STYLED_ITEM` over its solid; an assembly node's style overrides its parts' | material and density as `PROPERTY_DEFINITION`s; OCCT writes them on the product only | a user-defined attribute (the CAx-IF UDA practice's own example is "surface finish"); AP242 `surface_texture_representation` under `surface_condition` | `CONTEXT_DEPENDENT_OVER_RIDING_STYLED_ITEM`, display data | none |
| OCCT XCAF | `ColorGen`/`ColorSurf`/`ColorCurv` down to faces; `VisMaterial` (PBR) for visualisation | `XCAFDoc_Material`: name, density | none | SHUO instance colours | none |
| SOLIDWORKS | face > feature > body > part, a component's above all | per part or body, from `.sldmat` | custom properties | display states | configurations |
| Onshape | part, face, feature | per part, from CSV libraries | none | none | configurations |
| Fusion / Inventor | appearance over the material's look, face > body | per body; iProperty `Material` | Inventor's Finish feature, per face | design views, display data | iPart members with part numbers |
| Creo / Windchill | `.dmt` appearances | `PTC_MASTER_MATERIAL` (part), `PTC_ASSIGNED_MATERIAL` (body) | none | appearance states | family tables; Options & Variants ("Color") |
| NX / Teamcenter | studio materials apart from physical (*unverified*) | per body | colour, texture and gloss rules | none | an uncoloured part exploded into colour-variant items |
| CATIA / 3DEXPERIENCE | covering material | core material | covering material | none | none |
| Fashion / consumer PLM | colour library records | material-colour palettes | none | none | a colourway is a SKU |
| 3MF | `basematerials`: a name "to convey design intent" and an sRGB `displaycolor` "for rendering purposes only" | the base material | display properties apart from the material | forbidden on components | none |
| glTF 2.0 | material per primitive; linear PBR factors | none | `KHR_materials_*` | needs another mesh | `KHR_materials_variants`, one per SKU |
| OpenSCAD | `color()`, the outer call wins; snapshots with Manifold write it to 3MF, 2021.01 only previews it | none | none | none | none |
| build123d | `.color`, `.label`, `.material` (0.13: a `FinishedMaterial`); innermost wins | as left | as left | none | none |
| CadQuery 2.7 | `Assembly.add(color=…)` | `Material` (wraps `XCAFDoc_Material`) | none | none | a product per (colour, shape) |
| LDraw | a code per triangle; `16` is "the colour that places me" | implied by the code (`RUBBER`) | implied by the code (`CHROME`, `PEARLESCENT`, `METAL`) | none | none |
| OpenUSD | a material bound to a mesh or a `GeomSubset` of its faces: `UsdPreviewSurface`, MaterialX, MDL (OmniPBR); a texture gives a colour per face; `displayColor` where none is read | none in the schema; SimReady's material names (`opaque__metal__...`), a physics binding | the shader's roughness and metalness | composition, instancing | variant sets |

What this decided: colour and physical material are separate everywhere, and a material may lend a default look;
material sits at part or body level and appearance goes down to faces; occurrence overrides are display data in every
CAD tool, while PLM turns released colour variants into items; precedence differs between tools (outer wins in STEP
assembly styles, OpenSCAD and SOLIDWORKS components; inner wins in build123d, CadQuery and face-over-body everywhere),
so PartCAD keeps one rule and a converter states its source's in it (the `step` converter turns an assembly node's
overriding style into `params:` with `sourceCmf: [color]`); and real identifiers contain spaces, `( )`, `+`, `<` `>`,
`@`, `°`, `µ` and now and then `,` `:` `#` `[ ]`, which is what [section 4](#4-names-and-references) admits and escapes.

## 8. Manufacturability

**Built:** the `cmf` check, as a warning, and `cmf: {require: true}` on an object or a package to make it fail; the
connectivity exemption. **Decided:** making it an error by default.

`pc qual test` gains a `cmf` check. It is a warning first, an error for packages that opt in next, and an error by default
once the public index passes it - the path `tolerance` took.

- **A part to be made** (manufacturable and not purchased) passes only if every solid has a material and every face a
  colour (a material's colour claim counts), each resolving to a declaration with `manufacturable: true`. A finish
  that is stated must be one too; none stated is as produced. A display-only colour fails it, and so does a
  converter's unmatched colour - a STEP part completes it through its parameters, or replaces it with
  `sourceCmf: drop`, so that every solid and face of a STEP part to be made is specified, by the file or by the user.
- **An assembly that sets CMF** - its own CMF parameters, a link's CMF `params:`, or a `properties: color:` - is
  manufacturable if and only if it declares its own `vendor` and `sku`. A link's CMF-parameterised item counts as a
  non-manufacturable part of it: the CMF is there to draw the assembly, and a specification would have been a part.
- **A purchasable assembly** (one declaring `vendor` and `sku`, or its `enrich`) is judged by its own CMF: its CMF
  parameters are its claim and decide how it is drawn. Neither this check nor the connectivity rule against
  `location:` descends into it, so a wheel sold assembled may place its rim by coordinates and hold a tyre part with no
  material.

## 9. Presentation

**Built:** `pc list colors|materials|finishes`, `pc info`'s CMF section, drawings per face, a shaded drawing's finishes,
a glTF material per colour,
the exports (STEP through XCAF, glTF, 3MF, URDF; the formats with no CMF warn), textures
([section 9.1](#91-textures)), and in the IDE the explorer's declarations, the CMF tab, the BOM and Build vs Buy
columns and per-primitive colours, and the "Materials" callout (the 3D and 2D tabs, `pc render --with-materials`): one
name per cluster of a material - its faces that touch or are closer than the user's `materialClusterDistance` - found
by `material_clusters.py` among the wrappers, from a face's solid's material, else its own set's; and in the 3D view a
finish's roughness and metallic, lit as a shaded drawing lights them on every renderer, with the specular strength,
index, transmission and emission of [section 3.1](#31-light), and an item or a set of the CMF tab singled out. **Open:** what the "Exports" item lists as open, and `pc ide view` of a declaration.

CMF is always shown as its three components in the order colour, material, finish: each by its declaration's name, with
a swatch of its display where the medium allows, marked when it is display-only or unspecified, and with its origin
where there is room.

- **CLI:** `pc list colors`, `pc list materials`, `pc list finishes` list name, display, display-only mark and
  description alike, and after them how each is lit where it says so (`(ior 1.586, transmission 0.89)`,
  `cmf.look_words`); `pc info` of a part gains a CMF section, and of a declaration says its `Ior` and `Transmission`.
- **IDE explorer:** colours, materials and finishes appear beside the other objects, after them, in that order - the
  daemon's package contents carry `colors`, `materials` and `finishes`, read off the declarations as `pc list` reads
  them, with nothing of another package loaded to list them. A row says the display as written and marks one that is
  display-only. Opening one shows a simplified Digital Thread, as an interface does: the Design tab only, selected and
  not shown, and in it the CMF tab only - one tab is no choice, so neither strip is drawn and the CMF pane is the
  panel. There is nothing for PartCAD to draw, so the extension makes that show itself, with no object in it, and the
  tab asks the daemon by the declaration's kind (`cmf.info`), which is the one thing that finds a declaration: its name
  is no object's. It says the name, a swatch of the display (a material's colour claim; a finish's roughness and
  metallic instead, and a row for the light it says, [section 3.1](#31-light)), the description, whether it is a claim
  or display-only, the canonical reference (an alias
  resolved), the `ids`, the aliases, a parametric declaration's parameters, and the rest of what `pc info` says of it.
  The next object shown goes back to the Design tab that was open before the declaration.
- **IDE Digital Thread:** a CMF sub-tab under Design, beside 3D, 2D and Draft (`pc ide view --design-cmf`), drawn from
  `cmf.info`: for a part its one item, for an assembly or a scene every part it holds and every sub-assembly in it
  bought whole - the items the `cmf` check judges, once each with their count - each with its sets (colour, material,
  finish, each by name with a swatch and a display-only mark, then how it is lit beyond that - specular, index,
  transmission, emission, where said - then faces, solids and origin), what is unspecified, and
  what keeps it from being specified in the check's own words; the incomplete ones first, and above them what an
  assembly sets itself. The daemon orders and judges them, by `partcad.qual.basic.cmf`; the tab draws. It builds what it
  reports on, as `pc qual test` does, which the 3D view beside it has done already. The BOM and Build vs Buy views get Color,
  Material and Finish columns (the Material column Build vs Buy had becomes the three), from a `cmf` on each line item
  and tree node: the summary recorded with the item's geometry where it has been built, and what it declares otherwise
  (`partcad.cmf.own_info`, marked `declared`) - nothing is built to fill a column. The 3D view keeps each primitive's
  own colour: a primitive whose glb gives it a material is drawn in that colour, with the viewer's own material and so
  its shading, the Opacity slider and the flicker, and one with none keeps its node's colour as before.
  - **Finishes.** The faces whose set says a roughness, a metalness or any value of [section 3.1](#31-light) are a
    primitive per look, written by PartCAD (`wrapper_gltf._with_looks`, as the faces of an image are), with a
    material saying the finish as glTF does (`metallicFactor`, `roughnessFactor`, `emissiveFactor` and the
    `KHR_materials_*` extensions) and again as `extras.partcadFinish`: the roughness and metallic always, their
    defaults (roughness 0.5, no metal) filled in, and the specular strength, index, transmission and emission
    (`{color: "#RRGGBB", strength}`) only where they are said, which the viewer gives their own defaults. A face with a
    finish and no colour has a null `partcadColor` and is drawn in its node's colour. The viewer draws such a primitive
    as `finished_light` draws it (`finish.ts`), still with its Phong material: the shininess from the roughness, the
    specular colour what a dielectric reflects head on (`((n - 1) / (n + 1))^2` times the specular strength, the 0.04
    of the defaults) blended into the colour by the metalness (into the image's colour at each point, on a face drawn
    with one), the share it reflects at a glance the specular strength where it is no metal (three's
    `specularStrength`), the diffuse colour times `(1 - metallic) * (1 - transmission)`, the emission added (three's
    `emissive`, linear, times its strength), and the room's reflection - every light of the rig evaluated along the
    mirrored view direction. Three's Phong material has no such term, nor a specular strength that dims the share
    reflected at a glance, so each renderer is given them its own way from the one formula: WebGL a patch to the
    Phong shader (`onBeforeCompile`), WebGPU a lighting model of its own (`finishNode.ts`; its node materials drop
    shader patches), the canvas painter the same arithmetic per triangle with the lights it draws with
    (`painter.ts`). Rendered through WebGL and through WebGPU, it agrees with `finished_light` to within a fraction
    of a percent, at every specular strength and index the test draws and with a glow. What a surface lets through
    is a blend rather than a refraction: what is behind it, times `(1 - opacity) + opacity * transmission *
    (1 - metallic) * colour`, a constant blend colour (the canvas painter multiplies, then adds, over the pane's own
    background, which it paints first). WebGPU blends into a linear target before tone mapping and WebGL after it,
    so what shows through differs slightly between the two, and the test leaves transmission out. Every backend draws
    the view's background into the frame, opaque (a scene's `background:`, else the user's setting, else `#1F1F1F`),
    so a clear face always has something behind it: on WebGPU, whose output pass unpremultiplies before tone mapping,
    a highlight or a glow over a pixel of alpha 0 used to come out empty. A primitive with no finish is drawn as before.
  - **Opacity.** Below 100% on the slider a finished face is drawn as the plain material of its colour, on every
    renderer, with neither its glow nor what it lets through: the slider is for seeing into a model, and a half-clear
    metal is black where the inside should show. The switch is a change of values (`setFinishShown`), never of
    program. A colour that is see-through of itself
    (`#RRGGBBAA`, glass) keeps its finish at 100%.
  - **Singling out a set.** The CMF tab's "Show in 3D", on an item and on each of its sets, opens the 3D view with
    that singled out (`choice.ts`): what was chosen is drawn as it always is and everything else faint (12% opaque,
    plain, never in front of what was chosen), and a chip over the view says what is shown and takes it away. Faint
    rather than flickered as a tree row is when pointed at: a set is chosen to be turned and looked at, which a
    flicker that comes and goes with the pointer does not allow, and the faces of a set are often a few among many. A
    payload whose section addresses faces or solids one by one is written all by PartCAD, a mesh per look and per set
    (`wrapper_gltf._split_by_set`; OCCT's writer made one mesh of two sets of one colour), each mesh saying in
    `extras.partcadSets` the colour, material, finish and origin of the sets its faces are in - a face its own set's,
    filled from the part's, and its solid's (`_face_sets`): the sets `Section.summary` counts, which are the rows of
    the tab. A mesh that says nothing is a part in one set, and in whichever set of its item is chosen. An item is
    found by name: every node that is it, and everything under one. The choice is kept while the same object is shown
    again, and goes with another.

  *Open:* `pc ide view` of a declaration, which `inspect.object` does not know as an object, as the explorer's show
  is made by the extension rather than sent by PartCAD.
- **Drawings:** SVG, PNG and JPEG draw each face in its display colour, still as one hidden-line drawing; an edge
  between two colours is drawn once per colour, the later on top. A drawing is on white, so a colour too light to see
  there (relative luminance above 0.5; goldenrod is 0.42) is drawn darker, hue kept: a white face is drawn in grey
  lines rather than invisible ones.
- **Shaded drawings** (`pc render --style shaded`, PNG, JPEG and video, `raster_scene`): a face whose set says a
  finish's roughness or metalness is lit as a metallic-roughness surface - its highlight as sharp as it is smooth
  (Blinn-Phong, shininess `2 / r^4 - 2`, which is three's 30 at the default 0.5), tinted by its colour as far as it is
  metal, as strong as its specular strength and index make it, its diffuse light what is no metal of it and is not let
  through, its emission added, and the room's light reflected - `finished_light`; what is behind a face that lets light
  through shows through it as it does in the IDE. A face whose set says none of it is lit with three's Phong material
  as before, and a drawing with no finish anywhere is the same bytes it was.
- **glTF:** the faces of one colour are one mesh with that colour's material, so a part of one colour is still one
  primitive; the IDE draws each such primitive in its own colour (above). Where a section addresses faces or solids
  one by one, the glb the IDE draws has a mesh per set instead, each saying its sets, and the faces of a finish have
  it in their material (above).
- **Exports** (`wrappers/cmf_export.py`, read off `shape_tree` and each payload's section; a face nobody coloured is
  written uncoloured, not in goldenrod):
  - **STEP** through XCAF (`step_cmf.Writer`): a product per part and per assembly, named after it, and a component per
    placement, named after its link; a part placed several times is one product, unless an assembly lends it a colour
    its section leaves open, which makes another. Each face's display as sRGB on the product, on a solid or on the face,
    whichever says it once. The material on the product where every solid shares one, named by its **reference** (what
    the `partcad` convention reads it back as), described as its declaration says, and with its density in g/cm³; the
    core resolves those (`output.CMF_KEY`, `cmf.export_facts`), since the export runs where declarations are not. And
    **PartCAD's references** for every face and solid - colours by the declarations that claim them, finishes, a
    material per solid, and how a set is lit (its roughness, metalness and specular strength, its index, transmission
    and emission, [section 3.1](#31-light)), whether or not it names a finish (an OBJ's `Pr`, `Pm` and `Ns` name none) -
    as one user-defined attribute per part's product, `partcad.cmf`: JSON of the sets and the runs a section addresses
    faces and solids with, percent-encoded so no STEP string escaping touches it. An image a file laid itself, which no
    declaration holds, is in it too, base64 under `images`, with where each face is on it under `uvs` (`[face, [[x, y, z,
    u, v], ...]]`, the corners in the product's own frame) - a declaration's image comes back with its reference. It is written in
    the CAx-IF `GENERAL_PROPERTY` form, on the product definition's *shape*: OCCT 7.9's writer writes no user-defined
    attribute at all (no `SetMetaMode`), its reader reads only that form into a `TDataStd_NamedData` (keyed by the
    `PROPERTY_DEFINITION`'s name), and it takes every descriptive item on a product *definition*'s properties for the
    material's name. Names are written after the transfer, since OCCT writes a non-ASCII `TDataStd_Name` encoded twice.
    The reader takes the attribute where it still describes the product - its face and solid counts, and every face in
    the colour the file draws it in - and reads the file by value, saying so, where another tool has changed it.
  - **glTF**: a material per set, named after its colour, material and finish, the display as a linear
    `baseColorFactor`, the finish's roughness and metallic, the emission as a linear `emissiveFactor` (with
    `KHR_materials_emissive_strength` where it is not 1), `KHR_materials_specular`, `_ior` and `_transmission` where
    they are said (and in `extensionsUsed`), the references under `extras.partcad`. OCCT's writer makes
    a material of a colour only, and one of two sets drawn alike, so each set is handed to it in a made-up colour that
    numbers it and given its own material afterwards. A set drawn with an image is not handed to it at all: PartCAD
    writes the faces of each such set of a part as a mesh of its own, in the part's frame, with `TEXCOORD_0` laid as
    the IDE draws it (`wrapper_gltf._textured_mesh`), and a node per placement of the part; its material's
    `baseColorTexture` is the image, embedded once in the binary buffer (the `.bin` of a `.gltf`), over a
    `baseColorFactor` of its tint (white where it has none) that keeps the set's alpha (`export_gltf._with_images`).
  - **3MF** (`cmf_3mf`): a `<basematerials>` base per set, its name and its display (`#RRGGBBAA`), the object's
    `pid`/`pindex` its commonest and each other triangle's `pid`/`p1`, counted off the mesh CadQuery's writer writes;
    faces left uncoloured in a coloured object are in a base named `unspecified`, which the reader reads as nothing.
    Where a set has a finish, the group's `displaypropertiesid` names a `<m:pbmetallicdisplayproperties>` of the
    Materials and Properties Extension, a `<m:pbmetallic>` per base in order, stating `roughness` and `metallicness`
    where the set does (the extension's defaults otherwise); the reader reads them back. A set drawn with an image is
    drawn with it as that extension draws one: the image a part of the package (`3D/Texture/<digest>.png`, typed by a
    `Default` and related to the model), a `<m:texture2d>` naming it, and a `<m:texture2dgroup>` of a `<m:tex2coord>`
    per place on it a triangle's corner is - laid as every drawing lays it (`cmf_export.TriangleTextures`), `v` up the
    image as 3MF has it - which a triangle in its object's base material, drawn with an untinted image, names itself
    (`pid`, `p1`-`p3`), the base being what it is drawn as where no image can be. Any other names a
    `<m:multiproperties>` layering its base material, the texture group over it (`mix`) and, for a tinted image, a
    `<m:colorgroup>` of the tint (`multiply`), a `<m:multi>` per base and place - so every triangle's base is still
    said. The reader reads both back (`cmf_3mf.read`, `cmf_capture._note_triangles`), and a file another tool wrote the
    same way, a triangle in no base drawn over white; a texture whose image the package lacks, which lib3mf refuses
    whole, is dropped from the copy it reads (`cmf_3mf._missing_textures_dropped`). The rest of how a set is lit is
    written where the extension says it, and only there. A base material group names one kind of display properties,
    each meaning something of its own, so a set is shown by the kind that says most of it, a group per kind where the
    sets need more than one (`cmf_3mf._kind`): `<m:translucent>` for a set that lets light through and is no metal - a
    clear medium (`attenuation="0 0 0"`: nothing says it absorbs, and the extension's attenuation is per metre, which
    a share of light is not without a thickness) of its index, per channel, and its roughness; `<m:pbspecular>` for
    one that is no metal and says a specular strength or an index - its `specularcolor` is, as the extension defines
    it, the reflectance head on, which is what those two make of a surface (the index's Fresnel reflectance times the
    strength, as sRGB grey), and its glossiness one less its roughness; `<m:pbmetallic>` for every other, as before.
    A set's metallic-roughness image is its texture group's `<m:pbmetallictexturedisplayproperties>`: the extension
    reads two separate images each from its red channel (or its grey), so glTF's packed image is split - green the
    roughness, blue the metalness - into two grey PNGs (decoded by Pillow where the sandbox has it and by
    `cmf_3mf._png_pixels` otherwise; a JPEG needs Pillow, which every sandbox in a container has, and where a conda
    or venv sandbox has none the image is not split and the export says to add Pillow to the `pythonRequirements:`
    of what runs it - `pillow_required`, the one wording of every sandboxed script that needs Pillow), multiplied by
    the set's finish
    (`roughnessfactor`, `metallicfactor`, where it says one), a group per finish the image is drawn with. A texture
    with other images and no colour image is written with its blank image, so that they are laid somewhere.
    What neither specification has a place for - an emission (no display properties say one), a specular strength
    beside a metalness, a share of light let through short of all of it, an index under `<m:pbmetallic>`, and a
    texture's normal, occlusion and emissive images - is kept in PartCAD's own part of the package,
    `3D/PartCAD/cmf.json`: an attachment related to the model by PartCAD's own relationship type
    (`https://partcad.org/schemas/3mf/2026/cmf`), with its images beside it related to it in turn, typed by a JSON
    `Default`, and named by no `requiredextensions` - a reader that does not know it loses only what it says. It holds
    every value of how each such base is lit, by its group's id and its index, and every other image of each texture
    group (the metallic-roughness image too, as written, so that it comes back byte for byte). `cmf_3mf.read` reads it
    back, so PartCAD to 3MF to PartCAD keeps all of it; without it, the display properties are read as they say
    (a grey `<m:pbspecular>` as a specular strength at the index taken where none is said, or as an index where it
    reflects more than that; a `<m:translucent>` that absorbs nothing as a transmission of 1; the two images of a
    textured one put back into one as glTF packs them). The export warns, once per part, naming what readers other
    than PartCAD's will not see. A part that says none of this is written byte for byte as before.
    The package is also made one lib3mf reads, which CadQuery's never was (`.rels` typed only by an `Override`, a
    resource numbered 0). `cmf_capture.read_mesh` reads a face per triangle back, found by its corners.
  - **OBJ** (`export_obj`): a material per set in a `.mtl` named after the file (`mtllib`, reported in `files`), each
    face's triangles under its set's `usemtl`, the faces in no set first; a material named after its set
    (`display_name`, a `#` dropped, numbered where two sets share a name), with `Kd` and `d` of its display, `Pr` and
    `Pm` of its finish, the rest of how it is lit as the `obj` reader reads it back (`Ns` of the roughness, `Ks` of the
    specular strength times what the index reflects head on, `Ke` of the emission, `Ni` and `Tf` of the index and the
    transmission under `illum 5`, or `7` where it lets light through), and the references in a `# partcad.cmf {...}`
    comment after its `newmtl`, which the `obj` reader reads back. A set drawn with an image is written with it: the
    image beside the file (`<file>_<image>`, reported in `files`), its material's `map_Kd` naming it over a `Kd` of its
    tint, white where it has none (OBJ multiplies one by the other), and a `vt` per place on it a triangle's corner is,
    laid as every drawing lays it.
    A part with no CMF is the bytes it was.
  - **URDF**: a `<visual>` per set of a part whose faces are in several (a mesh each, collision still one); one visual,
    as before, otherwise.
  - **STL**, three.js, IGES and BREP: one warning per file that the CMF is not in it.
  - **Open:** a material per *solid* in the STEP form other tools read (CAx-IF user-defined attributes on shape
    aspects; OCCT writes a material per product only, and reads a multi-solid product's onto its first solid); finishes
    in a STEP form other tools read (only in `partcad.cmf`); instance overrides (SHUO), which PartCAD has no use for
    since it writes colour on definitions; references read back from a 3MF (base names: the `3mf` convention matches
    the display value) - a glTF's (`extras`) are read back, see [section 7](#7-conventions-and-converters); the CMF
    section after the BREP of a `.brep` export; and **MJCF**, which
    `partcad/partcad-sim-mujoco` writes - `cmf_export.groups` is what a geom per set would be made of.
- **Documentation:** `docs/source/digital_thread/lifecycle/design_cmf.rst` explains the model;
  `docs/source/config_cmf.rst` is the configuration reference for the three sections; the parts and assemblies
  references describe the CMF parameters once, and link to them.

### 9.1 Textures

**Built.**

A colour's `display` may be an image - `{image: <PNG or JPEG in the package>, size: <mm> | [<w>, <h>], color: <CSS>}` -
which its surfaces are drawn with wherever surfaces are drawn: a shaded `pc render` (PNG, JPEG, every frame of a video)
and the IDE's 3D view. `size` is how much of a surface one copy covers (100 mm across, in proportion, unless stated);
`color` is what the colour is drawn as wherever an image cannot be - a line of a drawing, a swatch, `pc list`, a reader
that knows no textures - and is the image's mean colour unless stated (`partcad.cmf_texture`). The image is checked as it
is read: a PNG or a JPEG that decodes, inside its package, at most 16 MB.

- **Where it goes.** `cmf.declared_set` (and a converter claiming a textured declaration's name) puts a `Texture` on the
  set - the image's bytes, its name, its size - beside the set's display colour, and the CMF section carries it
  ([section 6](#6-storage-inside-the-brep)). The summary says `texture: {image, digest, size}` of a set, which is what an
  assembly's and a drawing's keys cover: an image redrawn is another picture under the same names.
- **How it is laid.** Box mapping in the part's own frame - its geometry unplaced, its root's location left out, as
  below - one rule for everything that draws one
  (`wrappers/texture_mapping.py`): each triangle is seen along the axis its face looks along most, from the side it
  faces, and the image laid on it upright, not mirrored, in copies `size` apart from the part's origin. A face's own
  parameters were rejected - they are millimetres on a plane, radians around a cylinder and 0 to 1 on a B-spline, so one
  image would be a different size on every face - and so was the world frame, which slides the image across a part as an
  assembly moves it. What box mapping costs is a seam where a curved face turns from one axis to another.
- **As the file lays it.** An image a part's file brings and lays itself - an OBJ's `map_Kd` with its faces' `vt`, a
  glTF's `baseColorTexture` with its `TEXCOORD_n` - is laid as the file lays it, not by the box: such an image is an
  atlas, a decal, a label, made for that model and meaningful only where its maker put it. The texture says so
  (`Texture.laid`, `uv` against `box`), and each face says where it is on the image (`UvMap`): the corners of the
  polygon it was made of, three or four, each with its place `(u, v)` - `u` across the image, `v` up it, in images, OBJ's
  convention; a glTF's `(s, t)` is `(s, 1 - t)`. Three corners lay the face by the one affine map they say, the point put
  on their plane and its place the corners' places weighted by where it is between them: exact for a triangle - every
  face of a glTF or of an OBJ of triangles, since `mesh_brep` makes a face per triangle and merges none - and for a
  planar polygon its file lays flat, by three of its corners farthest apart. Four lay a quad as the bilinear patch
  through them is parametrized, `(s, t)` found by Gauss-Newton from the patch's middle (`mapped_uv`): exactly how an
  `obj` part makes a quad that is not planar its face, and what a planar quad laid as no parallelogram needs - a
  trapezoid with a square image is laid smoothly, rather than with the kink two triangles would put across it. A concave
  quad folds its bilinear patch over itself, and is laid as a larger polygon is: flat, by three corners, where its file
  lays it flat. A planar polygon of more corners, or a concave quad, laid with a perspective (no one affine map within a
  hundred-thousandth of its extent) is cut into triangles as the reader builds it, each laid by its own; that is the one change to a part's faces an image makes,
  and only where the image is drawn. A face of such a material that the file gives no coordinates is laid by the box.
  The map is a fact of the face, not of the set: a set is the image, and a part's faces lay it each its own way.
  Position-based rather than by the face's surface parameters, so that it holds through anything that keeps a face
  where it is - a STEP file, a copy, a mesher's choice of nodes - and moves with what moves it. The corners are in the
  part's own frame, *unplaced*: the payload's shape with its root's location left out. A part is placed from there by
  its root's location (a glTF reader's turn to Z up, a script's `Pos(...)`) and then by every node's, each composed
  onto the one before ([section 9.2](#92-where-a-node-puts-its-part)), so the unplaced frame is the one frame the
  part's faces are in wherever it is. A reader's
  placements within the part move them with each face (`cmf_capture.note_uv`; a glTF that draws one mesh twice has
  each copy's faces laid where that copy is), finishing's `offset` and `scale` move each corner to where the vertex it
  is now is (`wrapper_common.carried_cmf`), and STEP's attribute says them in the product's own frame and its reader
  puts them back in the part's. What draws a face finds its map by the face (`texture_mapping.Layout`, keyed by its
  `TShape` and its location under the root, so that two copies of one mesh in a part are two faces): the faces a look
  gathers come from the payload's shape unplaced, a compound of them put back at the root's location
  (`appearance.faces_by_look`), and the texture of each look is handed a copy that knows the payload's faces
  (`appearance.laid_looks`; looks of several parts drawn with one image merge theirs). Whatever draws one - a shaded
  picture (`raster_scene.textured_triangles`), the IDE's glTF (`wrapper_gltf._placed_triangles`) - takes each piece's
  location off, lays the image on its faces as they are under it, and puts it back, so a drawing meets a part's faces
  unplaced and only unplaced, whether they were gathered or the part is drawn whole.
  The exports lay each triangle in the part's unplaced frame, from where they wrote it (`cmf_export.triangle_textures`). Nothing in a
  package can state one: a colour declaration's image is laid by the box, and a package that claims a file's name for
  a colour of its own draws it so, by the box, and the file's `UvMap`s are dropped (`Section.compacted`).
- **Its tint.** The colour the file states beside the image (`Kd`, `baseColorFactor`) multiplies it, as both formats
  say and as three's loaders draw it: `Texture.tint`, sRGB bytes, None for white (which multiplies nothing, so an image
  under white is the texture it was). It is part of the texture's key - one image under two colours is two looks - and
  travels in the section's `PCUV` trailer (a flag and three bytes beside each set whose image a file lays), in
  `partcad.cmf` as the set's `"tint"`, and into every export under the image (OBJ's `Kd`, glTF's `baseColorFactor`, a
  3MF's `multiply`). A shaded picture multiplies the image by it in linear light (`raster_scene._read_image`), the IDE
  by the glb's factor (`Appearance.tint`, its finish's metal tint the image times it: `FinishState.mapTint`). One
  exception, by the writer: a material library Blender wrote (a `# Blender` comment at its top) states as `Kd` the base
  colour an image is linked over - a grey 0.8 whatever the image - and Blender ignores it reading the file back, so
  PartCAD reads such a library as Blender does (`wrapper_obj._written_by_blender`). Blender's glTF writer states no
  factor under an image, so a glTF needs no such rule.
- **Its other images.** A glTF material's normal, occlusion, emissive and metallic-roughness textures are the
  texture's `maps` (`ImageMap`, one per kind of `MAP_KINDS`, glTF's names), laid by the same `UvMap`s as its colour
  image: a face has one place on its images. So a map is read only where the file lays it by the coordinates (and the
  `KHR_texture_transform`) its colour image is laid by, or the first map's where it has none
  (`gltf_document.Material.layout`); one laid otherwise is counted and said. A material with maps and no colour image
  is laid with `BLANK_IMAGE`, one white pixel, which its tint makes its colour (`Texture.blank`: written as no image
  by every export). The maps are part of the texture's key, are in the section's `PCUV` entry (a flag, a kind and an
  index into the `PCTX` images each), in `partcad.cmf` (`"maps": {kind: image}`), in the glb the IDE draws and a glTF
  export (`normalTexture`, `occlusionTexture`, `emissiveTexture`, `metallicRoughnessTexture`), and in the per-mesh
  `.glb` a glTF assembly import writes. The IDE draws the normal, occlusion and emissive maps with the Phong
  material's own (`SurfaceMaps`, kept by geometry as the colour image is), and the metallic-roughness map in the
  Phong material's specular-map slot - which gives it a sampler and its coordinates in three's shader - where a
  finish is drawn: `METAL_ROUGHNESS` in `finish.ts` (WebGL) and its twin in `finishNode.ts` (WebGPU) work
  `finishedPhong` out again per fragment from the finish's own numbers, its green times the roughness and its blue
  times the metalness, and undo the red three reads as a specular strength; `tests/ide/test_viewer_render.py` holds
  both to `finished_light` with the roughness and metalness so scaled. An OBJ says them in its material library, read by
  `wrapper_obj._other_maps` and written by `export_obj.MAP_STATEMENTS`: `norm` the normal map (and `map_Bump` in a
  library Blender wrote, which is how Blender writes one and reads it back - to any other reader it is a bump map
  of heights, and is not read); `map_Ke` the emissive; and `map_Pr -imfchan g` with `map_Pm -imfchan b` of one file
  the metallic-roughness image, glTF's packing of the two, and nothing else, since two files would be an image
  PartCAD made rather than one the file has. Occlusion has no statement, and is not written.
- **What it is drawn as elsewhere.** A file's image is drawn wherever only a colour can be as its mean colour times its
  tint (`cmf_texture.mean_of`, `Texture.tinted`, in the core) with the opacity the file says - as a colour declaration's
  image is.
- **The shaded renderer** (`raster_scene.py`) tessellates a textured piece in its own frame, lays the image on it, and
  moves it into place; the light is blended across a triangle as on any face, and the image read per pixel between its
  four nearest pixels, at most 1024 pixels a side. Where the texture has other maps the light is worked out per pixel
  instead (`_mapped_light`): the point and its normal blended across the triangle, the normal bent by a normal map in
  the frame its coordinates span (`_tangents`, red along `u` and green along `v`, which runs up the image as glTF's
  green does), the light from everywhere dimmed by an occlusion map's red (`diffuse_parts`), the emission times the
  emissive map, the roughness and metalness of a finish times a metallic-roughness map's green and blue - and lit
  as `Scene.lit` lights a corner. Only those pixels: a face without maps is drawn as it always was. Pillow decodes it: a PNG and a JPEG have it through reportlab, and the
  video types declare it. Without it, a face is drawn in its colour, with a warning. Its groups are
  `appearance.split_by_look`'s, `(colour, one_sided, shape, texture)`: `split_by_sides` with the image, from the one
  walker (`_placed_leaves`) that also splits a tree for a view, so a wall in a colour drawn with an image - wallpaper,
  tiles - is laid with it on its front and still culled from behind, frame by frame.
- **The glTF the IDE draws** (`wrapper_gltf._with_looks`): the faces drawn with an image are a primitive of their own
  per image, written by PartCAD - positions, normals, `TEXCOORD_0` and indices - with the image embedded once and a
  material whose base colour texture it is, its tint under it (white where it has none), the colour in
  `extras.partcadColor`; the rest of the payload
  goes through OCCT's writer as before, unless the section addresses faces or solids one by one, when PartCAD writes
  all of it, a mesh per set ([section 9](#9-presentation)). The viewer keeps the file's image when it replaces the file's material with its
  own (`scene.ts`, by the primitive's geometry, which every clone shares: `userData` is copied through JSON and a texture
  does not survive that) and draws it as the Phong material's `map`. three's loader decodes an embedded image by fetching
  a `blob:` URL it makes itself, which is why the viewer's policy allows `connect-src blob:` and nothing more.
- **Lines** - SVG, DXF and a PNG or JPEG of `style: lines` - draw a textured face's edges in the set's display colour,
  with no change: that colour is in the set as it always was. So do the exports ([section 9](#9-presentation)): a
  textured set is written as its display colour, and its references as they are.

- **In the exports** (section 9, "Exports"): an OBJ, a glTF and a 3MF carry the image, each triangle's corners laid as a
  drawing lays them (`cmf_export.triangle_textures`, one answer per triangle the exporter writes, in the order it
  writes them, and `TriangleTextures.uvs` of the corners it wrote, in the part's own frame) - `vt` and `map_Kd`,
  `TEXCOORD_0` and `baseColorTexture`, `<m:tex2coord>` in a `<m:texture2dgroup>`; a box-mapped image is written as
  laid by the box, which reads back as the file laying it there. STEP carries a file's own image and the faces' maps in
  `partcad.cmf`, so a part read from an OBJ or a glTF and exported to STEP reads back laid as it was; a declaration's
  image comes back with its reference.

A glTF's `TEXCOORD_n` of a Draco-compressed primitive is read as an uncompressed one's: by the unique id its
`KHR_draco_mesh_compression` extension names it by, normalised as its accessor says (`GltfDocument._texcoords`).

A 3MF carries a file's metallic-roughness image as the Materials and Properties Extension's textured display
properties, and its normal, occlusion and emissive images in PartCAD's own part of the package (section 9, "Exports").

*Open:* other mappings a package could state (a face's own parameters, cylindrical, a decal placed once); an OBJ's separate roughness and metalness images, and its
occlusion; a metallic-roughness image on a face that says no finish (glTF's factors default to 1, and a set read
without them says none); a normal map's `scale` and an occlusion map's `strength`, drawn at 1; reading an image from
USD.
A finish drawn over an image is drawn as on a face of its tint, the image multiplying its diffuse light, and where it
is metal its highlights and its reflection are the image's colour times the tint at each point, in a shaded drawing
and in the IDE alike (`IMAGE_TINT` in `finish.ts`).

### 9.2 Where a node puts its part

**Built.**

A payload's shape keeps the location it was written with, its *root's location*: a build123d script's
`Pos(10, 0, 0) * Box(...)`, a CadQuery `located()`, a glTF of one closed body, which its reader returns moved by the
file's node and turned from Y up to Z up (`wrapper_import_gltf.read`), a STEP product placed in its file. A node's
`location` - an assembly's link, a sub-assembly, a port's sketch, a measurement taken in a port's frame - is
**composed onto it**: the node's first, then the root's, OCCT's `Moved` (`ocp_serialize.placed`, and
`ocp_serialize.node_location` for a writer that states a placement rather than moving a shape). A part on its own sits
where its geometry says; an assembly placing it at the identity leaves it there; placed anywhere else, it is moved from
there. Every reader of a tree follows it: `decode_tree` and so every wrapper handed `wrapped`, a drawing whole and face
by face (`appearance`), the exports (`cmf_export.Leaf`, the STEP writer's placements), a drawing's callouts, the IDE
(the node's glTF is the payload's shape, root location and all, placed by the node's location - `scene.ts`), the sizes,
weights and boxes the core composes down a tree (`shape_gltf.size_of`, `physics`, `measure.in_frame`), a section cut,
an interference check and the kinematic exporters.

It was not one rule. Whatever decoded a tree put a node's location *in place of* the root's (`Located`), which is
what build123d's `Shape.locate()` did when assemblies were compounds built in the core; whatever read the tree as data
composed them. A part with a root location of its own was then in one place drawn whole, exported, or measured in the
sandbox, and in another drawn face by face, in the IDE, or measured in the core; an assembly placing it at the identity
moved it; and a glTF part placed in an assembly lost its turn to Z up and lay on its back. Composing is what every
reader of the tree as data already did, what `shape_envelope.placed` says a placement is, and what keeps a part's
declared ports - written where its geometry is drawn - on its geometry; replacing is right only for a root location
that is the identity, which is the one case where the two agree. The importers that place a part by a node of their
own (`wrapper_import_assy`) write its geometry with the placement baked out, so nothing is placed twice.

A lone part with a root location of its own is turned to glTF's Y up as it is placed, not in its own frame: build123d's
`export_gltf` multiplies the turn onto the shape's location on the right, so `export_gltf` hands it a compound at the
identity holding the part.

## 10. LEGO, end to end

**Decided.**

- **partcad-ldraw declares LEGO's colours**: the `LEGOID` entries of LDraw's `LDConfig.ldr` (185 of 322), named as LEGO
  names them (`LEGOID 194 - Medium Stone Grey` for LDraw's code 71), with `ids` for LEGO, LDraw, BrickLink and
  Rebrickable and LDraw's value as `display`; and the materials and finishes its codes imply (ABS, polycarbonate for
  transparent colours, rubber; chrome, pearlescent, metallic). An LDraw code is a CMF triple: `256` is LEGO's black in
  rubber. Codes with no LEGO id are not declared as manufacturable colours.
- **The `ldraw` converter** turns each triangle's code into a triple. The wrapper carries codes per triangle (LDraw's
  inheritance of `16`), merges coplanar faces only within a code, and leaves top-level `16` unset for the part's `color`
  to complete. The XL motor, the IR receiver and the IR remote, which stayed one colour before, come out in theirs.
- **Shortcuts** are assemblies whose `color` propagates to their `16` parts; a part the shortcut's file draws in a
  fixed colour gets its own `params:`. A shortcut LEGO sells whole declares `vendor`/`sku`, and its CMF is its claim.
- **The examples** declare aliases of LEGO's colours and the variants they use as parts (`enrich` fixing `color`), and
  link those; the LEGO stores order by (design, LEGO colour id).

## 11. Specifications

Requirements use SHALL; each is pinned by the scenarios under it.

### 11.1 Declarations

**Requirement: three kinds of one declaration.** `colors:`, `materials:` and `finishes:` SHALL declare CMF
declarations addressed as `<package>:<name>`, sharing `desc`, `url`, `display`, `ids`, `manufacturable` (true unless
stated), `parameters`, `aliases`, and `type: alias` with `source`.
- *Scenario:* a package declares a colour, a material and a finish → `pc list colors|materials|finishes` list them with
  the same columns.

**Requirement: a display is a hint, a declaration is a claim.** A colour's display SHALL be any CSS colour or a
reference to another colour declaration; a display SHALL NOT make anything manufacturable.
- *Scenario:* a vendor colour declares `display: ":other"` → it is drawn in the other's display and is manufacturable
  as the vendor's own claim.
- *Scenario:* `display` written as `#c91a09`, `rgb(201 26 9)`, `hsl(4 91% 41%)` or `firebrick` → each reads as the sRGB
  CSS Color Level 4 defines for it.

**Requirement: parametric declarations.** A declaration SHALL take `parameters:`, and its string fields SHALL name them
as `%name%`.
- *Scenario:* `//builtin/color:rgba;color=C91A09FF` → drawn in `#C91A09`, not manufacturable.

**Requirement: aliases.** A reference through `type: alias`, or through a name in `aliases:`, SHALL resolve to the
target, and the target's canonical reference SHALL be what enters an item's name.
- *Scenario:* `stone: {type: alias, source: "//vendor:Medium Stone Grey"}`, and a link with `params: {color: ":stone"}`
  → the item is named with `color=//vendor:Medium Stone Grey`, the same item another alias of it names.

**Requirement: a colour drawn with an image.** A colour's display MAY be `{image, size, color}`, naming a PNG or a JPEG
inside its package; its surfaces SHALL be drawn with the image where a surface is drawn, laid by box mapping in the part's
own frame, and the colour SHALL be drawn as `color`, or the image's mean colour, wherever only a colour can be. `texture`
SHALL NOT be a field of a declaration or a reserved parameter.
- *Scenario:* `walnut: {display: {image: walnut.jpg, size: 300}}` and a part with `color: :walnut` → a shaded `pc render`
  and the 3D view draw its faces with the image, 300 mm a copy; its SVG draws their edges in the image's mean colour.
- *Scenario:* an image outside the package, missing, not a PNG or a JPEG, or over 16 MB → reported against the colour.

**Requirement: an image a file lays itself.** A reader of a file that draws a face's colour with an image and says
where each corner of the face is on it SHALL carry the image and, per face, those corners and places (`UvMap`); every
drawing and every export that carries an image SHALL lay such a face as the file laid it, and a face the file gives no
places by the box. A package claiming the file's name for a colour of its own SHALL draw that colour's image, by the
box. Where each face is SHALL move with the face (a reader's placement, `offset`, `scale`) and SHALL survive a STEP file
PartCAD writes and reads back.
- *Scenario:* an OBJ square whose `vt` lay it on the bottom left quarter of its `map_Kd` → the 3D view and a shaded
  `pc render` draw it in that quarter only; its OBJ, glTF and 3MF exports lay it there with `vt`, `TEXCOORD_0` and
  `tex2coord`, and its STEP export reads back laid there.
- *Scenario:* a glTF drawing one textured mesh by two nodes → each copy's faces laid where its node puts it.
- *Scenario:* a package colour `{display: {image: wood.png, size: 30}, ids: {obj: skin}}` → the OBJ's faces drawn with
  `wood.png`, 30 mm a copy, by the box.
- *Scenario:* a section with no such image → the bytes it was.

**Requirement: the built-in colour.** `//builtin/color` SHALL declare the parametric display-only `rgba`, and SHALL
NOT declare any colour standard.

**Requirement: light.** A finish's display MAY say `specular` (0 to 1); a material MAY say `ior` (from 1) and
`transmission` (0 to 1), each a number or an expression of its parameters; a colour's long-form display MAY say
`transmission` and `emission` (a strength from 0, or a CSS colour). A face SHALL be lit with its material's index, its
finish's specular strength, and its colour's transmission and emission - and where the part states no colour, its
material's colour's, and its material's transmission where that colour says none. Where none of them is said, a
face SHALL be drawn, cached and written exactly as before.
- *Scenario:* a part of `material: :pc` (`ior: 1.586`, `transmission: 0.89`) and no colour → its faces are clear; the
  same part with `color: :red` → opaque red, still with the index 1.586.
- *Scenario:* a colour `{color: "#30FF40", emission: 2}` → a part in it glows green at a strength of 2, in a shaded
  `pc render` and in the 3D view, and its glTF export says `emissiveFactor` and `KHR_materials_emissive_strength`.
- *Scenario:* a material with `ior: 0.5` → refused, and the reason said.

**Requirement: a source's light.** A reader SHALL state what a source says of how a surface is lit as these values
mean it, and only what the source's own model lights a surface with; an OBJ's Phong model SHALL be read as
`wrapper_obj.optics_of` says, and written back by the OBJ export so that the `obj` reader reads the same values. STEP
SHALL carry them in `partcad.cmf`. A format with no place for a value SHALL NOT be given one.
- *Scenario:* `Ns 250` under `illum 2` → a roughness of `(2/252)^(1/4)`; under `illum 1` → none, and a specular
  strength of 0.
- *Scenario:* `Ni 1.52` and `Tf 0.85` under `illum 7` → an index of 1.52 and a transmission of 0.85; the same under
  `illum 2` → neither.
- *Scenario:* a set with an index, a transmission and an emission exported to STEP, or to OBJ, and read back → the
  same values; exported to 3MF and read back → the same values, from PartCAD's own part of the package; read by a
  reader that does not know that part → what the display properties say: the roughness and metalness, the index and
  a transmission of 1 of a set that lets light through, the reflectance head on of one that reflects as its specular
  strength and index say, and no emission.

### 11.2 Names

**Requirement: names as specifications write them.** A CMF declaration's name SHALL be any text without leading or
trailing whitespace. A reference SHALL carry `: ; , = # % * ? [ ]` percent-encoded; the parser SHALL split first and
decode after; a name PartCAD writes SHALL be spelled as it was wherever it could be written before.
- *Scenario:* a colour named `PA12, glass filled` → referenced as `:PA12%2C glass filled`, shown as written.
- *Scenario:* `bends;include=BEND_UP,BEND_DOWN` and `obj;m=//pub/std:air` → spelled exactly as before.

### 11.3 Assignment

**Requirement: sources and parameters only.** A part's CMF SHALL come from its source, converted by `cmfConvention`,
and from its CMF parameters, which fill what the source leaves unset (`sourceCmf: keep`), replace it (`drop`), or
replace the components listed. An ASSY link SHALL affect CMF only through its `params:`.
- *Scenario:* a STEP file colours one of two solids and the part declares `color` → the other solid takes it.
- *Scenario:* `sourceCmf: [color]` and `color` → every face takes the declared colour, every solid keeps the file's
  material.

**Requirement: every type.** `color`, `material`, `finish`, `sourceCmf` and `cmfConvention` SHALL be accepted by every
part and assembly type; `tolerance` only by the homogeneous ones.
- *Scenario:* a `step` part declares `material` → accepted.

**Requirement: propagation.** An assembly's CMF parameters SHALL be passed to its links for those the link's `params:`
do not set, recursively.
- *Scenario:* a wall linked with `params: {color: ":stone"}` holds bricks linked with none → every brick is
  `brick;color=<stone, canonical>`; one link inside saying `color: ":red"` is red.
- *Scenario:* the same wall holds `red-brick`, an `enrich` of `brick` fixing `color: ":red"` → it stays `red-brick`.

**Requirement: STEP instance overrides.** An imported STEP assembly SHALL write an instance's overridden CMF as that
link's `params:`, inventing no part name, and SHALL write each part's file with the colours and material its definition
states.
- *Scenario:* a red brick placed twice, one instance overriding its colour to blue → one part file, red; the second
  link `params: {color: <blue, converted>, sourceCmf: color}`.

**Requirement: inside the BREP.** A payload SHALL be its BREP followed by the CMF section of [section 6](#6-storage-inside-the-brep);
a reader that does not know the section SHALL read the same geometry.
- *Scenario:* two parts of one geometry and one CMF → one payload; a third in another colour → its own.

**Requirement: scripts and OpenSCAD.** The build123d and CadQuery wrappers SHALL keep `.color` (display-only unless
`set_cmf` names a declaration), `.material` and `.label` per shape and sub-shape, `cq.Assembly` colours and
`show_object` colour options; scripts SHALL be handed `set_cmf(shape, color=…, material=…, finish=…)`. OpenSCAD parts
SHALL be exported as coloured 3MF where the OpenSCAD in use writes colours (told by its version: the snapshots since
2024), and as before everywhere else. A STEP part SHALL be read through XCAF into the geometry the plain reader read.
- *Scenario:* a script sets one face's colour and the part declares another → that face keeps its own, the rest take
  the part's.

### 11.4 Conventions

**Requirement: one convention.** A shape's CMF SHALL be a palette of sets (colour, material, finish references with
display values and origin); material per solid, colour and finish per face with the solid's as default; display
colours sRGB.
- *Scenario:* a source states a material on a single face → it is assigned to the solid where the whole solid agrees,
  and reported otherwise; no material per face is invented.

**Requirement: converters by `cmfConvention`.** Converters SHALL be the builtin conventions or a package's
`cmfConventions:`, mapping names through `ids` within scope, turning an unmatched colour into display-only `rgba`, and
leaving an unmatched material or finish unset, each reported once per part. `cmfConvention` SHALL NOT apply to what
`set_cmf` states.
- *Scenario:* a STEP face coloured RGB (0.8, 0.1, 0.05) with no matching name → `//builtin/color:rgba;color=CC1A0DFF`
  and a warning.

**Requirement: a source's precedence is stated, not inherited.** A converter whose source uses another precedence
SHALL state the source's intent in PartCAD's.
- *Scenario:* a STEP assembly node's overriding style → `params: {color: …, sourceCmf: [color]}` on the link.

**Requirement: LDraw codes are triples.** The `ldraw` converter SHALL map a code to a colour, a material and a finish,
and leave `16` unset.

### 11.5 Manufacturability

**Requirement: a part to be made.** Every solid SHALL have a material and every face a colour (a material's claim
counts), each a declaration with `manufacturable: true`; a stated finish SHALL be one too; no finish is as produced.
- *Scenario:* faces coloured `//builtin/color:rgba;…` → the `cmf` check fails, saying the colour is display-only.

**Requirement: a STEP part to be made.** Its file's CMF, completed or replaced by its parameters, SHALL be complete.

**Requirement: CMF an assembly sets.** An assembly that sets CMF (its own CMF parameters, a link's CMF `params:`, a
`properties: color:`) SHALL be manufacturable if and only if it declares its own `vendor` and `sku`.
- *Scenario:* a manufacturable assembly links a part with `params: {color: ":red"}` and has no `vendor`/`sku` → it is
  reported not manufacturable, naming the link.

**Requirement: a purchasable assembly.** An assembly declaring `vendor` and `sku` SHALL be judged by its own CMF, and
neither the CMF check nor the connectivity rule against `location:` SHALL descend into it.

**Requirement: in stages.** The check SHALL be a warning first, and an error for an object or a package declaring
`cmf: {require: true}`.

### 11.6 Presentation

**Requirement: one presentation.** CMF SHALL be shown as colour, material, finish - name, swatch, display-only and
unspecified marks - in the IDE's CMF tab, the BOM and Build vs Buy views, `pc info`, `pc list`, and the generated
documents.
- *Scenario:* an assembly holding a part that states nothing and a part that is specified → its CMF tab lists the
  first before the second, saying "no colour on any face" of it.
- *Scenario:* a part that is not built yet → its BOM line shows the colour, material and finish it declares, marked as
  declared, and nothing is built to show them.

**Requirement: the explorer.** A colour, material or finish opened from the IDE's explorer SHALL show the Digital
Thread with the Design tab only, selected and not shown, and only its sub-tabs.
- *Scenario:* a package declares `colors:` → the explorer lists them after its objects; opening one shows its CMF tab
  alone: its swatch, whether it is a claim, its canonical reference and its `ids`.

**Requirement: a primitive's own colour.** The IDE's 3D view SHALL draw a primitive in the colour its glTF material
gives it, with the viewer's own material, and a primitive with no material in its node's colour.
- *Scenario:* a part with one face coloured `#C91A09` → that face's mesh is drawn `#C91A09`, the rest in the part's
  colour, and the Opacity slider fades both.

**Requirement: drawings and exports** as [section 9](#9-presentation) lists.
- *Scenario:* a part whose only CMF is a material claiming a colour (`material: :al-6061`, which says
  `color: :natural`) → every drawing draws it in `:natural`, as its CMF section says, whether it is one solid or
  several and whether or not it has a finish: the colour it is drawn in where nothing addresses its faces one by one
  (`properties: color:`) is its own colour, and its own colour is its material's claim when it names none.
- *Scenario:* a part with per-face CMF exported to STEP and read back with the `partcad` convention → the same
  references on every face and solid. (Built; with any convention, since the attribute is PartCAD's own terms.)
- *Scenario:* that STEP file's colour edited by another tool → read by value, with a message.
- *Scenario:* an assembly exported to STEP → a product per part and assembly, named, one product of a part placed
  twice; a material with its density.
- *Scenario:* a part in three sets exported to glTF → three materials, named after their declarations, linear factors,
  the finish's roughness and metallic, and each one's emission, index, specular strength and transmission where it
  says them; read back by the `gltf` part type, the same.
- *Scenario:* the same part exported to 3MF and read back as a mesh part → its faces in their colours, and the
  matte faces with the finish's roughness and metalness.
- *Scenario:* a part in a glass, a satin and a glowing colour exported to 3MF → the glass shown by
  `<m:translucent>` and the satin by `<m:pbspecular>`, each base group naming its own; the glow's emission in
  `3D/PartCAD/cmf.json`, which no `requiredextensions` names; lib3mf reads the file; read back by PartCAD, every
  value as it was; one warning naming the emission.
- *Scenario:* a part drawn with an image and its normal, occlusion, emissive and metallic-roughness images exported to
  3MF → the texture group's `<m:pbmetallictexturedisplayproperties>` naming two grey images, the green and the blue
  of the packed one; the four images in PartCAD's part; read back, the same images, byte for byte; read without
  PartCAD's part, the metallic-roughness image put back together; one warning naming the other three.
- *Scenario:* a part that says only colours and finishes exported to 3MF → the same package, byte for byte, as before
  any of this, and no warning.
- *Scenario:* the same part exported to OBJ → a `.mtl` beside it with a material per set, which an `obj` part reads
  back as the same references.
- *Scenario:* an OBJ part whose library leaves one material undescribed, exported to STEP and read back → that face
  uncoloured, as it was, and the roughness and metalness the library states on the others.
- *Scenario:* a part in two colours exported to URDF → two visuals, one per colour.
- *Scenario:* a coloured part exported to STL → one warning that the CMF is not in the file; an uncoloured one →
  none.

## 12. Decisions taken in review

1. No `<part>@<style>` names: STEP instance overrides are link `params:`, and CMF parameters are one mechanism for part
   and assembly types.
2. User parameters complete a STEP file's CMF; every component of a STEP part to be made ends up specified;
   `sourceCmf: drop` replaces the file's.
3. Both bare and full references; for LEGO, partcad-ldraw declares the vendor's colours and consumers reference them
   through aliases; external names are kept, escaped where the parser needs it.
4. CMF stays declarable on assemblies with `vendor` and `sku`, as their claim and their look.
5. A claim differs from a display colour; CMF declarations take parameters and `manufacturable:`, counted by the checks.
6. CMF set in assembly nodes costs the assembly its manufacturability unless it declares `vendor` and `sku`: it is a
   finer-grained way of drawing, not of specifying. A link's CMF-parameterised item counts as a non-manufacturable part.
7. `texture` stays reserved for a later, visualization-only change. (Later: a texture is a colour's display, an image,
   and `texture` is no longer reserved - [section 9.1](#91-textures).)
8. The CMF section is binary. No finish stated is as produced, implied. Converters come in the order of
   [section 7](#7-conventions-and-converters).
9. No colour standard ships in any PartCAD repository, for licensing reasons; packages declare the ones they use.
10. CMF declarations open in the IDE's explorer with a Design-only Digital Thread, as interfaces do.

## 13. Roadmap

| Step | Status |
| --- | --- |
| Declarations, CSS display, names and escaping, canonical references, CMF parameters on every type, a part's declared colour drawn, `pc list colors\|finishes` | built |
| The CMF section inside the BREP, its summary, the parameters written into it by the core, drawings and glTF per face, `pc info` | built |
| Assembly propagation, the visualization-only rule, the `cmf` check (as a warning) | built |
| STEP via XCAF; scripts and OpenSCAD as sources; converters; `pc import` keeping CMF | built |
| IDE: explorer, CMF tab, BOM columns, per-primitive materials, finishes in 3D, a set singled out | built |
| Exports: STEP via XCAF, glTF, 3MF, URDF, OBJ; the formats with no CMF warn | built |
| A finish's roughness and metalness through STEP (`partcad.cmf`) and 3MF (display properties); OBJ and glTF material names claimable as a colour, a material or a finish, and kept when unclaimed | built |
| References read back from a glTF export (`extras.partcad`), and a glTF's own materials under the `gltf` convention | built |
| Exports: STEP's shared forms of a per-solid material and a finish, MJCF, references read from 3MF | open |
| `//builtin/color:rgba` shipped with PartCAD; LEGO in partcad-ldraw and its examples | decided |
| Textures: a colour's display as an image, drawn by a shaded `pc render`, a video and the IDE's 3D view | built |
| Textures in the exports: OBJ (`vt`, `map_Kd`), glTF (`TEXCOORD_0`, `baseColorTexture`), 3MF (texture groups) | built |
| Images a file lays itself (OBJ `map_Kd`, glTF `baseColorTexture`), laid by its faces' coordinates in every drawing and export, and through STEP | built |
| One rule for where a node puts a part with a root location of its own - composed onto it, everywhere ([section 9.2](#92-where-a-node-puts-its-part)) | built |
| Light: a finish's specular strength, a material's index and transmission, a colour's emission and transmission - drawn, carried in the section, read from and written to glTF | built |
| Light read from an OBJ's Phong model and written back to it, and through STEP (`partcad.cmf`) | built |
| Images read back from a 3MF: texture groups, and layerings of a base, an image and a tint (`cmf_3mf.read`) | built |
| A file's tint under its image (`Kd`, `baseColorFactor`), drawn and written by every export that writes the image | built |
| A glTF's other images (normal, occlusion, emissive, metallic-roughness): carried, drawn in the IDE, through STEP and glTF | built |
| An OBJ's other images (`norm`, `map_Ke`, `map_Pr`/`map_Pm` of one file), read and written | built |
| Other images drawn point by point: in a shaded picture (all four) and in the IDE (the metallic-roughness image too) | built |
| A face's roughness, metalness or specular strength that its finish displays otherwise: an error, the finish's drawn | built |
| Light and other images in a 3MF: `<m:pbspecular>`, `<m:translucent>`, a metallic-roughness image as textured display properties, the rest in PartCAD's own part of the package | built |
| A metallic-roughness image on a face with no finish | open |
| Light read from USD (`emissiveColor`, `ior`) | open |
