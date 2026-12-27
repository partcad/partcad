---
name: pc-des-params-add
description: Expose an object's dimensions and options as `parameters:` in `partcad.yaml` - each with its type, default, description, and the `min`/`max` or `enum` it is valid within - wire them to the script, OpenSCAD model or ASSY file that uses them, and check that the object builds at its defaults and at its extremes. Use for /pc-des-params-add or when the user asks to make a part or assembly parametric, configurable or adjustable, to expose, add or bound a parameter, to make a length, a count or an option a setting, or to build an object at other values (`-p name=value`). To create the object first use /pc-des-part-gen or /pc-des-assy-gen; colour, material and finish are /pc-des-cmf.
metadata:
  partcad: 0.10.152
---

# pc-des-params-add
Turn the numbers an object is built from into declared inputs, so that the
object can be asked for at other values -- from the command line, from an
assembly, from the IDE -- and refused at values where it stops making sense.
`$ARGUMENTS` names the object and, optionally, which dimensions to expose.

A parameter is an input to the object's type: `width` means something only
because the script that builds the part reads a `width`. Each set of values is
an object of its own, named by its values (`plate;width=120`), with its own
cache entry and its own line in a bill of materials.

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

1. **Find the object and what builds it.** `pc --no-ansi info <name> 2>&1`
   prints its configuration; the `type:` in `partcad.yaml` says what reads the
   parameters (§3). A file part (STEP, STL, ...) has no dimensions to expose: it
   is what it is, and only the CMF parameters (`/pc-des-cmf`) and, for a mesh,
   `tolerance` apply to it. An alias or an enrich passes values to its source with
   `with:` rather than declaring new ones.
2. **Choose the parameters.** Read the script: the candidates are the numbers
   at its top that the rest is computed from, and the choices it branches on.
   Expose what a user of the object would change -- overall size, a count, a
   variant -- and leave derived numbers derived. If `$ARGUMENTS` does not say,
   propose the list to the user before editing.
3. **Find each one's valid range** by reading the geometry: the smallest plate
   the hole pattern fits on, the largest count that leaves material between
   holes. That range is `min`/`max`; a fixed set of choices is `enum`.

## 2. Make sure PartCAD is available

Resolve a command as `/pc-sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc-sys-setup executable` first.

Pass `--no-ansi` on every run, before the subcommand, and read both streams:
`pc --no-ansi info ... 2>&1`.

## 3. Declare them

Under the object, in `partcad.yaml`:

```yaml
parts:
  plate:
    type: build123d
    parameters:
      width:
        type: float
        desc: Plate width, mm
        min: 20
        max: 200
        default: 60.0
      holes:
        type: int
        desc: Number of mounting holes
        min: 0
        max: 4
        default: 2
      edge:
        type: string
        enum: [plain, chamfered]
        default: plain
```

- `type` is `string`, `int`, `float`, `bool` or `array`. The short form
  `thickness: 3.0` declares a parameter whose type is read from the value (a
  float here; `3` would be an int).
- `default` is required in practice: it is what every reference without a value
  gets. It must lie within `min`/`max` and `enum`, or the object is refused.
- `min` and `max` (int and float only) are both inclusive. `enum` lists the
  values allowed. A value outside them is refused wherever it comes from -- a
  name, `-p`, an assembly's `params:`, the user's configuration -- naming the
  parameter, the value and the bound.
- `desc` is what the IDE and `pc info` show beside it; give the unit.
- An `array` default's items set the type of the items: `default: [10, 20]`
  makes `holes=30,40` the integers `[30, 40]`.
- Keep `,`, `;` and `=` out of string values: they separate values in a name.
- `shared: true` makes one value the package's, for every object declaring it
  so -- for a credential, not for a dimension
  (`docs/source/config_objects.rst`, "Package-level parameters").

Do not declare `color`, `material`, `finish`, `sourceCmf`, `cmfConvention` or
`tolerance` as dimensions: they are PartCAD's own, with fixed meanings.

## 4. Wire them to what builds the object

- **CadQuery and build123d**: each declared parameter is handed to the script
  as a variable of the same name, and the script must assign that name at its
  top level, to a literal, for the value to land:

  ```python
  width = 60.0
  holes = 2
  edge = "plain"
  ```

  A declared name the script does not assign is an error ("Cannot set value
  'depth': not a parameter of the model"). Keep the script's own value equal to
  the default, so the script still runs on its own.
- **SDF**: the values are prepended to the script as assignments.
- **OpenSCAD** (`scad`): each value is passed as `-D name=value`, overriding the
  top-level variable of that name; with `method: <module>` the module is called
  with them as named arguments instead (`examples/produce_part_openscad`, part
  `box`).
- **Chili3D**: globals by name, and the `parameters` object.
- **ASSY assemblies**: `{{ param_<name> }}` in the `.assy` file's Jinja, for
  example `location: [[0, 0, {{ param_offset }}], [0, 0, 1], 0]`. A link sets
  its item's parameters with `params:`.

## 5. Check it at the default and at the extremes

```sh
pc --no-ansi lint --file partcad.yaml 2>&1                     # declarations: a default outside its bounds, min above max
pc --no-ansi info plate 2>&1                                   # the defaults
pc --no-ansi info plate -p width=20 -p holes=0 2>&1            # every bound at its minimum
pc --no-ansi info plate -p width=200 -p holes=4 -p edge=chamfered 2>&1   # and at its maximum
pc --no-ansi info plate -p width=10 2>&1                       # must be refused
```

The bounding box must follow the values (a `width` of 200 is 200 mm across),
and every combination must build: if the extremes do not, the bounds are wrong
or the script is, and one of them is fixed before reporting. The last command
must fail with "cannot be 10: its 'min' is 20". `-p` is repeated per value; the
same request as a name is `"plate;width=200,holes=4"`, quoted for the shell.
Render the extremes to look at them: `mkdir -p ./out && pc --no-ansi design render -t
png -O ./out plate -p width=200 2>&1`. If the object is placed in assemblies,
`pc --no-ansi qual test <assembly> 2>&1` checks that they still build.

To change a default for one user without editing the package, the global
`--extra-param //<package>:<object>.<param>=<value>` (or `PC_EXTRA_PARAM`)
does it; name the object fully, since a shorter name is ignored without a
word.

## 6. Show it in the IDE

In an IDE -- `TERM_PROGRAM` is `vscode`, or `pc --no-ansi ide state` answers
rather than saying no IDE is running -- open the object; the Inspector beside
the 3D view lists its parameters and lets the user change them:

```sh
pc --no-ansi ide view --design-3d plate 2>&1
pc --no-ansi ide view --design-3d plate -p width=200 2>&1   # at another value
```

## 7. Report

List the parameters declared, each with its type, default and range, and
which line of the script or ASSY file now reads it. Give what the object
measured at its defaults and at its extremes, and say which values were
refused as they should be. Anything that would not build within the declared
range is named, with the error verbatim.
