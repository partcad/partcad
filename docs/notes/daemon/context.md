# What the daemon owns

A note of [src/partcad_service_json_rpc/AGENTS.md](../../../src/partcad_service_json_rpc/AGENTS.md).

The daemon owns two things its clients do not, and both decide what belongs on which side of the wire:

1. **A warm PartCAD context** — the loaded package graph, so a client does not pay `import partcad` (~1.6s) and
   a package reload per command. It also means the daemon's copy of a package is the *authoritative* one: a
   package-mutating command (`add`, `import`) must be a daemon client and evict the context it changed
   (`_invalidate_context`). `pc update` drops every context of its workspace (`Session.drop_contexts_beside`; there
   is one for each directory a command was run in, and the editor's): a branch followed with no pin, or past it by
   `develIndex`, moves with no file changing, which is all the others would notice. A file edited by hand is caught on the way in instead: `_ctx`, which every operation on
   a context goes through, calls `Context.reload_changed_packages()` for the packages the request is about
   (`_config_check_targets`) and everything they declare as dependencies, transitively. A package is reloaded with
   the packages underneath it -- not the whole context -- when its `partcad.yaml` changed, or when an object it has
   already made something of is stale (`partcad.stale_objects`): a file its key was worked out from changed, or an
   object it was made out of is stale or belongs to a package reloaded since -- so an assembly is reloaded with an
   edited part it places, in whichever package that is. An object is worked out once, its key from its files as they
   were and its geometry from that key, so without this a warm context answered with the part as it was before the
   edit, and `pc export` exited 0 having written it (#1019). Every one of those files is compared the same way,
   `cache_hash.file_fingerprint`: up to twice `fileFingerprintSampleSize` (64 KiB, so 128 KiB), by all of its
   content, so that an edit of the same size inside one tick of the file system's clock is seen and a file saved
   unchanged is not a change; above it, by its status and its first and last `fileFingerprintSampleSize` bytes,
   which misses only an edit of the same length confined to the middle inside one tick. That size is the
   process's, read once from its own configuration; and every fingerprint carries the size it was taken with and is
   compared with one taken the same way (`fingerprint_changed`), so moving the setting reloads nothing by itself.
   The packages the request is about are compared on every request, so that an edit saved a moment before is what
   the next command sees; their dependencies, and with `-r` everything underneath them, at most once per
   `CONFIG_CHECK_INTERVAL` (15 s), so that a burst of commands over a large tree does not read the same files again
   and again -- except what an object checked was made out of, which is followed whatever package it is in. A
   package reached without being declared is not checked by its configuration; that is accepted.
   A **failed** load is not kept either, for a reason of its own: the errors saying why are logged while the
   context is being built, so a cached one would be a single command reporting "configuration file is not
   found" and exiting non-zero followed by any number of commands answering with nothing and exiting zero --
   one request that "fails" once and "works" from then on, and two spellings of it (`...` and `./...`) that
   look like one of them is broken when what differs is which was typed first. So `context.create` drops a
   context whose root package did not load and reads it again, which is also what makes a `partcad.yaml`
   written after that first command visible without stopping the daemon. It costs nothing, because a root that
   did not load imported no dependencies. That covers the root and only the root: an error logged while some
   *other* package of the graph loaded (an unreachable dependency, an object a plugin could not enumerate) is
   still reported once, by whichever command paid for the load, so the same command still exits non-zero then
   zero. Remembering those with the packages they belong to, and re-reporting them for every answer that
   includes one, is the rest of this problem and is not done yet.
   The context is warm across connections, which is why `activate` **reloads** `partcad` rather than importing
   it: `Session.load_partcad` drops `partcad` and `partcad.*` from `sys.modules` (along with `partcad_cli*` and
   `partcad_ide_client*`, but never this package, whose session is doing the dropping) and imports again,
   so one package load's global state does not leak into the next. That makes reload-safety a property
   `partcad` has to have, and one nothing else exercises — the *first* client of a daemon takes the import
   path and every later one takes the reload path. It broke exactly that way: `partcad/__init__.py` aliased
   the `partcad_utils` modules with `globals()[name] = module`, and since `partcad.globals` is a submodule that
   `from .globals import ...` binds onto the package, the reload re-ran that line against a namespace where
   `globals` was no longer the builtin. Every window after the first got `'module' object is not callable`.
   `tests/partcad_service_json_rpc/test_partcad_reload.py` holds the invariant now. Keep module-level code in
   `partcad/__init__.py` free of anything that a second execution against the first execution's namespace would
   read differently.

2. **The runtimes** — the sandboxed Python environments (`ctx.get_python_runtime()`) that every CAD wrapper runs
   in: `wrapper_import_assy` for STEP assemblies, the conversion wrappers behind `convert`/`--target-format`,
   the render/export wrappers. Those runtimes belong to the daemon's environment and **need not exist on the
   client side at all** — a thin client cannot do this work itself even in principle. Any command that drives a
   wrapper is therefore a daemon command. On Linux the daemon also keeps, per environment, the interpreter its
   wrappers are forked from (`partcad.sandbox_zygote`), which is warm across commands the way the context is and
   goes with the daemon.

A command stays in the client only when its inputs and outputs are the *client's own* state, which cannot cross
the wire: `init` (bootstraps a workspace before any package exists), `config` (prints the client's resolved
`user_config`, including its `--threads-max`/`PC_*` overrides), `healthcheck` (diagnoses the client host),
`daemon start|stop`, `system status ...` and `system telemetry clear|info`. File paths are not a reason to
stay local: a client sends an absolute path, `Project._validate_path` rejects anything outside the package, and
`Project.rel_path` reports it back relative to the package that owns it — so the output does not depend on
anyone's working directory.

`system status`, `system status config` and `system status env` each have a daemon-side twin — `daemon.status`,
`daemon.status.config`, `daemon.status.env` — because the answers differ: the daemon's internal state
directory, the configuration it resolved from its *own* environment when something first started it, and that
environment itself, which is the one thing a client cannot reconstruct. None of them is the configuration a
caller's command runs under; that travels with every `context.create` and is rebuilt per request. All three
print through `partcad_utils.config_report`, which is also where the redaction lives — the daemon scrubs a
credential before logging it, so a value the client has no business holding never reaches the wire.

Building the context from the caller's configuration covers whatever the context reads. It does not cover what
the **process** owns, and **no request changes what the process is sized by**: several are served at once, and one
that sized the sandbox slots, a pool or a gate for itself would size it for the others. Those are the daemon's own
configuration's, once -- the sandbox process slots (`partcad.sandbox_lock`), the thread pools
(`partcad.sync_threads`), how many checks run at once (`concurrency.default_limit`), how much of a file a
fingerprint reads (`fileFingerprintSampleSize`). What a caller may still ask for is *less*: `context.create` and
`_ctx` hold the request to its own `threadsMax` (`sandbox_lock.limit`), which is a number of the daemon's slots and
is found through a context variable, so it binds that request's work on every thread and nobody else's. One that
asks for more gets what the daemon has.
