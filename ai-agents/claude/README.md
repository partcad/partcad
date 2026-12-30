# PartCAD for Claude Code

The `pc` plugin teaches Claude Code to design, check and hand off mechanical
parts and assemblies with [PartCAD](https://partcad.org), which documents
manufacturable products as code: parts and sketches made by CAD scripts
(build123d, CadQuery, OpenSCAD) or read from files (STEP, STL, ...), assemblies
and scenes that place them, and the requirements each is held to.

It brings PartCAD's skills and one MCP server.

- `/pc:sys-setup` puts PartCAD's `pc` command on this machine, and the PartCAD
  extension into Visual Studio Code or VSCodium when the session runs there.
- `/pc:sys-healthcheck` finds out why PartCAD is slow, stuck or failing on this
  machine and repairs what it can; `/pc:ops-deps-add` adds a package to depend on.
- `/pc:sys-server` sets up a PartCAD server for a team, in a cloud or on a machine
  you have, and connects this machine to one.
- `/pc:sys-init` creates a package; `/pc:des-gen` generates a part, an assembly, a
  scene or a sketch from a description, and `/pc:des-part-gen`, `/pc:des-assy-gen`,
  `/pc:des-scene-gen` and `/pc:des-sketch-gen` each of those directly. They settle
  dimensions on measured sketches first, and check what they built by rendering
  it from several angles. `/pc:des-landscape-gen` builds a piece of the real world,
  from public elevation and map data, as a scene to test things in.
- `/pc:des-import` brings in an existing CAD file; `/pc:des-params-add` makes an
  object's dimensions parameters; `/pc:des-cmf` gives it a colour, material and
  finish; `/pc:des-interfaces-add` gives a part ports so others mate to it.
- `/pc:req-add` writes down what an object is required to be, and `/pc:qual-test`
  holds it to that. `/pc:cae-add` adds a stress, vibration, heat or flow analysis,
  `/pc:cae-multibody-add` a simulation that shows a behaviour, and
  `/pc:cae-fea-from-sim` turns a simulation into a stress analysis of one part.
- `/pc:manuf-add` says how a part is made; `/pc:manuf-bvb` helps decide what to build
  and what to buy; `/pc:manuf-tools` records the printer and the other tools you
  have; `/pc:manuf-buy` lists what to procure and gets quotes, and
  `/pc:manuf-buy-order` lays out the order for you to place;
  `/pc:manuf-assy-instructions` writes and checks the assembly instructions;
  `/pc:manuf-buy-rfq` writes a request for quotation for a shop, and `/pc:manuf-cost`
  the basis of a customer quote.
- `/pc:ops-comments` acts on review comments and answers them; `/pc:ops-impact`
  finds what a change reaches and whether the change breaks any of it, and
  `/pc:ops-impact-ecn` writes it up as a draft engineering change notice.
- `/pc:des-render`, `/pc:des-export`, `/pc:des-convert`, `/pc:des-describe` and `/pc:des-search`
  draw, write out, convert, describe and find objects.
- `/pc:manuf-buy-rfq`, `/pc:manuf-cost` and `/pc:ops-impact-ecn` write folders with a
  manifest naming the revision and the hash behind every file, which is what
  Claude for Manufacturing reads from PartCAD.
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
