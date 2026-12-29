# Basic shapes, solids and measures

How a basic shape is written, why a part is a solid, and how it is measured. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **A basic shape is written, not built** (`basic_shapes.py`, `brep_ascii.py`, `sketch_factory_basic.py`,
  `part_factory_basic.py`): a `basic` sketch -- a circle, square, rectangle or slot, with holes of the same -- and a
  `basic` part -- a cuboid or a cylinder -- are nothing but the numbers in their declarations, and their geometry is
  lines, circles, planes and one cylindrical surface. So the core writes their BREP itself, in OCCT's ASCII format
  (version 1, which every OCCT reads), with no sandbox, no interpreter and no OCP: milliseconds, where the sandbox was
  seconds per shape. This is the one place the core produces geometry, and it is what keeps that consistent with "the
  core never touches a CAD library" -- `brep_ascii` knows the file format, not a kernel.

  What is written is what OCCT built from the same numbers, and that is held rather than hoped for:
  `tests/partcad/unit/test_basic_shapes.py` reads every shape back with OCP and compares it with the face the retired
  `wrapper_sketch_basic` built (`BRepBuilderAPI_MakeFace` and `ShapeFix_Face`) and the solid `BRepPrimAPI` builds --
  validity, area or volume, box, centroid and inertia, which way each face points. Two rules from there are easy to
  break. **A sketch faces the way its outer outline runs**: +Z for a circle, -Z for a square, a rectangle or a slot,
  which are drawn clockwise -- the plane `BRepLib_FindSurface` fitted to the wire -- and a hole running the same way is
  reversed, last edge first, as `ShapeFix_Face` reversed it. A tool path or a sweep reads that orientation, and the
  drawings under `examples/` came out byte for byte the same when the wrapper was retired. **A part is a solid by
  construction**, every face pointing out, so it claims the validation of `Shape.finish_request()` with no problems,
  and applies its `offset` and `scale` into its own coordinates the way `wrapper_transform` does -- declining, for the
  core to hand to a sandbox, only an offset that is not the packed form or a scale that is not a number above zero.
  It is built centred on the origin and placed by its `offset` alone: one solid needs one placement, where a sketch,
  which holds several outlines, places each by its own `x` and `y`.

  **A part's `offset` and `scale` are read through `ShapeConfiguration.transform()`** (`shape_config.transform_of`),
  which works out the `%...%` expressions in them over the parameters of the declaration carrying them -- for the
  wrapper's `finish_request()`, for the `transform.py` fallback, for the annotations moved with the part and for a
  reference's placement of its source's ports. It is resolved as it is read and never written back: the object of a
  bare name holds the declaration itself, which every parametrized instance is then copied from.

  Neither runs a wrapper, so neither has an environment to key on (`PYTHON_SANDBOX_VERSION = None`); what keys their
  output instead is `basic_shapes.CACHE_VERSION`, through `ShapeFactory.CODE_VERSIONS`. Raise it with any change to
  what either writes. The measurements every envelope carries (`bbox`, `volume`, `centroid`, `unitInertia`) are
  worked out from the dimensions, not integrated.

  **Built in place** (`Shape.built_in_place`): a basic shape is built by its factory where it is asked for, in a
  tenth of a millisecond to half of one. So it goes to no thread pool (neither `get_wrapped`'s hop nor
  `get_shape`'s), is neither looked up in nor written to the shape cache -- a hit from the files tier took longer than
  building it, and a miss and a write four milliseconds more -- and opens no action in the log. It keeps its cache
  key: a render, a tessellation or a test of it is worth caching, and is cached under that key as before.

  **Its bytes are the same on every machine**, because they are digested into keys machines share (see "A digest is
  of the uncompressed payload" in [shape-payloads.md](./shape-payloads.md)). `brep_ascii` and `basic_shapes` use only what IEEE 754 rounds correctly (+, -, *, /, sqrt),
  `math.fsum` (exactly rounded; `sum()` of floats became compensated in Python 3.12) and `basic_shapes.cos_sin`,
  trigonometry in `decimal` rather than the C library each platform writes its own way -- which also makes a quarter
  turn exact. `test_payload_digest.py` reads both modules' source and fails on `math.sin`, `math.cos`,
  `math.radians`, `math.dist` or a `sum()`.

- **How big it is and how much of it there is** (`shape_measure.py`, `ocp_serialize.encode_shape`,
  `Shape.get_measurements_async`): `pc info` reports a shape's `BoundingBox` and, where it holds a solid, its
  `Volume` and `Solids`. Neither can be read off a declaration - a part is a script, a file or a boolean of
  two others - so building it is the only way to know, and it is where `/pc:des-describe` gets the size it would
  otherwise estimate off a projection rendered to fit its frame.

  It is measured **as the shape is encoded**, in the process that built the geometry, and comes back in the
  envelope's `measurements` section. Every wrapper that returns a shape returns it through `encode_shape`, so
  every wrapper produces this without knowing it does; the core's one in-process encoder (`Shape._to_envelope`,
  for the factories that still build a live shape) does the same thing for the same reason. The arithmetic is
  over geometry that is already in memory and already being traversed to write its BREP, so it costs a
  traversal rather than a process. Measuring later would mean a fresh sandbox, the BREP shipped into it and
  deserialized, to compute what was free at build time. `shape_measure.bbox` drops the gap OCCT pads a box by,
  so a 120 mm block measures 120.

  **A solid is integrated once per encoded document, however often it is met** (`shape_measure.Measurer`, one
  per `ocp_serialize.encode()`): `VolumeProperties` is the expensive part of encoding, often dearer than writing
  the BREP. A shape met again (same `TShape`, location and orientation) is the numbers it had; a solid met again
  somewhere else is moved there (`mass_properties.turned`) rather than integrated; and a compound is worked out
  from its children - their solids, added up by `mass_properties.added_up` (the parallel-axis rule every body
  an exporter writes is added up with), and the union of their boxes, which is exactly the box OCCT draws round
  the compound. The numbers agree with integrating the compound whole to float rounding, which
  `tests/partcad/unit/test_shape_measure.py` holds them to.

  **A script's components are references into its compound** (`ocp_serialize.encode_combined`,
  `KEY_CHILD`). `wrapper_common.combine()` returns a compound and the shapes it was made of, which the compound
  holds; the build123d and cadquery wrappers used to encode both, so the geometry was written, measured, sent
  and cached twice. Now a component the compound holds is a node carrying the compound's own payload and
  `child: <index>` - which of the compound's children it is, in `TopoDS_Iterator` order - so the payload table
  sends it once, and in the core every component holds the compound's one bytes object. `decode_shape`,
  `decode_tree` and `decode` hand back the child; `strip_metadata`/`apply_metadata` keep `child` with the
  payload, because without it the payload is a different shape. A component the compound does not hold (a face
  a part's script returned beside its solids) is still a shape of its own. A reader that opens a payload
  itself rather than through those decoders (`shape_from_payload`, a mesh keyed by `payload_digest`) would have
  to honour `child` too; nothing that does is handed components. The compound they refer into is the *finished*
  one, the part the core is handed: `wrapper_common.encode_combined` validates, moves and scales the live
  compound as `finished()` would (below) before it encodes it and refers the components into it, so the
  compound is measured once, as it leaves. Validating what `combine()` made changes nothing in it, so its
  components are still its children; a part moved or scaled is a copy holding none of them, and its
  components are then shapes of their own, where the script left them - the core has never moved a part's
  components with it.

  `Shape.get_bounding_box_async` reads that recorded box too; it does not measure a shape that carries one.
  `wrapper_measure` still exists for what was not measured at build time: `measure.bbox(frame=...)`, which
  re-measures a shape in a **port's** frame rather than its own, and the bounding box of a shape that recorded
  none (a cache entry older than the measurements, or geometry too broken to measure as it was encoded).

- **A part is a body, not a skin** (`wrappers/wrapper_common.solidify`, `brep_inspect.py`,
  `test/shell.py`): a shell is a set of faces with nothing said about which side of them is material; a solid
  is a shell declared to bound a volume. The declaration changes nothing about how the shape looks and
  everything about what can be computed from it — a boolean taken against a shell comes back with no solid in
  it — so a part handed back as a shell renders, exports and measures correctly and is wrong for interference,
  CAM, FEA and any mass in a bill of materials. cadquery and build123d both let a script return one, and a
  partType that meshes triangles builds one by nature.

  So the wrappers convert: `solidify()` replaces a **closed** shell with the solid it already bounds,
  descending into compounds (which is the case that happens, since `combine()` compounds whatever a script
  returned) and orienting the result, because a closed shell whose faces point inward would otherwise become a
  solid of negative volume — the failure `test/solidity.py` exists to report. It returns its argument
  unchanged when there is nothing to convert, so a part with no shell in it serializes to the bytes it always
  did. An **open** shell is left alone: there is no solid it bounds, and declaring one anyway would replace an
  honest surface with an invalid solid that computes nonsense. Neither is a part read from a *file* — `step`,
  `brep`: those wrappers hand over what the file holds, because the file is the authority on what the part is,
  `pc convert` round-trips through them, and a surface model somebody shipped is worth reporting rather than
  quietly changing.

  **Every part leaves its factory through one step, whatever produced it** (`Shape._validated_part`, called by
  `Shape.get_wrapped` for `kind == "part"` on a cache miss, when it has a context and the factory handed back a
  shape object; an envelope holding no geometry has nothing to judge): a native type, a mesh import, an extrusion and a
  partType plugin such as the LDraw library are all asked the same `wrapper_solidity` question, once per built
  part, with `solidify` on. A converted part comes back with the solid in place of the shell and with its
  `measurements` taken again from that solid — and only those: annotations and sections describe the same faces
  and are kept, while a shell's volume of nought is not merged under the solid's. What is still wrong is logged
  as a warning, never raised, and a sandbox that cannot answer leaves the part as it was; validating geometry is
  not a reason to stop building it. `FILE_AUTHORITY_TYPES` (`step`, `brep`) are asked with `solidify` off, for
  the reason above: judged, reported, not converted. Do not give a factory or a plugin a path around this step,
  and do not add a type to that set for any reason other than the file being the authority on the part.

  **The one exception is declared, never inferred** (`Shape.solid_required`, `Shape._accepted_as_solid`,
  `output.REQUIRE_SOLID_KEY`): a `partType`, or an `import:` reader for the parts it registers, that says
  `requireSolid: true` builds bodies by definition, so a part of it that `solid_problems` finds anything wrong
  with -- or that nothing could check -- is one it read wrongly, and fails (`part.error`, a `None` shape, never
  cached) instead of being warned about. That is how the native CAD types of `//builtin/import` catch a body
  cadmpeg could not read whole: by the same definition every part is held to, made binding, and not by a check
  of their own. Their scripts hand over every body with faces, open shells and loose faces included, precisely
  so that one that did not come through whole is judged rather than dropped. A part the package declares under a name the
  reader would have used (`declared_part`) is its own declaration's to hold to it, not the reader's: it can be had
  without the reader's object, and is one part under one key either way. Do not give a reader its own
  notion of "broken"; declare `requireSolid` and let this step decide.

  **The step is taken where the shape is live, and the core does what is left** (`Shape.finish_request`,
  `wrappers/wrapper_common.finished`, `shape_envelope.KEY_FINISH`/`METADATA_FINISHED`). Asked of the core, the
  validation was a sandbox of its own and each of `offset` and `scale` another, every one of them an interpreter
  importing OCP to parse back the BREP the factory's wrapper had just written: a STEP part with both was four
  interpreters and 14 s, where the wrapper reading the file is one. So every Python part factory puts the part's
  `finish_request()` in its request, and the wrapper hands its shape out through `finished()` (`finished_shapes()`
  for a partType or SDF answer of several, which also takes over the compound `transform.compound` used to do):
  `solidify`, `solid_problems`, then `wrapper_transform.relocate` and `scale` — the fallback's own functions, so
  there is one definition of each, and ones that build the documented packed offset and a numeric scale with the
  same OCCT calls build123d makes, so a STEP wrapper does not import build123d to move a part — and it says in the envelope how far it got. `get_wrapped` takes that claim off
  before anything reads the metadata, checks it against what was asked (in order, value for value; a claim of
  anything else is an error, since it cannot be undone), reports the problems in the same words, and runs in a
  sandbox only what is not claimed: everything, for a JavaScript part, an in-process factory, a reference (an alias
  or enrich moving its source's geometry) and a wrapper that met an exception doing it, which claims nothing from
  that step on and says nothing on stderr. The claim is never cached and changes nothing in the key — `offset` and
  `scale` are in it already, and what is cached is what came out of all of it, wherever it was done. A wrapper that
  returns a part and does not go through `finished()` costs every such part two to four interpreters.

  Which leaves the core to notice the ones that were not converted, and it does that **without a CAD kernel
  and without a sandbox**. The count is taken where the shape is live, as it is encoded: `shape_measure.free_shells`
  puts it in the measurements every wrapper's `encode_shape` records (`freeShells`, beside `solids`), and
  `brep_inspect.payload_free_shells` reads it back. Every solid is bounded by a shell, so "the payload contains a
  shell" is true of a box and says nothing; what is asked is whether a shell bounds anything -- every distinct
  shell, less the ones a solid is made of. An envelope that recorded no count -- Chili3D's, whose encoder measures
  nothing, or one an earlier release wrote -- has an ASCII payload, and for that `brep_inspect.py` reads the
  `TShapes` section — one record per shape, each opening with a two-letter type code — and counts the shells no
  solid references, by the same rule. It counts the references rather than resolving them, so it never has to know
  which end of the record list the indices count from. `test/shell.py` is the check that reports the result, and
  it is the cheapest one `pc qual test` runs. Do not answer this question in a sandbox, and do not turn the scanner into
  a BREP reader: everything between a record's type code and the line its sub-shape list ends on is geometry, and
  is skipped unread. A binary payload ([shape-payloads.md](./shape-payloads.md)) has no such line, which is why its count is recorded rather than
  read.

  **A surface part is the one kind of part this does not apply to, and it is a kind, not a setting**
  (`surface.py`, `part_factory_wall.py`, `wrappers/wrapper_wall.py`). A `wall` with no `thickness` is a sheet
  of one-sided faces drawn to lay out a space -- a floor plan, the walls of a room -- and a skin is what it is
  for. Its *type* is in `surface.SURFACE_PART_TYPES`, and its one dimension that says whether it has a body at
  all, `thickness` (`part_factory_wall.thickness_of`, resolved as the factory resolves it), is 0; everything
  follows from that, read off the declaration the part resolves to (`final_config`), so an alias or an enrich
  of a wall is a wall. A wall *with* a thickness is its elevation extruded straight back through it
  (`wrapper_wall.thick`: a prism for a straight wall, along the radius for an arc wall) and is a body like any
  other, held to being one; that is what `//builtin/building:wall` is, drawn as the surface through its
  `visual:` (see "What a part is drawn as" in [drawing.md](./drawing.md)). For a surface: `Shape.finish_request` asks its
  wrapper for no `validate` step and `get_wrapped` runs no `_validated_part` for it (nothing is solidified,
  nothing is reported as not a solid); `shell`, `degenerate`, `solidity` and `validity` pass it over as not
  applicable, naming the type; it is never manufacturable -- `PartFactoryWall` refuses a declaration whose
  `manufacturable` is not false, said on the part or its package, and `manufacturability` fails it wherever
  something asks for it to be made (an assembly that is to be made with a wall in it); and
  `Shape._shape_properties` reports `oneSided: true` for it, which is what the renderers and the IDE draw it
  by. A new surface type goes into that set, with a reason; no part, and no package, gets a way to put
  itself there.

  **No object can exclude itself from this check, nor from `degenerate` or `solidity`, and none of the three
  may be given a setting that lets it.** All three report a fact about the geometry — a surface where a body
  was meant, a part that collapsed in one direction, a solid that is inside out — and a part in that state is
  one nothing downstream can compute with, whatever it was meant to be. A check an object can turn off is a
  check that reports on the objects that did not need checking. A *kind* of object that is exempt is exempt on
  what it is and decided here: a sketch is not measured for having size in every direction, and an assembly is
  checked through its parts. What to do about a part that fails is a decision to take on that part.
