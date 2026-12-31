# partcad_ide_client

The Python half of the socket protocol that connects `partcad` to the PartCAD IDE extension's **Digital
Thread**. Source: `./src/partcad_ide_client`. Tests: `./tests/partcad_ide_client`. Run all commands below from
the repo root unless noted.

**A package, not a distribution.** Nothing is published under this name: it is one of the packages inside the
single `partcad` wheel, so `pip install partcad` is what puts `import partcad_ide_client` on a machine. It
ships that way rather than as a distribution of its own because it was never on PyPI and every process that
could import it is a process that already imports `partcad` — `partcad.viewer` is its only importer in the
tree. Two distributions owning one import name is the thing being avoided: pip does not detect the overlap when
installing, and uninstalling either one then deletes the module out from under the other, silently. So do not
give `partcad_ide_client` a `pyproject.toml` of its own, and do not vendor a second copy into the VS Code
extension — a copy that lands first on `sys.path` shadows this one in one process and not another, leaving two
different clients in play depending on which process is asking.

The other half of the protocol lives in `ide/vscode/src/viewer/protocol.ts`. **A change to the wire
format is a change to both files**, and the frame layout is specified once, in
`src/partcad_ide_client/protocol.py` — that docstring is the normative description.
`ide/vscode/docs/partcad-viewer.md` walks the whole path end to end.

The glTF payload codec (`encode_gltf`/`decode_gltf`) has two other implementations that have to agree with it:
`ocp_serialize.encode_gltf` in the sandbox, and `decodeGltf` in the extension. Neither can import this package,
which is why each carries its own copy; `tests/partcad/unit/test_viewer.py` and the extension's
`viewerProtocol.test.ts` are what catch a drift. The payload is the GLB itself, as bytes, all the way from the
sandbox (where the wrapper pipe carries it as bytes) to the extension host; how it is written onto the socket is
negotiated with the IDE, which is released apart (below).

## Constraints

Two properties of this package are deliberate and easy to break:

- **No dependencies.** It lands in whatever interpreter `partcad` is installed into. Depending on anything (a
  CAD library above all — which is exactly what depending on `ocp_vscode` did) risks dragging a second,
  differently-provisioned stack into that interpreter, and would put that dependency into the `partcad` wheel
  along with it. Standard library only. Note that this is a constraint on the package, not on `partcad`: it is why
  the package can sit here without adding a single requirement.
- **It does not import `partcad`.** Geometry has already been tessellated into glTF by a PartCAD sandbox
  before it reaches here, so there is nothing to import. `partcad` imports *this*, lazily, from
  `partcad.viewer`.

**One message is a question rather than a display: `state`**, which `pc ide state` sends. The IDE answers in
the acknowledgement it sends every message, under `state` -- the Explorer's selection, the object on screen (still under `inspector`, filled from the Digital Thread's header and drawers)
and the Digital Thread's tabs, filters, selections and a screenshot path; the shape is the comment beside `MSG_STATE`.
An IDE from before it acknowledges it without a state, which is how `client.state()` tells "too old"
(`StateNotSupported`) from "no IDE" (`ViewerNotAvailable`). It is the one asynchronous answer on the IDE's side
-- two webviews are asked and a screenshot taken -- so `PartcadViewerServer.answerState` bounds it and fails
with a sentence rather than leave `pc` blocked.

**A show carries the values its object was built with** (`KEY_PARAMS`: every parameter, by name), sent only when
the object declares any. The viewer's header says which instance is on screen with them, and its Parameters drawer
starts from them; a name alone says what was *asked for*. `ViewerMessage.params` in
`ide/vscode/src/viewer/protocol.ts` is the other end, and `tests/partcad_client/test_vscode_object_header.py` holds
the two together.

**A show carries the mark of the request it was made for** (`KEY_MARK`), when that request gave one
(`partcad_utils.shows.MARK`). The IDE drops a show carrying a mark of its own that it has moved on from -- a render
it cancelled too late to stop -- and draws every other, one with no mark included. `ViewerMessage.mark` in
`ide/vscode/src/viewer/protocol.ts` and `ide/vscode/src/common/showMarks.ts` are the other end.

**A show can carry the viewer tab to open on** (`KEY_TAB`, one of `VIEWER_TABS` or `VIEWER_STUDIES`), which is how
`pc ide view --analysis-fea-static` reaches the window that draws the object. The two are mirrored by `TAB_GROUPS`
and `STUDY_TABS` in `ide/vscode/src/webview/messages.ts`, and `tests/partcad_ide_client/unit/test_protocol.py` reads that file
to hold the two together.

A node names its geometry (`KEY_GLTF_REF`) rather than carrying it, and the root holds one entry per distinct
shape (`KEY_GEOMETRY`). An assembly that places the same bolt a hundred times therefore sends that bolt once and
names it a hundred times — possible only because a node's placement was never part of its geometry, which is the
same property that lets the tree be composed at all. `is_node()` recognises both spellings: a reader that only
knew `KEY_GLTF` would stop seeing every node of an assembly the day the geometry was shared.

The glTF payload codec (`encode_gltf`/`decode_gltf`) has two other implementations that have to agree with it:
`ocp_serialize.encode_gltf` in the sandbox, and `decodeGltf` in the extension. Neither can import this package,
which is why each carries its own copy; `tests/partcad/unit/test_viewer.py` and the extension's
`viewerProtocol.test.ts` are what catch a drift. A payload is the GLB itself, as bytes: a binary frame carries
it as a blob, and a JSON frame as base64 of a stored zlib stream, which is what an extension from before binary
frames reads. Both readers still take base64-of-zlib at any level, which every earlier PartCAD wrote.

**What the IDE at the far end reads is negotiated, per connection.** The extension is released apart from this
package, and one from before binary frames drops the connection at a header it does not know. So `Connection`
keeps what the last acknowledgement said (`capabilities`, forgotten with the connection, since the next may be
to another window), and `show()` picks how to send a show from it: offered first and sent as blobs to an IDE
that accepts offers, sent whole as blobs to one that reads binary frames, and as a JSON frame to one that says
nothing. A connection nothing is known about yet is asked with the offer itself. `_exchange` runs the whole
conversation again over a new connection when one is found gone part way, which is safe because the show is
always the last message of it. A new capability is a new name in `KEY_CAPABILITIES`, and an old IDE is never
sent anything it did not say it reads; `tests/partcad_ide_client/unit/test_client.py` holds both directions.
Before any of it, `show()` renames the geometry table to digests of the glTF buffers (`geometry_name`): a
window keeps what it was sent by name, and the names PartCAD writes are of the shape tessellated, which one
part shown alone and inside an assembly shares at two tolerances.

## Setup

All commands run **inside the dev container** — see "Where commands run" in the root
[AGENTS.md](../../AGENTS.md). Dependencies are already installed; re-run `poetry install` only after changing
`pyproject.toml`. Prefix commands with `poetry run`.

## Test and validate changes

```bash
poetry run pytest tests/partcad_ide_client -x -p no:error-for-skips -p no:warnings -n logical --dist worksteal   # matches CI
poetry run behave                                                                                                # integration tests
```

The client tests stand up a fake IDE on an ephemeral port and point the client at it with `PARTCAD_IDE_PORT`,
so they never collide with a PartCAD IDE the developer actually has open.

To exercise the whole path — a real part, tessellated in a sandbox, over a real socket — run
`dev-tools/fake_viewer.py`, which listens where the IDE listens, acknowledges every frame and prints each show
with its control tree and the geometry and frames attributed to the items that draw them. Give it `--port` and
the same port in `PARTCAD_IDE_PORT` to stay out of the way of a PartCAD IDE that is actually open, and remember
that the process doing the show is usually the **daemon** rather than the `pc` you ran, one per workspace.
`tests/partcad/unit/test_viewer.py` covers the core side with the sandbox stubbed out,
`tests/partcad/unit/test_shape_tree.py` covers what the tree holds, and the sandbox side is covered by the
render tests.

## Lint / format

```bash
poetry run black --check src/partcad_ide_client tests/partcad_ide_client
poetry run flake8 src/partcad_ide_client tests/partcad_ide_client
poetry run isort --check --filter-files src/partcad_ide_client tests/partcad_ide_client
```

`black`, `flake8` and `isort` all gate now — each is a `pre-commit` hook and a `Lint (...)` job in `test.yml` —
and the tree satisfies all three, so a finding from any of them is yours. flake8 only reads its configuration
because `Flake8-pyproject` is installed; without it it checks at 79 columns. See the root
[AGENTS.md](../../AGENTS.md).

## Commit

`pre-commit` hooks (`dev-tools/pre-commit-config.yaml`) run `pytest`, formatting, and lint checks on commit and
are required to pass in CI before a PR can merge.
