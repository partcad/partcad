# The method surface

The methods that mirror a command, and those that mirror none. The ones behind the tabs of the IDE are in [digital-thread.md](./digital-thread.md). A note of [src/partcad_service_json_rpc/AGENTS.md](../../../src/partcad_service_json_rpc/AGENTS.md).

Method names mirror `partcad-cli` subcommands: `inspect.part|sketch|interface|assembly|scene|file`,
`export.part|assembly|scene`, `ai.regenerate|change`, `add.part|assembly|scene`, `package.load|path|refresh`, `init`,
`list.all`, `bom`, `assembly.guide`, `supply.find`, `supply.find.list` (`pc supply find --list`), `supply.quote.cart` (`pc supply quote`), `supply.quote.request` (`pc supply quote --request-id`), `supply.quote`,
`supply.inventory` (`pc supply open`),
`cae.analyze|defaults|list`, `cam.route`, `filter.object`,
`copy.object`, `test`, `info`, `activate`, and `rpc.discover`. `info.object` and `params.object` answer as data
too, when asked (`data`, `json`; [digital-thread.md](./digital-thread.md)). These mirror no subcommand:

* `ops.views`, `ops.rev.list|diff|status|stage|new`, `ops.deps.list|add|remove|update`, `ops.used_by` and
  `ops.impact` (`core/ops.py`) are every `pc ops` command and the Digital Thread's Operations tabs; which kinds of
  subject each applies to is `partcad_utils/ops_views.py`, and a method refuses a kind it does not apply to in words
  taken from there. A state is a revision, `STAGED` or `WORKTREE`, loaded into the session's context as
  `<package>@<commit>` or `<package>@STAGED` (see `partcad/package_versions.py`), where a revision **stays**: the
  context is warm, so a second comparison with the same revision costs nothing, and two revisions of one package sit
  side by side in it the way two packages do; `STAGED` is read again whenever the index moves. The work is
  `partcad/changes.py` (what changed between two states, object by object), `partcad/revisions.py`,
  `partcad/working_copy.py` (status, staging, new revisions), `partcad/usage.py` and `partcad/impact.py`. A
  comparison is made here, as rows of a side-by-side view, because the webview has no differ and should not ship
  one; each side is what `copy.object` would write (`partcad/serialize.py`), or for a package its `partcad.yaml` as
  Jinja2 rendered it when it was read (`ProjectLocal.rendered_config`), never a second rendering. `ops.used_by` and
  `ops.impact` look only at what the context has loaded -- nothing is loaded or built to answer them unless `load`
  asks for the workspace. `ops.rev.new` commits with the author the client sends (a daemon may be somebody
  else's), runs lint and the qualification tests of what is staged first, and refuses with `data.code` saying
  what the client can ask the user to agree to.
* `ops.hash` (`pc ops hash`) is of one object and no tab's, so it is not in `ops_views.py`: the one hash the object
  has, and that of each object it uses (`partcad/object_hash.py`) -- what its cache is kept under and its package's
  receipt records it at. Unlike the rest of `ops.*` it is of an *instance*, values and all, and it prepares the
  object, which may fetch a file it names or load the package its stock is in, and builds one only where nothing
  else says what files it is made of (`Shape.build_to_hash`).
* Every method that declares something -- `add.object`, `add.part|assembly|scene` (the editor extension's),
  `import.object` and `ops.deps.add` -- refuses a name the package declares already, of any kind
  (`Project.declared_conflict`, `Project.dependency_conflict`), as a usage error with `data.code: "exists"`, and
  replaces it only when the request says `replace: true` (`pc ... --replace`). A name another declaration's
  `aliases:` asks for is the exception: it is refused with no `data` at all, and `replace: true` is refused the
  same way, since replacing it would change that other object; so is a declaration whose key only a template in
  `partcad.yaml` spells (`Project.replacing`), which an edit by name would leave behind -- so a client asks about
  `exists` and nothing else (`partcad.exception.AlreadyDeclared.replaceable`). The refusal is the daemon's, not
  the CLI's, because the extension and an MCP agent's `execute` never pass through the CLI; the extension asks the
  user and sends the request again (`ide/vscode/src/common/declare.ts`). Each answers with the name it declared
  (`Project.object_name_for`): the path in the package without the type's extension, not the file's stem.
* `copy.object` is `pc copy`, a daemon method for the reason `filter.object` is one: it writes a declaration.
  It reloads the package it wrote into before answering, because a fingerprint may not show the write.
* `requirements.check` with `kind: package` is a package's own `requirements:`, the subset an object's has that a
  package can mean (`requirements.check_package_async`): features, and the yes-or-no ones said of every part
  the package declares. Which subset every kind may hold is one table, `requirements.REQUIRED_OF`
  ([digital-thread.md](./digital-thread.md)).
* `describe.object` and `describe.edit`: what an object is as its declaration says it, for the IDE's object
  header, and its `desc:` and `images:` written ([digital-thread.md](./digital-thread.md)). Registered in
  `rpc/methods.py`, `rpc/turns.py` (both wait for their context's turn) and `server_policy.py` (the read a
  viewer's, the write an editor's).

* `assembly.instantiate`, which a client calls on its own behalf as the second half of a two-phase assembly
  build (see [digital-thread.md](./digital-thread.md)).
* `daemon.debug`, which reports where the service runs from and whether a debugger is attached. The editor
  extension asks it once, when it is being debugged from a checkout, to decide whether to replace the daemon
  with one that attaches to the debugger (`debugger.py`, `PC_DEBUGPY`).
* `design.export` and `design.render`, which are `render.objects` with its `verb` set (`render.inline` when
  `inline` is), registered under the names of the vocabulary (section 9 of `docs/design/export-and-render.md`).
  `pc design export|render` send them, and ask `render.objects` instead of a daemon that answers `-32601`.
* `cae.export` and `qual.sim.export`, which are `pc cae export` and `pc qual sim export`: the files a run of an
  analysis or a simulation **kept**, of one type, read from its *record* (`partcad/records.py`) after running
  what is not cached -- the same `Shape.analyze_async()` and `Simulation.run_async()` `cae.analyze` and
  `qual.simulate` run, so an export of a run those made is read from the cache. Every file of the type comes
  back as an attachment with the name it is to be written under -- `<object>.<analysis>.<scenario>.<ext>` for one
  file, `<...>.<type>/<path>` for several or a directory -- and **no method takes or returns a daemon path**
  (specification 20). A type the implementation's `keeps:` does not declare is a usage error naming the ones it
  does, raised before anything runs (`records.kept_by`, `records.not_kept`); a declared type a run did not write
  is a warning, and a run that could not be made is said and named under `failed`, for the client to exit
  non-zero over. A simulation's `-I` is checked against the plugin's declaration first, too. An export judges
  nothing: `qual.sim.export` runs with `report=False`, so a validation that did not hold logs nothing at
  `ERROR` and records no receipt. A state (`-t yaml|json`, `at: before|after`) is serialized by
  `partcad_utils.simulation_state`, which the CLI's `--before`/`--after` write with too.
* `cae.render` and `qual.sim.render`, which are `pc cae render` and `pc qual sim render`: a picture or a video
  of what a run left, drawn by a file type of `analysis: render:` or `analysis: multibody: render:` (`partcad.record_render`,
  layered as a design's file types are, and run through the same `Shape._run_implementation_async` and wrapper),
  from the run's record - the model read through the descriptor the run opened, the pictures and the recording
  copied out of the run directory the same way - and never by running the producer again. The run is made as
  for an export (`_cae_runs`, `_simulate_async(report=False)`), or read from the cache; the render is cached on
  its own (`record_render.render_key`: the digest of its inputs, its type and its fields). The answer is an
  export's - `exports: [{stem, whole: false, files: [{name, content}]}]`, plus `extension` - so the client
  writes it as it writes an export, and no daemon path goes in or out. The legend of a result
  (`result_legend`) and the sheet of a run (`run_legend`) are composed here and drawn by the scripts; a
  recording's viewpoint is refused another (`--view`, a section, a look) before anything runs, naming it. What a
  render hands out is held to the request's `exportMaxSize` as an export's files are (`_export_budget`, one budget
  for everything a method hands out - `render.inline` and `qual.simulate`'s pictures too); a parameter of the wrong
  kind is refused as INVALID_PARAMS with a sentence (`_check_record_render_params`); and an option the type does
  not read is said once and not handed to it (`_say_unread` answers the options it does read).
  **The daemon reads no array of a result** a run handed over as values: `records.result_copy` copies it by
  descriptor into a staging directory and a drawing process reads it there (`cae.prepare_result_async`, running
  `//builtin/render/result_prepare.py`), for a picture's or an analysis's coloured model, a video's plan, a VTU
  (handed out from its file, never read in) or a check - under the bounds of `wrappers/draw_bound.py`, which the
  caller's `drawMax*` settings set. A test holds the daemon's peak to its idle size over crafted results
  (`tests/partcad_service_json_rpc/test_result_daemon_memory.py`); keep anything that reads a result's arrays out
  of this process. Whatever is raised drawing one scenario fails that scenario alone, named, and the others are drawn.
  `cae.render` asks the run for its record alone (`analyze_async(draw_model=False)`): the run's own model, coloured
  over the default field and range, is not drawn only to be passed over, so that one command draws once (review
  N13). A fresh run's result is still *read* (the `check` operation), so that one that cannot be is said and not
  cached, as `pc cae fea` says it; the model `pc cae fea` hands back is drawn from the cached result when it asks.
  What a drawing makes is held to its bounds as early as it is known: the triangles a result's header says it has
  before any array is read, and what the cut at the scale's stops makes at least (a piece of every triangle for
  each band it spans) and the model that writes at least, before anything is cut.
* `render.objects` with a `verb`, which is what `design.export` and `design.render` are
  (`docs/design/export-and-render.md`). `verb` is `export` or `render`. Which of the two a file type is, is each
  object's to say, by the layers its configuration is merged from (`output.type_section`, the one answer to which
  section a type is of): `Project.render_async(verb=..., tally=...)` writes a type for the objects it is of that verb
  for and passes over the rest, and a run naming no file type writes the declared types of its verb and, for
  `render`, the documents. Only a type no object can change -- a `<package>:<type>`, a built-in one, a document --
  is refused before anything is built (`_hold_to_verb`, over `output.fixed_section`); the rest is said once the run
  is over, from the `output.VerbTally` (`_say_tally`): a run nothing of was the verb's is refused naming the
  command that writes it, each package with objects passed over is said once, and an option a file type's
  `reads:` does not list is said, by the name it was typed as, reading `reads:` from the declaration that chose
  that object's script (`output.declared_reads`). Additive, like the rest of the protocol: a request without a
  verb -- `pc render`, `pc export`, an older client -- is answered as it always was, any type of either section
  and no warning, and a client that sends one to a daemon from before it is answered that way too. `as_export`
  (`_as_export`), which `pc export` sends, asks every object for its exports and nothing with the credit line --
  an `svg` or a `dxf` as `design.export` writes it, placed where the package's `export:` or `render:` puts it
  (decided by the owner on 2026-12-15); beside `verb: render` it is refused. `render.inline` takes it too, for
  the MCP `export` tool, which is `pc export` of one object. `export.part|assembly|scene`, the IDE
  Explorer's "Export", ask the same of `Shape.render`. `section`
  is the cut `render.inline` already takes, now taken here too (`pc design render --section`).
* `output.formats`: every file type the context can write for a subject - a design, an analysis's run, a
  simulation's run or a route - from declarations, building and running nothing: what "Save to ..." lists, with
  each type's name, what `-t` takes for it, its nickname, package, verb, extension and the option groups it reads
  (`docs/design/export-and-render.md`, section 9). It lists the built-in packages and those the context has
  loaded, and fetches none: by name what the subject's layers reach (the built-in package, the object's package,
  the object's own section), `//builtin/draft:<type>` for the drawing sheet, `<package>:<type>` for the rest. `render.formats` stays, answering for one package's `render:` section.
* `cam.route` with `inline`: each route written into a directory PartCAD holds and handed back as `files` (a name
  and its bytes) in place of `filepath`, which is what the MCP `design_cam` tool asks - no path of this machine
  goes out (specification 20).

Server-to-client
notifications carry the same semantics as the extension's legacy `?/partcad/*` events (`info`/`warn`/`error`, `items`,
`stats`, `terminal`, `execute`, and the `*Done`/lifecycle signals).

## A connection from another machine: its policy

A daemon trusts its client, who is its own user. The clients of a PartCAD
server (`--http`, `docs/design/server.md`) are other people on other machines. Their connection's policy
(`partcad_utils.server_policy.ServerPolicy`, which `Session.policy` answers for the request that is running) is the
difference, and None on every other connection:

- `context.create` builds from the server's **own** configuration with only what a client may set over it
  (`_caller_user_config`), where a daemon builds from its client's.
- Every path a method takes is held to the one workspace, in the registry (`rpc/methods._confined`), before the operation
  sees it. **A new method, or a new parameter naming a file, is declared in `partcad_utils/server_policy.py`**:
  `METHOD_ACCESS` says which role may call it (a viewer's writes nothing into the workspace, whatever it computes) and
  `CONFINED_PATHS` which of its parameters are paths. `tests/partcad_utils/test_server_policy.py` fails until both are,
  and so it does for a new user-configuration option nobody classified.
- An inline `cae.analyze` leaves no file beside the package, and an internal error carries no traceback.

A server shows nothing in the 3D view: a show goes to 127.0.0.1 of the machine PartCAD runs on, and its client is on
another (`operations._nowhere_to_show`, asked by every `inspect.*`). It says so in the request's log, and answers what the
request has besides the show.

## `package`, `object` and the `...` suffix

A `package` ending in `...` -- and an `object` whose package half ends in one, `...:bolt` or
`//pub/examples...:bolt` -- means that package **and every package below it**, which is what the `recursive`
parameter has always meant. It is read **here**, by `operations._request()`, and not by the CLI: the CLI is one
of three clients, and a syntax each of them parsed for itself is a syntax they would each get slightly wrong.
`partcad_utils.utils.split_recursive_object()` is the one implementation, in `partcad_utils` because the
answer must not depend on a CAD kernel being importable.

So an operation that takes a package reads it as `selected, object_name, recursive = _request(params)` rather
than off `params` directly, and `recursive` is true when *either* spelling asked for it. Two consequences worth
knowing:

* The suffix can say **where** the walk starts, which the flag cannot, and an object name carrying one wins
  over `package` -- the rule a fully qualified `//package:name` already follows.
* A walk over a *named* object asks every package of the subtree for its own object of that name and passes
  over the ones that declare none (`_targets()`, over `Project.declares_object()`, which reads the declaration
  and builds nothing). Only a walk that found it nowhere is a failure, reported once by `_nowhere()`. Without
  that filter a name like `bolt` fails in every package that has no bolt -- and a render of such a package
  raises `EmptyShapesError`, which used to end the whole run.

An operation whose answer is about **one** object -- `bom`, `assembly.guide`, `cae.analyze`, `supply.quote|prices`,
`inspect.object`, `convert.object` -- calls `_refuse_recursion()` and says so, rather than guessing between a
merged answer and a sequence of them. Adding recursion to one of those is a decision about what its result
becomes, not a parsing change.

## What a request's object is

A request names its object by name, and need not say what kind it is: a name is one object of its package
whatever its kind (see `partcad_utils/object_names.py`), so `operations._kind_of()` asks the package
(`Project.object_kind`), and `_kind_of_async()` from a coroutine. The kind flags (`sketch`, `interface`,
`assembly`, `scene`, `software`, read by `_object_kind()`) and the `kind` parameter of the methods the IDE calls
(`_said_kind()`) are still taken, at their word and without a lookup -- what they are for now is skipping it. A
name that is nothing at all becomes a part, so that the miss is reported by the part getter's "is not found",
as it always was; a method that does nothing with the kind it finds refuses it in its own words
(`_resolve_kind()`).

A walk over a named object (`_targets()`) asks each package what its own object of that name is, and returns
`(package, name, kind)`: the `bolt` of one package can be a part and the `bolt` of the next an assembly. A kind
said with a flag narrows the walk to objects of that kind instead.

`info.object` alone also reports on a colour, a material or a finish named where an object's name goes. Objects
are asked first, so a name an object has means what it meant; a name none has is every CMF declaration of the
package that has it (`_cmf_kinds()`, from `Project.declares_cmf`, building nothing), because the three kinds keep
namespaces of their own. The `color`, `material` and `finish` flags (`_info_kind()`) say which, and `_targets(...,
cmf=True)` does the same on a walk. A declaration is printed as an object is, `CONFIGURATION:` and `INFO:` lines,
from `partcad.cmf.declaration_info` -- an alias as itself, with the facts of what it resolves to.

## `params`: the values an object is asked for with

An object with particular parameter values *is* a name -- `bolt;length=10` -- and every method that takes an
object takes one. `params` is the same request one value at a time (`pc ... -p length=10`), and it arrives in
two shapes that mean the same thing: a list of `<name>=<value>` from `pc`, and a mapping from the editor, the
FreeCAD addon and an agent. `_assigned()` is the one reader of both, over
`partcad_utils.parameters.assignments` -- the CLI checks each value with that same function before sending --
and `_request()` and `_resolve_object()` write what it read into the object's name (`_assigned_name()`), so
every operation that reads its object through either takes parameters without a line of its own, and its log,
its files and its cache entries name the instance. A value given in `params` wins over one the name carries.

Two consequences worth knowing:

* Values with no object to give them to are a usage error, not something to drop. The exception is a request
  that names its object as `name` -- the editor's per-kind methods (`inspect.part`, `export.assembly`, ...),
  which hand `_assigned(params)` to the getter themselves and pass through `_request()` only to have their
  package found.
* Anything that asks what *kind* an object is must ask under the name it is **declared** as, which is the name
  without its values (`parse_parameterized_name`): nothing declares `bolt;length=10`. `bom` asked under the
  whole name, and took every part asked for with values for an assembly that is not found.
