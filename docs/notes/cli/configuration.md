# Whose user configuration the daemon works under

A note of [src/partcad_cli/AGENTS.md](../../../src/partcad_cli/AGENTS.md).

The client's whenever the client sends one — as of the moment the command ran. `service.py::run` resolves the
CLI's own `user_config` (file + `PC_*` environment + command line) and sends a copy of it,
`UserConfig.to_dict()`, with every `context.create`; the daemon rebuilds it with `UserConfig.from_dict()` and
builds the context from *that*, never from `pc.user_config`. Each configuration has a context of its own, kept while a
connection uses it, so two sessions with two of them are each served by theirs. A client that sends no `userConfig` leaves
the daemon on its own configuration instead (see "The daemon keeps the configuration" below). The editor extension and the
FreeCAD addon send what `pc daemon start --json` answered, with the `package.load` their session begins with, and it holds
for the whole of it.

This is not a nicety. The daemon is warm and shared per workspace, so its own configuration is whatever the
environment held when something first started it — possibly days ago, possibly from a VS Code window. Reading
options there would silently drop every `--devel-index`, `--force-update`, `--offline` and `PC_*` the command
was actually invoked with, and there is no launch argument that can fix it because the daemon is usually
already running. Adding a user-configuration option therefore means adding its key to `OPTION_KEYS` (or
`SECTION_PATHS`) in `partcad_utils/user_config.py`; an option missing from those lists is one the daemon keeps
resolving from its own environment.

The daemon keeps the configuration each warm context was built from (`session.context_user_configs`) and
rebuilds the context when a caller's differs, because a package graph resolved under one configuration cannot
answer for another. A client that sends no configuration — the VS Code extension, which configures the daemon
once through its launch arguments — keeps getting the daemon's own.

**`pc system status` and `pc daemon status` each have three answers, and the pair of them is how you tell the
two sides apart.** Bare, each reports the internal data on its own machine. `... status config` reports the
configuration that side resolved, and `... status env` the `PC_*` variables that side's process was started
with. All six print through `partcad_utils.config_report`, which is where the redaction rules live: a
configuration option that is a secret is named there one by one, and an environment variable is scrubbed when
its name carries an auth word between underscores (`TOKEN`, `KEY`, `SECRET`, `PASSWORD`, `CREDENTIAL`, `AUTH`
— not `DSN`, and the module says why). Two options are reported by *shape* rather than by value, because
"is it set" is the wrong answer for both: `git.auth` keeps the host, username and key path that say *which*
credential and drops the password and passphrase, and the `user` section keeps only which of its fields are
configured — it is personally identifiable information in its entirety, and `PIIConfig` fills in two of its
keys unconditionally, so a truthiness test would claim a name and an address were on file for a machine that
has never been told any. Two copies of a redaction rule are one copy that stops redacting, which
is why the daemon does not have its own; the daemon also scrubs before logging, so a value the client has no
business holding never reaches the wire.

The daemon's `config` answer is deliberately *not* the configuration your command ran under — that one travels
with every `context.create`, as this page says above. It is the daemon's own, resolved from its own
environment whenever something first started it, which is what a client sending no configuration gets. The
`env` answer is the one thing the client cannot reconstruct at all, on every platform now: `connect()` reaches
the socket daemon on POSIX and the named-pipe daemon on Windows. Windows used to be served by a one-shot stdio
child of the client instead, which inherited the caller's environment, and `tests/partcad_cli/unit/test_status.py`
asserted each half on its own platform for as long as that lasted. That child is still the fallback where no
daemon can be had, and the command then reports *its* environment -- whatever process did the work, which is
what it promises.

How `connect()` reaches the daemon is worth knowing because it is most of what a command costs. It works out the
endpoint itself, from the rendezvous in `partcad_utils.workspace` (`partcad_client.client.workspace_endpoint`),
and connects; the `partcad-json-rpc --socket` launcher runs only when nothing answers there. Asking the launcher
every time was a process start -- a third of a second -- per command, to learn a path that a hash already says.
What the launcher decides beyond "is something listening" (the lock, the stale socket, `--replace-different`,
the settings a new daemon is started with) it still decides, because a command without `--replace-different`
takes whichever daemon is listening anyway.

PartCAD **never prompts** for anything mid-operation. Credentials for private Git dependencies are configured
upfront under `git.auth` in the user configuration, and `GitCallbacks` fails with a message naming that setting
when they are missing — a prompt inside a background daemon or a CI job is a hang, not a question. `git.auth`
travels in the configuration copy for the same reason as everything else, and the git helpers take the
context's configuration rather than the process-wide singleton so the copy is what actually authenticates.
