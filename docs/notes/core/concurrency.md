# Threads, locks and actions

How PartCAD runs things at the same time without deadlocking, doing one thing twice or mixing up its log. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **Nested work on the thread pools** (`sync_threads`): an object built from another one -- an alias, an enrich,
  an extrusion of a sketch, a compound of an assembly -- asks for that one from the thread it is itself being
  built on, and a thread of a pool is a *slot*. **Work started on a slot runs on that slot**: `run_async` awaits
  the coroutine where it is, in the loop already running there, and `run`, `run_detached` and `complete` start a
  synchronous function at once on a thread that takes no slot. Only work asked for from outside the pools queues
  for a slot, which is what still spreads a recursive render over the whole pool. Taking a second slot from a
  slot is how `threadsMax: 2` stopped `pc render -r` for good -- and how pools of four and seven stopped with four
  and seven such objects at once. **A slot waiting for a shape's lock gives the slot back** while the holder is
  not itself working on a slot (`Shape.lock` is a `PoolAwareRLock`): the loop a command runs on holds an
  assembly's lock while the assembly's children are built, and a part's while `get_solidity_async` asks for the
  part inside it. `async with` on that lock polls instead of blocking the loop, as `sandbox_lock` does. A wait
  for another caller's preparation of a shape gives the slot back by the same rule (`sync_threads.waiting`),
  because a preparation can take such a lock. And a part or sketch a command asks for goes to the pool *before*
  its lock is taken (`Shape.get_wrapped`), so the thread holding it while it is built is the one building it, and
  objects built from it wait for that thread without giving their slots back -- except from inside a
  preparation, whose chain is a context variable a thread hop would leave behind. Together these make the pools deadlock-free at any size, which
  `tests/partcad/unit/test_sync_threads.py` and `test_nested_build.py` check with pools of one and two threads.
  So do not wait from a pool thread for a pool's queue (`executor.submit(...).result()` -- use
  `threadpool_manager.complete`), and do not take a shape's lock with a blocking `with` from a coroutine.

- **No two actions open under one name** (`pc_logging.Action(op, package, item, extra)`): the progress display
  tracks running actions by `op`, package and item alone (`logging_ansi_terminal.action_key`), so a second one
  opened while the first runs replaces it, and is timed wrong; when the display runs on the daemon for the IDE,
  that used to hang the daemon outright. Where two of one kind can run on one object at once, either they are
  different work, and the name says which (`extra`, as a
  repository plugin's queries carry their key, or as an instruction book's exploded views carry their
  section), or they are the same work done twice, and the second waits for the first under `Shape.locked()`
  and reads what it remembered (`get_bounding_box_async`, `get_solidity_async`). `tests/conftest.py` fails any
  test in which two open actions share a key, and says where each was opened.

- **Admission limits**: `threadsMax` also caps how many tests and how many linting checks run at once, and both
  go through `concurrency.ReentrantGate` rather than a bare `asyncio.Semaphore`. A check may run the other
  checks itself -- `ManufacturabilityTest` runs the whole suite over everything an assembly is procured from,
  from inside the call the gate has already admitted -- so nested work is charged to the permit its caller
  already holds. A
  semaphore counts it as a new arrival instead, and once as many callers as the limit are each waiting on a
  nested call, every permit is held by somebody waiting for one and the loop stops for good. That is what hung
  `pc qual test -r`, and with it the daemon serving it. The gate keeps one semaphore per event loop for the same
  reason `sandbox_lock.py` polls: these are taken from several loops at once, and the daemon runs one
  `asyncio.run()` per request, so a semaphore kept for the process belongs to whichever request created it.

- **Sandbox concurrency**: a wrapper runs in a sandbox *environment* -- the sandbox's own (the conda prefix, the
  venv, the image's interpreter), or a *layer* over it -- and `sandbox_lock.py` is what holds those apart. The
  sandbox's own environment holds build123d, the OCP build without VTK that build123d depends on, and what a
  wrapper reads its request with (`runtime_python.base_requirements`), and it is written only while it is
  provisioned. Whatever a run asks for beyond that goes into a layer: a v-env that sees the base through a `.pth`
  file, after its own packages, and is named after what it adds, so every run adding the same packages shares
  one. (A run that asks for other versions than the base holds gets a layer that does not see it at all: see
  "A version somebody asks for" in [sandbox.md](sandbox.md).) CadQuery runs in one, because its OCP build is the one *with* VTK and writes the same native module as the
  other; so does a PNG, for the rasterizer. Nothing may install into the base afterwards -- an install there
  rewrites packages under every wrapper reading it, which is the race layers exist to remove -- and one that
  does is logged as a warning naming the package. A requirement asked for without a session is one the caller
  expects the base to have. `EnvironmentLock` is a readers/writer lock keyed on the environment's path: running
  a wrapper reads it, installing into it or creating it writes, so any number of wrappers share an environment
  while an install has it to itself. Whether a layer still needs provisioning is read from its install guards,
  not from what the asking run has seen, so the first run of each of a hundred parts sharing a layer does not
  take it for writing and wait for the others. `process_slots` caps how many sandbox interpreters run at once, because a wrapper is a whole CAD
  process and it is the machine, not the thread pool, that decides how many fit; `threadsMax` sizes it. Both are
  polled rather than blocked on: they are taken from several event loops at once (a part is instantiated on a
  worker thread running a loop of its own), and a task that blocked its own loop waiting for a lock the task
  beside it is about to release would never see it released. The slots are the process's, sized once by its own
  configuration, and nothing a request says changes them: a daemon serves several at once. Work asked for with a
  *smaller* `threadsMax` is held to that many of them (`sandbox_lock.limit(config)`, for the context it is called in and
  everything started from it), which is how the `PC_THREADS_MAX` of a command reaches a warm daemon (see
  [What the daemon owns](../daemon/context.md)).

- **`threadsMax` is never below `THREADS_MAX_MINIMUM` (4)**, and the floor is applied where the value is read, in
  `partcad_utils.user_config`: the file, `PC_THREADS_MAX`, a client's configuration (`from_dict`), and an
  assignment (`--threads-max`) all go through the `threads_max` property, and what is unset is
  `default_threads_max()` (one per core, at least 4). The floor is for performance: it is the least number of
  sandbox processes PartCAD runs at once, and a recursive render spends most of its time waiting for those. It
  was introduced against the nested-pool deadlock ("Nested work on the thread pools", above), and only ever made that less likely; nesting cannot
  deadlock a pool of any size now, so a lower value would not stop anything -- it is raised all the same. Warnings
  about it go through
  `pc_logging.warning_once`, which says a message once per process and holds it until a handler can render it --
  both ends find these before their log is connected. A machine with fewer cores than the floor is *noted*
  (`pc_logging.info_once`), not warned of: nothing about a command changes it, and as a warning it reached the
  first command each new daemon served, failing every "warns of nothing" check on a three-core runner. `pc
  healthcheck`'s `CpuCores` is where it is a warning.

- **One shape, one lock** (`Shape.locked()`): a shape is held still both while it is instantiated and while
  any file derived from it is produced. They are one question because the output path is derived from the
  shape -- `<part>.<format>` beside the package -- so two concurrent runs over one shape resolve to one path
  and interleave there, one deleting a model between the moment its owner wrote it and the moment its owner
  read it back. It is re-entrant because the operations nest (`analyze_async` holds it across
  remove-run-verify and calls `get_wrapped` and `_run_implementation_async` inside that), which a bare
  `asyncio.Lock` cannot do without waiting on itself for good. The cost is that two different outputs of one
  shape no longer overlap; PartCAD's parallelism is across shapes.
