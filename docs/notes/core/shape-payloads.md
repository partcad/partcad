# How a shape travels

The envelope a shape crosses a process or a cache in, as BREP or as glTF, and how it is tessellated. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **One shape, one tree, two forms** (`./src/partcad/shape_envelope.py`,
  `./src/partcad/shape_gltf.py`): every shape is a tree of nodes, and
  `Shape.get_representation(ctx, form)` is the one way to ask for it. A part or a sketch is that tree one node
  deep; an assembly is a node per thing it holds, nested as deeply as it goes, which is the very hierarchy
  `Assembly._get_shape_real()` instantiates; an interface is a node per port, with what it inherits as
  sub-assemblies (`Interface.get_representation`). Every node carries its geometry, where it sits, and what it
  declares about connections — its ports, each naming the interface instance it belongs to, and those
  instances, each naming its ports (`shape_ports.connection_metadata`). The ports are partitioned between the
  interfaces and the ones that belong to none, so a reader lists each port once.

  **The form is a parameter, not a second hierarchy.** `FORM_BREP` is what the core composes and caches because
  it is exact; `FORM_GLTF` is that same tree tessellated, for a caller that has to draw it rather than compute
  with it — a browser has no CAD kernel. One sandbox converts every shape of the tree that is not cached yet
  (`shape_gltf.convert_async` → `wrappers/wrapper_gltf.py`), not one per node: starting an interpreter and
  importing OCP is seconds, and even a call forked from a zygote is tens of milliseconds, so an assembly of five
  hundred parts converted a node at a time would cost longer than building it. The sandbox is handed the distinct
  BREP payloads and nothing of the tree, and answers with the glTF of each by its digest; the core keeps the tree
  and swaps each node's `brep` for a `gltfRef` itself, which is what lets each shape's glTF be cached on its own
  (see the artifact cache in [cache.md](./cache.md)). Placements are
  never baked into the geometry in either form — a node's `location` places its geometry, its children *and*
  its ports, and whoever realizes or draws the tree composes them down it (`shape_envelope.placed()` is the one
  composition, shared by an assembly placing a child and an interface placing a sketch on a port).

  **How fine the tessellation is, is a budget in pixels rather than a distance in millimetres**
  (`shape_gltf.SCREEN_PIXELS`/`PIXEL_BUDGET`, applied by `shape_gltf.tolerance_for`). What decides whether a
  preview is smooth enough is how far a facet lands from the surface *on the screen*, so the linear deflection is
  the bounding box diagonal of the whole tree over a thousand pixels at half a pixel each. A part and an assembly
  then get the same answer to "smooth enough" and deflections three orders apart to reach it. Clamped at both
  ends; a caller that passes `tolerance` in mm overrides the lot, and a tree that records no size at all gets
  `NOMINAL_SIZE` rather than the floor — the floor is the finest setting there is and the least-known tree is the
  last one to spend it on. Then **rounded down onto the R10 series** (`TOLERANCE_SERIES`, `bucketed`: 0.1, 0.125,
  0.16, 0.2 ... mm), because each shape's tessellation is cached under the deflection it was made at: a tree
  that grows by a washer keeps its deflection, and every shape in it stays a hit. Down, so a preview is at most
  a step (about a fifth) finer than the budget and never coarser; written from its digits, so it is the same
  float -- and the same key -- on every machine.

  **There are two budgets, and the Digital Thread's "Extra details" box picks one** (`shape_gltf.DETAILS`:
  `low` is the half pixel and 0.4 rad above, what a preview always was; `high` an eighth of a pixel and 0.2
  rad). Which one, and whether the parts in a tree are drawn as their visuals, is `cam_view.representation`:
  the box ticked (the default for a part or a sketch) is the object as it is, finely; cleared (the default for an
  assembly, a scene, an interface) it is visuals at the preview's budget. A part made by following a route
  (`cam_view.MADE_METHODS`) is the exception: ticked, it is what its machine makes -- planar beads a finer budget
  makes no finer -- so it stays at `low`, and its hidden faces are left out (`shape_visible`, below). The level
  is part of every tessellation's key through the tolerances, so the two never answer for each other.

  **A print is drawn with only the faces something can see** (`shape_visible.visible_async` →
  `wrappers/wrapper_visible.py`, asked by `get_representation(hidden_stripped=True)` for such a part, and by the
  CAM tab). A deposit is tens of thousands of planar prisms, never fused; drawn whole, it is every layer lying on
  the next and all of the infill, which nothing can see. The wrapper cuts it by the section solid by solid (a
  box misses most of them, so only the ones it passes through go through a boolean), follows the empty space
  layer by layer on a grid, and keeps a face only where what lies in front of it is open space with a way in
  from outside -- the outside, a ring the cut opened, a layer with nothing over it. The wrapper's description
  says exactly what that approximation keeps and drops; a shape that is not a deposit is cut as
  `wrapper_section` cuts it.

  **Every section of an object's geometry is cut one way** (`section_cuts`, for `shape_section` and
  `shape_visible`); an analysis result is cut where its model is made or read -- the drawing process,
  `//builtin/render/result_prepare.py`, with `wrappers/cae_section.py` (`cae.client_model_async`, and
  `cae.prepare_result_async` with a `section` for `pc cae render --section`), which the daemon starts and never
  reads after (review N1): one at a time per part, under the shape's lock, and killed with its request as below.
  The box itself -- what a section is, and whether it
  leaves a thing whole, takes all of it or passes through it -- is one sandbox-side module,
  `wrappers/section_box.py`, which every cut wrapper and `cae_section` import, and every cut wrapper answers alike:
  `{success, exception, cut, errors}` (`section_box.serve`). Around the wrapper, `section_cuts.run_async` is the
  one runner: **one cut of a part at a time** (a part's cuts take turns, keyed on its `package:name`; the same
  question asked meanwhile is cut once), **remembered in memory and never on disk** (`CUTS_PER_PART` of each kind
  for each of the last `PARTS_KEPT` parts; a cut is cheap to make again and every slider release is a new one, so
  a disk cache of them only grows -- a cut tree's glTF is kept with the cut, `Cut.drawn`, and only the whole
  object's shapes go into the tessellation cache on disk), and **killed when its request is**: a cut registers
  with the request's `partcad_utils.interruption.Scope`, which the daemon interrupts on `$/cancelRequest` or when a
  newer request of the same client supersedes it (`partcad_service_json_rpc.core.lanes`); the task awaiting the
  sandbox is cancelled, `runtime` kills its process tree -- in the `docker` sandbox that tree is the `docker exec`
  client, so the interpreter it started is marked (`runtime_python_docker.RUN_MARK`) and killed over there too,
  before the part's next cut is let start; a stop not seen through within its bound (a daemon that does not
  answer) is a warning, since that next cut may run beside it, rather than a part never cut again -- and
  `Interrupted` -- a `BaseException`, so no `except Exception` on the way turns it into "drawn uncut" -- is what
  the request is answered with. What could not be
  cut is drawn whole and said so: `shape_gltf.convert_async` puts a sentence per node, or one for a cut that
  failed altogether, under `shape_envelope.KEY_UNCUT`, and `Shape.show_async` sends it to the viewer beside the
  tree (`partcad_ide_client.protocol.KEY_UNCUT`). So is a section that keeps nothing of the object
  (`shape_gltf.NOTHING_INSIDE`), as an analysis result's is: the sliders have gone past it, which is neither a
  failure nor an empty view.

  **That size is read, not measured** (`shape_gltf.size_of`). Every shape a wrapper returned carries the box it
  was measured in as it was built (`metadata.measurements.bbox`), so sizing a tree is arithmetic over numbers
  already in hand: no kernel, no sandbox pass, and the same box `Shape.get_bounding_box_async()` hands every
  other caller — because two ways of computing "how big is it" are two answers to it. The placements are composed
  down the tree, and a node's eight corners are placed and re-bounded rather than its two extremes moved, since a
  rotated box's extremes are not the extremes of the rotated box. Re-bounding over-states, never the reverse, so
  a tree of rotated parts is sized a little large and tessellated a little coarse: the safe direction. The
  sandbox is handed millimetres and refuses a request without them.

  Two things about it are counter-intuitive enough to be worth stating. **It has to be absolute**, and
  `build123d.export_gltf` is not: it reaches OCCT through `Shape.mesh()`, which passes `isRelative=True`, so the
  number means a fraction of *each edge* — which holds a 3 mm hole to the same fraction of 3 mm whether the
  assembly around it is 30 mm or 30 m, and is exactly the wrong scale for something looked at whole. So
  `wrapper_gltf._mesh` meshes absolutely first and `_export` tells the exporter to leave that mesh alone. And
  **the angular cap is where the cost actually is** (`DEFAULT_ANGULAR_TOLERANCE`, 0.4 rad): it is the one term
  that does not scale with the object, so it is what over-tessellates a large assembly — at 0.2 rad a 3 mm hole
  is drawn with 31 segments whether it covers two hundred pixels or two. Measured on the 8-part
  `AeroAssembly_connected`, holding the linear budget: 0.2 rad is 48304 triangles, 0.4 is 23480, 0.5 is 19752.
  `tests/partcad/unit/test_shape_gltf.py` tessellates a real cylinder to hold both facts, because nothing else
  would notice either of them breaking — the preview would simply be coarse, or enormous, at every setting.

  **One primitive per shape, not one per face** (`wrapper_gltf._write_merged`). A glTF loader makes a mesh per
  primitive and a mesh is a draw call, and OCCT writes a primitive per *face* unless asked otherwise — so a part
  of fifty faces is fifty draw calls and the eight-part `AeroAssembly_connected` was 507 of them. Asking is
  `RWGltf_CafWriter.SetMergeFaces`, and the merge is lossless: the triangles and their vertices are concatenated
  rather than welded, so the shading is identical and the payload is smaller (less JSON, fewer accessors). That
  took 507 draw calls to 8. It is also why the writer is driven here rather than through `build123d.export_gltf`,
  which builds one internally and exposes no way to set it — which costs a reach into build123d's private
  `_create_xde`, with `export_gltf` as the fallback (a preview slow to orbit beats no preview) and
  `tests/partcad/unit/test_shape_gltf.py` counting the primitives so that a release which moved it fails there
  rather than in someone's frame rate. The edges that bound no face stay a primitive of their own, because a
  line is a different draw mode from a triangle.

  **One entry per distinct geometry, however many nodes are made of it** (`shape_envelope.KEY_GEOMETRY`, with
  each node naming its entry in `KEY_GLTF_REF`). An assembly places the same bolt a hundred times; that bolt is
  tessellated once, sent once, and parsed and uploaded to the GPU once, with a hundred nodes naming it. What
  makes it possible is that a placement was never part of the geometry — which is the same property the whole
  two-form design rests on. The table is keyed by a digest of the exact BREP (`shape_envelope.payload_digest`,
  the same function as `ocp_serialize.payload_digest`), content and not identity, because a part read back from
  the cache beside one just built is the same shape in two objects; it is worked out once per payload *object*
  (`shape_envelope.Payloads`), since every node of a tree built in one process holds its part's bytes object. It is the arrangement `KEY_SKETCHES` already had, one level up, and sketches now name this
  table too.

  **A digest is of the uncompressed payload, never of the zstd frame carrying it** (`payload_digest`, both copies):
  the BREP and the CMF section after it when there is one, so one solid in two colours is two digests. Everything keyed
  by one is shared between machines -- each shape's tessellation, and every request a wrapper is keyed on by content
  (`cache_artifacts.request_key`, which names each payload by its digest rather than writing it out) -- and two
  compressors need not write the same frame for the same bytes: Python 3.14 compresses with the standard library's
  zstd, earlier ones with `backports.zstd`, and each may sit on another libzstd. Keyed on the frame, one geometry was
  a key per compressor. The core decompresses a chunk at a time into the digest, bounded as `brep_plain()` is, at
  about a millisecond per megabyte of BREP, once per payload object; the sandbox's copy decompresses whole. The two
  have to agree digit for digit, which `tests/partcad/unit/test_payload_digest.py` holds them to.

  **The BREP form gets the same sharing where it is decoded** (`ocp_serialize._shared_shape`, used by
  `decode_shape`, `decode_tree` and `decode`): every node of one decoding that carries the same payload gets the
  same `TShape`, each in a `TopoDS_Shape` handle of its own placed where its node says. That is OCCT's own
  instancing, and it is what makes a big drawing affordable: a triangulation is kept per `TShape`, so the LEGO
  castle (731 placements of 9 bricks) holds nine of them. Its `pc render` took 3.4 GB and
  104 s decoded a node at a time, and 1.4 GB and 57 s shared; the car, 6.0 GB and 141 s against 1.7 GB and
  57 s. The exact (`reproducible`) algorithm keeps its data per placement and barely moves (3.0 to 2.9 GB on
  `f1/tub`). Keyed by the payload's content, never by object identity. The rule it implies is part of the
  implementation contract: **an implementation must not modify a shape it is handed in place**, because a
  change to one placement of a part is now a change to all of them. Nothing built in does. Two outputs know
  sharing is there: the polygonal (`reproducible: false`) algorithm breaks ties between exactly coincident faces
  in the order it meets them, so a drawing of bricks standing on bricks can come out a few pixels different
  (39 of 218,112 for partcad-ldraw-examples' `castle-front.png`, none for the other 32 pictures there or for
  anything under `examples/`). `wrapper_interference.py` still decodes a node at a time, on purpose: it takes
  booleans between placements, and between two placements of one `TShape` that is a change of its own to make.

  **OCCT's mesher does not see that sharing, so nothing meshes a shape with it directly**
  (`src/partcad/wrappers/instances.py`). `BRepMesh_IncrementalMesh` over a compound meshes every placement again,
  into the face they share -- a thousand placements of a sphere take 15 s where one takes 0.07 s -- and
  `BRepBuilderAPI_Copy` of a compound makes a part of every placement. `instances.pieces` says what a shape is made
  of: each largest piece of it that holds no repeat, and every place each piece is in, in the order its faces are
  met. `instances.mesh` meshes each piece once, where it has no location, and is what the glTF, the polygonal
  drawing, STL and `utils_ocp.tessellate` mesh with; the shaded picture (`raster_scene.triangles`) copies, meshes
  and reads each piece once and moves its triangles to every place it is in. A shape in which nothing repeats is
  meshed whole, as before, so a picture of one part is the picture it was. A placement turned against its part is
  drawn with the part's own triangles turned: OCCT meshes a turned part a little differently, and before, every
  placement was meshed into the one face at once and the picture came from whichever finished last.
  `appearance` keeps that sharing too: the compounds a part whose faces are coloured one by one is split into are
  made once per payload and handed to every node carrying it.

  **The sketches the ports are drawn with come with the representation** (`./src/partcad/port_sketches.py`), on
  the root node, keyed by the reference the ports already name. A port is a coordinate frame and is drawn as a
  triad; most ports also name a `sketch:`, which is the shape the connection happens across, and a viewer draws
  that too. One entry per sketch however many ports point at it — a bolt pattern is four ports and one circle —
  and it is attached *after* `get_wrapped()` rather than recorded in a node, because what a node records about a
  port is the reference: reading a declaration is a lookup and building a sketch is not.

  **A BREP payload is OCCT's binary format, without its mesh** (`ocp_serialize.shape_to_brep`, `shape_from_brep`).
  Binary because every shape that crosses the wrapper pipe or lands in the cache is written and read at least once,
  and on the parts under `examples/` a `BinTools` payload is written and compressed four to eight times faster than a
  `BRepTools` one, read one and a half to five times faster, and is 5-28% smaller after zstd -- and is exact, where
  ASCII rounds every coordinate to fifteen digits on each hop. Exact is visible: the exact hidden-line projection is
  sensitive to the last digits along a tangent silhouette, so drawings of curved parts moved by a segment here and
  there when the payloads stopped being rounded. The format version is pinned (`BINARY_FORMAT_VERSION`, 4, which OCCT
  7.6 and later read) rather than left at OCCT's `CURRENT`, because a payload the core encodes in process, with
  whatever OCP its user installed, is read by the sandbox's, and one a plugin's container writes is read by PartCAD's
  own. Readers tell the formats apart by the header and read both: Chili3D's kernel has an ASCII writer only, a
  package's `.brep` file is ASCII, a `basic` sketch or part is ASCII because the core writes it without a kernel (see
  "A basic shape is written, not built" in [geometry.md](./geometry.md)), and an earlier release wrote ASCII (the shape cache's `VERSION` keeps
  the releases' entries apart). Without its mesh because a triangulation is not geometry, only what somebody meshed the faces to:
  everything that needs one -- a projection, an STL, a glTF, a CAE mesh -- meshes for itself at its own tolerance.
  Except a face with no surface, which *is* its triangles (an SDF part, an STL read as a mesh, an imported glTF): OCCT
  keeps those, and a shape holding one is written with all of its mesh so the edges bounding such a face keep theirs.

  **BREP payloads travel and are cached one copy per distinct payload** (`shape_envelope.KEY_BREPS`,
  `KEY_BREP_REF`, `Payloads`; the same two keys in `ocp_serialize`). Unlike `KEY_GEOMETRY` this is a property of the
  *serialized* document and of nothing in memory: in memory every node keeps its own `brep`, and the nodes that came
  out of one table entry hold the one bytes (or str) object. `dumps(share=True)` writes the table on the top level of
  the document, only when that makes it smaller; both ends' `loads()` and `ocp_serialize.deserialize_raw()` take it
  back out before anything walks the tree, so no reader of a tree meets either key. The table is the JSON form's, and
  is written only where the reader is known to understand it -- the answer of a Python wrapper that was asked in JSON
  (a container's), since the core reads both forms of every answer -- and never to a container or a JavaScript
  runtime, which parse their requests themselves. The LEGO castle's render request went from 33 MB to 8.7 MB with it.
  A frame (below) shares the same way without a table: a tree like the castle's, 731 placements of 9 parts and
  4.6 MB of distinct geometry, is a frame of 4.9 MB. In the shape cache an assembly's tree is a frame
  of its own (`cache_shape._TREE_MAGIC`): the tree as compressed JSON naming its payloads, then each distinct payload
  once as raw bytes, so the castle's tree, 33 MB of JSON before, fits the file tier. A tree an earlier release wrote as
  JSON is still read; an earlier release reading a frame counts it a miss and writes its own form. **Nothing but an
  assembly's tree is framed**, and that is about the earlier release rather than about sharing: a part's components
  (`cmps`) are an entry beside its geometry, and framed they would be that release's miss while the geometry beside
  them was its hit -- a part handed back with no components, which is worse than a miss of both. The one exception
  is components that are references into their compound (`KEY_CHILD`, above): their entry is a tree frame whose
  header says the payload is the one in the geometry entry written beside it (`"beside"`), so the cache holds the
  geometry once; read back, it needs that entry read with it and holding the payload it names, by digest, or it is
  a miss. Being a few hundred bytes whatever the geometry weighs, such an entry is offered to each tier at the size
  of the geometry it names (`ShapeCache._admission_sizes`), on a write and on a promotion alike, so a tier with a
  minimum entry size holds both or neither; copied from a farther tier without that geometry, it is copied nowhere.
  No earlier release can be the one reading it, and that is why the frame is allowed there: the build123d and
  cadquery wrappers raised their `CACHE_VERSION` when they started producing such components, a shape's key carries
  the versions of the wrappers that build it (`ShapeFactory.code_versions`), so an earlier release computes another
  key and misses the geometry and its components alike. A new kind of component entry gets the same treatment, or
  stays JSON.

  **A request is serialized when its process starts** (`runtime.stdin_bytes`): a runtime's `stdin` may be a
  callable, called at the spawn, inside the process slot. The render path passes one, so a drawing waiting for a slot
  holds its request as the tree it holds anyway rather than as a text of it as well -- four views of the LEGO car
  waiting their turn were 66 MB of text and 66 MB of bytes each. Every launch point resolves `stdin` through that one
  function; a new one has to as well.

  **The wrapper pipe is a frame, and a payload is never base64 on it** (`shape_envelope.serialize`,
  `ocp_serialize.frame`). A request to one of PartCAD's Python wrappers, and its answer, are the frame the daemon and
  its clients exchange (`partcad_utils.framing`): the document as a JSON body, then every BREP payload -- and every
  other bytes value, a glTF included -- raw behind it as an attachment the body names where it belongs, once per
  distinct payload (`Distinct`, on both sides; equal bytes in two objects are found by comparing payloads of one
  length, not by digesting all of them). It replaced one line of JSON with base64 payloads, which cost five copies
  of every payload in each direction: at 50 MB of BREP the core took 0.7 s to write a request and 0.6 s to read an
  answer, holding the GIL every other request of the daemon waits on, against 50 to 60 ms now, nearly all of it
  allocating the one copy that is left; a 5 MB part went from 64 and 50 ms to under 2. A sandbox cannot import
  `partcad_utils`, so `wrappers/partcad_framing.py` is a byte-for-byte copy of `framing.py`, which
  `tests/partcad/unit/test_wrapper_frames.py` holds to it: edit the one in `partcad_utils` and copy it over.

  Three rules keep every path working. **A wrapper answers in the form it was asked in** (`wrapper_common`): a
  container and a JavaScript runtime are sent JSON (`shape_envelope.dumps`), exactly as before, and a wrapper that
  container runs answers in JSON. **Standard output stays bytes when it holds a whole frame**
  (`process_output.answer`, at every launch point and in both of the container service's dialects -- the JSON one,
  `Runtime._rpc_result`, and frames, `RemotePythonRuntime._answer`, which the `remote` sandbox and the `docker` one in
  `upload` mode both answer through; in `mount` mode it is a launch point like any other) and is text otherwise, so a
  command that only prints is read as it always was; a new launch point has to read its output through it, and a new
  reader of an answer has to hand the whole of it to `shape_envelope.deserialize` rather than splitting it into lines.
  **An answer is found, not assumed**: `framing.find_message` skips whatever a wrapper wrote before it took its
  channel away, and a frame that did not arrive whole says so. A wrapper answer kept in the artifact cache is kept as
  the line of JSON that says the same (`cache_artifacts.store_response_async`), since an entry's result is JSON.

  **The connection layer is re-stamped rather than stored.** It rides in `get_cache_metadata()`, the layer
  `apply_metadata()` puts back around every payload as it is materialized, for the reason `properties:` does: a
  cache entry is keyed on geometry and shared by every object whose geometry is identical, and two parts cut
  from one solid need not have their ports in the same places. That is also why `get_wrapped()` resolves a
  `map:` (`shape_ports.prepare_async`) before it reads the cache — a no-op for everything that declares none.

  That covers the node a shape answers for. The nodes *inside* a cached assembly carry what was written when it
  was built, exactly as their names and labels already did, and a declaration cannot have changed under them:
  `ports:`, `implements:` and `map:` are all in the shape hash — `_NON_GEOMETRIC_CONFIG_KEYS` does not name
  them, and what it does not name is hashed. Editing an *interface definition* is the gap that leaves, and it
  is the one it already left for everything else derived from one.
