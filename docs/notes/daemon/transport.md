# Connections, requests and the daemon's life

The order requests are served in, what a connection is told while it waits, how files cross, and how a daemon starts, restarts and stops. A note of [src/partcad_service_json_rpc/AGENTS.md](../../../src/partcad_service_json_rpc/AGENTS.md).

- `transport/` — `stdio.py`, `socket_server.py` (threaded AF_UNIX server, the daemon's transport), and what they, the
  pipe server and `server/` share: `connection.py` (what one connection may ask and how it is answered), `dispatch.py`
  (who is served when, and each connection's requests) and `writer.py` (each connection's writer, and when it gives up on a client). The `Content-Length` codec they frame with is `partcad_utils.framing`, which the clients
  read too; see "Files cross as attachments" below.

  **Requests are served one at a time for each context, and the contexts side by side** (`transport/dispatch.py`), by
  the socket server, the pipe server, `--stdio` and `--http` alike. A context is reloaded in place between requests,
  so two on one take turns; two on different ones are served at once, on a thread each, as many as the machine has
  cores and never fewer than four. Whose turn a request waits for is `rpc/turns.py`: every method is **a context's**
  (nearly all), **nobody's** (`version`, `healthcheck`, `daemon.status*`, `adhoc.*`: at once) or **everybody's**
  (`activate`, `daemon.reset`: alone, once what was running has ended). A new method is put in one of the three, and a
  test fails until it is; one that calls `_ctx` is a context's. Connections take **turns** -- the next request served is
  the oldest of the next connection in line, not the oldest of all -- so a `pc` command typed while the editor has five
  tabs' requests queued on the same package waits for one of them, not five, and a connection's own requests about one
  context are served in the order it sent them.

  **Nothing of a request is the session's.** What is one's own is found through context variables: `core/serving.py`
  has which request the running code works for (where its events go, its id, its connection), `cancellation` and
  `interruption` what stops it, `partcad_utils.logging.processes_of_its_own` that its `Process`es wait for each other
  and for nobody else's. **Every thread PartCAD starts or borrows for a request is handed those** (`sync_threads`,
  `asyncio.to_thread`; `run_in_executor` hands over nothing, and a test refuses it), because most of what a request
  logs is logged there. A record made for no request reaches no client: it is in the daemon's own log. Each event says
  whose it is (`request`, beside `params`). `Session.partcad_ctx` is the context of a request that names none, which is
  the last one *its own connection* loaded before sending it -- the editor's and FreeCAD's `package.load` -- whatever
  anybody loaded since. So never keep something of a request on the session, in a module or on a thread.

  A warm context is made, replaced and dropped in its own turn alone. One that was dropped -- by a command that wrote
  its package, by a reload of PartCAD, by a server that keeps so many warm -- is made again from what it was made from (`Session.context_sources`) for the
  client that still names it. `activate` reloads `partcad` and drops every context with it; for a client of a
  server it reloads nothing.

  **A client of a server is one whose connection has a policy** (`serving.Client.policy`, which `session.policy` answers
  for the request that is running): the workspace it is held to, and what of its configuration is taken. Everything it
  asks waits in its workspace's one turn (`turns.workspace_turn`), nested packages and all, and the contexts of another
  workspace are ones it is told do not exist. What a policy forbids is forbidden in `core/operations.py`, where a
  configuration and a path are read.

  **Whoever waits for its turn is told of the requests it waits for** (`dispatch.Waits`), because its client gives up
  on five minutes of silence, and what a request emits goes to its own client alone: a `pc list` behind an export
  of seven minutes failed after five with "the PartCAD service stopped responding", and advised `pc daemon stop`.
  Every connection with something queued and nothing of its own running is sent the windows (`partcad_utils.timeouts`)
  they have open, and once a second at most, when one emits anything at all, a window opened and closed as a sign of
  life. Several are served at once, so which ones it waits for is worked out anew whenever something is queued, starts or
  ends (`Dispatch._look_who_waits`): the one that has its context's turn, or every one that runs where there is no room for
  one more or one is to be served alone. What is said is said as its own request's, never under a lock. They are the markers a client reads already, so an older client waits too. A request that is stuck still
  fails them all, and so does one that is silent for five minutes and declared nothing, whatever its own client was
  told to wait for: the daemon does not know that. After `WAITING_AFTER` seconds whoever waits is told in words as well,
  and for as long as it does it has a window open (`BEHIND`) too short to lengthen anything, by whose reason
  (`timeouts.AHEAD`) its client knows that `pc daemon stop` would end somebody else's command, and says so.

  **Reading, serving and writing are apart.** Each connection has a reader that only reads, so a request is
  queued rather than read only once the last one is done, and a writer of its own (`transport/writer.py`; the
  pipe's and a WebSocket's, `transport/async_writer.py`) that every response and notification is queued to -- so serving a request never waits
  on its client, and a client that stops reading (an extension host stopped in a debugger, a terminal paused
  with Ctrl-S) delays nobody else. That used to be the opposite: events were written by the thread serving the
  request, holding the dispatch lock, and one full socket stalled the daemon for everyone. **A client that stops
  reading is dropped, not waited for and not buffered for without limit**: after `WRITE_TIMEOUT` (60 s) in which
  it took nothing it was sent, or once more than `MAX_BACKLOG` (256 MB) is queued behind the frame being written.
  It sees its connection close -- the editor reconnects, `pc` says the service went away -- and its requests are
  cancelled. The writer docstring says why each bound is what it is. A request's events are queued before its
  answer, so they still arrive first; a server drops a tunnel by the same policy.

  **`$/cancelRequest` is honoured** (`core/cancellation.py`), which is what `vscode-jsonrpc` sends when the token a
  request was made with is cancelled. A queued request is answered at once with LSP's RequestCancelled
  (`-32800`) and never runs. A running one is only flagged, and stops with `-32800` at its next **safe point**
  (`cancellation.check()`): the end of `_ctx`, the moment before an assembly is built (`_stage_subassemblies`
  found nothing left to stage), and the turn of each item of a recursive render, a CAM route, a Build vs Buy
  table, a recursive test, each CAE scenario and each simulation. Safe points are between units of work, never
  inside one, and `RequestCancelled` is a `BaseException` so that an operation reporting one object's failure and
  carrying on cannot swallow it. What *can* be stopped mid-way is, too: every request is served inside a
  `partcad_utils.interruption.Scope` (the token's `scope`), and a cancel interrupts it, which kills the sandbox of
  a section being cut (`partcad.section_cuts`) and answers `-32800` from wherever that was. One that reaches no
  safe point and runs nothing interruptible is answered as usual. A step that closes what the stopped work made -- the
  video of a run drawn as it lands -- is given a grace to do so (`feed.CLOSE_SECONDS`), for whoever stopped it to
  keep. A `$/cancelRequest` whose `params` say `"now": true` (a second Ctrl-C of `pc`) *abandons* the request
  instead (`interruption.Scope.abandon`), which cancels that closing too, and so does a client that has gone
  (`Requests.cancel_all`): nobody is left to keep it, and the next request would wait behind it.

  **A newer cut supersedes an older one of the same client** (`core/lanes.py`). A request that asks for a section
  -- `inspect.object` with `section` at all, `cae.analyze` with one -- is in a *lane*: its method and its
  parameters other than the section (and, for a show, `cam`, `extra_details` and `detail`). When a connection
  tracks a request in a lane it already has one in, the older is dropped (`Requests.track`): answered `-32800`
  (`lanes.SUPERSEDED`) at once if it was queued, cancelled -- its cut killed -- if it was running. So a slider let
  go three times quickly cuts once, at the last place. Another connection's request is never stale: it is what
  that client waits for. Two cuts of one part never run at once either way: the daemon serves one request about a
  context at a time, and PartCAD takes a part's cuts in turn whoever asks. A client that can no longer
  be reached -- a write to it failed, as for `pc` interrupted with Ctrl-C -- has its requests cancelled the same
  way; one that only closed its sending half (stdin of `--stdio` at the end of a pipe) is still answered.

  A few requests are answered by the reader instead, beside whatever is being served: `daemon.stop`,
  `daemon.restart`, `daemon.settings`, `log.mode`, `$/cancelRequest`, and the liveness probe `rpc.discover`
  (`partcad_utils.workspace.LIVENESS_METHOD`). The probe has to be: queued behind a long request -- or behind one
  that never ended, which is what a sandbox process that died used to leave (see "A sandbox process is waited for
  until it is dead" in [sandbox.md](../core/sandbox.md)) -- it timed out, and `pc daemon stop`, which asks it first,
  reported that no daemon was running to the user the stalled client had just told to run it. Whatever is
  answered there must touch no context: it is answered beside whatever is being served. `log.mode`
  takes effect at once, even for a request of the same connection that is already running; the editor sends it
  before anything else. Its `ansi` draws the log display for the connection instead of forwarding the records,
  `text` sends the drawing as text rather than base64, and `events` (`core.events.EVENTS`) forwards beside the
  drawing what a client shows on its own -- the process and action markers and every record of WARNING or worse
  (`forwarded_beside_drawing`) -- which the editor's activity model reads for the banners of the Digital Thread and
  its notifications. The rest of the records are in the drawing and are not sent twice. Its `level` - a Python
  logging level, which `pc` sends alone as it connects (`DaemonClient.tell_level`), leaving how the connection is
  drawn as it is - is the connection's level, held between DEBUG and ERROR (`dispatch.client_level`: an error is
  what makes a quiet command exit non-zero). **A level is a property of the connection**, never a level the shared
  logger is set to around a request: the session keeps each stated level (`Session.state_log_level`, dropped as
  the connection goes), PartCAD's logger sits at the lowest level the daemon or any connection needs
  (`Session.apply_log_level`, applied as levels come and go and as PartCAD loads), and each request's sink passes
  over the lines under its connection's level (`dispatch.at_level`; markers are CRITICAL and always pass). A
  connection that states none - an older `pc`, the editor extension - is told the daemon's own
  (`Session.default_log_level`, its launch `verbosity`), whatever any other connection asked. A daemon used to log
  at the level of whichever client started it, so one started by `pc --quiet` left every later `pc` with nothing on
  either stream (review G4 of the D re-check); G4's fix set the logger to each request's level and back, and the
  first request of a daemon - read before PartCAD had set the daemon's own - put it back to nothing, so every
  client that states no level was told warnings alone (review H1 of the G re-check). The daemon's own log file
  receives what the logger lets through, so DEBUG lines while a verbose client is connected. Each client still
  filters what it is sent by its own level. The Windows pipe server reads `level` alone.
- `daemon.py` — workspace root discovery, hashing, socket path, liveness (`rpc.discover` probe), stale recovery,
  double-fork/detach, `daemon.stop`. `leftovers.py` — what a daemon that stops takes with it: every process it
  started that is still running, a solve that would go on for an hour with nobody to answer among them. `win_pipe.py` — the Windows named-pipe counterpart.

  CI **does** run Windows (`windows-latest` and `windows-2022` in `test.yml`), which is worth knowing because
  it is not what kept these bugs alive. `test_daemon.py` and `test_client.py` guard themselves on
  `socket.AF_UNIX`, which CPython does not define on Windows, so the daemon's own tests are skipped on exactly
  the platform this counterpart is for — and nothing else called into it. Every bug listed below reached users
  that way: not unrunnable, just unrun.

  So the tests for it are written to need no Windows kernel and live where nothing skips them:
  `test_win_pipe.py` pins the argv and the redirection the spawn is given behind a stand-in `Popen`, and
  `test_daemon_windows.py` — a module of its own, deliberately without the AF_UNIX guard — drives
  `ensure_daemon`'s Windows branch, taking it for real on the Windows legs and with `os.name` forced to `"nt"`
  on POSIX. Keep it that way: a test only Windows can run is a test that was not protecting this code before.

  Because the daemon is a **detached new process** rather than a fork, it inherits nothing, and each of these
  had to be handed to it explicitly:

  - **What to run.** `_launcher_argv` names the frozen bundle as itself rather than as `python -m`: the bundle
    takes the service's own options and rejects `-m`, so the daemon simply was not there.
  - **What it was told.** `spawn_pipe_daemon` repeats the launcher's settings flags
    (`__main__.settings_argv`) in the child's argv. Without them, `pc --python-sandbox conda daemon start`
    printed a pipe served by a daemon using the default sandbox, and said nothing about it.
  - **Somewhere to speak.** `DETACHED_PROCESS` leaves the child with no console, so its output is redirected
    into the workspace's `daemon.log` — the same file the POSIX daemon redirects itself to, which it can
    because it is a fork and gets to run code first. Without it, a daemon that died before serving accounted
    for itself nowhere.
  - **Somewhere to run.** The root of the launcher's drive (`_daemon_cwd`), as the POSIX daemon runs in "/": not
    the client's directory, which Windows would then refuse to delete for as long as the daemon serves, and
    not another drive either. A path with a root and no drive (`\tmp\home`) is on the *current* drive, and a
    daemon run from its state directory on C: built every such sandbox there for clients on D:.

  And `ensure_daemon` **waits for the pipe to answer** before printing it: the POSIX branch binds and listens
  in this very process, so the socket exists the moment it is named, while a pipe does not exist until the new
  process gets that far, and connecting to a pipe that is not there fails instead of queueing.

  Where the pipe is and whether anything answers on it (`pipe_name`, `is_pipe_alive`) comes from
  `partcad_utils.win_pipe`, never from this package — the rendezvous belongs to neither end, exactly as
  `socket_path`/`is_alive` in `partcad_utils.workspace` do for POSIX. Importing `is_pipe_alive` from
  `.win_pipe`, which has no such name, is what shipped: on Windows `ensure_daemon` raised ImportError on the
  first line of the branch, and all a client saw was `partcad-json-rpc.exe ... exited 1`.
- `config_restart.py` — the daemon (socket and pipe alike) **restarts when `~/.partcad/config.yaml` changes**,
  and for no file of a workspace, which it does not read: clients do, and say the result as their sessions begin
  (`partcad_utils.workspace_config`). The user's it otherwise read once, at start, for as long as it stayed warm. Restarting is *leaving*: it unlinks its
  endpoint at once, so the next client starts a fresh daemon that reads the new file, while the connections it
  still has finish their requests and are then sent `doRestart` (which the extension answers by reconnecting).
  The daemon never starts its successor — that is a client's job, with that client's flags. Polled by content,
  not mtime; `PC_DAEMON_RESTART_ON_CONFIG=0` turns it off. After a restart the socket path and the pid file
  belong to the successor, which is why `SocketServer` forgets its path once unlinked and `_cleanup` removes
  only a pid file holding its own pid.

## Files cross as attachments

A method that hands a file back -- `render.inline`, `cae.analyze` with `inline`, `qual.simulate` with `inline`,
`cae.export` and `qual.sim.export`,
the thumbnails of `manufacturing.details`, the `file` of `assembly.guide`, and the model's pictures with
`image_bytes` -- returns its **bytes**, and the transport decides how they cross (`partcad_utils.framing`). To a
client that said it reads them, they are raw segments after the message, named in the JSON as
`{"$attachment": <index>}` and announced in an `Attachment-Lengths` header beside `Content-Length`; to any
other they are base64 text under the same key, which is exactly what that field held before attachments
existed. A client says so with `Accept-Attachments: 1` in the header of a message, and the transport keeps
that per connection (a `framing.Peer`), beside the ANSI renderer `log.mode` asks for and for the same reason:
the session is every client's at once. `DaemonClient` says it on every request, and so does the editor
extension (`ide/vscode/src/common/framing.ts`); the FreeCAD addon does not, and is handed no file anyway.
A server's tunnel has them too; its `POST /v1/rpc` has none, and answers with base64 (`framing.json_body`).

Two things follow, and both matter. **A reader of such a field takes both forms** -- `framing.as_bytes` on
the Python side, `bytesOf` in the extension -- because a daemon older than this, or a server's `POST /v1/rpc`, still
sends base64. And **base64 happens at an edge or not at all**: the MCP server encodes a picture because MCP's
image content is base64, and nothing else here does. At forty megabytes this is the difference between 1.3 s
end to end with the daemon's GIL held for half a second, and 30 ms with it held for a few. One object named
twice in a message is one segment, which is why the cae model of the only scenario and the illustration on
several pages of a book cross once.

There is deliberately no second way for a file to reach a client -- a path on a local daemon's disk, say: two
ways of delivering one file are two ways to get it wrong, and attachments serve a remote daemon as well as a
local one. No request carries a file yet; the daemon's readers take attachments all the same, but a client
would have to learn whether its daemon does before sending one.

**A file handed out is sent from its file.** An export's kept files, a render, and the pictures and the recording
of `qual.simulate` are each a `framing.FileAttachment` in the answer: a descriptor opened when the answer is made,
read a chunk at a time as the frame is written -- a segment, or base64 streamed into the body for a client that
reads no attachments -- so the daemon never holds one whole. The socket and named-pipe writers queue it as it is
and read it as they send it (`takes_pieces`); `POST /v1/rpc` writes the answer's body in the same pieces, its length
announced first and each file read and encoded off the loop as it is sent (`framing.json_body`; `framing.to_json`,
which reads a file whole, is left for its events, which carry none). A file found short by then cannot be written
whole, and the connection is dropped saying why. A test that calls such a method in its own process reads the answer through
`tests/partcad/unit/handed_out.py`, which is what a client would have been sent.

## A run's feed is told as it goes

`qual.sim.render` with `live: true`, for a run whose plugin says `feed: poses`, tells the request's notification
stream of the run as it goes (`partcad_utils.feed`): `feed_start` with the manifest, `feed_frame` for each frame --
its number, its time and its poses, in the event -- `feed_video` for each piece the video being drawn grew by (at
most 256 KiB, base64, at its `offset`), and `feed_end` with how many frames there were and the error of a run that
failed. They travel as `log` notifications marked as the timeout window's are, so a client from before them passes
them over, and `partcad_utils.logging_remote_server` hands them to the forwarding hook directly: through `logging`,
Sentry took each one as a CRITICAL record. A run read back from the cache tells nothing; there is no run to watch.
A video is told as it grows only where its renderer shares this machine's files; elsewhere the frames are told and
the video comes with the answer.
