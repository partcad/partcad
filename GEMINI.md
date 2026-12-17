# PartCAD

[PartCAD](https://partcad.org) documents manufacturable products as code. A package is a directory with a
`partcad.yaml` that declares parts, sketches, assemblies, scenes and interfaces, each made by a script
(build123d, CadQuery, OpenSCAD, ...) or read from a file (STEP, STL, ...). Objects are named
`//package/path:name`.

- This extension needs PartCAD's command line tool, `pc`, on `PATH`. Where it is missing, follow the `pc-sys-setup`
  skill to install it.
- Drive PartCAD with the `partcad` MCP server this extension starts (`pc mcp`), or with `pc` in a shell: run it
  as `pc --no-ansi <command>` and capture both streams (`2>&1`), or its progress bars corrupt the output.
- Check every change: `pc qual test <object>` proves an object builds and meets its declared requirements, not
  that it is the shape that was asked for -- render it from more than one angle and look.
- When PartCAD itself fails -- an internal error, a crash, a command that contradicts its documentation, rather
  than a mistake in the package -- follow the `pc-sys-issue-report` skill: find the issue it is, upvote it or file
  it, and use the workaround its maintainers give there.
- Before generating, validating, rendering, exporting or converting, follow PartCAD's skill for that kind of
  work. `/pc:<skill>` and `pc-<skill>` name the same skill. The skills are:

  - `pc-cae-add`
  - `pc-cae-fea-from-sim`
  - `pc-des-assy-gen`
  - `pc-des-cmf`
  - `pc-des-convert`
  - `pc-des-describe`
  - `pc-des-export`
  - `pc-des-gen`
  - `pc-des-import`
  - `pc-des-interfaces-add`
  - `pc-des-landscape-gen`
  - `pc-des-params-add`
  - `pc-des-part-gen`
  - `pc-des-render`
  - `pc-des-scene-gen`
  - `pc-des-search`
  - `pc-des-sketch-gen`
  - `pc-mfg-add`
  - `pc-mfg-assy-instructions`
  - `pc-mfg-buy`
  - `pc-mfg-buy-order`
  - `pc-mfg-bvb`
  - `pc-ops-comments`
  - `pc-ops-deps-add`
  - `pc-ops-impact`
  - `pc-qual-sim-add`
  - `pc-qual-test`
  - `pc-req-add`
  - `pc-sys-healthcheck`
  - `pc-sys-init`
  - `pc-sys-issue-report`
  - `pc-sys-setup`
