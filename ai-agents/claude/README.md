# PartCAD for Claude Code

The `pc` plugin teaches Claude Code to design, check and hand off mechanical
parts and assemblies with [PartCAD](https://partcad.org), which documents
manufacturable products as code: parts and sketches made by CAD scripts
(build123d, CadQuery, OpenSCAD) or read from files (STEP, STL, ...), assemblies
and scenes that place them, and the requirements each is held to.

It brings PartCAD's skills and one MCP server.

- `/pc:sys-setup` puts PartCAD's `pc` command on this machine, and the PartCAD
  extension into Visual Studio Code or VSCodium when the session runs there.
- `/pc:sys-init` creates a package; `/pc:des-gen` generates a part, an assembly, a
  scene or a sketch from a description, and `/pc:des-part-gen`, `/pc:des-assy-gen`,
  `/pc:des-scene-gen` and `/pc:des-sketch-gen` each of those directly. They settle
  dimensions on measured sketches first, and check what they built by rendering
  it from several angles. `/pc:des-landscape-gen` builds a piece of the real world,
  from public elevation and map data, as a scene to test things in.
- `/pc:qual-test` holds an object to its requirements; `/pc:des-interfaces-add`
  gives a part ports so others mate to it; `/pc:cae-fea-from-sim` turns a
  simulation into a stress analysis of one part.
- `/pc:des-render`, `/pc:des-export`, `/pc:des-convert`, `/pc:des-describe` and `/pc:des-search`
  draw, write out, convert, describe and find objects.
- The `partcad` MCP server, `pc mcp`, lets the agent list, inspect, render,
  qualify and export the objects of the project it is working in.

## Getting it

```text
/plugin marketplace add partcad/partcad@plugin-dist
/plugin install pc@partcad
/pc:sys-setup
```

The plugin is versioned with PartCAD itself: a release publishes both.
[The documentation](https://partcad.readthedocs.io/) covers PartCAD, and the
[repository](https://github.com/partcad/partcad) its source, under the Apache
License 2.0.
