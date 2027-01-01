# Manufacturing, procurement and CAM

The `manufacturing:` section, what is bought and what is made, and the routes of a machine. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **Routes** (`./src/partcad/cam.py`, `Shape.route_async()`, `./src/partcad/builtin/cam/`):
  `pc cam` is a fourth output section, `cam:`, resolved by the very code that resolves the other three, and
  out of `output.SECTIONS` for the reason `analysis:` is. It differs from `analysis:` in one thing that matters: it
  **has a built-in package**. A route is arithmetic on the object's own outline rather than somebody else's
  program with a release cycle of its own, which is the test `export:`/`render:` pass and a solver does not,
  so `//builtin/cam` ships and `camImplementation` names it by default.

  The object declares the job in its **`manufacturing:`** section, beside the method and the machine it
  belongs to -- so `cam:` means the file-type registry and nothing else. It used to mean both, with the
  ambiguity managed by keeping the two key sets disjoint; there is nothing left to manage. `//builtin/cam`,
  the package and the object are still the three layers, and within the object there are two more: what sits
  directly under `manufacturing:` is shared by every machine it names, and what sits inside a machine's own
  subsection outranks it. `cam.KEYS` is still a **closed** set, and a key that is
  neither is refused with a sentence rather than passed through.

  `cam.py` parses and converts (lengths to millimetres, feeds to millimetres per minute, and both at *every*
  layer through `normalize_job()` -- a `2400 mm/min` written by the package is as much PartCAD's to understand
  as one written on the object). It imports nothing from `partcad`, which is what lets it be tested without a
  sandbox, as `cae.py` is. It requires nothing, on purpose: "a route needs a cutter diameter" is
  `//builtin/cam`'s statement about itself, not PartCAD's about a plugin it has never seen.

  The section is also the object's **opt-in**, and `Project.routable_shapes_async()` is where that is read:
  `pc cam` with no object named visits every sketch and part that declares one and passes over the rest
  silently, which is why `cam.declared_config()` exists beside `config_of()` -- deciding what to visit must
  not raise on a neighbour's broken section. Sketches and parts only; an assembly is put together rather than
  cut.

  Coming back, the implementation reports **stats** beside the file it wrote, the way an `analysis:` one reports
  findings, and `wrapper_export.py` passes them through without interpreting them: what is worth counting
  differs between a router and a wire EDM.

  `pc qual test` runs it as the `cam` check (`./src/partcad/qual/basic/cam.py`), which is `CaeTest`'s shape over
  `route_async()`: the same gate (declare the section or the check does not apply), the same cache key
  (the job, the implementation, and its resolved options), the same refusal to call a failure a skip. One
  thing differs, and it is where the file goes: an analysis keeps its model beside the package because the
  model is the answer somebody asked for, while a route a *check* produced is a by-product that would be
  indistinguishable from the one `pc cam` writes -- so the check routes into a temporary directory and
  deletes it.

  **The check that used to be called `cam` is `manufacturability`** (`./src/partcad/qual/basic/manufacturability.py`
  and its four method-specific siblings). It asks whether an object can be made or bought at all; this one
  asks whether the program that makes it can be produced. One word answered both until `pc cam` existed. `-f`
  filters by name prefix, which is what makes the split clean: `-f manufacturability` selects that check and
  its siblings, `-f cam` selects the route check alone. Renaming a check changes every cached verdict's key,
  so the first `pc qual test` after this re-runs everything -- once.

- **A subtractive part names what it is cut from and what cuts it** (`part_config_manufacturing.py`,
  `qual/basic/manufacturability_subtractive.py`, `qual/basic/manufacturability_machine.py`): `subtractive` was a label until
  this -- a part declared it and nothing read it. It now carries two claims, and each is checked.

  `source:` is the stock. Cutting only removes material, so the part has to be what is left of it: nothing of it
  outside the stock, and the stock bigger somewhere. Both halves, because each catches a different mistake and
  neither implies the other -- a part that pokes out cannot be cut from it at all, and a part that fills it
  exactly is one whose `source:` names itself. Measured by `wrapper_manufacturability.enclosure`, which returns
  the four volumes rather than a boolean so a failure can say whether it missed by a rounding error or by a
  feature. Required, like `sheet_metal`'s: subtraction is *defined* by what it starts from, so a declaration naming no
  stock has not said what the method means. That is a breaking change to a method parts already declare, and
  the fixtures in this tree that carried `subtractive` as scaffolding were moved to `additive` rather than
  given a stock they do not have -- see the note at the top of each.

  The **machine** is named by adding its own subsection -- `cnc:`, `drill:` or `laser:` -- rather than by a
  `machine:` key, because the three do not take the same options and one namespace would leave nothing to say
  which belongs to which. None of them is CNC: the machine that can make anything the other two can, and what
  every `subtractive` part written before this meant. **Several of them is legal, and they are alternatives** --
  ways the part could be made rather than stages it goes through, so every one is checked and `pc cam -m`
  picks which to write for. A part that really is machined in stages is a chain of parts each naming the
  previous as its `source`, because each stage has its own geometry and its own stock.

  `MACHINE_JOB_KEYS` gives each machine only the keys its emitter actually reads, which is what the flat
  namespace could not do: a laser has no `diameter:` (it has no cutter -- `kerf:` is what it removes) and no
  `depth:` or `safe_z:`; a drill has no `depth:`, `feed:` or `operation:`. Writing one of those in that
  machine's own subsection is an error naming what it does take; writing it in the shared scope is fine and
  simply not read. The axis is `toolAxis:` rather than `direction:` because `direction` already means climb or
  conventional, and both would reach one implementation in one request. Every machine (and every saw cut) also
  takes it as `along:`, a synonym; naming both is an error (`written_axis`).

  `_read_machines` reads none of this for a method that is not `subtractive`, and **refuses** the keys rather
  than dropping them: nothing takes a cut from an `additive` part, so a `diameter:` on one is a number somebody
  chose and nothing acts on -- the failure the move out of the object's own `cam:` section was for, one level
  down. The schema says the same thing as an `if`/`then` on the method, so `pc lint` catches it too. The one
  section with no `method:` is a **sketch's**: a drawing is not made out of anything, so it declares the machine
  and the job and nothing else, which is why the gate reads "subtractive, or a declared section with no method".

  The two limited machines get a check each (`manufacturability-laser`, `manufacturability-drill`), and each
  applies **only to a part that named it** -- a package that has said `method: subtractive` for a year must not
  start failing a check about a laser it does not own, which is what `MachineConfig.declared` is for. Both rest
  on `wrapper_manufacturability.wall_alignment`, which classifies every face against the machine's axis by
  **sampling its normal** rather than by reading its surface type: a cylinder is a wall when it is coaxial with
  the axis and a defect when it lies across it, and a spline extruded along the axis is a perfectly good wall no
  type test would accept. Drilling asks one thing more and asks it of a different subject -- the material the
  machine *took away*, which is `source` minus the part -- because a drilled plate's straight sides came with
  the stock and asking the part's own walls would fail every plate for having them.

  The drilling *route* asks the same question a third time and has to answer it from geometry too: `_holes`
  takes a cylindrical face about the tool axis, and the outer wall of a round plate is one of those. What
  separates a bore from a boss is which side the material is on, so `_encloses_material` compares the face's
  outward normal against the radial direction from the axis -- `TopAbs_REVERSED` alone says how a face is used,
  not where its material is. Without it a round blank is one enormous hole with a plunge at its centre.

  `pc cam` writes for all three from the one `gcode` file type, and which one is the part's own statement
  rather than a job parameter anybody may re-tune (`Shape._route_machine_data`, applied after every other
  layer so nothing can override it, and `-m` chooses only between the machines the part itself named):
  what a part is made on is a property of the part, and a route for a machine nobody owns is the failure that
  reaches the shop floor. A part that names no machine produces the bytes it always produced, which is worth
  keeping true -- `_orient` is the identity for the default `-Z` precisely so that it stays so. A part that
  names one **unreadably** is refused rather than routed: `_read_machine` records that in `machine_error` and
  returns no machine, which is the same answer it gives for a part that named none, so falling back would hand
  a router program to somebody who wrote `laser:`. `pc qual test` reporting it as well is not enough, because
  nothing makes `pc cam` wait for `pc qual test`.

  Which machine it is, is in the part's hash with the rest of `manufacturing:`, so a part moved from CNC to laser is
  another part: its route is worked out and every check on it asked again, and so they are when its stock changes,
  by the checks that never read the stock as well -- there is one hash, not one per reader. `CamTest` folds in
  `_route_machine_data` besides, for the defaults it fills in.

  `examples/produce_part_subtractive` is the whole of it, and its laser-cut `blank` is what the sheet metal
  example bends -- named across packages, so the piece that goes into the brake is a part whose own making is
  described rather than one asserted to exist.

  The fourth machine, **`cut:`**, is a saw cutting the stock across -- a board to length, a sheet to size -- and
  it is described by *where* it cuts rather than how, in the part's (and so the stock's) coordinates. It takes a
  `toolAxis:` like every other machine, pointing at the offcut, and `cuts:`, each of which is a `length:` -- how
  far the saw travels into the stock, from where the stock starts along the axis, before it cuts across -- and,
  optionally, an axis of its own: `toolAxis:` or its synonym `along:`, never both, as for the machine itself. A cut naming neither travels
  along the machine's `toolAxis:` (default `-Z`). There is no plane syntax: every cut is a length. Any number may
  be `$name`, the part's own parameter (`parse_cuts`), because a part cut to length is nearly always parametric.
  It takes no job keys, and it is not in `ROUTED_MACHINES`: `pc cam` passes over a part that is only cut
  and refuses `-m cut`, and a saw beside a laser leaves the laser as the one route. `manufacturability-cut`
  (`qual/basic/manufacturability_cut.py`, `wrapper_manufacturability.cut`) makes each cut in the stock and requires
  the result to *be* the part, and every cut to take something off. The furniture desk in
  `partcad-furniture-basic` is built this way from `//pub/svc/commerce/homedepot` lumber.

  An **alias or enrich may state how its object is made**: `PartFactoryAlias.get_final_config` layers the
  reference's own `manufacturing:` over the source's, whole, the way the purchasing record is -- which is what
  lets a package say "this 4x4 of the standard's is cut off a store's 8 ft. one". And a reference answers
  `get_tolerance()` with its source's, since it has nothing of its own to state one in.

- **`engraving` and `etching` are `subtractive`, said in the words of the process** (`part_config_manufacturing.py`:
  `SHORTHAND_METHODS`, `expand_shorthand`): neither is a method of its own. `expand_shorthand` turns a section naming
  one into the `subtractive` section it stands for -- `cnc:` named, `operation: engrave` in it, and for `etching`
  `depth: 0.001 in` (`ETCHING_DEPTH`) -- with what the part wrote under `cnc:` over that, and every reader of a
  part's method goes through it: `PartConfigManufacturing` (which keeps the word in `shorthand` and `method_name`,
  only to speak in the part's own words -- the instruction book's "Engraved into ...", the subtractive check's "The
  etching declaration says ..."), `implied_type`, `cam_view.method_of`, and the manufactured part's cache key
  (`_hash_declaration` hashes the expanded section, so an etching's depth is in its key, while every other section
  comes back as the same object and hashes as it always did). A new reader of a raw `method:` string has to go
  through it too, or it will not know an engraving is a cut. Because the router is named by the word, it is
  `declared`: routed by `pc cam` over a package, and listed in the instructions, without a `cnc:` written.

  What the word says, the part cannot contradict, and `_shorthand_error` records it as the `machine_error` -- so
  `pc cam`, `--materialize` and the CAM tab refuse it, not only `pc qual test`: an engraving with no `depth:` (it
  would be cut through its stock, which is a cut and not an engraving -- the reason a sketch has to state one), an
  etching with one, any machine but `cnc:` (a laser never moves in Z; a drill and a saw follow no line), a shared
  key only those read (`kerf`, `power`, `peck`), and an `operation:` other than `engrave`. The schema says the same
  as `if`/`then`s on the method, so `pc lint` agrees. A sketch's section has no `method:`, so it has neither word.

- **A made part is procured as its stock** (`procurement.py`): a part with a `manufacturing:` method is made, and
  the user is taken at their word that they can make it -- so no supplier is asked for it. `procured_as` is the
  one rule: bought -> itself; made -> the `source:` of its `manufacturing:` section, followed down the chain; made
  from nothing it names -> nothing; neither -> itself. `get_supply_bom(ctx)` (the cart), the grouped BOM's `stock`
  and `manufactured` sections (the readme and the instruction book), the detailed BOM (`pc bom`, which lists a made
  part *as* its stock, and a sub-assembly with a vendor/SKU as one line item, exactly as the cart does -- and a
  single part the same way, through `part_bom_detailed_async`), and `ManufacturabilityTest.stock_failure` all go
  through it. `get_supply_bom()` *without* a context
  is still "what has to be had", parts as themselves, and is what the manufacturability test walks, because a
  made part is something it tests too. A part with both a vendor/SKU and instructions is tried as bought first
  and falls back to being made. One piece of stock per part: nesting is not modelled yet. The instruction book's
  manufacturing pages repeat each part's instructions as text (`manufacturing_instructions.py`) and draw its
  route from above where one can be produced (`cam_preview.py`).

- **A printed part names its design, not its stock, and its printer is a machine** (`part_config_manufacturing.py`,
  `qual/basic/manufacturability_additive_solid.py`, `visual.py`; design record `docs/design/additive.md`):
  `additive`'s `source:` is the *design* -- what is printed, what the tolerance is measured against, what a print
  service is sent -- and never stock, so `procurement.stock_name` is None for a printed part whatever it names.
  Optional: a part naming none is its own design, as every printed part was before. The part itself is the
  *print*: the design as the printer makes it, which is what it weighs.

  **The design is the part's default visual** (`visual.design`): a printed or molded part that names a design and
  no `visual:` of its own is drawn as the design wherever a picture is drawn, by devel's one substitution path
  (`visual_of_async`) -- with a geometry of its own or without one. A reference inherits as before.
  `manufacturing: visual:` is refused with a sentence pointing at the part-level key.

  **`fff:` is a machine** (`MACHINE_FFF`, `PRINTERS`), read by `MachineConfig` and `_read_machine` like `laser:`:
  its own keys are the axis (`toolAxis`/`along` -- the build orientation, oriented by `pc cam` the way a cut is),
  `nozzle` and `filament` (a laser's `kerf`'s kind); its job keys are `pc cam`'s `feed` and the printer's own
  names where a cut has no word (`layerHeight` ~ `depth_per_pass`, `lineWidth` ~ the width the path leaves,
  `walls` ~ repeated `profile`, `infill` ~ a pocket's `stepover` inverted, `infillPattern` ~ `operation`,
  `topLayers`/`bottomLayers`). An error in it is `machine_error`, so `pc cam` visits it as it visits a broken
  `laser:`. It is in `ROUTED_MACHINES`: `//builtin/cam/cam_fff.py` writes its route (sections by `_faces_at`,
  island-safe offsets and hatching by Clipper -- `pyclipper`, because OCCT's face offset drops a hole at
  tangency), and `cam.declared_config` hands it `PRINT_KEYS` over `settings()`'s defaults. A printed part that
  names no printer gets an undeclared one (`declared=False`), as a cut part naming no machine gets CNC: `pc cam`
  over a package passes it over and `-m fff` routes it. Nothing is shared directly under `manufacturing:` for a
  print: a printer's key there is reported as "write it under 'fff:'". The forming method's machine is `mold:`
  (`FORMERS`), whose one key is `shrinkage`; it and `cut:` are `_UNROUTED` -- `unrouted_reason` says why -- and
  are asked for their product alone (`Shape._product_run_async`).

- **A part with no geometry of its own is what its machine makes** (`part_config_manufacturing.implied_type`,
  `part_factory_manufactured.py`, `builtin/cam/cam_product.py`, `Shape.materialize_async`,
  `qual/basic/materialize.py`): a print or a molding naming its `source:`, or a cut naming its stock and its
  `instructions:`, with no `type:` -- or `type: brep|step|sdf`, which says only what its file is kept in -- is
  normalized to `type: manufactured` with `implied_type` holding the format. Its factory (`create`) hands the
  part to that format's own factory when the file (`path:`, else `<name>.<ext>`) exists, and otherwise makes it
  on demand: `PartFactoryManufactured` calls `materialize_async`, which asks the same `pc cam` implementation
  for the route with `materialize: true` and gets back the product beside it -- `cam_fff.deposit` (the route's
  footprints stroked at the line spacing, extruded per layer, a compound never fused), `cam_product.removal`
  (stock minus the swept tool, keeping what lies inside the outline by bounding box), `drilled`, `sawn`,
  `molded` -- in the part's frame. `type: sdf` asks for `sdf_script` instead, a script whose field is the
  route's beads, meshed by `PartFactoryManufacturedSdf` (a `PartFactorySdf`) at half a layer. An implementation that
  answers with its route alone, as a slicer's does, is asked nothing more: `Shape._read_off_program_async` hands its
  program to `//builtin/cam:gcode`, and `cam_program.py` lays the beads its moves feed, each layer as tall as the
  program says it is (`;HEIGHT:`) and no taller than what lies under it leaves. The file is the part's on every
  machine, so it is made of the part as it is declared and never as a shop's printer prints it. The part's
  hash has its `manufacturing:` section and its references' hashes in it as every part's does, plus the format asked
  for, and it borrows the design's or the stock's CMF (`LENT_CMF`) where it states none.
  `pc cam --materialize` (`cam.route` with `materialize`) writes the product into the file; the `materialize`
  check compares a part that has a geometry of its own with the product by recorded volume and bounding box,
  never a boolean -- a print is tens of thousands of prisms. A part with a `fileUrl:`, or a cut with no
  `instructions:`, keeps its own file. A print or an unshrunk molding has its design's ports (`_lend_ports`, an
  alias's `_SourcePorts`) unless it declares its own.

  **An analysis meshes a print's design, at the print's density** (`cae_material.py`): `subject_async` swaps the
  design in for a part that is what its printer makes, with the fraction of the design it deposits (the two
  recorded volumes) -- worked out *before* `_analysis_run_async` takes the part's lock, because building the print
  routes it and the route takes that lock from another task. `fill` hands the implementation the part's material
  (`Material.youngs_modulus`/`poissons_ratio`/`yield_strength`/`density`/`thermal_conductivity`/`viscosity`,
  `material.ANALYSIS_FROM_MATERIAL`, which maps `thermal_conductivity` onto the `conductivity` every thermal
  implementation in the index takes) for every parameter of that name it takes and nothing above its own layer
  states (`Shape._analysis_stated`), and scales stiffness, strength, density and conductivity by the fraction.
  `speaks_to` keeps the two kinds of substance apart: a fluid (`Material.is_fluid`, it states a viscosity) fills
  only a `cfd` analysis (`FLUID_ANALYSES`), which meshes the part as the fluid in it, and a solid fills every
  other analysis and never a `cfd` one -- a duct's PLA is not the density of the air in it.

  `PRINT_DEFAULTS` (`MachineConfig.settings`) is for working something out; instructions and the cart carry only
  what the part states (`PartConfigManufacturing.print_data`, sent as the cart item's `manufacturing`).

  Material stays CMF: the manufacturing section takes none. A type-less printed part is lent its design's
  material by its factory (`_lend_cmf`); the manufacturer provider is sent the design's STEP, not the part's own
  geometry.

- **A tool is a part or an assembly with a `tool:` section** (`tool.py`, `partcad_utils/tool_kinds.py`; design record
  `docs/design/tools-and-shops.md`): what kind of tool it is, and which of its own interfaces that kind works with and is
  held by. `tool.of_shape` reads the section and `tool.interfaces_of` resolves its roles against the object once it is
  made. The tools a request is made with arrive with it (`tools`, the default of each type in the client's shop), are
  kept for the length of that request in `workshop.using_tools`, which the daemon sets beside `build_plan.use_choices` in
  `_in_workshop`, and are asked for by `workshop.default_tool(kind)`; nothing here reads a shop. A connection names what
  it is made with (`how: tool:`, `assembly_connect.ConnectHow.tools`), by type or by path, and `tool.wanted` is the one
  answer to which tool that is - the instructions draw it, and the `connect` check fails what is none. A tool is never
  part of the assembly: it is in no bill of materials, and one that cannot be found keeps nothing from being built.

- **A print is asked about as it is made on a printer that exists** (`printers.py`, `tool.Printer`; design record
  `docs/design/printer-tools.md`): a `3d-printer` tool states its nozzle, speeds, temperatures and volume or is refused --
  nothing usual stands in. `printers.choose_async` picks one from the Build vs Buy choice of the request: built is the
  shop's default, made to order is what the first manufacturer's `tools:` names, and bought by an SKU is none.
  **`printers.as_made_async` is the only way to a part as it is printed**, and whatever judges, routes or analyses a
  print starts with it: the answer is a *second* `Part`, made by the part's own factory from its declaration with the
  hidden `printedOn` key (a `printers.Spec`, which no YAML can write), kept in `part.printed` and registered in no
  project. The declared part keeps its hash, its file and its receipt, which must not depend on whose shop it is.
  `printers.merged` is where the two declarations meet, called where `fff:` is read, so everything downstream --
  `printability`, `print-time`, the deposit, `warpage`, `cae_material` -- reads the merged settings and needs to know of
  no printer. An assembly is a view of itself with its prints replaced. What the part is asked of other than as made
  (its hash, a BOM line, a drawing) takes the declared one.
  **`cam: <type>: proxy: <package>:<type>`** is a script that hands its requests on to another package's
  (`output.PROXY_KEY`, `Implementation.proxied`/`handed_on`): both run in the one process, through the `proxy(path,
  request)` `wrapper_export._proxy` gives the first (the second script and its package's directory travel on the command
  line, `--proxy`), so what the proxied one says of where it runs and of itself is the proxy's where it says nothing.
  Whatever is asked of an implementation and may be the proxied one's belongs in `Implementation`, not in a caller.

  A route implementation is handed the printer as `request["printer"]` (`printers.request_data`: its name, volume,
  origin, retraction, and its `start` and `end` split into text and placeholders by `tool.pieces`, so that no two
  implementations read a brace differently) and says it wrote for it with `stats["printer"]`; one that does not is
  warned about. The program goes to a service only where its provider's `takes:` is `program`, and it is then
  `printers.program_async`'s, the bytes the analysis read, never written again.

- **Build vs Buy decides the build plan, and the plan decides the instruction book** (`build_plan.py`): the
  tree of an object's line items says what each can be (bought, built, both, neither); `effective_choice` is
  the user's choice where both are possible and "buy" until they make one, the same default `procurement`
  takes. `plan()` turns the tree and the choices into the order things are done in -- each assembly's links in
  file order, with whatever a link needs made placed just before it, and a thing used in several places made
  once, in the lowest-level assembly holding all of them. `assembly_guide.build_guide_async` writes its pages in
  exactly that order and returns which page is which item's; the IDE's Build tab lists the same plan, so the two
  cannot disagree. The IDE recounts the Build vs Buy rows itself (`ide/vscode/src/webview/bvb.ts`), so the
  effective-choice rule is written there too. The choices are kept by clients only (`partcad_utils/shops.py`).
  "Can be built" in that tree is what `pc qual test -f manufacturability` would accept without geometry or a
  supplier: instructions that are complete, a tolerance, a pinned file, an ASSY file for an assembly (the
  `problems` of a node, worded as the test words them; `test/manufacturability.tolerance_failure` is shared).
  `manufacturable: false` makes a node missing unless something manufacturable it is used in overrides it -
  the test's `force_manufacturing`, which `--ignore-manufacturability` turns on at the root. An ASSY assembly is buildable
  only if every step says what it joins and how it goes on (`Assembly.get_step_problems`, shared with the
  `manufacturability` test; `ConnectHow.motion_declared` reads the connection's `how`, the mating and the
  interfaces).

- **A sheet metal part names what is bent and how** (`part_config_manufacturing.py`,
  `qual/basic/manufacturability_sheet_metal.py`, `wrappers/dxf_metadata.py`): `sheet_metal` is the one manufacturing
  method that is not described by the part alone. The others say how a shape comes out of stock; this one says
  an existing flat piece went through a brake, so its `manufacturing:` section carries a `source:` (the part
  that is bent) and an `instructions:` (the sketch that says where the bends are), both required and both
  resolved as references against the part's own package. The outline, the holes and the cut-outs belong to the
  `source`, which is cut flat and so is usually an ordinary `subtractive` part -- they are deliberately
  **not** describable inside the sheet metal step, because the process that bends cannot make them. `source`
  is not held to that method, though: what the check asks of it is that it is *flat*, so a bought-in blank
  declaring no method, a `forming` one sheared to outline, and an `alias` or `enrich` of a part declared
  elsewhere are all blanks it takes.

  `ManufacturabilitySheetMetalTest` asks one question of each half: the blank is flat top and bottom (the
  horizontal plane through its extreme Z meets it in an area rather than at a point --
  `wrapper_manufacturability.flatness`, which sums the horizontal planar faces at each extreme rather than
  taking a boolean, since a tolerance deciding whether two planes are the same plane is the very thing being
  measured), and every bend line states a positive `angle` in degrees, a positive inner `radius`, and a
  `direction` of up or down. The blank and the drawing the instructions come from are in the part's hash, so an edit
  to either asks again.

  `examples/produce_part_sheet_metal` is the whole of it in one package, and is what the end-to-end
  `@pc-qual-test-sheet-metal` scenario in `features/qual_test.feature` runs against.

- **Who supplies how many of a line is one module** (`supply_split.py`), since a line can have more than one supplier.
  A store that answers `avail` with `pieces` (parts, not SKUs) is recorded with that count in
  `ProviderCartItem.stock_by_provider`, in the order the suppliers were asked; `split_lines_async()` turns it into the
  `{line: supplier}` that `prepare_supplier_carts()` takes, where a supplier is a name or a list of `(name, count)`.
  Read one with `supply_split.shares_of()`, never as a string. `find_suppliers()` goes on naming only those that have
  **all** of a line, which is what "can this be bought at all" is asked by; `supply_quote` offers the split beside
  them. Both ask `allot_async()` who supplies a line besides what the lines before it have `taken`, and `take()` adds
  what is settled on to that, so a supplier's stock is counted once however it is quoted. A test's provider that has
  `is_part_available` and no `stock_of_async` is asked the former.

- **A supplier is asked once for everything it supplies.** `prepare_supplier_carts()` always did it for
  `pc supply quote`; `supply_quote.quote_async()`, which has to say a price *per line*, does it with the `prices` of the
  answer (`_ask_together`), and shares out what is left of the total in proportion. A provider that answers none is
  remembered (`Provider.prices_each`) and asked line by line. So are a set's items, a line that repeats a SKU, and what is
  beyond the supplier's stock: no price in a joint quote is theirs alone. A share holds only while every line of the joint
  quote is bought there: `totals()` charges what is left of one that is not for all the postage and fees, and gives it none
  of the discount. That is an estimate, and its `estimated` names the supplier: only a quote for what is left
  (`pc supply quote --provider`) says the price. `total_in()`, which a `price:` requirement is held to, adds up the same. What `--cheapest` and a split compare is
  different carts, and stays one question each.
- **A supplier is never waited for here**, because a script is stopped after three minutes and a context serves one request
  at a time. A script answers at once with a status (`completed`, `pending`, `connecting`, `failed`) and the `state` it
  goes on from; the words both ends use for that are `partcad_utils.ask_again`. `quote_requests.Quotes` is handed through
  as `asking`: it is given what the client keeps (`quotes`, `{request id: record}`), asks a supplier only for what is not
  in there, not before it said to come back, and `rest()` is what the daemon answers beside the prices: `records`, what
  there is to keep of every request, with `retryAfter`, `message` and `progress`. Tell whether anything new came by
  `progress`, since a `state` can have times in it.
- **Nothing of a quote is kept here.** It is the client's, in its shop (`partcad_utils.quotes`, and its twin in the
  extension). A caller that sends no `quotes`, not even `{}`, keeps none, and is waited for on its behalf for as long as a
  script may run (`quote_requests.WAITS`): a `price:` requirement and the prices on a render.
- **A name in a `parameters:` is read against the package that declares it.** A prepared enrich has its source's
  parameters in its own configuration (`enrich.adopt_source_config`), so `Shape.parameters_adopted` says whose they are;
  without it the source's `:black` became the enrich's `:black` once somebody had looked at the part.
- **A request's id is what it is of and where it goes** (`request_id`): the provider and its parameters, the contents of
  the cart and the address. Whatever is a secret is left out, since an id is shown, and so is when a STEP file was written,
  which is in its header and would make every export another request.
- **What a part is of is matched by the declaration a name stands for**, not by how the name is written:
  `cmf.in_full()` makes what the part states mean the same in the provider's package, and `cmf.listed()` finds it among
  what the provider lists. The cart then names it as the provider does, so a script looks it up in its own table. Why a
  manufacturer does not make a part is `why_not_async()`, kept in `ProviderCartItem.refusal_by_provider`, and is said where
  nobody else is left.
