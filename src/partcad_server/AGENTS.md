# partcad_server

The PartCAD server: `partcad-server`, and `pc server run|check|token|workspace|install|uninstall|status`. A gateway in front of the per-workspace daemons of
the machine it runs on. The design, with the reasons, is [`docs/design/server.md`](../../docs/design/server.md) -- **read
the sections a change touches, and change them in the same commit**: it says what is built and what is not. Tests:
`./tests/partcad_server`. Run commands from the repo root.

## Layout

- `__main__.py` -- the executable. `serve()` is what `pc server run` and `check` call. It takes `PC_SERVER_*` out of the
  environment once it is read: a token can be in it, and workers and their sandboxes inherit the environment.
- `config.py` -- the one configuration (YAML, `PC_SERVER_*` over it, held to `partcad_utils/schema/server.schema.json`) and
  **the rule**: what a server does not start with. A new key is a property of the schema, and is then settable from the
  environment with nothing more.
- `auth/` -- the authenticators, one module each, and `Principal`. An authenticator answers a principal, None for "not a
  credential of mine", or raises `Refused`; a refusal is final, and its reason goes to the server's log alone.
  `keys.py` is an issuer's keys and how seldom they are fetched; `oidc.py` has the verifier `proxy.py` uses too.
- `roles.py` -- who holds which role. What a role may *call* is `partcad_utils/server_policy.py`, which the worker reads
  too.
- `frames.py` -- where a frame ends, in bytes passed on as they came. A client's frame is held to one strict spelling:
  the daemon's reader is lenient, and a frame the two could read differently is a check that can be walked around.
- `relay.py` -- one tunnel: each request looked up and refused, answered or forwarded; answers passed on; the audit log
  told of each; a credential looked at again between requests.
- `workers.py` -- the daemons behind it: started through `partcad_client.client.start_daemon`, **asked for their policy
  before anything is sent**, stopped when idle or to make room.
- `workspaces.py` -- a name, a directory, where its files come from, who may use it, and whether it can be served now; and
  the list, configured and added to while it runs.
- `repository.py` -- the clone behind a `git` workspace. Every `git` is run through `Repository._git`, whose environment
  is what keeps it from asking, from running anything of the clone's, and from offering a credential to another host.
- `app.py` -- the endpoints, and what is refused before a credential is looked at (`Origin`, `Host`).
- `server.py` -- listeners, the lock (one server per state directory), the token of a first run, draining.
- `service/` -- the units (`templates.py`) and installing them (`manage.py`). `server/service/` holds each rendered; write
  those again after a change (`server/AGENTS.md`).
- `audit.py` -- one JSON line per connection and call. It takes named fields only.

## What must hold

- **It never imports `partcad`**, nor the service; and neither `partcad_service_json_rpc` nor `partcad_utils` imports it
  (`test_boundaries.py`).
- **No TCP listener serves without authenticating**, and the server does not start in a configuration where one would. A
  new authenticator or listener option comes with the refusals it needs, each in `REFUSED` of `test_config.py`.
- **A frame is forwarded or refused, never rewritten.** What a client may *configure* and *name* is the worker's to
  enforce (`--server-policy`).
- **A clone with something of its own in it is not moved**, a commit nobody else has included. A move is a checkout, never a
  reset, and is not abandoned with whoever asked for it.
- **What a configuration that is read again changes applies to connections that are open** (`Gateway.reconfigure`), and one
  that is wrong changes nothing: everything that can refuse comes before anything changes. A new part of the configuration
  is read from `gateway.config` when it is used, or is updated there.
- **Nothing logs a credential or a parameter**, the reason of a refusal is not told to the caller, and a credential is
  read from a header and nowhere else.
- No method of the `server.` namespace upgrades the server or opens anything, as none of the daemon's does.
- It runs on POSIX alone, and says so on Windows; its modules import there all the same.

## Tests

`issuer_harness.py` is an identity provider: keys, tokens, and what a login asks of one, over TLS.
`gateway_harness.py` has the stand-ins: `Workers` (the daemon's own `SocketServer` over a registry the test writes) and
`RawWorker` (which records bytes). `serving` and `connected` are the fixtures. `test_server_e2e.py` runs the executable
and real daemons.

```bash
poetry run pytest tests/partcad_server -x -p no:error-for-skips -p no:warnings -n logical --dist worksteal
```
