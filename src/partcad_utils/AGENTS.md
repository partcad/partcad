# partcad_utils

Source: `./src/partcad_utils`. Tests: `./tests/partcad_utils`. How to enter the environment, test, lint and commit:
the root [AGENTS.md](../../AGENTS.md).

**Nothing here may depend on the CAD kernel or import `partcad`, `partcad_cli` or `partcad_client`**: every one of
them imports this. What is here is mostly here because two ends have to agree on it, and each section below says
which two.

The lightweight pieces **every** package shares without a CAD-kernel dependency: logging, telemetry, user
configuration — and the client/daemon rendezvous, `framing` and `workspace` (which socket serves which
workspace, and whether anything is answering on it). A daemon belongs to a user, an internal state directory and
a workspace, and lives in `<state dir>/workspaces/<uid>/<hash>/`; the state directory is an argument of every
function there, and a client hands the one it resolved to every service it starts (`--internal-state-dir`), so
the two ends cannot come to different answers. The rendezvous lives here precisely because neither end
owns it: a copy on each side is a copy that can disagree, and a disagreement is a client silently starting a
second daemon. A state directory can be shared by several users, so a checked path is never trusted for long:
one others can write to has to be sticky, the daemon writes its lock, pid file and logs only through a
descriptor of its directory it opened without following a link and checked (`open_daemon_dir`), and a client
asks the kernel who answered on the socket before it sends anything (`peer_problem`).

`framing` is also how a file crosses: as raw bytes after the message (an *attachment*) to a client that says it
reads them, and as base64 to any other, under the same key -- so a reader takes both (`framing.as_bytes`). The
editor extension's copy is `ide/vscode/src/common/framing.ts`.

`workspace_config` is the settings of one workspace, two files read over the user's (`defaults < the user's file < the
repository's < the checkout's < PC_* < the command line`) by every client once it knows which workspace it acts on
(`partcad_client.client.follow_workspace`). The checkout's is `config.yaml` beside that workspace's daemon, with the keys
of the user's file, opened as `open_daemon_dir` opens the directory. The repository's is `<root>/.partcad/config.yaml`,
and **a clone brings it**: only which server and which cache is taken of it (`carried`), each held to what it has to be, so
a new option is not one a repository may say until somebody has thought about it. What a user said of a remote is for the
address it was written beside (`laid_over`), as a login is (`partcad_client.remote.credentials`). `pc remote use` writes
the first, and with `--save` the second. **No daemon and no server reads either**: a client resolves them and says the result
as its session begins (`userConfig`, of `context.create` and `package.load`), and `pc daemon start --json` hands the editor
extension and the FreeCAD addon theirs, so that which file outranks which is written once.
`UserConfig.follow_workspace` reads everything again in place: what a command line says goes through
`UserConfig.apply` (`apply_telemetry`, `override_parameter`), or it is lost there.

`config_report` is here for the same reason one level down: it is how a configuration and a `PC_*`
environment are *read back* — by `pc config`, by `pc system status config|env`, and by the daemon answering
`pc daemon status config|env` for its own side. What it really holds is the redaction, and a redaction rule
with a copy per caller is a rule with copies that stop redacting.

`staging` is there for the same reason again, and is the other thing the two ends have to agree on: an
assembly is built in two phases, and a daemon that finds sub-assemblies nobody has built yet does no work
and answers "not yet — build these first", naming them. A client that reads that from a different copy of
the rule reports the daemon's "ask me again" to the user as a failure.

`timeouts` is the third: an assembly that declares `timeout:` is worked on inside a window the daemon
announces (as a pair of `log` markers, like the process and action ones), and the client waits that long
instead of its default five minutes for as long as it is open. A client reading the markers differently from
the daemon writing them gives up on exactly the assemblies that said they would be slow. The same key is
what `--fast-only` leaves an assembly out for (`partcad.fast_only`), and a scenario of any analysis may declare it for
itself, to the same two ends. The daemon opens a window of its own,
with a `reason` and nobody's declaration, around creating a sandbox and every install into one
(`runtime_python.INSTALL_WINDOW_SECONDS`): `pip` is silent while it downloads, and without it a slow network
ended in "the service stopped responding" before `pip` could say what was wrong.

`feed` is the fourth: what a simulation plugin hands over frame by frame so that PartCAD draws the run itself
-- a *poses* feed, a time and where each body PartCAD named is -- and how it crosses: a spool directory inside the
cache directory, each frame written under its number and atomically, taken out of while the plugin is still
running (`partcad.feeds`), and in a container that is sent files the service's `collect` asked the same while
`execute` runs. A video PartCAD draws of the run as it lands goes the other way in such a container: the frames
that land after its renderer started are sent in (`deliver`) and the growing file is read out by offset (`tail`,
`partcad.run_render`; only the file first found, by device and inode, since the closed one is renamed over it) --
and, once the renderer is over, every piece the muxer went back over is sent again at its
offset, and the end of the feed comes last, so that what the client grew is then the file, byte for byte. A
request cancelled stops the run (`interruption.interruptible`; the container's service `stop`s a command by its
id) and gives the renderer `feed.CLOSE_SECONDS` to close the video of what ran. Those three reach only what the `execute` declared `live`, under an id its caller drew,
held by a descriptor while it runs -- not a running command's other output directories, a record's among them,
and nothing of anybody else's command. The plugin's end runs in a sandbox, so `src/partcad/wrappers/feed.py` is a byte-identical copy
that a test holds to this one: edit the one here and copy it over. The events a client is told of each frame by
travel as the timeout window's markers do, so an older client passes them over. A copy of the spool's layout on
each side is a feed one side writes and the other never finds.

`server_policy` and `server_protocol` are what a PartCAD *server* adds to that list (`docs/design/server.md`): which
role may call each method of the daemon, which of its options and paths a client on another machine may set and name,
and the headers, codes and version of the connection between the two. The first is read by the server and by the operations
it serves, the second by the server and its clients. `frame_stream` reads the daemon's framing where it arrives in
pieces, for the tunnel in the server and the link in the client. A new daemon method, a parameter of one that names a file, and a
new option of the user configuration are each classified there, and a test fails until they are.

`cache_place` is which bucket the cache's furthest tier is, whatever cloud it is in (`cacheBucket`, or the older
`cacheS3*`): read by the tier (`partcad.cache_backend`), by a server saying which one is its own (`server.info`) and by
`pc remote use`, which notes it beside the remote (`remotes.<name>.cache`): a workspace that uses that remote reads it and
never writes it, whatever a file says, and the daemon is handed the result as options (`handed_over`). What a server or a
repository may name there is held to `told_by_a_server`, since a user's own login to a cloud is what is sent. `credential_command` runs a command somebody
configured to print a token, for that tier and for a remote alike.

`shows` is how a show leaves the machine PartCAD runs on: `partcad.viewer` connects to the editor on its own 127.0.0.1,
which for a client of a server is the wrong machine. That client's end of the connection asks for the shows of a request
(`returnShows`), the service sends each as an event, and `partcad_client.remote.shows` draws it in the editor there. A
server never connects to an editor itself, whatever operation shows something (`rpc.methods`).

`interruption` is how a request's work is stopped from outside the thread doing it: the daemon serves every
request inside a `Scope` and interrupts it on `$/cancelRequest` or when a newer request of the same client
supersedes it (`core.lanes`), and PartCAD registers what can be stopped -- the sandbox cutting a section, killed
(`partcad.section_cuts`), and the sandbox writing a file, an exact projection running for minutes among them
(`interruption.interruptible`, in `Shape._run_together_locked`). `pc` sends `$/cancelRequest` on Ctrl-C, SIGTERM and
SIGHUP (`partcad_client.client`, which notices one whenever it comes: `partcad_client.wakeup`): the daemon otherwise finds out a client has gone only at its next write, which a silent
sandbox does not make. What closes what was stopped -- the video of what ran -- is given time, and `pc qual sim
render` waits for it; a second Ctrl-C (`"now": true`) or a client gone *abandons* the request (`Scope.abandon`),
which stops that too. It is here because the daemon reloads `partcad` in place, modules and all: a context
variable kept on PartCAD's side would be a new one after every reload, and nothing would ever be found in it.

`stdio_encoding` is how both ends set up their standard streams as they start -- `pc` in `Loader.main`, before
click parses (`--help` is written while it does), and `partcad-json-rpc` in `main`: a stream that is not a
terminal is written as UTF-8, which is what Python's UTF-8 mode does and what Python 3.15 makes the default.
On Windows it was otherwise the ANSI code page, which has no code for the banner of `pc --help`, nor for most
of what a package can be called: help died with `UnicodeEncodeError`, the ANSI log renderer's thread died on the
first such log line and took every later one with it, and `--no-ansi` logs said `\u2192` for an arrow. A
terminal, and an encoding `PYTHONIOENCODING` names, keep theirs and write `?` for what they lack. Standard input
gets the same answer the other way round: a pipe is read as UTF-8, strictly, so that a requirement piped to
`pc req add --stdin` is not stored as mojibake, and a byte that is not UTF-8 is refused where it is read
(`not_utf8` is the one wording). It is here because the two ends write one stream between them -- a `--stdio`
service's standard error is that of the `pc` that started it.

`output_lost` is what a log renderer does when a write fails: it stops writing and goes on running, says so
once on standard error unless the reader has simply gone (`pc list | head`), points a standard stream that
failed at the null device, and `Loader.main` turns the command's successful exit into 1. The ANSI renderer
writes from a thread of its own, and nothing caught its failures: its thread died with a traceback, every
later line was lost, and the command exited 0.

`net_retry` is when a download that failed is asked for again (three times, after 5, 15 and 45 seconds): one that was
reached and then failed -- "try later" (429, 5xx), a transfer that stopped part of the way -- never an answer
about the thing itself, nor a server never reached, which is what no network looks like (a file or a tarball whose
connection nobody answered in time is asked for once more). File URLs, tarball
imports, image pulls (`containers.pull_image`) and `pip` ask it; git imports have rules and options of their
own (`git.clone.retry.*`). A new download asks it too, and logs no error for an attempt that is to be repeated:
a logged error fails the command.

`shops` is the one piece here that only *clients* touch: the user's shops, each with the tools they make things with
(`<internal state dir>/shops/<alias>/tools.json`) and their Build vs Buy choices, one file per object under
`<internal state dir>/shops/<alias>/bvb/` (the client's state directory, so that a workload given one of its own
keeps its choices there too), written by the IDE and read by `pc instructions`, `pc bom` and `pc supply find|quote`
(and by the IDE for its Bill of Materials and Buy tabs), written by `pc manuf bvb` as well, and sent to the daemon
with the request that needs them rather than read by it — a daemon can be remote, and these are the decisions of
whoever sits at the client. The editor extension has a TypeScript copy of its path and escaping
(`ide/vscode/src/common/shops.ts`), which is why the escaping is the one both languages have built in. **A shop is
referred to by its alias and shown by its name** (`shop.json`): the alias is the directory, the `shop` option,
`PC_SHOP`, `--shop` and the IDE's `partcad.shop`, and a name appears in nothing but what a person reads. Which shop
is one question with one answer, `shops.current()`: the user configuration's `shop` (`PC_SHOP`), else `default` ("My
garage"), which is always there and keeps its alias; the IDE is told it by `pc system get internal-state-dir --json`
rather than working it out, unless its workspace chose one (`partcad.shop`, kept in the workspace's settings by the
My Shops view), which its terminals and its MCP server are then given as `PC_SHOP`. A request that builds, checks,
routes or analyses anything carries both, the choices as `bvb` and the default tool of each type as `tools`
(`shops.workshop`; `withWorkshop` in the extension, `_with_workshop` in `mcp_server`): a client that sends no
`tools` gets every printed part as it is declared, so a new method that analyses belongs in those lists.

`quotes` is the rest of a shop, and a client's alone for the same reason: the quotes it asked for, one file each under
`<internal state dir>/shops/<alias>/quotes/`, readable by their owner only, since a record holds what a supplier's script
needs to go on (a cookie, a ticket) and where somebody lives. `ide/vscode/src/common/quotes.ts` is its twin, and
`tests/partcad_utils/data/shop_quotes.json` is what both are held to: change the two together, there first. A record that
has run out is removed by whoever looks next. `ask_again` is what a provider's script, the daemon and a client say to
each other about a quote that is not there yet, and how long a client waits that was asked to.

`tool_kinds` is the table of the kinds of tool there are -- a part's or an assembly's `tool: type:` -- with the
interfaces each has to name and may, and what a print service does with what it is sent (`TAKES`). The client keeps
tools by kind and the daemon reads their sections, and a test holds the schema and the
extension to it: a kind is added there first.

`bvb` is what such a choice comes to on a line -- followed, or not because the line can only be bought or built --
which the daemon procures by and `pc manuf bvb` refuses by; `ide/vscode/src/webview/bvb.ts` has the same rules, for a
table that lists less (see `lines`). `pc manuf bvb` reads, changes and saves the choices within `shops.changing_bvb`,
and so does any other Python client that changes them. The IDE takes no lock: a click there writes what its tab
holds, over whatever was saved since the tab was shown, so show the tab again before choosing in it.

`object_names` is the rule that a name is one object of its package whatever its kind, and the order a bare
name is looked for in (parts, interfaces, assemblies, sketches, scenes, software). It is here because both
ends read it: PartCAD refuses a second declaration of a name as it loads a package, and `assy_lint` reports it
where it is written -- and a rule with a copy per reader is a rule whose copies disagree about which object a
name is.

`cae_kinds` is the one table of the kinds of analysis there are -- each one's name, what it is asked of (a part, or a
part or an assembly), who runs it by default and which tab lists it. The CLI builds its options from it, the MCP
server its schemas, the daemon and the core refuse by it, and a test holds to it what cannot import it: the schema
and the extension's TypeScript. A kind is added there first.

`part_kinds` is the same kind of rule for `pc add part`: the types a part is added from a file as. The CLI
refuses any other before it starts a daemon, and the daemon's `add.object` refuses it too, because the editor
extension and an agent's `execute` reach that method without the CLI. Only PartCAD's own factory types are
listed there; the native formats are its `//builtin/import` `partTypes`, which a client reads from
`partcad_client.object_types`, and a test holds the two halves together.

`web_address` is what counts as a page PartCAD opens for a user, an `http` or `https` address and nothing else a
system would hand to a program. Both ends hold what a provider's `open` answers to it: the daemon as it reads the
plugin's answer, and the client, which opens it, since a daemon can be somebody else's.

`comments` is what a comment is -- the `comments:` threads a package and every declaration in it may carry,
each comment's `ref`, `name`, `date` and `text` -- because both ends make one: the daemon writes it
(`comment.add`, `Project.add_comment`) and lists it (`comment.list`), and the client composes it, signing it
with **its own** `git config user.name` (`author`), since a daemon can be on somebody else's machine. The
`ref` grammar (`face:12`, a link path joined with `:`) has a TypeScript twin in
`ide/vscode/src/webview/comments.ts`. A `ref` may also be a CadQuery selection (`faces(">Z")`) or a build123d
one (`faces().sort_by(Axis.Z)[-1]`), evaluated with `eval()` in the sandbox; `selector_refs` is the grammar it is
held to first, and `src/partcad/wrappers/selector_refs.py` is a byte-identical copy for the sandbox, which cannot
import this package -- a test fails if the two differ: edit the one here and copy it over. A comment is not what an object is made of: `comments` is among the keys
a shape's cache key leaves out (`partcad.shape._NON_GEOMETRIC_CONFIG_KEYS`), so writing one rebuilds nothing.

`agent_config` is the rule for the MCP entry `pc init` writes and `pc mcp` reads back: in every agent's
configuration that has no spelling of its own folder (all but Cursor's), `pc mcp --root <path> --from <file>` is
relative to the folder holding `<file>`, the configuration that names it, which the server finds by looking
upwards from where it was started -- reading it as JSON with comments (`jsonc`, which `launch_config` reads
`launch.json` with too: a person may comment the file they added the entry to by hand). Claude Code reads the `.mcp.json` of every folder above the one it was started in and starts the server
in that one, so neither the server's directory nor any variable is that folder. One entry per PartCAD root,
recognised by the root it serves rather than by its name (see `partcad.ai_agents`). It also names
`PARTCAD_WORKSPACE_FOLDER`, which the editor extension sets on each workspace folder's terminals
(`ide/vscode/src/common/workspaceFolderEnv.ts`) so that `pc init` writes into the folder the window has open.

`assy_lint` checks an ASSY file or a `partcad.yaml` *as it renders*, and rendering is the other thing both
ends do: PartCAD as it loads a package, and every client as it lints the file an editor has open. So what a
template may name (`config_template`) and what a parameter declaration means (`parameters`) are here, with
`partcad.config_template` and `partcad.config` re-exporting them, and so are `lint_context` (what a file is
rendered with and whether it is marked manufacturable, worked out from the `partcad.yaml` files above it --
the daemon asks it too, so the editor and `pc lint` cannot disagree) and `template_render` (rendering with
the way back from each rendered character to the template line and column it came from).

A rendered `partcad.yaml` still holds `%...%` expressions, which PartCAD works out only as it makes the object
they belong to -- a material's density over its parameters, an interface's ports over its size -- and logs, and
carries on past, one that fails. `assy_lint.check_expressions` works out every one of them where PartCAD would,
with each object's default parameters, and reports what fails, or comes to what its field does not take, on
the expression's own line and column. So the evaluator is here too, as `expr` (`partcad.expr` is the same
module object, aliased in `partcad/__init__.py`), and so is `expression_sites`, which fields of which kind of
declaration PartCAD works expressions out in and over which values: `Interface.EXPRESSION_SECTIONS` and
`WithPorts.EXPRESSION_SECTIONS` are its tuples, `VALIDATION_SECTIONS` the scenarios whose criteria hold one, `CONDITION_KEYS` the
conditions of a scenario that may (worked out as the scenarios are read, by `partcad.scenario_expressions`), and
`tests/partcad/unit/test_expression_sites.py` holds the rest of it to the factories that read those fields.
