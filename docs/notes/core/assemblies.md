# Assemblies

ASSY files, links, connections, views, exploded views and rigid bodies. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **What an assembly places, without building it** (`Assembly.get_subassemblies_async`,
  `get_uncached_subassemblies_async`, `Shape.is_cached_async`, `Cache.contains_data_async`): the assemblies a
  declaration points at, read from the declaration -- an ASSY file's `assembly:` links, the object an alias or
  an enrich stands for -- and then filtered down to the ones that are not in memory and not in the cache. It
  answers "what would building this actually do?" without doing any of it, which is what lets the daemon split
  an assembly build into one request per assembly (see `src/partcad_service_json_rpc/AGENTS.md`).

  The cost is why it is usable at all: a declaration read, and a `stat()` (or a `HEAD`, on the object store
  tier) per entry. `contains_data_async` is an existence check rather than a read for exactly that reason --
  what it is asked about is a whole assembly, and pulling one back only to drop it is the expensive half of
  asking. A factory says what its format references by overriding `AssemblyFactory.subassemblies_async`; the
  default is none, which is the right answer for a format that holds geometry rather than references (STEP, a
  URDF, a mesh).

- **An ASSY file's root node is the assembly** (`./src/partcad/assembly_factory_assy.py`): what the file's
  top-level `links:` holds is held by the assembly directly. It used to be wrapped in a container node, which
  gave every assembly's tree two roots with one name between them — a level nobody declared, nobody can name in
  a `connect:`, and every reader of the tree had to know to ignore. A `links:` list *inside* the file is still a
  node of its own: it is addressable by `name` from a `map:`, and what it holds belongs to it. `location:` on
  the root is composed onto every item the file holds rather than onto the assembly's own placement, because
  that one is stamped on every payload that is materialized — including on a cache hit, where nothing has read
  the file at all.

- **A view of an assembly is an assembly** (`./src/partcad/assembly_filter.py`). Two things show part of one
  rather than the whole of it -- an instruction book's "the sub-assembly so far", and
  `pc render`/`pc export --filter` -- and both go through `derive()`: an `Assembly` whose children are handed
  over rather than read out of a declaration. Everything that works on an assembly then works on it, because it
  *is* one, and the items in it are the very items the source placed, in the very places it put them. A filter
  never re-resolves a `connect:`; what is kept stays where the assembly as a whole put it, which is the only
  reading of "part of this assembly" that is true of the thing on the bench. A derived assembly is never
  cacheable: its identity is "that assembly, minus these links", which no declaration states and no cache key
  covers, so an entry written under the source's name would be served the next time the *whole* object was
  asked for. A view keeps the source's name, placement and declaration (unless the caller replaces it), which
  is what makes a filtered render land in the file the unfiltered one would have and keeps the package's file
  types applying to it. What is *drawn* of a view is keyed all the same, on its source (`derived_from`) and
  what it is of it (see the artifact cache in [cache.md](./cache.md)), and it reads its source's object-type parameters, so a
  view of an exploded assembly is exploded.

- **An assembly is a tree, and its compound is a part** (`./src/partcad/assembly_compound.py`,
  `wrapper_transform.flatten`). The core never makes a `TopoDS_Compound` of an assembly: it builds, caches and
  hands on the tree (`Assembly._get_shape_real`), and the flat compound exists only inside the sandbox of
  whatever decodes that tree (`ocp_serialize.decode_tree`, which every export and render implementation goes
  through in `wrapper_export`) -- made again on every such call, for well under a tenth of what decoding the
  leaves costs, and never cached, because nothing outside that call reads it. Do not add a core-side compound
  "for speed": every reader that matters reads the tree (the IDE a link at a time, a filter, STEP's products,
  glTF's nodes, URDF's links), and the ones that need geometry are already handed it in the sandbox. Where
  the compound is wanted *as an object* -- a `compound` part, `pc export --compound`, `pc import assembly
  --compound`, `pc adhoc convert part --compound`, a file type that declares `compound: true`
  (`output.COMPOUND_KEY`, reserved like `filter:`) -- it is a part, `CompoundView`, made in one sandbox by
  `flatten`, which places every leaf and puts each one's CMF onto its own faces in the compound (through
  `cmf_export.paired`, the walk the 3MF exporter colours an assembly with). It is keyed on the object's key
  and `transform.py`'s version, so it is cached like any part; and it is never closed into solids
  (`shape.COMPOSED_TYPES`), because every item in it was finished as a part of its own already. The
  `compound` part type used to return the assembly's *tree* under the part's name -- not a part to anything
  that asked -- and `transform.py` in its key is what keeps an entry cached in that form from being served.

- **An exploded view is an object-type parameter of `assy`** (`./src/partcad/assembly_explode.py`,
  `Assembly.exploded`, `AssemblyFactoryAssy.ACCEPTED_OBJECT_TYPE_PARAMETERS`): `exploded: true` draws the
  assembly with every item backed out of what it is connected to. Being a parameter is the point: an
  assembly that declares it, a reference `logo;exploded=true`, or an alias `with: {exploded: true}` is an
  object with a cache key of its own, so its geometry, its renders and its exports are cached like any other
  object's, and one that never mentions it keeps its key (the default is applied when read, never written).
  Assemblies police their object-type parameters the way parts and sketches do
  (`AssemblyFactory.POLICED_OBJECT_TYPE_PARAMETERS`): only `assy` can say what is joined to what, so any other
  type declaring it is refused; an alias and an enrich pass it on to their source.

  **An exploded assembly is never manufacturable**, whatever it or its package marks: it is a picture with
  every item where nothing holds it. `AssemblyFactory._create` drops `is_manufacturable` as the object is
  created, and `AssemblyFactoryAlias` does the same for an alias or an enrich that names the view
  (`assembly_explode.names_exploded_view`), since it is that view, cache key and all. Only on the object,
  **never in `config`**: the config is the declaration a parameterized instance is deep-copied from, so
  writing `manufacturable: false` there would leave `logo;exploded=false` unmanufacturable when `logo`
  defaults to exploded. `partcad_utils.lint_context` makes the same call for the editor, from what the file
  is rendered with, so an exploded declaration's ASSY file is not held to the rules for one that is made.

  Which way and how far an item backs out is **one rule shared with the instruction book**
  (`counterpart`, `separation_async`): the joint's direction or the line between the two centers, by the
  connection's `exploded:` or half of the larger item. The whole assembly adds that moves add up along the
  connections (`offsets_async`), so a bolt goes with the bracket it is in; an item joined to "everything so
  far" backs out of where that group was assembled. Measured once per assembly
  (`Assembly.exploded_offsets_async`, from where the assembly put everything) and read by **everything that
  places what is drawn**: the shape (`_get_shape_real`, a move in front of each child's node), the bounding
  box, the ports `--with-internals` walks (`shape_ports._collect`) and the nodes a `map:` names
  (`assembly_ports.node_index`) -- each composes it with `assembly_explode.moved`. So a port is drawn on its
  item where the item is drawn, and a `connect:` to an exploded assembly's mapped port meets the moved item.
  It is not applied at instantiation, which builds no geometry to measure. The 3D view's Explode slider is the one
  reader that asks for the offsets of an assembly *not* drawn exploded (`assembly_explode.view_async`, the
  daemon's `assembly.explode`), and moves the items itself. Only the assembly's own links move,
  by decision rather than omission: a sub-assembly, or a `links:` container embedded in the file, moves as one
  piece with everything inside it where it was -- it is put together before it is put in, and drawing it in
  pieces is exploding *it*.

  **The mask itself is not here.** What a filter is, how it is written, and what naming a link with and without
  children means is `partcad_utils.assy_filter`, which also filters an ASSY *document* -- because `pc filter`
  (`./src/partcad/actions/filter.py`) writes a filtered copy of the file as a new object of the package, and a
  filtered render and that filtered copy have to hold the same parts. A link is addressed by
  `Assembly.link_name`, which is the bullet below. A link whose name was its *position* has that position
  written into the copy as a `name:`: filtering moves links, so a position would rename it and anything that
  named it would point at nothing.

  **A filter is resolved per output file, not per shape** (`Shape._render_one_async`). `filter:` is a
  `render:`/`export:` file-type field, so one object can be rendered to a filtered PNG and a whole STEP;
  `--filter` is one run's answer and overrides it, the way `--view` overrides a configured viewport. The
  subject is built at most once per mask for the length of a `render_async` call (`Filter.key`), and the field
  is held out of the implementation's parameters (`output.SELECTION_KEYS`) because PartCAD acts on it itself --
  the script is handed the smaller shape rather than the whole one and a note about it. A generated document is
  filtered the same way but not by that path (`Project._document_view_async`): a markdown bill of materials is
  built from the assembly's tree rather than from its geometry.

- **Every link has a name, and `Assembly.link_name` is it.** Its own (`name:`, or the part or assembly it
  places, which is what the ASSY factory falls back to) or, for a child nothing named, its position in its
  parent -- `link#2`, from `partcad_utils.assy_filter.synthetic_link_name`, shared with the half of the filter
  that reads the *file*. Four things ask: a `connect:` resolving its target, a `map:` naming a node, a filter
  selecting what to keep, and the **label** an assembly stamps on a child's node.

  That last one is why it has to be total. A node of a shape tree carries two names and they answer different
  questions: `name` is the *object* (`<package>:<object>`, one name on a hundred nodes placing one bolt) and
  `label` is the *link* (what tells those hundred apart). A label is therefore never a fallback to the object's
  own name -- a child nothing named is labelled by its position -- and that is what makes it the name a request
  coming *back* can carry: the IDE's 2D and Draft panels compose a filter out of the labels they are showing,
  and the daemon resolves it with `link_name`. Before this an unnamed `links:` was labelled
  `<assembly>:links`, which two of them shared and nothing could address, so there was no name to send.

  Two things followed from making it total, and both are fixes rather than side effects. A deep port is now
  named by **every** level above it (`shape_ports.child_owner`), container levels included, so two ports in two
  unnamed containers are no longer one address -- and the path the panel shows is the string
  `pc render --port` takes. And a `map:` reaches through such a container by naming it (`link#2/loose`) where
  it used to reach straight through; a declaration that did is answered with the paths that do exist, so it
  says what to write instead.

- **A connection is kept as its steps, and a joint is those steps with one left free**
  (`./src/partcad/joint.py`, `./src/partcad/motion.py`, `AssemblyFactoryAssy.compose_connection`): `connect:`
  places a child at *target placement · target port · half turn · target offsets · source offsets · source
  port⁻¹*, and `joint.Composition` is that product as an ordered list of fixed and free steps. The factory
  takes `AssemblyChild.location` **from** `Composition.location()` rather than computing it beside it, and the
  arithmetic is the placement's own -- one grouping, left to right, the root `location:` outermost, a free
  step at zero skipped rather than multiplied by the identity, every offset through
  `interface.movement_offset` -- so the two are equal bit for bit. Keep it that way:
  `tests/partcad/unit/test_joint_examples.py` compares them with `==` over every ASSY object under
  `examples/`, because a joint that is the placement "to within rounding" is a second placement.

  Which steps are free is `motion:` (`dof:` names parameters; `type:` implies them), resolved by
  `joint.Resolution` from the connection, else the mating, else both interfaces combined -- where two
  freedoms on one axis merge into one, ranges and values summed, and only when nothing that moves lies between
  them in a way that would turn one off the other's axis. A freedom a `type` implies uses the parameter
  along its axis or synthesizes one (`turnZ`, `angle`), which `toParams` then addresses; that is how every
  `motion:` the URDF converter wrote before it wrote the explicit `dof:` form became a joint. `AssemblyChild.joint`
  is None for a rigid attachment -- there are no fixed joints -- and for anything in a **scene**
  (`SceneFactoryAssy.KEEPS_JOINTS`), whose placements are resolved identically; a rigid attachment in an
  assembly names its target instead (`AssemblyChild.attached`, `shape_envelope.KEY_ATTACHED`), which is what welds it
  to a target that moves. A reader of another format may fill `joint` in itself: the URDF reader states each link's
  joint in the envelope form and `AssemblyFactoryImported` builds it with `joint.Joint.from_envelope`, knowing no
  format. A joint rides to an
  exporter on its child's envelope node (`shape_envelope.KEY_JOINT`, stamped by `Assembly._place` because it
  belongs to the placement, not the object); `pc info -a` lists them, and what resolving them found wrong
  (`AssemblyChild.joint_problems`) fails `pc qual test`'s `connect` check rather than `pc lint`, because it is a
  finding about interfaces in other packages that a lint verdict, cached on one file, would serve stale.

- **What becomes a rigid body is one rule, read off the tree** (`./src/partcad/wrappers/kinematics.py`,
  docs/design/simulation.md section 7): every element of a scene is a body of its own, recursively, and everything
  inside an assembly is attached to it -- welded where nothing is free, jointed where a connection keeps a degree of
  freedom, and an assembly placed in a scene one tree whose root is free. The tree carries what the rule reads, as
  the joint does: `Assembly._place` stamps each placed node's `kind` (`shape_envelope.KEY_KIND`) and a scene
  element's `fixed: true` (`KEY_FIXED`, only where true), and `Assembly.get_cache_metadata` the root's kind. Only a
  scene places a scene (`scene:`) or fixes an element to the world (`fixed:`) -- `AssemblyFactoryAssy.IS_SCENE`
  decides, a `links:` container is built as the factory's own kind so a scene's grouping stays a scene, and the
  assembly flavor of the ASSY schema (`assy_lint.assembly_schema`) forbids both the way the scene flavor forbids
  `how`. `kinematics` is pure Python beside `mass_properties`, imported by the engine plugins' exporters and the
  URDF exporter (`builtin/export/export_urdf.py`, a link per body and a joint per pair) from the sandbox path; it
  turns the shape tree every implementation is handed (`shape_tree`) into `bodies()` (parts, frames, parents, joints re-expressed for the
  body pair, combined physics) and classifies a joint's free steps (`classify()`) as one native type per physical
  joint, or `composite` (docs/design/simulation.md, section 8.13). It also re-expresses a joint for an engine whose
  zero has to be PartCAD's start (`rezeroed()`), and maps what an engine reads back into PartCAD's names and units
  (`joint_map()`, which travels in the names sidecar, and `reading()`). Do not give an exporter a copy of
  the rule, and do not make the core depend on an exporter reading it: three exporters deciding for themselves which
  parts are one body is three answers to what falls apart. A scene is also a simulation subject
  (`simulation.SUBJECT_KINDS`), placed in its world by a `scene:` link.
