# Packages, configuration and dependencies

What a `partcad.yaml` declares and how it is read, checked and written, and how a dependency is fetched. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **A name is one object of its package, whatever its kind** (`partcad_utils/object_names.py`,
  `Project.object_kind`, `Project._refuse_duplicate_names`). Parts, interfaces, assemblies, sketches, scenes and
  software share one namespace per package -- materials, providers, repositories and part types keep their own,
  since nothing names one of those without saying what it is (`pc info` is the exception, and looks a colour,
  material or finish up only where no object has the name) -- and that is what lets a command take a bare name
  and find out what it is instead of being told with `-a`/`-s`/`-i`/`-S`/`-w`. `NAMED_OBJECT_KINDS` is both the
  set and the order a name is looked for in, the most frequent first.

  A package that breaks the rule keeps the name for the declaration of the kind earliest in that order -- the one
  a bare name finds -- and refuses every other one as it loads: dropped from what the package serves, and
  recorded through `record_broken_object` with the reason, so the log, `pc qual test` and the Explorer all say it --
  `pc qual test` on every run, failing the package (`Project._run_test_async`), since nothing was asked of what it
  refused. An alias (`aliases:`) is a name like a declaration, and is refused the same way. A plugin-backed package is
  checked again each time it lists a kind, which can take a name away from a kind listed earlier.
  `add_object_config` (every `pc add`, `pc import`, `pc filter`) refuses a taken name before writing it, and
  `assy_lint.check_unique_names` says the same where the refused one is written, in the words of
  `object_names.message` -- one rule, read by both ends, so the load, the editor and `pc lint` cannot disagree.

  `object_kind(name, kinds)` is two passes, and the second runs only when the first has no answer: first what is
  in memory, about every kind -- the declarations already read, the objects already made, the alias index, the
  parts an assembly produces (`_knows_object`) -- which for a package read from a `partcad.yaml` is the whole
  answer; then `declares_object`, kind by kind in order, which is where a plugin-backed package goes to its
  repository. A coroutine asks `object_kind_async`, which awaits those fetches rather than blocking its loop.

- **A part type and a sketch type are one mechanism** (`type_wrapper.TypeWrapperFactory`). `PartFactoryWrapper`
  (`partTypes:`) and `SketchFactoryWrapper` (`sketchTypes:`) mix in the same class for resolving the type
  (`:name`, `<package>:name`, a bare name `//builtin/import` declares), the file a type with an `extension` reads,
  the image and sandbox its script runs in, what the object is keyed on, and running the script; and the scripts of
  both run through one wrapper, `wrapper_part_type.py`, which shapes the answer by `request["kind"]` (a part is
  compounded and finished, a sketch is its faces, wires and edges with their components). A factory says only which
  section its types are in and what it makes of the answer, plus what is its own kind's (`requireSolid` is a
  part's). So a feature added to how a type's script runs -- a container, a new key -- is added in `type_wrapper`,
  once, and not to one kind of type.

- **Software is not a shape** (`software.py`, `software_factory*.py`): a package's `software:` section declares
  the files a product ships with -- firmware images, binaries -- and `Software` deliberately does not inherit
  `Shape`. There is no geometry, so nothing here renders, exports, tessellates or caches a shape; what it shares
  with the shape factories is the `path`/`fileFrom` plumbing, and it shares it by following the same shape of
  code rather than by inheriting a class built for shapes. Only one type exists, `raw`; the ones that follow it
  name a firmware flashing procedure for the same file, so they belong beside `SoftwareFactoryRaw` and never as
  a second way of pointing at a file.

  A part or an assembly lists what it ships with in its own `software:`, resolved **once**, by
  `ShapeFactory.__init__`, into `software_resolved` -- that is the only place that knows which package authored
  the declaration, and an alias or an enrich hands the configuration on to packages where a bare name would mean
  something else. Every assembly's bill of materials then lists that software with the commit its package was
  read at (`revision.py`), because a firmware image, unlike a bracket, is a different file once its package
  publishes again. `lint/software.py` is what keeps that answerable: a file the package does not carry has to
  declare a `fileHash`, and `ManufacturabilityTest.software_failure()` enforces the same rule where it bites
  -- a board nobody can flash is not a board anybody can make, so a part fails the manufacturing test when its
  software does not
  resolve, cannot be fetched, or does not match its `fileHash`.

  `pc add` writes a `fileHash` by itself where it can: given a URL rather than a path it fetches the file once
  (`actions/add.py`) and records the hash of what came back, so an object added that way is pinned from the
  moment it exists. That is also why `FileFactoryUrl` raises on a failed HTTP status -- without it a 404 page
  is written out as the file, and `pc add` would pin the hash of an error page.

  `fileHash` itself is **not** a software feature and does not live here: it sits beside `fileFrom`/`fileUrl`
  and pins the *bytes* of any file a package fetches rather than carries, so it belongs to `file_factory.py`,
  which refuses a download that does not hash to it (and deletes what it refused, or the next run would skip
  the download and reuse it). It is optional in the declaration and required for reproducibility:
  `unreproducible_reason()` is the one statement of that rule, and
  `ManufacturabilityTest.reproducibility_failure()` is what makes a fetched-but-unpinned object fail the
  manufacturing test -- manufacturing is repetition, and a file
  that may be a different file tomorrow cannot be made again. There are three ways out and any one will do: a
  `vendor` and an `sku` (ordering the same SKU again is what "the same again" means for a bought thing), a
  file the package carries, or a `fileHash`. Only parts and assemblies can take the first -- the schema gives
  `vendor`/`sku` to those two alone -- so a sketch and a piece of software fall through to the file, which is
  why the check reaches sketches at all even though nothing manufactures a drawing. `lint/software.py`
  answers the same rule earlier, on the declaration, and only for software. A file a repository plugin serves
  is exempt for now (`PACKAGE_FILE_SOURCES`): a `fileHash` given for one is verified, it is simply not
  required yet.

  Keep all of it clear of the hashes PartCAD computes for itself -- `CacheHash`, a git revision -- which
  identify something PartCAD built or fetched, where this states in advance which bytes were asked for.

  That test reads more than the shape's hash covers, which is what `Qualification.cache_key_suffix()` exists for: a
  corrected `fileHash` has to move the cache key, or `pc qual test` answers the new declaration with the old one's
  failure.

- **A package at a revision is a package of its own** (`package_versions.py`, `Context.get_versioned_project`).
  `[<path>/]<name>@<revision>` -- a commit id, a tag, a branch -- is loaded once per commit, as
  `<path>/<name>@<full commit id>`, from the commit's tree written out into `~/.partcad/git` (never from the
  working tree). A shortened commit id it was asked by is an alias in `Context.project_aliases`, kept apart from
  `Context.projects` so that nothing walking the loaded packages meets one package twice; a tag or a branch is
  resolved again on every lookup, so that a daemon's warm context follows a branch that moves. A package without `@`
  is loaded exactly as before. A reference a revision makes to its own package or below is rebased into the
  revision (`package_versions.rebase`, applied by `Project.relocate`); one out of it is not. A downloaded
  dependency at the commit it is checked out at is still written out on its own, so that nothing writes into a
  revision through the copy (`Project.not_written_to` refuses every write into a revision; the export is named
  apart from the copies, behind `package_versions.EXPORT_PREFIX`). `revision.package_revision` knows a
  revision's commit from the guard `export` leaves (`exported_sha`), not from a repository, and
  `repository_of` refuses an export, which a home directory kept in git would otherwise answer for.

- **An object's declaration can be written back out of the context** (`serialize.py`). What `pc copy` writes and
  what the IDE's Revisions tab compares: the normalized declaration, minus what PartCAD derives (`name`,
  `orig_name`, `source_resolved`, the properties making it recorded) and minus every default (the package's
  `manufacturable`, a scene's `false`, an ASSY file's own manufacturing method, a parameter's long form, a `path`
  that is `<name>.<extension>`), in the declaration's order. A survey over `examples/` is how the defaults were
  found; a new key a factory writes into a declaration as it reads one belongs on that list, or every copy
  carries it. `ProjectLocal.rendered_config` is the Jinja2-rendered text of `partcad.yaml`, kept as it was read,
  so that the package comparison never renders a second time.

- **What uses what is read from what is loaded** (`usage.py`). References are resolved as the package that
  wrote them resolves them (`Project.resolve`, `reference.source_of`), counted once per mention, and a built
  assembly's children are counted per placement; nothing is loaded or built to answer.

- **An object may keep itself to its package** (`privacy.py`, `Project.visible_to`). `private: true` on any
  object of the named kinds is checked on a *reference*: every getter of `Project` and `Context` takes a
  `referrer`, the package the name was written in, and refuses a private object of another package with a
  message naming both. The places that resolve a name on behalf of a declaration pass it -- ASSY links
  (`linked_item`), alias and enrich sources (parts, sketches, assemblies, scenes), the sketch of an extrusion, a
  sweep, a wall's openings, a `walls` scene's outline, an interface's sketch, a part's `visual:`, and the
  software an object ships with (`software.lookup(referrer=)`: the package that wrote the list travels with
  it as `software_resolved_by`, since an alias hands the list on), and the tool a connection is made with
  (`ConnectHow.package`, asked in `tool.wanted_async`). Nothing else does, and a lookup with no referrer is never refused: a command (`pc`, the IDE, MCP) names an object to
  look at it, which is how its own package develops it and what `pc qual test -r` and `pc render -r` need. A new
  place that resolves a reference a package wrote passes the package that wrote it. Instances and `aliases:`
  names of a private object are private; an alias the package declares under a name of its own is not. Not the
  package's own top-level `private:`, which is unrelated.

- **Computed and stacked CMF declarations** (`cmf.py`, `material.py`, `Project._make_cmf` / `_get_enrich`). A
  colour's, a material's or a finish's fields are rendered with its parameters (`cmf.with_parameters`), and a
  material's numbers are then held to the ranges the schema gives them (`material.NUMBERS`, which a test holds
  to the schema): a computed density that came out negative, or an expression that could not be evaluated and is
  still text, refuses that instance by name. `type: enrich` is a declaration of its own made from another
  instance (`cmf.enriched`, `ENRICH_EXCLUDED`): its reference is its own, it takes no `ids`/`aliases` (an id
  names one declaration, and `cmf_conventions` counts an enrich's own), and references it takes are made
  absolute against the source's package. Enriches are the one CMF declaration not made as the package loads
  (`init_materials` skips them): the context has not registered the package yet, and the source may be in a
  package nothing else loads. They are made outside the declaration's `MaterialLock`, because making one asks
  for its source, which may be an enrich asking for this one; a thread-local stack (`_ENRICHING`) is what
  notices that, and `EnrichCycleError` reaches the outermost one to report the whole chain once. A name asked for
  that is one of a declaration's `aliases:` is handed to that declaration before any lock is taken, for the same
  reason: the declaration may be an enrich of that very name. Why an
  instance could not be made is kept in `Project.cmf_failures`, for `cmf.why_unresolved` and for an enrich of
  it to say rather than "declares no material".

- **What a `partcad.yaml` is rendered with** (`./src/partcad/config_template.py`): the file is a Jinja2 template
  rendered to YAML before it is parsed, and this is the context. Beside the package name and the constants a CAD
  file reaches for, it carries **which PartCAD is doing the rendering** — the version whole, its three numbers,
  and `partcad_version_at_least(...)`. That is what lets one package serve two PartCADs: a package wanting a
  feature this release has and the last one did not writes both forms and picks, rather than raising its
  `partcad:` requirement and going dark for everyone who has not updated (`//pub/std/metric/m` is exactly this).

  Two things about it are deliberate. The comparison is **component-wise** — `0.8.9` is older than `0.8.77`, and
  every comparison of the strings says the opposite. And it is a **Python callable, not a Jinja2 macro**, which
  is what it looks like it should be: a macro always renders to text, so a false one comes back as the string
  `"False"`, which is not empty and so is true to `{% if %}`. A package that must also load on a PartCAD
  predating all of this guards with `partcad_version_major is defined and ...`; Jinja2's `and` short-circuits,
  so the call is never made where the name is absent.

- **Loading never moves a git dependency** (`project_factory_git.py`). A copy is downloaded once, marked done
  by `.partcad.git.cloned` (written last, so a copy without it is an interrupted clone and is downloaded again),
  and then used as it is — while it is at what the dependency asks for, no network, not even the connectivity
  probe; a pin it is not at yet is fetched, which satisfies the pin rather than updating it (below). Only two
  things refetch one, both via
  `ProjectFactoryGit._wants_refresh()`: the "force auto-update" setting `forceUpdate`, and `Context.refresh_imports`,
  which `pc update` sets on its own context for one pass. There used to be a third — any copy older than a day
  was refreshed by whatever loaded it next — and it is gone on purpose: it made one commit of a package build
  differently on different days. Do not bring back a timer.

  A dependency's `revision:` is its pin and `track:` the branch the pin follows (`GitImportConfiguration`).
  Loading reads `track:` only when there is no `revision:` yet, or under `forceUpdate`, which follows the
  branch past the pin; `develIndex` is applied after both and still wins.

  A tracked dependency's copy is named after the **branch** (`<url hash>-<track>`, `import_cache_name`), not the
  commit, so there is one per branch and it is *moved* to whatever the pin says: a load finding it elsewhere
  checks the pin out (fetching that one commit if it has to — satisfying a pin, not updating), and `pc update`
  and `forceUpdate` move it in place rather than leaving a copy per commit behind. Two things follow from a copy
  that moves. A package already loaded out of it reads its files lazily, so `Context.git_checkouts` records
  which packages are built from which copy at which commit, and a second pin of the same branch that disagrees
  is kept in a commit-named copy instead (`_held_by_others`, released by `Context._drop_packages`). And
  `revision.py` caches a repository's commit by its path, which no longer changes when the commit does, so a
  move calls `revision.reset_cache()`. Other contexts are told the same through **claims**: a context built from
  the copy at a commit it is pinned to holds `<copy>.claims/<commit>.<nonce>` *locked* (`_Claim`), and a pin that
  disagrees with a claim gets a commit-named copy too (`_claimed_by_others`) — which is what keeps two daemons,
  serving two workspaces pinned to two commits of one branch, from moving the copy under each other. The OS lock
  is the claim, not the file: it goes when the process does, however it ends, and a file nobody holds locked is
  removed by whoever finds it. A context sits in reference cycles, so a context this process let go of goes on
  claiming until the cycle collector runs; a claim of this process's that is in the way is probed again after a
  `gc.collect()`, and only one in the way, because the daemon keeps a context per directory and most of them
  agree. Every context built from a copy that can move claims it — a pin, and equally a branch nobody has pinned
  yet (`pc init`'s index, when it was created offline), which reads from the commit it was downloaded at; only a
  copy named after its commit never moves. A claim only counts where it is in the way: one that agrees with what a load would do leaves that
  load on its ordinary path, the check for an interrupted download included. `forceUpdate` stopped by a claim
  follows the branch as a pin on its tip for that load (`_branch_tip`, one `ls-remote`): the claimed copy if that
  is where the branch is, a commit-named copy if not, and — only when the tip cannot be found out, offline — the
  claimed copy as it is, with a warning. Where a refresh took a branch past a claimed copy is written to
  `<copy>.followed`, and a load that follows the branch uses that commit: no `revision:` names it when the
  dependency has none, or when `develIndex` replaced it, and the next load would otherwise go back to the claimed
  copy, undoing the `pc update`. The next refresh of the copy itself to where the branch is, or a download of it
  anew there, removes the record. A dependency with a pin, a commit or a tag, neither reads the record nor removes
  it, although it may share the copy: what it leaves there is the pin, which may be older than the update.
  The record is written under the lock of the branch's copy, and only while that copy is where the update found it:
  one refreshed since may be further on.
  `develIndex` gets a copy of its own (`-devel`) so that toggling it never moves the `main` one.

  Removing a copy goes through `_remove_tree`, never a bare `shutil.rmtree(..., ignore_errors=True)`, because
  Windows refuses two things that call gave up on in silence, leaving half a repository for the next load to take
  for a copy: libgit2's read-only object files, and any file a repository object still has open. A
  `pygit2.Repository` sits in a reference cycle with its own collections, so one nobody holds keeps its pack
  mapped until the *cycle collector* runs — `_remove_tree` collects first — and one somebody does hold has to be
  `.free()`d, or released from the traceback of the attempt that failed (`_release`). The `windows_deletes`
  fixture in `test_git_track.py` emulates both rules on Linux; what is a copy is decided by the
  `.partcad.git.cloned` marker, never by the directory existing. `pc update`
  (`actions/package/update.py`) is what moves a pin: it asks each tracked branch's remote where it is
  (`tracked_commit()`, an `ls-remote` — nothing downloaded; every remote at once, on `run_detached`, and each
  branch once), writes the commit into `revision:`, then drops every package (`Context.reload_all_packages()`)
  and fetches the workspace's own imports again under `refresh_imports` (`Context.import_dependencies`, side by
  side on the traversal's pool). Only that first level, unless `-r`: with it, everything below them is walked
  and fetched again too, which is what `pc update` always did, and the whole public index for a workspace
  importing `//pub`. Neither asks a package for its objects — `get_all_packages()` would, and a plugin's
  catalogue under a refresh is listed again rather than read from the cache, which across `//pub` is millions of
  parts listed to be counted. It edits only
  the workspace — the root and what is reached from it through `local` dependencies and subfolders — never a
  package that was imported. The edit is one line of text (`dependency_pin.py`), not a YAML round trip, because
  `partcad.yaml` is a Jinja2 template a person wrote; where one line is not unambiguous it refuses and says what
  to write by hand. `pc add dep` writes a git dependency already pinned (`Project.add_import()`), and `pc
  install` fetches what the pins name and moves nothing. Keep `refresh_imports` on the context: a daemon shares
  one user configuration between every context it keeps warm, which is how `pc install` once left every later
  command in force-update mode.

## Schemas and linting

**Neither schema is here.** Both `partcad_utils/schema/partcad.json` (the `partcad.yaml` schema) and
`partcad_utils/schema/assy.json` (the ASSY one) live beside `partcad_utils.assy_lint`, the checker that reads
both, and ship through `[tool.setuptools.package-data]` in `pyproject.toml` and the PyInstaller spec's copy of
that directory. They are there because a client checks the file it is editing without a daemon and without a
CAD kernel: a schema under `partcad` would mean importing one to read a JSON file. `lint/all.py` registers the
checks — the names it gives them are what `pc lint -f` filters on — and `get_partcad_schema()` is the one way
in for anything that wants the configuration schema itself.

`lint/schema.py` is the *package* half of both checks: `SchemaLinting` walks a package's `partcad.yaml`,
`AssySchemaLinting` its `.assy` files, and `YamlLinting` under them is the shared body — reading the file and
handing it to `assy_lint.validate_source`. Walking a package needs the package graph, which is daemon work,
while each client checks the one file being edited in its own process (`partcad_client.lint`, reached by
`pc lint --file`). Two implementations of that check would let an editor and CI disagree about a file, so there
is one, in the package both ends already depend on. That is also why `AssySchemaLinting.get_targets` asks
`assy_lint.is_assy_file` rather than "does this file have a schema": both kinds have one now, and the looser
question would have it walk `partcad.yaml` too and report every finding twice.

A `partcad.yaml` is a Jinja2 template exactly as an ASSY file is — `ProjectLocal` renders it, `includePaths`
and all — so it goes through the same masking rather than straight to `yaml.safe_load`, and every finding
carries the line and column it came from. **A gap in the configuration schema is now a squiggle on a working
file**, not a message in a CI log nobody reads: whatever PartCAD's own tooling writes has to validate. `pc init`
writes empty (null) sections, so every section accepts null; every registered part type has to be in the
`parts` enum (`sdf` was not, and two shipped examples failed their own check because of it).

**One check is not a schema check, and could not be.** A `connect:`/`connectPorts:` names a link of the same
`links:` list, written above this node -- a relation between two parts of one document rather than the shape of
either -- and so does every name in a connection's `interferes:`. `assy_lint.check_links` is that check, run by
`validate_source` for an ASSY document (and for a scene's, whose `connect:` names a link exactly as an
assembly's does) and for nothing else. It exists because a name that is wrong is otherwise answered, much later
and much further away, with "Target part not found" and a part at the origin -- and because dropping a link
another link was connected to is the one thing `pc filter` can break, which is why that command runs this check
over the file it has just written. Like everything else here it stays quiet about what the Jinja2 mask made
unknowable: a templated name, or a loop around the `links:` list, silences the level it is on.

The **scene** schema is that same schema with `how` forbidden, derived from it by
`assy_lint.scene_schema()` rather than kept beside it as a second file — a copy is a copy that stops matching —
and the **assembly** schema is it with `scene` and `fixed` forbidden (`assy_lint.assembly_schema()`): `assy.json`
states what either may say, and neither flavor is that document unchanged.
Which of the two a given `.assy` is checked against is not a property of the file but of what points at it, so
the package half reads the declaration (exact) and each client works it out best effort: `pc lint --file` from
the `partcad.yaml` files around the file, the VS Code extension from the package contents it has already
loaded. All three lean the same way — unknown means assembly, because reading an assembly as a scene would put
a false error on correct code.
