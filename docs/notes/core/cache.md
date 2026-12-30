# Hashes, keys and caches

What an object, a file and a produced artifact are keyed on, and where the results are kept. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **What a shape is keyed on is collected first, and its key is worked out of that once** (`cache_hash.CacheHash`).
  A shape is asked for its key on several threads at once -- by its own build, under its lock, and by everything
  made out of it, without -- so `get()` finishes the key on a copy of what was collected, under a lock of its own,
  and everybody is given that one. Inputs are added while the object is made, before its package has it
  (`Factory.register_built`), and by its preparation, which works on a **draft** (`CacheHash.draft()`): it has no key
  until the preparation is over, and is dropped if that fails, so that the next attempt does not add the same things
  twice. So a `prepare_async` hook adds to `shape.hash` as it always did, but must not remember, outside the shape's
  hash, that it has added something: the attempt that did may have been dropped (`Shape.prepare_async` puts back what
  the shape itself keeps). A **build adds nothing**, to the hash or to the `cache_dependencies` it reads its files
  from, because it can come before the key is asked for as well as after; one that learns what the shape is made of
  replaces the hash (`discovered_dependencies`). An input added once the key is out withdraws the key -- the shape is
  not cached, and has no hash to tell -- with the warning "Hash update after being used", and raises in `tests/partcad`
  (`RAISE_ON_LATE_INPUT`). To continue another shape's key, `continued()`; to ask for one in the middle of a
  preparation, `snapshot()`.

- **A key is read once its shape is prepared** (`Shape.prepare_async(wait=True)`): a preparation hashes in what
  a shape is made of -- the file a `fileFrom` or a plugin fetches, the keys of what an assembly links to -- and there
  is no key until it has. Every key reader (`get_cache_key_async()`, `get_wrapped()`, `Qualification.test_cached()`)
  waits for a preparation begun elsewhere, and two waits are refused rather than started, because they could
  never end: one that would close a cycle of preparations (each records what it waits for), and a thread that
  holds a shape's lock waiting for a preparation on another thread, which that lock may be what stops. A refused
  wait raises `PreparationInFlight`, and the caller goes on without the key, uncached; `_PREPARE_WAIT_MAX` bounds
  the rest. `get_wrapped()` prepares before it takes its lock for the same reason. A caller that only needs the
  preparation started passes nothing and returns at once, as before.

- **The cache's remote tiers do their I/O on one thread of their own** (`cache_io.py`,
  `cache_backend.RemoteCacheBackend`). The memcached and bucket clients belong to an event loop that lives as long as
  the process -- one client per server, shared by every context's tiers, closed at exit or by `partcad.fini()` --
  because every pool task is an `asyncio.run()` of its own and a client per loop was a connection (a TLS handshake,
  against S3) per read and per write of every shape. A remote write is **write-behind**: queued, sent from that loop,
  and visible to every read and existence check in this process until it lands; a full queue
  (`MAX_QUEUED_BYTES`/`MAX_QUEUED_ENTRIES`) makes the writer wait. The files tier is still written before a write
  returns, so another process on the machine sees an entry as soon as this one does. What a remote tier answered
  "not here" is remembered for `KNOWN_MISS_TTL` (60 s) and cleared by this process's own write of it; a lookup that
  failed says nothing and is not remembered (`CacheBackend._read_guarded` answers None for "could not find out").
  A hit in a farther tier is copied into the nearer ones that missed it, within each one's size window
  (`Cache._promote_async`), which judges it exactly as a write would (`Cache._admission_sizes`). So a test asserting on what a server holds flushes first (`cache_io.flush()`,
  `Cache.flush_async()`), and `tests/partcad/conftest.py` stops the thread after every test.

- **A tier keeps what took long enough to build to be worth fetching** (`Cache.write_data_async(build_seconds=)`,
  `CacheBackend.min_build_seconds`, `cacheFilesMinBuildTime` / `cacheRemoteMinBuildTime` / `cacheBucketMinBuildTime`,
  10, 50 and 50 ms). `Shape.get_wrapped` times a shape's build -- from the cache miss to the write, the validation,
  the move and the scale included -- and a tier whose threshold it did not reach is not offered the entry: a file read
  is milliseconds and a remote round trip tens of them, so an entry built faster costs about as much to fetch as to
  build, and in a shared tier it is an entry nobody gains by. It is kept in this process's memory instead. Except
  where memory will not hold it (`ShapeCache.write_async`: larger than `cacheMemoryMaxEntrySize`, or `cacheMem` off):
  a shape in neither is built on every ask, and an assembly a daemon names as "build this first"
  (`get_uncached_subassemblies_async`) would never come to count as built, so the whole write is then offered to every
  tier on size alone. Only shape writes say how long; an artifact's write (a render, a tessellation, a verdict) is
  offered on size alone, since what produced it was a sandbox.

- **An object has one hash, and it is `Shape.hash`** (`object_hash.py`, read with `Shape.get_hash_async()`): what its
  cache entries are kept under, what a qualification receipt records it at and what `pc ops hash` prints. A second
  one for some purpose of its own is a second answer to "is this the same object", so there is none to add. It covers
  the declaration less `_NON_GEOMETRIC_CONFIG_KEYS`; the files; the environment that builds it, *reconciled* -- the
  package's `pythonVersion:`/`pythonRequirements:`, the object's, its type's and the pinned stack, as
  `runtime_python.environment_requirements` puts them together, so the same requirement said in either place is one
  hash (`_ENVIRONMENT_CONFIG_KEYS` keeps the raw keys out of the declaration that is hashed); the code versions; the
  hash of everything it is made of; and `manufacturing:` (`key_on_manufacturing_async`, called as every shape is
  prepared), whose `source` and `instructions` are in it as **those objects' hashes and not their names**. So preparing
  a part loads and prepares its stock. An object that is not cached (`cache: false`) has a hash all the same, which is
  why `get_cache_key_async()` answers None for one and `get_hash_async()` does not. `hash_unknown` is the one case with
  none: an object made of another that is made of it, or one whose files only a build finds and which cannot be built
  (`build_to_hash`). (A part that names *itself* as what it is made from has one: it is made of nothing else, and
  `itself` says all of that.) It is machine-independent, and nothing about the machine, the checkout or the time may
  be added to it. An interface, software and an object that cannot be made are not shapes: `object_hash.of_async` answers for
  every kind.

- **A file is keyed on all of its content** (`cache_hash.file_digest`): the SHA-256 of it (a text file's with its line
  ends read as LF, so that a Windows checkout is the same file), never its path or its
  timestamps, so a shared tier is shared. The digest is remembered by the file's identity (`cache_hash.FileMemo`:
  device, inode, size, modification and change time) for the life of the process, and for a file of 1 MB or
  more under `<internalStateDir>/cache/digests/` too, so a daemon starting cold does not read a big STEP file
  again. A file changed in the last `RACY_NS` (3 s) is read every time. Every identity is taken from the open
  file (`os.fstat`), never from `os.stat(path)`: on Windows from Python 3.12 the two report different times as
  `st_ctime` (change vs creation), and mixing them made the memo miss every time on one runner and serve a file
  rewritten in place on another. Windows before 3.12 reports the creation time from both, so the change time is
  asked of Windows (`GetFileInformationByHandleEx`); where it cannot be had, nothing is remembered. A test that
  changes a file it has declared settled waits for the file system's clock to move first. `code_version`
  remembers a script's `CACHE_VERSION` by the same rule, and `source_key` goes by the same `RACY_NS`.

- **A file a part was read from that nothing declared is keyed on once a build has reported it**
  (`discovered_dependencies`). A part's key has to be known before it is built, and the layers an OpenUSD stage
  composes are not known until it is read. So a `partType` that says `reportsDependencies` has its script list the
  other files it read (`output["dependencies"]`); `PartFactoryWrapper` keeps that list in the shape cache under the
  part's *declared* key (`<key>.deps`, taken with `CacheHash.snapshot()` as the last step of `prepare_async`), and
  every later lookup reads it back and continues that key with the content of each file in it. The build that wrote
  the list re-keys the part at once, which is why `Shape._get_wrapped` writes under `self.hash` as it stands after
  the build rather than the hash it read under. A part whose type says nothing pays nothing: no list is read.

- **A key must not depend on what else happens to be loaded.** A connected assembly keys on the interfaces its
  links implement, and on the mates *among those interfaces* and what they are drop-ins for
  (`AssemblyFactoryAssy.interfaces_of`), each of them instantiated before any is read, since instantiating an
  interface is what registers the mates it declares. Each mate is held under the interface declaring it rather than
  merged by target: an interface and its ancestor can both mate with one target, and a connection may read either.
  Taken from every mate the context had registered, as it was, the key grew with whatever had been built first:
  the LEGO castle's round bricks have a Technic axle hole, the castle has no axle, the car has, and the castle
  keyed differently according to whether the car had been built before it.

- **What a solver, a route implementation, a simulator or an exporter produced is cached**
  (`./src/partcad/cache_artifacts.py`, `ctx.cache_artifacts`): the verdict cache above remembers one bit, and
  `pc cae`, `pc cam` and the IDE's tab want the file and what came with it, so `Shape._analysis_run_async()`,
  `Shape._route_run_async()`, `Shape._output_run_async()` (every `pc export`/`pc render` file, `convert()`,
  an instruction book's pictures) and `simulation.run_async()` all ask `cache_artifacts` before starting the
  implementation and store what came back after. The entry is the result plus the files the run wrote -- the
  model, the route program or the exported file by *role*, so it goes back wherever the next caller asks for it; a simulation's whole run directory, with the directory's path in the result replaced by a
  placeholder, so a hit read through a shared tier points at this machine's copy. One entry, so a hit is never
  a result whose model went missing.

  **An analysis leaves a record too** (`./src/partcad/records.py`): a directory under the internal state
  directory, one per object, analysis, scenario, implementation and package path (`records.analysis_directory`),
  emptied before each run and named to the implementation in the request (`records.KEY`). A run takes it with
  `records.own`: while another run of the scenario still has it -- in another process, or earlier in the same
  request, on other parameters or the same -- it is given one beside it instead, removed once read, because
  emptying a record somebody reads hands them this run's files as that one's. `records.hold` keeps a record from
  `pc system prune` alone, and is not enough for a run that empties one. **A simulation takes its run directory the
  same way**, and takes it late: `viewpoints_only`, the look at where a run is recorded from that a render begins
  with, has none, because one taken for a look would be kept from the run that follows it in the same request.
  Where the caller says where the files are to somebody who opens them afterwards -- `pc qual test --simulation`
  prints the paths of the pictures -- it holds with `records.holding(told=True)`, and a directory beside the usual
  one is then left until the next run, which removes the ones nobody holds. **A qualification
  plugin's check takes its directory that way too**, and holds it, told, past the end of the run: the geometry its
  findings are about (`highlights`) is read out of it once the plugin has answered, and a finding may name a report
  the plugin wrote there. Into the record the implementation keeps the
  solver's own files by type with the record writer (`wrappers/record.py`, `cae_support.Record`), which writes the
  manifest (`records.MANIFEST`). The model is copied into the record as `partcad-model<ext>`
  (`records.model_in`) and the record is stored **whole** (`directory=`), because `restore_async` refuses a role
  file outside the directory: a hit puts the record back and copies the model to where it is asked for. The
  request the key is worked out from is not touched -- the record's path goes into a copy -- since the key is
  computed lazily from it. An implementation from before records writes no manifest, and its record is the model
  alone. `keeps:` (`output.KEEPS_KEY`) is reserved and kept out of `keyed_config`: which types a script keeps is
  the declaration's to say, read without running (`records.kept_by`), and no part of what a run computes. A
  container sandbox mounts the record (`input_dirs`, `output_dirs`), and one that is sent files carries it
  behind `--request-paths` and gets it back through `request_paths.written`.

  **A run directory is the one the run opened, never its path again** (`records.Opened`): an analysis's
  record, a simulation's run directory and a qualification plugin's (`<state>/analyze`, `simulate`,
  `qual-runs`). A process an implementation leaves behind can swap the path for a link at any moment, so
  everything PartCAD does there after opening it goes through the held descriptor, each part below it with
  `dir_fd` and `O_NOFOLLOW`: emptying, a cache put back, reading, storing, the model put in (`records.put`),
  and what PartCAD writes in before the run - the scene a simulation is handed and a qualification's subject
  are exported into a directory of PartCAD's own first and copied in with `records.put_tree`, because an
  exporter, and an export put back from its own cache, write by path. What a sandbox that is sent files hands
  back is written through the descriptor too: `request_paths.written` passes the record as held
  (`records.held`, by path, for the task that opened it) and `container_files.write_back` writes through its
  `fd`. An implementation is not started on a path that no longer names the directory (`still_there`), and
  a run whose path was swapped is neither cached nor handed out. The review of the stage-3 fixes keeps the
  list of every such place; a new one goes through the descriptor or says why a path is safe there.

  **So is every directory PartCAD makes for code it runs to write into and then reads back**
  (`records.staging`, or `make_staging`/`remove_staging` around a `try`): the scene and the subject staged
  before they are copied into a run, a render's or an export's output that is handed to a client, a
  thumbnail, a conversion, a route, a remesh, a guide's pictures, an import's converted files. It lives in
  the shared temporary directory, which a container in `mount` mode has bound in, so a process left behind
  can rename it away and put a link to anywhere in its place between two steps. It is opened through no link
  the moment `mkdtemp` makes it (private, empty and ours, or refused), and then: read back with
  `records.open_written`/`read_written`, listed with `regular_files`, copied into a record with `put_tree`,
  moved out with `move_out`, written into by PartCAD itself with `create_in`, written back into by a sandbox
  that is sent files and by a cache entry put back through the descriptor (`records.holder`: a path below a
  directory held finds it), and removed by emptying it through the descriptor - the path itself only while
  it still names it. What was written through a swapped path is then simply not there, and a run that
  needed it fails saying the directory was replaced. Outside every directory held, `open_written` still
  refuses a link left where the file should be. A feed's spool is registered the same way
  (`records.register`).

  An export or a render writes into a directory it shares with every other object's output, so it cannot be
  taken whole: the implementation says what it wrote besides `path` -- `files` in its result
  (`output.FILES_KEY`), relative to that directory, `[]` for nothing -- and only those come back with the file.
  An implementation that does not say is **not cached**: a URDF put back without its meshes is worse than a
  run, and a simulation empties its run directory before exporting the scene into it, so an unlisted mesh
  would be gone. Every built-in implementation says, and a test reads them to hold them to it.
  `wrapper_export.py` passes `files` on even when it is empty, which is the difference between "nothing else"
  and silence. Nothing clears the path before the run -- a failed render leaves the last picture where it
  was -- so an answer is stored only when the file there afterwards is not the one that was there before
  (inode, size, mtime).

  **The file's name is not in the key.** Its companions are named after it (`logo.urdf` writes
  `logo_meshes/...`, `cube.gltf` writes `cube.bin`), so `cache_artifacts.files_layout()` keeps the longest
  prefix all of them share, cut between two words (`_boundary`: never `abc.jp` out of `abc.jpg`/`abc.jpeg`),
  and each file's suffix beyond it; `placed_files()` puts them back under the prefix of the next path asked
  for, which has to end in the same suffix, case aside. Three things dismiss a hit -- reported, then run --
  rather than write files nothing looks for: a path ending otherwise (`xyz.JPEG` for an entry stored as
  `abc.jpg` + `abc.colors.txt`); a rename of files that **name each other** (`linked`: some file holds
  another's stem-plus-first-component, `logo_meshes` or `cube.bin`, so the renamed URDF/glTF would point at
  nothing); and a move of files that hold their own directory's absolute path (`anchored`). Both are found by
  searching the files when they are stored, because an implementation cannot know what a cache does with its
  names. Every target is held to the directory of the asked-for path, at both ends: an entry is read from
  tiers others may write to. A filtered view adds `view` (its mask's key) to the question.

  An object without a cache key of its own can still key its artifacts: `Shape.get_artifact_key_async()` is
  the cache key, or -- for a shape built for one purpose -- what it was derived from (`derived_from`, set by
  `assembly_filter.derive()`) plus what it is of that (`artifact_identity`, set by whoever made it). The
  instruction book keys a step's two pictures (`assembly_guide._keyed`) as
  `guide-step-<n>-exploded;direction=...;distance=...;colors=...` and
  `guide-step-<n>-fastened;<each fastener's direction and distance>;colors=...`, against the assembly the steps
  are of (`GuideSection.content`), so drawing a book again draws nothing it drew before. Which items a picture
  holds follows from the assembly and the step; how far they are pulled is worked out by code and the colours
  are the module's, so those are in the identity. `artifacts_cacheable()` is the `cache: false` rule for the
  same shapes, and what the content-keyed wrappers below are gated on.

  PartCAD's own wrappers that are not an implementation of anybody's -- the IDE's tessellation
  (`shape_gltf.convert_async`), an instruction book's PDF (`document_pdf`), a measurement (`measure`) -- are
  keyed on **exactly the bytes they are handed** (`cache_artifacts.request_key`/`content_key`,
  `wrapper_hash`), because no object key covers what they get: port sketches are attached after the shape
  cache answers, and a book's pictures are in a fresh temporary directory every time (its key reads them by
  content, never by path). What they answer is stored as the wrapper's response line -- except the
  tessellation, which is stored **a shape at a time** (`wrapper_entries_hash`, `restore_entries_async`,
  `store_entries_async`): one key for the run minus its subject -- the wrapper, the environment, the
  tolerances -- and an entry under it per shape, named by the digest of that shape's BREP and holding its glTF
  payload exactly as the wrapper wrote it, behind a one-byte tag (text, bytes, or "nothing to draw"). Not
  packed and not compressed, because the payload is deflated already. So a hit is a digest per distinct payload
  (`shape_envelope.Payloads`, once per payload object) and one batched read, with nothing serialized; and an
  assembly shown after one part was edited sends that part, alone, to a sandbox. The tree is never in the key
  and never sent: the core puts the answer together itself (`shape_gltf._Shapes`). A shape that would not
  tessellate is not remembered and is tried again next time, alone; one with no face and no edge
  (`wrapper_gltf.NothingToDraw`) is, since that is a fact about its geometry. `cache: false` still
  holds: the caller passes whether the object may be cached. The test wrappers (interference, solidity,
  manufacturability) are deliberately not here -- they run only inside a `pc qual test` check, whose verdict is
  cached already -- and neither is a shape's build, which is the shape cache.

  The key (`question_hash`, built by `Shape._artifact_hash()` for the two output sections) is the subject's
  `get_cache_key_async()` plus what the run adds: the request minus the geometry payload (boundary, job,
  machine, resolved options, material facts), the implementation's name and
  `Implementation.environment_cache_key()`, the **content** of the implementation's script and of the
  wrapper that runs it, and `Implementation.source_cache_key()` -- every `.py` under the implementing
  package (its helpers: `mujoco_common.py` beside the MuJoCo plugin's scripts), plus the commit of a package
  imported as `type: git` -- and the same for PartCAD's `wrappers/` (`source_key.wrappers_key()`).
  `./src/partcad/source_key.py` says why those two and nothing more: a package is also where runs write
  their models and pictures, which a key over every file would be moved by; a revision alone misses a
  local edit. Each file is read once per process and re-read only when its size or modification time
  changes, or while it was written in the last three seconds (the "racily clean" case) -- the
  modification time decides whether to read, never what the key is. On top of all that, the **version**
  the script and the wrapper report (`code_version`), the same `CACHE_VERSION` a shape is keyed on.

  **Nothing in a key may describe the sandbox that runs it.** Every sandbox type -- conda, venv, none,
  docker, remote, and the ones after them -- is expected to be reproducible and equivalent, so an entry
  written under one has to be found under all of them and through a shared tier. Environments are therefore
  built from declarations alone: the interpreter asked for, `environment_requirements()` (the pinned stack,
  the package's and the object's own), and the image *declared* (`dockerImage`, `container:`). Never
  `runtime.image` -- PartCAD's own base image carries the release and the architecture in its tag, so keying
  on it moved every key on every release and split docker from conda -- and never the Node.js a `none`
  sandbox found on the host. The artifact key is worked out without asking for a runtime at all, and
  `tests/partcad/unit/test_cache_artifacts.py` makes asking for one fail. The machine has to come from the
  request because `manufacturing:` leaves most of it to the printer's or the router's defaults, which are in no
  shape's hash.
  For a simulation the subject is the *scene*, whose key covers the subject through its `subject` parameter
  and its links, plus the plugin, the declaration's `params`, how the scene is exported for it, and the
  scene's world as the facts it *resolved* to (a `medium:` is a reference into another package, whose
  density can change without the scene's key moving), and the pictures the run is asked for
  (`simulation.snapshot_request`: the scene's `render: png:` viewpoint and size) and the video
  (`simulation.video_request`: that viewpoint, 25 fps, and `simulation.videoResolution` -- `none` leaves it out
  of the request *and* of the key, so a machine recording no video asks what every run asked before videos),
  which are files in the run directory and so come back with a hit -- a scene looked at from somewhere else is
  another question, not last viewpoint's pictures. The
  `validation:` is deliberately not in it: it is re-evaluated on a hit, so editing it re-judges the run. A
  subject with no key (`cache: false`) is never cached, and only successes are stored, for the reason the
  verdict cache does not store an unrunnable analysis. The key is worked out without building the subject, so
  a simulation hit skips building the scene, exporting it and running the plugin alike.

  The `artifact` key is in `cache_backend.MAX_ONLY_KEYS`: a tier's maximum applies and its minimum does not,
  and `store_async` stops packing as soon as the compressed entry outgrows every tier. A simulation's run
  directory is emptied before each run, so nothing an earlier run left there is stored as this one's.
