# PartCAD

[PartCAD](https://partcad.org) documents manufacturable products as code. A package is a directory with a
`partcad.yaml` that declares parts, sketches, assemblies, scenes and interfaces, each made by a script
(build123d, CadQuery, OpenSCAD, ...) or read from a file (STEP, STL, ...). Objects are named
`//package/path:name`.

- This extension needs PartCAD's command line tool, `pc`, on `PATH`. Where it is missing, follow the `pc-setup`
  skill to install it.
- Drive PartCAD with the `partcad` MCP server this extension starts (`pc mcp`), or with `pc` in a shell: run it
  as `pc --no-ansi <command>` and capture both streams (`2>&1`), or its progress bars corrupt the output.
- Check every change: `pc qual test <object>` proves an object builds and meets its declared requirements, not
  that it is the shape that was asked for -- render it from more than one angle and look.
- Before generating, validating, rendering, exporting or converting, follow PartCAD's skill for that kind of
  work. `/pc:<skill>` and `pc-<skill>` name the same skill. The skills are:

  - `pc-add-interfaces`
  - `pc-convert`
  - `pc-describe`
  - `pc-export`
  - `pc-gen`
  - `pc-gen-assembly`
  - `pc-gen-landscape`
  - `pc-gen-part`
  - `pc-gen-scene`
  - `pc-gen-sketch`
  - `pc-init`
  - `pc-render`
  - `pc-search`
  - `pc-setup`
  - `pc-sim-assembly-fea`
  - `pc-validate`
