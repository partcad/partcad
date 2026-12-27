---
name: pc-des-import
description: Bring an existing CAD file into a PartCAD package as an object - declare a file already in the package where it lies with `pc add part|assembly|sketch|scene`, or copy one in from elsewhere with `pc import part|assembly|scene`, splitting a STEP, glTF, IFC or URDF assembly into parts and an ASSY file or keeping it whole with `--compound` - then check that it builds. Use for /pc-des-import or when the user asks to import, add, bring in, load, register or use a STEP, STL, IGES, BREP, 3MF, OBJ, glTF, OpenSCAD, CadQuery or build123d file, a SolidWorks, Inventor, CATIA, Fusion or FreeCAD file, an IFC (BIM) model, a vendor's model or a file from a URL. For a whole package or repository use /pc-ops-deps-add; to change an object's format use /pc-des-convert; for ports afterwards use /pc-des-interfaces-add, for a summary /pc-des-describe.
metadata:
  partcad: 0.10.152
---

# pc-des-import
Make an existing CAD file an object of a package, so that it can be rendered,
placed, checked and bought like any other. `$ARGUMENTS` names the file and,
optionally, the package.

There are two commands, and the difference is where the file ends up:

| | the file | what is declared |
| --- | --- | --- |
| `pc add part KIND PATH` | stays where it is; must already be inside the package (or be a URL) | one part, of the kind you name |
| `pc import part FILE` | is **copied** into the package's directory, from anywhere | one part, kind read from the extension; `-t` converts it first |
| `pc import assembly FILE` | is split: a file per item, in a new folder | a part per item, its interfaces, and an ASSY file placing them |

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

1. **Find the package**: PartCAD searches upward for `partcad.yaml`.
   `pc --no-ansi list 2>&1` lists what it declares. With none, create one with
   `/pc-sys-init`; a file only to be converted needs no package
   (`/pc-des-convert`).
2. **Is the file one item or many?** A STEP file with a product structure, a
   glTF of several meshes and a URDF are assemblies. Read as one part they lose
   what they are made of, so `pc import part` refuses them unless told
   `--compound`. Ask the user which they want when it is not obvious:
   - the items, each a part, placed by an ASSY file: `pc import assembly`;
   - one solid made of all of them: `pc import part --compound`;
   - the file read as an assembly where it lies: `pc add assembly step|gltf|urdf PATH`.
3. **Inside the package, outside it, or a URL?** Inside, or at an `http(s)` URL:
   `pc add`. Outside: `pc import`, or copy it to where the user wants it and
   `pc add`.
4. **Is the name free?** Both commands **replace** an existing declaration of
   the same name without a word (its `desc`, its parameters, its type), and
   `pc import part` copies over a different file of the same name in the
   package's directory. Check `pc --no-ansi list parts 2>&1` and the directory
   first, and rename the file if either is taken.

## 2. Make sure PartCAD is available

Resolve a command as `/pc-sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc-sys-setup executable` first.

Pass `--no-ansi` on every run, before the subcommand, and read both streams:
`pc --no-ansi import part ... 2>&1`.

## 3a. Declare a file in place: `pc add`

```sh
pc --no-ansi add part step bracket.step --desc "Mounting bracket, 3 mm sheet" 2>&1
pc --no-ansi add part stl cad/Bracket_v2.STL 2>&1
pc --no-ansi add part sldprt housing.SLDPRT 2>&1
pc --no-ansi add part step https://example.com/vendor/motor.step 2>&1
pc --no-ansi add -P //app part stl app/block.stl 2>&1      # into another package; PATH from here, inside it
pc --no-ansi add assembly step gearbox.step 2>&1
pc --no-ansi add sketch dxf outline.dxf 2>&1
```

`KIND` is one of `cadquery`, `build123d`, `chili3d`, `sdf`, `scad` (scripts),
`step`, `brep`, `stl`, `3mf`, `obj`, `gltf` (`partcad_utils.part_kinds`), and the
native formats PartCAD reads through `//builtin/import`: `fcstd`, `iges`, `f3d`,
`sldprt`, `ipt`, `catpart`, `sat`, `pvz`, `usd`, `ifc`, `heightmap`, `dem`, `pointcloud`,
`e57`, `voxels`. The native application files are read without the application,
as the bodies the file shows, with no feature history
(`docs/source/config_parts.rst`, "CAD Files").

What it writes: the part is named after the file, with its folder --
`cad/Bracket_v2.STL` is the part `cad/Bracket_v2` (the message printed says
`Bracket_v2`; the declaration is what counts) -- and `path:` is written unless
the file is `<name>` plus the kind's own extension:

```yaml
parts:
  cad/Bracket_v2:
    type: stl
    path: cad/Bracket_v2.STL
```

A path outside the package is refused (`Can't add files outside of the
package`). A URL is fetched once to pin it: the part gets `fileFrom: url`,
`fileUrl:` and `fileHash: sha256:...`, the file is not kept in the package, and
`pc install` or the first build downloads it. Nothing reads the file at add
time, so a wrong `KIND` shows up only when the part is built (§4).

## 3b. Copy a file in: `pc import`

```sh
pc --no-ansi import part ~/Downloads/block.stl 2>&1
pc --no-ansi import part -t step ~/Downloads/block.stl 2>&1    # convert, then declare the STEP
pc --no-ansi import part --compound ~/Downloads/arm.step 2>&1  # an assembly, as one part
pc --no-ansi import assembly ~/Downloads/Arm.step 2>&1
pc --no-ansi import scene -t sim-mujoco:mjcf ~/Downloads/world.xml 2>&1
```

- `import part` copies the file into the package's directory as
  `<stem>.<ext>` (a glTF with its buffers), detects the kind from the
  extension -- a `.py` from its imports (CadQuery, build123d, SDF) -- and
  declares it. `-t step|brep|stl|3mf|threejs|obj|gltf|iges` converts it in the
  sandbox first. `--desc` and `-P` as for `add`. An IFC file of one element
  is declared with the ports the file gives it (`ports:`) and described as the
  file describes it; one of several elements is an assembly.
- `import assembly` takes STEP, glTF, IFC and URDF. An IFC file becomes an
  `ifc` part per element, each declaring the ports the file gives it (turned
  to face into the part, as every PartCAD port does),
  and the ASSY connects the parts the file connects with `connectPorts:`,
  with `toParams: {turnZ: ..., moveZ: ...}` where the two ports are turned
  about their axis or apart along it (`moveZ` is positive for a gap: a
  port's Z points into its part; one part of each connected group is
  placed with `location:`); the warnings say which connections could not be
  made and were placed by `location:` instead. It creates the folder
  `<stem>/` holding a file per item, declares each as the part `<stem>/<item>`,
  declares the interfaces a URDF's joints or a STEP AP242 file's kinematics
  state, and writes `<stem>/<root>.assy` placing them with `location:`. Importing
  `Arm.step` declared the parts `Arm/base` and `Arm/bolt`, the interfaces
  `Arm/pair-socket` and `Arm/pair-plug`, an assembly per kinematic link under
  `Arm/links/`, and the assembly `Arm/arm` (the message said `'arm'`).
  `--compound` declares one part instead, as `import part --compound` does. The
  placements are the file's, rounded; the `examples/feature_import` package
  shows what checking and correcting them involves.
- `import scene` reads a world from a simulator format; `-t` names the format
  through a package that implements it, which has to be a dependency
  (`/pc-ops-deps-add`).

## 4. Check it

```sh
pc --no-ansi info <name> 2>&1
mkdir -p ./out && pc --no-ansi design render -t png -O ./out <name> 2>&1
pc --no-ansi qual test <name> 2>&1
```

`pc info` builds the object: its bounding box, volume and solid count say
whether it is the size and shape the user expects, in millimetres -- a part ten
or 25.4 times too large was modelled in another unit. For a file that defines
ports (IFC), `Ports` is what the part declares and `UndeclaredPorts` what the
file defines beyond that, each with its `location`: copy those into the
part's `ports:` to connect by them. Look at the PNG; an empty
or broken image means a wrong `KIND` or an unreadable file, and the error says
which. `pc qual test` runs the checks `/pc-qual-test` explains. A part fresh
from a file fails `manufacturability` ("Cannot be purchased or manufactured")
and warns that it states no CMF: it says neither how it is made nor where it is
bought, which is `/pc-mfg-add` or `/pc-mfg-bvb`. Until someone has decided,
`manufacturable: false` in its declaration says so honestly, as
`examples/feature_import` does.

An imported object says nothing else about itself yet either:
`/pc-des-describe` writes its description, `/pc-des-interfaces-add` its ports,
`/pc-des-cmf` its material, and `/pc-des-convert` changes its format.

## 5. Show it in the IDE

In an IDE -- `TERM_PROGRAM` is `vscode`, or `pc --no-ansi ide state` answers
rather than saying no IDE is running -- open it in the 3D view:

```sh
pc --no-ansi ide view --design-3d <name> 2>&1
```

Elsewhere, the PNG from §4 is the view.

## 6. Report

Name the objects declared -- with their names as `partcad.yaml` spells them,
not as the command's message did -- the files copied or created, and any
declaration or file that was replaced. Give the size `pc info` measured and
what the render showed, and anything that did not build, with the error
verbatim. One in PartCAD itself is `/pc-sys-issue-report`.
