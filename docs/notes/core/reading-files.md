# What is read out of a file

STEP, glTF, IFC and drawings: the parts, names, joints, colours and annotations a file states. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **glTF is read by PartCAD's own reader, not OCCT's** (`wrappers/gltf_document.py`), for the part type and the
  assembly type alike. OCCT 7.9's `RWGltf_CafReader`, as `cadquery-ocp-novtk` builds it, reads no Draco ("Draco
  library missing"), no quantized positions and no meshopt -- which is most of the glTF the web delivers -- and
  answered a Draco file with "holds no triangles". So the reader is plain Python and NumPy: Draco through DracoPy
  (for a part, installed into the sandbox only for a file whose `extensionsUsed` names it, see `part_factory_gltf`;
  the assembly type declares it in `pythonRequirements` and has it on every read, since it also brings NumPy), meshopt
  through `wrappers/meshopt_decode.py`, written from the two extensions' appendices because no Python decoder
  reaches every platform the sandbox runs on, and held to meshoptimizer's own encoder and decoder by
  `tests/partcad/unit/data/import_gltf/meshopt_vectors.json`. Triangles become bodies in `wrappers/mesh_brep.py`
  (weld, split by shared edges, orient, `BRepBuilderAPI_MakeShapeOnMesh`), some thirty times faster than
  build123d's `Mesher`, which the part used to go through via an STL. Only `wrapper_import_gltf.py` states a
  `CACHE_VERSION`: a change to what any of those three modules reads or builds is a change to it. The assembly
  reader (`builtin/import/import_gltf.py`) writes a `.glb` per distinct mesh and names it as a `gltf` part, so a
  part of a glTF assembly is read exactly as a glTF part is.

- **IFC is read with IfcOpenShell, in the sandbox, as a part type and as an assembly type that share one module**
  (`builtin/import/ifc_model.py`: which elements, their placements in millimetres, their ports, materials and
  property sets). The part type (`part_ifc.py`) builds an element's exact geometry as OCCT's own B-rep, and hands
  back beside the shape what the file says (`output["sections"]`) and the ports it defines (`output["ports"]`),
  which `wrapper_part_type` lays on the shape's metadata (`shape_envelope.METADATA_SECTIONS`, `METADATA_PORTS`).
  The assembly reader (`import_ifc.py`) writes an IFC file per element (`ifc_model.write_element`, at its own
  origin, ports and openings rehomed) and names it as an `ifc` part with its ports, and returns the file's port
  connections beside the tree. **A port the file defines is not a port the part has**: a part's ports are its
  declaration's. So `pc info` lists the file's others under `UndeclaredPorts` (`Shape.undeclared_file_ports`),
  `pc import part` declares them by asking the reader for a part (`partPorts` on its `import:` declaration,
  `actions.part.import_part.file_ports`), and `pc import assembly` connects the parts with `connectPorts:`
  (`actions.assembly.import_ports`), every port declared as the file states it and what two connected ports
  differ by written as the connection's `toParams` -- `turnZ` about their axis, which IFC does not make two
  connected ports agree about and `joint.FACING` does, and `moveZ` along it, a gap -- so that the part lands
  exactly where the file puts it; anything else falls back to `location:`, with a warning. `connectPorts:`
  takes `toParams`/`withParams` of the six predefined parameters for that (`joint.Side.by_ports`). An element
  made of layers (`IfcMaterialLayerSet`) names no material on its faces yet: partcad/partcad#1059.

- **A sketch says what its drawing said** (`Sketch.get_annotations`, `shape_envelope.METADATA_ANNOTATIONS`,
  `wrappers/dxf_metadata.py`): BREP has nowhere to put an angle written against a line, and a DXF says exactly
  that in XDATA. So the import reads it and it rides back on the **envelope**: one record per element -- its
  type, layer, handle, where it is, and the key/value pairs -- keyed to the same layer filters the import was
  given, so the annotations describe what is *in* the sketch. This is what makes sheet metal instructions *a
  sketch* rather than *a DXF file*: `dxf` is the only type that states anything today, and nothing downstream
  knows that.

  A drawing also says things about **itself** - which layers it has, what `$INSUNITS` says its numbers are
  in, which applications it declares - and that is read on the same trip and travels the same road, under
  `METADATA_SECTIONS` rather than `METADATA_ANNOTATIONS`. The two are separate sections because they are read
  differently and not because they arrive differently: a sketch *is* the layers its filters selected, and the
  interesting thing about the ones they did not select is that they exist. `pc info` is what prints it.

  Which annotated elements are worth **showing** is decided in `dxf_metadata`, not in the core, and lands in
  `sections` under a heading of its own. Picking them out means knowing that a record has a `metadata` key and
  that an empty one means un-annotated, which is DXF's vocabulary; the full list travels on untouched, because
  a check that every bend line states its angle has to see the lines that do not.

  **Which layers of a drawing a sketch reads is an object-type parameter**, not merely a field
  (`sketch_factory.py`, `sketch_factory_dxf.py`, `Project.declare_object_type_parameters`). `include` and
  `exclude` are contributed by the `dxf` type the way `material`/`color`/`tolerance` are contributed to a
  part, with the sketch's own registry of policed names; the top-level fields stay what they always were, as
  the default. What that buys is a reference setting them -- `bends;include=BEND_UP,BEND_DOWN` -- on a sketch
  that declares no `parameters:` at all, which is one drawing read as many ways as there are uses for it
  instead of one declaration per combination of layers. Two pieces make it work: `get_object` declares the
  accepted names on the object's behalf when a reference sets one (a name the type does **not** contribute is
  left alone, so a typo stays a typo; and nothing on an alias or an enrich, which hands the values on in `with`
  to the object it names, where they are declared in turn -- declared on the enrich, a `material` was ignored with
  it), and `parse_parameterized_name` treats a comma-separated fragment with
  no `=` as a continuation of the value before it, because a list value has commas in it and a comma is also
  what separates parameters.

- **A file says what it says, and the wrapper is what hears it** (`wrappers/step_metadata.py`,
  `shape_envelope.KEY_METADATA`): the STEP half of the same idea, on the same rails. A STEP file states a header, its products, its layers (`PRESENTATION_LAYER_ASSIGNMENT`) and
  *properties* - a `PROPERTY_DEFINITION` tied by a `PROPERTY_DEFINITION_REPRESENTATION` to a `REPRESENTATION`
  whose items are the key/value pairs - and that chain is how an `angle` written against a bend reaches
  PartCAD from a STEP file, exactly as XDATA is how it reaches PartCAD from a DXF. Both readers lower-case
  their keys and keep their values as the file states them, so what reads a pair does not have to know which
  format answered.

  It is read **in the wrapper**, which is the process the file is open in, and it is read as *text* - not for
  want of a kernel, but because XCAF gives names, layers and colours and has nowhere to put an arbitrary
  property, which is the half it exists for. OCCT has just parsed the same bytes in the same process, so a
  second pass over them is the cheap part. Only the exact entity `PROPERTY_DEFINITION_REPRESENTATION` is
  followed, never a subtype: `SHAPE_DEFINITION_REPRESENTATION` is one, every file holding a solid states one,
  and following it would report each solid as a property set holding nothing. Note the trap a test names: an
  argument list cannot be matched up to the next `;`, because every exporter writes `'2;1'` in the header.

  Nothing about any of this is in the core. The core carries the metadata opaquely from the envelope into its
  cache entry and merges it into `pc info` **as the wrapper named it**, so the sections stay the format's own
  vocabulary and the core never learns one.

- **The parts an object makes of its own file are listed with the declared ones** (`implicit_parts.py`,
  `Assembly.implicit_parts_async`, `AssemblyFactory.implicit_parts_async` and `implicit_parts_inputs_async`): a
  `type: step` assembly's components, and every `import:` type's elements (URDF links, glTF meshes, IFC elements, and
  whatever a package's own reader makes), are parts of the package named `<object>/<element>` that `partcad.yaml`
  does not declare. `Project.object_descriptions("part")` -- `pc list parts`, `pc list all`, the MCP `list` tool --
  `_load_package_contents` (the IDE's explorer, with no `item_path`) and `pc search` list them before anything has
  built the object. The factory answers from the very tree its build registers the parts from, walked in the same
  order (`_part_nodes`, `_part_config`), so a listing and a build cannot disagree about a name or a description; a
  new factory that makes parts answers the same two hooks, and an `import:` reader needs nothing at all. The answer
  is cached in `ctx.cache_artifacts`, keyed on the declaration, the files the object reads by content and the code
  reading them by content and `CACHE_VERSION`, and each factory reads a file at most once between a listing and a
  build in one process (`_read_once_async`, which a second caller waits on rather than running the reader again).
  `project.parts` is still what was declared or created: the IDE's on-save handler walks it on every save, and
  building every STEP assembly to answer that is not what saving a file should cost. Package-wide `pc render` and
  `pc export` render what `render:` declares, as before; an implicit part is rendered by naming it.

- **Every nested assembly of a `type: step` assembly is a part as well, and nothing lists it**
  (`AssemblyFactoryStep._register_sub_assemblies`, `assembly_compound.link_view`): `<assembly>/<its name>`, the
  compound of what it places, moved to its own origin by the `origin` the reader states on each sub-assembly node
  and declared with what the file says of the component (`_from_product`: bought as the whole SKU). It is
  registered once the whole tree is, so a part of the file keeps a name a sub-assembly also has, and it is made only
  when named. An IFC element of several bodies is the same: a part per body, and the element's own file as the
  whole (`import_ifc._body_parts` names it on the group node, `AssemblyFactoryImported.handle_node` registers it).
  There is no option for this, and none for splitting: a `step` or `ifc` assembly has one reading.

- **A STEP product says what its part is** (`wrappers/step_products.py`, `assembly_factory_step._from_product`,
  `AssemblyFactory.with_components`, `qual/basic/validation.py`): the PDM half of a STEP file -- a `PRODUCT`'s id
  (its part number), its formation's version and `make_or_buy`, its categories, the organizations assigned to it by
  role, its user-defined attributes, a `material property` density, and the CAx-IF geometric validation properties
  -- read as text in the import wrapper and handed on each node (`node["product"]`, by the occurrence the tagged read
  tells it), where it becomes the part's `stepProduct`, its `vendor`/`sku` (bought, from a supplier's role),
  `properties.physics.density` and `validation:`. `validation:` is checked by the `validation` qual test at the
  CAx-IF thresholds, and only reported where the file did not state the unit (`<key>UnitStated`): a misread unit
  is a power of a thousand. A file is read tagged only when a product says more than its name
  (`step_products.informative`), so FreeCAD's files read as they did. Units are the file's, as `step_kinematics`
  reads them; OCCT writes its own density as `g^3 cm^2`, so a density's powers are not trusted, only its units'
  sizes. User attributes go on the product definition *shape*, never the definition: OCCT takes every
  descriptive item on a definition's properties for its material's name. `components:` adds to what a part the
  file makes is declared as (never its `type`, `name` or `path`), in both factories; a part the package declares
  under that name is placed instead (`declared_part`), and nothing is built to resolve it. AP242 edition 2's
  mated occurrences become a connection (`{"target", "mating"}`) and `attached`, so connectivity sees what holds a
  part; assembly constraints are counted, not placed. A `type: step` mechanism is built in a named pose with
  `;pose=<name>` (`step_mechanism.pose`): each joint's free steps take the pose's values (mapped as `_joint`
  checks a file's one state: signs for a reversed pair, X/Z for a reversed universal one) and each link is placed
  at its parent's placement times `contact * motion * plug^-1`, walked from the ground.

- **A STEP file's mechanism comes in as joints** (`wrappers/step_kinematics.py`, `wrappers/wrapper_import_assy.py`,
  `actions/assembly/import_mechanism.py`): AP242's kinematics (ISO 10303-105) -- links, the pairs between them, their
  frames, ranges and state -- read as text in the import wrapper, for `step_metadata`'s reason and one more: OCP binds
  neither OCCT's `StepKinematics` package nor the transfer map, and returns copies of entities, so nothing on the OCCT
  side can say which XCAF label a `NEXT_ASSEMBLY_USAGE_OCCURRENCE` became. The wrapper therefore reads a copy of the
  file whose every NAUO *description* is rewritten to `PCOCC<record>:` plus the text OCCT would have named the label
  after (`tag_text`), and reads the record back off each label (`untag`). Do not "simplify" that into matching labels by
  name: names repeat. A link can be an occurrence at any depth, so with a mechanism the wrapper reads a component that
  places an assembly *as* that assembly (`descend`), its shapes moved into the file's coordinates, where a plain import
  splits it into solids.

  `import_mechanism.plan` then makes each link an assembly of its own and each pair a connection between two of them,
  with the pair's kind, axis and range as the connection's `motion:`, through a `pair-socket`/`pair-plug` interface
  pair at the pair's frames; the test that matters is that PartCAD's own connection solver puts every link back where
  the file draws it (`tests/partcad/unit/test_import_mechanism.py`). A pair's freedoms are read off its six flags,
  not its entity name, because Part 105 contradicts itself about the prismatic pair's axis. A screw drawn off its
  zero states its move beside its turn in `toParams`: PartCAD places a coupled step at the value it is given.

  Both ways of using the file share one layout, `step_mechanism.layout`: which parts each link holds, the joints as a
  tree from the ground, the freedoms of each in order with their ranges and the values the file draws them at, and
  the welds of links no pair reaches (a sub-assembly's own mechanism). The import writes it (`import_mechanism.plan`,
  a pair bounded freedom by freedom getting a plug of its own, `<file>/pairs/<pair>`); a `type: step` assembly builds
  it (`assembly_factory_step.handle_mechanism`, each joint `Joint.from_envelope(step_mechanism.envelope(joint))`), so
  the two export as one URDF -- `tests/partcad/unit/test_step_mechanism.py` holds every kind, either way round, to
  that, and to what `wrappers/kinematics.classify` makes of it for the MJCF and SDFormat exporters. A bounded
  non-commuting pair's freedoms are in Part 105's order (a ball's yaw, pitch, roll), reversed with the values negated
  when the pair is joined from its second link; a reversed universal pair keeps its order in a contact frame turned
  by `SWAP_Z_AND_X` instead.

- **An assembly file is not imported as a part unasked** (`./src/partcad/assembly_file.py`). `pc import part`
  of a file that holds an assembly -- a STEP product structure placing more than one component, a glTF scene
  placing more than one mesh, a URDF -- raises `AssemblyNotPart`, which the daemon answers as a usage error
  naming `--compound` and `pc import assembly`; `--compound` imports it as its compound. The rule reads the
  file itself, without a kernel, and stops at the second component; it is the import's alone -- `pc add part`
  declares a file where it lies whatever it holds, and the package's own `type: gltf` of a scene is a part
  by declaration. One product placing one component is a part (it is how PartCAD writes a part placed away
  from the origin), and several solids with no product structure are one multi-body part.
