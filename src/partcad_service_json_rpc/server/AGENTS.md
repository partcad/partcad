# partcad_service_json_rpc.server

The PartCAD server: `partcad-json-rpc --http`, and `pc server run|check|token|workspace|install|uninstall|status`. The daemon,
serving every workspace of its machine to clients that have to say who they are. The design, with the reasons, is
[`docs/design/server.md`](../../../docs/design/server.md) -- **read the sections a change touches, and change them in the same
commit**: it says what is built and what is not. Tests: `./tests/partcad_service_json_rpc/server`. Run commands from the
repo root.

## Layout

- `command.py` -- starting one: `serve()` is what `--http` calls, and `pc server run` and `check` with it. It takes
  `PC_SERVER_*` out of the environment once it is read: a token can be in it, and sandboxes inherit the environment.
- `config.py` -- the one configuration (YAML, `PC_SERVER_*` over it, held to `partcad_utils/schema/server.schema.json`) and
  **the rule**: what a server does not start with. A new key is a property of the schema, and is then settable from the
  environment with nothing more. With no configuration, the workspace it is started in is served on loopback.
- `auth/` -- the authenticators, one module each, and `Principal`. An authenticator answers a principal, None for "not a
  credential of mine", or raises `Refused`; a refusal is final, and its reason goes to the server's log alone.
  `keys.py` is an issuer's keys and how seldom they are fetched; `oidc.py` has the verifier `proxy.py` uses too.
- `roles.py` -- who holds which role. What a role may *call*, and what a client may configure and name, is
  `partcad_utils/server_policy.py`, which the operations read too.
- `daemon.py` -- the session every workspace is served from and the connections on each: a `transport.connection.Connection`
  whose client has a policy. `turn()` is how anything that is not a request -- a checkout -- has a workspace to itself.
- `frames.py` -- where a client's frame ends. It is held to one strict spelling: the socket's own reader is lenient, and
  what stands in front of a server may read a sloppy frame otherwise.
- `tunnel.py` -- one connection: each request looked up and refused, answered or submitted; the audit log told of each; a
  credential looked at again between requests.
- `workspaces.py` -- a name, a directory, where its files come from, who may use it, and whether it can be served now; and
  the list, configured and added to while it runs.
- `repository.py` -- the clone behind a `git` workspace. Every `git` is run through `Repository._git`, whose environment
  is what keeps it from asking, from running anything of the clone's, and from offering a credential to another host. It
  fetches beside whatever is served, and moves the tree in the workspace's turn.
- `app.py` -- the endpoints, and what is refused before a credential is looked at (`Origin`, `Host`).
  `refresh` and `warm_up` are what it does by itself, each workspace a task of its own.
- `server.py` -- listeners, the lock (one server per state directory), the token of a first run, draining.
- `service/` -- the units (`templates.py`) and installing them (`manage.py`). `server/service/` holds each rendered; write
  those again after a change (`server/AGENTS.md`).
- `audit.py` -- one JSON line per connection and call. It takes named fields only.

## What must hold

- **The process that decides who is calling is the one that serves them.** So the deciding is kept apart: no module here
  imports `partcad` (`test_boundaries.py`), which is loaded when a package first is, and the rest of the service imports
  this package only once `--http` asks for it. None of it imports `partcad_client`.
- **No request is served on the event loop**, which answers `/healthz` and lets people in while everything else is busy.
- **What confines a connection is on the connection** (`core.serving.Client`), never on the session or in a module: two
  workspaces are served at once.
- **No TCP listener serves without authenticating**, and the server does not start in a configuration where one would. A
  new authenticator or listener option comes with the refusals it needs, each in `REFUSED` of `test_config.py`.
- **A clone with something of its own in it is not moved**, a commit nobody else has included; of a workspace that is
  `readOnly`, where a stray file is nobody's, a commit alone. A move is a checkout, never a
  reset, and is not abandoned with whoever asked for it.
- **What a configuration that is read again changes applies to connections that are open** (`Gateway.reconfigure`), and one
  that is wrong changes nothing: everything that can refuse comes before anything changes. A new part of the configuration
  is read from `gateway.config` when it is used, or is updated there.
- **Nothing logs a credential or a parameter**, the reason of a refusal is not told to the caller, and a credential is
  read from a header and nowhere else.
- No method of the `server.` namespace upgrades the server or opens anything, as none of the daemon's does; and nobody
  stops it from afar (`tunnel.not_from_afar`). Its administrator **restarts** it from afar: `daemon.restart`, a method the
  server answers itself (`server_policy.answered_by_the_server`), ends the process with `command.RESTART_EXIT_STATUS`.
  However it is told to end, `SIGTERM` included, `Gateway.drain` tells every tunnel and answers `RESTARTING` to whatever is
  not finished, since a client does the same about either: asks another server, or this one once it is back. Whatever keeps a server
  running has to start it again on that status -- a new unit or module too, and `test_restart.py` has the list.
- It runs on POSIX alone, and says so on Windows; its modules import there all the same.

## Tests

`issuer_harness.py` is an identity provider: keys, tokens, and what a login asks of one, over TLS.
`gateway_harness.py` serves in process, over a registry the test writes, and stands in for a client (`Caller`). `serving`
and `connected` are the fixtures. `test_server_e2e.py` runs the executable.

```bash
poetry run pytest tests/partcad_service_json_rpc/server -x -p no:error-for-skips -p no:warnings -n logical --dist worksteal
```
